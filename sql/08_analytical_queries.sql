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
-- @finding Customers placed $177.13M of orders; $144.20M (81.4%) is recognised revenue. Returns remove $13.17M (7.4% of value), cancellations $11.36M (6.4%) and pending orders $8.41M (4.7%; orders from 2021 are still pending, so most will not convert, see Q26). Returned orders have a 9.6% higher AOV than recognised orders ($1,392 vs $1,270), so returns hit bigger baskets. Returns plus cancellations ($24.53M) equal 86% of a full year of 2025 revenue: they are the largest lever visible in this data.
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
-- @finding Mobile App (40.0%) and Website (34.9%) carry three quarters of revenue. AOV ($1,261-$1,282) and margin (41.3%-41.6%) are almost identical across channels, so channels differ in volume, not in order quality. Marketplace is the only channel that shrank in 2025 (-7.0% YoY, borderline significant, see Q28); Social Media grew 3.5%, within normal variation.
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
-- @finding Margin falls steadily with discount depth: 49.6% for 0-10% discounts, 37.6% at 20-30%, 29.0% at 30-40% and 11.5% at 40%+. In the 40%+ band, 18.1% of lines lose money, against at most 1.1% in every band below 40%. Deeper-discount lines also carry more units (3.3 vs 1.9 per line), which is an association, not proof that discounts drive volume. These are reported margins, which include sales tax (Q25). Before tax the fall is steeper: 45.1% at 0-10% down to 2.3% at 40%+ (2.0% of net sales in 2025, Q27). A cap at 40% would remove most loss-making lines (7.4% of lines, $10.5M of sales sit above it); its effect on volume needs a controlled test.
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
       round(sum(fs.merchandise_sales - fs.product_cost) / sum(fs.merchandise_sales), 4) AS margin_before_tax,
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
-- @finding The USA is 57.8% of revenue but has the lowest margin of the large markets (39.4% vs 46.0% in the UK and 45.9% in Germany) and the lowest AOV ($1,226). UAE is the smallest market (2.9%) but the fastest-growing in 2025 (+11.3%); India fell 4.7%. Q25 shows the margin gap is entirely sales tax, which the source counts as profit: before tax every country earns about 36%.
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

-- =====================================================================
-- Phase 8 queries (Q21-Q26): evidence for docs/business_insights.md.
-- They add statistical checks (is a change bigger than random noise?)
-- and the bases used to size the expected impact of each recommendation.
-- =====================================================================

-- @query Q21 Month-by-month change 2025 vs 2024: volume, basket size and noise
-- @question Q1: Why is revenue lower in some months, and are those declines real?
-- @logic For each month, split the change in recognised revenue into a volume effect (change in orders x 2024 AOV) and a basket effect (2025 orders x change in AOV); the two add up to the total change. z = change / sqrt(sum of squared order values in both years): the standard error of a difference between two sums of independent orders. |z| < 2 means the change is within normal order-to-order variation.
-- @decision Whether a weak month needs a root-cause investigation or is ordinary variation that should not trigger action.
-- @finding Six months of 2025 were below 2024 (Jan, Feb, Apr, May, Jun, Oct); the largest falls were October (-$133.5K, -5.5%) and May (-$120.6K, -5.7%). None of them is larger than normal order-to-order variation: every decline has |z| <= 1.27. The falls in Jan, Feb, May and Oct come mainly from smaller baskets (AOV -$44 to -$82); those in Apr and Jun from fewer orders (-74 and -81). Only August's rise (+$214.0K, +9.6%, z = 2.06) crosses |z| = 2, and with 12 months tested one such month is expected by chance. A normal month's standard error is about $105K, so a year-over-year move needs to exceed roughly +/-$210K (about +/-10% of a normal month) before it is a signal.
WITH m AS (
    SELECT order_year, extract(month FROM order_date)::int AS month_number,
           count(*) AS orders, sum(net_sales) AS net_sales, sum(net_sales * net_sales) AS sum_sq
    FROM mart.v_recognised_orders
    WHERE order_year IN (2024, 2025)
    GROUP BY 1, 2
), p AS (
    SELECT a.month_number,
           a.net_sales AS net_sales_2024, b.net_sales AS net_sales_2025,
           b.net_sales - a.net_sales AS change,
           b.orders - a.orders AS orders_change,
           a.net_sales / a.orders AS aov_2024, b.net_sales / b.orders AS aov_2025,
           sqrt(a.sum_sq + b.sum_sq) AS std_error
    FROM m a JOIN m b ON b.month_number = a.month_number AND a.order_year = 2024 AND b.order_year = 2025
)
SELECT month_number, net_sales_2024, net_sales_2025, change,
       round(change / net_sales_2024, 4)                     AS change_pct,
       orders_change,
       round(orders_change * aov_2024, 2)                     AS volume_effect,
       round(change - orders_change * aov_2024, 2)            AS basket_effect,
       round(aov_2025 - aov_2024, 2)                          AS aov_change,
       round(change / std_error, 2)                           AS z_score
