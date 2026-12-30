//! The answers to everything that the page asks for.

use crate::fetch::{encoded, Client};
use crate::film;
use crate::geo::{bearing, distance_km, distance_nm};
use crate::records;
use crate::receiver;
use crate::routes::{self, Spot};
use crate::settings::{self, Answers, Settings, MOST_DAYS, SWITCHES, UPDATE_SWITCH};
use crate::short::Short;
use crate::sky::lock as lock_sky;
use crate::station;
use crate::store::{Fallible, Flight, FLIGHT};
use crate::website::{gzip, lock, App, Query, Reply};
use crate::clock;
use hyper::body::Bytes;
use hyper::StatusCode;
use rusqlite::types::Value as Sql;
use rusqlite::params_from_iter;
use serde::Serialize;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fmt::Write;
use std::net::{IpAddr, Ipv6Addr};
use std::sync::Arc;
use std::time::Duration;

const HISTORY_OFF: &str = "The history is switched off.";
const PAGE_MOST: i64 = 100; // flights in one answer
const REPLAY_MOST: usize = 20_000; // positions in one answer: five and a half hours with one every second
const TRACK_MOST: usize = 250; // positions
const FARTHEST_BACK: f64 = 10.0; // kilometres, to see where an aircraft is heading
const LOOKUP: Duration = Duration::from_secs(10);

fn not_found(text: &str) -> Reply {
    Reply::error(StatusCode::NOT_FOUND, text)
}

fn data(body: Bytes) -> Reply {
    Reply::packed("application/octet-stream", body)
}

fn rounded(value: f64, digits: i32) -> f64 {
    let by = 10f64.powi(digits);
    (value * by).round() / by
}

// ---------- The map ----------

/// Aircraft in range now: what the receiver says, with a callsign, and with type and registration. Made once for each list.
pub fn live(app: &Arc<App>, tasks: &tokio::runtime::Handle) -> Reply {
    let now = app.newest();
    let packed = now.answer.get_or_init(|| {
        let planes = &now.list.planes;
        let known = app.lists.on_the_map(planes.iter().filter(|plane| !plane.known).map(|plane| plane.icao), tasks);
        let names: Vec<Short> = {
            let sky = lock_sky(&app.sky);
            planes.iter().map(|plane| if plane.callsign.is_empty() { sky.callsign(plane.icao) } else { plane.callsign }).collect()
        };
        let mut text = String::with_capacity(planes.len() * 600);
        text.push('[');
        for (plane, callsign) in planes.iter().zip(names) {
            if text.len() > 1 {
                text.push(',');
            }
            let raw = now.list.text(plane);
            let without = plane.wrong_place.then(|| without_place(raw)).flatten();
            let raw = without.as_deref().unwrap_or(raw).trim_end();
            text.push_str(raw.strip_suffix('}').unwrap_or("{"));
            let mut add = |name: &str, value: Option<&str>| {
                let comma = if text.ends_with('{') { "" } else { "," };
                let _ = write!(text, "{comma}\"{name}\":{}", json!(value)); // writing into memory cannot fail
            };
            add("callsign", callsign.some());
            if let Some(known) = known.get(&plane.icao) {
                // A later entry counts, so only what the receiver does not know is added.
                let has = |name: &str| raw.contains(name);
                for (name, value) in [("r", &known.registration), ("t", &known.kind)] {
                    if value.is_some() && !has(&format!("\"{name}\":\"")) {
                        add(name, value.as_deref());
                    }
                }
            }
            text.push('}');
        }
        text.push(']');
        gzip(text.as_bytes(), 5)
    });
    Reply::packed("application/json", packed.clone())
}

/// An aircraft that says it is where this station cannot hear it.
fn without_place(raw: &str) -> Option<String> {
    let mut all: Map<String, Value> = serde_json::from_str(raw).ok()?;
    ["lat", "lon", "seen_pos"].iter().for_each(|name| { all.remove(*name); });
    serde_json::to_string(&all).ok()
}

