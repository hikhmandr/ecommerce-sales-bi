# Power BI dashboard: build guide

The report is built in **Power BI Desktop on Windows**, connected directly to the PostgreSQL warehouse in **Import** mode. Everything Power BI needs is in this folder:

| File | What it is |
|---|---|
| [`page_specs.md`](page_specs.md) | the 5 pages: every visual, its fields and measures, with wireframes |
| [`wireframes/`](wireframes/) | layout sketches of the 5 pages (16:9) |
| [`power_query.m`](power_query.m) | Power Query (M) for all 14 tables: columns, types, the discount band |
| [`measures.dax`](measures.dax) | all 48 DAX measures; also a DAX query that adds them in one step |
| [`reconciliation.md`](reconciliation.md) | expected values (from SQL) that the report must show |
| [`reconciliation_queries.dax`](reconciliation_queries.dax) | the DAX queries that produce those values in Power BI |
| [`theme.json`](theme.json) | report theme: colour-blind-checked palette, page background, borders |
| `screenshots/` | screenshots of the finished pages (added after the build) |

`page_specs.md`, the wireframes and the reconciliation files are generated (`python -m src.powerbi_wireframes`, `python -m src.powerbi_reconciliation`). Edit the Python, not the output.

## 1. Run the warehouse on Windows

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/), Python 3.11+, Git, Power BI Desktop. Commands are for PowerShell, run in the repository folder.

1. Create `.env` from the template, then edit it: set `PGPASSWORD` (pipeline user) and `POWERBI_PASSWORD` (read-only Power BI login) to two different passwords.

   ```powershell
   Copy-Item .env.example .env
   ```

2. Start PostgreSQL 16 in Docker:

   ```powershell
   docker compose up -d
   ```

3. Install the Python dependencies:

   ```powershell
   python -m venv .venv
   ```

   ```powershell
   .venv\Scripts\Activate.ps1
   ```

   ```powershell
   pip install -r requirements.txt
   ```

