"""ADS-B collector.

Reads the receiver's aircraft list every few seconds and stores positions,
per-aircraft summaries and flight sessions in SQLite (WAL). It is the only
program that writes to the database, and it keeps only the days that the owner
chose. The records in records.py stay.
"""

import math
import signal
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

import receiver
import records
import settings

DB_FILE = settings.DB_FILE
RECEIVER_LAT = settings.LATITUDE
RECEIVER_LON = settings.LONGITUDE

# All intervals are in seconds.
# Positions are read every SAMPLE_INTERVAL but written together: far less wear on the SD card.
SAVE_INTERVAL = 30
SAMPLE_INTERVAL = 5
CLEANUP_INTERVAL = 900
CLEANUP_NO_HISTORY = 60        # without a history, flights that are over go quickly

# Position times closer together than this are the same position. readsb rounds
# the age it reports, so they are never exactly equal.
SAME_POSITION_SECONDS = 0.5

# A position that claims to be older than this is saved with the time of now: the clock of the decoder is wrong.
OLDEST_NEWS = 120
# A Pi has no clock that runs without power. After a power cut it goes on from an old time until the internet tells it
# the right one, and then this file is there. Without internet nobody waits longer than this after the start of the Pi.
CLOCK_SET = Path("/run/systemd/timesync/synchronized")
CLOCK_PATIENCE = 180
# An aircraft can send a wrong position for a moment, for example when it loses GPS.
# A jump that needs more than this speed is held back until the next one confirms it.
FASTEST_KT = 1000
JUMP_MARGIN_NM = 15
# Old positions are deleted in steps, so that even a month at once never stops the
# recording. Very small steps would write the same pages of the card again and again:
# each step is as large as fits in about a second, and then the card rests.
CLEANUP_STEP = 2000            # the first step
CLEANUP_LARGEST = 20000
CLEANUP_SECONDS = 1.0
CLEANUP_FLIGHTS = 200          # flights in one step
CLEANUP_REST = 10              # times as long as the step took

# A flight session is a continuous period in which the receiver
# keeps seeing the same ICAO. A gap longer than this starts a new
# flight session. Callsigns are not used as the identity because
# callsigns can be reused on the same day or on another day.
LOWEST_SECONDS = 0.1           # of each round, while older flights have no lowest altitude yet
SESSION_GAP_SECONDS = settings.FLIGHT_OVER


def distance_nm(lat1, lon1, lat2, lon2):
    """Calculate great-circle distance in nautical miles."""
    radius_km = 6371.0

    lat1 = math.radians(lat1)
    lon1 = math.radians(lon1)
    lat2 = math.radians(lat2)
    lon2 = math.radians(lon2)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(dlon / 2) ** 2
    )

    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return (radius_km * c) / 1.852


def bearing(lat1, lon1, lat2, lon2):
    """Direction from one place to another, in degrees from north."""
    lat1, lat2, across = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return math.degrees(math.atan2(
        math.sin(across) * math.cos(lat2),
        math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(across))) % 360


def get_aircraft():
    """Return the aircraft the receiver currently hears and the time of that list."""
    return receiver.aircraft()


def position_time(aircraft, snapshot_time):
    """Return when the aircraft sent its position, or None if unknown."""
    try:
        return snapshot_time - float(aircraft["seen_pos"])
    except (KeyError, TypeError, ValueError):
        return None


def time_to_save(moment, now):
    """When the aircraft was where it says: a position can be some seconds old. Without a sensible time it is now."""
    return moment if moment is not None and now - OLDEST_NEWS < moment <= now else now


def is_repeat(current, previous):
    """Tell whether a (time, lat, lon) position was already stored.

    readsb keeps a silent aircraft for about a minute, frozen at its last
    position. Storing that again would only fill the database and make the
    aircraft look as if it was still being heard.
    """
    if previous is None:
        return False

    if current[0] is None or previous[0] is None:
        return current[1:] == previous[1:]

    return current[0] - previous[0] < SAME_POSITION_SECONDS


def is_jump(current, previous):
    """Tell whether no aircraft can fly from one (time, lat, lon) position to the other."""
    if previous is None or current[0] is None or previous[0] is None:
        return False
    seconds = abs(current[0] - previous[0])
    return distance_nm(*previous[1:], *current[1:]) > JUMP_MARGIN_NM + seconds * FASTEST_KT / 3600


