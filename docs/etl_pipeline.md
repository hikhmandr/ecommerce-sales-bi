# ETL pipeline

One command takes the raw CSV files to a validated warehouse and reporting layer:

```bash
python -m src.pipeline
```

```mermaid
flowchart LR
    A[data/raw/*.csv<br/>+ manifest.json] -->|extract.py<br/>checksum, COPY| B[(raw<br/>all TEXT)]
    B -->|clean.py<br/>types, rules, rejects,<br/>cent allocation| C[(staging)]
    C -->|load.py → 05_load_dw.sql<br/>upsert changed rows| D[(dw<br/>star schema)]
    D -->|load.py → 07_mart_views.sql| E[(mart<br/>KPI views, RFM)]
    E -->|validate.py<br/>46 rules| F{all blocking<br/>rules pass?}
    F -->|yes| G[Power BI / SQL analysis]
    F -->|no| H[exit code 1<br/>pipeline stops]
    B & C & D & E -.->|every step| I[(audit<br/>run log, file log,<br/>rejects, DQ results)]
```

## Steps

| # | Step | Module | Reads → writes | Transaction | Re-run behaviour |
|---|---|---|---|---|---|
| 1 | Extract | `src/extract.py` | CSV files → `raw.*` | one per file | file skipped if its SHA-256 and row count match the last load |
| 2 | Clean / transform | `src/clean.py` | `raw.*` → `staging.*`, `audit.rejected_records` | one for the whole staging refresh | full refresh, identical output for identical input |
| 3 | Load | `src/load.py` running `sql/05_load_dw.sql`, `sql/07_mart_views.sql` | `staging.*` → `dw.*` → `mart.*` | one per SQL file | upsert writes only rows whose values changed; deletes rows gone from the source; re-grants read access to the Power BI login |
| 4 | Validate | `src/validate.py` | 46 rules in `sql/03`, `06`, `09` → `audit.dq_results` | read only | stops the pipeline on any blocking (ERROR) failure |
| 5 | Docs (`--docs`) | `src/docs_gen.py`, `src/run_analysis.py`, `src/powerbi_*.py` | catalog, queries → `docs/`, `warehouse/`, `dashboard/` | read only | output is deterministic apart from the report timestamp |

Transformation happens in two places by design: row-level cleaning, standardisation and the cent allocation in pandas (`clean.py`), and the dimensional model in set-based SQL inside the database (`05_load_dw.sql`, ELT), where joins, surrogate-key lookups and window functions are fastest and easiest to audit.

## Options

| Command | Use |
|---|---|
| `python -m src.pipeline` | normal run; skips clean and load when nothing changed |
| `python -m src.pipeline --force` | reload every file and rerun every step |
| `python -m src.pipeline --rebuild` | also drop and recreate the `dw` schema (after a DDL change) |
| `python -m src.pipeline --docs` | also regenerate the data dictionary, diagrams and the SQL analysis report |

Each step can also be run on its own (`python -m src.extract`, `src.clean`, `src.load`, `src.validate`).

## Incremental processing

The source is a set of **full snapshot files** with no "last modified" column, so a date watermark would not be reliable. Change is detected at two levels instead:

1. **File level.** Extract compares each file's SHA-256 with the last successful load and skips unchanged files.
2. **Pipeline level.** The pipeline fingerprints its inputs: the manifest of file checksums plus the transformation code (`clean.py` and SQL files `02`, `04`, `05`, `07`). If the fingerprint equals the last successful run's and the warehouse exists, clean and load are skipped. A code change therefore triggers a rebuild even when the data did not change.
3. **Row level.** When the load runs, `INSERT ... ON CONFLICT DO UPDATE ... WHERE (...) IS DISTINCT FROM (...)` writes only rows whose values changed, and stamps them with `dw_loaded_at` / `dw_updated_at`. The load step reports these counts.

**Measured** (PostgreSQL 16 in a small container):

