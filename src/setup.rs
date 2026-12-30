//! Asks for the three things that My Sky cannot know, and starts the website. The rest is on its Settings page.

use crate::fetch::Client;
use crate::geo::distance_km;
use crate::settings::{self, Answers, Owner, Settings, ASKED_FIRST, MOST_DAYS, SWITCHES, UPDATE_SWITCH};
use crate::{api, clock, receiver};
use serde_json::{json, Value};
use std::io::{self, BufRead, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpListener, UdpSocket};
use std::process::{Command, ExitCode};
use std::time::Duration;

const HELP: &str = "The first time it asks three questions and starts My Sky. After that it shows all settings.

  sudo my-sky-setup             all settings, to look at and to change
  sudo my-sky-setup keys        keys for the map, sharper ground in 3D and weather
  sudo my-sky-setup location    place of the antenna
  sudo my-sky-setup network     phones and computers at home, or only this Pi
  sudo my-sky-setup receiver    where the aircraft data comes from
  sudo my-sky-setup timezone    time zone
  sudo my-sky-setup code        show the code for the Settings page
  sudo my-sky-setup code new    make a new code";
const DOCKER_HELP: &str = "For Docker, the location and the receiver are in compose.yml. Change them there, then run: docker compose up -d
All other settings:             docker exec -it my-sky my-sky-setup
The code for the Settings page: docker exec my-sky my-sky-setup code";
const SERVICE: &str = "my-sky";
/// Where receivers usually keep their files, in the order they are tried.
const RECEIVERS: [(&str, &str); 3] = [("readsb", "/run/readsb"), ("dump1090-fa", "/run/dump1090-fa"), ("ultrafeeder", "http://127.0.0.1:8080/data/")];
const GLINT: &str = "https://github.com/darshan64-bit/glint";

/// The reason why the setup ends, for the owner to read.
pub struct Stop(pub String);

impl<T: std::fmt::Display> From<T> for Stop {
    fn from(reason: T) -> Stop {
        Stop(reason.to_string())
    }
}

type Step<T> = Result<T, Stop>;

/// Ask until the answer is usable. Enter keeps the old answer.
fn ask<T>(question: &str, old: &str, check: impl Fn(&str) -> Result<T, String>) -> Step<T> {
    let hint = if old.is_empty() { String::new() } else { format!(" [{old}]") };
    loop {
        print!("{question}{hint}: ");
        io::stdout().flush()?;
        let mut answer = String::new();
        if io::stdin().lock().read_line(&mut answer)? == 0 {
            return Err(Stop(format!("Stopped. Run this again when you are ready: {}", settings::run_setup())));
        }
        let answer = answer.trim();
        match check(if answer.is_empty() { old } else { answer }) {
            Ok(good) => return Ok(good),
            Err(problem) => println!("  {problem}"),
        }
    }
}

// ---------- Checks of the answers ----------

/// Two numbers with a comma, like 51.5074, -0.1278.
pub fn location(text: &str) -> Result<(f64, f64), String> {
    let numbers: Vec<f64> = text.split(|c: char| !(c.is_ascii_digit() || matches!(c, '.' | '-'))).filter(|part| !part.is_empty()).filter_map(|part| part.parse().ok()).collect();
    let strange = text.contains(['°', '\'', '"']) || text.chars().any(|c| "nsew".contains(c.to_ascii_lowercase()));
    match numbers[..] {
        [lat, lon] if !strange => {
            if settings::valid_location(lat, lon) { Ok((lat, lon)) } else { Err("This place does not exist. Latitude comes first, then longitude.".into()) }
        }
        _ => Err("Please enter two numbers with a comma, like 51.5074, -0.1278. South and west are negative.".into()),
    }
}

/// A folder or a web address of the receiver's files, without aircraft.json.
pub fn tidy_source(text: &str) -> String {
    let text = text.trim();
    let text = text.strip_suffix("aircraft.json").unwrap_or(text).trim_end_matches('/');
    if receiver::is_web(text) { format!("{text}/") } else if text.is_empty() { "/".into() } else { text.into() }
}

