-- =====================================================================
-- 05_load_dw.sql  -- Load the star schema from staging (idempotent)
--
-- Run inside ONE transaction (psql -1, or src/load.py):
--   1. Unknown members (-1) ............. INSERT ... ON CONFLICT DO NOTHING
--   2. Dimensions (SCD Type 1) .......... INSERT ... ON CONFLICT DO UPDATE,
--                                         only when an attribute really changed
--                                         (surrogate keys stay stable across runs)
--   3. Facts ............................ delete rows no longer in staging, then
--                                         upsert by primary key
-- Running it twice in a row changes nothing (verified by tests).
-- =====================================================================

-- ---------------------------------------------------------------- 1. unknown members
INSERT INTO dw.dim_date (date_key, full_date, day_of_month, day_of_week, day_name, is_weekend, iso_week,
                         month_number, month_name, month_short, month_start_date, year_month,
                         quarter_number, quarter_label, year_quarter, year_number, is_peak_season)
VALUES (-1, DATE '1900-01-01', 0, 0, 'Unknown', FALSE, 0, 0, 'Unknown', 'Unk', DATE '1900-01-01',
        'Unknown', 0, 'Q0', 'Unknown', 1900, FALSE)
ON CONFLICT (date_key) DO NOTHING;

INSERT INTO dw.dim_customer (customer_key, customer_id, customer_name, gender, age, age_band, customer_segment,
                             city, state, country, postal_code, has_recognised_order)
