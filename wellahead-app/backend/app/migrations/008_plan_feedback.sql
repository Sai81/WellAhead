-- After-plan check-in: how each plan item went (kind "outcome"). Append-only; the newest row per item wins.
CREATE TABLE plan_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    journey TEXT NOT NULL CHECK (journey IN ('reactive', 'proactive')),
    session_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('decision', 'outcome')),
    value TEXT NOT NULL CHECK (
        (kind = 'decision' AND value IN ('accepted', 'rejected'))
        OR (kind = 'outcome' AND value IN ('done', 'skipped', 'did_not_fit'))
    ),
    reason_id TEXT,
    note TEXT,
    item TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX plan_feedback_session ON plan_feedback (user_id, session_id, kind);
