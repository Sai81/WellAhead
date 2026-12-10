-- Events a started plan adds to the demo calendar.
-- This file was 007 on the demo-calendar-booking branch. migrate() counts files by position, so
-- databases created there already hold this table and have skipped 007_schedule_rounds. The
-- "IF NOT EXISTS" clauses and the copy of that table below bring them up to date.
CREATE TABLE IF NOT EXISTS demo_calendar_events (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    title TEXT NOT NULL,
    starts_at REAL NOT NULL,
    ends_at REAL NOT NULL CHECK (ends_at > starts_at),
    PRIMARY KEY (user_id, session_id, item_id)
);

CREATE INDEX IF NOT EXISTS demo_calendar_events_window ON demo_calendar_events (user_id, starts_at);

CREATE TABLE IF NOT EXISTS schedule_rounds (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    journey TEXT NOT NULL CHECK (journey IN ('reactive', 'proactive')),
    session_id TEXT NOT NULL,
    round INTEGER NOT NULL,
    infeasible TEXT NOT NULL,
    questions TEXT NOT NULL,
    answers TEXT,
    alternatives TEXT,
    written_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, journey, session_id, round)
);
