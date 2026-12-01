CREATE TABLE google_connections (
    user_id TEXT PRIMARY KEY NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    generation TEXT NOT NULL,
    encrypted_token TEXT NOT NULL
);

CREATE TABLE pending_google_consent (
    id TEXT PRIMARY KEY NOT NULL,
    pending TEXT NOT NULL,
    expected_subject TEXT,
    expires_at REAL NOT NULL
);

CREATE TABLE health_days (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    metric TEXT NOT NULL CHECK (metric IN ('steps', 'sleep')),
    day TEXT NOT NULL,
    value INTEGER CHECK (value >= 0),
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (user_id, metric, day)
);

CREATE TABLE health_attempts (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    metric TEXT NOT NULL CHECK (metric IN ('steps', 'sleep')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    error_code TEXT,
    PRIMARY KEY (user_id, metric)
);
