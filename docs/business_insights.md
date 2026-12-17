# Business insights and recommendations

Phase 8. Every number below comes from a query in [`sql/08_analytical_queries.sql`](../sql/08_analytical_queries.sql). Query ids (Q01–Q28) link to the real output in [`sql_analysis.md`](sql_analysis.md), which `python -m src.run_analysis --check` regenerates from the warehouse.

> **Read this first.** The dataset is simulated (Kaggle, "E-Commerce Sales Analytics Dataset", 2021–2025). The methods transfer to real data; the conclusions describe this dataset, not a real company. Several findings ("nothing is associated with retention", "no market is growing") are typical of simulated data, and they are reported as found, not adjusted to tell a better story.

## How to read the evidence

| Evidence type | What it supports | Used for |
|---|---|---|
| **Arithmetic** | A fact by definition (for example, a deeper discount lowers margin on that line) | Sizing |
| **Association** | Two things move together in this data. It is not proof that one causes the other | Choosing what to test |
| **Noise check** | A z-score compares a change with normal order-to-order variation. \|z\| < 2 means it is within that variation | Deciding whether to react at all |
| **Causal** | Needs a controlled test (A/B or holdout). **This project has none**, so no finding below is causal | — |

**Expected impact** figures are scenarios, not forecasts. Each one shows its base (a 2025 value from [Q27](sql_analysis.md)), the assumption applied to it, and the arithmetic, so a reader can change the assumption. Campaign and operating costs are not in the data, so impacts are gross.

## Summary

| # | Insight | Evidence | Value at stake (2025 base) | Priority |
|---|---|---|---|---|
| 1 | Reported profit includes sales tax | Arithmetic | $13.76M of $59.76M reported profit is tax; country margin ranking is wrong | **Fix now** (definition) |
| 2 | Returns are rising and half are operational | Noise check + arithmetic | $2.76M returned; rise since 2021 worth ≈ $0.20M a year | **High** |
| 3 | Paid orders are stuck in Pending | Arithmetic | 404 paid orders, $0.51M | **High** (also a customer-trust issue) |
| 4 | Discounts of 40%+ earn almost nothing | Arithmetic | $2.09M revenue, $41K profit before tax; $149K lost on loss-making lines | **High** |
| 5 | At Risk customers are the win-back pool | Descriptive | 4,986 customers × $1,267 AOV; $63K revenue per point reactivated | Medium |
| 6 | $500+ products: 41% of revenue, lowest margin | Descriptive | 1 point of margin on $500+ ≈ $106K a year | Medium |
| 7 | Marketplace fell 7.0% (borderline) | Noise check | −$325K revenue, −$90K profit before tax | Medium (monitor) |
| 8 | Monthly "declines" are noise | Noise check | No money; avoids false alarms | Process |
| 9 | Nothing in the first order predicts retention | Association (none found) | Not sizeable | Test, don't target |
| 10 | No market shows real growth | Noise check | Not sizeable | Do not reallocate on trend |
| 11 | Late deliveries go with lower ratings | Association | 3,351 late orders; ≈ +0.08 stars if fixed | Medium |

---

## 1. Reported profit includes sales tax