fn yes_no(text: &str) -> Result<bool, String> {
    match text.to_ascii_lowercase().as_str() {
        "y" | "yes" => Ok(true),
        "n" | "no" => Ok(false),
        _ => Err("Please type y or n.".into()),
    }
}

/// True when fresh aircraft data can be read there.
pub async fn has_data(client: &Client, source: &str) -> bool {
    let list = receiver::read_object(client, source, "aircraft.json").await;
    settings::number(list.get("now")).is_some_and(|now| clock::now() - now < 120.0)
}

/// The place that is saved if it still works, else the first one with data. Says what was found.
async fn find_receiver(client: &Client, old: &str) -> String {
    let saved = (!old.is_empty()).then_some(("your receiver", old));
    for (name, source) in saved.into_iter().chain(RECEIVERS) {
        if !has_data(client, source).await {
            continue;
        }
        if receiver::decoder_name(&receiver::read_object(client, source, "receiver.json").await) == "Glint" {
            println!("  Found Glint at {source}.");
            if source == "/run/readsb" {
                println!("  The folder is called readsb, and that is right: Glint uses this name so that other\n  programs work with it too.");
            }
        } else {
            println!("  Found {name} at {source}.");
        }
        return source.into();
    }
    println!("  No decoder is running here yet. If yours is on another computer or in Docker, type its folder\n  or web address. If you have none, press Enter and install one later, for example Glint:\n  {GLINT}");
    if old.is_empty() { "/run/readsb".into() } else { old.into() }
}

// ---------- Guesses ----------

/// Time zone of this computer, or nothing if it was never set.
fn system_zone() -> Option<String> {
    let link = std::fs::canonicalize("/etc/localtime").ok()?;
    let name = link.to_str()?.split_once("/zoneinfo/")?.1.to_string();
    (!matches!(name.as_str(), "UTC" | "Etc/UTC" | "Universal" | "GMT" | "Etc/GMT")).then_some(name)
}

/// A place in the list of time zones, like +5130-00007.
fn zone_place(text: &str) -> Option<(f64, f64)> {
    let split = text[1..].find(['+', '-'])? + 1;
    let degrees = |text: &str| -> Option<f64> {
        let digits = &text[1..];
        let whole = if matches!(digits.len(), 4 | 6) { 2 } else { 3 };
        let value = digits.get(..whole)?.parse::<f64>().ok()? + digits.get(whole..whole + 2)?.parse::<f64>().ok()? / 60.0;
        Some(if text.starts_with('-') { -value } else { value })
    };
    Some((degrees(&text[..split])?, degrees(&text[split..])?))
}

/// The saved time zone or the computer's own if it fits the place, else the nearest one. Never asks.
pub fn find_zone(lat: f64, lon: f64, saved: &str) -> String {
    let table = std::fs::read_to_string("/usr/share/zoneinfo/zone1970.tab").unwrap_or_default();
    let nearest = table
        .lines()
        .filter(|line| !line.starts_with('#'))
        .filter_map(|line| {
            let mut columns = line.split('\t').skip(1);
            let ((a, b), name) = (zone_place(columns.next()?)?, columns.next()?.trim());
            Some((distance_km(lat, lon, a, b), name.to_string()))
        })
        .min_by(|one, other| one.0.total_cmp(&other.0))
        .map_or("UTC".to_string(), |(_, name)| name);
    let hours = |name: &str| clock::zone(name).map(|zone| clock::offset(&zone));
    let same = |one: &str| hours(one).is_some() && hours(one) == hours(&nearest);
    let own = if saved.is_empty() { system_zone() } else { Some(saved.to_string()) };
    let found = own.filter(|own| same(own)).unwrap_or(nearest);
    println!("  Time zone: {found}");
    found
}