def is_doubtful(icao, position, previous, doubtful):
    """Tell whether to leave out a position after an impossible jump.

    It is held back in doubtful. When the next one agrees with it, the earlier
    position was the wrong one, and the aircraft is followed from here.
    """
    if not is_jump(position, previous):
        doubtful.pop(icao, None)
        return False
    held = doubtful.get(icao)
    if held is not None and not is_repeat(position, held) and not is_jump(position, held):
        del doubtful[icao]
        return False
    doubtful[icao] = position
    return True


def wait_for_clock():
    """After the start of the Pi, wait until its clock is right. Flights would be saved with a wrong time otherwise."""
    waiting = False
    while CLOCK_SET.parent.is_dir() and not CLOCK_SET.exists() and time.monotonic() < CLOCK_PATIENCE:
        if not waiting:
            print("Waiting until the clock of this computer is set", flush=True)
        waiting = True
        time.sleep(1)


def create_session_table(conn):
    """Create the flight_sessions table and its indexes if missing."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS flight_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            icao TEXT NOT NULL,
            callsign TEXT,
            first_seen REAL NOT NULL,
            last_seen REAL NOT NULL,
            first_latitude REAL,
            first_longitude REAL,
            last_latitude REAL,
            last_longitude REAL,
            max_distance_nm REAL DEFAULT 0,
            max_altitude_ft INTEGER DEFAULT 0,
            max_speed_kt INTEGER DEFAULT 0,
            total_positions INTEGER DEFAULT 0,
            min_altitude_ft INTEGER
        )
        """
    )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_flight_sessions_last_seen
        ON flight_sessions(last_seen)
        """
    )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_flight_sessions_icao_time
        ON flight_sessions(icao, first_seen, last_seen)
        """
    )


def add_lowest(conn, now):
    """The lowest altitude of each flight, for a database from before it was kept."""
    if any(column[1] == "min_altitude_ft" for column in conn.execute("PRAGMA table_info(flight_sessions)")):
        return
    conn.execute("ALTER TABLE flight_sessions ADD COLUMN min_altitude_ft INTEGER")
    # The flights in the air first: from now on they only get lower.
    fill_lowest(conn, conn.execute("SELECT id FROM flight_sessions WHERE last_seen >= ?", (now - SESSION_GAP_SECONDS,)).fetchall())
    conn.commit()


def fill_lowest(conn, flights):
    """Look up the lowest altitude of these flights in their positions."""
    conn.executemany(
        """
        UPDATE flight_sessions SET min_altitude_ft = (
            SELECT CASE WHEN MAX(altitude_ft = 0) THEN 0 ELSE MIN(altitude_ft) END FROM positions
            WHERE positions.icao = flight_sessions.icao
              AND timestamp BETWEEN first_seen AND last_seen
              AND typeof(altitude_ft) != 'text'
        ) WHERE id = ?
        """,
        flights,
    )


class Lowest:
    """Fills in the older flights, the newest first, a few in each round. So the recording never waits for it."""

    def __init__(self, conn):
        self.conn = conn
        self.below = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM flight_sessions").fetchone()[0]

    def step(self):
        started = time.monotonic()
        while self.below and time.monotonic() - started < LOWEST_SECONDS:
            flights = self.conn.execute(
                "SELECT id FROM flight_sessions WHERE id < ? AND min_altitude_ft IS NULL ORDER BY id DESC LIMIT 5", (self.below,)).fetchall()
            fill_lowest(self.conn, flights)
            self.below = flights[-1][0] if flights else 0


