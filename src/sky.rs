//! The flights in progress, in memory: where every aircraft in range was since it was first heard.
//!
//! The list of the receiver comes every second. Every 30 seconds recorder.rs saves what is new.

use crate::geo;
use crate::paths::{self, Growing, Point, Slice};
use crate::reach::Range;
use crate::receiver::{Plane, Snapshot};
use crate::records::{self, Changes, Reach, Records};
use crate::settings::{Settings, FLIGHT_OVER};
use crate::short::Short;
use crate::store;
use std::collections::HashMap;
use std::sync::{Arc, Mutex, MutexGuard};

/// Positions closer together than this, in seconds, are the same one: decoders round the age that they report. Most
/// keep a silent aircraft in the list for a while, at its last position.
const SAME: f64 = 0.5;
/// A position that claims to be older than this, in seconds, gets the time of now: the clock of the decoder is wrong.
const OLDEST_NEWS: f64 = 120.0;
/// An aircraft can send a wrong position for a moment, for example when it loses GPS. A jump that needs more than this
/// speed is held back until the next one confirms it.
const FASTEST_KT: f64 = 1000.0;
const JUMP_NM: f64 = 15.0;
/// An aircraft that stands still, within some metres, needs a place only now and then.
const STILL: i32 = 3;
const STILL_FOR: i64 = 100; // tenths of a second
/// When the path in memory is this long, it is packed and saved, and the next part begins.
const LONGEST_PART: i64 = 6 * 36_000; // tenths of a second
const LARGEST_PART: usize = 100_000; // bytes
/// Bytes of finished paths that wait for the database while the card is full. Then the oldest go.
const MOST_WAITING: usize = 6_000_000;

/// A position that an aircraft sent.
#[derive(Clone, Copy)]
struct Heard {
    moment: Option<f64>,
    lat: f64,
    lon: f64,
}

impl Heard {
    fn repeats(&self, before: &Heard) -> bool {
        match (self.moment, before.moment) {
            (Some(now), Some(then)) => now - then < SAME,
            _ => (self.lat, self.lon) == (before.lat, before.lon),
        }
    }

    /// No aircraft can fly from the one place to the other in that time.
    fn jumps(&self, before: &Heard) -> bool {
        let (Some(now), Some(then)) = (self.moment, before.moment) else { return false };
        geo::distance_nm(before.lat, before.lon, self.lat, self.lon) > JUMP_NM + (now - then).abs() * FASTEST_KT / 3600.0
    }
}

struct Flight {
    about: store::Flight,
    stored: bool,       // the database has a row for it
    path: Arc<Growing>, // the part that is not packed yet
    part: u32,          // counts these parts
    saved: usize,       // so many bytes of this part are in the database
    list: u64,          // the last list that it was in
    before: Option<Heard>,
    doubtful: Option<Heard>,
    looked: f64, // when it was last seen whether it is on the ground, and how many times in a row it was
    grounded: u8,
    best: records::Flight,
}

impl Flight {
    fn new(about: store::Flight, stored: bool, path: Growing) -> Flight {
        Flight {
            about, stored, path: Arc::new(path), part: 0, saved: 0, list: 0, before: None, doubtful: None, looked: 0.0, grounded: 0,
            best: records::Flight::default(),
        }
    }

    fn is_over(&self, now: f64) -> bool {
        now - self.about.last_seen > FLIGHT_OVER
    }

