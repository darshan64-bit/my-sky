//! Numbers behind the Trends popup: reception, Pi temperature, hourly flights.
//!
//! Every five minutes one reading is kept in memory, for seven days at most. Once an hour, and when the program stops,
//! they are saved in one small file. When the owner switches Trends off, nothing is measured and the file is deleted.

use crate::fetch::Client;
use crate::records;
use crate::settings::{read_json, Owner, Settings};
use crate::store::Reader;
use crate::{clock, receiver, station};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::sync::Mutex;

pub const EVERY: f64 = 5.0 * 60.0;
const SAVE_EVERY: f64 = 3600.0;
const KEPT: usize = 7 * 24 * 12;
const SHOWN: f64 = 24.0 * 3600.0;
const STALE_AFTER: f64 = 3.0 * 60.0;
const HEAT_FLAGS: u32 = 0xE; // speed capped, throttled, or soft temperature limit

/// Time, noise, messages a minute, temperature, and 1 when the Pi was slowed by heat. Reception is not known while the
/// receiver software is not running.
#[derive(Serialize, Deserialize, Clone, Debug, PartialEq)]
struct Reading(f64, Option<f64>, Option<f64>, Option<f64>, u8);

#[derive(Default)]
pub struct Trends {
    readings: Mutex<(VecDeque<Reading>, f64)>, // and when they were saved
}

impl Trends {
    fn lock(&self) -> std::sync::MutexGuard<'_, (VecDeque<Reading>, f64)> {
        self.readings.lock().unwrap_or_else(|broken| broken.into_inner())
    }

    /// Read the saved readings that are still recent enough.
    pub fn load(&self, owner: &Owner) {
        let saved = read_json(&owner.file("readings.json")).and_then(|saved| match saved {
            Value::Array(saved) => Some(saved),
            _ => None,
        });
        let oldest = clock::now() - KEPT as f64 * EVERY;
        let mut all = self.lock();
        *all = (saved.unwrap_or_default().into_iter().filter_map(|one| serde_json::from_value(one).ok()).filter(|one: &Reading| one.0 >= oldest).collect(), clock::steady());
    }

    pub fn save(&self, owner: &Owner) {
        if !owner.get().trends {
            return;
        }
        let mut all = self.lock();
        all.1 = clock::steady();
        if let Err(error) = serde_json::to_vec(&all.0).map_err(Into::into).and_then(|text| owner.write(&owner.file("readings.json"), &text)) {
            eprintln!("trends: saving failed: {error}");
        }
    }

    /// Delete everything when Trends are off.
    pub fn follow_settings(&self, owner: &Owner) {
        if !owner.get().trends {
            self.lock().0.clear();
            let file = owner.file("readings.json");
            if let Err(error) = std::fs::remove_file(&file).or_else(|error| if file.exists() { Err(error) } else { Ok(()) }) {
                eprintln!("trends: deleting failed: {error}");
            }
        }
    }

    /// Seconds until the next reading is due. After a restart that is not at once. The clock can also be wrong for a moment
    /// after a power cut.
    pub fn wait(&self) -> f64 {
        self.lock().0.back().map_or(0.0, |last| (last.0 + EVERY - clock::now()).clamp(0.0, EVERY))
    }

    pub async fn take(&self, owner: &Owner, client: &Client) {
        let (now, settings) = (clock::now(), owner.get());
        let stats = receiver::read_object(client, &settings.source, "stats.json").await;
        let recent = |path: &[&str]| path.iter().try_fold(&stats, |object, name| object.get(*name)?.as_object());
        let written = stats.get("now").or_else(|| recent(&["last1min"])?.get("end")).and_then(Value::as_f64).unwrap_or(0.0); // dump1090-fa has no "now"
        let (mut noise, mut messages) = (None, None);
        if now - written < STALE_AFTER {
            noise = recent(&["last5min", "local"]).and_then(|local| local.get("noise")?.as_f64());
            messages = Some((recent(&["last5min"]).and_then(|all| all.get("messages")?.as_f64()).unwrap_or(0.0) / 5.0).round());
        }
        let (temperature, flags) = tokio::task::spawn_blocking(|| (station::temperature(), station::throttled())).await.unwrap_or_default();
        let reading = Reading(now.round(), noise, messages, temperature, u8::from(flags.is_some_and(|flags| flags & HEAT_FLAGS != 0)));
        if !owner.get().trends {
            return; // switched off in the meantime
        }
        let mut all = self.lock();
        while all.0.len() >= KEPT {
            all.0.pop_front();
        }
        all.0.push_back(reading);
        if clock::steady() - all.1 > SAVE_EVERY {
            drop(all);
            self.save(owner);
        }
    }

    /// Everything the popup shows.
    pub fn show(&self, reader: &Reader, settings: &Settings, reach: Vec<i64>) -> rusqlite::Result<Value> {
        let now = clock::now();
        let flights = hourly(reader, settings, now)?;
        let all = self.lock();
        let readings: Vec<&Reading> = all.0.iter().filter(|one| one.0 >= now - SHOWN).collect();
        Ok(json!({"now": now.round(), "readings": readings, "flights": flights, "reach": reach}))
    }
}