/// Address of this computer on the home network, or None without a network.
fn lan_ip() -> Option<Ipv4Addr> {
    let test = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0)).ok()?;
    test.connect((Ipv4Addr::new(192, 0, 2, 1), 9)).ok()?; // sends nothing, only finds the own address
    match test.local_addr().ok()? {
        SocketAddr::V4(own) => Some(*own.ip()),
        SocketAddr::V6(_) => None,
    }
}

/// The first port from 5000 on that no other program uses.
fn free_port() -> Step<u16> {
    let addresses: Vec<Ipv4Addr> = [Some(Ipv4Addr::LOCALHOST), lan_ip()].into_iter().flatten().collect();
    (5000..5050).find(|&port| addresses.iter().all(|&address| TcpListener::bind((address, port)).is_ok())).ok_or_else(|| "No free port was found between 5000 and 5049.".into())
}

// ---------- Questions ----------

/// True when the antenna really moved, not only the last digits.
pub fn moved_far(old: &Answers, lat: f64, lon: f64) -> bool {
    settings::location_in(old).is_some_and(|(a, b)| distance_km(a, b, lat, lon) > 1.0)
}

/// Place of the antenna and its time zone.
fn ask_location(owner: &Owner, old: &Answers) -> Step<Answers> {
    let before = settings::location_in(old).map(|(lat, lon)| format!("{lat}, {lon}")).unwrap_or_default();
    println!("  Two numbers, like 51.5074, -0.1278. Google Maps shows them when you press long on your roof,\n  or right-click it. Everyone who can open the website sees your station there. You can hide\n  the mark later, on the Settings page.\n");
    let (lat, lon) = ask("Latitude, longitude", &before, location)?;
    let mut answers = Answers::from_iter([("latitude".into(), lat.into()), ("longitude".into(), lon.into())]);
    let zone = old.get("time_zone").and_then(Value::as_str).unwrap_or("");
    if before == format!("{lat}, {lon}") && !zone.is_empty() {
        return Ok(answers);
    }
    answers.insert("time_zone".into(), find_zone(lat, lon, zone).into());
    let _ = std::fs::remove_file(owner.places()); // the town names of the old place
    if moved_far(old, lat, lon) {
        println!("  The antenna moved, so the records start again.");
        answers.insert("records_reset".into(), clock::now().into());
    }
    Ok(answers)
}

async fn ask_receiver(client: &Client, old: &Answers) -> Step<Answers> {
    let found = find_receiver(client, old.get("source").and_then(Value::as_str).unwrap_or("")).await;
    let source = ask("Press Enter to use it, or type a folder or web address", &found, |text| {
        let source = tidy_source(text);
        if source.starts_with('/') || receiver::is_web(&source) { Ok(source) } else { Err("Please enter a folder like /run/readsb or an address like http://127.0.0.1:8080/data/".into()) }
    })?;
    if !has_data(client, &source).await {
        println!("  No aircraft data there right now. The website shows a message until it arrives.");
    }
    Ok(Answers::from_iter([("source".into(), source.into())]))
}

fn ask_network(old: &Answers) -> Step<Answers> {
    println!("  y = on your phones and computers at home.\n  n = only on this Pi, with its own screen and keyboard.\n");
    let before = if old.get("home_network") == Some(&Value::Bool(true)) { "y" } else { "n" };
    Ok(Answers::from_iter([("home_network".into(), ask("Open from phones and computers at home? y or n", before, yes_no)?.into())]))
}

fn show_code(code: &str) {
    let again = settings::run_setup();
    println!("\nYour code for the Settings page: {code}\n\n  To see it again:   {again} code\n  To make a new one: {again} code new\n");
}

/// The answers of a new installation. Only the live map, until the owner has seen the Settings page and saved it: nothing is
/// kept or looked up before.
pub fn first_answers() -> Answers {
    let mut answers: Answers = ASKED_FIRST.iter().map(|name| (name.to_string(), Value::Bool(false))).collect();
    answers.extend([("welcome".into(), true.into()), ("home_network".into(), true.into()), ("code".into(), settings::new_code().into())]);
    answers
}

// ---------- All settings ----------

