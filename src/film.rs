//! The film of a day: all its flights in one minute.
//!
//! The page gets the places of all aircraft in one small answer and draws the film itself. A minute of film is a whole
//! day, so one place every 20 seconds is more than anybody can see.
//!
//! Nothing is saved. A day with 40,000 places needs less than 1 MB for a moment, and the finished answer about 0.1 MB.
//! The last few answers stay in memory, up to ROOM bytes.

use crate::paths::Point;
use crate::short::Short;
use crate::store::{Fallible, Flight, Reader, FLIGHT};
use crate::{clock, settings::HistoryKey};
use flate2::{write::GzEncoder, Compression};
use hyper::body::Bytes;
use serde_json::json;
use std::collections::HashMap;
use std::io::Write;
use std::sync::{Arc, Mutex};

const EVERY: f64 = 20.0; // seconds between two places of the same aircraft
const ENOUGH: f64 = 200_000.0; // places on the busiest days: then the time between them is longer
const LONGEST_ROUND: f64 = 100.0; // seconds. The page ends a line after 300 seconds without a place.
pub const LONGEST: i64 = 26 * 3600; // seconds: a day has 25 hours when the clocks go back
const STEP: f64 = 2.0; // seconds: the time of a place is counted in these
const ROOM: usize = 2_000_000; // bytes, for the days that are kept ready in memory
const FRESH: f64 = 5.0 * 60.0; // seconds that a day is kept while it is not over
const UNKNOWN: u8 = 255; // no altitude. All others are in steps of 200 feet.

/// The film from one moment to another, or None if nothing was heard.
///
/// One line of JSON, then five columns: latitude and longitude in 10,000ths of a degree, time, flight and altitude.
pub fn make(reader: &Reader, start: f64, end: f64, oldest: f64) -> Fallible<Option<Vec<u8>>> {
    let from = start.max(oldest);
    let mut query = reader.conn.prepare(&format!("SELECT {FLIGHT} FROM flight_sessions WHERE last_seen >= ? AND first_seen < ? ORDER BY first_seen"))?;
    let flights = query.query_map((from, end), Flight::read)?.collect::<rusqlite::Result<Vec<_>>>()?;
    let seconds: f64 = flights.iter().map(|flight| flight.last_seen.min(end) - flight.first_seen.max(from)).sum();
    let every = EVERY.max((seconds / ENOUGH).min(LONGEST_ROUND));

    let [mut lats, mut lons, mut times, mut whose, mut heights]: [Vec<u8>; 5] = Default::default();
    let (mut names, mut aircraft): (Vec<(Short, usize)>, HashMap<Short, usize>) = Default::default();
    let (mut positions, mut numbers): (u64, HashMap<(Short, usize), u16>) = Default::default();
    for flight in &flights {
        let next = aircraft.len();
        let number = *aircraft.entry(flight.icao).or_insert(next);
        let (mut before, mut waiting): (f64, Option<Point>) = (f64::MIN, None);
        let mut add = |point: Point| {
            let flight = (point.callsign, number);
            let which = match numbers.get(&flight) {
                Some(which) => *which,
                None if names.len() < 65_000 => {
                    names.push(flight);
                    numbers.insert(flight, names.len() as u16 - 1);
                    names.len() as u16 - 1
                }
                None => return,
            };
            let (lat, lon) = point.place();
            lats.extend(((lat * 1e4).round() as i32).to_le_bytes());
            lons.extend(((lon * 1e4).round() as i32).to_le_bytes());
            times.extend((((point.moment() - start) / STEP) as u16).to_le_bytes());
            whose.extend(which.to_le_bytes());
            heights.push(point.altitude.map_or(UNKNOWN, |feet| (feet as f64 / 200.0).round_ties_even().clamp(0.0, 254.0) as u8));
        };
        let mut take = |point: Point| {
            if !(from..end).contains(&point.moment()) {
                return;
            }
            if point.moment() - before < every {
                waiting = Some(point);
                return;
            }
            (before, waiting) = (point.moment(), None);
            add(point);
        };
        let mut heard = 0;
        reader.outline(flight, &mut take, |count| heard += u64::from(count))?;
        // The last place of a flight is there too, so that its line does not end too early.
        if let Some(point) = waiting {
            add(point);
        }
        // Of a flight around midnight only a part belongs to this day.
        let part = (flight.last_seen.min(end) - flight.first_seen.max(from)) / (flight.last_seen - flight.first_seen).max(1.0);
        positions += (heard as f64 * part.clamp(0.0, 1.0)).ceil() as u64;
    }
    if heights.is_empty() {
        return Ok(None);
    }
    // When each flight was first heard that day, counted as Trends counts them: an aircraft can fly several times a day.
    let begins: Vec<i64> = flights.iter().map(|flight| ((flight.first_seen - start) / STEP).max(0.0) as i64).collect();
    let about = json!({
        "available": true, "start": start as i64, "step": STEP as i64, "places": heights.len(), "positions": positions, "aircraft": aircraft.len(),
        "flights": names.iter().map(|(name, number)| json!([name.as_str(), number])).collect::<Vec<_>>(), "begins": begins,
    });
    let mut packer = GzEncoder::new(Vec::new(), Compression::new(6));
    writeln!(packer, "{about}")?;
    for column in [lats, lons, times, whose, heights] {
        packer.write_all(&column)?;
    }
    Ok(Some(packer.finish()?))
}

