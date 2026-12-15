"""Deterministic period comparison and contribution analysis. No LLM arithmetic."""

from querylens.analysis.contribution import Contribution, rank_contributions
from querylens.analysis.periods import Period, resolve_periods
from querylens.analysis.templates import DIMENSIONS, build_breakdown_sql, build_total_sql

__all__ = [
    "DIMENSIONS",
    "Contribution",
    "Period",
    "build_breakdown_sql",
    "build_total_sql",
    "rank_contributions",
    "resolve_periods",
]
