-- Follow-up after a check-in: why an item was missed (or how a done item should change),
-- the tailored suggestion that came out of it, and whether the student kept it.
CREATE TABLE plan_reflections (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    journey TEXT NOT NULL CHECK (journey IN ('reactive', 'proactive')),
    session_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('done', 'skipped', 'did_not_fit')),
    barrier TEXT NOT NULL,
    answer TEXT NOT NULL,
    com_b TEXT,
    technique TEXT,
    suggestion TEXT,
    decision TEXT CHECK (decision IS NULL OR decision IN ('kept', 'dismissed')),
    created_at TEXT NOT NULL,
    decided_at TEXT,
    UNIQUE (user_id, session_id, item_id)
);
