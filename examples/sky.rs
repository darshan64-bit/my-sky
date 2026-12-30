//! A made-up sky for trials: writes the files of a decoder every second.
//!
//!   sky FOLDER AIRCRAFT LAT LON [HOURS [MINUTES]]
//!
//! With HOURS it writes nothing but a database with that much history, as fast as it can: sky FOLDER 100 51.5 -0.1 24
//! MINUTES is how long an aircraft is heard, on average.

use std::fs;
use std::path::Path;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// Numbers that look random and are the same in every run.
struct Dice(u64);

impl Dice {
    fn roll(&mut self) -> f64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 11) as f64 / (1u64 << 53) as f64
    }
}

struct Plane {
    code: u32,
    name: String,
    lat: f64,
    lon: f64,
    track: f64,
    speed: f64,
    altitude: f64,
    climb: f64, // feet a second
    until: f64,
    seen: f64, // the age of its position
}

fn new(dice: &mut Dice, lat: f64, lon: f64, now: f64, number: u32) -> Plane {
    let (way, far) = (dice.roll() * 360.0, 100.0 + dice.roll() * 250.0);
    let airline = ["BAW", "RYR", "EZY", "DLH", "AFR", "UAE", "KLM"][(dice.roll() * 7.0) as usize];
    Plane {
        code: 0x40_0000 + number * 37 % 0x3_0000,
        name: format!("{airline}{}", 100 + (dice.roll() * 8000.0) as u32),
        lat: lat + far / 111.0 * way.to_radians().cos(),
        lon: lon + far / 111.0 * way.to_radians().sin() / lat.to_radians().cos(),
        track: (way + 180.0 + dice.roll() * 60.0 - 30.0).rem_euclid(360.0),
        speed: 380.0 + dice.roll() * 110.0,
        altitude: 6000.0 + (dice.roll() * 330.0).floor() * 100.0,
        climb: if dice.roll() < 0.3 { dice.roll() * 50.0 - 25.0 } else { 0.0 },
        until: now + 600.0 + dice.roll() * 3000.0,
        seen: 0.0,
    }
}

impl Plane {
    fn fly(&mut self, dice: &mut Dice, lat: f64) {
        let km = self.speed * 1.852 / 3600.0;
        self.lat += km / 111.0 * self.track.to_radians().cos();
        self.lon += km / 111.0 * self.track.to_radians().sin() / lat.to_radians().cos();
        if dice.roll() < 0.02 {
            self.track = (self.track + dice.roll() * 20.0 - 10.0).rem_euclid(360.0);
        }
        self.altitude = (self.altitude + self.climb).clamp(1000.0, 41000.0);
        self.speed = (self.speed + dice.roll() * 0.6 - 0.3).clamp(200.0, 520.0);
        // Now and then nothing is heard for some seconds.
        self.seen = if self.seen > 0.0 && dice.roll() < 0.7 { self.seen + 1.0 } else if dice.roll() < 0.03 { 1.0 } else { 0.0 };
    }

    fn text(&self, dice: &mut Dice) -> String {
        format!(
            "{{\"hex\":\"{:06x}\",\"type\":\"adsb_icao\",\"flight\":\"{:<8}\",\"alt_baro\":{},\"alt_geom\":{},\"gs\":{:.1},\"ias\":280,\"tas\":440,\"mach\":0.780,\"track\":{:.2},\"baro_rate\":{:.0},\"squawk\":\"{:04}\",\"emergency\":\"none\",\"category\":\"A3\",\"nav_qnh\":1013.6,\"nav_altitude_mcp\":37008,\"lat\":{:.6},\"lon\":{:.6},\"nic\":8,\"rc\":186,\"seen_pos\":{:.3},\"version\":2,\"nic_baro\":1,\"nac_p\":10,\"nac_v\":2,\"sil\":3,\"sil_type\":\"perhour\",\"gva\":2,\"sda\":2,\"alert\":0,\"spi\":0,\"mlat\":[],\"tisb\":[],\"messages\":{},\"seen\":{:.1},\"rssi\":{:.1}}}",
            self.code, self.name, (self.altitude / 25.0).round() * 25.0, (self.altitude / 25.0).round() * 25.0 + 300.0, self.speed, self.track, self.climb * 60.0,
            1000 + self.code % 6000 % 7777, self.lat, self.lon, self.seen + dice.roll() * 0.9, 100 + self.code % 1000, self.seen, -30.0 + dice.roll() * 20.0)
    }
}

