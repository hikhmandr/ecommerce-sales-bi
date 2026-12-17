"""Run bookkeeping shared by every pipeline step (audit schema)."""
from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Iterator

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from src.config import PROJECT_ROOT


def ensure_audit_schema(engine: Engine) -> None:
    ddl = (PROJECT_ROOT / "sql" / "00_raw_and_audit.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql(ddl)


def start_run(engine: Engine, step: str) -> int:
    with engine.begin() as conn:
        return int(conn.execute(text(
            "INSERT INTO audit.etl_run_log (pipeline_step) VALUES (:s) RETURNING run_id"),
            {"s": step}).scalar())


def finish_run(engine: Engine, run_id: int, status: str, message: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("""UPDATE audit.etl_run_log
                             SET finished_at = now(), status = :st, message = :m
                             WHERE run_id = :r"""), {"st": status, "m": message[:2000], "r": run_id})


@contextmanager
def tracked_run(engine: Engine, step: str, logger) -> Iterator[tuple[int, dict]]:
    """Open an audit run; mark it SUCCESS/FAILED when the block ends.
    The caller fills the yielded dict with a summary that is stored as the message."""
    ensure_audit_schema(engine)
    run_id = start_run(engine, step)
    summary: dict = {}
    logger.info("%s run %s started", step, run_id)
    try:
        yield run_id, summary
    except Exception as exc:
        logger.exception("%s run %s failed: %s", step, run_id, exc)
        finish_run(engine, run_id, "FAILED", f"{type(exc).__name__}: {exc}")
        raise
    finish_run(engine, run_id, "SUCCESS", json.dumps(summary, default=str))
    logger.info("%s run %s finished: %s", step, run_id, summary)


def write_rejects(conn: Connection, run_id: int, rejects: pd.DataFrame) -> int:
    """Persist rejected rows. Expects columns: source_table, business_key, rule_id, reason, record."""
    if rejects.empty:
        return 0
    payload = [
        {"r": run_id, "t": row.source_table, "k": row.business_key, "rule": row.rule_id,
         "reason": row.reason, "rec": json.dumps(row.record, default=str)}
        for row in rejects.itertuples(index=False)
    ]
    conn.execute(text("""
        INSERT INTO audit.rejected_records (run_id, source_table, business_key, rule_id, reason, record)
        VALUES (:r, :t, :k, :rule, :reason, CAST(:rec AS JSONB))"""), payload)
    return len(payload)
