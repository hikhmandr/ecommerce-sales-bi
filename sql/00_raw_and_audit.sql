-- =====================================================================
-- 00_raw_and_audit.sql
-- Landing (raw) schema and audit schema. Safe to re-run.
-- raw.* tables are created dynamically by src/extract.py from CSV headers
-- (all columns TEXT, so nothing is lost or coerced at landing time).
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS audit;

-- One row per pipeline execution
CREATE TABLE IF NOT EXISTS audit.etl_run_log (
    run_id        BIGSERIAL PRIMARY KEY,
    pipeline_step TEXT        NOT NULL,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    status        TEXT        NOT NULL DEFAULT 'RUNNING'
                  CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED')),
    message       TEXT
);

-- One row per file landed; the checksum makes loads idempotent
CREATE TABLE IF NOT EXISTS audit.file_load_log (
    load_id       BIGSERIAL PRIMARY KEY,
    run_id        BIGINT      NOT NULL REFERENCES audit.etl_run_log(run_id),
    file_name     TEXT        NOT NULL,
    target_table  TEXT        NOT NULL,
    sha256        CHAR(64)    NOT NULL,
    rows_in_file  BIGINT      NOT NULL,
    rows_loaded   BIGINT      NOT NULL,
    loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    status        TEXT        NOT NULL CHECK (status IN ('LOADED', 'SKIPPED_UNCHANGED', 'FAILED'))
);
CREATE INDEX IF NOT EXISTS ix_file_load_log_file ON audit.file_load_log (file_name, sha256, status);
