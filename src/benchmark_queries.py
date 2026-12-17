"""Measure query optimisations with EXPLAIN ANALYZE and write docs/query_optimization.md.

Each scenario runs a "before" and an "after" variant. "Before" either drops an
index inside a transaction that is rolled back afterwards (the warehouse is never
changed) or uses a slower but equivalent formulation of the query. Each variant
runs REPEATS times; the median execution time is reported with the top plan node.

Usage:  python -m src.benchmark_queries
"""
from __future__ import annotations

import json
import platform
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import text

from src.config import PROJECT_ROOT
from src.utils import get_engine, get_logger

log = get_logger("benchmark")
REPORT_FILE = PROJECT_ROOT / "docs" / "query_optimization.md"
REPEATS = 7


@dataclass
class Variant:
    label: str
    sql: str
    setup: tuple[str, ...] = ()  # statements run first, inside the rolled-back transaction


@dataclass
class Scenario:
    title: str
    use_case: str
    before: Variant
    after: Variant
    explanation: str


# The drill-through keys are looked up once and inlined as literals, so the
# measured query is only the drill-through itself (as a dashboard would send it).
KEY_LOOKUPS = {
    "customer_key": "SELECT customer_key FROM mart.customer_rfm ORDER BY frequency DESC, customer_key LIMIT 1",
    "product_key": "SELECT product_key FROM mart.v_product_performance WHERE sales_rank = 1 ORDER BY product_key LIMIT 1",
}

ORDER_HISTORY = """
SELECT order_id, order_ts, net_sales, profit
FROM dw.fact_orders
WHERE customer_key = {customer_key}
ORDER BY order_ts"""

PRODUCT_LINES = """
SELECT order_id, line_number, quantity, net_sales
FROM dw.fact_sales
WHERE product_key = {product_key}"""

LAST_90_DIM_FILTER = """
SELECT d.full_date, sum(f.net_sales) AS net_sales
FROM dw.fact_orders f
JOIN dw.dim_date d ON d.date_key = f.order_date_key
WHERE d.full_date >= DATE '2025-12-31' - 89
GROUP BY d.full_date"""

LAST_90_KEY_FILTER = """
SELECT d.full_date, sum(f.net_sales) AS net_sales
FROM dw.fact_orders f
JOIN dw.dim_date d ON d.date_key = f.order_date_key
WHERE f.order_date_key >= 20251003
GROUP BY d.full_date"""

PREV_ORDER_CORRELATED = """
SELECT o.order_id,
       o.order_ts - (SELECT max(p.order_ts) FROM dw.fact_orders p
                     WHERE p.customer_key = o.customer_key AND p.order_ts < o.order_ts) AS gap
FROM dw.fact_orders o"""

PREV_ORDER_WINDOW = """
SELECT order_id,
       order_ts - lag(order_ts) OVER (PARTITION BY customer_key ORDER BY order_ts, order_id) AS gap
FROM dw.fact_orders"""

RFM_INLINE = """
WITH c AS (
    SELECT customer_key, max(order_date) AS last_order, count(*) AS frequency, sum(net_sales) AS monetary
    FROM mart.v_recognised_orders GROUP BY customer_key
), s AS (
    SELECT c.*,
           ceil(5 * cume_dist() OVER (ORDER BY DATE '2026-01-01' - last_order DESC))::int AS r,
           ceil(5 * cume_dist() OVER (ORDER BY frequency))::int AS f
    FROM c
)
SELECT CASE WHEN r >= 4 AND f >= 4 THEN 'Champions' WHEN r >= 3 AND f >= 3 THEN 'Loyal'
            WHEN r >= 4 THEN 'Recent / Promising' WHEN r <= 2 AND f >= 3 THEN 'At Risk'
            WHEN r <= 2 THEN 'Hibernating' ELSE 'Needs Attention' END AS segment,
       count(*), sum(monetary)
FROM s GROUP BY 1"""

RFM_MATVIEW = """
SELECT rfm_segment AS segment, count(*), sum(monetary)
FROM mart.customer_rfm GROUP BY 1"""

MONTHLY = """
SELECT d.month_start_date, sum(f.net_sales)
FROM dw.fact_orders f
JOIN dw.dim_date d ON d.date_key = f.order_date_key
JOIN dw.dim_order_status s ON s.order_status_key = f.order_status_key
WHERE s.is_revenue_recognised
GROUP BY 1"""

