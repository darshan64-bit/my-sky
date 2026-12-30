//! Installs the package on a throwaway computer and checks that everything works.
//!
//! GitHub runs this before a version is published. Do not run it on a Pi that you use:
//! it creates made-up aircraft and removes My Sky with all its data at the end.
//!
//!     cargo build --locked --example install
//!     sudo target/debug/examples/install dist/my-sky-amd64.deb [LAST_IN_PYTHON.deb dist/my-sky.deb]
//!
//! With the two packages behind it, it also tests the change from Python: my-sky.deb is the one that those versions update with.

use serde_json::{json, Value};
use std::ffi::CString;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::{exit, Command, Output};
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use std::{env, fs, thread};

const DATA: &str = "/var/lib/my-sky";
const RECEIVER: &str = "/run/readsb";
const BEFORE: [&str; 2] = ["my-sky-web", "my-sky-collector"]; // of the versions in Python
const HOST: &str = "127.0.0.1:5000";
const GITHUB: &str = "127.0.0.1:8099"; // the made-up GitHub
const RELEASES: &str = "https://github.com/darshan64-bit/my-sky/releases";
const ANSWERS: [&str; 3] = ["51.50735, -0.12776", "Test Sky", ""];
const OPTIONS: [&str; 5] = ["history", "trends", "aircraft_lookups", "route_lookups", "place_names"];

/// The second aircraft no longer sends its callsign.
static QUIET: AtomicBool = AtomicBool::new(false);

fn check(passed: bool, what: impl AsRef<str>) {
    println!("{} {}", if passed { "PASS" } else { "FAIL" }, what.as_ref());
    if !passed {
        let _ = Command::new("journalctl").args(["-u", "my-sky", "-n", "30", "--no-pager"]).status();
        exit(1);
    }
}

/// For what has to work before anything can be checked.
fn need<T, E: std::fmt::Display>(result: Result<T, E>, what: &str) -> T {
    result.unwrap_or_else(|error| { check(false, format!("{what}: {error}")); unreachable!() })
}

fn wait(seconds: u64) { thread::sleep(Duration::from_secs(seconds)); }

fn now() -> f64 { SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |time| time.as_secs_f64()) }

fn text(bytes: &[u8]) -> String { String::from_utf8_lossy(bytes).into_owned() }

fn end_of(text: &str) -> &str {
    let from = text.char_indices().rev().nth(2999).map_or(0, |(at, _)| at);
    &text[from..]
}

fn try_run(command: &[&str]) -> Output {
    println!("$ {}", command.join(" "));
    let result = need(Command::new(command[0]).args(&command[1..]).output(), command[0]);
    println!("{} {}", end_of(&text(&result.stdout)), end_of(&text(&result.stderr)));
    result
}

/// Run a command that has to work, and return what it says.
fn run(command: &[&str]) -> String {
    let result = try_run(command);
    check(result.status.success(), format!("{} works", command[..command.len().min(2)].join(" ")));
    text(&result.stdout)
}

