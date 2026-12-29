"""The owner's answers from setup.py and the Settings page, and where everything is stored.

With git, everything personal is in the data folder next to this file, which git
ignores. The Debian package keeps it in /var/lib/my-sky.
"""

import json
import math
import os
import secrets
import threading
import time
from pathlib import Path
from zoneinfo import ZoneInfo

FOLDER = Path(__file__).resolve().parent
PACKAGED = FOLDER == Path("/usr/share/my-sky")     # installed from the .deb
DATA = Path("/var/lib/my-sky") if PACKAGED else FOLDER / "data"
SETTINGS_FILE = DATA / "settings.json"
PLACES_FILE = DATA / "places.json"
DB_FILE = DATA / "flights.db"

AGENT = {"User-Agent": "My-Sky-ADS-B/1.0"}     # how this program names itself to other services

NO_LOCATION = "Your location is not set."
LITTLE_SPACE = 20_000_000        # bytes: with less than this nothing can be saved for long
CARD_FULL = "The memory card is full, so new flights may not be saved. Please make some room on it."
NO_READSB = "There is no data from the receiver. Please check that it is connected and that your decoder, like Glint, readsb or ultrafeeder, is running."
RUN_SETUP = "sudo my-sky-setup" if PACKAGED else "python3 setup.py"
RUN_UPDATE = "sudo my-sky-update" if PACKAGED else "git pull, then python3 setup.py"
if os.environ.get("MY_SKY_DOCKER"):                 # see the folder docker
    RUN_SETUP, RUN_UPDATE = "docker exec my-sky my-sky-setup", "docker compose pull && docker compose up -d"
LATEST_RELEASE = "https://github.com/darshan64-bit/my-sky/releases/latest"
CHANGES_FILE = "https://raw.githubusercontent.com/darshan64-bit/my-sky/v{version}/docs/CHANGES.md"


def free_space():
    """How many bytes the card has left for My Sky."""
    try:
        disk = os.statvfs(DATA)
        return disk.f_bavail * disk.f_frsize
    except OSError:
        return LITTLE_SPACE         # nobody knows


def read_json(path, default):
    """Content of a JSON file, or the default if it cannot be read."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path, value):
    """Write a file that only this user can read, all at once."""
    DATA.mkdir(mode=0o700, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=1)
    os.replace(temporary, path)


def valid_location(lat, lon):
    """True for a possible place on earth. 0, 0 means that nothing was entered."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    return (math.isfinite(lat) and math.isfinite(lon)
            and abs(lat) <= 85 and abs(lon) <= 180 and (lat, lon) != (0, 0))


def time_zone(name):
    """The time zone of that name, or UTC if it does not exist."""
    try:
        return ZoneInfo(name)
    except (KeyError, OSError, TypeError, ValueError):
        return ZoneInfo("UTC")


MOST_DAYS = 30      # of history. 7 are recommended.

# What the owner may switch off. Everything is on until they do.
SWITCHES = ("history", "trends", "aircraft_lookups", "route_lookups", "place_names", "weather", "show_station")
# These save something or ask other services. A new installation leaves them off until the owner has said yes.
ASKED_FIRST = SWITCHES[:6]
# Off until the owner switches it on.
UPDATE_SWITCH = "update_reminder"


def tidy_name(text):
    """A station name of 1 to 30 characters, or ValueError."""
    text = str(text).strip()
    if not 1 <= len(text) <= 30 or not text.isprintable():
        raise ValueError("Please enter a name of 1 to 30 characters.")
    return text


def tidy_zone(text):
    """The name of a time zone that exists, or ValueError."""
    text = str(text).strip()
    if time_zone(text).key != text:
        raise ValueError("I do not know that time zone. Examples: Europe/London, America/New_York, Asia/Tokyo.")
    return text


def new_code():
    """A code for the Settings page, like 4827-1936."""
    digits = f"{secrets.randbelow(10 ** 8):08d}"
    return f"{digits[:4]}-{digits[4:]}"


def tidy_code(text):
    """The owner's own code: 6 to 30 letters and numbers, also with spaces and dashes between them. Or ValueError."""
    text = " ".join(str(text).split())
    plain = text.replace(" ", "").replace("-", "")
    if not (plain.isascii() and plain.isalnum() and 6 <= len(plain) <= 30) or len(set(plain)) < 4 or plain in "01234567890123456789":
        raise ValueError("Please choose 6 to 30 letters and numbers that are not easy to guess.")
    return text