1. **Business question.** Which metrics need management attention? Is the reported margin a sound basis for comparing markets?
2. **Data evidence.** [Q25](sql_analysis.md) (margin by country before and after tax), [Q17](sql_analysis.md) (country performance), Power BI reconciliation check R14.
3. **Analytical method.** The source defines profit as net sales − shipping − product cost, and net sales include tax. Recomputed profit without tax (merchandise value − product cost) for each country and compared margins.
4. **Key finding.** Tax is **23.0% of reported gross profit** ($13.76M of $59.76M). The reported margin ranks countries exactly by their tax rate: UAE (5% tax) 37.9% at the bottom, UK (20%) 46.0% at the top. Before tax, every country earns **35.6%–36.3%**, and the business as a whole 36.0%, not 41.4%. The Phase 5 conclusion that "the USA has the lowest margin" (Q17) was a tax artefact; that finding has been corrected.
5. **Business implication.** Any decision that compares margin across countries, such as pricing, market priority or country manager targets, would reward high-tax markets and penalise low-tax ones for something the business does not control. Profit is overstated by about a quarter.
6. **Recommended action.** Use **Profit before Tax** and **Margin before Tax %** for comparisons across countries and channels. Both measures are now in the Power BI model and reconciled (R14). Keep the source-defined Gross Profit only to reconcile with the source system, and ask the data owner to confirm the profit definition.
7. **Expected business impact.** No direct revenue. Removes an error of up to 8.1 margin points between countries (46.0% vs 37.9%) from management reporting. This is arithmetic, not an estimate.

## 2. Returns are rising, and half of them are fixable

1. **Business question.** Why is value lost after the sale, and is it getting worse?
2. **Data evidence.** [Q01](sql_analysis.md) (revenue bridge), [Q20](sql_analysis.md) (return reasons), [Q26](sql_analysis.md) (outcome rates by year), [Q27](sql_analysis.md) (2025 bases), [Q23](sql_analysis.md) (retention after a returned first order).
3. **Analytical method.** Share of orders by outcome per year, with a two-proportion z-test against 2021. Returns grouped by reason into operational (damaged, defective, wrong product, late delivery) and customer-driven.
4. **Key finding.**
   - Returns rose from **6.62% of all orders placed (2021) to 7.15% (2025)**. They were flat or higher every year, and 2025 vs 2021 gives z = 2.42. On the dashboard's Return Rate definition (returned ÷ recognised + returned), that is **7.40% → 8.00%**.
   - Returned orders are bigger baskets: AOV $1,392 vs $1,270 (Q01).
   - In 2025, returns took **$2.76M** (1,972 orders). **$1.39M** of that (982 orders, $0.59M profit before tax) was returned for operational reasons.
   - Wrong Product is the largest single reason (13.1%, Q20).
   - Customers whose first order was returned still came back at the normal rate: 60.7% vs 60.0% (Q23). The cost of a return is the lost sale, not a lost customer.
5. **Business implication.** Returns are the largest recurring leak that operations can act on. The rise is small per year but steady, and it falls on the most valuable orders.
6. **Recommended action.**
   - Run a root-cause review of Wrong Product and Damaged/Defective returns by warehouse and supplier. The fields exist in `fact_orders` and `dim_fulfillment`.
   - Set a target of getting back to the 2021 level: Return Rate ≤ 7.4% on the dashboard definition (6.6% of all orders).
   - Put the return rate on the monthly watchlist with a control limit.
7. **Expected business impact.** These are scenarios; they assume the returned customer would have kept the order.
   - **Returns back to 2021's 6.62% of orders placed:** 0.52 points × 27,598 orders placed in 2025 ≈ 144 fewer returns × $1,400 average returned order ≈ **$0.20M net sales a year**, ≈ $86K profit before tax.
   - **10% fewer operational returns:** 98 orders, **$139K net sales**, $59K profit before tax.

## 3. Paid orders are stuck in Pending

1. **Business question.** Are pending orders revenue on its way, or revenue that is lost?
2. **Data evidence.** [Q26](sql_analysis.md), [Q27](sql_analysis.md), [Q01](sql_analysis.md).
3. **Analytical method.** Pending share per order year, and pending orders split by payment status.
4. **Key finding.**
   - 4.7%–5.0% of the orders in **every year, including 2021**, are still Pending, so these orders are stuck, not in progress. The Phase 5 note that pending orders "may still convert" has been corrected.
   - Of the 1,327 pending orders from 2025, **404 ($0.51M) are marked Paid** and 392 ($0.47M) have a failed payment.