/// Run a program in a terminal of its own and type the answers. Returns if it went well, what it showed, and how many answers are left.
fn answer(command: &[&str], answers: &[&str]) -> (bool, String, usize) {
    let words: Vec<CString> = command.iter().map(|word| CString::new(*word).expect("a word without a zero")).collect();
    let mut list: Vec<_> = words.iter().map(|word| word.as_ptr()).collect();
    list.push(std::ptr::null());
    let mut terminal = -1;
    // SAFETY: everything that the child needs is made before the fork, and it does nothing but start the program.
    let child = unsafe {
        let child = libc::forkpty(&mut terminal, std::ptr::null_mut(), std::ptr::null_mut(), std::ptr::null_mut());
        if child == 0 {
            libc::execvp(list[0], list.as_ptr());
            libc::_exit(127);
        }
        child
    };
    if child < 0 { check(false, "a terminal opens"); }
    let (mut shown, mut seen, mut answers, began) = (Vec::new(), 0, answers.iter(), Instant::now());
    loop {
        if began.elapsed() > Duration::from_secs(900) {
            // SAFETY: the child is ours and still there.
            unsafe { libc::kill(child, libc::SIGKILL) };
            break;
        }
        let (mut ready, mut data) = (libc::pollfd { fd: terminal, events: libc::POLLIN, revents: 0 }, [0u8; 4096]);
        // SAFETY: one descriptor, and a buffer of the length that is given.
        let length = unsafe { if libc::poll(&mut ready, 1, 1000) > 0 { Some(libc::read(terminal, data.as_mut_ptr().cast(), data.len())) } else { None } };
        match length {
            Some(length) if length > 0 => shown.extend_from_slice(&data[..length as usize]),
            Some(_) => break, // the program has ended
            // It is silent and waits for an answer.
            None => if shown[seen..].trim_ascii_end().ends_with(b":") {
                if let Some(next) = answers.next() {
                    seen = shown.len();
                    let line = format!("{next}\n");
                    // SAFETY: the text lives longer than the call.
                    let written = unsafe { libc::write(terminal, line.as_ptr().cast(), line.len()) };
                    if written != line.len() as isize { check(false, "the answer is typed"); }
                }
            },
        }
    }
    let mut status = 0;
    // SAFETY: the child is ours, and nobody else waits for it.
    unsafe { libc::waitpid(child, &mut status, 0); libc::close(terminal); }
    let shown = text(&shown);
    println!("{}", shown.replace('\r', ""));
    (libc::WIFEXITED(status) && libc::WEXITSTATUS(status) == 0, shown, answers.len())
}

/// Two made-up aircraft that move, written the way readsb does it.
fn fake_receiver() {
    let (file, new) = (Path::new(RECEIVER).join("aircraft.json"), Path::new(RECEIVER).join("aircraft.json.new"));
    need(fs::create_dir_all(RECEIVER), "the folder of the receiver");
    for step in 1..=u32::MAX {
        let aircraft: Vec<Value> = [1, 2].into_iter().map(|n| json!({
            "hex": format!("40000{n}"), "flight": if n == 2 && QUIET.load(Relaxed) { String::new() } else { format!("TST{n}") },
            "lat": 51.6 + f64::from(step) * 0.001, "lon": -0.2 + f64::from(n) * 0.1,
            "alt_baro": 30000, "gs": 440.0, "track": 0.0, "rssi": -20.0, "seen": 0.1, "seen_pos": 0.1,
        })).collect();
        let said = json!({ "now": now(), "messages": step, "aircraft": aircraft }).to_string();
        need(fs::write(&new, said).and_then(|()| fs::rename(&new, &file)), "the made-up aircraft");
        wait(1);
    }
}

struct Reply { status: u16, head: String, body: String }

/// Ask the website. HTTP/1.0, so that an answer always ends with the connection.
fn ask(path: &str, code: Option<&str>, change: Option<&Value>) -> io::Result<Reply> {
    let bad = |what: &str| io::Error::new(io::ErrorKind::InvalidData, what.to_string());
    let mut site = TcpStream::connect(HOST)?;
    site.set_read_timeout(Some(Duration::from_secs(20)))?;
    let mut question = format!("{} {path} HTTP/1.0\r\nHost: {HOST}\r\n", if change.is_some() { "POST" } else { "GET" });
    if let Some(code) = code { question += &format!("X-Settings-Code: {code}\r\n"); }
    let body = change.map(Value::to_string).unwrap_or_default();
    if change.is_some() { question += &format!("Content-Type: application/json\r\nContent-Length: {}\r\n", body.len()); }
    site.write_all(format!("{question}\r\n{body}").as_bytes())?;
    let mut all = Vec::new();
    site.read_to_end(&mut all)?;
    let all = String::from_utf8(all).map_err(|_| bad("an answer that is not text"))?;
    let (head, body) = all.split_once("\r\n\r\n").ok_or_else(|| bad("an answer without an end of its head"))?;
    let status = head.split(' ').nth(1).and_then(|status| status.parse().ok()).ok_or_else(|| bad("an answer without a status"))?;
    let reply = Reply { status, head: head.into(), body: body.into() };
    match reply.header("content-length").map(|length| length.parse() == Ok(body.len())) {
        Some(false) => Err(bad("only a part of an answer")),
        _ => Ok(reply),
    }
}

