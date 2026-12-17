# Data Profile (Phase 2)

Produced from the `raw` schema by [`sql/01_data_exploration.sql`](../sql/01_data_exploration.sql) and [`notebooks/01_data_exploration.ipynb`](../notebooks/01_data_exploration.ipynb). Every number below comes from those runs.

> **Dataset nature:** the publisher describes the data as simulated. Patterns describe this dataset only.

## 1. Inventory

| Table | Rows | Columns | Business key | Key unique? |
|---|---:|---:|---|---|
| raw.orders | 138,116 | 46 | order_id | ✅ |
| raw.order_items | 397,569 | 12 | (none in source) | ⚠️ 87 repeated (order_id, product_id) pairs |
| raw.customers | 25,000 | 11 | customer_id | ✅ |
| raw.products | 1,175 | 9 | product_id | ✅ |

- **Period:** 2021-01-01 to 2025-12-31. 0 malformed dates or times.
- **Referential integrity:** 0 orphan lines, 0 orphan orders, 0 unknown products. 89 customers have no orders.
- **Publisher reconciliation:** the sum of header `net_sales` is **$177,134,263.74**, which equals the publisher's "Total Revenue" exactly (automated test).

## 2. Volume and seasonality

| Year | Orders | Net sales |
|---|---:|---:|
| 2021 | 27,554 | 35,722,650.67 |
| 2022 | 27,564 | 35,327,882.62 |
| 2023 | 27,632 | 35,528,143.74 |
| 2024 | 27,768 | 35,466,452.28 |
| 2025 | 27,598 | 35,089,134.43 |

Yearly volume is flat, within ±1%. Seasonality is strong: November (11.63%) and December (12.72%) hold 24.35% of all orders, and February is lowest (5.81%).

![Orders per month](images/orders_per_month.png)

## 3. Missing values: all structural

| Column | % null | Explanation |
|---|---:|---|
| return_status, return_reason | 93.15 | Populated only for the 9,462 Returned orders |
| coupon_code | 80.01 | No coupon used |
| campaign_name | 60.26 | No campaign attributed |
| delivery_days, estimated_delivery_days, customer_rating, review_sentiment, customer_review | 17.78 | Null for exactly the 24,557 non-completed orders (Cancelled + Pending + Returned) |

**Decision:** no imputation. These nulls mean "not applicable".

## 4. Business rules found in the data (hold for 100% of rows)

- `net_sales = gross_sales − discount_amount + tax_amount + shipping_cost`
- `profit = net_sales − shipping_cost − product_cost`. Tax stays inside profit; this is the source's definition.
- `profit_margin_percentage = profit / net_sales × 100`
- line `gross_sales = quantity × unit_price`, and `unit_price` always equals the catalog price.

## 5. Data-quality issues

| # | Issue | Evidence | Severity | Proposed handling (Phase 3) |
|---|---|---|---|---|
| DQ-01 | Order header ≠ sum of lines | 11,226 orders (8.13%). Lines exceed the header by $15,264,613.55 in total and are **never** lower. Median ratio 2.1×, max 200×. These orders average 5.46 lines vs 2.65. | **High** | Header is the revenue source of truth (it matches the publisher). Flag the orders; choose line treatment for product analysis. |
| DQ-02 | Precomputed customer metrics are stale | `customer_order_count` and `customer_lifetime_value` are wrong on 37.85% of rows, and always overstated. `is_repeat_customer` is wrong on 17.79%. | High | Drop them; recompute from order history. |
| DQ-03 | Currency label doesn't match amounts | Median order is $916–$1,036 in all 7 currencies (INR would be about 80× if local) | Medium | Treat amounts as one reporting currency; keep `currency` as an attribute. |
| DQ-04 | Returned orders have delivery "Cancelled" | 9,462 rows, no delivery days | Medium | Exclude returns from delivery KPIs; document. |
| DQ-05 | Pending orders with payment "Paid" | 1,997 rows | Low | Flag; not recognised revenue. |
| DQ-06 | Same product twice in one order | 87 pairs, different quantities | Low | Keep both; add `line_number`. |
| DQ-07 | "Early" label when delivery = estimate | 511 rows | Low | Derive the delivery status from days; keep the source label for audit. |
| DQ-08 | Generated city names; `region` reused across countries | 15,516 cities; "South" exists in USA and UAE | Medium | Geography at country → state; region only within a country. |
| DQ-09 | `customer_type` / `is_repeat_customer` skewed | 93.7% "Loyal", 99.8% flagged repeat | Medium | Replaced by derived new/returning logic. |

## 6. Consequences for the design (input to Phase 4)

- **SCD Type 2:** customer and product attributes never change (0 differences between orders and masters; line price always equals catalog price). The data has no history, so SCD2 has nothing real to track. Recommendation: SCD1, and show SCD2 mechanics only on a clearly labelled, simulated change, or not at all.
- **Real dimensions available:** sales channel, marketing channel and campaign, payment method, shipping method, warehouse, and customer segment. That is richer than the original Olist plan.
- **Facts:** an order-header fact (revenue source of truth) and an order-line fact (product mix) are both needed, and DQ-01 governs how they relate.
