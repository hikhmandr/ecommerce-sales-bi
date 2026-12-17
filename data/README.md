# Data

## Source

| | |
|---|---|
| Dataset | E-Commerce Sales Analytics Dataset |
| Publisher | datascikhan (Kaggle) |
| URL | https://www.kaggle.com/datasets/datascikhan/e-commerce-sales-and-customer-analytics |
| Nature | **Simulated** transactions, as stated by the publisher. Findings describe this dataset, not a real company. |
| Period | 2021-01-01 to 2025-12-31 (verified) |
| License | Check the Kaggle page before redistributing. A search listing described it as CC0, but this was **not verified** from the page itself. |

The raw CSV files are **not committed** to Git (about 88 MB). Download the zip from Kaggle and extract it into `data/raw/`.

## Files (verified 2026-12-17)

`data/raw/manifest.json` pins the exact version this project was built on. `src/extract.py` refuses to load a file whose SHA-256 or row count differs.

| File | Rows | Columns | Lands in | Grain |
|---|---:|---:|---|---|
| `ecommerce_sales_customer_analytics_150k.csv` | 138,116 | 46 | `raw.orders` | one row per order (header) |
| `order_items.csv` | 397,569 | 12 | `raw.order_items` | one row per order line |
| `customer_master.csv` | 25,000 | 11 | `raw.customers` | one row per customer |
| `product_catalog.csv` | 1,175 | 9 | `raw.products` | one row per product |
| `dataset_statistics.csv` | 1 | 11 | `raw.publisher_statistics` | publisher's summary figures (used for reconciliation) |

> The main file is named "150k" but contains 138,116 orders. The publisher's own statistics file also says 138,116.

## Folders

- `raw/`: original files, never modified (git-ignored except `manifest.json`)
- `processed/`: cleaned outputs written by the pipeline (git-ignored)

See [`docs/data_profile.md`](../docs/data_profile.md) for the profiling results.
