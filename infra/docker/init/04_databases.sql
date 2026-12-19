-- User-registered databases. Credentials are stored encrypted by the app.
-- The sample business data is never mixed into these rows.

CREATE TABLE IF NOT EXISTS registered_databases (
    id              TEXT PRIMARY KEY,
    user_id         UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    display_name    TEXT NOT NULL,
    host            TEXT NOT NULL,
    port            INTEGER NOT NULL DEFAULT 5432,
    dbname          TEXT NOT NULL,
    username        TEXT NOT NULL,
    password_enc    TEXT NOT NULL,
    sslmode         TEXT NOT NULL DEFAULT 'prefer',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT registered_databases_id_format
        CHECK (id ~ '^[a-z][a-z0-9_-]{0,63}$'),
    CONSTRAINT registered_databases_port_range
        CHECK (port >= 1 AND port <= 65535)
);

CREATE INDEX IF NOT EXISTS idx_registered_databases_user
    ON registered_databases (user_id);