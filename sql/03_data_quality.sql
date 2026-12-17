-- =====================================================================
-- 03_data_quality.sql  -- Data-quality rule catalogue (staging layer)
--
-- Each rule is one query that returns a single number: `violations`.
-- src/validate.py parses the annotations below, runs every rule, stores the
-- result in audit.dq_results and fails the pipeline if an ERROR rule breaks.
--
--   @rule        unique id
--   @severity    ERROR (stops the pipeline) | WARN (known issue, monitored) | INFO
--   @threshold   max violations allowed (default 0). For known source issues
--                the threshold is the count measured in Phase 2, so the rule
--                still catches the problem getting WORSE.
--   @description what the rule protects
--
-- layer: staging
-- The file also runs as plain SQL:  psql -f sql/03_data_quality.sql
-- =====================================================================

-- ---------------------------------------------------------------- completeness / volume
-- @rule STG_VOL_01
-- @severity ERROR
-- @description Every raw order is either in staging or in the rejected-records table (latest clean run)
SELECT abs((SELECT count(*) FROM raw.orders)
         - (SELECT count(*) FROM staging.orders)
         - (SELECT count(*) FROM audit.rejected_records r
            WHERE r.source_table = 'raw.orders'
              AND r.run_id = (SELECT max(run_id) FROM audit.etl_run_log
                              WHERE pipeline_step = 'clean' AND status = 'SUCCESS'))) AS violations;

-- @rule STG_VOL_02
-- @severity ERROR
-- @description Every raw order line is either in staging or in the rejected-records table (latest clean run)
SELECT abs((SELECT count(*) FROM raw.order_items)
         - (SELECT count(*) FROM staging.order_items)
         - (SELECT count(*) FROM audit.rejected_records r
            WHERE r.source_table = 'raw.order_items'
              AND r.run_id = (SELECT max(run_id) FROM audit.etl_run_log
                              WHERE pipeline_step = 'clean' AND status = 'SUCCESS'))) AS violations;

-- @rule STG_VOL_04
-- @severity ERROR
-- @description Rejected rows stay at or below 1% of each raw table (latest clean run): a sudden spike means a broken source, not bad rows
WITH latest AS (SELECT max(run_id) AS run_id FROM audit.etl_run_log
                WHERE pipeline_step = 'clean' AND status = 'SUCCESS'),
raw_counts AS (
    SELECT 'raw.orders' AS t, count(*) AS n FROM raw.orders
    UNION ALL SELECT 'raw.order_items', count(*) FROM raw.order_items
    UNION ALL SELECT 'raw.customers',   count(*) FROM raw.customers
    UNION ALL SELECT 'raw.products',    count(*) FROM raw.products
), rejected AS (
    SELECT r.source_table AS t, count(*) AS n
    FROM audit.rejected_records r, latest l
    WHERE r.run_id = l.run_id
    GROUP BY r.source_table
)
SELECT coalesce(sum(greatest(0, coalesce(j.n, 0) - floor(0.01 * c.n))), 0)::bigint AS violations
FROM raw_counts c
LEFT JOIN rejected j USING (t);

-- @rule STG_VOL_03
-- @severity ERROR
-- @description Every order in staging has at least one line
SELECT count(*) AS violations
FROM staging.orders o
WHERE NOT EXISTS (SELECT 1 FROM staging.order_items i WHERE i.order_id = o.order_id);

-- ---------------------------------------------------------------- reconciliation
-- @rule STG_REC_01
-- @severity ERROR
-- @description Staging net sales equals raw net sales for all orders that were not rejected
SELECT CASE WHEN (SELECT sum(net_sales) FROM staging.orders)
               = (SELECT round(sum(o.net_sales::numeric), 2) FROM raw.orders o
                  WHERE o.order_id IN (SELECT order_id FROM staging.orders))
            THEN 0 ELSE 1 END AS violations;

-- @rule STG_REC_02
-- @severity ERROR
-- @description Allocated line amounts sum EXACTLY to the order header (all 7 money columns incl. profit), for every order
WITH lines AS (
    SELECT order_id,
           sum(gross_sales) AS gross_sales, sum(discount_amount) AS discount_amount,
           sum(tax_amount)  AS tax_amount,  sum(shipping_cost)   AS shipping_cost,
           sum(net_sales)   AS net_sales,   sum(product_cost)    AS product_cost,
           sum(profit)      AS profit
    FROM staging.order_items GROUP BY order_id
)
SELECT count(*) AS violations
FROM staging.orders o JOIN lines l USING (order_id)
WHERE (o.gross_sales, o.discount_amount, o.tax_amount, o.shipping_cost, o.net_sales, o.product_cost, o.profit)
   IS DISTINCT FROM (l.gross_sales, l.discount_amount, l.tax_amount, l.shipping_cost, l.net_sales, l.product_cost, l.profit);

-- @rule STG_REC_03
-- @severity ERROR
-- @description Header net sales reproduce the publisher's Total Revenue to the cent (only valid while nothing is rejected)
SELECT CASE WHEN (SELECT sum(net_sales) FROM staging.orders)
               = (SELECT replace(replace(total_revenue, '$', ''), ',', '')::numeric FROM raw.publisher_statistics)
            THEN 0 ELSE 1 END AS violations;

