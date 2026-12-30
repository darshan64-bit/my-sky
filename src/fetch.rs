//! Small requests to other computers: a safe connection, a few of them kept open for the next requests.

use crate::settings::AGENT;
use flate2::write::GzDecoder;
use http_body_util::{BodyExt, Full};
use hyper::body::Bytes;
use hyper::client::conn::http1::{self, SendRequest};
use hyper::{header, HeaderMap, Method, Request, StatusCode};
use hyper_util::rt::TokioIo;
use rustls::pki_types::{pem::PemObject, CertificateDer, ServerName};
use rustls::{ClientConfig, RootCertStore};
use std::collections::HashMap;
use std::fmt;
use std::io::Write;
use std::net::SocketAddr;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::net::TcpStream;
use tokio::time::timeout;
use tokio_rustls::TlsConnector;

const CONNECT: Duration = Duration::from_millis(1500); // for each address of a computer
const IDLE_MOST: usize = 3;
const IDLE_FOR: Duration = Duration::from_secs(120);
/// Where Linux keeps the certificates that it trusts.
const TRUSTED: [&str; 3] = ["/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem"];

/// What went wrong on the way, in a few words.
#[derive(Debug)]
pub struct Trouble(pub String);

impl fmt::Display for Trouble {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Trouble {}

fn trouble(error: impl fmt::Display) -> Trouble {
    Trouble(error.to_string())
}

/// The parts of a web address.
struct Address<'a> {
    safe: bool,
    host: &'a str,
    port: u16,
    path: &'a str,
}

impl Address<'_> {
    fn read(url: &str) -> Result<Address<'_>, Trouble> {
        let (safe, rest) = match (url.strip_prefix("https://"), url.strip_prefix("http://")) {
            (Some(rest), _) => (true, rest),
            (_, Some(rest)) => (false, rest),
            _ => return Err(Trouble("not a web address".into())),
        };
        let (server, path) = rest.split_at(rest.find('/').unwrap_or(rest.len()));
        let usual = if safe { 443 } else { 80 };
        let (host, port) = match server.rsplit_once(':') {
            Some((host, port)) if !port.ends_with(']') => (host, port.parse().map_err(|_| Trouble("not a web address".into()))?),
            _ => (server, usual),
        };
        let host = host.trim_start_matches('[').trim_end_matches(']');
        if host.is_empty() {
            return Err(Trouble("not a web address".into()));
        }
        Ok(Address { safe, host, port, path: if path.is_empty() { "/" } else { path } })
    }

    fn server(&self) -> String {
        let host = if self.host.contains(':') { format!("[{}]", self.host) } else { self.host.to_string() };
        if self.port == if self.safe { 443 } else { 80 } { host } else { format!("{host}:{}", self.port) }
    }
}

type Sender = SendRequest<Full<Bytes>>;

struct Idle {
    server: String,
    since: Instant,
    sender: Sender,
}

#[derive(Default)]
pub struct Client {
    safe: OnceLock<Option<TlsConnector>>,
    /// The address of each server that answered last. From some homes not all addresses can be reached.
    reached: Mutex<HashMap<String, SocketAddr>>,
    idle: Mutex<Vec<Idle>>,
}

/// The answer to a request, apart from its content.
pub struct Answer {
    pub status: StatusCode,
    pub headers: HeaderMap,
}

fn lock<T>(what: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    what.lock().unwrap_or_else(|broken| broken.into_inner())
}

impl Client {
    /// How connections are made: the certificate and the name must be right, and nothing is older than TLS 1.2.
    fn connector(&self) -> Result<TlsConnector, Trouble> {
        let made = self.safe.get_or_init(|| {
            let mut roots = RootCertStore::empty();
            for file in TRUSTED {
                let Ok(found) = CertificateDer::pem_file_iter(file) else { continue };
                roots.add_parsable_certificates(found.flatten());
                if !roots.is_empty() {
                    break;
                }
            }
            // "Deprecated" because it cannot protect secrets from the computers of the far future. My Sky asks for public
            // lists, and the other providers are several times larger.
            #[allow(deprecated)]
            let provider = rustls::crypto::ring::default_provider();
            let rules = ClientConfig::builder_with_provider(Arc::new(provider))
                .with_safe_default_protocol_versions()
                .ok()?
                .with_root_certificates(roots)
                .with_no_client_auth();
            Some(TlsConnector::from(Arc::new(rules)))
        });
        made.clone().ok_or(Trouble("no safe connections on this computer".into()))
    }

