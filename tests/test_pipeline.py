"""Tests for the pipeline orchestration.

The steps (extract, clean, load, validate) and the audit/lock helpers are replaced
with fakes, so these tests never change the warehouse and never record a fake
'successful pipeline run' that a later real run could mistake for its own."""
from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from src import pipeline, validate


@pytest.fixture
def fake_steps(monkeypatch):
    calls: list[str] = []

    @contextmanager
    def no_audit(engine, step, logger):
        yield 0, {}

    @contextmanager
    def no_lock(engine):
        yield

    monkeypatch.setattr(pipeline, "tracked_run", no_audit)
    monkeypatch.setattr(pipeline, "pipeline_lock", no_lock)
    monkeypatch.setattr(pipeline, "get_engine", lambda: None)
    monkeypatch.setattr(pipeline.extract, "run",
                        lambda force=False: calls.append(f"extract(force={force})") or {"a.csv": "SKIPPED_UNCHANGED"})
    monkeypatch.setattr(pipeline.clean, "run", lambda: calls.append("clean") or {})
    monkeypatch.setattr(pipeline.load, "run", lambda rebuild=False: calls.append(f"load(rebuild={rebuild})") or {})
    monkeypatch.setattr(pipeline.validate, "run",
                        lambda: calls.append("validate") or [SimpleNamespace(passed=True)])
    monkeypatch.setattr(pipeline, "inputs_fingerprint", lambda: "fp-current")
    monkeypatch.setattr(pipeline, "warehouse_present", lambda engine: True)
    return calls


def test_unchanged_inputs_skip_clean_and_load(fake_steps, monkeypatch):
    monkeypatch.setattr(pipeline, "last_successful_fingerprint", lambda engine: "fp-current")
    summary = pipeline.run()
    assert fake_steps == ["extract(force=False)", "validate"]
    assert summary["steps"]["clean"]["status"] == "SKIPPED_UNCHANGED"
    assert summary["inputs_fingerprint"] == "fp-current"


def test_changed_inputs_run_every_step(fake_steps, monkeypatch):
    monkeypatch.setattr(pipeline, "last_successful_fingerprint", lambda engine: "fp-old")
    pipeline.run()
    assert fake_steps == ["extract(force=False)", "clean", "load(rebuild=False)", "validate"]


def test_missing_warehouse_forces_a_load(fake_steps, monkeypatch):
    monkeypatch.setattr(pipeline, "last_successful_fingerprint", lambda engine: "fp-current")
    monkeypatch.setattr(pipeline, "warehouse_present", lambda engine: False)
    pipeline.run()
    assert "clean" in fake_steps and "load(rebuild=False)" in fake_steps


@pytest.mark.parametrize("flags, expected_load", [({"force": True}, "load(rebuild=False)"),
                                                   ({"rebuild": True}, "load(rebuild=True)")])
def test_force_and_rebuild_never_skip(fake_steps, monkeypatch, flags, expected_load):
    monkeypatch.setattr(pipeline, "last_successful_fingerprint", lambda engine: "fp-current")
    pipeline.run(**flags)
    assert "clean" in fake_steps and expected_load in fake_steps


def test_data_quality_failure_exits_1_and_stops(fake_steps, monkeypatch):
    monkeypatch.setattr(pipeline, "last_successful_fingerprint", lambda engine: None)

    def failing_validate():
        raise validate.DataQualityError("1 ERROR rule(s) failed: ['DW_REC_01']")

    monkeypatch.setattr(pipeline.validate, "run", failing_validate)
    assert pipeline.main([]) == pipeline.EXIT_DQ


def test_other_failure_exits_2_and_skips_later_steps(fake_steps, monkeypatch):
    monkeypatch.setattr(pipeline, "last_successful_fingerprint", lambda engine: None)

    def broken_clean():
        raise ValueError("boom")

    monkeypatch.setattr(pipeline.clean, "run", broken_clean)
    assert pipeline.main([]) == pipeline.EXIT_ERROR
    assert "validate" not in fake_steps and not any(c.startswith("load") for c in fake_steps)


def test_fingerprint_changes_when_transformation_code_changes(tmp_path, monkeypatch):
    code = tmp_path / "05_load_dw.sql"
    code.write_text("SELECT 1;")
    manifest_dir = tmp_path / "raw"
    manifest_dir.mkdir()
    (manifest_dir / "manifest.json").write_text("{}")
    monkeypatch.setattr(pipeline, "TRANSFORM_CODE", [code])
    monkeypatch.setattr(pipeline, "get_settings", lambda: SimpleNamespace(raw_data_dir=manifest_dir))
    before = pipeline.inputs_fingerprint()
    assert pipeline.inputs_fingerprint() == before        # deterministic
    code.write_text("SELECT 2;")
    assert pipeline.inputs_fingerprint() != before        # code change -> rerun
    code.write_text("SELECT 1;")
    (manifest_dir / "manifest.json").write_text('{"x": 1}')
    assert pipeline.inputs_fingerprint() != before        # new data delivery -> rerun


def _db_ready() -> bool:
    try:
        from src.utils import get_engine
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _db_ready(), reason="database not reachable")
def test_second_concurrent_run_is_refused():
    from src.utils import get_engine
    engine = get_engine()
    with pipeline.pipeline_lock(engine):
        with pytest.raises(pipeline.PipelineLocked):
            with pipeline.pipeline_lock(engine):
                pass
    with pipeline.pipeline_lock(engine):   # released afterwards
        pass
