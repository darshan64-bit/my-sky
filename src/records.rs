//! The station's records: farthest, highest, fastest and the busiest day.
//!
//! They stay when old flights are deleted, in one small table that never grows. Two more small tables hold what the page
//! needs of today and yesterday when flights are deleted early: how many there were in each hour, and how far away any
//! aircraft was heard in each direction. Neither says which aircraft it was. A single wrong signal must not become a record
//! forever, so a value counts only when it is possible, the flight has enough positions, and three readings in a row agree.
//! For height and speed the smallest of the three is taken: the aircraft reached at least that. At the edge of the range an
//! aircraft is heard only now and then, so distances agree when an aircraft can fly from one to the next in the time.
//!
//! Some aircraft send a wrong speed for a minute or longer. So a speed also has to fit how far the aircraft really flew in
//! the last minute. Without enough positions to check it, it is no record. The history keeps every speed as it was sent.

use crate::settings::Settings;
use crate::store;
use rusqlite::{params, Connection};
use std::collections::{HashMap, VecDeque};

const READINGS: usize = 3;
/// Seconds between two readings. Three wrong signals within a moment must not agree with each other.
pub const APART: f64 = 4.5;
const FASTEST: f64 = 700.0 / 3600.0; // nautical miles a second, with a strong tailwind
const CHECK_SECONDS: f64 = 60.0; // a speed is compared with the way flown in this time
const SLACK: f64 = 1.1; // positions can be some seconds old: 99 of 100 right speeds are within 8 %
const DIRECTIONS: usize = 72; // of 5 degrees each

struct Kind {
    name: &'static str,
    column: &'static str,
    enough: usize, // so many positions a flight needs. The farthest aircraft are often heard only for a moment.
    largest: f64,  // that is possible
    spread: f64,   // how far three readings may differ
}

const DISTANCE: usize = 0;
const ALTITUDE: usize = 1;
#[cfg(test)]
const SPEED: usize = 2;
const KINDS: [Kind; 3] = [
    Kind { name: "distance", column: "max_distance_nm", enough: READINGS, largest: 400.0, spread: 2.0 },
    Kind { name: "altitude", column: "max_altitude_ft", enough: 10, largest: 60000.0, spread: 3000.0 },
    Kind { name: "speed", column: "max_speed_kt", enough: 10, largest: 900.0, spread: 40.0 },
];

/// The value that three (time, value) readings in a row support, or None.
fn confirmed(kind: usize, readings: &VecDeque<(f64, Option<f64>)>) -> Option<f64> {
    let Kind { largest, spread, .. } = KINDS[kind];
    let known: Vec<(f64, f64)> = readings.iter().filter_map(|&(time, value)| Some((time, value?))).filter(|&(_, value)| value > 0.0 && value <= largest).collect();
    if known.len() < READINGS {
        return None;
    }
    let (low, high) = known.iter().fold((f64::MAX, 0.0f64), |(low, high), &(_, value)| (low.min(value), high.max(value)));
    if kind != DISTANCE {
        return (high - low <= spread).then_some(low);
    }
    known.windows(2).all(|two| (two[1].1 - two[0].1).abs() <= spread + FASTEST * (two[1].0 - two[0].0).abs()).then_some(high)
}

/// The newest readings of one aircraft in range, and its best so far.
#[derive(Default)]
pub struct Flight {
    positions: usize,
    places: VecDeque<(f64, f64, f64, f64)>, // of the last minute: time, latitude, longitude, nautical miles since the first
    row: usize,                             // positions in a row that an aircraft can really fly
    last: [VecDeque<(f64, Option<f64>)>; 3],
    best: [Option<(f64, f64)>; 3], // value and time
    before: f64,
}

