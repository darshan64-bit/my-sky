//! My Sky: your own aircraft radar website. One program that records what the receiver hears and shows it.

pub mod api;
pub mod clock;
pub mod fetch;
pub mod film;
pub mod geo;
pub mod heatmap;
pub mod lists;
pub mod page;
pub mod paths;
pub mod places;
pub mod reach;
pub mod receiver;
pub mod recorder;
pub mod records;
pub mod routes;
pub mod settings;
pub mod setup;
pub mod short;
pub mod sky;
pub mod start;
pub mod station;
pub mod store;
#[cfg(any(test, fuzzing))]
pub mod strange;
pub mod trends;
pub mod updates;
pub mod upgrade;
pub mod website;
