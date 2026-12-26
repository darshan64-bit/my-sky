"""Fuzz tests for the code that reads data from outside My Sky.

Routes and aircraft come from our lists on GitHub, the changelog from GitHub too, and the
setup answers from the keyboard. None of them may crash My Sky, whatever they contain: the
parsers may only fail in the ways their callers catch.

In GitHub's checks this runs with Atheris, which steers the inputs:
    python3 tests/fuzz_parsers.py -max_total_time=120
Without Atheris it tries random inputs, for a quick check on any computer:
    python3 tests/fuzz_parsers.py --quick
"""

import io
import math
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# The website starts loops in the background that never end. Without them, this test stops as soon as it finds something.
ThreadPoolExecutor.submit = lambda *_, **__: None

try:
    import atheris
except ImportError:
    atheris = None

if atheris:
    with atheris.instrument_imports():
        import app
        import lists
        import routes
        import setup
else:
    import app
    import lists
    import routes
    import setup

lists.settings.AIRCRAFT_LOOKUPS = lists.settings.ROUTE_LOOKUPS = True


def number(text, default=0.0):
    try:
        value = float(text)
    except ValueError:
        return default
    return value


def answer(check, text):
    """Setup asks again after a ValueError. Anything else would stop it."""
    try:
        check(text)
    except ValueError:
        pass


def legs_of(text):
    """The legs of flight TST1 in a file of our list. My Sky shows no route when a line is broken."""
    try:
        return routes.legs_of("TST1", io.BytesIO(text.encode()))
    except (KeyError, ValueError):
        return []


def test_one_input(data):
    if len(data) < 2:
        return
    choice, text = data[0], data[1:].decode("utf-8", "replace")
    parts = text.split("\x00")
    target = choice % 7

    if target == 0:
        sections = app.read_changes(text)
        assert isinstance(sections, list) and len(sections) <= 40
        for section in sections:
            assert isinstance(section["points"], list) and len(section["points"]) <= 12
    elif target == 1:
        # Whatever stands in the lists, looking up an aircraft or the name of an airline never fails.
        for content in (text, f"icao,registration,type\n440001,{text}\n440002,OE-BBB,A320\n"):
            found = lists.aircraft_in(io.BytesIO(content.encode()), ["440001"])["440001"]
            assert set(found) <= {"r", "t"} and all(found.values())
        for content in (text, f"airline\tiata\tname\nTSS\t\tTest\nTST\t{text}\n"):
            lists.read = lambda path, take, content=content: take(io.BytesIO(content.encode()))
            assert set(lists.airline_names(["TST", "TSS"])) == {"TST", "TSS"}
    elif target == 2:
        # Whatever stands in the list of routes.
        first, second, legs, *_ = parts + [""] * 3
        for content in (text, f"airport\tiata\nLOWI\t{first}\nLOWW\t{second}\n\nflight\tfrom\tto\nTST1\t{legs}\n"):
            legs_of(content)
    elif target == 3:
        # Wherever the list puts the airports, the choice between the legs never fails.
        values = [number(part) for part in parts] + [0.0] * 8
        airports = "".join(f"{name}\t\t{values[k]}\t{values[k + 1]}\tXX\tCity\tName\n" for name, k in (("LOWI", 0), ("LOWW", 2)))
        legs = legs_of(f"airport\n{airports}\nflight\nTST1\tLOWI\tLOWW\t5\t2027-01-01\t1\n")
        # The website passes on only finite numbers from the browser (aircraft_details in app.py).
        lat, lon, track, altitude = (value if math.isfinite(value) else 0.0 for value in values[4:8])
        for point in ((lat, lon, track, altitude), (lat, lon, None, altitude), (lat, lon, track, None), (lat, lon, None, None)):
            routes.best_leg(legs, [point])
    elif target == 4:
        app.version_tuple(text)
        app.decoder_name({"version": text, "readsb": len(text) % 2 == 0})
    elif target == 5:
        for check in (setup.settings.tidy_name, setup.location, setup.settings.tidy_zone, setup.settings.tidy_code, setup.yes_no):
            answer(check, text)
    else:
        setup.tidy_source(text)


def quick(seconds=20):
    """Random inputs, without Atheris."""
    chunks = [b"## 0.9.1 (1 May)\n- a\n", b"INN\t47.26\t11.344\tAT\tInnsbruck\tInnsbruck Airport", b"LOWI\tLOWW\t5\t2027-01-01\t1",
              b"\x00", b"1.5", b"-", b"\t", b"\n", b",", b"nan", b"9e999", b"\xff", b"Europe/London", b"51.5, -0.1", b"http://"]
    end, runs = time.time() + seconds, 0
    while time.time() < end:
        data = bytes([random.randrange(256)]) + b"".join(
            random.choice(chunks) if random.random() < .5 else os.urandom(random.randrange(1, 40))
            for _ in range(random.randrange(1, 8)))
        test_one_input(data)
        runs += 1
    print(f"{runs} random inputs, no crash")


if __name__ == "__main__":
    if atheris and "--quick" not in sys.argv:
        atheris.Setup(sys.argv, test_one_input)
        atheris.Fuzz()
    else:
        quick()
    sys.stdout.flush()
    os._exit(0)