/// The same four groups as on the Settings page: the first word of a new group, the name of the setting, and what it is.
const MENU: [(&str, &str, &str); 19] = [
    ("Station", "name", "Name"),
    ("", "location", "Place of the antenna"),
    ("", "time_zone", "Time zone"),
    ("", "show_station", "Station on the map"),
    ("", "code", "Code for the Settings page"),
    ("Map and weather", "map_key", "CARTO key, a cleaner map"),
    ("", "esri_key", "Esri key, sharper ground in 3D"),
    ("", "openweather_key", "OpenWeather key, more weather"),
    ("", "weather", "Weather"),
    ("", "place_names", "Town names in 3D"),
    ("Flights", "history", "Keep a history"),
    ("", "days", "Days to keep"),
    ("", "trends", "Trends"),
    ("", "aircraft_lookups", "Aircraft types"),
    ("", "route_lookups", "Routes"),
    ("", "reset_records", "Start the records again"),
    ("System", "update_reminder", "Update reminder"),
    ("", "network", "Open from your home network"),
    ("", "receiver", "Where the aircraft data is"),
];
const KEYS: [&str; 3] = ["map_key", "esri_key", "openweather_key"];

fn is_switch(name: &str) -> bool {
    SWITCHES.contains(&name) || name == UPDATE_SWITCH
}

/// How a setting is now. A key is never shown.
fn present(name: &str, settings: &Settings) -> String {
    let on = |on: bool| if on { "on" } else { "off" }.to_string();
    let key = |key: &str| if key.is_empty() { "none" } else { "saved" }.to_string();
    match name {
        "name" => settings.name.clone(),
        "location" => settings.place.map(|(lat, lon)| format!("{lat}, {lon}")).unwrap_or_default(),
        "time_zone" => settings.zone_name.clone(),
        "code" => settings.code.clone(),
        "map_key" => key(&settings.map_key),
        "esri_key" => key(&settings.esri_key),
        "openweather_key" => key(&settings.openweather_key),
        "days" => settings.history_days.to_string(),
        "receiver" => settings.source.clone(),
        "network" => on(settings.home_network),
        "show_station" => on(settings.show_station),
        "weather" => on(settings.weather),
        "place_names" => on(settings.place_names),
        "history" => on(settings.history),
        "trends" => on(settings.trends),
        "aircraft_lookups" => on(settings.aircraft_lookups),
        "route_lookups" => on(settings.route_lookups),
        "update_reminder" => on(settings.update_reminder),
        _ => String::new(),
    }
}

/// Ask without showing what is typed, like for a password.
fn unseen<T>(ask: impl FnOnce() -> T) -> T {
    let mut before = std::mem::MaybeUninit::<libc::termios>::uninit();
    // SAFETY: the structure is only used when the call has filled it in. 0 is the input of this program.
    let before = unsafe {
        if libc::tcgetattr(0, before.as_mut_ptr()) != 0 {
            return ask(); // the answers do not come from a keyboard
        }
        before.assume_init()
    };
    let mut quiet = before;
    quiet.c_lflag &= !libc::ECHO;
    // SAFETY: both structures are complete, and the old one is put back.
    unsafe { libc::tcsetattr(0, libc::TCSANOW, &quiet) };
    let answer = ask();
    unsafe { libc::tcsetattr(0, libc::TCSANOW, &before) };
    println!();
    answer
}

