#!/usr/bin/env python3
"""ADS-B web app: serves the page and its JSON API.

Live aircraft come from readsb, history from the collector's SQLite database.
This program only reads the database. The types of aircraft and their routes come from
My Sky's own lists on GitHub, see lists.py. They are not saved on the Pi.
"""

import contextlib
import functools
import gzip
import hmac
import html
import ipaddress
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, Response, jsonify, request

import film
import heatmap
import keys
import lists
import places
import reach
import receiver
import records
import routes
import settings
import trends
import web

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
app.register_blueprint(trends.api)


@app.after_request
def keep_a_week(response):
    """Let browsers keep the fonts and the map code for a week."""
    if request.path.startswith(("/static/fonts/", "/static/leaflet-")) and response.status_code == 200:
        response.cache_control.public = True
        response.cache_control.max_age = 604800
        response.cache_control.no_cache = False
    return response


@app.after_request
def compress(response):
    """Send all data compressed. A long aircraft list shrinks to about a sixth."""
    # No browser may keep an answer: Chrome showed old numbers when it brought a tab back.
    if not response.direct_passthrough and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    if (response.status_code == 200 and not response.direct_passthrough
            and response.mimetype == "application/json"
            and "gzip" in request.headers.get("Accept-Encoding", "")
            and "Content-Encoding" not in response.headers
            and len(response.get_data()) > 500):
        response.set_data(gzip.compress(response.get_data(), 5))
        response.headers["Content-Encoding"] = "gzip"
        response.vary.add("Accept-Encoding")
    return response


DB_FILE = settings.DB_FILE

executor = ThreadPoolExecutor(max_workers=4)

COVERAGE_CACHE_TTL = 10 * 60
COVERAGE_FIRST_TTL = 45       # while a new station has no shape yet
COVERAGE_FIRST_POINTS = 5000  # with more positions than this, looking often costs too much
coverage_cache = {"time": 0.0, "data": None, "for": None}     # for: the history settings it was made with
HEAT_FIRST = 40               # seconds after the start: opening the website goes first
HEAT_OFTEN, HEAT_RARELY = 10 * 60, 3 * 3600
heat = {"answer": None, "for": None}
heat_wanted = threading.Event()     # the owner changed the history: draw it now
films = film.Films()
AIRLINES_CACHE_TTL = 60
AIRLINES_CACHE_MAX = 10
airlines_cache = {}  # (start, end) of a day, or (None, None) for all days -> counts
airline_names = {}  # code -> name, only for airlines received that the page does not know

RECEIVER_LAT = settings.LATITUDE
RECEIVER_LON = settings.LONGITUDE
heard = reach.Range(RECEIVER_LAT or 0, RECEIVER_LON or 0)
heard_lock = threading.Lock()


