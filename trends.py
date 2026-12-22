"""Numbers behind the Trends popup: reception, Pi temperature, hourly flights.

Every five minutes one reading is kept in memory, for seven days at most. Once
an hour, and when the web app stops, they are saved in one small file. The
flight database is only read, and only while somebody has the popup open.
"""

import json
import os
import signal
import subprocess
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, jsonify

import receiver
import settings

DATA_FILE = settings.DATA / "readings.json"
TEMPERATURE_FILE = Path("/sys/class/thermal/thermal_zone0/temp")

READING_INTERVAL = 5 * 60
SAVE_INTERVAL = 60 * 60
KEEP_READINGS = 7 * 24 * 12
SHOWN_SECONDS = 24 * 60 * 60
CACHE_SECONDS = 60
STATS_STALE_AFTER = 3 * 60
DAY = 24 * 60 * 60
HEAT_FLAGS = 0xE  # speed capped, throttled, or soft temperature limit

api = Blueprint("trends", __name__)
readings = deque(maxlen=KEEP_READINGS)  # (time, noise, messages a minute, temperature, slowed)
lock = threading.Lock()
cache = {"time": 0.0, "data": None}

# app.py replaces these two.
open_database = None
reach_by_direction = list


# ---------- Readings ----------

def slowed_by_heat():
    """True while the Pi limits its own speed because of heat."""
    try:
        answer = subprocess.run(
            ["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=5
        ).stdout
        return bool(int(answer.strip().split("=")[1], 16) & HEAT_FLAGS)
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return False


def take_reading(now):
    """One reading. Reception is None while the receiver software is not running."""
    noise = messages = temperature = None
    try:
        stats = receiver.read("stats.json")
        written = stats.get("now") or stats.get("last1min", {}).get("end", 0)   # dump1090-fa has no "now"
        if now - written < STATS_STALE_AFTER:
            recent = stats.get("last5min", {})
            noise = recent.get("local", {}).get("noise")
            messages = round(recent.get("messages", 0) / 5)
    except (AttributeError, TypeError, ValueError):
        pass
    try:
        temperature = round(int(TEMPERATURE_FILE.read_text()) / 1000, 1)
    except (OSError, ValueError):
        pass
    return (round(now), noise, messages, temperature, int(slowed_by_heat()))


def load_readings():
    """Read the saved readings that are still recent enough."""
    try:
        saved = json.loads(DATA_FILE.read_text())
        oldest = time.time() - KEEP_READINGS * READING_INTERVAL
        readings.extend(tuple(r) for r in saved if len(r) == 5 and r[0] >= oldest)
    except (OSError, ValueError, TypeError):
        pass


def save_readings():
    """Replace the file in one step, so that a power cut cannot damage it."""
    try:
        DATA_FILE.parent.mkdir(exist_ok=True)
        temporary = DATA_FILE.with_suffix(".new")
        temporary.write_text(json.dumps(list(readings), separators=(",", ":")))
        os.replace(temporary, DATA_FILE)
    except OSError as exc:
        print(f"trends: saving failed: {exc}", flush=True)


def collect():
    """Take readings forever. Runs in its own thread."""
    next_save = time.monotonic() + SAVE_INTERVAL
    while True:
        try:
            now = time.time()
            # After a restart, wait until the next reading is due. The clock can
            # also be wrong for a moment after a power cut.
            wait = readings[-1][0] + READING_INTERVAL - now if readings else 0
            if wait > 0:
                time.sleep(min(wait, READING_INTERVAL))
                continue
            readings.append(take_reading(now))
            if time.monotonic() >= next_save:
                next_save = time.monotonic() + SAVE_INTERVAL
                save_readings()
        except Exception as exc:  # One bad reading must not end the collection.
            print(f"trends: reading failed: {exc!r}", flush=True)
            time.sleep(READING_INTERVAL)


def stop(_signal, _frame):
    """Save before the web app ends, for example when it is updated."""
    save_readings()
    os._exit(0)


def start():
    """Load what was saved and start collecting in the background."""
    load_readings()
    signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=collect, daemon=True).start()


# ---------- Flights per hour ----------

def day_flights(conn, start, end):
    """New flights in each hour of a day, and when each began.

    Counts like "Flights today" at the top of the page: an aircraft that comes
    back later is a new flight, and one already in range at midnight counts too.
    """
    flights = conn.execute(
        """
        SELECT first_seen
        FROM flight_sessions
        WHERE last_seen >= ? AND first_seen < ?
        """,
        (start, end)
    ).fetchall()
    began = [max(first_seen, start) for first_seen, in flights]
    hours = [0] * 24
    for moment in began:
        hours[min(int((moment - start) // 3600), 23)] += 1
    return hours, began


def midnight_before(now, days=0):
    """Start of the day at the station, or of an earlier day."""
    day = datetime.fromtimestamp(now, settings.TIME_ZONE).date() - timedelta(days=days)
    return datetime(day.year, day.month, day.day, tzinfo=settings.TIME_ZONE).timestamp()


def hourly(now):
    """Today and yesterday by the hour, in the time of the station."""
    midnight = midnight_before(now)
    conn = open_database()
    try:
        today, began_today = day_flights(conn, midnight, now + 1)
        yesterday, began_yesterday = day_flights(conn, midnight_before(now, 1), midnight)
    finally:
        conn.close()
    return {
        # With one day kept, part of yesterday is already deleted: nothing to compare with.
        "whole_yesterday": settings.KEEP_DAYS > 1,
        "hour": int((now - midnight) // 3600),
        "today": today,
        "yesterday": yesterday,
        "total_today": len(began_today),
        "total_yesterday": len(began_yesterday),
        "yesterday_by_now": sum(t <= now - DAY for t in began_yesterday),
    }


@api.get("/api/trends")
def trends():
    """Everything the popup shows."""
    with lock:
        now = time.time()
        if cache["data"] is None or now - cache["time"] > CACHE_SECONDS:
            cache["data"] = {
                "now": round(now),
                "readings": [r for r in list(readings) if r[0] >= now - SHOWN_SECONDS],
                "flights": hourly(now),
                "reach": reach_by_direction(),
            }
            cache["time"] = now
        response = jsonify(cache["data"])
    response.headers["Cache-Control"] = "no-store"
    return response
