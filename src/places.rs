//! Names of towns and airports for the 3D view, found once for the owner's location.

use crate::fetch::{encoded, Client};
use crate::geo::distance_km;
use crate::settings::Owner;
use hyper::body::Bytes;
use serde::Deserialize;
use std::collections::HashMap;
use std::time::Duration;

const OVERPASS: [&str; 3] = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"];
const MOST: usize = 24;
const LARGEST: usize = 8_000_000;

#[derive(Deserialize)]
struct Answer {
    remark: Option<String>,
    elements: Vec<Element>,
}

#[derive(Deserialize)]
struct Element {
    #[serde(default)]
    tags: HashMap<String, String>,
    lat: Option<f64>,
    lon: Option<f64>,
    center: Option<Spot>,
}

#[derive(Deserialize, Clone, Copy)]
struct Spot {
    lat: f64,
    lon: f64,
}

type Place = (String, f64, f64);

/// Towns and airports around the station, from OpenStreetMap. None if it did not answer.
///
/// Asks with a location rounded to about 10 km, which is all that is needed.
async fn nearby(client: &Client, lat: f64, lon: f64) -> Option<Vec<Place>> {
    let here = format!("{lat:.1},{lon:.1}");
    let query = format!(
        "[out:json][timeout:120];\n(node[place=city](around:250000,{here});\n node[place=town](around:90000,{here});\n nwr[aeroway=aerodrome][iata](around:250000,{here}););\nout tags center 3000;");
    let data = Bytes::from(format!("data={}", encoded(&query)));
    for address in OVERPASS {
        let Ok((200, text)) = client.fetch(address, Some(data.clone()), Duration::from_secs(140), LARGEST).await else { continue };
        match serde_json::from_slice::<Answer>(&text) {
            Ok(answer) if answer.remark.is_none() => return Some(choose(answer.elements, lat, lon)),
            _ => {} // too busy: the list is empty or not complete
        }
    }
    None
}

/// The most useful names, spread out so that they do not cover each other.
fn choose(elements: Vec<Element>, lat: f64, lon: f64) -> Vec<Place> {
    let three = |degrees: f64| (degrees * 1000.0).round() / 1000.0;
    let mut found: Vec<(f64, Place)> = elements
        .into_iter()
        .filter_map(|e| {
            let spot = e.center.or(e.lat.zip(e.lon).map(|(lat, lon)| Spot { lat, lon }))?;
            let name = ["name:en", "int_name", "name"].iter().find_map(|kind| e.tags.get(*kind).filter(|name| !name.is_empty()))?;
            let people: f64 = e.tags.get("population").and_then(|text| text.chars().filter(char::is_ascii_digit).collect::<String>().parse().ok()).unwrap_or(0.0);
            // A big city counts from far away, a small town only nearby.
            let size = if e.tags.get("aeroway").is_some_and(|kind| kind == "aerodrome") { 5.2 } else { people.max(10_000.0).log10() };
            let worth = size - distance_km(lat, lon, spot.lat, spot.lon) / 80.0;
            Some((worth, (name.replace('"', "").trim().chars().take(40).collect(), three(spot.lat), three(spot.lon))))
        })
        .collect();
    found.sort_by(|one, other| other.0.total_cmp(&one.0).then_with(|| other.1 .0.cmp(&one.1 .0)));
    let mut chosen: Vec<Place> = Vec::new();
    for (_, place) in found {
        if chosen.len() < MOST && chosen.iter().all(|other| distance_km(place.1, place.2, other.1, other.2) > 12.0 && place.0 != other.0) {
            chosen.push(place);
        }
    }
    chosen
}

/// Look for names until there are some. True when they were found now. Waits longer each time, up to a day.
///
/// Ends when the owner switches the names off. The first try is soon, so that switching them on shows them within a
/// minute or two.
pub async fn keep_trying(owner: &Owner, client: &Client) -> bool {
    let (file, mut wait) = (owner.places(), 5);
    loop {
        let wanted = || owner.get().place.filter(|_| owner.get().place_names && !file.exists());
        if wanted().is_none() {
            return false;
        }
        tokio::time::sleep(Duration::from_secs(wait)).await;
        let Some((lat, lon)) = wanted() else { return false };
        if let Some(names) = nearby(client, lat, lon).await {
            if wanted() != Some((lat, lon)) {
                return false;
            }
            match owner.save(&file, &names) {
                Ok(()) => return true,
                Err(error) => eprintln!("places: saving failed: {error}"),
            }
        }
        wait = (wait * 2).clamp(300, 86400);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn big_cities_first_and_nothing_twice() {
        let text = r#"{"elements": [
            {"lat": 50.1, "lon": 10.0, "tags": {"place": "town", "name": "Near", "population": "12 000"}},
            {"lat": 51.0, "lon": 11.0, "tags": {"place": "city", "name": "Köln", "name:en": "\"Cologne\"", "population": "1000000"}},
            {"lat": 50.12, "lon": 10.01, "tags": {"place": "town", "name": "Covered"}},
            {"center": {"lat": 50.5, "lon": 10.5}, "tags": {"aeroway": "aerodrome", "name": "Airport", "iata": "XXX"}},
            {"lat": 49.0, "lon": 10.0, "tags": {}}, {"tags": {"name": "Nowhere"}}]}"#;
        let answer: Answer = serde_json::from_str(text).unwrap();
        let names: Vec<String> = choose(answer.elements, 50.0, 10.0).into_iter().map(|(name, ..)| name).collect();
        assert_eq!(names, ["Airport", "Cologne", "Near"]);
    }
}
