"""Our own two lists on GitHub: the type of each aircraft, and which flight goes where.

Both are cut into small files. My Sky reads the one it needs from the network piece by piece and takes a few
lines out of it. No file is kept, and none is ever in memory as a whole. What is in them and where it comes from:
https://github.com/darshan64-bit/my-sky-aircraft and https://github.com/darshan64-bit/my-sky-routes
"""

import gzip
import http.client
import queue
import re
import socket
import ssl
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import routes
import settings

HOST = "raw.githubusercontent.com"
AIRCRAFT = "/darshan64-bit/my-sky-aircraft/main/aircraft"       # one file for the first three characters of the codes
ROUTES = "/darshan64-bit/my-sky-routes/data/routes"             # one file for each airline
AIRLINES = "/darshan64-bit/my-sky-routes/data/airlines"         # their names, one file for each first letter

CONNECT_TIMEOUT = 1.5           # seconds, for each address of GitHub
ANSWER_TIMEOUT = 4
# How long GitHub is left alone after it refuses, and after a failure or "too many requests" without a waiting time.
REFUSED_PAUSE = 10 * 60
FAILED_PAUSE = 60


TROUBLE = (OSError, http.client.HTTPException, EOFError, zlib.error)    # what can go wrong on the way


class Unavailable(Exception):
    """GitHub cannot be asked right now."""


def safe():
    """How connections are made: the certificate and the name must be right, and nothing is older than TLS 1.2."""
    rules = ssl.create_default_context()
    rules.minimum_version = ssl.TLSVersion.TLSv1_2
    return rules


trusted = safe()
reached = None      # the address that answered last


class Connection(http.client.HTTPConnection):
    """A connection to GitHub. From some homes not all of its addresses can be reached, so the last good one comes first."""

    default_port = http.client.HTTPS_PORT
    last_used = 0.0

    def connect(self):
        """Take the first address that answers. IPv4 goes first: where IPv6 is broken, each address costs a wait."""
        global reached
        found = [address[:2] for *_, address in socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)]
        for address in sorted(found, key=lambda address: (address != reached, ":" in address[0])):
            try:
                plain = socket.create_connection(address, CONNECT_TIMEOUT)
                plain.settimeout(ANSWER_TIMEOUT)
                self.sock = trusted.wrap_socket(plain, server_hostname=self.host)
                reached = address
                return
            except OSError as error:
                problem = error
        reached = None
        raise problem


idle = []                                   # open connections for the next requests
IDLE_MAX = 3
IDLE_SECONDS = 120


def get(path, take):
    """Request a file. Returns the status, the headers, and what take finds while it reads the file."""
    try:
        connection = idle.pop()
    except IndexError:
        connection = Connection(HOST)
    if time.monotonic() - connection.last_used > IDLE_SECONDS:
        connection.close()
    while True:
        new = connection.sock is None
        try:
            connection.request("GET", path, headers={**settings.AGENT, "Accept-Encoding": "gzip"})
            answer = connection.getresponse()
            found = None
            if answer.status == 200:
                found = take(gzip.open(answer) if answer.headers.get("Content-Encoding") == "gzip" else answer)
            answer.read()                   # to its end, or the connection is of no more use
            break
        except TROUBLE:
            connection.close()
            if new:
                raise
            # GitHub closes a connection that was silent for long: once more, over a new one.
    connection.last_used = time.monotonic()
    if len(idle) < IDLE_MAX:
        idle.append(connection)
    else:
        connection.close()
    return answer.status, answer.headers, found


paused_until = 0
pause_lock = threading.Lock()


def read(path, take):
    """What take finds in a file, None when there is no such file. After a failure GitHub is left alone for a while."""
    global paused_until
    if time.time() < paused_until:
        raise Unavailable
    pause = FAILED_PAUSE
    try:
        status, headers, found = get(path, take)
        if status in (200, 404):
            with pause_lock:
                if paused_until:
                    paused_until = 0
                    print("Aircraft and routes: GitHub answers again.", flush=True)
            return found
        reason = f"HTTP {status}"
        wait = headers.get("Retry-After", "")
        if wait.isdigit():
            pause = min(max(int(wait), 1), 24 * 60 * 60)
        elif status != 429 and status < 500:
            pause = REFUSED_PAUSE           # refused; a server error is only waited out
    except TROUBLE as error:
        reason = type(error).__name__
    with pause_lock:
        if not paused_until:                # written down once, however long it lasts
            print(f"Aircraft and routes: no answer from GitHub ({reason}). Asking again after {pause} seconds.", flush=True)
        paused_until = time.time() + pause
    raise Unavailable


# ---------- Aircraft ----------

