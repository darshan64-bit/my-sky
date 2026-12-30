//! The health of the receiver and of the computer, for the Station page.

use crate::receiver::{self, Snapshot};
use crate::{clock, settings};
use serde_json::{json, Map, Value};
use std::fs;
use std::io::Read;
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

/// Degrees Celsius of the processor.
pub fn temperature() -> Option<f64> {
    ["/sys/class/thermal/thermal_zone0/temp", "/sys/class/hwmon/hwmon0/temp1_input"].iter().find_map(|path| {
        let value: f64 = fs::read_to_string(path).ok()?.trim().parse().ok()?;
        Some(((if value > 1000.0 { value / 1000.0 } else { value }) * 10.0).round() / 10.0)
    })
}

/// The Pi's flags for power and heat limits, now and since it was started. None on other computers.
pub fn throttled() -> Option<u32> {
    let mut asked = Command::new("vcgencmd").arg("get_throttled").stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().ok()?;
    let until = clock::steady() + 2.0;
    while asked.try_wait().ok()?.is_none() {
        if clock::steady() > until {
            let _ = asked.kill();
            let _ = asked.wait();
            return None;
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    let mut answer = String::new();
    asked.stdout.take()?.read_to_string(&mut answer).ok()?;
    u32::from_str_radix(answer.trim().split_once('=')?.1.trim_start_matches("0x"), 16).ok()
}

fn first_number(path: &str) -> Option<f64> {
    fs::read_to_string(path).ok()?.split_whitespace().next()?.parse().ok()
}

/// Percent of the memory that is in use.
fn memory() -> Option<f64> {
    let text = fs::read_to_string("/proc/meminfo").ok()?;
    let find = |name: &str| text.lines().find_map(|line| line.strip_prefix(name)?.split_whitespace().next()?.parse::<f64>().ok());
    percent(1.0 - find("MemAvailable:")? / find("MemTotal:")?)
}

fn percent(part: f64) -> Option<f64> {
    part.is_finite().then(|| (part * 1000.0).round() / 10.0)
}

/// When, how long the processor had nothing to do, and all its time since the start.
type Times = (f64, u64, u64);

fn processor_times() -> Option<Times> {
    let text = fs::read_to_string("/proc/stat").ok()?;
    let times: Vec<u64> = text.lines().next()?.split_whitespace().skip(1).filter_map(|time| time.parse().ok()).collect();
    Some((clock::steady(), times.get(3)? + times.get(4).unwrap_or(&0), times.iter().sum()))
}

/// Remembers how busy the processor was, so that the Station page has something to compare with at once.
#[derive(Default)]
pub struct Processor(Mutex<Option<Times>>);

impl Processor {
    /// An open page asks for the numbers at the top every half minute.
    pub fn note(&self) {
        let mut before = self.0.lock().unwrap_or_else(|broken| broken.into_inner());
        if before.is_none_or(|(when, ..)| clock::steady() - when > 5.0) {
            *before = processor_times();
        }
    }

    /// Percent of its time that the processor was busy. This may take a moment.
    pub fn busy(&self) -> Option<f64> {
        let noted = *self.0.lock().unwrap_or_else(|broken| broken.into_inner());
        let before = match noted.filter(|(when, ..)| (2.0..=120.0).contains(&(clock::steady() - when))) {
            Some(before) => before,
            None => {
                // Nobody had a page open: measure now. 0.08 s jumped between 0% and 50% on a Pi.
                let before = processor_times()?;
                std::thread::sleep(Duration::from_millis(600));
                before
            }
        };
        let now = processor_times()?;
        (now.2 > before.2).then(|| percent(1.0 - (now.1 - before.1) as f64 / (now.2 - before.2) as f64))?
    }
}

/// A number in nested objects.
fn find<'a>(object: &'a Map<String, Value>, path: &[&str]) -> Option<&'a Value> {
    let (last, before) = path.split_last()?;
    before.iter().try_fold(object, |object, name| object.get(*name)?.as_object())?.get(*last).filter(|value| !value.is_null())
}

/// What the decoder writes about itself: status.json, stats.json and receiver.json.
pub struct Files {
    pub status: Map<String, Value>,
    pub stats: Map<String, Value>,
    pub about: Map<String, Value>,
}

/// Everything the Station page shows. This may take a moment.
pub fn status(Files { status, stats, about }: &Files, sky: &Snapshot, max_range_nm: f64, processor: &Processor) -> Value {
    let (now, flags) = (clock::now(), throttled());
    let stat = |path: &[&str]| find(stats, path).and_then(Value::as_f64);
    let count = |path: &[&str]| find(stats, path).and_then(Value::as_i64).unwrap_or(0);
    // The decoder rewrites stats.json regularly. Old or missing data means it stopped. dump1090-fa has no "now".
    let age = stat(&["now"]).or_else(|| stat(&["last1min", "end"])).map(|written| now - written);
    let state = |name: &str| status.get(name).and_then(Value::as_f64);
    let (with, without, uptime) = if status.is_empty() {
        // dump1090-fa writes no status.json: count from the other files instead.
        let with = sky.planes.iter().filter(|plane| plane.place.is_some()).count();
        (with as f64, (sky.planes.len() - with) as f64, stat(&["total", "start"]).map(|started| now - started))
    } else {
        (state("aircraft_with_pos").unwrap_or(0.0), state("aircraft_without_pos").unwrap_or(0.0), state("uptime"))
    };
    let positions = stat(&["last1min", "position_count_total"]).unwrap_or_else(|| (count(&["last1min", "cpr", "global_ok"]) + count(&["last1min", "cpr", "local_ok"])) as f64);
    let messages = stat(&["last1min", "messages"]).unwrap_or(0.0);
    let disk = settings::disk(Path::new("/")).and_then(|(_, used, available)| percent(used as f64 / (used + available) as f64));
    let local = |name: &str| find(stats, &["last1min", "local", name]);
    let version = about.get("version").and_then(Value::as_str).and_then(|version| version.split_whitespace().next()).unwrap_or("N/A");
    json!({
        "computer": fs::read_to_string("/proc/device-tree/model").ok().map(|name| name.trim_matches(['\0', '\n', ' ']).to_string()),
        "frequency": "1090 MHz",
        "uptime_seconds": uptime,
        "decoder": receiver::decoder_name(about),
        "readsb_version": version,
        "messages_per_sec": (messages / 6.0).round() / 10.0,
        "messages_last_min": messages,
        "aircraft": with + without,
        "aircraft_with_position": with,
        "positions_per_min": positions,
        "max_range_nm": (max_range_nm * 10.0).round() / 10.0,
        "cpu": processor.busy(),
        "ram": memory(),
        "temperature": temperature(),
        "disk": disk,
        "signal": local("signal"),
        "noise": local("noise"),
        "gain_db": stats.get("gain_db"),
        "samples_dropped": count(&["last1min", "local", "samples_dropped"]),
        "samples_lost": count(&["last1min", "local", "samples_lost"]),
        "samples_processed_total": count(&["total", "local", "samples_processed"]),
        "samples_missed_total": count(&["total", "local", "samples_dropped"]) + count(&["total", "local", "samples_lost"]),
        "data_age_seconds": age,
        "online": age.is_some_and(|age| age < 180.0),
        "pi_uptime_seconds": first_number("/proc/uptime"),
        "heat_limited": flags.map(|flags| flags & 0xE != 0),
        "low_voltage": flags.map(|flags| flags & 0x1 != 0),
        "low_voltage_since_boot": flags.map(|flags| flags & 0x10000 != 0),
    })
}