FROM p
ORDER BY month_number;

-- @query Q22 Price bands: high revenue, low volume
-- @question Q5: Which products generate high revenue but low order volume, and at what margin?
-- @logic Recognised order lines grouped by the product's list-price band (dim_product.price_band): share of revenue, units and lines, margin on merchandise value, and how many products sit in each band.
-- @decision Where to protect availability and pricing (revenue drivers) versus where to drive volume.
-- @finding Products listed at $500+ are 152 of 1,175 products and 12.9% of units, but bring 41.0% of recognised revenue ($59.14M) at $1,399 per order line. They also have the lowest margin before tax: 29.8%, against 38.0% for $200-499, 43.8% for $50-199 and 47.6% under $50. Discount rates are the same in every band (19.4%-19.6%), so the lower margin comes from the cost-to-price ratio of expensive products, not from heavier discounting. Products under $50 are 15.3% of units but only 2.2% of revenue.
SELECT p.price_band,
       count(DISTINCT p.product_key)                                        AS products,
       count(*)                                                             AS order_lines,
       sum(fs.quantity)                                                     AS units,
       sum(fs.net_sales)                                                    AS net_sales,
       sum(fs.merchandise_sales)                                            AS merchandise_sales,
       round(sum(fs.net_sales) / sum(sum(fs.net_sales)) OVER (), 4)         AS sales_share,
       round(sum(fs.quantity)::numeric / sum(sum(fs.quantity)) OVER (), 4)  AS units_share,
       round(sum(fs.net_sales) / count(*), 2)                               AS sales_per_line,
       round(sum(fs.merchandise_sales - fs.product_cost) / sum(fs.merchandise_sales), 4) AS merch_margin_ex_tax,
       round(sum(fs.discount_amount) / sum(fs.gross_sales), 4)              AS discount_rate
FROM dw.fact_sales fs
JOIN dw.dim_product p       ON p.product_key = fs.product_key
JOIN dw.dim_order_status s  ON s.order_status_key = fs.order_status_key
WHERE s.is_revenue_recognised
GROUP BY p.price_band
ORDER BY min(p.list_price);

