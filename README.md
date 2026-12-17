# E-Commerce Sales BI: End-to-End Data Warehouse & Power BI Portfolio

> 🚧 **Work in progress.** Built in phases; each phase is merged only after its code runs and its checks pass.

An end-to-end business intelligence project: raw CSV files → Python ETL → PostgreSQL star-schema warehouse → SQL analytics layer → Power BI dashboard → business insights.

> **About the data:** the source is a public Kaggle dataset of **simulated** e-commerce transactions (2021–2025). The engineering, modeling and validation are real. The "insights" describe this dataset, not a real company.

## Project status

| Phase | Scope | Status |
|---|---|---|
| 1 | Project selection & business requirements | ✅ Done |
| 2 | Dataset sourcing & data exploration | ✅ Done ([profile](docs/data_profile.md)) |
| 3 | Data cleaning & quality assessment | ✅ Done ([report](docs/data_quality_report.md)) |
| 4 | Data warehouse & dimensional modeling | ✅ Done ([design](docs/data_warehouse.md)) |
| 5 | SQL development | ✅ Done ([analysis](docs/sql_analysis.md), [tuning](docs/query_optimization.md)) |
| 6 | Python ETL pipeline | ✅ Done ([pipeline](docs/etl_pipeline.md)) |
| 7 | Power BI dashboard | 🟡 Specification, model, measures and reconciliation done ([build guide](dashboard/README.md)); report build in Power BI Desktop pending |
| 8 | Business insights | ✅ [11 insights with recommendations](docs/business_insights.md) |
| 9 | Documentation & presentation | ⬜ |
| 10 | Resume & interview prep | ⬜ |

## Business problem

An online retailer sells across 4 sales channels and 7 countries. Its order-level reporting is inconsistent: order totals don't match their line items, and the customer metrics in the export are stale. Leadership needs **one trusted source of truth** for revenue, customers, products and geography, plus a dashboard that answers the following:

1. How are revenue and profit trending (MoM, YoY, seasonality)?
2. Which channels, marketing sources and campaigns bring revenue and profit?
3. Do customers come back? What do retention, repeat rate and customer value look like?
4. Which categories and products drive revenue and margin, and how concentrated are they?
5. How do countries and states compare?
6. How do delivery performance, returns and discounts relate to ratings and profit?

## Dataset

