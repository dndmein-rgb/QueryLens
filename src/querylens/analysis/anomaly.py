"""Find months whose revenue is an outlier.

Two detectors:

- `detect_anomalies` compares each point with its trailing window. It finds
  spikes and sudden level shifts, but it reads sustained growth as anomalous.
- `detect_yoy_anomalies` compares each month with the same month last year,
  then scores those ratios against each other. It removes the yearly season
  and the growth trend, so it is the right detector for effects like a
  planted dip in one month.

Everything is deterministic and needs no database or LLM.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from statistics import median
from typing import Final

#: Scales MAD so that, for normal data, it estimates one standard deviation.
MAD_SCALE: Final = Decimal("1.4826")

DEFAULT_WINDOW: Final = 6
DEFAULT_THRESHOLD: Final = Decimal("3.5")

#: Fewer ratios than this and the robust spread is not meaningful.
MIN_YOY_POINTS: Final = 4


@dataclass(frozen=True)
class Anomaly:
    """One flagged point.

    Attributes:
        index: Position in the scored series.
        label: The point's label, such as a month.
        value: The observed value. For the year-over-year detector this is a ratio.
        baseline: The center the value was compared against.
        robust_z: Signed robust z-score. Negative means below the center.
            May be infinite when the rest of the series is perfectly flat.
    """

    index: int
    label: str
    value: Decimal
    baseline: Decimal
    robust_z: Decimal


def _mad(values: list[Decimal], center: Decimal) -> Decimal:
    return median([abs(v - center) for v in values])


def _z_score(value: Decimal, center: Decimal, spread: Decimal) -> Decimal:
    """Robust z-score. A flat spread gives infinity for any difference at all."""
    if spread == 0:
        if value == center:
            return Decimal(0)
        return Decimal("Infinity") if value > center else Decimal("-Infinity")
    return (value - center) / spread


def detect_anomalies(
    series: list[tuple[str, Decimal]],
    window: int = DEFAULT_WINDOW,
    threshold: Decimal = DEFAULT_THRESHOLD,
) -> list[Anomaly]:
    """Return points whose robust z-score against their trailing window exceeds the threshold.

    Args:
        series: ``(label, value)`` pairs in time order.
        window: Number of prior points used as the baseline. Must be at least 3.
        threshold: Absolute robust z-score above which a point is flagged.

    Returns:
        Anomalies in series order. Points without a full window are never flagged.

    Raises:
        ValueError: If ``window`` is below 3 or ``threshold`` is not positive.
    """
    if window < 3:
        raise ValueError("window must be at least 3")
    if threshold <= 0:
        raise ValueError("threshold must be positive")

    flagged: list[Anomaly] = []
    for i in range(window, len(series)):
        history = [v for _, v in series[i - window : i]]
        center = Decimal(str(median(history)))
        spread = _mad(history, center) * MAD_SCALE
        value = series[i][1]
        z = _z_score(value, center, spread)
        if abs(z) > threshold:
            flagged.append(
                Anomaly(index=i, label=series[i][0], value=value, baseline=center, robust_z=z)
            )
    return flagged


def flag_outliers(
    points: list[tuple[str, Decimal]],
    threshold: Decimal = DEFAULT_THRESHOLD,
) -> list[Anomaly]:
    """Flag points that sit far from the median of the whole population.

    Args:
        points: ``(label, value)`` pairs. Order does not matter.
        threshold: Absolute robust z-score above which a point is flagged.

    Returns:
        Anomalies in input order, or an empty list when there are too few points.
    """
    if threshold <= 0:
        raise ValueError("threshold must be positive")
    if len(points) < MIN_YOY_POINTS:
        return []

    values = [v for _, v in points]
    center = Decimal(str(median(values)))
    spread = _mad(values, center) * MAD_SCALE

    flagged: list[Anomaly] = []
    for i, (label, value) in enumerate(points):
        z = _z_score(value, center, spread)
        if abs(z) > threshold:
            flagged.append(Anomaly(index=i, label=label, value=value, baseline=center, robust_z=z))
    return flagged


def yoy_ratios(series: list[tuple[str, Decimal]]) -> list[tuple[str, Decimal]]:
    """Ratio of each month to the same month last year.

    Months without a prior-year match, or whose prior-year value is zero, are skipped.

    Args:
        series: ``(YYYY-MM, value)`` pairs.

    Returns:
        ``(YYYY-MM, ratio)`` pairs in input order.
    """
    values = dict(series)
    ratios: list[tuple[str, Decimal]] = []
    for label, value in series:
        year, month = label.split("-")
        prior_value = values.get(f"{int(year) - 1}-{month}")
        if prior_value is not None and prior_value > 0:
            ratios.append((label, value / prior_value))
    return ratios


def detect_yoy_anomalies(
    series: list[tuple[str, Decimal]],
    threshold: Decimal = DEFAULT_THRESHOLD,
) -> list[Anomaly]:
    """Flag months whose year-over-year ratio is an outlier among all months.

    Args:
        series: ``(YYYY-MM, value)`` pairs covering at least two years to be useful.
        threshold: Absolute robust z-score above which a month is flagged.

    Returns:
        Flagged months. ``value`` is the ratio to last year, and ``baseline``
        is the median ratio across months.
    """
    return flag_outliers(yoy_ratios(series), threshold)