/// Ask for one setting and save it. The checks are the ones of the Settings page.
async fn change_one(owner: &Owner, client: &Client, name: &str, title: &str) -> Step<()> {
    let (old, before) = (owner.saved(), owner.get());
    let mut answers = match name {
        "location" | "receiver" | "network" if settings::in_docker() => {
            println!("  For Docker this is in compose.yml. Change it there, then run: docker compose up -d");
            return Ok(());
        }
        "location" => ask_location(owner, &old)?,
        "receiver" => ask_receiver(client, &old).await?,
        "network" => ask_network(&old)?,
        "reset_records" => {
            if !ask("Delete all records and start again? y or n", "n", yes_no)? {
                return Ok(());
            }
            Answers::from_iter([("records_reset".into(), clock::now().into())])
        }
        _ => {
            let now = present(name, &before);
            let value: Value = if KEYS.contains(&name) {
                println!("  {title}. Paste it and press Enter, it stays invisible. Enter alone changes nothing, a single - removes the key.");
                match unseen(|| ask("Key", "", |text| Ok(text.to_string())))?.as_str() {
                    "" => return Ok(()),
                    "-" => "".into(),
                    key => key.into(),
                }
            } else if is_switch(name) {
                ask(&format!("{title}? y or n"), if now == "on" { "y" } else { "n" }, yes_no)?.into()
            } else if name == "days" {
                ask(&format!("{title}, 1 to {MOST_DAYS}"), &now, |text| text.parse::<i64>().map_err(|_| "Please type a number.".into()))?.into()
            } else {
                ask(title, &now, |text| Ok(text.to_string()))?.into()
            };
            let (mut remarks, mut works) = (Vec::new(), Vec::new());
            match api::checked(client, name, &value, &mut remarks, &mut works).await {
                Ok(value) => {
                    works.iter().for_each(|service| println!("  The {service} key works."));
                    remarks.iter().for_each(|remark| println!("  {remark}"));
                    if name == "esri_key" && value != "" {
                        println!("  Only a browser can try this key: open an aircraft in 3D. If it works, the button at the top says Esri.");
                    }
                    Answers::from_iter([(name.to_string(), value)])
                }
                Err(problem) => {
                    println!("  {problem}");
                    return Ok(());
                }
            }
        }
    };
    let mut all = old;
    all.extend(answers.clone());
    let days = |settings: &Settings| if settings.history { settings.history_days } else { 0 };
    if days(&Settings::from(&all)) < days(&before) && !ask("  This deletes older flights for good. Go on? y or n", "n", yes_no)? {
        return Ok(());
    }
    if before.welcome && ASKED_FIRST.contains(&name) {
        answers.insert("welcome".into(), false.into()); // the owner chooses here what is on, not on the first visit of the website
    }
    owner.change(answers)?;
    println!("  Saved.");
    Ok(())
}

async fn menu(owner: &Owner, client: &Client) -> Step<()> {
    loop {
        owner.refresh();
        let now = owner.get();
        println!("\n\nThe settings of My Sky");
        for (number, (group, name, title)) in (1..).zip(MENU) {
            if !group.is_empty() {
                println!("\n{group}");
            }
            println!(" {number:>3}  {title:<32}{}", present(name, &now));
        }
        let wrong = || format!("Please type a number from 0 to {}.", MENU.len());
        match ask("\nWhich one do you want to change? 0 ends this", "0", |text| text.parse().ok().filter(|number| *number <= MENU.len()).ok_or_else(wrong))? {
            0 => return Ok(()),
            number => {
                let (_, name, title) = MENU[number - 1];
                println!();
                change_one(owner, client, name, title).await?;
            }
        }
    }
}

