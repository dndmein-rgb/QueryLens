from querylens.charts.spec import parse_spec
from querylens.charts.validate import validate_spec
from querylens.config import load_settings
from querylens.safety.executor import run_query
from querylens.safety.validator import validate

s = load_settings()
q = validate(
    "SELECT DATE_TRUNC('month', paid_at) AS month, "
    "SUM(amount) AS revenue FROM payments "
    "WHERE paid_at >= '2025-01-01' "
    "AND paid_at < '2026-01-01' "
    "GROUP BY 1 ORDER BY 1",
    s.policy,
)
r = run_query(s.readonly_dsn, q, s.policy)
print({type(row[1]).__name__ for row in r.rows})
print(
    validate_spec(
        parse_spec({"type": "bar", "x": "month", "y": ["revenue"]}),
        list(r.columns),
        [list(x) for x in r.rows],
    )
)
