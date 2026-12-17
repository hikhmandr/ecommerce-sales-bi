-- =====================================================================
-- 07_mart_views.sql  -- Reporting layer (schema mart) on top of the star schema
--
-- Run with:  psql -1 -v ON_ERROR_STOP=1 -f sql/07_mart_views.sql
--
-- Purpose: one place where the locked KPI definitions
-- (docs/business_requirements.md section 5) are implemented in SQL. The
-- analytical queries (08), the mart rules (09) and Power BI (Phase 7)
-- read these objects, so every consumer gets the same numbers.
--
-- Conventions
--   * Revenue KPIs use recognised orders only (dim_order_status.is_revenue_recognised).
--   * Ratios are ratios of sums, never averages of row ratios.
--   * Analysis date: the dataset ends 2025-12-31, so "today" for recency is
--     2026-01-01 (mart.v_analysis_date). It is not now(): the data is a
--     closed historical extract and results must be reproducible.
--   * Views are plain views (always current). customer_rfm is a materialized
--     view because it is read often and ranks every customer; refresh it after
--     each warehouse load (REFRESH MATERIALIZED VIEW mart.customer_rfm).
-- =====================================================================

DROP SCHEMA IF EXISTS mart CASCADE;
CREATE SCHEMA mart;
COMMENT ON SCHEMA mart IS 'Reporting layer: KPI views on the dw star schema, read by analysis SQL and Power BI';

-- ---------------------------------------------------------------- analysis date
CREATE VIEW mart.v_analysis_date AS
SELECT (max(d.full_date) + 1)::date AS analysis_date,
       max(d.full_date)             AS last_data_date
FROM dw.fact_orders f
JOIN dw.dim_date d ON d.date_key = f.order_date_key;
COMMENT ON VIEW mart.v_analysis_date IS 'Reference date for recency: the day after the last order in the data';

-- ---------------------------------------------------------------- recognised orders
-- Thin base view: recognised orders with the date attributes most queries need.
CREATE VIEW mart.v_recognised_orders AS
SELECT f.*,
       d.full_date        AS order_date,
       d.month_start_date AS order_month,
       d.year_number      AS order_year,
       d.quarter_label,
       d.is_peak_season
FROM dw.fact_orders f
JOIN dw.dim_date d         ON d.date_key = f.order_date_key
JOIN dw.dim_order_status s ON s.order_status_key = f.order_status_key
WHERE s.is_revenue_recognised;
COMMENT ON VIEW mart.v_recognised_orders IS 'fact_orders filtered to recognised (Completed) orders, with order date attributes';

