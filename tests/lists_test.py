#!/usr/bin/env python3
"""Checks how My Sky reads its two lists on GitHub, and what the page gets: python3 tests/lists_test.py

GitHub is played by a small server on this computer. All aircraft and flights are made up.
"""

import atexit
import collections
import contextlib
import gzip
import http.server
import io
import pickle
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

submit, ThreadPoolExecutor.submit = ThreadPoolExecutor.submit, lambda *_, **__: None
import app        # noqa: E402    it starts a loop in the background that never ends: not here
import lists      # noqa: E402
import settings   # noqa: E402

ThreadPoolExecutor.submit = submit

settings.AIRCRAFT_LOOKUPS = settings.ROUTE_LOOKUPS = True
AIRPORTS = "airport\tiata\tlatitude\tlongitude\tcountry\tcity\tname\nLOWI\tINN\t47.26\t11.344\tAT\tInnsbruck\tInnsbruck Airport\nLSZH\tZRH\t47.458\t8.548\tCH\tZurich\tZurich Airport\n"
FLIGHTS = "\nflight\tfrom\tto\tdays\tlast\tlisted\n" + "".join(f"TST{n}\tLOWI\tLSZH\t5\t2027-01-01\t1\n" for n in range(1, 3000))
FILES = {
    lists.AIRCRAFT + "/440.csv": "icao,registration,type\n440001,OE-AAA,A320\n440002,,C172\n440003,OE-CCC,\n44000F,OE-FFF,DV20\n",
    lists.AIRCRAFT + "/441.csv": "icao,registration,type\n441001,OE-GGG,B738\n",
    lists.ROUTES + "/TST.tsv": AIRPORTS + FLIGHTS,
    lists.AIRLINES + "/T.tsv": "airline\tiata\tname\nTSS\t\tTest Sister\nTST\tT1\tTest Airlines\n",
}


def same(found, expected, what):
    print("PASS" if found == expected else f"FAIL (found {found}, expected {expected})", what, flush=True)
    if found != expected:
        raise SystemExit(1)


def wait_for(what, seconds=10):
    """Wait until something is true that happens in the background."""
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(.01)
    return what()


# ---------- The connection ----------

asked, connections, behaviour = [], [], {"now": "answer"}


class GitHub(http.server.BaseHTTPRequestHandler):
    """Answers like GitHub, or misbehaves."""

    protocol_version = "HTTP/1.1"

    def setup(self):
        connections.append(self.request)
        super().setup()

    def do_GET(self):       # noqa: N802
        asked.append(self.path)
        now = behaviour["now"]
        if now == "silent":
            time.sleep(1.5)
        if now in ("silent", "hang up"):
            self.close_connection = True
            return
        if isinstance(now, tuple):
            status, headers, content = *now, b"no"
        elif self.path in FILES:
            status, headers, content = 200, {"Content-Encoding": "gzip"}, gzip.compress(FILES[self.path].encode())
            if now == "break off":
                self.close_connection = True
                headers["Content-Length"], content = len(content), content[:-300]
            elif now == "nonsense":
                content = content[:20] + bytes(300)
        else:
            status, headers, content = 404, {}, b"404: Not Found"
        self.send_response(status)
        for name, value in {"Content-Length": len(content), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)
        if now == "answer, then hang up":       # without a word, like after a long silence
            self.close_connection = True

    def log_message(self, *_):
        """No lines for requests."""


class Server(http.server.ThreadingHTTPServer):
    """Without lines about connections that the test breaks on purpose."""

    daemon_threads = True

    def handle_error(self, *_):
        pass


folder = Path(tempfile.mkdtemp(prefix="my-sky-lists-"))
atexit.register(shutil.rmtree, folder, True)        # leave nothing behind
for name in ("right", "false"):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                    "-keyout", folder / f"{name}.key", "-out", folder / f"{name}.crt"], check=True, capture_output=True)


