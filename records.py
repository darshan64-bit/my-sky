"""The station's records: farthest, highest, fastest and the busiest day.

They stay when old flights are deleted, in one small table that never grows. Two more
small tables hold what the page needs of today and yesterday when flights are deleted
early: how many there were in each hour, and how far away any aircraft was heard in each
direction. Neither says which aircraft it was. A
single wrong signal must not become a record forever, so a value counts only
when it is possible, the flight has enough positions, and three readings in a
row agree. For height and speed the smallest of the three is taken: the aircraft
reached at least that. At the edge of the range an aircraft is heard only now and
then, so distances agree when an aircraft can fly from one to the next in the time.

Some aircraft send a wrong speed for a minute or longer. So a speed also has to fit how
far the aircraft really flew in the last minute. Without enough positions to check it, it
is no record. The history keeps every speed as it was sent.

Only collector.py writes here. The website reads.
"""

import math
import sqlite3
import time
from collections import deque
from datetime import datetime, timedelta

import settings

READINGS = 3
# So many positions a flight needs. The farthest aircraft are often heard only for a moment.
ENOUGH_POSITIONS = {"distance": READINGS, "altitude": 10, "speed": 10}
# name -> (largest value that is possible, how far three readings may differ)
KINDS = {
    "distance": (400, 2),           # nautical miles
    "altitude": (60000, 3000),      # feet
    "speed": (900, 40),             # knots
}
FASTEST = 700 / 3600                # nautical miles a second, with a strong tailwind
CHECK_SECONDS = 60                  # a speed is compared with the way flown in this time
SLACK = 1.1                         # positions can be some seconds old: 99 of 100 right speeds are within 8 %

TABLE = """
CREATE TABLE IF NOT EXISTS records (
    name TEXT PRIMARY KEY,
    value REAL,
    happened REAL,
    icao TEXT,
    callsign TEXT
);
-- Flights that are already deleted, by the hour in which they began.
CREATE TABLE IF NOT EXISTS flight_counts (
    day REAL,
    hour INTEGER,
    flights INTEGER,
    PRIMARY KEY (day, hour)
);
CREATE TABLE IF NOT EXISTS reach (
    day REAL,
    direction INTEGER,
    km REAL,
    PRIMARY KEY (day, direction)
);
"""
DIRECTIONS = 72                     # of 5 degrees each


def confirmed(kind, readings):
    """The value that three (time, value) readings in a row support, or None."""
    largest, spread = KINDS[kind]
    values = [value for _, value in readings]
    if len(values) < READINGS or any(
            not isinstance(v, (int, float)) or not 0 < v <= largest for v in values):
        return None
    if kind != "distance":
        return min(values) if max(values) - min(values) <= spread else None
    steps = zip(readings, list(readings)[1:])
    if all(abs(v2 - v1) <= spread + FASTEST * abs(t2 - t1) for (t1, v1), (t2, v2) in steps):
        return max(values)
    return None


class Track:
    """The way an aircraft flew in the last minute."""

    def __init__(self):
        self.places = deque()           # (time, latitude, longitude, nautical miles since the first)
        self.row = 0                    # positions in a row that an aircraft can really fly

    def add(self, moment, lat, lon):
        flown = 0
        if self.places:
            before, lat1, lon1, flown = self.places[-1]
            east = math.radians((lon - lon1 + 180) % 360 - 180) * math.cos(math.radians((lat + lat1) / 2))
            step = math.hypot(math.radians(lat - lat1), east) * 3440.065
            if step > KINDS["distance"][1] + FASTEST * abs(moment - before):
                self.places.clear()     # a jump: one of the two is wrong, so it begins again
                self.row = flown = 0
            else:
                flown += step
        self.places.append((moment, lat, lon, flown))
        self.row += 1
        while len(self.places) > 2 and moment - self.places[1][0] >= CHECK_SECONDS:
            self.places.popleft()

    def speed(self):
        """Knots over the last minute, or None without enough positions."""
        first, last = self.places[0], self.places[-1]
        seconds = last[0] - first[0]
        return (last[3] - first[3]) / seconds * 3600 if CHECK_SECONDS <= seconds <= 2 * CHECK_SECONDS else None

    def supports(self, kind, value):
        if kind == "altitude":
            return True                 # three readings in a row are enough for the height
        if not self.places or self.row < READINGS:
            return False
        flown = self.speed() if kind == "speed" else None
        return kind == "distance" or flown is not None and value <= flown * SLACK


class Flight:
    """The newest readings of one aircraft in range, and its best so far."""

    def __init__(self):
        self.positions = 0
        self.track = Track()
        self.last = {kind: deque(maxlen=READINGS) for kind in KINDS}
        self.best = {}                  # kind -> (value, time)

    def add(self, moment, values, place):
        """Take one position. Returns the best values that have enough positions."""
        self.positions += 1
        self.track.add(moment, *place)
        for kind in KINDS:
            self.last[kind].append((moment, values.get(kind)))
            value = confirmed(kind, self.last[kind])
            if value is not None and value > self.best.get(kind, (0, 0))[0] and self.track.supports(kind, value):
                self.best[kind] = (value, moment)
        return {kind: best for kind, best in self.best.items() if self.positions >= ENOUGH_POSITIONS[kind]}


def midnight(moment, days=0):
    """Start of the day at the station, some days later or earlier."""
    day = datetime.fromtimestamp(moment, settings.TIME_ZONE).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, tzinfo=settings.TIME_ZONE).timestamp()


