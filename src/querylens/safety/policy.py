"""Declarative safety policy for generated SQL.

A `Policy` is data: which tables, functions, and limits are permitted. The
validator and executor read it and hard-code no business rules, so the tests
can show how any single change affects behavior.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Tables the assistant may never read, even in the public schema. Keep
#: credentials, session tokens, audit data, and migration metadata here.
DENIED_TABLES: frozenset[str] = frozenset(
    {
        "account",
        "session",
        "verification",
        "_prisma_migrations",
        "refresh_tokens",
        "users",
        "registered_databases",
        "query_audit",
        "audit_log",
    }
)

#: Name prefixes that always mean a system catalog, regardless of case or quoting.
DENIED_TABLE_PREFIXES: tuple[str, ...] = ("pg_", "information_schema")

#: Schemas a table reference may name. An empty string means "unqualified",
#: which resolves through search_path to public.
ALLOWED_SCHEMAS: frozenset[str] = frozenset({"", "public"})


#: Functions the model may call. Aggregates, scalars, and date helpers only.
ALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "count",
        "sum",
        "avg",
        "min",
        "max",
        "round",
        "abs",
        "lower",
        "upper",
        "length",
        "coalesce",
        "nullif",
        "case",
        "cast",
        "extract",
        "concat",
        "date_trunc",
        "timestamp_trunc",
    }
)

#: Functions that do damage or leak data even when called as a plain SELECT.
#: Listed explicitly so the rejection message is specific, even though the
#: allowlist would also refuse them.
DENIED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "dblink",
        "dblink_exec",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "lo_import",
        "lo_export",
        "set_config",
        "current_setting",
    }
)


@dataclass(frozen=True)
class Policy:
    """The complete set of limits applied to one query.

    Attributes:
        denied_tables: Table names (lowercase) the query may never reference.
        allowed_functions: Function names (lowercase) the query may call.
        denied_functions: Function names that are rejected with a specific rule.
        row_limit: Maximum rows returned. The executor fetches one extra row to
            detect truncation.
        max_total_cost: Planner cost ceiling. Calibrate against your data.
        statement_timeout_ms: Server-side limit on one statement.
        idle_timeout_ms: Server-side limit on an idle open transaction.
    """

    denied_tables: frozenset[str] = DENIED_TABLES
    allowed_functions: frozenset[str] = ALLOWED_FUNCTIONS
    denied_functions: frozenset[str] = DENIED_FUNCTIONS
    row_limit: int = 1000
    max_total_cost: float = 100_000.0
    statement_timeout_ms: int = 5_000
    idle_timeout_ms: int = 10_000
