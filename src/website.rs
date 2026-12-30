//! The web server: who asks for what, and everything that the answers need.

use crate::fetch::Client;
use crate::film::Films;
use crate::lists::Lists;
use crate::reach::Range;
use crate::receiver::{self, Snapshot};
use crate::recorder::Order;
use crate::settings::{self, HistoryKey, Owner};
use crate::sky::{lock as lock_sky, SharedSky};
use crate::station::Processor;
use crate::store::{self, Fallible, Flight, Reader, FLIGHT};
use crate::trends::Trends;
use crate::updates::Updates;
use crate::{api, clock, heatmap, page, places};
use flate2::{write::GzEncoder, Compression};
use http_body_util::{BodyExt, Full, Limited};
use hyper::body::{Bytes, Incoming};
use hyper::server::conn::http1;
use hyper::service::service_fn;
use hyper::{header, Method, Request, Response, StatusCode};
use hyper_util::rt::{TokioIo, TokioTimer};
use serde::Serialize;
use serde_json::json;
use std::collections::HashMap;
use std::convert::Infallible;
use std::future::Future;
use std::io::Write;
use std::net::{IpAddr, Ipv4Addr};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex, MutexGuard, OnceLock};
use std::time::Duration;
use tokio::net::TcpListener;
use tokio::sync::{watch, Notify, Semaphore};

const LARGEST_QUESTION: usize = 16 * 1024;
const CONNECTIONS: usize = 200;
/// The heatmap is drawn this many seconds after the start: opening the website goes first. Then again and again. The longer
/// it takes, the more rarely.
const HEAT_FIRST: f64 = 40.0;
const HEAT_OFTEN: f64 = 600.0;
const HEAT_RARELY: f64 = 3.0 * 3600.0;

pub fn lock<T>(what: &Mutex<T>) -> MutexGuard<'_, T> {
    what.lock().unwrap_or_else(|broken| broken.into_inner())
}

/// The newest list of the receiver, and the answer that was made from it.
#[derive(Default)]
pub struct Now {
    pub list: Snapshot,
    pub answer: OnceLock<Bytes>,
}

pub struct App {
    pub owner: Arc<Owner>,
    pub client: Arc<Client>,
    pub sky: SharedSky,
    pub lists: Arc<Lists>,
    pub trends: Trends,
    pub updates: Updates,
    pub films: Films,
    pub processor: Processor,
    pub now: Mutex<Arc<Now>>,
    pub heat: Mutex<(Option<HistoryKey>, Option<Bytes>)>, // the history settings that it was made with
    pub airlines: Mutex<api::Airlines>,
    pub airline_names: Mutex<HashMap<String, Option<String>>>,
    pub wrong_codes: Mutex<HashMap<IpAddr, Vec<f64>>>,
    pub tracks: Mutex<(Option<std::time::Instant>, Bytes)>, // when it was made
    page: Mutex<Option<Bytes>>,
    orders: Sender<Order>,
    changed: Notify,
    heat_wanted: Notify,
    range_ready: watch::Sender<bool>,
    finding_places: AtomicBool,
    history: Mutex<Option<HistoryKey>>,
    started: f64,
}

/// An answer before it is sent.
pub struct Reply {
    pub status: StatusCode,
    pub kind: &'static str,
    pub body: Bytes,
    pub packed: bool,
    /// Browsers may keep it for a week. All others they must not keep: Chrome showed old numbers when it brought a tab back.
    pub keep: bool,
}

impl Reply {
    pub fn new(kind: &'static str, body: impl Into<Bytes>) -> Reply {
        Reply { status: StatusCode::OK, kind, body: body.into(), packed: false, keep: false }
    }

    pub fn json(value: &impl Serialize) -> Reply {
        Reply::new("application/json", serde_json::to_vec(value).unwrap_or_default())
    }

    /// Data that is compressed already.
    pub fn packed(kind: &'static str, body: Bytes) -> Reply {
        Reply { packed: true, ..Reply::new(kind, body) }
    }

    pub fn error(status: StatusCode, text: &str) -> Reply {
        Reply { status, ..Reply::json(&json!({"error": text})) }
    }

    /// Texts are sent compressed. A long list of aircraft shrinks to about a sixth.
    fn pack(mut self) -> Reply {
        let is_text = self.kind.starts_with("text/") || matches!(self.kind, "application/json" | "image/svg+xml");
        if !self.packed && is_text && self.body.len() > 500 {
            self.body = gzip(&self.body, 5);
            self.packed = true;
        }
        self
    }
}

