#!/usr/bin/env python3
"""Installs the package on a throwaway computer and checks that everything works.

GitHub runs this before a version is published. Do not run it on a Pi that you use:
it creates made-up aircraft and removes My Sky with all its data at the end.

    sudo python3 tests/install.py dist/my-sky_0.9.0_all.deb
"""

import json
import os
import pty
import select
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

DATA = Path("/var/lib/my-sky")
READSB = Path("/run/readsb")
SERVICES = ("my-sky-web", "my-sky-collector")
SITE = "http://127.0.0.1:5000"
ANSWERS = ("y", "Test Sky", "51.5, -0.1", "Europe/London", "", "", "a-test-key", "n")


def run(*command, ok=True):
    print("$", *command, flush=True)
    result = subprocess.run(command, text=True, capture_output=True)
    print(result.stdout[-3000:], result.stderr[-3000:], flush=True)
    if ok:
        check(result.returncode == 0, f"{command[0]} {command[1]} works")
    return result


def check(passed, what):
    print("PASS" if passed else "FAIL", what, flush=True)
    if not passed:
        for name in SERVICES:
            subprocess.run(["journalctl", "-u", name, "-n", "30", "--no-pager"])
        raise SystemExit(1)


def answer(command, answers):
    """Run a program in a terminal of its own and type the answers."""
    answers = list(answers)
    child, terminal = pty.fork()
    if child == 0:
        os.execvp(command[0], command)
    text, seen, until = "", 0, time.time() + 900
    while time.time() < until:
        if select.select([terminal], [], [], 1)[0]:
            try:
                data = os.read(terminal, 4096)
            except OSError:
                break
            if not data:
                break
            text += data.decode(errors="replace")
        elif answers and text[seen:].rstrip().endswith(":"):
            seen = len(text)
            os.write(terminal, (answers.pop(0) + "\n").encode())
    status = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    print(text.replace("\r", ""), flush=True)
    return status, text, answers


def fake_receiver():
    """Two made-up aircraft that move, written the way readsb does it."""
    READSB.mkdir(exist_ok=True)
    step = 0
    while True:
        step += 1
        aircraft = [{"hex": f"40000{n}", "flight": f"TST{n}", "lat": 51.6 + step * 0.001, "lon": -0.2 + n * 0.1,
                     "alt_baro": 30000, "gs": 440.0, "track": 0.0, "rssi": -20.0, "seen": 0.1, "seen_pos": 0.1}
                    for n in (1, 2)]
        temporary = READSB / "aircraft.json.new"
        temporary.write_text(json.dumps({"now": time.time(), "messages": step, "aircraft": aircraft}))
        os.replace(temporary, READSB / "aircraft.json")
        time.sleep(1)


def get(path):
    with urllib.request.urlopen(SITE + path, timeout=20) as reply:
        return reply.status, reply.read().decode()


def wait_for_site():
    for _ in range(40):
        try:
            return get("/")
        except urllib.error.HTTPError:
            raise     # it answers, with an error
        except OSError:
            time.sleep(1)
    check(False, "the website answers")


def stored():
    conn = sqlite3.connect(f"file:{DATA / 'flights.db'}?mode=ro", uri=True)
    try:
        return conn.execute("SELECT count(*) FROM positions").fetchone()[0]
    finally:
        conn.close()


def active(name):
    return subprocess.run(["systemctl", "is-active", "--quiet", name]).returncode == 0


def main():
    if os.geteuid() or len(sys.argv) != 2 or DATA.exists():
        raise SystemExit(__doc__)
    package = os.path.abspath(sys.argv[1])
    threading.Thread(target=fake_receiver, daemon=True).start()

    run("apt-get", "install", "-y", package)
    check(not any(active(name) for name in SERVICES), "nothing starts before the setup")

    status, text, left = answer(["my-sky-setup"], ("n",))
    check(status != 0 and "Nothing was installed" in text and not active("my-sky-web"), "saying no stops the setup")

    status, text, left = answer(["my-sky-setup"], ANSWERS)
    check(status == 0 and not left and "Done. Open http://localhost:5000" in text, "the setup finishes")
    check(all(active(name) for name in SERVICES), "both services run")
    check("Test Sky" in wait_for_site()[1], "the page shows the station name")
    check("TST1" in get("/api/live")[1], "the live map has the aircraft")
    check((DATA.stat().st_mode & 0o777) == 0o700, "only My Sky can read its data")
    owner = subprocess.run(["ps", "-o", "user=", "-C", "python3"], text=True, capture_output=True).stdout
    check("my-sky" in owner, "the services do not run as root")

    time.sleep(45)
    before = stored()
    check(before > 0, f"positions are stored ({before})")

    print("\n== update", flush=True)
    run("apt-get", "install", "-y", "--reinstall", package)
    wait_for_site()
    check(all(active(name) for name in SERVICES), "both services run after an update")
    check(stored() >= before, "the history is kept")
    check("Test Sky" in get("/")[1], "the settings are kept")

    print("\n== a changed file", flush=True)
    page = Path("/usr/share/my-sky/page.html")
    original = page.read_bytes()
    page.write_bytes(original + b"\n")
    run("systemctl", "restart", "my-sky-web")
    time.sleep(5)
    try:
        wait_for_site()
        check(False, "a changed file stops the website")
    except urllib.error.HTTPError as error:
        check(error.code == 503, "a changed file stops the website")
    run("apt-get", "install", "-y", "--reinstall", package)
    check("Test Sky" in wait_for_site()[1], "installing again repairs it")

    print("\n== removal", flush=True)
    run("apt-get", "remove", "-y", "my-sky")
    check(not any(active(name) for name in SERVICES), "the services are gone")
    check((DATA / "flights.db").exists(), "remove keeps the history")
    run("apt-get", "purge", "-y", "my-sky")
    check(not DATA.exists(), "purge deletes the history")
    check(not Path("/usr/share/my-sky").exists(), "no program files are left")
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
