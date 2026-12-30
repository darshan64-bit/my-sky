//! Saves the flights in progress every 30 seconds, all in one go, and deletes what is too old.
//!
//! The memory card wears out by being written to. So nothing is written while no aircraft is in range, the new places of all
//! aircraft go into one row, and these rows are used again and again. Only this thread writes to the database.

use crate::clock;
use crate::paths::{self, Growing, Slice};
use crate::reach;
use crate::records::{self, Reach, Records};
use crate::settings::{self, Owner, Settings, FLIGHT_OVER};
use crate::sky::{lock, Part, SharedSky, View, Work};
use crate::store::{self, Fallible, FLIGHT};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use std::collections::{HashMap, VecDeque};
use std::sync::mpsc::{Receiver, RecvTimeoutError};
use std::sync::Arc;
use std::time::Duration;

// All in seconds.
const SAVE_EVERY: f64 = 30.0;
const CLEAN_EVERY: f64 = 900.0;
/// Without a history, flights that are over go quickly.
const CLEAN_WITHOUT_HISTORY: f64 = 60.0;
/// Old flights are deleted in steps of this length, so that even a month at once never stops the recording. Then the
/// card rests for so many times as long.
const CLEAN_STEP: f64 = 0.5;
const CLEAN_REST: f64 = 10.0;
/// Rows for the paths in progress that nobody needs at the moment. More than this are deleted.
const SPARE: usize = 120;

/// What the rest of the program can ask for.
pub enum Order {
    /// The settings have changed.
    Changed,
    Stop,
}

pub struct Recorder {
    conn: Connection,
    owner: Arc<Owner>,
    sky: SharedSky,
    slots: VecDeque<(i64, i64)>, // the rows for the paths in progress: number and time, the oldest first
    clean: f64,                  // when to delete old flights again
}

