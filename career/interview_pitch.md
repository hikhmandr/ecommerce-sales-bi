# Two-minute interview presentation

About 290 words: two minutes at a calm speaking pace. Use it to answer "Walk me through a project you're proud of." Bold words are the beats to remember; the rest can be said in your own words. If you have a screen, open the [presentation](../presentation/ecommerce_sales_bi.pdf). Slide numbers are in brackets.

---

**The problem (20 s).** [2] I took a public e-commerce dataset, five years of orders across seven countries, and treated it like a client's data. The first thing I found was that it couldn't be trusted: on 8% of orders, the line items didn't add up to the order total, a $15 million gap, and the customer metrics in the export were wrong on over a third of rows.

**What I built (40 s).** [3, 5] So before any dashboard, I built the foundation. A **Python pipeline** loads the files, cleans them and runs **46 data-quality checks**; if a blocking check fails, the load stops. Where order lines didn't match, I allocated the order total back to the lines in exact cents. On top of that sits a **PostgreSQL star schema** with two fact tables, one at order level and one at line level, so order-level measures like ratings are never double counted. The pipeline is incremental: a rerun with no changes takes four seconds instead of sixty-seven.

**How I know it's right (25 s).** [6] The same revenue, $144,195,838.50, comes out of both fact tables and the reporting views, and I wrote **14 reconciliation checks** that pair each Power BI measure with the SQL that must produce the same number.

**What I found (35 s).** [9–12] The most useful finding was that the dataset's **profit included sales tax**, 23% of it, which made low-tax countries look less profitable when they weren't. I also found that returns are rising, half of them for fixable reasons, and that 40%-plus discounts bring 7% of revenue but almost no profit. And I **tested before recommending**: the months that looked like declines were within normal variation, so I recommended control limits rather than a reaction.

**Close (10 s).** Every recommendation states its evidence and the value at stake, and everything rebuilds with one command. Happy to go deeper on any part.

---

## Delivery notes

- **Lead with the problem, not the tools.** Interviewers remember "the numbers didn't add up" more than "I used PostgreSQL".
- **Say "simulated" once, early, if asked about the data.** For example: "It's a simulated public dataset, so I present the findings as what this data shows, and the engineering as the real deliverable." Owning this builds trust.
- **Have one deep dive ready for each audience:**
  - Analytics or BI lead: the reconciliation checks and the tax finding.
  - Data engineer: incremental loading and the allocation method.
  - Business stakeholder: the recommendations slide and the value at stake.
- **If Phase 7 isn't finished yet, don't claim a built dashboard.** Say "I designed the Power BI model and its reconciliation tests; the report build is the next step."

## 30-second version

> I took a messy public e-commerce dataset where order totals didn't match their line items, and built a Python pipeline and a PostgreSQL star schema with 46 automated quality checks, so every number reconciles to the cent across the warehouse and Power BI. Then I turned 28 SQL analyses into 11 recommendations, each with a significance test and the value at stake. The biggest catch was that the reported profit included sales tax, which distorted every country comparison.
