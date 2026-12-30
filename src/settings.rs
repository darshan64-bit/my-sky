//! The owner's answers from the setup and the Settings page, and where everything is stored.

use crate::clock;
use jiff::tz::TimeZone;
use serde::Serialize;
use serde_json::{Map, Value};
use std::fs;
use std::io::{self, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, RwLock};

/// How this program names itself to other services.
pub const AGENT: &str = "My-Sky-ADS-B/1.0";

pub const NO_LOCATION: &str = "Your location is not set.";
/// Bytes: with less than this nothing can be saved for long.
pub const LITTLE_SPACE: u64 = 20_000_000;
pub const CARD_FULL: &str = "The memory card is full, so new flights may not be saved. Please make some room on it.";
pub const NO_DECODER: &str = "There is no data from the receiver. Please check that it is connected and that your decoder, like Glint, readsb or ultrafeeder, is running.";
pub const RELEASES: &str = "https://github.com/darshan64-bit/my-sky/releases";

/// Days of history. 7 are recommended.
pub const MOST_DAYS: i64 = 30;
/// What the owner may switch off. Everything is on until they do.
pub const SWITCHES: [&str; 7] = ["history", "trends", "aircraft_lookups", "route_lookups", "place_names", "weather", "show_station"];
/// These save something or ask other services. A new installation leaves them off until the owner has said yes.
pub const ASKED_FIRST: &[&str] = &["history", "trends", "aircraft_lookups", "route_lookups", "place_names", "weather"];
/// Off until the owner switches it on.
pub const UPDATE_SWITCH: &str = "update_reminder";
/// A flight is over this long after its last signal, in seconds. When the aircraft comes back later than that, it is
/// a new flight.
pub const FLIGHT_OVER: f64 = 15.0 * 60.0;

pub type Answers = Map<String, Value>;

pub fn version() -> &'static str {
    option_env!("MY_SKY_VERSION").unwrap_or(env!("CARGO_PKG_VERSION"))
}

pub fn in_docker() -> bool {
    std::env::var_os("MY_SKY_DOCKER").is_some()
}

pub fn run_setup() -> &'static str {
    if in_docker() { "docker exec my-sky my-sky-setup" } else { "sudo my-sky-setup" }
}

pub fn run_update() -> &'static str {
    if in_docker() { "docker compose pull && docker compose up -d" } else { "sudo my-sky-update" }
}

/// A number, also when it was saved as a text.
pub fn number(value: Option<&Value>) -> Option<f64> {
    match value? {
        Value::Number(number) => number.as_f64(),
        Value::String(text) => text.trim().parse().ok(),
        _ => None,
    }
    .filter(|number: &f64| number.is_finite())
}

/// True for a possible place on earth. 0, 0 means that nothing was entered.
pub fn valid_location(lat: f64, lon: f64) -> bool {
    lat.is_finite() && lon.is_finite() && lat.abs() <= 85.0 && lon.abs() <= 180.0 && (lat, lon) != (0.0, 0.0)
}

pub fn location_in(saved: &Answers) -> Option<(f64, f64)> {
    let (lat, lon) = (number(saved.get("latitude"))?, number(saved.get("longitude"))?);
    valid_location(lat, lon).then_some((lat, lon))
}

#[derive(Clone)]
pub struct Settings {
    pub name: String,
    pub place: Option<(f64, f64)>,
    pub map_key: String,
    pub esri_key: String, // for sharper pictures of the ground in 3D
    pub openweather_key: String, // for one more choice of weather on the map
    pub home_network: bool,
    pub zone: TimeZone,
    pub zone_name: String,
    pub port: u16,
    /// Where the receiver's files are: a folder, or a web address ending in /data/.
    pub source: String,
    pub code: String,
    /// A new installation: every visit starts on the Settings page, until the owner has entered the code and saved.
    pub welcome: bool,
    pub history: bool,
    pub trends: bool,
    pub aircraft_lookups: bool,
    pub route_lookups: bool,
    pub place_names: bool,
    pub weather: bool,
    pub show_station: bool,
    pub update_reminder: bool,
    /// Days of history to keep. The choice is remembered while the history is off.
    pub history_days: i64,
    /// When the history was last switched on again. Nothing from before that is shown.
    pub history_since: f64,
    /// The records start again when this time is newer than theirs.
    pub records_reset: f64,
}

