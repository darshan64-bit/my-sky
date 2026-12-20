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

CREATE TABLE IF NOT EXISTS aircraft_metadata (
    icao TEXT PRIMARY KEY,
    registration TEXT,
    manufacturer TEXT,
    aircraft_type TEXT,
    icao_type TEXT,
    operator TEXT,
    registered_owner TEXT,
    country TEXT,
    photo_url TEXT,
    source TEXT,
    updated_at REAL
);

CREATE TABLE IF NOT EXISTS flight_metadata (
    callsign TEXT PRIMARY KEY,
    callsign_icao TEXT,
    callsign_iata TEXT,
    airline TEXT,
    airline_icao TEXT,
    airline_iata TEXT,
    airline_country TEXT,
    origin_icao TEXT,
    origin_iata TEXT,
    origin_name TEXT,
    origin_city TEXT,
    origin_country TEXT,
    origin_latitude REAL,
    origin_longitude REAL,
    destination_icao TEXT,
    destination_iata TEXT,
    destination_name TEXT,
    destination_city TEXT,
    destination_country TEXT,
    destination_latitude REAL,
    destination_longitude REAL,
    source TEXT,
    updated_at REAL,
    logo_url TEXT
);

CREATE TABLE IF NOT EXISTS airline_metadata (
    icao TEXT PRIMARY KEY,
    iata TEXT,
    name TEXT,
    country TEXT,
    callsign TEXT,
    logo_url TEXT,
    updated_at REAL
);

CREATE TABLE IF NOT EXISTS airport_metadata (
    icao TEXT PRIMARY KEY,
    iata TEXT,
    name TEXT,
    city TEXT,
    country TEXT,
    country_iso TEXT,
    latitude REAL,
    longitude REAL,
    elevation_ft INTEGER,
    source TEXT,
    updated_at REAL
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
    total_positions INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS flight_session_metadata (
    session_id INTEGER PRIMARY KEY,
    icao TEXT NOT NULL,
    callsign TEXT,
    airline TEXT,
    airline_icao TEXT,
    airline_iata TEXT,
    airline_country TEXT,
    logo_url TEXT,
    origin_icao TEXT,
    origin_iata TEXT,
    origin_name TEXT,
    origin_city TEXT,
    origin_country TEXT,
    origin_latitude REAL,
    origin_longitude REAL,
    destination_icao TEXT,
    destination_iata TEXT,
    destination_name TEXT,
    destination_city TEXT,
    destination_country TEXT,
    destination_latitude REAL,
    destination_longitude REAL,
    route_plausible INTEGER,
    route_source TEXT,
    aircraft_source TEXT,
    updated_at REAL,
    route_updated_at REAL,
    aircraft_updated_at REAL,
    FOREIGN KEY(session_id) REFERENCES flight_sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_positions_icao_time ON positions(icao,timestamp);

CREATE INDEX IF NOT EXISTS idx_positions_time ON positions(timestamp);

CREATE INDEX IF NOT EXISTS idx_flight_metadata_callsign ON flight_metadata(callsign);

CREATE INDEX IF NOT EXISTS idx_airport_metadata_iata ON airport_metadata(iata);

CREATE INDEX IF NOT EXISTS idx_flight_sessions_last_seen ON flight_sessions(last_seen);

CREATE INDEX IF NOT EXISTS idx_flight_sessions_icao_time ON flight_sessions(icao, first_seen, last_seen);

CREATE INDEX IF NOT EXISTS idx_fsm_icao ON flight_session_metadata(icao);

CREATE INDEX IF NOT EXISTS idx_fsm_updated ON flight_session_metadata(updated_at);
