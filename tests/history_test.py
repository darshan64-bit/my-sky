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

import app          # noqa: E402
import collector    # noqa: E402
import receiver     # noqa: E402
import records      # noqa: E402
import settings     # noqa: E402
import trends       # noqa: E402

DAY = 86400
SCHEMA = (settings.FOLDER / "schema.sql").read_text(encoding="utf-8")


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


# The lowest altitude of a flight, also in a database from before it was kept
conn = sqlite3.connect(":memory:")
conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
conn.execute("ALTER TABLE flight_sessions DROP COLUMN min_altitude_ft")
for icao, first, heights in (("old", 1000, (9000, 300, 5000)), ("none", 5000, (None, None)), ("now", 90000, (2000, 1500))):
    fly(conn, icao, first, first + 60 * (len(heights) - 1))
    conn.executemany("UPDATE positions SET altitude_ft = ? WHERE icao = ? AND timestamp = ?", [(feet, icao, first + 60 * n) for n, feet in enumerate(heights)])


def lowest_of(icao):
    return conn.execute("SELECT min_altitude_ft FROM flight_sessions WHERE icao = ? ORDER BY id DESC", (icao,)).fetchone()[0]


collector.add_lowest(conn, 90100)
same((lowest_of("now"), lowest_of("old")), (1500, None), "the flights in the air come first")
older = collector.Lowest(conn)
older.step()
same((lowest_of("old"), lowest_of("none"), older.below), (300, None, 0), "then the older ones, and it ends")
collector.add_lowest(conn, 90100)
for seconds, feet in ((120, None), (125, 1800), (130, 900), (135, 0)):
    collector.record_flight_session(conn, "now", None, 90000 + seconds, 0, 0, feet, None, None)
    if seconds == 130:
        same(lowest_of("now"), 900, "a flight in the air gets lower, and an unknown altitude changes nothing")
same(lowest_of("now"), 0, "on the ground it is 0")
collector.record_flight_session(conn, "new", None, 95000, 0, 0, None, None, None)
collector.record_flight_session(conn, "new", None, 95005, 0, 0, 700, None, None)
same(lowest_of("new"), 700, "a new flight has it from its first altitude")
conn.close()


# The search for a flight number or an ICAO code, and the lowest flights first
with tempfile.TemporaryDirectory() as folder:
    app.DB_FILE = Path(folder) / "flights.db"
    settings.HISTORY, settings.HISTORY_SINCE, settings.HISTORY_DAYS = True, 0, 7
    settings.HAS_LOCATION, settings.LATITUDE, settings.LONGITUDE = True, 51.47, -0.45
    conn = sqlite3.connect(app.DB_FILE)
    conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
    for icao, callsign, ago, low in (("440001", "TST12", 90000, 900), ("440001", "TST12", 3600, None), ("440002", "TST123", 3000, 0),
                                     ("4400ab", "XYZ9", 2000, 300), ("440003", None, 1000, 5000)):
        conn.execute("INSERT INTO flight_sessions (icao, callsign, first_seen, last_seen, min_altitude_ft) VALUES (?, ?, ?, ?, ?)",
                     (icao, callsign, time.time() - ago - 60, time.time() - ago, low))
    conn.commit()
    browser = app.app.test_client()

    def ask(question):
        return browser.get("/api/aircraft?" + question).get_json()["items"]

    def found(question):
        return [(flight["icao"], flight["callsign"]) for flight in ask(question)]

    one, two, three = ("440001", "TST12"), ("440002", "TST123"), ("4400ab", "XYZ9")
    same(found("find=tst12"), [two, one, one], "a flight number, on all days")
    same(found("find=TST123"), [two], "one flight")
    same(found("find=4400AB"), [three], "an ICAO code")
    same(found("find=9X12,TST12"), [two, one, one], "two ways to write it")
    same([len(found("find=" + text)) for text in ("QQ77", "%25%25", "a'b", "")], [0, 5, 5, 5], "nothing found, and strange signs are left out")
    same([flight["min_altitude_ft"] for flight in ask("sort=lowest")], [0, 300, 900, 5000, None], "the lowest first, unknown last")
    same([browser.get("/api/aircraft?limit=2" + more).get_json()["total"] for more in ("&total=99", "&offset=2", "&offset=2&total=99", "&offset=2&total=x", "&offset=2&total=-1")],
         [5, 5, 99, 5, 5], "the next pages take over how many flights there are")
    def way(lowest, *feet):
        moment = time.time() - 600
        conn.execute("DELETE FROM flight_sessions WHERE icao = 'way'")
        conn.execute("DELETE FROM positions WHERE icao = 'way'")
        conn.execute("INSERT INTO flight_sessions (icao, callsign, first_seen, last_seen, min_altitude_ft) VALUES ('way', 'WAY1', ?, ?, ?)", (moment, moment + 60, lowest))
        conn.executemany("INSERT INTO positions (timestamp, icao, latitude, longitude, altitude_ft) VALUES (?, 'way', 1, 1, ?)", [(moment + n, height) for n, height in enumerate(feet)])
        conn.commit()
        return ask("find=WAY1")[0]["came_down"]

    same([way(300, 12000, 5000, 300), way(300, 300, 12000), way(300, None, 12000, 300, None), way(0, 0, 9000), way(0, 5000, 300), way(0, 300), way(0, 0), way(None)],
         [True, False, True, False, True, True, False, False], "whether a flight came down or went up")
    conn.execute("DELETE FROM flight_sessions WHERE icao = 'way'")
    conn.commit()
    conn.execute("ALTER TABLE flight_sessions DROP COLUMN min_altitude_ft")
    conn.commit()
    same(len(found("sort=lowest")), 5, "it also works before the recorder has added the column")
    conn.close()

