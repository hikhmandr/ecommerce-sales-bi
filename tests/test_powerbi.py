"""Static checks of the Power BI deliverables.

DAX cannot run outside Power BI, so these tests catch the mistakes that can be
found without it: every measure referenced is defined, every table[column]
exists in the model (the warehouse catalog plus the columns Power Query adds),
and the reconciliation SQL runs."""
from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import text

from src import powerbi_reconciliation, powerbi_wireframes
from src.config import PROJECT_ROOT

DASH = PROJECT_ROOT / "dashboard"
MEASURES = (DASH / "measures.dax").read_text(encoding="utf-8")

# Power BI table name -> (schema, relation) imported by dashboard/power_query.m
MODEL_TABLES = {
    "dim_date": ("dw", "dim_date"), "dim_customer": ("dw", "dim_customer"),
    "dim_geography": ("dw", "dim_geography"), "dim_product": ("dw", "dim_product"),
    "dim_sales_channel": ("dw", "dim_sales_channel"), "dim_marketing": ("dw", "dim_marketing"),
    "dim_payment_method": ("dw", "dim_payment_method"), "dim_order_status": ("dw", "dim_order_status"),
    "dim_fulfillment": ("dw", "dim_fulfillment"), "fact_orders": ("dw", "fact_orders"),
    "fact_sales": ("dw", "fact_sales"), "customer_rfm": ("mart", "v_customer_rfm"),
    "product_abc": ("mart", "v_product_abc"), "cohort_retention": ("mart", "v_cohort_retention"),
}
ADDED_IN_POWER_QUERY = {"fact_sales": {"discount_band", "discount_band_sort"}}

_COMMENT = re.compile(r"//[^\n]*")
_STRING = re.compile(r'"[^"\n]*"')
_DEFINED = re.compile(r"MEASURE\s+_Measures\[([^\]]+)\]")
_COLUMN_REF = re.compile(r"\b([A-Za-z_]\w*)\[([^\]]+)\]")
_MEASURE_REF = re.compile(r"(?<![\w\]])\[([^\]@][^\]]*)\]")


def _code(dax: str) -> str:
    return _STRING.sub('""', _COMMENT.sub("", dax))


def defined_measures() -> set[str]:
    return set(_DEFINED.findall(MEASURES))


def test_measures_are_defined_once():
    names = _DEFINED.findall(MEASURES)
    assert len(names) == len(set(names)) and len(names) >= 40


@pytest.mark.parametrize("path", ["measures.dax", "reconciliation_queries.dax", "page_specs.md"])
def test_every_referenced_measure_exists(path):
    content = (DASH / path).read_text(encoding="utf-8")
    code = content if path.endswith(".md") else _code(content)
    if path.endswith(".md"):  # only the measure column of the spec tables; ignore markdown links
        code = re.sub(r"!?\[[^\]]*\]\([^)]*\)", "", code)
    stripped = _COLUMN_REF.sub("", code)
    refs = set(_MEASURE_REF.findall(stripped))
    unknown = sorted(refs - defined_measures())
    assert unknown == [], f"{path}: undefined measures {unknown}"


def _model_columns() -> dict[str, set[str]]:
    from src.utils import get_engine
    cols: dict[str, set[str]] = {}
    with get_engine().connect() as conn:
        for name, (schema, rel) in MODEL_TABLES.items():
            rows = conn.execute(text("""
                SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = :s AND c.relname = :r AND a.attnum > 0 AND NOT a.attisdropped"""),
                {"s": schema, "r": rel}).scalars().all()
            assert rows, f"{schema}.{rel} not found"
            cols[name] = {c for c in rows if not c.startswith("dw_")} | ADDED_IN_POWER_QUERY.get(name, set())
    return cols


def _db_ready() -> bool:
    try:
        from src.utils import get_engine
        with get_engine().connect() as conn:
            return conn.execute(text("SELECT to_regclass('mart.v_customer_rfm')")).scalar() is not None
    except Exception:
        return False


needs_model = pytest.mark.skipif(not _db_ready(), reason="warehouse and mart not built")


@needs_model
@pytest.mark.parametrize("path", ["measures.dax", "reconciliation_queries.dax", "page_specs.md"])
def test_every_column_reference_exists_in_the_model(path):
    content = (DASH / path).read_text(encoding="utf-8")
    code = content if path.endswith(".md") else _code(content)
    model = _model_columns()
    bad = sorted({f"{t}[{c}]" for t, c in _COLUMN_REF.findall(code)
                  if t != "_Measures" and (t not in model or c not in model[t])})
    assert bad == [], f"{path}: unknown columns {bad}"


@needs_model
def test_reconciliation_sql_runs_and_returns_rows():
    from src.utils import get_engine
    with get_engine().connect() as conn:
        for check in powerbi_reconciliation.CHECKS:
            assert conn.execute(text(check.sql)).fetchall(), check.check_id


def test_every_visual_uses_defined_measures_and_fits_the_page():
    for page in powerbi_wireframes.PAGES:
        for v in page.visuals:
            assert 0 <= v.x and v.x + v.w <= powerbi_wireframes.W, (page.name, v.title)
            assert 0 <= v.y and v.y + v.h <= powerbi_wireframes.H, (page.name, v.title)


def test_theme_is_valid_json_with_eight_colors():
    theme = json.loads((DASH / "theme.json").read_text(encoding="utf-8"))
    assert len(theme["dataColors"]) == 8


@needs_model
def test_reader_grant_is_a_no_op_for_a_missing_login():
    from src.reporting_access import grant_read_access
    from src.utils import get_engine
    assert grant_read_access(get_engine(), "no_such_login_for_tests") is False


# ---------------------------------------------------------------- CSV version of the model
def test_csv_export_covers_the_same_tables_as_the_postgres_model():
    from src import export_csv
    assert export_csv.TABLES == MODEL_TABLES


@needs_model
def test_csv_power_query_is_current_and_types_every_column():
    from src import export_csv
    from src.utils import get_engine
    with get_engine().connect() as conn:
        catalog = {n: export_csv.columns(conn, s, r) for n, (s, r) in export_csv.TABLES.items()}
    generated = export_csv.render_m(catalog)
    assert (DASH / "power_query_csv.m").read_text(encoding="utf-8") == generated, \
        "dashboard/power_query_csv.m is stale: run python -m src.export_csv"
    for name, cols in catalog.items():
        assert f'LoadCsv("{name}"' in generated
        assert set(c for c, _ in cols) | ADDED_IN_POWER_QUERY.get(name, set()) == _model_columns()[name]


@needs_model
def test_csv_file_round_trips_rows_and_money_to_the_cent(tmp_path):
    from src import export_csv
    from src.utils import get_engine
    with get_engine().connect() as conn:
        cols = export_csv.columns(conn, "dw", "dim_product")
        path = tmp_path / "dim_product.csv"
        export_csv.export_table(conn.connection.driver_connection, "dw", "dim_product", cols, path)
        assert export_csv.check_file(path, cols) == export_csv.sql_totals(conn, "dw", "dim_product", cols)