impl Reply {
    fn header(&self, name: &str) -> Option<&str> {
        self.head.lines().skip(1).filter_map(|line| line.split_once(':')).find(|(one, _)| one.eq_ignore_ascii_case(name)).map(|(_, value)| value.trim())
    }
}

fn get(path: &str) -> String {
    let reply = need(ask(path, None, None), path);
    if reply.status != 200 { check(false, format!("{path} answers ({})", reply.status)); }
    reply.body
}

fn get_json(path: &str) -> Value { need(serde_json::from_str(&get(path)), path) }

/// Only the status of an address, also when it is an error.
fn status_of(path: &str) -> u16 { need(ask(path, None, None), path).status }

/// Read or change the settings like the Settings page does.
fn settings_page(code: &str, change: Option<Value>) -> (u16, Value) {
    let reply = need(ask("/api/settings", Some(code), change.as_ref()), "/api/settings");
    (reply.status, if reply.status == 200 { need(serde_json::from_str(&reply.body), "the settings") } else { Value::Null })
}

fn settings(code: &str) -> Value { settings_page(code, None).1 }

fn wait_for_site() -> String {
    for _ in 0..40 {
        match ask("/", None, None) {
            Ok(reply) if reply.status == 200 => return reply.body,
            _ => wait(1),
        }
    }
    check(false, "the website answers");
    unreachable!()
}

/// The number of positions in the database.
fn stored() -> i64 {
    let file = Path::new(DATA).join("flights.db");
    let count = rusqlite::Connection::open_with_flags(file, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)
        .and_then(|conn| conn.query_row("SELECT count(*) FROM positions", [], |row| row.get(0)));
    need(count, "the database")
}

/// The number of positions in the replay of each flight.
fn paths() -> Vec<usize> {
    let flights = get_json("/api/aircraft?limit=100");
    let Some(flights) = flights["items"].as_array() else { check(false, "a list of flights"); unreachable!() };
    flights.iter().map(|one| get_json(&format!("/api/history/session/{}", one["session_id"])).as_array().map_or(0, Vec::len)).collect()
}

fn least(of: &[usize]) -> usize { of.iter().copied().min().unwrap_or(0) }

fn active(name: &str) -> bool { Command::new("systemctl").args(["is-active", "--quiet", name]).status().is_ok_and(|status| status.success()) }

fn file(name: &str) -> String { need(fs::read_to_string(Path::new(DATA).join(name)), name) }

fn code_now() -> String {
    let all: Value = need(serde_json::from_str(&file("settings.json")), "settings.json");
    all["code"].as_str().unwrap_or_default().to_string()
}

fn first_line(command: &[&str]) -> String { text(&need(Command::new(command[0]).args(&command[1..]).output(), command[0]).stdout).trim().to_string() }

/// Answers the old updater the way GitHub does.
fn fake_github(package: &str, version: &str) {
    let (content, place) = (need(fs::read(package), package), format!("/releases/download/v{version}/my-sky.deb"));
    let sum = format!("{}  my-sky.deb\n", first_line(&["sha256sum", package]).split(' ').next().unwrap_or_default());
    let (page, sum_place) = (format!("/releases/tag/v{version}"), format!("{place}.sha256"));
    for caller in need(TcpListener::bind(GITHUB), "the made-up GitHub").incoming().flatten() {
        let mut lines = BufReader::new(&caller).lines().map_while(Result::ok);
        let path = lines.next().and_then(|line| line.split(' ').nth(1).map(String::from)).unwrap_or_default();
        lines.by_ref().take_while(|line| !line.is_empty()).for_each(drop);
        let (status, more, body): (_, _, &[u8]) = match path.as_str() {
            "/releases/latest" => ("302 Found", format!("Location: {page}\r\n"), b""),
            path if path == page => ("200 OK", String::new(), b"the page of a release"),
            path if path == place => ("200 OK", String::new(), &content),
            path if path == sum_place => ("200 OK", String::new(), sum.as_bytes()),
            _ => ("404 Not Found", String::new(), b""),
        };
        let mut caller = &caller;
        // The updater may hang up early. Then its own check fails, not this one.
        let _ = caller.write_all(format!("HTTP/1.0 {status}\r\n{more}Content-Length: {}\r\n\r\n", body.len()).as_bytes()).and_then(|()| caller.write_all(body));
    }
}