def backfill_sessions(conn):
    """Build flight sessions from stored positions, once, if there are none."""
    count = conn.execute(
        "SELECT COUNT(*) FROM flight_sessions"
    ).fetchone()[0]

    if count:
        return

    rows = conn.execute(
        """
        SELECT
            timestamp,
            icao,
            callsign,
            latitude,
            longitude,
            altitude_ft,
            speed_kt,
            distance_nm
        FROM positions
        ORDER BY icao ASC, timestamp ASC
        """
    ).fetchall()

    if not rows:
        return

    sessions = {}
    created = 0

    for (
        timestamp,
        icao,
        callsign,
        lat,
        lon,
        altitude,
        speed,
        distance,
    ) in rows:

        icao = (icao or "").lower()
        if not icao:
            continue

        previous = sessions.get(icao)

        if (
            previous is None
            or timestamp - previous["last_seen"] > SESSION_GAP_SECONDS
        ):
            cur = conn.execute(
                """
                INSERT INTO flight_sessions (
                    icao,
                    callsign,
                    first_seen,
                    last_seen,
                    first_latitude,
                    first_longitude,
                    last_latitude,
                    last_longitude,
                    max_distance_nm,
                    max_altitude_ft,
                    max_speed_kt,
                    total_positions
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    icao,
                    callsign,
                    timestamp,
                    timestamp,
                    lat,
                    lon,
                    lat,
                    lon,
                    distance or 0,
                    altitude or 0,
                    speed or 0,
                ),
            )

            sessions[icao] = {
                "id": cur.lastrowid,
                "last_seen": timestamp,
            }
            created += 1

        else:
            conn.execute(
                """
                UPDATE flight_sessions
                SET
                    callsign = COALESCE(?, callsign),
                    last_seen = ?,
                    last_latitude = ?,
                    last_longitude = ?,
                    max_distance_nm = MAX(max_distance_nm, ?),
                    max_altitude_ft = MAX(max_altitude_ft, ?),
                    max_speed_kt = MAX(max_speed_kt, ?),
                    total_positions = total_positions + 1
                WHERE id = ?
                """,
                (
                    callsign,
                    timestamp,
                    lat,
                    lon,
                    distance or 0,
                    altitude or 0,
                    speed or 0,
                    previous["id"],
                ),
            )

            previous["last_seen"] = timestamp

    conn.commit()

    print(f"Flight session backfill completed: {created} sessions")


def record_flight_session(
    conn,
    icao,
    callsign,
    timestamp,
    lat,
    lon,
    altitude,
    speed,
    distance,
):
    """Extend the current flight of an aircraft, or start a new one."""
    row = conn.execute(
        """
        SELECT
            id,
            last_seen
        FROM flight_sessions
        WHERE icao = ?
        ORDER BY last_seen DESC
        LIMIT 1
        """,
        (icao,),
    ).fetchone()

    if (
        row is None
        or timestamp - row[1] > SESSION_GAP_SECONDS
    ):
        conn.execute(
            """
            INSERT INTO flight_sessions (
                icao,
                callsign,
                first_seen,
                last_seen,
                first_latitude,
                first_longitude,
                last_latitude,
                last_longitude,
                max_distance_nm,
                max_altitude_ft,
                max_speed_kt,
                total_positions,
                min_altitude_ft
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                icao,
                callsign,
                timestamp,
                timestamp,
                lat,
                lon,
                lat,
                lon,
                distance or 0,
                altitude or 0,
                speed or 0,
                altitude,
            ),
        )

    else:
        conn.execute(
            """
            UPDATE flight_sessions
            SET
                callsign = COALESCE(?, callsign),
                last_seen = MAX(last_seen, ?),
                last_latitude = ?,
                last_longitude = ?,
                max_distance_nm = MAX(max_distance_nm, ?),
                max_altitude_ft = MAX(max_altitude_ft, ?),
                max_speed_kt = MAX(max_speed_kt, ?),
                min_altitude_ft = CASE WHEN min_altitude_ft = 0 OR ? = 0 THEN 0
                    ELSE MIN(COALESCE(min_altitude_ft, ?), COALESCE(?, min_altitude_ft)) END,
                total_positions = total_positions + 1
            WHERE id = ?
            """,
            (
                callsign,
                timestamp,
                lat,
                lon,
                distance or 0,
                altitude or 0,
                speed or 0,
                altitude,
                altitude,
                altitude,
                row[0],
            ),
        )


def save_landing(conn, icao, timestamp):
    """This aircraft says that it is on the ground. Its flight keeps that as the lowest altitude, 0, also when no new position came with it."""
    conn.execute(
        """
        UPDATE flight_sessions SET min_altitude_ft = 0
        WHERE id = (SELECT id FROM flight_sessions WHERE icao = ? ORDER BY last_seen DESC LIMIT 1) AND last_seen >= ?
        """,
        (icao, timestamp - SESSION_GAP_SECONDS),
    )


def on_ground(a):
    """The decoder knows it from the aircraft itself. Nothing that fast is on the ground, whatever its transponder says."""
    return a.get("alt_baro") == "ground" and (a.get("gs") or 0) < 250


