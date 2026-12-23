"""Fuzz tests for the code that reads data from outside My Sky.

Routes and aircraft come from web services, the changelog from GitHub, and the setup
answers from the keyboard. None of them may crash My Sky, whatever they contain: the
parsers may only fail in the ways their callers catch.

In GitHub's checks this runs with Atheris, which steers the inputs:
    python3 tests/fuzz_parsers.py -max_total_time=120
Without Atheris it tries random inputs, for a quick check on any computer:
    python3 tests/fuzz_parsers.py --quick
"""

import json
import math
import os
import random
import shutil
import sys
import tempfile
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
        import routes
        import setup
else:
    import app
    import routes
    import setup

# What the callers of the parsers catch (fetch_route, fetch_aircraft).
EXPECTED = (AttributeError, IndexError, KeyError, TypeError, ValueError)

# The airport list is read from a file: point it at a scratch file the fuzzer fills.
AIRPORTS = Path(tempfile.mkdtemp(prefix="my-sky-fuzz-")) / "airports.tsv"
app.AIRPORTS_FILE = AIRPORTS
app.AIRPORTS_MAX_AGE = 10 ** 9          # never download it during the test
app.ask = lambda source, url: None      # and never ask the internet


class Reply:
    """Just enough of a requests response for the parsers."""

    def __init__(self, text):
        self.text = text
        self.status_code = 200

    def json(self):
        return json.loads(self.text)


def number(text, default=0.0):
    try:
        value = float(text)
    except ValueError:
        return default
    return value


def expect_errors(call, *args):
    try:
        call(*args)
    except EXPECTED:
        pass


def answer(check, text):
    """Setup asks again after a ValueError. Anything else would stop it."""
    try:
        check(text)
    except ValueError:
        pass


def test_one_input(data):
    if len(data) < 2:
        return
    choice, text = data[0], data[1:].decode("utf-8", "replace")
    parts = text.split("\x00")
    target = choice % 9

    if target == 0:
        sections = app.read_changes(text)
        assert isinstance(sections, list) and len(sections) <= 40
        for section in sections:
            assert isinstance(section["points"], list) and len(section["points"]) <= 12
    elif target == 1:
        expect_errors(lambda: routes.standing_data_legs(json.loads(text)))
    elif target == 2:
        AIRPORTS.write_text(parts[-1], encoding="utf-8")
        expect_errors(lambda: [app.overhead_airports(row[:2]) for row in routes.overhead_rows((parts[0] or "TST")[:8].upper(), text)])
    elif target == 3:
        expect_errors(app.live_feed_aircraft, Reply(text))
    elif target == 4:
        expect_errors(app.adsbdb_aircraft, Reply(text))
    elif target == 5:
        # Whatever a list says about the airports, the choice between the legs never fails.
        values = [number(part) for part in parts] + [0.0] * 8
        stops = [{"icao": name, "lat": values[k], "lon": values[k + 1]} for name, k in (("LOWI", 0), ("LOWW", 2))]
        try:
            legs = routes.standing_data_legs({"_airports": stops})
        except EXPECTED:
            return
        # The website passes on only finite numbers from the browser (query_float in app.py).
        lat, lon, track, altitude = (value if math.isfinite(value) else 0.0 for value in values[4:8])
        for point in ((lat, lon, track, altitude), (lat, lon, None, altitude), (lat, lon, track, None), (lat, lon, None, None)):
            routes.best_leg([{**leg, "source": "test"} for leg in legs], [point])
    elif target == 6:
        app.version_tuple(text)
        app.decoder_name({"version": text, "readsb": len(text) % 2 == 0})
    elif target == 7:
        for check in (setup.settings.tidy_name, setup.location, setup.settings.tidy_zone, setup.days, setup.yes_no):
            answer(check, text)
    else:
        setup.tidy_source(text)


def quick(seconds=20):
    """Random inputs, without Atheris."""
    chunks = [b"## 0.9.1 (1 May)\n- a\n", b'{"ac":[{"r":"X"}]}', b'{"_airports":[{}, {}]}', b"IGO174K,VOTP,VOMM,5\n",
              b"\x00", b"1.5", b"-", b"\t", b"\n", b"[]", b"null", b"\xff", b"Europe/London", b"51.5, -0.1", b"http://"]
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
    shutil.rmtree(AIRPORTS.parent, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)
