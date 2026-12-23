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

Only collector.py writes here. The website reads.
"""

import sqlite3
import time
from collections import deque
from datetime import datetime, timedelta

import settings

ENOUGH_POSITIONS = 10
READINGS = 3
# name -> (largest value that is possible, how far three readings may differ)
KINDS = {
    "distance": (400, 2),           # nautical miles
    "altitude": (60000, 3000),      # feet
    "speed": (900, 40),             # knots
}
FASTEST = 700 / 3600                # nautical miles a second, with a strong tailwind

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


class Flight:
    """The newest readings of one aircraft in range, and its best so far."""

    def __init__(self):
        self.positions = 0
        self.last = {kind: deque(maxlen=READINGS) for kind in KINDS}
        self.best = {}                  # kind -> (value, time)

    def add(self, moment, values):
        """Take one position. Returns the best values once there are enough positions."""
        self.positions += 1
        for kind in KINDS:
            self.last[kind].append((moment, values.get(kind)))
            value = confirmed(kind, self.last[kind])
            if value is not None and value > self.best.get(kind, (0, 0))[0]:
                self.best[kind] = (value, moment)
        return self.best if self.positions >= ENOUGH_POSITIONS else {}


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
            """, (ENOUGH_POSITIONS,)).fetchall()
        for icao, callsign, start, end, highest in flights:
            if (highest or 0) <= self.best.get(kind, 0):
                break
            last = deque(maxlen=READINGS)
            for moment, value in self.conn.execute(
                    f"SELECT timestamp, {column} FROM positions "
                    "WHERE icao = ? AND timestamp BETWEEN ? AND ? ORDER BY timestamp", (icao, start, end)):
                last.append((moment, value))
                sure = confirmed(kind, last)
                if sure is not None and sure > self.best.get(kind, 0):
                    self.put(kind, sure, moment, callsign)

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

    def add(self, icao, callsign, moment, **values):
        """One new position of an aircraft."""
        flight = self.flights.setdefault(icao, Flight())
        for kind, (value, when) in flight.add(moment, values).items():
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