def main():
    """Check that everything is in place, then collect until stopped."""
    if not settings.HAS_LOCATION:
        print(f"{settings.NO_LOCATION} Run: {settings.RUN_SETUP}", flush=True)
        raise SystemExit(3)      # 3: stopped on purpose, do not start again

    print("ADS-B collector started")
    print(f"Reading: {receiver.location('aircraft.json')}")
    print(f"Database: {DB_FILE}")
    wait_for_clock()

    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
    create_session_table(conn)
    add_lowest(conn, time.time())
    backfill_sessions(conn)

    # Save what is still in memory when the Pi or the service is stopped.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        while True:
            try:
                collect(conn, records.Records(conn))
            except sqlite3.OperationalError as error:
                if not card_is_full(error):
                    raise
                print("The card is full. My Sky tries again every minute.", flush=True)
                make_room(conn)
                time.sleep(60)
    finally:
        conn.commit()
        conn.close()


def card_is_full(error):
    """Whether the database could not write because there is no room left on the card."""
    return "full" in str(error) or ("I/O" in str(error) and settings.free_space() < settings.LITTLE_SPACE)


def make_room(conn):
    """Forget what could not be saved, and delete what is too old: its place in the database is used again."""
    try:
        conn.rollback()
        now = time.time()
        cutoff = settings.oldest_flight(now)
        conn.execute("DELETE FROM positions WHERE timestamp < ?", (oldest_position(conn, cutoff, now),))
        conn.commit()
        while not delete_flights(conn, cutoff, now):
            pass
        delete_details(conn, cutoff)
    except sqlite3.OperationalError:        # not even that
        conn.rollback()


class OldPositions:
    """Deletes old positions, one step at a time."""

    def __init__(self, conn):
        self.conn = conn
        self.step = CLEANUP_STEP
        self.rest_until = 0

    def delete(self, cutoff):
        """Do one step, unless it is time to rest. True when nothing old is left."""
        started = time.monotonic()
        if started < self.rest_until:
            return False
        deleted = self.conn.execute(
            """
            DELETE FROM positions WHERE id IN (
                SELECT id FROM positions WHERE timestamp < ? ORDER BY timestamp LIMIT ?
            )
            """,
            (cutoff, self.step),
        ).rowcount
        self.conn.commit()
        if deleted < self.step:
            return True
        took = time.monotonic() - started
        self.rest_until = started + took * (1 + CLEANUP_REST)
        # Aim at one second, but never change the size by more than two at once.
        change = min(2, max(0.5, CLEANUP_SECONDS / max(took, 0.01)))
        self.step = int(min(CLEANUP_LARGEST, max(200, self.step * change)))
        return False


def delete_flights(conn, cutoff, now):
    """Delete flights with their last signal before the cutoff. True when none is left.

    Only how many there were stays. Their positions are deleted here as well when
    OldPositions had to leave them, because an aircraft in range was heard before them.
    """
    flights = conn.execute(
        "SELECT id, icao, first_seen, last_seen FROM flight_sessions WHERE last_seen < ? ORDER BY last_seen LIMIT ?",
        (cutoff, CLEANUP_FLIGHTS)).fetchall()
    records.keep_counts(conn, [flight[2:] for flight in flights], now)
    conn.executemany("DELETE FROM positions WHERE icao = ? AND timestamp <= ?", [(f[1], f[3]) for f in flights])
    conn.executemany("DELETE FROM flight_sessions WHERE id = ?", [(f[0],) for f in flights])
    conn.commit()
    return len(flights) < CLEANUP_FLIGHTS


def delete_details(conn, cutoff):
    """Delete old rows of the table aircraft. Nothing reads or fills it any more, and a later version removes it."""
    conn.execute(
        """
        DELETE FROM aircraft
        WHERE last_seen < ?
        """,
        (cutoff,),
    )

    conn.commit()


def oldest_position(conn, cutoff, now):
    """Positions before this time can go: those of flights in progress stay, for up to the days kept."""
    first = conn.execute("SELECT MIN(first_seen) FROM flight_sessions WHERE last_seen >= ?", (cutoff,)).fetchone()[0]
    days = settings.HISTORY_DAYS if settings.HISTORY else 1
    return max(now - days * 86400, min(cutoff, first or cutoff))


