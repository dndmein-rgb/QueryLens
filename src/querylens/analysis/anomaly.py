"""Flag points in a time series that sit far from their trailing median.

Method: for each point, take the median and MAD of the previous `window`
points. A point is anomalous when its robust z-score exceeds `threshold`.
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


@dataclass(frozen=True)
class Anomaly:
    """One flagged point.

    Attributes:
        index: Position in the input series.
        label: The point's label, such as a month.
        value: The observed value.
        baseline: The trailing median the value was compared against.
        robust_z: Signed robust z-score. Negative means below baseline.
    """

    index: int
    label: str
    value: Decimal
    baseline: Decimal
    robust_z: Decimal


def _mad(values: list[Decimal], center: Decimal) -> Decimal:
    return median([abs(v - center) for v in values])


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

        if spread == 0:
            # A flat history: any change at all is notable, but only if it differs.
            if value == center:
                continue
            z = Decimal("Infinity") if value > center else Decimal("-Infinity")
        else:
            z = (value - center) / spread

        if abs(z) > threshold:
            flagged.append(
                Anomaly(index=i, label=series[i][0], value=value, baseline=center, robust_z=z)
            )
    return flagged