/// All questions, or one of them.
async fn questions(owner: &Owner, what: &[&str]) -> Step<()> {
    let (client, old) = (Client::default(), owner.saved());
    if !what.is_empty() && settings::location_in(&old).is_none() {
        return Err(Stop(format!("Please run the whole setup first: {}", settings::run_setup())));
    }
    match what {
        ["keys"] => {
            for (_, name, title) in MENU.iter().filter(|(_, name, _)| KEYS.contains(name)) {
                change_one(owner, &client, name, title).await?;
            }
        }
        [] if settings::in_docker() || settings::location_in(&old).is_some() && old.contains_key("code") => menu(owner, &client).await?,
        [] => {
            println!("\nMy Sky setup: three questions. Press Enter to take the answer in [brackets].\n\n1 of 3   Where is your antenna?\n");
            let mut answers = ask_location(owner, &old)?;
            println!("\n2 of 3   What is your station called?\n");
            let name = old.get("name").and_then(Value::as_str).unwrap_or("My Sky");
            answers.insert("name".into(), ask("Name", name, |text| settings::tidy_name(text).map_err(String::from))?.into());
            println!("\n3 of 3   Which decoder receives the aircraft?\n");
            answers.append(&mut ask_receiver(&client, &old).await?);
            if old.is_empty() {
                answers.append(&mut first_answers());
                answers.insert("port".into(), free_port()?.into());
            } else if old.get("code").and_then(Value::as_str).is_none_or(str::is_empty) {
                answers.insert("code".into(), settings::new_code().into());
            }
            owner.change(answers)?;
            println!("\nSaved. Starting the website…");
        }
        ["code", new @ ..] => {
            let mut code = Settings::from(&old).code;
            if !new.is_empty() || code.is_empty() {
                code = settings::new_code();
                owner.change(Answers::from_iter([("code".into(), code.clone().into())]))?;
            }
            show_code(&code);
        }
        [one, ..] => {
            let answers = match *one {
                "location" => ask_location(owner, &old)?,
                "network" => ask_network(&old)?,
                "receiver" => ask_receiver(&client, &old).await?,
                _ => {
                    let zone = Settings::from(&old).zone_name;
                    Answers::from_iter([("time_zone".into(), ask("Time zone", &zone, |text| settings::tidy_zone(text).map_err(String::from))?.into())])
                }
            };
            owner.change(answers)?;
            println!("\nSaved.");
        }
    }
    Ok(())
}

/// Messages of the website once it answers, or None if it does not.
pub async fn running(port: u16, tries: u32) -> Option<Vec<String>> {
    let client = Client::default();
    for again in 0..tries {
        if again > 0 {
            tokio::time::sleep(Duration::from_secs(1)).await;
        }
        if let Ok((200, text)) = client.fetch(&format!("http://127.0.0.1:{port}/api/problems"), None, Duration::from_secs(5), 100_000).await {
            return serde_json::from_slice(&text).ok();
        }
    }
    None
}

/// Wait for the website, print its address and how to go on there.
async fn show_result(settings: &Settings) -> Step<()> {
    tokio::time::sleep(Duration::from_secs(1)).await;
    let Some(problems) = running(settings.port, 30).await else {
        return Err(Stop(format!("The website did not start. This shows why: sudo journalctl -u {SERVICE} -n 20")));
    };
    problems.iter().for_each(|problem| println!("\n{problem}"));
    let ip = lan_ip().filter(|_| settings.home_network);
    let place = if ip.is_some() { "on your phone or computer at home" } else { "in a browser on this Pi" };
    println!("\n\nDone. My Sky is running.\n");
    if settings.welcome {
        println!("One last step: open this link {place}, and enter the code there.\n");
    } else {
        println!("Open it {place}. The code is for the Settings page.\n");
    }
    println!("    Link   http://{}:{}\n    Code   {}\n", ip.map_or("localhost".into(), |ip| ip.to_string()), settings.port, settings.code);
    if settings.welcome {
        println!("There you turn on what you like: the history, the heatmap, aircraft types, routes. Until then\nMy Sky shows only the live map.\n");
    }
    println!("To see the code again, run: {} code\n", settings::run_setup());
    if !settings.home_network {
        println!("Phones and computers cannot open it. To allow them, run: {} network\n", settings::run_setup());
    }
    Ok(())
}

fn command(name: &str, words: &[&str]) -> Step<()> {
    let good = Command::new(name).args(words).status().is_ok_and(|status| status.success());
    if good { Ok(()) } else { Err(Stop(format!("This command did not work: {name} {}", words.join(" ")))) }
}

/// What root does: the questions and the website run as the user my-sky, not as root.
fn as_root(what: &[&str]) -> Step<()> {
    let myself = std::env::current_exe()?;
    let ask = |what: &[&str]| -> Step<()> {
        let asked = Command::new("runuser").args(["-u", "my-sky", "--"]).arg(&myself).arg("setup").args(what).status();
        // What is wrong was said already.
        if asked.is_ok_and(|status| status.success()) { Ok(()) } else { Err(Stop(String::new())) }
    };
    std::env::set_current_dir("/")?;
    ask(what)?;
    if what.first() == Some(&"code") {
        return Ok(()); // the website notices a new code by itself
    }
    command("systemctl", &["enable", "--quiet", SERVICE])?;
    command("systemctl", &["restart", SERVICE])?;
    ask(&["--result"])
}