[E-Commerce Sales Analytics Dataset](https://www.kaggle.com/datasets/datascikhan/e-commerce-sales-and-customer-analytics) (Kaggle). It has 138,116 orders, 397,569 order lines, 25,000 customers and 1,175 products in 4 related CSV files. Details are in [data/README.md](data/README.md).

## Data warehouse

A star schema in PostgreSQL with **two facts at different grains** sharing **9 conformed dimensions**:

- `fact_orders`: one row per order (138,116). Used for revenue, orders, customers, delivery, ratings and returns.
- `fact_sales`: one row per order line (397,569). Used for product, category and brand analysis.

![Star schema](warehouse/star_schema.png)

- Surrogate keys, Unknown (-1) members, SCD Type 1, and junk dimensions for status and fulfillment.
- Customer **cohort month** and a derived **order sequence** support retention and new-vs-returning analysis.
- The load is **idempotent**: a rerun writes 0 rows, and attribute changes overwrite in place (tested).
- **No double counting:** both facts return the same recognised revenue ($144,195,838.50). Joining the facts directly would inflate it 3.46×, and that pattern is documented and tested.

Design: [docs/data_warehouse.md](docs/data_warehouse.md) · Dictionary: [docs/data_dictionary.md](docs/data_dictionary.md) · ERD: [warehouse/erd.png](warehouse/erd.png)

## SQL analytics

A reporting layer (`mart` schema, [`sql/07_mart_views.sql`](sql/07_mart_views.sql)) implements the locked KPI definitions once: monthly and yearly KPIs with MoM/YoY growth, cohort retention, RFM segments and customer lifetime value (a materialized view), product Pareto/ABC, category, country and channel performance. Nine reconciliation rules prove that every view adds back to the fact tables to the cent.

[28 analytical queries](sql/08_analytical_queries.sql) each answer a business question. `python -m src.run_analysis` runs them and writes [docs/sql_analysis.md](docs/sql_analysis.md): the question, the SQL, the **real output** and the finding. A few results:

| Finding | Evidence |
|---|---|
| Revenue is flat (YoY −2.0% to +0.7% every year); growth has to come from existing customers | Q02 |
| Returns and cancellations remove $24.5M, 86% of a full year of revenue | Q01 |
| Margin falls from 49.6% at 0–10% discount to 11.5% at 40%+, where 18.1% of lines lose money | Q16 |
| The source's profit includes sales tax (23% of it); before tax every country earns about 36% | Q25 |
| Electronics: 21.4% of sales but a 32.9% margin, the lowest of any category | Q13 |
| Late deliveries go with lower ratings (3.2 vs 3.7) for every shipping method (an association, not proof of cause) | Q19 |

[Query tuning](docs/query_optimization.md) is measured with `EXPLAIN ANALYZE` before and after: indexes take single-customer and single-product drill-throughs from 7–12 ms to under 0.2 ms, the materialized RFM view is 20× faster than computing it each time, and a control case shows indexes do **not** help full-table aggregations.

## ETL pipeline

```bash
python -m src.pipeline
```

One command runs extract → clean → load (star schema + reporting views) → 46 data-quality checks, with every step recorded in an audit schema. It is **incremental**: unchanged source files are skipped, and if neither the data nor the transformation code changed, the run takes about 4 seconds instead of about 67. When something did change, only changed rows are written. Renaming one product rewrote exactly one warehouse row. Exit codes (0 OK, 1 data-quality failure, 2 error) and an advisory lock make it safe to schedule. CI runs the tests and builds every schema, view and query on an empty PostgreSQL. Details: [docs/etl_pipeline.md](docs/etl_pipeline.md).

## Power BI dashboard

Five pages (Executive, Sales, Customer, Product, Geographic), connected **directly to PostgreSQL** in Import mode through a **read-only login** that can only see the `dw` and `mart` schemas.

![Executive Overview wireframe](dashboard/wireframes/1_executive_overview.png)

- [Page specifications](dashboard/page_specs.md) with wireframes for every page
- [48 DAX measures](dashboard/measures.dax), one per locked KPI definition, and [Power Query code](dashboard/power_query.m) for all 14 tables
- [Reconciliation sheet](dashboard/reconciliation.md): 14 checks with the values (computed in SQL) that the report must show, and the [DAX queries](dashboard/reconciliation_queries.dax) that produce them in Power BI
- Automated checks that every column and measure referenced in the DAX exists in the model

## Data quality highlights

- **8.13% of orders (11,226)** have line items that add up to more than the order header, by **$15.26M** in total. The header matches the publisher's revenue figure to the cent, so it is the source of truth. For those orders, header amounts are **allocated to lines in proportion, in exact cents**. Lines of correct orders stay exactly as in the source.
- The precomputed **customer lifetime value and order counts are wrong on 37.85% of rows**. They were dropped and are recomputed from the order history.
- **46 automated data-quality rules** (staging, warehouse and reporting layer; 40 blocking) run on every load, and results are stored in `audit.dq_results`. Tests corrupt the data on purpose to prove the rules fire. Two flawed versions of the allocation method were found during development, one by checking example records against the source and one by a rule, and both now have permanent rules and tests (see the [report](docs/data_quality_report.md#how-the-method-was-arrived-at-two-defects-caught-by-the-rules)).
- **Recognised revenue (Completed orders) is $144,195,838.50**, with a documented bridge to the publisher's all-status total of $177,134,263.74.

Details: [data profile](docs/data_profile.md) · [data quality report](docs/data_quality_report.md)

## Tech stack

Python (pandas, NumPy, SQLAlchemy, psycopg) · PostgreSQL 16 · SQL · Graphviz · Power BI Desktop · pytest · Git/GitHub · Markdown

## Business insights

[docs/business_insights.md](docs/business_insights.md) turns the analysis into 11 recommendations. Each one follows the same seven parts (question, evidence, method, finding, implication, action, expected impact). Changes are checked against normal variation with z-scores before they are called real, and associations are labelled as such.

| Insight | Recommended action | Value at stake (2025) |
|---|---|---|
| Reported profit includes sales tax; country margin gaps are a tax artefact | Report Profit before Tax (added to Power BI, reconciled) | $13.76M of $59.76M "profit" is tax |
| Return rate rising, 6.62% → 7.15% (z = 2.4); half of returns are operational | Root-cause review; target ≤ 6.6% | ≈ $0.20M a year to get back to 2021's rate |
| 404 paid orders stuck in Pending | Reconcile now; alert on > 14 days pending | $0.51M |
| 40%+ discounts: 7.3% of revenue, 0.4% of profit before tax | Cap at 40%, tested with a holdout | +$149K best case, −$41K worst case |
| At Risk customers: 4,986 with a proven buying history | Win-back campaign with a control group | $63K revenue per point reactivated |
| Monthly declines are all within normal variation (\|z\| ≤ 1.27) | Control limits of ±$210K on the monthly chart | Fewer false alarms |

Not every question has an exciting answer, and the report says so: nothing in a customer's first order predicts whether they come back, and no market shows growth beyond chance.

## Repository structure

```
├── data/            raw/ (git-ignored CSVs + manifest.json), processed/
├── notebooks/       01_data_exploration.ipynb, 02_data_quality_analysis.ipynb
├── src/             pipeline.py (orchestrator), extract.py, clean.py, load.py, validate.py,
│                    audit.py, config.py, utils.py, docs_gen.py, run_analysis.py, benchmark_queries.py,
│                    reporting_access.py, powerbi_wireframes.py, powerbi_reconciliation.py
├── sql/             00_raw_and_audit.sql, 01_data_exploration.sql, 02_staging_schema.sql,
│                    03_data_quality.sql, 04_create_dw_schema.sql, 05_load_dw.sql, 06_dw_quality.sql,
│                    07_mart_views.sql, 08_analytical_queries.sql, 09_mart_quality.sql
├── tests/           test_extract.py, test_clean.py, test_validate.py, test_dw.py, test_marts.py,
│                    test_pipeline.py, test_powerbi.py
├── scripts/         sql_smoke_test.sh (CI: build all SQL on an empty database)
├── .github/         workflows/ci.yml
├── docs/            business_requirements.md, data_profile.md, data_quality_report.md,
│                    data_warehouse.md, etl_pipeline.md, business_insights.md, data_dictionary.md,
│                    sql_analysis.md, query_optimization.md (the last three generated), images/
├── warehouse/       star_schema.png, erd.png (+ .dot sources; generated)
├── dashboard/       Power BI build guide, page specs, wireframes, measures.dax, power_query.m,
│                    theme.json, reconciliation sheet (+ screenshots and .pbit after the build)
├── docker-compose.yml, requirements.txt, .env.example
```

## How to reproduce

1. Clone the repository and install the Python dependencies (Python 3.11 or newer):

   ```bash
   git clone <repo-url> && cd ecommerce-sales-bi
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

4. Download the dataset zip from Kaggle and extract the CSV files into `data/raw/`.
5. Run the whole pipeline (extract, clean, load, validate) and regenerate the generated docs:

   ```bash
   python -m src.pipeline --docs
   ```

   Optional: profile the raw data and rerun the notebooks and the query benchmarks.

   ```bash
   psql -f sql/01_data_exploration.sql
   ```

   ```bash
   jupyter nbconvert --to notebook --execute --inplace notebooks/*.ipynb
   ```

   ```bash
   python -m src.benchmark_queries
   ```

6. Run the tests:

   ```bash
   pytest
   ```
