# Technical interview questions and suggested answers

Ten questions an interviewer is likely to ask about this project, with answers grounded in what the repository actually does. Each answer is about 45–60 seconds spoken. The **Show** line points to the file to open if you are screen-sharing; **Follow-up** is the next question to expect.

---

## 1. Why did you build two fact tables instead of one?

Because the business process has two natural grains. Delivery days, customer rating, return reason and coupon exist **once per order**, while product, quantity and discount exist **per order line**. If I put everything at line level, every order-level measure would repeat on each line. An order with three lines would count its rating three times, and the average rating would be weighted by basket size. So `fact_orders` holds one row per order (138,116) and `fact_sales` one row per line (397,569), and both share the same nine dimensions. A question like "revenue by product category and channel" uses `fact_sales`; "average delivery days by country" uses `fact_orders`.

**Show:** `warehouse/star_schema.png`, `docs/data_warehouse.md` §2
**Follow-up:** "How do you combine them in one report?" → Drill across: aggregate each fact separately by a shared dimension, then combine. Never join fact to fact (question 3).

## 2. The order lines didn't add up to the order total. How did you fix that?

First I decided which side was the truth. The order header matched the publisher's own revenue figure to the cent, so the header won. On the 11,226 orders that didn't reconcile (8.1%), I allocated each header amount to its lines in proportion to the lines' original net sales.

Two details matter:
- **Exact cents.** I split in integer cents with the largest-remainder method, so the lines sum exactly to the header, not approximately.
- **One factor per line.** Every component (gross, discount, tax, cost) uses the same factor, so a line can never end up with a discount larger than its gross.

Correct orders keep their source lines untouched, and the original values stay in `source_*` columns. I also checked the side effect: product rankings were practically unchanged (rank correlation 0.9999; the top 10 were identical).

**Show:** `docs/data_quality_report.md` §3, `allocate_cents` in `src/clean.py`
**Follow-up:** "Did you get it right first time?" → No: two earlier versions were wrong. One redistributed money between lines of correct orders, which I caught by checking example records. The other produced 458 lines with a discount above gross, which a rule caught. Both now have permanent rules and tests. (This is a good answer: it shows how you validate.)

## 3. How do you prevent double counting?

Three safeguards:
1. **Every dimension key is unique**, enforced by primary keys and a rule, so a fact-to-dimension join can never multiply rows.
2. **The facts are never joined to each other.** I measured what that would do: summing order revenue after joining `fact_orders` to `fact_sales` gives $498M instead of $144M, 3.46× too high. In Power BI there is no relationship between the facts.
3. **Line amounts sum exactly to order amounts**, so either fact returns the same revenue. A rule checks this on every load.

Non-additive measures (margin %, average rating) are always recomputed from sums, never summed.

**Show:** `docs/data_warehouse.md` §5
**Follow-up:** "What's a fan-out trap?" → A one-to-many join repeats the "one" side's values once per row on the "many" side, so summing them inflates the total.

## 4. Did you use slowly changing dimensions?

SCD Type 1 everywhere, deliberately. I checked the source for attribute history and found none: each customer and product appears once with one set of attributes. Type 2 would add `valid_from`/`valid_to` columns that track nothing. The design is ready for it, though: the upsert already detects changed attributes with `IS DISTINCT FROM`, and facts point at surrogate keys, so switching `dim_customer` to Type 2 means adding the validity columns and inserting a new row on change instead of updating.

**Show:** `docs/data_warehouse.md` §4, `sql/05_load_dw.sql`
**Follow-up:** "When would Type 2 matter here?" → For example, if a customer moves from Consumer to VIP segment: Type 1 rewrites their past revenue into VIP; Type 2 keeps old orders in Consumer.

## 5. How does the pipeline avoid reloading everything each time?

Incremental at three levels:
1. **File level:** each source file's SHA-256 is compared with the manifest; unchanged files are not reloaded.
2. **Pipeline level:** a fingerprint of the inputs *and* the transformation code. If neither changed and the warehouse exists, cleaning and loading are skipped. A code change forces a rebuild even when the data didn't change.
3. **Row level:** `INSERT … ON CONFLICT DO UPDATE … WHERE (…) IS DISTINCT FROM (…)` writes only rows that actually changed.

Measured: a full build takes 67 s, a rerun with no change 4 s, and renaming one product rewrote exactly one dimension row and zero fact rows. An advisory lock stops two runs overlapping, and exit codes (0 OK, 1 data-quality failure, 2 error) let a scheduler react.

**Show:** `docs/etl_pipeline.md`
**Follow-up:** "Why is staging rebuilt fully?" → Cleaning 400K lines takes about 35 s. Making it incremental would add complexity for little gain at this size; I documented that trade-off.

## 6. How do you know the dashboard numbers are correct?

Every Power BI measure has a SQL twin. `src/powerbi_reconciliation.py` runs the SQL against the warehouse and writes the values the report must show. There are 14 checks: headline KPIs, by year, by channel, by country, RFM segments, cohorts, and a slicer combination (Mobile App in 2025) where both facts must agree. Each check also comes with a DAX query to run in Power BI's DAX query view, so the comparison is number to number, money to the cent. The KPI definitions are locked in one document, and both the SQL views and the DAX implement them. A test also fails if the DAX references a column or measure that doesn't exist.

