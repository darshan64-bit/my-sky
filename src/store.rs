//! The database: its tables, and how the positions of a flight are read from it.
//!
//! The table positions has three kinds of rows:
//!   - one for each finished flight, with its whole path packed in two columns (see paths.rs). The other columns hold its
//!     first position. A flight of many hours has several of them.
//!   - some with an empty icao: every 30 seconds one of them gets the new positions of all aircraft in range. They are
//!     only needed for flights in progress, and are used again and again.
//!   - from versions before 0.10, one for each position. They stay as they are until they are too old.

use crate::paths::{self, Point};
use crate::short::Short;
use crate::sky::{self, Sky, View};
use rusqlite::{params, types::ValueRef, Connection, OpenFlags, OptionalExtension, Row};
use std::collections::HashMap;
use std::path::Path;
use std::sync::Mutex;
use std::time::Duration;

pub type Fallible<T> = Result<T, Box<dyn std::error::Error + Send + Sync>>;

const FLIGHTS: &str = "
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    icao TEXT NOT NULL,
    callsign TEXT,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    altitude_ft INTEGER,
    speed_kt INTEGER,
    heading_deg REAL,
    vertical_rate_fpm INTEGER,
    rssi REAL,
    distance_nm REAL,
    squawk TEXT,
    outline BLOB,
    path BLOB
);
CREATE TABLE IF NOT EXISTS flight_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    icao TEXT NOT NULL,
    callsign TEXT,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    first_latitude REAL,
    first_longitude REAL,
    last_latitude REAL,
    last_longitude REAL,
    max_distance_nm REAL DEFAULT 0,
    max_altitude_ft INTEGER DEFAULT 0,
    max_speed_kt INTEGER DEFAULT 0,
    total_positions INTEGER DEFAULT 0,
    min_altitude_ft INTEGER
);
CREATE INDEX IF NOT EXISTS idx_positions_icao_time ON positions(icao, timestamp);
CREATE INDEX IF NOT EXISTS idx_flight_sessions_last_seen ON flight_sessions(last_seen);
";

const COUNTS: &str = "
CREATE TABLE IF NOT EXISTS records (
    name TEXT PRIMARY KEY,
    value REAL,
    happened REAL,
    icao TEXT,
    callsign TEXT
);
-- Flights that are already deleted, by the hour in which they began.
CREATE TABLE IF NOT EXISTS flight_counts (
    day REAL,
    hour INTEGER,
    flights INTEGER,
    PRIMARY KEY (day, hour)
);
-- The farthest distance in each direction, today and yesterday.
CREATE TABLE IF NOT EXISTS reach (
    day REAL,
    direction INTEGER,
    km REAL,
    PRIMARY KEY (day, direction)
);
";

const TIDY: &str = "
-- Versions before 0.10 had these two as well. Every aircraft in range changed another page of them, every time.
DROP INDEX IF EXISTS idx_positions_time;
DROP INDEX IF EXISTS idx_flight_sessions_icao_time;
-- Nothing has read or filled this one for a long time.
DROP TABLE IF EXISTS aircraft;
-- Versions before 0.9.30 also made these tables, but never put anything into them.
DROP TABLE IF EXISTS aircraft_metadata;
DROP TABLE IF EXISTS airline_metadata;
DROP TABLE IF EXISTS airport_metadata;
DROP TABLE IF EXISTS flight_metadata;
DROP TABLE IF EXISTS flight_session_metadata;
";

