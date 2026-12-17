# Data Warehouse Design (Phase 4)

The `dw` schema is a **star schema**: two fact tables at different grains share a set of conformed dimensions.

| | |
|---|---|
| DDL | [`sql/04_create_dw_schema.sql`](../sql/04_create_dw_schema.sql) (keys, constraints, comments) |
| Load | [`sql/05_load_dw.sql`](../sql/05_load_dw.sql) (idempotent, set-based, one transaction) |
| Quality rules | [`sql/06_dw_quality.sql`](../sql/06_dw_quality.sql) (13 rules; all pass, together with the 23 staging rules) |
| Data dictionary | [`data_dictionary.md`](data_dictionary.md) (generated from the database catalog) |
| Diagrams | [`warehouse/star_schema.png`](../warehouse/star_schema.png), [`warehouse/erd.png`](../warehouse/erd.png) (generated) |

![Star schema](../warehouse/star_schema.png)

## 1. Business processes and the bus matrix

The design starts from the business processes the dashboard must measure (see [business_requirements.md](business_requirements.md)). The bus matrix shows which dimensions each process is analysed by. Shared columns are **conformed**: one table, one meaning, used by both facts.

| Business process → fact table | Date | Customer | Geography | Product | Sales channel | Marketing | Payment | Order status | Fulfillment |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Order placement, delivery, rating, return → `fact_orders` | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | ✓ |
| Product sales → `fact_sales` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

Returns, delivery and reviews are not separate fact tables. In the source they are attributes of the order (one return, one delivery and one rating per order at most), so they live in `fact_orders` at the same grain. A separate fact would only duplicate the order grain.

## 2. Why two fact tables

| Question type | Needs | Fact |
|---|---|---|
| Revenue, orders, AOV, customers, repeat rate, cohorts, delivery, ratings, returns | one row per **order** | `fact_orders` |
| Category, subcategory, brand, supplier, product rankings, Pareto | one row per **product on an order** | `fact_sales` |

A single line-grain fact would force order-level measures (rating, delivery days, loyalty points) to be repeated or split across lines. A single order-grain fact cannot answer product questions. Two facts at their natural grains avoid both problems.

## 3. Grain, keys and measures

| Table | Grain | Primary key | Measures / role |
|---|---|---|---|
| `fact_orders` | one row per order | `order_id` (degenerate) | gross, discount, merchandise, tax, shipping, net, cost, profit (additive); quantity, line_count, loyalty points (additive); delivery days, rating (non-additive: average them); customer order sequence |
| `fact_sales` | one row per order line | (`order_id`, `line_number`) | quantity, gross, discount, merchandise, tax, shipping, net, cost, profit (all additive; allocated cent-exact so they sum to `fact_orders`) |
| `dim_date` | one row per day, full years 2021–2025 | `date_key` (YYYYMMDD) | calendar attributes, peak-season flag |
| `dim_customer` | one row per customer | `customer_key`, natural key `customer_id` | demographics, segment, location, **first order date and cohort month** |
| `dim_geography` | one row per country + state | `geography_key`, natural key (country, state) | ISO code, region within country, currency label |
| `dim_product` | one row per product | `product_key`, natural key `product_id` | category > subcategory > product, brand, supplier, price band, unit margin |
| `dim_sales_channel` | one row per channel | `sales_channel_key` | ownership (Owned / Third-party) |
| `dim_marketing` | one row per marketing channel + campaign | `marketing_key` | acquisition type, has campaign |
| `dim_payment_method` | one row per payment method | `payment_method_key` | payment type |
| `dim_order_status` | junk: one row per (order status, payment status) | `order_status_key` | **`is_revenue_recognised`**, status group, conflict flag |
| `dim_fulfillment` | junk: one row per (shipping method, warehouse) | `fulfillment_key` | speed rank |

Full column-level definitions are in the [data dictionary](data_dictionary.md). The ERD is in [`warehouse/erd.png`](../warehouse/erd.png).

## 4. Design decisions and trade-offs

