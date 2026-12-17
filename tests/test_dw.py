"""Integration tests for the star schema (dw). Skipped when the warehouse is not built.
Every test that writes runs inside a transaction that is rolled back."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from src import validate
from src.config import PROJECT_ROOT

DW_RULES = PROJECT_ROOT / "sql" / "06_dw_quality.sql"
LOAD_SQL = (PROJECT_ROOT / "sql" / "05_load_dw.sql").read_text(encoding="utf-8")


def _dw_ready() -> bool:
    try:
        from src.utils import get_engine
        with get_engine().connect() as conn:
            return conn.execute(text("SELECT to_regclass('dw.fact_sales')")).scalar() is not None
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _dw_ready(), reason="dw schema not built")


@pytest.fixture
def conn():
    from src.utils import get_engine
    with get_engine().connect() as connection:
        trans = connection.begin()
        try:
            yield connection
        finally:
            trans.rollback()


def _state(conn) -> dict:
    """Row counts plus the latest write timestamps: unchanged state = nothing written."""
    return conn.execute(text("""
        SELECT (SELECT count(*) FROM dw.fact_orders)       AS orders,
               (SELECT count(*) FROM dw.fact_sales)        AS lines,
               (SELECT count(*) FROM dw.dim_customer)      AS customers,
               (SELECT count(*) FROM dw.dim_product)       AS products,
               (SELECT max(dw_loaded_at) FROM dw.fact_orders) AS orders_written,
               (SELECT max(dw_loaded_at) FROM dw.fact_sales)  AS lines_written,
               (SELECT max(dw_updated_at) FROM dw.dim_customer) AS customers_written""")).mappings().one()


def test_dw_rules_parse_with_layer():
    rules = validate.load_rules([DW_RULES])
    assert rules and {r.layer for r in rules} == {"dw"}


def test_all_dw_rules_pass(conn):
    failures = {r.rule_id: v for r in validate.load_rules([DW_RULES])
                if (v := conn.execute(text(r.sql)).scalar()) > r.threshold}
    assert failures == {}


def test_reload_is_idempotent(conn):
    """Running the load again on unchanged staging must not insert, update or delete anything."""
    before = dict(_state(conn))
    conn.exec_driver_sql(LOAD_SQL)
    assert dict(_state(conn)) == before


def test_reload_applies_scd1_change(conn):
    """A changed attribute in staging overwrites the dimension row in place (SCD Type 1):
    same surrogate key, new value, updated timestamp, no new row."""
    cid = "CUST-000001"
    key_before, rows_before = conn.execute(text(
        "SELECT customer_key, (SELECT count(*) FROM dw.dim_customer) FROM dw.dim_customer WHERE customer_id = :c"),
        {"c": cid}).one()
    conn.execute(text("UPDATE staging.customers SET customer_segment = 'VIP-TEST' WHERE customer_id = :c"), {"c": cid})
    conn.exec_driver_sql(LOAD_SQL)
    key_after, segment, rows_after = conn.execute(text(
        "SELECT customer_key, customer_segment, (SELECT count(*) FROM dw.dim_customer) "
        "FROM dw.dim_customer WHERE customer_id = :c"), {"c": cid}).one()
    assert (key_after, segment, rows_after) == (key_before, "VIP-TEST", rows_before)


def test_reload_removes_deleted_source_orders(conn):
    """An order that disappears from staging is removed from both facts on the next load."""
    oid = conn.execute(text("SELECT order_id FROM dw.fact_orders LIMIT 1")).scalar()
    conn.execute(text("DELETE FROM staging.order_items WHERE order_id = :o"), {"o": oid})
    conn.execute(text("DELETE FROM staging.orders WHERE order_id = :o"), {"o": oid})
    conn.exec_driver_sql(LOAD_SQL)
    left = conn.execute(text("SELECT (SELECT count(*) FROM dw.fact_orders WHERE order_id = :o) "
                             "+ (SELECT count(*) FROM dw.fact_sales WHERE order_id = :o)"), {"o": oid}).scalar()
    assert left == 0


def test_joining_facts_double_counts(conn):
    """Documents WHY facts are never joined at line level: order revenue would be
    repeated once per line. Both facts alone give the same (correct) total."""
    right = conn.execute(text("SELECT sum(net_sales) FROM dw.fact_orders")).scalar()
    wrong = conn.execute(text(
        "SELECT sum(o.net_sales) FROM dw.fact_orders o JOIN dw.fact_sales s USING (order_id)")).scalar()
    lines = conn.execute(text("SELECT sum(net_sales) FROM dw.fact_sales")).scalar()
    assert lines == right and wrong > 3 * right


def test_unknown_member_catches_missing_dimension_row(conn):
    """If a product is missing from dim_product, the line still loads (key -1)
    and rule DW_KEY_01 reports it instead of the row silently disappearing."""
    rule = {r.rule_id: r for r in validate.load_rules([DW_RULES])}["DW_KEY_01"]
    pid = conn.execute(text("SELECT product_id FROM dw.dim_product WHERE product_key > 0 LIMIT 1")).scalar()
    # simulate a line whose product never reached the dimension (staging FK lifted inside the test transaction)
    conn.execute(text("ALTER TABLE staging.order_items DROP CONSTRAINT order_items_product_id_fkey"))
    conn.execute(text("UPDATE staging.order_items SET product_id = 'PROD-GHOST' WHERE product_id = :p"), {"p": pid})
    conn.exec_driver_sql(LOAD_SQL)
    assert conn.execute(text(rule.sql)).scalar() > 0
    assert conn.execute(text("SELECT count(*) FROM dw.fact_sales")).scalar() == \
        conn.execute(text("SELECT count(*) FROM staging.order_items")).scalar()