impl Settings {
    pub fn from(saved: &Answers) -> Settings {
        let text = |name: &str| match saved.get(name) {
            Some(Value::String(text)) => text.clone(),
            Some(Value::Number(number)) => number.to_string(),
            _ => String::new(),
        };
        let or = |text: String, other: &str| if text.is_empty() { other.to_string() } else { text };
        let not_off = |name: &str| saved.get(name) != Some(&Value::Bool(false));
        let on = |name: &str| saved.get(name) == Some(&Value::Bool(true));
        let zone_name = text("time_zone");
        let zone = clock::zone(&zone_name);
        Settings {
            name: or(text("name"), "My Sky"),
            place: location_in(saved),
            map_key: text("map_key"),
            esri_key: text("esri_key"),
            openweather_key: text("openweather_key"),
            home_network: on("home_network"),
            zone_name: if zone.is_some() { zone_name } else { "UTC".into() },
            zone: zone.unwrap_or(TimeZone::UTC),
            port: saved.get("port").and_then(Value::as_u64).and_then(|port| u16::try_from(port).ok()).unwrap_or(5000),
            source: or(text("source"), "/run/readsb"),
            code: text("code"),
            welcome: on("welcome"),
            history: not_off("history"),
            trends: not_off("trends"),
            aircraft_lookups: not_off("aircraft_lookups"),
            route_lookups: not_off("route_lookups"),
            place_names: not_off("place_names"),
            weather: not_off("weather"),
            show_station: not_off("show_station"),
            update_reminder: on(UPDATE_SWITCH),
            history_days: days(saved.get("days")).unwrap_or(7),
            history_since: saved.get("history_since").and_then(Value::as_f64).unwrap_or(0.0),
            records_reset: saved.get("records_reset").and_then(Value::as_f64).unwrap_or(0.0),
        }
    }

    /// Days that the range covers. Without a history these are today and yesterday, see records.rs.
    pub fn keep_days(&self) -> i64 {
        if self.history { self.history_days } else { 2 }
    }

    /// Flights with their last signal before this time are deleted, and not shown.
    pub fn oldest_flight(&self, now: f64) -> f64 {
        if !self.history {
            return now - FLIGHT_OVER;
        }
        (now - self.history_days as f64 * 86400.0).max(self.history_since - 60.0)
    }

    /// What the range and the heatmap depend on.
    pub fn history_key(&self) -> HistoryKey {
        HistoryKey(self.history, self.keep_days(), self.history_since.to_bits())
    }

