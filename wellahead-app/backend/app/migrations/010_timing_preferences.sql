-- Parts of the day a student wants activities kept out of (avoid) or put in (prefer).
-- One stance per part of the day; saving again replaces it.
CREATE TABLE timing_preferences (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    time_window TEXT NOT NULL CHECK (time_window IN ('morning', 'midday', 'afternoon', 'evening')),
    stance TEXT NOT NULL CHECK (stance IN ('avoid', 'prefer')),
    note TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, time_window)
);
