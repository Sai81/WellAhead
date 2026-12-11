-- Timing preferences per activity (replaces 010 and 011, whose preferences had no activity).
-- A preference is: activity + part of the day + every day or one weekday, with a soft stance.
DROP TABLE IF EXISTS timing_preferences;
DROP TABLE IF EXISTS previous_timing_preferences;

CREATE TABLE activity_preferences (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    activity TEXT NOT NULL,             -- "walk", "stretch", ... or a slug of the item title
    activity_label TEXT NOT NULL,       -- "walks", "stretching", ...
    time_window TEXT NOT NULL CHECK (time_window IN ('morning', 'midday', 'afternoon', 'evening')),
    days TEXT NOT NULL CHECK (days IN ('every', 'monday', 'tuesday', 'wednesday', 'thursday',
                                       'friday', 'saturday', 'sunday')),
    stance TEXT NOT NULL CHECK (stance IN ('prefer', 'prefer_not')),
    source TEXT NOT NULL CHECK (source IN ('asked', 'learned')),  -- "how often" answer or Did it
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, activity, time_window, days)
);

-- Changed or removed preferences. The current one stays in activity_preferences.
CREATE TABLE previous_activity_preferences (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    activity TEXT NOT NULL,
    activity_label TEXT NOT NULL,
    time_window TEXT NOT NULL,
    days TEXT NOT NULL,
    stance TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    replaced_at TEXT NOT NULL,
    replaced_by TEXT CHECK (replaced_by IN ('prefer', 'prefer_not'))  -- NULL when removed
);
CREATE INDEX previous_activity_preferences_user
    ON previous_activity_preferences (user_id, replaced_at);

-- Items the student did ("Did it" at check-in), one row per plan, for learning "prefer".
CREATE TABLE activity_successes (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    activity TEXT NOT NULL,
    time_window TEXT NOT NULL,
    weekday TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id, activity, time_window, weekday)
);