/// Setup, as the user or the package calls it.
pub fn main(what: &[&str]) -> ExitCode {
    let done = match what {
        [] | ["location" | "network" | "receiver" | "timezone" | "code" | "keys"] | ["code", "new"] | ["--result"] => run(what),
        _ => {
            println!("{}", if settings::in_docker() { DOCKER_HELP } else { HELP });
            return ExitCode::from(2);
        }
    };
    match done {
        Ok(()) => ExitCode::SUCCESS,
        Err(Stop(reason)) => {
            if !reason.is_empty() {
                eprintln!("\n{reason}");
            }
            ExitCode::FAILURE
        }
    }
}

fn run(what: &[&str]) -> Step<()> {
    if settings::in_docker() && !matches!(what, [] | ["code" | "keys", ..]) {
        return Err(Stop(DOCKER_HELP.into()));
    }
    // SAFETY: this only asks who runs the program.
    let user = unsafe { libc::geteuid() };
    let owner = Owner::usual();
    let own = std::env::var_os("MY_SKY_DATA").is_some();
    if user == 0 && !own {
        return as_root(what);
    }
    if std::fs::read_dir(&owner.folder).is_err() && !own {
        return Err(Stop(format!("Please run: sudo my-sky-setup {}", what.join(" "))));
    }
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    if what == ["--result"] {
        return runtime.block_on(show_result(&owner.get()));
    }
    runtime.block_on(questions(&owner, what))
}

// ---------- Docker ----------

/// The first of these variables that is set.
fn variable(names: &[&str]) -> String {
    names.iter().filter_map(|name| std::env::var(name).ok()).map(|value| value.trim().to_string()).find(|value| !value.is_empty()).unwrap_or_default()
}