/// New flights in each hour of a day.
///
/// Counts like "Flights today" at the top of the page: an aircraft that comes back later is a new flight, and one already in
/// range at midnight counts too.
pub fn day_flights(reader: &Reader, start: f64, end: f64) -> rusqlite::Result<[i64; 24]> {
    let mut hours = records::deleted_flights(&reader.conn, start)?;
    let mut query = reader.conn.prepare_cached("SELECT first_seen FROM flight_sessions WHERE last_seen >= ? AND first_seen < ?")?;
    let mut rows = query.query((start, end))?;
    while let Some(row) = rows.next()? {
        hours[records::hour_in(row.get(0)?, start)] += 1;
    }
    Ok(hours)
}

/// Today and yesterday by the hour, in the time of the station.
fn hourly(reader: &Reader, settings: &Settings, now: f64) -> rusqlite::Result<Value> {
    let (midnight, before) = (settings.midnight(now, 0), settings.midnight(now, -1));
    let today = day_flights(reader, midnight, now + 1.0)?;
    let yesterday = day_flights(reader, before, midnight)?;
    let minutes = ((now - midnight) / 60.0) as usize;
    let (hour, part) = ((minutes / 60).min(23), (minutes % 60) as f64 / 60.0);
    // How many it were yesterday at this time. A saved flight says exactly when it began, one that is deleted only in which hour.
    let mut begun = reader.conn.prepare_cached("SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ?1 AND first_seen < ?2 AND first_seen <= ?1 + ?3 - ?2")?;
    let begun: i64 = begun.query_row((before, midnight, now), |row| row.get(0))?;
    let deleted = records::deleted_flights(&reader.conn, before)?;
    let by_now = (begun + deleted[..hour].iter().sum::<i64>()) as f64 + deleted[hour] as f64 * part;
    Ok(json!({
        "hour": hour, "today": today, "yesterday": yesterday, "total_today": today.iter().sum::<i64>(), "total_yesterday": yesterday.iter().sum::<i64>(),
        "yesterday_by_now": by_now.round(),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{sky::Sky, store};
    use std::sync::Arc;

    #[test]
    fn yesterday_at_this_time() {
        let folder = std::env::temp_dir().join(format!("my-sky-trends-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let owner = Owner::new(folder.clone());
        let conn = store::open(&owner.database(), false).unwrap();
        let settings = owner.get();
        let today = settings.midnight(1_790_000_000.0, 0);
        let (yesterday, now) = (settings.midnight(today + 1.0, -1), today + 10.5 * 3600.0);
        // Two flights before this time of the day, one of them in range at midnight, and one after it. Another one is of today.
        for (first, last) in [(-600.0, 300.0), (10.4 * 3600.0, 10.6 * 3600.0), (10.51 * 3600.0, 11.0 * 3600.0), (now - yesterday - 60.0, now - yesterday)] {
            conn.execute("INSERT INTO flight_sessions (icao, first_seen, last_seen) VALUES ('abc123', ?, ?)", (yesterday + first, yesterday + last)).unwrap();
        }
        // Of the flights that are deleted only the hour is known: two at 3, and four at 10, of which half count.
        for (hour, flights) in [(3, 2), (10, 4), (15, 9)] {
            conn.execute("INSERT INTO flight_counts (day, hour, flights) VALUES (?, ?, ?)", (yesterday, hour, flights)).unwrap();
        }
        let reader = Reader::open(&owner.database(), &Arc::new(Mutex::new(Sky::default()))).unwrap();
        let flights = hourly(&reader, &settings, now).unwrap();
        assert_eq!((&flights["yesterday_by_now"], &flights["total_yesterday"], &flights["total_today"], &flights["hour"]), (&json!(6.0), &json!(18), &json!(1), &json!(10)));
        std::fs::remove_dir_all(&folder).unwrap();
    }
}
