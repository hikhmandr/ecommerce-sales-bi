-- =====================================================================
-- 08_analytical_queries.sql  -- Business analysis on the warehouse
--
-- Each query answers one business question from docs/business_requirements.md.
-- Annotations (read by src/run_analysis.py, which runs every query and writes
-- docs/sql_analysis.md with the real output):
--   @query     id and title
--   @question  the business question (Q1..Q7 in the requirements)
--   @logic     how the SQL answers it
--   @decision  what decision the result supports
--   @finding   what the real output shows (written after running the query)
--
-- Every query is plain SQL and also runs on its own in psql.
-- Revenue = recognised (Completed) orders; ratios are ratios of sums.
-- =====================================================================

-- @query Q01 Headline KPIs and revenue bridge
-- @question Q1: What did the business sell, and how does recognised revenue relate to all orders placed?
-- @logic Group every order by status group; recognised revenue is the Completed share. Ratios use the KPI definitions.
-- @decision Agrees the headline numbers every dashboard card must match, and shows how much value is lost to returns, cancellations and pending payment.
-- @finding Customers placed $177.13M of orders; $144.20M (81.4%) is recognised revenue. Returns remove $13.17M (7.4% of value), cancellations $11.36M (6.4%) and pending orders $8.41M (4.7%, which may still convert). Returned orders have a 9.6% higher AOV than recognised orders ($1,392 vs $1,270), so returns hit bigger baskets. Returns plus cancellations ($24.53M) equal 86% of a full year of 2025 revenue: they are the largest lever visible in this data.
SELECT s.status_group,
       count(*)                                                AS orders,
       sum(f.net_sales)                                        AS net_sales,
       round(sum(f.net_sales) / sum(sum(f.net_sales)) OVER (), 4) AS share_of_value,
       round(sum(f.net_sales) / count(*), 2)                   AS aov
FROM dw.fact_orders f
JOIN dw.dim_order_status s ON s.order_status_key = f.order_status_key
GROUP BY s.status_group
ORDER BY net_sales DESC;

-- @query Q02 Yearly trend and year-over-year growth
-- @question Q1: Is the business growing?
-- @logic Yearly recognised KPIs from mart.v_yearly_kpis; YoY with LAG over years.
-- @decision Sets the baseline for targets: is the plan "grow" or "defend"?
-- @finding Revenue is flat: $28.6M-$29.3M every year, with YoY growth between -2.0% and +0.7%. AOV ($1,260-$1,283) and margin (41.3%-41.6%) are flat too. New customers fall every year (14,913 in 2021 to 399 in 2025) because the dataset has a fixed base of 25,000 customers; in 2025, 97.3% of active customers were returning. Growth here can only come from more orders per customer, larger baskets, or fewer returns and cancellations, not from acquisition.
SELECT order_year, net_sales, gross_profit, profit_margin, orders, aov,
       active_customers, new_customers, returning_customers, net_sales_yoy
FROM mart.v_yearly_kpis
ORDER BY order_year;

-- @query Q03 Month-over-month and year-over-year growth (2025)
-- @question Q1: How did each month of the latest year perform against the month before and the same month last year?
-- @logic mart.v_monthly_kpis is built on a gap-free month spine, so LAG(1) is the previous month and LAG(12) the same month last year.
-- @decision Separates real changes (YoY) from seasonal swings (MoM) before anyone reacts to a monthly number.
-- @finding Month-over-month swings are large and seasonal (January -46.0% after December; November +56.1% after October), while YoY stays between -5.7% (May) and +9.6% (August). Full-year 2025 is -0.4% vs 2024. Monthly reviews should read YoY or YTD, not MoM.
SELECT year_month, net_sales, orders, aov, net_sales_mom, net_sales_yoy, net_sales_ytd
FROM mart.v_monthly_kpis
WHERE year_number = 2025
ORDER BY month_start_date;

