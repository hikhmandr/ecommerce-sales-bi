"""One-command pipeline: raw CSV files -> raw -> staging -> dw -> mart -> validated.

    python -m src.pipeline              incremental run (default)
    python -m src.pipeline --force      reload every file and rerun every step
    python -m src.pipeline --rebuild    also drop and recreate the dw schema
    python -m src.pipeline --docs       also regenerate the generated docs and the analysis report

Steps
  1. extract   land the CSV files listed in data/raw/manifest.json (checksummed;
               unchanged files are skipped)
  2. clean     raw -> staging: types, rules, rejects, allocation (one transaction)
  3. load      staging -> dw star schema (upsert) -> mart views
  4. validate  46 data-quality rules over staging, dw and mart; any blocking
               failure stops the pipeline with exit code 1
  5. docs      (optional) data dictionary, diagrams, SQL analysis report,
               Power BI wireframes, page specs and reconciliation values

Incremental behaviour
  The source is a set of full snapshot files, so change is detected per file and
  per row, not with a date watermark:
  * extract skips files whose SHA-256 matches the last successful load;
  * the pipeline fingerprints its inputs (the manifest of file checksums plus the
    transformation code: clean.py and the SQL files). If the fingerprint equals
    the last successful pipeline run and the schemas exist, clean and load are
    skipped; validate still runs;
  * when the load does run, it writes only rows whose values changed.

Safety
  * a PostgreSQL advisory lock stops two pipeline runs from overlapping;
  * every step is recorded in audit.etl_run_log, the whole run as step 'pipeline';
  * exit codes: 0 success, 1 data-quality failure, 2 any other failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src import clean, extract, load, validate
from src.audit import tracked_run
from src.config import PROJECT_ROOT, get_settings
from src.utils import get_engine, get_logger

log = get_logger("pipeline")

LOCK_KEY = 0x45434F4D  # arbitrary constant: one pipeline at a time per database
# Inputs that decide what the warehouse contains. If none changed, clean+load are skipped.
TRANSFORM_CODE = [
    PROJECT_ROOT / "src" / "clean.py",
    PROJECT_ROOT / "sql" / "02_staging_schema.sql",
    PROJECT_ROOT / "sql" / "04_create_dw_schema.sql",
    PROJECT_ROOT / "sql" / "05_load_dw.sql",
    PROJECT_ROOT / "sql" / "07_mart_views.sql",
]
REQUIRED_OBJECTS = ["staging.orders", "dw.fact_orders", "dw.fact_sales", "mart.customer_rfm"]

EXIT_OK, EXIT_DQ, EXIT_ERROR = 0, 1, 2


class PipelineLocked(RuntimeError):
    """Another pipeline run holds the lock."""


def inputs_fingerprint() -> str:
    """SHA-256 over the source manifest (file checksums) and the transformation code."""
    digest = hashlib.sha256()
    manifest = get_settings().raw_data_dir / "manifest.json"
    for path in [manifest, *TRANSFORM_CODE]:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def last_successful_fingerprint(engine: Engine) -> str | None:
    with engine.connect() as conn:
        exists = conn.execute(text("SELECT to_regclass('audit.etl_run_log')")).scalar()
        if exists is None:
            return None
        msg = conn.execute(text("""
            SELECT message FROM audit.etl_run_log
            WHERE pipeline_step = 'pipeline' AND status = 'SUCCESS'
            ORDER BY run_id DESC LIMIT 1""")).scalar()
    try:
        return json.loads(msg).get("inputs_fingerprint") if msg else None
    except json.JSONDecodeError:
        return None


def warehouse_present(engine: Engine) -> bool:
    with engine.connect() as conn:
        return all(conn.execute(text("SELECT to_regclass(:o)"), {"o": o}).scalar() is not None
                   for o in REQUIRED_OBJECTS)


@contextmanager
def pipeline_lock(engine: Engine) -> Iterator[None]:
    """Session-level advisory lock held on a dedicated connection for the whole run."""
    with engine.connect() as conn:
        if not conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
            raise PipelineLocked("another pipeline run is in progress (advisory lock held)")
        conn.commit()
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            conn.commit()


def _timed(name: str, fn: Callable[[], object], steps: dict) -> object:
    started = time.perf_counter()
    log.info("=== step %s ===", name)
    try:
        result = fn()
    except Exception:
        steps[name] = {"status": "FAILED", "seconds": round(time.perf_counter() - started, 2)}
        raise
    steps[name] = {"status": "SUCCESS", "seconds": round(time.perf_counter() - started, 2)}
    return result


def _docs() -> None:
    from src import docs_gen, powerbi_reconciliation, powerbi_wireframes, run_analysis
    docs_gen.run()
    powerbi_wireframes.run()
    powerbi_reconciliation.run()
    if run_analysis.run(check=True) != 0:
        raise RuntimeError("analysis report has failing queries or missing findings")


def run(force: bool = False, rebuild: bool = False, docs: bool = False) -> dict:
    engine = get_engine()
    started = time.perf_counter()
    with pipeline_lock(engine), tracked_run(engine, "pipeline", log) as (_, summary):
        steps: dict = {}
        summary["steps"] = steps
        summary["options"] = {"force": force, "rebuild": rebuild, "docs": docs}

        files = _timed("extract", lambda: extract.run(force=force), steps)
        fingerprint = inputs_fingerprint()
        summary["inputs_fingerprint"] = fingerprint
        summary["files_loaded"] = sorted(f for f, s in files.items() if s == "LOADED")

        unchanged = (not force and not rebuild
                     and fingerprint == last_successful_fingerprint(engine)
                     and warehouse_present(engine))
        if unchanged:
            log.info("inputs unchanged since the last successful run and warehouse present: "
                     "skipping clean and load")
            steps["clean"] = steps["load"] = {"status": "SKIPPED_UNCHANGED", "seconds": 0}
        else:
            _timed("clean", clean.run, steps)
            summary["load"] = _timed("load", lambda: load.run(rebuild=rebuild), steps)

        results = _timed("validate", validate.run, steps)
        summary["rules"] = {"total": len(results), "passed": sum(r.passed for r in results)}

        if docs:
            _timed("docs", _docs, steps)
        summary["seconds"] = round(time.perf_counter() - started, 2)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the full ETL pipeline.")
    parser.add_argument("--force", action="store_true", help="reload all files and rerun every step")
    parser.add_argument("--rebuild", action="store_true", help="drop and recreate the dw schema")
    parser.add_argument("--docs", action="store_true", help="regenerate generated docs and the analysis report")
    args = parser.parse_args(argv)
    try:
        summary = run(force=args.force, rebuild=args.rebuild, docs=args.docs)
    except validate.DataQualityError as exc:
        log.error("PIPELINE STOPPED: data-quality failure: %s", exc)
        return EXIT_DQ
    except Exception as exc:  # noqa: BLE001 - top-level boundary: log and return an exit code
        log.error("PIPELINE FAILED: %s: %s", type(exc).__name__, exc)
        return EXIT_ERROR
    steps = ", ".join(f"{k} {v['status'].lower()} ({v['seconds']}s)" for k, v in summary["steps"].items())
    log.info("PIPELINE OK in %.1fs: %s", summary["seconds"], steps)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
