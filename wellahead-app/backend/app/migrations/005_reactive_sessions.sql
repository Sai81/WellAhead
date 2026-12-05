CREATE TABLE reactive_sessions (
    id TEXT PRIMARY KEY NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('questions', 'no_change', 'planned', 'safety', 'started')),
    context TEXT NOT NULL,
    answers TEXT,
    plan TEXT,
    started_at TEXT
);
CREATE INDEX reactive_sessions_user ON reactive_sessions (user_id, created_at);
