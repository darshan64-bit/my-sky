//! The range: how far away the station heard an aircraft, in each of 72 directions, during the days that are kept.
//!
//! Only the farthest distance of every hour and direction stays in memory, a few hundred kilobytes at most. After the
//! start of the program the saved flights are read once, then the recorder adds every new position.

use crate::geo::{self, EARTH};
use crate::paths::Point;
use std::collections::BTreeMap;

const DIRECTIONS: usize = 72; // of 5 degrees each
const WIDTH: f64 = 360.0 / DIRECTIONS as f64;
const STEP: f64 = 10.0; // kilometres
const ENOUGH: usize = 12; // directions, for a shape that means something

/// The farthest distance in every direction, in kilometres. 0 where nothing was heard.
pub type Farthest = [f64; DIRECTIONS];

#[derive(Default)]
pub struct Range {
    lat: f64,
    lon: f64,
    hours: BTreeMap<i64, (u32, [f32; DIRECTIONS])>,
}

impl Range {
    pub fn new((lat, lon): (f64, f64)) -> Range {
        Range { lat, lon, hours: BTreeMap::new() }
    }

    /// So many positions belong to the hours that are in memory, more or less.
    pub fn count(&mut self, moment: f64, positions: u32) {
        self.hour(moment).0 += positions;
    }

    fn hour(&mut self, moment: f64) -> &mut (u32, [f32; DIRECTIONS]) {
        self.hours.entry((moment / 3600.0).floor() as i64).or_insert((0, [0.0; DIRECTIONS]))
    }

    /// A position of an aircraft.
    pub fn add(&mut self, moment: f64, lat: f64, lon: f64) {
        self.note(moment, geo::bearing(self.lat, self.lon, lat, lon), geo::distance_km(self.lat, self.lon, lat, lon));
    }

    /// An aircraft was heard that far away in this direction.
    pub fn note(&mut self, moment: f64, degrees: f64, km: f64) {
        let farthest = &mut self.hour(moment).1[direction(degrees)];
        *farthest = farthest.max(km as f32);
    }

    /// Take in what another one knows.
    pub fn join(&mut self, other: Range) {
        for (hour, (count, farthest)) in other.hours {
            let known = self.hours.entry(hour).or_insert((0, [0.0; DIRECTIONS]));
            known.0 += count;
            known.1.iter_mut().zip(farthest).for_each(|(known, km)| *known = known.max(km));
        }
    }

    /// Let go of the hours before this moment.
    pub fn forget_before(&mut self, since: f64) {
        self.hours.retain(|hour, _| (hour + 1) as f64 * 3600.0 > since);
    }

    pub fn points(&self) -> u64 {
        self.hours.values().map(|(count, _)| u64::from(*count)).sum()
    }

    pub fn farthest(&self) -> Farthest {
        self.hours.values().fold([0.0; DIRECTIONS], |mut all, (_, hour)| {
            all.iter_mut().zip(hour).for_each(|(all, &km)| *all = all.max(f64::from(km)));
            all
        })
    }

    /// The outline for the map as (latitude, longitude), or nothing while there are too few directions.
    pub fn shape(&self, farthest: &Farthest) -> Vec<[f64; 2]> {
        let mut edge = farthest.map(|km| (km > 0.0).then(|| ((km / STEP).floor() + 0.5) * STEP));
        if edge.iter().flatten().count() < ENOUGH {
            return Vec::new();
        }
        let beside = |edge: &[Option<f64>; DIRECTIONS], i: usize, step: usize| (edge[(i + DIRECTIONS - step) % DIRECTIONS], edge[(i + step) % DIRECTIONS]);
        // A direction or two without an aircraft lie between their neighbours. A longer gap gets the nearest known
        // direction, so that nothing is made up that would reach farther.
        for i in 0..DIRECTIONS {
            for step in [1, 2] {
                if let (None, (Some(left), Some(right))) = (edge[i], beside(&edge, i, step)) {
                    edge[i] = Some((left + right) / 2.0);
                }
            }
        }
        for i in 0..DIRECTIONS {
            for step in 3..=DIRECTIONS / 2 {
                if edge[i].is_none() {
                    let (left, right) = beside(&edge, i, step);
                    edge[i] = left.or(right);
                }
            }
        }
        // The farthest of each direction as it is, never smoothed: every aircraft that was heard counts.
        let six = |degrees: f64| (degrees * 1e6).round() / 1e6;
        let (here, there) = (self.lat.to_radians(), self.lon.to_radians());
        edge.iter()
            .enumerate()
            .map(|(i, km)| {
                let (way, far) = ((i as f64 * WIDTH).to_radians(), km.unwrap_or(0.0) / EARTH);
                let lat = (here.sin() * far.cos() + here.cos() * far.sin() * way.cos()).asin();
                let lon = there + (way.sin() * far.sin() * here.cos()).atan2(far.cos() - here.sin() * lat.sin());
                [six(lat.to_degrees()), six(lon.to_degrees())]
            })
            .collect()
    }
}

fn direction(degrees: f64) -> usize {
    ((degrees + WIDTH / 2.0) / WIDTH) as usize % DIRECTIONS
}

/// When a flight was farthest away in each direction that it crossed, in tenths of a second.
pub fn farthest_moments((lat, lon): (f64, f64), points: impl Iterator<Item = Point>) -> Vec<i64> {
    let mut farthest = [(0.0, 0); DIRECTIONS];
    for point in points {
        let place = point.place();
        let (known, km) = (&mut farthest[direction(geo::bearing(lat, lon, place.0, place.1))], geo::distance_km(lat, lon, place.0, place.1));
        if km > known.0 {
            *known = (km, point.time);
        }
    }
    farthest.iter().filter(|(km, _)| *km > 0.0).map(|(_, time)| *time).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_shape_reaches_as_far_as_the_aircraft() {
        let mut range = Range::new((50.0, 10.0));
        for i in 0..36 {
            let way = (i as f64 * 10.0).to_radians();
            range.add(7200.0, 50.0 + way.cos(), 10.0 + way.sin() / 50f64.to_radians().cos());
            range.count(7200.0, 1);
        }
        let farthest = range.farthest();
        assert_eq!(range.points(), 36);
        assert!(farthest.iter().step_by(2).all(|km| (105.0..115.0).contains(km)), "{farthest:?}");
        let shape = range.shape(&farthest);
        assert_eq!(shape.len(), 72);
        assert!(shape.iter().all(|&[lat, lon]| (geo::distance_km(50.0, 10.0, lat, lon) - 110.0).abs() < 6.0));
        range.forget_before(3.0 * 3600.0 + 1.0);
        assert!(range.points() == 0 && range.shape(&range.farthest()).is_empty());
    }
}
