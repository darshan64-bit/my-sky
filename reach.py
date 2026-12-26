"""The range: how far away the station heard an aircraft, in each of 72 directions, during the days that are kept.

Each saved position is read only once. After that, only the farthest distance of every hour and direction stays in
memory, a few hundred kilobytes at most, and looking again costs next to nothing.
"""

import math
import time
from array import array

DIRECTIONS = 72                 # of 5 degrees each
WIDTH = 360 / DIRECTIONS
STEP = 10                       # kilometres
ENOUGH = 12                     # directions, for a shape that means something
EARTH = 6371.0088               # kilometres
AFRESH = 7 * 86400              # seconds: then everything is read again, in case something was deleted by hand


class Range:
    """Remembers the farthest distance of every hour, so that only new positions have to be read."""

    def __init__(self, lat, lon):
        self.lat, self.lon = math.radians(lat), math.radians(lon)
        self.forget()

    def forget(self):
        """Start again from nothing."""
        self.hours, self.newest, self.began, self.points = {}, 0, time.time(), 0

    def read(self, conn, since, rest=.002):
        """Add the positions that are new, and let go of the hours before this moment."""
        if time.time() - self.began > AFRESH:
            self.forget()
        conn.execute("PRAGMA cache_size = -256")        # it reads everything once, from one end to the other
        rows = conn.execute("SELECT id, timestamp, latitude, longitude FROM positions WHERE id > ? AND timestamp >= ?", (self.newest, since))
        north, east, cos_lat, sin_lat = self.lat, self.lon, math.cos(self.lat), math.sin(self.lat)
        sin, cos, radians, atan2 = math.sin, math.cos, math.radians, math.atan2
        hour = farthest = None
        for number, (self.newest, moment, lat, lon) in enumerate(rows, 1):
            if not number % 500:
                time.sleep(rest)            # the website gets a turn
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            if moment // 3600 != hour:
                hour = moment // 3600
                farthest = self.hours.setdefault(hour, [0, array("f", bytes(4 * DIRECTIONS))])
            lat, over = radians(lat), radians(lon) - east
            there = cos(lat)
            half = sin((lat - north) / 2) ** 2 + cos_lat * there * sin(over / 2) ** 2
            km = EARTH * 2 * atan2(math.sqrt(half), math.sqrt(max(0.0, 1.0 - half)))
            bearing = math.degrees(atan2(sin(over) * there, cos_lat * sin(lat) - sin_lat * there * cos(over))) % 360
            direction = int((bearing + WIDTH / 2) // WIDTH) % DIRECTIONS
            farthest[0] += 1
            if km > farthest[1][direction]:
                farthest[1][direction] = km
        self.hours = {hour: value for hour, value in self.hours.items() if (hour + 1) * 3600 > since}
        self.points = sum(count for count, _ in self.hours.values())

    def farthest(self):
        """The farthest distance in every direction, in kilometres. 0 where nothing was heard."""
        return [max(values) for values in zip(*(value for _, value in self.hours.values()))] or [0.0] * DIRECTIONS

    def shape(self, farthest):
        """The outline for the map as (latitude, longitude), or an empty list while there are too few directions."""
        edge = [(km // STEP + .5) * STEP if km else None for km in farthest]
        if sum(km is not None for km in edge) < ENOUGH:
            return []
        # A direction or two without an aircraft lie between their neighbours. A longer gap gets the nearest known
        # direction, so that nothing is made up that would reach farther.
        for i, km in enumerate(edge):
            for step in (1, 2) if km is None else ():
                left, right = edge[i - step], edge[(i + step) % DIRECTIONS]
                if left is not None and right is not None:
                    edge[i] = (left + right) / 2
                    break
        for i, km in enumerate(edge):
            for step in range(3, DIRECTIONS // 2 + 1) if km is None else ():
                near = [v for v in (edge[i - step], edge[(i + step) % DIRECTIONS]) if v is not None]
                if near:
                    edge[i] = near[0]
                    break
        # The farthest of each direction as it is, never smoothed: every aircraft that was heard counts.
        outline = []
        for i, km in enumerate(edge):
            way, far = math.radians(i * WIDTH), (km or 0) / EARTH
            lat = math.asin(math.sin(self.lat) * math.cos(far) + math.cos(self.lat) * math.sin(far) * math.cos(way))
            lon = self.lon + math.atan2(math.sin(way) * math.sin(far) * math.cos(self.lat), math.cos(far) - math.sin(self.lat) * math.sin(lat))
            outline.append([round(math.degrees(lat), 6), round(math.degrees(lon), 6)])
        return outline