type Wanted = (i64, i64, HistoryKey);

/// The days that somebody watched lately, ready in memory.
#[derive(Default)]
pub struct Films {
    ready: Mutex<Vec<(Wanted, Option<Bytes>, f64)>>, // the last number: until when it is good
    making: Mutex<()>,
}

impl Films {
    fn find(&self, wanted: Wanted) -> Option<Option<Bytes>> {
        let now = clock::now();
        lock(&self.ready).iter().find(|(key, _, until)| *key == wanted && now < *until).map(|(_, film, _)| film.clone())
    }

    /// The film of a day. One is made at a time. Whoever asks for the same day meanwhile gets the same answer.
    pub fn get(&self, wanted: Wanted, oldest: f64, make: impl FnOnce() -> Fallible<Option<Vec<u8>>>) -> Fallible<Option<Bytes>> {
        if let Some(film) = self.find(wanted) {
            return Ok(film); // without waiting for another day that is being made
        }
        let _one = lock(&self.making);
        if let Some(film) = self.find(wanted) {
            return Ok(film);
        }
        let film = make()?.map(Bytes::from);
        let (now, start, end) = (clock::now(), wanted.0 as f64, wanted.1 as f64);
        // A day that is not over grows, also in the first minutes after it: the last positions are saved a little later.
        // And a day at the end of the history shrinks.
        let good_for = if end > now - FRESH { FRESH } else if start < oldest + 86400.0 { 3600.0 } else { 86400.0 };
        let mut ready = lock(&self.ready);
        ready.retain(|(key, _, until)| *key != wanted && now < *until);
        ready.push((wanted, film.clone(), now + good_for));
        while ready.len() > 1 && ready.iter().map(|(_, film, _)| film.as_ref().map_or(0, Bytes::len)).sum::<usize>() > ROOM {
            ready.remove(0); // the one that was made first
        }
        Ok(film)
    }
}

fn lock<T>(what: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    what.lock().unwrap_or_else(|broken| broken.into_inner())
}

pub type SharedFilms = Arc<Films>;

#[cfg(test)]
mod tests {
    use super::*;
    use crate::receiver::Snapshot;
    use crate::recorder::Recorder;
    use crate::settings::Owner;
    use crate::sky::{lock as lock_sky, Sky};
    use std::io::Read;