5. **Business implication.** A paid order that is never completed is either an unfulfilled customer obligation or a status that was never updated. Both are problems: one for customers, the other for the reliability of revenue reporting. Failed payments are recoverable demand.
6. **Recommended action.**
   - Reconcile the 404 paid-but-pending orders with the order management and payment systems this month, then fulfil, refund or correct each one.
   - Add an automated alert for any order Pending for more than 14 days.
   - Test payment retry and reminder emails for failed payments.
7. **Expected business impact.**
   - **Paid but pending:** up to **$0.51M** of 2025 revenue ($165K profit before tax), if these orders are genuine and are fulfilled. If they are only a status error, the gain is in data accuracy, not revenue.
   - **Failed payments:** each 10% recovered ≈ **$47K net sales** ($15K profit before tax). The recovery rate is unknown until tested.

## 4. Discounts of 40% or more earn almost nothing

1. **Business question.** Do deep discounts pay for themselves?
2. **Data evidence.** [Q16](sql_analysis.md) (margin by discount band, all years), [Q27](sql_analysis.md) (2025 bases), [Q13](sql_analysis.md) (discount rate by category).
3. **Analytical method.** Order lines grouped by discount depth; margin as a ratio of sums; share of loss-making lines (merchandise value below product cost).
4. **Key finding.**
   - Margin falls with every step of discount: before tax, 45.1% at 0–10% down to 2.3% at 40%+ (reported margin: 49.6% to 11.5%, Q16).
   - In 2025, lines at 40%+ brought **$2.09M (7.3% of revenue) but $41K of profit before tax (0.4%)**.
   - 1,438 of those lines lost money, **−$149K** in total.
   - Discount rates are the same in every category (Q13) and every price band (Q22), so discounting is not targeted.
   - The link between discount and margin is arithmetic. Whether customers would still buy at a smaller discount is unknown: the data has no price test.
5. **Business implication.** The deepest discounts buy revenue at almost zero profit, and nearly a third of those lines (29%) are sold below cost.
6. **Recommended action.**
   - Cap discounts at 40% without approval, and block any line priced below product cost.
   - Run a holdout test, with some customers or products capped and some not, to measure how much volume the cap loses before rolling it out.
7. **Expected business impact.** Bounds, not a point estimate:
   - **Worst case**, every 40%+ line lost: −$2.09M revenue (−7.3%) but only **−$41K profit before tax**.
   - **Best case**, the same lines sold at break-even or better: **+$149K profit before tax** a year.
   - Profit is protected in both cases. The test decides how much revenue the cap costs.

## 5. At Risk customers are the clearest win-back pool

1. **Business question.** Which customer segments contribute most revenue, and where is retention effort best spent?
2. **Data evidence.** [Q10](sql_analysis.md) (RFM segments), [Q08](sql_analysis.md) (purchase gaps), [Q11](sql_analysis.md) (concentration), [Q12](sql_analysis.md) (segment labels), [Q27](sql_analysis.md).
3. **Analytical method.** RFM scoring (recency, frequency, monetary, ranked by cumulative distribution) on recognised orders, with segments defined by rules. Pareto curve of customer revenue.
4. **Key finding.**
   - **Champions** (25.3% of customers) hold **36.1% of lifetime sales**.
   - **At Risk** customers (4,986; 20.2%) bought like Loyal customers (5.2 orders, $6,554 average lifetime value) but have been silent for **594 days on average**, far beyond the 216-day median gap between orders (Q08).
   - Revenue is not concentrated: the top 20% of customers hold 39.4% (Q11).
   - The source's segment labels (VIP, Consumer, and so on) do not separate value (Q12), so RFM is the better basis for targeting.
5. **Business implication.** Because the customer base is fixed (only 399 new customers in 2025, Q02), revenue can only be defended by keeping and reactivating existing customers. At Risk customers have a proven buying history and are the cheapest audience to try.
6. **Recommended action.**
   - Send a win-back campaign to At Risk customers, with a randomly held-out control group so the effect can be measured.
   - Send a lighter "next order" reminder to anyone who has been silent for more than 14 months (the normal buying rhythm, Q08).
   - Do not build key-account management: concentration is too low to justify it.