-- @rule STG_REC_04
-- @severity ERROR
-- @description On reconciled orders, allocation must not change ANY money column of any line (allocated = source, exact)
SELECT count(*) AS violations
FROM staging.order_items
WHERE NOT is_allocated
  AND (gross_sales, discount_amount, tax_amount, shipping_cost, net_sales, product_cost, profit)
      IS DISTINCT FROM
      (source_gross_sales, source_discount_amount, source_tax_amount, source_shipping_cost,
       source_net_sales, source_product_cost, source_profit);

-- @rule STG_REC_05
-- @severity ERROR
-- @description Allocation weights of each order sum to 1
SELECT count(*) AS violations FROM (
    SELECT order_id FROM staging.order_items
    GROUP BY order_id HAVING abs(sum(allocation_weight) - 1) > 0.000001) x;

-- ---------------------------------------------------------------- business rules
-- @rule STG_RULE_01
-- @severity ERROR
-- @description Header formula: net = gross - discount + tax + shipping (±0.02)
SELECT count(*) AS violations FROM staging.orders
WHERE abs(gross_sales - discount_amount + tax_amount + shipping_cost - net_sales) > 0.02;

-- @rule STG_RULE_02
-- @severity ERROR
-- @description Line profit = net - shipping - product cost (exact, derived after allocation)
SELECT count(*) AS violations FROM staging.order_items
WHERE profit <> net_sales - shipping_cost - product_cost;

-- @rule STG_RULE_03
-- @severity ERROR
-- @description Revenue is recognised for Completed orders and only for them
SELECT count(*) AS violations FROM staging.orders
WHERE is_revenue_recognised <> (order_status = 'Completed');

-- @rule STG_RULE_04
-- @severity ERROR
-- @description Completed orders have delivery days, derived delivery status and a rating; other orders have none
SELECT count(*) AS violations FROM staging.orders
WHERE (order_status = 'Completed') <> (delivery_days IS NOT NULL AND delivery_status IS NOT NULL
                                       AND customer_rating IS NOT NULL);

-- @rule STG_RULE_05
-- @severity ERROR
-- @description A return reason exists exactly when the order is Returned
SELECT count(*) AS violations FROM staging.orders
WHERE (order_status = 'Returned') <> (return_reason IS NOT NULL);

-- @rule STG_RULE_06
-- @severity ERROR
-- @description Line price equals the catalog list price
SELECT count(*) AS violations
FROM staging.order_items i JOIN staging.products p USING (product_id)
WHERE i.unit_price <> p.list_price;

-- @rule STG_RULE_07
-- @severity ERROR
-- @description No order date after the dataset's documented end (2025-12-31) or before its start
SELECT count(*) AS violations FROM staging.orders
WHERE order_date NOT BETWEEN DATE '2021-01-01' AND DATE '2025-12-31';

-- @rule STG_RULE_08
-- @severity ERROR
-- @description Every line satisfies net = gross - discount + tax + shipping exactly (derived after allocation)
SELECT count(*) AS violations FROM staging.order_items
WHERE net_sales <> gross_sales - discount_amount + tax_amount + shipping_cost;

-- @rule STG_RULE_09
-- @severity ERROR
-- @description No allocated line is economically impossible (negative amounts, discount above gross)
SELECT count(*) AS violations FROM staging.order_items
WHERE least(gross_sales, discount_amount, tax_amount, shipping_cost, net_sales, product_cost) < 0
   OR discount_amount > gross_sales;

-- ---------------------------------------------------------------- known source issues (monitored)
-- @rule DQ_01_UNRECONCILED_ORDERS
-- @severity WARN
-- @threshold 11226
-- @description Orders whose source lines do not sum to the header (handled by proportional allocation)
SELECT count(*) AS violations FROM staging.orders WHERE NOT is_header_reconciled;

-- @rule DQ_04_RETURNED_NOT_DELIVERED
-- @severity WARN
-- @threshold 9462
-- @description Returned orders whose source delivery status says Cancelled (delivery fields unusable for returns)
SELECT count(*) AS violations FROM staging.orders
WHERE order_status = 'Returned' AND delivery_status_source = 'Cancelled';

-- @rule DQ_05_PENDING_BUT_PAID
-- @severity WARN
-- @threshold 1997
-- @description Pending orders with payment status Paid (flagged; not recognised revenue)
SELECT count(*) AS violations FROM staging.orders WHERE has_status_conflict;

-- @rule DQ_06_REPEATED_PRODUCT_LINES
-- @severity WARN
-- @threshold 87
-- @description Same product on two lines of one order (kept as separate lines)
SELECT count(*) AS violations FROM (
    SELECT order_id, product_id FROM staging.order_items
    GROUP BY order_id, product_id HAVING count(*) > 1) x;

-- @rule DQ_07_DELIVERY_LABEL_MISMATCH
-- @severity WARN
-- @threshold 511
-- @description Source delivery label disagrees with the label derived from days (derived label is used)
SELECT count(*) AS violations FROM staging.orders
WHERE delivery_status IS NOT NULL AND delivery_status <> delivery_status_source;

-- @rule INFO_CUSTOMERS_WITHOUT_ORDERS
-- @severity INFO
-- @threshold 89
-- @description Customers in the master with no orders (kept: needed for active/inactive counts)
SELECT count(*) AS violations FROM staging.customers c
WHERE NOT EXISTS (SELECT 1 FROM staging.orders o WHERE o.customer_id = c.customer_id);