    /// The film as the page takes it apart: the line about it, then time, flight, latitude and altitude of each place.
    fn opened(film: &[u8]) -> (serde_json::Value, Vec<(u16, u16, f64, u8)>) {
        let mut bytes = Vec::new();
        flate2::read::GzDecoder::new(film).read_to_end(&mut bytes).unwrap();
        let line = bytes.iter().position(|&c| c == b'\n').unwrap();
        let about: serde_json::Value = serde_json::from_slice(&bytes[..line]).unwrap();
        let (count, columns) = (about["places"].as_u64().unwrap() as usize, &bytes[line + 1..]);
        assert_eq!(columns.len(), count * 13, "nothing but its five columns");
        let two = |at: usize| u16::from_le_bytes([columns[at], columns[at + 1]]);
        let places = (0..count).map(|n| {
            let lat = i32::from_le_bytes(columns[n * 4..n * 4 + 4].try_into().unwrap());
            (two(count * 8 + n * 2), two(count * 10 + n * 2), f64::from(lat) / 1e4, columns[count * 12 + n])
        });
        (about.clone(), places.collect())
    }

    #[test]
    fn a_day_has_every_flight_from_its_first_to_its_last_place() {
        let folder = std::env::temp_dir().join(format!("my-sky-film-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        let owner = Arc::new(Owner::new(folder.clone()));
        owner.change(serde_json::from_value(json!({"latitude": 50.0, "longitude": 10.0})).unwrap()).unwrap();
        owner.refresh();
        let (sky, start) = (Arc::new(Mutex::new(Sky::default())), (clock::now() - 7200.0).floor());
        let mut recorder = Recorder::open(owner.clone(), sky.clone()).unwrap();
        // One flight of ten minutes, another one of ten seconds, and a third that is still in the air. The first begins before the day.
        for second in -100..900 {
            let now = start + f64::from(second);
            let plane = |hex: &str, name: &str, lat: f64, feet: i32| {
                json!({"hex": hex, "flight": name, "lat": lat + f64::from(second) * 0.001, "lon": 10.0, "alt_baro": feet, "gs": 216.0, "track": 0.0, "seen_pos": 0.0})
            };
            let mut list = Vec::new();
            if second < 500 { list.push(plane("4ca123", "ONE1", 49.0, 10_000)); }
            if (200..210).contains(&second) { list.push(plane("4ca456", "TWO2", 50.0, 20_000)); }
            if second >= 300 { list.push(plane("4ca789", "", 48.5, 30_000)); }
            let list = Snapshot::parse(json!({"now": now, "aircraft": list}).to_string().into_bytes(), Some((50.0, 10.0)));
            lock_sky(&sky).hear(&list, now, &owner.get());
            if second == 450 {
                recorder.save(now, false).unwrap();
            }
        }
        let reader = Reader::open(&owner.database(), &sky).unwrap();
        let (about, places) = opened(&make(&reader, start, start + 86400.0, 0.0).unwrap().unwrap());
        assert_eq!(about["flights"], json!([["ONE1", 0], ["TWO2", 1], ["", 2]]));
        assert_eq!(about["begins"].as_array().unwrap().len(), 3);
        let of = |flight: u16| places.iter().filter(|place| place.1 == flight).collect::<Vec<_>>();
        let (one, two, three) = (of(0), of(1), of(2));
        // A place every 20 seconds, and always the first and the last one.
        assert!((26..=30).contains(&one.len()) && (2..=4).contains(&two.len()) && (30..=34).contains(&three.len()), "{} {} {}", one.len(), two.len(), three.len());
        assert_eq!(one[0].0, 0, "what was before this day is not there");
        assert!(f64::from(one[one.len() - 1].0) * STEP > 495.0 && f64::from(three[three.len() - 1].0) * STEP > 895.0);
        assert!((one[0].2 - 49.0).abs() < 0.03 && one.iter().all(|place| place.3 == 50) && two.iter().all(|place| place.3 == 100));
        assert!(make(&reader, start - 86400.0 * 3.0, start - 86400.0 * 2.0, 0.0).unwrap().is_none(), "a day without flights has no film");
        // It is made once, and again when somebody wants the same day later.
        let (films, wanted, mut made) = (Films::default(), (0, 1000, owner.get().history_key()), 0);
        for _ in 0..3 {
            films.get(wanted, 0.0, || { made += 1; Ok(Some(vec![1])) }).unwrap();
        }
        assert_eq!(made, 1);
        drop(recorder);
        let _ = std::fs::remove_dir_all(&folder);
    }
}
