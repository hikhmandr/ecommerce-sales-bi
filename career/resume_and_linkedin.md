# Resume bullets and LinkedIn description

Every figure below is measured in this repository; the source is listed under each bullet so you can answer "how do you know?" in an interview. The dataset is simulated, so the bullets describe what you **built, measured and identified**, never business results that happened ("increased revenue by…"). Claiming realised impact from simulated data is the fastest way to lose credibility with a technical interviewer.

## Resume bullets

Use 3–5. Bullet 4 is written for after the Power BI report is built; until then use **4a**.

1. **Built an end-to-end BI pipeline** (Python, PostgreSQL, SQL) that turns 4 raw CSV files (138K orders, 398K order lines) into a star-schema warehouse with 2 fact tables and 9 conformed dimensions, loaded by one idempotent, incremental command (full build 67 s; unchanged rerun 4 s).
   *Source: docs/data_warehouse.md, docs/etl_pipeline.md (measured runs)*

2. **Designed 46 automated data-quality rules** (40 blocking) across staging, warehouse and reporting layers. The checks found that 8.1% of orders had line items not matching the order total ($15.3M gap); I fixed this with a cent-exact proportional allocation that keeps product rankings unchanged (rank correlation 0.9999).
   *Source: docs/data_quality_report.md*

3. **Reconciled every reporting layer to the cent**: both fact tables, the SQL reporting views and the Power BI model return the same $144.2M revenue. 14 documented DAX-to-SQL checks guard the dashboard, and a test catches the fact-to-fact join that would have overstated revenue 3.46×.
   *Source: docs/data_warehouse.md §5, dashboard/reconciliation.md*

4. **Built a 5-page Power BI dashboard** (Import mode, read-only PostgreSQL login, 48 DAX measures with time intelligence) covering executive KPIs, sales, customer RFM and cohorts, product Pareto and geography, with all KPIs reconciled to the warehouse.
   *Use only after the report is built and the 14 checks pass.*

   4a. **Specified a 5-page Power BI model**: 48 DAX measures, Power Query for 14 tables, page wireframes and 14 SQL reconciliation targets, with automated tests that every column and measure the DAX references exists.
   *Source: dashboard/*

5. **Turned 28 SQL analyses into 11 recommendations**, each with evidence, a significance test and the value at stake. Found that the source's profit figure included sales tax (23% of reported profit) and that country margin gaps were a tax artefact; sized 2025 returns at $2.8M (half of them operational) and showed that 40%+ discounts earned 7.3% of revenue but 0.4% of profit.
   *Source: docs/business_insights.md, sql/08_analytical_queries.sql (Q25, Q27)*

**Optional, for analytics-engineering roles:**

- Cut drill-through query time from 7 ms to 0.01 ms with targeted indexes and RFM segmentation 20× with a materialized view, and documented a control case where indexes did not help (`EXPLAIN ANALYZE` before and after).
  *Source: docs/query_optimization.md*

**Skills line:** SQL (PostgreSQL: window functions, CTEs, query tuning) · Python (pandas, SQLAlchemy) · dimensional modelling (Kimball) · Power BI (DAX, Power Query) · data quality · ETL · pytest · Git/GitHub Actions

## LinkedIn project description

**Title:** E-Commerce Sales BI: Data Warehouse & Power BI

**Description** (about 1,300 characters; LinkedIn allows 2,000):

> An end-to-end business intelligence project, from raw CSV files to decisions, built the way a production BI team would.
>
> **The problem:** in a public e-commerce dataset (simulated, 2021–2025: 138K orders, 25K customers), order totals did not match their line items, and the precomputed customer metrics were wrong. No report built on it could be trusted.
>
> **What I built:**
> • A Python ETL pipeline: incremental and idempotent, with 46 automated data-quality checks and a full audit trail
> • A PostgreSQL star schema with two fact tables at different grains and 9 conformed dimensions
> • A SQL reporting layer (KPIs, RFM, cohorts, Pareto) and 28 analytical queries
> • A Power BI model with 48 DAX measures and 14 checks that tie every dashboard number to the warehouse, to the cent
>
> **What I found:** the dataset's "profit" included sales tax (23% of it), which made low-tax countries look less profitable than they were. Returns are rising and half are operational. Discounts of 40% or more brought 7.3% of revenue but only 0.4% of profit. Just as important, several apparent revenue "declines" turned out to be normal variation once tested statistically.
>
> Every number traces back to a query and its real output.
>
> Tools: Python · PostgreSQL · SQL · Power BI · pytest · GitHub Actions

**Skills to tag:** SQL, PostgreSQL, Python, Power BI, Data Warehousing, Dimensional Modeling, ETL, Data Quality, DAX

**Media to attach:** the presentation PDF, the architecture diagram, and (once built) the Executive Overview screenshot.

## Short versions

- **One line (resume headline or portfolio card):** End-to-end BI project: Python ETL → PostgreSQL star schema → SQL analytics → Power BI, with 46 data-quality checks and every KPI reconciled to the cent.
- **Two sentences (cover letter):** I built an end-to-end BI project in which a messy e-commerce dataset becomes a reconciled PostgreSQL warehouse, a Power BI model and 11 costed recommendations. It shows how I work: I make the numbers trustworthy first, then test whether a finding is real before I recommend acting on it.
