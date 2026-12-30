//! How the path of an aircraft is packed: a place every second in about five bytes.
//!
//! Every place is written as the difference to where the aircraft would be if it flew on as before. These numbers are
//! small. While a flight is in progress they follow each other in one piece that only grows, so every 30 seconds the new
//! end of it can be saved. A finished flight is sorted by kind (all latitudes, all altitudes, ...) and compressed.
//!
//! Only whole numbers are used, so every computer unpacks exactly what another one packed. Anything unexpected in the
//! database ends the reading, it never stops the program.

use crate::short::Short;
use flate2::{bufread::DeflateDecoder, write::DeflateEncoder, Compression};
use std::io::{Read, Write};

/// One place of an aircraft.
#[derive(Clone, Copy, PartialEq, Debug, Default)]
pub struct Point {
    pub time: i64,             // tenths of a second since 1970
    pub lat: i32,              // 100,000ths of a degree: about a metre
    pub lon: i32,
    pub altitude: Option<i32>, // feet, 0 on the ground
    pub speed: Option<i32>,    // tenths of a knot
    pub track: Option<i32>,    // tenths of a degree
    pub signal: Option<i32>,   // tenths of a decibel
    pub squawk: Option<u16>,
    pub callsign: Short,
}

impl Point {
    pub fn moment(&self) -> f64 {
        self.time as f64 / 10.0
    }

    pub fn place(&self) -> (f64, f64) {
        (self.lat as f64 / 1e5, self.lon as f64 / 1e5)
    }
}

pub fn tenths(value: f64) -> i32 {
    (value * 10.0).round() as i32
}

/// The kinds of numbers. A finished flight keeps each kind together.
const TIME: usize = 0;
const LAT: usize = 1;
const LON: usize = 2;
const ALTITUDE: usize = 3;
const TRACK: usize = 5; // 4 is the speed, 6 the signal
const REST: usize = 7;
const KINDS: usize = 8;

const LATER: u8 = 7; // the time since the last place is written out
const SOONEST: i64 = 7; // otherwise it is between 0.7 and 1.3 seconds
const LONG: i64 = 600; // after a minute nobody knows how the aircraft flew on
const MOST: usize = 20_000_000; // bytes of an unpacked flight. More is a mistake.
const VERSION: u8 = 1;

/// Where packed bytes go: all in one row, or each kind on its own.
trait Sink {
    fn byte(&mut self, kind: usize, value: u8);

    fn number(&mut self, kind: usize, mut value: u64) {
        while value >= 0x80 {
            self.byte(kind, value as u8 | 0x80);
            value >>= 7;
        }
        self.byte(kind, value as u8);
    }

    /// A number that can be negative.
    fn signed(&mut self, kind: usize, value: i64) {
        self.number(kind, ((value << 1) ^ (value >> 63)) as u64);
    }
}

impl Sink for Vec<u8> {
    fn byte(&mut self, _kind: usize, value: u8) {
        self.push(value);
    }
}

impl Sink for [Vec<u8>; KINDS] {
    fn byte(&mut self, kind: usize, value: u8) {
        self[kind].push(value);
    }
}

trait Source {
    fn byte(&mut self, kind: usize) -> Option<u8>;

    fn number(&mut self, kind: usize) -> Option<u64> {
        let mut value = 0;
        for shift in (0..64).step_by(7) {
            let byte = self.byte(kind)?;
            value |= u64::from(byte & 0x7f) << shift;
            if byte < 0x80 {
                return Some(value);
            }
        }
        None
    }

    fn signed(&mut self, kind: usize) -> Option<i64> {
        self.number(kind).map(|value| (value >> 1) as i64 ^ -((value & 1) as i64))
    }
}

/// All kinds in one row.
struct Row<'a>(&'a [u8]);

impl Source for Row<'_> {
    fn byte(&mut self, _kind: usize) -> Option<u8> {
        let (&first, rest) = self.0.split_first()?;
        self.0 = rest;
        Some(first)
    }
}

/// Each kind on its own: where it is in the bytes, and where it ends.
struct Kinds {
    bytes: Vec<u8>,
    at: [(usize, usize); KINDS],
}

impl Source for Kinds {
    fn byte(&mut self, kind: usize) -> Option<u8> {
        let (at, end) = &mut self.at[kind];
        if at >= end {
            return None;
        }
        *at += 1;
        Some(self.bytes[*at - 1])
    }
}