pub fn gzip(text: &[u8], level: u32) -> Bytes {
    let mut packer = GzEncoder::new(Vec::with_capacity(text.len() / 5 + 100), Compression::new(level));
    let _ = packer.write_all(text); // writing into memory cannot fail
    Bytes::from(packer.finish().unwrap_or_default())
}

/// The part of a web address after the question mark.
#[derive(Default, Debug)]
pub struct Query(Vec<(String, String)>);

impl Query {
    pub fn read(text: &str) -> Query {
        Query(text.split('&').filter(|part| !part.is_empty()).map(|part| part.split_once('=').unwrap_or((part, ""))).map(|(name, value)| (decoded(name), decoded(value))).collect())
    }

    pub fn get(&self, name: &str) -> Option<&str> {
        self.0.iter().find(|(known, _)| known == name).map(|(_, value)| value.as_str())
    }

    /// The text without spaces around it, empty when there is none.
    pub fn text(&self, name: &str) -> &str {
        self.get(name).unwrap_or("").trim()
    }

    pub fn number(&self, name: &str) -> Option<f64> {
        self.text(name).parse().ok().filter(|number: &f64| number.is_finite())
    }

    pub fn whole(&self, name: &str) -> Option<i64> {
        self.text(name).parse().ok()
    }
}

