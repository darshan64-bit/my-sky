-- Tables of the flight history. collector.py creates them on its first start.

CREATE TABLE IF NOT EXISTS aircraft (
    icao TEXT PRIMARY KEY,
    callsign TEXT,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    max_distance_nm REAL DEFAULT 0,
    max_altitude_ft INTEGER DEFAULT 0,
    max_speed_kt INTEGER DEFAULT 0,
    total_positions INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    icao TEXT NOT NULL,
    callsign TEXT,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    altitude_ft INTEGER,
    speed_kt INTEGER,
    heading_deg REAL,
    vertical_rate_fpm INTEGER,
    rssi REAL,
    distance_nm REAL,
    squawk TEXT
);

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
);

CREATE INDEX IF NOT EXISTS idx_positions_icao_time ON positions(icao,timestamp);

CREATE INDEX IF NOT EXISTS idx_positions_time ON positions(timestamp);

CREATE INDEX IF NOT EXISTS idx_flight_sessions_last_seen ON flight_sessions(last_seen);

CREATE INDEX IF NOT EXISTS idx_flight_sessions_icao_time ON flight_sessions(icao, first_seen, last_seen);

-- Versions before 0.9.30 also made these tables, but never put anything into them.
DROP TABLE IF EXISTS aircraft_metadata;
DROP TABLE IF EXISTS airline_metadata;
DROP TABLE IF EXISTS airport_metadata;
DROP TABLE IF EXISTS flight_metadata;
DROP TABLE IF EXISTS flight_session_metadata;