| Decision | Alternative considered | Why this choice |
|---|---|---|
| **Surrogate integer keys** with the source id kept as a unique natural key | Use source ids as keys | Decouples the warehouse from source id formats, keeps joins on small integers, and allows Unknown members |
| **Unknown member (-1)** in every dimension; fact FKs are NOT NULL | Nullable FKs | A failed lookup keeps the row and is caught by rule `DW_KEY_01` (tested), instead of rows vanishing from inner joins |
| **SCD Type 1** for all dimensions | SCD Type 2 on customer/product | The source has no attribute history (0 changes found in Phase 2). SCD2 would add `valid_from`/`valid_to` that track nothing. If history appears in a new source version, `dim_customer` can be converted: the load already detects changes with `IS DISTINCT FROM`. |
| **Junk dimensions** for status and fulfillment | Five tiny dimensions, or text columns on the fact | 7 status pairs and 76 shipping/warehouse pairs: one small table each keeps the fact narrow, and the business rule `is_revenue_recognised` sits in one place |
| **Geography at state level**, city kept only on `dim_customer` | City-level geography | Source city names are generated (15,516 for 25,000 customers), so state is the finest reliable level |
| **Region kept as `country_region`** | Treat region as a global level | "South" means different places in different countries; a global region level would merge them |
| **Cohort month on `dim_customer`** | Compute cohorts only in SQL | Lets Power BI slice any measure by acquisition cohort without complex DAX. It is recomputed every load (SCD1). |
| **Customer order sequence on `fact_orders`** (`recognised_order_number`) | Use the source's `is_repeat_customer` | The source flag is wrong on 17.79% of rows (DQ-02). The sequence is derived with a window function and checked by `DW_SEQ_01` and `DW_SEQ_02`. |
| **Line-level keys inherited from the order row** | Look up each key twice | A line can never disagree with its order (rule `DW_KEY_02`) |
| **Snowflaking avoided** (category stays in `dim_product`) | Separate `dim_category` | Simpler joins and a simpler Power BI model; 15 categories add no meaningful redundancy |
| `dim_date` via `generate_series`, full years | Only dates with orders | A gap-free calendar is needed for time intelligence in Power BI (YoY, MTD) and is checked by `DW_DATE_01` |

## 5. Preventing double counting

The model has **one rule**: never join the two fact tables and then sum. Combine them only through shared dimensions, each aggregated separately first ("drill across").

Measured on this data, for recognised revenue:

| Query | Result |
|---|---:|
| `SUM(net_sales)` from `fact_orders` | **$144,195,838.50** |
| `SUM(net_sales)` from `fact_sales` | **$144,195,838.50** |
| ❌ `fact_orders JOIN fact_sales` on `order_id`, then `SUM(order net_sales)` | $498,410,346.08 (3.46× too high) |

Safeguards built in:
- `fact_sales` amounts are allocated so they sum **exactly** to `fact_orders` for every order (`DW_REC_02`). Either fact gives the same revenue (`DW_REC_03`).
- Every dimension key is unique (primary key), so fact-to-dimension joins can never fan out (`DW_REC_04`).
- Revenue always filters on one flag, `dim_order_status.is_revenue_recognised`, so "revenue" cannot mean different things in different queries.
- In Power BI, both facts relate to the dimensions; there is **no relationship between the facts**.
- Non-additive measures (delivery days, rating, margin %) are documented as "average or recompute, never sum".

## 6. Load design (`sql/05_load_dw.sql`)

1. **Unknown members:** inserted once (`ON CONFLICT DO NOTHING`).
2. **Dimensions:** `INSERT … ON CONFLICT (natural key) DO UPDATE … WHERE (attributes) IS DISTINCT FROM (new attributes)`. New members get new keys, existing keys never change, and a row is only rewritten when an attribute really changed. `dw_updated_at` therefore shows real changes.
3. **Facts:**
   - Rows whose source disappeared are deleted.
   - Keys are resolved once into a temp table, together with the customer order sequences.
   - Rows are upserted by primary key, again only when a value changed.

The whole script runs in **one transaction**, so readers never see a half-loaded warehouse.

**Verified behaviour (tests in [`tests/test_dw.py`](../tests/test_dw.py)):**

| Scenario | Result |
|---|---|
| Rerun on unchanged staging | 0 rows inserted, updated or deleted (row counts and write timestamps unchanged) |
| Customer attribute changed in staging | same surrogate key, new value, no new row (SCD1) |
| Order removed from staging | removed from both facts |
| Product missing from the dimension | line still loads with key -1, and `DW_KEY_01` reports it |

Load time on this machine: about 22 seconds for the first full load.

## 7. Example records

Order `ORD-301242` is reconciled: lines are unchanged. Order `ORD-163733` is one of the 11,226 allocated orders.

**fact_orders**

| order_id | order_ts | date_key | customer_key | status_key | lines | qty | net_sales | profit | delivery | rating | customer_order_no | recognised_order_no | days_since_prev | reconciled |
|---|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
| ORD-301242 | 2023-11-06 16:37:47 | 20231106 | 3102 | 2 | 2 | 5 | 945.40 | 345.04 | On Time | 3.5 | 6 | 5 | 480 | ✓ |
| ORD-163733 | 2024-03-03 04:27:09 | 20240303 | 2075 | 2 | 8 | 7 | 486.48 | 310.33 | Delayed | 3.1 | 2 | 2 | 1069 | ✗ |

