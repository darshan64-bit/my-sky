"""Which route is an aircraft flying?

The lists of routes are made by volunteers, and every one of them has mistakes and old entries.
So all of them are asked, every leg that does not fit what the aircraft really does is left out,
and the best of the others is shown. No route is better than a wrong one.

The limits below were measured with the recorded paths of 2,700 airline flights.
"""

import math

# Seen on so many of the last seven days, a leg needs no other proof.
REGULAR = 3
# How certain a route is.
OPEN, EXPECTED, CONFIRMED = 0, 1, 2     # one list says so; two lists or many days; the aircraft flies that way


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
    here, begin, goal = (lat, lon), (start["lat"], start["lon"]), (end["lat"], end["lon"])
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
    """The leg that an aircraft is flying, out of all that the lists name for its flight number, or None.

    legs: dicts with "start", "end", "source" and, if the list counts them, the "days" it was seen on.
    points: where the aircraft was, the newest last. It must fit all of them (see leg_fit).
    """
    grouped = {}
    for leg in legs:
        ends = tuple(airport.get("icao") or airport.get("iata") or airport.get("name") for airport in (leg["start"], leg["end"]))
        grouped.setdefault(ends, []).append(leg)
    for roughly in (False, True):
        fitting = []
        for same in grouped.values():
            fits = [leg_fit(same[0]["start"], same[0]["end"], point, roughly) for point in points]
            if None in fits:
                continue
            sources = list(dict.fromkeys(leg["source"] for leg in same))
            days = max(leg.get("days") or 0 for leg in same)
            regular, confirmed = days >= REGULAR, any(clear for _, clear in fits)
            if days and not regular and len(sources) == 1 and not confirmed:
                continue                    # seen once or twice, and nothing else speaks for it
            certain = CONFIRMED if confirmed else EXPECTED if regular or len(sources) > 1 else OPEN
            penalty = fits[-1][0] - 60 * (len(sources) > 1) - 25 * regular
            fitting.append((penalty, {**same[0], "source": " + ".join(sources), "certain": certain}))
        if fitting:
            return min(fitting, key=lambda found: found[0])[1]
    return None


def placed(airport):
    """An airport with its coordinates as numbers. Without a possible place it is a ValueError."""
    lat, lon = float(airport["lat"]), float(airport["lon"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("impossible place of an airport")
    return {**airport, "lat": lat, "lon": lon}


def standing_data_legs(found):
    """The legs in a route file of adsb.lol. A flight with stops has more than one."""
    stops = [placed(airport) for airport in found["_airports"]]
    if len(stops) < 2:
        raise ValueError("incomplete route")
    return [{"start": start, "end": end, "airline_code": found.get("airline_code")}
            for start, end in zip(stops, stops[1:])]


def overhead_rows(callsign, text):
    """The lines of a flight in the Overhead file of its airline: (from, to, days seen)."""
    flight = callsign[:3] + callsign[3:].lstrip("0") + ","
    rows = [line.split(",") for line in text.splitlines() if line.startswith(flight)]
    return [(row[1], row[2], int(row[3])) for row in rows]