-- ---------------------------------------------------------------- monthly KPIs
-- One row per calendar month (gap-free spine from dim_date), so LAG(1) is the
-- previous month and LAG(12) is the same month last year.
CREATE VIEW mart.v_monthly_kpis AS
WITH months AS (
    SELECT DISTINCT month_start_date, year_number, month_number, year_month
    FROM dw.dim_date WHERE date_key > 0
), agg AS (
    SELECT order_month,
           sum(net_sales)          AS net_sales,
           sum(merchandise_sales)  AS merchandise_sales,
           sum(profit)             AS gross_profit,
           sum(gross_sales)        AS gross_sales,
           sum(discount_amount)    AS discount_amount,
           count(*)                AS orders,
           count(DISTINCT customer_key) AS active_customers,
           count(DISTINCT customer_key) FILTER (WHERE recognised_order_number = 1) AS new_customers
    FROM mart.v_recognised_orders
    GROUP BY order_month
), all_status AS (
    SELECT d.month_start_date AS order_month,
           count(*) AS all_orders,
           count(*) FILTER (WHERE s.status_group = 'Cancelled') AS cancelled_orders,
           count(*) FILTER (WHERE s.status_group = 'Returned')  AS returned_orders,
           count(*) FILTER (WHERE s.status_group = 'Recognised') AS recognised_orders
    FROM dw.fact_orders f
    JOIN dw.dim_date d         ON d.date_key = f.order_date_key
    JOIN dw.dim_order_status s ON s.order_status_key = f.order_status_key
    GROUP BY 1
), base AS (
    SELECT m.month_start_date, m.year_number, m.month_number, m.year_month,
           coalesce(a.net_sales, 0)         AS net_sales,
           coalesce(a.merchandise_sales, 0) AS merchandise_sales,
           coalesce(a.gross_profit, 0)      AS gross_profit,
           coalesce(a.gross_sales, 0)       AS gross_sales,
           coalesce(a.discount_amount, 0)   AS discount_amount,
           coalesce(a.orders, 0)            AS orders,
           coalesce(a.active_customers, 0)  AS active_customers,
           coalesce(a.new_customers, 0)     AS new_customers,
           coalesce(s.all_orders, 0)        AS all_orders,
           coalesce(s.cancelled_orders, 0)  AS cancelled_orders,
           coalesce(s.returned_orders, 0)   AS returned_orders,
           coalesce(s.recognised_orders, 0) AS recognised_orders
    FROM months m
    LEFT JOIN agg a        ON a.order_month = m.month_start_date
    LEFT JOIN all_status s ON s.order_month = m.month_start_date
)
SELECT month_start_date, year_number, month_number, year_month,
       net_sales, merchandise_sales, gross_profit, orders,
       active_customers, new_customers,
       active_customers - new_customers                                   AS returning_customers,
       round(gross_profit / nullif(net_sales, 0), 4)                      AS profit_margin,
       round(net_sales / nullif(orders, 0), 2)                            AS aov,
       round(discount_amount / nullif(gross_sales, 0), 4)                 AS discount_rate,
       round(returned_orders::numeric / nullif(recognised_orders + returned_orders, 0), 4) AS return_rate,
       round(cancelled_orders::numeric / nullif(all_orders, 0), 4)        AS cancellation_rate,
       lag(net_sales)     OVER w                                           AS net_sales_prev_month,
       round(net_sales / nullif(lag(net_sales) OVER w, 0) - 1, 4)          AS net_sales_mom,
       lag(net_sales, 12) OVER w                                           AS net_sales_prev_year,
       round(net_sales / nullif(lag(net_sales, 12) OVER w, 0) - 1, 4)      AS net_sales_yoy,
       sum(net_sales) OVER (PARTITION BY year_number ORDER BY month_start_date) AS net_sales_ytd
FROM base
WINDOW w AS (ORDER BY month_start_date);
COMMENT ON VIEW mart.v_monthly_kpis IS 'Monthly KPIs on a gap-free month spine: sales, profit, orders, customers, rates, MoM/YoY growth, YTD';
COMMENT ON COLUMN mart.v_monthly_kpis.returning_customers IS 'Active customers whose first recognised order was before this month (active - new)';

-- ---------------------------------------------------------------- yearly KPIs
CREATE VIEW mart.v_yearly_kpis AS
WITH y AS (
    SELECT order_year,
           sum(net_sales) AS net_sales, sum(profit) AS gross_profit, count(*) AS orders,
           count(DISTINCT customer_key) AS active_customers,
           count(DISTINCT customer_key) FILTER (WHERE recognised_order_number = 1) AS new_customers
    FROM mart.v_recognised_orders
    GROUP BY order_year
)
SELECT order_year, net_sales, gross_profit, orders, active_customers, new_customers,
       active_customers - new_customers                         AS returning_customers,
       round(gross_profit / nullif(net_sales, 0), 4)            AS profit_margin,
       round(net_sales / nullif(orders, 0), 2)                  AS aov,
       round(net_sales / nullif(lag(net_sales) OVER (ORDER BY order_year), 0) - 1, 4) AS net_sales_yoy
FROM y;
COMMENT ON VIEW mart.v_yearly_kpis IS 'Yearly KPIs with year-over-year growth';

