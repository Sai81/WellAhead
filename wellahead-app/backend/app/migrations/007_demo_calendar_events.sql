CREATE TABLE demo_calendar_events (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    title TEXT NOT NULL,
    starts_at REAL NOT NULL,
    ends_at REAL NOT NULL CHECK (ends_at > starts_at),
    PRIMARY KEY (user_id, session_id, item_id)
);

CREATE INDEX demo_calendar_events_window ON demo_calendar_events (user_id, starts_at);