7. **Expected business impact.** Assumes each reactivated customer places one order at the segment's average of $1,267.
   - **Each 1% reactivated:** 50 customers ≈ **$63K revenue**.
   - **At 5%:** 249 customers ≈ **$316K revenue** ≈ $101K profit before tax (2025 ratio 32.0%), before campaign cost.
   - The true rate is only known after the test.

## 6. Products over $500: high revenue, low volume, lowest margin

1. **Business question.** Which products generate high revenue but low order volume?
2. **Data evidence.** [Q22](sql_analysis.md) (price bands), [Q13](sql_analysis.md) (categories), [Q14](sql_analysis.md) (ABC), [Q15](sql_analysis.md) (top products by profit).
3. **Analytical method.** Order lines grouped by the product's list-price band; shares of revenue and units; margin before tax.
4. **Key finding.**
   - The **152 products priced at $500+** (of 1,175) are **12.9% of units but 41.0% of revenue**, at $1,399 per line.
   - Their margin before tax is the lowest, at **29.8%** (under $50: 47.6%).
   - Discount rates are equal across bands, so the gap comes from the cost-to-price ratio.
   - Electronics, the largest category (21.4% of sales), has the lowest margin (Q13). The best-selling product is only 6th on profit (Q15).
5. **Business implication.** A small set of expensive products carries the top line. Stock-outs or price pressure there hurt revenue most, while supplier cost on those items drives profit most.
6. **Recommended action.**
   - Protect availability of class-A $500+ products with safety stock and a stock-out alert.
   - Negotiate supplier cost on the top Electronics items first.
   - Rank products by profit as well as sales on the Product page (already in the Power BI spec).
7. **Expected business impact.** Sensitivity: $500+ merchandise sales average $10.6M a year (Q22, $53.07M over five years), so **each 1 point of margin gained ≈ $106K profit a year**. The size of any cost reduction depends on supplier negotiations not in the data.

## 7. Marketplace fell 7.0% in 2025, but the evidence is borderline

1. **Business question.** Which channels need attention?
2. **Data evidence.** [Q28](sql_analysis.md) (channel change with z), [Q05](sql_analysis.md) (channel performance), [Q27](sql_analysis.md).
3. **Analytical method.** 2025 vs 2024 revenue by channel, split into orders and basket size, with a z-score.
4. **Key finding.**
   - Marketplace lost **$325K (−7.0%)**, driven by **230 fewer orders**; its basket size barely moved (−$8).
   - z = −2.22 passes the usual threshold of 2. With four channels tested, the stricter threshold is about 2.5, so this is **borderline**.
   - The other channels are within normal variation.
   - Margin and AOV are the same in every channel (Q05).
5. **Business implication.** Possibly a real loss of marketplace visibility or competitiveness, possibly noise. Acting hard now risks chasing noise; waiting too long risks a real decline.
6. **Recommended action.** Do a light review now: listing health, marketplace fees and price parity, all outside this dataset. Re-test with Q1 2026 data. Escalate if the decline continues (z below −2.5, or a second year down).
7. **Expected business impact.** Recovering the 2024 level is worth **$325K revenue** and **$90K profit before tax** a year. This is the ceiling, not a forecast.

## 8. Monthly "declines" are within normal variation

