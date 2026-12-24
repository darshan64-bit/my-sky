"""Which route is an aircraft flying?

Our list knows which routes a flight number was seen on in the last weeks, and what volunteers wrote
down. Both have mistakes and old entries. So every leg that does not fit what the aircraft really does
is left out, and the best of the others is shown. No route is better than a wrong one.

The limits below were measured with the recorded paths of 2,700 airline flights.
"""

import math

# Seen on so many days, a leg needs no other proof.
REGULAR = 3
# How certain a route is.
OPEN, EXPECTED, CONFIRMED = 0, 1, 2     # only written down; also seen, or seen on many days; the aircraft flies that way


def distance_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2)
        * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 12742 * math.asin(min(1, math.sqrt(h)))


def bearing(lat1, lon1, lat2, lon2):
    """Compass direction from one position to another, in degrees."""
    p1, p2, east = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return math.degrees(math.atan2(
        math.sin(east) * math.cos(p2),
        math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(east),
    )) % 360


def turn(one, other):
    """Degrees between two directions, from 0 to 180."""
    return abs((one - other + 180) % 360 - 180)


def feet(altitude):
    """An altitude as a number: 0 on the ground, None when it is unknown."""
    if altitude == "ground":
        return 0.0
    try:
        return float(altitude)
    except (TypeError, ValueError):
        return None


def leg_fit(start, end, point, roughly=False):
    """How well an aircraft fits the leg between two airports, or None when it cannot be on it.

    point is where it is: latitude, longitude, track and altitude in feet. The last two may be None.
    Returns (penalty, whether it clearly flies that way).
    """
    lat, lon, track, altitude = point
    here, begin, goal = (lat, lon), (start["latitude"], start["longitude"]), (end["latitude"], end["longitude"])
    flown, left, direct = distance_km(*begin, *here), distance_km(*here, *goal), distance_km(*begin, *goal)

    # By way of the aircraft the trip is hardly longer. Long flights stray up to 150 km from the direct
    # line, and some make a wide turn: that is accepted only when no other leg fits.
    detour = flown + left - direct
    if detour > (direct * 0.1 + 100 if roughly else direct * 0.02 + 60):
        return None
    # Too high to have just left the one airport or to land at the other, or low and far from both.
    if altitude is not None:
        if altitude > 14000 + 400 * min(flown, left) or (altitude < 7000 and min(flown, left) > 90):
            return None
    if track is None:
        return detour, False

    ahead = turn(track, bearing(*here, *goal))                         # how far it points away from the end
    out = turn(bearing(*begin, *here), bearing(*begin, *goal))         # how far beside the leg it left the start
    side = turn(bearing(*goal, *here), bearing(*goal, *begin))         # how far beside the leg it comes to the end
    penalty = detour + (ahead if left > 40 else 0)
    if flown >= 60 and left >= 120:                                    # on the way
        if ahead > 60 or turn(bearing(*begin, *here), track) > 110:
            return None
        return penalty, ahead < 35
    # Around an airport aircraft fly many turns, so only the clear cases count.
    if flown < 60:
        if flown < 20 or (altitude or 0) < 5000:
            return detour, False                                       # the direction of the runway says nothing
        if out > 75 and ahead > 75:
            return None
        return penalty, out < 45 and ahead < 45
    if (left >= 60 and ahead > 90) or (left >= 50 and side > 100 and ahead < 45):
        return None
    return penalty, side < 45 and ahead < 45


def best_leg(legs, points):
    """The leg that an aircraft is flying, out of all that the list has for its flight number, or None.

    legs: see legs_of. points: where the aircraft was, the newest last. It must fit all of them (see leg_fit).
    """
    for roughly in (False, True):
        fitting = []
        for leg in legs:
            fits = [leg_fit(leg["start"], leg["end"], point, roughly) for point in points]
            if None in fits:
                continue
            regular, both, confirmed = leg["days"] >= REGULAR, leg["listed"] and leg["days"] > 0, any(clear for _, clear in fits)
            if not (regular or leg["listed"] or confirmed):
                continue                    # seen once or twice, and nothing else speaks for it
            certain = CONFIRMED if confirmed else EXPECTED if regular or both else OPEN
            fitting.append((fits[-1][0] - 60 * both - 25 * regular, {**leg, "certain": certain}))
        if fitting:
            return min(fitting, key=lambda found: found[0])[1]
    return None


PIECE = 32 * 1024


def blocks(file):
    """The content of a file, a few whole lines at a time. Some airlines have more than 1 MB: that is never in memory."""
    rest = b""
    while piece := file.read(PIECE):
        lines, end, rest = (rest + piece).rpartition(b"\n")
        if end:
            yield b"\n" + lines + b"\n"


def rows(block, keys, between="\t"):
    """The lines that begin with one of these keys, as lists of their columns."""
    found = []
    for key in keys:
        start = f"\n{key}{between}".encode()
        at = block.find(start)
        while at >= 0:
            end = block.find(b"\n", at + 1)
            found.append(block[at + 1:end].decode("utf-8", "replace").split(between))
            at = block.find(start, end)
    return found


def airport(columns):
    """An airport, the way the page wants it. Without a possible place it is a ValueError."""
    code, iata, latitude, longitude, _, city, name = columns
    latitude, longitude = float(latitude), float(longitude)
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("impossible place of an airport")
    return {"icao": code, "iata": iata, "name": name, "city": city, "latitude": latitude, "longitude": longitude}


def legs_of(flight, file):
    """The legs of a flight, from the file of its airline in our list.

    The file has a table of airports and, after an empty line, one of flights. Each begins with its headings.
    A leg says on how many days it was seen in the air, and whether volunteers have listed it.
    """
    number = flight[3:].lstrip("0")
    if not number[:1].isdigit():
        number = "0" + number               # only zeros, or zeros before a letter: one of them stays
    airports, empty_line, found = b"", b"", []
    for block in blocks(file):
        if not empty_line:
            part, empty_line, block = block.partition(b"\n\n")
            airports += part + b"\n"
            block = b"\n" + block
        found += rows(block, [flight[:3] + number])
    ends = {code for columns in found for code in columns[1:3]}
    places = {columns[0]: airport(columns) for columns in rows(airports, ends)}
    return [{"start": places[start], "end": places[end], "days": int(days), "listed": listed == "1"} for _, start, end, days, _, listed in found]
