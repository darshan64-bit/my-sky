//! Prints the licence of My Sky and those of all parts by others that are inside the program: licences TARGET
//!
//! It asks cargo which parts these are, and takes the licence files that came with them. It needs nothing but Rust itself:
//!
//!     rustc --edition 2021 -o /tmp/licences examples/licences.rs && /tmp/licences x86_64-unknown-linux-musl

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::{env, fs};

/// The folder where cargo keeps the source of a part, as in "serde-1.0.0".
fn folder_of(part: &str) -> PathBuf {
    let home = env::var_os("CARGO_HOME").map(PathBuf::from).unwrap_or_else(|| Path::new(&env::var_os("HOME").expect("HOME is set")).join(".cargo"));
    let sources = fs::read_dir(home.join("registry/src")).expect("cargo has downloaded the parts");
    sources.flatten().map(|source| source.path().join(part)).find(|folder| folder.is_dir()).unwrap_or_else(|| panic!("no source of {part}"))
}

fn text_of(file: &Path) -> String {
    let text = fs::read(file).unwrap_or_else(|error| panic!("{}: {error}", file.display()));
    String::from_utf8_lossy(&text).replace("\r\n", "\n").replace('\r', "\n").trim().to_string()
}

fn is_licence(file: &Path) -> bool {
    let name = file.file_name().unwrap_or_default().to_string_lossy().to_lowercase();
    file.is_file() && ["license", "licence", "copying", "notice", "copyright"].iter().any(|start| name.starts_with(start))
}

/// A licence, and the parts that came with it. Only its words count, not the lines.
struct Licence { words: String, text: String, parts: Vec<String> }

fn main() {
    let target = env::args().nth(1).expect("for which kind of computer? For example x86_64-unknown-linux-musl");
    let tree = Command::new("cargo").args(["tree", "--locked", "--edges", "normal", "--prefix", "none", "--format", "{p}\t{l}", "--target", &target]).output().expect("cargo runs");
    assert!(tree.status.success(), "{}", String::from_utf8_lossy(&tree.stderr));

    // A line is "serde v1.0.0<tab>MIT OR Apache-2.0", with a remark such as (proc-macro) or (*) behind either. The first is My Sky.
    let parts: BTreeSet<(String, String, String)> = String::from_utf8(tree.stdout).expect("names are text").lines().skip(1).filter_map(|line| {
        let (part, licence) = line.split_once('\t')?;
        let mut words = part.split(' ');
        let (name, version) = (words.next()?, words.next()?.strip_prefix('v')?);
        Some((name.into(), version.into(), licence.trim_end_matches(" (*)").into()))
    }).collect();
    assert!(!parts.is_empty(), "cargo names no parts");

    // The same text is printed once, with all parts that use it.
    let (mut licences, mut missing) = (Vec::<Licence>::new(), Vec::new());
    for (name, version, licence) in parts {
        let shown = format!("{name} {version} ({licence})");
        let mut files: Vec<_> = fs::read_dir(folder_of(&format!("{name}-{version}"))).expect("the folder of a part").flatten().map(|file| file.path()).filter(|file| is_licence(file)).collect();
        files.sort();
        if files.is_empty() { missing.push(shown.clone()); }
        for file in files {
            let text = text_of(&file);
            let words = text.split_whitespace().collect::<Vec<_>>().join(" ");
            match licences.iter_mut().find(|known| known.words == words) {
                Some(known) if known.parts.contains(&shown) => {}
                Some(known) => known.parts.push(shown.clone()),
                None => licences.push(Licence { words, text, parts: vec![shown.clone()] }),
            }
        }
    }

    let line = "-".repeat(78);
    println!("{}", text_of(Path::new("LICENSE")));
    println!("\n{line}\nInside the program are parts by others. Thank you! These are their licences.\n");
    println!("SQLite (in libsqlite3-sys) is in the public domain. The C library is musl, under the MIT licence:\nCopyright © 2005-2020 Rich Felker, et al.");
    if !missing.is_empty() { println!("\nThese came without a file of their own:\n  {}", missing.join("\n  ")); }
    for Licence { text, parts, .. } in licences { println!("\n{line}\n{}\n{line}\n\n{text}", parts.join("\n")); }
}
