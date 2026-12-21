#!/usr/bin/env python3
"""Asks for the owner's settings and starts the website. Run it again to change an answer.

    python3 setup.py                 ask everything, then install and start
    python3 setup.py --settings-only ask everything, but install nothing
    python3 setup.py --result        only show if the website runs

The Debian package starts this file with: sudo my-sky-setup
"""

import getpass
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

if os.geteuid() == 0:
    raise SystemExit("Please run this without sudo: python3 setup.py")

import settings

if settings.PACKAGED and getpass.getuser() != "my-sky":
    raise SystemExit(f"Please run: {settings.RUN_SETUP}")

try:
    import places
    import requests
except ImportError as error:
    raise SystemExit(f"{error.name} is missing. Please run this first: sudo apt install python3-flask python3-requests")

RULES = """
PLEASE READ THIS FIRST

 - For personal use at home, on your own local network.
 - Commercial use is strictly not allowed.
 - The maps and flight data come from other services. Their limits and terms
   can change at any time. Please use them fairly.
 - Do not open the website to the internet. Some features may stop working.
 - Please keep the credits. Adding airline logos can break copyright.
 - Use a high endurance SD card. My Sky writes to the card all the time, which
   can wear out a cheap or badly prepared card.

The README and the LICENSE file have the details.
"""

WEB, COLLECTOR = "my-sky-web", "my-sky-collector"
UNITS = Path("/etc/systemd/system")
AGENT = settings.AGENT


def stop(message):
    raise SystemExit(f"\n{message}")


def ask(question, old="", check=lambda text: text, shown=None):
    """Ask until the answer is usable. Enter keeps the old answer."""
    hint = f" [{shown or old}]" if old else ""
    while True:
        answer = input(f"{question}{hint}: ").strip() or old
        try:
            return check(answer)
        except ValueError as error:
            print(f"  {error}")


# ---------- Checks of the answers ----------

def station_name(text):
    if not 1 <= len(text) <= 30 or not text.isprintable():
        raise ValueError("Please enter a name of 1 to 30 characters.")
    return text


def location(text):
    numbers = re.findall(r"-?\d+(?:\.\d+)?", text)
    if len(numbers) != 2 or re.search(r"[°'\"NSEW]", text, re.IGNORECASE):
        raise ValueError("Please enter two numbers with a comma, like 51.5074, -0.1278. South and west are negative.")
    if not settings.valid_location(*numbers):
        raise ValueError("This place does not exist. Latitude comes first, then longitude.")
    return float(numbers[0]), float(numbers[1])


def zone(text):
    if settings.time_zone(text).key != text:
        raise ValueError("I do not know that time zone. Examples: Europe/London, America/New_York, Asia/Tokyo.")
    return text


# Where receivers usually keep their files, in the order they are tried.
RECEIVERS = (
    ("readsb", "/run/readsb"),
    ("dump1090-fa (PiAware)", "/run/dump1090-fa"),
    ("ultrafeeder or adsb.im", "http://127.0.0.1:8080/data/"),
)


def tidy_source(text):
    """A folder or a web address of the receiver's files, without aircraft.json."""
    text = text.strip()
    if text.endswith("aircraft.json"):
        text = text[:-len("aircraft.json")]
    if text.startswith(("http://", "https://")):
        return text if text.endswith("/") else text + "/"
    return text.rstrip("/") or "/"


def read_aircraft(source):
    """The receiver's aircraft.json there, or None when it cannot be read or is old."""
    try:
        if source.startswith(("http://", "https://")):
            data = requests.get(source + "aircraft.json", headers=AGENT, timeout=3).json()
        else:
            data = json.loads((Path(source) / "aircraft.json").read_text())
        return data if time.time() - float(data.get("now") or 0) < 120 else None
    except (OSError, ValueError, AttributeError, TypeError, requests.RequestException):
        return None


def has_data(source):
    """True when fresh aircraft data can be read there."""
    return read_aircraft(source) is not None


def find_receiver(old):
    """The saved place if it still works, else the first place with data."""
    if old and has_data(old):
        print(f"  Your receiver still works at {old}. Press Enter to keep it.")
        return old
    for name, source in RECEIVERS:
        if has_data(source):
            print(f"  Found {name} at {source}. Press Enter to use it.")
            return source
    print("  No receiver found yet. If yours is somewhere else, enter its folder or address.")
    return old or "/run/readsb"


