-- Allow the context measures (bedtime, wake time, Active Zone Minutes) next to steps and sleep.
-- SQLite can't change a CHECK constraint in place, so both tables are rebuilt.
CREATE TABLE health_days_new (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    metric TEXT NOT NULL
        CHECK (metric IN ('steps', 'sleep', 'bedtime', 'wake_time', 'active_zone_minutes')),
    day TEXT NOT NULL,
    value INTEGER CHECK (value >= 0),
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (user_id, metric, day)
);
INSERT INTO health_days_new SELECT user_id, metric, day, value, fetched_at FROM health_days;
DROP TABLE health_days;
ALTER TABLE health_days_new RENAME TO health_days;

CREATE TABLE health_attempts_new (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    metric TEXT NOT NULL
        CHECK (metric IN ('steps', 'sleep', 'bedtime', 'wake_time', 'active_zone_minutes')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    error_code TEXT,
    PRIMARY KEY (user_id, metric)
);
INSERT INTO health_attempts_new
    SELECT user_id, metric, start_date, end_date, attempted_at, error_code FROM health_attempts;
DROP TABLE health_attempts;
ALTER TABLE health_attempts_new RENAME TO health_attempts;
