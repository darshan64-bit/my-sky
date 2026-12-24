#!/usr/bin/env python3
"""Checks which route is shown when the list has more than one: python3 tests/routes_test.py

All flights are made up. The aircraft are seen around Innsbruck, like in the demo.
"""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import routes    # noqa: E402

PLACES = {"LOWI": (47.260, 11.344), "LOWW": (48.110, 16.570), "LSZH": (47.458, 8.548), "EDDF": (50.026, 8.543), "EDDM": (48.354, 11.786),
          "LIRF": (41.804, 12.251), "LIPZ": (45.505, 12.352), "EGLL": (51.471, -0.462), "EKCH": (55.618, 12.656), "LEBL": (41.297, 2.078),
          "OMDB": (25.253, 55.364)}
OPEN, EXPECTED, CONFIRMED = routes.OPEN, routes.EXPECTED, routes.CONFIRMED


def airline_file(legs):
    """A file of our list, with the legs of one flight: (from, to) -> (days it was seen on, whether volunteers have listed it).

    It ends with another flight whose number only begins alike.
    """
    airports = "".join(f"{name}\t{name[1:]}\t{lat}\t{lon}\tXX\tCity of {name}\tAirport {name}\n" for name, (lat, lon) in PLACES.items())
    flights = "".join(f"TST123\t{start}\t{end}\t{days}\t{'2027-01-01' if days else ''}\t{int(listed)}\n" for (start, end), (days, listed) in legs.items())
    text = f"airport\tiata\tlatitude\tlongitude\tcountry\tcity\tname\n{airports}\nflight\tfrom\tto\tdays\tlast\tlisted\n{flights}TST1234\tLOWI\tEGLL\t70\t2027-01-01\t1\n"
    return io.BytesIO(text.encode())


def shown(listed, seen, *points):
    """The route of an aircraft that was at these points, and how certain it is.

    listed: the stops that volunteers wrote down. seen: the legs that were really flown, (from, to, days).
    """
    legs = {ends: (0, True) for ends in zip(listed, listed[1:])}
    for start, end, days in seen:
        legs[start, end] = (days, (start, end) in legs)
    found = routes.best_leg(routes.legs_of("TST123", airline_file(legs)), points)
    return found and (found["start"]["icao"], found["end"]["icao"], found["certain"])


def same(found, expected, what):
    print("PASS" if found == expected else f"FAIL (found {found}, expected {expected})", what, flush=True)
    if found != expected:
        raise SystemExit(1)


# Each point: latitude, longitude, track, altitude
RUNWAY, CLIMB_WEST = (47.26, 11.35, 78, 0), (47.25, 10.90, 268, 9500)
OVER_ALPS_WEST, OVER_ALPS_SOUTH = (47.60, 11.90, 272, 36000), (47.10, 11.90, 172, 36000)

same(shown(["LIRF", "EDDM"], [("LOWW", "LSZH", 6)], OVER_ALPS_WEST), ("LOWW", "LSZH", CONFIRMED), "an old route that leads the other way")
same(shown(["LOWI", "LOWW"], [("LOWI", "LSZH", 7)], CLIMB_WEST), ("LOWI", "LSZH", CONFIRMED), "after take-off the direction decides, close to the airport too")
same(shown(["LOWI", "LOWW"], [("LOWI", "LSZH", 7)], RUNWAY), ("LOWI", "LSZH", EXPECTED), "on the runway: what was flown this week counts more")
same(shown(["LOWI", "LOWW"], [], RUNWAY), ("LOWI", "LOWW", OPEN), "on the runway, and only written down: not certain")
same(shown(["LOWI", "LOWW"], [], CLIMB_WEST), None, "no route is better than a wrong one")
same(shown(["LOWI", "LSZH"], [("LOWI", "LSZH", 1)], RUNWAY), ("LOWI", "LSZH", EXPECTED), "written down, and seen in the air")
same(shown([], [("LOWI", "LSZH", 1)], RUNWAY), None, "seen only once, and nothing else speaks for it")
same(shown([], [("LOWI", "LSZH", 1)], CLIMB_WEST), ("LOWI", "LSZH", CONFIRMED), "seen only once, but it flies that way")
same(shown(["LOWW", "LOWI"], [], CLIMB_WEST), ("LOWW", "LOWI", OPEN), "past the airport: it may turn and land from the other side")
same(shown(["LOWW", "LOWI"], [], (47.20, 10.40, 268, 15000)), None, "past the airport and gone: it does not land there")
same(shown(["EDDM", "LOWI"], [], OVER_ALPS_SOUTH), None, "too high to land there")
same(shown(["LOWI", "LIRF"], [], OVER_ALPS_SOUTH), None, "too high to come from there")
same(shown(["EGLL", "OMDB"], [], (47.26, 11.35, 80, 2500)), None, "low, and far from both airports")
same(shown(["EKCH", "EDDM", "LIRF"], [], OVER_ALPS_SOUTH), ("EDDM", "LIRF", CONFIRMED), "a flight with a stop: the leg it is on")
same(shown(["EKCH", "EDDM"], [("EDDM", "LIRF", 2), ("EKCH", "EDDM", 7)], OVER_ALPS_SOUTH), ("EDDM", "LIRF", CONFIRMED), "the second leg stands on a line of its own")
same(shown(["EGLL", "OMDB"], [], (46.50, 11.00, 118, 37000)), ("EGLL", "OMDB", CONFIRMED), "a long flight strays from the direct line")
same(shown(["LSZH", "LOWI"], [], (47.35, 10.35, 95, 14000), RUNWAY), ("LSZH", "LOWI", CONFIRMED), "a past flight: where it came from counts too")
same(shown(["LOWW", "LOWI"], [], (47.35, 10.35, 95, 14000), RUNWAY), None, "a past flight that came from the other side")

def legs_of(flight):
    return routes.legs_of(flight, airline_file({("LOWI", "LSZH"): (3, True), ("LSZH", "EGLL"): (0, True)}))


found = legs_of("TST123")
same(found[0]["start"], {"icao": "LOWI", "iata": "OWI", "name": "Airport LOWI", "city": "City of LOWI", "latitude": 47.26, "longitude": 11.344}, "an airport as the page wants it")
same([(leg["end"]["icao"], leg["days"], leg["listed"]) for leg in found], [("LSZH", 3, True), ("EGLL", 0, True)], "every leg of the flight, and none of TST1234")
same(len(legs_of("TST0123")), 2, "zeros in front of the number do not count")
same([leg["end"]["icao"] for leg in legs_of("TST1234")], ["EGLL"], "the last line of the file")
same(legs_of("TST9") + routes.legs_of("TST123", io.BytesIO()), [], "a flight or an airline that the list does not have")
cuts = []
for routes.PIECE in range(1, 900):
    cuts.append(legs_of("TST123") == found and len(legs_of("TST1234")) == 1 and legs_of("TST9") == [])
same(all(cuts), True, "the same, wherever the file is cut into pieces")
print("All checks passed.")
