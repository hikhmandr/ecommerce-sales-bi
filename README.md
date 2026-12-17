# E-Commerce Sales BI: End-to-End Data Warehouse & Power BI Portfolio

Raw CSV files → Python ETL → PostgreSQL star-schema warehouse → SQL analytics layer → Power BI → business recommendations. Every number is reconciled across layers, and every finding traces back to a query with its real output.

> **About the data:** the source is a public Kaggle dataset of **simulated** e-commerce transactions (2021–2025). The engineering, modelling and validation are real. The insights describe this dataset, not a real company.

## In 3 minutes

| If you want to see… | Open |
|---|---|
| The story in 15 slides | [Presentation (PDF)](presentation/ecommerce_sales_bi.pdf) · [PowerPoint](presentation/ecommerce_sales_bi.pptx) |
| What the data says and what to do about it | [Business insights](docs/business_insights.md): 11 recommendations, each with evidence and value at stake |
| How the pieces fit | [Architecture](docs/data_architecture.md) · [Star schema](docs/data_warehouse.md) · [Lineage](docs/data_lineage.md) |
| The SQL | [28 analytical queries](sql/08_analytical_queries.sql) and their [real output](docs/sql_analysis.md) |
| The dashboard | [Power BI build guide](dashboard/README.md) · [page specs](dashboard/page_specs.md) · [reconciliation sheet](dashboard/reconciliation.md) |

**Headline results**

- One trusted revenue figure, **$144,195,838.50**, returned identically by both fact tables, the reporting layer and the Power BI target. Joining the facts naively would have reported 3.46× that.
- **46 automated data-quality rules** (40 blocking) on every load. They found that 8.13% of orders had line items not matching the order total ($15.26M), and that 37.85% of the source's customer metrics were wrong.
- An **incremental pipeline**: a full rebuild takes 67 s, a rerun with no changes takes 4 s, and renaming one product rewrites one warehouse row.
- A finding that changed the reporting itself: **the source's "profit" includes sales tax** (23% of it). Margin differences between countries were a tax artefact.

## Project status

| Phase | Scope | Status |
|---|---|---|
| 1 | Business requirements | ✅ [requirements](docs/business_requirements.md) |
| 2 | Dataset sourcing & exploration | ✅ [profile](docs/data_profile.md) |
| 3 | Data cleaning & quality | ✅ [report](docs/data_quality_report.md) |
| 4 | Data warehouse & dimensional modelling | ✅ [design](docs/data_warehouse.md) |
| 5 | SQL development | ✅ [analysis](docs/sql_analysis.md), [tuning](docs/query_optimization.md) |
| 6 | Python ETL pipeline | ✅ [pipeline](docs/etl_pipeline.md) |
| 7 | Power BI dashboard | 🟡 Model, 48 measures, page specs and reconciliation done; report build in Power BI Desktop and screenshots pending |
| 8 | Business insights | ✅ [insights](docs/business_insights.md) |
| 9 | Documentation & presentation | ✅ this README, [architecture](docs/data_architecture.md), [lineage](docs/data_lineage.md), [presentation](presentation/ecommerce_sales_bi.pdf) |
| 10 | Resume & interview preparation | ✅ [career/](career/README.md): resume bullets, LinkedIn text, 2-minute pitch, interview questions |

## Business problem

An online retailer sells through 4 sales channels in 7 countries. Its reporting cannot be trusted: order totals do not match their line items, and the customer metrics in the export are stale. Leadership needs **one source of truth** and a dashboard that answers these questions:

1. How are revenue and profit trending, and is a weak month a real decline?
2. Which channels, marketing sources and campaigns bring profitable revenue?
3. Do customers come back? Who is worth winning back?
4. Which products and categories drive revenue, and which drive margin?
5. How do countries compare, and where is growth?
6. What do returns, discounts and late deliveries cost?

**Objectives:** build a warehouse whose numbers reconcile to the cent, automate its loading and checking, put the KPI definitions in one place for SQL and Power BI, and turn the analysis into decisions with their value stated.

## Dataset