    /// Take one place into the path and into what is known about the flight.
    fn add(&mut self, point: Point, distance: Option<f64>) {
        let (moment, about) = (point.moment(), &mut self.about);
        about.last_seen = about.last_seen.max(moment);
        about.last = Some(point.place());
        if !point.callsign.is_empty() {
            about.callsign = point.callsign;
        }
        about.max_distance = about.max_distance.max(distance.unwrap_or(0.0));
        if let Some(speed) = point.speed {
            about.max_speed = about.max_speed.max(f64::from(speed) / 10.0);
        }
        if let Some(feet) = point.altitude.map(f64::from) {
            about.max_altitude = about.max_altitude.max(feet);
            // 0 means on the ground. Whatever lies below the sea is higher than that.
            about.min_altitude = Some(match about.min_altitude {
                Some(lowest) if lowest == 0.0 || feet == 0.0 => 0.0,
                Some(lowest) => lowest.min(feet),
                None => feet,
            });
        }
        if let Some(last) = self.path.last() {
            let near = |one: i32, other: i32| one.abs_diff(other) <= STILL as u32;
            if near(last.lat, point.lat) && near(last.lon, point.lon) && last.altitude == point.altitude && point.time - last.time < STILL_FOR {
                return;
            }
        }
        about.positions += 1;
        Arc::make_mut(&mut self.path).add(point);
    }
}

/// A part of a path that does not grow any more. It stays here until it is saved.
#[derive(Clone)]
pub struct Part {
    pub about: store::Flight,
    pub path: Arc<Growing>,
    /// The whole flight is over, not only this part of it.
    pub over: bool,
}

/// A flight as the website needs it: what is known about it, and its path as far as it is not packed, in parts.
#[derive(Clone)]
pub struct View {
    pub about: store::Flight,
    pub paths: Vec<Arc<Growing>>,
}

impl View {
    pub fn points(&self) -> impl Iterator<Item = Point> + '_ {
        self.paths.iter().flat_map(|path| path.points())
    }

    /// The newest place.
    pub fn last(&self) -> Option<Point> {
        self.paths.iter().rev().find_map(|path| path.last())
    }
}

/// What has to be written to the database.
pub struct Work {
    pub slice: Slice,
    pub new: Vec<store::Flight>,
    pub ended: Vec<Part>,
    pub changes: Changes,
    /// When the oldest path in memory begins, in tenths of a second. Slices from before that are not needed any more.
    pub oldest: i64,
    upto: Vec<(Short, i64, u32, usize)>, // the aircraft, its flight, the part, and the bytes of it that this work has
}

impl Work {
    pub fn is_empty(&self) -> bool {
        self.slice.is_empty() && self.new.is_empty() && self.ended.is_empty() && self.changes.is_empty()
    }
}

#[derive(Default)]
pub struct Sky {
    /// The database is open, and the flights from before the start are back.
    pub ready: bool,
    /// When everything new was in the database last.
    pub saved: f64,
    flights: HashMap<Short, Flight>,
    ended: Vec<Part>,
    next: i64, // number of the next flight
    lists: u64,
    names: HashMap<Short, (Short, f64)>, // callsigns of aircraft that have not sent a position yet, and when
    pub records: Records,
    pub reach: Reach,
    pub range: Range,
}

pub type SharedSky = Arc<Mutex<Sky>>;

pub fn lock(sky: &Mutex<Sky>) -> MutexGuard<'_, Sky> {
    sky.lock().unwrap_or_else(|broken| broken.into_inner())
}

impl Sky {
    /// Begin with the flights that were in progress when the program was stopped.
    pub fn begin(&mut self, flights: Vec<(store::Flight, Growing)>, next: i64, records: Records, reach: Reach) {
        for (about, path) in flights {
            let mut flight = Flight::new(about, true, path);
            flight.saved = flight.path.bytes().len();
            self.flights.insert(flight.about.icao, flight);
        }
        (self.next, self.records, self.reach, self.ready) = (next, records, reach, true);
    }

    /// Take a list of the receiver.
    pub fn hear(&mut self, list: &Snapshot, now: f64, settings: &Settings) {
        self.lists += 1;
        for plane in &list.planes {
            if !plane.icao.is_empty() {
                self.hear_one(plane, list.now, now, settings);
            }
        }
    }

