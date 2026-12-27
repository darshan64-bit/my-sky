"""The heatmap: how many flights passed over each spot in the last days.

The land around the station is divided into small squares, usually a little less than a kilometre wide. Every flight
draws a line from one saved position to the next, and each square counts the lines through it, separately for the
four altitude colours of the map. The page gets the finished squares in one small answer and only has to colour them.

Nothing is saved. The squares need 1 to 3 MB for some seconds, the finished answer up to 0.1 MB.
"""

import json
import math
import time
import zlib
from array import array

DAYS = 7                        # never more, however long the history is
BANDS = 10000, 25000, 35000     # feet: between the four altitude colours
SQUARES = 600 * 600             # at most, for each of the four
FINEST = .3                     # kilometres
EARTH = 40075.017               # kilometres around the equator
CLOSE = 10                      # seconds: positions that follow sooner make no better line, only more work
GAP = 150                       # seconds without a position: nobody knows what the aircraft did
FASTEST = .4                    # kilometres a second
PART = 8                        # a line between two squares counts for both, in eighths
BUSY = 1_000_000                # positions: up to here every one is read
WINDOW = 5                      # seconds: with more, only so many seconds of each round are read, one position of each aircraft
LONGEST_ROUND = 60              # seconds
AT_ONCE = 500                   # positions, then the website gets a turn
SHORT = 1 << 10                 # aircraft to remember before the ones that are gone are forgotten


def across(lon):
    """How far east a place is on the map of the world, from 0 to 1."""
    return (lon + 180) / 360


def down(lat):
    """How far south a place is on the map of the world, from 0 to 1. The map is square, as all web maps are."""
    return .5 - math.asinh(math.tan(math.radians(max(-85, min(85, lat))))) / math.tau


def frame(lat, lon, reach, box=None):
    """The part of the world that is drawn: its left and upper edge, width and height, all in squares, and the number
    of squares around the world. The box is where the aircraft were: south, west, north and east."""
    high = reach / 111
    wide = reach / 111 / math.cos(math.radians(min(84, abs(lat) + high)))
    south, west, north, east = lat - high, lon - wide, lat + high, lon + wide
    around = int(min(math.sqrt(SQUARES / ((across(east) - across(west)) * (down(south) - down(north)))), EARTH * math.cos(math.radians(lat)) / FINEST))
    if box:
        room = .1       # degrees: a path may bend outwards a little between its two ends
        south, west, north, east = max(south, box[0] - room), max(west, box[1] - room), min(north, box[2] + room), min(east, box[3] + room)
    x, y = int(across(west) * around) - 1, int(down(north) * around) - 1
    return x, y, int(across(east) * around) + 3 - x, int(down(south) * around) + 3 - y, around


def count(rows, place, lat, lon, rest=.002):
    """Draw the lines of all flights. The rows are (aircraft, time, latitude, longitude, altitude), oldest first."""
    left, top, width, height, around = place
    one = width * height
    squares = array("H", bytes(2 * 4 * one))
    last, first = {}, None
    radians, tan, asinh = math.radians, math.tan, math.asinh
    low, middle, high = BANDS
    middle_x, middle_y = across(lon) * around - left, .5 * around - top
    by_lon, by_lat = around / 360, around / math.tau
    fastest = (FASTEST * around / EARTH / math.cos(radians(lat))) ** 2      # squares a second, squared
    east, south = width - 1, height - 1
    for number, (icao, moment, degrees, lon_now, feet) in enumerate(rows):
        if not number % AT_ONCE:
            time.sleep(rest)
            if len(last) > SHORT:
                last = {key: value for key, value in last.items() if value[0] > moment - GAP}
            first = first or moment
        before = last.get(icao)
        if before and moment - before[0] < CLOSE:
            continue
        x = middle_x + ((lon_now - lon + 540) % 360 - 180) * by_lon
        y = middle_y - asinh(tan(radians(degrees))) * by_lat
        last[icao] = moment, x, y
        if before is None or feet is None:
            continue
        if isinstance(feet, str):       # very old rows hold the word "ground"
            feet = 0
        since, x0, y0 = before
        passed, right, down_by = moment - since, x - x0, y - y0
        # Farther than an aircraft can fly in this time: one of the two positions is wrong.
        if passed > GAP or right * right + down_by * down_by > fastest * (passed + 5) ** 2:
            continue
        if not (1 <= x < east and 1 <= y < south and 1 <= x0 < east and 1 <= y0 < south):
            continue
        at = (0 if feet < low else 1 if feet < middle else 2 if feet < high else 3) * one
        # One step for each column, or for each row if it goes more down than to the right. There the line passes between
        # two squares, and each of them gets its share. Where it is, is counted in 65536ths of a square: whole numbers are
        # quicker.
        if abs(right) >= abs(down_by):
            if not right:
                continue
            slope, step, beside = down_by / right, 1, width
            begin, end, side = (x0, x, y0) if right > 0 else (x, x0, y)
        else:
            slope, step, beside = right / down_by, width, 1
            begin, end, side = (y0, y, x0) if down_by > 0 else (y, y0, x)
        square = math.ceil(begin)
        side, slope = int((side + (square - begin) * slope) * 65536), int(slope * 65536)
        at += square * step
        try:
            for here in range(at, at + (math.ceil(end) - square) * step, step):
                share = side >> 13 & 7
                here += (side >> 16) * beside
                squares[here] += PART - share
                squares[here + beside] += share
                side += slope
        except OverflowError:       # more than 8,000 flights in one square
            pass
    return squares, first


