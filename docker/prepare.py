"""Writes the answers of compose.yml into the settings, before the programs start.

It understands the names that ultrafeeder uses, so both can share one .env file.
What is set in compose.yml always counts. Everything else is on the Settings page.
"""

import os
import sys
import time

import settings
import setup


def answer(*names):
    """The first of these variables that is set."""
    return next((os.environ[name].strip() for name in names if os.environ.get(name, "").strip()), "")


def main():
    old = settings.read_json(settings.SETTINGS_FILE, {})
    try:
        settings.DATA.mkdir(mode=0o700, exist_ok=True)
        (settings.DATA / ".test").write_text("")
        (settings.DATA / ".test").unlink()
    except OSError as error:
        sys.exit(f"My Sky cannot save in {settings.DATA}: {error}\n"
                 "Please use a volume, as in the example compose.yml. A folder must belong to the user 990.")

    lat, lon = answer("LAT", "FEEDER_LAT", "READSB_LAT"), answer("LONG", "LON", "FEEDER_LONG", "READSB_LON")
    answers = {}
    if lat or lon:
        try:
            lat, lon = setup.location(f"{lat}, {lon}")
        except ValueError as error:
            sys.exit(f"The location in compose.yml is not right. {error}")
        if (lat, lon) != (old.get("latitude"), old.get("longitude")):
            answers.update(latitude=lat, longitude=lon)
            settings.PLACES_FILE.unlink(missing_ok=True)       # the town names of the old place
            if setup.moved_far(old, lat, lon):
                answers["records_reset"] = time.time()
    elif not settings.HAS_LOCATION:
        sys.exit("Where is your antenna? Please set FEEDER_LAT and FEEDER_LONG in compose.yml, like in your ultrafeeder.")
    else:
        lat, lon = settings.LATITUDE, settings.LONGITUDE

    zone = answer("TZ", "FEEDER_TZ")
    if zone and zone != "UTC":
        try:
            answers["time_zone"] = settings.tidy_zone(zone)
        except ValueError as error:
            sys.exit(f"The time zone in compose.yml is not right. {error}")
    elif not old.get("time_zone"):
        answers["time_zone"] = setup.find_zone(lat, lon)

    # In the network of the containers, ultrafeeder is called by its name.
    answers["source"] = setup.tidy_source(answer("MY_SKY_SOURCE") or old.get("source") or "http://ultrafeeder/data/")
    if not old:
        try:
            answers["name"] = settings.tidy_name(answer("MY_SKY_NAME") or "My Sky")
        except ValueError as error:
            sys.exit(f"The name in compose.yml is not right. {error}")
        # Only the live map, until the owner has seen the Settings page and saved it: nothing is kept or looked up before.
        answers.update(welcome=True, code=settings.new_code(), **dict.fromkeys(settings.ASKED_FIRST, False))
    # In the container the website is always at port 5000. Which port the computer shows is in compose.yml.
    answers.update(home_network=True, port=5000)
    if any(old.get(name) != value for name, value in answers.items()):
        settings.change(**answers)
        settings.refresh()
    if not setup.has_data(settings.SOURCE):
        print(f"No aircraft data at {settings.SOURCE} yet. The website shows a message until it arrives.", flush=True)
    print(f"My Sky is starting. Code for the Settings page: {settings.CODE}", flush=True)


if __name__ == "__main__":
    main()