    fn hear_one(&mut self, plane: &Plane, listed: f64, now: f64, settings: &Settings) {
        if self.flights.get(&plane.icao).is_some_and(|flight| flight.is_over(now)) {
            self.end(plane.icao);
        }
        let mut known = self.flights.get_mut(&plane.icao);
        if let Some(flight) = &mut known {
            if flight.list + 1 < self.lists {
                // It was gone for a while.
                self.records.look(&flight.best, flight.about.callsign.some());
                (flight.before, flight.doubtful, flight.grounded, flight.best) = (None, None, 0, records::Flight::default());
            }
            flight.list = self.lists;
            // A message about the ground often brings no position. Two looks in a row must agree.
            if now - flight.looked >= records::APART {
                flight.looked = now;
                flight.grounded = if plane.on_ground() { (flight.grounded + 1).min(2) } else { 0 };
                if flight.grounded == 2 {
                    flight.about.min_altitude = Some(0.0);
                }
            }
        }

        if known.is_none() && !plane.callsign.is_empty() {
            self.names.insert(plane.icao, (plane.callsign, now));
        }

        let Some((lat, lon)) = plane.place else { return };
        let heard = Heard { moment: plane.seen_pos.map(|age| listed - age), lat, lon };
        if let Some(flight) = &mut known {
            if let Some(before) = flight.before {
                if heard.repeats(&before) {
                    return;
                }
                if heard.jumps(&before) {
                    // When the next position agrees with this one, the earlier one was wrong. Then it goes on from here.
                    if !flight.doubtful.is_some_and(|held| !heard.repeats(&held) && !heard.jumps(&held)) {
                        flight.doubtful = Some(heard);
                        return;
                    }
                }
            }
            (flight.before, flight.doubtful) = (Some(heard), None);
        }

        // A position can be some seconds old. Without a sensible time it is from now.
        let moment = heard.moment.filter(|moment| (now - OLDEST_NEWS..=now).contains(moment)).unwrap_or(now);
        let altitude = plane.altitude.map(|feet| match feet.round() as i32 {
            0 if !plane.says_ground => 1, // in the air, by the air pressure. 0 means on the ground. The page shows 1 as 0.
            feet => feet,
        });
        let point = Point {
            time: (moment * 10.0).round() as i64,
            lat: (lat * 1e5).round() as i32,
            lon: (lon * 1e5).round() as i32,
            altitude,
            speed: plane.speed.map(paths::tenths),
            track: plane.track.map(paths::tenths),
            signal: plane.signal.map(paths::tenths),
            squawk: plane.squawk,
            callsign: plane.callsign,
        };
        if let Some(last) = known.as_ref().and_then(|flight| flight.path.last()) {
            // The clock of this computer was set back: for a moment nothing is taken, after more than a minute a new flight
            // begins.
            if last.time - point.time > 600 {
                self.end(plane.icao);
                known = None;
            } else if point.time <= last.time {
                return;
            }
        }
        let distance = settings.place.map(|(here, there)| {
            let (degrees, nm) = (geo::bearing(here, there, lat, lon), geo::distance_nm(here, there, lat, lon));
            self.reach.add(now, degrees, nm * 1.852, settings);
            self.range.note(now, degrees, nm * 1.852);
            self.range.count(now, 1);
            nm
        });
        let flight = match known {
            Some(flight) => flight,
            None => {
                let callsign = self.names.remove(&plane.icao).map(|(name, _)| name).unwrap_or_default();
                let about = store::Flight { id: self.next, icao: plane.icao, callsign, first_seen: point.moment(), first: Some(point.place()), ..Default::default() };
                self.next += 1;
                let mut flight = Flight::new(about, false, Growing::default());
                (flight.list, flight.before) = (self.lists, Some(heard));
                self.flights.entry(plane.icao).insert_entry(flight).into_mut()
            }
        };
        flight.add(point, distance);
        flight.best.add(point.moment(), (lat, lon), [distance, altitude.map(f64::from), plane.speed]);
    }

    /// This flight is over. Its path waits for being packed.
    fn end(&mut self, icao: Short) {
        if let Some(flight) = self.flights.remove(&icao) {
            self.records.look(&flight.best, flight.about.callsign.some());
            self.ended.push(Part { about: flight.about, path: flight.path, over: true });
        }
    }