/// What the writer and the reader both know after a place.
#[derive(Clone, Default)]
struct State {
    begun: bool,
    last: Point,
    went: Option<(i64, i64, i64)>, // the last step: north, east, and its time
    values: [i32; 4],              // altitude, speed, track and signal as they were last known
    has: u8,                       // which of them the last place had
}

/// Division that rounds to the nearest whole number.
fn divided(value: i64, by: i64) -> i64 {
    (value * 2 + by * value.signum()) / (by * 2)
}

impl State {
    /// Where the aircraft is after this time if it flies on as before.
    fn guess(&self, ticks: i64) -> (i64, i64) {
        let (lat, lon) = (i64::from(self.last.lat), i64::from(self.last.lon));
        match self.went {
            Some((north, east, time)) if (1..=LONG).contains(&ticks) => (lat + divided(north * ticks, time), lon + divided(east * ticks, time)),
            _ => (lat, lon),
        }
    }

    fn follow(&mut self, next: Point, ticks: i64, values: [i32; 4], has: u8) {
        self.went = (self.begun && (1..=LONG).contains(&ticks))
            .then(|| (i64::from(next.lat) - i64::from(self.last.lat), i64::from(next.lon) - i64::from(self.last.lon), ticks));
        *self = State { begun: true, last: next, went: self.went, values, has };
    }

    fn write(&mut self, p: &Point, out: &mut impl Sink) {
        let given = [p.altitude, p.speed, p.track, p.signal];
        let has = given.iter().enumerate().fold(0, |has, (i, value)| has | u8::from(value.is_some()) << i);
        let ticks = p.time - self.last.time;
        let (lat, lon) = self.guess(ticks);
        let soon = self.begun && (SOONEST..SOONEST + i64::from(LATER)).contains(&ticks);
        let mut rest = has ^ self.has;
        if p.squawk != self.last.squawk {
            rest |= 0x10;
        }
        if p.callsign != self.last.callsign {
            rest |= 0x20;
        }
        let mut values = self.values;
        let mut flags = if soon { (ticks - SOONEST) as u8 } else { LATER };
        for (i, value) in given.iter().enumerate() {
            if let Some(value) = *value {
                if value != values[i] {
                    flags |= 8 << i;
                }
                values[i] = value;
            }
        }
        if rest != 0 {
            flags |= 0x80;
        }
        out.byte(TIME, flags);
        if !soon {
            out.signed(TIME, ticks);
        }
        out.signed(LAT, i64::from(p.lat) - lat);
        out.signed(LON, i64::from(p.lon) - lon);
        for i in 0..4 {
            if flags & 8 << i == 0 {
                continue;
            }
            let change = i64::from(values[i]) - i64::from(self.values[i]);
            match ALTITUDE + i {
                // Most altitudes come in steps of 25 feet.
                ALTITUDE if change % 25 == 0 => out.signed(ALTITUDE, change / 25 * 2),
                ALTITUDE => out.signed(ALTITUDE, change * 2 + 1),
                TRACK => out.signed(TRACK, (change + 1800).rem_euclid(3600) - 1800), // the short way round
                kind => out.signed(kind, change),
            }
        }
        if rest != 0 {
            out.byte(REST, rest);
            if rest & 0x10 != 0 {
                out.number(REST, p.squawk.map_or(0, |code| u64::from(code) + 1));
            }
            if rest & 0x20 != 0 {
                let text = p.callsign.as_str().as_bytes();
                out.byte(REST, text.len() as u8);
                text.iter().for_each(|&c| out.byte(REST, c));
            }
        }
        // The short way round may end beyond north: the reader comes to the same number.
        if flags & 0x20 != 0 {
            values[2] = values[2].rem_euclid(3600);
        }
        self.follow(*p, ticks, values, has);
    }

