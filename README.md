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
| 6 | Python ETL pipeline (full) | ⏳ Next |
| 7 | Power BI dashboard | ⬜ |
| 8 | Business insights | ⬜ |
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

[20 analytical queries](sql/08_analytical_queries.sql) each answer a business question. `python -m src.run_analysis` runs them and writes [docs/sql_analysis.md](docs/sql_analysis.md): the question, the SQL, the **real output** and the finding. A few results:

| Finding | Evidence |
|---|---|
| Revenue is flat (YoY −2.0% to +0.7% every year); growth has to come from existing customers | Q02 |
| Returns and cancellations remove $24.5M, 86% of a full year of revenue | Q01 |
| Margin falls from 49.6% at 0–10% discount to 11.5% at 40%+, where 18.1% of lines lose money | Q16 |
| Electronics: 21.4% of sales but a 32.9% margin, the lowest of any category | Q13 |
| Late deliveries go with lower ratings (3.2 vs 3.7) for every shipping method (an association, not proof of cause) | Q19 |

[Query tuning](docs/query_optimization.md) is measured with `EXPLAIN ANALYZE` before and after: indexes take single-customer and single-product drill-throughs from 7–12 ms to under 0.2 ms, the materialized RFM view is 20× faster than computing it each time, and a control case shows indexes do **not** help full-table aggregations.

## Data quality highlights

- **8.13% of orders (11,226)** have line items that add up to more than the order header, by **$15.26M** in total. The header matches the publisher's revenue figure to the cent, so it is the source of truth. For those orders, header amounts are **allocated to lines in proportion, in exact cents**. Lines of correct orders stay exactly as in the source.
- The precomputed **customer lifetime value and order counts are wrong on 37.85% of rows**. They were dropped and are recomputed from the order history.
- **45 automated data-quality rules** (staging, warehouse and reporting layer; 39 blocking) run on every load, and results are stored in `audit.dq_results`. Tests corrupt the data on purpose to prove the rules fire. Two flawed versions of the allocation method were found during development, one by checking example records against the source and one by a rule, and both now have permanent rules and tests (see the [report](docs/data_quality_report.md#how-the-method-was-arrived-at-two-defects-caught-by-the-rules)).
- **Recognised revenue (Completed orders) is $144,195,838.50**, with a documented bridge to the publisher's all-status total of $177,134,263.74.

Details: [data profile](docs/data_profile.md) · [data quality report](docs/data_quality_report.md)

## Tech stack

Python (pandas, NumPy, SQLAlchemy, psycopg) · PostgreSQL 16 · SQL · Graphviz · Power BI Desktop · pytest · Git/GitHub · Markdown

## Repository structure

```
├── data/            raw/ (git-ignored CSVs + manifest.json), processed/
├── notebooks/       01_data_exploration.ipynb, 02_data_quality_analysis.ipynb
├── src/             config.py, utils.py, audit.py, extract.py, clean.py, validate.py, docs_gen.py,
│                    run_analysis.py, benchmark_queries.py
├── sql/             00_raw_and_audit.sql, 01_data_exploration.sql, 02_staging_schema.sql,
│                    03_data_quality.sql, 04_create_dw_schema.sql, 05_load_dw.sql, 06_dw_quality.sql,
│                    07_mart_views.sql, 08_analytical_queries.sql, 09_mart_quality.sql
├── tests/           test_extract.py, test_clean.py, test_validate.py, test_dw.py, test_marts.py
├── docs/            business_requirements.md, data_profile.md, data_quality_report.md,
│                    data_warehouse.md, data_dictionary.md, sql_analysis.md, query_optimization.md
│                    (the last three generated), images/
├── warehouse/       star_schema.png, erd.png (+ .dot sources; generated)
├── dashboard/       (Phase 7: Power BI file + screenshots)
├── docker-compose.yml, requirements.txt, .env.example
```

## How to reproduce (so far)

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
5. Land the raw data and profile it:

   ```bash
   python -m src.extract
   ```

   ```bash
   psql -f sql/01_data_exploration.sql
   ```

   ```bash
   jupyter nbconvert --to notebook --execute --inplace notebooks/01_data_exploration.ipynb
   ```

6. Clean into the staging layer, build and load the warehouse and the reporting views (07 must run after 04/05, because rebuilding `dw` drops the views that depend on it), then run all data-quality rules (validate exits with code 1 if a blocking rule fails). An orchestrated one-command pipeline arrives in Phase 6.

   ```bash
   python -m src.clean
   ```

   ```bash
   psql -f sql/04_create_dw_schema.sql
   ```

   ```bash
   psql -1 -f sql/05_load_dw.sql
   ```

   ```bash
   psql -1 -f sql/07_mart_views.sql
   ```

   ```bash
   python -m src.validate
   ```

   ```bash
   python -m src.docs_gen
   ```

   ```bash
   python -m src.run_analysis --check
   ```

   ```bash
   python -m src.benchmark_queries
   ```

   ```bash
   jupyter nbconvert --to notebook --execute --inplace notebooks/02_data_quality_analysis.ipynb
   ```

7. Run the tests:

   ```bash
   pytest
   ```