DROP_ALL_FACT_ORDER_INDEXES = (
    "DROP INDEX dw.ix_fact_orders_date", "DROP INDEX dw.ix_fact_orders_customer",
    "DROP INDEX dw.ix_fact_orders_geography", "DROP INDEX dw.ix_fact_orders_status",
)

SCENARIOS = [
    Scenario(
        "Customer order history (drill-through)",
        "Customer page: all orders of one customer, newest first.",
        Variant("no index on customer_key", ORDER_HISTORY, ("DROP INDEX dw.ix_fact_orders_customer",)),
        Variant("index (customer_key, order_ts)", ORDER_HISTORY),
        "A selective filter (one customer, 17 orders of all statuses) on a 138k-row table. Without an index every row is read; "
        "the composite index finds the customer's rows directly and already returns them in order_ts order, "
        "so no sort is needed.",
    ),
    Scenario(
        "Product drill-through",
        "Product page: every sales line of the best-selling product.",
        Variant("no index on product_key", PRODUCT_LINES, ("DROP INDEX dw.ix_fact_sales_product",)),
        Variant("index (product_key)", PRODUCT_LINES),
        "Same pattern on the 398k-row line fact: the 343 lines of one product are fetched through the index "
        "instead of scanning the table.",
    ),
    Scenario(
        "Last 90 days: filter on the dimension vs on the fact key",
        "Daily sales trend for the latest quarter.",
        Variant("filter on dim_date.full_date", LAST_90_DIM_FILTER),
        Variant("filter on fact_orders.order_date_key", LAST_90_KEY_FILTER),
        "Both return the same 90 rows. When the filter is on the dimension column, PostgreSQL must join first and "
        "cannot use the fact's date index. Because date_key is a YYYYMMDD integer, the same range can be put on the "
        "fact's own key, which the index on order_date_key can serve. This is why the warehouse uses "
        "smart date keys.",
    ),
    Scenario(
        "Previous order per customer: correlated subquery vs window function",
        "Days since the previous order (the basis of the repeat-gap analysis in Q08).",
        Variant("correlated subquery", PREV_ORDER_CORRELATED),
        Variant("LAG() window function", PREV_ORDER_WINDOW),
        "The correlated subquery runs one index lookup per order (138k lookups). The window function sorts once "
        "and reads each customer's orders in sequence. The load script (05_load_dw.sql) uses the window form.",
    ),
    Scenario(
        "RFM segments: compute on the fly vs materialized view",
        "Customer page: RFM segment summary, read on every report refresh.",
        Variant("inline aggregation + ranking", RFM_INLINE),
        Variant("mart.customer_rfm (materialized)", RFM_MATVIEW),
        "Scoring needs every customer's history and three window functions. Materializing it once per load moves "
        "that cost out of every dashboard query. The trade-off is staleness, which rule MART_RFM_01 guards against.",
    ),
    Scenario(
        "Monthly revenue (full-table aggregation): indexes do not help",
        "Executive page: revenue by month for all years.",
        Variant("all fact_orders indexes dropped", MONTHLY, DROP_ALL_FACT_ORDER_INDEXES),
        Variant("with indexes", MONTHLY),
        "Control case. The query reads most of the table, so the planner chooses a sequential scan either way "
        "and the indexes make no difference. Indexes are added for selective filters, not for "
        "full aggregations.",
    ),
]


def _explain(conn, sql: str) -> tuple[float, str]:
    plan = conn.execute(text(f"EXPLAIN (ANALYZE, FORMAT JSON) {sql}")).scalar()
    if isinstance(plan, str):
        plan = json.loads(plan)
    root = plan[0]
    return float(root["Execution Time"]), _scan_summary(root["Plan"])


def _scan_summary(node: dict) -> str:
    """Name the scans on fact tables: the part an index changes."""
    scans: list[str] = []

    def walk(n: dict) -> None:
        rel = n.get("Relation Name", "")
        if "Scan" in n["Node Type"] and rel.startswith(("fact_", "customer_rfm")):
            idx = f" using {n['Index Name']}" if "Index Name" in n else ""
            scans.append(f"{n['Node Type']} on {rel}{idx}")
        for child in n.get("Plans", []):
            walk(child)

    walk(node)
    return "; ".join(dict.fromkeys(scans)) or node["Node Type"]


