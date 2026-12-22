"""Names of towns and airports for the 3D view, found once for the owner's location."""

import math
import re
import time

import requests

import settings

OVERPASS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


def km(lat1, lon1, lat2, lon2):
    a1, a2, d = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    h = math.sin((a2 - a1) / 2) ** 2 + math.cos(a1) * math.cos(a2) * math.sin(d / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def nearby(lat, lon):
    """Towns and airports around the station, from OpenStreetMap. None if it did not answer.

    Asks with a location rounded to about 10 km, which is all that is needed.
    """
    here = f"{lat:.1f},{lon:.1f}"
    query = f"""[out:json][timeout:120];
(node[place=city](around:250000,{here});
 node[place=town](around:90000,{here});
 nwr[aeroway=aerodrome][iata](around:250000,{here}););
out tags center 3000;"""
    for address in OVERPASS:
        try:
            reply = requests.post(address, data={"data": query}, headers=settings.AGENT, timeout=140)
            reply.raise_for_status()
            data = reply.json()
            if data.get("remark"):
                continue       # too busy: the list is empty or not complete
            return choose(data["elements"], lat, lon)
        except (requests.RequestException, KeyError, TypeError, ValueError):
            continue
    return None


def choose(elements, lat, lon):
    """The most useful names, spread out so that they do not cover each other."""
    found = []
    for e in elements:
        tags, spot = e.get("tags", {}), e.get("center", e)
        name = tags.get("name:en") or tags.get("int_name") or tags.get("name")
        if not name or "lat" not in spot or "lon" not in spot:
            continue
        far = km(lat, lon, spot["lat"], spot["lon"])
        people = re.sub(r"\D", "", tags.get("population", "")) or 0
        airport = tags.get("aeroway") == "aerodrome"
        # A big city counts from far away, a small town only nearby.
        worth = (5.2 if airport else math.log10(max(int(people), 10000))) - far / 80
        name = name.replace('"', "").strip()
        found.append((worth, name[:40], round(spot["lat"], 3), round(spot["lon"], 3)))

    chosen = []
    for _, name, a, b in sorted(found, reverse=True):
        if all(km(a, b, p[1], p[2]) > 12 and name != p[0] for p in chosen):
            chosen.append([name, a, b])
        if len(chosen) == 24:
            break
    return chosen


def keep_trying(found):
    """Look for names until there are some, then call found(). Waits longer each time, up to a day.

    Ends when the owner switches the names off. The first try is soon, so that
    switching them on shows them within a minute or two.
    """
    wait = 20
    while settings.PLACE_NAMES and not settings.PLACES_FILE.exists():
        time.sleep(wait)
        if not settings.PLACE_NAMES:
            return
        names = nearby(settings.LATITUDE, settings.LONGITUDE)
        if names is not None and not settings.PLACES_FILE.exists():
            settings.save(settings.PLACES_FILE, names)
            found()
        wait = min(max(wait * 2, 300), 86400)
