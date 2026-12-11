-- Promote the Fitbit context measures to full routines, and add workout minutes and calories.
-- All eight now carry baselines, goals and disruption flags, so the CHECK constraints that
-- limited stored metrics to steps and sleep have to widen. SQLite can't alter a CHECK in place,
-- so both tables are rebuilt. goals gains the same list: a goal is now settable on any routine.
CREATE TABLE health_days_new (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    metric TEXT NOT NULL
        CHECK (metric IN ('steps', 'sleep', 'bedtime', 'wake_time',
                          'active_zone_minutes', 'resting_hr', 'workout_minutes', 'calories_out')),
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
        CHECK (metric IN ('steps', 'sleep', 'bedtime', 'wake_time',
                          'active_zone_minutes', 'resting_hr', 'workout_minutes', 'calories_out')),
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

CREATE TABLE goals_new (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    metric TEXT NOT NULL
        CHECK (metric IN ('steps', 'sleep', 'bedtime', 'wake_time',
                          'active_zone_minutes', 'resting_hr', 'workout_minutes', 'calories_out')),
    value INTEGER NOT NULL CHECK (value >= 0),
    PRIMARY KEY (user_id, metric)
);
INSERT INTO goals_new SELECT user_id, metric, value FROM goals;
DROP TABLE goals;
ALTER TABLE goals_new RENAME TO goals;
