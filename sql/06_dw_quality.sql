-- =====================================================================
-- 06_dw_quality.sql  -- Data-quality rules for the warehouse (dw) layer
-- layer: dw
--
-- Same format as 03_data_quality.sql (run by src/validate.py). These rules
-- prove the star schema is complete, at the declared grain, reconciled to
-- staging, and free of double counting.
-- =====================================================================

-- ---------------------------------------------------------------- grain & completeness
-- @rule DW_GRAIN_01
-- @severity ERROR
-- @description fact_orders has exactly one row per staging order (grain: order)
SELECT abs((SELECT count(*) FROM dw.fact_orders) - (SELECT count(*) FROM staging.orders))
     + (SELECT count(*) FROM staging.orders s
        WHERE NOT EXISTS (SELECT 1 FROM dw.fact_orders f WHERE f.order_id = s.order_id)) AS violations;

-- @rule DW_GRAIN_02
-- @severity ERROR
-- @description fact_sales has exactly one row per staging order line (grain: order line)
SELECT abs((SELECT count(*) FROM dw.fact_sales) - (SELECT count(*) FROM staging.order_items))
     + (SELECT count(*) FROM staging.order_items s
        WHERE NOT EXISTS (SELECT 1 FROM dw.fact_sales f
                          WHERE f.order_id = s.order_id AND f.line_number = s.line_number)) AS violations;

-- @rule DW_DATE_01
-- @severity ERROR
-- @description dim_date is a gap-free calendar covering every order date
SELECT (SELECT max(full_date) - min(full_date) + 1 FROM dw.dim_date WHERE date_key > 0)
     - (SELECT count(*) FROM dw.dim_date WHERE date_key > 0)
     + (SELECT count(*) FROM dw.fact_orders f
        WHERE f.order_date_key NOT IN (SELECT date_key FROM dw.dim_date WHERE date_key > 0)) AS violations;

-- ---------------------------------------------------------------- keys
-- @rule DW_KEY_01
-- @severity ERROR
-- @description No fact row points to an Unknown (-1) dimension member (every lookup resolved)
SELECT (SELECT count(*) FROM dw.fact_orders
        WHERE -1 IN (order_date_key, customer_key, geography_key, sales_channel_key, marketing_key,
                     payment_method_key, order_status_key, fulfillment_key))
     + (SELECT count(*) FROM dw.fact_sales
        WHERE -1 IN (order_date_key, customer_key, product_key, geography_key, sales_channel_key,
                     marketing_key, payment_method_key, order_status_key, fulfillment_key)) AS violations;

-- @rule DW_KEY_02
-- @severity ERROR
-- @description Every line carries the same order-level keys as its order (facts cannot disagree)
SELECT count(*) AS violations
FROM dw.fact_sales s JOIN dw.fact_orders o USING (order_id)
WHERE (s.order_date_key, s.customer_key, s.geography_key, s.sales_channel_key, s.marketing_key,
       s.payment_method_key, s.order_status_key, s.fulfillment_key)
   IS DISTINCT FROM
      (o.order_date_key, o.customer_key, o.geography_key, o.sales_channel_key, o.marketing_key,
       o.payment_method_key, o.order_status_key, o.fulfillment_key);

-- @rule DW_KEY_03
-- @severity ERROR
-- @description Surrogate keys map to the right source record (customer and geography spot check on every order)
SELECT count(*) AS violations
FROM dw.fact_orders f
JOIN staging.orders s USING (order_id)
JOIN staging.customers sc ON sc.customer_id = s.customer_id
JOIN dw.dim_customer c   ON c.customer_key = f.customer_key
JOIN dw.dim_geography g  ON g.geography_key = f.geography_key
WHERE c.customer_id <> s.customer_id OR g.country <> sc.country OR g.state <> sc.state;

