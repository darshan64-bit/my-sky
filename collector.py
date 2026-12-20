"""ADS-B collector.

Reads the receiver's aircraft list every few seconds and stores positions,
per-aircraft summaries and flight sessions in SQLite (WAL). It is the only
program that writes to the database, and it keeps a strict rolling 7 days.
"""

import json
import math
import signal
import sqlite3
import sys
import time
from datetime import datetime

import originals
import settings

AIRCRAFT_FILE = settings.READSB / "aircraft.json"
DB_FILE = settings.DB_FILE
RECEIVER_LAT = settings.LATITUDE
RECEIVER_LON = settings.LONGITUDE

# All intervals are in seconds.
# Positions are read every SAMPLE_INTERVAL but written together: far less wear on the SD card.
SAVE_INTERVAL = 30
SAMPLE_INTERVAL = 5
CLEANUP_INTERVAL = 900

# Position times closer together than this are the same position. readsb rounds
# the age it reports, so they are never exactly equal.
SAME_POSITION_SECONDS = 0.5
RETENTION_SECONDS = 7 * 24 * 60 * 60

# A flight session is a continuous period in which the receiver
# keeps seeing the same ICAO. A gap longer than this starts a new
# flight session. Callsigns are not used as the identity because
# callsigns can be reused on the same day or on another day.
SESSION_GAP_SECONDS = 15 * 60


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


def get_aircraft():
    """Return the aircraft readsb currently hears and the time of that list."""
    try:
        with AIRCRAFT_FILE.open("r") as f:
            data = json.load(f)
        return data.get("aircraft", []), float(data.get("now") or 0)
    except Exception:
        return [], 0.0


def position_time(aircraft, snapshot_time):
    """Return when the aircraft sent its position, or None if unknown."""
    try:
        return snapshot_time - float(aircraft["seen_pos"])
    except (KeyError, TypeError, ValueError):
        return None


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
            total_positions INTEGER DEFAULT 0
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
                row[0],
            ),
        )


def main():
    """Check that everything is in place, then collect until stopped."""
    changed = originals.changed_files()
    if changed:
        print(f"{settings.CHANGED} ({', '.join(changed[:5])})", flush=True)
        raise SystemExit(3)      # 3: stopped on purpose, do not start again
    if not settings.HAS_LOCATION:
        print(f"{settings.NO_LOCATION} Run: {settings.RUN_SETUP}", flush=True)
        raise SystemExit(3)

    print("ADS-B collector started")
    print(f"Reading: {AIRCRAFT_FILE}")
    print(f"Database: {DB_FILE}")

    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    conn.executescript((settings.FOLDER / "schema.sql").read_text(encoding="utf-8"))
    create_session_table(conn)
    backfill_sessions(conn)

    # Save what is still in memory when the Pi or the service is stopped.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        collect(conn)
    finally:
        conn.commit()
        conn.close()