/// An update from the last version in Python, and the way back. The flights stay, and the owner has to do nothing.
fn change_from_python(old: &str, new: &str, package: &str) {
    println!("\n== change from Python");
    run(&["apt-get", "install", "-y", "--no-install-recommends", old]);
    check(answer(&["my-sky-setup"], &ANSWERS).0, "the version in Python is set up");
    wait_for_site();
    let code = code_now();
    check(settings_page(&code, Some(json!({ "history": true, "days": 7, "trends": true }))).1["history"] == true, "it keeps a history");
    wait(70);
    let before = paths();
    check(before.len() == 2 && least(&before) > 6, format!("it has two flights ({before:?})"));
    // The updater of the old version does it, with a GitHub on this computer.
    let (updater, version) = ("/usr/bin/my-sky-update", first_line(&["dpkg-deb", "-f", new, "Version"]));
    let (from, number) = (new.to_string(), version.clone());
    thread::spawn(move || fake_github(&from, &number));
    let script = need(fs::read_to_string(updater), updater);
    check(script.matches(RELEASES).count() == 1, "the address of the releases is in the old updater");
    need(fs::write(updater, script.replace(RELEASES, &format!("http://{GITHUB}/releases"))), updater);
    check(run(&["my-sky-update"]).contains(&format!("My Sky {version} is installed.")), "the old updater installs the new version");
    wait_for_site();
    check(active("my-sky") && !BEFORE.into_iter().any(active), "after the update one service runs, and the old ones do not");
    check(settings(&code)["days"] == 7, "the settings and the code are the same");
    wait(40);
    let after = paths();
    check(after.len() == 2 && least(&after) > least(&before) + 25, format!("the same flights go on, now with a position every second ({after:?})"));
    run(&["systemctl", "restart", "my-sky"]);
    wait_for_site();
    check(least(&paths()) >= least(&after), "also after a restart");
    let program = Path::new("/usr/bin/my-sky");
    check(program.is_symlink(), "this was the package that fits every computer");
    run(&["apt-get", "install", "-y", "--reinstall", package]);
    wait_for_site();
    check(!program.is_symlink() && !Path::new("/usr/lib/my-sky").exists(), "the one for this kind of computer takes its place");
    check(active("my-sky") && least(&paths()) >= least(&after), "and the same flights go on");
    run(&["apt-get", "install", "-y", "--allow-downgrades", old]);
    wait_for_site();
    wait(12);
    check(BEFORE.into_iter().all(active) && !active("my-sky"), "the way back: the old services run again");
    let back = paths();
    check(least(&back) >= least(&before), format!("the flights of the old version are all there ({back:?})"));
    run(&["apt-get", "purge", "-y", "my-sky"]);
    check(!Path::new(DATA).exists(), "gone");
}

