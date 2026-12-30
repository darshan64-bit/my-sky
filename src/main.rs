//! My Sky: your own aircraft radar website. This looks what the program is asked to do.

use my_sky::settings::{self, Owner};
use my_sky::{setup, start, upgrade, website};
use std::process::ExitCode;
use std::time::Duration;

fn main() -> ExitCode {
    let words: Vec<String> = std::env::args().collect();
    // The commands my-sky-setup and my-sky-update are links to this program.
    let name = words.first().and_then(|name| name.rsplit('/').next()).unwrap_or("");
    let rest: Vec<&str> = words.iter().skip(1).map(String::as_str).collect();
    match (name, &rest[..]) {
        ("my-sky-setup", rest) | (_, ["setup", rest @ ..]) => setup::main(rest),
        ("my-sky-update", rest) | (_, ["update", rest @ ..]) => upgrade::main(rest),
        (_, []) if settings::in_docker() => match setup::prepare_docker() {
            Ok(()) => start::run(Owner::usual(), website::open),
            Err(setup::Stop(reason)) => {
                eprintln!("{reason}");
                std::thread::sleep(Duration::from_secs(20)); // Docker starts it again and again
                ExitCode::FAILURE
            }
        },
        (_, []) => start::run(Owner::usual(), website::open),
        (_, ["--version"]) => {
            println!("My Sky {}", settings::version());
            ExitCode::SUCCESS
        }
        (_, ["health"]) => {
            // Docker asks this now and then.
            let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build();
            let answers = runtime.is_ok_and(|runtime| runtime.block_on(setup::running(Owner::usual().get().port, 1)).is_some());
            if answers { ExitCode::SUCCESS } else { ExitCode::FAILURE }
        }
        _ => {
            eprintln!("My Sky {}. To set it up: {}", settings::version(), settings::run_setup());
            ExitCode::FAILURE
        }
    }
}
