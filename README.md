# E-Commerce Sales BI: End-to-End Data Warehouse & Power BI Portfolio

> 🚧 **Work in progress.** Built in phases; each phase is merged only after its code runs and its checks pass.

An end-to-end business intelligence project: raw CSV files → Python ETL → PostgreSQL star-schema warehouse → SQL analytics layer → Power BI dashboard → business insights.

> **About the data:** the source is a public Kaggle dataset of **simulated** e-commerce transactions (2021–2025). The engineering, modeling and validation are real. The "insights" describe this dataset, not a real company.

## Project status

| Phase | Scope | Status |
|---|---|---|
| 1 | Project selection & business requirements | ✅ Done |
| 2 | Dataset sourcing & data exploration | ✅ Done ([profile](docs/data_profile.md)) |
| 3 | Data cleaning & quality assessment | ⏳ Next |
| 4 | Data warehouse & dimensional modeling | ⬜ |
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

## Key Phase 2 findings (data quality)

- **8.13% of orders (11,226)** have line items that add up to more than the order header, by **$15.26M** in total. The header matches the publisher's own revenue figure to the cent, so it is used as the source of truth.
- The precomputed **customer lifetime value and order counts are wrong on 37.85% of rows**, always overstated. They will be recomputed from the order history.
- **Currency labels don't match the amounts.** All 7 currencies have the same value scale, so the amounts are on one reporting currency.

The full list is in [docs/data_profile.md](docs/data_profile.md).

## Tech stack

Python (pandas, SQLAlchemy, psycopg) · PostgreSQL 16 · SQL · Power BI Desktop · pytest · Git/GitHub · Markdown

## Repository structure

```
├── data/            raw/ (git-ignored CSVs + manifest.json), processed/
├── notebooks/       01_data_exploration.ipynb
├── src/             config.py, utils.py, extract.py   (more in Phase 3/6)
├── sql/             00_raw_and_audit.sql, 01_data_exploration.sql
├── tests/           test_extract.py
├── docs/            data_profile.md, images/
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

6. Run the tests:

   ```bash
   pytest
   ```