/// The route of an aircraft on the map, or registration, type and route of a flight in History.
///
/// For an aircraft on the map the page sends its position. Its registration and type are in /api/live already. The flight
/// number is never taken from the page: so only flights that were received can be looked up.
pub async fn details(app: &Arc<App>, query: Query) -> Reply {
    let (icao, callsign, spots, past) = if let Some(id) = query.get("session_id") {
        let (id, beside) = (id.trim().parse::<i64>().unwrap_or(-1), app.clone());
        let found = tokio::task::spawn_blocking(move || past_flight(&beside, id).ok().flatten()).await.ok().flatten();
        let Some((flight, spots)) = found else { return not_found("Not found") };
        (flight.icao, flight.callsign, spots, true)
    } else {
        let icao = Short::new(query.text("icao")).unwrap_or_default();
        let place = query.number("lat").zip(query.number("lon"));
        let listed = app.newest().list.planes.iter().find(|plane| plane.icao == icao).map(|plane| plane.callsign).filter(|name| !name.is_empty());
        let callsign = listed.unwrap_or_else(|| lock_sky(&app.sky).callsign(icao));
        let track = query.number("track").or_else(|| heading(app, icao));
        (icao, callsign, place.map(|(lat, lon)| Spot { lat, lon, track, altitude: query.number("alt") }).into_iter().collect(), false)
    };

    let route = async {
        if spots.is_empty() {
            return None;
        }
        let legs = tokio::time::timeout(LOOKUP, app.lists.legs(callsign)).await.ok()?.ok()?;
        routes::best_leg(&legs, &spots)
    };
    let aircraft = async {
        if !past {
            return None;
        }
        tokio::time::timeout(LOOKUP, app.lists.aircraft(icao)).await.ok()?.ok()
    };
    let (route, aircraft) = both(route, aircraft).await;
    let mut answer = Map::new();
    if let Some(known) = aircraft {
        for (name, value) in [("r", known.registration), ("t", known.kind)] {
            if let Some(value) = value {
                answer.insert(name.into(), json!(value));
            }
        }
    }
    let (start, end, certain) = route.map_or((None, None, None), |(leg, certain)| (Some(leg.start), Some(leg.end), Some(certain)));
    answer.insert("origin".into(), json!(start.as_deref()));
    answer.insert("destination".into(), json!(end.as_deref()));
    answer.insert("route_certain".into(), json!(certain)); // see routes.rs
    Reply::json(&answer)
}

/// Where an aircraft is heading, from its path: the receiver does not always know it.
pub fn heading(app: &App, icao: Short) -> Option<f64> {
    let view = lock_sky(&app.sky).one(icao)?;
    let last = view.last()?.place();
    let before = view.points().map(|point| point.place()).filter(|place| distance_km(place.0, place.1, last.0, last.1) > FARTHEST_BACK).last()?;
    Some(bearing(before.0, before.1, last.0, last.1))
}

/// Wait for two things at the same time.
pub async fn both<A, B>(one: impl std::future::Future<Output = A>, other: impl std::future::Future<Output = B>) -> (A, B) {
    use std::task::Poll;
    let (mut one, mut other) = (std::pin::pin!(one), std::pin::pin!(other));
    let (mut first, mut second) = (None, None);
    std::future::poll_fn(|context| {
        if first.is_none() {
            if let Poll::Ready(done) = one.as_mut().poll(context) {
                first = Some(done);
            }
        }
        if second.is_none() {
            if let Poll::Ready(done) = other.as_mut().poll(context) {
                second = Some(done);
            }
        }
        match (first.take(), second.take()) {
            (Some(one), Some(other)) => Poll::Ready((one, other)),
            (one, other) => {
                (first, second) = (one, other);
                Poll::Pending
            }
        }
    })
    .await
}

/// A flight in History, and where it was first and last heard.
pub fn past_flight(app: &App, id: i64) -> Fallible<Option<(Flight, Vec<Spot>)>> {
    let reader = app.reader()?;
    let Some(flight) = shown(&reader.conn, id, &app.owner.get())? else { return Ok(None) };
    let (mut first, mut last) = (None, None);
    reader.path(&flight, |point| {
        first.get_or_insert(point);
        last = Some(point);
    })?;
    let spots = match first.zip(last) {
        Some((first, last)) => [first, last].iter().map(|point| {
            let (lat, lon) = point.place();
            Spot { lat, lon, track: point.track.map(|track| f64::from(track) / 10.0), altitude: point.altitude.map(f64::from) }
        }).collect(),
        None => flight.first.into_iter().chain(flight.last).map(|(lat, lon)| Spot { lat, lon, track: None, altitude: None }).collect(),
    };
    Ok(Some((flight, spots)))
}

/// A flight, unless it is older than the days that are kept.
fn shown(conn: &rusqlite::Connection, id: i64, settings: &Settings) -> rusqlite::Result<Option<Flight>> {
    Ok(crate::store::flight(conn, id)?.filter(|flight| flight.last_seen >= settings.oldest_flight(clock::now())))
}

/// The path of a flight in progress. The page then goes on with it from the live list, so this is never asked again and again.
pub fn track(app: &App, icao: &str) -> Fallible<Reply> {
    let hex = icao.strip_prefix('~').unwrap_or(icao);
    if hex.len() != 6 || !hex.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Ok(Reply { status: StatusCode::BAD_REQUEST, ..Reply::json(&json!([])) });
    }
    let view = Short::new(icao).and_then(|icao| lock_sky(&app.sky).one(icao));
    let mut points: Vec<(i64, f64, f64, Option<i32>)> = Vec::new();
    let mut add = |point: crate::paths::Point| {
        let (lat, lon) = point.place();
        let place = (point.moment().round() as i64, rounded(lat, 4), rounded(lon, 4), point.altitude);
        if points.last().is_none_or(|last| (last.1, last.2) != (place.1, place.2)) {
            points.push(place);
        }
    };
    if let Some(view) = view {
        // A long flight has parts that are in the database already.
        if view.points().next().is_none_or(|first| first.moment() - view.about.first_seen > 1.0) {
            app.reader()?.path(&view.about, &mut add)?;
        } else {
            view.points().for_each(&mut add);
        }
    }
    // Not too many, and always the newest.
    let step = points.len() / TRACK_MOST + 1;
    let mut chosen: Vec<_> = points.into_iter().rev().step_by(step).collect();
    chosen.reverse();
    Ok(Reply::json(&chosen))
}

