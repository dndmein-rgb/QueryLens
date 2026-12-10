-- Read-only role for query execution. The application connects as this role
-- for every generated query. It can read, but cannot write, create, or alter.
-- This is the second line of defense behind the validator.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'querylens_ro') THEN
        CREATE ROLE querylens_ro LOGIN PASSWORD 'querylens_ro';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE sample_business TO querylens_ro;
GRANT USAGE ON SCHEMA public TO querylens_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO querylens_ro;

-- Tables created later (for example by a future migration) are readable too.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO querylens_ro;