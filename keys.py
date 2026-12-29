"""Checks the optional keys, for the Settings page."""

from urllib.parse import urlencode

import web

TILE = "https://basemaps.cartocdn.com/rastertiles/voyager/3/4/3.png"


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
        _, without = web.fetch(TILE)
        status, with_key = web.fetch(TILE + "?" + urlencode({"key": key}))
    except OSError:
        return None
    if status in (401, 403) or (status == 200 and with_key == without):
        return False
    return True if status == 200 else None