-- @query Q23 What goes with a second purchase within a year?
-- @question Q3: Which first-order factors are associated with customer retention?
-- @logic Customers whose first order (any status) is at least 365 days before the end of the data. Retained = a recognised order 1-365 days after that first order. Retention rate per level of each first-order factor, with a 95% confidence half-width (1.96 x sqrt(p(1-p)/n)). Levels whose intervals overlap the overall rate show no association.
-- @decision Which first-experience levers (channel, coupon, delivery, rating, order outcome) are worth testing for retention.
-- @finding 60.0% of customers (24,707 with a full year of follow-up, +/-0.6 points) place a recognised order within 365 days of their first order. No first-order factor in the data moves that rate beyond its confidence interval: sales channel 59.1%-60.5%, coupon 61.2% vs 59.7% (intervals overlap), delivery Delayed/Early/On Time all 60.0%, rating 1-2 stars 59.4% vs 4-5 stars 60.3%. Even customers whose first order was returned (60.7%) or cancelled (60.4%) come back as often as everyone else. The data shows no association between first-order experience and retention, so retention cannot be targeted with these fields; any lever has to be tested by experiment.
WITH last_day AS (SELECT last_data_date FROM mart.v_analysis_date),
first_order AS (
    SELECT f.customer_key, f.order_ts::date AS first_date, sc.sales_channel,
           f.has_coupon, f.delivery_status, f.customer_rating, st.status_group
    FROM dw.fact_orders f
    JOIN dw.dim_sales_channel sc ON sc.sales_channel_key = f.sales_channel_key
    JOIN dw.dim_order_status st  ON st.order_status_key = f.order_status_key
    WHERE f.customer_order_number = 1
      AND f.order_ts::date <= (SELECT last_data_date FROM last_day) - 365
), cohort AS (
    SELECT fo.*,
           EXISTS (SELECT 1 FROM mart.v_recognised_orders r
                   WHERE r.customer_key = fo.customer_key
                     AND r.order_date >  fo.first_date
                     AND r.order_date <= fo.first_date + 365) AS retained
    FROM first_order fo
), factors AS (
    SELECT 'All customers' AS factor, 'All' AS level, retained FROM cohort
    UNION ALL SELECT '1 Sales channel', sales_channel, retained FROM cohort
    UNION ALL SELECT '2 Coupon used', CASE WHEN has_coupon THEN 'Yes' ELSE 'No' END, retained FROM cohort
    UNION ALL SELECT '3 Order outcome', status_group, retained FROM cohort
    UNION ALL SELECT '4 Delivery status', delivery_status, retained FROM cohort WHERE status_group = 'Recognised'
    UNION ALL SELECT '5 Rating given', CASE WHEN customer_rating < 3 THEN '1-2 stars'
                                            WHEN customer_rating < 4 THEN '3 stars'
                                            ELSE '4-5 stars' END, retained
              FROM cohort WHERE status_group = 'Recognised' AND customer_rating IS NOT NULL
)
SELECT factor, level,
       count(*)                                              AS customers,
       round(avg(retained::int), 4)                          AS retention_365d,
       round(1.96 * sqrt(avg(retained::int) * (1 - avg(retained::int)) / count(*)), 4) AS ci95_half_width
FROM factors
GROUP BY factor, level
ORDER BY factor, level;

-- @query Q24 Country growth 2021-2025
-- @question Q6: Which geographic markets have the strongest growth potential?
-- @logic Recognised revenue per country and year; compound annual growth 2021-2025; and the z-score of the 2025 vs 2024 change (same method as Q21).
-- @decision Where to put growth investment, and whether any market has earned a priority on the evidence.
-- @finding No market shows sustained growth. Compound growth 2021-2025 runs from -2.6% (Australia) to +1.8% (India); the USA, 57.7% of 2025 revenue, is at -0.5% a year. UAE has the largest 2025 rise (+11.3%), but z = 1.45 is within normal variation and it had fallen 7.5% in 2024. India's positive CAGR comes from a single jump in 2022 (+15.0%) and it fell 4.7% in 2025. Revenue history alone gives no market a claim to growth investment; that decision needs external data (market size, share, competition) that this dataset does not contain.
WITH y AS (
    SELECT g.country, o.order_year, sum(o.net_sales) AS net_sales, sum(o.net_sales * o.net_sales) AS sum_sq
    FROM mart.v_recognised_orders o
    JOIN dw.dim_geography g ON g.geography_key = o.geography_key
    GROUP BY 1, 2
), w AS (
    SELECT country,
           sum(net_sales) FILTER (WHERE order_year = 2021) AS y2021,
           sum(net_sales) FILTER (WHERE order_year = 2022) AS y2022,
           sum(net_sales) FILTER (WHERE order_year = 2023) AS y2023,
           sum(net_sales) FILTER (WHERE order_year = 2024) AS y2024,
           sum(net_sales) FILTER (WHERE order_year = 2025) AS y2025,
           sum(sum_sq)    FILTER (WHERE order_year IN (2024, 2025)) AS sum_sq_24_25
    FROM y GROUP BY country
)
SELECT country, y2021, y2022, y2023, y2024, y2025,
       round(power(y2025 / y2021, 0.25) - 1, 4)          AS cagr_2021_2025,
       round(y2025 / y2024 - 1, 4)                         AS yoy_2025,
       round((y2025 - y2024) / sqrt(sum_sq_24_25), 2)      AS z_2025