1. **Business question.** Why is revenue declining in certain months?
2. **Data evidence.** [Q21](sql_analysis.md) (month-by-month decomposition and z), [Q02](sql_analysis.md)–[Q04](sql_analysis.md) (trend and seasonality).
3. **Analytical method.** For each month, 2025 vs 2024 change split into a volume effect (Δ orders × 2024 AOV) and a basket effect (2025 orders × Δ AOV). z-score = change ÷ standard error of the difference between two sums of orders.
4. **Key finding.**
   - Six months of 2025 were below 2024; the largest falls were October (−$133K, −5.5%) and May (−$121K, −5.7%).
   - **None of the declines is beyond normal variation (every |z| ≤ 1.27).** Jan, Feb, May and Oct fell through smaller baskets; Apr and Jun through fewer orders.
   - Only August's rise (z = 2.06) passes 2, and one such month in twelve is expected by chance.
   - Revenue is flat year on year: −2.0% to +0.7% a year (Q02). November and December carry 25% of the year (Q04).
5. **Business implication.** Investigating every weak month wastes management time and can trigger discounting in response to noise, which insight 4 shows is costly.
6. **Recommended action.** Add control limits to the monthly YoY chart: ±2 standard errors, about **±$210K (±10%) for a normal month**. Only investigate a month that breaks them, or three months in a row on the same side. Report YTD alongside the monthly figure.
7. **Expected business impact.** No direct revenue: fewer false alarms and no reactive discounting. Not quantifiable from this data.

## 9. Nothing in the first order predicts whether a customer comes back

1. **Business question.** Which factors are associated with customer retention?
2. **Data evidence.** [Q23](sql_analysis.md) (365-day retention by first-order factor), [Q09](sql_analysis.md) (cohorts), [Q08](sql_analysis.md) (repeat purchase).
3. **Analytical method.** For customers with at least a year of follow-up (24,707), the share with a recognised order within 365 days of the first order, per level of each factor, with 95% confidence intervals.
4. **Key finding.**
   - **60.0%** come back within a year. **No factor moves that rate beyond its confidence interval:**
     - sales channel: 59.1%–60.5%
     - coupon: 61.2% with, 59.7% without (intervals overlap)
     - delivery status: 60.0% whether delayed, early or on time
     - rating: 59.4% (1–2 stars) vs 60.3% (4–5 stars)
     - order outcome: even a returned or cancelled first order (60.7%, 60.4%)
   - Cohort retention is also flat over time (Q09).
   - This is an **absence of association**. It does not prove these factors never matter: a real business's data may show effects that this simulated data does not.
5. **Business implication.** Retention cannot be targeted using these fields. Spending on a better first experience (faster delivery, a first-order coupon) in order to raise retention has no support in this data.
6. **Recommended action.** Do not fund retention initiatives on the assumption that these levers work. Test them: randomise the first-order coupon or a post-purchase follow-up and measure 365-day retention. Start collecting data the dataset lacks, such as browsing, email engagement and customer-service contacts.
7. **Expected business impact.** None can be sized from the data. As context, each 1 point of retention applies to few customers now, because only 399 customers were new in 2025 (Q02).

## 10. No market shows real growth

1. **Business question.** Which geographic areas have the strongest growth potential?
2. **Data evidence.** [Q24](sql_analysis.md) (country trend, CAGR and 2025 z), [Q17](sql_analysis.md), [Q18](sql_analysis.md) (states).
3. **Analytical method.** Compound annual growth 2021–2025 per country; z-score of the 2025 change.
4. **Key finding.**
   - Compound growth runs from −2.6% a year (Australia) to +1.8% (India).
   - The USA, **57.7% of revenue**, is at −0.5% a year.
   - UAE's +11.3% in 2025 is not significant (z = 1.45) and followed a 7.5% fall in 2024.
   - India's growth is one jump in 2022 (+15.0%), then a 4.7% fall in 2025.
   - Within countries, revenue is spread evenly across states (Q18).
5. **Business implication.** The revenue history gives no market a claim to extra investment. "Growth potential" has to come from information outside this dataset.
6. **Recommended action.** Do not reallocate budget on these trends. To choose a growth market, add external data (market size, online penetration, competitor share) and spend data, then run a market test. Compare markets on Margin before Tax % (insight 1), not reported margin.
7. **Expected business impact.** Not quantifiable from this data. The value is avoiding a reallocation based on noise.

