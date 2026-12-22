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


def fly(best, icao, readings, start=1000.0):
    for step, (distance, altitude, speed) in enumerate(readings):
        best.add(icao, "TST1", start + step * 5, distance=distance, altitude=altitude, speed=speed)


def same(found, expected, what):
    print("PASS" if found == expected else f"FAIL (found {found}, expected {expected})", what)
    if found != expected:
        raise SystemExit(1)


best = fresh()
fly(best, "a", [(50, 30000, 400)] * 9)
same("altitude" in best.best, False, "9 positions are not enough")
fly(best, "a", [(50, 30000, 400)], 1045)
same([best.best[k] for k in records.KINDS], [50, 30000, 400], "10 positions are")

fly(best, "b", [(60, 31000, 410)] * 12 + [(390, 59000, 890)] + [(60, 31000, 410)] * 12)
same([best.best[k] for k in records.KINDS], [60, 31000, 410], "one wrong signal is no record")
fly(best, "c", [(60, 90000, 2000)] * 20)
same([best.best[k] for k in records.KINDS], [60, 31000, 410], "impossible values are no record")
fly(best, "d", [(100 - n * 0.5, "ground", None) for n in range(20)])
same(best.best["distance"], 100, "the farthest point may be the first one")
same(best.best["altitude"], 31000, "ground and missing values do no harm")
for moment, distance in [(5000 + n * 5, 90 + n * 0.5) for n in range(12)] + [(5300, 125)]:
    best.add("e", "TST2", moment, distance=distance)
same(best.best["distance"], 125, "a gap at the edge of the range is fine")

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