FROM w
ORDER BY y2025 DESC;

-- @query Q25 Gross profit includes sales tax
-- @question Q7: Is the reported margin a sound basis for comparing markets?
-- @logic The source defines profit as net sales - shipping - product cost, and net sales include tax. Compare the reported margin with profit after removing tax (tax is collected for governments, not earned) for each country, and show the tax rate each country carries.
-- @decision Which profit definition management should use to compare countries, channels and products.
-- @finding Sales tax makes up 23.0% of reported gross profit ($13.76M of $59.76M). Reported margin ranks countries exactly by tax rate, from 37.9% in the UAE (5% tax) to 46.0% in the UK (20% tax). After removing tax, every country earns 35.6%-36.3% on merchandise value, and the business as a whole 36.0% instead of the reported 41.4%. The country margin gap is a tax artefact, not a difference in performance.
SELECT coalesce(g.country, 'All countries')                                    AS country,
       round(sum(o.tax_amount) / sum(o.merchandise_sales), 4)                   AS tax_rate,
       sum(o.profit)                                                            AS reported_gross_profit,
       sum(o.tax_amount)                                                        AS tax_in_profit,
       round(sum(o.profit) / sum(o.net_sales), 4)                               AS reported_margin,
       round(sum(o.profit - o.tax_amount) / sum(o.merchandise_sales), 4)        AS margin_ex_tax,
       round(sum(o.tax_amount) / sum(o.profit), 4)                              AS tax_share_of_profit
FROM mart.v_recognised_orders o
JOIN dw.dim_geography g ON g.geography_key = o.geography_key
GROUP BY ROLLUP (g.country)
ORDER BY (g.country IS NULL), reported_margin DESC;

-- @query Q26 Order outcomes by year: is the return rate rising?
-- @question Q7: Which operational rates are moving, and is the movement bigger than chance?
-- @logic Share of all orders placed in each year that ended Recognised, Returned, Cancelled or Pending; for returns also the dashboard's Return Rate KPI (returned / (recognised + returned)); plus the split of pending orders by payment status. z compares each year's rate with 2021 (two-proportion test with a pooled rate).
-- @decision Which operational metrics belong on the management watchlist.
-- @finding Returns rose from 6.62% of all orders placed in 2021 to 7.15% in 2025, up or flat every year (2025 vs 2021: z = 2.42). On the dashboard's Return Rate definition (returned / (recognised + returned)) that is 7.40% to 8.00%. The cancellation rate peaked at 6.35% in 2024 (z = 2.45) and fell back to 5.89% in 2025 (z = 0.22), so it has no lasting trend. About 4.7%-5.0% of orders are still Pending in every year, including 2021, so pending orders are stuck, not on their way to completion; of the 1,327 pending orders from 2025, 404 are marked Paid and 392 have a failed payment.
WITH y AS (
    SELECT d.year_number, s.status_group, count(*) AS orders,
           count(*) FILTER (WHERE s.payment_status = 'Paid')   AS paid,
           count(*) FILTER (WHERE s.payment_status = 'Failed') AS payment_failed
    FROM dw.fact_orders f
    JOIN dw.dim_order_status s ON s.order_status_key = f.order_status_key
    JOIN dw.dim_date d         ON d.date_key = f.order_date_key
    GROUP BY 1, 2
), r AS (
    SELECT y.*, sum(orders) OVER (PARTITION BY year_number) AS year_orders,
           orders::numeric / sum(orders) OVER (PARTITION BY year_number) AS rate
    FROM y
), b AS (
    SELECT status_group, orders AS orders_2021, year_orders AS year_orders_2021, rate AS rate_2021
    FROM r WHERE year_number = 2021
)
SELECT r.status_group, r.year_number, r.orders, round(r.rate, 4) AS rate,
       round(r.rate - b.rate_2021, 4) AS change_vs_2021,
       round((r.rate - b.rate_2021) / sqrt(p.pooled * (1 - p.pooled) * (1.0 / r.year_orders + 1.0 / b.year_orders_2021)), 2) AS z_vs_2021,
       CASE WHEN r.status_group = 'Returned'
            THEN round(r.orders::numeric / (r.orders + rec.orders), 4) END AS return_rate_kpi,
       CASE WHEN r.status_group = 'Pending' THEN r.paid END            AS pending_paid,
       CASE WHEN r.status_group = 'Pending' THEN r.payment_failed END  AS pending_payment_failed