def receiver_source(text):
    source = tidy_source(text)
    if not source.startswith(("/", "http://", "https://")):
        raise ValueError("Please enter a folder like /run/readsb or an address like http://127.0.0.1:8080/data/")
    if not has_data(source):
        print("  No aircraft data there right now. It is saved anyway: the website shows a message until data arrives.")
    return source


# Measured on a real station: each aircraft in view all day adds about 2.5 MB a day.
MB_PER_AIRCRAFT_DAY = 2.5


def days_advice(source):
    """Explain the choice of days with the traffic right now and the free space."""
    print("\nHow many days of flights to keep?\n"
          "  More days give a longer history and range shape, but use more card space\n"
          "  and make the history pages slower on a busy station.\n"
          "  Quiet sky (under 20 aircraft at once): 7 days is fine.\n"
          "  Busy sky (100 or more at once): 2 or 3 days keeps the Pi quick.")
    data = read_aircraft(source)
    if data:
        seen = sum(1 for a in data.get("aircraft", []) if "lat" in a)
        if seen:
            week = seen * MB_PER_AIRCRAFT_DAY * 7
            print(f"  Right now your receiver sees {seen} aircraft with a position. If it is this busy")
            print(f"  all day, 7 days need about {week:,.0f} MB. Traffic changes during the day.")
        else:
            print("  No aircraft in view right now, so the space cannot be estimated. As a guide,\n"
                  "  a busy station with 100 aircraft at once needs about 2 GB for 7 days.")
    try:
        free = shutil.disk_usage(settings.DATA if settings.DATA.exists() else settings.FOLDER).free
        print(f"  Your card has {free / 1e9:.1f} GB free.")
    except OSError:
        pass


def days(text):
    if text not in [str(n) for n in range(1, 8)]:
        raise ValueError("Please enter a number from 1 to 7.")
    return int(text)