-- @query Q04 Seasonality: share of annual sales by month
-- @question Q1: Which months carry the year?
-- @logic Each month's share of its year's recognised sales, averaged over 2021-2025, with the min and max share to show how stable the pattern is.
-- @decision Stock, staffing and campaign calendars.
-- @finding November (12.3%) and December (13.1%) together carry 25.4% of annual sales, about 1.5x an average month, and the pattern repeats every year (each month's share moves within about 1.5 percentage points across years). February is the weakest month (5.7%, 0.68x average). August varies most (7.8%-9.2%).
WITH m AS (
    SELECT year_number, month_number, month_short, net_sales,
           net_sales / sum(net_sales) OVER (PARTITION BY year_number) AS share_of_year
    FROM mart.v_monthly_kpis k
    JOIN (SELECT DISTINCT month_number, month_short FROM dw.dim_date WHERE date_key > 0) d USING (month_number)
)
SELECT month_number, month_short,
       round(avg(share_of_year), 4)        AS avg_share_of_year,
       round(min(share_of_year), 4)        AS min_share,
       round(max(share_of_year), 4)        AS max_share,
       round(avg(net_sales), 2)            AS avg_net_sales,
       round(avg(share_of_year) * 12, 2)   AS index_vs_avg_month
FROM m
GROUP BY month_number, month_short
ORDER BY month_number;

-- @query Q05 Sales channel performance
-- @question Q2: Which sales channels bring revenue and profit?
-- @logic Recognised sales, profit, AOV and share per sales channel, plus 2025-vs-2024 growth.
-- @decision Channel investment and platform priorities.
-- @finding Mobile App (40.0%) and Website (34.9%) carry three quarters of revenue. AOV ($1,261-$1,282) and margin (41.3%-41.6%) are almost identical across channels, so channels differ in volume, not in order quality. Marketplace is the only channel that shrank clearly in 2025 (-7.0% YoY); Social Media grew 3.5%.
WITH c AS (
    SELECT sc.sales_channel,
           sum(o.net_sales) AS net_sales, sum(o.profit) AS gross_profit, count(*) AS orders,
           sum(o.net_sales) FILTER (WHERE o.order_year = 2024) AS ns_2024,
           sum(o.net_sales) FILTER (WHERE o.order_year = 2025) AS ns_2025
    FROM mart.v_recognised_orders o
    JOIN dw.dim_sales_channel sc ON sc.sales_channel_key = o.sales_channel_key
    GROUP BY sc.sales_channel
)
SELECT sales_channel, net_sales,
       round(net_sales / sum(net_sales) OVER (), 4)  AS sales_share,
       orders,
       round(net_sales / orders, 2)                  AS aov,
       round(gross_profit / net_sales, 4)            AS profit_margin,
       round(ns_2025 / ns_2024 - 1, 4)               AS yoy_2025
FROM c
ORDER BY net_sales DESC;

-- @query Q06 Marketing channels and campaigns
-- @question Q2: Which marketing channels and campaigns bring revenue and profit?
-- @logic Recognised sales by marketing channel (with its analyst-defined acquisition type), share of orders that came with a campaign, and margin.
-- @decision Marketing budget allocation between paid, social, owned and partner channels.
-- @finding Organic Search is the largest marketing channel (20.2% of sales), followed by Google Ads (15.1%) and Direct (14.7%). AOV and margin barely differ by channel (margin 41.2%-41.7%), and about 40% of orders in every channel carry a campaign tag. The data has no marketing spend, so return on ad spend cannot be calculated; this table ranks channels by volume only.
SELECT m.acquisition_type, m.marketing_channel,
       sum(o.net_sales)                                        AS net_sales,
       round(sum(o.net_sales) / sum(sum(o.net_sales)) OVER (), 4) AS sales_share,
       count(*)                                                AS orders,
       round(sum(o.net_sales) / count(*), 2)                   AS aov,
       round(sum(o.profit) / sum(o.net_sales), 4)              AS profit_margin,
       round(avg(m.has_campaign::int), 4)                      AS campaign_order_share
FROM mart.v_recognised_orders o
JOIN dw.dim_marketing m ON m.marketing_key = o.marketing_key
GROUP BY m.acquisition_type, m.marketing_channel
ORDER BY net_sales DESC;

-- @query Q07 Campaign comparison (per order, not totals)
-- @question Q2: Do campaign orders perform differently from non-campaign orders?
-- @logic Compare AOV, discount rate and margin per campaign name (including "no campaign"). Totals mostly reflect how many orders a campaign ran on, so the comparison uses per-order and ratio measures.
-- @decision Whether campaigns buy margin-positive revenue or just discount it away.
-- @finding 60% of recognised orders have no campaign. Campaign AOV ranges from $1,181 (Weekly_Newsletter) to $1,311 (Affiliate_Partner) and margin from 40.6% (FB_Dynamic) to 41.8% (Google_Display), within a few percent of non-campaign orders ($1,274, 41.4%). With 1,100-2,300 orders per campaign these gaps have not been tested for significance and should be treated as noise. 'Default_Campaign' (19,028 orders) is an unexplained source label and should be clarified with the data owner.
SELECT coalesce(nullif(m.campaign_name, ''), '(no campaign)') AS campaign,
       count(*)                                         AS orders,
       sum(o.net_sales)                                 AS net_sales,
       round(sum(o.net_sales) / count(*), 2)            AS aov,
       round(sum(o.discount_amount) / sum(o.gross_sales), 4) AS discount_rate,
       round(sum(o.profit) / sum(o.net_sales), 4)       AS profit_margin
FROM mart.v_recognised_orders o
JOIN dw.dim_marketing m ON m.marketing_key = o.marketing_key
GROUP BY 1
ORDER BY net_sales DESC;

-- @query Q08 New vs returning customers and repeat purchase
-- @question Q3: How many customers come back, and how quickly?
-- @logic Lifetime repeat rate from mart.customer_rfm (customers with >= 2 recognised orders / customers with >= 1); distribution of customers by number of orders; median days between consecutive recognised orders from fact_orders.days_since_prev_recognised_order.
-- @decision Retention vs acquisition focus; timing of win-back and replenishment messages.
-- @finding 95.0% of customers with a recognised order bought at least twice. The most common customer has 4 orders; customers with 5+ orders are 48.3% of customers and 66.5% of lifetime sales. The median gap between consecutive orders is 216 days (middle half: 90-420 days), so a customer silent for more than about 14 months is outside the normal buying rhythm.
WITH dist AS (
    SELECT CASE WHEN frequency >= 8 THEN '8+' ELSE frequency::text END AS orders_per_customer,
           min(frequency) AS sort_key,
           count(*) AS customers,
           sum(monetary) AS net_sales
    FROM mart.customer_rfm
    GROUP BY 1
), gaps AS (
    SELECT percentile_cont(0.5)  WITHIN GROUP (ORDER BY days_since_prev_recognised_order) AS median_days,
           percentile_cont(0.25) WITHIN GROUP (ORDER BY days_since_prev_recognised_order) AS p25_days,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY days_since_prev_recognised_order) AS p75_days
    FROM mart.v_recognised_orders
    WHERE recognised_order_number > 1
)
SELECT d.orders_per_customer, d.customers,
       round(d.customers::numeric / sum(d.customers) OVER (), 4) AS customer_share,
       round(d.net_sales / sum(d.net_sales) OVER (), 4)          AS sales_share,
       (SELECT repeat_purchase_rate FROM mart.v_kpi_summary)     AS lifetime_repeat_rate,
       g.median_days AS median_days_between_orders, g.p25_days, g.p75_days
