//! Whether a newer version of My Sky is out. GitHub is only asked when the owner has switched the reminder on.

use crate::clock;
use crate::fetch::{Client, Trouble};
use crate::settings::{self, read_json, Owner};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::time::Duration;
use tokio::sync::Mutex;

const WEEK: f64 = 7.0 * 86400.0;
const DAY: f64 = 86400.0;

#[derive(Serialize, Deserialize, Clone, Default, Debug, PartialEq)]
pub(crate) struct Section {
    title: String,
    last: String,
    date: String,
    points: Vec<String>,
}

#[derive(Serialize, Deserialize, Clone, Default)]
#[serde(default)]
struct Found {
    until: f64, // when to ask again
    newest: String,
    changes: Vec<Section>,
}

#[derive(Default)]
pub struct Updates(Mutex<Option<Found>>);

/// The parts of a version, or nothing when it is none.
pub(crate) fn numbers(version: &str) -> Vec<u32> {
    version.split('.').map(|part| part.parse().ok()).collect::<Option<_>>().unwrap_or_default()
}

/// The first or last version in a text, like 0.9.36.
pub(crate) fn last_version(text: &str) -> Option<&str> {
    text.split(|c: char| !(c.is_ascii_digit() || c == '.')).map(|part| part.trim_matches('.')).rfind(|part| numbers(part).len() == 3)
}

/// The sections of CHANGES.md: version, date and the points under it.
pub(crate) fn read_changes(text: &str) -> Vec<Section> {
    let mut sections: Vec<Section> = Vec::new();
    let mut known = false;
    for line in text.lines() {
        if let Some(title) = line.strip_prefix("## ") {
            let last = last_version(title.split('(').next().unwrap_or(""));
            known = last.is_some();
            if let Some(last) = last {
                let date = title.split_once('(').and_then(|(_, rest)| rest.split_once(')')).map_or("", |(date, _)| date);
                sections.push(Section { title: title.split(" (").next().unwrap_or("").trim().into(), last: last.into(), date: date.into(), points: Vec::new() });
            }
        } else if let Some(section) = sections.last_mut().filter(|_| known) {
            match (line.strip_prefix("- "), section.points.last_mut()) {
                (Some(point), _) => section.points.push(point.trim().into()),
                (None, Some(point)) if !line.trim().is_empty() => *point = format!("{point} {}", line.trim()),
                _ => {}
            }
        }
    }
    sections.truncate(40);
    sections.iter_mut().for_each(|section| section.points.truncate(12));
    sections
}

impl Updates {
    /// The newest version and its list of changes, asked at most once a week. After a failure, the next day.
    pub async fn show(&self, owner: &Owner, client: &Client) -> Value {
        let have = settings::version();
        if !owner.get().update_reminder {
            return json!({"installed": have, "newer": false}); // and GitHub is not asked
        }
        let mut found = self.0.lock().await;
        let file = owner.file("update-check.json"); // kept, so that a restart does not ask again
        let mut known = found.take().or_else(|| serde_json::from_value(read_json(&file)?).ok()).unwrap_or_default();
        if clock::now() >= known.until {
            let newest = ask(client).await.unwrap_or_default();
            let mut changes = Vec::new();
            if numbers(&newest) > numbers(have) {
                // Only when there is something new: the list as it was at that release.
                let list = format!("https://raw.githubusercontent.com/darshan64-bit/my-sky/v{newest}/docs/CHANGES.md");
                if let Ok((200, text)) = client.fetch(&list, None, Duration::from_secs(15), 200_000).await {
                    changes = read_changes(&String::from_utf8_lossy(&text));
                }
            }
            known = Found { until: clock::now() + if newest.is_empty() { DAY } else { WEEK }, newest, changes };
            let _ = owner.save(&file, &known);
        }
        let newer = numbers(&known.newest) > numbers(have);
        let new = |section: &&Section| newer && numbers(&section.last) > numbers(have) && numbers(&section.last) <= numbers(&known.newest);
        let answer = json!({
            "installed": have, "newest": known.newest, "newer": newer, "command": settings::run_update(),
            "changes": known.changes.iter().filter(new).collect::<Vec<_>>(), "page": format!("{}/latest", settings::RELEASES),
        });
        *found = Some(known);
        answer
    }

    /// Without the reminder nothing about new versions is kept.
    pub async fn follow_settings(&self, owner: &Owner) {
        if !owner.get().update_reminder {
            *self.0.lock().await = None;
            let _ = std::fs::remove_file(owner.file("update-check.json"));
        }
    }
}

/// The newest version, or nothing when GitHub does not say.
async fn ask(client: &Client) -> Result<String, Trouble> {
    let to = client.leads_to(&format!("{}/latest", settings::RELEASES)).await?;
    let newest = to.rsplit_once("/tag/v").map_or("", |(_, version)| version);
    Ok(if numbers(newest).len() > 1 { newest.into() } else { String::new() })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_list_of_changes_is_read() {
        let text = "# Changes\n\n## 0.9.36 (30 December 2026)\n\n- One point\n  that goes on.\n- Two\n\n## 0.9.20 to 0.9.22 (1 June)\n- Three\n\n## Older\n- Not this\n";
        let sections = read_changes(text);
        assert_eq!(sections.len(), 2);
        assert_eq!((sections[0].title.as_str(), sections[0].date.as_str(), sections[0].points.clone()), ("0.9.36", "30 December 2026", vec!["One point that goes on.".to_string(), "Two".into()]));
        assert_eq!((sections[1].title.as_str(), sections[1].last.as_str(), sections[1].points.len()), ("0.9.20 to 0.9.22", "0.9.22", 1));
        assert!(numbers("0.10.0") > numbers("0.9.36") && numbers("1.0") > numbers("0.10.0") && numbers("x").is_empty());
    }
}