/// Write the answers of compose.yml into the settings, before the program starts.
///
/// It understands the names that ultrafeeder uses, so both can share one .env file. What is set in compose.yml always counts.
/// Everything else is on the Settings page.
pub fn prepare_docker() -> Step<()> {
    let owner = Owner::usual();
    let (old, test) = (owner.saved(), owner.file(".test"));
    if let Err(error) = owner.write(&test, b"").and_then(|_| std::fs::remove_file(&test)) {
        return Err(Stop(format!("My Sky cannot save in {}: {error}\nPlease use a volume, as in the example compose.yml. A folder must belong to the user 990.", owner.folder.display())));
    }
    let (lat, lon) = (variable(&["LAT", "FEEDER_LAT", "READSB_LAT"]), variable(&["LONG", "LON", "FEEDER_LONG", "READSB_LON"]));
    let mut answers = Answers::new();
    let place = if !lat.is_empty() || !lon.is_empty() {
        let (lat, lon) = location(&format!("{lat}, {lon}")).map_err(|problem| Stop(format!("The location in compose.yml is not right. {problem}")))?;
        if settings::location_in(&old) != Some((lat, lon)) {
            answers.extend([("latitude".into(), lat.into()), ("longitude".into(), lon.into())]);
            let _ = std::fs::remove_file(owner.places()); // the town names of the old place
            if moved_far(&old, lat, lon) {
                answers.insert("records_reset".into(), clock::now().into());
            }
        }
        (lat, lon)
    } else {
        settings::location_in(&old).ok_or("Where is your antenna? Please set FEEDER_LAT and FEEDER_LONG in compose.yml, like in your ultrafeeder.")?
    };
    let zone = variable(&["TZ", "FEEDER_TZ"]);
    if !zone.is_empty() && zone != "UTC" {
        answers.insert("time_zone".into(), settings::tidy_zone(&zone).map_err(|problem| Stop(format!("The time zone in compose.yml is not right. {problem}")))?.into());
    } else if old.get("time_zone").and_then(Value::as_str).is_none_or(str::is_empty) {
        answers.insert("time_zone".into(), find_zone(place.0, place.1, "").into());
    }
    // In the network of the containers, ultrafeeder is called by its name.
    let saved = old.get("source").and_then(Value::as_str).unwrap_or("http://ultrafeeder/data/").to_string();
    let source = Some(variable(&["MY_SKY_SOURCE"])).filter(|source| !source.is_empty()).unwrap_or(saved);
    answers.insert("source".into(), tidy_source(&source).into());
    if old.is_empty() {
        let name = Some(variable(&["MY_SKY_NAME"])).filter(|name| !name.is_empty()).unwrap_or("My Sky".into());
        answers.insert("name".into(), settings::tidy_name(&name).map_err(|problem| Stop(format!("The name in compose.yml is not right. {problem}")))?.into());
        answers.append(&mut first_answers());
    }
    // In the container the website is always at port 5000. Which port the computer shows is in compose.yml.
    answers.extend([("home_network".into(), true.into()), ("port".into(), json!(5000))]);
    if answers.iter().any(|(name, value)| old.get(name) != Some(value)) {
        owner.change(answers)?;
    }
    println!("My Sky is starting. Code for the Settings page: {}", Settings::from(&owner.saved()).code);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_menu_has_every_setting() {
        let settings = Settings::from(&Answers::from_iter([("map_key".to_string(), "secret-1".into()), ("weather".into(), false.into()), ("days".into(), 14.into())]));
        assert!(SWITCHES.iter().chain(&KEYS).chain([&UPDATE_SWITCH]).all(|name| MENU.iter().any(|(_, one, _)| one == name)));
        assert_eq!(["map_key", "esri_key", "weather", "trends", "days"].map(|name| present(name, &settings)), ["saved", "none", "off", "on", "14"]);
        // Nothing in the list is empty by mistake, and no key is ever shown.
        let shown: Vec<String> = MENU.iter().map(|(_, name, _)| present(name, &settings)).collect();
        assert_eq!(MENU.iter().zip(&shown).filter(|(_, text)| text.is_empty()).map(|((_, name, _), _)| *name).collect::<Vec<_>>(), ["location", "code", "reset_records"]);
        assert!(!shown.iter().any(|text| text.contains("secret")));
    }

    #[test]
    fn a_location_is_two_numbers() {
        assert_eq!(location("51.5074, -0.1278"), Ok((51.5074, -0.1278)));
        assert_eq!(location(" -33.9 18.4 "), Ok((-33.9, 18.4)));
        for bad in ["", "51.5", "51°30'N, 0°7'W", "51.5 N, 0.1 W", "91, 10", "0, 0", "1, 2, 3", "a, b"] {
            assert!(location(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn the_source_has_one_form() {
        assert_eq!(tidy_source(" /run/readsb/ "), "/run/readsb");
        assert_eq!(tidy_source("/run/readsb/aircraft.json"), "/run/readsb");
        assert_eq!(tidy_source("http://10.0.0.5:8080/data"), "http://10.0.0.5:8080/data/");
        assert_eq!(tidy_source("http://10.0.0.5/data/aircraft.json"), "http://10.0.0.5/data/");
        assert_eq!(tidy_source("/"), "/");
    }

    #[test]
    fn places_in_the_list_of_time_zones() {
        let near = |place: Option<(f64, f64)>, lat: f64, lon: f64| place.is_some_and(|(a, b)| (a - lat).abs() < 0.02 && (b - lon).abs() < 0.02);
        assert!(near(zone_place("+513030-0000731"), 51.5, -0.12) && near(zone_place("-3352+15113"), -33.87, 151.22) && near(zone_place("+1257+07735"), 12.95, 77.58));
        assert!(zone_place("+12").is_none());
        assert_eq!(find_zone(51.5, -0.1, "Europe/London"), "Europe/London");
    }
}