def load():
    """Read the settings file. Both programs call this again when it changes."""
    global STATION_NAME, HAS_LOCATION, LATITUDE, LONGITUDE
    global MAP_KEY, ESRI_KEY, HOME_NETWORK, TIME_ZONE, PORT, SOURCE, CODE, RECORDS_RESET
    global HISTORY, HISTORY_DAYS, HISTORY_SINCE, KEEP_DAYS, TRENDS, AIRCRAFT_LOOKUPS, ROUTE_LOOKUPS, PLACE_NAMES, WEATHER
    global WELCOME, SHOW_STATION, UPDATE_REMINDER, _stamp

    _stamp = _file_stamp()
    saved = read_json(SETTINGS_FILE, {})
    if not isinstance(saved, dict):
        saved = {}

    HAS_LOCATION = valid_location(saved.get("latitude"), saved.get("longitude"))
    LATITUDE = float(saved["latitude"]) if HAS_LOCATION else None
    LONGITUDE = float(saved["longitude"]) if HAS_LOCATION else None

    STATION_NAME = str(saved.get("name") or "My Sky")
    MAP_KEY = str(saved.get("map_key") or "")
    # For sharper pictures of the ground in 3D.
    ESRI_KEY = str(saved.get("esri_key") or "")
    HOME_NETWORK = saved.get("home_network") is True
    TIME_ZONE = time_zone(saved.get("time_zone"))
    PORT = saved.get("port") if isinstance(saved.get("port"), int) else 5000
    # Where the receiver's files are: a folder, or a web address ending in /data/.
    SOURCE = str(saved.get("source") or "/run/readsb")
    CODE = str(saved.get("code") or "")
    # A new installation: every visit starts on the Settings page, until the owner has entered the code and saved.
    WELCOME = saved.get("welcome") is True

    HISTORY, TRENDS, AIRCRAFT_LOOKUPS, ROUTE_LOOKUPS, PLACE_NAMES, WEATHER, SHOW_STATION = (
        saved.get(name) is not False for name in SWITCHES)
    UPDATE_REMINDER = saved.get(UPDATE_SWITCH) is True
    # Days of history to keep. The choice is remembered while the history is off.
    HISTORY_DAYS = saved.get("days") if saved.get("days") in range(1, MOST_DAYS + 1) else 7
    # When it was last switched on again. Nothing from before that is shown.
    HISTORY_SINCE = saved.get("history_since") if isinstance(saved.get("history_since"), (int, float)) else 0
    # Days that the range covers. Without a history these are today and yesterday, see records.py.
    KEEP_DAYS = HISTORY_DAYS if HISTORY else 2
    # The records start again when this time is newer than theirs.
    RECORDS_RESET = saved.get("records_reset") if isinstance(saved.get("records_reset"), (int, float)) else 0


def _file_stamp():
    try:
        found = SETTINGS_FILE.stat()
        return found.st_mtime_ns, found.st_ino
    except OSError:
        return None


_refresh_lock = threading.Lock()


def refresh():
    """Read the settings again if the file changed. True when it did."""
    if _file_stamp() == _stamp:
        return False
    with _refresh_lock:
        if _file_stamp() == _stamp:
            return False
        load()
        return True


# Without a history a flight is deleted this long after its last signal, in seconds.
# When the aircraft comes back later than that, it is a new flight anyway.
FLIGHT_OVER = 15 * 60


def oldest_flight(now):
    """Flights with their last signal before this time are deleted, and not shown."""
    if not HISTORY:
        return now - FLIGHT_OVER
    return max(now - HISTORY_DAYS * 86400, HISTORY_SINCE - 60)


_change_lock = threading.Lock()


def change(**answers):
    """Save some settings and keep all the others."""
    with _change_lock:
        old = read_json(SETTINGS_FILE, None)
        if not isinstance(old, dict):
            if SETTINGS_FILE.exists():
                raise OSError("The settings file cannot be read, so nothing was changed.")
            old = {}
        if old.get("history") is False and answers.get("history") is True:
            answers["history_since"] = time.time()
        old.pop("weather_key", None)     # up to 0.9.34 the weather needed a key
        save(SETTINGS_FILE, {**old, **answers})


load()


def _version():
    """The installed version: from the package, or from the git tag of this folder."""
    try:
        return (FOLDER / "VERSION").read_text().strip()
    except OSError:
        pass
    try:
        import subprocess
        tag = subprocess.run(["git", "-C", str(FOLDER), "describe", "--tags", "--abbrev=0"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        return tag.lstrip("v")
    except (OSError, subprocess.SubprocessError):
        return ""


VERSION = _version()