def collect(conn, best):
    """Read the aircraft every few seconds and store them."""
    last_save = time.time()
    last_cleanup = 0
    old_positions = OldPositions(conn)
    lowest = Lowest(conn)
    best.reset_if_asked()
    reach = records.Reach(conn)

    # Last stored position of each aircraft in range: icao -> (time, lat, lon)
    last_positions = {}
    doubtful = {}
    landed = {}                 # aircraft -> how many looks in a row it was on the ground

    while True:
        lowest.step()
        kept = settings.HISTORY, settings.HISTORY_DAYS
        if settings.refresh():               # changed on the Settings page
            best.reset_if_asked()
            if (settings.HISTORY, settings.HISTORY_DAYS) != kept:
                last_cleanup = 0

        aircraft, snapshot_time = get_aircraft()
        timestamp = time.time()

        # Forget aircraft that have left, so this never grows.
        in_range = {a.get("hex") for a in aircraft}
        last_positions = {
            icao: position
            for icao, position in last_positions.items()
            if icao in in_range
        }
        doubtful = {icao: held for icao, held in doubtful.items() if icao in in_range}
        landed = {icao: looks for icao, looks in landed.items() if icao in in_range}
        best.forget_except(in_range)

        for a in aircraft:
            # A message about the ground often brings no position. Two looks in a row must agree.
            landed[a.get("hex")] = landed.get(a.get("hex"), 0) + 1 if on_ground(a) else 0
            if landed[a.get("hex")] == 2:
                save_landing(conn, a["hex"], timestamp)

            lat = a.get("lat")
            lon = a.get("lon")

            if lat is None or lon is None:
                continue

            try:
                lat = float(lat)
                lon = float(lon)
            except (TypeError, ValueError):
                continue

            icao = a.get("hex")
            if not icao:
                continue

            position = (position_time(a, snapshot_time), lat, lon)
            if is_repeat(position, last_positions.get(icao)):
                continue
            if is_doubtful(icao, position, last_positions.get(icao), doubtful):
                continue
            last_positions[icao] = position

            callsign = (a.get("flight") or "").strip() or None
            altitude = a.get("alt_baro")
            if altitude == "ground":
                # SQLite ranks text above every number, so the word would win
                # each "highest altitude" comparison.
                altitude = 0
            elif altitude == 0:
                altitude = 1            # in the air, by the air pressure. 0 means on the ground. The page shows 1 as 0.
            speed = a.get("gs")
            track = a.get("track")
            vertical_rate = a.get("vert_rate")
            rssi = a.get("rssi")
            squawk = a.get("squawk")

            try:
                distance = distance_nm(
                    RECEIVER_LAT,
                    RECEIVER_LON,
                    lat,
                    lon,
                )
            except Exception:
                distance = None

            if distance is not None:
                reach.add(timestamp, bearing(RECEIVER_LAT, RECEIVER_LON, lat, lon), distance * 1.852)

            # Everything about this position is saved with its own time. The range goes by the clock: its day begins at
            # midnight, and the times of two aircraft may lie on both sides of it.
            moment = time_to_save(position[0], timestamp)

            # 1. The raw position.
            conn.execute(
                """
                INSERT INTO positions (
                    timestamp,
                    icao,
                    callsign,
                    latitude,
                    longitude,
                    altitude_ft,
                    speed_kt,
                    heading_deg,
                    vertical_rate_fpm,
                    rssi,
                    distance_nm,
                    squawk
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    moment,
                    icao,
                    callsign,
                    lat,
                    lon,
                    altitude,
                    speed,
                    track,
                    vertical_rate,
                    rssi,
                    distance,
                    squawk,
                ),
            )

            # 2. The flight this position belongs to.
            record_flight_session(
                conn,
                icao,
                callsign,
                moment,
                lat,
                lon,
                altitude,
                speed,
                distance,
            )
            best.add(icao, callsign, moment, (lat, lon), distance=distance, altitude=altitude, speed=speed)

        current_time = time.time()
        if current_time - last_save >= SAVE_INTERVAL:
            best.count_days(current_time)
            conn.commit()
            last_save = current_time

        # Remove everything older than the days to keep, or without a history every flight
        # that is over. The positions go first, in steps: while some are left, the next
        # round continues.
        cutoff = settings.oldest_flight(current_time)
        if (
            current_time - last_cleanup >= (CLEANUP_INTERVAL if settings.HISTORY else CLEANUP_NO_HISTORY)
            and old_positions.delete(oldest_position(conn, cutoff, current_time))
        ):
            best.count_days(current_time)        # before yesterday's first flights go
            if delete_flights(conn, cutoff, current_time):
                delete_details(conn, cutoff)
                last_cleanup = current_time
                if settings.HISTORY:
                    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} cleanup completed, {settings.HISTORY_DAYS} days kept")

        time.sleep(SAMPLE_INTERVAL)


if __name__ == "__main__":
    main()