def hours_of(first_seen, last_seen, days):
    """The (day, hour) in which a flight counts: once on each day that it was heard."""
    for start in days:
        if last_seen >= start and first_seen < midnight(start + 3600, 1):
            yield start, min(int((max(first_seen, start) - start) // 3600), 23)


def keep_counts(conn, flights, now):
    """Remember how many flights there were, before these (first, last signal) are deleted."""
    days = [midnight(now, -1), midnight(now)]
    conn.executemany(
        """
        INSERT INTO flight_counts VALUES (?, ?, 1)
        ON CONFLICT (day, hour) DO UPDATE SET flights = flights + 1
        """, [place for first, last in flights for place in hours_of(first, last, days)])
    conn.execute("DELETE FROM flight_counts WHERE day < ?", (days[0],))


def deleted_flights(conn, day):
    """Flights of that day that are already deleted, for each hour."""
    hours = [0] * 24
    try:
        for hour, flights in conn.execute("SELECT hour, flights FROM flight_counts WHERE day = ?", (day,)):
            hours[hour] = flights
    except sqlite3.OperationalError:
        pass                         # the collector has not made the table yet
    return hours


def farthest_distances(conn):
    """The farthest distance in each direction, today and yesterday."""
    try:
        return conn.execute("SELECT direction, MAX(km) FROM reach GROUP BY direction").fetchall()
    except sqlite3.OperationalError:
        return []                    # the collector has not made the table yet


class Reach:
    """Keeps the farthest distance in each direction, for today and yesterday."""

    def __init__(self, conn):
        self.conn = conn
        self.start(time.time())

    def start(self, now):
        self.day, self.ends = midnight(now), midnight(now, 1)
        self.conn.execute("DELETE FROM reach WHERE day < ?", (midnight(now, -1),))
        self.farthest = dict(self.conn.execute("SELECT direction, km FROM reach WHERE day = ?", (self.day,)))

    def add(self, moment, degrees, km):
        if not self.day <= moment < self.ends:
            self.start(moment)
        direction, km = int(degrees / 360 * DIRECTIONS + .5) % DIRECTIONS, round(km)
        if km > self.farthest.get(direction, 0):
            self.farthest[direction] = km
            self.conn.execute("INSERT OR REPLACE INTO reach VALUES (?, ?, ?)", (self.day, direction, km))


class Records:
    """The table, with a copy in memory so that it is written only for a new record."""

    def __init__(self, conn):
        self.conn = conn
        self.flights = {}
        conn.executescript(TABLE)
        conn.execute("UPDATE records SET icao = NULL WHERE icao IS NOT NULL")     # no longer kept
        conn.commit()
        self.load()
        if "since" not in self.best:
            self.first_time()

    def load(self):
        self.best = {name: value for name, value in self.conn.execute("SELECT name, value FROM records")}

    def put(self, name, value, happened, callsign=None):
        self.best[name] = value
        self.conn.execute("INSERT OR REPLACE INTO records (name, value, happened, callsign) VALUES (?, ?, ?, ?)",
                          (name, value, happened, callsign))

    def first_time(self):
        """Start with the best of the flights that are still stored."""
        oldest = self.conn.execute("SELECT MIN(first_seen) FROM flight_sessions").fetchone()[0]
        since = oldest or time.time()
        for kind, column in (("distance", "distance_nm"), ("altitude", "altitude_ft"), ("speed", "speed_kt")):
            self.search(kind, column)
        self.put("since", since, since)
        self.put("counted", since, since)       # days up to here are counted
        self.conn.commit()

    def search(self, kind, column):
        flights = self.conn.execute(
            f"""
            SELECT icao, callsign, first_seen, last_seen, max_{column}
            FROM flight_sessions
            WHERE total_positions >= ? AND typeof(max_{column}) != 'text'
            ORDER BY max_{column} DESC
            LIMIT 50
            """, (ENOUGH_POSITIONS[kind],)).fetchall()
        for icao, callsign, start, end, highest in flights:
            if (highest or 0) <= self.best.get(kind, 0):
                break
            flight = Flight()
            for moment, lat, lon, *values in self.conn.execute(
                    "SELECT timestamp, latitude, longitude, distance_nm, altitude_ft, speed_kt FROM positions "
                    "WHERE icao = ? AND timestamp BETWEEN ? AND ? ORDER BY timestamp", (icao, start, end)):
                flight.add(moment, dict(zip(KINDS, values)), (lat, lon))
            value, moment = flight.best.get(kind, (0, 0))
            if value > self.best.get(kind, 0):
                self.put(kind, value, moment, callsign)

    def reset_if_asked(self):
        """Start again when the owner pressed Reset after these records began."""
        if settings.RECORDS_RESET <= self.best.get("since", 0):
            return
        self.conn.execute("DELETE FROM records")
        self.best, self.flights = {}, {}
        now = settings.RECORDS_RESET
        self.put("since", now, now)
        self.put("counted", now, now)
        self.conn.commit()
        print("The records start again.", flush=True)

    def forget_except(self, in_range):
        self.flights = {icao: flight for icao, flight in self.flights.items() if icao in in_range}

    def add(self, icao, callsign, moment, place, **values):
        """One new position of an aircraft."""
        flight = self.flights.setdefault(icao, Flight())
        for kind, (value, when) in flight.add(moment, values, place).items():
            if value > self.best.get(kind, 0):
                self.put(kind, value, when, callsign)

    def count_days(self, now):
        """Count the flights of each day that has ended. Only full days can be the busiest."""
        today = midnight(now)
        if self.best["counted"] >= today:
            return
        start = midnight(self.best["counted"])
        if start < self.best["counted"]:
            start = midnight(self.best["counted"], 1)      # that day was not complete
        while start < today:
            end = midnight(start + 3600, 1)
            flights = self.conn.execute(
                "SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ? AND first_seen < ?",
                (start, end)).fetchone()[0] + sum(deleted_flights(self.conn, start))
            if flights > self.best.get("day", 0):
                self.put("day", flights, start)
            start = end
        self.put("counted", today, today)
