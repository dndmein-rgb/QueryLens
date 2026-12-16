"""Stream a validated query as CSV. Same validator, row limit, and timeouts as /query."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator

from querylens.safety.errors import ExecutionError, ValidationError
from querylens.safety.executor import connect_readonly
from querylens.safety.policy import Policy
from querylens.safety.validator import validate

#: Written after the data rows when the result hit the row limit.
TRUNCATION_MARKER = "# truncated at row limit"


class ExportRefused(Exception):
    """The query could not be exported. Carries a user-safe message."""


def stream_csv(dsn: str, sql_text: str, policy: Policy | None = None) -> Iterator[str]:
    """Yield the result as CSV text, one chunk per row.

    Validation happens before the first byte is produced, so a rejected query
    yields nothing and raises instead of sending a partial file.

    Args:
        dsn: Read-only connection string.
        sql_text: The model-generated or user-provided SQL.
        policy: Limits to apply. Defaults to `Policy()`.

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
        with connect_readonly(dsn, policy) as conn, conn.cursor() as cur:
            cur.execute(wrapped)  # type: ignore[arg-type]
            header = [col.name for col in cur.description or ()]
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(header)
            yield buffer.getvalue()

            written = 0
            for row in cur:
                if written >= policy.row_limit:
                    break
                buffer = io.StringIO()
                csv.writer(buffer).writerow(row)
                yield buffer.getvalue()
                written += 1

            if cur.fetchone() is not None:
                yield TRUNCATION_MARKER + "\n"
    except ExecutionError as exc:
        raise ExportRefused(exc.message) from exc
    except Exception as exc:
        raise ExportRefused(f"export failed: {exc}") from exc