/// Open the database for writing, and bring its tables up to date. Only the recorder does this.
///
/// shared: other programs know this database as well. Then only the two columns for the paths are added, and nothing is removed.
pub fn open(file: &Path, shared: bool) -> Fallible<Connection> {
    let conn = Connection::open(file)?;
    conn.busy_timeout(Duration::from_secs(10))?;
    // WAL: the website reads while the recorder writes. A page is written to the card twice at most, some time later.
    conn.execute_batch("PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL; PRAGMA cache_size = -512;")?;
    for (table, column, kind) in [("flight_sessions", "min_altitude_ft", "INTEGER"), ("positions", "outline", "BLOB"), ("positions", "path", "BLOB")] {
        let there = |what: &str| -> rusqlite::Result<bool> {
            conn.query_row(&format!("SELECT EXISTS (SELECT 1 FROM pragma_table_info('{table}') WHERE name = ?1 OR ?1 = '')"), [what], |row| row.get(0))
        };
        if there("")? && !there(column)? {
            conn.execute_batch(&format!("ALTER TABLE {table} ADD COLUMN {column} {kind}"))?;
        }
    }
    conn.execute_batch(FLIGHTS)?;
    if shared {
        conn.execute_batch("PRAGMA temp_store = MEMORY")?;
        counts_in_memory(&conn)?;
    } else {
        conn.execute_batch(COUNTS)?;
        conn.execute_batch(TIDY)?;
    }
    Ok(conn)
}

/// The tables for records and for stations without a history, for as long as this connection is open. A shared database does not have them.
pub fn counts_in_memory(conn: &Connection) -> rusqlite::Result<()> {
    conn.execute_batch(&COUNTS.replace("CREATE TABLE IF NOT EXISTS", "CREATE TEMP TABLE"))?;
    conn.execute_batch("INSERT INTO records (name, value) SELECT name, CAST(strftime('%s', 'now') AS REAL) FROM (SELECT 'since' AS name UNION SELECT 'counted')")
}

/// A number in a column. Rows from before 19 December 2026 may hold the word "ground" as an altitude.
pub fn number(row: &Row, column: usize) -> rusqlite::Result<Option<f64>> {
    Ok(match row.get_ref(column)? {
        ValueRef::Integer(value) => Some(value as f64),
        ValueRef::Real(value) => Some(value),
        ValueRef::Text(b"ground") => Some(0.0),
        _ => None,
    })
}

pub fn text(row: &Row, column: usize) -> rusqlite::Result<Short> {
    Ok(match row.get_ref(column)? {
        ValueRef::Text(text) => std::str::from_utf8(text).ok().and_then(Short::new).unwrap_or_default(),
        _ => Short::default(),
    })
}

/// A flight in the table flight_sessions.
#[derive(Clone, Debug, Default)]
pub struct Flight {
    pub id: i64,
    pub icao: Short,
    pub callsign: Short,
    pub first_seen: f64,
    pub last_seen: f64,
    pub first: Option<(f64, f64)>,
    pub last: Option<(f64, f64)>,
    pub max_distance: f64, // nautical miles
    pub max_altitude: f64,
    pub max_speed: f64,
    pub min_altitude: Option<f64>,
    pub positions: i64,
}

pub const FLIGHT: &str = "id, icao, callsign, first_seen, last_seen, first_latitude, first_longitude, last_latitude, last_longitude, max_distance_nm, max_altitude_ft, max_speed_kt, min_altitude_ft, total_positions";

impl Flight {
    /// From a row with the columns of FLIGHT.
    pub fn read(row: &Row) -> rusqlite::Result<Flight> {
        Ok(Flight {
            id: row.get(0)?,
            icao: text(row, 1)?,
            callsign: text(row, 2)?,
            first_seen: row.get(3)?,
            last_seen: row.get(4)?,
            first: number(row, 5)?.zip(number(row, 6)?),
            last: number(row, 7)?.zip(number(row, 8)?),
            max_distance: number(row, 9)?.unwrap_or(0.0),
            max_altitude: number(row, 10)?.unwrap_or(0.0),
            max_speed: number(row, 11)?.unwrap_or(0.0),
            min_altitude: number(row, 12)?,
            positions: row.get::<_, Option<i64>>(13)?.unwrap_or(0),
        })
    }
}