fn main() {
    let given: Vec<String> = env::args().skip(1).map(|name| need(fs::canonicalize(&name), &name).display().to_string()).collect();
    // SAFETY: it only asks who we are.
    if unsafe { libc::geteuid() } != 0 || ![1, 3].contains(&given.len()) || Path::new(DATA).exists() {
        eprintln!("Only for a throwaway computer without My Sky, because it removes My Sky with all its data at the end:\n\n    sudo target/debug/examples/install my-sky-amd64.deb [LAST_IN_PYTHON.deb my-sky.deb]");
        exit(1);
    }
    let package = given[0].as_str();
    thread::spawn(fake_receiver);
    if let [_, old, new] = given.as_slice() { change_from_python(old, new, package); }

    run(&["apt-get", "install", "-y", "--no-install-recommends", package]);
    check(!active("my-sky"), "nothing starts before the setup");

    let (well, shown, left) = answer(&["my-sky-setup"], &ANSWERS);
    check(well && left == 0 && shown.contains("Done. My Sky is running."), "the setup finishes");
    check(active("my-sky"), "the service runs");
    let page = wait_for_site();
    let code = code_now();
    check(shown.contains("Link   http://") && shown.contains(":5000") && shown.contains(&format!("Code   {code}")), "it shows the link and the code");
    check(page.contains("const WELCOME = true"), "the first visit starts with the settings");
    let first = settings_page(&code, None);
    check(first.0 == 200 && OPTIONS.iter().all(|name| first.1[name] == false), "until then only the basics are on");
    check(get("/").contains("const WELCOME = true"), "also after somebody only looked at them");
    let all_on: Value = OPTIONS.iter().map(|name| (name.to_string(), Value::Bool(true))).collect::<serde_json::Map<_, _>>().into();
    check(settings_page(&code, Some(all_on)).1["history"] == true, "they can be turned on");
    let page = get("/");
    check(page.contains("const WELCOME = false") && page.contains("const HISTORY = true"), "then it starts with the map");
    check(page.contains("Test Sky"), "the page shows the station name");
    check(page.contains("51.50735") && page.contains("-0.12776"), "the station is exactly where it was entered");
    check(get("/api/live").contains("TST1"), "the live map has the aircraft");
    check(fs::metadata(DATA).is_ok_and(|about| about.permissions().mode() & 0o777 == 0o700), "only My Sky can read its data");
    let owner = first_line(&["ps", "-o", "user=", "-C", "my-sky"]);
    check(owner == "my-sky", format!("one program runs, and not as root ({owner:?})"));

    wait(45);
    let before = stored();
    check(before > 0, format!("positions are stored ({before} rows)"));
    let seconds = paths();
    check(seconds.len() == 2 && least(&seconds) > 30, format!("the replay has a position every second ({seconds:?})"));

    QUIET.store(true, Relaxed);
    wait(3);
    check(get("/api/live").contains("TST2"), "a callsign stays when the receiver drops it");
    run(&["systemctl", "restart", "my-sky"]);
    wait_for_site();
    check(get("/api/live").contains("TST2"), "also after a restart");
    let after = paths();
    check(after.len() == 2 && least(&after) + 3 >= least(&seconds), format!("a restart loses nothing, and the flights go on ({after:?})"));
    QUIET.store(false, Relaxed);

    let code = settings_checks(&code);

    println!("\n== in a browser");
    if let Some(browser) = env::var("BROWSER_PYTHON").ok().filter(|browser| !browser.is_empty()) {
        let result = try_run(&[&browser, concat!(env!("CARGO_MANIFEST_DIR"), "/tests/browser.py"), &format!("http://{HOST}"), &code]);
        check(result.status.success(), "the page works in Chrome");
    }

    println!("\n== update");
    check(settings_page(&code, Some(json!({ "history": true }))).1["history"] == true, "the history is on");
    run(&["apt-get", "install", "-y", "--reinstall", package]);
    wait_for_site();
    check(active("my-sky"), "the service runs after an update");
    check(paths().into_iter().max() >= after.into_iter().max(), "the history is kept");
    check(get("/").contains("Test Sky"), "the settings are kept");

    println!("\n== a damaged file");
    run(&["systemctl", "stop", "my-sky"]);
    need(fs::write("/usr/bin/my-sky", "damaged"), "damage it");
    run(&["apt-get", "install", "-y", "--reinstall", package]);
    check(wait_for_site().contains("Test Sky"), "installing again repairs it");

    println!("\n== removal");
    run(&["apt-get", "remove", "-y", "my-sky"]);
    check(!active("my-sky"), "the services are gone");
    check(Path::new(DATA).join("flights.db").exists(), "remove keeps the history");
    run(&["apt-get", "purge", "-y", "my-sky"]);
    check(!Path::new(DATA).exists(), "purge deletes the history");
    let left = need(fs::read_dir("/usr/bin"), "/usr/bin").flatten().any(|file| file.file_name().to_string_lossy().starts_with("my-sky"));
    check(!left && !Path::new("/usr/share/doc/my-sky").exists(), "no program files are left");
    println!("\nAll checks passed.");
}

