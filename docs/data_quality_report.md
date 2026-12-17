# Data Cleaning & Quality Report (Phase 3)

How raw data becomes the trusted **staging** layer, the decisions behind each rule, and the evidence that the result is correct. All figures come from [`notebooks/02_data_quality_analysis.ipynb`](../notebooks/02_data_quality_analysis.ipynb) and `audit.dq_results`.

## 1. Pipeline so far

```
data/raw/*.csv ──extract.py──▶ raw.*  (TEXT, checksummed) ──clean.py──▶ staging.* (typed, constrained)
                                                               │
                                                               ├─▶ audit.rejected_records  (rows failing a rule + reason)
                                                               └─▶ validate.py ──▶ audit.dq_results (24 staging rules)
```

| Command | What it does | Idempotent? |
|---|---|---|
| `python -m src.extract` | Lands CSVs as TEXT after checksum and row-count checks | Yes: unchanged files are skipped |
| `python -m src.clean` | Types, cleans, applies rules, allocates, and replaces staging in **one transaction** | Yes: a rerun produced byte-identical tables (MD5 of all 4 tables) |
| `python -m src.validate` | Runs the rule catalogues `sql/03_data_quality.sql` (staging) and `sql/06_dw_quality.sql` (warehouse); exits 1 if an ERROR rule fails | Yes: read-only, appends results |

## 2. Decisions taken (approved before implementation)

| # | Decision | Why |
|---|---|---|
| D1 | **Order header is the revenue source of truth** | It reproduces the publisher's total ($177,134,263.74) to the cent; line totals over-state it by $15,264,613.55 |
| D2 | **For the 11,226 unreconciled orders, header amounts are allocated to lines in proportion to each line's source net sales**; reconciled orders keep their source lines | Product analysis keeps all 138,116 orders, and product totals add up to company revenue |
| D3 | **Recognised revenue = Completed orders only**; Returned, Cancelled and Pending are kept but excluded | A conservative, standard definition. A bridge to the publisher's all-status total is documented (section 6). |
| D4 | **SCD Type 1 for all dimensions** | The data has no attribute history (0 changes found). SCD2 would track nothing real. |
| D5 | **Amounts treated as one reporting currency**; `currency` kept as a label | Values have the same scale in all 7 currencies (DQ-03); FX conversion would distort them |
| D6 | **Stale precomputed customer metrics dropped** | Wrong on 37.85% of rows (DQ-02); recomputed from history in the warehouse |

## 3. Proportional allocation (D2): method

**Reconciled orders (126,890 orders, 336,313 lines):** lines keep their source values exactly, on every money column. They already sum to the header, so there is nothing to fix (rule `STG_REC_04`, exact comparison of all 7 money columns: 0 lines changed).

**Unreconciled orders (11,226 orders, 61,256 lines):**

```
weight_i               = source_net_sales_i / Σ source_net_sales (lines of the order)
allocated_component_i  = header_component × weight_i      for gross, discount, tax, shipping, cost
net_sales_i            = gross_i − discount_i + tax_i + shipping_i       (derived)
profit_i               = net_sales_i − shipping_i − cost_i               (derived, source definition)
```

- **Cent-exact.** Components are split in integer cents with the *largest-remainder* method (`allocate_cents` in `src/clean.py`), so each one sums **exactly** to the header. Net and profit are derived, and the header formulas hold to the cent on all 138,116 orders, so net and profit also sum exactly to the header (`STG_REC_02`, all 7 columns).
- **Consistent lines.** One factor per line for all components means a line can never have a discount larger than its gross or a negative amount (`STG_RULE_09`). The source formulas hold exactly on every line (`STG_RULE_08`).
- **Audit trail.** The original line values stay in `source_*` columns, and `is_allocated` marks the 61,256 adjusted lines.
- **Units are not allocated.** `quantity` stays as recorded on the line. Unit counts for the 11,226 orders therefore come from the lines, not the header, which is documented as a known limit.

### How the method was arrived at (two defects caught by the rules)

1. **First version:** every line, including reconciled orders, was scaled by its net share. Net sales stayed exact, but gross, discount, tax and cost were **redistributed between lines of correct orders**. For example, `ORD-301242` line 1's profit changed from 172.12 to 128.42. The rule at the time only compared net sales, so it passed. The problem was found in Phase 4 when checking example records against the source. **Fix:** reconciled orders keep their source lines, and `STG_REC_04` now compares all 7 money columns exactly.
2. **Second attempt:** each component was allocated by its own source share. Reconciled orders were then exact, but the mismatched orders produced **458 impossible lines** (discount above gross), because components scaled by different factors. The new rule `STG_RULE_09` caught it on the first run. **Fix:** one factor per line on unreconciled orders (the method above).

**Does allocation bias product analysis?**

| Measure | Result |
|---|---|
| Largest change in any category's revenue share | 0.03 percentage points |
| Top-10 products, source vs allocated ranking | 10 of 10 identical |
| Top-50 products | 47 of 50 identical |
| Rank correlation of all 1,175 products | 0.9999 |
| Overall profit margin | 42.99% (equal to the header; source lines: 42.98%) |
| Largest change in a category's profit margin | 0.80 pp (Grocery: 55.14% → 54.34%) |

Revenue rankings and shares are unaffected. Category **margins** shift by up to 0.8 pp, because allocated orders take their header's discount and cost mix (the header is the source of truth). Margin comparisons between categories that differ by less than about 1 pp should be read with that in mind.

![Allocation by category](images/allocation_by_category.png)

