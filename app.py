#!/usr/bin/env python3
"""ADS-B web app: serves the page and its JSON API.

Live aircraft come from readsb, history from the collector's SQLite database.
This program only reads the database. Lookups from other websites are cached
in memory, and made only while the owner allows them, because the Pi has 512 MB of RAM and its storage is an SD card.
"""

import functools
import gzip
import hmac
import html
import json
import logging
import math
import os
import re
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, Response, jsonify, request

import keys
import places
import receiver
import records
import settings
import trends

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
app.register_blueprint(trends.api)


@app.after_request
def cache_aircraft_svgs(response):
    """Let browsers keep the aircraft icons, the fonts and the map code for a week."""
    if request.path.startswith(("/static/aircraft/", "/static/fonts/", "/static/leaflet-")) and response.status_code == 200:
        response.cache_control.public = True
        response.cache_control.max_age = 604800
        response.cache_control.no_cache = False
    return response


@app.after_request
def compress(response):
    """Send the page and its data compressed. A long aircraft list shrinks to about a sixth."""
    if (response.status_code == 200 and not response.direct_passthrough
            and response.mimetype in ("application/json", "text/html")
            and "gzip" in request.headers.get("Accept-Encoding", "")
            and "Content-Encoding" not in response.headers
            and len(response.get_data()) > 500):
        response.set_data(gzip.compress(response.get_data(), 5))
        response.headers["Content-Encoding"] = "gzip"
        response.vary.add("Accept-Encoding")
    return response


DB_FILE = settings.DB_FILE

ADSBDB_AIRLINE = "https://api.adsbdb.com/v0/airline"
ADSBLOL_HEX = "https://api.adsb.lol/v2/hex"
ADSBFI_HEX = "https://opendata.adsb.fi/api/v2/hex"
# The same, for many aircraft in one request: /icao/hex1,hex2,...
ADSBFI_ICAO = "https://opendata.adsb.fi/api/v2/icao"
ADSBDB_AIRCRAFT = "https://api.adsbdb.com/v0/aircraft"
VRS_ROUTES = "https://vrs-standing-data.adsb.lol/routes"
# Where flights really went in the last 7 days, rebuilt every night (ODbL).
OVERHEAD = "https://raw.githubusercontent.com/GumDropSoftware/overhead-routes/main"

http = requests.Session()
http.headers.update({
    # Says who is asking, with a link the services can use to reach us.
    "User-Agent": "My-Sky (+https://github.com/darshan64-bit/my-sky/blob/main/docs/CREDITS.md)"
})

# In-process cache. It prevents repeated API calls every 5 seconds.
aircraft_cache = {}
route_cache = {}
executor = ThreadPoolExecutor(max_workers=4)

# Cache lifetimes in seconds, and size limits in entries.
AIRCRAFT_CACHE_TTL = 6 * 60 * 60
AIRCRAFT_CACHE_MAX = 500
ROUTE_CACHE_TTL = 6 * 60 * 60
ROUTE_UNKNOWN_TTL = 60 * 60
ROUTE_CACHE_MAX = 500
AIRCRAFT_UNKNOWN_TTL = 60 * 60

# How long a website is left alone after it refuses, and after a failed
# connection or "too many requests" without a waiting time.
REFUSED_PAUSE = 10 * 60
FAILED_PAUSE = 60
REQUEST_TIMEOUT = 4
paused_until = {}

# At most this many requests a day to each service, from this Pi, with 20
# left as a buffer below 500. Map shapes may use all but CARD_RESERVE of them,
# so an opened card can still be answered late in a busy day.
DAILY_LIMIT = 480
CARD_RESERVE = 100
REQUESTS_FILE = settings.DATA / "requests-today.json"
# Airport list for the Overhead routes, fetched again once a week. Not part of the database.
AIRPORTS_FILE = settings.DATA / "overhead-airports.tsv"
AIRPORTS_MAX_AGE = 7 * 24 * 60 * 60
requests_lock = threading.Lock()

# Never more than one request a second to the same service (adsb.fi asks for
# this). Waiting happens here, so a burst of aircraft becomes a slow queue.
PACE_SECONDS = 1.2                  # a little over, for network delays
pace_locks = {}
last_request = {}
cards_waiting = {}                  # service -> requests for opened cards in the queue


ROUTE_SOURCES = ("adsb.lol routes", "overhead-routes")


def allowed(source):
    """False while the owner has switched this kind of lookup off."""
    return settings.ROUTE_LOOKUPS if source in ROUTE_SOURCES else settings.AIRCRAFT_LOOKUPS


def service_of(source):
    """The service behind a source: "adsb.lol routes" counts as adsb.lol."""
    return source.split()[0]


def wait_for_turn(service):
    """Hold the caller until a second has passed since the last request."""
    with requests_lock:
        lock = pace_locks.setdefault(service, threading.Lock())
    lock.acquire()
    try:
        wait = last_request.get(service, 0) + PACE_SECONDS - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        last_request[service] = time.monotonic()
    finally:
        lock.release()


def within_daily_limit(source, background=False):
    """Count one request to a service. False once today's limit is reached."""
    service = service_of(source)
    limit = DAILY_LIMIT - CARD_RESERVE if background else DAILY_LIMIT
    today = time.strftime("%Y-%m-%d")
    with requests_lock:
        try:
            counts = json.loads(REQUESTS_FILE.read_text())
        except (OSError, ValueError):
            counts = {}
        if counts.get("day") != today:
            counts = {"day": today}
        if counts.get(service, 0) >= limit:
            return False
        counts[service] = counts.get(service, 0) + 1
        if counts[service] == DAILY_LIMIT:
            print(f"{service}: {DAILY_LIMIT} requests today, the daily limit. Asking again tomorrow.", flush=True)
        try:
            REQUESTS_FILE.write_text(json.dumps(counts))
        except OSError:
            pass
        return True
COVERAGE_CACHE_TTL = 10 * 60
COVERAGE_FIRST_TTL = 45       # while a new station has no shape yet
COVERAGE_FIRST_POINTS = 5000  # with more positions than this, looking often costs too much
coverage_cache = {"time": 0.0, "data": None, "for": None}     # for: the history settings it was made with
coverage_warmup_started = False
AIRLINES_CACHE_TTL = 60
AIRLINES_CACHE_MAX = 10
airlines_cache = {}  # (start, end) of a day, or (None, None) for all days -> counts
airline_names = {}  # code -> name and country, only for airlines received

RECEIVER_LAT = settings.LATITUDE
RECEIVER_LON = settings.LONGITUDE
PUBLIC_LAT = settings.PUBLIC_LATITUDE
PUBLIC_LON = settings.PUBLIC_LONGITUDE