    /// Everything that is new since the last time.
    pub fn collect(&mut self, now: f64, settings: &Settings) -> Work {
        let over: Vec<Short> = self.flights.iter().filter(|(_, flight)| flight.is_over(now)).map(|(icao, _)| *icao).collect();
        over.into_iter().for_each(|icao| self.end(icao));
        self.names.retain(|_, (_, then)| now - *then <= FLIGHT_OVER);
        let (mut slice, mut new, mut upto) = (Slice::default(), Vec::new(), Vec::new());
        for (icao, flight) in &mut self.flights {
            self.records.look(&flight.best, flight.about.callsign.some());
            let long = flight.path.last().is_some_and(|last| last.time - flight.path.first.time > LONGEST_PART);
            if long || flight.path.bytes().len() > LARGEST_PART {
                self.ended.push(Part { about: flight.about.clone(), path: std::mem::take(&mut flight.path), over: false });
                (flight.part, flight.saved) = (flight.part + 1, 0);
            }
            if !flight.stored && settings.history {
                new.push(flight.about.clone());
            }
            let bytes = flight.path.bytes();
            if settings.history && bytes.len() > flight.saved {
                slice.add(flight.about.id, flight.saved == 0, &bytes[flight.saved..]);
                upto.push((*icao, flight.about.id, flight.part, bytes.len()));
            }
        }
        while self.ended.iter().map(|part| part.path.bytes().len()).sum::<usize>() > MOST_WAITING {
            self.ended.remove(0);
        }
        new.sort_by_key(|flight| flight.id);
        let paths = self.flights.values().map(|flight| &flight.path).chain(self.ended.iter().map(|part| &part.path));
        let oldest = paths.filter(|path| path.count > 0).map(|path| path.first.time).min().unwrap_or(i64::MAX);
        Work { slice, new, ended: self.ended.clone(), changes: Changes::take(&mut self.records, &mut self.reach), oldest, upto }
    }

    /// All of this is in the database now, or nothing of it.
    pub fn done(&mut self, work: Work, saved: bool) {
        if !saved {
            work.changes.give_back(&mut self.records, &mut self.reach);
            return;
        }
        for flight in &work.new {
            if let Some(now) = self.flights.get_mut(&flight.icao).filter(|now| now.about.id == flight.id) {
                now.stored = true;
            }
        }
        for (icao, id, part, bytes) in work.upto {
            if let Some(flight) = self.flights.get_mut(&icao).filter(|flight| (flight.about.id, flight.part) == (id, part)) {
                flight.saved = bytes;
            }
        }
        // Parts that ended meanwhile stand behind these.
        let gone = |part: &Part| work.ended.iter().any(|saved| Arc::ptr_eq(&saved.path, &part.path) && saved.about.id == part.about.id);
        self.ended.retain(|part| !gone(part));
    }

    /// What was saved of the paths in progress is deleted. The next time they are saved from their beginning.
    pub fn save_whole_paths(&mut self) {
        self.flights.values_mut().for_each(|flight| flight.saved = 0);
    }

    /// All flights in progress.
    pub fn view(&self) -> Vec<View> {
        let mut all: Vec<View> = self.flights.values().map(|flight| View { about: flight.about.clone(), paths: vec![flight.path.clone()] }).collect();
        for part in &self.ended {
            match all.iter_mut().find(|view| view.about.id == part.about.id) {
                Some(view) => {
                    view.paths.push(part.path.clone());
                    view.paths.sort_by_key(|path| if path.count > 0 { path.first.time } else { i64::MAX });
                }
                None => all.push(View { about: part.about.clone(), paths: vec![part.path.clone()] }),
            }
        }
        all
    }

    /// The flight that this aircraft is on.
    pub fn one(&self, icao: Short) -> Option<View> {
        let about = &self.flights.get(&icao)?.about;
        self.by_id(about.id)
    }

    /// A flight in progress, or one that is just being saved.
    pub fn by_id(&self, id: i64) -> Option<View> {
        self.flights.values().map(|flight| &flight.about).chain(self.ended.iter().map(|part| &part.about)).any(|about| about.id == id)
            .then(|| self.view().into_iter().find(|view| view.about.id == id))
            .flatten()
    }

