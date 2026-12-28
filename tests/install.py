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
PIP = Path(f"/usr/local/lib/python3.{sys.version_info.minor}/dist-packages")     # where "sudo pip" puts packages
ANSWERS = ("51.50735, -0.12776", "Test Sky", "")
OPTIONS = ("history", "trends", "aircraft_lookups", "route_lookups", "place_names")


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


quiet = threading.Event()      # the second aircraft no longer sends its callsign


def fake_receiver():
    """Two made-up aircraft that move, written the way readsb does it."""
    READSB.mkdir(exist_ok=True)
    step = 0
    while True:
        step += 1
        aircraft = [{"hex": f"40000{n}", "flight": "" if n == 2 and quiet.is_set() else f"TST{n}", "lat": 51.6 + step * 0.001, "lon": -0.2 + n * 0.1,
                     "alt_baro": 30000, "gs": 440.0, "track": 0.0, "rssi": -20.0, "seen": 0.1, "seen_pos": 0.1}
                    for n in (1, 2)]
        temporary = READSB / "aircraft.json.new"
        temporary.write_text(json.dumps({"now": time.time(), "messages": step, "aircraft": aircraft}))
        os.replace(temporary, READSB / "aircraft.json")
        time.sleep(1)


def broken_pip_packages():
    """What a Pi can look like after "sudo pip install": versions that do not work."""
    for name in ("flask", "werkzeug"):
        folder = PIP / name
        folder.mkdir(parents=True)
        (folder / "__init__.py").write_text("raise ImportError('the wrong copy was used')\n")
    result = subprocess.run(["/usr/bin/python3", "-c", "import flask"], capture_output=True, text=True)
    check("the wrong copy" in result.stderr, "other programs would use the broken Flask")


def get(path):
    with urllib.request.urlopen(SITE + path, timeout=20) as reply:
        return reply.status, reply.read().decode()


def status_of(path):
    """Only the status of an address, also when it is an error."""
    try:
        return get(path)[0]
    except urllib.error.HTTPError as error:
        return error.code


def kept_by_browsers(path):
    """What the site tells a browser about keeping an answer. Chrome once showed old numbers when it brought a tab back."""
    with urllib.request.urlopen(SITE + path, timeout=20) as reply:
        return reply.headers["Cache-Control"]


def settings_page(code, change=None):
    """Read or change the settings like the Settings page does."""
    request = urllib.request.Request(SITE + "/api/settings", headers={"X-Settings-Code": code},
                                     data=json.dumps(change).encode() if change else None)
    if change:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as error:
        return error.code, {}


