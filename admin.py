"""Admin console: which devices use the site and how busy the Pi is.

Everything is counted in memory and starts again when the web app restarts.
Nothing is written to the SD card or the database. The console only shows
information. It cannot change anything.

Set or change the admin key with setup.py. Only its hash is stored.
"""

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

from flask import Blueprint, g, jsonify, request

import settings

KEY_FILE = settings.DATA / "admin-key.txt"
DB_FILE = settings.DB_FILE

MAX_DEVICES = 60
SESSION_SECONDS = 30 * 24 * 60 * 60
MAX_SESSIONS = 5
WRONG_KEYS_PER_ADDRESS = 5  # per hour
WRONG_KEYS_TOTAL = 30       # per hour
OTHER = "other"             # visitors without an ID: bots, scripts, first visits

SAMPLE_REUSE_SECONDS = 2
SAMPLE_OLD_SECONDS = 60

api = Blueprint("admin", __name__)
lock = threading.Lock()
load_lock = threading.Lock()
started = time.time()
devices = OrderedDict()  # ID -> what is known about the device, newest last
sessions = OrderedDict()  # hash of the session cookie -> time it ends
wrong_keys = []          # (time, address)
last_load = {"sample": None, "result": None}

# app.py replaces this with a function that describes its lookups.
lookups = dict


# ---------- Counting visitors ----------

def address():
    """The visitor's address on the network."""
    return request.remote_addr or ""


def set_cookie(response, name, value, age, strict=False):
    """Set a cookie that scripts on the page cannot read."""
    response.set_cookie(
        name, value, max_age=age, httponly=True,
        samesite="Strict" if strict else "Lax",
        secure=request.is_secure,
    )


def describe(agent):
    """Read the system and browser out of a User-Agent text."""
    systems = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
               ("Windows", "Windows PC"), ("Macintosh", "Mac"), ("CrOS", "Chromebook"),
               ("Linux", "Linux"))
    browsers = (("SamsungBrowser", "Samsung Internet"), ("Edg", "Edge"), ("OPR/", "Opera"),
                ("Firefox", "Firefox"), ("CriOS", "Chrome"), ("Chrome", "Chrome"),
                ("Safari", "Safari"))
    system = next((name for mark, name in systems if mark in agent), "Unknown device")
    browser = next((name for mark, name in browsers if mark in agent), "Unknown browser")
    return system, browser


def device_for(key, now):
    """The record of a device, created on its first request. Needs the lock."""
    if key not in devices:
        devices[key] = {
            "first": now, "last": now, "requests": 0, "bytes": 0, "work": 0.0,
            "times": deque(maxlen=200), "address": "", "agent": "",
            "model": "", "version": "", "screen": "",
        }
        while len(devices) > MAX_DEVICES:
            devices.popitem(last=False)
    devices.move_to_end(key)
    return devices[key]


@api.before_app_request
def start_timer():
    """Note when a request begins and which device sent it."""
    g.began = time.perf_counter()
    cookie = request.cookies.get("device", "")
    g.device = cookie if re.fullmatch(r"[0-9a-f]{16}", cookie) else OTHER


@api.after_app_request
def count_request(response):
    """Add a finished request to its device."""
    now = time.time()
    with lock:
        device = device_for(g.device, now)
        device["last"] = now
        device["requests"] += 1
        device["bytes"] += response.content_length or 0
        device["work"] += time.perf_counter() - g.began
        device["times"].append(now)
        device["address"] = address()
        device["agent"] = request.headers.get("User-Agent", "")[:300]

    if request.path == "/" and g.device == OTHER:
        set_cookie(response, "device", secrets.token_hex(8), 365 * 24 * 60 * 60)
    return response


@api.post("/api/hello")
def hello():
    """Details that only the page itself can read, sent when it opens."""
    data = request.get_json(silent=True)
    if g.device != OTHER and isinstance(data, dict):
        with lock:
            device = device_for(g.device, time.time())
            for name in ("model", "version", "screen"):
                device[name] = str(data.get(name) or "")[:40]
    return "", 204


# ---------- Load of the Pi ----------

