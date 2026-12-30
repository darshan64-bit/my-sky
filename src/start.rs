//! Starts everything and stops it again: the recorder, the list of the receiver and the website.

use crate::recorder::{self, Order};
use crate::settings::{self, Owner};
use crate::sky::Sky;
use crate::website::{self, App};
use std::future::Future;
use std::process::ExitCode;
use std::sync::{mpsc, Arc, Mutex};
use std::time::Duration;
use tokio::signal::unix::{signal, SignalKind};

/// Record and show the aircraft until the program is stopped.
///
/// site: opens the website and answers everybody who asks, for ever.
pub fn run<S: Future<Output = ()> + Send + 'static>(owner: Owner, site: impl FnOnce(Arc<App>) -> S) -> ExitCode {
    let owner = Arc::new(owner);
    // Two of them would write over each other's flights. The system gives the folder free when the program ends, however it ends.
    let folder = std::fs::File::open(&owner.folder);
    if let Ok(Err(std::fs::TryLockError::WouldBlock)) = folder.as_ref().map(std::fs::File::try_lock) {
        eprintln!("My Sky is already running with the folder {}.", owner.folder.display());
        return ExitCode::FAILURE;
    }
    let sky = Arc::new(Mutex::new(Sky::default()));
    let (orders, given) = mpsc::channel();
    if owner.get().place.is_none() {
        println!("{} Run: {}", settings::NO_LOCATION, settings::run_setup());
    }
    let recorder = {
        let (owner, sky) = (owner.clone(), sky.clone());
        std::thread::Builder::new().name("recorder".into()).spawn(move || recorder::work(owner, sky, given))
    };
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().max_blocking_threads(4).thread_keep_alive(Duration::from_secs(10)).build();
    let (recorder, runtime) = match (recorder, runtime) {
        (Ok(recorder), Ok(runtime)) => (recorder, runtime),
        (Err(error), _) | (_, Err(error)) => {
            eprintln!("My Sky cannot start: {error}");
            return ExitCode::FAILURE;
        }
    };
    let app = App::new(owner.clone(), sky, orders.clone());
    let good = runtime.block_on(show(&app, site));
    // Save what is still in memory.
    app.trends.save(&owner);
    let _ = orders.send(Order::Stop);
    let saved = recorder.join().is_ok();
    runtime.shutdown_timeout(Duration::from_millis(200));
    if good && saved { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}

/// Serve the website until the program is told to stop. False when something went wrong.
async fn show<S: Future<Output = ()> + Send + 'static>(app: &Arc<App>, site: impl FnOnce(Arc<App>) -> S) -> bool {
    app.fill_range();
    app.find_places();
    app.updates.follow_settings(&app.owner).await;
    let (Ok(mut end), Ok(mut interrupt)) = (signal(SignalKind::terminate()), signal(SignalKind::interrupt())) else { return false };
    // Each of these goes on for ever. When one of them ends, something is wrong, and the system starts My Sky again.
    let (done, mut ended) = tokio::sync::mpsc::channel::<&str>(1);
    let keep = |name: &'static str, task: tokio::task::JoinHandle<()>| {
        let done = done.clone();
        tokio::spawn(async move {
            let _ = task.await;
            let _ = done.send(name).await;
        });
    };
    keep("list of the receiver", tokio::spawn(website::listen(app.clone())));
    keep("website", tokio::spawn(site(app.clone())));
    keep("heatmap", tokio::spawn(website::keep_heatmap(app.clone())));
    keep("trends", tokio::spawn(website::keep_trends(app.clone())));
    std::future::poll_fn(|context| {
        if end.poll_recv(context).is_ready() || interrupt.poll_recv(context).is_ready() {
            return std::task::Poll::Ready(true);
        }
        ended.poll_recv(context).map(|name| {
            eprintln!("My Sky has to start again: {} stopped.", name.unwrap_or("something"));
            false
        })
    })
    .await
}