| Scenario | Files landed | Clean / load | Warehouse rows written | Time |
|---|---:|---|---:|---:|
| Full rebuild (`--force --rebuild --docs`) | 5 | run | all | 66.9 s |
| Nothing changed | 0 | skipped | 0 | 3.6 s |
| One product renamed in `product_catalog.csv` (new manifest) | 1 | run | 1 (`dim_product`), 0 fact rows | 42.7 s |
| Original file restored | 1 | run | 1 (`dim_product`) | 44.6 s |

The change test ran on a copy of the data (`RAW_DATA_DIR` pointed to it) and the original was restored afterwards by a normal run. Staging is always fully refreshed, so any data change costs about 35 seconds of cleaning. Making staging incremental is not worth the complexity at 400k lines.

## Audit trail

| Table | One row per |
|---|---|
| `audit.etl_run_log` | step execution (`extract`, `clean`, `load`, `validate`, and the whole `pipeline`), with status, timings and a JSON summary |
| `audit.file_load_log` | file per extract run: checksum, rows in file, rows loaded, `LOADED` / `SKIPPED_UNCHANGED` |
| `audit.rejected_records` | source row rejected by a cleaning rule, with the rule and the original record |
| `audit.dq_results` | rule per validate run: violations, threshold, pass/fail (trend monitoring) |

Run history:

```sql
SELECT run_id, status, started_at, finished_at - started_at AS duration,
       message::jsonb -> 'steps' AS steps,
       message::jsonb -> 'load'  AS load_counts
FROM audit.etl_run_log
WHERE pipeline_step = 'pipeline'
ORDER BY run_id DESC
LIMIT 10;
```

## Failure handling

| Situation | Behaviour |
|---|---|
| Source file missing, checksum or row count differs from the manifest, required column missing | extract fails before writing anything for that file; exit code 2 |
| A row breaks a cleaning rule | the row (and the lines of a rejected order) goes to `audit.rejected_records` and the run continues. Rules STG_VOL_01/02 check that every raw row is in staging or rejected; STG_VOL_04 stops the pipeline if rejects exceed 1% of any source table, because a spike means a broken file rather than a few bad rows |
| Any error inside clean or a SQL file | that transaction rolls back; the previous staging/warehouse stays intact; exit code 2 |
| A blocking data-quality rule fails | pipeline stops after validate; results are stored; exit code 1 |
| Second run started while one is running | refused by a PostgreSQL advisory lock; exit code 2 |
| Missing `PGUSER` / `PGPASSWORD` | fails at start with a message pointing to `.env.example` |

Exit codes: **0** success, **1** data-quality failure, **2** any other failure, so a scheduler or CI job can alert on them. Logs go to the console and to `logs/pipeline.log`.

## Configuration

All settings come from environment variables, read from `.env` (git-ignored; template in `.env.example`): `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `RAW_DATA_DIR`, `LOG_LEVEL`, and `POWERBI_USER` / `POWERBI_PASSWORD` for the read-only reporting login. No credentials are in the code.

## Scheduling

The pipeline is safe to schedule because unchanged inputs cost about 4 seconds. Examples:

- **Windows Task Scheduler:** action `C:\path\to\ecommerce-sales-bi\.venv\Scripts\python.exe`, arguments `-m src.pipeline`, start in `C:\path\to\ecommerce-sales-bi`, daily trigger. Alert on a non-zero exit code.
- **cron (Linux/macOS):** `15 2 * * * cd /path/to/ecommerce-sales-bi && .venv/bin/python -m src.pipeline`

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request with a PostgreSQL 16 service container:

1. compile every module;
2. run the test suite. The Kaggle data is not in the repository, so tests that need the loaded warehouse skip themselves, and unit and orchestration tests run in full (locally on an empty database: 38 passed, 23 skipped);
3. `scripts/sql_smoke_test.sh` builds every schema on the empty database and runs every mart view and all 20 analytical queries. This proves the SQL compiles and survives empty input. It caught a division by zero in `mart.v_kpi_summary` before the first push.

With the data loaded, the full suite is 61 tests.