**fact_sales** (first rows)

| order_id | line | product_key | qty | unit_price | gross | discount | tax | shipping | net_sales | cost | profit | allocated |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| ORD-301242 | 1 | 738 | 2 | 244.40 | 488.80 | 166.00 | 22.60 | 6.48 | 351.88 | 173.28 | 172.12 | ✗ |
| ORD-301242 | 2 | 181 | 3 | 287.13 | 861.39 | 311.89 | 38.47 | 5.55 | 593.52 | 415.05 | 172.92 | ✗ |
| ORD-163733 | 1 | 1077 | 3 | 15.01 | 16.57 | 1.31 | 3.05 | 1.39 | 19.70 | 5.74 | 12.57 | ✓ |
| ORD-163733 | 8 | 918 | 2 | 240.83 | 143.83 | 11.40 | 26.49 | 12.08 | 171.00 | 49.84 | 109.08 | ✓ |

`ORD-301242` reconciles, so its lines are exactly the source lines, and they sum to the header: net 351.88 + 593.52 = 945.40, profit 172.12 + 172.92 = 345.04, gross 488.80 + 861.39 = 1,350.19. For `ORD-163733`, the 8 allocated lines sum exactly to the header's 486.48 net and 310.33 profit, whereas the source lines summed to 1,579.70 net.

> Checking these example rows against the source is how a defect in the first allocation method was found: it had redistributed gross, discount and cost between the lines of correct orders. See [data_quality_report.md §3](data_quality_report.md#how-the-method-was-arrived-at-two-defects-caught-by-the-rules).

**dim_customer**

| customer_key | customer_id | customer_name | gender | age_band | segment | state | country | first_order_date | cohort_month |
|---:|---|---|---|---|---|---|---|---|---|
| 3102 | CUST-003102 | Jasmine Ryan | Male | 55-64 | Consumer | Texas | USA | 2021-08-26 | 2021-08-01 |

**dim_product**

| product_key | product_id | category | subcategory | brand | list_price | unit_cost | margin % | price_band |
|---:|---|---|---|---|---:|---:|---:|---|
| 738 | PROD-000738 | Health & Wellness | Medical Devices | Garmin | 244.40 | 86.64 | 64.55 | 200-499 |
| 181 | PROD-000181 | Fashion | Shoes | Tommy Hilfiger | 287.13 | 138.35 | 51.82 | 200-499 |

**dim_order_status** (complete; a junk dimension)

| key | order_status | payment_status | is_revenue_recognised | has_status_conflict | status_group |
|---:|---|---|---|---|---|
| -1 | Unknown | Unknown | ✗ | ✗ | Unknown |
| 1 | Returned | Refunded | ✗ | ✗ | Returned |
| 2 | Completed | Paid | ✓ | ✗ | Recognised |
| 3 | Pending | Paid | ✗ | ✓ | Pending |
| 4 | Pending | Pending | ✗ | ✗ | Pending |
| 5 | Completed | Pending | ✓ | ✗ | Recognised |
| 6 | Cancelled | Failed | ✗ | ✗ | Cancelled |
| 7 | Pending | Failed | ✗ | ✗ | Pending |

**dim_date**

| date_key | full_date | day_name | iso_week | month | year_month | year_quarter | is_weekend | is_peak_season |
|---:|---|---|---:|---|---|---|---|---|
| 20231106 | 2023-11-06 | Monday | 45 | November | 2023-11 | 2023-Q4 | ✗ | ✓ |

## 8. Why a star schema suits this workload

- **Simple, predictable queries.** Every business question is one fact joined to a few dimensions by integer keys. Analysts and Power BI do not need to understand the source structure.
- **Consistent numbers.** Conformed dimensions and a single revenue flag mean "revenue by country" from `fact_orders` and "revenue by category" from `fact_sales` add up to the same total.
- **Performance.** Dimensions are tiny (5 to 25,001 rows), and facts are narrow with indexed foreign keys. Query plans are measured with `EXPLAIN ANALYZE` in [query_optimization.md](query_optimization.md).
- **Power BI fit.** Power BI's engine is designed for star schemas: single-direction one-to-many relationships from dimensions to facts and no ambiguous paths.

## 9. Known limitations

- **Units on allocated orders.** For the 11,226 allocated orders, units come from the lines (as recorded), which exceed header units. Money amounts are exact; unit counts for those orders are as recorded in the source.
- **Customer age** is a snapshot value, not age at order time.
- **No real history.** SCD2 is not implemented because the source has no history to track (decision D4).