    /// The last callsign of an aircraft in range. The receiver drops one that it has not heard for a while.
    pub fn callsign(&self, icao: Short) -> Short {
        self.flights.get(&icao).map(|flight| flight.about.callsign).or_else(|| self.names.get(&icao).map(|(name, _)| *name)).unwrap_or_default()
    }

    /// The numbers of all flights in progress.
    pub fn numbers(&self) -> Vec<i64> {
        self.flights.values().map(|flight| flight.about.id).chain(self.ended.iter().map(|part| part.about.id)).collect()
    }
}

#[cfg(test)]
pub mod tests {
    use super::*;
    use serde_json::json;

    pub fn settings() -> Settings {
        Settings::from(json!({"latitude": 50.0, "longitude": 10.0}).as_object().unwrap())
    }

    /// The list of a receiver with one aircraft.
    pub fn list(now: f64, aircraft: serde_json::Value) -> Snapshot {
        Snapshot::parse(json!({"now": now, "aircraft": [aircraft]}).to_string().into_bytes(), Some((50.0, 10.0)))
    }

    pub fn plane(now: f64, second: i32) -> Snapshot {
        list(now, json!({"hex": "4ca123", "flight": "TST1", "lat": 50.0 + f64::from(second) * 0.002, "lon": 10.0, "alt_baro": 10000 + second * 10, "gs": 430.0, "track": 0.0, "rssi": -20.0, "seen_pos": 0.2}))
    }

    pub const START: f64 = 1_798_000_000.0;

    pub fn ready() -> Sky {
        Sky { ready: true, next: 5, ..Sky::default() }
    }

    #[test]
    fn a_flight_grows_by_a_place_every_second() {
        let (mut sky, settings) = (ready(), settings());
        for second in 0..100 {
            let now = START + f64::from(second);
            sky.hear(&plane(now, second), now, &settings);
            sky.hear(&plane(now, second), now + 0.3, &settings); // the same list again
        }
        let view = sky.one(Short::new("4ca123").unwrap()).unwrap();
        assert_eq!((view.about.id, view.about.positions, view.points().count()), (5, 100, 100));
        assert_eq!((view.about.max_altitude, view.about.min_altitude, view.about.callsign.as_str()), (10990.0, Some(10000.0), "TST1"));
        assert_eq!((view.about.first_seen, view.about.last_seen), (START - 0.2, START + 98.8));
        assert!((view.about.max_distance - 11.89).abs() < 0.01, "{}", view.about.max_distance);
        assert_eq!(view.last().unwrap().place(), (50.198, 10.0));
    }

    #[test]
    fn a_wrong_position_is_held_back_until_another_one_agrees() {
        let (mut sky, settings) = (ready(), settings());
        let mut hear = |second: i32, place: i32| {
            let now = START + f64::from(second);
            sky.hear(&plane(now, place), now, &settings);
            sky.view()[0].points().last().unwrap().place().0
        };
        for second in 0..5 {
            hear(second, second);
        }
        assert_eq!(hear(5, 1500), 50.008, "a jump of 180 nm");
        assert_eq!(hear(6, 6), 50.012);
        assert_eq!(hear(7, 1500), 50.012);
        assert_eq!(hear(8, 1501), 53.002, "the second one agrees: the aircraft is there");
    }