def collect(conn):
    """Read the aircraft every few seconds and store them."""
    last_save = time.time()

    # Last stored position of each aircraft in range: icao -> (time, lat, lon)
    last_positions = {}

    while True:
        aircraft, snapshot_time = get_aircraft()
        timestamp = time.time()

        # Forget aircraft that have left, so this never grows.
        in_range = {a.get("hex") for a in aircraft}
        last_positions = {
            icao: position
            for icao, position in last_positions.items()
            if icao in in_range
        }

        for a in aircraft:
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
            last_positions[icao] = position

            callsign = (a.get("flight") or "").strip() or None
            altitude = a.get("alt_baro")
            if altitude == "ground":
                # SQLite ranks text above every number, so the word would win
                # each "highest altitude" comparison.
                altitude = 0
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
                    timestamp,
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

            now_text = datetime.fromtimestamp(timestamp).strftime(
                "%Y-%m-%d %H:%M:%S"
            )

            # 2. The summary row for this aircraft.
            conn.execute(
                """
                INSERT INTO aircraft (
                    icao,
                    callsign,
                    first_seen,
                    last_seen,
                    max_distance_nm,
                    max_altitude_ft,
                    max_speed_kt,
                    total_positions
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(icao) DO UPDATE SET
                    callsign = COALESCE(excluded.callsign, aircraft.callsign),
                    last_seen = excluded.last_seen,
                    max_distance_nm = MAX(
                        aircraft.max_distance_nm,
                        COALESCE(excluded.max_distance_nm, 0)
                    ),
                    max_altitude_ft = MAX(
                        aircraft.max_altitude_ft,
                        COALESCE(excluded.max_altitude_ft, 0)
                    ),
                    max_speed_kt = MAX(
                        aircraft.max_speed_kt,
                        COALESCE(excluded.max_speed_kt, 0)
                    ),
                    total_positions = aircraft.total_positions + 1
                """,
                (
                    icao,
                    callsign,
                    timestamp,
                    timestamp,
                    distance or 0,
                    altitude or 0,
                    speed or 0,
                ),
            )

            # 3. The flight this position belongs to.
            record_flight_session(
                conn,
                icao,
                callsign,
                timestamp,
                lat,
                lon,
                altitude,
                speed,
                distance,
            )

        current_time = time.time()
        if current_time - last_save >= SAVE_INTERVAL:
            conn.commit()
            last_save = current_time

        # Remove everything older than the retention window.
        if (
            not hasattr(main, "_last_cleanup")
            or current_time - main._last_cleanup >= CLEANUP_INTERVAL
        ):
            cutoff = current_time - RETENTION_SECONDS

            conn.execute(
                "DELETE FROM positions WHERE timestamp < ?",
                (cutoff,),
            )

            conn.execute(
                """
                DELETE FROM aircraft
                WHERE last_seen < ?
                """,
                (cutoff,),
            )

            conn.execute(
                """
                DELETE FROM flight_sessions
                WHERE last_seen < ?
                """,
                (cutoff,),
            )

            # An aircraft that keeps returning keeps its row, so its summary is
            # rebuilt from the flights still inside the 7-day window. Only rows
            # reaching back past the window are touched.
            conn.execute(
                """
                UPDATE aircraft
                SET (
                    first_seen,
                    max_distance_nm,
                    max_altitude_ft,
                    max_speed_kt,
                    total_positions
                ) = (
                    SELECT
                        MIN(s.first_seen),
                        MAX(s.max_distance_nm),
                        MAX(s.max_altitude_ft),
                        MAX(s.max_speed_kt),
                        SUM(s.total_positions)
                    FROM flight_sessions AS s
                    WHERE s.icao = aircraft.icao
                )
                WHERE first_seen < ?
                  AND EXISTS (
                    SELECT 1
                    FROM flight_sessions AS s
                    WHERE s.icao = aircraft.icao
                  )
                """,
                (cutoff,),
            )

            # Keep all enrichment tied to the same rolling 7-day window.
            conn.execute(
                """
                DELETE FROM flight_session_metadata
                WHERE session_id NOT IN (SELECT id FROM flight_sessions)
                """
            )
            conn.execute(
                """
                DELETE FROM aircraft_metadata
                WHERE icao NOT IN (SELECT DISTINCT icao FROM flight_sessions)
                """
            )
            conn.execute(
                """
                DELETE FROM flight_metadata
                WHERE callsign NOT IN (
                    SELECT DISTINCT callsign
                    FROM flight_sessions
                    WHERE callsign IS NOT NULL
                )
                """
            )
            conn.execute(
                """
                DELETE FROM airport_metadata
                WHERE icao NOT IN (
                    SELECT origin_icao
                    FROM flight_session_metadata
                    WHERE origin_icao IS NOT NULL
                    UNION
                    SELECT destination_icao
                    FROM flight_session_metadata
                    WHERE destination_icao IS NOT NULL
                )
                """
            )

            conn.commit()

            main._last_cleanup = current_time

            print(
                f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} "
                "7-day cleanup completed"
            )

        time.sleep(SAMPLE_INTERVAL)


if __name__ == "__main__":
    main()