/// The paths of all flights in progress, for the map: a row of whole numbers for each aircraft, four for every place. These are the seconds
/// since the place before, latitude and longitude in ten thousandths of a degree, and the altitude in hundreds of feet. What a long flight
/// has in the database already is left out, so that this stays light. One answer is good for ten seconds, for all visitors together.
pub fn tracks(app: &App) -> Fallible<Reply> {
    let mut last = app.tracks.lock().unwrap_or_else(|broken| broken.into_inner());
    if last.0.is_none_or(|made| made.elapsed() >= Duration::from_secs(10)) {
        let flights = lock_sky(&app.sky).view();
        *last = (Some(std::time::Instant::now()), gzip(&serde_json::to_vec(&rows(flights))?, 5));
    }
    Ok(Reply::packed("application/json", last.1.clone()))
}

fn rows(mut flights: Vec<crate::sky::View>) -> BTreeMap<String, Vec<Option<i64>>> {
    flights.sort_by_key(|view| view.last().map(|point| point.time)); // of two flights of one aircraft, the newer one stays
    flights.iter().map(|view| {
        let mut time = 0;
        let row = crate::paths::thinned(view.points(), |_| false).flat_map(|point| {
            let ((lat, lon), before) = (point.place(), std::mem::replace(&mut time, point.time.div_euclid(10)));
            let whole = |degrees: f64| Some((degrees * 1e4).round() as i64);
            [Some(point.time.div_euclid(10) - before), whole(lat), whole(lon), point.altitude.map(|feet| i64::from(feet).div_euclid(100))]
        });
        (view.about.icao.to_string(), row.collect())
    }).collect()
}

// ---------- History ----------

/// All positions of one flight, for the replay.
pub fn replay(app: &App, id: i64) -> Fallible<Reply> {
    let settings = app.owner.get();
    if !settings.history {
        return Ok(not_found(HISTORY_OFF));
    }
    let reader = app.reader()?;
    let Some(flight) = shown(&reader.conn, id, &settings)? else { return Ok(Reply::json(&json!([]))) };
    // A very long flight is thinned out evenly.
    let step = flight.positions as usize / REPLAY_MOST + 1;
    let (mut text, mut count) = (String::from("["), 0);
    reader.path(&flight, |point| {
        count += 1;
        if (count - 1) % step != 0 {
            return;
        }
        if text.len() > 1 {
            text.push(',');
        }
        let (lat, lon) = point.place();
        let distance = settings.place.map(|(here, there)| rounded(distance_nm(here, there, lat, lon), 2));
        let tenth = |value: Option<i32>| value.map(|value| f64::from(value) / 10.0);
        let _ = write!(text, "{}", json!({
            "timestamp": point.moment(), "icao": flight.icao.as_str(), "callsign": point.callsign.some(), "latitude": lat, "longitude": lon,
            "altitude_ft": point.altitude, "speed_kt": tenth(point.speed), "heading_deg": tenth(point.track), "vertical_rate_fpm": null,
            "rssi": tenth(point.signal), "distance_nm": distance, "squawk": point.squawk.map(|code| format!("{code:04}")),
        }));
    })?;
    text.push(']');
    Ok(Reply::new("application/json", text))
}

#[derive(Serialize)]
struct Item<'a> {
    session_id: i64,
    icao: &'a str,
    callsign: Option<&'a str>,
    first_seen: f64,
    last_seen: f64,
    max_distance_nm: f64,
    max_altitude_ft: f64,
    max_speed_kt: f64,
    total_positions: i64,
    min_altitude_ft: Option<f64>,
    came_down: bool,
}

/// The start of a flight number or of an aircraft code.
fn is_word(word: &str) -> bool {
    let word = word.strip_prefix('~').unwrap_or(word);
    (2..=8).contains(&word.len()) && word.bytes().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit())
}

