"""Extract step: land the Kaggle CSV files in the PostgreSQL `raw` schema.

Design decisions
----------------
* Every column lands as TEXT. Typing and cleaning happen later (clean.py), so a
  bad value can never make the landing step fail or be silently coerced.
* Each file is checked against data/raw/manifest.json (SHA-256 + row count)
  before loading, so we know exactly which version of the source we hold.
* Loads are idempotent: if a file with the same checksum was already loaded
  successfully and the table still holds the same rows, the file is skipped.
  A changed file (or --force) replaces the raw table inside one transaction.
* Every run and every file is recorded in audit.etl_run_log / audit.file_load_log.

Usage:  python -m src.extract [--force]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from src.config import PROJECT_ROOT, get_settings
from src.utils import get_engine, get_logger

log = get_logger("extract")

# Columns each file must contain. Extra columns are allowed (logged as a warning)
# so a new source version does not silently drop data; missing ones fail the run.
REQUIRED_COLUMNS: dict[str, set[str]] = {
    "ecommerce_sales_customer_analytics_150k.csv": {
        "order_id", "order_date", "order_time", "order_status", "sales_channel",
        "customer_id", "payment_method", "currency", "quantity", "gross_sales",
        "discount_amount", "tax_amount", "shipping_cost", "net_sales",
        "product_cost", "profit",
    },
    "order_items.csv": {
        "order_id", "product_id", "quantity", "unit_price", "discount_amount",
        "gross_sales", "tax_amount", "shipping_cost", "net_sales", "product_cost", "profit",
    },
    "customer_master.csv": {"customer_id", "customer_name", "customer_country", "customer_state"},
    "product_catalog.csv": {"product_id", "product_name", "product_category", "unit_price", "product_cost"},
    "dataset_statistics.csv": {"Total Transactions", "Total Revenue"},
}

META_COLUMNS = ("_row_num", "_source_file", "_file_sha256", "_loaded_at")


class ExtractError(RuntimeError):
    """Raised when a source file fails a pre-load check."""


@dataclass(frozen=True)
class SourceFile:
    file_name: str
    path: Path
    target_table: str          # e.g. raw.orders
    expected_sha256: str
    expected_rows: int


def sha256_of(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def to_identifier(column: str) -> str:
    """Turn a CSV header into a safe snake_case SQL identifier."""
    ident = re.sub(r"[^0-9a-zA-Z]+", "_", column.strip()).strip("_").lower()
    if not ident or ident[0].isdigit():
        ident = f"c_{ident}"
    return ident


def read_header_and_count(path: Path) -> tuple[list[str], int]:
    """Return the CSV header and the number of data records (CSV-aware, so
    quoted values containing newlines are counted correctly)."""
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            raise ExtractError(f"{path.name}: file is empty")
        rows = sum(1 for _ in reader)
    return header, rows


def load_manifest(raw_dir: Path) -> list[SourceFile]:
    manifest_path = raw_dir / "manifest.json"
    if not manifest_path.exists():
        raise ExtractError(f"Manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return [
        SourceFile(name, raw_dir / name, spec["table"], spec["sha256"], int(spec["rows"]))
        for name, spec in manifest["files"].items()
    ]


def validate_file(src: SourceFile) -> tuple[list[str], str, int]:
    """Pre-load checks. Returns (header, sha256, row_count) or raises ExtractError."""
    if not src.path.exists():
        raise ExtractError(f"{src.file_name}: not found in {src.path.parent}. "
                           "Download it from Kaggle (see data/README.md).")
    checksum = sha256_of(src.path)
    if checksum != src.expected_sha256:
        raise ExtractError(f"{src.file_name}: checksum {checksum[:12]}… does not match manifest "
                           f"{src.expected_sha256[:12]}…. The source changed; review it and update the manifest.")
    header, rows = read_header_and_count(src.path)
    if len(set(header)) != len(header):
        raise ExtractError(f"{src.file_name}: duplicate column names in header")
    missing = REQUIRED_COLUMNS.get(src.file_name, set()) - set(header)
    if missing:
        raise ExtractError(f"{src.file_name}: missing required columns {sorted(missing)}")
    if rows != src.expected_rows:
        raise ExtractError(f"{src.file_name}: {rows} rows, manifest expects {src.expected_rows}")
    return header, checksum, rows


def already_loaded(conn: Connection, src: SourceFile, checksum: str, rows: int) -> bool:
    last = conn.execute(text("""
        SELECT sha256, rows_loaded FROM audit.file_load_log
        WHERE file_name = :f AND status = 'LOADED'
        ORDER BY load_id DESC LIMIT 1"""), {"f": src.file_name}).first()
    if last is None or last.sha256 != checksum or last.rows_loaded != rows:
        return False
    schema, table = src.target_table.split(".")
    exists = conn.execute(text("SELECT to_regclass(:t)"), {"t": src.target_table}).scalar()
    if exists is None:
        return False
    current = conn.execute(text(f'SELECT count(*) FROM "{schema}"."{table}"')).scalar()
    return current == rows


def land_file(conn: Connection, src: SourceFile, header: list[str], checksum: str) -> int:
    """(Re)create the raw table and bulk-load the file with COPY. Runs inside
    the caller's transaction, so a failure leaves the previous table intact."""
    schema, table = src.target_table.split(".")
    columns = [to_identifier(c) for c in header]
    if len(set(columns)) != len(columns):
        raise ExtractError(f"{src.file_name}: column names collide after normalisation")
    col_defs = ",\n  ".join(f'"{c}" TEXT' for c in columns)
    conn.execute(text(f'DROP TABLE IF EXISTS "{schema}"."{table}"'))
    conn.execute(text(f"""
        CREATE TABLE "{schema}"."{table}" (
          _row_num     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          {col_defs},
          _source_file TEXT        NOT NULL DEFAULT '{src.file_name}',
          _file_sha256 CHAR(64)    NOT NULL DEFAULT '{checksum}',
          _loaded_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )"""))
    quoted_cols = ", ".join(f'"{c}"' for c in columns)
    copy_sql = (f'COPY "{schema}"."{table}" ({quoted_cols}) '
                "FROM STDIN WITH (FORMAT csv, HEADER true, NULL '')")
    raw_conn = conn.connection.driver_connection  # psycopg connection, same transaction
    with raw_conn.cursor() as cur, src.path.open("rb") as fh:
        with cur.copy(copy_sql) as copy:
            while chunk := fh.read(1 << 20):
                copy.write(chunk)
    loaded = conn.execute(text(f'SELECT count(*) FROM "{schema}"."{table}"')).scalar()
    conn.execute(text(f"COMMENT ON TABLE \"{schema}\".\"{table}\" IS "
                      f"'Raw landing of {src.file_name}; all columns TEXT'"))
    return int(loaded)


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


