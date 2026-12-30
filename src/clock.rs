//! The time, and the days at the station.

use jiff::{tz::TimeZone, Span, Timestamp};
use std::{path::Path, time::{SystemTime, UNIX_EPOCH}};

/// Seconds since 1970.
pub fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|time| time.as_secs_f64()).unwrap_or(0.0)
}

/// Seconds since the start of this computer. Unlike now() it never jumps.
pub fn steady() -> f64 {
    let mut time = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: the call only fills in the structure that belongs to this function.
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut time) };
    time.tv_sec as f64 + time.tv_nsec as f64 / 1e9
}

/// False while the clock may still be wrong. A Pi has none that runs without power: after a power cut it goes on from an old time until the
/// internet tells it the right one. systemd shows that with a file. Without internet nobody will: three minutes after the start are enough.
pub fn is_set() -> bool {
    let sign = Path::new("/run/systemd/timesync/synchronized");
    steady() > 180.0 || sign.exists() || !sign.parent().is_some_and(Path::is_dir)
}

/// Start of the day at the station, some days later or earlier.
pub fn midnight(moment: f64, zone: &TimeZone, days: i64) -> f64 {
    let found = Timestamp::from_second(moment.floor() as i64)
        .and_then(|moment| zone.to_datetime(moment).date().checked_add(Span::new().days(days)))
        .and_then(|day| day.to_zoned(zone.clone()));
    found.map(|start| start.timestamp().as_second() as f64).unwrap_or((moment / 86400.0).floor() * 86400.0)
}

/// The time zone of that name, spelled exactly like this, or None if it does not exist.
pub fn zone(name: &str) -> Option<TimeZone> {
    TimeZone::get(name).ok().filter(|zone| zone.iana_name() == Some(name))
}

/// Seconds that a time zone is ahead of UTC today.
pub fn offset(zone: &TimeZone) -> i32 {
    zone.to_offset(Timestamp::now()).seconds()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn days_begin_at_midnight_of_the_station() {
        let london = zone("Europe/London").unwrap();
        // 29 March 2026: the clocks go forward at one o'clock, so this day has 23 hours.
        let noon = 1774782000.0;
        assert_eq!(midnight(noon, &london, 0), 1774742400.0);
        assert_eq!(midnight(noon, &london, 1) - midnight(noon, &london, 0), 23.0 * 3600.0);
        let tokyo = zone("Asia/Tokyo").unwrap();
        assert_eq!(midnight(1798642800.0 + 5.0, &tokyo, 0), 1798642800.0);
        assert_eq!(midnight(1798642800.0 - 5.0, &tokyo, 0), 1798642800.0 - 86400.0);
        assert!(zone("Europe/Atlantis").is_none());
    }
}
