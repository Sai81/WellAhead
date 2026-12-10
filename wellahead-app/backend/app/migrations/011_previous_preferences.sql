-- Timing preferences the student changed or removed. The current one stays in
-- timing_preferences; the old one is kept here with when it stopped applying.
CREATE TABLE previous_timing_preferences (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    time_window TEXT NOT NULL CHECK (time_window IN ('morning', 'midday', 'afternoon', 'evening')),
    stance TEXT NOT NULL CHECK (stance IN ('avoid', 'prefer')),
    note TEXT,
    created_at TEXT NOT NULL,
    replaced_at TEXT NOT NULL,
    replaced_by TEXT CHECK (replaced_by IN ('avoid', 'prefer'))  -- NULL when it was removed
);
CREATE INDEX previous_timing_preferences_user ON previous_timing_preferences (user_id, replaced_at);
