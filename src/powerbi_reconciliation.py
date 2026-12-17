"""Expected values for the Power BI report, computed in SQL.

Each check pairs a DAX query (run in Power BI Desktop's DAX query view) with the
SQL that computes the same numbers from the warehouse. This script runs the SQL
and writes:

  dashboard/reconciliation.md          expected values, one table per check
  dashboard/reconciliation_queries.dax all DAX queries, ready to paste and run

A Power BI measure is accepted when its DAX output equals the SQL value
(money to the cent, ratios to 4 decimals).

Usage:  python -m src.powerbi_reconciliation
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import text

from src.config import PROJECT_ROOT
from src.run_analysis import to_markdown
from src.utils import get_engine, get_logger

log = get_logger("powerbi_reconciliation")
OUT_DIR = PROJECT_ROOT / "dashboard"


@dataclass(frozen=True)
class Check:
    check_id: str
    title: str
    page: str
    dax: str
    sql: str


CHECKS = [
    Check("R1", "Headline KPIs, all time, no filters", "Executive Overview",
          """EVALUATE
ROW (
    "Net Sales", [Net Sales], "Merchandise Sales", [Merchandise Sales],
    "Gross Profit", [Gross Profit], "Profit Margin %", [Profit Margin %],
    "Orders", [Orders], "AOV", [AOV], "Discount Rate", [Discount Rate],
    "Active Customers", [Active Customers], "Units", [Units]
)""",
          """SELECT sum(net_sales) AS "Net Sales", sum(merchandise_sales) AS "Merchandise Sales",
       sum(profit) AS "Gross Profit", round(sum(profit) / sum(net_sales), 4) AS "Profit Margin %",
       count(*) AS "Orders", round(sum(net_sales) / count(*), 2) AS "AOV",
       round(sum(discount_amount) / sum(gross_sales), 4) AS "Discount Rate",
       count(DISTINCT customer_key) AS "Active Customers",
       (SELECT sum(fs.quantity) FROM dw.fact_sales fs JOIN dw.dim_order_status s USING (order_status_key)
        WHERE s.is_revenue_recognised) AS "Units"
FROM mart.v_recognised_orders"""),

    Check("R2", "Operations and customer KPIs, all time", "Executive / Geographic",
          """EVALUATE
ROW (
    "Repeat Purchase Rate", [Repeat Purchase Rate], "Return Rate", [Return Rate],
    "Cancellation Rate", [Cancellation Rate], "On-time Delivery Rate", [On-time Delivery Rate],
    "Average Rating", [Average Rating], "Order Value (all statuses)", [Order Value (all statuses)],
    "Line Net Sales", [Line Net Sales]
)""",
          """SELECT k.repeat_purchase_rate AS "Repeat Purchase Rate", k.return_rate AS "Return Rate",
       k.cancellation_rate AS "Cancellation Rate", k.on_time_delivery_rate AS "On-time Delivery Rate",
       (SELECT round(avg(customer_rating), 4) FROM mart.v_recognised_orders) AS "Average Rating",
       (SELECT sum(net_sales) FROM dw.fact_orders) AS "Order Value (all statuses)",
       (SELECT sum(fs.net_sales) FROM dw.fact_sales fs JOIN dw.dim_order_status s USING (order_status_key)
        WHERE s.is_revenue_recognised) AS "Line Net Sales"
FROM mart.v_kpi_summary k"""),

    Check("R3", "By year: growth and customers", "Executive / Customer",
          """EVALUATE
SUMMARIZECOLUMNS (
    dim_date[year_number],
    "Net Sales", [Net Sales], "Net Sales YoY %", [Net Sales YoY %],
    "Orders", [Orders], "AOV", [AOV],
    "Active Customers", [Active Customers], "New Customers", [New Customers],
    "Returning Customers", [Returning Customers], "Repeat Purchase Rate", [Repeat Purchase Rate]
)
ORDER BY dim_date[year_number]""",
          """WITH c AS (SELECT order_year, customer_key, count(*) AS n FROM mart.v_recognised_orders GROUP BY 1, 2),
r AS (SELECT order_year, round(count(*) FILTER (WHERE n >= 2)::numeric / count(*), 4) AS rr FROM c GROUP BY 1)
SELECT y.order_year AS "year_number", y.net_sales AS "Net Sales", y.net_sales_yoy AS "Net Sales YoY %",
       y.orders AS "Orders", y.aov AS "AOV", y.active_customers AS "Active Customers",
       y.new_customers AS "New Customers", y.returning_customers AS "Returning Customers",
       r.rr AS "Repeat Purchase Rate"
