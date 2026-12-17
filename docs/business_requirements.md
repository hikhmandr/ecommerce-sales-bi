# Business Requirements (draft, finalised in Phase 4)

## Stakeholders and decisions

| Stakeholder | Decisions supported | Dashboard page |
|---|---|---|
| CEO / leadership | Is the business on track? Where should we focus? | Executive Overview |
| Head of Sales | Channel mix, growth and seasonality planning | Sales Performance |
| CRM / Marketing | Retention, segments, channel and campaign return | Customer Analytics |
| Category managers | Assortment, pricing and discounting | Product Analytics |
| Operations | Country/state performance, delivery and returns | Geographic Analytics |

## Business processes (candidate fact tables)

| Process | Source | Grain | Status after Phase 2 |
|---|---|---|---|
| Order placement | orders header | one row per order | ✅ reliable; matches the publisher's totals |
| Order lines / product sales | order_items | one row per order line | ✅ header amounts allocated to lines, cent-exact (DQ-01 resolved) |
| Returns | orders (status, reason) | one row per returned order | ✅ available (9,462 orders) |
| Fulfilment / delivery | orders (delivery fields) | one row per completed order | ✅ for Completed orders only (DQ-04) |
| Reviews | orders (rating, sentiment) | one row per completed order | ✅ for Completed orders only |

## Draft KPI definitions (to be finalised and locked in Phase 4/5)

| KPI | Draft definition |
|---|---|
| Net Sales (recognised) | Σ header `net_sales` where order_status = 'Completed' |
| Gross Profit | Σ header `profit` on recognised orders (source definition: net − shipping − cost) |
| Orders | count of distinct order_id (by status) |
| Average Order Value | Net Sales ÷ recognised orders |
| Active Customers | distinct customers with ≥1 recognised order in the period |
| Repeat Purchase Rate | customers with ≥2 recognised orders ÷ customers with ≥1 |
| Return Rate | Returned orders ÷ (Completed + Returned) orders |
| Discount Rate | Σ discount_amount ÷ Σ gross_sales |

**Decided in Phase 3:** Returned orders are excluded from recognised revenue (D3 in [data_quality_report.md](data_quality_report.md)). A bridge to the publisher's all-status total is published alongside.
