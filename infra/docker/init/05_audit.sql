-- Append-only audit trail for every question. Result rows are never stored.
-- The application role may INSERT and SELECT only. UPDATE, DELETE, and TRUNCATE are revoked.

CREATE TABLE IF NOT EXISTS query_audit (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    request_id      TEXT NOT NULL,
    user_id         UUID,
    database_id     TEXT NOT NULL,
    session_id      TEXT,
    question        TEXT NOT NULL,
    sql             TEXT,
    outcome         TEXT NOT NULL,
    error_category  TEXT,
    validation_rule TEXT,
    row_count       INTEGER,
    tokens          INTEGER NOT NULL DEFAULT 0,
    latency_ms      DOUBLE PRECISION NOT NULL DEFAULT 0,
    CONSTRAINT query_audit_outcome_known
        CHECK (outcome IN ('answered', 'clarify', 'error', 'rejected', 'capped'))
);

CREATE INDEX IF NOT EXISTS idx_query_audit_created ON query_audit (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_query_audit_user ON query_audit (user_id, created_at DESC);

-- Application role: created once, guarded so re-running is safe.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'querylens_app') THEN
        CREATE ROLE querylens_app LOGIN PASSWORD 'REPLACE_WITH_STRONG_PASSWORD';
    END IF;
END
$$;

-- Database and schema access.
GRANT CONNECT ON DATABASE neondb TO querylens_app;
GRANT USAGE ON SCHEMA public TO querylens_app;

-- Authentication and registered database operations.
GRANT SELECT, INSERT, UPDATE, DELETE
ON users, refresh_tokens, registered_databases
TO querylens_app;

-- Append-only audit permissions.
REVOKE UPDATE, DELETE, TRUNCATE
ON query_audit FROM PUBLIC, querylens_app;

GRANT INSERT, SELECT ON query_audit TO querylens_app;
GRANT USAGE ON SEQUENCE query_audit_id_seq TO querylens_app;