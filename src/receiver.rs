//! The receiver's data files, from a folder or from a web address.
//!
//! Glint and readsb write them to /run/readsb, dump1090-fa to /run/dump1090-fa. ultrafeeder and adsb.im run readsb in
//! Docker and serve the same files on their tar1090 page, for example http://127.0.0.1:8080/data/. The setup finds the
//! right one and saves it as "source".

use crate::{clock, fetch::Client, geo, short::Short};
use serde::de::{Deserialize, Deserializer, IgnoredAny, MapAccess, SeqAccess, Visitor};
use serde_json::{value::RawValue, Map, Value};
use std::borrow::Cow;
use std::fmt;
use std::path::Path;
use std::time::Duration;

/// Farther away, in kilometres, an aircraft is below the horizon of the antenna.
const FARTHEST_KM: f64 = 740.0;
/// Older than this, in seconds, means the receiver stopped.
const STALE_AFTER: f64 = 60.0;
const LARGEST: usize = 20_000_000;

pub fn is_web(source: &str) -> bool {
    source.starts_with("http://") || source.starts_with("https://")
}

/// Where a file is, as a text for messages.
pub fn location(source: &str, name: &str) -> String {
    format!("{}/{name}", source.trim_end_matches('/'))
}

/// The bytes of one file, or None when it cannot be read.
pub async fn read(client: &Client, source: &str, name: &str) -> Option<Vec<u8>> {
    if !is_web(source) {
        return std::fs::read(Path::new(source).join(name)).ok();
    }
    let (status, text) = client.fetch(&location(source, name), None, Duration::from_secs(3), LARGEST).await.ok()?;
    (status == 200).then_some(text)
}

/// One JSON file as an object, empty when it cannot be read.
pub async fn read_object(client: &Client, source: &str, name: &str) -> Map<String, Value> {
    match read(client, source, name).await.and_then(|text| serde_json::from_slice(&text).ok()) {
        Some(Value::Object(object)) => object,
        _ => Map::new(),
    }
}

/// One value of an aircraft: decoders write numbers and texts, and "ground" where others have a number.
#[derive(Default, Clone, Debug)]
enum Any<'a> {
    #[default]
    Nothing,
    Number(f64),
    Text(Cow<'a, str>),
}

impl Any<'_> {
    fn number(&self) -> Option<f64> {
        match self {
            Any::Number(number) => Some(*number),
            Any::Text(text) => text.trim().parse().ok(),
            Any::Nothing => None,
        }
        .filter(|number| number.is_finite())
    }

    fn text(&self) -> &str {
        if let Any::Text(text) = self { text.trim() } else { "" }
    }
}

impl<'de: 'a, 'a> Deserialize<'de> for Any<'a> {
    fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
        struct Look;
        impl<'de> Visitor<'de> for Look {
            type Value = Any<'de>;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("anything")
            }
            fn visit_f64<E>(self, value: f64) -> Result<Any<'de>, E> {
                Ok(Any::Number(value))
            }
            fn visit_i64<E>(self, value: i64) -> Result<Any<'de>, E> {
                Ok(Any::Number(value as f64))
            }
            fn visit_u64<E>(self, value: u64) -> Result<Any<'de>, E> {
                Ok(Any::Number(value as f64))
            }
            fn visit_borrowed_str<E>(self, value: &'de str) -> Result<Any<'de>, E> {
                Ok(Any::Text(Cow::Borrowed(value)))
            }
            fn visit_str<E>(self, value: &str) -> Result<Any<'de>, E> {
                Ok(Any::Text(Cow::Owned(value.into())))
            }
            fn visit_bool<E>(self, _: bool) -> Result<Any<'de>, E> {
                Ok(Any::Nothing)
            }
            fn visit_unit<E>(self) -> Result<Any<'de>, E> {
                Ok(Any::Nothing)
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut list: A) -> Result<Any<'de>, A::Error> {
                while list.next_element::<IgnoredAny>()?.is_some() {}
                Ok(Any::Nothing)
            }
            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Any<'de>, A::Error> {
                while map.next_entry::<IgnoredAny, IgnoredAny>()?.is_some() {}
                Ok(Any::Nothing)
            }
        }
        from.deserialize_any(Look)
    }
}

