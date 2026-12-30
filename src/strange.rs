//! Strange data from outside must never stop My Sky. `read` gives a text to everything that reads such data.
//! `cargo test strange` does that with thousands of random texts for two seconds. The folder fuzz does it with libFuzzer, which
//! finds out by itself which texts lead further into the program.

use crate::receiver::{self, Snapshot};
use crate::routes::{self, LegFinder, Spot};
use crate::website::{decoded, Query};
use crate::{fetch, paths, settings, setup, updates};

pub fn read(bytes: &[u8]) {
    let text = String::from_utf8_lossy(bytes);
    // The list of the receiver, every second.
    let snapshot = Snapshot::parse(bytes.to_vec(), Some((51.5, -0.1)));
    for plane in &snapshot.planes {
        assert!(snapshot.text(plane).len() <= text.len()); // broken letters get longer when they are repaired
    }
    if let Ok(about) = serde_json::from_slice(bytes) {
        receiver::decoder_name(&about);
    }
    // Paths in a damaged database.
    paths::unpack(bytes).take(100_000).count();
    paths::unpack_row(bytes).take(100_000).count();
    paths::read_outline(bytes);
    if let Some((_, slice)) = paths::open_slice(bytes) {
        paths::pieces(&slice).take(100_000).count();
    }
    paths::pieces(bytes).take(100_000).count();
    // The list of changes and of routes from GitHub.
    updates::read_changes(&text);
    updates::numbers(updates::last_version(&text).unwrap_or(&text));
    let mut finder = LegFinder::new("TST1").expect("an airline flight");
    text.lines().for_each(|line| finder.line(line));
    let legs = finder.legs();
    let value = |n: usize| [0.0, -90.0, 51.5, 180.0, 1e300, -0.0][usize::from(bytes.get(n).copied().unwrap_or(0)) % 6];
    routes::best_leg(&legs, &[Spot { lat: value(0), lon: value(1), track: Some(value(2)), altitude: Some(value(3)) }]);
    let mut lines = fetch::Lines::default();
    bytes.chunks(7).for_each(|piece| lines.take(piece, |_| ()));
    lines.end(|_| ());
    // What a browser or the owner types.
    let query = Query::read(&text);
    let _ = (query.number("a"), query.whole("b"), decoded(&text), fetch::encoded(&text));
    for check in [settings::tidy_name, settings::tidy_zone, settings::tidy_code, settings::tidy_key] {
        let _ = check(&text);
    }
    let _ = setup::location(&text);
    setup::tidy_source(&text);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::clock;
    use crate::paths::Point;

    struct Dice(u64);

    impl Dice {
        fn below(&mut self, most: usize) -> usize {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            (self.0 >> 20) as usize % most
        }

        /// Pieces of real data, mixed with noise.
        fn bytes(&mut self) -> Vec<u8> {
            const REAL: [&[u8]; 34] = [
                b"{\"now\": 1798000000.5, \"aircraft\": [", b"{\"hex\": \"400001\", ", b"\"lat\": 51.5, \"lon\": -0.1, ", b"\"alt_baro\": \"ground\", ", b"\"alt_baro\": 1e300, ",
                b"\"seen_pos\": -5, ", b"\"flight\": \"TST1    \"", b"}, ", b"}", b"]", b"\"", b"null", b"## 0.9.1 (1 May)\n- a\n", b"- ", b"LOWI\tINN\t47.26\t11.344\tAT\tInnsbruck\tInnsbruck Airport",
                b"TST1\tLOWI\tLOWW\t5\t2027-01-01\t1", b"flight\tfrom\tto\n", b"\n\n", b"\n", b"\t", b",", b"-", b"1.5", b"nan", b"9e999", b"-1e-999", b"\xff", b"\xe2\x82", b"Europe/London", b"51.5, -0.1",
                b"http://", b"https://[::1]:99999/", b"%", b"?a=%2&b",
            ];
            let mut all = Vec::new();
            for _ in 0..=self.below(9) {
                if self.below(2) == 0 {
                    all.extend_from_slice(REAL[self.below(REAL.len())]);
                } else {
                    all.extend((0..=self.below(30)).map(|_| self.below(256) as u8).collect::<Vec<_>>());
                }
            }
            all
        }

        /// Something real with a few bytes changed: this gets further than noise.
        fn damaged(&mut self, real: &[u8]) -> Vec<u8> {
            let mut bytes = real.to_vec();
            for _ in 0..=self.below(4) {
                let at = self.below(bytes.len());
                match self.below(3) {
                    0 => bytes[at] = self.below(256) as u8,
                    1 => bytes.truncate(at.max(1)),
                    _ => bytes.insert(at, self.below(256) as u8),
                }
            }
            bytes
        }
    }

    #[test]
    fn strange_data_stops_nothing() {
        let seconds: f64 = std::env::var("STRANGE_SECONDS").ok().and_then(|text| text.parse().ok()).unwrap_or(2.0);
        let seed = clock::now().to_bits() | 1;
        println!("seed {seed}"); // shown when something goes wrong
        let (mut dice, end, mut runs) = (Dice(seed), clock::steady() + seconds, 0u64);
        let list = br#"{"now": 1798000000.5, "aircraft": [{"hex": "400001", "flight": "TST1  ", "lat": 51.5, "lon": -0.2, "alt_baro": 3000, "gs": 440.5, "track": 1.5, "rssi": -20.1, "squawk": "7000", "seen": 0.1, "seen_pos": 0.1}]}"#;
        assert_eq!(Snapshot::parse(list.to_vec(), Some((51.5, -0.1))).planes.len(), 1);
        let path = paths::pack((0..500).map(|n| Point { time: 17_980_000_000 + n * 10, lat: 5_150_000 + n as i32 * 7, lon: -10_000, altitude: Some(3000 + n as i32 * 25), ..Point::default() }));
        assert_eq!(paths::unpack(&path).count(), 500);
        while clock::steady() < end {
            let bytes = match dice.below(4) {
                0 => dice.damaged(list),
                1 => dice.damaged(&path),
                _ => dice.bytes(),
            };
            read(&bytes);
            runs += 1;
        }
        println!("{runs} strange texts, nothing stopped");
    }
}
