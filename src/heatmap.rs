//! The heatmap: how many flights passed over each spot in the last days.
//!
//! The land around the station is divided into small squares, usually a little less than a kilometre wide. Every flight
//! draws a line from one saved place to the next, and each square counts the lines through it, separately for the four
//! altitude colours of the map. The page gets the finished squares in one small answer and only has to colour them.
//!
//! Nothing is saved. The squares need 1 to 3 MB for some seconds, the finished answer up to 0.1 MB.

use crate::paths::Point;
use crate::store::{self, Fallible, Flight, Reader, FLIGHT};
use flate2::{write::GzEncoder, Compression};
use serde_json::json;
use std::io::Write;

pub const DAYS: f64 = 7.0; // never more, however long the history is
const BANDS: [i32; 3] = [10000, 25000, 35000]; // feet: between the four altitude colours
const SQUARES: f64 = 600.0 * 600.0; // at most, for each of the four
const FINEST: f64 = 0.3; // kilometres
const EARTH: f64 = 40075.017; // kilometres around the equator
const CLOSE: f64 = 9.8; // seconds: places that follow sooner make no better line, only more work
const GAP: f64 = 150.0; // seconds without a place: nobody knows what the aircraft did
const FASTEST: f64 = 0.4; // kilometres a second
const PART: u16 = 8; // a line between two squares counts for both, in eighths
const STEPS: f64 = 10.0; // of the colours for every doubling

/// How far east a place is on the map of the world, from 0 to 1.
fn across(lon: f64) -> f64 {
    (lon + 180.0) / 360.0
}

/// How far south a place is on the map of the world, from 0 to 1. The map is square, as all web maps are.
fn down(lat: f64) -> f64 {
    0.5 - lat.clamp(-85.0, 85.0).to_radians().tan().asinh() / std::f64::consts::TAU
}

/// The part of the world that is drawn: its left and upper edge, width and height, all in squares, and the number of
/// squares around the world.
#[derive(Clone, Copy, Debug)]
struct Frame {
    left: i64,
    top: i64,
    width: usize,
    height: usize,
    around: f64,
}

/// Where the aircraft were: south, west, north and east.
type Box4 = (f64, f64, f64, f64);

fn frame(lat: f64, lon: f64, reach: f64, edge: Option<Box4>) -> Frame {
    let high = reach / 111.0;
    let wide = reach / 111.0 / (lat.abs() + high).min(84.0).to_radians().cos();
    let (mut south, mut west, mut north, mut east) = (lat - high, lon - wide, lat + high, lon + wide);
    let most = (SQUARES / ((across(east) - across(west)) * (down(south) - down(north)))).sqrt();
    let around = most.min(EARTH * lat.to_radians().cos() / FINEST).trunc();
    if let Some(edge) = edge {
        let room = 0.1; // degrees: a path may bend outwards a little between its two ends
        (south, west, north, east) = (south.max(edge.0 - room), west.max(edge.1 - room), north.min(edge.2 + room), east.min(edge.3 + room));
    }
    let (left, top) = ((across(west) * around) as i64 - 1, (down(north) * around) as i64 - 1);
    Frame { left, top, width: ((across(east) * around) as i64 + 3 - left) as usize, height: ((down(south) * around) as i64 + 3 - top) as usize, around }
}

/// The squares, each counted in eighths of a flight.
struct Squares {
    frame: Frame,
    counts: Vec<u16>,
    lon: f64,
    middle: (f64, f64),
    fastest: f64,
    first: Option<f64>,
}

impl Squares {
    fn new(frame: Frame, lat: f64, lon: f64) -> Squares {
        Squares {
            frame,
            counts: vec![0; 4 * frame.width * frame.height],
            lon,
            middle: (across(lon) * frame.around - frame.left as f64, 0.5 * frame.around - frame.top as f64),
            fastest: (FASTEST * frame.around / EARTH / lat.to_radians().cos()).powi(2), // squares a second, squared
            first: None,
        }
    }

