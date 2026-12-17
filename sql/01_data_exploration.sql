-- =====================================================================
-- 01_data_exploration.sql  -- Phase 2: profiling the raw landing layer
-- Runs against raw.* (all TEXT), so values are cast explicitly here.
-- Each block states the question it answers. Results: docs/data_profile.md
-- Run:  psql -f sql/01_data_exploration.sql
-- =====================================================================

-- ---------------------------------------------------------------------
-- Q1. How much data do we have, and does it match the source files?
-- ---------------------------------------------------------------------
SELECT 'raw.orders'      AS table_name, count(*) AS row_count FROM raw.orders
UNION ALL SELECT 'raw.order_items', count(*) FROM raw.order_items
UNION ALL SELECT 'raw.customers',   count(*) FROM raw.customers
UNION ALL SELECT 'raw.products',    count(*) FROM raw.products
ORDER BY table_name;

-- ---------------------------------------------------------------------
-- Q2. Which columns have missing values, and how many?
-- Generic null profile: unpivot each row to key/value pairs with jsonb,
-- so one query profiles every column without listing them by hand.
-- ---------------------------------------------------------------------
WITH kv AS (
    SELECT e.key AS column_name, e.value
    FROM raw.orders o
    CROSS JOIN LATERAL jsonb_each_text(to_jsonb(o) - '_row_num' - '_source_file'
                                       - '_file_sha256' - '_loaded_at') AS e(key, value)
)
SELECT column_name,
       count(*) FILTER (WHERE value IS NULL OR btrim(value) = '')          AS null_or_blank,
       round(100.0 * count(*) FILTER (WHERE value IS NULL OR btrim(value) = '')
             / count(*), 2)                                                 AS pct_null,
       count(DISTINCT value)                                                AS distinct_values
FROM kv
GROUP BY column_name
HAVING count(*) FILTER (WHERE value IS NULL OR btrim(value) = '') > 0
ORDER BY null_or_blank DESC, column_name;

-- ---------------------------------------------------------------------
-- Q3. Are business keys unique?
-- ---------------------------------------------------------------------
SELECT 'orders.order_id'        AS business_key, count(*) - count(DISTINCT order_id)    AS duplicates FROM raw.orders
UNION ALL SELECT 'customers.customer_id', count(*) - count(DISTINCT customer_id) FROM raw.customers
UNION ALL SELECT 'products.product_id',   count(*) - count(DISTINCT product_id)  FROM raw.products
UNION ALL SELECT 'order_items(order_id, product_id)',
       count(*) - count(DISTINCT (order_id, product_id)) FROM raw.order_items;

-- Q3b. What do the repeated (order_id, product_id) lines look like?
-- Are they exact copies, or separate lines for the same product?
SELECT oi.order_id, oi.product_id, oi.quantity, oi.unit_price, oi.net_sales,
       count(*) OVER (PARTITION BY oi.order_id, oi.product_id,
                      oi.quantity, oi.unit_price, oi.net_sales) AS identical_copies
FROM raw.order_items oi
WHERE (oi.order_id, oi.product_id) IN (
        SELECT order_id, product_id FROM raw.order_items
        GROUP BY order_id, product_id HAVING count(*) > 1)
ORDER BY oi.order_id, oi.product_id
LIMIT 10;

-- ---------------------------------------------------------------------
-- Q4. What period does the data cover, and is volume stable over time?
-- ---------------------------------------------------------------------
SELECT min(order_date::date) AS first_order, max(order_date::date) AS last_order,
       count(*) FILTER (WHERE order_date !~ '^\d{4}-\d{2}-\d{2}$') AS bad_date_format,
       count(*) FILTER (WHERE order_time !~ '^\d{2}:\d{2}:\d{2}$') AS bad_time_format
FROM raw.orders;

SELECT date_part('year', order_date::date)::int AS order_year,
       count(*)                                  AS orders,
       round(sum(net_sales::numeric), 2)         AS net_sales
FROM raw.orders
GROUP BY 1 ORDER BY 1;

-- Seasonality: share of orders by calendar month across all years
SELECT date_part('month', order_date::date)::int AS month_no,
       count(*)                                   AS orders,
       round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS pct_of_orders
FROM raw.orders
GROUP BY 1 ORDER BY 1;

-- ---------------------------------------------------------------------
-- Q5. Distribution of the main categorical fields
-- ---------------------------------------------------------------------
SELECT 'order_status' AS field, order_status AS value, count(*) AS n FROM raw.orders GROUP BY 2
UNION ALL SELECT 'sales_channel',     sales_channel,     count(*) FROM raw.orders GROUP BY 2
UNION ALL SELECT 'payment_status',    payment_status,    count(*) FROM raw.orders GROUP BY 2
UNION ALL SELECT 'delivery_status',   delivery_status,   count(*) FROM raw.orders GROUP BY 2
UNION ALL SELECT 'customer_country',  customer_country,  count(*) FROM raw.orders GROUP BY 2
UNION ALL SELECT 'currency',          currency,          count(*) FROM raw.orders GROUP BY 2
ORDER BY field, n DESC;