/// Flights for the History table: filtered, sorted and in pages.
pub fn flights(app: &App, query: &Query) -> Fallible<Reply> {
    let settings = app.owner.get();
    if !settings.history {
        return Ok(not_found(HISTORY_OFF));
    }
    let limit = query.whole("limit").unwrap_or(PAGE_MOST).clamp(1, PAGE_MOST);
    let offset = query.whole("offset").unwrap_or(0).max(0);
    // Flights past the chosen days are gone from the page at once, even while the recorder is still deleting them.
    let (mut wanted, mut values) = (vec!["last_seen >= ?".to_string()], vec![Sql::Real(settings.oldest_flight(clock::now()))]);
    // The page sends the start and the end of the chosen day.
    if let Some((start, end)) = query.number("date_start").zip(query.number("date_end")).filter(|(start, end)| start < end) {
        wanted.push("last_seen >= ? AND last_seen < ?".into());
        values.extend([Sql::Real(start), Sql::Real(end)]);
    }
    // The start of a flight number or of an ICAO code, or two of them with a comma.
    let find = query.text("find").to_ascii_uppercase();
    let words: Vec<&str> = find.split(',').take(2).filter(|word| is_word(word)).collect();
    if !words.is_empty() {
        wanted.push(format!("({})", vec!["UPPER(TRIM(callsign)) LIKE ? OR UPPER(icao) LIKE ?"; words.len()].join(" OR ")));
        words.iter().for_each(|word| values.extend([Sql::Text(format!("{word}%")), Sql::Text(format!("{word}%"))]));
    }
    // Callsigns begin with the code of the airline: IGO2369.
    let airline = query.text("airline").to_ascii_uppercase();
    if airline.len() == 3 && airline.bytes().all(|c| c.is_ascii_alphanumeric()) {
        wanted.push("UPPER(SUBSTR(TRIM(callsign), 1, 3)) = ?".into());
        values.push(Sql::Text(airline));
    }
    let order = match (query.text("sort"), query.text("order")) {
        ("distance", "asc") => "max_distance_nm ASC, id ASC",
        ("distance", "desc") => "max_distance_nm DESC, id DESC",
        // 0 is an aircraft on the ground: first, also where others flew below sea level. Without any altitude it comes last.
        ("lowest", _) => "min_altitude_ft IS NULL, min_altitude_ft <> 0, min_altitude_ft, id DESC",
        _ => "last_seen DESC, id DESC",
    };
    let (reader, wanted) = (app.reader()?, wanted.join(" AND "));
    // The next pages bring the number along: with many flights, counting them again takes longer than reading a hundred.
    let total = match query.whole("total").filter(|&total| offset > 0 && (0..1_000_000_000).contains(&total)) {
        Some(total) => total,
        None => reader.conn.query_row(&format!("SELECT COUNT(*) FROM flight_sessions WHERE {wanted}"), params_from_iter(&values), |row| row.get(0))?,
    };
    values.extend([Sql::Integer(limit), Sql::Integer(offset)]);
    let found = reader.conn.prepare(&format!("SELECT {FLIGHT} FROM flight_sessions WHERE {wanted} ORDER BY {order} LIMIT ? OFFSET ?"))?
        .query_map(params_from_iter(&values), Flight::read)?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    let items = found.iter().map(|flight| {
        // Lower at its end than at its beginning: then the page shows the higher altitude first. The last word of an
        // aircraft that has landed may come without a position.
        let came_down = reader.end_altitudes(flight)?.is_some_and(|(first, last)| last < first || last == first && first != 0.0 && flight.min_altitude == Some(0.0));
        Ok(Item {
            session_id: flight.id, icao: flight.icao.as_str(), callsign: flight.callsign.some(), first_seen: flight.first_seen, last_seen: flight.last_seen,
            max_distance_nm: flight.max_distance, max_altitude_ft: flight.max_altitude, max_speed_kt: flight.max_speed, total_positions: flight.positions,
            min_altitude_ft: flight.min_altitude, came_down,
        })
    }).collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(Reply::json(&json!({"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + (items.len() as i64) < total})))
}

/// Flights of each airline, for one day or all of them, and until when that is new enough.
pub type Airlines = Vec<(Option<(i64, i64)>, f64, Arc<BTreeMap<String, i64>>)>;

/// Counted again after a minute at the earliest. A flight belongs to the day it was last seen, as in the History table.
fn airlines_received(app: &App, day: Option<(i64, i64)>) -> Fallible<Arc<BTreeMap<String, i64>>> {
    let now = clock::now();
    if let Some((.., found)) = lock(&app.airlines).iter().find(|(known, until, _)| *known == day && now < *until) {
        return Ok(found.clone());
    }
    let reader = app.reader()?;
    let (start, end) = day.map_or((0.0, now + 60.0), |(start, end)| (start as f64, end as f64));
    let found: BTreeMap<String, i64> = reader.conn
        .prepare("SELECT SUBSTR(callsign, 1, 3) AS code, COUNT(*) FROM flight_sessions WHERE callsign GLOB '[A-Z][A-Z][A-Z][0-9]*' AND last_seen >= ? AND last_seen < ? GROUP BY code")?
        .query_map((app.owner.get().oldest_flight(now).max(start), end), |row| Ok((row.get(0)?, row.get(1)?)))?
        .collect::<rusqlite::Result<_>>()?;
    let found = Arc::new(found);
    let mut all = lock(&app.airlines);
    all.retain(|(known, until, _)| *known != day && now < *until);
    all.push((day, now + 60.0, found.clone()));
    if all.len() > 10 {
        all.remove(0);
    }
    Ok(found)
}

/// Airlines for the History filter: code and number of flights.
pub fn airlines(app: &App, query: &Query) -> Fallible<Reply> {
    if !app.owner.get().history {
        return Ok(not_found(HISTORY_OFF));
    }
    Ok(Reply::json(&*airlines_received(app, query.whole("date_start").zip(query.whole("date_end")))?))
}

/// The name of a received airline that the page does not know yet.
pub async fn airline_name(app: &Arc<App>, code: String) -> Reply {
    let beside = app.clone();
    let received = tokio::task::spawn_blocking(move || airlines_received(&beside, None).unwrap_or_default()).await.unwrap_or_default();
    if !received.contains_key(&code) {
        return not_found("Not received");
    }
    let known = lock(&app.airline_names).get(&code).cloned();
    let name = match known {
        Some(name) => name,
        None if app.owner.get().route_lookups => {
            // One file has them all, so the others are asked for at the same time.
            let alike: Vec<String> = received.keys().filter(|other| other.as_bytes()[0] == code.as_bytes()[0]).cloned().collect();
            match app.lists.airline_names(&alike).await {
                Ok(found) => {
                    let mut names = lock(&app.airline_names);
                    names.extend(found);
                    names.get(&code).cloned().flatten()
                }
                Err(_) => None, // asked again next time
            }
        }
        None => None,
    };
    Reply::json(&json!({"name": name}))
}

// ---------- Range, heatmap and film ----------

/// The area that this receiver covered in the days that are kept, see reach.rs.
pub fn coverage(app: &App) -> Fallible<Reply> {
    let settings = app.owner.get();
    let known = if settings.history { None } else { Some(records::farthest_distances(&app.reader()?.conn)?) };
    let (farthest, points, shape) = {
        let mut sky = lock_sky(&app.sky);
        sky.range.forget_before(settings.oldest_flight(clock::now()));
        // Without a history there are no past positions, only the farthest distance in each direction.
        let (farthest, points) = match known {
            Some(farthest) => (farthest, farthest.iter().filter(|km| **km > 0.0).count() as u64),
            None => (sky.range.farthest(), sky.range.points()),
        };
        (farthest, points, sky.range.shape(&farthest))
    };
    let largest = farthest.iter().copied().fold(0.0, f64::max);
    let mut answer = json!({"available": !shape.is_empty(), "days": settings.keep_days(), "points": points, "max_range_km": rounded(largest, 1), "polygon": shape});
    if !shape.is_empty() {
        answer["reach"] = json!(whole(&farthest));
    }
    Ok(Reply::json(&answer))
}

fn whole(farthest: &[f64]) -> Vec<i64> {
    farthest.iter().map(|km| km.round() as i64).collect()
}

/// How many flights passed over each spot: one line of JSON, then the squares.
pub fn heatmap(app: &App) -> Reply {
    let settings = app.owner.get();
    if !settings.history {
        return Reply::json(&json!({"available": false, "why": "off"}));
    }
    let heat = lock(&app.heat);
    match &*heat {
        (Some(key), Some(answer)) if *key == settings.history_key() => data(answer.clone()),
        (Some(key), None) if *key == settings.history_key() => Reply::json(&json!({"available": false, "why": "empty"})),
        _ => Reply::json(&json!({"available": false, "why": "soon"})),
    }
}

pub fn film_between(app: &App, start: i64, end: i64) -> Fallible<Option<Bytes>> {
    let settings = app.owner.get();
    let oldest = settings.oldest_flight(clock::now());
    app.films.get((start, end, settings.history_key()), oldest, || film::make(&app.reader()?, start as f64, end as f64, oldest))
}

/// All flights between two moments, for the film of a day, see film.rs.
pub fn film(app: &App, query: &Query) -> Fallible<Reply> {
    let none = |status| Reply { status, ..Reply::json(&json!({"available": false})) };
    if !app.owner.get().history {
        return Ok(none(StatusCode::NOT_FOUND));
    }
    match query.whole("start").zip(query.whole("end")) {
        Some((start, end)) if (1..=film::LONGEST).contains(&end.saturating_sub(start)) => Ok(film_between(app, start, end)?.map_or_else(|| none(StatusCode::OK), data)),
        _ => Ok(none(StatusCode::BAD_REQUEST)),
    }
}

// ---------- Numbers ----------

/// Flights in the last days, and the records. "Today" is the day at the station.
pub fn stats(app: &App) -> Fallible<Reply> {
    app.processor.note();
    let (settings, now, reader) = (app.owner.get(), clock::now(), app.reader()?);
    let midnight = settings.midnight(now, 0);
    let today: i64 = reader.conn.query_row("SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ?", [midnight], |row| row.get(0))?;
    let today = today + records::deleted_flights(&reader.conn, midnight)?.iter().sum::<i64>();
    let (kept, first): (Option<i64>, Option<f64>) = if settings.history {
        reader.conn.query_row("SELECT COUNT(*), MIN(last_seen) FROM flight_sessions WHERE last_seen >= ?", [settings.oldest_flight(now)], |row| Ok((row.get(0)?, row.get(1)?)))?
    } else {
        (None, None)
    };
    let (mut best, mut since) = (Map::new(), None);
    let mut query = reader.conn.prepare("SELECT name, value, happened, callsign FROM records")?;
    let mut rows = query.query([])?;
    while let Some(row) = rows.next()? {
        let (name, value): (String, Option<f64>) = (row.get(0)?, row.get(1)?);
        match name.as_str() {
            "distance" | "altitude" | "speed" | "day" => {
                best.insert(name, json!({"value": value, "time": row.get::<_, Option<f64>>(2)?, "callsign": row.get::<_, Option<String>>(3)?}));
            }
            "since" => since = value,
            _ => {}
        }
    }
    Ok(Reply::json(&json!({"tracked_today": today, "tracked_days": kept, "history_since": first, "records": best, "since": since})))
}

pub fn trends(app: &App) -> Fallible<Reply> {
    let settings = app.owner.get();
    if !settings.trends {
        return Ok(not_found("Trends are switched off."));
    }
    let reach = lock_sky(&app.sky).range.farthest();
    let shown = if reach.iter().any(|km| *km > 0.0) { whole(&reach) } else { Vec::new() };
    Ok(Reply::json(&app.trends.show(&app.reader()?, &settings, shown)?))
}

/// The health of the receiver and of the computer, for the Station page.
pub async fn station(app: &Arc<App>) -> Reply {
    let source = app.owner.get().source.clone();
    let files = station::Files {
        status: receiver::read_object(&app.client, &source, "status.json").await,
        stats: receiver::read_object(&app.client, &source, "stats.json").await,
        about: receiver::read_object(&app.client, &source, "receiver.json").await,
    };
    app.beside(move |app| {
        let settings = app.owner.get();
        let farthest = || -> Fallible<f64> {
            let reader = app.reader()?;
            if settings.history {
                return Ok(reader.conn.query_row("SELECT COALESCE(MAX(max_distance_nm), 0.0) FROM flight_sessions WHERE last_seen >= ?", [settings.oldest_flight(clock::now())], |row| row.get(0))?);
            }
            // Past flights are deleted, their distances are not.
            Ok(records::farthest_distances(&reader.conn)?.into_iter().fold(0.0, f64::max) / 1.852)
        };
        Ok(Reply::json(&station::status(&files, &app.newest().list, farthest().unwrap_or(0.0), &app.processor)))
    }).await
}

// ---------- Settings ----------

/// After this many wrong codes in the window nobody gets in from that address until it is over. Others still do: a stranger
/// cannot lock the owner out. Behind a tunnel all visitors have the same address, and then it holds for all.
const WRONG_CODES: usize = 10;
const WRONG_WINDOW: f64 = 5.0 * 60.0;

/// The address of whoever asks. A computer can have a great many of the new, long ones: these count by their network.
fn visitor(from: IpAddr) -> IpAddr {
    match from.to_canonical() {
        IpAddr::V6(long) => IpAddr::V6(Ipv6Addr::from(u128::from(long) >> 64 << 64)),
        short => short,
    }
}

/// Why this request may not see or change the settings, or None when it may.
///
/// The code comes in a header of its own, which other websites cannot send here.
fn code_problem(app: &App, from: IpAddr, code: &str) -> Option<Reply> {
    let (now, from) = (clock::now(), visitor(from));
    let mut wrong = lock(&app.wrong_codes);
    wrong.values_mut().for_each(|times| times.retain(|then| now - WRONG_WINDOW < *then && *then <= now));
    wrong.retain(|_, times| !times.is_empty());
    if wrong.get(&from).is_some_and(|times| times.len() >= WRONG_CODES) {
        return Some(Reply::error(StatusCode::TOO_MANY_REQUESTS, "Too many wrong codes. Please wait 5 minutes."));
    }
    let plain = |code: &str| code.bytes().filter(u8::is_ascii_alphanumeric).map(|c| c.to_ascii_lowercase()).collect::<Vec<u8>>();
    let (given, right) = (plain(code), plain(&app.owner.get().code));
    // Every letter is compared, so that the time says nothing about the code.
    let same = given.len() == right.len() && given.iter().zip(&right).fold(0, |all, (one, other)| all | (one ^ other)) == 0;
    if !right.is_empty() && same {
        return None;
    }
    if !given.is_empty() {
        wrong.entry(from).or_default().push(now);
    }
    Some(Reply::error(StatusCode::FORBIDDEN, "This code is not right."))
}

/// How many flights this station has in a day, and the megabytes they need. Nothing before there was a whole day.
fn usual_day(app: &App, settings: &Settings) -> Fallible<Value> {
    let (now, reader) = (clock::now(), app.reader()?);
    let day = now - 86400.0;
    // A row and its part of the indexes need about 150 bytes, and a packed path the space of its bytes in whole blocks.
    let (flights, first, bytes): (i64, Option<f64>, Option<f64>) = reader.conn.query_row(
        "SELECT COUNT(*), MIN(first_seen), SUM((SELECT SUM(150 + CASE WHEN path IS NULL THEN 0 ELSE LENGTH(outline) + LENGTH(path) + 2000 END)
             FROM main.positions AS p WHERE p.icao = f.icao AND p.timestamp BETWEEN f.first_seen - 0.06 AND f.last_seen))
         FROM flight_sessions AS f WHERE last_seen >= ?", [day], |row| Ok((row.get(0)?, row.get(1)?, row.get::<_, Option<i64>>(2)?.map(|bytes| bytes as f64))))?;
    Ok(match first {
        Some(first) if settings.history && now - first >= 22.0 * 3600.0 => json!({"flights": flights, "megabytes": rounded(bytes.unwrap_or(0.0) / 1e6, 1)}),
        _ => json!({}),
    })
}

/// The settings for the page. Keys are never sent back, only whether they are set.
fn shown_settings(app: &App) -> Value {
    let settings = app.owner.get();
    json!({
        "name": settings.name, "history": settings.history, "days": settings.history_days, "trends": settings.trends,
        "aircraft_lookups": settings.aircraft_lookups, "route_lookups": settings.route_lookups, "place_names": settings.place_names,
        "time_zone": settings.zone_name, "show_station": settings.show_station, "update_reminder": settings.update_reminder,
        "map_key": !settings.map_key.is_empty(), "esri_key": !settings.esri_key.is_empty(),
        "openweather_key": !settings.openweather_key.is_empty(), "weather": settings.weather,
        "usual_day": usual_day(app, &settings).unwrap_or_else(|_| json!({})),
        "gigabytes_free": rounded(app.owner.space().map_or(0.0, |(_, free)| free as f64) / 1e9, 1),
    })
}

/// One answer that may be saved, or what is wrong with it. Remarks are shown after saving, and which new keys work.
pub async fn checked(client: &Client, name: &str, value: &Value, remarks: &mut Vec<&'static str>, works: &mut Vec<&'static str>) -> Result<Value, String> {
    let text = value.as_str();
    let wrong = |text: &str| Err(text.to_string());
    match name {
        "name" => text.and_then(|text| settings::tidy_name(text).ok()).map(Value::from).ok_or("Please enter a name of 1 to 30 characters.".into()),
        "code" => text.and_then(|text| settings::tidy_code(text).ok()).map(Value::from).ok_or("Please choose a code of 6 to 30 letters and numbers that is not easy to guess.".into()),
        "time_zone" => text.and_then(|text| settings::tidy_zone(text).ok()).map(Value::from).ok_or("This time zone does not exist. Examples: Europe/London, America/New_York, Asia/Tokyo.".into()),
        "days" => settings::days(Some(value)).map(Value::from).ok_or(format!("Please choose 1 to {MOST_DAYS} days.")),
        // Only a browser can try this one: the key may be allowed for this website alone.
        "esri_key" => text.and_then(|text| settings::tidy_key(text).ok()).map(Value::from).ok_or("This does not look like a key. Please copy it again.".into()),
        "map_key" => {
            const WRONG: &str = "CARTO does not accept this key. Please check it.";
            let Some(key) = text.and_then(|text| settings::tidy_key(text).ok()) else { return wrong(WRONG) };
            match if key.is_empty() { Some(true) } else { carto_works(client, &key).await } {
                Some(false) => return wrong(WRONG),
                Some(true) if key.is_empty() => {}
                Some(true) => works.push("CARTO"),
                None => remarks.push("CARTO could not check the key now. It is saved as it is."),
            }
            Ok(key.into())
        }
        "openweather_key" => {
            let Some(key) = text.and_then(|text| settings::tidy_key(text).ok()) else { return wrong("This does not look like a key. Please copy it again.") };
            if !key.is_empty() {
                let address = format!("https://tile.openweathermap.org/map/clouds_new/0/0/0.png?appid={}", encoded(&key));
                match client.fetch(&address, None, Duration::from_secs(15), 1_000_000).await {
                    Ok((200, _)) => works.push("OpenWeather"),
                    Ok((401 | 403, _)) => remarks.push("OpenWeather does not accept the key yet. A new one needs up to two hours. If it still does not work then, please check it."),
                    _ => remarks.push("OpenWeather could not check the key now. It is saved as it is."),
                }
            }
            Ok(key.into())
        }
        _ if name == UPDATE_SWITCH || SWITCHES.contains(&name) => if value.is_boolean() { Ok(value.clone()) } else { wrong("Please choose on or off.") },
        _ => wrong("This cannot be changed here."),
    }
}

/// True or false, or None when CARTO could not say. Compares a map tile with the one that CARTO sends for no key at all.
async fn carto_works(client: &Client, key: &str) -> Option<bool> {
    const TILE: &str = "https://basemaps.cartocdn.com/rastertiles/voyager/3/4/3.png";
    let fetch = |address: String| async move { client.fetch(&address, None, Duration::from_secs(15), 1_000_000).await.ok() };
    let (_, without) = fetch(TILE.into()).await?;
    let (status, with) = fetch(format!("{TILE}?key={}", encoded(key))).await?;
    match status {
        401 | 403 => Some(false),
        200 => Some(with != without),
        _ => None,
    }
}

/// Show the settings to somebody with the code, or save the ones that were sent.
pub async fn settings(app: &Arc<App>, from: IpAddr, code: &str, sent: Option<Bytes>) -> Reply {
    if let Some(problem) = code_problem(app, from, code) {
        return problem;
    }
    let (mut remarks, mut works) = (Vec::new(), Vec::new());
    if let Some(sent) = &sent {
        let bad = |text: &str| Reply::error(StatusCode::BAD_REQUEST, text);
        let Ok(Value::Object(wanted)) = serde_json::from_slice(sent) else { return bad("Nothing was sent.") };
        let mut answers = Answers::new();
        if app.owner.get().welcome {
            // The first answers of a new installation: what the page did not ask about stays off.
            answers.insert("welcome".into(), false.into());
        }
        for (name, value) in &wanted {
            if name == "reset_records" && *value == Value::Bool(true) {
                answers.insert("records_reset".into(), clock::now().into());
                continue;
            }
            match checked(&app.client, name, value, &mut remarks, &mut works).await {
                Ok(value) => answers.insert(name.clone(), value),
                Err(text) => return bad(&text),
            };
        }
        if let Err(error) = app.owner.change(answers) {
            eprintln!("settings: {error}");
            return Reply::error(StatusCode::INTERNAL_SERVER_ERROR, "The settings could not be saved. Is the card full?");
        }
        app.follow_settings();
    }
    let changed = sent.is_some();
    app.beside(move |app| {
        let mut answer = shown_settings(app);
        if changed {
            answer["remarks"] = json!(remarks);
            answer["works"] = json!(works);
        }
        Ok(Reply::json(&answer))
    }).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn long_addresses_count_by_their_network() {
        let same = |one: &str, other: &str| visitor(one.parse().unwrap()) == visitor(other.parse().unwrap());
        assert!(same("2001:db8:1:2::5", "2001:db8:1:2:ffff::1") && !same("2001:db8:1:2::5", "2001:db8:1:3::5"));
        assert!(same("::ffff:10.0.0.1", "10.0.0.1") && !same("10.0.0.1", "10.0.0.2"));
    }

    #[test]
    fn words_to_find() {
        assert!(is_word("AUA") && is_word("~2AB123") && is_word("12"));
        assert!(!is_word("A") && !is_word("") && !is_word("AB%") && !is_word("ABCDEFGHI") && !is_word("ab"));
    }

    #[test]
    fn all_paths_are_rows_of_four_numbers() {
        use crate::sky::tests::{plane, ready, settings, START};
        let mut sky = ready();
        for second in 0..100 {
            let now = START + f64::from(second);
            sky.hear(&plane(now, second), now, &settings());
        }
        let (rows, view) = (rows(sky.view()), sky.view().remove(0));
        let (row, last) = (&rows["4ca123"], view.last().unwrap());
        assert!(rows.len() == 1 && row.len() % 4 == 0 && (5..12).contains(&(row.len() / 4)), "{row:?}");
        // The seconds add up to the time of the newest place, and that one is always there.
        assert_eq!(row.iter().step_by(4).flatten().sum::<i64>(), last.time.div_euclid(10));
        let place = |at: usize| row[row.len() - 4 + at].unwrap() as f64;
        assert!((place(1) / 1e4 - last.place().0).abs() < 1e-4 && (place(2) / 1e4 - last.place().1).abs() < 1e-4);
        assert_eq!(place(3), 109.0);
    }

    #[test]
    fn an_impossible_place_is_not_shown() {
        assert_eq!(without_place(r#"{"hex":"4ca123","lat":0.0,"lon":0.0,"seen_pos":1,"gs":5}"#).unwrap(), r#"{"gs":5,"hex":"4ca123"}"#);
    }
}
