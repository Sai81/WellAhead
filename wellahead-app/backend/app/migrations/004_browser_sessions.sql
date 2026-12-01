CREATE TABLE browser_sessions (
    id TEXT PRIMARY KEY NOT NULL,
    data TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX browser_sessions_expiry ON browser_sessions (expires_at);