FROM r
JOIN b USING (status_group)
JOIN r rec ON rec.year_number = r.year_number AND rec.status_group = 'Recognised'
CROSS JOIN LATERAL (SELECT (r.orders + b.orders_2021)::numeric / (r.year_orders + b.year_orders_2021) AS pooled) p
ORDER BY r.status_group, r.year_number;

-- @query Q27 Bases for sizing the impact of recommendations
-- @question Q7: How much value is at stake behind each recommendation?
-- @logic One row per lever for the latest full year (2025): orders or lines, net sales, and profit before tax (merchandise value - product cost, see Q25). At Risk uses the RFM segment and its own average order value. These are bases only; the scenarios applied to them are stated as assumptions in docs/business_insights.md.
-- @decision Ranking the recommendations by the value they can reach.
-- @finding In 2025 recognised revenue was $28.57M with $9.15M profit before tax. Returns took $2.76M (1,972 orders), of which $1.39M (982 orders, $0.59M profit before tax) were returned for operational reasons. Cancellations took $2.14M (1,626 orders). 404 pending orders worth $0.51M were paid but never completed, and 392 worth $0.47M failed payment. Order lines discounted 40% or more brought $2.09M (7.3% of revenue) but only $41.1K of profit before tax (0.4%); the 1,438 loss-making lines among them lost $149.2K. The 4,986 At Risk customers average $1,267 per order. Marketplace lost $324.6K of revenue and $90.1K of profit before tax against 2024. Late deliveries covered 3,351 orders worth $4.25M.
WITH o25 AS (
    SELECT f.*, s.status_group, s.payment_status
    FROM dw.fact_orders f
    JOIN dw.dim_order_status s ON s.order_status_key = f.order_status_key
    JOIN dw.dim_date d         ON d.date_key = f.order_date_key
    WHERE d.year_number = 2025
), l25 AS (
    SELECT fs.*
    FROM dw.fact_sales fs
    JOIN dw.dim_order_status s ON s.order_status_key = fs.order_status_key
    JOIN dw.dim_date d         ON d.date_key = fs.order_date_key
    WHERE s.is_revenue_recognised AND d.year_number = 2025
), bases AS (
    SELECT 1 AS n, 'Recognised revenue 2025 (reference)' AS lever, count(*) AS volume,
           sum(net_sales) AS net_sales, sum(merchandise_sales - product_cost) AS profit_before_tax
    FROM o25 WHERE status_group = 'Recognised'
    UNION ALL
    SELECT 2, 'Returned orders 2025', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM o25 WHERE status_group = 'Returned'
    UNION ALL
    SELECT 3, 'Returned 2025 for operational reasons', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM o25 WHERE status_group = 'Returned'
      AND return_reason IN ('Damaged Product', 'Defective Product', 'Wrong Product', 'Late Delivery')
    UNION ALL
    SELECT 4, 'Cancelled orders 2025', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM o25 WHERE status_group = 'Cancelled'
    UNION ALL
    SELECT 5, 'Pending orders 2025, payment failed', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM o25 WHERE status_group = 'Pending' AND payment_status = 'Failed'
    UNION ALL
    SELECT 6, 'Pending orders 2025, paid but not completed', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM o25 WHERE status_group = 'Pending' AND payment_status = 'Paid'
    UNION ALL
    SELECT 7, 'Recognised lines at 40%+ discount 2025', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM l25 WHERE discount_rate >= 0.40
    UNION ALL
    SELECT 8, 'Loss-making lines at 40%+ discount 2025', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM l25 WHERE discount_rate >= 0.40 AND merchandise_sales < product_cost
    UNION ALL
    SELECT 9, 'At Risk customers (RFM); value = their average order value', count(*),
           round(sum(monetary) / sum(frequency), 2), NULL
    FROM mart.customer_rfm WHERE rfm_segment = 'At Risk'
    UNION ALL
    SELECT 10, 'Marketplace recognised revenue, change 2025 vs 2024', NULL,
           sum(o.net_sales) FILTER (WHERE o.order_year = 2025) - sum(o.net_sales) FILTER (WHERE o.order_year = 2024),
           sum(o.merchandise_sales - o.product_cost) FILTER (WHERE o.order_year = 2025)
         - sum(o.merchandise_sales - o.product_cost) FILTER (WHERE o.order_year = 2024)
    FROM mart.v_recognised_orders o
    JOIN dw.dim_sales_channel sc ON sc.sales_channel_key = o.sales_channel_key
    WHERE sc.sales_channel = 'Marketplace'
    UNION ALL
    SELECT 11, 'Late deliveries 2025 (recognised orders)', count(*), sum(net_sales), sum(merchandise_sales - product_cost)
    FROM o25 WHERE status_group = 'Recognised' AND is_delivered_late
)
SELECT lever, volume, net_sales, profit_before_tax
FROM bases
ORDER BY n;

