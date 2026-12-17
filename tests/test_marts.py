"""Tests for the reporting layer (mart) and the analytical query catalogue.
Skipped when the mart schema is not built. Every test that writes runs inside
a transaction that is rolled back."""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text

from src import run_analysis, validate
from src.config import PROJECT_ROOT

MART_RULES = PROJECT_ROOT / "sql" / "09_mart_quality.sql"


def _mart_ready() -> bool:
    try:
        from src.utils import get_engine
        with get_engine().connect() as conn:
            return conn.execute(text("SELECT to_regclass('mart.customer_rfm')")).scalar() is not None
    except Exception:
        return False


needs_mart = pytest.mark.skipif(not _mart_ready(), reason="mart schema not built")


@pytest.fixture
def conn():
    from src.utils import get_engine
    with get_engine().connect() as connection:
        trans = connection.begin()
        try:
            yield connection
        finally:
            trans.rollback()


def _failing(conn, rule_ids: set[str] | None = None) -> dict[str, int]:
    out = {}
    for r in validate.load_rules([MART_RULES]):
        if rule_ids and r.rule_id not in rule_ids:
            continue
        if (v := conn.execute(text(r.sql)).scalar()) > r.threshold:
            out[r.rule_id] = v
    return out


# ---------------------------------------------------------------- business insights (no DB)
INSIGHT_PARTS = ["Business question", "Data evidence", "Analytical method", "Key finding",
                 "Business implication", "Recommended action", "Expected business impact"]


def test_business_insights_follow_the_seven_part_structure_and_cite_real_queries():
    import re
    doc = (PROJECT_ROOT / "docs" / "business_insights.md").read_text(encoding="utf-8")
    known = {q.query_id for q in run_analysis.parse_queries()}
    cited = set(re.findall(r"\bQ\d{2}\b", doc))
    assert cited and cited <= known, f"unknown query ids cited: {sorted(cited - known)}"
    sections = re.split(r"^## \d+\. ", doc, flags=re.M)[1:]
    assert len(sections) >= 6
    for s in sections:
        parts = re.findall(r"^\d\. \*\*(.+?)\.\*\*", s, flags=re.M)
        assert parts == INSIGHT_PARTS, s.splitlines()[0]


# ---------------------------------------------------------------- query catalogue (no DB)
def test_query_catalogue_parses_with_all_annotations():
    queries = run_analysis.parse_queries()
    assert len(queries) == 28
    assert [q.query_id for q in queries] == [f"Q{i:02d}" for i in range(1, 29)]
    for q in queries:
        assert q.sql and not q.sql.lstrip().startswith("--")
        assert q.notes["finding"] != run_analysis.PLACEHOLDER, f"{q.query_id} has no finding"


def test_markdown_table_formats_values():
    md = run_analysis.to_markdown(["order_year", "net_sales", "share"],
                                  [(2025, Decimal("28573797.31"), Decimal("0.4144")), (2024, None, None)])
    assert "| 2025 | 28,573,797.31 | 0.4144 |" in md
    assert "| 2024 |  |  |" in md


# ---------------------------------------------------------------- mart rules
@needs_mart
def test_mart_rules_parse_with_layer():
    rules = validate.load_rules([MART_RULES])
    assert len(rules) == 9 and {r.layer for r in rules} == {"mart"}


@needs_mart
def test_all_mart_rules_pass(conn):
    assert _failing(conn) == {}


@needs_mart
def test_headline_kpis_match_locked_values(conn):
    """The numbers reconciled in Phases 3-4 still come out of the reporting layer."""
    kpi = conn.execute(text("SELECT net_sales, orders, gross_profit FROM mart.v_kpi_summary")).one()
    assert kpi.net_sales == Decimal("144195838.50")
    assert kpi.orders == 113559


@needs_mart
def test_every_query_runs(conn):
    for q in run_analysis.parse_queries():
        rows = conn.execute(text(q.sql)).fetchall()
        assert rows, f"{q.query_id} returned no rows"


@needs_mart
def test_stale_materialized_view_is_caught(conn):
    """Deleting a recognised order without refreshing customer_rfm must fail MART_RFM_01."""
    order_id = conn.execute(text("""
        SELECT order_id FROM mart.v_recognised_orders ORDER BY order_ts DESC LIMIT 1""")).scalar()
    conn.execute(text("DELETE FROM dw.fact_sales WHERE order_id = :o"), {"o": order_id})
    conn.execute(text("DELETE FROM dw.fact_orders WHERE order_id = :o"), {"o": order_id})
    assert "MART_RFM_01" in _failing(conn, {"MART_RFM_01"})
    conn.execute(text("REFRESH MATERIALIZED VIEW mart.customer_rfm"))
    assert "MART_RFM_01" not in _failing(conn, {"MART_RFM_01"})


@needs_mart
def test_double_counted_returning_customers_definition_would_be_caught(conn):
    """The old 'order number > 1' definition double counts customers whose first and second
    orders fall in the same month; the view must give New + Returning = Active."""
    overlap = conn.execute(text("""
        SELECT count(*) FROM (
            SELECT order_month, customer_key
            FROM mart.v_recognised_orders
            GROUP BY 1, 2
            HAVING min(recognised_order_number) = 1 AND max(recognised_order_number) > 1) x""")).scalar()
    assert overlap > 0  # the trap exists in the data
    assert "MART_SEQ_02" not in _failing(conn, {"MART_SEQ_02"})


@needs_mart
def test_rfm_ties_share_a_score(conn):
    """cume_dist scoring: customers with the same frequency always get the same F score."""
    split = conn.execute(text("""
        SELECT count(*) FROM (SELECT frequency FROM mart.customer_rfm
                              GROUP BY frequency HAVING count(DISTINCT f_score) > 1) x""")).scalar()
    assert split == 0


@needs_mart
def test_cohort_view_hides_unobserved_months(conn):
    last = conn.execute(text("SELECT max(activity_month) FROM mart.v_cohort_retention")).scalar()
    end = conn.execute(text("SELECT date_trunc('month', last_data_date)::date FROM mart.v_analysis_date")).scalar()
    assert last == end
