-- The schedule feedback loop: one row per round of "these times don't work", in either journey.
-- Round 1 starts from the proposed plan; each later round starts from the alternatives the
-- student still marked not feasible.
CREATE TABLE schedule_rounds (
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