[E-Commerce Sales Analytics Dataset](https://www.kaggle.com/datasets/datascikhan/e-commerce-sales-and-customer-analytics) (Kaggle, simulated). It has 138,116 orders, 397,569 order lines, 25,000 customers and 1,175 products in 4 related CSV files. Download steps, file hashes and caveats are in [data/README.md](data/README.md).

## Architecture

![Architecture and data flow](warehouse/architecture.png)

| Layer | What it holds | Built by |
|---|---|---|
| `raw` | Source files as text, with file hash and load time | `src/extract.py` |
| `staging` | Typed, cleaned tables; rejected rows kept in `audit` | `src/clean.py` |
| `dw` | Star schema: 2 facts, 9 dimensions | `sql/04_*.sql`, `sql/05_*.sql` |
| `mart` | KPI views, RFM (materialized), cohorts, Pareto | `sql/07_mart_views.sql` |
| `audit` | Every run, step, file and data-quality result | `src/audit.py`, `src/validate.py` |

**Tools:** Python 3.13 (pandas, NumPy, SQLAlchemy, psycopg), PostgreSQL 16, Power BI Desktop, pytest, GitHub Actions, Graphviz, Markdown. Why these, and the alternatives considered (dbt, Airflow, a cloud warehouse, SCD Type 2), are covered in [docs/data_architecture.md](docs/data_architecture.md#technology-choices-and-trade-offs).

## Dimensional model

![Star schema](warehouse/star_schema.png)

- **Two facts at their natural grain:** `fact_orders` (one row per order) for revenue, delivery, ratings and returns, and `fact_sales` (one row per order line) for products. Order-level measures are never repeated on lines.
- **Nine conformed dimensions** with surrogate keys and Unknown (-1) members, so no fact row is lost in a join.
- **SCD Type 1**, because the source holds no attribute history to track. The upsert already detects changes, ready for Type 2.
- **Idempotent load:** a rerun writes 0 rows.

Details: [design and trade-offs](docs/data_warehouse.md) · [data dictionary](docs/data_dictionary.md) · [ERD](warehouse/erd.png) · [lineage from CSV column to DAX measure](docs/data_lineage.md)

## ETL workflow

```bash
python -m src.pipeline
```

1. **Extract:** compare file hashes with the manifest and load only changed files.
2. **Clean:** apply types and standard labels, reject invalid rows with the rule that failed, and allocate order amounts to lines in exact cents where the lines did not add up.
3. **Load:** upsert the star schema (only changed rows) and rebuild the reporting views.
4. **Validate:** run 46 rules, store the results, and return exit code 1 if a blocking rule fails.

If neither the data nor the transformation code changed, the clean and load steps are skipped. An advisory lock prevents overlapping runs. CI runs the tests and builds every SQL file on an empty PostgreSQL. Details: [docs/etl_pipeline.md](docs/etl_pipeline.md).

## SQL capabilities demonstrated

| Technique | Where |
|---|---|
| Multi-table joins across facts and dimensions, with fan-out avoided | [`08_analytical_queries.sql`](sql/08_analytical_queries.sql) (Q13, Q22), [double-counting test](docs/data_warehouse.md#5-preventing-double-counting) |
| CTEs, including multi-step chains | Q21, Q23, Q24, Q27 |
| Window functions: `LAG`, running totals, `cume_dist`, `dense_rank`, `PARTITION BY` | [`07_mart_views.sql`](sql/07_mart_views.sql) (MoM/YoY, RFM, Pareto), Q18 |
| Correlated subqueries and `EXISTS` | Q23, [benchmark: correlated subquery vs window function](docs/query_optimization.md) |
| `CASE WHEN`, conditional aggregation (`FILTER`), `ROLLUP`, `LATERAL` | Q16, Q24, Q25, Q26 |
| Date and time analysis: generated date dimension and gap-free month spine (`generate_series`), cohorts, seasonality | [`05_load_dw.sql`](sql/05_load_dw.sql), `07_mart_views.sql`, Q04, Q09 |
| Statistics in SQL: z-scores, confidence intervals, CAGR | Q21, Q23, Q24, Q26 |
| Validation and reconciliation | [`03`](sql/03_data_quality.sql), [`06`](sql/06_dw_quality.sql), [`09`](sql/09_mart_quality.sql) rule catalogues |
| Idempotent upserts (`ON CONFLICT … WHERE … IS DISTINCT FROM`) | [`05_load_dw.sql`](sql/05_load_dw.sql) |
| Indexing and `EXPLAIN ANALYZE` tuning, materialized view | [docs/query_optimization.md](docs/query_optimization.md) |
| Analytical views and reporting tables | [`07_mart_views.sql`](sql/07_mart_views.sql) |

Recursive CTEs are not used: the data has no hierarchy (categories are flat, and there are no referrals or org trees), and the date spine is simpler with `generate_series`.

## Dashboard

Five Power BI pages (Executive, Sales, Customer, Product, Geographic), each built to answer one business question. The report connects directly to PostgreSQL in Import mode through a read-only login.

![Executive Overview wireframe](dashboard/wireframes/1_executive_overview.png)

*Wireframe generated from the [page specification](dashboard/page_specs.md); screenshots of the built report go in [dashboard/screenshots](dashboard/screenshots/README.md).*

- [48 DAX measures](dashboard/measures.dax), one for each locked KPI definition, and [Power Query code](dashboard/power_query.m) for all 14 tables
- [14 reconciliation checks](dashboard/reconciliation.md): the value each measure must show, computed in SQL, plus the [DAX queries](dashboard/reconciliation_queries.dax) to verify it
- Automated tests that every column and measure referenced in the DAX exists

## Key business insights

![Insight: reported profit includes sales tax](docs/images/insight_profit_includes_tax.png)

| Insight | Recommended action | Value at stake (2025) |
|---|---|---|
| Reported profit includes sales tax; country margin gaps are a tax artefact | Report Profit before Tax (added to Power BI, reconciled) | $13.76M of $59.76M "profit" is tax |
| Return Rate rising, 7.40% → 8.00% since 2021 (z = 2.4); half of returns are operational | Root-cause review; target ≤ 7.4% | ≈ $0.20M a year to get back to 2021's rate |
| 404 paid orders stuck in Pending | Reconcile now; alert on > 14 days pending | $0.51M |
| 40%+ discounts: 7.3% of revenue, 0.4% of profit before tax | Cap at 40%, tested with a holdout | +$149K best case, −$41K worst case |
| At Risk customers: 4,986 with a proven buying history | Win-back campaign with a control group | $63K revenue per point reactivated |
| Monthly declines are all within normal variation (\|z\| ≤ 1.27) | Control limits of ±$210K on the monthly chart | Fewer false alarms |

Each insight follows seven parts: question, evidence, method, finding, implication, action and expected impact. Changes are tested against normal variation before they are called real, and associations are never presented as causes. Two questions came back with honest nulls: nothing in a customer's first order predicts whether they return, and no market grows beyond chance. Full report: [docs/business_insights.md](docs/business_insights.md).

## How to reproduce

1. Clone the repository and install the Python dependencies (Python 3.11 or newer):

   ```bash
   git clone https://github.com/hikhmandr/ecommerce-sales-bi.git && cd ecommerce-sales-bi
   ```

   ```bash
   python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
   ```

   ```bash
   pip install -r requirements.txt
   ```

2. Configure the database connection: copy `.env.example` to `.env` and set `PGPASSWORD`.
3. Start PostgreSQL, either with Docker or with a local PostgreSQL 16 install (create the database and user named in `.env`):

   ```bash
   docker compose up -d
   ```

4. Download the dataset zip from Kaggle and extract the CSV files into `data/raw/` (see [data/README.md](data/README.md)).
5. Run the pipeline and regenerate the generated documentation:

   ```bash
   python -m src.pipeline --docs
   ```

6. Run the tests:

   ```bash
   pytest
   ```

7. Optional: rebuild the presentation (the PDF needs LibreOffice), rerun the query benchmarks, or build the Power BI report by following [dashboard/README.md](dashboard/README.md):

   ```bash
   python -m src.build_deck --pdf
   ```

   ```bash
   python -m src.benchmark_queries
   ```

## Repository structure

```
├── data/            raw/ (git-ignored CSVs + manifest.json), processed/, README.md
├── notebooks/       01_data_exploration.ipynb, 02_data_quality_analysis.ipynb
├── src/             pipeline.py (orchestrator), extract.py, clean.py, load.py, validate.py, audit.py,
│                    config.py, utils.py, docs_gen.py, run_analysis.py, benchmark_queries.py,
│                    reporting_access.py, powerbi_wireframes.py, powerbi_reconciliation.py, build_deck.py
├── sql/             00_raw_and_audit, 01_data_exploration, 02_staging_schema, 03_data_quality,
│                    04_create_dw_schema, 05_load_dw, 06_dw_quality, 07_mart_views,
│                    08_analytical_queries, 09_mart_quality
├── tests/           extract, clean, validate, dw, marts, pipeline, powerbi, docs
├── warehouse/       architecture.png, star_schema.png, erd.png (+ .dot sources)
├── dashboard/       build guide, page specs, wireframes, measures.dax, power_query.m, theme.json,
│                    reconciliation sheet, screenshots/
├── docs/            business_requirements, data_architecture, data_lineage, data_profile,
│                    data_quality_report, data_warehouse, etl_pipeline, business_insights,
│                    data_dictionary*, sql_analysis*, query_optimization*  (* generated)
├── presentation/    ecommerce_sales_bi.pptx and .pdf (generated by src/build_deck.py)
├── scripts/         sql_smoke_test.sh (CI: build all SQL on an empty database)
├── .github/         workflows/ci.yml
└── docker-compose.yml, requirements.txt, .env.example
```

The structure differs from a textbook layout in two places. There is no `transform.py`: Python handles row-level cleaning, and the modelling is SQL that also runs on its own in `psql`. The SQL files are numbered in execution order rather than grouped by type.

## Limitations and future improvements

**Limitations**

- **Simulated data.** Flat revenue, even retention and even regional spread are typical of generated data. The methods transfer; the conclusions describe this dataset.
- **No cost or spend data.** Impact figures are gross, and return on ad spend cannot be calculated. The source's acquisition cost is implausible (lifetime profit is 54–59 times acquisition cost).
- **No experiments.** Findings are associations, so every behavioural recommendation includes a test.
- **No attribute history.** SCD Type 2 is designed for, but there is nothing to track.
- **The Power BI report is specified, not yet built.** The model, measures and reconciliation targets are done; the `.pbix` build and screenshots are pending (Phase 7).

**Future improvements**

- Build the report, sign off the 14 reconciliation checks, and publish screenshots.
- Add marketing spend and operating costs to move from gross value to return on investment.
- Run the discount-cap and win-back tests to measure causal effects.
- At larger scale: partition the facts by month, use Power BI incremental refresh, move the SQL models to dbt, and schedule with an orchestrator.