def measure(conn, variant: Variant) -> tuple[float, str]:
    trans = conn.begin()
    try:
        for stmt in variant.setup:
            conn.execute(text(stmt))
        _explain(conn, variant.sql)  # warm-up: cache pages
        times, plan = [], ""
        for _ in range(REPEATS):
            t, plan = _explain(conn, variant.sql)
            times.append(t)
        return statistics.median(times), plan
    finally:
        trans.rollback()


def run() -> None:
    engine = get_engine()
    rows = []
    with engine.connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar()
        keys = {name: conn.execute(text(sql)).scalar() for name, sql in KEY_LOOKUPS.items()}
        conn.rollback()  # end the autobegun transaction; each measurement opens its own
        for sc in SCENARIOS:
            for v in (sc.before, sc.after):
                v.sql = v.sql.format(**keys)
        for sc in SCENARIOS:
            b_ms, b_plan = measure(conn, sc.before)
            a_ms, a_plan = measure(conn, sc.after)
            log.info("%s: %.3f ms -> %.3f ms", sc.title, b_ms, a_ms)
            rows.append((sc, b_ms, b_plan, a_ms, a_plan))

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# Query optimization: measured before and after",
        "",
        f"_Generated by `python -m src.benchmark_queries` on {stamp}: PostgreSQL {version}, "
        f"{platform.machine()}, median of {REPEATS} `EXPLAIN ANALYZE` runs after one warm-up run. "
        "\"Before\" variants that need an index removed drop it inside a transaction that is rolled back, so the "
        "warehouse is never changed. Timings are from a small shared container; compare the ratios, "
        "not the absolute milliseconds._",
        "",
        "| # | Scenario | Before | After | Speed-up |",
        "|---|---|---:|---:|---:|",
    ]
    for i, (sc, b, _, a, _) in enumerate(rows, 1):
        speed = f"{b / a:,.1f}x" if a > 0 else "n/a"
        lines.append(f"| {i} | {sc.title} | {b:,.3f} ms | {a:,.3f} ms | {speed} |")
    lines.append("")
    for i, (sc, b, b_plan, a, a_plan) in enumerate(rows, 1):
        lines += [
            f"## {i}. {sc.title}",
            "",
            f"**Use case.** {sc.use_case}",
            "",
            "| | Variant | Median time | Fact-table access |",
            "|---|---|---:|---|",
            f"| Before | {sc.before.label} | {b:,.3f} ms | {b_plan} |",
            f"| After | {sc.after.label} | {a:,.3f} ms | {a_plan} |",
            "",
            f"**Why.** {sc.explanation}",
            "",
            "<details><summary>SQL</summary>",
            "",
            "```sql",
            f"-- before ({sc.before.label})" + "".join(f"\n{s};" for s in sc.before.setup),
            sc.before.sql.strip() + ";",
            "",
            f"-- after ({sc.after.label})",
            sc.after.sql.strip() + ";",
            "```",
            "</details>",
            "",
        ]
    lines += [
        "## Indexing strategy",
        "",
        "| Index | Serves |",
        "|---|---|",
        "| `fact_orders (customer_key, order_ts)` | customer drill-through in order; window functions per customer during the load |",
        "| `fact_orders (order_date_key)`, `fact_sales (order_date_key)` | date-range filters written on the fact key |",
        "| `fact_sales (product_key)` | product drill-through |",
        "| `fact_orders (geography_key)`, `(order_status_key)`; `fact_sales (customer_key)`, `(order_status_key)` | foreign-key lookups and deletes; selective filters such as one country or one status |",
        "| `mart.customer_rfm (customer_key)` unique | joins from the dashboard customer table; required for `REFRESH ... CONCURRENTLY` later |",
        "",
        "Not added: indexes for full-table aggregations (scenario 6 shows they are not used), and indexes on "
        "low-cardinality flags. Every extra index slows the load and uses disk. Power BI imports the model, "
        "so most dashboard queries run in the Power BI engine, not in PostgreSQL.",
        "",
    ]
    REPORT_FILE.write_text("\n".join(lines), encoding="utf-8")
    log.info("wrote %s", REPORT_FILE.relative_to(PROJECT_ROOT))


if __name__ == "__main__":
    run()