/// A text from a web address, where some letters are written with a percent sign.
pub fn decoded(text: &str) -> String {
    let (bytes, mut out, mut at) = (text.as_bytes(), Vec::with_capacity(text.len()), 0);
    while at < bytes.len() {
        let code = bytes.get(at + 1..at + 3).and_then(|two| std::str::from_utf8(two).ok()).and_then(|two| u8::from_str_radix(two, 16).ok());
        match (bytes[at], code) {
            (b'%', Some(code)) => {
                out.push(code);
                at += 2;
            }
            (b'+', _) => out.push(b' '),
            (other, _) => out.push(other),
        }
        at += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

impl App {
    pub fn new(owner: Arc<Owner>, sky: SharedSky, orders: Sender<Order>) -> Arc<App> {
        let client = Arc::new(Client::default());
        Arc::new(App {
            lists: Arc::new(Lists::new(client.clone(), owner.clone())),
            trends: Trends::default(),
            updates: Updates::default(),
            films: Films::default(),
            processor: Processor::default(),
            now: Mutex::default(),
            heat: Mutex::default(),
            tracks: Mutex::default(),
            airlines: Mutex::default(),
            airline_names: Mutex::default(),
            wrong_codes: Mutex::default(),
            page: Mutex::default(),
            changed: Notify::new(),
            heat_wanted: Notify::new(),
            range_ready: watch::Sender::new(false),
            finding_places: AtomicBool::new(false),
            history: Mutex::new(Some(owner.get().history_key())),
            started: clock::steady(),
            owner, client, sky, orders,
        })
    }

    /// The database together with the flights in progress. Right after the start the recorder brings those back, which takes a moment.
    pub fn reader(&self) -> Fallible<Reader> {
        while !lock_sky(&self.sky).ready && clock::is_set() && clock::steady() < self.started + 10.0 {
            std::thread::sleep(Duration::from_millis(50));
        }
        let reader = Reader::open(&self.owner.database(), &self.sky)?;
        if self.owner.shared {
            store::counts_in_memory(&reader.conn)?;
        }
        Ok(reader)
    }

    pub fn newest(&self) -> Arc<Now> {
        lock(&self.now).clone()
    }

    /// What the owner still has to fix. The page shows these at the top.
    pub fn problems(&self) -> Vec<&'static str> {
        let mut found = Vec::new();
        if !self.newest().list.fresh() {
            found.push(settings::NO_DECODER);
        }
        if self.owner.card_is_full() {
            found.push(settings::CARD_FULL);
        }
        found
    }

    /// Look whether the settings were changed, and drop everything that was made with the ones before.
    pub fn follow_settings(self: &Arc<App>) {
        if !self.owner.refresh() {
            return;
        }
        *lock(&self.page) = None;
        lock(&self.airlines).clear();
        self.lists.follow_settings();
        self.trends.follow_settings(&self.owner);
        self.changed.notify_one();
        let key = self.owner.get().history_key();
        if lock(&self.history).replace(key) != Some(key) {
            self.fill_range();
            self.heat_wanted.notify_one();
        }
        let _ = self.orders.send(Order::Changed);
        self.find_places();
        let app = self.clone();
        tokio::spawn(async move { app.updates.follow_settings(&app.owner).await });
    }

    /// Look for town names in the background, when they are wanted and missing.
    pub fn find_places(self: &Arc<App>) {
        let settings = self.owner.get();
        if settings.place.is_none() || !settings.place_names || self.owner.places().exists() || self.finding_places.swap(true, Ordering::AcqRel) {
            return;
        }
        let app = self.clone();
        tokio::spawn(async move {
            if places::keep_trying(&app.owner, &app.client).await {
                *lock(&app.page) = None;
            }
            app.finding_places.store(false, Ordering::Release);
        });
    }

    /// Read how far away aircraft were heard on the days that are kept. From then on the recorder adds every new position.
    pub fn fill_range(self: &Arc<App>) {
        let Some(place) = self.owner.get().place else { return };
        self.range_ready.send_replace(false);
        lock_sky(&self.sky).range = Range::new(place);
        let app = self.clone();
        helper(move || {
            let mut range = Range::new(place);
            while !lock_sky(&app.sky).ready {
                std::thread::sleep(Duration::from_millis(200));
            }
            let settings = app.owner.get();
            if settings.history {
                if let Err(error) = read_range(&app, &mut range, settings.oldest_flight(clock::now())) {
                    eprintln!("The range could not be read: {error}");
                }
            }
            lock_sky(&app.sky).range.join(range);
            app.range_ready.send_replace(true);
        });
    }

    /// Wait until the range is complete.
    pub async fn range(&self) {
        let _ = tokio::time::timeout(Duration::from_secs(60), self.range_ready.subscribe().wait_for(|ready| *ready)).await;
    }

    async fn page(self: &Arc<App>) -> Bytes {
        if let Some(page) = lock(&self.page).clone() {
            return page;
        }
        let settings = self.owner.get();
        let about = receiver::read_object(&self.client, &settings.source, "receiver.json").await;
        let decoder = match receiver::decoder_name(&about) {
            _ if about.is_empty() => if settings.source.contains("dump1090") { "dump1090-fa" } else { "readsb" },
            name => name.split(" by ").next().unwrap_or(name),
        };
        let app = self.clone();
        let made = tokio::task::spawn_blocking(move || page::fill(&app.owner, &settings, decoder)).await.unwrap_or_default();
        *lock(&self.page) = Some(made.clone());
        made
    }

    /// Without a location there is nothing to show.
    fn not_ready(&self, path: &str) -> Option<Reply> {
        if self.owner.get().place.is_some() {
            return None;
        }
        if path.starts_with("/api/") {
            return Some(Reply::error(StatusCode::SERVICE_UNAVAILABLE, settings::NO_LOCATION));
        }
        let text = format!(
            "<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Setup needed</title>\
             <body style='font:18px system-ui;max-width:34em;margin:15vh auto;padding:0 20px'><h1>{}</h1>\
             <p>Open a terminal on the Pi and run:</p><pre>{}</pre>", settings::NO_LOCATION, settings::run_setup());
        Some(Reply { status: StatusCode::SERVICE_UNAVAILABLE, ..Reply::new("text/html; charset=utf-8", text) })
    }

    /// Answer a question that needs the database or takes a moment, beside the main thread.
    pub async fn beside(self: &Arc<App>, answer: impl FnOnce(&Arc<App>) -> Fallible<Reply> + Send + 'static) -> Reply {
        let app = self.clone();
        match tokio::task::spawn_blocking(move || answer(&app).map(Reply::pack)).await {
            Ok(Ok(reply)) => reply,
            Ok(Err(error)) => {
                complain(&error.to_string());
                Reply::error(StatusCode::SERVICE_UNAVAILABLE, "This is not available at the moment.")
            }
            Err(_) => Reply::error(StatusCode::INTERNAL_SERVER_ERROR, "This did not work."),
        }
    }

    pub async fn answer(self: &Arc<App>, from: IpAddr, request: Request<Incoming>) -> Reply {
        let path = request.uri().path().to_string();
        if let Some(name) = path.strip_prefix("/static/") {
            return match page::FILES.iter().find(|(known, ..)| *known == name) {
                Some((_, kind, content)) => Reply { keep: name.contains('/'), ..Reply::new(kind, Bytes::from_static(content)) },
                None => Reply::error(StatusCode::NOT_FOUND, "Not found"),
            };
        }
        self.follow_settings();
        if let Some(reply) = self.not_ready(&path) {
            return reply;
        }
        let query = Query::read(request.uri().query().unwrap_or(""));
        if path == "/api/settings" {
            let code = request.headers().get("X-Settings-Code").and_then(|code| code.to_str().ok()).unwrap_or("").to_string();
            let sent = match *request.method() {
                Method::POST => match Limited::new(request.into_body(), LARGEST_QUESTION).collect().await {
                    Ok(sent) => Some(sent.to_bytes()),
                    Err(_) => return Reply::error(StatusCode::PAYLOAD_TOO_LARGE, "This is too much."),
                },
                _ => None,
            };
            return api::settings(self, from, &code, sent).await;
        }
        if !matches!(*request.method(), Method::GET | Method::HEAD) {
            return Reply::error(StatusCode::METHOD_NOT_ALLOWED, "This is not possible here.");
        }
        match path.as_str() {
            "/" => Reply::packed("text/html; charset=utf-8", self.page().await),
            "/api/problems" => Reply::json(&self.problems()),
            "/api/live" => {
                let tasks = tokio::runtime::Handle::current();
                self.beside(move |app| Ok(api::live(app, &tasks))).await
            }
            "/api/aircraft-details" => api::details(self, query).await,
            "/api/aircraft" => self.beside(move |app| api::flights(app, &query)).await,
            "/api/airlines" => self.beside(move |app| api::airlines(app, &query)).await,
            "/api/coverage" => {
                self.range().await;
                self.beside(|app| api::coverage(app)).await
            }
            "/api/heatmap" => api::heatmap(self),
            "/api/tracks" => self.beside(|app| api::tracks(app)).await,
            "/api/film" => self.beside(move |app| api::film(app, &query)).await,
            "/api/stats" => self.beside(|app| api::stats(app)).await,
            "/api/station-status" => api::station(self).await,
            "/api/trends" => self.beside(|app| api::trends(app)).await,
            "/api/update" => Reply::json(&self.updates.show(&self.owner, &self.client).await),
            _ => {
                if let Some(id) = path.strip_prefix("/api/history/session/").and_then(|id| id.parse().ok()) {
                    return self.beside(move |app| api::replay(app, id)).await;
                }
                if let Some(icao) = path.strip_prefix("/api/track/") {
                    let icao = decoded(icao).trim().to_ascii_lowercase();
                    return self.beside(move |app| api::track(app, &icao)).await;
                }
                if let Some(code) = path.strip_prefix("/api/airlines/") {
                    return api::airline_name(self, decoded(code)).await;
                }
                Reply::error(StatusCode::NOT_FOUND, "Not found")
            }
        }
    }
}

/// Something went wrong that nobody can see on the page. One line in ten minutes is enough: the log wears the card.
fn complain(text: &str) {
    static LAST: Mutex<f64> = Mutex::new(f64::MIN);
    let mut last = lock(&LAST);
    if clock::steady() - *last > 600.0 {
        *last = clock::steady();
        eprintln!("The website could not answer: {text}");
    }
}

/// Work that may take long and must not slow down anything else.
pub fn helper(work: impl FnOnce() + Send + 'static) {
    let started = std::thread::Builder::new().name("helper".into()).spawn(move || {
        // SAFETY: this only changes the priority of the thread that asks.
        unsafe { libc::setpriority(libc::PRIO_PROCESS, 0, 10) };
        work();
    });
    if let Err(error) = started {
        eprintln!("No thread for the work in the background: {error}");
    }
}

fn read_range(app: &App, range: &mut Range, oldest: f64) -> Fallible<()> {
    let reader = app.reader()?;
    let mut query = reader.conn.prepare(&format!("SELECT {FLIGHT} FROM flight_sessions WHERE last_seen >= ?"))?;
    let mut rows = query.query([oldest])?;
    while let Some(row) = rows.next()? {
        let (flight, mut heard) = (Flight::read(row)?, 0);
        reader.outline(&flight, |point| range.add(point.moment(), point.place().0, point.place().1), |count| heard += count)?;
        range.count(flight.last_seen, heard);
    }
    Ok(())
}

/// Keep the heatmap and the film of yesterday ready, so that nobody has to wait for them.
pub async fn keep_heatmap(app: Arc<App>) {
    let mut wait = HEAT_FIRST;
    loop {
        let _ = tokio::time::timeout(Duration::from_secs_f64(wait), app.heat_wanted.notified()).await;
        let (began, (done, finished)) = (clock::steady(), tokio::sync::oneshot::channel());
        let one = app.clone();
        helper(move || {
            if let Err(error) = draw(&one) {
                complain(&error.to_string());
            }
            let _ = done.send(());
        });
        let _ = finished.await;
        wait = ((clock::steady() - began) * 200.0).clamp(HEAT_OFTEN, HEAT_RARELY);
    }
}

fn draw(app: &Arc<App>) -> Fallible<()> {
    let (settings, now) = (app.owner.get(), clock::now());
    let (key, Some(place)) = (settings.history_key(), settings.place) else { return Ok(()) };
    if settings.history {
        // The film of yesterday is the first one that visitors see.
        api::film_between(app, settings.midnight(now, -1) as i64, settings.midnight(now, 0) as i64)?;
    }
    let answer = if settings.history {
        heatmap::make(&app.reader()?, place, settings.oldest_flight(now).max(now - heatmap::DAYS * 86400.0))?
    } else {
        None
    };
    *lock(&app.heat) = (Some(key), answer.map(Bytes::from));
    Ok(())
}

/// Take a reading for the Trends every few minutes, for as long as the owner wants them.
pub async fn keep_trends(app: Arc<App>) {
    app.trends.load(&app.owner);
    app.trends.follow_settings(&app.owner);
    loop {
        let wait = if app.owner.get().trends { app.trends.wait() } else { f64::MAX };
        if wait > 0.0 {
            let _ = tokio::time::timeout(Duration::from_secs_f64(wait.min(1e6)), app.changed.notified()).await;
        } else {
            app.trends.take(&app.owner, &app.client).await;
        }
    }
}

/// Read the list of the receiver every second, right after it was written.
pub async fn listen(app: Arc<App>) {
    let (mut before, mut checked, mut heard, mut told) = (None, 0.0, clock::steady(), false);
    loop {
        if clock::steady() - checked > 5.0 {
            checked = clock::steady();
            app.follow_settings();
            // One line in the log when the receiver is silent, and one when it is back.
            let fresh = app.newest().list.fresh();
            if fresh {
                heard = checked;
            }
            if fresh == told && (fresh || checked - heard > 20.0) {
                println!("{}", if fresh { "The receiver is heard again." } else { settings::NO_DECODER });
                told = !fresh;
            }
        }
        let settings = app.owner.get();
        let (mut text, mut wait) = (None, 1.0);
        if receiver::is_web(&settings.source) {
            let began = clock::steady();
            text = receiver::read(&app.client, &settings.source, "aircraft.json").await;
            wait = 1.0 - (clock::steady() - began);
        } else {
            let file = std::path::Path::new(&settings.source).join("aircraft.json");
            let written = std::fs::metadata(&file).and_then(|about| about.modified()).ok();
            let age = written.and_then(|written| written.elapsed().ok()).map_or(0.0, |age| age.as_secs_f64());
            if written.is_some() && written != before {
                before = written;
                text = std::fs::read(&file).ok();
                wait = 1.05 - age;
            } else if written.is_some() && age < 5.0 {
                wait = 0.2; // a little late
            }
        }
        if let Some(text) = text {
            let (list, now) = (Snapshot::parse(text, settings.place), clock::now());
            if settings.place.is_some() {
                let mut sky = lock_sky(&app.sky);
                if sky.ready {
                    sky.hear(&list, now, &settings);
                }
            }
            *lock(&app.now) = Arc::new(Now { list, answer: OnceLock::new() });
        }
        tokio::time::sleep(Duration::from_secs_f64(wait.clamp(0.05, 1.0))).await;
    }
}

/// The answer as it goes over the network.
pub fn respond(reply: Reply, accepts_gzip: bool) -> Response<Full<Bytes>> {
    let reply = if accepts_gzip { reply.pack() } else { unpacked(reply) };
    let mut response = Response::builder()
        .status(reply.status)
        .header(header::CONTENT_TYPE, reply.kind)
        .header(header::CACHE_CONTROL, if reply.keep { "public, max-age=604800" } else { "no-store" })
        .header(header::VARY, "Accept-Encoding");
    if reply.packed {
        response = response.header(header::CONTENT_ENCODING, "gzip");
    }
    response.body(Full::new(reply.body)).unwrap_or_default()
}

/// For the rare program that does not understand compressed answers.
fn unpacked(mut reply: Reply) -> Reply {
    if reply.packed && reply.kind != "application/octet-stream" {
        let mut text = Vec::new();
        if std::io::Read::read_to_end(&mut flate2::read::GzDecoder::new(&reply.body[..]), &mut text).is_ok() {
            (reply.body, reply.packed) = (Bytes::from(text), false);
        }
    }
    reply
}

/// Open the website and answer everybody who asks.
pub async fn open(app: Arc<App>) {
    let settings = app.owner.get();
    if settings.code.is_empty() && settings.place.is_some() {
        // an update from a version without a Settings page
        let code = settings::Answers::from_iter([("code".to_string(), settings::new_code().into())]);
        if let Err(error) = app.owner.change(code) {
            eprintln!("settings: no code for the Settings page: {error}");
        }
    }
    for old in ["overhead-airports.tsv", "requests-today.json"] {
        let _ = std::fs::remove_file(app.owner.file(old)); // saved until 0.9.29, when other services were asked
    }
    let listener = listener(&app).await;
    serve(listener, move |from, request| {
        let app = app.clone();
        async move {
            let accepts = accepts_gzip(&request);
            respond(app.answer(from, request).await, accepts)
        }
    }).await;
}

pub fn accepts_gzip(request: &Request<Incoming>) -> bool {
    request.headers().get(header::ACCEPT_ENCODING).and_then(|how| how.to_str().ok()).is_some_and(|how| how.contains("gzip"))
}

/// The port of the website. When another program has it, it is tried again and again: the recording goes on meanwhile.
pub async fn listener(app: &App) -> TcpListener {
    let settings = app.owner.get();
    let host = if settings.home_network { Ipv4Addr::UNSPECIFIED } else { Ipv4Addr::LOCALHOST };
    let mut told = false;
    let listener = loop {
        match TcpListener::bind((host, settings.port)).await {
            Ok(listener) => break listener,
            Err(error) if !told => {
                eprintln!("The website cannot use port {}: {error}. My Sky tries again every 10 seconds.", settings.port);
                told = true;
            }
            Err(_) => {}
        }
        tokio::time::sleep(Duration::from_secs(10)).await;
    };
    println!("Open http://localhost:{}", settings.port);
    listener
}

/// Answer everybody who asks, for ever.
pub async fn serve<A: Future<Output = Response<Full<Bytes>>> + Send + 'static>(listener: TcpListener, answer: impl Fn(IpAddr, Request<Incoming>) -> A + Clone + Send + 'static) {
    let free = Arc::new(Semaphore::new(CONNECTIONS));
    loop {
        let Ok(place) = free.clone().acquire_owned().await else { return };
        let (stream, from) = match listener.accept().await {
            Ok(one) => one,
            Err(_) => {
                tokio::time::sleep(Duration::from_millis(200)).await; // too many open files, for example
                continue;
            }
        };
        let _ = stream.set_nodelay(true);
        let answer = answer.clone();
        tokio::spawn(async move {
            let _place = place;
            let answer = service_fn(move |request: Request<Incoming>| {
                let answer = answer(from.ip(), request);
                async move { Ok::<_, Infallible>(answer.await) }
            });
            let mut server = http1::Builder::new();
            server.timer(TokioTimer::new()).header_read_timeout(Duration::from_secs(60)).max_buf_size(32 * 1024);
            let mut connection = std::pin::pin!(server.serve_connection(TokioIo::new(stream), answer));
            // Nobody can hold a place for ever: after some minutes the browser has to come again.
            if tokio::time::timeout(Duration::from_secs(600), connection.as_mut()).await.is_err() {
                connection.as_mut().graceful_shutdown();
                let _ = tokio::time::timeout(Duration::from_secs(120), connection).await;
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn questions_are_read() {
        let query = Query::read("find=AUA%2C4ca+&sort=distance&empty&x=%zz&lat=5.5&total=12");
        assert_eq!((query.text("find"), query.text("sort"), query.get("empty"), query.get("x")), ("AUA,4ca", "distance", Some(""), Some("%zz")));
        assert_eq!((query.number("lat"), query.whole("total"), query.whole("lat"), query.get("none")), (Some(5.5), Some(12), None, None));
    }

    #[test]
    fn texts_are_packed_and_the_rest_is_not() {
        let long = Reply::new("text/css", vec![b'a'; 2000]).pack();
        assert!(long.packed && long.body.len() < 100);
        assert_eq!(unpacked(long).body.len(), 2000);
        assert!(!Reply::new("font/woff2", vec![b'a'; 2000]).pack().packed);
        assert!(!Reply::json(&json!([1, 2])).pack().packed);
    }
}