## 4. Cleaning rules (`src/clean.py`)

A row that fails a rule goes to `audit.rejected_records` with the rule id, reason and full record. Rejections **cascade**: a rejected product rejects its line, and a rejected line rejects its whole order, so headers and lines never go out of step.

| Area | Rules |
|---|---|
| Keys | missing key, duplicate key, FK customer, FK order, FK product |
| Types | every numeric and timestamp parsed strictly; unparseable means rejected, never coerced |
| Domains | order_status ∈ {Completed, Returned, Cancelled, Pending}; payment_status ∈ {Paid, Pending, Failed, Refunded} |
| Ranges | age 18–100; price > 0; quantity > 0; money ≥ 0; discount ≤ gross; discount rate 0–1; rating 1–5; delivery days ≥ 0; no future dates |
| Formulas | net = gross − discount + tax + shipping; profit = net − shipping − cost; line gross = qty × price |
| Standardisation | trim and collapse spaces; blank → NULL; names in Title Case; postal codes kept as text (**2,376** leading zeros preserved) |
| Derivations | `delivery_status` from days vs estimate (DQ-07); `line_number`; `is_header_reconciled`; `is_revenue_recognised`; `has_status_conflict` |
| Dropped fields | stale customer metrics, customer attributes duplicated on orders (identical to master), `return_status` (redundant), `profit_margin_percentage` (derived) |

**Result on this dataset: 0 rows rejected.** The source passed every record-level rule. The DQ issues are structural (see section 5), not bad values. The rules are still exercised by unit tests on purpose-built bad data.

> Bug found and fixed during this phase: on pandas 3, comparing a missing value returns `<NA>`. The first version treated `<NA>` as a failure and wrongly rejected all 24,557 orders without delivery data. The reject helper now treats `<NA>` as "rule not applicable", and a regression test pins this behaviour.

## 5. Rule catalogue results (staging: 24 / 24 passed)

| Rule | Severity | Protects | Violations |
|---|---|---|---:|
| STG_VOL_01 / 02 | ERROR | raw = staging + rejected (orders / lines) | 0 / 0 |
| STG_VOL_03 | ERROR | every order has lines | 0 |
| STG_VOL_04 | ERROR | rejects ≤ 1% of each source table (added in Phase 6: a spike means a broken file) | 0 |
| STG_REC_01 | ERROR | staging net sales = raw net sales | 0 |
| STG_REC_02 | ERROR | Σ allocated lines = header, all 7 money columns, every order | 0 |
| STG_REC_03 | ERROR | header total = publisher Total Revenue | 0 |
| STG_REC_04 | ERROR | reconciled orders unchanged on all 7 money columns (exact) | 0 |
| STG_REC_05 | ERROR | allocation weights sum to 1 per order | 0 |
| STG_RULE_01 | ERROR | header net formula | 0 |
| STG_RULE_02 | ERROR | line profit formula | 0 |
| STG_RULE_03 | ERROR | revenue recognised ⇔ Completed | 0 |
| STG_RULE_04 | ERROR | delivery and rating present ⇔ Completed | 0 |
| STG_RULE_05 | ERROR | return reason present ⇔ Returned | 0 |
| STG_RULE_06 | ERROR | line price = catalog price | 0 |
| STG_RULE_07 | ERROR | order dates within 2021–2025 | 0 |
| STG_RULE_08 | ERROR | line net formula holds exactly after allocation | 0 |
| STG_RULE_09 | ERROR | no allocated line with a negative amount or discount > gross | 0 |
| DQ_01 | WARN ≤ 11,226 | unreconciled source orders (handled by D2) | 11,226 |
| DQ_04 | WARN ≤ 9,462 | returned orders marked "Cancelled" for delivery | 9,462 |
| DQ_05 | WARN ≤ 1,997 | Pending orders marked Paid | 1,997 |
| DQ_06 | WARN ≤ 87 | same product twice in one order | 87 |
| DQ_07 | WARN ≤ 511 | source delivery label corrected | 511 |
| INFO | INFO ≤ 89 | customers without orders | 89 |

WARN thresholds equal the Phase 2 baseline. A known issue is accepted, but the pipeline flags it if it gets **worse** in a new source version.

**The rules are proven to fire.** `tests/test_validate.py` corrupts staging inside a transaction (shifts one line by 1 cent, recognises a cancelled order, deletes a return reason, removes an order's only line), asserts the matching rule detects it, then rolls back.

## 6. Revenue bridge

| Order status | Orders | Net sales |
|---|---:|---:|
| **All statuses (publisher "Total Revenue")** | 138,116 | **177,134,263.74** |
| − Returned | 9,462 | 13,172,674.79 |
| − Cancelled | 8,398 | 11,356,479.77 |
| − Pending | 6,697 | 8,409,270.68 |
| **= Recognised revenue (Completed)** | **113,559** | **144,195,838.50** |

![Revenue bridge](images/revenue_bridge.png)

The dashboard will report **recognised revenue** and show this bridge, so the difference from the publisher's figure is explained, not hidden.

## 7. Known limitations carried forward

- **Simulated data.** Patterns (flat yearly volume, uniform warehouse volumes) reflect the generator, not a market.
- **Allocation is a modelling choice.** It keeps totals correct, but the true line amounts for the 11,226 orders are unknown, and category margins can shift by up to 0.8 pp.
- **Delivery fields** are unavailable for Returned orders (DQ-04), so delivery KPIs cover Completed orders only.
- **Geography** is reliable to country/state only; city names are generated.