/// Everything on the Settings page and in the terminal. Returns the code that counts at the end.
fn settings_checks(first: &str) -> String {
    println!("\n== settings page");
    let change = |code: &str, what: Value| settings_page(code, Some(what));
    check(settings_page("0000-000", None).0 == 403, "a wrong code is refused");
    check(settings(first)["name"] == "Test Sky", "the right code shows the settings");
    let page = get("/");
    check(page.contains("<code>sudo my-sky-setup location</code>") && !page.contains("MY_SKY"), "it names the commands of the installed program");
    check(change(first, json!({ "time_zone": "Asia/Kolkata" })).1["time_zone"] == "Asia/Kolkata", "the time zone can be changed");
    check(change(first, json!({ "history": false })).0 == 200, "the history can be switched off");
    check(get("/").contains("const HISTORY = false"), "the page follows at once");
    check(get_json("/api/stats")["tracked_today"] == 2, "without a history today's flights still count");
    // Chrome once showed old numbers when it brought a tab back.
    let fresh = |path| need(ask(path, None, None), path).header("cache-control") == Some("no-store");
    check(["/", "/api/stats", "/api/live", "/api/coverage"].into_iter().all(fresh), "browsers keep no old numbers");
    let range_km = get_json("/api/coverage")["max_range_km"].as_f64().unwrap_or(0.0);
    check(range_km > 0.0, "and the range is known");
    // The made-up aircraft fly on, and new positions may be saved between the two questions: then it is a little farther.
    let on_station = get_json("/api/station-status")["max_range_nm"].as_f64().unwrap_or(0.0) * 1.852;
    check(on_station - range_km > -1.0 && on_station - range_km < 8.0, format!("also on the Station page ({range_km}, {on_station:.1})"));
    let hours = get_json("/api/trends");
    check(hours["flights"]["today"].as_array().is_some_and(|hours| hours.iter().filter_map(Value::as_i64).sum::<i64>() == 2), "and the flights of each hour");
    check(change(first, json!({ "history": true, "days": 30 })).1["days"] == 30, "and on again, with 30 days");
    check(change(first, json!({ "days": 31 })).0 == 400, "but not with more");
    check(change(first, json!({ "show_station": false })).0 == 200 && get("/").contains(", SHOW_STATION = false;"), "the station on the map can be hidden");
    check(change(first, json!({ "show_station": true, "days": 7 })).0 == 200 && get("/").contains(", SHOW_STATION = true;"), "and shown again");
    let kept = Path::new(DATA).join("update-check.json");
    get("/api/update");
    check(settings(first)["update_reminder"] == false && !kept.exists(), "the update reminder is off, and nobody is asked");
    check(change(first, json!({ "update_reminder": true })).1["update_reminder"] == true, "it can be switched on");
    get("/api/update");
    let asked: Value = need(serde_json::from_str(&file("update-check.json")), "update-check.json");
    check(asked["until"].as_f64().is_some_and(|until| until > now() + 80000.0), "then GitHub is asked, and not again for days");
    check(change(first, json!({ "update_reminder": false })).1["update_reminder"] == false && !kept.exists(), "and off again, with nothing left");
    check(change(first, json!({ "code": "12345678" })).0 == 400, "a code that is easy to guess is refused");
    let own = "Kite 2026-sky";
    check(change(first, json!({ "code": own })).0 == 200 && settings_page("kite2026SKY", None).0 == 200, "the owner can choose a code");
    check(settings_page(first, None).0 == 403, "then the first one is refused");
    check(change(own, json!({ "trends": false })).1["trends"] == false && status_of("/api/trends") == 404, "Trends can be switched off");
    check(!Path::new(DATA).join("readings.json").exists(), "and nothing is saved for them");
    check(change(own, json!({ "trends": true })).1["trends"] == true && status_of("/api/trends") == 200, "and on again");
    let (well, shown, _) = answer(&["my-sky-setup", "code", "new"], &[]);
    let new = code_now();
    check(well && !new.is_empty() && shown.contains(&new) && new != own, "a new code can be made");
    let (well, shown, _) = answer(&["my-sky-setup"], &["17", "y", "99", "0", "0"]);
    check(well && shown.contains("Keep a history") && shown.contains("from 0 to 19"), "the terminal shows all settings");
    check(settings(&new)["update_reminder"] == true, "and changes them");
    change(&new, json!({ "update_reminder": false }));
    check(settings_page(own, None).0 == 403 && settings_page(&new, None).0 == 200, "only the new code works");
    new
}