pub fn flight(conn: &Connection, id: i64) -> rusqlite::Result<Option<Flight>> {
    conn.prepare_cached(&format!("SELECT {FLIGHT} FROM flight_sessions WHERE id = ?"))?.query_row([id], Flight::read).optional()
}

fn whole(value: Option<f64>) -> Option<i32> {
    value.map(|value| value.round() as i32)
}

/// A position that has a row of its own, as versions before 0.10 saved them.
fn single(row: &Row) -> rusqlite::Result<Point> {
    Ok(Point {
        time: (row.get::<_, f64>(0)? * 10.0).round() as i64,
        lat: (row.get::<_, f64>(1)? * 1e5).round() as i32,
        lon: (row.get::<_, f64>(2)? * 1e5).round() as i32,
        altitude: whole(number(row, 3)?),
        speed: number(row, 4)?.map(paths::tenths),
        track: number(row, 5)?.map(paths::tenths),
        signal: number(row, 6)?.map(paths::tenths),
        squawk: text(row, 7)?.as_str().parse().ok(),
        callsign: text(row, 8)?,
    })
}

const POINT: &str = "timestamp, latitude, longitude, altitude_ft, speed_kt, heading_deg, rssi, squawk, callsign";

/// Everything that is saved about the way of a flight, the oldest position first.
pub fn path(conn: &Connection, icao: &str, from: f64, to: f64, mut take: impl FnMut(Point)) -> rusqlite::Result<()> {
    let mut query = conn.prepare_cached(&format!("SELECT {POINT}, path FROM positions WHERE icao = ? AND timestamp BETWEEN ? AND ? ORDER BY timestamp"))?;
    let mut rows = query.query((icao, from - 0.06, to + 0.06))?;
    while let Some(row) = rows.next()? {
        match row.get_ref(9)? {
            ValueRef::Blob(packed) => paths::unpack(packed).for_each(&mut take),
            _ => take(single(row)?),
        }
    }
    Ok(())
}

/// The same in short, with a place about every 20 seconds: for each part of a flight the number of its positions, and the
/// places. That is all the film, the heatmap and the range need, and it is quick. Flights of older versions have only single
/// positions, and of a flight in progress all are in memory: then they all come.
pub fn outline(conn: &Connection, icao: &str, from: f64, to: f64, mut take: impl FnMut(Point), mut count: impl FnMut(u32)) -> rusqlite::Result<()> {
    let mut query = conn.prepare_cached(&format!("SELECT {POINT}, outline FROM positions WHERE icao = ? AND timestamp BETWEEN ? AND ? ORDER BY timestamp"))?;
    let mut rows = query.query((icao, from - 0.06, to + 0.06))?;
    while let Some(row) = rows.next()? {
        if let ValueRef::Blob(packed) = row.get_ref(9)? {
            if let Some((about, places)) = paths::read_outline(packed) {
                count(about.count);
                paths::unpack(places).for_each(&mut take);
            }
            continue;
        }
        count(1);
        take(single(row)?);
    }
    Ok(())
}

/// The first and the last altitude that is known of a flight, as far as it is saved.
pub fn end_altitudes(conn: &Connection, icao: &str, from: f64, to: f64) -> rusqlite::Result<Option<(f64, f64)>> {
    // From each end only as far as the first row that knows an altitude: flights of older versions have many rows.
    let end = |way: &str, first: bool| -> rusqlite::Result<Option<f64>> {
        let mut query = conn.prepare_cached(&format!("SELECT altitude_ft, outline FROM positions WHERE icao = ? AND timestamp BETWEEN ? AND ? ORDER BY timestamp {way}"))?;
        let mut rows = query.query((icao, from - 0.06, to + 0.06))?;
        while let Some(row) = rows.next()? {
            let altitude = match row.get_ref(1)? {
                ValueRef::Blob(packed) => paths::read_outline(packed).and_then(|(about, _)| if first { about.first_altitude } else { about.last_altitude }).map(f64::from),
                _ => number(row, 0)?,
            };
            if altitude.is_some() {
                return Ok(altitude);
            }
        }
        Ok(None)
    };
    Ok(end("ASC", true)?.zip(end("DESC", false)?))
}

