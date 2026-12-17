"""Load step: build/refresh the star schema (dw) and the reporting layer (mart).

The transformation into dimensions and facts is SQL (ELT): the warehouse is in the
same PostgreSQL database as staging, so set-based SQL is the fastest and most
transparent way to do it. This module runs the SQL files in the right order,
each in its own transaction, and records counts in the audit log.

  04_create_dw_schema.sql  only when the dw schema is missing, or with --rebuild
                           (it DROPs dw CASCADE, which also drops mart)
  05_load_dw.sql           always: idempotent upsert, writes only changed rows
  07_mart_views.sql        always: recreates the views and the customer_rfm
                           materialized view (so it is never stale), < 1 second
  grants                   re-grant SELECT on dw and mart to the read-only Power BI
                           login, if it exists (src/reporting_access.py)

Usage:  python -m src.load [--rebuild]
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.audit import tracked_run
from src.reporting_access import grant_read_access
from src.config import PROJECT_ROOT
from src.utils import get_engine, get_logger

log = get_logger("load")

SQL_DIR = PROJECT_ROOT / "sql"
DW_DDL = SQL_DIR / "04_create_dw_schema.sql"
DW_LOAD = SQL_DIR / "05_load_dw.sql"
MART_DDL = SQL_DIR / "07_mart_views.sql"

COUNT_SQL = """
SELECT (SELECT count(*) FROM dw.fact_orders)   AS fact_orders,
       (SELECT count(*) FROM dw.fact_sales)    AS fact_sales,
       (SELECT count(*) FROM dw.dim_customer)  AS dim_customer,
       (SELECT count(*) FROM dw.dim_product)   AS dim_product,
       (SELECT count(*) FROM mart.customer_rfm) AS mart_customer_rfm"""


class LoadError(RuntimeError):
    """Raised when a prerequisite for the load is missing."""


def schema_exists(engine: Engine, schema: str) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = :s)"),
                                 {"s": schema}).scalar())


def run_sql_file(engine: Engine, path: Path) -> float:
    """Execute a SQL file in one transaction through the driver connection.

    The DBAPI cursor is used without parameters, so '%' in the SQL is never read as a
    placeholder and the file runs exactly as `psql -1 -f` would run it."""
    started = time.perf_counter()
    sql = path.read_text(encoding="utf-8")
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cur:
            cur.execute(sql)
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()
    seconds = time.perf_counter() - started
    log.info("ran %-28s in %6.2f s", path.name, seconds)
    return seconds


def rows_written(engine: Engine, since) -> dict:
    """Rows inserted or updated by this load: the load stamps every row it writes
    (dw_loaded_at / dw_updated_at = now()) and skips rows that did not change."""
    with engine.connect() as conn:
        r = conn.execute(text("""
            SELECT (SELECT count(*) FROM dw.fact_orders  WHERE dw_loaded_at  >= :t) AS fact_orders_written,
                   (SELECT count(*) FROM dw.fact_sales   WHERE dw_loaded_at  >= :t) AS fact_sales_written,
                   (SELECT count(*) FROM dw.dim_customer WHERE dw_updated_at >= :t) AS dim_customer_written,
                   (SELECT count(*) FROM dw.dim_product  WHERE dw_updated_at >= :t) AS dim_product_written"""),
            {"t": since}).mappings().one()
    return dict(r)


def run(rebuild: bool = False) -> dict:
    engine = get_engine()
    with tracked_run(engine, "load", log) as (_, summary):
        if not schema_exists(engine, "staging"):
            raise LoadError("staging schema not found: run the clean step first")
        if rebuild or not schema_exists(engine, "dw"):
            summary["dw_schema"] = "rebuilt" if rebuild else "created"
            run_sql_file(engine, DW_DDL)
        else:
            summary["dw_schema"] = "kept"
        with engine.connect() as conn:
            before = conn.execute(text("SELECT clock_timestamp()")).scalar()
        summary["dw_load_seconds"] = round(run_sql_file(engine, DW_LOAD), 2)
        summary.update(rows_written(engine, before))
        summary["mart_seconds"] = round(run_sql_file(engine, MART_DDL), 2)
        # rebuilding dw/mart drops grants: give the Power BI login its read access back
        summary["powerbi_reader_granted"] = grant_read_access(engine)
        with engine.connect() as conn:
            summary.update(conn.execute(text(COUNT_SQL)).mappings().one())
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build and load the dw star schema and the mart layer.")
    parser.add_argument("--rebuild", action="store_true", help="drop and recreate the dw schema first")
    run(rebuild=parser.parse_args().rebuild)