    fn read(&mut self, from: &mut impl Source) -> Option<Point> {
        let flags = from.byte(TIME)?;
        let ticks = if flags & 7 == LATER { from.signed(TIME)? } else { SOONEST + i64::from(flags & 7) };
        if ticks.unsigned_abs() > 1 << 40 {
            return None;
        }
        let (lat, lon) = self.guess(ticks);
        let lat = i32::try_from(lat.checked_add(from.signed(LAT)?)?).ok()?;
        let lon = i32::try_from(lon.checked_add(from.signed(LON)?)?).ok()?;
        if lat.unsigned_abs() > 9_100_000 || lon.unsigned_abs() > 18_100_000 {
            return None;
        }
        let mut values = self.values;
        for i in 0..4 {
            if flags & 8 << i == 0 {
                continue;
            }
            let mut change = from.signed(ALTITUDE + i)?;
            if i == 0 {
                change = if change & 1 == 0 { (change / 2).checked_mul(25)? } else { (change - 1) / 2 };
            }
            values[i] = i32::try_from(i64::from(values[i]).checked_add(change)?).ok()?;
            if i == 2 {
                values[2] = values[2].rem_euclid(3600);
            }
        }
        let (mut has, mut squawk, mut callsign) = (self.has, self.last.squawk, self.last.callsign);
        if flags & 0x80 != 0 {
            let rest = from.byte(REST)?;
            has ^= rest & 0x0f;
            if rest & 0x10 != 0 {
                squawk = u16::try_from(from.number(REST)?).ok()?.checked_sub(1);
            }
            if rest & 0x20 != 0 {
                let mut text = [0; 8];
                let length = usize::from(from.byte(REST)?);
                for c in text.get_mut(..length)? {
                    *c = from.byte(REST)?;
                }
                callsign = Short::new(std::str::from_utf8(&text[..length]).ok()?)?;
            }
        }
        let value = |i: usize| (has & 1 << i != 0).then_some(values[i]);
        let next = Point {
            time: self.last.time.checked_add(ticks)?,
            lat, lon, altitude: value(0), speed: value(1), track: value(2), signal: value(3), squawk, callsign,
        };
        self.follow(next, ticks, values, has);
        Some(next)
    }
}

/// The path of a flight in progress. It only grows at its end.
#[derive(Default, Clone)]
pub struct Growing {
    bytes: Vec<u8>,
    state: State,
    pub first: Point,
    pub count: usize,
}

impl Growing {
    pub fn add(&mut self, mut point: Point) {
        point.track = point.track.map(|track| track.rem_euclid(3600));
        if self.count == 0 {
            self.first = point;
        }
        // Growing by a quarter instead of doubling: with hundreds of aircraft that saves megabytes.
        if self.bytes.capacity() - self.bytes.len() < 64 {
            self.bytes.reserve_exact((self.bytes.len() / 4).max(256));
        }
        self.state.write(&point, &mut self.bytes);
        self.count += 1;
    }

    pub fn bytes(&self) -> &[u8] {
        &self.bytes
    }

    pub fn last(&self) -> Option<Point> {
        (self.count > 0).then_some(self.state.last)
    }

    pub fn points(&self) -> impl Iterator<Item = Point> + '_ {
        unpack_row(&self.bytes)
    }

    /// The same path again from its saved bytes.
    pub fn from_bytes(bytes: Vec<u8>) -> Growing {
        let mut path = Growing::default();
        let (mut row, mut good) = (Row(&bytes), 0);
        while let Some(point) = path.state.read(&mut row) {
            if path.count == 0 {
                path.first = point;
            }
            path.count += 1;
            good = bytes.len() - row.0.len();
        }
        // A damaged end is cut off. The state is then the one after the last good place.
        if good < bytes.len() {
            let mut again = Growing::default();
            unpack_row(&bytes[..good]).for_each(|point| again.add(point));
            return again;
        }
        path.bytes = bytes;
        path
    }
}

/// The places in a piece that a growing path has written, from its beginning on.
pub fn unpack_row(bytes: &[u8]) -> impl Iterator<Item = Point> + '_ {
    let (mut state, mut row) = (State::default(), Row(bytes));
    std::iter::from_fn(move || state.read(&mut row))
}

/// These bytes behind the ones that are there already: their length, and then all of them compressed.
fn squeeze(mut packed: Vec<u8>, parts: &[&[u8]]) -> Vec<u8> {
    packed.number(0, parts.iter().map(|part| part.len()).sum::<usize>() as u64);
    let mut packer = DeflateEncoder::new(packed, Compression::new(6));
    for part in parts {
        let _ = packer.write_all(part); // writing into memory cannot fail
    }
    packer.finish().unwrap_or_default()
}

fn unsqueeze(mut row: Row) -> Option<Vec<u8>> {
    let length = usize::try_from(row.number(0)?).ok().filter(|&length| length <= MOST)?;
    let mut bytes = Vec::with_capacity(length.min(row.0.len() * 64));
    DeflateDecoder::new(row.0).take(length as u64 + 1).read_to_end(&mut bytes).ok()?;
    (bytes.len() == length).then_some(bytes)
}