FROM dist d CROSS JOIN gaps g
ORDER BY d.sort_key;

-- @query Q09 Cohort retention
-- @question Q3: What share of each acquisition cohort buys again 1, 3, 6 and 12 months later?
-- @logic mart.v_cohort_retention gives retention per monthly cohort and month offset (observed months only). Cohorts are grouped by acquisition year and averaged weighted by cohort size.
-- @decision Whether retention is improving; which point after acquisition needs a nudge.
-- @finding Retention is flat: in every cohort year about 6%-8.5% of a cohort buys in any given later month (month 1, 3, 6, 12, 24), with no improvement or decline over time. The 2024 and 2025 cohorts are small (966 and 399 customers), so their figures are noisier. The pattern looks like steady repeat buying at a constant rate rather than early drop-off, which fits the 216-day median gap in Q08.
SELECT extract(year FROM cohort_month)::int                    AS cohort_year,
       sum(cohort_customers) FILTER (WHERE months_since_first = 0) AS customers,
       round(sum(retained_customers) FILTER (WHERE months_since_first = 1)::numeric
             / sum(cohort_customers) FILTER (WHERE months_since_first = 1), 4)  AS m1,
       round(sum(retained_customers) FILTER (WHERE months_since_first = 3)::numeric
             / sum(cohort_customers) FILTER (WHERE months_since_first = 3), 4)  AS m3,
       round(sum(retained_customers) FILTER (WHERE months_since_first = 6)::numeric
             / sum(cohort_customers) FILTER (WHERE months_since_first = 6), 4)  AS m6,
       round(sum(retained_customers) FILTER (WHERE months_since_first = 12)::numeric
             / sum(cohort_customers) FILTER (WHERE months_since_first = 12), 4) AS m12,
       round(sum(retained_customers) FILTER (WHERE months_since_first = 24)::numeric
             / sum(cohort_customers) FILTER (WHERE months_since_first = 24), 4) AS m24