# How many flights, as one byte: ten steps for every doubling. Nothing for the outermost edge of a single flight.
STEPS = 10
CODES = bytes(0 if eighths < 2 else round(STEPS * math.log2(1 + eighths / PART)) for eighths in range(1 << 16))


def pack(squares, place, about):
    """The answer for the page: one line of JSON, then the squares, colour by colour and row by row. Packed with gzip."""
    left, top, width, height, around = place
    one = width * height
    lines = [row for row in range(height) if any(any(squares[at + row * width:at + (row + 1) * width]) for at in range(0, 4 * one, one))]
    if not lines:
        return None
    first, last = lines[0], lines[-1] + 1
    used = [column for column in range(width) if any(any(squares[at + first * width + column:at + last * width:width]) for at in range(0, 4 * one, one))]
    begin, end = used[0], used[-1] + 1
    about = {**about, "left": left + begin, "top": top + first, "width": end - begin, "height": last - first, "around": around}
    packer = zlib.compressobj(6, zlib.DEFLATED, 31)
    parts = [packer.compress(json.dumps({"available": True, **about}).encode() + b"\n")]
    for at in range(0, 4 * one, one):
        for row in range(first, last):
            line = squares[at + row * width + begin:at + row * width + end]
            parts.append(packer.compress(bytes(map(CODES.__getitem__, line)) if any(line) else bytes(end - begin)))
    return b"".join(parts) + packer.flush()


def make(conn, lat, lon, since, rest=.002):
    """The heatmap since this moment, or None while there is nothing to draw."""
    conn.execute("PRAGMA cache_size = -256")        # it reads everything once, from one end to the other
    ends = "MIN(MIN(first_{0}, last_{0})), MAX(MAX(first_{0}, last_{0}))"
    reach, flights, south, north, west, east = conn.execute(
        f"SELECT MAX(max_distance_nm), COUNT(*), {ends.format('latitude')}, {ends.format('longitude')} FROM flight_sessions WHERE last_seen >= ?", (since,)).fetchone()
    if not reach:
        return None
    # Near the date line one flight ends at 179 and the next one at -179: then the box is of no use.
    box = None if south is None or east - west > 180 else (south, west, north, east)
    place = frame(lat, lon, min(740, reach * 1.852 + 5), box)
    # The lines between the positions are straight, and in a minute an aircraft hardly turns. So a very busy station needs only
    # some of them, and the index knows which: the others are never read.
    query, some = "SELECT icao, timestamp, latitude, longitude, altitude_ft FROM positions WHERE timestamp >= ?{} ORDER BY timestamp", (since,)
    count_all = conn.execute("SELECT COUNT(*) FROM positions WHERE timestamp >= ?", (since,)).fetchone()[0]
    busy = count_all > BUSY
    if busy:
        some = since, since, max(CLOSE, min(LONGEST_ROUND, int(WINDOW * count_all / BUSY))), WINDOW
    rows = conn.execute(query.format(" AND (timestamp - ?) % ? < ?" if busy else ""), some)
    squares, first = count(rows, place, lat, lon, rest)
    return pack(squares, place, {"since": round(first or since), "flights": flights})
