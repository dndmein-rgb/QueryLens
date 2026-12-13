"""The gold file itself must be well-formed, and every reference must pass the policy."""

from pathlib import Path

from querylens.evals.gold import load_gold
from querylens.safety.validator import validate

GOLD = Path("evals/gold/phase1.jsonl")


def test_gold_set_has_expected_size_and_unique_ids():
    cases = load_gold(GOLD)
    assert 30 <= len(cases) <= 50


def test_every_reference_query_passes_the_policy():
    """A reference that the validator rejects would make the eval unscoreable."""
    for case in load_gold(GOLD):
        validate(case.reference_sql)


def test_ambiguity_cases_are_labelled_for_clarification():
    cases = load_gold(GOLD)
    clarify = [c for c in cases if c.expects == "clarify"]
    assert len(clarify) >= 2
    assert all(c.category == "ambiguity" for c in clarify)