#[derive(serde::Deserialize, Default)]
#[serde(default)]
struct Fields<'a> {
    #[serde(borrow)]
    hex: Any<'a>,
    #[serde(borrow)]
    flight: Any<'a>,
    #[serde(borrow)]
    alt_baro: Any<'a>,
    #[serde(borrow)]
    gs: Any<'a>,
    #[serde(borrow)]
    track: Any<'a>,
    #[serde(borrow)]
    rssi: Any<'a>,
    #[serde(borrow)]
    squawk: Any<'a>,
    #[serde(borrow)]
    lat: Any<'a>,
    #[serde(borrow)]
    lon: Any<'a>,
    #[serde(borrow)]
    seen_pos: Any<'a>,
    #[serde(borrow)]
    t: Any<'a>,
    #[serde(borrow)]
    r: Any<'a>,
}

/// One aircraft in the list.
#[derive(Clone, Debug, Default)]
pub struct Plane {
    pub icao: Short, // as the receiver writes it, also with ~ in front
    pub callsign: Short,
    pub place: Option<(f64, f64)>,
    pub seen_pos: Option<f64>,
    pub altitude: Option<f64>, // feet, 0 on the ground
    pub says_ground: bool,
    pub speed: Option<f64>,
    pub track: Option<f64>,
    pub signal: Option<f64>,
    pub squawk: Option<u16>,
    /// The receiver knows its type and registration by itself.
    pub known: bool,
    /// It said that it is where this station cannot hear it. The page does not get that place.
    pub wrong_place: bool,
    /// Where it stands in the text of the list.
    span: (usize, usize),
}

impl Plane {
    /// The decoder knows it from the aircraft itself. Nothing that fast is on the ground, whatever its transponder says.
    pub fn on_ground(&self) -> bool {
        self.says_ground && self.speed.unwrap_or(0.0) < 250.0
    }
}

/// The aircraft list as the receiver wrote it, and the time of it.
#[derive(Default)]
pub struct Snapshot {
    pub now: f64,
    pub planes: Vec<Plane>,
    text: String,
}

impl Snapshot {
    /// Everything that the receiver says about an aircraft, as it wrote it.
    pub fn text(&self, plane: &Plane) -> &str {
        self.text.get(plane.span.0..plane.span.1).unwrap_or("{}")
    }

    pub fn fresh(&self) -> bool {
        self.now > 0.0 && clock::now() - self.now < STALE_AFTER
    }

    /// Read the aircraft list. Whatever cannot be understood is left out.
    pub fn parse(text: Vec<u8>, station: Option<(f64, f64)>) -> Snapshot {
        #[derive(serde::Deserialize)]
        struct File<'a> {
            #[serde(borrow, default)]
            now: Any<'a>,
            #[serde(borrow, default)]
            aircraft: Option<Vec<&'a RawValue>>,
        }
        let text = String::from_utf8(text).unwrap_or_else(|broken| String::from_utf8_lossy(broken.as_bytes()).into_owned());
        let Ok(file) = serde_json::from_str::<File>(&text) else {
            return Snapshot::default();
        };
        let start = text.as_ptr() as usize;
        let now = file.now.number().unwrap_or(0.0);
        let planes = file.aircraft.unwrap_or_default().into_iter().filter_map(|raw| {
            let a: Fields = serde_json::from_str(raw.get()).ok()?;
            let from = raw.get().as_ptr() as usize - start;
            let given = !matches!((&a.lat, &a.lon), (Any::Nothing, Any::Nothing));
            let place = a.lat.number().zip(a.lon.number()).filter(|&(lat, lon)| possible(lat, lon, station));
            Some(Plane {
                icao: Short::new(a.hex.text())?,
                callsign: Short::new(&a.flight.text().to_uppercase()).unwrap_or_default(),
                place,
                seen_pos: a.seen_pos.number(),
                says_ground: a.alt_baro.text() == "ground",
                altitude: if a.alt_baro.text() == "ground" { Some(0.0) } else { a.alt_baro.number() },
                speed: a.gs.number(),
                track: a.track.number(),
                signal: a.rssi.number(),
                squawk: a.squawk.text().parse().ok().or(a.squawk.number().map(|code| code as u16)).filter(|&code| code <= 7777),
                known: !a.t.text().is_empty() && !a.r.text().is_empty(),
                wrong_place: given && place.is_none(),
                span: (from, from + raw.get().len()),
            })
        })
        .collect();
        Snapshot { now, planes, text }
    }
}