FROM mart.v_cohort_retention
GROUP BY 1
ORDER BY 1;

-- @query Q10 RFM segments
-- @question Q4: Which customer groups carry the revenue, and which are slipping away?
-- @logic mart.customer_rfm scores recency, frequency and monetary value 1-5 with cume_dist (ties share a score) and maps R and F to six segments.
-- @decision CRM targeting: reward Champions, win back At Risk, reactivate or ignore Hibernating.
-- @finding Champions are 25.3% of customers and 36.1% of lifetime sales (avg CLV $8,315, last order 72 days ago on average). At Risk customers (4,986; 20.2%) have the same history as Loyal customers (avg CLV $6,554, 5.2 orders) but have not bought for 594 days on average; they hold 22.7% of lifetime sales and are the clearest win-back target. Lifetime sales describe the past, not revenue that will come back.
SELECT rfm_segment,
       count(*)                                              AS customers,
       round(count(*)::numeric / sum(count(*)) OVER (), 4)   AS customer_share,
       sum(monetary)                                         AS lifetime_net_sales,
       round(sum(monetary) / sum(sum(monetary)) OVER (), 4)  AS sales_share,
       round(avg(monetary), 2)                               AS avg_clv,
       round(avg(frequency), 2)                              AS avg_orders,
       round(avg(recency_days))::int                         AS avg_recency_days
FROM mart.customer_rfm
GROUP BY rfm_segment
ORDER BY lifetime_net_sales DESC;

-- @query Q11 Customer concentration (Pareto)
-- @question Q4: How dependent is revenue on the best customers?
-- @logic Rank customers by lifetime net sales and measure the share of revenue held by the top 1%, 5%, 10%, 20% and 50%.
-- @decision How much revenue is exposed if top customers leave; size of a VIP programme.
-- @finding Revenue is not concentrated: the top 1% of customers hold 3.2% of revenue, the top 10% hold 22.9% and the top 20% hold 39.4%. Losing a handful of large customers would not hurt; a broad loyalty programme fits better than key-account management.
WITH ranked AS (
    SELECT monetary,
           percent_rank() OVER (ORDER BY monetary DESC) AS pct_rank,
           sum(monetary) OVER (ORDER BY monetary DESC, customer_key) AS running_sales,
           sum(monetary) OVER () AS total_sales
    FROM mart.customer_rfm
), cut AS (SELECT unnest(ARRAY[0.01, 0.05, 0.10, 0.20, 0.50]) AS top_share)
SELECT c.top_share AS top_share_of_customers,
       count(*)    AS customers,
       round(sum(r.monetary) / max(r.total_sales), 4) AS share_of_revenue,
       round(min(r.monetary), 2) AS min_clv_in_group