impl Flight {
    fn follow(&mut self, moment: f64, lat: f64, lon: f64) {
        let mut flown = 0.0;
        if let Some(&(before, lat1, lon1, so_far)) = self.places.back() {
            let east = ((lon - lon1 + 180.0).rem_euclid(360.0) - 180.0).to_radians() * ((lat + lat1) / 2.0).to_radians().cos();
            let step = (lat - lat1).to_radians().hypot(east) * 3440.065;
            if step > KINDS[DISTANCE].spread + FASTEST * (moment - before).abs() {
                self.places.clear(); // a jump: one of the two is wrong, so it begins again
                self.row = 0;
            } else {
                flown = so_far + step;
            }
        }
        self.places.push_back((moment, lat, lon, flown));
        self.row += 1;
        while self.places.len() > 2 && moment - self.places[1].0 >= CHECK_SECONDS {
            self.places.pop_front();
        }
    }

    /// Knots over the last minute, or None without enough positions.
    fn flown(&self) -> Option<f64> {
        let (first, last) = (self.places.front()?, self.places.back()?);
        let seconds = last.0 - first.0;
        (CHECK_SECONDS..=2.0 * CHECK_SECONDS).contains(&seconds).then(|| (last.3 - first.3) / seconds * 3600.0)
    }

    fn supports(&self, kind: usize, value: f64) -> bool {
        match kind {
            ALTITUDE => true, // three readings in a row are enough for the height
            _ if self.row < READINGS => false,
            DISTANCE => true,
            _ => self.flown().is_some_and(|flown| value <= flown * SLACK),
        }
    }

    /// Take one position with its distance, altitude and speed. Positions that follow too soon are left out.
    pub fn add(&mut self, moment: f64, (lat, lon): (f64, f64), values: [Option<f64>; 3]) {
        if moment - self.before < APART {
            return;
        }
        self.before = moment;
        self.positions += 1;
        self.follow(moment, lat, lon);
        for (kind, value) in values.into_iter().enumerate() {
            if self.last[kind].len() == READINGS {
                self.last[kind].pop_front();
            }
            self.last[kind].push_back((moment, value));
            if let Some(value) = confirmed(kind, &self.last[kind]) {
                if self.best[kind].is_none_or(|(best, _)| value > best) && self.supports(kind, value) {
                    self.best[kind] = Some((value, moment));
                }
            }
        }
    }

    /// Its best values, as far as it has enough positions: 0 distance, 1 altitude or 2 speed, the value and the time.
    pub fn sure(&self) -> impl Iterator<Item = (usize, f64, f64)> + '_ {
        (0..3).filter(|&kind| self.positions >= KINDS[kind].enough).filter_map(|kind| self.best[kind].map(|(value, moment)| (kind, value, moment)))
    }
}

/// The (day, hour) in which a flight counts: once on each day that it was heard.
fn hours_of(first_seen: f64, last_seen: f64, days: &[f64], settings: &Settings) -> Vec<(f64, i64)> {
    days.iter()
        .filter(|&&start| last_seen >= start && first_seen < settings.midnight(start + 3600.0, 1))
        .map(|&start| (start, hour_in(first_seen, start) as i64))
        .collect()
}

/// The hour of the day that began at start, in which a flight counts.
pub fn hour_in(first_seen: f64, start: f64) -> usize {
    (((first_seen.max(start) - start) / 3600.0) as usize).min(23)
}

/// Remember how many flights there were, before these (first, last signal) are deleted.
pub fn keep_counts(conn: &Connection, flights: &[(f64, f64)], now: f64, settings: &Settings) -> rusqlite::Result<()> {
    let days = [settings.midnight(now, -1), settings.midnight(now, 0)];
    let mut add = conn.prepare_cached("INSERT INTO flight_counts VALUES (?, ?, 1) ON CONFLICT (day, hour) DO UPDATE SET flights = flights + 1")?;
    for (first, last) in flights {
        for place in hours_of(*first, *last, &days, settings) {
            add.execute(place)?;
        }
    }
    conn.prepare_cached("DELETE FROM flight_counts WHERE day < ?")?.execute([days[0]])?;
    Ok(())
}