**Show:** `dashboard/reconciliation.md`, `dashboard/measures.dax`
**Follow-up:** "What if they don't match?" → Usually a filter context issue (for example a missing KEEPFILTERS or an unmarked date table) or a relationship direction. The check tells you which number and which slice is wrong.

## 7. Show me a window function you used and why.

Two examples:
- **Year-over-year by month uses `LAG(net_sales, 12)` over a gap-free month spine**: every calendar month taken from the date dimension (itself generated with `generate_series`), not only months that had sales. Without the spine, a month with no sales would make `LAG(12)` compare against the wrong month.
- **RFM scoring uses `cume_dist()` rather than `ntile(5)`.** `ntile` splits tied customers arbitrarily across buckets: two customers with identical order counts could get different frequency scores. `cume_dist` gives ties the same score.

I also benchmarked a correlated subquery against `LAG()` for "previous order per customer": 219 ms vs 98 ms, because the window sorts once instead of doing 138K index lookups.

**Show:** `sql/07_mart_views.sql`, `docs/query_optimization.md` (scenario 4)
**Follow-up:** "Difference between `RANK`, `DENSE_RANK` and `ROW_NUMBER`?" → Ties: RANK leaves gaps after a tie, DENSE_RANK doesn't, and ROW_NUMBER breaks ties arbitrarily.

## 8. How did you optimise queries?

I measured before and after with `EXPLAIN ANALYZE` on six scenarios, including one where I expected no gain:
- A **composite index** `(customer_key, order_ts)` took the customer drill-through from 7.0 ms to 0.01 ms (sequential scan → index scan).
- **Materialising the RFM view** made it 20× faster (109 ms → 5 ms), at the cost of refreshing it on each load.
- **Monthly revenue over the whole table was 32 ms with or without indexes**, because it reads every row anyway.

The lesson I'd stress: indexes help selective lookups, not full-table aggregations, so I don't add them by default.

**Show:** `docs/query_optimization.md`
**Follow-up:** "Downside of indexes?" → Slower writes and more storage; each one must earn its place.

## 9. Revenue dropped in several months. How did you decide whether it mattered?

I tested whether each change was bigger than normal variation. For each month, 2025 vs 2024, z = change ÷ √(Σ order² in 2024 + Σ order² in 2025). That is the standard error of a difference between two sums of independent orders. Every decline had |z| ≤ 1.27, well within noise. Only August's *rise* passed 2 (z = 2.06), and with 12 months tested, one such result is expected by chance.

I also split each change into a volume effect and a basket-size effect, so a real decline would show its cause. The recommendation was control limits on the monthly chart (about ±$210K) instead of investigating every dip.

**Show:** Q21 in `docs/sql_analysis.md`
**Follow-up:** "Isn't that over-engineering for a dashboard?" → It prevents a costly reaction to noise, such as an unplanned discount campaign, which another finding showed earns almost no profit.

## 10. How did you design the data-quality checks?

Each rule is a SQL query in a catalogue file with metadata: an ID, a layer, a severity (ERROR stops the pipeline; WARN is monitored) and a threshold. There are 46 rules: 24 on staging, 13 on the warehouse and 9 on the reporting layer. They cover keys, referential integrity, valid ranges, business formulas (lines sum to header), reconciliation between layers, and volume (rejects stay under 1% of each source table). Results go to `audit.dq_results` on every run.

The part I'd highlight is that **the rules are tested**: tests deliberately corrupt data inside a rolled-back transaction and assert that the right rule fires. A rule that never fails proves nothing.

**Show:** `sql/03_data_quality.sql`, `tests/test_validate.py`
**Follow-up:** "Example of a rule catching a real problem?" → The allocation defect in question 2 (458 lines with discount above gross), and the double-counted returning customers below.

---

## Harder questions to be ready for

**"The data is simulated. Why should I trust any of this?"**
The engineering is real: the pipeline, model, checks and reconciliation would work the same on production data. I present findings as "what this dataset shows", and some of them are honest nulls (no retention driver, no growing market), which is typical of simulated data. I didn't dress those up.

**"Tell me about a mistake you made in this project."**
Pick one:
- I defined Returning Customers as "customers with an order number above 1". Building the monthly view showed this double counted 926 customer-months: customers whose first and second order fell in the same month counted as both New and Returning. I redefined it as Active − New and documented the change.
- I first concluded that the USA had the lowest margin. Later I found the profit field included sales tax, so I corrected the earlier finding instead of keeping the more interesting story.

**"Why no dbt or Airflow?"**
Four steps and one daily batch don't justify a scheduler service. Plain SQL files run with `psql` alone. At more sources or more contributors, I'd move the models to dbt for its dependency graph and model tests. The trade-offs are in `docs/data_architecture.md`.

**"No recursive CTE?"**
The data has no hierarchy (flat categories, no referrals or org chart), and the date spine is simpler with `generate_series`. I'd use one for something like a category tree or a bill of materials.

**"What would you do with another month?"**
Build and sign off the Power BI report. Get cost and marketing-spend data so impact becomes return on investment. Run the discount-cap test to measure how much volume a 40% cap really costs.