def serve(name):
    """Start a server with one of the certificates. Returns its port."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(folder / f"{name}.crt", folder / f"{name}.key")
    server = Server(("127.0.0.1", 0), GitHub)
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


def whole(file):
    """Only this test reads whole files."""
    return file.read().decode()


def reading(path):
    """The text of a file, or "unavailable", and what was written to the log."""
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        try:
            text = lists.read(path, whole)
        except lists.Unavailable:
            text = "unavailable"
    return text, log.getvalue()


def later(seconds):
    """How long GitHub is left alone, in seconds. Then the pause is over."""
    pause, lists.paused_until = lists.paused_until - time.time(), time.time() - 1
    return abs(pause - seconds) < 2


lists.HOST, lists.Connection.default_port, lists.ANSWER_TIMEOUT = "localhost", serve("right"), 1
lists.trusted = ssl.create_default_context(cafile=folder / "right.crt")
lists.trusted.minimum_version = ssl.TLSVersion.TLSv1_2
AIRCRAFT_FILE = lists.AIRCRAFT + "/440.csv"

same(reading(AIRCRAFT_FILE), (FILES[AIRCRAFT_FILE], ""), "a file is read")
same([reading(path)[0] for path in (lists.ROUTES + "/TST.tsv", lists.AIRCRAFT + "/999.csv")], [AIRPORTS + FLIGHTS, None], "a large file, and one that does not exist")
same(len(connections), 1, "all over one connection")
lists.idle[0].sock.close()
same((reading(AIRCRAFT_FILE)[1], len(connections)), ("", 2), "it broke: once more over a new one, without a word")
behaviour["now"] = "answer, then hang up"
reading(AIRCRAFT_FILE)
time.sleep(.2)
behaviour["now"] = "answer"
same((reading(AIRCRAFT_FILE), len(connections)), ((FILES[AIRCRAFT_FILE], ""), 3), "closed by GitHub meanwhile: the same")
lists.idle[0].last_used -= lists.IDLE_SECONDS + 1
same((reading(AIRCRAFT_FILE)[1], len(connections)), ("", 4), "silent for long: a new one from the start")
together = []
threads = [threading.Thread(target=lambda: together.append(lists.read(lists.ROUTES + "/TST.tsv", whole))) for _ in range(8)]
[thread.start() for thread in threads]
[thread.join() for thread in threads]
same((together, len(lists.idle) <= lists.IDLE_MAX + 1), ([AIRPORTS + FLIGHTS] * 8, True), "eight at the same time, and only a few connections stay open")

real_names, dead = socket.getaddrinfo, socket.socket()
dead.bind(("127.0.0.1", 0))                     # an address where nobody answers
socket.getaddrinfo = lambda host, *rest, **more: real_names(host, *rest, **more) if host != "localhost" else [
    (socket.AF_INET, socket.SOCK_STREAM, 6, "", address) for address in (dead.getsockname(), ("127.0.0.1", lists.Connection.default_port))]
lists.idle.clear()
lists.reached = None
same((reading(AIRCRAFT_FILE)[1], lists.reached), ("", ("127.0.0.1", lists.Connection.default_port)), "one address does not answer: the next one is taken, and remembered")
socket.getaddrinfo = real_names

for answer, pause, what in (((429, {"Retry-After": "77"}), 77, "too many requests: as long as GitHub wants"), ((429, {}), 60, "too many requests, without a time"),
                            ((403, {}), 600, "refused"), ((503, {}), 60, "GitHub has trouble")):
    behaviour["now"] = answer
    text, log = reading(AIRCRAFT_FILE)
    same((text, f"HTTP {answer[0]}" in log and log.count("\n")), ("unavailable", 1), what)
    count = len(asked)
    same((reading(AIRCRAFT_FILE), len(asked) - count, later(pause)), (("unavailable", ""), 0, True), f"and nobody asks for {pause} seconds")
    same(reading(AIRCRAFT_FILE), ("unavailable", ""), "still the same: not written down again")
    lists.paused_until = time.time() - 1
    behaviour["now"] = "answer"
    same(reading(AIRCRAFT_FILE), (FILES[AIRCRAFT_FILE], "Aircraft and routes: GitHub answers again.\n"), "it answers again")
for now, what in (("silent", "no answer in time"), ("hang up", "hung up without an answer"), ("break off", "only the first part of a file"), ("nonsense", "a broken file")):
    behaviour["now"] = now
    lists.idle.clear()
    start = time.monotonic()
    same((reading(lists.ROUTES + "/TST.tsv")[0], time.monotonic() - start < 3, later(60)), ("unavailable", True, True), what)
behaviour["now"] = "answer"
right, lists.Connection.default_port = lists.Connection.default_port, serve("false")
lists.idle.clear()
count = len(asked)
text, log = reading(AIRCRAFT_FILE)
same((text, "SSLCertVerificationError" in log or "SSLCertVerificationError" == log or not log, len(asked) - count), ("unavailable", True, 0), "a false certificate: nothing is even asked")
lists.Connection.default_port = right
lists.idle.clear()
lists.paused_until = 0

# ---------- Aircraft ----------

files = collections.Counter()


def get(path, take):
    """From here on without the network: count what is asked for."""
    files[path.rsplit("/", 1)[1]] += 1
    return (200, {}, take(io.BytesIO(FILES[path].encode()))) if path in FILES else (404, {}, None)


lists.get = get
same([lists.aircraft(code) for code in ("440001", "440002", "440003", "44000f", "440004", "999999")],
     [{"r": "OE-AAA", "t": "A320"}, {"t": "C172"}, {"r": "OE-CCC"}, {"r": "OE-FFF", "t": "DV20"}, {}, {}], "aircraft, also with gaps, the last one in a file, and unknown ones")
files.clear()
same((lists.aircraft("~440001"), dict(files)), ({}, {}), "a code that the receiver made up: nobody is asked")

files.clear()
lists.start()
sky = [{"hex": "440001"}, {"hex": "44000f"}, {"hex": "440004"}, {"hex": "441001", "t": "B77W"}, {"hex": "4b0001", "t": "A21N", "r": "HB-AAA"}, {"hex": "~440002"}, {}]


def on_the_map(aircraft):
    """What the page gets: registration and type of each aircraft."""
    copies = [dict(a) for a in aircraft]
    lists.complete(copies)
    return [(a.get("r"), a.get("t")) for a in copies]


same(on_the_map(sky)[0], (None, None), "a new aircraft: the map does not wait")
wait_for(lambda: len(lists.on_the_map) == 4)
same(on_the_map(sky), [("OE-AAA", "A320"), ("OE-FFF", "DV20"), (None, None), ("OE-GGG", "B77W"), ("HB-AAA", "A21N"), (None, None), (None, None)],
     "a moment later all are there, and what the receiver knows stays")
for _ in range(20):
    on_the_map(sky)
time.sleep(.1)
same(dict(files), {"440.csv": 1, "441.csv": 1}, "one file for all that begin alike, asked for once, and none for the others")

lists.on_the_map["440001"] = (lists.on_the_map["440001"][0], time.time() - settings.FLIGHT_OVER - 5)
on_the_map([{"hex": "440002"}])
wait_for(lambda: "440002" in lists.on_the_map and "440001" not in lists.on_the_map)
same(sorted(lists.on_the_map), ["440002", "440004", "44000f", "441001"], "an aircraft that left is forgotten")

busy = [{"hex": f"{n * 7919 % 0xffffff:06x}"} for n in range(300)]
files.clear()
start = time.monotonic()
on_the_map(busy)
wait_for(lambda: all(a["hex"] in lists.on_the_map for a in busy))
same((max(files.values()), len(files) == len({a["hex"][:3] for a in busy})), (1, True), f"300 aircraft at once: {len(files)} files")
start = time.monotonic()
on_the_map(busy)
same(time.monotonic() - start < .1, True, "and the map does not wait for them")

lists.get = lambda *_: (_ for _ in ()).throw(TimeoutError())
with contextlib.redirect_stdout(io.StringIO()):
    on_the_map([{"hex": "440003"}])
    time.sleep(.2)
same("440003" in lists.on_the_map, False, "GitHub is away: not remembered as unknown")
lists.get, lists.paused_until = get, 0
on_the_map([{"hex": "440003"}])
wait_for(lambda: "440003" in lists.on_the_map)
same(on_the_map([{"hex": "440003"}]), [("OE-CCC", None)], "and found once it is back")

# ---------- Routes ----------

files.clear()
same([(leg["start"]["icao"], leg["end"]["city"]) for leg in lists.legs("TST12")], [("LOWI", "Zurich")], "the leg of a flight")
lists.legs("TST12")
same(dict(files), {"TST.tsv": 1}, "an open card asks again, and that needs no file")
same(len(pickle.dumps(vars(lists)["opened"])) < 1000 < len(FILES[lists.ROUTES + "/TST.tsv"]), True, "only the lines of this flight stay in memory, not the file")
large = gzip.compress((AIRPORTS + "\nflight\tfrom\tto\tdays\tlast\tlisted\n" + "".join(f"TST{n}\tLOWI\tLSZH\t5\t2027-01-01\t1\n" for n in range(40000))).encode())
tracemalloc.start()
legs = lists.routes.legs_of("TST39999", gzip.open(io.BytesIO(large)))
most = tracemalloc.get_traced_memory()[1] // 1024
tracemalloc.stop()
same((len(legs), most < 400), (1, True), f"even a file of 1.4 MB is never in memory as a whole: {most} KB at most")
for number in range(100, 190):
    lists.legs(f"TST{number}")
same((len(lists.opened), "TST12" in lists.opened, "TST189" in lists.opened), (lists.OPENED_MAX, False, True), "only the last flights are remembered")
lists.opened["TST189"] = (time.time() - 1, lists.opened["TST189"][1])
files.clear()
lists.legs("TST189")
same(dict(files), {"TST.tsv": 1}, "and after half a day they are read again")
files.clear()
same([lists.legs(name) for name in ("", "TST", "OEABC", "N123AB", "TST12345678")] + [dict(files)], [[]] * 5 + [{}], "no airline flight: nobody is asked")
same(lists.airline_names(["TST", "TSS", "TXX"]), {"TST": "Test Airlines", "TSS": "Test Sister", "TXX": None}, "names of airlines")

# ---------- What the page gets ----------

app.DB_FILE = folder / "flights.db"
now = time.time()
conn = sqlite3.connect(app.DB_FILE)
conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
for number, callsign, ended in ((1, "TST12", 3600), (2, "TST13", settings.HISTORY_DAYS * 86400 + 60), (3, None, 3600)):
    conn.execute("INSERT INTO flight_sessions (id, icao, callsign, first_seen, last_seen) VALUES (?, '440001', ?, ?, ?)", (number, callsign, now - ended - 900, now - ended))
    conn.executemany("INSERT INTO positions (timestamp, icao, latitude, longitude, heading_deg, altitude_ft) VALUES (?, '440001', ?, ?, 275, ?)",
                     [(now - ended - 900, 47.27, 11.2, 4000), (now - ended, 47.38, 9.9, 24000)])
conn.commit()
conn.close()
browser = app.app.test_client()
NOTHING = {"origin": None, "destination": None, "route_certain": None}


def details(question):
    """The answer about an aircraft: the route in short, whatever else it says, and which files were asked for."""
    files.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        answer = browser.get("/api/aircraft-details?" + question)
    data = answer.get_json()
    if data.get("origin"):
        data = {**data, "origin": data["origin"]["iata"], "destination": data["destination"]["iata"]}
    return answer.status_code, data, sorted(files)


settings.HAS_LOCATION, settings.LATITUDE, settings.LONGITUDE = True, 47.3, 11.4
settings.HISTORY, settings.HISTORY_SINCE = True, 0
lists.opened.clear()
FLOWN, HERE = {"origin": "INN", "destination": "ZRH", "route_certain": 2}, "&lat=47.38&lon=9.9&track=275&alt=24000"
same(details("session_id=1"), (200, {"r": "OE-AAA", "t": "A320", **FLOWN}, ["440.csv", "TST.tsv"]), "a past flight: registration, type and route")
same(details("session_id=3"), (200, {"r": "OE-AAA", "t": "A320", **NOTHING}, ["440.csv"]), "one without a flight number")
same([details("session_id=" + name)[::2] for name in ("2", "9", "abc", "")], [(404, [])] * 4, "a flight that is too old, and some that never were")
settings.HISTORY = False
same(details("session_id=1")[::2], (404, []), "the history is off: nothing about past flights")
settings.HISTORY = True
app.known_callsigns["440001"] = ("TST14", now)
same(details("icao=440001" + HERE), (200, FLOWN, ["TST.tsv"]), "an aircraft on the map: its route")
same(details("icao=440001&callsign=TST15" + HERE), (200, FLOWN, []), "the flight number comes from the receiver, not from the page")
same(details("icao=440009&callsign=TST16" + HERE), (200, NOTHING, []), "so nobody can ask for a flight that was not received")
same(details("icao=440001&lat=nan&lon=x"), (200, NOTHING, []), "without a position there is no route")
FILES[lists.ROUTES + "/TSS.tsv"] = (AIRPORTS + FLIGHTS).replace("TST", "TSS").replace("47.26", "nowhere")
app.known_callsigns["440001"] = ("TSS1", now)
same(details("icao=440001" + HERE), (200, NOTHING, ["TSS.tsv"]), "a broken line in the list: no route, and no error")
lists.get = lambda *_: (_ for _ in ()).throw(TimeoutError())
app.known_callsigns["440001"] = ("TST18", now)
same((details("session_id=1")[:2], details("icao=440001" + HERE)[:2]), ((200, FLOWN), (200, NOTHING)), "GitHub is away: a route that is remembered stays, others are missing, and there is no error")
lists.get, lists.paused_until = get, 0
files.clear()
same([(lambda reply: (reply.status_code, reply.get_json().get("name")))(browser.get("/api/airlines/" + code)) for code in ("TST", "TST", "XYZ")] + [dict(files)],
     [(200, "Test Airlines"), (200, "Test Airlines"), (404, None), {"T.tsv": 1}], "names of airlines, only of those that were received")
app.read_local_aircraft = lambda: [{"hex": "44000F", "flight": "tst17 "}]
browser.get("/api/live")
wait_for(lambda: "44000f" in lists.on_the_map)
same([(a["callsign"], a["r"], a["t"]) for a in browser.get("/api/live").get_json()], [("TST17", "OE-FFF", "DV20")], "the live map: flight number, registration and type")

# ---------- Switched off ----------

settings.AIRCRAFT_LOOKUPS = settings.ROUTE_LOOKUPS = False
lists.follow_settings()
files.clear()
same((on_the_map(sky)[0], lists.aircraft("440001"), lists.legs("TST12")), ((None, None), {}, []), "switched off: nothing is shown")
time.sleep(.1)
same((dict(files), lists.on_the_map, lists.opened), ({}, {}, {}), "nobody is asked, and nothing is remembered")
print("All checks passed.")