/// A finished path, sorted by kind and compressed.
pub fn pack(points: impl Iterator<Item = Point>) -> Vec<u8> {
    let (mut state, mut kinds, mut count) = (State::default(), <[Vec<u8>; KINDS]>::default(), 0u64);
    for point in points {
        state.write(&point, &mut kinds);
        count += 1;
    }
    let mut head = Vec::new();
    head.number(0, count);
    kinds.iter().for_each(|kind| head.number(0, kind.len() as u64));
    let mut parts = vec![head.as_slice()];
    parts.extend(kinds.iter().map(Vec::as_slice));
    squeeze(vec![VERSION], &parts)
}

/// The places of a finished path. Nothing when the bytes make no sense.
pub fn unpack(packed: &[u8]) -> impl Iterator<Item = Point> {
    let (mut state, mut kinds) = (State::default(), open(packed));
    std::iter::from_fn(move || state.read(kinds.as_mut()?))
}

fn open(packed: &[u8]) -> Option<Kinds> {
    let mut row = Row(packed);
    if row.byte(0)? != VERSION {
        return None;
    }
    let bytes = unsqueeze(row)?;
    let mut head = Row(&bytes);
    head.number(0)?;
    let mut lengths = [0; KINDS];
    for length in &mut lengths {
        *length = usize::try_from(head.number(0)?).ok()?;
    }
    let mut at = [(0, 0); KINDS];
    let mut from = bytes.len() - head.0.len();
    for (kind, length) in at.iter_mut().zip(lengths) {
        let end = from.checked_add(length).filter(|&end| end <= bytes.len())?;
        *kind = (from, end);
        from = end;
    }
    Some(Kinds { bytes, at })
}

/// A flight in short, for the film of a day, the heatmap and the range: a place every 20 seconds, and more in a turn.
/// What the History table needs stands at its beginning.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct About {
    pub count: u32,                   // places in the whole path
    pub until: i64,                   // when the last one was, in tenths of a second
    pub first_altitude: Option<i32>,  // the first and the last one that is known
    pub last_altitude: Option<i32>,
}

const EVERY: i64 = 200; // tenths of a second between two places of an outline
const IN_A_TURN: i64 = 100;
const TURNED: i32 = 120; // tenths of a degree

/// The places of a path that its outline keeps: the first, the last, enough between them, and the ones that somebody needs.
pub fn thinned(points: impl Iterator<Item = Point>, needed: impl Fn(&Point) -> bool) -> impl Iterator<Item = Point> {
    let (mut kept, mut waiting, mut points): (Option<Point>, Option<Point>, _) = (None, None, points.fuse());
    std::iter::from_fn(move || loop {
        let Some(point) = points.next() else {
            return waiting.take();
        };
        let wanted = kept.is_none_or(|last| {
            let turned = match (last.track, point.track) {
                (Some(one), Some(other)) => ((one - other + 1800).rem_euclid(3600) - 1800).abs(),
                _ => 0,
            };
            point.time - last.time >= EVERY || point.time - last.time >= IN_A_TURN && turned >= TURNED
        });
        if wanted {
            (kept, waiting) = (Some(point), None);
            return Some(point);
        }
        if needed(&point) {
            waiting = None;
            return Some(point);
        }
        waiting = Some(point);
    })
}

pub fn outline(points: impl Iterator<Item = Point>, needed: impl Fn(&Point) -> bool) -> Vec<u8> {
    let mut about = About::default();
    let kept: Vec<Point> = thinned(points.inspect(|point| {
        about.count += 1;
        about.until = point.time;
        about.last_altitude = point.altitude.or(about.last_altitude);
        about.first_altitude = about.first_altitude.or(point.altitude);
    }), needed)
    .map(|point| Point { speed: None, track: None, signal: None, squawk: None, ..point })
    .collect();
    let mut packed = vec![VERSION];
    packed.number(0, u64::from(about.count));
    packed.signed(0, about.until);
    for altitude in [about.first_altitude, about.last_altitude] {
        // 0 when it is not known
        packed.number(0, altitude.map_or(0, |feet| ((i64::from(feet) << 1) ^ (i64::from(feet) >> 63)) as u64 + 1));
    }
    packed.extend(pack(kept.into_iter()));
    packed
}

/// What stands at the beginning of an outline, and its places, still packed.
pub fn read_outline(packed: &[u8]) -> Option<(About, &[u8])> {
    let mut row = Row(packed);
    if row.byte(0)? != VERSION {
        return None;
    }
    let count = u32::try_from(row.number(0)?).ok()?;
    let until = row.signed(0)?;
    let mut altitude = || -> Option<Option<i32>> {
        Some(match row.number(0)? {
            0 => None,
            value => Some(i32::try_from(((value - 1) >> 1) as i64 ^ -(((value - 1) & 1) as i64)).ok()?),
        })
    };
    let (first_altitude, last_altitude) = (altitude()?, altitude()?);
    Some((About { count, until, first_altitude, last_altitude }, row.0))
}

