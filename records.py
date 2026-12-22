"""The station's records: farthest, highest, fastest and the busiest day.

They stay when old flights are deleted, in one small table that never grows. A
single wrong signal must not become a record forever, so a value counts only
when it is possible, the flight has enough positions, and three readings in a
row agree. For height and speed the smallest of the three is taken: the aircraft
reached at least that. At the edge of the range an aircraft is heard only now and
then, so distances agree when an aircraft can fly from one to the next in the time.

Only collector.py writes here. The website reads.
"""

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
)
"""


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


class Records:
    """The table, with a copy in memory so that it is written only for a new record."""

    def __init__(self, conn):
        self.conn = conn
        self.flights = {}
        conn.execute(TABLE)
        self.load()
        if "since" not in self.best:
            self.first_time()

    def load(self):
        self.best = {name: value for name, value in self.conn.execute("SELECT name, value FROM records")}

    def put(self, name, value, happened, icao=None, callsign=None):
        self.best[name] = value
        self.conn.execute("INSERT OR REPLACE INTO records VALUES (?, ?, ?, ?, ?)",
                          (name, value, happened, icao, callsign))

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
                    self.put(kind, sure, moment, icao, callsign)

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
                self.put(kind, value, when, icao, callsign)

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
                (start, end)).fetchone()[0]
            if flights > self.best.get("day", 0):
                self.put("day", flights, start)
            start = end
        self.put("counted", today, today)
