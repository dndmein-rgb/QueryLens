from querylens.charts.spec import parse_spec
from querylens.charts.validate import validate_spec

rows = [
    ["2025-01-01T00:00:00", "3020635.34"],
    ["2025-02-01T00:00:00", "2991422.53"],
]
spec = parse_spec({"type": "bar", "x": "month", "y": ["revenue"]})
print(validate_spec(spec, ["month", "revenue"], rows))
