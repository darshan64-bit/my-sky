//! Our own two lists on GitHub: the type of each aircraft, and which flight goes where.
//!
//! Both are cut into small files. My Sky reads the one it needs from the network piece by piece and takes a few lines out
//! of it. No file is kept, and none is ever in memory as a whole. What is in them and where it comes from:
//! https://github.com/darshan64-bit/my-sky-aircraft and https://github.com/darshan64-bit/my-sky-routes

use crate::clock;
use crate::fetch::{Client, Lines};
use crate::routes::{Leg, LegFinder};
use crate::settings::{Owner, FLIGHT_OVER};
use crate::short::Short;
use hyper::{header, Method};
use std::collections::{BTreeMap, HashMap};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::Duration;
use tokio::task::JoinSet;

const AIRCRAFT: &str = "https://raw.githubusercontent.com/darshan64-bit/my-sky-aircraft/main/aircraft"; // one file for the first three characters of the codes
const ROUTES: &str = "https://raw.githubusercontent.com/darshan64-bit/my-sky-routes/data/routes"; // one file for each airline
const AIRLINES: &str = "https://raw.githubusercontent.com/darshan64-bit/my-sky-routes/data/airlines"; // their names, one file for each first letter

const ANSWER: Duration = Duration::from_secs(4);
/// Seconds that GitHub is left alone after it refuses, and after a failure or "too many requests" without a waiting time.
const REFUSED_PAUSE: u64 = 10 * 60;
const FAILED_PAUSE: u64 = 60;
/// The few legs of the flights that somebody opened last are kept. An open card asks again and again.
const OPENED_MOST: usize = 50;
const OPENED_FOR: f64 = 12.0 * 3600.0;
const AT_ONCE: usize = 3;

/// GitHub cannot be asked right now.
#[derive(Debug)]
pub struct Unavailable;

/// Registration and type of an aircraft, as far as the list has them.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Known {
    pub registration: Option<Box<str>>,
    pub kind: Option<Box<str>>,
}

type Opened = Vec<(Short, f64, Arc<Vec<Leg>>)>;

pub struct Lists {
    client: Arc<Client>,
    owner: Arc<Owner>,
    paused: Mutex<f64>,                               // GitHub is not asked before this time
    on_the_map: Mutex<HashMap<Short, (Known, f64)>>, // what the list says, and when the map last had it
    looking: AtomicBool,
    opened: Mutex<Opened>, // until when, the one used last at the end
}

fn lock<T>(what: &Mutex<T>) -> MutexGuard<'_, T> {
    what.lock().unwrap_or_else(|broken| broken.into_inner())
}