4. Download the Kaggle dataset (see [`data/README.md`](../data/README.md)) and put the 5 CSV files in `data\raw\`.
5. Build and validate the warehouse (about a minute; all 46 data-quality rules must pass):

   ```powershell
   python -m src.pipeline
   ```

6. Create the read-only login that Power BI uses. It can read `dw` and `mart` only: no raw, staging or audit data, and no writes.

   ```powershell
   python -m src.reporting_access
   ```

## 2. Connect Power BI

1. **File > Options and settings > Options > Current file > Data load**: turn off **Auto date/time**. The model has its own date table.
2. **Home > Transform data**, then create the queries from [`power_query.m`](power_query.m): first the parameters `PgServer` (`localhost:5432`) and `PgDatabase` (`ecommerce_dw`), then the function `LoadTable` (right-click > uncheck *Enable load*), then the 14 table queries, each pasted into a Blank Query's Advanced Editor with the query name shown in the file.
   - Alternative: **Get data > PostgreSQL database** and tick the tables in the navigator. If you do this, still apply the types from `power_query.m`: money columns as Fixed decimal number, and the `discount_band` columns on `fact_sales`.
3. When asked for credentials choose **Database** and enter `powerbi_reader` with the `POWERBI_PASSWORD` from `.env`. Never use the pipeline user in Power BI.
4. The Docker database has no SSL certificate. If Power BI says an encrypted connection is not supported, accept connecting without encryption. This is fine only because the database is on your own machine.
5. **Close & Apply**. The model loads about 590,000 rows.

## 2b. Alternative: load from CSV files (no database on your machine)

Use this when you cannot run Docker and Python on the Windows machine. The model is identical: same 14 tables, same names and columns, so the relationships, `measures.dax` and the reconciliation checks below apply unchanged. What you lose is refresh from the database: to update the data you re-export the files.

1. On the machine that has the warehouse, export the model. It writes `dashboard/csv/` (14 files, about 77 MB, git-ignored) and regenerates [`power_query_csv.m`](power_query_csv.m). It also re-reads every file and stops if any row count or money total differs from the warehouse.

   ```powershell
   python -m src.export_csv
   ```

2. Copy the CSV files to the Windows machine, for example to `C:\ecommerce-sales-bi-csv\`.
3. In Power BI: turn off **Auto date/time** (as in step 1 of section 2), then open **Home > Transform data** and create the queries from [`power_query_csv.m`](power_query_csv.m):
   - the parameter `CsvFolder`: the folder path, ending with `\`
   - the function `LoadCsv` (right-click > untick *Enable load*)
   - the 14 table queries, each in a Blank Query's Advanced Editor, renamed to the name shown in the file
4. **Close & Apply**. Then continue with section 3.

The CSV files use `.` as the decimal separator and the M code parses them with culture `en-US`, so they load correctly on Windows set to any regional format (for example Indonesian, where the decimal separator is `,`). Do not open and re-save the CSV files in Excel: Excel may convert the decimals and dates to your regional format.

## 3. Model

**Relationships**: all many-to-one, single direction, from the fact to the dimension.

| From (many) | To (one) |
|---|---|
| `fact_orders[order_date_key]`, `fact_sales[order_date_key]` | `dim_date[date_key]` |
| `fact_orders[customer_key]`, `fact_sales[customer_key]` | `dim_customer[customer_key]` |
| `fact_orders[geography_key]`, `fact_sales[geography_key]` | `dim_geography[geography_key]` |
| `fact_orders[sales_channel_key]`, `fact_sales[sales_channel_key]` | `dim_sales_channel[sales_channel_key]` |
| `fact_orders[marketing_key]`, `fact_sales[marketing_key]` | `dim_marketing[marketing_key]` |
| `fact_orders[payment_method_key]`, `fact_sales[payment_method_key]` | `dim_payment_method[payment_method_key]` |
| `fact_orders[order_status_key]`, `fact_sales[order_status_key]` | `dim_order_status[order_status_key]` |
| `fact_orders[fulfillment_key]`, `fact_sales[fulfillment_key]` | `dim_fulfillment[fulfillment_key]` |
| `fact_sales[product_key]` | `dim_product[product_key]` |
| `customer_rfm[customer_key]` | `dim_customer[customer_key]` (one-to-one) |
| `product_abc[product_key]` | `dim_product[product_key]` (one-to-one) |

- **Never relate `fact_sales` to `fact_orders`.** The facts have different grains; they meet only through the shared dimensions. A direct join inflates revenue 3.46×; see [data_warehouse.md](../docs/data_warehouse.md).
- `cohort_retention` stays **disconnected**: it is already aggregated by cohort.
- `customer_rfm` and `product_abc` are all-time snapshots. A slicer on `rfm_segment` filters the facts through `dim_customer`. The year slicer does **not** change a customer's segment.
- Delete any relationship Power BI detects automatically that is not in this table.

**Date table**: select `dim_date` > *Mark as date table* > `full_date`. Time-intelligence measures (PY, MoM, YTD) need this.

**Sort by column**: `dim_date[month_short]` and `[month_name]` by `[month_number]`; `dim_date[year_month]` by `[month_start_date]`; `fact_sales[discount_band]` by `[discount_band_sort]`.

**Data categories**: `dim_geography[country_code]` = Country; `dim_geography[state]` = State or Province.

**Hide** every `*_key` column, `discount_band_sort`, and the raw measure columns of the facts (`net_sales`, `profit`, and so on): report authors should use the measures.

## 4. Measures

1. **Home > Enter data**, name the table `_Measures`, **Load**. Delete its dummy column after the measures exist.
2. Open **DAX query view**, paste [`measures.dax`](measures.dax), and click **Update model: Add new measures** above `DEFINE`.
3. Run the query (F5). The result row must match check R1/R2 in [`reconciliation.md`](reconciliation.md).
4. Set display folders and formats:

| Folder | Measures | Format |
|---|---|---|
| Sales | Net Sales, Merchandise Sales, Gross Profit, Tax Collected, Profit before Tax, AOV, Order Value (all statuses) | Currency, 2 decimals (cards: display units Millions where the value is large) |
| Sales | Profit Margin %, Margin before Tax %, Discount Rate | Percentage, 1 decimal |
| Sales | Orders | Whole number |
| Time intelligence | Net Sales PM / PY / YTD, Gross Profit PY, Orders PY | as the base measure |
| Time intelligence | … MoM %, … YoY % | Percentage, 1 decimal |
| Customers | Active / New / Returning / Repeat Customers | Whole number |
| Customers | Returning Customer Share, Repeat Purchase Rate | Percentage, 1 decimal |
| Customers | Net Sales per Customer | Currency, 2 decimals |
| RFM | RFM Customers | Whole number; RFM Lifetime Sales, Average CLV: Currency; RFM Sales Share: Percentage |
| Cohorts | Cohort Retention % | Percentage, 1 decimal |
| Operations | All / Returned / Cancelled Orders | Whole number; rates: Percentage, 1 decimal; Average Rating: 2 decimals |
| Product | Line Net Sales, Line Gross Profit | Currency; Units, Products in Class A: Whole number; ratios and shares: Percentage, 1 decimal |

## 5. Theme and pages

1. **View > Themes > Browse for themes** > [`theme.json`](theme.json). Its 8 colours are the reference palette from the dataviz guidelines, in a fixed order that passes the colour-blindness separation check. Four of them (orange, aqua, yellow, pink) are below 3:1 contrast on white, so **turn on data labels** for any visual that uses more than one colour (stacked columns, the waterfall).
2. Build the 5 pages from [`page_specs.md`](page_specs.md). Page size 16:9 (1280 × 720).
3. Add the slicers (Year, Country, Sales channel) to page 1 and copy them to the other pages; **View > Sync slicers** across all 5 pages.
4. Charting rules: one value axis per chart (two measures with different scales get two charts), the same category order in charts placed next to each other, and blue for positive and red for negative growth (conditional formatting on the YoY column chart).
5. Cohort and seasonality heatmaps: matrix visual, **Cell elements > Background color**, gradient from `#cce3fd` (low) to `#0e3d7e` (high).

## 6. Reconcile before sharing

Open DAX query view, paste [`reconciliation_queries.dax`](reconciliation_queries.dax), run it, and compare every result tab with [`reconciliation.md`](reconciliation.md): money to the cent, ratios to 4 decimals. Fill in the sign-off table at the bottom of `reconciliation.md`. Then check that the cards on each page show the same values as check R1 with no slicers set.

If a value differs, the usual causes are:

| Symptom | Cause |
|---|---|
| Net Sales about 3.5× too high | a relationship between `fact_sales` and `fact_orders` |
| Net Sales $177.1M | measure written without the recognised-order filter |
| MoM / YoY blank or wrong | `dim_date` not marked as the date table, or Auto date/time still on |
| Sums off by a few cents | money columns typed as Decimal number instead of Fixed decimal number |
| New + Returning ≠ Active | Returning written as "order number > 1" instead of Active − New |

## 7. Save and publish to the repository

- Take a screenshot of each page (with no slicers set) into `dashboard/screenshots/` as `1_executive_overview.png` … `5_geographic_analytics.png`.
- Save the report as a **template**: **File > Export > Power BI template** → `dashboard/ecommerce_sales.pbit`. A template holds the model, measures and pages but no data. Do not commit the `.pbix`: it embeds the dataset, whose licence has not been confirmed (see `data/README.md`).
- A template opened later asks for `PgServer` and `PgDatabase` and refreshes from the warehouse.
