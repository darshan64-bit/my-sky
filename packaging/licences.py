#!/usr/bin/env python3
"""Prints the licence of My Sky and those of all parts by others that are inside the program: packaging/licences.py TARGET

It asks cargo which parts these are, and takes the licence files that came with them.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

target = sys.argv[1]
about = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", target],
                                  capture_output=True, check=True, text=True).stdout)
needs = {node["id"]: [one["pkg"] for one in node["deps"] if any(kind["kind"] in (None, "normal") for kind in one["dep_kinds"])]
         for node in about["resolve"]["nodes"]}
inside, open_ones = set(), [about["resolve"]["root"]]
while open_ones:
    one = open_ones.pop()
    if one not in inside:
        inside.add(one)
        open_ones += needs[one]

texts, missing = {}, []
for part in sorted((part for part in about["packages"] if part["id"] in inside and part["id"] != about["resolve"]["root"]), key=lambda part: part["name"]):
    name = f"{part['name']} {part['version']} ({part['license']})"
    folder = Path(part["manifest_path"]).parent
    files = sorted(file for file in folder.iterdir() if re.match(r"(licen[cs]e|copying|notice|copyright)", file.name, re.IGNORECASE) and file.is_file())
    for file in files:
        text = file.read_text(encoding="utf-8", errors="replace").strip()
        texts.setdefault(re.sub(r"\s+", " ", text), [text, []])[1].append(name)
    if not files:
        missing.append(name)

line = "-" * 78
print(Path("LICENSE").read_text(encoding="utf-8").strip())
print(f"\n{line}\nInside the program are parts by others. Thank you! These are their licences.\n")
print("SQLite (in libsqlite3-sys) is in the public domain. The C library is musl, under the MIT licence:\n"
      "Copyright © 2005-2020 Rich Felker, et al.")
if missing:
    print("\nThese came without a file of their own:\n" + "\n".join(f"  {name}" for name in missing))
for text, names in texts.values():
    print(f"\n{line}\n" + "\n".join(dict.fromkeys(names)) + f"\n{line}\n\n{text}")
