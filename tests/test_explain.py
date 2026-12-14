"""Explanation tests. Schema-level checks are offline. End-to-end checks need the sample DB."""

import json
from datetime import date

from querylens.app import make_graph
from querylens.llm import ScriptedLLM
from querylens.pipeline.explain import build_explanation, check_join
from querylens.pipeline.graph import answer
from querylens.safety.validator import ColumnRef, JoinCondition
from querylens.schema.introspect import introspect
from querylens.schema.models import Column, ForeignKey, Schema, Table

TODAY = date(2026, 7, 1)
STUB_TEXT = "stub schema text"

# Mirrors the real sample schema for the tables that matter here. Note that
# orders.region_id and customers.region_id both reference regions, but not each other.
SCHEMA = Schema(
    tables=(
        Table(
            name="regions",
            columns=(Column("id", "integer", False, True),),
        ),
        Table(
            name="customers",
            columns=(
                Column("id", "integer", False, True),
                Column("region_id", "integer", False),
            ),
            foreign_keys=(ForeignKey("region_id", "regions", "id"),),
        ),
        Table(
            name="orders",
            columns=(
                Column("id", "integer", False, True),
                Column("customer_id", "integer", False),
                Column("region_id", "integer", False),
            ),
            foreign_keys=(
                ForeignKey("customer_id", "customers", "id"),
                ForeignKey("region_id", "regions", "id"),
            ),
        ),
    ),
)


def _cond(lt: str, lc: str, rt: str, rc: str) -> JoinCondition:
    return JoinCondition(ColumnRef(lt, lc), ColumnRef(rt, rc))


def test_declared_foreign_key_is_accepted_in_either_direction() -> None:
    assert check_join(_cond("orders", "customer_id", "customers", "id"), SCHEMA).confidence == (
        "declared"
    )
    assert check_join(_cond("customers", "id", "orders", "customer_id"), SCHEMA).confidence == (
        "declared"
    )


def test_same_type_columns_without_a_foreign_key_are_uncertain() -> None:
    check = check_join(_cond("orders", "region_id", "customers", "region_id"), SCHEMA)
    assert check.confidence == "uncertain"
    assert "no declared foreign key" in check.reason


def test_unresolved_join_is_uncertain() -> None:
    check = check_join(JoinCondition(None, None), SCHEMA)
    assert check.confidence == "uncertain"
    assert check.left == "unresolved"


def test_missing_structure_is_uncertain_not_declared() -> None:
    check = check_join(_cond("orders", "customer_id", "customers", "id"), None)
    assert check.confidence == "uncertain"
    assert "not loaded" in check.reason


def test_sample_overlap_is_reported_but_never_upgrades_confidence() -> None:
    schema = Schema(
        tables=(
            Table(
                name="a",
                columns=(Column("code", "text", False, sample_values=("US", "DE", "IN")),),
            ),
            Table(
                name="b",
                columns=(Column("country", "text", False, sample_values=("US", "DE", "IN")),),
            ),
        ),
    )
    check = check_join(_cond("a", "code", "b", "country"), schema)
    assert check.confidence == "uncertain"
    assert "overlap 100%" in check.reason


def test_explanation_has_tables_and_empty_join_lists_when_no_joins() -> None:
    explanation = build_explanation(frozenset({"regions"}), (), (), SCHEMA)
    assert explanation.tables == ("regions",)
    assert explanation.joins == ()
    assert explanation.uncertain_joins == ()


def _graph(ro_dsn: str, sql: str):
    reply = json.dumps({"sql": sql, "explanation": "x", "assumptions": ["Counts all orders."]})
    return make_graph(
        dsn=ro_dsn,
        llm=ScriptedLLM([reply]),
        schema_loader=lambda: STUB_TEXT,
        structure_loader=lambda: introspect(ro_dsn),
    )


def test_declared_join_reports_tables_assumptions_and_no_uncertainty(ro_dsn: str) -> None:
    sql = "SELECT COUNT(*) AS n FROM orders o JOIN customers c ON c.id = o.customer_id"
    result = answer(_graph(ro_dsn, sql), "How many orders per customer?", TODAY)

    assert result.error is None
    assert result.tables == ("customers", "orders")
    assert [j.confidence for j in result.joins] == ["declared"]
    assert result.uncertain_joins == ()
    assert result.assumptions == ("Counts all orders.",)


def test_silent_join_on_unrelated_columns_is_flagged(ro_dsn: str) -> None:
    # Both sides are text, unrelated, and not a declared foreign key. The query runs,
    # so without the explainer this join would pass silently.
    sql = "SELECT COUNT(*) AS n FROM regions a JOIN regions b ON a.country = b.country"
    result = answer(_graph(ro_dsn, sql), "How many region pairs share a country?", TODAY)

    assert result.error is None
    assert len(result.uncertain_joins) == 1
    flagged = result.uncertain_joins[0]
    assert {flagged.left, flagged.right} == {"regions.country"}


def test_query_without_joins_still_returns_empty_join_fields(ro_dsn: str) -> None:
    sql = "SELECT COUNT(*) AS n FROM regions"
    result = answer(_graph(ro_dsn, sql), "How many regions?", TODAY)

    assert result.tables == ("regions",)
    assert result.joins == ()
    assert result.uncertain_joins == ()
