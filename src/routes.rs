//! Which route is an aircraft flying?
//!
//! Our list knows which routes a flight number was seen on in the last weeks, and what volunteers wrote down. Both have
//! mistakes and old entries. So every leg that does not fit what the aircraft really does is left out, and the best of the
//! others is shown. No route is better than a wrong one.
//!
//! The limits below were measured with the recorded paths of 2,700 airline flights.

use crate::geo::{bearing, distance_km, turn};
use serde::Serialize;
use std::collections::HashMap;
use std::sync::Arc;

/// Seen on so many days, a leg needs no other proof.
const REGULAR: u32 = 3;
/// How certain a route is: only written down; also seen, or seen on many days; the aircraft flies that way.
const OPEN: u8 = 0;
const EXPECTED: u8 = 1;
const CONFIRMED: u8 = 2;

#[derive(Serialize, Debug, PartialEq, Default)]
pub struct Airport {
    pub icao: String,
    pub iata: String,
    pub name: String,
    pub city: String,
    pub latitude: f64,
    pub longitude: f64,
    #[serde(skip)]
    pub country: String,
}

#[derive(Clone, Debug)]
pub struct Leg {
    pub start: Arc<Airport>,
    pub end: Arc<Airport>,
    pub days: u32,    // on so many days it was seen in the air
    pub listed: bool, // volunteers have written it down
}

/// Where an aircraft is: latitude, longitude, track and altitude in feet.
#[derive(Clone, Copy, Debug)]
pub struct Spot {
    pub lat: f64,
    pub lon: f64,
    pub track: Option<f64>,
    pub altitude: Option<f64>,
}

/// How well an aircraft fits the leg between two airports, or None when it cannot be on it.
/// Returns the penalty and whether it clearly flies that way.
fn leg_fit(start: &Airport, end: &Airport, spot: &Spot, roughly: bool) -> Option<(f64, bool)> {
    let (begin, goal) = ((start.latitude, start.longitude), (end.latitude, end.longitude));
    let flown = distance_km(begin.0, begin.1, spot.lat, spot.lon);
    let left = distance_km(spot.lat, spot.lon, goal.0, goal.1);
    let direct = distance_km(begin.0, begin.1, goal.0, goal.1);

    // By way of the aircraft the trip is hardly longer. Long flights stray up to 150 km from the direct line, and some
    // make a wide turn: that is accepted only when no other leg fits.
    let detour = flown + left - direct;
    if detour > if roughly { direct * 0.1 + 100.0 } else { direct * 0.02 + 60.0 } {
        return None;
    }
    // Too high to have just left the one airport or to land at the other, or low and far from both.
    if let Some(altitude) = spot.altitude {
        if altitude > 14000.0 + 400.0 * flown.min(left) || (altitude < 7000.0 && flown.min(left) > 90.0) {
            return None;
        }
    }
    let Some(track) = spot.track else { return Some((detour, false)) };

    let ahead = turn(track, bearing(spot.lat, spot.lon, goal.0, goal.1)); // how far it points away from the end
    let out = turn(bearing(begin.0, begin.1, spot.lat, spot.lon), bearing(begin.0, begin.1, goal.0, goal.1)); // beside the leg at its start
    let side = turn(bearing(goal.0, goal.1, spot.lat, spot.lon), bearing(goal.0, goal.1, begin.0, begin.1)); // and at its end
    let penalty = detour + if left > 40.0 { ahead } else { 0.0 };
    if flown >= 60.0 && left >= 120.0 {
        // on the way
        if ahead > 60.0 || turn(bearing(begin.0, begin.1, spot.lat, spot.lon), track) > 110.0 {
            return None;
        }
        return Some((penalty, ahead < 35.0));
    }
    // Around an airport aircraft fly many turns, so only the clear cases count.
    if flown < 60.0 {
        if flown < 20.0 || spot.altitude.unwrap_or(0.0) < 5000.0 {
            return Some((detour, false)); // the direction of the runway says nothing
        }
        if out > 75.0 && ahead > 75.0 {
            return None;
        }
        return Some((penalty, out < 45.0 && ahead < 45.0));
    }
    if (left >= 60.0 && ahead > 90.0) || (left >= 50.0 && side > 100.0 && ahead < 45.0) {
        return None;
    }
    Some((penalty, side < 45.0 && ahead < 45.0))
}

/// The leg that an aircraft is flying, out of all that the list has for its flight number, and how certain that is.
/// It must fit all the spots where the aircraft was, the newest last.
pub fn best_leg(legs: &[Leg], spots: &[Spot]) -> Option<(Leg, u8)> {
    for roughly in [false, true] {
        let mut best: Option<(f64, &Leg, u8)> = None;
        for leg in legs {
            let Some(fits) = spots.iter().map(|spot| leg_fit(&leg.start, &leg.end, spot, roughly)).collect::<Option<Vec<_>>>() else { continue };
            let Some(newest) = fits.last() else { continue };
            let (regular, both, confirmed) = (leg.days >= REGULAR, leg.listed && leg.days > 0, fits.iter().any(|(_, clear)| *clear));
            if !(regular || leg.listed || confirmed) {
                continue; // seen once or twice, and nothing else speaks for it
            }
            let certain = if confirmed { CONFIRMED } else if regular || both { EXPECTED } else { OPEN };
            let penalty = newest.0 - 60.0 * f64::from(u8::from(both)) - 25.0 * f64::from(u8::from(regular));
            if best.is_none_or(|(least, ..)| penalty < least) {
                best = Some((penalty, leg, certain));
            }
        }
        if let Some((_, leg, certain)) = best {
            return Some((leg.clone(), certain));
        }
    }
    None
}

