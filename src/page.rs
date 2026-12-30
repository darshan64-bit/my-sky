//! The page with the owner's settings filled in, and the few files that it loads.

use crate::settings::{self, read_json, Owner, Settings};
use flate2::{write::GzEncoder, Compression};
use hyper::body::Bytes;
use serde::Serialize;
use std::io::Write;

const PAGE: &str = include_str!("../page.html");
const AIRLINES: &str = include_str!("../airlines.json");
const SHAPES: &str = include_str!("../aircraft-shapes.json");
const NAMES: &str = include_str!("../aircraft-names.json");

/// A value as JavaScript that cannot end the script it stands in.
fn script(value: impl Serialize) -> String {
    serde_json::to_string(&value).unwrap_or_default().replace('<', "\\u003c")
}

/// A text as HTML.
pub fn html(text: &str) -> String {
    text.chars().fold(String::with_capacity(text.len()), |mut out, c| {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#x27;"),
            _ => out.push(c),
        }
        out
    })
}

fn days(count: i64) -> String {
    if count == 1 { "1 day".into() } else { format!("{count} days") }
}

/// For the About page: everything that is written to the disk, and how long it stays.
///
/// docs/DETAILS.md lists the same with the name of each file. Please keep both complete.
fn what_is_saved(owner: &Owner, settings: &Settings) -> String {
    let kept = days(settings.history_days);
    let mut all = vec![
        ("Where aircraft flew", if settings.history { kept.as_str() } else { "Not saved" }),
        ("Records, with flight number and time", "Until reset"),
        ("Farthest distance in each direction", "Today and yesterday"),
    ];
    if !settings.history || settings.history_days == 1 {
        all.push(("Number of flights in each hour", "Today and yesterday"));
    }
    all.push(("Trends: reception and Pi temperature", if settings.trends { "7 days" } else { "Off, not saved" }));
    if settings.place_names || owner.places().exists() {
        all.push(("Names of airports and towns", "Until replaced"));
    }
    if settings.update_reminder {
        all.push(("Last look for a new version", "1 week"));
    }
    all.extend([
        ("Settings, with location and keys", "Until changed"),
        ("Errors, in the system log", "As the Pi is set"),
        ("Aircraft types and routes", "Not saved"),
        ("Who opens this website", "Not saved"),
    ]);
    all.iter().map(|(what, how_long)| format!("<div><dt>{what}</dt><dd>{how_long}</dd></div>")).collect()
}

/// What stands for a name between two @@ in page.html.
fn value(name: &str, owner: &Owner, settings: &Settings, decoder: &str) -> Option<String> {
    let kept = days(settings.keep_days());
    Some(match name {
        "NAME" => html(&settings.name),
        "NAME_SCRIPT" => script(&settings.name),
        "LATITUDE" => script(settings.place.map(|(lat, _)| lat)),
        "LONGITUDE" => script(settings.place.map(|(_, lon)| lon)),
        "TIME_ZONE" => script(&settings.zone_name),
        "MAP_KEY" => script(&settings.map_key),
        "ESRI_KEY" => script(&settings.esri_key),
        "OPENWEATHER_KEY" => script(&settings.openweather_key),
        "WEATHER" => script(settings.weather),
        "PLACES" => script(read_json(&owner.places()).filter(|_| settings.place_names).unwrap_or_else(|| serde_json::json!([]))),
        "AIRLINES" => AIRLINES.replace('<', "\\u003c"),
        "SHAPES" => SHAPES.replace('<', "\\u003c"),
        "NAMES" => NAMES.replace('<', "\\u003c"),
        "DAYS_TEXT" => kept,
        "DAYS" => settings.keep_days().to_string(),
        "HISTORY" => script(settings.history),
        "WELCOME" => script(settings.welcome),
        "SHOW_STATION" => script(settings.show_station),
        "TRENDS" => script(settings.trends),
        "SAVED" => what_is_saved(owner, settings),
        "KEEPS" => if settings.history { kept } else { "no past flights".into() },
        "LOOKUPS" => script(settings.aircraft_lookups),
        "ROUTES" => script(settings.route_lookups),
        "HISTORY_BIG" => if settings.history { kept.replacen(' ', " <small>", 1) + "</small>" } else { "Off".into() },
        "HISTORY_TEXT" => {
            if settings.history {
                format!("Separately, one position a second is saved for each aircraft, to keep {kept} of history. Older flights are deleted.")
            } else {
                "The history is switched off. The path of an aircraft in range is only kept in memory, until about 15 minutes after its last signal.".into()
            }
        }
        "CODE_COMMAND" => html(&format!("{} code", settings::run_setup())),
        "SETUP_COMMAND" => html(settings::run_setup()),
        "MENU_COMMAND" => html(&settings::run_setup().replace("exec", "exec -it")),
        "DECODER" => html(decoder),
        "VERSION" => html(settings::version()),
        "MAP_CREDIT" => {
            if settings.map_key.is_empty() { String::new() } else { " &copy; <a href=\"https://carto.com/attribution\" target=\"_blank\" rel=\"noopener\">CARTO</a>".into() }
        }
        _ => return None,
    })
}

