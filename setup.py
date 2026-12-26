#!/usr/bin/env python3
"""Asks for the owner's settings and starts the website. Run it again to change an answer.

    python3 setup.py                 ask everything, then install and start
    python3 setup.py --settings-only ask everything, but install nothing
    python3 setup.py --result        only show if the website runs

Or change one thing, and leave everything else alone:

    python3 setup.py location        place of the antenna
    python3 setup.py network         phones and computers at home, or only this Pi
    python3 setup.py receiver        where the aircraft data comes from
    python3 setup.py timezone        time zone
    python3 setup.py code            show the code for the Settings page
    python3 setup.py code new        make a new code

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
from datetime import datetime
from pathlib import Path

if os.geteuid() == 0:
    raise SystemExit("Please run this without sudo: python3 setup.py")

import settings

if settings.PACKAGED and getpass.getuser() != "my-sky":
    raise SystemExit(f"Please run: {settings.RUN_SETUP}")

try:
    import keys
    import places
    import web
except ImportError as error:
    raise SystemExit(f"{error.name} is missing. Please run this first: sudo apt install python3-flask")

TIPS = """
Good to know

  - The maps and flight data come from other services, with their own terms.
    Some allow only non-commercial use. docs/CREDITS.md on GitHub names them all.

  - Positions, routes and times are approximate. Not for navigation or safety.