/// The number of a flight as our list writes it: AUA4AB, and AUA01 is AUA1.
fn listed_as(flight: &str) -> Option<String> {
    let (airline, number) = (flight.get(..3)?, flight.get(3..)?.trim_start_matches('0'));
    let zero = if number.starts_with(|c: char| c.is_ascii_digit()) { "" } else { "0" }; // one zero stays before a letter
    Some(format!("{airline}{zero}{number}"))
}

/// Finds the legs of a flight in the file of its airline, line by line.
///
/// The file has a table of airports and, after an empty line, one of flights. Each begins with its headings. The airports
/// come first, so all their lines are remembered, as a text of some kilobytes.
pub struct LegFinder {
    flight: String,
    airports: String,
    flights: bool,
    found: Vec<[String; 6]>,
}

impl LegFinder {
    pub fn new(flight: &str) -> Option<LegFinder> {
        Some(LegFinder { flight: format!("{}\t", listed_as(flight)?), airports: String::new(), flights: false, found: Vec::new() })
    }

    pub fn line(&mut self, line: &str) {
        if line.is_empty() {
            self.flights = true;
        } else if !self.flights {
            self.airports.push_str(line);
            self.airports.push('\n');
        } else if line.starts_with(&self.flight) {
            let mut columns = line.split('\t').map(str::to_string);
            if let Some(row) = (0..6).map(|_| columns.next()).collect::<Option<Vec<_>>>().and_then(|row| row.try_into().ok()) {
                self.found.push(row);
            }
        }
    }

    pub fn legs(self) -> Vec<Leg> {
        let mut known: HashMap<&str, Option<Arc<Airport>>> = HashMap::new();
        let mut airport = |code| known.entry(code).or_insert_with(|| self.airports.lines().find_map(|line| airport(line, code)).map(Arc::new)).clone();
        self.found
            .iter()
            .filter_map(|[_, start, end, days, _, listed]| {
                Some(Leg { start: airport(start.as_str())?, end: airport(end.as_str())?, days: days.parse().ok()?, listed: listed == "1" })
            })
            .collect()
    }
}

/// An airport from its line in the list, if it is this one and its place is possible.
fn airport(line: &str, code: &str) -> Option<Airport> {
    let mut columns = line.strip_prefix(code)?.strip_prefix('\t')?.split('\t');
    let mut next = || columns.next().map(str::to_string);
    let (iata, latitude, longitude, country, city, name) = (next()?, next()?, next()?, next()?, next()?, next()?);
    let (latitude, longitude): (f64, f64) = (latitude.parse().ok()?, longitude.parse().ok()?);
    (latitude.abs() <= 90.0 && longitude.abs() <= 180.0).then(|| Airport { icao: code.into(), iata, name, city, latitude, longitude, country })
}

#[cfg(test)]
mod tests {
    use super::*;

    const FILE: &str = "icao\tiata\tlat\tlon\tcountry\tcity\tname\nEGLL\tLHR\t51.47\t-0.46\tGB\tLondon\tHeathrow\nLOWW\tVIE\t48.11\t16.57\tAT\tVienna\tSchwechat\nLFPG\tCDG\t49.01\t2.55\tFR\tParis\tCharles de Gaulle\nXXXX\tX\t99\t2\tFR\tA\tB\n\nflight\tfrom\tto\tdays\tlast\tlisted\nAUA455\tLOWW\tEGLL\t9\t2026\t1\nAUA455\tEGLL\tLFPG\t1\t2026\t0\nAUA4559\tLFPG\tEGLL\t5\t2026\t1\nAUA455\tXXXX\tEGLL\t5\t2026\t1\nAUA0A\tLFPG\tEGLL\t5\t2026\t1\n";

    fn legs(flight: &str) -> Vec<Leg> {
        let mut finder = LegFinder::new(flight).unwrap();
        FILE.lines().for_each(|line| finder.line(line));
        finder.legs()
    }

    #[test]
    fn legs_are_found_in_the_file_of_the_airline() {
        let found = legs("AUA455");
        assert_eq!(found.len(), 2, "the one with an impossible airport is left out");
        assert_eq!((found[0].start.city.as_str(), found[0].end.iata.as_str(), found[0].days, found[0].listed), ("Vienna", "LHR", 9, true));
        assert_eq!(legs("AUA0455").len(), 2);
        assert_eq!(legs("AUA00A").len(), 1);
        assert!(legs("AUA45").is_empty());
        assert!(LegFinder::new("AU").is_none());
    }

    #[test]
    fn the_leg_must_fit_what_the_aircraft_does() {
        let found = legs("AUA455");
        let spot = |lat, lon, track, altitude| Spot { lat, lon, track: Some(track), altitude: Some(altitude) };
        let (leg, certain) = best_leg(&found, &[spot(50.2, 7.0, 292.0, 37000.0)]).unwrap();
        assert_eq!((leg.start.icao.as_str(), leg.end.icao.as_str(), certain), ("LOWW", "EGLL", CONFIRMED));
        assert!(best_leg(&found, &[spot(50.2, 7.0, 110.0, 37000.0)]).is_none(), "the other way");
        assert!(best_leg(&found, &[spot(40.0, 7.0, 290.0, 37000.0)]).is_none(), "far beside it");
        assert!(best_leg(&found, &[]).is_none());
        let (_, certain) = best_leg(&found, &[Spot { lat: 50.2, lon: 7.0, track: None, altitude: None }]).unwrap();
        assert_eq!(certain, EXPECTED);
    }
}
