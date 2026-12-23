#!/usr/bin/env python3
"""Checks which route is shown when the lists disagree: python3 tests/routes_test.py

All flights are made up. The aircraft are seen around Innsbruck, like in the demo.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app       # noqa: E402
import routes    # noqa: E402

PLACES = {"LOWI": (47.260, 11.344), "LOWW": (48.110, 16.570), "LSZH": (47.458, 8.548), "EDDF": (50.026, 8.543), "EDDM": (48.354, 11.786),
          "LIRF": (41.804, 12.251), "LIPZ": (45.505, 12.352), "EGLL": (51.471, -0.462), "EKCH": (55.618, 12.656), "LEBL": (41.297, 2.078),
          "OMDB": (25.253, 55.364)}
OPEN, EXPECTED, CONFIRMED = routes.OPEN, routes.EXPECTED, routes.CONFIRMED


class Reply:
    def __init__(self, data=None, text="", status_code=200):
        self.data, self.text, self.status_code = data, text, status_code

    def json(self):
        return self.data


def airport(name):
    return {"icao": name, "lat": PLACES[name][0], "lon": PLACES[name][1]}


def shown(standing, overhead, *points):
    """The route of an aircraft that was at these points, and how certain it is.

    standing: the stops that adsb.lol names. overhead: lines of the other list, (from, to, days).
    """
    asked.clear()

    def ask(source, _url):
        asked.append(source)
        if source == "adsb.lol routes":
            return Reply({"_airports": [airport(name) for name in standing]}) if standing else Reply(status_code=404)
        return Reply(text="".join(f"TST123,{start},{end},{days},2027-01-01,10:00\n" for start, end, days in overhead))
    app.ask = ask
    app.overhead_airports = lambda wanted: {name: airport(name) for name in wanted}
    app.route_cache.clear()
    app.overhead_files.clear()
    found = app.fetch_route("TST123", points)
    return found and (found["start"]["icao"], found["end"]["icao"], found["certain"])


def finish(code):
    """Stop at once: the threads of the website would keep this program running."""
    sys.stdout.flush()
    os._exit(code)


def same(found, expected, what):
    print("PASS" if found == expected else f"FAIL (found {found}, expected {expected})", what, flush=True)
    if found != expected:
        finish(1)


asked = []
# Each point: latitude, longitude, track, altitude
RUNWAY, CLIMB_WEST = (47.26, 11.35, 78, 0), (47.25, 10.90, 268, 9500)
OVER_ALPS_WEST, OVER_ALPS_SOUTH = (47.60, 11.90, 272, 36000), (47.10, 11.90, 172, 36000)

same(shown(["LIRF", "EDDM"], [("LOWW", "LSZH", 6)], OVER_ALPS_WEST), ("LOWW", "LSZH", CONFIRMED), "an old route that leads the other way")
same(shown(["LOWI", "LOWW"], [("LOWI", "LSZH", 7)], CLIMB_WEST), ("LOWI", "LSZH", CONFIRMED), "after take-off the direction decides, close to the airport too")
same(shown(["LOWI", "LOWW"], [("LOWI", "LSZH", 7)], RUNWAY), ("LOWI", "LSZH", EXPECTED), "on the runway: what was flown this week counts more")
same(shown(["LOWI", "LOWW"], [], RUNWAY), ("LOWI", "LOWW", OPEN), "on the runway, and only one list knows it: not certain")
same(shown(["LOWI", "LOWW"], [], CLIMB_WEST), None, "no route is better than a wrong one")
same(shown(["LOWI", "LSZH"], [("LOWI", "LSZH", 1)], RUNWAY), ("LOWI", "LSZH", EXPECTED), "two lists say the same")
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

same(shown(["LOWI", "LSZH"], [("LOWI", "LSZH", 5)], RUNWAY) and sorted(asked), ["adsb.lol routes", "overhead-routes"], "both lists are asked")
asked.clear()
same(app.fetch_route("TST123", [CLIMB_WEST])["certain"], CONFIRMED, "asked again in the air")
same(asked, [], "and that needs no request")
app.route_cache.clear()
app.fetch_route("TST456", [RUNWAY])
same(asked, ["adsb.lol routes"], "the next flight of the airline uses the same file")

app.route_cache.clear()
app.overhead_airports = lambda _wanted: None
same(app.fetch_route("TST123", [RUNWAY])["certain"], OPEN, "the list of airports is not there yet: the other list alone")
same(app.route_cache["TST123"]["asked"], ["adsb.lol routes"], "and Overhead is asked again later")

app.ask = lambda _source, _url: None
app.route_cache.clear()
app.overhead_files.clear()
same(app.fetch_route("TST123", [RUNWAY]), None, "no list can be asked")
same(dict(app.route_cache), {}, "and that is not remembered")
print("All checks passed.")
finish(0)