    /// Take the first address that answers. IPv4 goes first: where IPv6 is broken, each address costs a wait.
    async fn connect(&self, address: &Address<'_>) -> Result<Sender, Trouble> {
        let mut found = find(address.host, address.port).await?;
        let known = lock(&self.reached).get(address.host).copied();
        found.sort_by_key(|one| (Some(*one) != known, one.is_ipv6()));
        let mut problem = Trouble("no address".into());
        for one in found {
            let stream = match timeout(CONNECT, TcpStream::connect(one)).await {
                Ok(Ok(stream)) => stream,
                Ok(Err(error)) => { problem = trouble(error); continue }
                Err(_) => { problem = Trouble("timeout".into()); continue }
            };
            let _ = stream.set_nodelay(true);
            let sender = if address.safe {
                let name = ServerName::try_from(address.host.to_string()).map_err(trouble)?;
                match timeout(Duration::from_secs(8), self.connector()?.connect(name, stream)).await {
                    Ok(Ok(stream)) => speak(stream).await?,
                    Ok(Err(error)) => { problem = trouble(error); continue }
                    Err(_) => { problem = Trouble("timeout".into()); continue }
                }
            } else {
                speak(stream).await?
            };
            lock(&self.reached).insert(address.host.to_string(), one);
            return Ok(sender);
        }
        lock(&self.reached).remove(address.host);
        Err(problem)
    }

    fn take_idle(&self, server: &str) -> Option<Sender> {
        let mut idle = lock(&self.idle);
        idle.retain(|one| one.since.elapsed() < IDLE_FOR && !one.sender.is_closed());
        idle.iter().rposition(|one| one.server == server).map(|at| idle.remove(at).sender)
    }

    /// Send a request and give the content to take, piece by piece, as it comes over the network. So a large file is never
    /// in memory as a whole. Only the content of an answer with status 200 is given on. pause: the longest wait for the
    /// next piece.
    pub async fn request(&self, method: Method, url: &str, data: Option<Bytes>, pause: Duration, take: impl FnMut(&[u8]) -> Result<(), Trouble>) -> Result<Answer, Trouble> {
        self.send(method, url, &[], data, pause, take).await
    }

    /// The same, with headers of its own.
    pub async fn send(&self, method: Method, url: &str, headers: &[(&str, &str)], data: Option<Bytes>, pause: Duration, mut take: impl FnMut(&[u8]) -> Result<(), Trouble>) -> Result<Answer, Trouble> {
        let address = Address::read(url)?;
        let server = format!("{}{}", if address.safe { "+" } else { "-" }, address.server());
        let mut waiting = self.take_idle(&server);
        loop {
            let new = waiting.is_none();
            let mut sender = match waiting.take() {
                Some(sender) => sender,
                None => self.connect(&address).await?,
            };
            let mut request = Request::builder()
                .method(method.clone())
                .uri(address.path)
                .header(header::HOST, address.server())
                .header(header::USER_AGENT, AGENT)
                .header(header::ACCEPT, "*/*")
                .header(header::ACCEPT_ENCODING, "gzip");
            if data.is_some() {
                request = request.header(header::CONTENT_TYPE, "application/x-www-form-urlencoded");
            }
            for (name, value) in headers {
                request = request.header(*name, *value);
            }
            let request = request.body(Full::new(data.clone().unwrap_or_default())).map_err(trouble)?;
            let answer = async {
                sender.ready().await.map_err(trouble)?;
                sender.send_request(request).await.map_err(trouble)
            };
            let mut answer = match timeout(pause, answer).await {
                Ok(Ok(answer)) => answer,
                // A server closes a connection that was silent for long: once more, over a new one.
                Ok(Err(_)) if !new => continue,
                Ok(Err(error)) => return Err(error),
                Err(_) => return Err(Trouble("timeout".into())),
            };
            let status = answer.status();
            let packed = answer.headers().get(header::CONTENT_ENCODING).is_some_and(|how| how.as_bytes() == b"gzip");
            let mut unpacker = packed.then(|| GzDecoder::new(Vec::new()));
            while let Some(frame) = timeout(pause, answer.body_mut().frame()).await.map_err(|_| Trouble("timeout".into()))? {
                let frame = frame.map_err(trouble)?;
                let Some(piece) = frame.data_ref().filter(|_| status == StatusCode::OK) else { continue };
                match &mut unpacker {
                    Some(unpacker) => {
                        // In small steps: a little packed data can be a lot of text.
                        for part in piece.chunks(4096) {
                            unpacker.write_all(part).map_err(trouble)?;
                            take(unpacker.get_ref())?;
                            unpacker.get_mut().clear();
                        }
                    }
                    None => take(piece)?,
                }
            }
            if let Some(mut unpacker) = unpacker.filter(|_| status == StatusCode::OK) {
                unpacker.try_finish().map_err(trouble)?;
                take(unpacker.get_ref())?;
            }
            let answer = Answer { status, headers: std::mem::take(answer.headers_mut()) };
            let mut idle = lock(&self.idle);
            if idle.len() >= IDLE_MOST {
                idle.remove(0);
            }
            idle.push(Idle { server, since: Instant::now(), sender });
            return Ok(answer);
        }
    }

