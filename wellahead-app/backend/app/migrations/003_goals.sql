CREATE TABLE goals (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    metric TEXT NOT NULL CHECK (metric IN ('steps', 'sleep')),
    value INTEGER NOT NULL CHECK (value >= 0),
    PRIMARY KEY (user_id, metric)
);