def no_screen():
    """True when this Pi is set up from another computer or has no desktop."""
    if os.environ.get("SSH_CONNECTION"):
        return True
    try:
        # sudo hides SSH_CONNECTION, but "who -m" still shows where the login comes from.
        login = subprocess.run(["who", "-m"], capture_output=True, text=True, timeout=5).stdout
        if re.search(r"\((?!:)[^)]+\)", login):
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        target = subprocess.run(["systemctl", "get-default"], capture_output=True,
                                text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return target != "graphical.target"


def yes_no(text):
    if text.lower() not in ("y", "yes", "n", "no"):
        raise ValueError("Please type y or n.")
    return text.lower().startswith("y")


def map_key(key):
    """Compare a map tile with the one CARTO sends for no key at all."""
    tile = "https://basemaps.cartocdn.com/rastertiles/voyager/3/4/3.png"
    if not key:
        print("  No key: the map uses OpenStreetMap. You can add a CARTO key later.")
        return ""
    try:
        without = requests.get(tile, headers=AGENT, timeout=15)
        with_key = requests.get(tile, params={"key": key}, headers=AGENT, timeout=15)
        if with_key.status_code in (401, 403) or (with_key.ok and with_key.content == without.content):
            raise ValueError("CARTO does not accept this key. Please check it, or press Enter to skip it.")
        print("  The key works." if with_key.ok else "  CARTO could not check the key now. Saved as it is.")
    except requests.RequestException:
        print("  No internet to check the key. Saved as it is.")
    return key


def weather_key(key):
    if not key:
        return ""
    try:
        reply = requests.get("https://tile.openweathermap.org/map/clouds_new/1/1/1.png",
                             params={"appid": key}, headers=AGENT, timeout=15)
        print("  The key works." if reply.ok else
              "  OpenWeather does not accept this key yet. A new key can take a few hours. Saved as it is.")
    except requests.RequestException:
        print("  No internet to check the key. Saved as it is.")
    return key


def ask_key(question, old, check):
    """Ask for a map key. A minus sign removes the stored one."""
    old_shown = f"{old[:4]}…, type - to remove it" if old else ""
    refused = False
    while True:
        answer = input(f"{question}{f' [{old_shown}]' if old else ''}: ").strip()
        if answer == "-" or (refused and not answer):
            answer = ""
        else:
            answer = answer or old
        try:
            return check(answer)
        except ValueError as error:
            print(f"  {error}")
            refused = True


# ---------- Guesses ----------

def system_zone():
    """Time zone of the Pi, or nothing if it was never set."""
    link = os.path.realpath("/etc/localtime")
    name = link.split("/zoneinfo/", 1)[1] if "/zoneinfo/" in link else ""
    return "" if name in ("", "UTC", "Etc/UTC", "Universal", "GMT", "Etc/GMT") else name


def zone_at(lat, lon):
    """Time zone of a place, from Open-Meteo. Asks with a location rounded to about 10 km."""
    try:
        reply = requests.get("https://api.open-meteo.com/v1/forecast", headers=AGENT, timeout=15, params={
            "latitude": f"{lat:.1f}", "longitude": f"{lon:.1f}", "timezone": "auto"})
        return zone(reply.json()["timezone"])
    except (requests.RequestException, KeyError, TypeError, ValueError):
        return nearest_zone(lat, lon)


def nearest_zone(lat, lon):
    """Time zone whose main city is nearest. Only a suggestion."""
    def degrees(text):
        sign, digits = (-1 if text[0] == "-" else 1), text[1:]
        whole = 2 if len(digits) in (4, 6) else 3
        return sign * (int(digits[:whole]) + int(digits[whole:whole + 2]) / 60)

    best = (float("inf"), "UTC")
    try:
        for line in open("/usr/share/zoneinfo/zone1970.tab", encoding="utf-8"):
            if line.startswith("#"):
                continue
            _, place, name = line.split("\t")[:3]
            first, second = re.match(r"([+-]\d+)([+-]\d+)", place).groups()
            best = min(best, (places.km(lat, lon, degrees(first), degrees(second)), name.strip()))
    except (OSError, AttributeError, ValueError):
        pass
    return best[1]


# ---------- Saving and starting ----------

def lan_ip():
    """Address of this Pi on the home network, or None without a network."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as test:
        try:
            test.connect(("192.0.2.1", 9))     # sends nothing, only finds the own address
            return test.getsockname()[0]
        except OSError:
            return None


def is_free(address, port):
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            test.bind((address, port))
            return True
        except OSError:
            return False


def free_port(first=5000):
    """The first port that no other program uses."""
    addresses = [a for a in ("127.0.0.1", lan_ip()) if a]
    for port in range(first, first + 50):
        if all(is_free(address, port) for address in addresses):
            return port
    stop("No free port was found between 5000 and 5049.")


def unit(title, script, restart):
    # Exit code 3 means that the program stopped on purpose, with a message.
    return f"""[Unit]
Description={title}
After=network.target

[Service]
User={getpass.getuser()}
WorkingDirectory={settings.FOLDER}
ExecStart="{sys.executable}" "{settings.FOLDER / script}"
Restart=always
RestartSec={restart}
RestartPreventExitStatus=3

[Install]
WantedBy=multi-user.target
"""


def sudo(*command, text=None):
    result = subprocess.run(["sudo", *command], input=text, text=True, stdout=subprocess.DEVNULL)
    if result.returncode:
        stop(f"This command did not work: sudo {' '.join(command)}")


def install():
    """Start both programs now and after every restart of the Pi."""
    print("\nStarting the website. Linux may ask for your password.")
    for name, text in (
        (WEB, unit("My Sky website", "app.py", 10)),
        (COLLECTOR, unit("My Sky flight history", "collector.py", 10)),
    ):
        sudo("tee", str(UNITS / f"{name}.service"), text=text)
    sudo("systemctl", "daemon-reload")
    sudo("systemctl", "enable", "--quiet", WEB, COLLECTOR)
    sudo("systemctl", "restart", WEB, COLLECTOR)


def running(port):
    """Messages of the website once it answers, or None if it does not."""
    for _ in range(30):
        time.sleep(1)
        try:
            return requests.get(f"http://127.0.0.1:{port}/api/problems", timeout=5).json()
        except (requests.RequestException, ValueError):
            continue
    return None


def main():
    install_it = "--settings-only" not in sys.argv[1:]
    if re.search(r'[%"\\$\n]', str(settings.FOLDER)):
        stop("The folder name has a character that does not work. Please use a simple name, like my-sky.")

    old = settings.read_json(settings.SETTINGS_FILE, {})
    if not old.get("agreed"):
        print(RULES)
        if not ask("Do you agree? y or n", check=yes_no):
            stop("Nothing was installed.")
    print("\nMy Sky setup. Press Enter to keep the answer in [brackets].\n")
    answers = {"agreed": True, "name": ask("Station name", old.get("name", "My Sky"), station_name)}

    before = f"{settings.LATITUDE}, {settings.LONGITUDE}" if settings.HAS_LOCATION else ""
    lat, lon = ask("Latitude, longitude of the antenna", before, location)
    answers.update(latitude=lat, longitude=lon)
    moved = before != f"{lat}, {lon}"
    guess = (not moved and old.get("time_zone")) or system_zone() or zone_at(lat, lon)
    if guess:
        print(f"  Your time zone looks like {guess}. Press Enter if it is right.")
    answers["time_zone"] = ask("Time zone", guess, zone)

    print("\nThe map works without a key, using OpenStreetMap. A free CARTO key gives a\n"
          "  cleaner map with a proper dark version. See the install guide, step 4.")
    answers["map_key"] = ask_key("CARTO key (Enter to skip)", old.get("map_key", ""), map_key)
    answers["weather_key"] = ask_key("OpenWeather key (Enter to skip)", old.get("weather_key", ""), weather_key)

    print("\nLooking for your receiver…")
    answers["source"] = ask("Receiver data: a folder or a web address",
                            find_receiver(old.get("source", "")), receiver_source)
    days_advice(answers["source"])
    answers["days"] = ask("Days of history to keep, 1 to 7", str(settings.KEEP_DAYS), days)

    headless = no_screen()
    print("\nWhere will you open the website?\n"
          "  y = on your phone and computers at home. Choose this if the Pi has no screen.\n"
          "  n = only on this Pi, with its own screen and keyboard.")
    if headless:
        print("  This Pi seems to have no screen of its own, so y is suggested.")
    first_time = "home_network" not in old
    home_network = ask("Open from phones and computers at home? y or n",
                       "y" if settings.HOME_NETWORK or (first_time and headless) else "n", yes_no)
    if not home_network and headless:
        print("  Note: with n, the website opens only in a browser on the Pi itself.\n"
              f"  To change this later, run: {settings.RUN_SETUP}")
    port = settings.PORT if isinstance(old.get("port"), int) else free_port()
    answers.update(home_network=home_network, port=port)

    settings.save(settings.SETTINGS_FILE, answers)
    (settings.DATA / "admin-key.txt").unlink(missing_ok=True)     # versions before 0.9.6

    if moved or not settings.PLACES_FILE.exists():
        print("\nLooking for towns and airports near you. This can take a few minutes…", flush=True)
        settings.PLACES_FILE.unlink(missing_ok=True)       # the old names are of the old place
        found = places.nearby(lat, lon)
        if found is None:
            print("  OpenStreetMap is busy now. The website tries again by itself, first in 5 minutes.\n"
                  "  Until then the 3D view works without names.")
        else:
            settings.save(settings.PLACES_FILE, found)
            print(f"  Found {len(found)}: {', '.join(p[0] for p in found[:6])}…" if found else "  None found.")

    if not install_it:
        print("\nSaved." if settings.PACKAGED else "\nSaved. Nothing was installed or started.")
        return

    install()
    show_result(port, home_network)


def show_result(port, home_network):
    """Wait for the website and print its address."""
    problems = running(port)
    if problems is None:
        stop(f"The website did not start. This shows why: sudo journalctl -u {WEB} -n 20")
    for problem in problems:
        print(f"\n{problem}")
    if home_network:
        ip = lan_ip()
        print("\nDone." if ip else f"\nDone. Open http://localhost:{port} on this Pi.")
        if ip:
            print(f"Open this on your phone or computer at home: http://{ip}:{port}")
            print(f"On the Pi itself: http://localhost:{port}")
    else:
        print(f"\nDone. Open http://localhost:{port} in a browser on this Pi.")
        print(f"Phones and computers cannot open it. To allow them, run: {settings.RUN_SETUP}")


if __name__ == "__main__":
    try:
        if "--result" in sys.argv[1:]:
            show_result(settings.PORT, settings.HOME_NETWORK)
        else:
            main()
    except (KeyboardInterrupt, EOFError):
        stop(f"Stopped. Run this again when you are ready: {settings.RUN_SETUP}")