-- Status combinations: do order, payment, delivery and return status agree?
SELECT order_status, payment_status, delivery_status,
       coalesce(return_status, '(null)') AS return_status, count(*) AS orders
FROM raw.orders
GROUP BY 1, 2, 3, 4
ORDER BY 1, orders DESC;

-- ---------------------------------------------------------------------
-- Q6. Numeric distributions (percentiles) for money columns
-- ---------------------------------------------------------------------
SELECT 'orders.net_sales' AS measure,
       min(net_sales::numeric) AS min_v,
       percentile_cont(0.25) WITHIN GROUP (ORDER BY net_sales::numeric) AS p25,
       percentile_cont(0.50) WITHIN GROUP (ORDER BY net_sales::numeric) AS median,
       percentile_cont(0.75) WITHIN GROUP (ORDER BY net_sales::numeric) AS p75,
       max(net_sales::numeric) AS max_v
FROM raw.orders
UNION ALL
SELECT 'orders.profit', min(profit::numeric),
       percentile_cont(0.25) WITHIN GROUP (ORDER BY profit::numeric),
       percentile_cont(0.50) WITHIN GROUP (ORDER BY profit::numeric),
       percentile_cont(0.75) WITHIN GROUP (ORDER BY profit::numeric),
       max(profit::numeric)
FROM raw.orders
UNION ALL
SELECT 'order_items.net_sales', min(net_sales::numeric),
       percentile_cont(0.25) WITHIN GROUP (ORDER BY net_sales::numeric),
       percentile_cont(0.50) WITHIN GROUP (ORDER BY net_sales::numeric),
       percentile_cont(0.75) WITHIN GROUP (ORDER BY net_sales::numeric),
       max(net_sales::numeric)
FROM raw.order_items;

-- Money amounts by currency. If each currency held local-currency values,
-- INR amounts would be ~80x USD amounts. Similar medians mean the amounts
-- are on one common scale regardless of the currency label.
SELECT currency, count(*) AS orders,
       round(avg(net_sales::numeric), 2) AS avg_net_sales,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY net_sales::numeric) AS median_net_sales
FROM raw.orders
GROUP BY currency ORDER BY orders DESC;

-- ---------------------------------------------------------------------
-- Q7. Which formulas tie the money columns together? (business rules)
-- ---------------------------------------------------------------------
SELECT count(*) AS orders,
       count(*) FILTER (WHERE abs(gross_sales::numeric - discount_amount::numeric + tax_amount::numeric
                                + shipping_cost::numeric - net_sales::numeric) < 0.02)
           AS net_eq_gross_minus_disc_plus_tax_plus_ship,
       count(*) FILTER (WHERE abs(net_sales::numeric - shipping_cost::numeric
                                - product_cost::numeric - profit::numeric) < 0.02)
           AS profit_eq_net_minus_ship_minus_cost,
       count(*) FILTER (WHERE abs(net_sales::numeric - product_cost::numeric - profit::numeric) < 0.02)
           AS profit_eq_net_minus_cost
FROM raw.orders;

-- ---------------------------------------------------------------------
-- Q8. Do order headers reconcile with their line items?
-- ---------------------------------------------------------------------
WITH items AS (
    SELECT order_id, count(*) AS lines, sum(quantity::int) AS qty,
           sum(net_sales::numeric) AS net_sales
    FROM raw.order_items GROUP BY order_id
), cmp AS (
    SELECT o.order_id, i.lines,
           o.quantity::int  AS hdr_qty,  i.qty       AS item_qty,
           o.net_sales::numeric AS hdr_net, i.net_sales AS item_net,
           abs(o.net_sales::numeric - i.net_sales) < 0.05 AS reconciled
    FROM raw.orders o
    LEFT JOIN items i USING (order_id)
)
SELECT reconciled,
       count(*)                       AS orders,
       round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS pct_orders,
       round(avg(lines), 2)           AS avg_lines_per_order,
       round(sum(hdr_net), 2)         AS header_net_sales,
       round(sum(item_net), 2)        AS item_net_sales,
       round(max(abs(item_net - hdr_net)), 2) AS max_abs_difference,
       count(*) FILTER (WHERE item_net < hdr_net - 0.05) AS items_below_header
FROM cmp
GROUP BY reconciled
ORDER BY reconciled DESC;