VALUES (-1, 'UNKNOWN', 'Unknown', 'Unknown', NULL, 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown', FALSE)
ON CONFLICT (customer_key) DO NOTHING;

INSERT INTO dw.dim_geography (geography_key, country, country_code, state, country_region, currency_label, location_label)
VALUES (-1, 'Unknown', '--', 'Unknown', 'Unknown', '---', 'Unknown')
ON CONFLICT (geography_key) DO NOTHING;

INSERT INTO dw.dim_product (product_key, product_id, product_name, category, subcategory, brand, supplier, price_band)
VALUES (-1, 'UNKNOWN', 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown')
ON CONFLICT (product_key) DO NOTHING;

INSERT INTO dw.dim_sales_channel  VALUES (-1, 'Unknown', 'Unknown')                 ON CONFLICT DO NOTHING;
INSERT INTO dw.dim_marketing      VALUES (-1, 'Unknown', 'Unknown', 'Unknown', FALSE) ON CONFLICT DO NOTHING;
INSERT INTO dw.dim_payment_method VALUES (-1, 'Unknown', 'Unknown')                 ON CONFLICT DO NOTHING;
INSERT INTO dw.dim_order_status   VALUES (-1, 'Unknown', 'Unknown', FALSE, FALSE, 'Unknown') ON CONFLICT DO NOTHING;
INSERT INTO dw.dim_fulfillment    VALUES (-1, 'Unknown', 'Unknown', 99)             ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------- 2a. dim_date
-- Full calendar years covering every order date (no gaps, so time-intelligence works)
INSERT INTO dw.dim_date
SELECT to_char(d, 'YYYYMMDD')::int                    AS date_key,
       d::date                                        AS full_date,
       extract(day FROM d)::smallint                  AS day_of_month,
       extract(isodow FROM d)::smallint               AS day_of_week,
       trim(to_char(d, 'Day'))                        AS day_name,
       extract(isodow FROM d) IN (6, 7)               AS is_weekend,
       extract(week FROM d)::smallint                 AS iso_week,
       extract(month FROM d)::smallint                AS month_number,
       trim(to_char(d, 'Month'))                      AS month_name,
       to_char(d, 'Mon')                              AS month_short,
       date_trunc('month', d)::date                   AS month_start_date,
       to_char(d, 'YYYY-MM')                          AS year_month,
       extract(quarter FROM d)::smallint              AS quarter_number,
       'Q' || extract(quarter FROM d)                 AS quarter_label,
       to_char(d, 'YYYY') || '-Q' || extract(quarter FROM d) AS year_quarter,
       extract(year FROM d)::smallint                 AS year_number,
       extract(month FROM d) IN (11, 12)              AS is_peak_season
FROM generate_series(
        (SELECT date_trunc('year', min(order_date)) FROM staging.orders),
        (SELECT date_trunc('year', max(order_date)) + INTERVAL '1 year - 1 day' FROM staging.orders),
        INTERVAL '1 day') AS d
ON CONFLICT (date_key) DO NOTHING;

-- ---------------------------------------------------------------- 2b. dim_geography
INSERT INTO dw.dim_geography (country, country_code, state, country_region, currency_label, location_label)
SELECT DISTINCT ON (c.country, c.state)
       c.country,
       CASE c.country WHEN 'USA' THEN 'US' WHEN 'UK' THEN 'GB' WHEN 'Germany' THEN 'DE'
                      WHEN 'Canada' THEN 'CA' WHEN 'Australia' THEN 'AU' WHEN 'India' THEN 'IN'
                      WHEN 'UAE' THEN 'AE' ELSE '--' END,
       c.state,
       c.country_region,
       coalesce(cur.currency_label, '---'),
       c.state || ', ' || c.country
FROM staging.customers c
LEFT JOIN (SELECT DISTINCT cu.country, o.currency_label
           FROM staging.orders o JOIN staging.customers cu USING (customer_id)) cur USING (country)
ORDER BY c.country, c.state
ON CONFLICT (country, state) DO UPDATE
SET country_code = EXCLUDED.country_code, country_region = EXCLUDED.country_region,
    currency_label = EXCLUDED.currency_label, location_label = EXCLUDED.location_label
WHERE (dw.dim_geography.country_code, dw.dim_geography.country_region,
       dw.dim_geography.currency_label, dw.dim_geography.location_label)
      IS DISTINCT FROM
      (EXCLUDED.country_code, EXCLUDED.country_region, EXCLUDED.currency_label, EXCLUDED.location_label);

-- ---------------------------------------------------------------- 2c. dim_customer (SCD1)
INSERT INTO dw.dim_customer (customer_id, customer_name, gender, age, age_band, customer_segment, city, state,
                             country, postal_code, acquisition_cost, first_order_date, cohort_month,
                             has_recognised_order)
SELECT c.customer_id, c.customer_name, c.gender, c.customer_age,
       CASE WHEN c.customer_age < 25 THEN '18-24' WHEN c.customer_age < 35 THEN '25-34'
            WHEN c.customer_age < 45 THEN '35-44' WHEN c.customer_age < 55 THEN '45-54'
            WHEN c.customer_age < 65 THEN '55-64' ELSE '65+' END,
       c.customer_segment, c.city, c.state, c.country, c.postal_code, c.acquisition_cost,
       f.first_order_date,
       date_trunc('month', f.first_order_date)::date,
       f.first_order_date IS NOT NULL
FROM staging.customers c
LEFT JOIN (SELECT customer_id, min(order_date) AS first_order_date
           FROM staging.orders WHERE is_revenue_recognised GROUP BY customer_id) f USING (customer_id)
ON CONFLICT (customer_id) DO UPDATE
SET customer_name = EXCLUDED.customer_name, gender = EXCLUDED.gender, age = EXCLUDED.age,
    age_band = EXCLUDED.age_band, customer_segment = EXCLUDED.customer_segment, city = EXCLUDED.city,
    state = EXCLUDED.state, country = EXCLUDED.country, postal_code = EXCLUDED.postal_code,
    acquisition_cost = EXCLUDED.acquisition_cost, first_order_date = EXCLUDED.first_order_date,
    cohort_month = EXCLUDED.cohort_month, has_recognised_order = EXCLUDED.has_recognised_order,
    dw_updated_at = now()
WHERE (dw.dim_customer.customer_name, dw.dim_customer.gender, dw.dim_customer.age, dw.dim_customer.customer_segment,
       dw.dim_customer.city, dw.dim_customer.state, dw.dim_customer.country, dw.dim_customer.postal_code,
       dw.dim_customer.acquisition_cost, dw.dim_customer.first_order_date, dw.dim_customer.has_recognised_order)
      IS DISTINCT FROM
      (EXCLUDED.customer_name, EXCLUDED.gender, EXCLUDED.age, EXCLUDED.customer_segment, EXCLUDED.city,
       EXCLUDED.state, EXCLUDED.country, EXCLUDED.postal_code, EXCLUDED.acquisition_cost,
       EXCLUDED.first_order_date, EXCLUDED.has_recognised_order);

-- ---------------------------------------------------------------- 2d. dim_product (SCD1)
INSERT INTO dw.dim_product (product_id, product_name, category, subcategory, brand, supplier, list_price,
                            unit_cost, unit_margin, unit_margin_pct, price_band, product_rating)
SELECT product_id, product_name, category, subcategory, brand, supplier, list_price, unit_cost,
       list_price - unit_cost,
       round((list_price - unit_cost) / list_price * 100, 2),
       CASE WHEN list_price < 50 THEN 'Under 50' WHEN list_price < 200 THEN '50-199'
            WHEN list_price < 500 THEN '200-499' ELSE '500+' END,
       product_rating
FROM staging.products
ON CONFLICT (product_id) DO UPDATE
SET product_name = EXCLUDED.product_name, category = EXCLUDED.category, subcategory = EXCLUDED.subcategory,
    brand = EXCLUDED.brand, supplier = EXCLUDED.supplier, list_price = EXCLUDED.list_price,
    unit_cost = EXCLUDED.unit_cost, unit_margin = EXCLUDED.unit_margin,
    unit_margin_pct = EXCLUDED.unit_margin_pct, price_band = EXCLUDED.price_band,
    product_rating = EXCLUDED.product_rating, dw_updated_at = now()
WHERE (dw.dim_product.product_name, dw.dim_product.category, dw.dim_product.subcategory, dw.dim_product.brand,
       dw.dim_product.supplier, dw.dim_product.list_price, dw.dim_product.unit_cost, dw.dim_product.product_rating)
      IS DISTINCT FROM
      (EXCLUDED.product_name, EXCLUDED.category, EXCLUDED.subcategory, EXCLUDED.brand, EXCLUDED.supplier,
       EXCLUDED.list_price, EXCLUDED.unit_cost, EXCLUDED.product_rating);

-- ---------------------------------------------------------------- 2e. small dimensions
INSERT INTO dw.dim_sales_channel (sales_channel, channel_ownership)
SELECT DISTINCT sales_channel,
       CASE WHEN sales_channel IN ('Website', 'Mobile App') THEN 'Owned' ELSE 'Third-party' END
FROM staging.orders
ON CONFLICT (sales_channel) DO UPDATE SET channel_ownership = EXCLUDED.channel_ownership
WHERE dw.dim_sales_channel.channel_ownership IS DISTINCT FROM EXCLUDED.channel_ownership;

INSERT INTO dw.dim_marketing (marketing_channel, campaign_name, acquisition_type, has_campaign)
SELECT DISTINCT marketing_channel,
       coalesce(campaign_name, 'No Campaign'),
       CASE WHEN marketing_channel IN ('Google Ads', 'Facebook Ads')                    THEN 'Paid Search & Ads'
            WHEN marketing_channel IN ('Instagram', 'TikTok', 'YouTube')                THEN 'Social'
            WHEN marketing_channel IN ('Organic Search', 'Direct', 'Email Marketing')   THEN 'Owned & Organic'
            WHEN marketing_channel IN ('Referral', 'Affiliate')                         THEN 'Partner'
            ELSE 'Other' END,
       campaign_name IS NOT NULL
FROM staging.orders
ON CONFLICT (marketing_channel, campaign_name) DO UPDATE
SET acquisition_type = EXCLUDED.acquisition_type, has_campaign = EXCLUDED.has_campaign
WHERE (dw.dim_marketing.acquisition_type, dw.dim_marketing.has_campaign)
      IS DISTINCT FROM (EXCLUDED.acquisition_type, EXCLUDED.has_campaign);

INSERT INTO dw.dim_payment_method (payment_method, payment_type)
SELECT DISTINCT payment_method,
       CASE WHEN payment_method IN ('Credit Card', 'Debit Card')   THEN 'Card'
            WHEN payment_method IN ('PayPal', 'Digital Wallet')    THEN 'Digital Wallet'
            WHEN payment_method = 'Buy Now Pay Later'              THEN 'Deferred'
            WHEN payment_method = 'Cash on Delivery'               THEN 'Cash'
            WHEN payment_method = 'Bank Transfer'                  THEN 'Bank'
            ELSE 'Other' END
FROM staging.orders
ON CONFLICT (payment_method) DO UPDATE SET payment_type = EXCLUDED.payment_type
WHERE dw.dim_payment_method.payment_type IS DISTINCT FROM EXCLUDED.payment_type;

INSERT INTO dw.dim_order_status (order_status, payment_status, is_revenue_recognised, has_status_conflict, status_group)
SELECT DISTINCT order_status, payment_status, is_revenue_recognised, has_status_conflict,
       CASE order_status WHEN 'Completed' THEN 'Recognised' ELSE order_status END
FROM staging.orders
ON CONFLICT (order_status, payment_status) DO UPDATE
SET is_revenue_recognised = EXCLUDED.is_revenue_recognised, has_status_conflict = EXCLUDED.has_status_conflict,
    status_group = EXCLUDED.status_group
WHERE (dw.dim_order_status.is_revenue_recognised, dw.dim_order_status.has_status_conflict, dw.dim_order_status.status_group)
      IS DISTINCT FROM (EXCLUDED.is_revenue_recognised, EXCLUDED.has_status_conflict, EXCLUDED.status_group);

INSERT INTO dw.dim_fulfillment (shipping_method, warehouse_code, shipping_speed_rank)
SELECT DISTINCT shipping_method, warehouse_code,
       CASE shipping_method WHEN 'Same Day' THEN 1 WHEN 'Express' THEN 2
                            WHEN 'Standard' THEN 3 WHEN 'Economy' THEN 4 ELSE 9 END
FROM staging.orders
ON CONFLICT (shipping_method, warehouse_code) DO UPDATE SET shipping_speed_rank = EXCLUDED.shipping_speed_rank
WHERE dw.dim_fulfillment.shipping_speed_rank IS DISTINCT FROM EXCLUDED.shipping_speed_rank;

-- ---------------------------------------------------------------- 3. facts
-- 3a. remove fact rows whose source rows disappeared (lines first: FK to fact_orders)
DELETE FROM dw.fact_sales f
WHERE NOT EXISTS (SELECT 1 FROM staging.order_items s
                  WHERE s.order_id = f.order_id AND s.line_number = f.line_number);
DELETE FROM dw.fact_orders f
WHERE NOT EXISTS (SELECT 1 FROM staging.orders s WHERE s.order_id = f.order_id);

-- 3b. fact_orders: resolve surrogate keys once, derive customer order sequence
CREATE TEMP TABLE tmp_order_keys ON COMMIT DROP AS
WITH seq AS (
    SELECT order_id,
           row_number() OVER (PARTITION BY customer_id ORDER BY order_ts, order_id) AS customer_order_number
    FROM staging.orders
), rec AS (
    SELECT order_id,
           row_number() OVER (PARTITION BY customer_id ORDER BY order_ts, order_id) AS recognised_order_number,
           order_date - lag(order_date) OVER (PARTITION BY customer_id ORDER BY order_ts, order_id)
               AS days_since_prev_recognised_order
    FROM staging.orders
    WHERE is_revenue_recognised
)
SELECT o.order_id,
       coalesce(dd.date_key, -1)            AS order_date_key,
       coalesce(dc.customer_key, -1)        AS customer_key,
       coalesce(dg.geography_key, -1)       AS geography_key,
       coalesce(dsc.sales_channel_key, -1)  AS sales_channel_key,
       coalesce(dm.marketing_key, -1)       AS marketing_key,
       coalesce(dpm.payment_method_key, -1) AS payment_method_key,
       coalesce(dos.order_status_key, -1)   AS order_status_key,
       coalesce(df.fulfillment_key, -1)     AS fulfillment_key,
       seq.customer_order_number,
       rec.recognised_order_number,
       rec.days_since_prev_recognised_order
FROM staging.orders o
JOIN seq USING (order_id)
LEFT JOIN rec USING (order_id)
LEFT JOIN staging.customers sc        ON sc.customer_id = o.customer_id
LEFT JOIN dw.dim_date dd              ON dd.full_date = o.order_date
LEFT JOIN dw.dim_customer dc          ON dc.customer_id = o.customer_id
LEFT JOIN dw.dim_geography dg         ON dg.country = sc.country AND dg.state = sc.state
LEFT JOIN dw.dim_sales_channel dsc    ON dsc.sales_channel = o.sales_channel
LEFT JOIN dw.dim_marketing dm         ON dm.marketing_channel = o.marketing_channel
                                     AND dm.campaign_name = coalesce(o.campaign_name, 'No Campaign')
LEFT JOIN dw.dim_payment_method dpm   ON dpm.payment_method = o.payment_method
LEFT JOIN dw.dim_order_status dos     ON dos.order_status = o.order_status AND dos.payment_status = o.payment_status
LEFT JOIN dw.dim_fulfillment df       ON df.shipping_method = o.shipping_method AND df.warehouse_code = o.warehouse_code;

INSERT INTO dw.fact_orders AS t (
    order_id, order_ts, order_date_key, order_hour, customer_key, geography_key, sales_channel_key, marketing_key,
    payment_method_key, order_status_key, fulfillment_key, coupon_code, has_coupon, line_count, quantity,
    gross_sales, discount_amount, merchandise_sales, tax_amount, shipping_cost, net_sales, product_cost, profit,
    loyalty_points_earned, loyalty_points_redeemed, delivery_days, estimated_delivery_days, delivery_delay_days,
    delivery_status, is_delivered_late, customer_rating, review_sentiment, return_reason,
    customer_order_number, recognised_order_number, days_since_prev_recognised_order, is_header_reconciled)
SELECT o.order_id, o.order_ts, k.order_date_key, extract(hour FROM o.order_ts)::smallint,
       k.customer_key, k.geography_key, k.sales_channel_key, k.marketing_key, k.payment_method_key,
       k.order_status_key, k.fulfillment_key,
       o.coupon_code, o.coupon_code IS NOT NULL, o.line_count, o.quantity,
       o.gross_sales, o.discount_amount, o.gross_sales - o.discount_amount, o.tax_amount, o.shipping_cost,
       o.net_sales, o.product_cost, o.profit,
       o.loyalty_points_earned, o.loyalty_points_redeemed,
       o.delivery_days, o.estimated_delivery_days, o.delivery_days - o.estimated_delivery_days,
       o.delivery_status, CASE WHEN o.delivery_status IS NOT NULL THEN o.delivery_status = 'Delayed' END,
       o.customer_rating, o.review_sentiment, o.return_reason,
       k.customer_order_number, k.recognised_order_number, k.days_since_prev_recognised_order,
       o.is_header_reconciled
FROM staging.orders o
JOIN tmp_order_keys k USING (order_id)
ON CONFLICT (order_id) DO UPDATE SET
    order_ts = EXCLUDED.order_ts, order_date_key = EXCLUDED.order_date_key, order_hour = EXCLUDED.order_hour,
    customer_key = EXCLUDED.customer_key, geography_key = EXCLUDED.geography_key,
    sales_channel_key = EXCLUDED.sales_channel_key, marketing_key = EXCLUDED.marketing_key,
    payment_method_key = EXCLUDED.payment_method_key, order_status_key = EXCLUDED.order_status_key,
    fulfillment_key = EXCLUDED.fulfillment_key, coupon_code = EXCLUDED.coupon_code,
    has_coupon = EXCLUDED.has_coupon, line_count = EXCLUDED.line_count, quantity = EXCLUDED.quantity,
    gross_sales = EXCLUDED.gross_sales, discount_amount = EXCLUDED.discount_amount,
    merchandise_sales = EXCLUDED.merchandise_sales, tax_amount = EXCLUDED.tax_amount,
    shipping_cost = EXCLUDED.shipping_cost, net_sales = EXCLUDED.net_sales,
    product_cost = EXCLUDED.product_cost, profit = EXCLUDED.profit,
    loyalty_points_earned = EXCLUDED.loyalty_points_earned, loyalty_points_redeemed = EXCLUDED.loyalty_points_redeemed,
    delivery_days = EXCLUDED.delivery_days, estimated_delivery_days = EXCLUDED.estimated_delivery_days,
    delivery_delay_days = EXCLUDED.delivery_delay_days, delivery_status = EXCLUDED.delivery_status,
    is_delivered_late = EXCLUDED.is_delivered_late, customer_rating = EXCLUDED.customer_rating,
    review_sentiment = EXCLUDED.review_sentiment, return_reason = EXCLUDED.return_reason,
    customer_order_number = EXCLUDED.customer_order_number,
    recognised_order_number = EXCLUDED.recognised_order_number,
    days_since_prev_recognised_order = EXCLUDED.days_since_prev_recognised_order,
    is_header_reconciled = EXCLUDED.is_header_reconciled, dw_loaded_at = now()
WHERE (t.order_ts, t.order_date_key, t.customer_key, t.geography_key, t.sales_channel_key, t.marketing_key,
       t.payment_method_key, t.order_status_key, t.fulfillment_key, t.coupon_code, t.line_count, t.quantity,
       t.gross_sales, t.discount_amount, t.tax_amount, t.shipping_cost, t.net_sales, t.product_cost, t.profit,
       t.loyalty_points_earned, t.loyalty_points_redeemed, t.delivery_days, t.estimated_delivery_days,
       t.delivery_status, t.customer_rating, t.review_sentiment, t.return_reason, t.customer_order_number,
       t.recognised_order_number, t.days_since_prev_recognised_order, t.is_header_reconciled)
      IS DISTINCT FROM
      (EXCLUDED.order_ts, EXCLUDED.order_date_key, EXCLUDED.customer_key, EXCLUDED.geography_key,
       EXCLUDED.sales_channel_key, EXCLUDED.marketing_key, EXCLUDED.payment_method_key, EXCLUDED.order_status_key,
       EXCLUDED.fulfillment_key, EXCLUDED.coupon_code, EXCLUDED.line_count, EXCLUDED.quantity,
       EXCLUDED.gross_sales, EXCLUDED.discount_amount, EXCLUDED.tax_amount, EXCLUDED.shipping_cost,
       EXCLUDED.net_sales, EXCLUDED.product_cost, EXCLUDED.profit, EXCLUDED.loyalty_points_earned,
       EXCLUDED.loyalty_points_redeemed, EXCLUDED.delivery_days, EXCLUDED.estimated_delivery_days,
       EXCLUDED.delivery_status, EXCLUDED.customer_rating, EXCLUDED.review_sentiment, EXCLUDED.return_reason,
       EXCLUDED.customer_order_number, EXCLUDED.recognised_order_number,
       EXCLUDED.days_since_prev_recognised_order, EXCLUDED.is_header_reconciled);

-- 3c. fact_sales: order-level keys are inherited from fact_orders (one lookup,
--     so a line can never disagree with its order); product resolved here
INSERT INTO dw.fact_sales AS t (
    order_id, line_number, order_date_key, customer_key, product_key, geography_key, sales_channel_key,
    marketing_key, payment_method_key, order_status_key, fulfillment_key, quantity, unit_price, discount_rate,
    gross_sales, discount_amount, merchandise_sales, tax_amount, shipping_cost, net_sales, product_cost,
    profit, is_allocated)
SELECT i.order_id, i.line_number, fo.order_date_key, fo.customer_key, coalesce(dp.product_key, -1),
       fo.geography_key, fo.sales_channel_key, fo.marketing_key, fo.payment_method_key, fo.order_status_key,
       fo.fulfillment_key, i.quantity, i.unit_price, i.discount_rate,
       i.gross_sales, i.discount_amount, i.gross_sales - i.discount_amount, i.tax_amount, i.shipping_cost,
       i.net_sales, i.product_cost, i.profit, i.is_allocated
FROM staging.order_items i
JOIN dw.fact_orders fo USING (order_id)
LEFT JOIN dw.dim_product dp ON dp.product_id = i.product_id
ON CONFLICT (order_id, line_number) DO UPDATE SET
    order_date_key = EXCLUDED.order_date_key, customer_key = EXCLUDED.customer_key,
    product_key = EXCLUDED.product_key, geography_key = EXCLUDED.geography_key,
    sales_channel_key = EXCLUDED.sales_channel_key, marketing_key = EXCLUDED.marketing_key,
    payment_method_key = EXCLUDED.payment_method_key, order_status_key = EXCLUDED.order_status_key,
    fulfillment_key = EXCLUDED.fulfillment_key, quantity = EXCLUDED.quantity, unit_price = EXCLUDED.unit_price,
    discount_rate = EXCLUDED.discount_rate, gross_sales = EXCLUDED.gross_sales,
    discount_amount = EXCLUDED.discount_amount, merchandise_sales = EXCLUDED.merchandise_sales,
    tax_amount = EXCLUDED.tax_amount, shipping_cost = EXCLUDED.shipping_cost, net_sales = EXCLUDED.net_sales,
    product_cost = EXCLUDED.product_cost, profit = EXCLUDED.profit, is_allocated = EXCLUDED.is_allocated,
    dw_loaded_at = now()
WHERE (t.order_date_key, t.customer_key, t.product_key, t.geography_key, t.sales_channel_key, t.marketing_key,
       t.payment_method_key, t.order_status_key, t.fulfillment_key, t.quantity, t.unit_price, t.discount_rate,
       t.gross_sales, t.discount_amount, t.tax_amount, t.shipping_cost, t.net_sales, t.product_cost, t.profit,
       t.is_allocated)
      IS DISTINCT FROM
      (EXCLUDED.order_date_key, EXCLUDED.customer_key, EXCLUDED.product_key, EXCLUDED.geography_key,
       EXCLUDED.sales_channel_key, EXCLUDED.marketing_key, EXCLUDED.payment_method_key, EXCLUDED.order_status_key,
       EXCLUDED.fulfillment_key, EXCLUDED.quantity, EXCLUDED.unit_price, EXCLUDED.discount_rate,
       EXCLUDED.gross_sales, EXCLUDED.discount_amount, EXCLUDED.tax_amount, EXCLUDED.shipping_cost,
       EXCLUDED.net_sales, EXCLUDED.product_cost, EXCLUDED.profit, EXCLUDED.is_allocated);

ANALYZE dw.fact_orders;
ANALYZE dw.fact_sales;