    pub fn midnight(&self, moment: f64, days: i64) -> f64 {
        clock::midnight(moment, &self.zone, days)
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct HistoryKey(bool, i64, u64);

/// Days of history that can be chosen, or None.
pub fn days(value: Option<&Value>) -> Option<i64> {
    value?.as_f64().filter(|days| days.fract() == 0.0 && (1.0..=MOST_DAYS as f64).contains(days)).map(|days| days as i64)
}

/// The settings file, and what was read from it last.
pub struct Owner {
    pub folder: PathBuf,
    flights: &'static str,
    /// Other programs know this database as well, see store.rs.
    pub shared: bool,
    stamp: Mutex<Option<(i64, i64, u64)>>,
    current: RwLock<Arc<Settings>>,
    changing: Mutex<()>,
}

impl Owner {
    pub fn new(folder: PathBuf) -> Owner {
        Owner::made(folder, "flights.db", false)
    }

    /// The same with a database that other programs know as well.
    pub fn with_shared(folder: PathBuf, flights: &'static str) -> Owner {
        Owner::made(folder, flights, true)
    }

    fn made(folder: PathBuf, flights: &'static str, shared: bool) -> Owner {
        let owner = Owner {
            folder,
            flights,
            shared,
            stamp: Mutex::new(None),
            current: RwLock::new(Arc::new(Settings::from(&Map::new()))),
            changing: Mutex::new(()),
        };
        owner.refresh();
        owner
    }

    /// Where My Sky keeps everything: its own folder in the system, or the one that this variable names.
    pub fn usual() -> Owner {
        Owner::new(std::env::var_os("MY_SKY_DATA").map(PathBuf::from).unwrap_or_else(|| "/var/lib/my-sky".into()))
    }

    pub fn file(&self, name: &str) -> PathBuf {
        self.folder.join(name)
    }

    pub fn database(&self) -> PathBuf {
        self.file(self.flights)
    }

    pub fn places(&self) -> PathBuf {
        self.file("places.json")
    }

    pub fn get(&self) -> Arc<Settings> {
        self.current.read().unwrap_or_else(|broken| broken.into_inner()).clone()
    }

    pub fn saved(&self) -> Answers {
        read_json(&self.file("settings.json")).and_then(|saved| match saved {
            Value::Object(saved) => Some(saved),
            _ => None,
        })
        .unwrap_or_default()
    }

    /// Read the settings again if the file changed. True when it did.
    pub fn refresh(&self) -> bool {
        let found = fs::metadata(self.file("settings.json")).ok().map(|file| (file.mtime(), file.mtime_nsec(), file.ino()));
        let mut stamp = self.stamp.lock().unwrap_or_else(|broken| broken.into_inner());
        if *stamp == found {
            return false;
        }
        let settings = Arc::new(Settings::from(&self.saved()));
        *self.current.write().unwrap_or_else(|broken| broken.into_inner()) = settings;
        *stamp = found;
        true
    }

    /// Save some settings and keep all the others.
    pub fn change(&self, answers: Answers) -> io::Result<()> {
        let _one = self.changing.lock().unwrap_or_else(|broken| broken.into_inner());
        let file = self.file("settings.json");
        let mut all = match read_json(&file) {
            Some(Value::Object(old)) => old,
            _ if file.exists() => return Err(io::Error::other("The settings file cannot be read, so nothing was changed.")),
            _ => Map::new(),
        };
        if all.get("history") == Some(&Value::Bool(false)) && answers.get("history") == Some(&Value::Bool(true)) {
            all.insert("history_since".into(), clock::now().into());
        }
        all.remove("weather_key"); // up to 0.9.34 the weather needed a key
        all.extend(answers);
        self.save(&file, &all)
    }

    /// Write a file that only this user can read, all at once.
    pub fn save(&self, path: &Path, value: &impl Serialize) -> io::Result<()> {
        let mut text = Vec::new();
        value.serialize(&mut serde_json::Serializer::with_formatter(&mut text, serde_json::ser::PrettyFormatter::with_indent(b" ")))?;
        self.write(path, &text)
    }

    /// The same for a text that is ready.
    pub fn write(&self, path: &Path, text: &[u8]) -> io::Result<()> {
        if !self.folder.is_dir() {
            fs::DirBuilder::new().mode(0o700).create(&self.folder)?;
        }
        let mut name = path.file_name().unwrap_or_default().to_os_string();
        name.push(".new");
        let temporary = path.with_file_name(name);
        fs::OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&temporary)?.write_all(text)?;
        fs::rename(temporary, path)
    }

    /// Size and free bytes of the card that My Sky saves on.
    pub fn space(&self) -> Option<(u64, u64)> {
        let (size, _, available) = disk(&self.folder)?;
        Some((size, available))
    }

    pub fn card_is_full(&self) -> bool {
        self.space().is_some_and(|(_, free)| free < LITTLE_SPACE)
    }
}

/// Size, used and available bytes of the disk that holds this folder.
pub fn disk(folder: &Path) -> Option<(u64, u64, u64)> {
    use std::os::unix::ffi::OsStrExt;
    let path = std::ffi::CString::new(folder.as_os_str().as_bytes()).ok()?;
    let mut about = std::mem::MaybeUninit::<libc::statvfs>::uninit();
    // SAFETY: the path ends with a zero, and the structure is only used when the call has filled it in.
    let about = unsafe {
        if libc::statvfs(path.as_ptr(), about.as_mut_ptr()) != 0 {
            return None;
        }
        about.assume_init()
    };
    let block = about.f_frsize as u64;
    Some((about.f_blocks as u64 * block, (about.f_blocks as u64).saturating_sub(about.f_bfree as u64) * block, about.f_bavail as u64 * block))
}

/// Content of a JSON file, or None if it cannot be read.
pub fn read_json(path: &Path) -> Option<Value> {
    serde_json::from_slice(&fs::read(path).ok()?).ok()
}

// ---------- Checks of the answers ----------

/// A station name of 1 to 30 characters.
pub fn tidy_name(text: &str) -> Result<String, &'static str> {
    let text = text.trim();
    if text.is_empty() || text.chars().count() > 30 || text.chars().any(char::is_control) {
        return Err("Please enter a name of 1 to 30 characters.");
    }
    Ok(text.into())
}

/// The name of a time zone that exists.
pub fn tidy_zone(text: &str) -> Result<String, &'static str> {
    let text = text.trim();
    clock::zone(text).map(|_| text.into()).ok_or("I do not know that time zone. Examples: Europe/London, America/New_York, Asia/Tokyo.")
}

