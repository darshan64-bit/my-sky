//! Downloads the newest package from GitHub and installs it.

use crate::fetch::{Client, Trouble};
use crate::settings::{self, RELEASES};
use hyper::Method;
use std::fs::{self, File};
use std::io::Write;
use std::process::{Command, ExitCode};
use std::time::Duration;

const HELP: &str = "Downloads the newest My Sky package from GitHub and installs it.

  sudo my-sky-update           install a newer version, if there is one
  sudo my-sky-update --check   only show if there is one
  sudo my-sky-update --again   install the newest version again, to repair files";
const LARGEST: usize = 50 * 1024 * 1024;

fn output(command: &str, words: &[&str]) -> Option<String> {
    let done = Command::new(command).args(words).output().ok().filter(|done| done.status.success())?;
    Some(String::from_utf8_lossy(&done.stdout).trim().to_string())
}

/// The content of a file of a release. GitHub sends every download on to another address.
async fn download(client: &Client, mut address: String, mut take: impl FnMut(&[u8]) -> Result<(), Trouble>) -> Result<(), String> {
    for _ in 0..5 {
        let answer = client.request(Method::GET, &address, None, Duration::from_secs(15), &mut take).await.map_err(|error| error.to_string())?;
        match (answer.status.as_u16(), answer.headers.get("Location").and_then(|to| to.to_str().ok())) {
            (200, _) => return Ok(()),
            (301..=308, Some(next)) if next.starts_with("https://") => address = next.to_string(),
            (status, _) => return Err(format!("HTTP {status}")),
        }
    }
    Err("too many detours".into())
}

async fn upgrade(words: &[&str]) -> Result<(), String> {
    let (check, again) = (words.contains(&"--check"), words.contains(&"--again"));
    let have = output("dpkg-query", &["-W", "-f", "${Version}", "my-sky"]).ok_or("My Sky was not installed as a package.")?;
    let client = Client::default();
    // GitHub sends /releases/latest on to the page of the newest version.
    let newest = client.leads_to(&format!("{RELEASES}/latest")).await.map_err(|error| error.to_string())
        .and_then(|to| to.rsplit_once("/tag/v").map(|(_, version)| version.to_string()).filter(|version| version.contains('.') && version.split('.').all(|part| part.parse::<u32>().is_ok())).ok_or("unexpected version number".into()))
        .map_err(|error| format!("Could not ask GitHub for the newest version: {error}"))?;
    let newer = Command::new("dpkg").args(["--compare-versions", &newest, "gt", &have]).status().is_ok_and(|status| status.success());
    println!("Installed: {have}. Newest: {newest}.");
    if check {
        return Ok(());
    }
    if !newer && !(again && newest == have) {
        println!("Nothing to update.");
        return Ok(());
    }

    // In a new folder that only root can write to. apt reads the file as its own user.
    let folder = output("mktemp", &["-d", "/var/cache/my-sky-XXXXXX"]).ok_or("No folder for the download.")?;
    let result = fetch_and_install(&client, &folder, &newest).await;
    let _ = fs::remove_dir_all(&folder);
    result?;
    println!("\nMy Sky {newest} is installed. Your settings and history are kept.");
    Ok(())
}

/// A package, and the check that it is the one of the release.
async fn fetch(client: &Client, address: &str, package: &str) -> Result<(), String> {
    let wrong = |error: String| format!("The download did not work: {error}");
    let (mut size, mut file) = (0, File::create(package).map_err(|error| wrong(error.to_string()))?);
    download(client, address.to_string(), |piece| {
        size += piece.len();
        if size > LARGEST {
            return Err(Trouble("the file is too large".into()));
        }
        file.write_all(piece).map_err(|error| Trouble(error.to_string()))
    }).await.map_err(wrong)?;
    drop(file);
    let mut published = Vec::new();
    download(client, format!("{address}.sha256"), |piece| {
        published.extend_from_slice(&piece[..piece.len().min(1000)]);
        Ok(())
    }).await.map_err(wrong)?;
    let first = |text: &str| text.split_whitespace().next().filter(|sum| sum.len() == 64).map(str::to_string);
    let (expected, found) = (first(&String::from_utf8_lossy(&published)), output("sha256sum", &[package]).as_deref().and_then(first));
    if expected.is_none() || expected != found {
        return Err("The download does not match its published checksum. Nothing was installed.".into());
    }
    Ok(())
}

async fn fetch_and_install(client: &Client, folder: &str, newest: &str) -> Result<(), String> {
    let architecture = output("dpkg", &["--print-architecture"]).ok_or("dpkg does not say what kind of computer this is.")?;
    let package = format!("{folder}/my-sky.deb");
    fetch(client, &format!("{RELEASES}/download/v{newest}/my-sky-{architecture}.deb"), &package).await?;
    let inside = output("dpkg-deb", &["-f", &package, "Package", "Version"]).unwrap_or_default();
    if inside.split_whitespace().collect::<Vec<_>>() != ["Package:", "my-sky", "Version:", newest] {
        return Err("The download is damaged or incomplete. Nothing was installed.".into());
    }
    let open = Command::new("chmod").args(["755", folder]).status();
    let done = Command::new("apt-get").args(["install", "-y", "--no-install-recommends", "--reinstall", &package]).status();
    if open.is_ok_and(|status| status.success()) && done.is_ok_and(|status| status.success()) { Ok(()) } else { Err("The installation did not work. The messages above show why.".into()) }
}

/// Update, as the owner calls it.
pub fn main(words: &[&str]) -> ExitCode {
    // SAFETY: this only asks who runs the program.
    let user = unsafe { libc::geteuid() };
    let done = if words.iter().any(|word| !matches!(*word, "--check" | "--again")) {
        println!("{HELP}");
        return ExitCode::from(2);
    } else if settings::in_docker() {
        Err(format!("In Docker, please run: {}", settings::run_update()))
    } else if user != 0 && !words.contains(&"--check") {
        Err("Please run: sudo my-sky-update".into())
    } else {
        tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|error| error.to_string()).and_then(|runtime| runtime.block_on(upgrade(words)))
    };
    match done {
        Ok(()) => ExitCode::SUCCESS,
        Err(reason) => {
            eprintln!("{reason}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// With the last version in Python, which stays on GitHub. It needs the internet: cargo test -- --ignored
    #[test]
    #[ignore]
    fn a_real_release_arrives_complete() {
        tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(try_it());
    }

    async fn try_it() {
        let folder = std::env::temp_dir().join(format!("my-sky-fetch-{}", std::process::id()));
        fs::create_dir_all(&folder).unwrap();
        let (client, package) = (Client::default(), folder.join("my-sky.deb").to_string_lossy().to_string());
        let release = format!("{RELEASES}/download/v0.9.36");
        assert_eq!(fetch(&client, &format!("{release}/my-sky.deb"), &package).await, Ok(()));
        assert!(fs::read(&package).unwrap().starts_with(b"!<arch>\n"), "a Debian package");
        assert_eq!(fetch(&client, &format!("{release}/not-there.deb"), &package).await, Err("The download did not work: HTTP 404".into()));
        let newest = client.leads_to(&format!("{RELEASES}/latest")).await.ok().unwrap();
        assert!(newest.contains("/tag/v"), "{newest}");
        fs::remove_dir_all(folder).unwrap();
    }
}