def read(path):
    """Read a small system file, or return an empty text."""
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def processes():
    """CPU time used so far and memory in use, for each service."""
    page, found = os.sysconf("SC_PAGE_SIZE"), {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        fields = read(f"/proc/{entry.name}/stat").rpartition(")")[2].split()
        if len(fields) < 22:
            continue
        group = read(f"/proc/{entry.name}/cgroup").strip()
        service = re.search(r"/([^/]+)\.service", re.sub(r"user@\d+\.service", "", group))
        if service:
            name = service[1]
        else:
            name = "Logged-in sessions" if "user.slice" in group else "System"
        totals = found.setdefault(name, [0, 0])
        totals[0] += int(fields[11]) + int(fields[12])
        totals[1] += int(fields[21]) * page
    return found


def sample():
    """Read every counter that only makes sense as a difference."""
    cpu = [int(v) for v in read("/proc/stat").split("\n", 1)[0].split()[1:9]]
    disk = next((line.split() for line in read("/proc/diskstats").splitlines()
                 if " mmcblk0 " in line), None)

    def network(counter):
        return sum(int(read(f"/sys/class/net/{name}/statistics/{counter}") or 0)
                   for name in ("wlan0", "eth0"))

    return {
        "time": time.monotonic(),
        "total": sum(cpu),
        "idle": cpu[3] + cpu[4],
        "services": processes(),
        "written": int(disk[9]) * 512 if disk else 0,
        "sent": network("tx_bytes"),
        "received": network("rx_bytes"),
    }


def measure_load():
    """How busy the Pi has been since the previous reading."""
    with load_lock:
        before, now = last_load["sample"], time.monotonic()
        if before and now - before["time"] < SAMPLE_REUSE_SECONDS:
            return last_load["result"]
        if not before or now - before["time"] > SAMPLE_OLD_SECONDS:
            before = sample()
            time.sleep(1)
        after = sample()

        seconds = after["time"] - before["time"]
        ticks = max(after["total"] - before["total"], 1)
        services = []
        for name, (used, memory) in after["services"].items():
            spent = max(used - before["services"].get(name, (used, 0))[0], 0)
            services.append({"name": name, "cpu": round(spent / ticks * 100, 1),
                             "memory": memory})
        services.sort(key=lambda s: (-s["cpu"], -s["memory"]))

        last_load["sample"] = after
        last_load["result"] = {
            "cpu": round((1 - (after["idle"] - before["idle"]) / ticks) * 100, 1),
            "services": services[:12],
            "write_rate": (after["written"] - before["written"]) / seconds,
            "written": after["written"],
            "send_rate": (after["sent"] - before["sent"]) / seconds,
            "receive_rate": (after["received"] - before["received"]) / seconds,
        }
        return last_load["result"]


def pi_state():
    """Memory, temperature, storage and time since start."""
    memory = {}
    for line in read("/proc/meminfo").splitlines():
        name, value = line.split(":", 1)
        memory[name] = int(value.split()[0]) * 1024
    disk = os.statvfs("/")
    files = {}
    for name in ("", "-wal"):
        try:
            files[name] = os.stat(f"{DB_FILE}{name}").st_size
        except OSError:
            files[name] = 0
    return {
        "memory_total": memory.get("MemTotal", 0),
        "memory_used": memory.get("MemTotal", 0) - memory.get("MemAvailable", 0),
        "swap_used": memory.get("SwapTotal", 0) - memory.get("SwapFree", 0),
        "temperature": round(int(read("/sys/class/thermal/thermal_zone0/temp") or 0) / 1000, 1),
        "load": (read("/proc/loadavg").split() or ["0"])[0],
        "disk_free": disk.f_bavail * disk.f_frsize,
        "database": files[""] + files["-wal"],
        "uptime": float((read("/proc/uptime").split() or ["0"])[0]),
    }


# ---------- Signing in ----------

def make_hash(key, salt):
    """Slow hash, so that a stolen file does not reveal the key."""
    return hashlib.scrypt(key.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


def save_key(key):
    """Store the hash of a new key, readable only by this user."""
    KEY_FILE.parent.mkdir(mode=0o700, exist_ok=True)
    salt = secrets.token_bytes(16)
    temporary = KEY_FILE.with_name(".key.new")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(f"{salt.hex()} {make_hash(key, salt)}\n")
    os.replace(temporary, KEY_FILE)


def right_key(key):
    """Compare a key with the stored hash."""
    parts = read(KEY_FILE).split()
    return len(parts) == 2 and hmac.compare_digest(
        make_hash(key, bytes.fromhex(parts[0])), parts[1])


def session_id():
    """Hash of the session cookie, so memory never holds the cookie itself."""
    return hashlib.sha256(request.cookies.get("admin", "").encode()).hexdigest()


@api.post("/api/admin/session")
def sign_in():
    """Open the console with the admin key."""
    data = request.get_json(silent=True)
    key = data.get("key") if isinstance(data, dict) else None
    if not isinstance(key, str) or not 0 < len(key) <= 100:
        return jsonify({"error": "Enter the admin key."}), 400

    now, visitor = time.time(), address()
    with lock:
        wrong_keys[:] = [w for w in wrong_keys if now - w[0] < 3600]
        own = sum(w[1] == visitor for w in wrong_keys)
        if own >= WRONG_KEYS_PER_ADDRESS or len(wrong_keys) >= WRONG_KEYS_TOTAL:
            return jsonify({"error": "Too many wrong keys. Try again in an hour."}), 429
        if not right_key(key):
            wrong_keys.append((now, visitor))
            return jsonify({"error": "That key is not right."}), 403

        token = secrets.token_urlsafe(32)
        sessions[hashlib.sha256(token.encode()).hexdigest()] = now + SESSION_SECONDS
        while len(sessions) > MAX_SESSIONS:
            sessions.popitem(last=False)

    response = jsonify({"ok": True})
    set_cookie(response, "admin", token, SESSION_SECONDS, strict=True)
    return response


@api.delete("/api/admin/session")
def sign_out():
    """Lock the console on this device."""
    sessions.pop(session_id(), None)
    response = jsonify({"ok": True})
    response.delete_cookie("admin")
    return response


@api.get("/api/admin/stats")
def admin_stats():
    """Everything the console shows."""
    now = time.time()
    if sessions.get(session_id(), 0) < now:
        return jsonify({"error": "Enter the admin key."}), 401

    load = measure_load()
    with lock:
        listed = []
        for key, device in reversed(devices.items()):
            system, browser = describe(device["agent"])
            listed.append({
                **{name: device[name] for name in (
                    "requests", "bytes", "address", "model", "version", "screen")},
                "other": key == OTHER,
                "this": key == g.device and key != OTHER,
                "system": system, "browser": browser,
                "first_ago": now - device["first"],
                "last_ago": now - device["last"],
                "last_minute": sum(now - t < 60 for t in device["times"]),
                "work": round(device["work"], 1),
            })
        refused = sum(now - w[0] < 3600 for w in wrong_keys)

    response = jsonify({
        "devices": listed,
        "load": load,
        "pi": pi_state(),
        "counting_for": now - started,
        "wrong_keys": refused,
        "lookups": lookups(),
    })
    response.headers["Cache-Control"] = "no-store"
    return response
