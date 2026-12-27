#!/usr/bin/env python3
"""Checks what the page shows of the last days, the heatmap, the range and the film of a day: python3 tests/map_test.py"""

import json
import math
import sqlite3
import sys
import time
import zlib
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import film         # noqa: E402
import heatmap      # noqa: E402
import reach        # noqa: E402

SCHEMA = (Path(__file__).resolve().parent.parent / "schema.sql").read_text(encoding="utf-8")
START = 1_800_000_000


def check(right, what):
    print("PASS" if right else "FAIL", what)
    if not right:
        raise SystemExit(1)


def sky(*flights):
    """A new database with these flights. Each is a list of (seconds, latitude, longitude, altitude)."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    rows = [(START + t, f"{n:06x}", lat, lon, feet) for n, path in enumerate(flights) for t, lat, lon, feet in path]
    conn.executemany("INSERT INTO positions (timestamp, icao, latitude, longitude, altitude_ft) VALUES (?, ?, ?, ?, ?)", sorted(rows, key=lambda row: row[0]))
    conn.executemany("INSERT INTO flight_sessions (icao, first_seen, last_seen, max_distance_nm, first_latitude, first_longitude, last_latitude, last_longitude) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     [(f"{n:06x}", START + path[0][0], START + path[-1][0], 60, *path[0][1:3], *path[-1][1:3]) for n, path in enumerate(flights)])
    return conn


def straight(lat, lon, to_lat, to_lon, feet, seconds=600, every=10):
    """A flight from one place to another."""
    count = seconds // every
    return [(n * every, lat + (to_lat - lat) * n / count, lon + (to_lon - lon) * n / count, feet) for n in range(count + 1)]


class Drawn:
    """The answer of heatmap.make, unpacked the way the page does it."""

    def __init__(self, conn, lat, lon, since=START - 1):
        data = zlib.decompress(heatmap.make(conn, lat, lon, since, 0), 31)
        end = data.index(b"\n")
        self.about, squares = json.loads(data[:end]), data[end + 1:]
        self.width, self.height = self.about["width"], self.about["height"]
        one = self.width * self.height
        check(len(squares) == 4 * one, f"the answer has four times {self.width} x {self.height} squares")
        self.colours = [[2 ** (code / heatmap.STEPS) - 1 for code in squares[n * one:(n + 1) * one]] for n in range(4)]

    def columns(self, colour):
        """How many flights cross each column, from the first to the last one with any."""
        sums = [sum(self.colours[colour][column::self.width]) for column in range(self.width)]
        return [round(v, 1) for v in sums]

    def rows(self, colour):
        return [round(sum(self.colours[colour][row * self.width:(row + 1) * self.width]), 1) for row in range(self.height)]

    def middle(self, colour):
        """The place in the middle of all lines."""
        total = x = y = 0
        for at, value in enumerate(self.colours[colour]):
            total, x, y = total + value, x + value * (at % self.width), y + value * (at // self.width)
        around = self.about["around"]
        lon = (self.about["left"] + x / total) / around * 360 - 180
        lat = math.degrees(math.atan(math.sinh(math.pi - (self.about["top"] + y / total) / around * math.tau)))
        return lat, lon


def crossed_once(sums, times=1):
    """Whether every column was crossed this often. The rounding of the answer may be off by a tenth."""
    return all(abs(value - times) <= .13 * times for value in sums)


# The heatmap
drawn = Drawn(sky(straight(47, 10.6, 47.02, 12.2, 38000)), 47, 11.4)
check(crossed_once(drawn.columns(3)), "one flight to the east crosses every column once")
check(not any(any(drawn.colours[n]) for n in range(3)), "at 38,000 ft it only has the fourth colour")
lat, lon = drawn.middle(3)
check(abs(lat - 47.01) < .006 and abs(lon - 11.4) < .01, "and it is drawn where it flew")
drawn = Drawn(sky(straight(47.6, 11.4, 46.4, 11.3, 20000)), 47, 11.4)
check(crossed_once(drawn.rows(1)), "one flight to the south crosses every row once")
drawn = Drawn(sky(*[straight(46.7, 10.9, 47.3, 11.9, 5000)] * 9), 47, 11.4)
check(crossed_once(drawn.columns(0), 9), "nine flights over the same place count nine times")
few, many = (Drawn(sky(straight(46.9, 10.7, 47.1, 12.1, 30000, every=every)), 47, 11.4) for every in (60, 5))
check(few.about == many.about and all(abs(a - b) < .3 for a, b in zip(few.colours[2], many.colours[2])), "a position a minute gives the same line as one every five seconds")
drawn = Drawn(sky(straight(-17, 179.2, -17.1, 180.8, 38000)), -17, 179.9)
check(crossed_once(drawn.columns(3)), "a flight over the date line")
wrapped = [(t, lat, lon if lon < 180 else lon - 360, feet) for t, lat, lon, feet in straight(-17, 179.2, -17.1, 180.8, 38000)]
check(Drawn(sky(wrapped), -17, 179.9).colours == drawn.colours, "is the same when the longitude starts again at -180")
jump = straight(47, 10.9, 47, 11.2, 38000, 100) + [(110, 47.5, 12.4, 38000)] + [(t + 120, *rest) for t, *rest in straight(47, 11.22, 47, 11.5, 38000, 100)]
drawn = Drawn(sky(jump), 47, 11.4)
check(drawn.height <= 2, "a position that no aircraft can reach makes no line")
gap = straight(47, 10.9, 47, 11.2, 38000, 100) + [(t + 400, *rest) for t, *rest in straight(47, 11.4, 47, 11.7, 38000, 100)]
columns = Drawn(sky(gap), 47, 11.4).columns(3)
check(columns.count(0) > 10, "five minutes without a signal stay empty")
check(heatmap.make(sky(), 47, 11.4, START) is None, "without flights there is nothing to show")
mixed = [(t, lat, lon, "ground" if n % 5 == 0 else feet) for n, (t, lat, lon, feet) in enumerate(straight(47, 11, 47.3, 11.6, 5000))]
check(heatmap.make(sky(mixed), 47, 11.4, START - 1, 0) == heatmap.make(sky(straight(47, 11, 47.3, 11.6, 5000)), 47, 11.4, START - 1, 0), "very old rows with the word ground count as low")
check(heatmap.make(sky([(0, 47, 11, 38000)]), 47, 11.4, START - 1, 0) is None, "nor with a single position")
conn = sky(straight(47, 10.6, 47, 12.2, 38000), [(t + 5000, *rest) for t, *rest in straight(46.8, 10.6, 46.8, 12.2, 38000)])
check(abs(Drawn(conn, 47, 11.4, START + 3000).middle(3)[0] - 46.8) < .01, "older flights are left out")
wide = heatmap.frame(60, 10, 740)
check(wide[2] * wide[3] < 1.02 * heatmap.SQUARES, "the farthest range does not need more memory")
snug = heatmap.frame(60, 10, 740, (59, 8, 61, 12))
check(snug[4] == wide[4] and snug[2] * snug[3] < wide[2] * wide[3] / 20, "and only the part where aircraft were needs any")
check(max(heatmap.CODES) < 256 and list(heatmap.CODES) == sorted(heatmap.CODES), "the steps go up")


# The range
def around(km, directions, first=0):
    """One position in each of these directions."""
    points = []
    for n, direction in enumerate(directions):
        way, far, lat = math.radians(direction * reach.WIDTH), km / reach.EARTH, math.radians(47)
        there = math.asin(math.sin(lat) * math.cos(far) + math.cos(lat) * math.sin(far) * math.cos(way))
        lon = math.radians(11.4) + math.atan2(math.sin(way) * math.sin(far) * math.cos(lat), math.cos(far) - math.sin(lat) * math.sin(there))
        points.append((first + n, math.degrees(there), math.degrees(lon), 0))
    return points


conn = sky(around(103, range(0, 72, 2)))
found = reach.Range(47, 11.4)
found.read(conn, START - 1, 0)
check([round(km) for km in found.farthest()] == [103, 0] * 36, "each direction has its own farthest distance")
outline = found.shape(found.farthest())
check(len(outline) == 72 and all(abs(math.dist((47, 11.4 * math.cos(math.radians(47))), (lat, lon * math.cos(math.radians(47)))) * 111.2 - 105) < 1.5 for lat, lon in outline),
      "the outline closes the gaps between them")
check(found.shape([100.0] * 11 + [0.0] * 61) == [], "eleven directions are no shape yet")
conn.execute("INSERT INTO positions (timestamp, icao, latitude, longitude) VALUES (?, 'new', 48.35, 11.4)", (START + 7300,))
found.read(conn, START - 1, 0)
check(round(found.farthest()[0]) == 150 and found.points == 37, "a new position is added to what is known")
found.read(conn, START + 3700, 0)
check(found.points == 1 and round(max(found.farthest())) == 150, "hours that are over are let go")
found.read(conn, START + 90000, 0)
check(found.points == 0 and max(found.farthest()) == 0 and len(found.farthest()) == 72, "and at the end nothing is left")


# The film of a day
def shown(conn, start, end):
    """The answer of film.make, unpacked the way the page does it: what it is about, and its five columns."""
    data = zlib.decompress(film.make(conn, start, end, 0), 31)
    cut = data.index(b"\n")
    about, rest, columns = json.loads(data[:cut]), data[cut + 1:], []
    for kind in "iiHHB":
        size = about["places"] * array(kind).itemsize
        columns.append(array(kind, rest[:size]))
        rest = rest[size:]
    check(not rest, "the film has nothing but its five columns")
    return about, columns


day = START, START + 86400
conn = sky(straight(47, 11, 47.5, 11, 38000, every=5), straight(46.5, -179.99, 46.5, -179.5, 3000, every=5))
about, (lats, lons, times, whose, heights) = shown(conn, *day)
check((about["positions"], about["aircraft"], about["places"]) == (242, 2, 62), "one place every 20 seconds for each aircraft")
check([times[i] * about["step"] for i in range(len(times)) if whose[i] == 0] == list(range(0, 601, 20)), "at the right times")
check((lats[0], lons[0], heights[0], heights[1]) == (470000, 110000, 190, 15), "at the right places and altitudes")
conn.execute("INSERT INTO positions (timestamp, icao, callsign, latitude, longitude, altitude_ft) VALUES (?, '000000', ' DLH1 ', 47, 11, NULL)", (START + 3600,))
conn.execute("INSERT INTO positions (timestamp, icao, latitude, longitude, altitude_ft) VALUES (?, 'later', 47, 11, 100)", (START + 86400,))
about, columns = shown(conn, *day)
check(about["aircraft"] == 2 and about["flights"][-1] == ["DLH1", 0], "a new flight number is not another aircraft, and the next day stays out")
conn.executemany("INSERT INTO flight_sessions (icao, first_seen, last_seen) VALUES ('x', ?, ?)",
                 [(START + a, START + b) for a, b in ((-900, -1), (-900, 60), (100, 200), (5000, 90000), (86400, 86500))])
check(shown(conn, *day)[0]["begins"] == about["begins"] + [0, 50, 2500], "every flight that was heard that day counts once, also over midnight")
check(columns[4][-1] == film.UNKNOWN, "an unknown altitude is said to be unknown")
check(film.make(conn, START - 86400, START, 0) is None, "a day without flights has no film")

# A very busy day: only some seconds of each round are read. Nobody may be missing for that, and no flight may get shorter.
conn = sky(straight(47, 11, 47.5, 11, 38000, every=5), straight(46.5, 12, 46.5, 12.5, 3000, every=5), [(27, 48, 11, 9000), (31, 48.01, 11, 9000)])
conn.execute("UPDATE flight_sessions SET total_positions = 121")
calm = film.BUSY, film.ENOUGH
all_of_it, _ = shown(conn, *day)
film.BUSY, film.ENOUGH = 100, 25        # rounds of 48 seconds
about, (lats, lons, times, whose, heights) = shown(conn, *day)
film.BUSY, film.ENOUGH = calm
check((about["positions"], about["aircraft"], about["begins"]) == (244, 3, all_of_it["begins"]), "a very busy day has all aircraft and flights, also the briefest")
check(about["places"] < 34 < all_of_it["places"], "but fewer places")
mine = [i for i in range(len(times)) if about["flights"][whose[i]][1] == about["flights"][whose[0]][1]]
check([(times[i] * 2, lats[i]) for i in (mine[0], mine[-1])] == [(0, 470000), (600, 475000)], "each flight begins and ends where it did")
conn = sky(straight(47, 11, 47.5, 11, 38000, every=5), [(t, 46.5, 12 + t / 5000, 9000) for t in range(12, 600, 73)])
conn.execute("UPDATE flight_sessions SET total_positions = CASE icao WHEN '000001' THEN 9 ELSE 121 END")
film.BUSY, film.ENOUGH = 100, 25
weak = shown(conn, *day)[1]
film.BUSY, film.ENOUGH = calm
check([t * 2 for t, lat in zip(weak[2], weak[0]) if lat == 465000 and t * 2 not in (12, 596)] == [t // 2 * 2 for t in range(85, 590, 73)], "a flight that is heard only now and then keeps all its places")
check(list(times) == sorted(times) and heights[0] == 190, "in the right order, and the first place has its altitude")

# The days that are kept ready
made, real = [], film.make
film.make = lambda conn, start, end: made.append((start, end)) or b"x" * 900_000
opened = lambda: sqlite3.connect(":memory:")        # noqa: E731
now, days = int(time.time()), film.Films()
yesterday, today = (now - 100_000, now - 13_600), (now - 13_600, now + 72_800)
for _ in range(3):
    days.get(opened, *yesterday, now - 7 * 86400)
    days.get(opened, *today, now - 7 * 86400)
check(made == [yesterday, today], "a day is made once, and two days are ready at the same time")
days.get(opened, *yesterday, now - 7 * 86400, "the history was deleted")
check(len(made) == 3, "with other history settings it is made again")
check(sum(len(answer) for answer, _ in days.ready.values()) <= film.ROOM, "they never need more memory than allowed")
later, time.time = time.time, lambda: now + film.FRESH + 5
days.get(opened, *today, now - 7 * 86400)
check(made[-1] == today and len(made) == 4, "today is made again after five minutes")
midnight = now - 60, now + film.FRESH - 30         # over for 35 seconds
days.get(opened, *midnight, now - 7 * 86400)
time.time = lambda: now + 2 * film.FRESH + 20
days.get(opened, *midnight, now - 7 * 86400)
check(made[-2:] == [midnight, midnight], "a day that has just ended is made again: its last positions come a little later")
time.time, film.make = later, real