def wait_for_site():
    for _ in range(40):
        try:
            return get("/")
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

    broken_pip_packages()
    run("apt-get", "install", "-y", "--no-install-recommends", package)
    check(not any(active(name) for name in SERVICES), "nothing starts before the setup")

    status, text, left = answer(["my-sky-setup"], ANSWERS)
    check(status == 0 and not left and "Done. My Sky is running." in text, "the setup finishes")
    check(all(active(name) for name in SERVICES), "both services run")
    page = wait_for_site()[1]
    code = json.loads((DATA / "settings.json").read_text())["code"]
    check("Link   http://" in text and ":5000" in text and f"Code   {code}" in text, "it shows the link and the code")
    check("const WELCOME = true" in page, "the first visit starts with the settings")
    check(not any(settings_page(code)[1][name] for name in OPTIONS), "until then only the basics are on")
    check("const WELCOME = true" in get("/")[1], "also after somebody only looked at them")
    check(settings_page(code, dict.fromkeys(OPTIONS, True))[1]["history"] is True, "they can be turned on")
    page = get("/")[1]
    check("const WELCOME = false" in page and "const HISTORY = true" in page, "then it starts with the map")
    check("Test Sky" in page, "the page shows the station name")
    check("51.50735" in page and "-0.12776" in page, "the station is exactly where it was entered")
    check("TST1" in get("/api/live")[1], "the live map has the aircraft")
    check((DATA.stat().st_mode & 0o777) == 0o700, "only My Sky can read its data")
    owner = subprocess.run(["ps", "-o", "user=", "-C", "python3"], text=True, capture_output=True).stdout
    check("my-sky" in owner, "the services do not run as root")

    time.sleep(45)
    before = stored()
    check(before > 0, f"positions are stored ({before})")

    quiet.set()
    time.sleep(3)
    check("TST2" in get("/api/live")[1], "a callsign stays when the receiver drops it")
    run("systemctl", "restart", "my-sky-web")
    wait_for_site()
    check("TST2" in get("/api/live")[1], "also after the website was restarted")
    quiet.clear()

    print("\n== settings page", flush=True)
    check(settings_page("0000-000")[0] == 403, "a wrong code is refused")
    check(settings_page(code)[1]["name"] == "Test Sky", "the right code shows the settings")
    page = get("/")[1]
    check("<code>sudo my-sky-setup location</code>" in page and "setup.py" not in page, "it names the commands of the installed program")
    check(settings_page(code, {"time_zone": "Asia/Kolkata"})[1]["time_zone"] == "Asia/Kolkata", "the time zone can be changed")
    check(settings_page(code, {"history": False})[0] == 200, "the history can be switched off")
    check("const HISTORY = false" in get("/")[1], "the page follows at once")
    check(json.loads(get("/api/stats")[1])["tracked_today"] == 2, "without a history today's flights still count")
    check(all(kept_by_browsers(path) == "no-store" for path in ("/", "/api/stats", "/api/live", "/api/coverage")), "browsers keep no old numbers")
    range_km = json.loads(get("/api/coverage")[1])["max_range_km"]
    check(range_km > 0, "and the range is known")
    # The made-up aircraft fly on, and new positions may be saved between the two questions: then it is a little farther.
    on_station = json.loads(get("/api/station-status")[1])["max_range_nm"] * 1.852
    check(-1 < on_station - range_km < 8, f"also on the Station page ({range_km}, {on_station:.1f})")
    check(sum(json.loads(get("/api/trends")[1])["flights"]["today"]) == 2, "and the flights of each hour")
    check(settings_page(code, {"history": True, "days": 30})[1]["days"] == 30, "and on again, with 30 days")
    check(settings_page(code, {"days": 31})[0] == 400, "but not with more")
    check(settings_page(code, {"show_station": False})[0] == 200 and ", SHOW_STATION = false;" in get("/")[1], "the station on the map can be hidden")
    check(settings_page(code, {"show_station": True, "days": 7})[0] == 200 and ", SHOW_STATION = true;" in get("/")[1], "and shown again")
    kept = DATA / "update-check.json"
    get("/api/update")
    check(settings_page(code)[1]["update_reminder"] is False and not kept.exists(), "the update reminder is off, and nobody is asked")
    check(settings_page(code, {"update_reminder": True})[1]["update_reminder"] is True, "it can be switched on")
    get("/api/update")
    check(json.loads(kept.read_text())["until"] > time.time() + 80000, "then GitHub is asked, and not again for days")
    check(settings_page(code, {"update_reminder": False})[1]["update_reminder"] is False and not kept.exists(), "and off again, with nothing left")
    check(settings_page(code, {"code": "12345678"})[0] == 400, "a code that is easy to guess is refused")
    check(settings_page(code, {"code": "Kite 2026-sky"})[0] == 200 and settings_page("kite2026SKY")[0] == 200, "the owner can choose a code")
    check(settings_page(code)[0] == 403, "then the first one is refused")
    code = "Kite 2026-sky"
    check(settings_page(code, {"trends": False})[1]["trends"] is False and status_of("/api/trends") == 404, "Trends can be switched off")
    check(not (DATA / "readings.json").exists(), "and nothing is saved for them")
    check(settings_page(code, {"trends": True})[1]["trends"] is True and status_of("/api/trends") == 200, "and on again")
    status, shown, _ = answer(["my-sky-setup", "code", "new"], ())
    fresh = json.loads((DATA / "settings.json").read_text())["code"]
    check(status == 0 and fresh in shown and fresh != code, "a new code can be made")
    check(settings_page(code)[0] == 403 and settings_page(fresh)[0] == 200, "only the new code works")

    print("\n== in a browser", flush=True)
    browser = os.environ.get("BROWSER_PYTHON")
    if browser:
        script = str(Path(__file__).with_name("browser.py"))
        check(run(browser, script, SITE, fresh, ok=False).returncode == 0, "the page works in Chrome")

    print("\n== update", flush=True)
    run("apt-get", "install", "-y", "--reinstall", package)
    wait_for_site()
    check(all(active(name) for name in SERVICES), "both services run after an update")
    check(stored() >= before, "the history is kept")
    check("Test Sky" in get("/")[1], "the settings are kept")

    print("\n== a damaged file", flush=True)
    page = Path("/usr/share/my-sky/page.html")
    page.write_text("damaged")
    run("apt-get", "install", "-y", "--reinstall", package)
    check("Test Sky" in wait_for_site()[1], "installing again repairs it")

    print("\n== removal", flush=True)
    run("apt-get", "remove", "-y", "my-sky")
    check(not any(active(name) for name in SERVICES), "the services are gone")
    check((DATA / "flights.db").exists(), "remove keeps the history")
    run("apt-get", "purge", "-y", "my-sky")
    check(not DATA.exists(), "purge deletes the history")
    check(not Path("/usr/share/my-sky").exists(), "no program files are left")
    check((PIP / "flask/__init__.py").exists(), "packages of the owner are not touched")
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