/// Reads the database for the website, together with the flights in progress. Of these the database has only what is
/// needed after a power cut, so the rest comes from memory. A query of the table flight_sessions gets both.
pub struct Reader {
    pub conn: Connection,
    in_progress: HashMap<i64, View>,
}

impl Reader {
    pub fn open(file: &Path, sky: &Mutex<Sky>) -> Fallible<Reader> {
        // First the memory, then the database: what is saved between the two is in both of them, never in none.
        let in_progress: HashMap<i64, View> = sky::lock(sky).view().into_iter().map(|view| (view.about.id, view)).collect();
        let conn = Connection::open_with_flags(file, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
        conn.busy_timeout(Duration::from_secs(15))?;
        conn.execute_batch(&format!(
            "PRAGMA cache_size = -256; PRAGMA temp_store = MEMORY;
             BEGIN;
             CREATE TEMP TABLE in_progress AS SELECT {FLIGHT} FROM flight_sessions LIMIT 0;
             CREATE TEMP VIEW flight_sessions AS SELECT {FLIGHT} FROM temp.in_progress
                 UNION ALL SELECT {FLIGHT} FROM main.flight_sessions WHERE id NOT IN (SELECT id FROM temp.in_progress);"))?;
        {
            let mut add = conn.prepare("INSERT INTO temp.in_progress VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")?;
            for View { about, .. } in in_progress.values() {
                let ((lat1, lon1), (lat2, lon2)) = (about.first.unwrap_or_default(), about.last.unwrap_or_default());
                add.execute(params![
                    about.id, about.icao.as_str(), about.callsign.some(), about.first_seen, about.last_seen, lat1, lon1, lat2, lon2,
                    about.max_distance, about.max_altitude, about.max_speed, about.min_altitude, about.positions])?;
            }
        }
        conn.execute_batch("COMMIT")?;
        Ok(Reader { conn, in_progress })
    }

    pub fn in_progress(&self) -> &HashMap<i64, View> {
        &self.in_progress
    }

    /// The whole way of a flight, the oldest position first.
    pub fn path(&self, flight: &Flight, mut take: impl FnMut(Point)) -> rusqlite::Result<()> {
        let mut last = i64::MIN;
        path(&self.conn, flight.icao.as_str(), flight.first_seen, flight.last_seen, |point| {
            last = point.time;
            take(point);
        })?;
        if let Some(view) = self.in_progress.get(&flight.id) {
            view.points().filter(|point| point.time > last).for_each(take);
        }
        Ok(())
    }

    /// The same in short, see above.
    pub fn outline(&self, flight: &Flight, mut take: impl FnMut(Point), mut count: impl FnMut(u32)) -> rusqlite::Result<()> {
        let mut last = i64::MIN;
        outline(&self.conn, flight.icao.as_str(), flight.first_seen, flight.last_seen, |point| {
            last = point.time;
            take(point);
        }, &mut count)?;
        if let Some(view) = self.in_progress.get(&flight.id) {
            count(view.paths.iter().map(|path| path.count as u32).sum());
            view.points().filter(|point| point.time > last).for_each(take);
        }
        Ok(())
    }

    /// The first and the last altitude that is known of a flight.
    pub fn end_altitudes(&self, flight: &Flight) -> rusqlite::Result<Option<(f64, f64)>> {
        let mut ends = end_altitudes(&self.conn, flight.icao.as_str(), flight.first_seen, flight.last_seen)?;
        if let Some(view) = self.in_progress.get(&flight.id) {
            for feet in view.points().filter_map(|point| point.altitude).map(f64::from) {
                ends = Some((ends.map_or(feet, |(first, _)| first), feet));
            }
        }
        Ok(ends)
    }
}