CODE = re.compile("[0-9a-f]{6}")            # others, like ~2ab123, are made up by the receiver
# Registration and type of the aircraft on the map: code -> (what the list says, when the map last had it).
on_the_map = {}
new_ones = queue.Queue(maxsize=1)


def aircraft_in(file, codes):
    """Registration ("r") and type ("t") of each of these aircraft, as far as the file has them."""
    found = {icao: {} for icao in codes}
    for block in routes.blocks(file):
        for icao, *values in routes.rows(block, [icao.upper() for icao in codes], ","):
            found[icao.lower()] = {name: value for name, value in zip("rt", values) if value}
    return found


def look_up_aircraft(codes):
    """The same, straight from GitHub. The codes begin alike, so they are all in one file."""
    path = f"{AIRCRAFT}/{codes[0][:3].upper()}.csv"
    return read(path, lambda file: aircraft_in(file, codes)) or {icao: {} for icao in codes}


def aircraft(icao):
    """Registration and type of one aircraft, for a past flight."""
    if not settings.AIRCRAFT_LOOKUPS or not CODE.fullmatch(icao):
        return {}
    return look_up_aircraft([icao])[icao]


def complete(live):
    """Give the aircraft on the map their registration and type, where the receiver does not know them.

    New ones get them a moment later: they are looked up in the background, see look_up_new.
    """
    if not settings.AIRCRAFT_LOOKUPS:
        return
    now, unknown = time.time(), []
    for a in live:
        icao = (a.get("hex") or "").strip().lower()
        if (a.get("t") and a.get("r")) or not CODE.fullmatch(icao):
            continue
        found, _ = on_the_map.get(icao, (None, 0))
        if found is None:
            unknown.append(icao)
            continue
        on_the_map[icao] = (found, now)
        for name, value in found.items():
            a[name] = a.get(name) or value
    if unknown:
        try:
            new_ones.put_nowait(unknown)
        except queue.Full:
            pass                            # still busy with others: these come again with the next round


def look_up_group(codes):
    """Look up new aircraft whose codes begin alike."""
    if not settings.AIRCRAFT_LOOKUPS:
        return
    try:
        found = look_up_aircraft(codes)
    except Unavailable:
        return                              # asked again while they are on the map
    for icao, known in found.items():
        on_the_map[icao] = (known, time.time())


def look_up_new():
    """Look up new aircraft on the map, the largest groups first, and forget those that left."""
    with ThreadPoolExecutor(max_workers=3) as three:        # under a busy sky it begins with more than a hundred files
        while True:
            groups = {}
            for icao in new_ones.get():
                if icao not in on_the_map:
                    groups.setdefault(icao[:3], []).append(icao)
            try:
                list(three.map(look_up_group, sorted(groups.values(), key=len, reverse=True)))
            except Exception as error:      # this must never end
                print(f"Aircraft lookups: {type(error).__name__}: {error}", flush=True)
                time.sleep(5)
            for icao, (_, last) in list(on_the_map.items()):
                if time.time() - last > settings.FLIGHT_OVER:
                    on_the_map.pop(icao, None)


# ---------- Routes ----------

AIRLINE_FLIGHT = re.compile(r"[A-Z]{3}[0-9][A-Z0-9]{0,4}")
# The few legs of the flights that somebody opened last: flight -> (until, legs). An open card asks again and again.
opened = {}
OPENED_MAX = 50
OPENED_TTL = 12 * 60 * 60


def legs(flight):
    """All legs that the list has for a flight like AUA4AB. routes.py finds the right one."""
    if not settings.ROUTE_LOOKUPS or not AIRLINE_FLIGHT.fullmatch(flight):
        return []
    until, found = opened.pop(flight, (0, None))
    if time.time() >= until:
        found = read(f"{ROUTES}/{flight[:3]}.tsv", lambda file: routes.legs_of(flight, file)) or []
        until = time.time() + OPENED_TTL
    opened[flight] = (until, found)         # the last one used stays longest
    for old in list(opened)[:-OPENED_MAX]:
        opened.pop(old, None)
    return found


def airline_names(codes):
    """The names of airlines that begin with the same letter, None for those that the list does not have."""
    def take(file):
        return {row[0]: row[2] for block in routes.blocks(file) for row in routes.rows(block, codes) if len(row) > 2}

    return {**dict.fromkeys(codes), **(read(f"{AIRLINES}/{codes[0][0]}.tsv", take) or {})}


def follow_settings():
    """Forget what the owner has switched off."""
    if not settings.AIRCRAFT_LOOKUPS:
        on_the_map.clear()
    if not settings.ROUTE_LOOKUPS:
        opened.clear()


def start():
    """Look up the aircraft on the map in the background, from now on."""
    threading.Thread(target=look_up_new, daemon=True).start()