def db():
    """Open the database. Rows can be read by column name."""
    conn = sqlite3.connect(DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def airline_for_prefix(conn, callsign):
    """Find the airline from the first three letters of a callsign."""
    cs = (callsign or "").strip().upper()

    if len(cs) < 3:
        return None

    return conn.execute(
        "SELECT * FROM airline_metadata WHERE icao=?",
        (cs[:3],)
    ).fetchone()


def ask(source, url, background=False):
    """Request a URL. Returns the response, or None if the source is unavailable.

    A response is either 200 or 404. After a refusal or failure the source is
    paused, so the caller moves on to its backup without waiting again.
    """
    if not allowed(source) or time.time() < paused_until.get(source, 0) or not within_daily_limit(source, background):
        return None
    service = service_of(source)
    if background:
        # An opened card goes first: background lookups wait until it is done.
        while cards_waiting.get(service, 0):
            time.sleep(0.1)
        wait_for_turn(service)
    else:
        with requests_lock:
            cards_waiting[service] = cards_waiting.get(service, 0) + 1
        try:
            wait_for_turn(service)
        finally:
            with requests_lock:
                cards_waiting[service] -= 1
    if not allowed(source) or time.time() < paused_until.get(source, 0):
        return None                      # switched off or refused while this one waited

    pause = FAILED_PAUSE
    try:
        response = http.get(url, timeout=REQUEST_TIMEOUT)
        if response.status_code in (200, 404):
            return response

        reason = f"HTTP {response.status_code}"
        wait = response.headers.get("Retry-After", "")
        if wait.isdigit():
            pause = min(max(int(wait), 1), 24 * 60 * 60)
        elif response.status_code != 429 and response.status_code < 500:
            pause = REFUSED_PAUSE           # refused; a server error is only waited out
    except requests.RequestException as exc:
        reason = type(exc).__name__

    paused_until[source] = time.time() + pause
    print(f"{source}: {reason}, paused for {pause} s", flush=True)
    return None


def live_feed_aircraft(response):
    """Aircraft from an adsb.lol or adsb.fi reply, or None."""
    return (response.json().get("ac") or [None])[0]


def adsbdb_aircraft(response):
    """Aircraft from an adsbdb reply, in the field names of the live feeds.

    The long type name is left out: the page picks its icon by the ICAO code.
    """
    found = response.json()["response"]["aircraft"]
    return {
        "r": found.get("registration"),
        "t": found.get("icao_type"),
        "_manufacturer": found.get("manufacturer"),
        "ownOp": found.get("registered_owner"),
    }


# Tried in this order until one knows the aircraft.
AIRCRAFT_SOURCES = (
    ("adsb.fi", ADSBFI_HEX, live_feed_aircraft),
    ("adsb.lol", ADSBLOL_HEX, live_feed_aircraft),
    ("adsbdb.com", ADSBDB_AIRCRAFT, adsbdb_aircraft),
)

# Map shapes: aircraft on the live map whose type readsb does not know. They
# are looked up in the background, many in one adsb.fi request.
BATCH_SIZE = 50
BATCH_WAIT = 30                     # seconds an aircraft may wait for a full group
SHAPE_RETRY_TTL = 5 * 60            # a lookup that could not be made
PENDING_MAX = 2000
pending_shapes = {}                 # icao -> when it was queued, oldest first
second_chance = {}                  # icao -> whether adsb.fi answered, for adsb.lol
pending_lock = threading.Lock()


def want_shape(icao):
    """Queue an aircraft for a background type lookup."""
    if not settings.AIRCRAFT_LOOKUPS:
        return
    with pending_lock:
        if icao not in pending_shapes and len(pending_shapes) < PENDING_MAX:
            pending_shapes[icao] = time.monotonic()


def look_up_shapes():
    """Ask adsb.fi about one group of queued aircraft. Returns how many were taken.

    Aircraft it does not know go to a second, slower queue for adsb.lol, so
    that every group is sent first and most shapes appear within seconds.
    """
    with pending_lock:
        if not pending_shapes:
            return 0
        oldest = next(iter(pending_shapes.values()))
        if len(pending_shapes) < BATCH_SIZE and time.monotonic() - oldest < BATCH_WAIT:
            return 0                     # wait for more, so one request covers many
        group = list(pending_shapes)[:BATCH_SIZE]
        for icao in group:
            pending_shapes.pop(icao, None)
    group = [icao for icao in group if not fresh_in_cache(icao)]
    if not group:
        return 0

    found, answered = {}, False
    response = ask("adsb.fi", f"{ADSBFI_ICAO}/{','.join(group)}", background=True)
    if response is not None:
        try:
            if response.status_code == 200:
                for ac in response.json().get("ac") or []:
                    found[str(ac.get("hex", "")).lower()] = ac
            answered = True
        except (AttributeError, TypeError, ValueError) as exc:
            print(f"adsb.fi: unexpected reply for a group: {exc}", flush=True)

    for icao in group:
        if found.get(icao):
            remember_aircraft(icao, {**found[icao], "_source": "adsb.fi"}, AIRCRAFT_CACHE_TTL)
        else:
            # Not asked again from the map while it waits for adsb.lol.
            remember_aircraft(icao, None, SHAPE_RETRY_TTL)
            with pending_lock:
                if len(second_chance) < PENDING_MAX:
                    second_chance[icao] = answered
    return len(group)


def look_up_one_more():
    """Ask adsb.lol about one aircraft that adsb.fi did not know."""
    with pending_lock:
        if not second_chance:
            return 0
        icao = next(iter(second_chance))
        fi_answered = second_chance.pop(icao)
    cached = aircraft_cache.get(icao)
    if cached and cached["data"] and time.time() < cached["until"]:
        return 1                         # found meanwhile, for example by a card
    response = ask("adsb.lol", f"{ADSBLOL_HEX}/{icao}", background=True)
    aircraft = None
    if response is not None:
        try:
            aircraft = live_feed_aircraft(response) if response.status_code == 200 else None
        except (AttributeError, TypeError, ValueError):
            aircraft = None
    if aircraft:
        remember_aircraft(icao, {**aircraft, "_source": "adsb.lol"}, AIRCRAFT_CACHE_TTL)
    elif fi_answered and response is not None:
        remember_aircraft(icao, None, AIRCRAFT_UNKNOWN_TTL)
    return 1


def shape_worker():
    """Groups for adsb.fi first, then single aircraft for adsb.lol."""
    while True:
        try:
            if not look_up_shapes() and not look_up_one_more():
                time.sleep(1)
        except Exception as exc:          # keep going whatever happens
            print(f"shape lookups: {exc}", flush=True)
            time.sleep(5)


def fresh_in_cache(icao):
    """True while the cache still has an answer, even "unknown"."""
    cached = aircraft_cache.get(icao)
    return bool(cached) and time.time() < cached["until"]


def remember_aircraft(icao, aircraft, ttl):
    """Cache an aircraft in memory, keeping only the newest few hundred."""
    if not settings.AIRCRAFT_LOOKUPS:
        return
    for old in list(aircraft_cache)[:-AIRCRAFT_CACHE_MAX]:
        aircraft_cache.pop(old, None)
    aircraft_cache[icao] = {"until": time.time() + ttl, "data": aircraft}


def fetch_aircraft(icao, landed=False):
    """Aircraft type and registration, cached. Falls back to other websites.

    The live feeds only know aircraft in the air, so they are asked last for
    one that has landed.
    """
    icao = (icao or "").strip().lower()

    if len(icao) != 6:
        return None

    cached = aircraft_cache.get(icao)
    if cached and time.time() < cached["until"]:
        return cached["data"]

    all_answered = True
    for source, url, read in AIRCRAFT_SOURCES[::-1] if landed else AIRCRAFT_SOURCES:
        response = ask(source, f"{url}/{icao}")
        if response is None:
            all_answered = False
            continue

        try:
            aircraft = read(response) if response.status_code == 200 else None
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            print(f"aircraft {icao}: unexpected reply from {source}: {exc}", flush=True)
            continue

        if aircraft:
            aircraft = {**aircraft, "_source": source}
            remember_aircraft(icao, aircraft, AIRCRAFT_CACHE_TTL)
            return aircraft

    # Only trust "unknown" when no source was skipped.
    if all_answered:
        remember_aircraft(icao, None, AIRCRAFT_UNKNOWN_TTL)
    return None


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


def recent_direction(conn, icao):
    """Where an aircraft was heading, from its stored path of the last 15 minutes, or None."""
    newest = None
    for lat, lon in conn.execute(
            "SELECT latitude, longitude FROM positions WHERE icao=? AND timestamp>? ORDER BY timestamp DESC LIMIT 200",
            (icao, time.time() - 15 * 60)):
        newest = newest or (lat, lon)
        if distance_km(lat, lon, *newest) > 10:
            return bearing(lat, lon, *newest)
    return None


def flies_away(start, end, lat, lon, track):
    """True when an aircraft is clearly not heading for the end of this leg.

    Close to either airport any direction is normal, so nothing is concluded.
    Anywhere else aircraft fly within about 40 degrees of the straight line.
    """
    if track is None:
        return False
    if (distance_km(start["lat"], start["lon"], lat, lon) < 60
            or distance_km(lat, lon, end["lat"], end["lon"]) < 120):
        return False
    def turn(direction):
        return abs((direction - track + 180) % 360 - 180)

    return (turn(bearing(lat, lon, end["lat"], end["lon"])) > 60
            or turn(bearing(start["lat"], start["lon"], lat, lon)) > 110)


def current_leg(route, lat, lon, track=None, roughly=False):
    """Return the route as the one leg the aircraft is flying.

    Some flights have stops (Manila - Hong Kong - Addis Ababa). The leg whose
    direct line passes closest to the aircraft is used. Returns None when the
    aircraft is nowhere near any leg or flies the wrong way, which means the
    route is outdated.
    """
    airports = route["_airports"]
    if lat is None or lon is None:
        return route

    try:
        lat, lon = float(lat), float(lon)
        legs = []
        for start, end in zip(airports, airports[1:]):
            if flies_away(start, end, lat, lon, track):
                continue
            direct = distance_km(start["lat"], start["lon"], end["lat"], end["lon"])
            via = (
                distance_km(start["lat"], start["lon"], lat, lon)
                + distance_km(lat, lon, end["lat"], end["lon"])
            )
            legs.append((via - direct, direct, start, end))
    except (KeyError, TypeError, ValueError):
        return route

    if not legs:
        return None
    detour, direct, start, end = min(legs, key=lambda leg: leg[0])
    # Measured on real flights: a right route is rarely more than 20 km longer by way of the
    # aircraft, and up to 150 km on the longest flights. Some fly a wide turn: that is
    # accepted only when no source has a better route.
    if detour > (direct * 0.1 + 100 if roughly else direct * 0.02 + 60):
        return None
    return {**route, "_airports": [start, end], "_detour": detour}


def remember_routes(cs, entry):
    """Cache routes in memory, never the database. Oldest entries go first."""
    if not settings.ROUTE_LOOKUPS:
        return
    if len(route_cache) >= ROUTE_CACHE_MAX:
        for old in list(route_cache)[:ROUTE_CACHE_MAX // 5]:
            route_cache.pop(old, None)
    ttl = ROUTE_CACHE_TTL if entry["routes"] else ROUTE_UNKNOWN_TTL
    route_cache[cs] = {**entry, "until": time.time() + ttl}


def vrs_route(response):
    """Route from the standing data files published by adsb.lol."""
    found = response.json()
    if len(found["_airports"]) < 2:
        raise ValueError("incomplete route")
    return {
        "airline_code": found.get("airline_code"),
        "_airports": found["_airports"],
    }


def overhead_route(cs, response):
    """Route from an airline's file in the Overhead list, or None."""
    flight = cs[:3] + cs[3:].lstrip("0")
    rows = [line.split(",") for line in response.text.splitlines()
            if line.startswith(flight + ",")]
    if not rows:
        return None
    seen = [int(row[3]) for row in rows]
    if max(seen) == 1 and len(rows) > 1:
        return None  # a different trip each time, so no regular route
    ends = rows[seen.index(max(seen))][1:3]

    found = overhead_airports(ends)
    return {"airline_code": cs[:3], "_airports": [found[end] for end in ends]}


def overhead_airports(wanted):
    """Airports from the Overhead list, kept on disk and fetched again once a week.

    The list is about 700 KB and slow to download, so asking for it with every
    route made lookups run out of time.
    """
    fresh = AIRPORTS_FILE.exists() and time.time() - AIRPORTS_FILE.stat().st_mtime < AIRPORTS_MAX_AGE
    if not fresh:
        response = ask("overhead-routes", f"{OVERHEAD}/airports.tsv")
        if response is not None and response.status_code == 200 and response.text.count("\n") > 1000:
            spare = AIRPORTS_FILE.with_suffix(".part")
            spare.write_text(response.text)
            spare.replace(AIRPORTS_FILE)
    found = {}
    if AIRPORTS_FILE.exists():
        with AIRPORTS_FILE.open() as lines:
            for line in lines:
                a = line.rstrip("\n").split("\t")
                if len(a) > 7 and a[1] in wanted:
                    found[a[1]] = {"iata": a[0] or None, "icao": a[1], "lat": float(a[3]), "lon": float(a[4]),
                                   "name": a[5], "location": a[6], "countryiso2": a[7]}
    return found


def fetch_route(callsign, lat=None, lon=None, track=None):
    """Origin and destination for a callsign, cached in memory.

    The route files of adsb.lol may be reused freely (CC0). The Overhead list is
    asked when they do not know the flight, like IGO174K.
    """
    cs = (callsign or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{3,8}", cs):
        return None

    cached = route_cache.get(cs)
    if not cached or time.time() >= cached["until"]:
        cached = {"routes": [], "asked": []}
    for route in cached["routes"]:
        leg = current_leg(route, lat, lon, track)
        if leg:
            return leg

    sources = (
        ("adsb.lol routes", f"{VRS_ROUTES}/{cs[:2]}/{cs}.json", vrs_route),
    )
    if re.match(r"[A-Z]{3}\d", cs):
        sources += (("overhead-routes", f"{OVERHEAD}/routes/{cs[0]}/{cs[:3]}.csv",
                     functools.partial(overhead_route, cs)),)
    routes, asked, leg = list(cached["routes"]), list(cached["asked"]), None

    for source, url, read in sources:
        if source in asked:
            continue
        response = ask(source, url)
        if response is None:
            continue  # paused or failed: not remembered, so it is asked again
        try:
            route = None
            if response.status_code != 404:
                route = read(response)
            if route:
                route = {**route, "callsign": cs, "_source": source}
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            print(f"route {cs}: unexpected reply from {source}: {exc}", flush=True)
            continue

        asked.append(source)
        if route:
            routes.append(route)
            leg = current_leg(route, lat, lon, track)
            if leg:
                break

    if len(asked) > len(cached["asked"]):
        remember_routes(cs, {"routes": routes, "asked": asked})
    if leg:
        return leg
    rough = [found for found in (current_leg(route, lat, lon, track, True) for route in routes) if found]
    return min(rough, key=lambda found: found.get("_detour", 0), default=None)


def aircraft_fields(ac):
    """Turn an aircraft lookup into the fields the page uses."""
    if not ac:
        return {
            "registration": None,
            "aircraft_type": None,
            "icao_type": None,
            "manufacturer": None,
            "operator": None,
            "country": None,
            "photo_url": None,
        }

    desc = ac.get("desc")
    icao_type = (ac.get("t") or "").strip().upper() or None
    manufacturer = None

    if desc:
        known = (
            "Airbus", "Boeing", "Embraer", "Bombardier", "ATR",
            "Dassault", "Gulfstream", "Cessna", "Beechcraft",
            "Hawker", "Fokker", "McDonnell Douglas", "Lockheed",
            "Antonov", "Tupolev", "Ilyushin", "Sukhoi", "COMAC"
        )

        text = str(desc).strip()

        for name in known:
            if (
                text.lower() == name.lower()
                or text.lower().startswith(name.lower() + " ")
            ):
                manufacturer = name
                break

    # ADSB.lol's aircraft feed supplies the ICAO type code but does not
    # always include a manufacturer. Keep this local so no extra API call
    # is made just to identify the manufacturer.
    manufacturer_by_icao = {
        "A20N": "Airbus",
        "A19N": "Airbus",
        "A318": "Airbus",
        "A319": "Airbus",
        "A320": "Airbus",
        "A321": "Airbus",
        "A332": "Airbus",
        "A333": "Airbus",
        "A339": "Airbus",
        "A35K": "Airbus",
        "A359": "Airbus",
        "B737": "Boeing",
        "B738": "Boeing",
        "B739": "Boeing",
        "B38M": "Boeing",
        "B39M": "Boeing",
        "B77W": "Boeing",
        "B788": "Boeing",
        "B789": "Boeing",
        "B78X": "Boeing",
        "E170": "Embraer",
        "E175": "Embraer",
        "E190": "Embraer",
        "E195": "Embraer",
        "E290": "Embraer",
        "E295": "Embraer",
        "AT43": "ATR",
        "AT45": "ATR",
        "AT46": "ATR",
        "AT72": "ATR",
    }

    if manufacturer is None:
        manufacturer = manufacturer_by_icao.get(icao_type) or ac.get("_manufacturer")

    return {
        "registration": ac.get("r"),
        "aircraft_type": desc or icao_type,
        "icao_type": icao_type,
        "manufacturer": manufacturer,
        "operator": ac.get("ownOp") or ac.get("operator"),
        "country": ac.get("ownInfo") if isinstance(ac.get("ownInfo"), str) else None,
        "photo_url": None,
    }


def route_fields(route):
    """Turn a route lookup into origin, destination and airline."""
    if not route:
        return {
            "origin": {},
            "destination": {},
            "airline_icao": None,
        }

    airports = route.get("_airports") or []

    if len(airports) < 2:
        codes = str(route.get("_airport_codes_iata") or "").strip()
        parts = [p.strip().upper() for p in codes.split("-") if p.strip()]
        if len(parts) >= 2:
            return {
                "origin": {"iata": parts[0]},
                "destination": {"iata": parts[-1]},
                "airline_icao": (route.get("airline_code") or "").upper() or None,
            }
        return {
            "origin": {},
            "destination": {},
            "airline_icao": None,
        }

    first = airports[0]
    last = airports[-1]

    def airport(a):
        return {
            "icao": a.get("icao"),
            "iata": a.get("iata"),
            "name": a.get("name"),
            "city": a.get("location"),
            "country": a.get("countryiso2"),
            "latitude": a.get("lat"),
            "longitude": a.get("lon"),
        }

    return {
        "origin": airport(first),
        "destination": airport(last),
        "airline_icao": (
            (route.get("airline_code") or "").upper() or None
        ),
    }


def local_session_metadata(conn, icao, callsign=None, session_id=None):
    """Return the newest locally stored enrichment snapshot when available."""
    row = None

    if session_id:
        try:
            row = conn.execute(
                "SELECT * FROM flight_session_metadata WHERE session_id=? LIMIT 1",
                (int(session_id),)
            ).fetchone()
        except (ValueError, TypeError, sqlite3.Error):
            row = None

    if row is None:
        cs = (callsign or "").strip().upper()
        if cs:
            row = conn.execute(
                """
                SELECT * FROM flight_session_metadata
                WHERE lower(icao)=? AND upper(COALESCE(callsign,''))=?
                ORDER BY COALESCE(updated_at,0) DESC
                LIMIT 1
                """,
                (icao.lower(), cs)
            ).fetchone()

    if row is None:
        row = conn.execute(
            """
            SELECT * FROM flight_session_metadata
            WHERE lower(icao)=?
            ORDER BY COALESCE(updated_at,0) DESC
            LIMIT 1
            """,
            (icao.lower(),)
        ).fetchone()

    if not row:
        return None

    keys = row.keys()

    def g(name):
        return row[name] if name in keys else None

    origin = {
        "icao": g("origin_icao"), "iata": g("origin_iata"),
        "name": g("origin_name"), "city": g("origin_city"),
        "country": g("origin_country"), "latitude": g("origin_latitude"),
        "longitude": g("origin_longitude")
    }
    destination = {
        "icao": g("destination_icao"), "iata": g("destination_iata"),
        "name": g("destination_name"), "city": g("destination_city"),
        "country": g("destination_country"), "latitude": g("destination_latitude"),
        "longitude": g("destination_longitude")
    }

    if not any(v for v in origin.values()):
        origin = {}
    if not any(v for v in destination.values()):
        destination = {}

    return {
        "airline": g("airline"),
        "airline_icao": g("airline_icao"),
        "airline_iata": g("airline_iata"),
        "airline_country": g("airline_country"),
        "logo_url": g("logo_url"),
        "origin": origin,
        "destination": destination,
        "metadata_source": g("route_source") or g("aircraft_source"),
    }


def enrich_one(conn, icao, callsign, lat=None, lon=None, track=None, landed=False):
    """Look up aircraft, route and airline for one flight. landed: ask the aircraft database first."""
    cs = (callsign or "").strip().upper()
    icao = (icao or "").strip().lower()

    # Run aircraft lookup and route lookup together when both are needed.
    futures = {}

    futures["aircraft"] = executor.submit(fetch_aircraft, icao, landed)

    route_needed = (
        bool(cs)
        and lat is not None
        and lon is not None
    )

    route = None

    if route_needed:
        futures["route"] = executor.submit(
            fetch_route,
            cs,
            lat,
            lon,
            track
        )

    aircraft = None

    for name, future in futures.items():
        try:
            result = future.result(timeout=10)

            if name == "aircraft":
                aircraft = result
            elif name == "route":
                route = result

        except Exception as exc:
            print(
                f"{name} lookup error {icao}/{cs}: {exc}",
                flush=True
            )

    af = aircraft_fields(aircraft)
    rf = route_fields(route)

    airline_icao = rf["airline_icao"]

    # If route did not resolve, identify airline directly from callsign.
    airline = None

    if airline_icao:
        airline = conn.execute(
            "SELECT * FROM airline_metadata WHERE icao=?",
            (airline_icao,)
        ).fetchone()

    if airline is None:
        airline = airline_for_prefix(conn, cs)
        if airline:
            airline_icao = airline["icao"]

    return {
        **af,
        "airline": airline["name"] if airline else None,
        "airline_icao": airline_icao,
        "airline_iata": airline["iata"] if airline else None,
        "airline_country": airline["country"] if airline else None,
        "logo_url": airline["logo_url"] if airline else None,
        "origin": rf["origin"],
        "destination": rf["destination"],
        "metadata_source": ", ".join(
            x for x in (
                route.get("_source") if route else None,
                aircraft.get("_source") if aircraft else None
            ) if x
        ) or None,
    }


def session_info(conn, session_id):
    """Return a stored flight by id, or None."""
    if not session_id:
        return None

    try:
        sid = int(session_id)
    except (ValueError, TypeError):
        return None

    return conn.execute(
        """
        SELECT id, icao, callsign, first_latitude, first_longitude,
               last_latitude, last_longitude, last_seen
        FROM flight_sessions
        WHERE id=?
        """,
        (sid,)
    ).fetchone()


def read_local_aircraft():
    """Aircraft the receiver currently hears, or an empty list."""
    return receiver.aircraft()[0]


# The receiver drops a callsign that it has not heard for a while. The flight still has it:
# icao -> (callsign, when it was last known). A flight is over after settings.FLIGHT_OVER.
ASK_AGAIN = 10
known_callsigns = {}
nameless = {}                # icao -> when the database was last asked


def known_callsign(icao, callsign):
    """The callsign, or the one that this flight had before."""
    now = time.time()
    if callsign:
        known_callsigns[icao] = (callsign, now)
        nameless.pop(icao, None)
        return callsign
    earlier, when = known_callsigns.get(icao, (None, 0))
    if now - when < settings.FLIGHT_OVER:
        known_callsigns[icao] = (earlier, now)       # still in range, so still this flight
        return earlier
    if now - nameless.get(icao, 0) < ASK_AGAIN:
        return None
    # Nobody had the page open when it was heard, or the website was restarted.
    nameless[icao] = now
    for old in [key for key, asked in list(nameless.items()) if now - asked > settings.FLIGHT_OVER]:
        nameless.pop(old, None)
    for old in [key for key, (_, last) in list(known_callsigns.items()) if now - last > settings.FLIGHT_OVER]:
        known_callsigns.pop(old, None)
    try:
        conn = db()
        try:
            row = conn.execute(
                "SELECT callsign FROM flight_sessions WHERE icao=? AND last_seen>? ORDER BY last_seen DESC LIMIT 1",
                (icao, now - settings.FLIGHT_OVER)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        print(f"Callsign lookup failed: {exc}", flush=True)
        return None
    stored = (row["callsign"] or "").strip().upper() if row else ""
    if stored:
        known_callsigns[icao] = (stored, now)
    return stored or None


def get_live_aircraft():
    """Receiver data for the live map, with a tidy callsign."""
    local = read_local_aircraft()
    result = []

    for a in local:
        item = dict(a)

        icao = (a.get("hex") or "").strip().lower()
        callsign = (a.get("flight") or "").strip().upper()

        item["callsign"] = known_callsign(icao, callsign)

        # The type picks the shape on the map. Ask for it in the background
        # when readsb does not know it, and add it here once it is found.
        if not a.get("t") and len(icao) == 6:
            cached = aircraft_cache.get(icao)
            if cached and time.time() < cached["until"]:
                known = cached["data"] or {}
                if known.get("t"):
                    item["t"] = known["t"]
            else:
                want_shape(icao)

        result.append(item)

    return result


# ---------- The page ----------

def for_script(value):
    """A value as JavaScript that cannot end the script it stands in."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def problems():
    """What the owner still has to fix. The page shows these at the top."""
    found = []
    if not receiver.fresh():
        found.append(settings.NO_READSB)
    return found


UPDATE_FILE = settings.DATA / "update-check.json"     # kept, so a restart does not ask again
update_check = settings.read_json(UPDATE_FILE, {})
update_lock = threading.Lock()


def version_tuple(text):
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        return ()


def read_changes(text):
    """The sections of CHANGES.md: version, date and the points under it."""
    sections = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        title, _, body = block.partition("\n")
        numbers = re.findall(r"\d+\.\d+\.\d+", title)
        if not numbers:
            continue
        date = re.search(r"\(([^)]+)\)", title)
        points = [re.sub(r"\s+", " ", point).strip()
                  for point in re.split(r"^- ", body, flags=re.M)[1:]]
        sections.append({"title": title.split(" (")[0].strip(), "last": numbers[-1],
                         "date": date.group(1) if date else "", "points": points[:12]})
    return sections[:40]


def newest_release():
    """The newest version and its list of changes, asked at most once a day."""
    with update_lock:
        now = time.time()
        if now < update_check.get("until", 0):
            return update_check
        newest, changes = "", []
        try:
            reply = requests.head(settings.LATEST_RELEASE, headers=settings.AGENT,
                                  timeout=10, allow_redirects=False)
            tag = reply.headers.get("Location", "").rpartition("/tag/v")[2]
            newest = tag if re.fullmatch(r"\d+(\.\d+)+", tag) else ""
            if newest and version_tuple(newest) > version_tuple(settings.VERSION):
                # Only when there is something new: the list as it was at that release.
                reply = requests.get(settings.CHANGES_FILE.format(version=newest),
                                     headers=settings.AGENT, timeout=10)
                if reply.ok and len(reply.content) < 200_000:
                    changes = read_changes(reply.text)
        except requests.RequestException:
            pass
        update_check.clear()
        update_check.update(until=now + 86400, newest=newest, changes=changes)
        try:
            settings.save(UPDATE_FILE, update_check)
        except OSError:
            pass
        return update_check


@app.route("/api/update")
def update():
    """Whether a newer version of My Sky is out, and what changed since this one."""
    have = settings.VERSION
    if not version_tuple(have):
        return jsonify(installed=have, newer=False)
    found = newest_release()
    newest = found.get("newest", "")
    newer = bool(newest) and version_tuple(newest) > version_tuple(have)
    changes = [c for c in found.get("changes", [])
               if version_tuple(have) < version_tuple(c["last"]) <= version_tuple(newest)] if newer else []
    return jsonify(installed=have, newest=newest, newer=newer, command=settings.RUN_UPDATE,
                   changes=changes, page=settings.LATEST_RELEASE)


def page_decoder():
    """Short decoder name for the About page, guessed from the folder when it is quiet."""
    about = receiver.read("receiver.json")
    if about:
        return decoder_name(about).split(" by ")[0]
    return "dump1090-fa" if "dump1090" in settings.SOURCE else "readsb"


@functools.lru_cache(maxsize=1)
def page():
    """The page with the owner's settings filled in."""
    text = (settings.FOLDER / "page.html").read_text(encoding="utf-8")
    days_text = "1 day" if settings.KEEP_DAYS == 1 else f"{settings.KEEP_DAYS} days"
    for name, value in {
        "NAME": html.escape(settings.STATION_NAME),
        "NAME_SCRIPT": for_script(settings.STATION_NAME),
        "LATITUDE": for_script(PUBLIC_LAT),
        "LONGITUDE": for_script(PUBLIC_LON),
        "TIME_ZONE": for_script(settings.TIME_ZONE.key),
        "MAP_KEY": for_script(settings.MAP_KEY),
        "WEATHER_KEY": for_script(settings.WEATHER_KEY),
        "PLACES": for_script(settings.read_json(settings.PLACES_FILE, []) if settings.PLACE_NAMES else []),
        "AIRLINES": for_script(settings.read_json(settings.FOLDER / "airlines.json", {})),
        "ICONS": for_script(settings.read_json(settings.FOLDER / "aircraft-icons.json", {})),
        "NAMES": for_script(settings.read_json(settings.FOLDER / "aircraft-names.json", {})),
        "DAYS_TEXT": days_text,
        "DAYS": str(settings.KEEP_DAYS),
        "HISTORY": for_script(settings.HISTORY),
        "KEEPS": days_text if settings.HISTORY else "no past flights",
        "LOOKUPS": for_script(settings.AIRCRAFT_LOOKUPS),
        "ROUTES": for_script(settings.ROUTE_LOOKUPS),
        "HISTORY_BIG": f"{settings.KEEP_DAYS} <small>{'day' if settings.KEEP_DAYS == 1 else 'days'}</small>" if settings.HISTORY else "Off",
        "HISTORY_TEXT": (
            f"Separately, positions are saved every 5 seconds to keep {days_text} of history. Older flights are deleted."
            if settings.HISTORY else
            "The history is switched off. Only the path of an aircraft in range is saved, and deleted "
            "about 15 minutes after its last signal."),
        "CODE_COMMAND": html.escape(f"{settings.RUN_SETUP} code"),
        "SETUP_COMMAND": html.escape(settings.RUN_SETUP),
        "DECODER": html.escape(page_decoder()),
        "VERSION": html.escape(settings.VERSION or ""),
        "MAP_CREDIT": ' &copy; <a href="https://carto.com/attribution" target="_blank" rel="noopener">CARTO</a>' if settings.MAP_KEY else "",
    }.items():
        text = text.replace(f"@@{name}@@", value)
    return text


@app.before_request
def stop_when_not_ready():
    """Without a location there is nothing to show."""
    if settings.refresh():
        forget_old_settings()
    if settings.HAS_LOCATION:
        return None
    message = settings.NO_LOCATION
    if request.path.startswith("/api/"):
        return jsonify({"error": message}), 503
    help_text = (
        f"<p>Open a terminal on the Pi{'' if settings.PACKAGED else ', go to the folder of this program'} and run:</p>"
        f"<pre>{settings.RUN_SETUP}</pre>"
    )
    return (
        "<!DOCTYPE html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width'><title>Setup needed</title>"
        "<body style='font:18px system-ui;max-width:34em;margin:15vh auto;padding:0 20px'>"
        f"<h1>{html.escape(message)}</h1>{help_text}"
    ), 503


@app.route("/")
def index():
    """The page itself. It loads its data from the API routes below."""
    return Response(page(), mimetype="text/html")


@app.route("/api/problems")
def show_problems():
    """Messages for the top of the page."""
    return jsonify(problems())


@app.route("/api/live")
def live():
    """Aircraft in range now. The page polls this every few seconds."""
    return jsonify(get_live_aircraft())


@app.route("/api/aircraft-details")
def aircraft_details():
    """Type, airline and route for one aircraft.

    fast=1 skips the route lookup and answers quickly.
    """
    icao = request.args.get("icao", "").strip().lower()
    callsign = request.args.get("callsign", "").strip().upper()
    session_id = request.args.get("session_id")

    def query_float(name):
        value = request.args.get(name)
        if value in (None, ""):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    query_lat = query_float("lat")
    query_lon = query_float("lon")

    if len(icao) != 6 or any(
        c not in "0123456789abcdef" for c in icao
    ):
        return jsonify({"error": "Invalid ICAO"}), 400

    conn = db()

    if request.args.get("fast") == "1":
        try:
            metadata = local_session_metadata(conn, icao, callsign, session_id) or {}
            aircraft = None
            try:
                future = executor.submit(fetch_aircraft, icao, request.args.get("past") == "1")
                aircraft = future.result(timeout=2.5)
            except Exception:
                # Return local metadata immediately if the external aircraft
                # lookup is slow. The cache may still be populated by the
                # background request for the next click/hover.
                aircraft = aircraft_cache.get(icao, {}).get("data")
            af = aircraft_fields(aircraft)

            airline = None
            airline_icao = metadata.get("airline_icao")
            if airline_icao:
                airline = conn.execute(
                    "SELECT * FROM airline_metadata WHERE icao=?",
                    (str(airline_icao).upper(),)
                ).fetchone()
            if airline is None:
                airline = airline_for_prefix(conn, callsign)
                if airline:
                    airline_icao = airline["icao"]

            result = {
                **af,
                "airline": (
                    metadata.get("airline")
                    or (airline["name"] if airline else None)
                ),
                "airline_icao": airline_icao,
                "airline_iata": (
                    metadata.get("airline_iata")
                    or (airline["iata"] if airline else None)
                ),
                "airline_country": (
                    metadata.get("airline_country")
                    or (airline["country"] if airline else None)
                ),
                "logo_url": (
                    metadata.get("logo_url")
                    or (airline["logo_url"] if airline else None)
                ),
                "origin": metadata.get("origin") or {},
                "destination": metadata.get("destination") or {},
                "metadata_source": "local" if metadata else (aircraft or {}).get("_source"),
                "hex": icao,
                "callsign": callsign or None,
            }
            return jsonify(result)
        finally:
            conn.close()

    try:
        session = session_info(conn, session_id)

        # HISTORY uses the exact session position. LIVE hover can supply the
        # receiver's current position directly, so route lookup does not depend
        # on a database session existing.
        lat = query_lat
        if lat is None and session:
            lat = session["last_latitude"]
        lon = query_lon
        if lon is None and session:
            lon = session["last_longitude"]

        # A past flight's direction: from where it was first seen to where it was last seen.
        track = query_float("track")
        if track is None and session:
            path = [session[name] for name in (
                "first_latitude", "first_longitude", "last_latitude", "last_longitude")]
            if None not in path and distance_km(*path) > 30:
                track = bearing(*path)
        if track is None and not session:
            track = recent_direction(conn, icao)       # the receiver no longer has the heading

        if not callsign and session:
            callsign = (session["callsign"] or "").strip().upper()

        # A flight in History that has ended: the live feeds no longer know the aircraft.
        landed = request.args.get("past") == "1" or bool(
            session and session["last_seen"] and time.time() - session["last_seen"] > 120)
        data = enrich_one(
            conn,
            icao,
            callsign,
            lat,
            lon,
            track,
            landed
        )

        local_meta = local_session_metadata(conn, icao, callsign, session_id)
        if local_meta:
            for key in ("airline", "airline_icao", "airline_iata", "airline_country", "logo_url"):
                if not data.get(key) and local_meta.get(key):
                    data[key] = local_meta[key]
            if not data.get("origin") and local_meta.get("origin"):
                data["origin"] = local_meta["origin"]
            if not data.get("destination") and local_meta.get("destination"):
                data["destination"] = local_meta["destination"]

        data["hex"] = icao
        data["callsign"] = callsign or None
        data["session_id"] = (
            int(session["id"]) if session else None
        )

        return jsonify(data)

    finally:
        conn.close()


HISTORY_OFF = "The history is switched off."


def oldest_shown():
    """The start of the days that are kept."""
    return settings.oldest_flight(time.time())


@app.route("/api/history")
def history():
    """Stored positions, for one flight or filtered by aircraft or callsign."""
    if not settings.HISTORY:
        return jsonify({"error": HISTORY_OFF}), 404
    icao = request.args.get("icao")
    callsign = request.args.get("callsign")
    session_id = request.args.get("session_id")

    try:
        limit = max(
            1,
            min(int(request.args.get("limit", 1000)), 10000)
        )
    except ValueError:
        limit = 1000

    conn = db()

    try:
        if session_id:
            try:
                sid = int(session_id)
            except ValueError:
                return jsonify({"error": "Invalid session_id"}), 400

            session = conn.execute(
                """
                SELECT icao, first_seen, last_seen
                FROM flight_sessions
                WHERE id=? AND last_seen >= ?
                """,
                (sid, oldest_shown())
            ).fetchone()

            if not session:
                return jsonify([])

            rows = conn.execute(
                """
                SELECT timestamp, icao, callsign, latitude, longitude,
                       altitude_ft, speed_kt, heading_deg,
                       vertical_rate_fpm, rssi, distance_nm, squawk
                FROM positions
                WHERE icao=?
                  AND timestamp BETWEEN ? AND ?
                ORDER BY timestamp ASC
                LIMIT ?
                """,
                (
                    session["icao"],
                    session["first_seen"],
                    session["last_seen"],
                    limit
                )
            ).fetchall()

        else:
            query = """
                SELECT timestamp, icao, callsign, latitude, longitude,
                       altitude_ft, speed_kt, heading_deg,
                       vertical_rate_fpm, rssi, distance_nm, squawk
                FROM positions
                WHERE timestamp >= ?
            """

            params = [oldest_shown()]

            if icao:
                query += " AND icao=?"
                params.append(icao.lower())

            if callsign:
                query += " AND callsign=?"
                params.append(callsign.upper())

            query += " ORDER BY timestamp ASC LIMIT ?"
            params.append(limit)

            rows = conn.execute(query, params).fetchall()

        return jsonify([dict(r) for r in rows])

    finally:
        conn.close()


@app.route("/api/history/session/<int:session_id>")
def history_session(session_id):
    """All stored positions of one flight, for the replay."""
    if not settings.HISTORY:
        return jsonify({"error": HISTORY_OFF}), 404
    conn = db()

    try:
        session = conn.execute(
            """
            SELECT id, icao, callsign, first_seen, last_seen
            FROM flight_sessions
            WHERE id=? AND last_seen >= ?
            """,
            (session_id, oldest_shown())
        ).fetchone()

        if not session:
            return jsonify([])

        rows = conn.execute(
            """
            SELECT timestamp, icao, callsign, latitude, longitude,
                   altitude_ft, speed_kt, heading_deg,
                   vertical_rate_fpm, rssi, distance_nm, squawk
            FROM positions
            WHERE icao=?
              AND timestamp BETWEEN ? AND ?
            ORDER BY timestamp ASC
            LIMIT 10000
            """,
            (
                session["icao"],
                session["first_seen"],
                session["last_seen"]
            )
        ).fetchall()

        return jsonify([dict(r) for r in rows])

    finally:
        conn.close()


@app.route("/api/track/<icao>")
def live_track(icao):
    """Path of the flight in progress: one indexed read when a plane is clicked.

    The browser then extends the path from the live feed, so this is never polled.
    """
    icao = icao.strip().lower()
    if not re.fullmatch(r"~?[0-9a-f]{6}", icao):
        return jsonify([]), 400

    conn = db()
    try:
        session = conn.execute(
            """
            SELECT first_seen, last_seen
            FROM flight_sessions
            WHERE icao=?
            ORDER BY first_seen DESC
            LIMIT 1
            """,
            (icao,)
        ).fetchone()

        if not session or time.time() - session["last_seen"] > 15 * 60:
            return jsonify([])

        points = []
        for ts, lat, lon, alt in conn.execute(
            """
            SELECT timestamp, latitude, longitude, altitude_ft
            FROM positions
            WHERE icao=? AND timestamp>=?
            ORDER BY timestamp ASC
            LIMIT 3000
            """,
            (icao, session["first_seen"])
        ):
            point = [round(ts), round(lat, 4), round(lon, 4), alt]
            if not points or points[-1][1:3] != point[1:3]:
                points.append(point)
    finally:
        conn.close()

    # At most about 250 points, always keeping the newest.
    step = len(points) // 250 + 1
    return jsonify(points[::-1][::step][::-1])


def airlines_received(start=None, end=None):
    """Flights per airline code, for one day or the whole history.

    Counted again after a minute at the earliest, so new flights show up quickly. Uses the same rule as the
    History table: a flight belongs to the day it was last seen.
    """
    now = time.time()
    cached = airlines_cache.get((start, end))
    if cached and now < cached["until"]:
        return cached["data"]

    conn = db()
    try:
        rows = conn.execute(
            """
            SELECT SUBSTR(callsign, 1, 3) AS code, COUNT(*) AS flights
            FROM flight_sessions
            WHERE callsign GLOB '[A-Z][A-Z][A-Z][0-9]*'
              AND last_seen >= ? AND last_seen < ?
            GROUP BY code
            """,
            (max(oldest_shown(), start or 0), now + 60 if end is None else end)
        ).fetchall()
    finally:
        conn.close()

    for old in list(airlines_cache)[:-AIRLINES_CACHE_MAX]:
        airlines_cache.pop(old, None)
    data = {row["code"]: row["flights"] for row in rows}
    airlines_cache[(start, end)] = {"until": now + AIRLINES_CACHE_TTL, "data": data}
    return data


@app.route("/api/airlines")
def airlines():
    """Airlines for the History filter: code and number of flights."""
    if not settings.HISTORY:
        return jsonify({"error": HISTORY_OFF}), 404
    start = request.args.get("date_start", type=int)
    end = request.args.get("date_end", type=int)
    if start is None or end is None:
        start = end = None
    return jsonify(airlines_received(start, end))


@app.route("/api/airlines/<code>")
def airline_name(code):
    """Name of a received airline that the page does not know yet."""
    if not settings.AIRCRAFT_LOOKUPS:
        return jsonify({})
    if code not in airlines_received():
        return jsonify({"error": "Not received"}), 404
    if code not in airline_names:
        response = ask("adsbdb.com", f"{ADSBDB_AIRLINE}/{code}")
        if response is None:
            return jsonify({})  # asked again next time
        try:
            found = response.json()["response"][0] if response.status_code == 200 else {}
            airline_names[code] = {"name": found.get("name")}
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            airline_names[code] = {}
    return jsonify(airline_names[code])


@app.route("/api/aircraft")
def aircraft_list():
    """Flights for the History table: filtered, sorted and paged."""
    if not settings.HISTORY:
        return jsonify({"error": HISTORY_OFF}), 404
    try:
        limit = max(
            1,
            min(int(request.args.get("limit", 100)), 100)
        )
    except ValueError:
        limit = 100

    try:
        offset = max(
            0,
            int(request.args.get("offset", 0))
        )
    except ValueError:
        offset = 0

    # Optional date filter. The browser sends the start/end of the selected
    # local calendar day as Unix timestamps, so the History grid stays date-based
    # without changing the table structure.
    date_start = request.args.get("date_start", "").strip()
    date_end = request.args.get("date_end", "").strip()
    date_start_ts = None
    date_end_ts = None
    if date_start and date_end:
        try:
            start_ts = float(date_start)
            end_ts = float(date_end)
            if start_ts < end_ts:
                date_start_ts = start_ts
                date_end_ts = end_ts
        except ValueError:
            date_start_ts = None
            date_end_ts = None

    # Optional airline filter. History callsigns are stored in the form
    # ICAO airline prefix + flight number, e.g. IGO2369. The selected
    # three-letter airline ICAO code is matched against that saved prefix.
    airline_code = request.args.get("airline", "").strip().upper()
    if airline_code and not re.fullmatch(r"[A-Z0-9]{3}", airline_code):
        airline_code = ""

    sort_name = request.args.get("sort", "").strip().lower()
    sort_order = request.args.get("order", "").strip().lower()
    if sort_name == "distance" and sort_order in ("asc", "desc"):
        # Only these two fixed words ever reach the SQL text.
        direction = "ASC" if sort_order == "asc" else "DESC"
        order_sql = f"max_distance_nm {direction}, id {direction}"
    else:
        order_sql = "last_seen DESC, id DESC"

    conn = db()

    try:
        # Flights past the chosen days are gone from the page at once, even while
        # the collector is still deleting them.
        where_parts = ["last_seen >= ?"]
        where_params = [oldest_shown()]

        if date_start_ts is not None and date_end_ts is not None:
            where_parts.extend([
                "last_seen >= ?",
                "last_seen < ?"
            ])
            where_params.extend([date_start_ts, date_end_ts])

        if airline_code:
            where_parts.append("UPPER(SUBSTR(TRIM(callsign), 1, 3)) = ?")
            where_params.append(airline_code)

        where_sql = f" WHERE {' AND '.join(where_parts)}"

        total = conn.execute(
            f"SELECT COUNT(*) FROM flight_sessions{where_sql}",
            where_params
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT id AS session_id, icao, callsign,
                   first_seen, last_seen,
                   max_distance_nm,
                   -- Flights stored before 19 Dec 2026 may hold the word "ground".
                   CASE WHEN typeof(max_altitude_ft) = 'text' THEN (
                       SELECT MAX(altitude_ft) FROM positions
                       WHERE positions.icao = flight_sessions.icao
                         AND timestamp BETWEEN first_seen AND last_seen
                         AND typeof(altitude_ft) != 'text'
                   ) ELSE max_altitude_ft END AS max_altitude_ft,
                   max_speed_kt, total_positions
            FROM flight_sessions
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            where_params + [limit, offset]
        ).fetchall()

        return jsonify({
            "items": [dict(r) for r in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(rows) < total
        })

    finally:
        conn.close()


def _coverage_warmup():
    """Pre-compute the coverage cache in the background."""
    try:
        with app.app_context():
            coverage(force_refresh=True)
    except Exception as exc:
        app.logger.debug("Coverage warm-up failed: %s", exc)


def _coverage_refresh_loop():
    """Keep the coverage cache warm."""
    while True:
        time.sleep(COVERAGE_CACHE_TTL - 60)
        try:
            with app.app_context():
                coverage(force_refresh=True)
        except Exception as exc:
            app.logger.debug("Coverage refresh failed: %s", exc)


@app.route("/api/coverage")
def coverage(force_refresh=False):
    """Return the area this receiver covered in the days that are kept.

    Positions are grouped into 72 directions (5 degrees each) and 10-km
    distance steps. The edge in each direction is the farthest step in which
    an aircraft was heard. Directions without data are filled from neighbours.
    """
    now, days = time.time(), settings.KEEP_DAYS
    wanted = settings.HISTORY, days, settings.HISTORY_SINCE
    # Not one that was made before the owner changed the history.
    cached = coverage_cache["data"] if coverage_cache["for"] == wanted else None
    starting = cached and not cached["available"] and cached["points"] < COVERAGE_FIRST_POINTS

    if (
        not force_refresh
        and cached is not None
        and now - coverage_cache.get("time", 0.0) < (COVERAGE_FIRST_TTL if starting else COVERAGE_CACHE_TTL)
    ):
        return jsonify(cached)

    lat1 = math.radians(RECEIVER_LAT)
    lon1 = math.radians(RECEIVER_LON)
    earth_km = 6371.0088

    # (direction, distance step) pairs in which an aircraft was heard
    cells = set()
    max_range_km = 0.0
    sector_count = records.DIRECTIONS
    sector_width = 360.0 / sector_count
    farthest = [0.0] * sector_count  # per direction, for the Trends popup
    radial_bin_km = 10.0

    # Rows are read one at a time. Loading all of them at once took about
    # 40 MB, which pushes a 512 MB Pi into swap on the SD card.
    points = 0
    conn = db()
    try:
        if not settings.HISTORY:
            # No past positions, only the farthest distance in each direction.
            for sector, km in conn.execute("SELECT direction, MAX(km) FROM reach GROUP BY direction"):
                points += 1
                cells.add((sector, int(km // radial_bin_km)))
                farthest[sector] = km
            max_range_km = max(farthest)
        rows = () if not settings.HISTORY else conn.execute(
            """
            SELECT latitude, longitude
            FROM positions
            WHERE timestamp >= ?
              AND latitude IS NOT NULL
              AND longitude IS NOT NULL
            """,
            (oldest_shown(),)
        )
        for row in rows:
            points += 1
            try:
                lat = float(row[0])
                lon = float(row[1])
            except (TypeError, ValueError):
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            lat2 = math.radians(lat)
            lon2 = math.radians(lon)
            dlon = lon2 - lon1

            a = (
                math.sin((lat2 - lat1) / 2) ** 2
                + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
            )
            distance_km = earth_km * 2 * math.atan2(
                math.sqrt(a), math.sqrt(max(0.0, 1.0 - a))
            )
            max_range_km = max(max_range_km, distance_km)

            y = math.sin(dlon) * math.cos(lat2)
            x = (
                math.cos(lat1) * math.sin(lat2)
                - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
            )
            bearing = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0

            sector = int((bearing + sector_width / 2) // sector_width) % sector_count
            radial_bin = int(distance_km // radial_bin_km)
            cells.add((sector, radial_bin))
            farthest[sector] = max(farthest[sector], distance_km)
    finally:
        conn.close()

    if not points:
        result = {
            "available": False,
            "days": days,
            "points": 0,
            "max_range_km": 0.0,
            "polygon": []
        }
        coverage_cache.update({"time": now, "data": result, "for": wanted})
        return jsonify(result)

    # The farthest step heard in each direction.
    reliable_radii = [None] * sector_count
    for sector in range(sector_count):
        candidates = [radial_bin for s, radial_bin in cells if s == sector]
        if candidates:
            reliable_radii[sector] = (max(candidates) + 0.5) * radial_bin_km

    valid_count = sum(r is not None for r in reliable_radii)
    if valid_count < 12:
        result = {
            "available": False,
            "days": days,
            "points": points,
            "max_range_km": round(max_range_km, 1),
            "polygon": []
        }
        coverage_cache.update({"time": now, "data": result, "for": wanted})
        return jsonify(result)

    # Fill only short gaps. We do not bridge large directional holes with a
    # made-up radius, which is what caused the old footprint to become a giant
    # artificial wedge.
    for i in range(sector_count):
        if reliable_radii[i] is not None:
            continue
        for step in (1, 2):
            left = reliable_radii[(i - step) % sector_count]
            right = reliable_radii[(i + step) % sector_count]
            if left is not None and right is not None:
                reliable_radii[i] = (left + right) / 2.0
                break

    # Any remaining isolated gaps inherit the nearest reliable direction. In
    # practice the stored data covers nearly all bearings, and this keeps
    # the polygon closed without creating a new outer range.
    for i in range(sector_count):
        if reliable_radii[i] is not None:
            continue
        for step in range(3, sector_count // 2 + 1):
            left = reliable_radii[(i - step) % sector_count]
            right = reliable_radii[(i + step) % sector_count]
            if left is not None:
                reliable_radii[i] = left
                break
            if right is not None:
                reliable_radii[i] = right
                break

    # Use the actual outer radius of each sector without smoothing.
    # This ensures every received position can extend the visible footprint.
    # It is drawn around the rounded public position, not the exact antenna.
    lat1 = math.radians(PUBLIC_LAT)
    lon1 = math.radians(PUBLIC_LON)
    polygon = []
    for i, radius_km in enumerate(reliable_radii):
        radius_km = radius_km or 0.0
        bearing = math.radians(i * sector_width)
        angular_distance = radius_km / earth_km

        lat2 = math.asin(
            math.sin(lat1) * math.cos(angular_distance)
            + math.cos(lat1) * math.sin(angular_distance) * math.cos(bearing)
        )
        lon2 = lon1 + math.atan2(
            math.sin(bearing) * math.sin(angular_distance) * math.cos(lat1),
            math.cos(angular_distance) - math.sin(lat1) * math.sin(lat2)
        )

        polygon.append([round(math.degrees(lat2), 6), round(math.degrees(lon2), 6)])

    result = {
        "available": True,
        "days": days,
        "points": points,
        "max_range_km": round(max_range_km, 1),
        "reach": [round(km) for km in farthest],
        "polygon": polygon
    }

    coverage_cache.update({"time": now, "data": result, "for": wanted})
    return jsonify(result)


# Warm the coverage cache in the background at startup.
if not coverage_warmup_started:
    coverage_warmup_started = True
    executor.submit(_coverage_warmup)
    executor.submit(_coverage_refresh_loop)


@app.route("/api/stats")
def stats():
    """Flights in the last days, and the records. "Today" is the day at the station."""
    conn = db()

    try:
        count = "SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ?"
        midnight = trends.midnight_before(time.time())
        today = conn.execute(count, (midnight,)).fetchone()[0] + sum(records.deleted_flights(conn, midnight))
        kept = conn.execute(count, (oldest_shown(),)).fetchone()[0] if settings.HISTORY else None
        try:
            best = {row["name"]: dict(row) for row in conn.execute("SELECT * FROM records")}
        except sqlite3.OperationalError:
            best = {}                    # the collector has not made the table yet
        return jsonify({
            "tracked_today": today,
            "tracked_days": kept,
            "records": {name: {"value": row["value"], "time": row["happened"], "callsign": row["callsign"]}
                        for name, row in best.items() if name in ("distance", "altitude", "speed", "day")},
            "since": best.get("since", {}).get("value"),
        })

    finally:
        conn.close()


# ---------- Settings ----------

# After this many wrong codes in the window nobody gets in until it is over.
WRONG_CODES = 10
WRONG_WINDOW = 5 * 60
wrong_codes = []
settings_lock = threading.Lock()


def code_problem():
    """Why this request may not see or change the settings, or None when it may.

    The code comes in a header of its own, which other websites cannot send here.
    """
    with settings_lock:
        now = time.time()
        wrong_codes[:] = [moment for moment in wrong_codes if now - WRONG_WINDOW < moment <= now]
        if len(wrong_codes) >= WRONG_CODES:
            return jsonify({"error": "Too many wrong codes. Please wait 5 minutes."}), 429
        given = re.sub(r"\D", "", request.headers.get("X-Settings-Code", ""))
        right = re.sub(r"\D", "", settings.CODE)
        if right and hmac.compare_digest(given, right):
            return None
        if given:
            wrong_codes.append(now)
        return jsonify({"error": "This code is not right."}), 403


def shown_settings():
    """The settings for the page. Keys are never sent back, only whether they are set."""
    return {
        "name": settings.STATION_NAME,
        "history": settings.HISTORY,
        "days": settings.HISTORY_DAYS,
        "aircraft_lookups": settings.AIRCRAFT_LOOKUPS,
        "route_lookups": settings.ROUTE_LOOKUPS,
        "place_names": settings.PLACE_NAMES,
        "time_zone": settings.TIME_ZONE.key,
        "map_key": bool(settings.MAP_KEY),
        "weather_key": bool(settings.WEATHER_KEY),
    }


WRONG_ANSWERS = {
    "name": "Please enter a name of 1 to 30 characters.",
    "days": "Please choose 1 to 7 days.",
    "time_zone": "This time zone does not exist. Examples: Europe/London, America/New_York, Asia/Tokyo.",
    "map_key": "CARTO does not accept this key. Please check it.",
    "weather_key": "This does not look like a key. Please copy it again.",
    **{name: "Please choose on or off." for name in settings.SWITCHES},
}


def checked_setting(name, value, remarks):
    """One answer that may be saved, or ValueError. Remarks are shown after saving."""
    if name == "name":
        return settings.tidy_name(value)
    if name == "time_zone":
        return settings.tidy_zone(value)
    if name == "days":
        if isinstance(value, bool) or value not in range(1, 8):
            raise ValueError(name)
        return int(value)
    if name == "map_key":
        key = keys.tidy(value)
        works = keys.carto_works(key) if key else True
        if works is False:
            raise ValueError(name)
        if works is None:
            remarks.append("CARTO could not check the key now. It is saved as it is.")
        return key
    if name == "weather_key":
        key = keys.tidy(value)
        if key and not keys.weather_works(key):
            remarks.append("OpenWeather does not accept the weather key yet. A new key can take a few "
                           "hours. It is saved as it is.")
        return key
    if not isinstance(value, bool):
        raise ValueError(name)
    return value


def forget_old_settings():
    """Drop everything that was made with the settings before."""
    page.cache_clear()
    if not settings.AIRCRAFT_LOOKUPS:
        with pending_lock:
            pending_shapes.clear()
            second_chance.clear()
        airline_names.clear()
    # Also after switching on: a lookup that was not allowed must not count as "unknown".
    aircraft_cache.clear()
    route_cache.clear()
    airlines_cache.clear()
    with trends.lock:
        trends.cache["data"] = None
    if coverage_cache["for"] != (settings.HISTORY, settings.KEEP_DAYS, settings.HISTORY_SINCE):
        executor.submit(_coverage_warmup)
    look_for_places()


@app.get("/api/settings")
def read_settings():
    """The settings, for somebody with the code."""
    return code_problem() or jsonify(shown_settings())


@app.post("/api/settings")
def change_settings():
    """Save the settings that were sent. The collector notices by itself."""
    problem = code_problem()
    if problem:
        return problem
    wanted = request.get_json(silent=True)
    if not isinstance(wanted, dict):
        return jsonify({"error": "Nothing was sent."}), 400
    answers, remarks = {}, []
    for name, value in wanted.items():
        if name == "reset_records" and value is True:
            answers["records_reset"] = time.time()
            continue
        if name not in WRONG_ANSWERS:
            return jsonify({"error": "This cannot be changed here."}), 400
        try:
            answers[name] = checked_setting(name, value, remarks)
        except ValueError:
            return jsonify({"error": WRONG_ANSWERS[name]}), 400
    try:
        settings.change(**answers)
    except OSError as error:
        print(f"settings: {error}", flush=True)
        return jsonify({"error": "The settings could not be saved. Is the card full?"}), 500
    if settings.refresh():
        forget_old_settings()
    return jsonify({**shown_settings(), "remarks": remarks})


places_thread = None


def look_for_places():
    """Look for town names in the background, when they are wanted and missing."""
    global places_thread
    if (not settings.HAS_LOCATION or not settings.PLACE_NAMES or settings.PLACES_FILE.exists()
            or (places_thread and places_thread.is_alive())):
        return
    places_thread = threading.Thread(target=places.keep_trying, args=(page.cache_clear,), daemon=True)
    places_thread.start()


def decoder_name(about):
    """The program that decodes the signals. readsb says so in receiver.json."""
    if about.get("readsb") or "wiedehopf" in str(about.get("version", "")):
        return "readsb by wiedehopf"
    return "dump1090-fa by FlightAware" if about.get("version") else "Unknown"


@app.route("/api/station-status")
def station_status():
    """Receiver and Raspberry Pi health for the Station page."""

    def read_json(path):
        try:
            with open(path, "r") as f:
                return json.load(f)
        except Exception:
            return {}

    def read_cpu_percent():
        try:
            with open("/proc/stat") as f:
                v1 = list(map(int, f.readline().split()[1:]))
            idle1 = v1[3] + (v1[4] if len(v1) > 4 else 0)
            total1 = sum(v1)

            # 0.08 s jumped between 0% and 50% on this Pi.
            time.sleep(0.6)

            with open("/proc/stat") as f:
                v2 = list(map(int, f.readline().split()[1:]))
            idle2 = v2[3] + (v2[4] if len(v2) > 4 else 0)
            total2 = sum(v2)

            td = total2 - total1
            if td <= 0:
                return None

            return round((1 - (idle2 - idle1) / td) * 100, 1)
        except Exception:
            return None

    def read_memory_percent():
        try:
            total = available = None
            with open("/proc/meminfo") as f:
                for line in f:
                    key, value = line.split(":", 1)
                    value = int(value.strip().split()[0])
                    if key == "MemTotal":
                        total = value
                    elif key == "MemAvailable":
                        available = value

            if total and available is not None:
                return round((1 - available / total) * 100, 1)
        except Exception:
            pass

        return None

    def read_temperature():
        for path in (
            "/sys/class/thermal/thermal_zone0/temp",
            "/sys/class/hwmon/hwmon0/temp1_input"
        ):
            try:
                with open(path) as f:
                    value = float(f.read().strip())

                if value > 1000:
                    value /= 1000

                return round(value, 1)
            except Exception:
                continue

        return None

    def read_disk_percent():
        try:
            stat = os.statvfs("/")
            # Same sum as df: space reserved for root is not "used".
            used = stat.f_blocks - stat.f_bfree

            if used + stat.f_bavail:
                return round(used / (used + stat.f_bavail) * 100, 1)
        except Exception:
            pass

        return None

    def read_throttled():
        """Pi firmware flags: power and heat limits, now and since boot."""
        try:
            out = subprocess.run(
                ["vcgencmd", "get_throttled"],
                capture_output=True, text=True, timeout=2
            ).stdout
            return int(out.strip().split("=")[1], 16)
        except Exception:
            return None

    def read_computer():
        try:
            with open("/proc/device-tree/model") as f:
                return f.read().strip("\0\n ")
        except Exception:
            return None

    def read_pi_uptime():
        try:
            with open("/proc/uptime") as f:
                return float(f.read().split()[0])
        except Exception:
            return None

    status = receiver.read("status.json")
    stats = receiver.read("stats.json")
    about = receiver.read("receiver.json")

    last1 = stats.get("last1min", {})
    local = last1.get("local", {})
    total_local = stats.get("total", {}).get("local", {})
    flags = read_throttled()

    # readsb rewrites stats.json regularly. Old or missing data means it stopped.
    written = stats.get("now") or last1.get("end")      # dump1090-fa has no "now"
    data_age = time.time() - written if written else None

    aircraft_with_pos = status.get("aircraft_with_pos", 0)
    aircraft_without_pos = status.get("aircraft_without_pos", 0)
    uptime = status.get("uptime")
    positions = last1.get("position_count_total")
    if not status:
        # dump1090-fa writes no status.json: count from the other files instead.
        heard = receiver.aircraft()[0]
        aircraft_with_pos = sum(1 for a in heard if "lat" in a)
        aircraft_without_pos = len(heard) - aircraft_with_pos
        started = stats.get("total", {}).get("start")
        uptime = time.time() - started if started else None
    if positions is None:
        cpr = last1.get("cpr", {})
        positions = cpr.get("global_ok", 0) + cpr.get("local_ok", 0)

    messages = last1.get("messages", 0)

    try:
        messages_per_sec = round(messages / 60, 1)
    except Exception:
        messages_per_sec = None

    try:
        conn = db()
        max_range_nm = conn.execute(
            """
            SELECT COALESCE(MAX(max_distance_nm), 0)
            FROM flight_sessions
            WHERE last_seen >= ?
            """,
            (oldest_shown(),)
        ).fetchone()[0] or 0
        conn.close()
    except Exception:
        max_range_nm = 0

    return jsonify({
        "computer": read_computer(),
        "frequency": "1090 MHz",
        "uptime_seconds": uptime,
        "decoder": decoder_name(about),
        "readsb_version": (about.get("version") or "N/A").split()[0],

        "messages_per_sec": messages_per_sec,
        "messages_last_min": messages,

        "aircraft": aircraft_with_pos + aircraft_without_pos,
        "aircraft_with_position": aircraft_with_pos,
        "positions_per_min": positions,

        "max_range_nm": round(float(max_range_nm), 1),

        "cpu": read_cpu_percent(),
        "ram": read_memory_percent(),
        "temperature": read_temperature(),
        "disk": read_disk_percent(),

        "signal": local.get("signal"),
        "noise": local.get("noise"),
        "gain_db": stats.get("gain_db"),

        "samples_dropped": local.get("samples_dropped", 0),
        "samples_lost": local.get("samples_lost", 0),

        "samples_processed_total": total_local.get("samples_processed", 0),
        "samples_missed_total": (
            total_local.get("samples_dropped", 0)
            + total_local.get("samples_lost", 0)
        ),

        "data_age_seconds": data_age,
        "online": data_age is not None and data_age < 180,
        "pi_uptime_seconds": read_pi_uptime(),
        "heat_limited": None if flags is None else bool(flags & 0xE),
        "low_voltage": None if flags is None else bool(flags & 0x1),
        "low_voltage_since_boot": None if flags is None else bool(flags & 0x10000)
    })


def start():
    """Say what is wrong, if anything, then serve the page."""
    if not settings.HAS_LOCATION:
        print(f"{settings.NO_LOCATION} Run: {settings.RUN_SETUP}", flush=True)
    else:
        for problem in problems():
            print(problem, flush=True)
        trends.open_database = db
        trends.reach_by_direction = lambda: (coverage_cache["data"] or {}).get("reach", [])
        trends.start()
        if not settings.CODE:                # an update from a version without a Settings page
            try:
                settings.change(code=settings.new_code())
                settings.refresh()
            except OSError as error:
                print(f"settings: no code for the Settings page: {error}", flush=True)
        page()
        look_for_places()
        threading.Thread(target=shape_worker, daemon=True).start()

    host = "0.0.0.0" if settings.HOME_NETWORK else "127.0.0.1"
    print(f"Open http://localhost:{settings.PORT}", flush=True)
    # One line in the log for every request would wear the SD card.
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    app.run(host=host, port=settings.PORT, threaded=True)


if __name__ == "__main__":
    start()