/// Flights of that day that are already deleted, for each hour.
pub fn deleted_flights(conn: &Connection, day: f64) -> rusqlite::Result<[i64; 24]> {
    let mut hours = [0; 24];
    let mut query = conn.prepare_cached("SELECT hour, flights FROM flight_counts WHERE day = ?")?;
    let mut rows = query.query([day])?;
    while let Some(row) = rows.next()? {
        if let Some(hour) = hours.get_mut(row.get::<_, i64>(0)? as usize) {
            *hour = row.get(1)?;
        }
    }
    Ok(hours)
}

/// The farthest distance in each direction, today and yesterday, in kilometres. 0 where nothing was heard.
pub fn farthest_distances(conn: &Connection) -> rusqlite::Result<[f64; DIRECTIONS]> {
    let mut farthest = [0.0; DIRECTIONS];
    let mut query = conn.prepare_cached("SELECT direction, MAX(km) FROM reach GROUP BY direction")?;
    let mut rows = query.query([])?;
    while let Some(row) = rows.next()? {
        if let Some(km) = farthest.get_mut(row.get::<_, i64>(0)? as usize) {
            *km = store::number(row, 1)?.unwrap_or(0.0);
        }
    }
    Ok(farthest)
}

/// Keeps the farthest distance in each direction, for today and yesterday.
pub struct Reach {
    day: f64,
    ends: f64,
    farthest: [Option<f64>; DIRECTIONS],
    changed: Vec<(f64, usize, f64)>, // the day, the direction and the kilometres
}

impl Default for Reach {
    fn default() -> Reach {
        Reach { day: 0.0, ends: 0.0, farthest: [None; DIRECTIONS], changed: Vec::new() }
    }
}

impl Reach {
    pub fn load(conn: &Connection, now: f64, settings: &Settings) -> rusqlite::Result<Reach> {
        let mut reach = Reach { day: settings.midnight(now, 0), ends: settings.midnight(now, 1), ..Reach::default() };
        let mut query = conn.prepare_cached("SELECT direction, km FROM reach WHERE day = ?")?;
        let mut rows = query.query([reach.day])?;
        while let Some(row) = rows.next()? {
            if let Some(km) = reach.farthest.get_mut(row.get::<_, i64>(0)? as usize) {
                *km = store::number(row, 1)?;
            }
        }
        Ok(reach)
    }

    pub fn add(&mut self, moment: f64, degrees: f64, km: f64, settings: &Settings) {
        if !(self.day..self.ends).contains(&moment) {
            self.day = settings.midnight(moment, 0);
            self.ends = settings.midnight(moment, 1);
            self.farthest = [None; DIRECTIONS];
        }
        let (direction, km) = ((degrees / 360.0 * DIRECTIONS as f64 + 0.5) as usize % DIRECTIONS, km.round());
        if self.farthest[direction].is_none_or(|farthest| km > farthest) {
            self.farthest[direction] = Some(km);
            self.changed.retain(|(day, way, _)| (*day, *way) != (self.day, direction));
            self.changed.push((self.day, direction, km));
        }
    }
}

/// What is new in the two tables, on its way to the database.
#[derive(Default)]
pub struct Changes {
    forget: bool,
    records: Vec<Record>,
    reach: Vec<(f64, usize, f64)>,
}