# The Station page does not wait for the load of the processor when a page was open before
app.processor_before = None
app.note_processor()
first = app.processor_before
app.note_processor()
same(app.processor_before is first, True, "the processor is not looked at more often than needed")
app.processor_before = (first[0] - 30, 0, 0)
began, status = time.monotonic(), app.app.test_client().get("/api/station-status").get_json()
same((0 <= status["cpu"] <= 100, time.monotonic() - began < .5), (True, True), "the load of the processor is known at once")
app.processor_before = (first[0] - 3000, 0, 0)
began, status = time.monotonic(), app.app.test_client().get("/api/station-status").get_json()
same((0 <= status["cpu"] <= 100, time.monotonic() - began >= .6), (True, True), "an old measurement is not used")

# A position is saved with the time at which the aircraft was there, also for its flight, and never with nonsense
same([collector.time_to_save(moment, 1000) for moment in (997.5, 1000, None, 1001, 800)], [997.5, 1000, 1000, 1000, 1000], "the time of a position")

# After a power cut the clock of a Pi is wrong for a moment: nothing is saved until it is set, or for three minutes at most.
with tempfile.TemporaryDirectory() as folder:
    usual = collector.CLOCK_SET, collector.time.sleep, collector.time.monotonic
    clock, looks = Path(folder) / "timesync" / "synchronized", [0]

    def tick(_seconds):
        looks[0] += 1
        if looks[0] == 4:
            clock.touch()

    try:
        collector.CLOCK_SET, collector.time.sleep, collector.time.monotonic = clock, tick, lambda: 20 + looks[0]
        collector.wait_for_clock()
        same(looks[0], 0, "a computer that sets its clock in another way")
        clock.parent.mkdir()
        collector.wait_for_clock()
        same(looks[0], 4, "waits until the clock is set")
        clock.unlink()
        looks[0] = 10
        collector.wait_for_clock()
        same(looks[0], 160, "without internet it goes on after three minutes")
    finally:
        collector.CLOCK_SET, collector.time.sleep, collector.time.monotonic = usual


class Enough(Exception):
    """Ends the recorder, which would go on for ever."""


def record(conn, looks):
    """Let the recorder see these lists of aircraft, one after the other. Each is (aircraft, how old the list is)."""
    looks, usual = iter(looks), (receiver.aircraft, time.sleep)

    def look():
        heard = next(looks, None)
        if heard is None:
            raise Enough
        return heard[0], time.time() - heard[1]
    receiver.aircraft, collector.time.sleep = look, lambda seconds: None
    try:
        collector.collect(conn, records.Records(conn))
    except Enough:
        conn.commit()
    finally:
        receiver.aircraft, collector.time.sleep = usual


def heard(seen, lat=None, **more):
    return {"hex": "abc123", "flight": "TST1", "lat": settings.LATITUDE + (lat or 0), "lon": settings.LONGITUDE, "alt_baro": 9000, "gs": 300, "seen_pos": seen, **more}


settings.HISTORY, settings.refresh = True, lambda: False
conn = sqlite3.connect(":memory:")
conn.executescript(SCHEMA)
collector.create_session_table(conn)
collector.add_lowest(conn, time.time())
began = time.time()
record(conn, [([heard(4)], 1), ([heard(1, .001, alt_baro="ground")], 1), ([heard(1, .001, alt_baro="ground")], 1)])
saved = conn.execute("SELECT timestamp, altitude_ft FROM positions ORDER BY id").fetchall()
flight = conn.execute("SELECT first_seen, last_seen, total_positions FROM flight_sessions").fetchall()
same(([round(began - moment) for moment, _ in saved], [feet for _, feet in saved]), ([5, 2], [9000, 0]), "each position with its own time, and once")
same(flight, [(saved[0][0], saved[1][0], 2)], "the flight begins and ends with its positions")
same(conn.execute("SELECT COUNT(*) FROM aircraft").fetchone(), (0,), "nothing goes into the table that nobody reads")