"""

WEB, COLLECTOR = "my-sky-web", "my-sky-collector"
UNITS = Path("/etc/systemd/system")


def stop(message):
    raise SystemExit(f"\n{message}")


def step(number, title):
    """A heading with room around it, so that each question stands alone."""
    print(f"\n\n----- {number} of 5: {title} -----\n")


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

def location(text):
    numbers = re.findall(r"-?\d+(?:\.\d+)?", text)
    if len(numbers) != 2 or re.search(r"[°'\"NSEW]", text, re.IGNORECASE):
        raise ValueError("Please enter two numbers with a comma, like 51.5074, -0.1278. South and west are negative.")
    if not settings.valid_location(*numbers):
        raise ValueError("This place does not exist. Latitude comes first, then longitude.")
    return float(numbers[0]), float(numbers[1])


# Where receivers usually keep their files, in the order they are tried.
RECEIVERS = (
    ("Glint or readsb", "/run/readsb"),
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
            data = json.loads(web.fetch(source + "aircraft.json", timeout=3)[1])
        else:
            data = json.loads((Path(source) / "aircraft.json").read_text())
        return data if time.time() - float(data.get("now") or 0) < 120 else None
    except (OSError, ValueError, AttributeError, TypeError):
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
    print("\n\nDays of history\n\n"
          "  More days give a longer history and range shape, but use more card space\n"
          "  and make the history pages slower on a busy station.\n"
          "  Quiet sky (under 20 aircraft at once): 7 days is fine.\n"
          "  Busy sky (100 or more at once): 2 or 3 days keeps the Pi quick.\n")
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
        print(f"  Your card has {free / 1e9:.1f} GB free.\n")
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
    key = keys.tidy(key)
    if key:
        works = keys.carto_works(key)
        if works is False:
            raise ValueError("CARTO does not accept this key. Please check it, or press Enter to skip it.")
        print("  The key works." if works else "  CARTO could not check the key now. Saved as it is.")
    return key


def weather_key(key):
    key = keys.tidy(key)
    if key:
        works = keys.weather_works(key)
        print("  The key works." if works else
              "  No internet to check the key. Saved as it is." if works is None else
              "  OpenWeather does not accept this key yet. A new key can take a few hours. Saved as it is.")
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


def nearest_zones(lat, lon):
    """The three time zones whose main cities are nearest, looked up on the Pi. Only a suggestion."""
    def degrees(text):
        sign, digits = (-1 if text[0] == "-" else 1), text[1:]
        whole = 2 if len(digits) in (4, 6) else 3
        return sign * (int(digits[:whole]) + int(digits[whole:whole + 2]) / 60)

    found = []
    try:
        with open("/usr/share/zoneinfo/zone1970.tab", encoding="utf-8") as lines:
            for line in lines:
                if line.startswith("#"):
                    continue
                _, place, name = line.split("\t")[:3]
                first, second = re.match(r"([+-]\d+)([+-]\d+)", place).groups()
                found.append((places.km(lat, lon, degrees(first), degrees(second)), name.strip()))
    except (OSError, AttributeError, ValueError):
        pass
    return [name for _, name in sorted(found)[:3]] or ["UTC"]


def same_clock(one, other):
    """True when two time zones show the same time today."""
    now = datetime.now()
    return settings.time_zone(one).utcoffset(now) == settings.time_zone(other).utcoffset(now)


def find_zone(lat, lon, saved=""):
    """The saved time zone or the Pi's own if it fits the place, else the nearest. Never asks."""
    own, near = saved or system_zone(), nearest_zones(lat, lon)
    found = own if own and same_clock(own, near[0]) else near[0]
    print(f"\n  Time zone: {found}. If it is wrong, change it on the Settings page.")
    return found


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
    # MALLOC_ARENA_MAX: all threads share one memory area, which saves about 11 MB.
    return f"""[Unit]
Description={title}
After=network.target

[Service]
User={getpass.getuser()}
WorkingDirectory={settings.FOLDER}
Environment=MALLOC_ARENA_MAX=1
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
            return json.loads(web.fetch(f"http://127.0.0.1:{port}/api/problems", timeout=5)[1])
        except (OSError, ValueError):
            continue
    return None


def moved_far(old, lat, lon):
    """True when the antenna really moved, not only the last digits."""
    return (settings.valid_location(old.get("latitude"), old.get("longitude"))
            and places.km(float(old["latitude"]), float(old["longitude"]), lat, lon) > 1)


def ask_location(old):
    """Place of the antenna and its time zone. Returns the answers."""
    known = settings.valid_location(old.get("latitude"), old.get("longitude"))
    before = f"{float(old['latitude'])}, {float(old['longitude'])}" if known else ""
    print("  The map shows your station exactly there, to everyone who can open the website.\n")
    lat, lon = ask("Latitude, longitude of the antenna", before, location)
    answers = {"latitude": lat, "longitude": lon}
    if before == f"{lat}, {lon}" and old.get("time_zone"):
        return answers
    answers["time_zone"] = find_zone(lat, lon, old.get("time_zone", ""))
    settings.PLACES_FILE.unlink(missing_ok=True)       # the town names of the old place
    if moved_far(old, lat, lon):
        print("  The antenna moved, so the records start again.")
        answers["records_reset"] = time.time()
    return answers


def ask_receiver(old):
    print("Looking for your receiver…\n")
    return {"source": ask("Receiver data: a folder or a web address",
                          find_receiver(old.get("source", "")), receiver_source)}


def ask_network(old):
    headless = no_screen()
    print("  y = on your phone and computers at home. Choose this if the Pi has no screen.\n"
          "  n = only on this Pi, with its own screen and keyboard.\n")
    first_time = "home_network" not in old
    home_network = ask("Open from phones and computers at home? y or n",
                       "y" if old.get("home_network") or (first_time and headless) else "n", yes_no)
    if not home_network and headless:
        print("  Note: with n, the website opens only in a browser on the Pi itself.\n"
              f"  To change this later, run: {settings.RUN_SETUP} network")
    port = old["port"] if isinstance(old.get("port"), int) else free_port()
    return {"home_network": home_network, "port": port}


LOOKUPS = ("aircraft_lookups", "route_lookups", "place_names")


def suggested_days(source):
    """7, or less when the sky is busy right now."""
    data = read_aircraft(source) or {}
    seen = sum(1 for a in data.get("aircraft", []) if "lat" in a)
    return 7 if seen < 100 else 3


def ask_rest(old, source):
    """Everything that the Settings page can change too. One Enter takes it as it is shown."""
    now = {name: old.get(name) is not False for name in settings.SWITCHES}
    keep = old.get("days") if old.get("days") in range(1, 8) else suggested_days(source)
    on = sum(now[name] for name in LOOKUPS)
    lookups = "on" if on == len(LOOKUPS) else "some" if on else "off"
    has_keys = [name for name, key in (("map", "map_key"), ("weather", "weather_key")) if old.get(key)]
    print(f"""  History       {f"{keep} day{'' if keep == 1 else 's'}" if now['history'] else 'off'}

  Trends        {'on' if now['trends'] else 'off'}

  Flight info   {lookups}

  Extra keys    {' and '.join(has_keys) or 'none'}

  History saves where each aircraft flew, for as many days as shown. Trends are charts of
  your reception and the temperature of the Pi, from one reading every 5 minutes, saved for
  7 days. All of it stays on this Pi. The About page of the website lists everything that
  is saved.

  Flight info means the type and route of an aircraft, and town names in 3D. Types and
  routes come from My Sky's own lists on GitHub. For the town names, your location, rounded
  to about 10 km, is sent to OpenStreetMap servers.

  You can change all of this later on the Settings page.
