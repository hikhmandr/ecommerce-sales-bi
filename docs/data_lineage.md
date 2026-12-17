# Data lineage

Where every reported number comes from, from the source CSV column to the Power BI measure. Column references are written as `schema.table.column`; `tests/test_docs.py` checks that each one exists in the warehouse, so this page cannot silently drift from the code.

## Table lineage

| Source file | raw | staging | dw | mart |
|---|---|---|---|---|
| orders CSV | `raw.orders` | `staging.orders` | `dw.fact_orders`; attributes feed `dw.dim_sales_channel`, `dw.dim_payment_method`, `dw.dim_order_status`, `dw.dim_fulfillment`, `dw.dim_marketing`, `dw.dim_geography` | `mart.v_recognised_orders` → monthly/yearly KPIs, cohorts, RFM, channel and country views |
| order items CSV | `raw.order_items` | `staging.order_items` (allocated to match the header) | `dw.fact_sales` | `mart.v_product_performance`, `mart.v_category_performance`, `mart.v_product_abc` |
| customers CSV | `raw.customers` | `staging.customers` | `dw.dim_customer` (cohort month added) | `mart.customer_rfm`, `mart.v_customer_rfm`, `mart.v_cohort_retention` |
| products CSV | `raw.products` | `staging.products` | `dw.dim_product` (price band, unit margin added) | `mart.v_product_performance` |
| (generated) | | | `dw.dim_date` (calendar 2021–2025) | all time-based views |
| publisher statistics | `raw.publisher_statistics` | used only for reconciliation (revenue bridge) | | |

Every raw row carries `_source_file`, `_file_sha256` and `_loaded_at`; every warehouse row carries `dw_loaded_at` (facts) or `dw_created_at`/`dw_updated_at` (dimensions). Every pipeline run is in `audit.etl_run_log`.

## KPI lineage

| KPI (Power BI measure) | Source column | Transformation | Warehouse column | Reporting view | Checked by |
|---|---|---|---|---|---|
| Net Sales | `raw.orders.net_sales` | Cast to NUMERIC(12,2); header is the source of truth | `dw.fact_orders.net_sales` | `mart.v_recognised_orders.net_sales` | DQ rules, reconciliation R1 |
| Revenue recognition filter | `raw.orders.order_status` | `Completed` → recognised (`src/clean.py`) | `dw.dim_order_status.is_revenue_recognised` | `mart.v_recognised_orders` (filter) | R1, R2 |
| Merchandise Sales | `raw.orders.gross_sales`, `raw.orders.discount_amount` | gross − discount | `dw.fact_orders.merchandise_sales` | `mart.v_recognised_orders.merchandise_sales` | R1 |
| Gross Profit | `raw.orders.profit` | As published (includes sales tax, see [Q25](sql_analysis.md)) | `dw.fact_orders.profit` | `mart.v_monthly_kpis.gross_profit` | R1 |
| Profit before Tax | `raw.orders.profit`, `raw.orders.tax_amount` | profit − tax | `dw.fact_orders.tax_amount` | computed in Q25 | R14 |
| Orders | `raw.orders.order_id` | Deduplicated; one row per order | `dw.fact_orders.order_id` | `mart.v_monthly_kpis.orders` | R1, R3 |
| Active / New / Returning Customers | `raw.orders.customer_id` | Surrogate key lookup; order sequence per customer | `dw.fact_orders.customer_key`, `dw.fact_orders.recognised_order_number` | `mart.v_monthly_kpis.active_customers`, `mart.v_monthly_kpis.new_customers`, `mart.v_monthly_kpis.returning_customers` | `MART_SEQ_*` rules, R3 |
| Return Rate | `raw.orders.order_status` | Status grouped into Recognised / Returned / Cancelled / Pending | `dw.dim_order_status.status_group` | `mart.v_kpi_summary.return_rate` | R2 |
| Line Net Sales (product pages) | `raw.order_items.net_sales` | Exact-cent proportional allocation where lines did not add up to the header (8.13% of orders); `source_*` columns keep the original | `dw.fact_sales.net_sales`, `dw.fact_sales.is_allocated` | `mart.v_product_performance.net_sales` | allocation DQ rules, R1/R13 (Line Net Sales = Net Sales) |
| Customer lifetime value | not used: the source's `customer_lifetime_value` was wrong on 37.85% of rows | Recomputed from order history | `dw.fact_orders.net_sales` by customer | `mart.customer_rfm.monetary` | `MART_RFM_*` rules, R11 |
| On-time Delivery Rate | `raw.orders.delivery_status` | Labels standardised | `dw.fact_orders.delivery_status` | `mart.v_kpi_summary.on_time_delivery_rate` | R2 |

## How a number is traced in practice

1. In Power BI, the measure's DAX in [`dashboard/measures.dax`](../dashboard/measures.dax) names the warehouse column.
2. [`dashboard/reconciliation.md`](../dashboard/reconciliation.md) gives the SQL value the measure must equal.
3. The warehouse column's comment (`\d+ dw.fact_orders` in psql, or the [data dictionary](data_dictionary.md)) gives the definition.
4. `audit.etl_run_log` and the raw table's `_file_sha256` identify the run and the exact source file.