# On the ground: the message that says so often brings no new position
def flights_after(*looks):
    """Lowest altitude and positions of the flight after these looks."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    collector.create_session_table(conn)
    collector.add_lowest(conn, time.time())
    record(conn, [([look], 1) for look in looks])
    return conn.execute("SELECT min_altitude_ft, total_positions FROM flight_sessions").fetchone()


ground, gone = {"alt_baro": "ground", "gs": 12}, {"hex": "abc123", "alt_baro": "ground"}
same(flights_after(heard(2, alt_baro=300), heard(7, **ground), heard(12, **ground)), (0, 1), "landed: the flight is kept with the ground, also without a new position")
same(flights_after(heard(2, alt_baro=300), gone, gone), (0, 1), "also when the decoder has dropped the old position")
same(flights_after(heard(2, alt_baro=300), heard(7, **ground), heard(12, alt_baro=300)), (300, 1), "one look alone is not believed")
same(flights_after(heard(2, alt_baro=36000), *[heard(7, alt_baro="ground", gs=450)] * 4), (36000, 1), "nor a transponder that says so at 450 knots")
same(flights_after(heard(4, **ground), heard(1, .001, alt_baro=-75, gs=150)), (0, 2), "the ground stays the lowest, also where aircraft fly below 0 ft")
same(flights_after(heard(4, alt_baro=0), heard(1, .001, alt_baro=50)), (1, 2), "0 ft in the air is not the ground")
same(flights_after(heard(1, alt_baro=5400), heard(6, **ground), heard(11, **ground)), (0, 1), "the same at an airport 5,400 ft up")
conn = sqlite3.connect(":memory:")
conn.executescript(SCHEMA)
collector.create_session_table(conn)
collector.add_lowest(conn, time.time())
conn.executemany("INSERT INTO positions (timestamp, icao, latitude, longitude, altitude_ft) VALUES (?, 'x', 1, 1, ?)", [(100, 500), (105, 0), (110, -50)])
conn.execute("INSERT INTO flight_sessions (icao, first_seen, last_seen) VALUES ('x', 100, 110)")
collector.fill_lowest(conn, [(1,)])
same(conn.execute("SELECT min_altitude_ft FROM flight_sessions").fetchone(), (0,), "older flights are filled in the same way")

# A full card: what is too old makes room, and the recorder goes on
conn = sqlite3.connect(":memory:")
conn.executescript(SCHEMA)
collector.create_session_table(conn)
collector.add_lowest(conn, time.time())
long_ago = time.time() - 90 * 86400
conn.executemany("INSERT INTO positions (timestamp, icao, latitude, longitude) VALUES (?, 'old', 1, 1)", [(long_ago + n,) for n in range(3000)])
conn.commit()
conn.execute(f"PRAGMA max_page_count = {conn.execute('PRAGMA page_count').fetchone()[0]}")
many = [([dict(heard(1), hex=f"{n:06x}") for n in range(400)], 0)]
try:
    record(conn, many)
    full = None
except sqlite3.OperationalError as error:
    full = error
same((full is not None, collector.card_is_full(full), collector.card_is_full(sqlite3.OperationalError("no such table"))), (True, True, False), "a full card is noticed, and nothing else is taken for one")
collector.make_room(conn)
record(conn, many)
same([conn.execute(f"SELECT COUNT(*) FROM positions WHERE icao {how} 'old'").fetchone()[0] for how in ("=", "<>")], [0, 400], "the oldest go, and the new ones are saved")
usual, settings.free_space = settings.free_space, lambda: 5_000_000
same(settings.CARD_FULL in app.problems(), True, "the page says that the card is full")
settings.free_space = lambda: 50_000_000
same(settings.CARD_FULL in app.problems(), False, "and it does not say so before")
settings.free_space = usual

# Too many wrong codes lock out only the one who tried them
settings.CODE = "right123"


def ask(code, address):
    with app.app.test_request_context(headers={"X-Settings-Code": code}, environ_base={"REMOTE_ADDR": address}):
        problem = app.code_problem()
        return problem[1] if problem else 200


same([ask("wrong", "192.0.2.7") for _ in range(11)], [403] * 10 + [429], "ten wrong codes are enough")
same((ask("right123", "192.0.2.7"), ask("right123", "::ffff:192.0.2.7"), ask("right123", "192.0.2.8")), (429, 429, 200), "others still get in")
same([ask("wrong", f"2001:db8::{n}") for n in range(11)][-1], 429, "a computer with many addresses counts once")
same(ask("right123", "2001:db8:0:1::1"), 200, "the next network does not")
app.wrong_codes.clear()
print("All checks passed.")