-- ---------------------------------------------------------------------
-- Q9. Can we trust the precomputed customer metrics in the source?
-- customer_order_count / customer_lifetime_value / is_repeat_customer
-- are compared with what the order history actually shows.
-- ---------------------------------------------------------------------
WITH actual AS (
    SELECT customer_id,
           count(*)                    AS actual_orders,
           sum(net_sales::numeric)     AS actual_net_sales,
           min((order_date || ' ' || order_time)::timestamp) AS first_order_ts
    FROM raw.orders GROUP BY customer_id
)
SELECT count(*) AS order_rows,
       count(*) FILTER (WHERE o.customer_order_count::int = a.actual_orders) AS order_count_matches,
       count(*) FILTER (WHERE o.customer_order_count::int > a.actual_orders) AS order_count_overstated,
       count(*) FILTER (WHERE abs(o.customer_lifetime_value::numeric - a.actual_net_sales) < 1) AS clv_matches,
       count(*) FILTER (WHERE o.is_repeat_customer::boolean
                          = ((o.order_date || ' ' || o.order_time)::timestamp > a.first_order_ts))
           AS repeat_flag_matches
FROM raw.orders o
JOIN actual a USING (customer_id);

-- ---------------------------------------------------------------------
-- Q10. Referential integrity preview (enforced later with FKs)
-- ---------------------------------------------------------------------
SELECT 'order_items -> orders'   AS relationship, count(*) AS orphan_rows
FROM raw.order_items oi WHERE NOT EXISTS (SELECT 1 FROM raw.orders o WHERE o.order_id = oi.order_id)
UNION ALL
SELECT 'order_items -> products', count(*)
FROM raw.order_items oi WHERE NOT EXISTS (SELECT 1 FROM raw.products p WHERE p.product_id = oi.product_id)
UNION ALL
SELECT 'orders -> customers', count(*)
FROM raw.orders o WHERE NOT EXISTS (SELECT 1 FROM raw.customers c WHERE c.customer_id = o.customer_id)
UNION ALL
SELECT 'orders without items', count(*)
FROM raw.orders o WHERE NOT EXISTS (SELECT 1 FROM raw.order_items oi WHERE oi.order_id = o.order_id)
UNION ALL
SELECT 'customers without orders', count(*)
FROM raw.customers c WHERE NOT EXISTS (SELECT 1 FROM raw.orders o WHERE o.customer_id = c.customer_id);

-- ---------------------------------------------------------------------
-- Q11. Are customer attributes on orders consistent with the customer master?
-- (Decides SCD type: if attributes never change, SCD2 has nothing to track.)
-- ---------------------------------------------------------------------
SELECT count(*) AS order_rows,
       count(*) FILTER (WHERE o.customer_name    <> c.customer_name)    AS name_differs,
       count(*) FILTER (WHERE o.customer_segment <> c.customer_segment) AS segment_differs,
       count(*) FILTER (WHERE o.customer_city    <> c.customer_city)    AS city_differs,
       count(*) FILTER (WHERE o.customer_country <> c.customer_country) AS country_differs
FROM raw.orders o JOIN raw.customers c USING (customer_id);

-- Geography hierarchy: does each state belong to exactly one country,
-- and does "region" mean the same thing in every country?
SELECT customer_country,
       count(DISTINCT customer_state) AS states,
       count(DISTINCT customer_city)  AS cities,
       string_agg(DISTINCT region, ', ' ORDER BY region) AS regions_used
FROM raw.customers
GROUP BY customer_country ORDER BY customer_country;

-- ---------------------------------------------------------------------
-- Q12. Does catalog price match the price charged on order lines?
-- ---------------------------------------------------------------------
SELECT count(*) AS lines,
       count(*) FILTER (WHERE oi.unit_price::numeric = p.unit_price::numeric) AS price_matches_catalog,
       count(*) FILTER (WHERE abs(oi.product_cost::numeric / oi.quantity::int
                                 - p.product_cost::numeric) < 0.01) AS unit_cost_matches_catalog
FROM raw.order_items oi JOIN raw.products p USING (product_id);

-- ---------------------------------------------------------------------
-- Q13. Delivery: are the delivery status labels consistent with the days?
-- ---------------------------------------------------------------------
SELECT delivery_status,
       count(*) FILTER (WHERE delivery_days::numeric <  estimated_delivery_days::numeric) AS faster_than_estimate,
       count(*) FILTER (WHERE delivery_days::numeric =  estimated_delivery_days::numeric) AS equal_to_estimate,
       count(*) FILTER (WHERE delivery_days::numeric >  estimated_delivery_days::numeric) AS slower_than_estimate,
       count(*) FILTER (WHERE delivery_days IS NULL)                                      AS no_delivery_days
FROM raw.orders
GROUP BY delivery_status ORDER BY delivery_status;
