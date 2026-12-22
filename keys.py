"""Checks the optional map and weather keys, for setup.py and the Settings page."""

import requests

import settings

TIMEOUT = 15
TILE = "https://basemaps.cartocdn.com/rastertiles/voyager/3/4/3.png"
CLOUDS = "https://tile.openweathermap.org/map/clouds_new/1/1/1.png"


def tidy(key):
    """The key without spaces around it, or ValueError when it cannot be one."""
    key = str(key).strip()
    if len(key) > 300 or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("This does not look like a key. Please copy it again.")
    return key


def carto_works(key):
    """True or False, or None when CARTO could not say.

    Compares a map tile with the one that CARTO sends for no key at all.
    """
    try:
        without = requests.get(TILE, headers=settings.AGENT, timeout=TIMEOUT)
        with_key = requests.get(TILE, params={"key": key}, headers=settings.AGENT, timeout=TIMEOUT)
    except requests.RequestException:
        return None
    if with_key.status_code in (401, 403) or (with_key.ok and with_key.content == without.content):
        return False
    return True if with_key.ok else None


def weather_works(key):
    """True or False, or None when OpenWeather could not say. A new key can take a few hours."""
    try:
        return requests.get(CLOUDS, params={"appid": key}, headers=settings.AGENT, timeout=TIMEOUT).ok
    except requests.RequestException:
        return None