FROM cut c
JOIN ranked r ON r.pct_rank < c.top_share
GROUP BY c.top_share
ORDER BY c.top_share;

-- @query Q12 Customer lifetime value vs acquisition cost by segment
-- @question Q4: Which customer segments are worth the most relative to what they cost to acquire?
-- @logic Historical CLV (sum of recognised net sales) and lifetime gross profit per customer, against the source acquisition_cost per customer. Profit-to-CAC uses gross profit, the conservative view.
-- @decision Where to spend acquisition money.
-- @finding Customer segment labels do not separate value: average CLV is $5,754-$5,869 in all four segments, and VIP customers are not worth more than Consumer customers ($5,810 vs $5,869). Average acquisition cost is about $42 in every segment, which makes lifetime gross profit 54-59 times acquisition cost. That ratio is implausibly high for a real business and suggests the simulated acquisition_cost field should not be used for budget decisions.
SELECT customer_segment,
       count(*)                                   AS customers,
       round(avg(monetary), 2)                    AS avg_clv,
       round(avg(lifetime_profit), 2)             AS avg_lifetime_profit,
       round(avg(acquisition_cost), 2)            AS avg_acquisition_cost,
       round(sum(lifetime_profit) / nullif(sum(acquisition_cost), 0), 2) AS profit_to_cac,
       round(avg(frequency), 2)                   AS avg_orders,
       round(sum(monetary) / sum(frequency), 2)   AS aov
FROM mart.customer_rfm
GROUP BY customer_segment
ORDER BY avg_clv DESC;

-- @query Q13 Category contribution
-- @question Q5: Which categories drive revenue and profit?
-- @logic mart.v_category_performance: recognised sales, profit, margin, discount rate and shares from fact_sales (line grain). Profit share minus sales share shows which categories punch above their weight.
-- @decision Assortment and pricing focus.
-- @finding Electronics is the largest category (21.4% of sales) but has the lowest margin (32.9%), so its share of profit is 4.4 points lower than its share of sales. Jewelry, Home Appliances and Automotive also earn below-average margins; the 11 smaller categories all have margins of 44%-53% (Grocery highest, 53.2%). The discount rate is the same in every category (19.3%-19.8%), so discounting is not targeted by category.
SELECT category, net_sales, sales_share, gross_profit, profit_share,
       round(profit_share - sales_share, 4) AS profit_minus_sales_share,
       profit_margin, discount_rate, units
FROM mart.v_category_performance
ORDER BY net_sales DESC;

-- @query Q14 Product Pareto (ABC)
-- @question Q5: How concentrated is revenue across products?
-- @logic mart.v_product_performance ranks products by recognised sales with a running cumulative share; class A = products that make up the first 80% of sales, B the next 15%, C the last 5%.
-- @decision Which products must never be out of stock; which long-tail products to review.
-- @finding Revenue is spread more widely than the 80/20 rule: 533 products (45.4% of the range) make 80% of sales. Class A products have the lowest margin (40.0%) and class C the highest (47.8%), because the big sellers are high-price, lower-margin items.
SELECT abc_class,
       count(*)                                             AS products,
       round(count(*)::numeric / sum(count(*)) OVER (), 4)  AS product_share,
       sum(net_sales)                                       AS net_sales,
       round(sum(net_sales) / sum(sum(net_sales)) OVER (), 4) AS sales_share,
       round(sum(gross_profit) / sum(net_sales), 4)         AS profit_margin
FROM mart.v_product_performance
GROUP BY abc_class
ORDER BY abc_class;