-- ---------------------------------------------------------------- reconciliation (no double counting)
-- @rule DW_REC_01
-- @severity ERROR
-- @description fact_orders money totals equal staging (net, gross, discount, tax, shipping, cost, profit)
SELECT count(*) AS violations FROM (
    SELECT sum(net_sales) n, sum(gross_sales) g, sum(discount_amount) d, sum(tax_amount) t,
           sum(shipping_cost) s, sum(product_cost) c, sum(profit) p FROM dw.fact_orders
    EXCEPT
    SELECT sum(net_sales), sum(gross_sales), sum(discount_amount), sum(tax_amount),
           sum(shipping_cost), sum(product_cost), sum(profit) FROM staging.orders) x;

-- @rule DW_REC_02
-- @severity ERROR
-- @description For every order, the sum of its fact_sales lines equals the fact_orders row (both facts agree)
SELECT count(*) AS violations
FROM dw.fact_orders o
JOIN (SELECT order_id, sum(net_sales) n, sum(gross_sales) g, sum(product_cost) c, sum(profit) p, count(*) lines
      FROM dw.fact_sales GROUP BY order_id) s USING (order_id)
WHERE o.net_sales <> s.n OR o.gross_sales <> s.g OR o.product_cost <> s.c
   OR o.profit <> s.p OR o.line_count <> s.lines;

-- @rule DW_REC_03
-- @severity ERROR
-- @description Recognised revenue is identical from either fact table (same KPI, same number, any grain)
SELECT CASE WHEN (SELECT sum(f.net_sales) FROM dw.fact_orders f
                  JOIN dw.dim_order_status s USING (order_status_key) WHERE s.is_revenue_recognised)
               = (SELECT sum(f.net_sales) FROM dw.fact_sales f
                  JOIN dw.dim_order_status s USING (order_status_key) WHERE s.is_revenue_recognised)
            THEN 0 ELSE 1 END AS violations;

-- @rule DW_REC_04
-- @severity ERROR
-- @description Joining a fact to any dimension does not change its totals (dimension keys are unique: no fan-out)
SELECT (SELECT count(*) FROM dw.fact_sales f
        JOIN dw.dim_product p USING (product_key)
        JOIN dw.dim_customer c USING (customer_key)
        JOIN dw.dim_geography g USING (geography_key)
        JOIN dw.dim_date d ON d.date_key = f.order_date_key
        JOIN dw.dim_marketing m USING (marketing_key))
     - (SELECT count(*) FROM dw.fact_sales) AS violations;

-- ---------------------------------------------------------------- derived attributes
-- @rule DW_SEQ_01
-- @severity ERROR
-- @description recognised_order_number is set exactly for recognised orders and starts at 1 once per customer
SELECT (SELECT count(*) FROM dw.fact_orders f JOIN dw.dim_order_status s USING (order_status_key)
        WHERE s.is_revenue_recognised <> (f.recognised_order_number IS NOT NULL))
     + abs((SELECT count(*) FROM dw.fact_orders WHERE recognised_order_number = 1)
         - (SELECT count(*) FROM dw.dim_customer WHERE has_recognised_order)) AS violations;

-- @rule DW_SEQ_02
-- @severity ERROR
-- @description dim_customer.first_order_date equals the date of the customer's first recognised order
SELECT count(*) AS violations
FROM dw.dim_customer c
JOIN dw.fact_orders f ON f.customer_key = c.customer_key AND f.recognised_order_number = 1
WHERE c.first_order_date <> f.order_ts::date
   OR c.cohort_month <> date_trunc('month', f.order_ts)::date;

-- @rule DW_DELIVERY_01
-- @severity ERROR
-- @description Delivery fields are present exactly on recognised orders, and late flag matches status
SELECT count(*) AS violations
FROM dw.fact_orders f JOIN dw.dim_order_status s USING (order_status_key)
WHERE s.is_revenue_recognised <> (f.delivery_status IS NOT NULL)
   OR f.is_delivered_late IS DISTINCT FROM CASE WHEN f.delivery_status IS NOT NULL
                                                THEN f.delivery_status = 'Delayed' END;