fn main() {
    let words: Vec<String> = std::env::args().collect();
    let number = |at: usize| words.get(at).and_then(|word| word.parse::<f64>().ok());
    let (Some(folder), Some(count), Some(lat), Some(lon)) = (words.get(1), number(2), number(3), number(4)) else {
        eprintln!("sky FOLDER AIRCRAFT LAT LON [HOURS [MINUTES]]");
        return;
    };
    let (mut dice, mut next, clock) = (Dice(88172645463325252), 1, || SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs_f64());
    fs::create_dir_all(folder).expect("the folder");
    if let Some(hours) = number(5) {
        return history(Path::new(folder), count as usize, (lat, lon), hours, number(6).unwrap_or(35.0), &mut dice);
    }
    let start = clock();
    let mut planes: Vec<Plane> = (0..count as u32).map(|_| { next += 1; new(&mut dice, lat, lon, start - 1500.0, next) }).collect();
    let file = |name: &str| Path::new(folder).join(name);
    fs::write(file("receiver.json"), "{\"version\":\"0.2.1\",\"decoder\":\"Glint\",\"refresh\":1000,\"history\":0}").expect("receiver.json");
    let mut due = clock();
    loop {
        let now = clock();
        for plane in &mut planes {
            plane.fly(&mut dice, lat);
            if now > plane.until {
                next += 1;
                *plane = new(&mut dice, lat, lon, now, next);
            }
        }
        let list: Vec<String> = planes.iter().map(|plane| plane.text(&mut dice)).collect();
        let text = format!("{{\"now\":{now:.3},\"messages\":123456,\"aircraft\":[\n{}\n]}}\n", list.join(",\n"));
        fs::write(file("aircraft.new"), text).and_then(|()| fs::rename(file("aircraft.new"), file("aircraft.json"))).expect("aircraft.json");
        if (now as u64).is_multiple_of(10) {
            let _ = fs::write(file("stats.json"), format!("{{\"now\":{now:.1},\"gain_db\":40.2,\"last1min\":{{\"start\":{:.1},\"end\":{now:.1},\"messages\":{},\"local\":{{\"signal\":-18.2,\"noise\":-33.1}}}},\"last5min\":{{\"messages\":{},\"local\":{{\"noise\":-33.0}}}},\"total\":{{\"start\":{start:.1}}}}}", now - 60.0, count * 180.0, count * 900.0));
            let _ = fs::write(file("status.json"), format!("{{\"now\":{now:.1},\"uptime\":{:.0},\"aircraft_with_pos\":{count},\"aircraft_without_pos\":0}}", now - start));
        }
        due += 1.0;
        std::thread::sleep(Duration::from_secs_f64((due - clock()).max(0.01)));
    }
}

/// A database with many flights of the past, made by the recorder itself with a clock that runs fast. Shows what it wrote and how much it is.
fn history(folder: &Path, count: usize, (lat, lon): (f64, f64), hours: f64, minutes: f64, dice: &mut Dice) {
    use my_sky::{recorder::Recorder, settings::Owner, sky::{lock, Sky}};
    use std::sync::{Arc, Mutex};
    let (owner, sky) = (Arc::new(Owner::new(folder.to_path_buf())), Arc::new(Mutex::new(Sky::default())));
    if owner.get().place.is_none() {
        owner.change(serde_json::from_value(serde_json::json!({"latitude": lat, "longitude": lon, "days": 30})).expect("settings")).expect("the settings");
    }
    owner.refresh();
    let settings = owner.get();
    let mut recorder = Recorder::open(owner.clone(), sky.clone()).expect("the database");
    let written = || fs::read_to_string("/proc/self/io").ok().and_then(|io| io.lines().find_map(|line| line.strip_prefix("write_bytes: ")?.parse::<f64>().ok())).unwrap_or(0.0) / 1e6;
    let clock = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs_f64();
    let (mut now, end, mut next, before) = (clock - hours * 3600.0, clock - 1000.0, 1, written());
    let lasts = |dice: &mut Dice| minutes * 60.0 * (0.4 + dice.roll() * 1.2);
    let mut planes: Vec<Plane> = (0..count).map(|_| { next += 1; let mut plane = new(dice, lat, lon, now, next); plane.until = now + dice.roll() * minutes * 60.0; plane }).collect();
    let mut day = before;
    while now < end {
        now += 1.0;
        if now < end - 86400.0 {
            day = if (now as u64).is_multiple_of(60) { written() } else { day };
        }
        for plane in &mut planes {
            plane.fly(dice, lat);
            if now > plane.until {
                next += 1;
                *plane = new(dice, lat, lon, now, next);
                plane.until = now + lasts(dice);
            }
        }
        let list: Vec<String> = planes.iter().map(|plane| plane.text(dice)).collect();
        let text = format!("{{\"now\":{now:.3},\"aircraft\":[{}]}}", list.join(","));
        lock(&sky).hear(&my_sky::receiver::Snapshot::parse(text.into_bytes(), settings.place), now, &settings);
        if (now as u64).is_multiple_of(30) {
            recorder.save(now, false).expect("saved");
            // In real life the card gets everything within half a minute, so the same page counts again after the next save.
            for end in ["", "-wal", "-shm"] {
                let _ = fs::File::open(format!("{}{end}", owner.database().display())).and_then(|file| file.sync_data());
            }
        }
        if (now as u64).is_multiple_of(900) {
            recorder.clean_up(now).expect("cleaned");
        }
    }
    recorder.save(now + 1000.0, true).expect("saved");
    drop(recorder);
    let conn = rusqlite::Connection::open(owner.database()).expect("the database");
    let (flights, points): (i64, i64) = conn.query_row("SELECT COUNT(*), SUM(total_positions) FROM flight_sessions", [], |row| Ok((row.get(0)?, row.get(1)?))).expect("the flights");
    let paths: i64 = conn.query_row("SELECT SUM(LENGTH(path)) FROM positions WHERE icao != ''", [], |row| row.get(0)).expect("the paths");
    let _ = conn.execute_batch("PRAGMA wal_checkpoint(TRUNCATE)");
    let size = fs::metadata(owner.database()).map_or(0.0, |about| about.len() as f64 / 1e6);
    println!("{count} aircraft at once, {hours} hours: {flights} flights with {points} positions, {:.2} bytes a position in the paths, database {size:.1} MB, written {:.0} MB, {:.0} MB of it in the last 24 hours", paths as f64 / points as f64, written() - before, written() - day);
}
