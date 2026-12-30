#!/usr/bin/env python3
"""Installs the package on a throwaway computer and checks that everything works.

GitHub runs this before a version is published. Do not run it on a Pi that you use:
it creates made-up aircraft and removes My Sky with all its data at the end.

    sudo python3 tests/install.py dist/my-sky-amd64.deb [LAST_IN_PYTHON.deb dist/my-sky.deb]

With the two packages behind it, it also tests the change from Python: my-sky.deb is the one that those versions update with.
"""

import hashlib
import http.server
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
SERVICES = ("my-sky",)
BEFORE = ("my-sky-web", "my-sky-collector")       # of the versions in Python
SITE = "http://127.0.0.1:5000"
GITHUB = 8099        # the port of the made-up GitHub
ANSWERS = ("51.50735, -0.12776", "Test Sky", "")
OPTIONS = ("history", "trends", "aircraft_lookups", "route_lookups", "place_names")


def run(*command, ok=True):
    print("$", *command, flush=True)
    result = subprocess.run(command, text=True, capture_output=True)
    print(result.stdout[-3000:], result.stderr[-3000:], flush=True)
    if ok:
        check(result.returncode == 0, f"{' '.join(command[:2])} works")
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


def stored(what="SELECT count(*) FROM positions"):
    conn = sqlite3.connect(f"file:{DATA / 'flights.db'}?mode=ro", uri=True)
    try:
        return conn.execute(what).fetchone()[0]
    finally:
        conn.close()


def paths():
    """The number of positions in the replay of each flight."""
    return [len(json.loads(get(f"/api/history/session/{one['session_id']}")[1])) for one in json.loads(get("/api/aircraft?limit=100")[1])["items"]]


def active(name):
    return subprocess.run(["systemctl", "is-active", "--quiet", name]).returncode == 0


def fake_github(package, version):
    """Answers the old updater the way GitHub does."""
    content = Path(package).read_bytes()
    place = f"/releases/download/v{version}/my-sky.deb"
    files = {f"/releases/tag/v{version}": b"the page of a release", place: content,
             f"{place}.sha256": f"{hashlib.sha256(content).hexdigest()}  my-sky.deb\n".encode()}

    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            answer = files.get(self.path)
            self.send_response(302 if self.path == "/releases/latest" else 200 if answer else 404)
            if self.path == "/releases/latest":
                self.send_header("Location", f"/releases/tag/v{version}")
            self.send_header("Content-Length", str(len(answer or b"")))
            self.end_headers()
            self.wfile.write(answer or b"")

    http.server.ThreadingHTTPServer(("127.0.0.1", GITHUB), Answer).serve_forever()


def change_from_python(old, new, package):
    """An update from the last version in Python, and the way back. The flights stay, and the owner has to do nothing."""
    print("\n== change from Python", flush=True)
    run("apt-get", "install", "-y", "--no-install-recommends", old)
    check(answer(["my-sky-setup"], ANSWERS)[0] == 0, "the version in Python is set up")
    wait_for_site()
    code = json.loads((DATA / "settings.json").read_text())["code"]
    check(settings_page(code, {"history": True, "days": 7, "trends": True})[1]["history"] is True, "it keeps a history")
    time.sleep(70)
    before = paths()
    check(len(before) == 2 and min(before) > 6, f"it has two flights ({before})")
    # The updater of the old version does it, with a GitHub on this computer.
    updater, version = Path("/usr/bin/my-sky-update"), subprocess.check_output(["dpkg-deb", "-f", new, "Version"], text=True).strip()
    threading.Thread(target=fake_github, args=(new, version), daemon=True).start()
    text = updater.read_text()
    check(text.count("https://github.com/darshan64-bit/my-sky/releases") == 1, "the address of the releases is in the old updater")
    updater.write_text(text.replace("https://github.com/darshan64-bit/my-sky/releases", f"http://127.0.0.1:{GITHUB}/releases"))
    check(f"My Sky {version} is installed." in run("my-sky-update").stdout, "the old updater installs the new version")
    wait_for_site()
    check(active("my-sky") and not any(active(name) for name in BEFORE), "after the update one service runs, and the old ones do not")
    check(settings_page(code)[1]["days"] == 7, "the settings and the code are the same")
    time.sleep(40)
    after = paths()
    check(len(after) == 2 and min(after) > min(before) + 25, f"the same flights go on, now with a position every second ({after})")
    run("systemctl", "restart", "my-sky")
    wait_for_site()
    check(min(paths()) >= min(after), "also after a restart")
    check(os.path.islink("/usr/bin/my-sky"), "this was the package that fits every computer")
    run("apt-get", "install", "-y", "--reinstall", package)
    wait_for_site()
    check(not os.path.islink("/usr/bin/my-sky") and not os.path.exists("/usr/lib/my-sky"), "the one for this kind of computer takes its place")
    check(active("my-sky") and min(paths()) >= min(after), "and the same flights go on")
    run("apt-get", "install", "-y", "--allow-downgrades", old)
    wait_for_site()
    time.sleep(12)
    check(all(active(name) for name in BEFORE) and not active("my-sky"), "the way back: the old services run again")
    back = paths()
    check(min(back) >= min(before), f"the flights of the old version are all there ({back})")
    run("apt-get", "purge", "-y", "my-sky")
    check(not DATA.exists(), "gone")