-- ---------------------------------------------------------------- customer summary + RFM
-- Scores use cume_dist so that customers with the same value get the same score
-- (NTILE would split ties arbitrarily, e.g. two customers with 4 orders in different
-- frequency buckets). score = ceil(5 * cume_dist): 1 = lowest 20%, 5 = top 20%.
-- Recency is inverted: fewer days since the last order = higher score.
CREATE MATERIALIZED VIEW mart.customer_rfm AS
WITH ref AS (SELECT analysis_date FROM mart.v_analysis_date),
cust AS (
    SELECT o.customer_key,
           min(o.order_date)                      AS first_order_date,
           max(o.order_date)                      AS last_order_date,
           count(*)                               AS frequency,
           sum(o.net_sales)                       AS monetary,
           sum(o.profit)                          AS lifetime_profit,
           round(sum(o.net_sales) / count(*), 2)  AS avg_order_value
    FROM mart.v_recognised_orders o
    GROUP BY o.customer_key
), scored AS (
    SELECT c.*,
           (SELECT analysis_date FROM ref) - c.last_order_date AS recency_days,
           ceil(5 * cume_dist() OVER (ORDER BY (SELECT analysis_date FROM ref) - c.last_order_date DESC))::int AS r_score,
           ceil(5 * cume_dist() OVER (ORDER BY c.frequency))::int AS f_score,
           ceil(5 * cume_dist() OVER (ORDER BY c.monetary))::int  AS m_score
    FROM cust c
)
SELECT s.customer_key, dc.customer_id, dc.customer_segment, dc.country, dc.acquisition_cost,
       s.first_order_date, s.last_order_date, s.recency_days, s.frequency, s.monetary,
       s.lifetime_profit, s.avg_order_value,
       s.r_score, s.f_score, s.m_score,
       s.r_score::text || s.f_score::text || s.m_score::text AS rfm_code,
       CASE
           WHEN s.r_score >= 4 AND s.f_score >= 4 THEN 'Champions'
           WHEN s.r_score >= 3 AND s.f_score >= 3 THEN 'Loyal'
           WHEN s.r_score >= 4                    THEN 'Recent / Promising'
           WHEN s.r_score <= 2 AND s.f_score >= 3 THEN 'At Risk'
           WHEN s.r_score <= 2                    THEN 'Hibernating'
           ELSE 'Needs Attention'
       END AS rfm_segment
FROM scored s
JOIN dw.dim_customer dc ON dc.customer_key = s.customer_key;
CREATE UNIQUE INDEX ux_customer_rfm ON mart.customer_rfm (customer_key);
COMMENT ON MATERIALIZED VIEW mart.customer_rfm IS
    'One row per customer with >= 1 recognised order: lifetime value (historical CLV), RFM scores and segment. Refresh after each dw load.';
COMMENT ON COLUMN mart.customer_rfm.monetary IS 'Historical CLV: sum of recognised net sales to date (recomputed, the stale source field is not used)';
COMMENT ON COLUMN mart.customer_rfm.rfm_segment IS 'Rule on R and F scores: Champions R>=4,F>=4; Loyal R>=3,F>=3; Recent/Promising R>=4; At Risk R<=2,F>=3; Hibernating R<=2; else Needs Attention';

-- ---------------------------------------------------------------- cohort retention
-- Cohort = month of the customer's first recognised order. Retention at month n =
-- cohort customers with a recognised order in cohort_month + n / cohort size.
-- Only months that are fully observed (<= last data month) are returned, so recent
-- cohorts are not shown as "churned" for months that have not happened yet.
CREATE VIEW mart.v_cohort_retention AS
WITH cohort_size AS (
    SELECT cohort_month, count(*) AS cohort_customers
    FROM dw.dim_customer
    WHERE has_recognised_order
    GROUP BY cohort_month
), activity AS (
    SELECT DISTINCT c.cohort_month, o.customer_key,
           ((extract(year FROM o.order_month) - extract(year FROM c.cohort_month)) * 12
            + extract(month FROM o.order_month) - extract(month FROM c.cohort_month))::int AS months_since_first
    FROM mart.v_recognised_orders o
    JOIN dw.dim_customer c ON c.customer_key = o.customer_key
), last_month AS (
    SELECT date_trunc('month', last_data_date)::date AS m FROM mart.v_analysis_date
), spine AS (
    SELECT cs.cohort_month, cs.cohort_customers, n AS months_since_first
    FROM cohort_size cs, last_month lm,
         generate_series(0, ((extract(year FROM lm.m) - extract(year FROM cs.cohort_month)) * 12
                             + extract(month FROM lm.m) - extract(month FROM cs.cohort_month))::int) AS n
)
SELECT sp.cohort_month,
       extract(year FROM sp.cohort_month)::int AS cohort_year,
       sp.months_since_first,
       (sp.cohort_month + make_interval(months => sp.months_since_first))::date AS activity_month,
       sp.cohort_customers,
       count(a.customer_key) AS retained_customers,
       round(count(a.customer_key)::numeric / sp.cohort_customers, 4) AS retention_rate
