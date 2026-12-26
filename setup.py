#!/usr/bin/env python3
"""Asks for the three things that My Sky cannot know, and starts the website. The rest is on its Settings page.

    python3 setup.py                 ask, then install and start
    python3 setup.py --settings-only ask, but install nothing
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
    import places
    import web
except ImportError as error:
    raise SystemExit(f"{error.name} is missing. Please run this first: sudo apt install python3-flask")

WEB, COLLECTOR = "my-sky-web", "my-sky-collector"
UNITS = Path("/etc/systemd/system")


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

def location(text):
    numbers = re.findall(r"-?\d+(?:\.\d+)?", text)
    if len(numbers) != 2 or re.search(r"[°'\"NSEW]", text, re.IGNORECASE):
        raise ValueError("Please enter two numbers with a comma, like 51.5074, -0.1278. South and west are negative.")
    if not settings.valid_location(*numbers):
        raise ValueError("This place does not exist. Latitude comes first, then longitude.")
    return float(numbers[0]), float(numbers[1])


# Where receivers usually keep their files, in the order they are tried.
RECEIVERS = (
    ("readsb", "/run/readsb"),
    ("dump1090-fa", "/run/dump1090-fa"),
    ("ultrafeeder", "http://127.0.0.1:8080/data/"),
)
GLINT = "https://github.com/darshan64-bit/glint"


def tidy_source(text):
    """A folder or a web address of the receiver's files, without aircraft.json."""
    text = text.strip()
    if text.endswith("aircraft.json"):
        text = text[:-len("aircraft.json")]
    if text.startswith(("http://", "https://")):
        return text if text.endswith("/") else text + "/"
    return text.rstrip("/") or "/"


def read_file(source, name):
    """One of the receiver's files there, or nothing when it cannot be read."""
    try:
        if source.startswith(("http://", "https://")):
            data = json.loads(web.fetch(source + name, timeout=3)[1])
        else:
            data = json.loads((Path(source) / name).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def has_data(source):
    """True when fresh aircraft data can be read there."""
    try:
        return time.time() - float(read_file(source, "aircraft.json").get("now") or 0) < 120
    except (TypeError, ValueError):
        return False


def find_receiver(old):
    """The place that is saved if it still works, else the first one with data. Says what was found."""
    for name, source in ((("your receiver", old),) if old else ()) + RECEIVERS:
        if not has_data(source):
            continue
        if read_file(source, "receiver.json").get("decoder") == "Glint":
            print(f"  Found Glint at {source}.")
            if source == "/run/readsb":
                print("  The folder is called readsb, and that is right: Glint uses this name so that other\n"
                      "  programs work with it too.")
        else:
            print(f"  Found {name} at {source}.")
        return source
    print("  No decoder is running here yet. If yours is on another computer or in Docker, type its folder\n"
          "  or web address. If you have none, press Enter and install one later, for example Glint:\n"
          f"  {GLINT}")
    return old or "/run/readsb"


def receiver_source(text):
    source = tidy_source(text)
    if not source.startswith(("/", "http://", "https://")):
        raise ValueError("Please enter a folder like /run/readsb or an address like http://127.0.0.1:8080/data/")
    if not has_data(source):
        print("  No aircraft data there right now. The website shows a message until it arrives.")
    return source


def yes_no(text):
    if text.lower() not in ("y", "yes", "n", "no"):
        raise ValueError("Please type y or n.")
    return text.lower().startswith("y")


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
    print(f"  Time zone: {found}")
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
    # MALLOC_...: all threads share one memory area, and memory that is no longer needed goes back to the Pi. This saves
    # about 13 MB.
    return f"""[Unit]
Description={title}
After=network.target

[Service]
User={getpass.getuser()}
WorkingDirectory={settings.FOLDER}
Environment=MALLOC_ARENA_MAX=1 MALLOC_MMAP_THRESHOLD_=65536 MALLOC_TRIM_THRESHOLD_=65536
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
    print("  Two numbers, like 51.5074, -0.1278. Google Maps shows them when you press long on your roof,\n"
          "  or right-click it. Everyone who can open the website sees your station there. You can hide\n"
          "  the mark later, on the Settings page.\n")
    lat, lon = ask("Latitude, longitude", before, location)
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
    return {"source": ask("Press Enter to use it, or type a folder or web address",
                          find_receiver(old.get("source", "")), receiver_source)}


def ask_network(old):
    print("  y = on your phones and computers at home.\n"
          "  n = only on this Pi, with its own screen and keyboard.\n")
    return {"home_network": ask("Open from phones and computers at home? y or n", "y" if old.get("home_network") else "n", yes_no)}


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
    print("\nMy Sky setup: three questions. Press Enter to take the answer in [brackets].")
    print("\n1 of 3   Where is your antenna?\n")
    answers = ask_location(old)
    print("\n2 of 3   What is your station called?\n")
    answers["name"] = ask("Name", old.get("name", "My Sky"), settings.tidy_name)
    print("\n3 of 3   Which decoder receives the aircraft?\n")
    answers.update(ask_receiver(old))
    answers["code"] = old.get("code") or settings.new_code()
    if not old:
        # Only the live map, until the owner has seen the Settings page and saved it: nothing is kept or looked up before.
        answers.update(home_network=True, port=free_port(), welcome=True, **dict.fromkeys(settings.ASKED_FIRST, False))

    settings.change(**answers)
    settings.refresh()
    (settings.DATA / "admin-key.txt").unlink(missing_ok=True)     # versions before 0.9.6

    if not install_it:
        print("\nSaved. Starting the website…" if settings.PACKAGED else "\nSaved. Nothing was installed or started.")
        return

    install()
    show_result(settings.PORT, settings.HOME_NETWORK)


def show_result(port, home_network):
    """Wait for the website, print its address and how to go on there."""
    problems = running(port)
    if problems is None:
        stop(f"The website did not start. This shows why: sudo journalctl -u {WEB} -n 20")
    for problem in problems:
        print(f"\n{problem}")
    ip = lan_ip() if home_network else None
    where = "on your phone or computer at home" if ip else "in a browser on this Pi"
    print("\n\nDone. My Sky is running.\n")
    print(f"One last step: open this link {where}, and enter the code there.\n" if settings.WELCOME else f"Open it {where}. The code is for the Settings page.\n")
    print(f"    Link   http://{ip or 'localhost'}:{port}")
    print(f"    Code   {settings.CODE}\n")
    if settings.WELCOME:
        print("There you turn on what you like: the history, the heatmap, aircraft types, routes. Until then\n"
              "My Sky shows only the live map.\n")
    print(f"To see the code again, run: {settings.RUN_SETUP} code\n")
    if not home_network:
        print(f"Phones and computers cannot open it. To allow them, run: {settings.RUN_SETUP} network\n")


if __name__ == "__main__":
    try:
        options = sys.argv[1:]
        if options == ["--result"]:
            show_result(settings.PORT, settings.HOME_NETWORK)
        elif options in (["location"], ["network"], ["receiver"], ["timezone"], ["code"], ["code", "new"]):
            change_one(options)
        elif options not in ([], ["--settings-only"]):
            raise SystemExit(__doc__)
        else:
            main()
    except (KeyboardInterrupt, EOFError):
        stop(f"Stopped. Run this again when you are ready: {settings.RUN_SETUP}")