/// The whole page, compressed as browsers ask for it. It never exists in memory as a whole.
pub fn fill(owner: &Owner, settings: &Settings, decoder: &str) -> Bytes {
    fill_in(PAGE, |name| value(name, owner, settings, decoder))
}

fn fill_in(mut text: &str, value: impl Fn(&str) -> Option<String>) -> Bytes {
    let mut packer = GzEncoder::new(Vec::new(), Compression::new(6));
    // Writing into memory cannot fail.
    while let Some(at) = text.find("@@") {
        let _ = packer.write_all(&text.as_bytes()[..at]);
        let rest = &text[at + 2..];
        let name = rest.split_once("@@").map(|(name, _)| name).filter(|name| name.len() < 20);
        match name.and_then(|name| Some((name, value(name)?))) {
            Some((name, value)) => {
                let _ = packer.write_all(value.as_bytes());
                text = &rest[name.len() + 2..];
            }
            None => {
                let _ = packer.write_all(b"@@");
                text = rest;
            }
        }
    }
    let _ = packer.write_all(text.as_bytes());
    Bytes::from(packer.finish().unwrap_or_default())
}

/// The files that the page loads: name, kind, and content.
pub const FILES: [(&str, &str, &[u8]); 9] = [
    ("icon.svg", "image/svg+xml", include_bytes!("../static/icon.svg")),
    ("fonts/b612-400.woff2", "font/woff2", include_bytes!("../static/fonts/b612-400.woff2")),
    ("fonts/b612-700.woff2", "font/woff2", include_bytes!("../static/fonts/b612-700.woff2")),
    ("fonts/b612-mono-400.woff2", "font/woff2", include_bytes!("../static/fonts/b612-mono-400.woff2")),
    ("fonts/b612-mono-700.woff2", "font/woff2", include_bytes!("../static/fonts/b612-mono-700.woff2")),
    ("fonts/OFL.txt", "text/plain; charset=utf-8", include_bytes!("../static/fonts/OFL.txt")),
    ("leaflet-1.9.4/leaflet.css", "text/css; charset=utf-8", include_bytes!("../static/leaflet-1.9.4/leaflet.css")),
    ("leaflet-1.9.4/leaflet.js", "text/javascript; charset=utf-8", include_bytes!("../static/leaflet-1.9.4/leaflet.js")),
    ("leaflet-1.9.4/LICENSE", "text/plain; charset=utf-8", include_bytes!("../static/leaflet-1.9.4/LICENSE")),
];

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;

    fn text(packed: &[u8]) -> String {
        let mut text = String::new();
        flate2::read::GzDecoder::new(packed).read_to_string(&mut text).unwrap();
        text
    }

    #[test]
    fn every_name_in_the_page_has_a_value() {
        let folder = std::env::temp_dir().join(format!("my-sky-page-{}", std::process::id()));
        let owner = Owner::new(folder);
        let answers = serde_json::json!({"name": "A<b>&\"</script>", "latitude": 50.5, "longitude": 10.25, "map_key": "k1", "days": 1});
        let page = text(&fill(&owner, &Settings::from(answers.as_object().unwrap()), "Glint"));
        for name in ["@@NAME", "@@DAYS", "@@SAVED", "@@LAT", "@@VERSION", "@@DECODER"] {
            assert!(!page.contains(name), "{name}");
        }
        assert!(page.contains("A&lt;b&gt;&amp;") && !page.contains("A<b>") && page.contains("50.5") && page.len() > 700_000);
        assert!(page.contains("1 <small>day</small>"));
    }

    #[test]
    fn unknown_names_stay_as_they_are() {
        let value = |name: &str| (name == "ONE").then(|| "1".to_string());
        assert_eq!(text(&fill_in("a@@ONE@@b @@TWO@@ @@ONE@@@@ONE@@ x@@", value)), "a1b @@TWO@@ 11 x@@");
        assert_eq!(text(&fill_in("@@@ONE@@", value)), "@@@ONE@@");
    }
}
