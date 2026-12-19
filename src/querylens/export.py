"""Stream a validated query as CSV. Same validator, row limit, and timeouts as /query."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator, Sequence

from querylens.safety.errors import ExecutionError, ValidationError
from querylens.safety.executor import _checkout
from querylens.safety.policy import Policy
from querylens.safety.pools import PoolRegistry
from querylens.safety.validator import validate

#: Written after the data rows when the result hit the row limit.
TRUNCATION_MARKER = "# truncated at row limit"


class ExportRefused(Exception):
    """The query could not be exported. Carries a user-safe message."""


def _csv_line(values: Sequence[object]) -> str:
    """Render one row as a single CSV line, with Unix line endings."""
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(values)
    return buffer.getvalue()


def stream_csv(
    dsn: str,
    sql_text: str,
    policy: Policy | None = None,
    registry: PoolRegistry | None = None,
) -> Iterator[str]:
    """Yield the result as CSV text, one chunk per line.

    Validation happens before the first byte is produced, so a rejected query
    raises instead of sending a partial file.

    Args:
        dsn: Read-only connection string.
        sql_text: The model-generated or user-provided SQL.
        policy: Limits to apply. Defaults to `Policy()`.
        registry: Pool registry. Uses the process default, then a direct
            connection, when None.

    Yields:
        CSV lines, with a truncation marker appended when the limit was hit.

    Raises:
        ExportRefused: If validation fails or the database rejects the query.
    """
    policy = policy or Policy()
    try:
        validated = validate(sql_text, policy)
    except ValidationError as exc:
        raise ExportRefused(exc.message) from exc

    wrapped = f"SELECT * FROM ({validated.sql}) AS q LIMIT {policy.row_limit + 1}"
    try:
        with _checkout(dsn, policy, registry) as conn, conn.cursor() as cur:
            cur.execute(wrapped)  # type: ignore[arg-type]
            header = [col.name for col in cur.description or ()]
            yield _csv_line(header)

            fetched = cur.fetchall()
            for row in fetched[: policy.row_limit]:
                yield _csv_line(row)

            if len(fetched) > policy.row_limit:
                yield TRUNCATION_MARKER + "\n"
    except ExecutionError as exc:
        raise ExportRefused(exc.message) from exc
    except Exception as exc:
        raise ExportRefused(f"export failed ({type(exc).__name__}): {exc}") from exc