def log_file(engine: Engine, run_id: int, src: SourceFile, checksum: str,
             rows_in_file: int, rows_loaded: int, status: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO audit.file_load_log
              (run_id, file_name, target_table, sha256, rows_in_file, rows_loaded, status)
            VALUES (:r, :f, :t, :h, :n, :l, :s)"""),
            {"r": run_id, "f": src.file_name, "t": src.target_table, "h": checksum,
             "n": rows_in_file, "l": rows_loaded, "s": status})


def run(force: bool = False) -> dict[str, str]:
    settings = get_settings()
    engine = get_engine()
    ensure_audit_schema(engine)
    run_id = start_run(engine, "extract")
    log.info("Extract run %s started (force=%s, source=%s)", run_id, force, settings.raw_data_dir)
    results: dict[str, str] = {}
    try:
        for src in load_manifest(settings.raw_data_dir):
            header, checksum, rows = validate_file(src)
            with engine.connect() as conn:
                skip = not force and already_loaded(conn, src, checksum, rows)
            if skip:
                log.info("%-46s unchanged (sha %s…), skipped", src.file_name, checksum[:12])
                log_file(engine, run_id, src, checksum, rows, rows, "SKIPPED_UNCHANGED")
                results[src.file_name] = "SKIPPED_UNCHANGED"
                continue
            with engine.begin() as conn:
                loaded = land_file(conn, src, header, checksum)
                if loaded != rows:
                    raise ExtractError(f"{src.file_name}: loaded {loaded} rows but file has {rows}")
            log.info("%-46s -> %-24s %9d rows", src.file_name, src.target_table, loaded)
            log_file(engine, run_id, src, checksum, rows, loaded, "LOADED")
            results[src.file_name] = "LOADED"
    except Exception as exc:  # record the failure, then re-raise for the caller
        log.exception("Extract run %s failed: %s", run_id, exc)
        finish_run(engine, run_id, "FAILED", str(exc))
        raise
    finish_run(engine, run_id, "SUCCESS", json.dumps(results))
    log.info("Extract run %s finished: %s", run_id, results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Land raw CSV files in PostgreSQL.")
    parser.add_argument("--force", action="store_true", help="reload even if files are unchanged")
    run(force=parser.parse_args().force)