FROM mart.v_yearly_kpis y JOIN r USING (order_year)
ORDER BY 1"""),

    Check("R4", "2025 by month: MoM, YoY, YTD", "Executive / Sales",
          """EVALUATE
SUMMARIZECOLUMNS (
    dim_date[year_month],
    TREATAS ( { 2025 }, dim_date[year_number] ),
    "Net Sales", [Net Sales], "Net Sales PM", [Net Sales PM], "Net Sales MoM %", [Net Sales MoM %],
    "Net Sales PY", [Net Sales PY], "Net Sales YoY %", [Net Sales YoY %], "Net Sales YTD", [Net Sales YTD]
)
ORDER BY dim_date[year_month]""",
          """SELECT year_month, net_sales AS "Net Sales", net_sales_prev_month AS "Net Sales PM",
       net_sales_mom AS "Net Sales MoM %", net_sales_prev_year AS "Net Sales PY",
       net_sales_yoy AS "Net Sales YoY %", net_sales_ytd AS "Net Sales YTD"
FROM mart.v_monthly_kpis WHERE year_number = 2025 ORDER BY month_start_date"""),

    Check("R5", "By sales channel", "Sales Performance",
          """EVALUATE
SUMMARIZECOLUMNS (
    dim_sales_channel[sales_channel],
    "Net Sales", [Net Sales], "Orders", [Orders], "AOV", [AOV], "Profit Margin %", [Profit Margin %]
)
ORDER BY [Net Sales] DESC""",
          """SELECT sc.sales_channel, sum(o.net_sales) AS "Net Sales", count(*) AS "Orders",
       round(sum(o.net_sales) / count(*), 2) AS "AOV", round(sum(o.profit) / sum(o.net_sales), 4) AS "Profit Margin %"
FROM mart.v_recognised_orders o JOIN dw.dim_sales_channel sc USING (sales_channel_key)
GROUP BY 1 ORDER BY 2 DESC"""),

    Check("R6", "By product category (line grain)", "Product Analytics",
          """EVALUATE
SUMMARIZECOLUMNS (
    dim_product[category],
    "Line Net Sales", [Line Net Sales], "Line Gross Profit", [Line Gross Profit],
    "Line Profit Margin %", [Line Profit Margin %], "Line Discount Rate", [Line Discount Rate],
    "Sales Share %", [Sales Share %]
)
ORDER BY [Line Net Sales] DESC""",
          """SELECT category, net_sales AS "Line Net Sales", gross_profit AS "Line Gross Profit",
       profit_margin AS "Line Profit Margin %", discount_rate AS "Line Discount Rate", sales_share AS "Sales Share %"
FROM mart.v_category_performance ORDER BY 2 DESC"""),

    Check("R7", "Product concentration (Pareto)", "Product Analytics",
          """EVALUATE
ROW ( "Products in Class A", [Products in Class A] )

EVALUATE
TOPN (
    3,
    SUMMARIZECOLUMNS (
        dim_product[product_id],
        "Line Net Sales", [Line Net Sales], "Pareto Cumulative %", [Pareto Cumulative %]
    ),
    [Line Net Sales], DESC
)
ORDER BY [Line Net Sales] DESC""",
          """SELECT (SELECT count(*) FROM mart.v_product_performance WHERE abc_class = 'A') AS "Products in Class A",
       product_id, net_sales AS "Line Net Sales", cumulative_share AS "Pareto Cumulative %"
FROM mart.v_product_performance WHERE sales_rank <= 3 ORDER BY sales_rank"""),

    Check("R8", "Discount band vs margin (line grain)", "Product Analytics",
          """EVALUATE
