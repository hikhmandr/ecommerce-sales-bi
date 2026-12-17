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
| 4 | Data warehouse & dimensional modeling | ⏳ Next |
| 5 | SQL development | ⬜ |
| 6 | Python ETL pipeline (full) | ⬜ |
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

## Data quality highlights

- **8.13% of orders (11,226)** have line items that add up to more than the order header, by **$15.26M** in total. The header matches the publisher's revenue figure to the cent, so it is the source of truth. Header amounts are **allocated to lines in proportion, in exact cents**, so product revenue adds up to company revenue. This changes no category's share by more than 0.03 pp.
- The precomputed **customer lifetime value and order counts are wrong on 37.85% of rows**. They were dropped and will be recomputed from the order history.
- **22 automated data-quality rules** (15 blocking) run on every load, and their results are stored in `audit.dq_results`. Tests corrupt the data on purpose to prove each key rule fires.
- **Recognised revenue (Completed orders) is $144,195,838.50**, with a documented bridge to the publisher's all-status total of $177,134,263.74.

Details: [data profile](docs/data_profile.md) · [data quality report](docs/data_quality_report.md)

## Tech stack

Python (pandas, NumPy, SQLAlchemy, psycopg) · PostgreSQL 16 · SQL · Power BI Desktop · pytest · Git/GitHub · Markdown

## Repository structure

```
├── data/            raw/ (git-ignored CSVs + manifest.json), processed/
├── notebooks/       01_data_exploration.ipynb, 02_data_quality_analysis.ipynb
├── src/             config.py, utils.py, audit.py, extract.py, clean.py, validate.py
├── sql/             00_raw_and_audit.sql, 01_data_exploration.sql,
│                    02_staging_schema.sql, 03_data_quality.sql
├── tests/           test_extract.py, test_clean.py, test_validate.py
├── docs/            business_requirements.md, data_profile.md, data_quality_report.md, images/
├── warehouse/       (Phase 4: ERD, star schema)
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

6. Clean into the staging layer and run the data-quality rules (validate exits with code 1 if a blocking rule fails):

   ```bash
   python -m src.clean
   ```

   ```bash
   python -m src.validate
   ```

   ```bash
   jupyter nbconvert --to notebook --execute --inplace notebooks/02_data_quality_analysis.ipynb
   ```

7. Run the tests:

   ```bash
   pytest
   ```