""")
    if ask("Press Enter to accept, or type n to choose", "y", yes_no):
        return {**now, "days": keep, "map_key": old.get("map_key", ""), "weather_key": old.get("weather_key", "")}

    answers = {"days": keep}
    print("\n\nHistory\n\n  Find past flights and watch them again. Without it, past flights are not saved.\n"
          "  Your records stay, and for today and yesterday the number of flights and your range.\n")
    answers["history"] = ask("Keep a history? y or n", "y" if now["history"] else "n", yes_no)
    if answers["history"]:
        days_advice(source)
        answers["days"] = ask("Days of history to keep, 1 to 7", str(keep), days)
    print("\n\nTrends\n\n  Charts of your reception and the temperature of the Pi. They save one reading every\n"
          "  5 minutes, for 7 days. Without them, nothing is saved for charts.\n")
    answers["trends"] = ask("Keep trends? y or n", "y" if now["trends"] else "n", yes_no)
    print("\n\nFlight info\n\n  Without it, aircraft show a plain shape and no route.\n")
    wanted = ask("Look up aircraft and routes online? y or n", "y" if on else "n", yes_no)
    # The Settings page has a switch for each. An unchanged answer keeps them as they are.
    answers.update({name: now[name] for name in LOOKUPS} if wanted == bool(on) else dict.fromkeys(LOOKUPS, wanted))
    print("\n\nExtra keys\n\n  The map works without a key, using OpenStreetMap. A free CARTO key gives a cleaner\n"
          "  map with a proper dark version. See the install guide, step 4.\n")
    answers["map_key"], answers["weather_key"] = old.get("map_key", ""), old.get("weather_key", "")
    if ask("Add or change keys? y or n", "n", yes_no):
        answers["map_key"] = ask_key("CARTO key (Enter to skip)", answers["map_key"], map_key)
        answers["weather_key"] = ask_key("OpenWeather key (Enter to skip)", answers["weather_key"], weather_key)
    return answers


def show_code():
    print(f"\nYour code for the Settings page: {settings.CODE}\n\n"
          f"  To see it again:   {settings.RUN_SETUP} code\n"
          f"  To make a new one: {settings.RUN_SETUP} code new\n")


def change_one(what):
    """Change one thing, for example: my-sky-setup location."""
    old = settings.read_json(settings.SETTINGS_FILE, {})
    if not settings.HAS_LOCATION:
        stop(f"Please run the whole setup first: {settings.RUN_SETUP}")
    if what[0] == "code":
        if what[1:] == ["new"] or not settings.CODE:
            settings.change(code=settings.new_code())
            settings.refresh()
        return show_code()
    if what[0] == "location":
        settings.change(**ask_location(old))
    elif what[0] == "network":
        settings.change(**ask_network(old))
    elif what[0] == "receiver":
        settings.change(**ask_receiver(old))
    elif what[0] == "timezone":
        settings.change(time_zone=ask("Time zone", settings.TIME_ZONE.key, settings.tidy_zone))
    print("\nSaved.")
    settings.refresh()
    if not settings.PACKAGED:
        sudo("systemctl", "restart", WEB, COLLECTOR)
        show_result(settings.PORT, settings.HOME_NETWORK)


def main():
    install_it = "--settings-only" not in sys.argv[1:]
    if re.search(r'[%"\\$\n]', str(settings.FOLDER)):
        stop("The folder name has a character that does not work. Please use a simple name, like my-sky.")

    old = settings.read_json(settings.SETTINGS_FILE, {})
    if not old:
        print(TIPS)
    print("\nMy Sky setup: five short steps. Press Enter to keep the answer in [brackets].")
    step(1, "Place of your antenna")
    answers = ask_location(old)
    step(2, "Name")
    answers["name"] = ask("Station name", old.get("name", "My Sky"), settings.tidy_name)
    step(3, "Where will you open the website?")
    answers.update(ask_network(old))
    step(4, "Receiver")
    answers.update(ask_receiver(old))
    step(5, "Your settings" if old else "Recommended settings")
    answers.update(ask_rest(old, answers["source"]))
    answers["code"] = old.get("code") or settings.new_code()

    settings.change(**answers)
    settings.refresh()
    (settings.DATA / "admin-key.txt").unlink(missing_ok=True)     # versions before 0.9.6

    if not install_it:
        print("\n\nSaved. Starting the website…" if settings.PACKAGED else "\nSaved. Nothing was installed or started.")
        return

    install()
    show_result(settings.PORT, settings.HOME_NETWORK)
    show_code()


def show_result(port, home_network):
    """Wait for the website and print its address."""
    problems = running(port)
    if problems is None:
        stop(f"The website did not start. This shows why: sudo journalctl -u {WEB} -n 20")
    for problem in problems:
        print(f"\n{problem}")
    if home_network:
        ip = lan_ip()
        print("\n\n----- Done -----\n" if ip else f"\nDone. Open http://localhost:{port} on this Pi.")
        if ip:
            print(f"Open this on your phone or computer at home: http://{ip}:{port}")
            print(f"On the Pi itself: http://localhost:{port}")
    else:
        print(f"\nDone. Open http://localhost:{port} in a browser on this Pi.")
        print(f"Phones and computers cannot open it. To allow them, run: {settings.RUN_SETUP} network")


if __name__ == "__main__":
    try:
        options = sys.argv[1:]
        if options == ["--result"]:
            show_result(settings.PORT, settings.HOME_NETWORK)
            if settings.CODE:
                show_code()
        elif options in (["location"], ["network"], ["receiver"], ["timezone"], ["code"], ["code", "new"]):
            change_one(options)
        elif options not in ([], ["--settings-only"]):
            raise SystemExit(__doc__)
        else:
            main()
    except (KeyboardInterrupt, EOFError):
        stop(f"Stopped. Run this again when you are ready: {settings.RUN_SETUP}")
