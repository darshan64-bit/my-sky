#!/usr/bin/env python3
"""Checks which route is shown when the sources disagree: python3 tests/routes_test.py"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app    # noqa: E402

PLACES = {"DOH": (25.273, 51.608), "COK": (10.152, 76.402), "BKK": (13.681, 100.747), "MAA": (12.990, 80.169),
          "HYD": (17.231, 78.430), "BLR": (13.198, 77.706), "CAN": (23.392, 113.299), "ADD": (8.978, 38.799)}


class Reply:
    status_code = 200

    def __init__(self, data, text=""):
        self.data, self.text = data, text

    def json(self):
        return self.data


def airports(names):
    return [{"iata": name, "lat": PLACES[name][0], "lon": PLACES[name][1]} for name in names]


def shown(first, second, lat, lon, track):
    """The route for an aircraft there, when the two sources answer with these."""
    def ask(source, _url):
        if source == "adsb.lol routes":
            return Reply({"_airports": airports(first)})
        return Reply(None, "TST123," + ",".join(second) + ",5\n")
    app.ask = ask
    app.overhead_airports = lambda wanted: dict(zip(wanted, airports(wanted)))
    app.route_cache.clear()
    found = app.fetch_route("TST123", lat, lon, track)
    return found and [airport["iata"] for airport in found["_airports"]]


def finish(code):
    """Stop at once: the threads of the website would keep this program running."""
    sys.stdout.flush()
    os._exit(code)


def same(found, expected, what):
    print("PASS" if found == expected else f"FAIL (found {found}, expected {expected})", what)
    if found != expected:
        finish(1)


same(shown(["DOH", "COK"], ["COK", "BKK"], 14.57, 79.21, 46), ["COK", "BKK"], "an old route that leads the other way")
same(shown(["MAA", "HYD"], ["MAA", "BLR"], 13.2, 78.7, 280), ["MAA", "BLR"], "an old route from the same airport")
same(shown(["BLR", "MAA"], ["MAA", "BLR"], 13.15, 78.6, 275), ["MAA", "BLR"], "the way back")
same(shown(["CAN", "ADD"], ["DOH", "COK"], 13.1, 78.5, 275), ["CAN", "ADD"], "a long flight may be 150 km off the line")
same(shown(["DOH", "COK"], ["DOH", "COK"], 14.57, 79.21, 46), None, "no route is better than a wrong one")
print("All checks passed.")
finish(0)
