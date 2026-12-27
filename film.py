"""The film of a day: all its flights in one minute.

The page gets the places of all aircraft in one small answer and draws the film itself. A minute of film is a whole
day, so one place every 20 seconds is more than anybody can see.

Nothing is saved. A day with 40,000 positions needs less than 1 MB for a moment, and the finished answer about 0.1 MB.
"""

import json
import sys
import time
import zlib
from array import array

EVERY = 20              # seconds between two places of the same aircraft
MANY = 600_000          # positions a day: with more than that, the places are farther apart
AT_ONCE = 500           # positions, then the website gets a turn
LONGEST = 26 * 3600     # seconds: a day has 25 hours when the clocks go back
STEP = 2                # seconds: the time of a place is counted in these
UNKNOWN = 255           # no altitude. All others are in steps of 200 feet.


def make(conn, start, end, rest=.002):
    """The film from one moment to another, or None if nothing was heard.

    One line of JSON, then five columns: latitude and longitude in 10,000ths of a degree, time, flight and altitude.
    """
    conn.execute("PRAGMA cache_size = -256")        # it reads everything once, from one end to the other
    count = conn.execute("SELECT COUNT(*) FROM positions WHERE timestamp >= ? AND timestamp < ?", (start, end)).fetchone()[0]
    if not count:
        return None
    every = max(EVERY, EVERY * count / MANY)
    lats, lons, times, whose, heights = array("i"), array("i"), array("H"), array("H"), array("B")
    flights, aircraft, last = {}, {}, {}
    rows = conn.execute("SELECT timestamp, icao, callsign, latitude, longitude, altitude_ft FROM positions WHERE timestamp >= ? AND timestamp < ? ORDER BY timestamp", (start, end))
    for number, (moment, icao, callsign, lat, lon, feet) in enumerate(rows):
        if not number % AT_ONCE:
            time.sleep(rest)
        if moment - last.get(icao, 0) < every:
            continue
        last[icao] = moment
        flight = (callsign or "").strip(), aircraft.setdefault(icao, len(aircraft))
        if flight not in flights and len(flights) > 65000:
            continue
        lats.append(round(lat * 10000))
        lons.append(round(lon * 10000))
        times.append(int((moment - start) / STEP))
        whose.append(flights.setdefault(flight, len(flights)))
        heights.append(max(0, min(UNKNOWN - 1, round(feet / 200))) if isinstance(feet, (int, float)) else 0 if feet == "ground" else UNKNOWN)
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
