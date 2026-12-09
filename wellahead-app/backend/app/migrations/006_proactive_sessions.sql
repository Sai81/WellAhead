CREATE TABLE proactive_sessions (
    id TEXT PRIMARY KEY NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('anticipations', 'planned', 'safety', 'started')),
    context TEXT NOT NULL,
    feedback TEXT,
    plan TEXT,
    started_at TEXT
);
CREATE INDEX proactive_sessions_user ON proactive_sessions (user_id, created_at);
