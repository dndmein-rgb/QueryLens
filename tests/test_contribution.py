from decimal import Decimal

from querylens.analysis.contribution import SMALL_BASE_THRESHOLD, rank_contributions

CUR, PREV = "2026-03", "2026-02"


def test_contributions_sum_to_total_delta() -> None:
    rows = [
        ("North", PREV, Decimal("5000")),
        ("North", CUR, Decimal("4000")),
        ("West", PREV, Decimal("3000")),
        ("West", CUR, Decimal("4500")),
    ]
    total, contributions = rank_contributions(rows, CUR, PREV)
    assert total == Decimal("500")
    assert sum(c.delta for c in contributions) == total


def test_biggest_mover_ranks_first() -> None:
    rows = [
        ("North", PREV, Decimal("5000")),
        ("North", CUR, Decimal("1000")),
        ("West", PREV, Decimal("3000")),
        ("West", CUR, Decimal("2900")),
    ]
    _, contributions = rank_contributions(rows, CUR, PREV)
    assert contributions[0].segment == "North"
    assert contributions[0].delta == Decimal("-4000")


def test_share_of_change_is_hand_computed() -> None:
    rows = [
        ("A", PREV, Decimal("1000")),
        ("A", CUR, Decimal("500")),
        ("B", PREV, Decimal("1000")),
        ("B", CUR, Decimal("1000")),
    ]
    total, contributions = rank_contributions(rows, CUR, PREV)
    assert total == Decimal("-500")
    assert contributions[0].segment == "A"
    assert contributions[0].share_of_change == Decimal("1.000")


def test_segment_missing_in_one_period_counts_as_zero() -> None:
    rows = [("New", CUR, Decimal("800"))]
    total, contributions = rank_contributions(rows, CUR, PREV)
    assert total == Decimal("800")
    assert contributions[0].previous == Decimal("0")
    assert contributions[0].pct_change is None


def test_small_base_is_flagged() -> None:
    rows = [
        ("Tiny", PREV, Decimal(SMALL_BASE_THRESHOLD) - Decimal("1")),
        ("Tiny", CUR, Decimal("5")),
    ]
    _, contributions = rank_contributions(rows, CUR, PREV)
    assert contributions[0].small_base is True


def test_zero_total_change_gives_zero_shares() -> None:
    rows = [("A", PREV, Decimal("100")), ("A", CUR, Decimal("100"))]
    _, contributions = rank_contributions(rows, CUR, PREV)
    assert contributions[0].share_of_change == Decimal("0")


def test_unexpected_period_label_is_rejected() -> None:
    import pytest

    with pytest.raises(ValueError):
        rank_contributions([("A", "2020-01", Decimal("1"))], CUR, PREV)