pub fn save_flight(conn: &Connection, flight: &store::Flight) -> rusqlite::Result<()> {
    let place = |place: Option<(f64, f64)>| place.map_or((None, None), |(lat, lon)| (Some(lat), Some(lon)));
    let ((lat1, lon1), (lat2, lon2)) = (place(flight.first), place(flight.last));
    conn.prepare_cached(&format!(
        "INSERT INTO flight_sessions ({FLIGHT}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
         ON CONFLICT (id) DO UPDATE SET callsign = excluded.callsign, last_seen = excluded.last_seen, last_latitude = excluded.last_latitude,
             last_longitude = excluded.last_longitude, max_distance_nm = excluded.max_distance_nm, max_altitude_ft = excluded.max_altitude_ft,
             max_speed_kt = excluded.max_speed_kt, min_altitude_ft = excluded.min_altitude_ft, total_positions = excluded.total_positions"))?
        .execute(params![
            flight.id, flight.icao.as_str(), flight.callsign.some(), flight.first_seen, flight.last_seen, lat1, lon1, lat2, lon2,
            flight.max_distance, flight.max_altitude, flight.max_speed, flight.min_altitude, flight.positions])?;
    Ok(())
}

/// One row with the whole path. The usual columns hold its first position.
pub fn save_path(conn: &Connection, part: &Part, settings: &Settings) -> rusqlite::Result<()> {
    let first = part.path.first;
    let ((lat, lon), tenth) = (first.place(), |value: Option<i32>| value.map(|value| f64::from(value) / 10.0));
    let distance = settings.place.map(|(here, there)| crate::geo::distance_nm(here, there, lat, lon));
    // The outline keeps the farthest place in each direction: so the range stays the same after a restart.
    let farthest = settings.place.map(|place| reach::farthest_moments(place, part.path.points())).unwrap_or_default();
    let outline = paths::outline(part.path.points(), |point| farthest.contains(&point.time));
    conn.prepare_cached(
        "INSERT INTO positions (timestamp, icao, callsign, latitude, longitude, altitude_ft, speed_kt, heading_deg, rssi, distance_nm, squawk, outline, path)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")?
        .execute(params![
            first.moment(), part.about.icao.as_str(), part.about.callsign.some(), lat, lon, first.altitude, tenth(first.speed), tenth(first.track), tenth(first.signal),
            distance, first.squawk.map(|code| format!("{code:04}")), outline, paths::pack(part.path.points())])?;
    Ok(())
}

impl Recorder {
    /// Open the database and bring back the flights that were in progress when the program was stopped.
    pub fn open(owner: Arc<Owner>, sky: SharedSky) -> Fallible<Recorder> {
        let conn = store::open(&owner.database(), owner.shared)?;
        let (settings, now) = (owner.get(), clock::now());
        let records = Records::load(&conn, now, &settings)?;
        let reach = Reach::load(&conn, now, &settings)?;
        let (slots, flights) = recover(&conn, now, &settings)?;
        let next = conn.query_row("SELECT MAX(COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'flight_sessions'), 0), COALESCE((SELECT MAX(id) FROM flight_sessions), 0)) + 1", [], |row| row.get(0))?;
        lock(&sky).begin(flights, next, records, reach);
        Ok(Recorder { conn, owner, sky, slots, clean: 0.0 })
    }

    /// Save again and again, until the program stops.
    pub fn run(mut self, orders: &Receiver<Order>) {
        let (mut save, mut told) = (clock::steady() + SAVE_EVERY, f64::MIN);
        loop {
            let wait = (save.min(self.clean) - clock::steady()).max(0.0);
            let stop = match orders.recv_timeout(Duration::from_secs_f64(wait)) {
                Ok(Order::Changed) => {
                    lock(&self.sky).records.reset_if_asked(&self.owner.get());
                    self.clean = 0.0;
                    false
                }
                Err(RecvTimeoutError::Timeout) => false,
                Ok(Order::Stop) | Err(RecvTimeoutError::Disconnected) => true,
            };
            if stop || clock::steady() >= save {
                save = clock::steady() + SAVE_EVERY;
                // When the card is full, everything stays in memory until the next time.
                if let Err(error) = self.save(clock::now(), stop) {
                    if clock::steady() - told > 3600.0 {
                        eprintln!("The flights could not be saved: {error}. My Sky tries again every 30 seconds.");
                        told = clock::steady();
                    }
                    self.clean = 0.0;
                }
            }
            if stop {
                return;
            }
            if clock::steady() >= self.clean {
                self.clean = clock::steady() + self.clean_up(clock::now()).unwrap_or(CLEAN_WITHOUT_HISTORY);
            }
        }
    }

    /// Write everything that is new at this moment. At the end of the program also what is known about the flights in progress.
    pub fn save(&mut self, now: f64, last: bool) -> Fallible<()> {
        let settings = self.owner.get();
        let work = lock(&self.sky).collect(now, &settings);
        let in_progress = if last { lock(&self.sky).view() } else { Vec::new() };
        let result = if work.is_empty() && in_progress.is_empty() { Ok(None) } else { self.write(&work, &in_progress, now, &settings) };
        let mut sky = lock(&self.sky);
        sky.done(work, result.is_ok());
        if let Some((slot, again)) = result? {
            if again {
                self.slots.pop_front();
            }
            self.slots.push_back(slot);
        }
        sky.saved = now;
        // Only when a day is over, this reads the database.
        sky.records.count_days(&self.conn, now, &settings)?;
        Ok(())
    }

    /// Returns the row that the new places went into, and whether it was one that was not needed any more.
    fn write(&mut self, work: &Work, in_progress: &[View], now: f64, settings: &Settings) -> Fallible<Option<((i64, i64), bool)>> {
        let slot = self.slots.front().copied().filter(|(_, time)| *time < work.oldest);
        let time = ((now * 10.0) as i64).max(self.slots.back().map_or(0, |(_, time)| time + 1)); // in order, also when the clock is set back
        let all = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        for flight in &work.new {
            save_flight(&all, flight)?;
        }
        let mut used = None;
        if !work.slice.is_empty() {
            let id = write_slice(&all, &work.slice, slot.map(|(id, _)| id), time, settings)?;
            used = Some(((id, time), slot.is_some()));
        }
        for part in &work.ended {
            if settings.history {
                if part.path.count > 0 {
                    save_path(&all, part, settings)?;
                }
                save_flight(&all, &part.about)?;
            } else if part.over {
                records::keep_counts(&all, &[(part.about.first_seen, part.about.last_seen)], now, settings)?;
                all.prepare_cached("DELETE FROM flight_sessions WHERE id = ?")?.execute([part.about.id])?;
            }
        }
        for view in in_progress {
            save_flight(&all, &view.about)?;
        }
        work.changes.write(&all, now, settings)?;
        all.commit()?;
        Ok(used)
    }

    /// Delete what is older than the days to keep, one step at a time. Returns the seconds until the next step.
    pub fn clean_up(&mut self, now: f64) -> Fallible<f64> {
        let (settings, started) = (self.owner.get(), clock::steady());
        let cutoff = settings.oldest_flight(now);
        let (active, view) = {
            let sky = lock(&self.sky);
            (sky.numbers(), sky.view())
        };
        let active = active.iter().map(i64::to_string).collect::<Vec<_>>().join(",");
        let all = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let mut left = false;
        {
            // Only how many flights there were stays.
            let mut query = all.prepare(&format!("SELECT id, icao, first_seen, last_seen FROM flight_sessions WHERE last_seen < ? AND id NOT IN ({active}) ORDER BY last_seen"))?;
            let mut rows = query.query([cutoff])?;
            let mut old: Vec<(i64, String, f64, f64)> = Vec::new();
            while let Some(row) = rows.next()? {
                if old.len() == 500 {
                    left = true;
                    break;
                }
                old.push((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?));
            }
            drop(rows);
            for (id, icao, first, last) in old {
                if clock::steady() - started > CLEAN_STEP {
                    left = true;
                    break;
                }
                records::keep_counts(&all, &[(first, last)], now, &settings)?;
                all.prepare_cached("DELETE FROM positions WHERE icao = ? AND timestamp <= ?")?.execute((&icao, last + 0.06))?;
                all.prepare_cached("DELETE FROM flight_sessions WHERE id = ?")?.execute([id])?;
            }
        }
        // A flight that never ends keeps as many days as all others.
        let days = if settings.history { settings.history_days as f64 } else { 0.0 } * 86400.0;
        for flight in view.iter().filter(|flight| flight.about.first_seen < now - days) {
            all.prepare_cached("DELETE FROM positions WHERE icao = ? AND timestamp < ?")?.execute((flight.about.icao.as_str(), now - days - 6.0 * 3600.0 * f64::from(u8::from(settings.history))))?;
        }
        // The rows for the paths in progress.
        let first = if settings.history { self.slots.iter().filter(|(_, time)| *time < oldest(&view)).count().saturating_sub(SPARE) } else { self.slots.len() };
        for (id, _) in self.slots.iter().take(first) {
            all.prepare_cached("DELETE FROM positions WHERE id = ?")?.execute([id])?;
        }
        all.commit()?;
        self.slots.drain(..first);
        if !settings.history {
            lock(&self.sky).save_whole_paths();
        }
        let took = clock::steady() - started;
        Ok(if left { took * CLEAN_REST } else if settings.history { CLEAN_EVERY } else { CLEAN_WITHOUT_HISTORY })
    }
}

fn oldest(view: &[View]) -> i64 {
    view.iter().flat_map(|flight| &flight.paths).filter(|path| path.count > 0).map(|path| path.first.time).min().unwrap_or(i64::MAX)
}

fn write_slice(conn: &Connection, slice: &Slice, slot: Option<i64>, time: i64, settings: &Settings) -> rusqlite::Result<i64> {
    let bytes = slice.pack(time);
    if let Some(id) = slot {
        // Only this one row changes, not the index.
        if conn.prepare_cached("UPDATE positions SET path = ? WHERE id = ?")?.execute(params![bytes, id])? == 1 {
            return Ok(id);
        }
    }
    let (lat, lon) = settings.place.unwrap_or_default();
    conn.prepare_cached("INSERT INTO positions (timestamp, icao, latitude, longitude, path) VALUES (?, '', ?, ?, ?)")?.execute(params![time as f64 / 10.0, lat, lon, bytes])?;
    Ok(conn.last_insert_rowid())
}

type Slots = VecDeque<(i64, i64)>;

/// The flights that were in progress, from the rows with an empty icao.
fn recover(conn: &Connection, now: f64, settings: &Settings) -> Fallible<(Slots, Vec<(store::Flight, Growing)>)> {
    let mut slices: Vec<(i64, i64)> = Vec::new();
    {
        let mut query = conn.prepare("SELECT id, path FROM positions WHERE icao = ''")?;
        let mut rows = query.query([])?;
        while let Some(row) = rows.next()? {
            slices.push((row.get(0)?, row.get_ref(1)?.as_blob().ok().and_then(paths::open_slice).map_or(0, |(time, _)| time)));
        }
    }
    slices.sort_by_key(|(_, time)| *time);
    let mut found: HashMap<i64, Vec<u8>> = HashMap::new();
    for (id, _) in &slices {
        let bytes: Vec<u8> = conn.prepare_cached("SELECT path FROM positions WHERE id = ?")?.query_row([id], |row| row.get(0))?;
        let Some((_, bytes)) = paths::open_slice(&bytes) else { continue };
        for (flight, begins, piece) in paths::pieces(&bytes) {
            if begins {
                found.insert(flight, piece.to_vec());
            } else if let Some(path) = found.get_mut(&flight) {
                path.extend_from_slice(piece); // without its beginning a path is of no use: then it was saved long ago
            }
        }
    }

    let mut flights: Vec<(store::Flight, Growing)> = Vec::new();
    for (id, bytes) in found {
        let Some(mut about) = store::flight(conn, id)? else { continue };
        let path = Growing::from_bytes(bytes);
        let Some(last) = path.last() else { continue };
        let packed: Option<f64> = conn
            .prepare_cached("SELECT MAX(timestamp) FROM positions WHERE icao = ? AND timestamp BETWEEN ? AND ? AND path IS NOT NULL")?
            .query_row((about.icao.as_str(), about.first_seen - 0.06, last.moment()), |row| row.get(0))
            .optional()?
            .flatten();
        if packed.is_some_and(|packed| packed >= path.first.moment() - 0.05) {
            continue; // this part is saved for good
        }
        // The row is from the last time that it was written. Everything since then is in the path.
        about.positions = path.count as i64;
        store::outline(conn, about.icao.as_str(), about.first_seen, path.first.moment() - 0.1, |_| (), |count| about.positions += i64::from(count))?;
        for point in path.points() {
            let (lat, lon) = point.place();
            let feet = point.altitude.map(f64::from);
            about.max_distance = about.max_distance.max(settings.place.map_or(0.0, |(here, there)| crate::geo::distance_nm(here, there, lat, lon)));
            about.max_altitude = about.max_altitude.max(feet.unwrap_or(0.0));
            about.max_speed = about.max_speed.max(point.speed.map_or(0.0, |speed| f64::from(speed) / 10.0));
            about.min_altitude = match (about.min_altitude, feet) {
                (Some(lowest), Some(feet)) => Some(if lowest == 0.0 || feet == 0.0 { 0.0 } else { lowest.min(feet) }),
                (lowest, feet) => lowest.or(feet),
            };
            if !point.callsign.is_empty() {
                about.callsign = point.callsign;
            }
        }
        about.last_seen = about.last_seen.max(last.moment());
        about.last = Some(last.place());
        // The same aircraft may have flown twice. The later flight goes on, the earlier one is saved as it is.
        match flights.iter_mut().find(|(other, _)| other.icao == about.icao) {
            Some(other) => {
                let mut earlier = (about, path);
                if other.0.id < earlier.0.id {
                    std::mem::swap(other, &mut earlier);
                }
                save_path(conn, &Part { about: earlier.0.clone(), path: Arc::new(earlier.1), over: true }, settings)?;
                save_flight(conn, &earlier.0)?;
            }
            None => flights.push((about, path)),
        }
    }
    // Flights whose path is packed up to now, or that an older version has recorded.
    let recent = conn.prepare(&format!("SELECT {FLIGHT} FROM flight_sessions WHERE last_seen >= ? ORDER BY last_seen DESC"))?
        .query_map([now - FLIGHT_OVER], store::Flight::read)?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for flight in recent {
        if !flights.iter().any(|(other, _)| other.icao == flight.icao) {
            flights.push((flight, Growing::default()));
        }
    }
    Ok((slices.into(), flights))
}

/// Start recording as soon as the database can be opened. A full or missing card must not stop the live map.
pub fn work(owner: Arc<Owner>, sky: SharedSky, orders: Receiver<Order>) {
    // With a wrong clock the flights would be saved with a wrong time.
    if !clock::is_set() {
        println!("Waiting until the clock of this computer is set");
    }
    while !clock::is_set() {
        if let Ok(Order::Stop) | Err(RecvTimeoutError::Disconnected) = orders.recv_timeout(Duration::from_secs(1)) {
            return;
        }
    }
    let mut told = false;
    loop {
        match Recorder::open(owner.clone(), sky.clone()) {
            Ok(recorder) => {
                println!("Recording to {}", owner.database().display());
                return recorder.run(&orders);
            }
            Err(error) if !told => {
                let reason = if owner.card_is_full() { settings::CARD_FULL.to_string() } else { error.to_string() };
                eprintln!("The database cannot be opened: {reason} My Sky tries again every minute.");
                told = true;
            }
            Err(_) => {}
        }
        let until = clock::steady() + 60.0;
        while clock::steady() < until {
            match orders.recv_timeout(Duration::from_secs_f64((until - clock::steady()).max(0.0))) {
                Ok(Order::Stop) | Err(RecvTimeoutError::Disconnected) => return,
                _ => {}
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::paths::Point;
    use crate::receiver::Snapshot;
    use crate::settings::Answers;
    use crate::sky::Sky;
    use crate::store::Reader;
    use serde_json::{json, Value};
    use std::path::PathBuf;
    use std::sync::Mutex;

    struct Station {
        folder: PathBuf,
        owner: Arc<Owner>,
        sky: SharedSky,
    }

    impl Station {
        fn new(name: &str) -> Station {
            let folder = std::env::temp_dir().join(format!("my-sky-{name}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&folder);
            let owner = Arc::new(Owner::new(folder.clone()));
            let station = Station { folder, owner, sky: Arc::new(Mutex::new(Sky::default())) };
            station.set(json!({"latitude": 50.0, "longitude": 10.0}));
            station
        }

        fn set(&self, answers: Value) {
            self.owner.change(answers.as_object().cloned().unwrap_or_else(Answers::new)).unwrap();
            self.owner.refresh();
        }

        /// The program is stopped and started again.
        fn start(&mut self) -> Recorder {
            self.sky = Arc::new(Mutex::new(Sky::default()));
            Recorder::open(self.owner.clone(), self.sky.clone()).unwrap()
        }

        fn reader(&self) -> Reader {
            Reader::open(&self.owner.database(), &self.sky).unwrap()
        }

        fn flights(&self) -> Vec<store::Flight> {
            let reader = self.reader();
            let mut query = reader.conn.prepare(&format!("SELECT {FLIGHT} FROM flight_sessions ORDER BY id")).unwrap();
            let flights = query.query_map([], store::Flight::read).unwrap().map(Result::unwrap).collect();
            flights
        }

        fn path(&self, flight: &store::Flight) -> Vec<Point> {
            let mut path = Vec::new();
            self.reader().path(flight, |point| path.push(point)).unwrap();
            path
        }
    }

    impl Drop for Station {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.folder);
        }
    }

    /// The list at a moment: two aircraft that fly over the station.
    fn list(now: f64, second: i32) -> Snapshot {
        let away = f64::from(second) * 0.0015;
        let text = json!({"now": now, "aircraft": [
            {"hex": "4ca123", "flight": "ONE1", "lat": 49.0 + away, "lon": 10.0, "alt_baro": 37000, "gs": 450.2, "track": 0.5, "rssi": -20.5, "squawk": "1000", "seen_pos": 0.1},
            {"hex": "4ca456", "lat": 50.5, "lon": 9.0 + away, "alt_baro": 3000 + second, "gs": 451.0, "track": 90.0, "rssi": -9.5, "seen_pos": 0.3}]});
        Snapshot::parse(text.to_string().into_bytes(), Some((50.0, 10.0)))
    }

    #[test]
    fn nothing_is_lost_when_the_power_fails() {
        let mut station = Station::new("power");
        let mut recorder = station.start();
        let begin = clock::now() - 700.0;
        let hear = |station: &Station, seconds: std::ops::Range<i32>| {
            for second in seconds {
                let now = begin + f64::from(second);
                lock(&station.sky).hear(&list(now, second), now, &station.owner.get());
            }
        };
        hear(&station, 0..30);
        recorder.save(clock::now(), false).unwrap();
        hear(&station, 30..200);
        let before = station.flights();
        assert_eq!(before.iter().map(|flight| (flight.id, flight.positions, flight.callsign.as_str())).collect::<Vec<_>>(), [(1, 200, "ONE1"), (2, 200, "")]);
        assert_eq!(station.path(&before[0]).len(), 200, "saved or not, the website has all of it");
        recorder.save(clock::now(), false).unwrap();
        let whole = station.path(&before[1]);
        assert_eq!(whole.len(), 200);
        hear(&station, 200..210); // these are lost
        drop(recorder);

        let recorder = station.start();
        let after = station.flights();
        assert_eq!((after.len(), after[1].positions, after[1].id), (2, 200, 2));
        assert_eq!((after[1].max_altitude, after[1].min_altitude, after[1].last_seen), (before[1].max_altitude, before[1].min_altitude, before[1].last_seen));
        assert_eq!((after[0].max_distance, after[0].callsign, after[0].first), (before[0].max_distance, before[0].callsign, before[0].first));
        assert_eq!(station.path(&after[1]), whole);
        assert_eq!(recorder.slots.len(), 2);
        let mut recorder = recorder;
        hear(&station, 210..300);
        recorder.save(clock::now(), true).unwrap();
        assert_eq!(station.path(&station.flights()[1]).len(), 290);
    }

    #[test]
    fn a_history_that_is_off_for_a_moment_loses_nothing_of_the_flights_in_progress() {
        let mut station = Station::new("moment");
        let mut recorder = station.start();
        let begin = clock::now() - 100.0;
        let hear = |station: &Station, seconds: std::ops::Range<i32>| {
            for second in seconds {
                let now = begin + f64::from(second);
                lock(&station.sky).hear(&list(now, second), now, &station.owner.get());
            }
        };
        hear(&station, 0..60);
        recorder.save(clock::now(), false).unwrap();
        station.set(json!({"history": false}));
        recorder.clean_up(clock::now()).unwrap(); // the saved part of the paths is deleted
        station.set(json!({"history": true}));
        hear(&station, 60..70);
        recorder.save(clock::now(), false).unwrap();
        drop(recorder);
        let _recorder = station.start();
        assert_eq!(station.flights().iter().map(|flight| station.path(flight).len()).collect::<Vec<_>>(), [70, 70]);
    }

    #[test]
    fn a_finished_flight_is_one_row_and_the_slices_are_used_again() {
        let mut station = Station::new("finished");
        let mut recorder = station.start();
        let begin = clock::now() - 3000.0;
        let mut points = Vec::new();
        for second in 0..600 {
            let now = begin + f64::from(second);
            lock(&station.sky).hear(&list(now, second), now, &station.owner.get());
            points.push(lock(&station.sky).view().iter().find(|view| view.about.id == 1).unwrap().last().unwrap());
        }
        recorder.save(clock::now(), false).unwrap(); // by now both have been silent for a long time
        let rows = |sql: &str| station.reader().conn.query_row(sql, [], |row| row.get::<_, i64>(0)).unwrap();
        assert_eq!(rows("SELECT COUNT(*) FROM positions"), 2);
        assert!(lock(&station.sky).view().is_empty());
        let flights = station.flights();
        assert_eq!(station.path(&flights[0]), points);
        let (mut places, mut count) = (0, 0);
        station.reader().outline(&flights[0], |_| places += 1, |more| count += more).unwrap();
        assert!(count == 600 && (30..40).contains(&places), "{count} {places}");
        assert_eq!(station.reader().end_altitudes(&flights[1]).unwrap(), Some((3000.0, 3599.0)));

        // Three more flights, one after another: their pieces share the same rows.
        for flight in 0..3 {
            let begin = clock::now() + f64::from(flight) * 5000.0;
            for second in 0..60 {
                let now = begin + f64::from(second);
                lock(&station.sky).hear(&list(now, second), now, &station.owner.get());
            }
            recorder.save(clock::now(), false).unwrap();
        }
        assert!(recorder.slots.len() <= 2, "{} rows", recorder.slots.len());
    }

    #[test]
    fn old_flights_go_and_their_number_stays() {
        let mut station = Station::new("old");
        let mut recorder = station.start();
        let begin = clock::now() - 2.0 * 86400.0;
        for second in 0..60 {
            let now = begin + f64::from(second);
            lock(&station.sky).hear(&list(now, second), now, &station.owner.get());
        }
        recorder.save(clock::now(), false).unwrap();
        recorder.clean_up(clock::now()).unwrap();
        assert_eq!(station.flights().len(), 2);
        station.set(json!({"history": false}));
        recorder.clean_up(clock::now()).unwrap();
        assert_eq!(station.flights().len(), 0);
        let rows: i64 = station.reader().conn.query_row("SELECT COUNT(*) FROM positions", [], |row| row.get(0)).unwrap();
        assert_eq!(rows, 0);
        // Without a history a flight is in the database only for as long as it goes on.
        let now = clock::now() - 1000.0;
        lock(&station.sky).hear(&list(now, 5), now, &station.owner.get());
        recorder.save(clock::now(), false).unwrap();
        assert_eq!(station.flights().len(), 0);
        let day = station.owner.get().midnight(now, 0);
        assert_eq!(records::deleted_flights(&station.reader().conn, day).unwrap().iter().sum::<i64>(), 2);
    }

    #[test]
    fn a_shared_database_keeps_what_it_has() {
        let mut station = Station::new("shared");
        let old = Connection::open(station.folder.join("other.db")).unwrap();
        old.execute_batch("
            CREATE TABLE positions (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp REAL NOT NULL, icao TEXT NOT NULL, callsign TEXT, latitude REAL NOT NULL, longitude REAL NOT NULL,
                altitude_ft INTEGER, speed_kt INTEGER, heading_deg REAL, vertical_rate_fpm INTEGER, rssi REAL, distance_nm REAL, squawk TEXT);
            CREATE TABLE flight_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, icao TEXT NOT NULL, callsign TEXT, first_seen REAL NOT NULL, last_seen REAL NOT NULL, first_latitude REAL, first_longitude REAL,
                last_latitude REAL, last_longitude REAL, max_distance_nm REAL DEFAULT 0, max_altitude_ft INTEGER DEFAULT 0, max_speed_kt INTEGER DEFAULT 0, total_positions INTEGER DEFAULT 0, min_altitude_ft INTEGER);
            CREATE TABLE aircraft (icao TEXT PRIMARY KEY);
            CREATE INDEX idx_positions_icao_time ON positions(icao, timestamp);
            CREATE INDEX idx_positions_time ON positions(timestamp);
            CREATE INDEX idx_flight_sessions_last_seen ON flight_sessions(last_seen);").unwrap();
        let names = || old.prepare("SELECT name FROM sqlite_master ORDER BY name").unwrap().query_map([], |row| row.get(0)).unwrap().map(Result::unwrap).collect::<Vec<String>>();
        let before = names();
        station.owner = Arc::new(Owner::with_shared(station.folder.clone(), "other.db"));
        let mut recorder = station.start();
        // Saving, counting and cleaning up work as always. What a shared database has no table for stays in memory.
        let (now, settings) = (clock::now(), station.owner.get());
        records::keep_counts(&recorder.conn, &[(now - 5.0, now)], now, &settings).unwrap();
        recorder.save(now, true).unwrap();
        recorder.clean_up(now).unwrap();
        assert_eq!(lock(&station.sky).saved, now);
        assert_eq!(names(), before);
        let columns: i64 = old.query_row("SELECT COUNT(*) FROM pragma_table_info('positions') WHERE name IN ('outline', 'path')", [], |row| row.get(0)).unwrap();
        assert_eq!(columns, 2);
        // The website needs these tables as well, and finds them empty.
        let reader = station.reader();
        store::counts_in_memory(&reader.conn).unwrap();
        assert_eq!(records::deleted_flights(&reader.conn, settings.midnight(now, 0)).unwrap(), [0; 24]);
        std::fs::remove_dir_all(&station.folder).unwrap();
    }
}