    /// Draw the line of one flight.
    fn draw(&mut self, points: impl Iterator<Item = Point>) {
        let mut last: Option<(f64, f64, f64)> = None;
        for point in points {
            let (moment, (lat, lon)) = (point.moment(), point.place());
            if last.is_some_and(|(before, ..)| moment - before < CLOSE) {
                continue;
            }
            self.first = Some(self.first.map_or(moment, |first| first.min(moment)));
            let x = self.middle.0 + ((lon - self.lon + 540.0).rem_euclid(360.0) - 180.0) * self.frame.around / 360.0;
            let y = self.middle.1 - lat.to_radians().tan().asinh() * self.frame.around / std::f64::consts::TAU;
            if let (Some((before, x0, y0)), Some(feet)) = (last, point.altitude) {
                self.line(moment - before, (x0, y0), (x, y), feet);
            }
            last = Some((moment, x, y));
        }
    }

    fn line(&mut self, passed: f64, (x0, y0): (f64, f64), (x, y): (f64, f64), feet: i32) {
        let (right, down_by) = (x - x0, y - y0);
        let (width, east, south) = (self.frame.width, self.frame.width as f64 - 1.0, self.frame.height as f64 - 1.0);
        // Farther than an aircraft can fly in this time: one of the two places is wrong.
        if passed > GAP || right * right + down_by * down_by > self.fastest * (passed + 5.0).powi(2) {
            return;
        }
        let inside = |x: f64, y: f64| (1.0..east).contains(&x) && (1.0..south).contains(&y);
        if !inside(x, y) || !inside(x0, y0) {
            return;
        }
        let band = BANDS.iter().filter(|&&band| feet >= band).count() * width * self.frame.height;
        // One step for each column, or for each row if it goes more down than to the right. There the line passes between
        // two squares, and each of them gets its share.
        let (slope, step, beside, begin, end, side) = if right.abs() >= down_by.abs() {
            if right == 0.0 {
                return;
            }
            let (begin, end, side) = if right > 0.0 { (x0, x, y0) } else { (x, x0, y) };
            (down_by / right, 1, width, begin, end, side)
        } else {
            let (begin, end, side) = if down_by > 0.0 { (y0, y, x0) } else { (y, y0, x) };
            (right / down_by, width, 1, begin, end, side)
        };
        for square in begin.ceil() as usize..end.ceil() as usize {
            let exact = side + (square as f64 - begin) * slope;
            let share = ((exact.fract() * f64::from(PART)) as u16).min(PART - 1);
            let at = band + square * step + exact as usize * beside;
            for (at, part) in [(at, PART - share), (at + beside, share)] {
                if let Some(count) = self.counts.get_mut(at) {
                    *count = count.saturating_add(part);
                }
            }
        }
    }

    /// How many flights, as one byte: ten steps for every doubling. Nothing for the outermost edge of a single flight.
    fn code(eighths: u16) -> u8 {
        if eighths < 2 { 0 } else { (STEPS * (1.0 + f64::from(eighths) / f64::from(PART)).log2()).round_ties_even() as u8 }
    }

    /// The answer for the page: one line of JSON, then the squares, colour by colour and row by row. Packed with gzip.
    fn pack(&self, since: f64, flights: i64) -> Fallible<Option<Vec<u8>>> {
        let Frame { left, top, width, height, around } = self.frame;
        let one = width * height;
        let (mut rows, mut columns) = ((usize::MAX, 0), (usize::MAX, 0));
        for (at, _) in self.counts.iter().enumerate().filter(|(_, count)| **count > 0) {
            let (row, column) = (at % one / width, at % width);
            rows = (rows.0.min(row), rows.1.max(row + 1));
            columns = (columns.0.min(column), columns.1.max(column + 1));
        }
        if rows.1 == 0 {
            return Ok(None);
        }
        let about = json!({
            "available": true, "since": self.first.unwrap_or(since).round() as i64, "flights": flights, "left": left + columns.0 as i64, "top": top + rows.0 as i64,
            "width": columns.1 - columns.0, "height": rows.1 - rows.0, "around": around as i64,
        });
        let mut packer = GzEncoder::new(Vec::new(), Compression::new(6));
        writeln!(packer, "{about}")?;
        let mut line = Vec::with_capacity(columns.1 - columns.0);
        for band in 0..4 {
            for row in rows.0..rows.1 {
                let from = band * one + row * width;
                line.clear();
                line.extend(self.counts[from + columns.0..from + columns.1].iter().map(|&count| Self::code(count)));
                packer.write_all(&line)?;
            }
        }
        Ok(Some(packer.finish()?))
    }
}