-- @query Q15 Top 10 products by gross profit
-- @question Q5: Which products make the most profit, and are they also the top sellers?
-- @logic Rank by gross profit next to the sales rank from mart.v_product_performance.
-- @decision Protect and promote the profit makers.
-- @finding Seven of the ten most profitable products are Electronics and three are Jewelry. The best seller (Xiaomi Gaming Console, sales rank 1) is only 6th on profit at a 32.1% margin, while three Jewelry items ranked 20th-40th on sales reach the top 8 on profit with margins above 50%. Ranking by sales alone hides the profit makers.
SELECT rank() OVER (ORDER BY gross_profit DESC) AS profit_rank, sales_rank,
       product_id, product_name, category, brand, net_sales, gross_profit, profit_margin, units
FROM mart.v_product_performance
ORDER BY gross_profit DESC
LIMIT 10;

-- @query Q16 Discount depth vs margin
-- @question Q7: What do deeper discounts do to margin and basket size?
-- @logic Bucket recognised order lines by their line discount rate and compare margin and average line value. Line-level discount is the source's own discount_rate.
-- @decision Discount guardrails: the discount depth beyond which lines stop making money.
-- @finding Margin falls steadily with discount depth: 49.6% for 0-10% discounts, 37.6% at 20-30%, 29.0% at 30-40% and 11.5% at 40%+. In the 40%+ band, 18.1% of lines lose money, against at most 1.1% in every band below 40%. Deeper-discount lines also carry more units (3.3 vs 1.9 per line), which is an association, not proof that discounts drive volume. A cap at 40% would remove most loss-making lines (7.4% of lines, $10.5M of sales sit above it); its effect on volume needs a controlled test.
SELECT CASE WHEN fs.discount_rate = 0     THEN '0%'
            WHEN fs.discount_rate < 0.10  THEN '0-10%'
            WHEN fs.discount_rate < 0.20  THEN '10-20%'
            WHEN fs.discount_rate < 0.30  THEN '20-30%'
            WHEN fs.discount_rate < 0.40  THEN '30-40%'
            ELSE '40%+' END                                        AS discount_band,
       count(*)                                                    AS lines,
       round(count(*)::numeric / sum(count(*)) OVER (), 4)         AS line_share,
       sum(fs.net_sales)                                           AS net_sales,
       round(sum(fs.profit) / sum(fs.net_sales), 4)                AS profit_margin,
       round(sum(fs.quantity)::numeric / count(*), 2)              AS avg_units_per_line,
       round(count(*) FILTER (WHERE fs.profit < 0)::numeric / count(*), 4) AS loss_making_line_share
FROM dw.fact_sales fs
JOIN dw.dim_order_status s ON s.order_status_key = fs.order_status_key
WHERE s.is_revenue_recognised
GROUP BY 1
ORDER BY min(fs.discount_rate);

-- @query Q17 Country performance and growth
-- @question Q6: How do countries compare on revenue, customers and growth?
-- @logic mart.v_country_performance: recognised sales, customers, AOV, sales per customer and 2025-vs-2024 growth per country.
-- @decision Market prioritisation and local investment.
-- @finding The USA is 57.8% of revenue but has the lowest margin of the large markets (39.4% vs 46.0% in the UK and 45.9% in Germany) and the lowest AOV ($1,226). UAE is the smallest market (2.9%) but the fastest-growing in 2025 (+11.3%); India fell 4.7%. This query does not explain the margin gap; product mix by country is the next thing to check.
SELECT country, country_code, net_sales, sales_share, customers, orders, aov,
       sales_per_customer, profit_margin, yoy_2025
FROM mart.v_country_performance
ORDER BY net_sales DESC;