def db():
    """Open the database. Rows can be read by column name."""
    conn = sqlite3.connect(DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def recent_direction(conn, icao):
    """Where an aircraft was heading, from its stored path of the last 15 minutes, or None."""
    newest = None
    for lat, lon in conn.execute(
            "SELECT latitude, longitude FROM positions WHERE icao=? AND timestamp>? ORDER BY timestamp DESC LIMIT 200",
            (icao, time.time() - 15 * 60)):
        newest = newest or (lat, lon)
        if routes.distance_km(lat, lon, *newest) > 10:
            return routes.bearing(lat, lon, *newest)
    return None


def session_info(conn, session_id):
    """Return a stored flight by id, or None. Flights older than the days that are kept do not count."""
    try:
        sid = int(session_id)
    except ValueError:
        return None

    return conn.execute(
        """
        SELECT id, icao, callsign, first_latitude, first_longitude,
               last_latitude, last_longitude, first_seen, last_seen
        FROM flight_sessions
        WHERE id=? AND last_seen>=?
        """,
        (sid, oldest_shown())
    ).fetchone()


def path_ends(conn, session):
    """Where a stored flight was first and last heard, as points for routes.best_leg."""
    points = []
    for name, order in (("first", "ASC"), ("last", "DESC")):
        lat, lon = session[name + "_latitude"], session[name + "_longitude"]
        row = conn.execute(
            f"""SELECT latitude, longitude, heading_deg, altitude_ft FROM positions
                WHERE icao=? AND timestamp BETWEEN ? AND ? ORDER BY timestamp {order} LIMIT 1""",
            (session["icao"], session["first_seen"], session["last_seen"])
        ).fetchone()
        if row:
            points.append((row[0], row[1], row[2], routes.feet(row[3])))
        elif lat is not None and lon is not None:
            points.append((lat, lon, None, None))
    return points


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
    """Receiver data for the live map, with a tidy callsign, and with type and registration."""
    result = []

    for a in read_local_aircraft():
        item = dict(a)

        icao = (a.get("hex") or "").strip().lower()
        callsign = (a.get("flight") or "").strip().upper()

        item["callsign"] = known_callsign(icao, callsign)

        result.append(item)

    lists.complete(result)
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
    if settings.free_space() < settings.LITTLE_SPACE:
        found.append(settings.CARD_FULL)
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
    """The newest version and its list of changes, asked at most once a week. After a failure, the next day."""
    with update_lock:
        now = time.time()
        if now < update_check.get("until", 0):
            return update_check
        newest, changes = "", []
        try:
            tag = web.leads_to(settings.LATEST_RELEASE).rpartition("/tag/v")[2]
            newest = tag if re.fullmatch(r"\d+(\.\d+)+", tag) else ""
            if newest and version_tuple(newest) > version_tuple(settings.VERSION):
                # Only when there is something new: the list as it was at that release.
                _, text = web.fetch(settings.CHANGES_FILE.format(version=newest))
                if len(text) < 200_000:
                    changes = read_changes(text.decode("utf-8", "replace"))
        except OSError:
            pass
        update_check.clear()
        update_check.update(until=now + (7 if newest else 1) * 86400, newest=newest, changes=changes)
        try:
            settings.save(UPDATE_FILE, update_check)
        except OSError:
            pass
        return update_check


def forget_updates():
    """Without the reminder nothing about new versions is kept."""
    if settings.UPDATE_REMINDER:
        return
    with update_lock:
        update_check.clear()
        try:
            UPDATE_FILE.unlink(missing_ok=True)
        except OSError:
            pass


forget_updates()


@app.route("/api/update")
def update():
    """Whether a newer version of My Sky is out, and what changed since this one."""
    have = settings.VERSION
    if not settings.UPDATE_REMINDER or not version_tuple(have):
        return jsonify(installed=have, newer=False)         # and GitHub is not asked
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


def what_is_saved():
    """For the About page: everything that is written to the disk, and how long it stays.

    docs/DETAILS.md lists the same with the name of each file. Please keep both complete.
    """
    days = "1 day" if settings.HISTORY_DAYS == 1 else f"{settings.HISTORY_DAYS} days"
    yield "Where aircraft flew", days if settings.HISTORY else "About 15 minutes"
    yield "Records, with flight number and time", "Until reset"
    yield "Farthest distance in each direction", "Today and yesterday"
    if not settings.HISTORY or settings.HISTORY_DAYS == 1:
        yield "Number of flights in each hour", "Today and yesterday"
    yield "Trends: reception and Pi temperature", "7 days" if settings.TRENDS else "Off, not saved"
    if settings.PLACE_NAMES or settings.PLACES_FILE.exists():
        yield "Names of airports and towns", "Until replaced"
    if settings.UPDATE_REMINDER:
        yield "Last look for a new version", "1 week"
    yield "Settings, with location and keys", "Until changed"
    yield "Errors, in the system log", "As the Pi is set"
    yield "Aircraft types and routes", "Not saved"
    yield "Who opens this website", "Not saved"


@functools.lru_cache(maxsize=1)
def page():
    """The page with the owner's settings filled in. It is kept compressed, as browsers ask for it: that needs a fraction
    of the memory, and nobody waits until it is compressed."""
    text = (settings.FOLDER / "page.html").read_bytes()
    days_text = "1 day" if settings.KEEP_DAYS == 1 else f"{settings.KEEP_DAYS} days"
    for name, value in {
        "NAME": html.escape(settings.STATION_NAME),
        "NAME_SCRIPT": for_script(settings.STATION_NAME),
        "LATITUDE": for_script(RECEIVER_LAT),
        "LONGITUDE": for_script(RECEIVER_LON),
        "TIME_ZONE": for_script(settings.TIME_ZONE.key),
        "MAP_KEY": for_script(settings.MAP_KEY),
        "ESRI_KEY": for_script(settings.ESRI_KEY),
        "WEATHER": for_script(settings.WEATHER),
        "PLACES": for_script(settings.read_json(settings.PLACES_FILE, []) if settings.PLACE_NAMES else []),
        "AIRLINES": for_script(settings.read_json(settings.FOLDER / "airlines.json", {})),
        "SHAPES": for_script(settings.read_json(settings.FOLDER / "aircraft-shapes.json", [])),
        "NAMES": for_script(settings.read_json(settings.FOLDER / "aircraft-names.json", {})),
        "DAYS_TEXT": days_text,
        "DAYS": str(settings.KEEP_DAYS),
        "HISTORY": for_script(settings.HISTORY),
        "WELCOME": for_script(settings.WELCOME),
        "SHOW_STATION": for_script(settings.SHOW_STATION),
        "TRENDS": for_script(settings.TRENDS),
        "SAVED": "".join(f"<div><dt>{what}</dt><dd>{how_long}</dd></div>" for what, how_long in what_is_saved()),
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
        text = text.replace(f"@@{name}@@".encode(), value.encode())
    return gzip.compress(text, 6)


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
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        return Response(page(), mimetype="text/html", headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(gzip.decompress(page()), mimetype="text/html")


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
    """The route of an aircraft on the map, or registration, type and route of a flight in History.

    For an aircraft on the map the page sends its position. Its registration and type are in /api/live already.
    The flight number is never taken from the page: so only flights that were received can be looked up.
    """
    def number(name):
        try:
            value = float(request.args.get(name, ""))
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    past = "session_id" in request.args
    conn = db()
    try:
        if past:                        # where it was first and last heard
            session = session_info(conn, request.args["session_id"])
            if session is None:
                return jsonify({"error": "Not found"}), 404
            icao, callsign, points = session["icao"], session["callsign"] or "", path_ends(conn, session)
        else:                           # where it is now
            icao, lat, lon, track = request.args.get("icao", ""), number("lat"), number("lon"), number("track")
            callsign, _ = known_callsigns.get(icao, ("", 0))
            if track is None:
                track = recent_direction(conn, icao)        # the receiver no longer has the heading
            points = [(lat, lon, track, number("alt"))] if lat is not None and lon is not None else []
    finally:
        conn.close()

    jobs = {}
    if points:
        jobs["route"] = executor.submit(lambda: routes.best_leg(lists.legs(callsign), points))
    if past:
        jobs["aircraft"] = executor.submit(lists.aircraft, icao)
    found = {}
    for name, job in jobs.items():
        try:
            found[name] = job.result(timeout=10)
        except lists.Unavailable:
            pass                        # written down already
        except Exception as error:
            print(f"No {name} for {icao} {callsign}: {type(error).__name__}: {error}", flush=True)
    route = found.get("route") or {}
    return jsonify({
        **found.get("aircraft", {}),
        "origin": route.get("start"),
        "destination": route.get("end"),
        "route_certain": route.get("certain"),              # see routes.py
    })


HISTORY_OFF = "The history is switched off."


def oldest_shown():
    """The start of the days that are kept."""
    return settings.oldest_flight(time.time())


def came_down(conn, flight):
    """Whether a flight was lower at its end than at its beginning: then the page shows the higher altitude first."""
    first, last = (conn.execute(
        f"SELECT altitude_ft FROM positions WHERE icao = ? AND timestamp BETWEEN ? AND ? AND typeof(altitude_ft) != 'text' AND altitude_ft IS NOT NULL ORDER BY timestamp {way} LIMIT 1",
        (flight["icao"], flight["first_seen"], flight["last_seen"])).fetchone() for way in ("ASC", "DESC"))
    if not first:
        return False
    # The last word of an aircraft that has landed may come without a position.
    return last[0] < first[0] or last[0] == first[0] != 0 and flight["min_altitude_ft"] == 0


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
    received = airlines_received()
    if code not in received:
        return jsonify({"error": "Not received"}), 404
    if code not in airline_names and settings.ROUTE_LOOKUPS:
        try:                            # one file has them all, so the others are asked for at the same time
            airline_names.update(lists.airline_names([other for other in received if other[0] == code[0]]))
        except lists.Unavailable:
            pass                        # asked again next time
    return jsonify({"name": airline_names.get(code)})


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

    # Optional search: the start of a flight number or of an ICAO code, or two of them with a comma.
    wanted = [word for word in request.args.get("find", "").strip().upper().split(",")[:2] if re.fullmatch(r"~?[A-Z0-9]{2,8}", word)]

    sort_name = request.args.get("sort", "").strip().lower()
    sort_order = request.args.get("order", "").strip().lower()
    if sort_name == "distance" and sort_order in ("asc", "desc"):
        # Only these two fixed words ever reach the SQL text.
        direction = "ASC" if sort_order == "asc" else "DESC"
        order_sql = f"max_distance_nm {direction}, id {direction}"
    elif sort_name == "lowest":
        # 0 is an aircraft on the ground: first, also where others flew below sea level. Without any altitude it comes last.
        order_sql = "min_altitude_ft IS NULL, min_altitude_ft <> 0, min_altitude_ft, id DESC"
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

        if wanted:
            where_parts.append("(" + " OR ".join(["UPPER(TRIM(callsign)) LIKE ? OR UPPER(icao) LIKE ?"] * len(wanted)) + ")")
            where_params.extend(f"{word}%" for word in wanted for _ in range(2))

        if airline_code:
            where_parts.append("UPPER(SUBSTR(TRIM(callsign), 1, 3)) = ?")
            where_params.append(airline_code)

        where_sql = f" WHERE {' AND '.join(where_parts)}"

        # The next pages bring the number along: with many flights, counting them again takes longer than reading a hundred.
        known = request.args.get("total", "")
        total = int(known) if offset and re.fullmatch("[0-9]{1,9}", known) else conn.execute(
            f"SELECT COUNT(*) FROM flight_sessions{where_sql}",
            where_params
        ).fetchone()[0]

        # Right after an update the recorder may not have added this column yet.
        lowest = "min_altitude_ft"
        if not any(column[1] == lowest for column in conn.execute("PRAGMA table_info(flight_sessions)")):
            lowest, order_sql = "NULL AS min_altitude_ft", order_sql.replace("min_altitude_ft IS NULL, min_altitude_ft <> 0, min_altitude_ft", "last_seen DESC")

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
                   max_speed_kt, total_positions, {lowest}
            FROM flight_sessions
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            where_params + [limit, offset]
        ).fetchall()

        return jsonify({
            "items": [{**r, "came_down": came_down(conn, r)} for r in map(dict, rows)],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(rows) < total
        })

    finally:
        conn.close()


def history_settings():
    """What the range and the heatmap depend on."""
    return settings.HISTORY, settings.KEEP_DAYS, settings.HISTORY_SINCE


def _coverage_warmup():
    """Pre-compute the coverage cache in the background."""
    try:
        with app.app_context():
            coverage(force_refresh=True)
    except Exception as exc:
        app.logger.debug("Coverage warm-up failed: %s", exc)


def _coverage_refresh_loop():
    """Keep the coverage cache warm."""
    _coverage_warmup()
    while True:
        time.sleep(COVERAGE_CACHE_TTL - 60)
        _coverage_warmup()


@app.route("/api/coverage")
def coverage(force_refresh=False):
    """The area this receiver covered in the days that are kept, see reach.py."""
    asked = time.time()
    with heard_lock:
        now, wanted = time.time(), history_settings()
        # Not one that was made before the owner changed the history.
        cached = coverage_cache["data"] if coverage_cache["for"] == wanted else None
        starting = cached and not cached["available"] and cached["points"] < COVERAGE_FIRST_POINTS
        fresh = coverage_cache["time"] >= asked or (
            not force_refresh and now - coverage_cache["time"] < (COVERAGE_FIRST_TTL if starting else COVERAGE_CACHE_TTL))
        if cached is None or not fresh:
            if cached is None:
                heard.forget()
            conn = db()
            try:
                if settings.HISTORY:
                    heard.read(conn, oldest_shown())
                    farthest, points = heard.farthest(), heard.points
                else:
                    # No past positions, only the farthest distance in each direction.
                    known = dict(records.farthest_distances(conn))
                    farthest, points = [known.get(i, 0) for i in range(reach.DIRECTIONS)], len(known)
            finally:
                conn.close()
            outline = heard.shape(farthest)
            cached = {"available": bool(outline), "days": settings.KEEP_DAYS, "points": points, "max_range_km": round(max(farthest), 1), "polygon": outline}
            if outline:
                cached["reach"] = [round(km) for km in farthest]
            coverage_cache.update({"time": time.time(), "data": cached, "for": wanted})
    return jsonify(cached)


def draw_heatmap():
    """Draw the heatmap of the last days, see heatmap.py."""
    wanted = history_settings()
    conn = db()
    try:
        since = max(oldest_shown(), time.time() - heatmap.DAYS * 86400)
        answer = heatmap.make(conn, RECEIVER_LAT, RECEIVER_LON, since) if settings.HISTORY else None
    finally:
        conn.close()
    heat.update({"answer": answer, "for": wanted})


def prepare_yesterday():
    """The film of yesterday is the first one that visitors see: it is made before anybody asks."""
    now = time.time()
    start, end = (int(trends.midnight_before(now, days)) for days in (1, 0))
    films.get(db, start, end, oldest_shown(), history_settings())


def _heatmap_loop():
    """Keep the heatmap ready, so that nobody has to wait for it. The longer it takes, the more rarely it is drawn."""
    heat_wanted.wait(HEAT_FIRST)
    while True:
        heat_wanted.clear()
        began = time.time()
        try:
            if settings.HISTORY:
                prepare_yesterday()     # it is quick
        except Exception as exc:
            app.logger.debug("Film of yesterday failed: %s", exc)
        try:
            draw_heatmap()
        except Exception as exc:
            app.logger.debug("Heatmap failed: %s", exc)
        heat_wanted.wait(max(HEAT_OFTEN, min(HEAT_RARELY, (time.time() - began) * 200)))


@app.route("/api/heatmap")
def heatmap_squares():
    """How many flights passed over each spot: one line of JSON, then the squares."""
    if not settings.HISTORY:
        return jsonify({"available": False, "why": "off"})
    if heat["for"] != history_settings() or not heat["answer"]:
        return jsonify({"available": False, "why": "soon" if heat["for"] != history_settings() else "empty"})
    return Response(heat["answer"], mimetype="application/octet-stream", headers={"Content-Encoding": "gzip", "Cache-Control": "no-store"})


@app.route("/api/film")
def film_of_a_day():
    """All flights between two moments, for the film of a day, see film.py."""
    if not settings.HISTORY:
        return jsonify({"available": False}), 404
    try:
        start, end = int(request.args["start"]), int(request.args["end"])
    except (KeyError, ValueError):
        return jsonify({"available": False}), 400
    if not 0 < end - start <= film.LONGEST:
        return jsonify({"available": False}), 400
    answer = films.get(db, start, end, oldest_shown(), history_settings())
    if not answer:
        return jsonify({"available": False})
    return Response(answer, mimetype="application/octet-stream", headers={"Content-Encoding": "gzip", "Cache-Control": "no-store"})


@app.route("/api/stats")
def stats():
    """Flights in the last days, and the records. "Today" is the day at the station."""
    note_processor()
    conn = db()

    try:
        count = "SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ?"
        midnight = trends.midnight_before(time.time())
        today = conn.execute(count, (midnight,)).fetchone()[0] + sum(records.deleted_flights(conn, midnight))
        kept = first = None
        if settings.HISTORY:
            kept, first = conn.execute(
                "SELECT COUNT(*), MIN(last_seen) FROM flight_sessions WHERE last_seen >= ?", (oldest_shown(),)
            ).fetchone()
        try:
            best = {row["name"]: dict(row) for row in conn.execute("SELECT * FROM records")}
        except sqlite3.OperationalError:
            best = {}                    # the collector has not made the table yet
        return jsonify({
            "tracked_today": today,
            "tracked_days": kept,
            "history_since": first,
            "records": {name: {"value": row["value"], "time": row["happened"], "callsign": row["callsign"]}
                        for name, row in best.items() if name in ("distance", "altitude", "speed", "day")},
            "since": best.get("since", {}).get("value"),
        })

    finally:
        conn.close()


# ---------- Settings ----------

# After this many wrong codes in the window nobody gets in from that address until it is over. Others still do: a stranger
# cannot lock the owner out. Behind a tunnel all visitors have the same address, and then it holds for all.
WRONG_CODES = 10
WRONG_WINDOW = 5 * 60
wrong_codes = {}                  # address -> when
settings_lock = threading.Lock()


def visitor():
    """The address of whoever asks. A computer can have a great many of the new, long ones: these count by their network."""
    address = (request.remote_addr or "").removeprefix("::ffff:")
    try:
        return str(ipaddress.ip_network(address + "/64", strict=False)) if ":" in address else address
    except ValueError:
        return address


def code_problem():
    """Why this request may not see or change the settings, or None when it may.

    The code comes in a header of its own, which other websites cannot send here.
    """
    with settings_lock:
        now = time.time()
        for address, moments in list(wrong_codes.items()):
            wrong_codes[address] = [moment for moment in moments if now - WRONG_WINDOW < moment <= now]
            if not wrong_codes[address]:
                del wrong_codes[address]
        address = visitor()
        if len(wrong_codes.get(address, ())) >= WRONG_CODES:
            return jsonify({"error": "Too many wrong codes. Please wait 5 minutes."}), 429
        given, right = (re.sub(r"[^a-z0-9]", "", code.lower()) for code in (request.headers.get("X-Settings-Code", ""), settings.CODE))
        if right and hmac.compare_digest(given, right):
            return None
        if given:
            wrong_codes.setdefault(address, []).append(now)
        return jsonify({"error": "This code is not right."}), 403


BYTES_A_POSITION = 150        # in flights.db, with its part of the indexes


def usual_day():
    """How many flights this station has in a day, and the megabytes they need. Nothing before there was a whole day."""
    now, conn = time.time(), db()
    try:
        positions, first = conn.execute("SELECT COUNT(*), MIN(timestamp) FROM positions WHERE timestamp >= ?", (now - 86400,)).fetchone()
        flights = conn.execute("SELECT COUNT(*) FROM flight_sessions WHERE last_seen >= ?", (now - 86400,)).fetchone()[0]
    finally:
        conn.close()
    if not settings.HISTORY or not positions or now - first < 22 * 3600:
        return {}
    return {"flights": flights, "megabytes": round(positions * BYTES_A_POSITION / 1e6, 1)}


def shown_settings():
    """The settings for the page. Keys are never sent back, only whether they are set."""
    return {
        "name": settings.STATION_NAME,
        "history": settings.HISTORY,
        "days": settings.HISTORY_DAYS,
        "trends": settings.TRENDS,
        "aircraft_lookups": settings.AIRCRAFT_LOOKUPS,
        "route_lookups": settings.ROUTE_LOOKUPS,
        "place_names": settings.PLACE_NAMES,
        "time_zone": settings.TIME_ZONE.key,
        "show_station": settings.SHOW_STATION,
        "update_reminder": settings.UPDATE_REMINDER,
        "map_key": bool(settings.MAP_KEY),
        "esri_key": bool(settings.ESRI_KEY),
        "weather": settings.WEATHER,
        "usual_day": usual_day(),
        "gigabytes_free": round(shutil.disk_usage(settings.DATA).free / 1e9, 1),
    }


WRONG_ANSWERS = {
    "name": "Please enter a name of 1 to 30 characters.",
    "code": "Please choose a code of 6 to 30 letters and numbers that is not easy to guess.",
    "days": f"Please choose 1 to {settings.MOST_DAYS} days.",
    "time_zone": "This time zone does not exist. Examples: Europe/London, America/New_York, Asia/Tokyo.",
    "map_key": "CARTO does not accept this key. Please check it.",
    "esri_key": "This does not look like a key. Please copy it again.",
    **{name: "Please choose on or off." for name in (*settings.SWITCHES, settings.UPDATE_SWITCH)},
}


def checked_setting(name, value, remarks):
    """One answer that may be saved, or ValueError. Remarks are shown after saving."""
    if name == "name":
        return settings.tidy_name(value)
    if name == "time_zone":
        return settings.tidy_zone(value)
    if name == "code":
        return settings.tidy_code(value)
    if name == "days":
        if isinstance(value, bool) or value not in range(1, settings.MOST_DAYS + 1):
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
    if name == "esri_key":      # only a browser can try it: the key may be allowed for this website alone
        return keys.tidy(value)
    if not isinstance(value, bool):
        raise ValueError(name)
    return value


def forget_old_settings():
    """Drop everything that was made with the settings before."""
    page.cache_clear()
    lists.follow_settings()
    airlines_cache.clear()
    with trends.lock:
        trends.cache["data"] = None
    trends.follow_settings()
    forget_updates()
    if coverage_cache["for"] != history_settings():
        executor.submit(_coverage_warmup)
        heat_wanted.set()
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
    answers, remarks = {"welcome": False} if settings.WELCOME else {}, []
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
    """The program that decodes the signals. Glint and readsb say so in receiver.json."""
    if about.get("decoder") == "Glint":
        return "Glint"
    if about.get("readsb") or "wiedehopf" in str(about.get("version", "")):
        return "readsb by wiedehopf"
    return "dump1090-fa by FlightAware" if about.get("version") else "Unknown"


def processor_times():
    """When, and how long the processor had nothing to do and was counted in all, since the start."""
    with open("/proc/stat") as f:
        times = list(map(int, f.readline().split()[1:]))
    return time.monotonic(), times[3] + (times[4] if len(times) > 4 else 0), sum(times)


processor_before = None


def note_processor():
    """An open page asks for the numbers at the top every half minute. So the Station page has something to compare with at once."""
    global processor_before
    try:
        if processor_before is None or time.monotonic() - processor_before[0] > 5:
            processor_before = processor_times()
    except (OSError, ValueError, IndexError):
        pass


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
            before = processor_before
            if before is None or not 2 <= time.monotonic() - before[0] <= 120:
                # Nobody had a page open: measure now. 0.08 s jumped between 0% and 50% on this Pi.
                before = processor_times()
                time.sleep(0.6)
            _, idle1, total1 = before
            _, idle2, total2 = processor_times()
            if total2 <= total1:
                return None
            return round((1 - (idle2 - idle1) / (total2 - total1)) * 100, 1)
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
        if settings.HISTORY:
            max_range_nm = conn.execute(
                """
                SELECT COALESCE(MAX(max_distance_nm), 0)
                FROM flight_sessions
                WHERE last_seen >= ?
                """,
                (oldest_shown(),)
            ).fetchone()[0] or 0
        else:                       # past flights are deleted, their distances are not
            max_range_nm = max((km for _, km in records.farthest_distances(conn)), default=0) / 1.852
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
        threading.Thread(target=_coverage_refresh_loop, daemon=True).start()
        threading.Thread(target=_heatmap_loop, daemon=True).start()
        look_for_places()
        lists.start()
        for old in ("overhead-airports.tsv", "requests-today.json"):        # saved until 0.9.29, when other services were asked
            with contextlib.suppress(OSError):
                (settings.DATA / old).unlink()

    host = "0.0.0.0" if settings.HOME_NETWORK else "127.0.0.1"
    print(f"Open http://localhost:{settings.PORT}", flush=True)
    # One line in the log for every request would wear the SD card.
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    app.run(host=host, port=settings.PORT, threaded=True)


if __name__ == "__main__":
    start()