    #[test]
    fn work_is_done_once_and_again_after_a_failure() {
        let (mut sky, settings) = (ready(), settings());
        let hear = |sky: &mut Sky, seconds: std::ops::Range<i32>| seconds.for_each(|second| sky.hear(&plane(START + f64::from(second), second), START + f64::from(second), &settings));
        let pieces = |work: &Work| {
            let (_, bytes) = paths::open_slice(&work.slice.pack(0)).unwrap();
            paths::pieces(&bytes).map(|(id, begins, piece)| (id, begins, piece.to_vec())).collect::<Vec<_>>()
        };
        hear(&mut sky, 0..30);
        let work = sky.collect(START + 30.0, &settings);
        assert_eq!((work.new.len(), work.oldest), (1, (START * 10.0) as i64 - 2));
        sky.done(work, false);
        hear(&mut sky, 30..60);
        let work = sky.collect(START + 60.0, &settings);
        assert_eq!(work.new.len(), 1);
        let mut all = pieces(&work);
        assert!(all[0].1 && !work.changes.is_empty());
        sky.done(work, true);
        assert!(sky.collect(START + 61.0, &settings).is_empty());
        hear(&mut sky, 60..90);
        let work = sky.collect(START + 90.0, &settings);
        let next = pieces(&work);
        assert!(work.new.is_empty() && !next[0].1);
        sky.done(work, true);
        all[0].2.extend(&next[0].2);
        assert_eq!(Growing::from_bytes(all[0].2.clone()).points().count(), 90);
        // A quarter of an hour of silence, then the flight is over.
        assert!(sky.collect(START + 980.0, &settings).ended.is_empty());
        let work = sky.collect(START + 990.0, &settings);
        assert!(work.ended[0].over && work.ended[0].path.count == 90);
        assert_eq!(sky.view().len(), 1, "the website still has it");
        sky.done(work, true);
        assert!(sky.view().is_empty());
        // When it comes back it is another flight.
        hear(&mut sky, 1000..1010);
        assert_eq!(sky.view()[0].about.id, 6);
    }

    #[test]
    fn without_a_history_no_path_is_saved_until_it_is_switched_on() {
        let (mut sky, mut settings) = (ready(), settings());
        settings.history = false;
        for second in 0..60 {
            let now = START + f64::from(second);
            sky.hear(&plane(now, second), now, &settings);
        }
        let work = sky.collect(START + 60.0, &settings);
        assert!(work.slice.is_empty() && work.new.is_empty());
        sky.done(work, true);
        settings.history = true;
        let work = sky.collect(START + 90.0, &settings);
        assert_eq!(work.new.len(), 1);
        let (_, bytes) = paths::open_slice(&work.slice.pack(0)).unwrap();
        let (_, begins, piece) = paths::pieces(&bytes).next().unwrap();
        assert!(begins && paths::unpack_row(piece).count() == 60);
    }

    #[test]
    fn a_standing_aircraft_needs_few_places_and_a_long_flight_has_parts() {
        let (mut sky, settings) = (ready(), settings());
        let mut now = START;
        for _ in 0..7 * 3600 {
            now += 1.0;
            sky.hear(&list(now, json!({"hex": "400001", "alt_baro": "ground", "gs": 0, "lat": 50.1, "lon": 10.1, "seen_pos": 0.0})), now, &settings);
        }
        let view = sky.view().remove(0);
        assert_eq!((view.about.positions, view.about.min_altitude), (2520, Some(0.0)));
        let work = sky.collect(now, &settings);
        assert!(!work.ended[0].over && work.ended[0].path.count == 2520);
        sky.done(work, true);
        now += 1.0;
        sky.hear(&list(now, json!({"hex": "400001", "alt_baro": "ground", "gs": 0, "lat": 50.1, "lon": 10.1, "seen_pos": 0.0})), now, &settings);
        assert_eq!((sky.view()[0].points().count(), sky.view()[0].about.positions, sky.view()[0].about.id), (1, 2521, 5));
    }

    #[test]
    fn on_the_ground_needs_two_looks() {
        let (mut sky, settings) = (ready(), settings());
        sky.hear(&plane(START, 0), START, &settings);
        let quiet = |now: f64| list(now, json!({"hex": "4ca123", "alt_baro": "ground", "gs": 20}));
        for second in 1..6 {
            sky.hear(&quiet(START + f64::from(second)), START + f64::from(second), &settings);
        }
        assert_eq!(sky.view()[0].about.min_altitude, Some(10000.0));
        sky.hear(&quiet(START + 6.0), START + 6.0, &settings);
        assert_eq!(sky.view()[0].about.min_altitude, Some(0.0));
    }
}
