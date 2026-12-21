"""The receiver's data files, from a folder or from a web address.

readsb writes them to /run/readsb and dump1090-fa to /run/dump1090-fa.
ultrafeeder and adsb.im run readsb in Docker and serve the same files on their
tar1090 page, for example http://127.0.0.1:8080/data/. setup.py finds the
right one and saves it as "source".
"""

import json
import threading
import time
import urllib.request
from pathlib import Path

import settings

SOURCE = settings.SOURCE
IS_WEB = SOURCE.startswith(("http://", "https://"))
WEB_TIMEOUT = 3
REUSE_SECONDS = 0.8          # several pages open at once share one request
STALE_AFTER = 60             # older than this means the receiver stopped

_cache = {}                  # name -> (time read, data)
_lock = threading.Lock()


def location(name):
    """Where a file is, as a text for messages."""
    return SOURCE.rstrip("/") + "/" + name


def read(name):
    """One JSON file as a dictionary, or {} when it cannot be read."""
    if not IS_WEB:
        try:
            return json.loads((Path(SOURCE) / name).read_text())
        except (OSError, ValueError):
            return {}
    now = time.monotonic()
    with _lock:
        cached = _cache.get(name)
        if cached and now - cached[0] < REUSE_SECONDS:
            return cached[1]
    try:
        request = urllib.request.Request(location(name), headers=settings.AGENT)
        with urllib.request.urlopen(request, timeout=WEB_TIMEOUT) as answer:
            data = json.loads(answer.read())
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    with _lock:
        _cache[name] = (now, data)
    return data


def aircraft():
    """The aircraft list and the time it was written, or ([], 0)."""
    data = read("aircraft.json")
    try:
        return list(data.get("aircraft") or []), float(data.get("now") or 0)
    except (TypeError, ValueError):
        return [], 0.0


def fresh():
    """True while the receiver keeps writing new data."""
    _, written = aircraft()
    return bool(written) and time.time() - written < STALE_AFTER
