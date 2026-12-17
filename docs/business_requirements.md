# Business Requirements

> **Data note:** the source dataset is simulated. The requirements are written as for a real retailer, so the warehouse and dashboard are designed the way they would be in practice.

## 1. Business context

An online retailer sells about 1,175 products in 15 categories through 4 sales channels (Website, Mobile App, Marketplace, Social Media) to customers in 7 countries. Order data is exported from the order system as flat files. Reporting today has three problems:

1. **Totals disagree.** Order totals and the sum of their line items differ for 8% of orders, so revenue depends on which table an analyst uses.
2. **Customer metrics are wrong.** The exported lifetime value, order count and repeat flag are stale.
3. **No shared definitions.** "Revenue" is computed with or without cancelled, pending and returned orders depending on who builds the report.

## 2. Stakeholders and decisions

| Stakeholder | Decisions supported | Dashboard page |
|---|---|---|
| CEO / leadership | Is the business on track? Where should we focus? | Executive Overview |
| Head of Sales | Channel mix, growth and seasonality planning | Sales Performance |
| CRM / Marketing | Retention, segments, channel and campaign return | Customer Analytics |
| Category managers | Assortment, pricing and discounting | Product Analytics |
| Operations | Country/state performance, delivery and returns | Geographic Analytics |

## 3. Business questions

| # | Question | Answered from |
|---|---|---|
| Q1 | How are revenue and profit trending month over month, year over year and by season? | `fact_orders` × `dim_date` |
| Q2 | Which sales channels, marketing channels and campaigns bring revenue and profit? | `fact_orders` × `dim_sales_channel`, `dim_marketing` |
| Q3 | How many customers are new vs returning? What are the repeat rate and cohort retention? | `fact_orders.recognised_order_number`, `dim_customer.cohort_month` |
| Q4 | Which customer segments and RFM groups carry the revenue? | `fact_orders` × `dim_customer` |
| Q5 | Which categories, brands and products drive revenue and margin, and how concentrated is revenue (Pareto)? | `fact_sales` × `dim_product` |
| Q6 | How do countries and states compare on revenue, customers and growth? | `fact_orders` × `dim_geography` |
| Q7 | How do delivery performance, returns and discounts relate to ratings and profit? | `fact_orders` × `dim_fulfillment`, `dim_order_status` |

## 4. Business processes → fact tables

| Process | Source | Fact table | Grain |
|---|---|---|---|
| Order placement (incl. status, payment, delivery, rating, return) | orders header | `dw.fact_orders` | one row per order |
| Product sales | order lines | `dw.fact_sales` | one row per order line |

The bus matrix and design rationale are in [data_warehouse.md](data_warehouse.md).

## 5. KPI definitions (locked)

Every KPI has one definition. The SQL analytical layer (Phase 5) and Power BI measures (Phase 7) implement these definitions and are reconciled against each other.

**Recognised** = `dim_order_status.is_revenue_recognised = TRUE` (Completed orders). Decided in Phase 3 (D3 in [data_quality_report.md](data_quality_report.md)).

| KPI | Definition | Warehouse implementation |
|---|---|---|
| Net Sales | Σ net sales of recognised orders (includes tax and shipping charged, the source definition) | `SUM(fact_orders.net_sales)` where recognised |
| Merchandise Sales | Net sales excluding tax and shipping | `SUM(fact_orders.merchandise_sales)` where recognised |
| Gross Profit | Σ profit of recognised orders (source definition: net − shipping − product cost) | `SUM(fact_orders.profit)` where recognised |
| Profit Margin % | Gross Profit ÷ Net Sales | ratio of sums (never average row margins) |
| Profit before Tax | Gross Profit − tax collected (added in Phase 8: the source's profit includes sales tax, which is 23% of it; see [Q25](sql_analysis.md)) | `SUM(profit − tax_amount)` where recognised |
| Margin before Tax % | Profit before Tax ÷ Merchandise Sales; use it to compare countries, whose tax rates differ | ratio of sums |
| Orders | Count of recognised orders | `COUNT(*)` of `fact_orders` where recognised |
| Average Order Value (AOV) | Net Sales ÷ Orders | ratio of sums |
| Active Customers | Distinct customers with ≥ 1 recognised order in the period | `COUNT(DISTINCT customer_key)` where recognised |
| New Customers | Customers whose first recognised order falls in the period | `recognised_order_number = 1` |
| Returning Customers | Active customers in the period whose first recognised order was before the period (= Active − New) | `active_customers − new_customers` (see note) |
| Repeat Purchase Rate | Customers with ≥ 2 recognised orders ÷ customers with ≥ 1 (lifetime, or within the period) | from `recognised_order_number` |
| Cohort Retention (month n) | Share of a cohort's customers with a recognised order n months after their cohort month | `dim_customer.cohort_month` + `fact_orders` |
| Customer Lifetime Value (historical) | Σ Net Sales per customer to date (recomputed; the source field is not used) | `SUM(net_sales)` by customer where recognised |
| Return Rate | Returned orders ÷ (Recognised + Returned) orders | `dim_order_status.status_group` |
| Cancellation Rate | Cancelled orders ÷ all orders | `dim_order_status.status_group` |
| Discount Rate | Σ discount ÷ Σ gross sales (recognised) | ratio of sums |
| On-time Delivery Rate | (On Time + Early) ÷ delivered (recognised) orders | `fact_orders.delivery_status` |
| Average Rating | Mean customer rating of recognised orders | `AVG(customer_rating)` (non-additive) |
| Revenue growth (MoM / YoY) | (Period − previous period) ÷ previous period | window functions over `dim_date` |

**Definition change (Phase 5).** Returning Customers was first defined as "active customers with a recognised order number > 1". Building the monthly view showed that this counts 926 customer-months twice: customers who placed their first and second order in the same month were both New and Returning. Returning is now Active − New, so New + Returning = Active in every period. Power BI must use the same definition.

## 6. Non-functional requirements

| Requirement | How it is met |
|---|---|
| Reproducible from raw files | One command per layer; a full rebuild from an empty database gives identical results (verified by fingerprint) |
| Re-runnable without duplicates | Idempotent loads (checksummed extract, transactional staging refresh, upserting warehouse load) |
| Trustworthy numbers | 46 automated data-quality rules (staging, warehouse and reporting layer; 40 blocking); the pipeline stops on any blocking failure |
| Explainable differences | Revenue bridge from the publisher's all-status total to recognised revenue |
| No secrets in code | Settings from environment variables (`.env`, git-ignored) |