/// False for a position that this station cannot have heard.
///
/// An aircraft that loses its GPS may send 0, 0: a place in the sea near Africa.
pub fn possible(lat: f64, lon: f64, station: Option<(f64, f64)>) -> bool {
    if !(lat.abs() <= 90.0 && lon.abs() <= 180.0) || (lat.abs() < 0.01 && lon.abs() < 0.01) {
        return false;
    }
    station.is_none_or(|(here, there)| geo::distance_km(here, there, lat, lon) <= FARTHEST_KM)
}

/// The program that decodes the signals. Glint and readsb say so in receiver.json.
pub fn decoder_name(about: &Map<String, Value>) -> &'static str {
    let version = about.get("version").and_then(Value::as_str).unwrap_or("");
    if about.get("decoder").and_then(Value::as_str) == Some("Glint") {
        "Glint"
    } else if about.get("readsb").is_some_and(|value| value != &Value::Bool(false) && !value.is_null()) || version.contains("wiedehopf") {
        "readsb by wiedehopf"
    } else if !version.is_empty() {
        "dump1090-fa by FlightAware"
    } else {
        "Unknown"
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const LIST: &str = r#"{"now": 1798645921.7, "messages": 5, "aircraft": [
        {"hex":"4ca123","flight":"ryr12ab ","alt_baro":"ground","gs":12.5,"lat":51.5,"lon":-0.2,"seen_pos":0.4,"squawk":"0021","rssi":-20.1,"mlat":[]},
        {"hex":"~2ab123","lat":0,"lon":0,"seen_pos":1,"nav_modes":["tcas"]},
        {"hex":"400001","alt_baro":35000,"lat":"52","lon":"0.5","t":"A320","r":"G-ABCD","odd":{"a":[1]}},
        {"hex":"400002","lat":48.0,"lon":16.0}, 7, {"flight":"X"}, {"hex":"400003","alt_baro":null}]}"#;

    #[test]
    fn the_list_is_read_and_strange_aircraft_do_not_matter() {
        let list = Snapshot::parse(LIST.into(), Some((51.5, -0.1)));
        assert_eq!(list.now, 1798645921.7);
        let codes: Vec<&str> = list.planes.iter().map(|plane| plane.icao.as_str()).collect();
        assert_eq!(codes, ["4ca123", "~2ab123", "400001", "400002", "", "400003"]);
        let first = &list.planes[0];
        assert_eq!((first.callsign.as_str(), first.altitude, first.squawk, first.on_ground()), ("RYR12AB", Some(0.0), Some(21), true));
        assert!(list.text(first).starts_with("{\"hex\":\"4ca123\"") && list.text(first).ends_with("[]}"));
        assert!(list.planes[1].wrong_place && list.planes[1].place.is_none());
        assert_eq!((list.planes[2].place, list.planes[2].known), (Some((52.0, 0.5)), true));
        assert!(list.planes[3].wrong_place, "1,200 km away");
        assert!(!list.planes[5].wrong_place && list.planes[5].altitude.is_none());
    }

    #[test]
    fn a_broken_list_is_an_empty_one() {
        for text in ["", "[]", "{\"now\": 5", "null", "{\"aircraft\": 3}"] {
            let list = Snapshot::parse(text.into(), None);
            assert!(list.planes.is_empty() && !list.fresh(), "{text}");
        }
        assert!(Snapshot::parse(b"{\"now\":1,\"aircraft\":null}".to_vec(), None).planes.is_empty());
    }
}