    /// The status and the content of a web address, up to so many bytes.
    pub async fn fetch(&self, url: &str, data: Option<Bytes>, pause: Duration, most: usize) -> Result<(u16, Vec<u8>), Trouble> {
        let mut content = Vec::new();
        let method = if data.is_some() { Method::POST } else { Method::GET };
        let answer = self.request(method, url, data, pause, |piece| {
            if content.len() + piece.len() > most {
                return Err(Trouble("the answer is too large".into()));
            }
            content.extend_from_slice(piece);
            Ok(())
        }).await?;
        Ok((answer.status.as_u16(), content))
    }

    /// Where a web address sends you on, without going there.
    pub async fn leads_to(&self, url: &str) -> Result<String, Trouble> {
        let answer = self.request(Method::HEAD, url, None, Duration::from_secs(10), |_| Ok(())).await?;
        Ok(answer.headers.get(header::LOCATION).and_then(|to| to.to_str().ok()).unwrap_or("").to_string())
    }
}

async fn speak(stream: impl AsyncRead + AsyncWrite + Unpin + Send + 'static) -> Result<Sender, Trouble> {
    let (sender, connection) = http1::handshake(TokioIo::new(stream)).await.map_err(trouble)?;
    tokio::spawn(connection);
    Ok(sender)
}

/// The addresses of a computer. Names that end in .local are known only to the home network: another program of Linux asks for them.
async fn find(host: &str, port: u16) -> Result<Vec<SocketAddr>, Trouble> {
    if let Ok(address) = host.parse() {
        return Ok(vec![SocketAddr::new(address, port)]);
    }
    if host.ends_with(".local") {
        let host = host.to_string();
        let asked = tokio::task::spawn_blocking(move || std::process::Command::new("getent").args(["ahosts", &host]).output()).await.map_err(trouble)?;
        let text = asked.map(|answer| String::from_utf8_lossy(&answer.stdout).into_owned()).unwrap_or_default();
        let mut found: Vec<SocketAddr> = text.lines().filter_map(|line| line.split_whitespace().next()?.parse().ok()).map(|address| SocketAddr::new(address, port)).collect();
        found.dedup();
        if !found.is_empty() {
            return Ok(found);
        }
    }
    let found = timeout(Duration::from_secs(8), tokio::net::lookup_host((host, port))).await.map_err(|_| Trouble("no answer about its address".into()))?;
    Ok(found.map_err(trouble)?.collect())
}

/// Letters that have a meaning in web addresses are written with a percent sign.
pub fn encoded(text: &str) -> String {
    text.bytes().fold(String::new(), |mut out, c| {
        if c.is_ascii_alphanumeric() || b"-_.~".contains(&c) {
            out.push(c as char);
        } else {
            out.push_str(&format!("%{c:02X}"));
        }
        out
    })
}

/// Cuts a text that comes in pieces into lines. Some files have more than 1 MB: they are never in memory as a whole.
#[derive(Default)]
pub struct Lines(Vec<u8>);

impl Lines {
    pub fn take(&mut self, mut piece: &[u8], mut line: impl FnMut(&str)) {
        while let Some(end) = piece.iter().position(|&c| c == b'\n') {
            if self.0.is_empty() {
                line(&String::from_utf8_lossy(&piece[..end]));
            } else {
                self.0.extend_from_slice(&piece[..end]);
                line(&String::from_utf8_lossy(&self.0));
                self.0.clear();
            }
            piece = &piece[end + 1..];
        }
        self.0.extend_from_slice(piece);
    }

    /// The last line may have no end.
    pub fn end(&mut self, line: impl FnOnce(&str)) {
        if !self.0.is_empty() {
            line(&String::from_utf8_lossy(&std::mem::take(&mut self.0)));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn addresses_are_taken_apart() {
        let read = |url| Address::read(url).map(|a| (a.safe, a.host.to_string(), a.port, a.path.to_string(), a.server())).ok();
        assert_eq!(read("https://example.org"), Some((true, "example.org".into(), 443, "/".into(), "example.org".into())));
        assert_eq!(read("http://10.0.0.5:8080/data/x.json?a=1"), Some((false, "10.0.0.5".into(), 8080, "/data/x.json?a=1".into(), "10.0.0.5:8080".into())));
        assert_eq!(read("http://[::1]:81/x"), Some((false, "::1".into(), 81, "/x".into(), "[::1]:81".into())));
        assert!(read("ftp://x/").is_none() && read("http:///x").is_none() && read("http://a:b/").is_none());
        assert_eq!(encoded("a b&c=ü"), "a%20b%26c%3D%C3%BC");
    }

    #[test]
    fn lines_come_whole() {
        let (mut lines, mut found) = (Lines::default(), Vec::new());
        for piece in ["ab", "c\nd", "\n\ne", "f\n", "rest"] {
            lines.take(piece.as_bytes(), |line| found.push(line.to_string()));
        }
        lines.end(|line| found.push(line.to_string()));
        assert_eq!(found, ["abc", "d", "", "ef", "rest"]);
    }
}
