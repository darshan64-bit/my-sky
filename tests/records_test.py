#!/usr/bin/env python3
"""Checks the rules of records.py with made-up flights: python3 tests/records_test.py"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collector    # noqa: E402
import receiver     # noqa: E402
import records      # noqa: E402
import settings     # noqa: E402

DAY = 86400


def fresh():
    conn = sqlite3.connect(":memory:")
    conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
    return records.Records(conn)


def fly(best, icao, readings, start=1000.0, knots=400):
    """A flight to the east on the equator, with a position every 5 seconds."""
    for step, (distance, altitude, speed) in enumerate(readings):
        moment = start + step * 5
        best.add(icao, "TST1", moment, (0, (moment - 1000) * knots / 3600 / 60), distance=distance, altitude=altitude, speed=speed)


def same(found, expected, what):
    print("PASS" if found == expected else f"FAIL (found {found}, expected {expected})", what)
    if found != expected:
        raise SystemExit(1)


best = fresh()
fly(best, "a", [(50, 30000, 400)] * 9)
same([best.best.get(k) for k in records.KINDS], [50, None, None], "9 positions are only enough for the distance")
fly(best, "a", [(50, 30000, 400)], 1045)
same([best.best.get(k) for k in records.KINDS], [50, 30000, None], "10 positions are, but not yet for the speed")
fly(best, "a", [(50, 30000, 400)] * 3, 1050)
same(best.best["speed"], 400, "after a minute it can be compared with the way flown")

fly(best, "b", [(60, 31000, 410)] * 12 + [(390, 59000, 890)] + [(60, 31000, 410)] * 12)
same([best.best[k] for k in records.KINDS], [60, 31000, 410], "one wrong signal is no record")
fly(best, "c", [(60, 90000, 2000)] * 20)
same([best.best[k] for k in records.KINDS], [60, 31000, 410], "impossible values are no record")
fly(best, "d", [(100 - n * 0.5, "ground", None) for n in range(20)])
same(best.best["distance"], 100, "the farthest point may be the first one")
same(best.best["altitude"], 31000, "ground and missing values do no harm")
for moment, distance in [(5000 + n * 5, 90 + n * 0.5) for n in range(12)] + [(5300, 125)]:
    best.add("e", "TST2", moment, (0, distance / 60), distance=distance)
same(best.best["distance"], 125, "a gap at the edge of the range is fine")


# A speed that the aircraft sends wrong for more than a minute, as seen on a real one: 612 instead of 480 knots
wave = [480] * 20 + [500, 530, 560, 590, 600, 610, 612, 612, 611, 600, 590, 560, 530, 500] + [480] * 20
best = fresh()
fly(best, "f", [(50, 39000, speed) for speed in wave], knots=480)
same(480 <= best.best["speed"] <= 528, True, "a wrong speed does not count, also when it is sent many times")
fly(best, "g", [(50, 39000, 600)] * 20, knots=590)
same(best.best["speed"], 600, "a really fast aircraft does")
best = fresh()
for step in range(12):
    best.add("h", "TST3", 1000 + step * 50, (0, step * 5.5 / 60), distance=50, altitude=39000, speed=400)
same(best.best["speed"], 400, "a position now and then is enough")
best = fresh()
for step in range(12):
    best.add("i", "TST4", 1000 + step * 150, (0, step * 16.5 / 60), distance=50, altitude=39000, speed=400)
same([best.best.get(k) for k in records.KINDS], [50, 39000, None], "with too few positions the speed is left out")
best = fresh()
for step in range(30):          # every tenth position is far away, twice in a row
    away = 3 if step % 10 in (8, 9) else 0
    best.add("j", "TST5", 1000 + step * 5, (away, step * 0.55 / 60), distance=50 + 180 * bool(away), altitude=39000, speed=400)
same(best.best["distance"], 50, "a wrong position is no farthest distance")

# The first start of the records looks at the stored flights by the same rules
conn = best.conn
conn.execute("DELETE FROM records")
conn.execute("INSERT INTO flight_sessions (icao, callsign, first_seen, last_seen, max_speed_kt, max_distance_nm, max_altitude_ft, total_positions) VALUES ('f', 'TST1', 1000, 2000, 612, 50, 39000, 54)")
conn.executemany("INSERT INTO positions (timestamp, icao, latitude, longitude, altitude_ft, speed_kt, distance_nm) VALUES (?, 'f', 0, ?, 39000, ?, 50)",
                 [(1000 + n * 5, n * 5 * 480 / 3600 / 60, speed) for n, speed in enumerate(wave)])
best = records.Records(conn)
same((480 <= best.best["speed"] <= 528, best.best["distance"], best.best["altitude"]), (True, 50, 39000), "also for flights that are already stored")

for heard, expected in ((2, 50), (3, 145)):
    fly(best, f"k{heard}", [(145, 39000, 480)] * heard)
    same(best.best["distance"], expected, f"far away and heard {heard} times")

settings.RECORDS_RESET = 10 ** 10
best.reset_if_asked()
same({k: v for k, v in best.best.items() if k in records.KINDS}, {}, "a reset clears them")
settings.RECORDS_RESET = 0

best = fresh()
start = records.midnight(1_800_000_000)
best.put("since", start + 3600, 0)
best.put("counted", start + 3600, 0)
for day, flights in enumerate((9, 3, 5, 2)):
    for n in range(flights):
        best.conn.execute("INSERT INTO flight_sessions (icao, first_seen, last_seen) VALUES (?, ?, ?)",
                          (f"{day}{n}", start + day * DAY + 7200, start + day * DAY + 7300))
best.count_days(start + 3 * DAY + 60)
same(best.best["day"], 5, "only full days can be the busiest")
best.count_days(start + 3 * DAY + 120)
best.count_days(start + 4 * DAY + 60)
same(best.best["day"], 5, "a quieter day changes nothing")
settings.HAS_LOCATION, settings.LATITUDE, settings.LONGITUDE = True, 51.5, -0.1
same([receiver.possible(*place) for place in ((51.9, 0.4), (0.0, 0.0), (13.0, 77.0), (None, 1), (95, 0))],
     [True, False, False, False, False], "impossible positions are not used")
same(receiver.without_wrong_position({"hex": "a", "lat": 0, "lon": 0, "alt_baro": 38000}),
     {"hex": "a", "alt_baro": 38000}, "the rest of the aircraft stays")


def stored(path):
    """Which of the (time, lat, lon) positions the collector would keep."""
    last, doubtful, kept = None, {}, []
    for position in path:
        if collector.is_repeat(position, last) or collector.is_doubtful("a", position, last, doubtful):
            continue
        last = position
        kept.append(position)
    return kept


path = [(n * 5.0, 51.5 + n * 0.011, 0.0) for n in range(20)]        # about 480 knots
same(stored(path), path, "a normal flight is kept whole")
wrong = path[:8] + [(37.0, 48.0, 5.0)] + path[8:]
same(stored(wrong), path, "one wrong position in between is left out")
same(stored(wrong[:9] + [(38.0, 48.0, 5.0)] + wrong[9:])[-1], path[-1], "after two wrong ones the flight goes on")
same(stored([(0.0, 48.0, 5.0)] + path[1:])[1:], path[2:], "a wrong start costs one position")
same(stored(path[:5] + [(900.0, 53.4, 0.0)])[-1][0], 900.0, "a real gap is no jump")
print("All checks passed.")
