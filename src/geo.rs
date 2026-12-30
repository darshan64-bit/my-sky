//! Distances and directions on the globe.

pub const EARTH: f64 = 6371.0088; // kilometres from its middle to its surface

/// Great-circle distance in kilometres.
pub fn distance_km(lat1: f64, lon1: f64, lat2: f64, lon2: f64) -> f64 {
    let (one, two) = (lat1.to_radians(), lat2.to_radians());
    let h = ((two - one) / 2.0).sin().powi(2) + one.cos() * two.cos() * ((lon2 - lon1).to_radians() / 2.0).sin().powi(2);
    2.0 * EARTH * h.sqrt().min(1.0).asin()
}

/// The same in nautical miles.
pub fn distance_nm(lat1: f64, lon1: f64, lat2: f64, lon2: f64) -> f64 {
    distance_km(lat1, lon1, lat2, lon2) / 1.852
}

/// Compass direction from one place to another, in degrees.
pub fn bearing(lat1: f64, lon1: f64, lat2: f64, lon2: f64) -> f64 {
    let (one, two, east) = (lat1.to_radians(), lat2.to_radians(), (lon2 - lon1).to_radians());
    let way = (east.sin() * two.cos()).atan2(one.cos() * two.sin() - one.sin() * two.cos() * east.cos());
    way.to_degrees().rem_euclid(360.0)
}

/// Degrees between two directions, from 0 to 180.
pub fn turn(one: f64, other: f64) -> f64 {
    ((one - other + 180.0).rem_euclid(360.0) - 180.0).abs()
}