-- @query Q18 Top 3 states per country
-- @question Q6: Where inside each country is revenue concentrated?
-- @logic Rank states within each country (window PARTITION BY country) and keep the top 3, with each state's share of its country.
-- @decision Regional warehousing and local marketing.
-- @finding Inside each country revenue is spread evenly across states: the top state holds 22%-26% of its country where there are 4-5 states, and 11% in the USA (10 states). No single region dominates, so regional decisions can follow population and logistics rather than revenue concentration.
WITH s AS (
    SELECT g.country, g.state, sum(o.net_sales) AS net_sales, count(DISTINCT o.customer_key) AS customers
    FROM mart.v_recognised_orders o
    JOIN dw.dim_geography g ON g.geography_key = o.geography_key
    GROUP BY g.country, g.state
), r AS (
    SELECT s.*,
           dense_rank() OVER (PARTITION BY country ORDER BY net_sales DESC) AS state_rank,
           round(net_sales / sum(net_sales) OVER (PARTITION BY country), 4) AS share_of_country,
           count(*) OVER (PARTITION BY country) AS states_in_country
    FROM s
)
SELECT country, state_rank, state, net_sales, share_of_country, customers, states_in_country
FROM r
WHERE state_rank <= 3
ORDER BY country, state_rank;

-- @query Q19 Delivery performance by shipping method
-- @question Q7: How reliable is each shipping method, and do late deliveries go with lower ratings?
-- @logic For recognised (delivered) orders: on-time rate (On Time + Early), average delay of late orders, and average rating per shipping method and delivery status.
-- @decision Carrier and shipping-method SLAs.
-- @finding About 15% of delivered orders arrive late with every shipping method, including Same Day, so paying for faster shipping does not buy reliability. Late orders average a rating of 3.2-3.3 and 3.3%-3.9% negative reviews, compared with 3.7 and about 0.2% for on-time orders and 4.0 for early ones. This is a strong association; the data cannot prove that lateness causes the lower ratings.
SELECT fu.shipping_method, o.delivery_status,
       count(*)                                    AS orders,
       round(count(*)::numeric / sum(count(*)) OVER (PARTITION BY fu.shipping_method), 4) AS share_of_method,
       round(avg(o.delivery_days), 2)              AS avg_delivery_days,
       round(avg(o.delivery_delay_days) FILTER (WHERE o.is_delivered_late), 2) AS avg_delay_when_late,
       round(avg(o.customer_rating), 2)            AS avg_rating,
       round(avg((o.review_sentiment = 'Negative')::int), 4) AS negative_review_share
FROM mart.v_recognised_orders o
JOIN dw.dim_fulfillment fu ON fu.fulfillment_key = o.fulfillment_key
GROUP BY fu.shipping_method, fu.shipping_speed_rank, o.delivery_status
ORDER BY fu.shipping_speed_rank, o.delivery_status;

-- @query Q20 Return reasons
-- @question Q7: Why are orders returned, and which reasons are operational (fixable by us)?
-- @logic Returned orders by reason, with value at stake. Reasons are grouped into operational (damaged, defective, wrong product, late delivery) and customer-driven (changed mind, not as expected, size, other) by the analyst.
-- @decision Which return causes to attack first.
-- @finding Returns are spread almost evenly across eight reasons (12%-13% each). Operational reasons we can act on (wrong, defective, damaged product, late delivery) cause 4,721 returns, 49.9% of the total, worth $6.65M of net sales. Wrong Product is the single largest reason (13.1%).
SELECT CASE WHEN f.return_reason IN ('Damaged Product', 'Defective Product', 'Wrong Product', 'Late Delivery')
            THEN 'Operational' ELSE 'Customer-driven' END    AS reason_group,
       f.return_reason,
       count(*)                                              AS returned_orders,
       round(count(*)::numeric / sum(count(*)) OVER (), 4)   AS share_of_returns,
       sum(f.net_sales)                                      AS returned_net_sales
FROM dw.fact_orders f
JOIN dw.dim_order_status s ON s.order_status_key = f.order_status_key
WHERE s.status_group = 'Returned'
GROUP BY 1, 2
ORDER BY 1, returned_orders DESC;
