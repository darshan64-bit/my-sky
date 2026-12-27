"""The film of a day: all its flights in one minute.

The page gets the places of all aircraft in one small answer and draws the film itself. A minute of film is a whole
day, so one place every 20 seconds is more than anybody can see.

Nothing is saved. A day with 40,000 positions needs less than 1 MB for a moment, and the finished answer about 0.1 MB.
The last few answers stay in memory, up to ROOM bytes.
"""

import heapq
import json
import operator
import sys
import threading
import time
import zlib
from array import array

EVERY = 20              # seconds between two places of the same aircraft
BUSY = 100_000          # positions: up to here every one is read
WINDOW = 5              # seconds: on a busier day only so many seconds of each round are read. That is one position of each aircraft.
ENOUGH = 200_000        # positions to read on the busiest days: then the rounds are longer
LONGEST_ROUND = 100     # seconds. The page ends a line after 300 seconds without a place.
SELDOM = 30             # seconds: a flight heard less often than this is read completely, up to this many positions of them all
MOST_SELDOM = 40_000
AT_ONCE = 500           # positions, then the website gets a turn
LONGEST = 26 * 3600     # seconds: a day has 25 hours when the clocks go back
STEP = 2                # seconds: the time of a place is counted in these
ROOM = 2_000_000        # bytes, for the days that are kept ready in memory
FRESH = 5 * 60          # seconds that a day is kept while it is not over
UNKNOWN = 255           # no altitude. All others are in steps of 200 feet.


def make(conn, start, end, rest=.002):
    """The film from one moment to another, or None if nothing was heard.

    One line of JSON, then five columns: latitude and longitude in 10,000ths of a degree, time, flight and altitude.
    """
    conn.execute("PRAGMA cache_size = -256")        # it reads everything once, from one end to the other
    count = conn.execute("SELECT COUNT(*) FROM positions WHERE timestamp >= ? AND timestamp < ?", (start, end)).fetchone()[0]
    if not count:
        return None
    lats, lons, times, whose, heights = array("i"), array("i"), array("H"), array("H"), array("B")
    flights, aircraft, last, no_height = {}, {}, {}, {}
    # The index knows the times, so what lies between the windows is never read: a day with 300 aircraft at once takes seconds,
    # not minutes. An aircraft that is heard only now and then would fall between them, so such flights are read completely.
    # The first and the last place of each flight come from its summary, so none is missing.
    query = "SELECT timestamp, icao, callsign, latitude, longitude, altitude_ft, 0 FROM positions WHERE timestamp >= ? AND timestamp < ?{} ORDER BY timestamp"
    if count <= BUSY:
        close, rows = EVERY, conn.execute(query.format(""), (start, end))
    else:
        every = max(EVERY, min(LONGEST_ROUND, WINDOW * count // ENOUGH))
        ends = " UNION ALL ".join(
            f"SELECT {when}_seen, icao, callsign, {when}_latitude, {when}_longitude, NULL, 1 FROM flight_sessions "
            f"WHERE last_seen >= :start AND first_seen < :end AND {when}_seen >= :start AND {when}_seen < :end AND {when}_latitude IS NOT NULL"
            for when in ("first", "last"))
        seldom = (
            "SELECT * FROM (SELECT p.timestamp, p.icao, p.callsign, p.latitude, p.longitude, p.altitude_ft, 0 FROM flight_sessions f "
            "CROSS JOIN positions p ON p.icao = f.icao AND p.timestamp BETWEEN f.first_seen AND f.last_seen "
            f"WHERE f.last_seen >= :start AND f.first_seen < :end AND f.total_positions * {SELDOM} < f.last_seen - f.first_seen "
            f"AND p.timestamp >= :start AND p.timestamp < :end LIMIT {MOST_SELDOM}) ORDER BY 1")
        conn.execute("PRAGMA temp_store = MEMORY")      # sorting writes nothing to the card
        close, rows = every / 2, heapq.merge(
            conn.execute(query.format(" AND (timestamp - ?) % ? < ?"), (start, end, start, every, WINDOW)),
            conn.execute(seldom, {"start": start, "end": end}),
            conn.execute(ends + " ORDER BY 1", {"start": start, "end": end}), key=operator.itemgetter(0))
    for number, (moment, icao, callsign, lat, lon, feet, is_end) in enumerate(rows):
        if not number % AT_ONCE:
            time.sleep(rest)
        if moment - last.get(icao, 0) < close and not is_end:
            continue
        last[icao] = moment
        flight = (callsign or "").strip(), aircraft.setdefault(icao, len(aircraft))
        if flight not in flights and len(flights) > 65000:
            continue
        lats.append(round(lat * 10000))
        lons.append(round(lon * 10000))
        times.append(int((moment - start) / STEP))
        whose.append(flights.setdefault(flight, len(flights)))
        height = max(0, min(UNKNOWN - 1, round(feet / 200))) if isinstance(feet, (int, float)) else 0 if feet == "ground" else UNKNOWN
        if is_end:                      # a summary does not say how high it was there: the next place does
            no_height[icao] = len(heights)
        elif icao in no_height:
            heights[no_height.pop(icao)] = height
        heights.append(height)
    # When each flight was first heard that day, counted as Trends counts them: an aircraft can fly several times a day.
    begins = [max(0, int((first - start) / STEP)) for first, in conn.execute(
        "SELECT first_seen FROM flight_sessions WHERE last_seen >= ? AND first_seen < ? ORDER BY first_seen", (start, end))]
    about = {"available": True, "start": start, "step": STEP, "places": len(times), "positions": count, "aircraft": len(aircraft), "flights": list(flights), "begins": begins}
    packer = zlib.compressobj(6, zlib.DEFLATED, 31)
    parts = [packer.compress(json.dumps(about, separators=(",", ":")).encode() + b"\n")]
    for column in (lats, lons, times, whose, heights):
        if sys.byteorder == "big":
            column.byteswap()
        parts.append(packer.compress(column))
    return b"".join(parts) + packer.flush()


class Films:
    """The days that somebody watched lately, ready in memory."""

    def __init__(self):
        self.ready = {}                     # (start, end, whatever it depends on) -> (answer, until when it is good)
        self.lock = threading.Lock()

    def find(self, wanted):
        """The answer in a list of one, or None if it has to be made."""
        found = self.ready.get(wanted)
        return [found[0]] if found and time.time() < found[1] else None

    def get(self, open_db, start, end, oldest, depends=None):
        """The film of a day. One is made at a time. Whoever asks for the same day meanwhile gets the same answer."""
        wanted = start, end, depends
        found = self.find(wanted)           # without waiting for another day that is being made
        if found:
            return found[0]
        with self.lock:
            found = self.find(wanted)
            if found:
                return found[0]
            conn = open_db()
            try:
                answer = make(conn, max(start, int(oldest)), end)
            finally:
                conn.close()
            now = time.time()
            # A day that is not over grows, also in the first minutes after it: the last positions are saved a little later.
            # And a day at the end of the history shrinks.
            good_for = FRESH if end > now - FRESH else 3600 if start < oldest + 86400 else 86400
            ready = {key: kept for key, kept in self.ready.items() if key != wanted and now < kept[1]}
            ready[wanted] = answer, now + good_for
            while len(ready) > 1 and sum(len(kept[0] or b"") for kept in ready.values()) > ROOM:
                del ready[next(iter(ready))]        # the one that was made first
            self.ready = ready
            return answer
