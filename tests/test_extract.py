"""Tests for src/extract.py.

Unit tests need no database. Integration tests run only when the warehouse
is reachable (they are skipped otherwise, e.g. on a machine without Postgres).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import text

from src import extract
from src.extract import ExtractError, SourceFile


def make_csv(tmp_path: Path, name: str, content: str) -> tuple[Path, str]:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path, hashlib.sha256(content.encode()).hexdigest()


@pytest.mark.parametrize("raw, expected", [
    ("order_id", "order_id"),
    ("Total Revenue", "total_revenue"),
    ("  Date Range ", "date_range"),
    ("2024 sales", "c_2024_sales"),
    ("Profit %", "profit"),
])
def test_to_identifier(raw, expected):
    assert extract.to_identifier(raw) == expected


def test_header_and_count_handles_quoted_newlines(tmp_path):
    path, _ = make_csv(tmp_path, "x.csv", 'a,b\n1,"two\nlines"\n3,4\n')
    header, rows = extract.read_header_and_count(path)
    assert header == ["a", "b"] and rows == 2


def test_validate_file_accepts_matching_file(tmp_path):
    path, sha = make_csv(tmp_path, "customer_master.csv",
                         "customer_id,customer_name,customer_country,customer_state\nC1,A,USA,Texas\n")
    src = SourceFile("customer_master.csv", path, "raw.customers", sha, 1)
    header, checksum, rows = extract.validate_file(src)
    assert checksum == sha and rows == 1 and header[0] == "customer_id"


def test_validate_file_rejects_missing_file(tmp_path):
    src = SourceFile("order_items.csv", tmp_path / "order_items.csv", "raw.order_items", "0" * 64, 1)
    with pytest.raises(ExtractError, match="not found"):
        extract.validate_file(src)


def test_validate_file_rejects_changed_checksum(tmp_path):
    path, _ = make_csv(tmp_path, "product_catalog.csv", "product_id\nP1\n")
    src = SourceFile("product_catalog.csv", path, "raw.products", "f" * 64, 1)
    with pytest.raises(ExtractError, match="checksum"):
        extract.validate_file(src)


def test_validate_file_rejects_missing_required_columns(tmp_path):
    path, sha = make_csv(tmp_path, "customer_master.csv", "customer_id,customer_name\nC1,A\n")
    src = SourceFile("customer_master.csv", path, "raw.customers", sha, 1)
    with pytest.raises(ExtractError, match="missing required columns"):
        extract.validate_file(src)


def test_validate_file_rejects_wrong_row_count(tmp_path):
    path, sha = make_csv(tmp_path, "customer_master.csv",
                         "customer_id,customer_name,customer_country,customer_state\nC1,A,USA,Texas\n")
    src = SourceFile("customer_master.csv", path, "raw.customers", sha, 5)
    with pytest.raises(ExtractError, match="manifest expects 5"):
        extract.validate_file(src)


def test_validate_file_rejects_duplicate_header(tmp_path):
    path, sha = make_csv(tmp_path, "product_catalog.csv", "product_id,product_id\nP1,P1\n")
    src = SourceFile("product_catalog.csv", path, "raw.products", sha, 1)
    with pytest.raises(ExtractError, match="duplicate column"):
        extract.validate_file(src)


# ---------------------------------------------------------------- integration
def _db_available() -> bool:
    try:
        from src.utils import get_engine
        with get_engine().connect() as conn:
            return conn.execute(text("SELECT to_regclass('audit.file_load_log')")).scalar() is not None
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_available(), reason="warehouse not reachable or extract not run")


@needs_db
def test_raw_row_counts_match_manifest():
    from src.config import get_settings
    from src.utils import get_engine
    manifest = json.loads((get_settings().raw_data_dir / "manifest.json").read_text())
    with get_engine().connect() as conn:
        for name, spec in manifest["files"].items():
            schema, table = spec["table"].split(".")
            count = conn.execute(text(f'SELECT count(*) FROM "{schema}"."{table}"')).scalar()
            assert count == spec["rows"], f"{name}: {count} != {spec['rows']}"


@needs_db
def test_second_extract_run_is_idempotent():
    """Running extract again on unchanged files must not reload anything."""
    results = extract.run(force=False)
    assert set(results.values()) == {"SKIPPED_UNCHANGED"}


@needs_db
def test_raw_revenue_matches_publisher_statistics():
    """Header net_sales must reproduce the publisher's own Total Revenue figure."""
    from src.utils import get_engine
    with get_engine().connect() as conn:
        ours = conn.execute(text("SELECT round(sum(net_sales::numeric), 2) FROM raw.orders")).scalar()
        theirs = conn.execute(text(
            "SELECT replace(replace(total_revenue, '$', ''), ',', '')::numeric FROM raw.publisher_statistics")).scalar()
    assert ours == theirs
