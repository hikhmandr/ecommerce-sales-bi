-- =====================================================================
-- 09_mart_quality.sql  -- Data-quality rules for the reporting layer (mart)
-- layer: mart
--
-- Same format as 03/06 (run by src/validate.py). These rules prove that every
-- reporting view adds back to the fact tables, so a dashboard built on any of
-- them shows the same totals, and that the materialized view is not stale.
-- =====================================================================

-- @rule MART_REC_01
-- @severity ERROR
-- @description Monthly KPI view adds back to recognised fact_orders (net sales, profit, orders), to the cent
WITH f AS (SELECT sum(net_sales) AS ns, sum(profit) AS gp, count(*) AS n FROM mart.v_recognised_orders),
     m AS (SELECT sum(net_sales) AS ns, sum(gross_profit) AS gp, sum(orders) AS n FROM mart.v_monthly_kpis)
SELECT (f.ns IS DISTINCT FROM m.ns)::int + (f.gp IS DISTINCT FROM m.gp)::int + (f.n IS DISTINCT FROM m.n)::int AS violations
FROM f, m;

-- @rule MART_REC_02
-- @severity ERROR
-- @description Headline KPI net sales equals recognised net sales from fact_sales (both fact tables agree through the mart)
SELECT ((SELECT net_sales FROM mart.v_kpi_summary)
        IS DISTINCT FROM (SELECT sum(fs.net_sales) FROM dw.fact_sales fs
                          JOIN dw.dim_order_status s USING (order_status_key)
                          WHERE s.is_revenue_recognised))::int AS violations;

-- @rule MART_REC_03
-- @severity ERROR
-- @description Product, category, country and channel views each add back to total recognised net sales
WITH t AS (SELECT net_sales FROM mart.v_kpi_summary)
SELECT ((SELECT sum(net_sales) FROM mart.v_product_performance)  IS DISTINCT FROM t.net_sales)::int
     + ((SELECT sum(net_sales) FROM mart.v_category_performance) IS DISTINCT FROM t.net_sales)::int
     + ((SELECT sum(net_sales) FROM mart.v_country_performance)  IS DISTINCT FROM t.net_sales)::int
     + ((SELECT sum(net_sales) FROM mart.v_channel_performance)  IS DISTINCT FROM t.net_sales)::int AS violations
FROM t;

-- @rule MART_RFM_01
-- @severity ERROR
-- @description customer_rfm is current: one row per customer with a recognised order, lifetime sales add back, last order = last data date
SELECT abs((SELECT count(*) FROM mart.customer_rfm)
           - (SELECT count(*) FROM dw.dim_customer WHERE has_recognised_order))
     + ((SELECT sum(monetary) FROM mart.customer_rfm)
        IS DISTINCT FROM (SELECT net_sales FROM mart.v_kpi_summary))::int
     + ((SELECT max(last_order_date) FROM mart.customer_rfm)
        IS DISTINCT FROM (SELECT last_data_date FROM mart.v_analysis_date))::int AS violations;

-- @rule MART_RFM_02
-- @severity ERROR
-- @description RFM scores are 1-5 and every customer has exactly one segment
SELECT count(*) AS violations
FROM mart.customer_rfm
WHERE r_score NOT BETWEEN 1 AND 5 OR f_score NOT BETWEEN 1 AND 5 OR m_score NOT BETWEEN 1 AND 5
   OR rfm_segment IS NULL;

-- @rule MART_COH_01
-- @severity ERROR
-- @description Cohort retention: month 0 is 100% for every cohort, retained never exceeds cohort size, cohorts add up to all customers
SELECT (SELECT count(*) FROM mart.v_cohort_retention WHERE months_since_first = 0 AND retention_rate <> 1)
     + (SELECT count(*) FROM mart.v_cohort_retention WHERE retained_customers > cohort_customers)
     + abs((SELECT sum(cohort_customers) FROM mart.v_cohort_retention WHERE months_since_first = 0)
           - (SELECT count(*) FROM dw.dim_customer WHERE has_recognised_order)) AS violations;

-- @rule MART_SEQ_01
-- @severity ERROR
-- @description Monthly KPI view is a gap-free month spine (required for LAG-based MoM/YoY)
SELECT abs(count(*) - ((max(year_number) - min(year_number) + 1) * 12))
     + count(*) FILTER (WHERE month_start_date <> date_trunc('month', month_start_date)) AS violations
FROM mart.v_monthly_kpis;

-- @rule MART_SEQ_02
-- @severity ERROR
-- @description Monthly customers: New + Returning = Active in every month
SELECT count(*) AS violations
FROM mart.v_monthly_kpis
WHERE new_customers + returning_customers <> active_customers OR returning_customers < 0;

-- @rule MART_PARETO_01
-- @severity ERROR
-- @description Product cumulative share never decreases by sales rank and ends at 100%
SELECT count(*) FILTER (WHERE cumulative_share < prev_share)
     + (abs(max(cumulative_share) - 1) > 0.000001)::int AS violations
FROM (SELECT cumulative_share,
             lag(cumulative_share, 1, 0) OVER (ORDER BY net_sales DESC, product_id) AS prev_share
      FROM mart.v_product_performance) p;
