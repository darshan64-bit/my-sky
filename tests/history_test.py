#!/usr/bin/env python3
"""Checks what stays when the history is switched off and on: python3 tests/history_test.py"""

import atexit
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collector    # noqa: E402
import records      # noqa: E402
import settings     # noqa: E402
import trends       # noqa: E402

DAY = 86400


def same(found, expected, what):
    print("PASS" if found == expected else f"FAIL (found {found}, expected {expected})", what)
    if found != expected:
        raise SystemExit(1)


def fly(conn, icao, first, last):
    """One flight with a position every minute."""
    conn.execute("INSERT INTO flight_sessions (icao, callsign, first_seen, last_seen) VALUES (?, ?, ?, ?)",
                 (icao, "TST" + icao, first, last))
    conn.execute("INSERT OR REPLACE INTO aircraft (icao, first_seen, last_seen) VALUES (?, ?, ?)", (icao, first, last))
    conn.executemany("INSERT INTO positions (timestamp, icao, latitude, longitude) VALUES (?, ?, 0, 0)",
                     [(first + n * 60, icao) for n in range(int((last - first) // 60) + 1)])


def clean(conn, now):
    """What the collector does in its rounds, until nothing is left to delete."""
    cutoff = settings.oldest_flight(now)
    old = collector.OldPositions(conn)
    while not old.delete(collector.oldest_position(conn, cutoff, now)):
        old.rest_until = 0
    while not collector.delete_flights(conn, cutoff, now):
        pass
    collector.delete_details(conn, cutoff)


def left(conn, table):
    return sorted({row[0] for row in conn.execute(f"SELECT icao FROM {table}")})


def flights_on(conn, day):
    return sum(records.deleted_flights(conn, day)) + conn.execute(
        "SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ? AND first_seen < ?", (day, day + DAY)).fetchone()[0]


folder = Path(tempfile.mkdtemp())
atexit.register(shutil.rmtree, folder, True)        # leave nothing behind
settings.SETTINGS_FILE = folder / "settings.json"
settings.SETTINGS_FILE.write_text(json.dumps({"history": True, "days": 7, "time_zone": "UTC"}))
settings.load()
conn = sqlite3.connect(":memory:")
conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
best = records.Records(conn)

today = records.midnight(1_800_000_000)
now = today + 12 * 3600
for n in range(450):                                             # six days, more than one step
    fly(conn, f"old{n}", today - 6 * DAY + n * 900, today - 6 * DAY + n * 900 + 600)
fly(conn, "late", today - 600, today + 600)                      # over midnight
fly(conn, "gone", now - 3 * 3600, now - 2 * 3600)
fly(conn, "just", now - 3600, now - 300)                         # signal lost 5 minutes ago
fly(conn, "here", now - 4 * 3600, now)                           # in range for 4 hours
clean(conn, now)
same(len(left(conn, "flight_sessions")), 454, "with 7 days nothing is deleted")
before = [flights_on(conn, day) for day in (today - DAY, today)]
hours = trends.day_flights(conn, today, now + 1)

settings.change(history=False)
settings.load()
clean(conn, now)
for table in ("flight_sessions", "positions", "aircraft"):
    same(left(conn, table), ["here", "just"], f"history off: only aircraft in range stay in {table}")
same(conn.execute("SELECT COUNT(*) FROM positions WHERE icao = 'here'").fetchone()[0], 241, "their whole path stays")
same([flights_on(conn, day) for day in (today - DAY, today)], before, "the number of flights stays")
same(trends.day_flights(conn, today, now + 1), hours, "and the flights of each hour")

clean(conn, now + 3600)
same(left(conn, "positions"), [], "an hour later no position is left")
same(flights_on(conn, today), before[1], "each flight is counted once")
clean(conn, now + 3600)
same(flights_on(conn, today), before[1], "also after another round")
best.put("counted", today - DAY, 0)
best.count_days(today + DAY + 60)
same(best.best["day"], max(before), "the busiest day counts deleted flights")

switched = time.time()
fly(conn, "secret", switched - 600, switched - 300)
settings.change(history=True, days=1)
settings.load()
same(settings.oldest_flight(switched) >= switched - 61, True, "history on again: earlier flights are not shown")
clean(conn, switched)
same("secret" in left(conn, "flight_sessions"), False, "and deleted")
settings.change(name="Other")
settings.load()
same(settings.oldest_flight(switched + 3 * DAY), switched + 2 * DAY, "later the chosen days count")
for days, kept in ((30, 30), (31, 7), (0, 7), ("9", 7)):
    settings.change(days=days)
    settings.load()
    same(settings.HISTORY_DAYS, kept, f"{days!r} days")
settings.change(days=1)
settings.load()
for text, right in (("4827-1936", True), ("Kite 2026-sky", True), ("12345", False), ("123456", False), ("77777777", False), ("höher als alle", False)):
    try:
        same(settings.tidy_code(text) == text, right, f"the code {text}")
    except ValueError:
        same(False, right, f"the code {text}")

bare = sqlite3.connect(":memory:")
same((records.farthest_distances(bare), sum(records.deleted_flights(bare, today))), ([], 0), "a new database without these tables is no error")
reach = records.Reach(conn)
for degrees, km in ((0, 100), (359, 120), (3, 50), (90, 80.4), (90, 80.2)):
    reach.add(now, degrees, km)
same(conn.execute("SELECT direction, km FROM reach ORDER BY direction").fetchall(), [(0, 120), (1, 50), (18, 80)],
     "the range is one distance for each direction")
same([round(collector.bearing(50, 0, *place)) for place in ((51, 0), (50, 1), (49, 0), (50, -1))], [0, 90, 180, 270], "directions")

# Older versions made five tables that they never used: they go, and the flights stay.
flown = left(conn, "flight_sessions"), left(conn, "positions")
conn.executescript("CREATE TABLE flight_metadata (callsign TEXT); CREATE INDEX idx_flight_metadata_callsign ON flight_metadata(callsign);"
                   "CREATE TABLE airline_metadata (icao TEXT)")
conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
same([row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE '%_metadata%'")], [], "old tables are removed")
same((left(conn, "flight_sessions"), left(conn, "positions")), flown, "and the flights stay")

# Trends: nothing is measured or saved while they are off
trends.DATA_FILE = settings.SETTINGS_FILE.parent / "readings.json"
trends.take_reading = lambda now: (round(now), -30, 100, 45, 0)
threading.Thread(target=trends.collect, daemon=True).start()


def switch_trends(on):
    settings.change(trends=on)
    settings.load()
    trends.follow_settings()
    time.sleep(.5)
    trends.save_readings()
    return len(trends.readings), trends.DATA_FILE.exists()


time.sleep(.5)
same(len(trends.readings), 1, "Trends on: the first reading comes at once")
same(switch_trends(True), (1, True), "and the readings are saved")
same(switch_trends(False), (0, False), "Trends off: the readings and their file are deleted")
same(switch_trends(True), (1, True), "on again: it begins at once")
print("All checks passed.")