FROM spine sp
LEFT JOIN activity a ON a.cohort_month = sp.cohort_month AND a.months_since_first = sp.months_since_first
GROUP BY sp.cohort_month, sp.months_since_first, sp.cohort_customers;
COMMENT ON VIEW mart.v_cohort_retention IS 'Monthly acquisition cohorts x months since first recognised order: retained customers and retention rate (observed months only)';

-- ---------------------------------------------------------------- product performance + Pareto
CREATE VIEW mart.v_product_performance AS
WITH p AS (
    SELECT fs.product_key,
           sum(fs.net_sales)  AS net_sales,
           sum(fs.merchandise_sales) AS merchandise_sales,
           sum(fs.profit)     AS gross_profit,
           sum(fs.quantity)   AS units,
           count(DISTINCT fs.order_id) AS orders
    FROM dw.fact_sales fs
    JOIN dw.dim_order_status s ON s.order_status_key = fs.order_status_key
    WHERE s.is_revenue_recognised
    GROUP BY fs.product_key
)
SELECT dp.product_key, dp.product_id, dp.product_name, dp.category, dp.subcategory, dp.brand, dp.price_band,
       p.net_sales, p.merchandise_sales, p.gross_profit, p.units, p.orders,
       round(p.gross_profit / nullif(p.net_sales, 0), 4) AS profit_margin,
       rank() OVER (ORDER BY p.net_sales DESC)                                        AS sales_rank,
       round(p.net_sales / sum(p.net_sales) OVER (), 6)                               AS sales_share,
       round(sum(p.net_sales) OVER (ORDER BY p.net_sales DESC, dp.product_id
                                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
             / sum(p.net_sales) OVER (), 6)                                           AS cumulative_share,
       CASE WHEN sum(p.net_sales) OVER (ORDER BY p.net_sales DESC, dp.product_id
                                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
                 - p.net_sales < 0.8 * sum(p.net_sales) OVER () THEN 'A'
            WHEN sum(p.net_sales) OVER (ORDER BY p.net_sales DESC, dp.product_id
                                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
                 - p.net_sales < 0.95 * sum(p.net_sales) OVER () THEN 'B'
            ELSE 'C' END                                                              AS abc_class
FROM p
JOIN dw.dim_product dp ON dp.product_key = p.product_key;
COMMENT ON VIEW mart.v_product_performance IS 'Recognised sales, profit and units per product with rank, cumulative share (Pareto) and ABC class (A = first 80% of sales, B = next 15%, C = last 5%)';

-- ---------------------------------------------------------------- category
CREATE VIEW mart.v_category_performance AS
SELECT dp.category,
       sum(fs.net_sales)                                    AS net_sales,
       sum(fs.profit)                                       AS gross_profit,
       sum(fs.quantity)                                     AS units,
       count(DISTINCT fs.order_id)                          AS orders,
       round(sum(fs.profit) / nullif(sum(fs.net_sales), 0), 4)          AS profit_margin,
       round(sum(fs.discount_amount) / nullif(sum(fs.gross_sales), 0), 4) AS discount_rate,
       round(sum(fs.net_sales) / sum(sum(fs.net_sales)) OVER (), 4)     AS sales_share,
       round(sum(fs.profit) / sum(sum(fs.profit)) OVER (), 4)           AS profit_share
FROM dw.fact_sales fs
JOIN dw.dim_product dp     ON dp.product_key = fs.product_key
JOIN dw.dim_order_status s ON s.order_status_key = fs.order_status_key
WHERE s.is_revenue_recognised
GROUP BY dp.category;
COMMENT ON VIEW mart.v_category_performance IS 'Recognised sales, profit, margin, discount rate and shares by product category';

-- ---------------------------------------------------------------- geography
CREATE VIEW mart.v_country_performance AS
WITH c AS (
    SELECT g.country, g.country_code,
           sum(o.net_sales) AS net_sales,
           sum(o.profit)    AS gross_profit,
           count(*)         AS orders,
           count(DISTINCT o.customer_key) AS customers,
           sum(o.net_sales) FILTER (WHERE o.order_year = 2024) AS net_sales_2024,
           sum(o.net_sales) FILTER (WHERE o.order_year = 2025) AS net_sales_2025
    FROM mart.v_recognised_orders o
    JOIN dw.dim_geography g ON g.geography_key = o.geography_key
    GROUP BY g.country, g.country_code
)
SELECT country, country_code, net_sales, gross_profit, orders, customers,
       round(gross_profit / nullif(net_sales, 0), 4) AS profit_margin,
       round(net_sales / nullif(orders, 0), 2)       AS aov,
       round(net_sales / nullif(customers, 0), 2)    AS sales_per_customer,
       round(net_sales / sum(net_sales) OVER (), 4)  AS sales_share,
       round(net_sales_2025 / nullif(net_sales_2024, 0) - 1, 4) AS yoy_2025
FROM c;
COMMENT ON VIEW mart.v_country_performance IS 'Recognised sales, profit, customers, AOV, share and 2025-vs-2024 growth by country';

-- ---------------------------------------------------------------- channels
CREATE VIEW mart.v_channel_performance AS
SELECT sc.sales_channel, m.acquisition_type, m.marketing_channel,
       sum(o.net_sales)  AS net_sales,
       sum(o.profit)     AS gross_profit,
       count(*)          AS orders,
       count(DISTINCT o.customer_key) AS customers,
       round(sum(o.profit) / nullif(sum(o.net_sales), 0), 4) AS profit_margin,
       round(sum(o.net_sales) / count(*), 2)                 AS aov
FROM mart.v_recognised_orders o
JOIN dw.dim_sales_channel sc ON sc.sales_channel_key = o.sales_channel_key
JOIN dw.dim_marketing m      ON m.marketing_key = o.marketing_key
GROUP BY sc.sales_channel, m.acquisition_type, m.marketing_channel;
COMMENT ON VIEW mart.v_channel_performance IS 'Recognised sales by sales channel x marketing channel; aggregate further with SUM (customers is not additive)';

-- ---------------------------------------------------------------- headline KPIs (reconciliation target)
CREATE VIEW mart.v_kpi_summary AS
SELECT sum(net_sales)                                 AS net_sales,
       sum(merchandise_sales)                         AS merchandise_sales,
       sum(profit)                                    AS gross_profit,
       round(sum(profit) / nullif(sum(net_sales), 0), 4) AS profit_margin,
       count(*)                                       AS orders,
       round(sum(net_sales) / nullif(count(*), 0), 2) AS aov,
       count(DISTINCT customer_key)                   AS active_customers,
       round(sum(discount_amount) / nullif(sum(gross_sales), 0), 4) AS discount_rate,
       round(avg(customer_rating), 2)                 AS avg_rating,
       round(count(*) FILTER (WHERE delivery_status IN ('On Time', 'Early'))::numeric
             / nullif(count(*) FILTER (WHERE delivery_status IS NOT NULL), 0), 4) AS on_time_delivery_rate,
       (SELECT round(count(*) FILTER (WHERE frequency >= 2)::numeric / nullif(count(*), 0), 4)
        FROM mart.customer_rfm)                       AS repeat_purchase_rate,
       (SELECT round(count(*) FILTER (WHERE s.status_group = 'Returned')::numeric
                     / nullif(count(*) FILTER (WHERE s.status_group IN ('Returned', 'Recognised')), 0), 4)
        FROM dw.fact_orders f JOIN dw.dim_order_status s USING (order_status_key)) AS return_rate,
       (SELECT round(count(*) FILTER (WHERE s.status_group = 'Cancelled')::numeric / nullif(count(*), 0), 4)
        FROM dw.fact_orders f JOIN dw.dim_order_status s USING (order_status_key)) AS cancellation_rate
FROM mart.v_recognised_orders;
COMMENT ON VIEW mart.v_kpi_summary IS 'All-time headline KPIs: the numbers Power BI cards must reconcile to';

-- ---------------------------------------------------------------- Power BI import views
-- Power BI imports through plain views: a connector's navigator may not list
-- materialized views, and narrow views keep the model small.
CREATE VIEW mart.v_customer_rfm AS
SELECT customer_key, recency_days, frequency, monetary, lifetime_profit, avg_order_value,
       r_score, f_score, m_score, rfm_code, rfm_segment
FROM mart.customer_rfm;
COMMENT ON VIEW mart.v_customer_rfm IS 'Power BI import of customer_rfm (1:1 with dim_customer on customer_key)';

CREATE VIEW mart.v_product_abc AS
SELECT product_key, sales_rank, cumulative_share, abc_class
FROM mart.v_product_performance;
COMMENT ON VIEW mart.v_product_abc IS 'Power BI import: all-time sales rank, cumulative share and ABC class per product (1:1 with dim_product)';

ANALYZE mart.customer_rfm;