SUMMARIZECOLUMNS (
    fact_sales[discount_band], fact_sales[discount_band_sort],
    "Line Net Sales", [Line Net Sales], "Line Profit Margin %", [Line Profit Margin %],
    "Loss-making Line Share", [Loss-making Line Share]
)
ORDER BY fact_sales[discount_band_sort]""",
          """SELECT CASE WHEN fs.discount_rate = 0 THEN '0%' WHEN fs.discount_rate < 0.10 THEN '0-10%'
            WHEN fs.discount_rate < 0.20 THEN '10-20%' WHEN fs.discount_rate < 0.30 THEN '20-30%'
            WHEN fs.discount_rate < 0.40 THEN '30-40%' ELSE '40%+' END AS discount_band,
       sum(fs.net_sales) AS "Line Net Sales", round(sum(fs.profit) / sum(fs.net_sales), 4) AS "Line Profit Margin %",
       round(count(*) FILTER (WHERE fs.profit < 0)::numeric / count(*), 4) AS "Loss-making Line Share"
FROM dw.fact_sales fs JOIN dw.dim_order_status s USING (order_status_key)
WHERE s.is_revenue_recognised GROUP BY 1 ORDER BY min(fs.discount_rate)"""),

    Check("R9", "By country", "Geographic Analytics",
          """EVALUATE
SUMMARIZECOLUMNS (
    dim_geography[country],
    "Net Sales", [Net Sales], "Active Customers", [Active Customers], "AOV", [AOV],
    "Profit Margin %", [Profit Margin %]
)
ORDER BY [Net Sales] DESC""",
          """SELECT country, net_sales AS "Net Sales", customers AS "Active Customers", aov AS "AOV",
       profit_margin AS "Profit Margin %"
FROM mart.v_country_performance ORDER BY 2 DESC"""),

    Check("R10", "Delivery by shipping method", "Geographic Analytics",
          """EVALUATE
SUMMARIZECOLUMNS (
    dim_fulfillment[shipping_method],
    "Orders", [Orders], "On-time Delivery Rate", [On-time Delivery Rate], "Average Rating", [Average Rating]
)
ORDER BY dim_fulfillment[shipping_method]""",
          """SELECT f.shipping_method, count(*) AS "Orders",
       round(count(*) FILTER (WHERE o.delivery_status IN ('On Time', 'Early'))::numeric
             / count(*) FILTER (WHERE o.delivery_status IS NOT NULL), 4) AS "On-time Delivery Rate",
       round(avg(o.customer_rating), 4) AS "Average Rating"
FROM mart.v_recognised_orders o JOIN dw.dim_fulfillment f USING (fulfillment_key)
GROUP BY 1 ORDER BY 1"""),

    Check("R11", "RFM segments (all-time)", "Customer Analytics",
          """EVALUATE
SUMMARIZECOLUMNS (
    customer_rfm[rfm_segment],
    "RFM Customers", [RFM Customers], "RFM Lifetime Sales", [RFM Lifetime Sales],
    "Average CLV", [Average CLV], "RFM Sales Share", [RFM Sales Share]
)
ORDER BY [RFM Lifetime Sales] DESC""",
          """SELECT rfm_segment, count(*) AS "RFM Customers", sum(monetary) AS "RFM Lifetime Sales",
       round(avg(monetary), 2) AS "Average CLV",
       round(sum(monetary) / sum(sum(monetary)) OVER (), 4) AS "RFM Sales Share"
FROM mart.customer_rfm GROUP BY 1 ORDER BY 3 DESC"""),

    Check("R12", "Cohort retention by acquisition year", "Customer Analytics",
          """EVALUATE
SUMMARIZECOLUMNS (
    cohort_retention[cohort_year], cohort_retention[months_since_first],
    TREATAS ( { 1, 3, 6, 12 }, cohort_retention[months_since_first] ),
    "Cohort Retention %", [Cohort Retention %]
)
ORDER BY cohort_retention[cohort_year], cohort_retention[months_since_first]""",
          """SELECT cohort_year, months_since_first,
       round(sum(retained_customers)::numeric / sum(cohort_customers), 4) AS "Cohort Retention %"
FROM mart.v_cohort_retention WHERE months_since_first IN (1, 3, 6, 12)
GROUP BY 1, 2 ORDER BY 1, 2"""),

    Check("R13", "Slicer combination: Mobile App in 2025 (both facts agree)", "any page",
          """EVALUATE
CALCULATETABLE (
    ROW (
        "Net Sales", [Net Sales], "Line Net Sales", [Line Net Sales], "Orders", [Orders],
        "Active Customers", [Active Customers], "Net Sales YoY %", [Net Sales YoY %]
    ),
    dim_sales_channel[sales_channel] = "Mobile App",
    dim_date[year_number] = 2025
)""",
          """WITH o AS (SELECT * FROM mart.v_recognised_orders o
           JOIN dw.dim_sales_channel sc USING (sales_channel_key) WHERE sc.sales_channel = 'Mobile App')