/// The heatmap since this moment, or None while there is nothing to draw.
pub fn make(reader: &Reader, (lat, lon): (f64, f64), since: f64) -> Fallible<Option<Vec<u8>>> {
    let number = |row: &rusqlite::Row, column| store::number(row, column);
    let (reach, flights, south, north, west, east) = reader.conn.query_row(
        "SELECT MAX(max_distance_nm), COUNT(*), MIN(MIN(first_latitude, last_latitude)), MAX(MAX(first_latitude, last_latitude)),
                MIN(MIN(first_longitude, last_longitude)), MAX(MAX(first_longitude, last_longitude)) FROM flight_sessions WHERE last_seen >= ?",
        [since],
        |row| Ok((number(row, 0)?, row.get::<_, i64>(1)?, number(row, 2)?, number(row, 3)?, number(row, 4)?, number(row, 5)?)),
    )?;
    let Some(reach) = reach.filter(|&reach| reach > 0.0) else { return Ok(None) };
    // Near the date line one flight ends at 179 and the next one at -179: then the box is of no use.
    let edge = match (south, west, north, east) {
        (Some(south), Some(west), Some(north), Some(east)) if east - west <= 180.0 => Some((south, west, north, east)),
        _ => None,
    };
    let mut squares = Squares::new(frame(lat, lon, (reach * 1.852 + 5.0).min(740.0), edge), lat, lon);
    let mut query = reader.conn.prepare(&format!("SELECT {FLIGHT} FROM flight_sessions WHERE last_seen >= ? ORDER BY id"))?;
    let mut rows = query.query([since])?;
    let mut path: Vec<Point> = Vec::new();
    while let Some(row) = rows.next()? {
        path.clear();
        reader.outline(&Flight::read(row)?, |point| path.push(point), |_| ())?;
        squares.draw(path.iter().copied().filter(|point| point.moment() >= since));
    }
    squares.pack(since, flights)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_line_counts_once_in_every_square() {
        let frame = Frame { left: 0, top: 0, width: 40, height: 30, around: 100_000.0 };
        let mut squares = Squares::new(frame, 0.0, 0.0);
        squares.line(20.0, (2.0, 5.25), (12.0, 5.25), 0);
        let row = |row: usize| squares.counts[row * 40..row * 40 + 40].to_vec();
        assert_eq!((row(5)[2..12].to_vec(), row(6)[2..12].to_vec()), (vec![6; 10], vec![2; 10]));
        assert_eq!(squares.counts.iter().map(|&count| u32::from(count)).sum::<u32>(), 80);
        // The other way it is the same line, and high up it has another colour.
        squares.line(20.0, (12.0, 5.25), (2.0, 5.25), 36000);
        assert_eq!(squares.counts[3 * 1200 + 5 * 40 + 2..3 * 1200 + 5 * 40 + 12], [6; 10]);
        squares.line(20.0, (3.0, 2.0), (3.0, 12.0), 0);
        assert_eq!(squares.counts[8 * 40 + 3], 8);
    }

    #[test]
    fn what_cannot_be_is_left_out() {
        let mut squares = Squares::new(Frame { left: 0, top: 0, width: 40, height: 30, around: 100_000.0 }, 0.0, 0.0);
        squares.line(200.0, (2.0, 5.0), (12.0, 5.0), 0);
        squares.line(1.0, (2.0, 5.0), (39.0, 5.0), 0);
        squares.line(20.0, (2.0, 5.0), (60.0, 5.0), 0);
        assert!(squares.pack(0.0, 0).unwrap().is_none());
        assert_eq!((Squares::code(0), Squares::code(1), Squares::code(8), Squares::code(24)), (0, 0, 10, 20));
        assert_eq!(Squares::code(u16::MAX), 130);
    }

    #[test]
    fn the_frame_holds_the_station_and_what_it_hears() {
        let frame = frame(50.0, 10.0, 300.0, Some((48.0, 7.0, 52.0, 13.0)));
        let x = across(10.0) * frame.around - frame.left as f64;
        assert!(x > 1.0 && x < frame.width as f64 && frame.width * frame.height <= 360_000, "{frame:?}");
    }
}