-- @query Q28 Sales channels: change 2025 vs 2024 and noise
-- @question Q2: Is Marketplace's decline in 2025 real, and does any channel grow beyond normal variation?
-- @logic Recognised revenue and orders per sales channel in 2024 and 2025, with the z-score of the revenue change (method of Q21).
-- @decision Whether Marketplace needs a commercial review.
-- @finding Marketplace fell 7.0% (-$324.6K) in 2025, driven by 230 fewer orders rather than smaller baskets (AOV -$8). Its z = -2.22 is borderline: it passes |z| = 2, but with four channels tested the stricter threshold is about 2.5. Mobile App (+1.0%), Website (0.0%) and Social Media (+3.5%) are all within normal variation.
WITH y AS (
    SELECT sc.sales_channel, o.order_year, count(*) AS orders,
           sum(o.net_sales) AS net_sales, sum(o.net_sales * o.net_sales) AS sum_sq
    FROM mart.v_recognised_orders o
    JOIN dw.dim_sales_channel sc ON sc.sales_channel_key = o.sales_channel_key
    WHERE o.order_year IN (2024, 2025)
    GROUP BY 1, 2
)
SELECT a.sales_channel,
       a.net_sales AS net_sales_2024, b.net_sales AS net_sales_2025,
       b.net_sales - a.net_sales                              AS change,
       round(b.net_sales / a.net_sales - 1, 4)                AS change_pct,
       b.orders - a.orders                                    AS orders_change,
       round(b.net_sales / b.orders - a.net_sales / a.orders, 2) AS aov_change,
       round((b.net_sales - a.net_sales) / sqrt(a.sum_sq + b.sum_sq), 2) AS z_score
FROM y a
JOIN y b ON b.sales_channel = a.sales_channel AND a.order_year = 2024 AND b.order_year = 2025
ORDER BY net_sales_2025 DESC;