SELECT (SELECT sum(net_sales) FROM o WHERE order_year = 2025) AS "Net Sales",
       (SELECT sum(fs.net_sales) FROM dw.fact_sales fs
          JOIN dw.dim_order_status s USING (order_status_key)
          JOIN dw.dim_sales_channel sc USING (sales_channel_key)
          JOIN dw.dim_date d ON d.date_key = fs.order_date_key
        WHERE s.is_revenue_recognised AND sc.sales_channel = 'Mobile App' AND d.year_number = 2025) AS "Line Net Sales",
       (SELECT count(*) FROM o WHERE order_year = 2025) AS "Orders",
       (SELECT count(DISTINCT customer_key) FROM o WHERE order_year = 2025) AS "Active Customers",
       (SELECT round(sum(net_sales) FILTER (WHERE order_year = 2025)
                     / sum(net_sales) FILTER (WHERE order_year = 2024) - 1, 4) FROM o) AS "Net Sales YoY %\""""),
    Check("R14", "Profit before tax by country (tax is not profit)", "Geographic Analysis",
          """EVALUATE
SUMMARIZECOLUMNS (
    dim_geography[country],
    "Gross Profit", [Gross Profit], "Tax Collected", [Tax Collected],
    "Profit before Tax", [Profit before Tax],
    "Profit Margin %", [Profit Margin %], "Margin before Tax %", [Margin before Tax %]
)
ORDER BY [Profit Margin %] DESC""",
          """SELECT g.country, sum(o.profit) AS "Gross Profit", sum(o.tax_amount) AS "Tax Collected",
       sum(o.profit - o.tax_amount) AS "Profit before Tax",
       round(sum(o.profit) / sum(o.net_sales), 4) AS "Profit Margin %",
       round(sum(o.profit - o.tax_amount) / sum(o.merchandise_sales), 4) AS "Margin before Tax %"
FROM mart.v_recognised_orders o JOIN dw.dim_geography g USING (geography_key)
GROUP BY 1 ORDER BY 5 DESC"""),
]


def run() -> None:
    engine = get_engine()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md = [
        "# Power BI reconciliation: expected values",
        "",
        f"_Generated by `python -m src.powerbi_reconciliation` on {stamp} from the warehouse. "
        "Do not edit by hand._",
        "",
        "Run [`reconciliation_queries.dax`](reconciliation_queries.dax) in Power BI Desktop "
        "(DAX query view) and compare each result with the table below. "
        "A measure passes when money matches to the cent and ratios to 4 decimals "
        "(DAX shows ratios unrounded, e.g. 0.41443... = 0.4144). Record the outcome in the last section.",
        "",
    ]
    dax = [
        "// reconciliation_queries.dax: generated by `python -m src.powerbi_reconciliation`.",
        "// Paste into Power BI Desktop > DAX query view and run (F5). Each EVALUATE returns one",
        "// result tab; compare with dashboard/reconciliation.md.",
        "",
    ]
    with engine.connect() as conn:
        for c in CHECKS:
            result = conn.execute(text(c.sql))
            cols, rows = list(result.keys()), result.fetchall()
            log.info("%s %s: %d rows", c.check_id, c.title, len(rows))
            md += [f"## {c.check_id}. {c.title}", "", f"Page: {c.page}", "", to_markdown(cols, rows), "",
                   "<details><summary>DAX and SQL</summary>", "", "```dax", c.dax, "```", "", "```sql",
                   c.sql, "```", "</details>", ""]
            dax += [f"// ---- {c.check_id}. {c.title}", c.dax, ""]
    md += [
        "## Sign-off (fill in after running the DAX in Power BI)",
        "",
        "| Check | Result | Notes |",
        "|---|---|---|",
        *[f"| {c.check_id} | ☐ pass ☐ fail | |" for c in CHECKS],
        "",
    ]
    (OUT_DIR / "reconciliation.md").write_text("\n".join(md), encoding="utf-8")
    (OUT_DIR / "reconciliation_queries.dax").write_text("\n".join(dax), encoding="utf-8")
    log.info("wrote dashboard/reconciliation.md and dashboard/reconciliation_queries.dax (%d checks)", len(CHECKS))


if __name__ == "__main__":
    run()
