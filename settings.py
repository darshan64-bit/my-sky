"""The owner's answers from setup.py, and where everything is stored.

With git, everything personal is in the data folder next to this file, which git
ignores. The Debian package keeps it in /var/lib/my-sky.
"""

import json
import math
import os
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
NO_READSB = "There is no data from the receiver. Please check that it is connected and that readsb, dump1090-fa or ultrafeeder is running."
RUN_SETUP = "sudo my-sky-setup" if PACKAGED else "python3 setup.py"
RUN_UPDATE = "sudo my-sky-update" if PACKAGED else "git pull, then python3 setup.py"
LATEST_RELEASE = "https://github.com/darshan64-bit/my-sky/releases/latest"
CHANGES_FILE = "https://raw.githubusercontent.com/darshan64-bit/my-sky/v{version}/docs/CHANGES.md"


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


_saved = read_json(SETTINGS_FILE, {})
if not isinstance(_saved, dict):
    _saved = {}

HAS_LOCATION = valid_location(_saved.get("latitude"), _saved.get("longitude"))
LATITUDE = float(_saved["latitude"]) if HAS_LOCATION else None
LONGITUDE = float(_saved["longitude"]) if HAS_LOCATION else None
# What the page shows: rounded to about 1 km, so it does not reveal the house.
PUBLIC_LATITUDE = round(LATITUDE, 2) if HAS_LOCATION else None
PUBLIC_LONGITUDE = round(LONGITUDE, 2) if HAS_LOCATION else None

STATION_NAME = str(_saved.get("name") or "My Sky")
MAP_KEY = str(_saved.get("map_key") or "")
WEATHER_KEY = str(_saved.get("weather_key") or "")
HOME_NETWORK = _saved.get("home_network") is True
TIME_ZONE = time_zone(_saved.get("time_zone"))
PORT = _saved.get("port") if isinstance(_saved.get("port"), int) else 5000
# Where the receiver's files are: a folder, or a web address ending in /data/.
SOURCE = str(_saved.get("source") or "/run/readsb")
# Days of history to keep, 1 to 7.
KEEP_DAYS = _saved.get("days") if _saved.get("days") in range(1, 8) else 7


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
