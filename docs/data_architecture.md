# Data architecture

How the pieces fit together, and why they were chosen. For the star schema itself see [data_warehouse.md](data_warehouse.md); for where each number comes from see [data_lineage.md](data_lineage.md).

![Architecture and data flow](../warehouse/architecture.png)

## Layers

Each layer is a PostgreSQL schema in one database (`ecommerce_dw`). Data only moves to the right, and every layer can be rebuilt from the one before it.

| Layer | Schema | Contents | Written by | Purpose |
|---|---|---|---|---|
| Source | (files) | 4 Kaggle CSVs plus `manifest.json` with SHA-256 hashes | you (download) | Immutable input |
| Raw | `raw` | 5 tables, every column as text, plus `_source_file`, `_file_sha256`, `_loaded_at` | `src/extract.py` | Exact copy of the source; lets any later value be traced back to a file and row |
| Staging | `staging` | 4 typed, cleaned tables: `orders`, `order_items`, `customers`, `products` | `src/clean.py` | Standard types and labels; order lines allocated to match their header to the cent; the original source amounts are kept alongside (`source_*` columns) |
| Warehouse | `dw` | 2 facts, 9 dimensions (star schema) | `sql/04_create_dw_schema.sql`, `sql/05_load_dw.sql` | One trusted model: surrogate keys, Unknown members, idempotent upserts |
| Reporting | `mart` | 12 views and 1 materialized view (`customer_rfm`) | `sql/07_mart_views.sql` | KPI definitions implemented once: monthly and yearly KPIs, cohorts, RFM, Pareto/ABC |
| Audit | `audit` | `etl_run_log`, `file_load_log`, `dq_results`, `rejected_records` | `src/audit.py`, `src/validate.py` | What ran, when, on which files, and which checks passed |

Consumers read only `dw` and `mart`. Power BI connects with the read-only login `powerbi_reader` (`src/reporting_access.py`), which is refused access to `raw`, `staging` and `audit`.

## Components

| Component | File | Role |
|---|---|---|
| Orchestrator | `src/pipeline.py` | Runs extract → clean → load → validate. Skips work when inputs are unchanged, takes an advisory lock, and returns exit codes 0 (OK), 1 (data-quality failure) or 2 (error) |
| Extract | `src/extract.py` | Checks file hashes against the manifest and loads only changed files into `raw` with `COPY` |
| Clean | `src/clean.py` | Types, standardises and validates; rejected rows go to `audit.rejected_records`; exact-cent proportional allocation of header amounts to lines |
| Load | `src/load.py` | Runs the warehouse and reporting SQL files; creates the warehouse only on first run or `--rebuild`; grants the reporting login |
| Validate | `src/validate.py` | Runs the rule catalogues (`03`, `06`, `09`: 46 rules, 40 blocking) and stores results in `audit.dq_results` |
| Documentation | `src/docs_gen.py`, `src/run_analysis.py`, `src/powerbi_*.py`, `src/build_deck.py` | Regenerate the data dictionary, diagrams, analysis output, dashboard specs, reconciliation targets and the presentation from the live database |
| Tests | `tests/`, `scripts/sql_smoke_test.sh`, `.github/workflows/ci.yml` | Unit tests, tests on the loaded warehouse (including deliberate corruption), and a CI build of every SQL file on an empty database |

## Technology choices and trade-offs

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Database | PostgreSQL 16 | Snowflake/BigQuery, DuckDB | Free, runs locally and in CI, full SQL (window functions, materialized views, `EXPLAIN ANALYZE`). 600K rows do not need a cloud warehouse |
| Transformation | Python for cleaning, SQL for modelling | dbt, all-pandas | Cleaning needs row-level logic (exact-cent allocation) that is clearer in Python. Modelling in plain SQL files keeps the warehouse buildable with `psql` alone. dbt would add a tool without adding a capability this project needs |
| Load strategy | Fingerprint-based skip + idempotent upserts | Full reload every time, CDC | A rerun with no change takes about 4 s instead of about 67 s, and a changed row rewrites only itself. CDC is overkill for file drops |
| History | SCD Type 1 | SCD Type 2 | The source is a single snapshot, so no attribute history exists to track. Type 2 would add complexity with nothing to store (see [data_warehouse.md](data_warehouse.md)) |
| Two facts | `fact_orders` (order) and `fact_sales` (line) | One line-level fact | Order-level measures (delivery, rating, returns) would be repeated on every line and double counted |
| Reporting layer | Views plus one materialized view | Physical aggregate tables | Views always match the facts (9 reconciliation rules). RFM is materialized because computing it on the fly was 20× slower |
| BI connection | Power BI Import over a direct PostgreSQL connection | DirectQuery, CSV export | Import is fastest for 600K rows; a direct connection keeps one source of truth; a read-only login limits risk |
| Orchestration | One Python entry point + OS scheduler | Airflow, Prefect | One daily batch with four steps does not justify a scheduler service. Exit codes and the lock make it cron- and Task-Scheduler-safe |

## Security and configuration

- Credentials come only from environment variables (`.env`, git-ignored; `.env.example` documents the names). Nothing is hard-coded.
- The pipeline user owns the schemas; the reporting user can only `SELECT` from `dw` and `mart` (tested: denied on `staging`, `audit`, writes and `CREATE`).
- Source data is not committed (`data/raw/` is git-ignored); `manifest.json` records the expected file hashes.

## Running it elsewhere

The same code runs in three places without changes: a laptop (Docker Compose or a local PostgreSQL), GitHub Actions (PostgreSQL service container), and any server with Python 3.11+ and PostgreSQL. Moving to a managed PostgreSQL only changes the variables in `.env`.

## What would change at larger scale

- **Data volume in the tens of millions of rows:** partition the facts by order month and load only new partitions; switch the Power BI model to incremental refresh.
- **Several sources or many contributors:** move the SQL models to dbt for dependency graphs and model-level tests, and schedule with Airflow or a managed equivalent.
- **Attribute history becomes available:** switch `dim_customer` and `dim_product` to SCD Type 2. The surrogate keys and Unknown members are already in place.