type Record = (&'static str, f64, f64, Option<String>); // the name, its value, when it happened and the callsign

impl Changes {
    pub fn take(records: &mut Records, reach: &mut Reach) -> Changes {
        Changes { forget: std::mem::take(&mut records.forget), records: std::mem::take(&mut records.changed), reach: std::mem::take(&mut reach.changed) }
    }

    /// The database could not be written. What came meanwhile is newer.
    pub fn give_back(self, records: &mut Records, reach: &mut Reach) {
        if !records.forget {
            records.forget = self.forget;
            for old in self.records {
                if !records.changed.iter().any(|(name, ..)| *name == old.0) {
                    records.changed.push(old);
                }
            }
        }
        for old in self.reach {
            if !reach.changed.iter().any(|(day, way, _)| (*day, *way) == (old.0, old.1)) {
                reach.changed.push(old);
            }
        }
    }

    pub fn is_empty(&self) -> bool {
        !self.forget && self.records.is_empty() && self.reach.is_empty()
    }

    pub fn write(&self, conn: &Connection, now: f64, settings: &Settings) -> rusqlite::Result<()> {
        if self.forget {
            conn.execute("DELETE FROM records", [])?;
        }
        for (name, value, happened, callsign) in &self.records {
            conn.prepare_cached("INSERT OR REPLACE INTO records (name, value, happened, callsign) VALUES (?, ?, ?, ?)")?.execute(params![name, value, happened, callsign])?;
        }
        for &(day, direction, km) in &self.reach {
            conn.prepare_cached("INSERT OR REPLACE INTO reach VALUES (?, ?, ?)")?.execute(params![day, direction as i64, km])?;
        }
        if !self.reach.is_empty() {
            conn.prepare_cached("DELETE FROM reach WHERE day < ?")?.execute([settings.midnight(now, -1)])?;
        }
        Ok(())
    }
}

/// The table, with a copy in memory so that it is written only for a new record.
#[derive(Default)]
pub struct Records {
    best: HashMap<&'static str, f64>,
    changed: Vec<Record>,
    forget: bool,
}

const NAMES: [&str; 6] = ["distance", "altitude", "speed", "day", "since", "counted"];

impl Records {
    pub fn load(conn: &Connection, now: f64, settings: &Settings) -> rusqlite::Result<Records> {
        let mut records = Records::default();
        conn.execute("UPDATE records SET icao = NULL WHERE icao IS NOT NULL", [])?; // no longer kept
        {
            let mut query = conn.prepare("SELECT name, value FROM records")?;
            let mut rows = query.query([])?;
            while let Some(row) = rows.next()? {
                let name: String = row.get(0)?;
                if let Some(name) = NAMES.iter().find(|known| **known == name) {
                    records.best.insert(name, store::number(row, 1)?.unwrap_or(0.0));
                }
            }
        }
        if !records.best.contains_key("since") {
            records.first_time(conn, now, settings)?;
        }
        records.reset_if_asked(settings);
        Ok(records)
    }

    fn get(&self, name: &str) -> f64 {
        self.best.get(name).copied().unwrap_or(0.0)
    }

    fn put(&mut self, name: &'static str, value: f64, happened: f64, callsign: Option<&str>) {
        self.best.insert(name, value);
        self.changed.retain(|(old, ..)| *old != name);
        self.changed.push((name, value, happened, callsign.map(str::to_string)));
    }

    /// Start with the best of the flights that are still stored.
    fn first_time(&mut self, conn: &Connection, now: f64, settings: &Settings) -> rusqlite::Result<()> {
        let oldest: Option<f64> = conn.query_row("SELECT MIN(first_seen) FROM flight_sessions", [], |row| row.get(0))?;
        let since = oldest.unwrap_or(now);
        for kind in 0..3 {
            self.search(conn, kind, settings)?;
        }
        self.put("since", since, since, None);
        self.put("counted", since, since, None); // days up to here are counted
        Ok(())
    }

    fn search(&mut self, conn: &Connection, kind: usize, settings: &Settings) -> rusqlite::Result<()> {
        let Kind { name, column, enough, .. } = KINDS[kind];
        let mut query = conn.prepare(&format!(
            "SELECT {} FROM flight_sessions WHERE total_positions >= ? AND typeof({column}) != 'text' ORDER BY {column} DESC LIMIT 50", store::FLIGHT))?;
        let flights = query.query_map([enough as i64], store::Flight::read)?.collect::<rusqlite::Result<Vec<_>>>()?;
        for stored in flights {
            let highest = [stored.max_distance, stored.max_altitude, stored.max_speed][kind];
            if highest <= self.get(name) {
                break;
            }
            let mut flight = Flight::default();
            store::path(conn, stored.icao.as_str(), stored.first_seen, stored.last_seen, |point| {
                let distance = settings.place.map(|(lat, lon)| crate::geo::distance_nm(lat, lon, point.place().0, point.place().1));
                flight.add(point.moment(), point.place(), [distance, point.altitude.map(f64::from), point.speed.map(|speed| f64::from(speed) / 10.0)]);
            })?;
            let found = flight.sure().find(|(found, ..)| *found == kind);
            if let Some((_, value, moment)) = found.filter(|(_, value, _)| *value > self.get(name)) {
                self.put(name, value, moment, stored.callsign.some());
            }
        }
        Ok(())
    }

    /// Start again when the owner pressed Reset after these records began.
    pub fn reset_if_asked(&mut self, settings: &Settings) {
        let now = settings.records_reset;
        if now <= self.get("since") {
            return;
        }
        *self = Records { forget: true, ..Records::default() };
        self.put("since", now, now, None);
        self.put("counted", now, now, None);
        println!("The records start again.");
    }

    /// Look at the best values of a flight in range.
    pub fn look(&mut self, flight: &Flight, callsign: Option<&str>) {
        for (kind, value, moment) in flight.sure() {
            if value > self.get(KINDS[kind].name) {
                self.put(KINDS[kind].name, value, moment, callsign);
            }
        }
    }

    /// Count the flights of each day that has ended. Only full days can be the busiest.
    pub fn count_days(&mut self, conn: &Connection, now: f64, settings: &Settings) -> rusqlite::Result<()> {
        let (today, counted) = (settings.midnight(now, 0), self.get("counted"));
        if counted >= today {
            return Ok(());
        }
        let mut start = settings.midnight(counted, 0);
        if start < counted {
            start = settings.midnight(counted, 1); // that day was not complete
        }
        while start < today {
            let end = settings.midnight(start + 3600.0, 1);
            let stored: i64 = conn.query_row("SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ? AND first_seen < ?", (start, end), |row| row.get(0))?;
            let flights = (stored + deleted_flights(conn, start)?.iter().sum::<i64>()) as f64;
            if flights > self.get("day") {
                self.put("day", flights, start, None);
            }
            start = end;
        }
        self.put("counted", today, today, None);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A flight straight to the east at this speed, a position every five seconds.
    fn flight(knots: f64, says: impl Fn(usize) -> [Option<f64>; 3], count: usize) -> Flight {
        let mut flight = Flight::default();
        for i in 0..count {
            flight.add(1000.0 + i as f64 * 5.0, (0.0, 10.0 + knots * i as f64 * 5.0 / 3600.0 / 60.0), says(i));
        }
        flight
    }

    fn best(flight: &Flight, kind: usize) -> Option<f64> {
        flight.sure().find(|(found, ..)| *found == kind).map(|(_, value, _)| value)
    }

    #[test]
    fn three_readings_have_to_agree() {
        let one_wrong = flight(450.0, |i| [Some(100.0 + i as f64 * 0.5), Some(if i == 7 { 59000.0 } else { 37000.0 }), Some(450.0)], 30);
        assert_eq!(best(&one_wrong, ALTITUDE), Some(37000.0));
        assert!(best(&one_wrong, SPEED).is_some_and(|speed| speed == 450.0));
        assert!(best(&one_wrong, DISTANCE).is_some_and(|nm| nm > 114.0));
        assert_eq!(best(&flight(450.0, |_| [None, Some(37000.0), None], 9), ALTITUDE), None, "too few positions");
        assert_eq!(best(&flight(450.0, |_| [Some(401.0), Some(70000.0), None], 30), DISTANCE), None, "not possible");
    }

    #[test]
    fn a_speed_has_to_fit_the_way_flown() {
        assert_eq!(best(&flight(450.0, |_| [None, None, Some(700.0)], 60), SPEED), None);
        assert_eq!(best(&flight(450.0, |_| [None, None, Some(480.0)], 60), SPEED), Some(480.0));
        assert_eq!(best(&flight(450.0, |_| [None, None, Some(480.0)], 12), SPEED), None, "less than a minute");
    }

    #[test]
    fn a_position_every_second_changes_nothing() {
        let mut flight = Flight::default();
        for i in 0..14 {
            flight.add(1000.0 + i as f64, (0.0, 10.0), [None, Some(if i % 5 == 0 { 37000.0 } else { 50000.0 }), None]);
        }
        assert_eq!(flight.positions, 3);
    }
}