/// Real codes have six hexadecimal digits. Others, like ~2ab123, are made up by the receiver.
pub fn is_code(icao: &str) -> bool {
    icao.len() == 6 && icao.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

/// Whether this looks like the flight number of an airline: AUA4AB.
pub fn is_airline_flight(flight: &str) -> bool {
    let bytes = flight.as_bytes();
    (4..=8).contains(&bytes.len()) && bytes[..3].iter().all(u8::is_ascii_uppercase) && bytes[3].is_ascii_digit()
        && bytes[4..].iter().all(|c| c.is_ascii_digit() || c.is_ascii_uppercase())
}

impl Lists {
    pub fn new(client: Arc<Client>, owner: Arc<Owner>) -> Lists {
        Lists { client, owner, paused: Mutex::new(0.0), on_the_map: Mutex::default(), looking: AtomicBool::new(false), opened: Mutex::default() }
    }

    /// Give each line of a file to this function. False when there is no such file. After a failure GitHub is left alone
    /// for a while.
    async fn read(&self, url: &str, mut line: impl FnMut(&str)) -> Result<bool, Unavailable> {
        if clock::now() < *lock(&self.paused) {
            return Err(Unavailable);
        }
        let mut lines = Lines::default();
        let answer = self.client.request(Method::GET, url, None, ANSWER, |piece| {
            lines.take(piece, &mut line);
            Ok(())
        });
        let (reason, pause) = match answer.await {
            Ok(answer) if matches!(answer.status.as_u16(), 200 | 404) => {
                lines.end(&mut line);
                if std::mem::take(&mut *lock(&self.paused)) > 0.0 {
                    println!("Aircraft and routes: GitHub answers again.");
                }
                return Ok(answer.status == 200);
            }
            Ok(answer) => {
                let status = answer.status.as_u16();
                let wait = answer.headers.get(header::RETRY_AFTER).and_then(|wait| wait.to_str().ok()?.parse().ok());
                let usual = if status == 429 || status >= 500 { FAILED_PAUSE } else { REFUSED_PAUSE }; // a server error is only waited out
                (format!("HTTP {status}"), wait.map_or(usual, |wait: u64| wait.clamp(1, 24 * 3600)))
            }
            Err(error) => (error.to_string(), FAILED_PAUSE),
        };
        let mut paused = lock(&self.paused);
        if *paused == 0.0 {
            // written down once, however long it lasts
            println!("Aircraft and routes: no answer from GitHub ({reason}). Asking again after {pause} seconds.");
        }
        *paused = clock::now() + pause as f64;
        Err(Unavailable)
    }

    /// Registration and type of each of these aircraft. The codes begin alike, so they are all in one file.
    async fn look_up(&self, codes: &[Short]) -> Result<HashMap<Short, Known>, Unavailable> {
        let mut found: HashMap<Short, Known> = codes.iter().map(|&icao| (icao, Known::default())).collect();
        let Some(first) = codes.first().and_then(|icao| icao.as_str().get(..3)) else { return Ok(found) };
        self.read(&format!("{AIRCRAFT}/{}.csv", first.to_ascii_uppercase()), |line| {
            let mut columns = line.split(',');
            let icao = columns.next().unwrap_or("");
            if let Some(known) = codes.iter().find(|code| code.as_str().eq_ignore_ascii_case(icao)).and_then(|code| found.get_mut(code)) {
                let mut next = || columns.next().map(str::trim).filter(|text| !text.is_empty()).map(Box::from);
                *known = Known { registration: next(), kind: next() };
            }
        })
        .await?;
        Ok(found)
    }

    /// Registration and type of one aircraft, for a past flight.
    pub async fn aircraft(&self, icao: Short) -> Result<Known, Unavailable> {
        if !self.owner.get().aircraft_lookups || !is_code(icao.as_str()) {
            return Ok(Known::default());
        }
        Ok(self.look_up(&[icao]).await?.remove(&icao).unwrap_or_default())
    }

    /// What the list says about these aircraft on the map, as far as it is known already. The others are looked up in the
    /// background, one group of codes after another, and are there a moment later.
    pub fn on_the_map(self: &Arc<Lists>, codes: impl Iterator<Item = Short>, tasks: &tokio::runtime::Handle) -> HashMap<Short, Known> {
        let (mut found, mut new) = (HashMap::new(), Vec::new());
        if !self.owner.get().aircraft_lookups {
            return found;
        }
        let (now, mut map) = (clock::now(), lock(&self.on_the_map));
        for icao in codes.filter(|icao| is_code(icao.as_str())) {
            match map.get_mut(&icao) {
                Some((known, last)) => {
                    *last = now;
                    found.insert(icao, known.clone());
                }
                None => new.push(icao),
            }
        }
        if !new.is_empty() && now >= *lock(&self.paused) && !self.looking.swap(true, Ordering::AcqRel) {
            let lists = self.clone();
            tasks.spawn(async move {
                lists.look_up_new(new).await;
                lists.looking.store(false, Ordering::Release);
            });
        }
        found
    }

    /// Look up new aircraft on the map, the largest groups first, and forget those that left.
    async fn look_up_new(self: &Arc<Lists>, codes: Vec<Short>) {
        let mut groups: BTreeMap<String, Vec<Short>> = BTreeMap::new();
        for icao in codes {
            groups.entry(icao.as_str()[..3].to_string()).or_default().push(icao);
        }
        let mut groups: Vec<Vec<Short>> = groups.into_values().collect();
        groups.sort_by_key(Vec::len);
        // Under a busy sky it begins with more than a hundred files.
        let (groups, mut tasks) = (Arc::new(Mutex::new(groups)), JoinSet::new());
        for _ in 0..AT_ONCE {
            let (lists, groups) = (self.clone(), groups.clone());
            tasks.spawn(async move {
                loop {
                    let Some(group) = lock(&groups).pop() else { return };
                    let Ok(found) = lists.look_up(&group).await else { return }; // asked again while they are on the map
                    if !lists.owner.get().aircraft_lookups {
                        return;
                    }
                    let now = clock::now();
                    lock(&lists.on_the_map).extend(found.into_iter().map(|(icao, known)| (icao, (known, now))));
                }
            });
        }
        while tasks.join_next().await.is_some() {}
        let now = clock::now();
        lock(&self.on_the_map).retain(|_, (_, last)| now - *last <= FLIGHT_OVER);
    }

    /// All legs that the list has for a flight like AUA4AB. routes.rs finds the right one.
    pub async fn legs(&self, flight: Short) -> Result<Arc<Vec<Leg>>, Unavailable> {
        if !self.owner.get().route_lookups || !is_airline_flight(flight.as_str()) {
            return Ok(Arc::default());
        }
        let known = {
            let mut opened = lock(&self.opened);
            opened.iter().position(|(name, ..)| *name == flight).map(|at| opened.remove(at)).filter(|(_, until, _)| clock::now() < *until)
        };
        let entry = match known {
            Some(entry) => entry,
            None => {
                let Some(mut finder) = LegFinder::new(flight.as_str()) else { return Ok(Arc::default()) };
                self.read(&format!("{ROUTES}/{}.tsv", &flight.as_str()[..3]), |line| finder.line(line)).await?;
                (flight, clock::now() + OPENED_FOR, Arc::new(finder.legs()))
            }
        };
        let legs = entry.2.clone();
        let mut opened = lock(&self.opened);
        opened.retain(|(name, ..)| *name != flight);
        opened.push(entry);
        if opened.len() > OPENED_MOST {
            opened.remove(0);
        }
        Ok(legs)
    }

    /// The names of airlines that begin with the same letter, None for those that the list does not have.
    pub async fn airline_names(&self, codes: &[String]) -> Result<HashMap<String, Option<String>>, Unavailable> {
        let mut found: HashMap<String, Option<String>> = codes.iter().map(|code| (code.clone(), None)).collect();
        let Some(letter) = codes.first().and_then(|code| code.get(..1)) else { return Ok(found) };
        self.read(&format!("{AIRLINES}/{letter}.tsv"), |line| {
            let mut columns = line.split('\t');
            if let Some(name) = columns.next().and_then(|code| found.get_mut(code)) {
                *name = columns.nth(1).map(str::to_string).filter(|name| !name.is_empty()).or(name.take());
            }
        })
        .await?;
        Ok(found)
    }

    /// How many aircraft and flights are in memory, and whether GitHub is left alone at the moment.
    pub fn state(&self) -> (usize, usize, bool) {
        (lock(&self.on_the_map).len(), lock(&self.opened).len(), clock::now() < *lock(&self.paused))
    }

    /// Forget what the owner has switched off.
    pub fn follow_settings(&self) {
        let settings = self.owner.get();
        if !settings.aircraft_lookups {
            lock(&self.on_the_map).clear();
        }
        if !settings.route_lookups {
            lock(&self.opened).clear();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_real_codes_and_flights_are_looked_up() {
        assert!(is_code("4ca123") && !is_code("~4ca12") && !is_code("4CA123") && !is_code("4ca12"));
        for good in ["AUA4AB", "BAW1", "RYR12345"] {
            assert!(is_airline_flight(good), "{good}");
        }
        for bad in ["AUA", "GABCD", "AUAB1", "aua12", "RYR123456", "", "RYR1-2"] {
            assert!(!is_airline_flight(bad), "{bad}");
        }
    }
}