/// One piece of the paths of all aircraft, saved every 30 seconds: for each flight the new end of its path.
#[derive(Default)]
pub struct Slice(Vec<u8>);

impl Slice {
    /// begins: the piece is the beginning of a path, so nothing before it belongs to it.
    pub fn add(&mut self, flight: i64, begins: bool, bytes: &[u8]) {
        self.0.number(0, flight as u64);
        self.0.push(u8::from(begins));
        self.0.number(0, bytes.len() as u64);
        self.0.extend_from_slice(bytes);
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    /// The bytes for the database: when it is saved, in tenths of a second, and all the pieces.
    pub fn pack(&self, time: i64) -> Vec<u8> {
        let mut packed = vec![VERSION];
        packed.signed(0, time);
        squeeze(packed, &[&self.0])
    }
}

/// When a slice was saved, and its pieces for the function below.
pub fn open_slice(packed: &[u8]) -> Option<(i64, Vec<u8>)> {
    let mut row = Row(packed);
    if row.byte(0)? != VERSION {
        return None;
    }
    Some((row.signed(0)?, unsqueeze(row)?))
}

/// The pieces of a slice: the flight, whether its path begins here, and the bytes.
pub fn pieces(slice: &[u8]) -> impl Iterator<Item = (i64, bool, &[u8])> {
    let mut row = Row(slice);
    std::iter::from_fn(move || {
        let flight = i64::try_from(row.number(0)?).ok()?;
        let begins = row.byte(0)? == 1;
        let length = usize::try_from(row.number(0)?).ok()?;
        let (piece, rest) = (row.0.get(..length)?, &row.0[length..]);
        row.0 = rest;
        Some((flight, begins, piece))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Numbers that look random and are the same in every run.
    struct Dice(u64);

    impl Dice {
        fn roll(&mut self, sides: i64) -> i64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            (self.0 % sides as u64) as i64
        }
    }

    /// A flight as an antenna hears it: places a little beside the line, some seconds missing, callsign and altitude not always known.
    fn flight(seed: u64, count: usize) -> Vec<Point> {
        let mut dice = Dice(seed * 7919 + 1);
        let (mut time, mut lat, mut lon) = (17_986_000_000 + dice.roll(100_000), dice.roll(17_000_000) - 8_500_000, dice.roll(36_000_000) - 18_000_000);
        let (mut north, mut east, mut altitude, mut track) = (dice.roll(400) - 200, dice.roll(400) - 200, dice.roll(40_000), dice.roll(3600));
        (0..count)
            .map(|i| {
                let ticks = match dice.roll(30) { 0 => 1 + dice.roll(5000), 1 => 7 + dice.roll(20), _ => 9 + dice.roll(3) };
                time += ticks;
                if dice.roll(50) == 0 {
                    (north, east) = (dice.roll(400) - 200, dice.roll(400) - 200);
                }
                lat = (lat + north * ticks / 10).clamp(-9_000_000, 9_000_000);
                lon = (lon + east * ticks / 10 + 18_000_000).rem_euclid(36_000_000) - 18_000_000;
                altitude = (altitude + (dice.roll(5) - 2) * 25 + i64::from(dice.roll(40) == 0) * 7).max(0);
                track = (track + dice.roll(41) - 20).rem_euclid(3600);
                Point {
                    time,
                    lat: (lat + dice.roll(7) - 3).clamp(-9_000_000, 9_000_000) as i32,
                    lon: (lon + dice.roll(7) - 3).clamp(-18_000_000, 18_000_000) as i32,
                    altitude: (dice.roll(20) > 0).then_some(altitude as i32),
                    speed: (dice.roll(20) > 0).then(|| 4500 + dice.roll(9) as i32),
                    track: (dice.roll(20) > 0).then_some(track as i32),
                    signal: Some(-200 - dice.roll(60) as i32),
                    squawk: (i > 5).then_some((dice.roll(100) / 99 * 7700) as u16),
                    callsign: Short::new(if i > 9 { "TEST123" } else { "" }).unwrap(),
                }
            })
            .collect()
    }

    #[test]
    fn a_path_comes_back_as_it_was() {
        for seed in 0..300 {
            let points = flight(seed, 1 + seed as usize * 3);
            let mut growing = Growing::default();
            points.iter().for_each(|&point| growing.add(point));
            assert_eq!(growing.points().collect::<Vec<_>>(), points, "growing, flight {seed}");
            assert_eq!(unpack(&pack(points.iter().copied())).collect::<Vec<_>>(), points, "packed, flight {seed}");
            assert_eq!((growing.first, growing.last(), growing.count), (points[0], points.last().copied(), points.len()));
        }
    }

    #[test]
    fn a_path_goes_on_after_a_restart() {
        let points = flight(5, 400);
        let mut all = Growing::default();
        points[..250].iter().for_each(|&point| all.add(point));
        let mut again = Growing::from_bytes(all.bytes().to_vec());
        points[250..].iter().for_each(|&point| { all.add(point); again.add(point); });
        assert_eq!(all.bytes(), again.bytes());
        assert_eq!(again.count, 400);
        // Cut in the middle of a place: that place is gone, all before it are there.
        let cut = Growing::from_bytes(all.bytes()[..all.bytes().len() - 2].to_vec());
        assert_eq!(cut.count, 399);
        assert_eq!(cut.points().collect::<Vec<_>>(), points[..399]);
    }

    #[test]
    fn a_calm_flight_needs_few_bytes() {
        let points: Vec<Point> = flight(3, 1).into_iter().cycle().take(3000).enumerate()
            .map(|(i, point)| Point { time: point.time + i as i64 * 10, lat: point.lat / 2 + i as i32 * 150 + i as i32 * 7 % 5, lon: point.lon / 2 + i as i32 * 90 + i as i32 * 3 % 5, altitude: Some(37000), speed: Some(4500 + i as i32 / 50 % 4), track: Some(300), ..point })
            .collect();
        let (path, outline) = (pack(points.iter().copied()).len(), outline(points.iter().copied(), |_| false).len());
        assert!(path < 3000 * 3, "{path} bytes for the path");
        assert!(outline < 1200, "{outline} bytes for the outline");
    }

    #[test]
    fn an_outline_keeps_both_ends_and_the_turns() {
        let points = flight(11, 2000);
        let packed = outline(points.iter().copied(), |_| false);
        let (about, places) = read_outline(&packed).unwrap();
        let kept: Vec<Point> = unpack(places).collect();
        assert_eq!((about.count, about.until), (2000, points[1999].time));
        assert_eq!(about.first_altitude, points.iter().find_map(|point| point.altitude));
        assert_eq!(about.last_altitude, points.iter().rev().find_map(|point| point.altitude));
        assert_eq!((kept[0].time, kept[kept.len() - 1].time), (points[0].time, points[1999].time));
        let missing = |after: i64, before: i64| points.iter().filter(|point| point.time > after && point.time < before).any(|point| point.time - after >= EVERY);
        assert!(!kept.windows(2).any(|two| missing(two[0].time, two[1].time)), "a gap in the outline");
    }

    #[test]
    fn pieces_come_back_in_order() {
        let mut slice = Slice::default();
        slice.add(7, true, b"abc");
        slice.add(300_000, false, b"");
        slice.add(8, false, b"z");
        let (time, bytes) = open_slice(&slice.pack(17_986_000_123)).unwrap();
        assert_eq!(time, 17_986_000_123);
        assert_eq!(pieces(&bytes).collect::<Vec<_>>(), [(7, true, &b"abc"[..]), (300_000, false, b""), (8, false, b"z")]);
        assert_eq!(pieces(&bytes[..4]).count(), 0);
    }

    #[test]
    fn nonsense_never_stops_the_program() {
        let good = outline(flight(2, 300).into_iter(), |_| false);
        let path = pack(flight(2, 300).into_iter());
        let mut dice = Dice(99);
        for _ in 0..20_000 {
            for original in [&good, &path] {
                let mut bad = original.clone();
                for _ in 0..1 + dice.roll(4) {
                    let at = dice.roll(bad.len() as i64) as usize;
                    bad[at] = dice.roll(256) as u8;
                }
                bad.truncate(1 + dice.roll(bad.len() as i64) as usize);
                assert!(unpack(&bad).count() < 100_000);
                if let Some((_, places)) = read_outline(&bad) {
                    assert!(unpack(places).count() < 100_000);
                }
                let _ = Growing::from_bytes(bad.clone()).count;
                pieces(&bad).count();
                let _ = open_slice(&bad);
            }
        }
    }
}
