"""Tests for src/validate.py: rule parsing (unit) and proof that the rules
actually catch broken data (integration, inside a rolled-back transaction)."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from src import validate
from src.config import PROJECT_ROOT

RULE_FILE = PROJECT_ROOT / "sql" / "03_data_quality.sql"


def test_parse_rules_reads_annotations():
    sql = """
-- header text with @rule mentioned in prose must be ignored
-- @rule R_ONE
-- @severity WARN
-- @threshold 5
-- @description first
SELECT 1 AS violations;

-- @rule R_TWO
-- @description second, defaults apply
SELECT 0 AS violations;
"""
    rules = validate.parse_rules(sql, "staging")
    assert [(r.rule_id, r.severity, r.threshold) for r in rules] == [("R_ONE", "WARN", 5), ("R_TWO", "ERROR", 0)]
    assert rules[0].sql == "SELECT 1 AS violations"


def test_parse_rules_rejects_duplicates_and_bad_severity():
    with pytest.raises(ValueError, match="duplicate"):
        validate.parse_rules("-- @rule A\nSELECT 0;\n-- @rule A\nSELECT 0;", "x")
    with pytest.raises(ValueError, match="severity"):
        validate.parse_rules("-- @rule A\n-- @severity FATAL\nSELECT 0;", "x")


def test_catalogue_parses():
    rules = validate.load_rules([RULE_FILE])
    assert len(rules) >= 20
    assert {r.severity for r in rules} <= {"ERROR", "WARN", "INFO"}


# ------------------------------------------------------------------ integration
def _staging_ready() -> bool:
    try:
        from src.utils import get_engine
        with get_engine().connect() as conn:
            return conn.execute(text("SELECT to_regclass('staging.order_items')")).scalar() is not None
    except Exception:
        return False


needs_staging = pytest.mark.skipif(not _staging_ready(), reason="staging layer not built")


def _rules_by_id() -> dict[str, validate.Rule]:
    return {r.rule_id: r for r in validate.load_rules([RULE_FILE])}


@needs_staging
def test_all_rules_pass_on_current_staging():
    from src.utils import get_engine
    with get_engine().connect() as conn:
        failures = {r.rule_id: v for r in validate.load_rules([RULE_FILE])
                    if (v := conn.execute(text(r.sql)).scalar()) > r.threshold}
    assert failures == {}


@needs_staging
@pytest.mark.parametrize("rule_id, corruption", [
    ("STG_REC_02", "UPDATE staging.order_items SET net_sales = net_sales + 0.01 "
                   "WHERE (order_id, line_number) = (SELECT order_id, line_number FROM staging.order_items LIMIT 1)"),
    ("STG_RULE_03", "UPDATE staging.orders SET is_revenue_recognised = TRUE "
                    "WHERE order_id = (SELECT order_id FROM staging.orders WHERE order_status = 'Cancelled' LIMIT 1)"),
    ("STG_RULE_05", "UPDATE staging.orders SET return_reason = NULL "
                    "WHERE order_id = (SELECT order_id FROM staging.orders WHERE order_status = 'Returned' LIMIT 1)"),
    ("STG_VOL_03", "DELETE FROM staging.order_items "
                   "WHERE order_id = (SELECT order_id FROM staging.order_items GROUP BY order_id "
                   "HAVING count(*) = 1 LIMIT 1)"),
    # 300 rejected customers = 1.2% of 25,000: a reject spike must stop the pipeline
    ("STG_VOL_04", "INSERT INTO audit.rejected_records (run_id, source_table, business_key, rule_id, reason, record) "
                   "SELECT (SELECT max(run_id) FROM audit.etl_run_log WHERE pipeline_step = 'clean' "
                   "AND status = 'SUCCESS'), 'raw.customers', 'TEST-' || g, 'TEST', 'test', '{}'::jsonb "
                   "FROM generate_series(1, 300) g"),
])
def test_rule_detects_corruption(rule_id, corruption):
    """Break the data on purpose, check the rule fires, then roll everything back."""
    from src.utils import get_engine
    rule = _rules_by_id()[rule_id]
    with get_engine().connect() as conn:
        trans = conn.begin()
        try:
            assert conn.execute(text(rule.sql)).scalar() <= rule.threshold
            conn.execute(text(corruption))
            assert conn.execute(text(rule.sql)).scalar() > rule.threshold
        finally:
            trans.rollback()
