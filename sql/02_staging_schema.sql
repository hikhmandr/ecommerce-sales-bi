-- =====================================================================
-- 02_staging_schema.sql
-- Staging layer: typed, cleaned, one row per business key.
-- Written by src/clean.py (full refresh inside one transaction).
-- Constraints here are the first quality gate: a load that breaks a key,
-- a CHECK or a foreign key fails and rolls back, leaving the old data intact.
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS staging;

-- Rows that failed a cleaning rule (kept for review, never silently dropped)
CREATE TABLE IF NOT EXISTS audit.rejected_records (
    reject_id     BIGSERIAL PRIMARY KEY,
    run_id        BIGINT      NOT NULL REFERENCES audit.etl_run_log(run_id),
    source_table  TEXT        NOT NULL,
    business_key  TEXT,
    rule_id       TEXT        NOT NULL,
    reason        TEXT        NOT NULL,
    record        JSONB       NOT NULL,
    rejected_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Result of every data-quality rule on every run (written by src/validate.py)
CREATE TABLE IF NOT EXISTS audit.dq_results (
    result_id     BIGSERIAL PRIMARY KEY,
    run_id        BIGINT      NOT NULL REFERENCES audit.etl_run_log(run_id),
    rule_id       TEXT        NOT NULL,
    layer         TEXT        NOT NULL,
    severity      TEXT        NOT NULL CHECK (severity IN ('ERROR', 'WARN', 'INFO')),
    description   TEXT        NOT NULL,
    violations    BIGINT      NOT NULL,
    passed        BOOLEAN     NOT NULL,
    checked_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

DROP TABLE IF EXISTS staging.order_items;
DROP TABLE IF EXISTS staging.orders;
DROP TABLE IF EXISTS staging.customers;
DROP TABLE IF EXISTS staging.products;

CREATE TABLE staging.customers (
    customer_id              TEXT          PRIMARY KEY,
    customer_name            TEXT          NOT NULL,
    customer_age             SMALLINT      NOT NULL CHECK (customer_age BETWEEN 18 AND 100),
    gender                   TEXT          NOT NULL,
    customer_segment         TEXT          NOT NULL,
    city                     TEXT          NOT NULL,
    state                    TEXT          NOT NULL,
    country                  TEXT          NOT NULL,
    country_region           TEXT          NOT NULL,   -- region label is only meaningful within a country
    postal_code              TEXT          NOT NULL,   -- TEXT keeps leading zeros
    acquisition_cost         NUMERIC(10,2) NOT NULL CHECK (acquisition_cost >= 0)
);

CREATE TABLE staging.products (
    product_id               TEXT          PRIMARY KEY,
    product_name             TEXT          NOT NULL,
    category                 TEXT          NOT NULL,
    subcategory              TEXT          NOT NULL,
    brand                    TEXT          NOT NULL,
    supplier                 TEXT          NOT NULL,
    list_price               NUMERIC(12,2) NOT NULL CHECK (list_price > 0),
    unit_cost                NUMERIC(12,2) NOT NULL CHECK (unit_cost >= 0),
    product_rating           NUMERIC(3,1)  CHECK (product_rating BETWEEN 0 AND 5)
);

CREATE TABLE staging.orders (
    order_id                 TEXT          PRIMARY KEY,
    order_ts                 TIMESTAMP     NOT NULL,
    order_date               DATE          NOT NULL,
    customer_id              TEXT          NOT NULL REFERENCES staging.customers(customer_id),
    order_status             TEXT          NOT NULL CHECK (order_status IN ('Completed','Returned','Cancelled','Pending')),
    payment_status           TEXT          NOT NULL CHECK (payment_status IN ('Paid','Pending','Failed','Refunded')),
    sales_channel            TEXT          NOT NULL,
    payment_method           TEXT          NOT NULL,
    currency_label           CHAR(3)       NOT NULL,   -- descriptive only; amounts are one reporting currency (DQ-03)
    shipping_method          TEXT          NOT NULL,
    warehouse_code           TEXT          NOT NULL,
    marketing_channel        TEXT          NOT NULL,
    campaign_name            TEXT,                     -- NULL = no campaign attributed
    coupon_code              TEXT,                     -- NULL = no coupon
    delivery_days            SMALLINT      CHECK (delivery_days >= 0),
    estimated_delivery_days  SMALLINT      CHECK (estimated_delivery_days >= 0),
    delivery_status_source   TEXT          NOT NULL,   -- label as delivered by the source
    delivery_status          TEXT          CHECK (delivery_status IN ('Early','On Time','Delayed')),  -- derived from days (DQ-07)
    return_reason            TEXT,
    customer_rating          NUMERIC(2,1)  CHECK (customer_rating BETWEEN 1 AND 5),
    review_sentiment         TEXT,
    customer_review          TEXT,
    loyalty_points_earned    INTEGER       NOT NULL CHECK (loyalty_points_earned >= 0),
    loyalty_points_redeemed  INTEGER       NOT NULL CHECK (loyalty_points_redeemed >= 0),
    quantity                 INTEGER       NOT NULL CHECK (quantity > 0),
    gross_sales              NUMERIC(12,2) NOT NULL CHECK (gross_sales >= 0),
    discount_amount          NUMERIC(12,2) NOT NULL CHECK (discount_amount >= 0),
    tax_amount               NUMERIC(12,2) NOT NULL CHECK (tax_amount >= 0),
    shipping_cost            NUMERIC(12,2) NOT NULL CHECK (shipping_cost >= 0),
    net_sales                NUMERIC(12,2) NOT NULL CHECK (net_sales >= 0),
    product_cost             NUMERIC(12,2) NOT NULL CHECK (product_cost >= 0),
    profit                   NUMERIC(12,2) NOT NULL,   -- source definition: net - shipping - cost
    line_count               SMALLINT      NOT NULL CHECK (line_count > 0),
    source_line_net_sales    NUMERIC(14,2) NOT NULL,   -- sum of source line net_sales, for audit
    is_header_reconciled     BOOLEAN       NOT NULL,   -- DQ-01: header = sum of lines (±0.05)
    is_revenue_recognised    BOOLEAN       NOT NULL,   -- business rule: Completed orders only
    has_status_conflict      BOOLEAN       NOT NULL    -- DQ-05: Pending order with Paid payment
);
CREATE INDEX ix_stg_orders_customer ON staging.orders (customer_id);
CREATE INDEX ix_stg_orders_date     ON staging.orders (order_date);

CREATE TABLE staging.order_items (
    order_id                 TEXT          NOT NULL REFERENCES staging.orders(order_id),
    line_number              SMALLINT      NOT NULL CHECK (line_number > 0),
    product_id               TEXT          NOT NULL REFERENCES staging.products(product_id),
    quantity                 INTEGER       NOT NULL CHECK (quantity > 0),
    unit_price               NUMERIC(12,2) NOT NULL CHECK (unit_price > 0),
    discount_rate            NUMERIC(7,6)  NOT NULL CHECK (discount_rate BETWEEN 0 AND 1),
    -- Values exactly as the source line states them (audit trail)
    source_gross_sales       NUMERIC(12,2) NOT NULL,
    source_discount_amount   NUMERIC(12,2) NOT NULL,
    source_tax_amount        NUMERIC(12,2) NOT NULL,
    source_shipping_cost     NUMERIC(12,2) NOT NULL,
    source_net_sales         NUMERIC(12,2) NOT NULL,
    source_product_cost      NUMERIC(12,2) NOT NULL,
    source_profit            NUMERIC(12,2) NOT NULL,
    -- Header amounts allocated to lines, in whole cents (largest remainder), so per
    -- order every column sums EXACTLY to the header:
    --   reconciled orders   -> lines keep their source values (unchanged)
    --   unreconciled orders -> every component split by the line's share of source
    --                          net sales (one factor per line keeps it consistent)
    -- Net and profit are derived per line with the source formulas.
    allocation_weight        NUMERIC(9,8)  NOT NULL CHECK (allocation_weight BETWEEN 0 AND 1),  -- line share of source net (informational)
    gross_sales              NUMERIC(12,2) NOT NULL,
    discount_amount          NUMERIC(12,2) NOT NULL,
    tax_amount               NUMERIC(12,2) NOT NULL,
    shipping_cost            NUMERIC(12,2) NOT NULL,
    net_sales                NUMERIC(12,2) NOT NULL,
    product_cost             NUMERIC(12,2) NOT NULL,
    profit                   NUMERIC(12,2) NOT NULL,
    is_allocated             BOOLEAN       NOT NULL,   -- TRUE when the order failed header/line reconciliation
    PRIMARY KEY (order_id, line_number)
);
CREATE INDEX ix_stg_items_product ON staging.order_items (product_id);