/// A code for the Settings page, like 4827-1936.
pub fn new_code() -> String {
    let mut bytes = [0; 8];
    if fs::File::open("/dev/urandom").and_then(|mut file| io::Read::read_exact(&mut file, &mut bytes)).is_err() {
        panic!("this computer has no random numbers");
    }
    let number = u64::from_le_bytes(bytes) % 100_000_000;
    format!("{:04}-{:04}", number / 10_000, number % 10_000)
}

/// The owner's own code: 6 to 30 letters and numbers, also with spaces and dashes between them.
pub fn tidy_code(text: &str) -> Result<String, &'static str> {
    let text = text.split_whitespace().collect::<Vec<_>>().join(" ");
    let plain: String = text.chars().filter(|c| !matches!(c, ' ' | '-')).collect();
    let mut different: Vec<char> = plain.chars().collect();
    different.sort_unstable();
    different.dedup();
    if !plain.chars().all(|c| c.is_ascii_alphanumeric()) || !(6..=30).contains(&plain.len()) || different.len() < 4 || "01234567890123456789".contains(&plain) {
        return Err("Please choose 6 to 30 letters and numbers that are not easy to guess.");
    }
    Ok(text)
}

/// A key without spaces around it.
pub fn tidy_key(text: &str) -> Result<String, &'static str> {
    let key = text.trim();
    if key.len() > 300 || !key.chars().all(|c| c.is_ascii_graphic()) {
        return Err("This does not look like a key. Please copy it again.");
    }
    Ok(key.into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn from(value: Value) -> Settings {
        Settings::from(value.as_object().unwrap())
    }

    #[test]
    fn settings_without_answers() {
        let settings = from(json!({}));
        assert_eq!((settings.name.as_str(), settings.place, settings.port, settings.source.as_str()), ("My Sky", None, 5000, "/run/readsb"));
        assert!(settings.history && settings.weather && !settings.welcome && !settings.update_reminder);
        assert_eq!((settings.history_days, settings.keep_days(), settings.zone_name.as_str()), (7, 7, "UTC"));
    }

    #[test]
    fn unusual_answers() {
        let settings = from(json!({"latitude": "51.5", "longitude": -0.1, "days": 31, "history": false, "time_zone": "Mars/Base", "name": "", "port": "x"}));
        assert_eq!((settings.place, settings.history_days, settings.keep_days()), (Some((51.5, -0.1)), 7, 2));
        assert_eq!((settings.zone_name.as_str(), settings.name.as_str(), settings.port), ("UTC", "My Sky", 5000));
        assert_eq!(settings.oldest_flight(10_000.0), 10_000.0 - 900.0);
        assert_eq!(from(json!({"latitude": 0, "longitude": 0})).place, None);
        assert_eq!(from(json!({"days": 3, "history_since": 1e6})).oldest_flight(1e6 + 10.0), 1e6 - 60.0);
    }

    #[test]
    fn answers_are_checked() {
        assert_eq!(tidy_name("  Alpine Sky "), Ok("Alpine Sky".into()));
        assert!(tidy_name("").is_err() && tidy_name(&"x".repeat(31)).is_err() && tidy_name("a\nb").is_err());
        assert_eq!(tidy_code(" 4827 -1936 "), Ok("4827 -1936".into()));
        for bad in ["12345", "111111", "123456", "abc-", "ümläut12", "890123"] {
            assert!(tidy_code(bad).is_err(), "{bad}");
        }
        let code = new_code();
        assert!(code.len() == 9 && code.as_bytes()[4] == b'-');
        assert!(tidy_key("a b").is_err() && tidy_key("  ok_1 ") == Ok("ok_1".into()) && tidy_key("") == Ok(String::new()));
        assert!(tidy_zone("Europe/London").is_ok() && tidy_zone("europe/london").is_err());
    }

    #[test]
    fn a_change_keeps_the_rest() {
        let folder = std::env::temp_dir().join(format!("my-sky-settings-{}", std::process::id()));
        let _ = fs::remove_dir_all(&folder);
        let owner = Owner::new(folder.clone());
        owner.change(json!({"name": "One", "history": false}).as_object().unwrap().clone()).unwrap();
        assert!(owner.refresh() && !owner.refresh());
        assert!(!owner.get().history);
        owner.change(json!({"history": true}).as_object().unwrap().clone()).unwrap();
        assert!(owner.refresh());
        assert!(owner.get().history && owner.get().name == "One" && owner.get().history_since > 1e9);
        fs::write(owner.file("settings.json"), "{broken").unwrap();
        assert!(owner.change(Map::new()).is_err());
        assert_eq!(fs::metadata(&folder).unwrap().mode() & 0o777, 0o700);
        fs::remove_dir_all(folder).unwrap();
    }
}