def main():
    if os.geteuid() or len(sys.argv) not in (2, 4) or DATA.exists():
        raise SystemExit(__doc__)
    package = os.path.abspath(sys.argv[1])
    threading.Thread(target=fake_receiver, daemon=True).start()
    if len(sys.argv) == 4:
        change_from_python(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]), package)

    run("apt-get", "install", "-y", "--no-install-recommends", package)
    check(not any(active(name) for name in SERVICES), "nothing starts before the setup")

    status, text, left = answer(["my-sky-setup"], ANSWERS)
    check(status == 0 and not left and "Done. My Sky is running." in text, "the setup finishes")
    check(all(active(name) for name in SERVICES), "the service runs")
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
    owner = subprocess.run(["ps", "-o", "user=", "-C", "my-sky"], text=True, capture_output=True).stdout.split()
    check(owner == ["my-sky"], f"one program runs, and not as root ({owner})")

    time.sleep(45)
    before = stored()
    check(before > 0, f"positions are stored ({before} rows)")
    seconds = paths()
    check(len(seconds) == 2 and min(seconds) > 30, f"the replay has a position every second ({seconds})")

    quiet.set()
    time.sleep(3)
    check("TST2" in get("/api/live")[1], "a callsign stays when the receiver drops it")
    run("systemctl", "restart", "my-sky")
    wait_for_site()
    check("TST2" in get("/api/live")[1], "also after a restart")
    after = paths()
    check(len(after) == 2 and min(after) >= min(seconds) - 3, f"a restart loses nothing, and the flights go on ({after})")
    quiet.clear()

    print("\n== settings page", flush=True)
    check(settings_page("0000-000")[0] == 403, "a wrong code is refused")
    check(settings_page(code)[1]["name"] == "Test Sky", "the right code shows the settings")
    page = get("/")[1]
    check("<code>sudo my-sky-setup location</code>" in page and "MY_SKY" not in page, "it names the commands of the installed program")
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
    status, shown, left = answer(["my-sky-setup"], ("17", "y", "99", "0", "0"))
    check(status == 0 and "Keep a history" in shown and "from 0 to 19" in shown, "the terminal shows all settings")
    check(settings_page(fresh)[1]["update_reminder"] is True, "and changes them")
    settings_page(fresh, {"update_reminder": False})
    check(settings_page(code)[0] == 403 and settings_page(fresh)[0] == 200, "only the new code works")

    print("\n== in a browser", flush=True)
    browser = os.environ.get("BROWSER_PYTHON")
    if browser:
        script = str(Path(__file__).with_name("browser.py"))
        check(run(browser, script, SITE, fresh, ok=False).returncode == 0, "the page works in Chrome")

    print("\n== update", flush=True)
    check(settings_page(fresh, {"history": True})[1]["history"] is True, "the history is on")
    run("apt-get", "install", "-y", "--reinstall", package)
    wait_for_site()
    check(all(active(name) for name in SERVICES), "the service runs after an update")
    check(max(paths()) >= max(after), "the history is kept")
    check("Test Sky" in get("/")[1], "the settings are kept")

    print("\n== a damaged file", flush=True)
    run("systemctl", "stop", "my-sky")
    Path("/usr/bin/my-sky").write_text("damaged")
    run("apt-get", "install", "-y", "--reinstall", package)
    check("Test Sky" in wait_for_site()[1], "installing again repairs it")

    print("\n== removal", flush=True)
    run("apt-get", "remove", "-y", "my-sky")
    check(not any(active(name) for name in SERVICES), "the services are gone")
    check((DATA / "flights.db").exists(), "remove keeps the history")
    run("apt-get", "purge", "-y", "my-sky")
    check(not DATA.exists(), "purge deletes the history")
    check(not any(Path("/usr/bin").glob("my-sky*")) and not Path("/usr/share/doc/my-sky").exists(), "no program files are left")
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