## 11. Late deliveries go with lower ratings, but not with lower retention

1. **Business question.** How does delivery performance relate to customer satisfaction and repeat purchase?
2. **Data evidence.** [Q19](sql_analysis.md) (delivery by shipping method), [Q23](sql_analysis.md), [Q27](sql_analysis.md).
3. **Analytical method.** On-time rate and ratings by shipping method and delivery status; retention by first-order delivery status.
4. **Key finding.**
   - About **15% of orders arrive late with every shipping method**, including Same Day.
   - Late orders average a rating of **3.2–3.3 vs 3.7** for on-time ones, with 3.3%–3.9% negative reviews vs about 0.2%.
   - Yet customers whose first order was late come back as often (60.0%, Q23).
   - In 2025, 3,351 recognised orders ($4.25M) arrived late.
   - The rating gap is an **association**; this data cannot show that lateness causes it.
5. **Business implication.** Paying for faster shipping does not buy reliability. Late delivery hurts visible ratings, which affect marketplace ranking and new-customer conversion (outside this data), even though repeat purchase in this data is unaffected.
6. **Recommended action.** Hold carriers to an on-time service level by method, since Same Day is as late as Standard. Review whether premium shipping prices are justified, and track on-time rate weekly.
7. **Expected business impact.** If late orders were rated like on-time ones, the average rating would rise by about **+0.08 stars** (≈ 15% of orders × ≈ 0.5-star gap, from Q19). This is an upper bound that assumes the association is causal. No revenue effect can be sized, because retention shows no link (Q23).

---

## Metrics that require management attention

A watchlist for the Executive page. Thresholds are proposals, based on the variation measured above.

| Metric | 2025 | Trend / test | Watch threshold | Source |
|---|---|---|---|---|
| Return Rate (dashboard definition) | 8.00% | Up from 7.40% in 2021, z = 2.42 | > 7.8% for a quarter | Q26 |
| Paid orders still Pending | 404 ($0.51M) | Same pattern every year | Any order Pending > 14 days | Q26, Q27 |
| Share of revenue at 40%+ discount | 7.3% | Loss-making lines −$149K | > 5% of revenue; any line below cost | Q16, Q27 |
| Margin before Tax % | 36.0% | Replaces reported 41.4% | Country gap > 2 points | Q25 |
| Marketplace orders | −230 vs 2024 | z = −2.22 (borderline) | Second year down or z < −2.5 | Q28 |
| Monthly net sales YoY | −0.4% for the year | No month beyond ±2 SE | ±$210K (±10%) a month | Q21 |
| At Risk customers | 4,986 (20.2%) | — | Segment size rising quarter on quarter | Q10 |
| On-time delivery | ≈ 85% | Same for every method | < 85% for any method | Q19 |

## Limits of this analysis

- **Simulated data.** Flat revenue, even retention across all factors and even regional spread are typical of generated data. On real data the same queries will find more structure, and the same noise checks will be needed to tell structure from chance.
- **No costs or spend.** There is no marketing spend, campaign cost, carrier cost or operating cost, so impacts are gross. Return on ad spend cannot be calculated (Q06). The acquisition-cost field is implausible: lifetime profit is 54–59 times acquisition cost (Q12).
- **No experiments.** Every recommendation that changes customer behaviour (discount cap, win-back, payment retry) includes a test, because the data can only show associations.
- **Unexplained source labels.** `Default_Campaign` (19,028 orders, Q07) and the profit definition (insight 1) need confirmation from the data owner.
- **Multiple comparisons.** Many z-scores were computed. Single results near 2 (August, Marketplace) are treated as borderline, not as proven.

## Reproduce

```bash
python -m src.run_analysis --check
```

This runs all 28 queries against the warehouse, regenerates `docs/sql_analysis.md` and fails if a query errors or a finding is missing.
