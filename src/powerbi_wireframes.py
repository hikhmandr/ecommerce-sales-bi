"""Dashboard wireframes and page specifications, from one definition.

Writes dashboard/wireframes/<n>_<page>.png (layout sketches, 16:9 like a Power BI
page) and dashboard/page_specs.md (every visual with its fields and measures).
Both come from PAGES below, so the picture and the build instructions cannot drift.

Usage:  python -m src.powerbi_wireframes
"""
from __future__ import annotations

from dataclasses import dataclass, field

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402

from src.config import PROJECT_ROOT  # noqa: E402
from src.utils import get_logger  # noqa: E402

log = get_logger("powerbi_wireframes")
OUT = PROJECT_ROOT / "dashboard"

# reference palette (dataviz skill): surfaces, inks, categorical slot 1, sequential blue
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
PAGE_BG, CARD_BG = "#f9f9f9", "#ffffff"
BLUE, BLUE_LIGHT, BLUE_PALE = "#257de0", "#84b9f3", "#cce3fd"
SERIES_2 = "#f47230"

W, H = 1280, 720
SLICERS = "Slicers: Year · Country · Sales channel"


@dataclass
class Visual:
    x: int
    y: int
    w: int
    h: int
    kind: str          # kpi, line, bar, column, matrix, heatmap, table, map, waterfall, text
    title: str
    fields: str        # axis / rows / legend
    measures: str
    note: str = ""


@dataclass
class Page:
    number: int
    name: str
    question: str
    visuals: list[Visual] = field(default_factory=list)


def kpi_row(y: int, items: list[tuple[str, str]]) -> list[Visual]:
    n = len(items)
    gap, left = 12, 24
    w = (W - 2 * left - gap * (n - 1)) // n
    return [Visual(left + i * (w + gap), y, w, 84, "kpi", title, "-", measure)
            for i, (title, measure) in enumerate(items)]


PAGES = [
    Page(1, "Executive Overview", "Is the business on track, and where is value lost?", [
        *kpi_row(84, [("Net Sales", "[Net Sales], subtitle [Net Sales YoY %]"),
                      ("Gross Profit", "[Gross Profit], subtitle [Gross Profit YoY %]"),
                      ("Profit Margin", "[Profit Margin %]"),
                      ("Orders", "[Orders], subtitle [Orders YoY %]"),
                      ("AOV", "[AOV]"),
                      ("Active Customers", "[Active Customers]")]),
        Visual(24, 184, 760, 290, "line", "Net Sales by month, this year vs last year",
               "X: dim_date[month_start_date]", "[Net Sales], [Net Sales PY] (dashed)",
               "one axis, two lines of the same measure"),
        Visual(796, 184, 460, 290, "waterfall", "Revenue bridge: orders placed to recognised revenue",
               "Category: dim_order_status[status_group]", "[Order Value (all statuses)]",
               "Recognised / Returned / Cancelled / Pending"),
        Visual(24, 486, 400, 210, "bar", "Net Sales by sales channel",
               "Y: dim_sales_channel[sales_channel]", "[Net Sales]"),
        Visual(436, 486, 400, 210, "bar", "Net Sales by country",
               "Y: dim_geography[country]", "[Net Sales]"),
        Visual(848, 486, 408, 210, "text", "Key insights (text box)",
               "-", "3 bullet points from docs/sql_analysis.md",
               "updated by the analyst, cites the query"),
    ]),
    Page(2, "Sales Performance", "Where does revenue come from, and when?", [
        *kpi_row(84, [("Net Sales YTD", "[Net Sales YTD]"),
                      ("YoY growth", "[Net Sales YoY %]"),
                      ("MoM growth", "[Net Sales MoM %]"),
                      ("Discount Rate", "[Discount Rate]"),
                      ("Return Rate", "[Return Rate]")]),
        Visual(24, 184, 620, 250, "column", "YoY growth by month",
               "X: dim_date[month_start_date]", "[Net Sales YoY %]",
               "diverging: positive blue, negative red; zero line"),
        Visual(656, 184, 600, 250, "heatmap", "Seasonality: Net Sales by year x month",
               "Rows: dim_date[year_number]; Columns: dim_date[month_short]", "[Net Sales]",
               "matrix, sequential blue background"),
        Visual(24, 446, 400, 250, "bar", "Net Sales by marketing channel",
               "Y: dim_marketing[marketing_channel]; tooltip: acquisition_type", "[Net Sales]"),
        Visual(436, 446, 420, 250, "table", "Campaign comparison (per order)",
               "Rows: dim_marketing[campaign_name]", "[Orders], [AOV], [Discount Rate], [Profit Margin %]",
               "no totals ranking: compare ratios"),
        Visual(868, 446, 388, 250, "bar", "Net Sales by payment method",
               "Y: dim_payment_method[payment_method]", "[Net Sales]"),
    ]),
    Page(3, "Customer Analytics", "Who buys, do they come back, and who is slipping away?", [
        *kpi_row(84, [("Active Customers", "[Active Customers]"),
                      ("New Customers", "[New Customers]"),
                      ("Returning Customers", "[Returning Customers]"),
                      ("Repeat Purchase Rate", "[Repeat Purchase Rate]"),
                      ("Net Sales per Customer", "[Net Sales per Customer]")]),
        Visual(24, 184, 420, 250, "column", "New vs returning customers by year",
               "X: dim_date[year_number]; stacked", "[New Customers], [Returning Customers]"),
        Visual(456, 184, 800, 250, "heatmap", "Cohort retention (share of cohort buying n months later)",
               "Rows: cohort_retention[cohort_year]; Columns: cohort_retention[months_since_first] (1-24)",
               "[Cohort Retention %]", "disconnected table; sequential blue"),
        Visual(24, 446, 300, 250, "bar", "RFM segments: customers",
               "Y: customer_rfm[rfm_segment]", "[RFM Customers]",
               "same segment order in both RFM charts"),
        Visual(336, 446, 300, 250, "bar", "RFM segments: share of lifetime sales",
               "Y: customer_rfm[rfm_segment]", "[RFM Sales Share]",
               "separate chart, never a dual axis"),
        Visual(648, 446, 608, 250, "table", "Customer segment value",
               "Rows: dim_customer[customer_segment]",
               "[Active Customers], [Net Sales per Customer], [Average CLV], [Repeat Purchase Rate]"),
    ]),
    Page(4, "Product Analytics", "Which products and categories make the money, and what do discounts cost?", [
        *kpi_row(84, [("Line Net Sales", "[Line Net Sales]"),
                      ("Line Gross Profit", "[Line Gross Profit]"),
                      ("Line Margin", "[Line Profit Margin %]"),
                      ("Units", "[Units]"),
                      ("Products in class A", "[Products in Class A]")]),
        Visual(24, 184, 410, 250, "bar", "Net Sales by category",
               "Y: dim_product[category]", "[Line Net Sales]"),
        Visual(446, 184, 410, 250, "bar", "Profit margin by category",
               "Y: dim_product[category]", "[Line Profit Margin %]",
               "same category order as the chart on the left"),
        Visual(868, 184, 388, 250, "line", "Pareto: cumulative share of sales",
               "X: product_abc[sales_rank]", "[Pareto Cumulative %]",
               "80% reference line"),
        Visual(24, 446, 620, 250, "table", "Top 10 products by gross profit",
               "Rows: dim_product[product_name], category, brand, product_abc[sales_rank]",
               "[Line Net Sales], [Line Gross Profit], [Line Profit Margin %], [Units]",
               "Top N filter = 10 by [Line Gross Profit]"),
        Visual(656, 446, 600, 250, "column", "Margin by discount band",
               "X: fact_sales[discount_band] (sorted by discount_band_sort)",
               "[Line Profit Margin %]; tooltip [Loss-making Line Share]"),
    ]),
    Page(5, "Geographic Analytics", "Which markets grow, and how reliable is delivery?", [
        *kpi_row(84, [("Countries", "distinct dim_geography[country] with [Net Sales]"),
                      ("On-time Delivery", "[On-time Delivery Rate]"),
                      ("Average Rating", "[Average Rating]"),
                      ("Return Rate", "[Return Rate]"),
                      ("Cancellation Rate", "[Cancellation Rate]")]),
        Visual(24, 184, 560, 250, "map", "Net Sales by country (filled map)",
               "Location: dim_geography[country_code] (data category: Country)", "[Net Sales]",
               "sequential blue"),
        Visual(596, 184, 660, 250, "table", "Country scorecard",
               "Rows: dim_geography[country]",
               "[Net Sales], [Net Sales YoY %], [Active Customers], [AOV], [Profit Margin %], [Margin before Tax %]"),
        Visual(24, 446, 400, 250, "matrix", "Top states per country",
               "Rows: country > state (drill down)", "[Net Sales], [Active Customers]"),
        Visual(436, 446, 400, 250, "bar", "On-time delivery by shipping method",
               "Y: dim_fulfillment[shipping_method]", "[On-time Delivery Rate]"),
        Visual(848, 446, 408, 250, "column", "Average rating by delivery status",
               "X: fact_orders[delivery_status]", "[Average Rating]",
               "association, not cause (see Q19)"),
    ]),
]


# ------------------------------------------------------------------ drawing
def _glyph(ax, v: Visual) -> None:
    """A small schematic of the visual type inside its box."""
    x0, y0 = v.x + 14, v.y + 48
    w, h = v.w - 28, v.h - 78
    if h < 20:
        return
    if v.kind in ("bar",):
        n = 5
        for i in range(n):
            bw = w * (0.85 - i * 0.13)
            ax.add_patch(Rectangle((x0, y0 + i * h / n + 3), bw, h / n - 8, color=BLUE_LIGHT, lw=0))
    elif v.kind == "column" and "stacked" in v.fields:   # new (slot 1) + returning (slot 2) per year
        new_share = [1.0, 0.4, 0.16, 0.06, 0.03]
        n = len(new_share)
        for i, ns in enumerate(new_share):
            bh = h * 0.85
            bx = x0 + i * w / n + 6
            ax.add_patch(Rectangle((bx, y0 + h - bh * ns), w / n - 14, bh * ns, color=BLUE, lw=0))
            ax.add_patch(Rectangle((bx, y0 + h - bh), w / n - 14, bh * (1 - ns) - 2, color=SERIES_2, lw=0))
    elif v.kind == "column" and "YoY" in v.measures:     # diverging around a zero line
        vals = [-0.4, -0.35, 0.1, -0.5, -0.6, -0.25, 0.15, 0.95, 0.4, -0.55, 0.1, 0.15]
        mid, n = y0 + h / 2, len(vals)
        for i, val in enumerate(vals):
            bh = abs(val) * h / 2
            top = mid - bh if val > 0 else mid
            ax.add_patch(Rectangle((x0 + i * w / n + 3, top), w / n - 8, bh,
                                   color=BLUE if val > 0 else "#ec4647", lw=0))
        ax.plot([x0, x0 + w], [mid, mid], color=AXIS, lw=1)
    elif v.kind == "column":
        if "delivery_status" in v.fields:               # Delayed, Early, On Time
            heights = [0.55, 0.85, 0.72]
        elif "discount_band" in v.fields:           # 6 bands, margin falling with depth
            heights = [0.62, 0.78, 0.68, 0.55, 0.42, 0.16]
        else:
            heights = [0.35 + 0.55 * abs(((i * 37) % 10) / 10 - 0.5) * 2 for i in range(10)]
        n = len(heights)
        for i, frac in enumerate(heights):
            bh = h * frac
            ax.add_patch(Rectangle((x0 + i * w / n + 3, y0 + h - bh), w / n - 8, bh, color=BLUE_LIGHT, lw=0))
    elif v.kind == "line" and "Pareto" in v.measures:
        xs = [x0 + w * i / 20 for i in range(21)]
        ax.plot(xs, [y0 + h - h * (1 - (1 - i / 20) ** 2.2) for i in range(21)], color=BLUE, lw=2)
        ax.plot([x0, x0 + w], [y0 + h * 0.2] * 2, color=INK2, lw=1, ls=":")
        ax.text(x0 + w, y0 + h * 0.2 - 6, "80%", fontsize=6.5, color=INK2, ha="right")
    elif v.kind == "line":
        xs = [x0 + w * i / 11 for i in range(12)]
        ys1 = [y0 + h * (0.65 - 0.25 * ((i % 12) >= 10) - 0.06 * ((i * 5) % 3)) for i in range(12)]
        ax.plot(xs, ys1, color=BLUE, lw=2)
        if "PY" in v.measures:
            ax.plot(xs, [y + 10 for y in ys1], color=INK2, lw=1.5, ls="--")
    elif v.kind in ("heatmap", "matrix", "table"):
        rows, cols = (5, 12) if v.kind == "heatmap" else (6, 4)
        for r in range(rows):
            for c in range(cols):
                if v.kind == "heatmap" and "Seasonality" in v.title:   # Nov-Dec peak every year
                    level = 0.9 if c >= 10 else 0.2 + ((r * 5 + c * 3) % 4) * 0.08
                    shade = BLUE if level > 0.75 else BLUE_LIGHT if level > 0.45 else BLUE_PALE
                elif v.kind == "heatmap":
                    level = (cols - c) / cols + ((r * 5 + c * 3) % 4) * 0.08
                    shade = BLUE if level > 0.75 else BLUE_LIGHT if level > 0.45 else BLUE_PALE
                else:
                    shade = GRID if r == 0 else CARD_BG
                ax.add_patch(Rectangle((x0 + c * w / cols, y0 + r * h / rows), w / cols - 2, h / rows - 2,
                                       facecolor=shade, edgecolor=GRID, lw=0.8))
    elif v.kind == "waterfall":
        steps = [(0, 1.0), (0.81, 0.19), (0.74, 0.07), (0.67, 0.07), (0, 0.81)]
        n = len(steps)
        for i, (base, size) in enumerate(steps):
            color = BLUE if i in (0, n - 1) else SERIES_2
            ax.add_patch(Rectangle((x0 + i * w / n + 4, y0 + h - h * (base + size)), w / n - 10, h * size,
                                   color=color, lw=0, alpha=0.85))
    elif v.kind == "map":
        for cx, cy, r in [(0.25, 0.45, 0.16), (0.5, 0.35, 0.1), (0.55, 0.6, 0.08), (0.78, 0.5, 0.12)]:
            ax.add_patch(plt.Circle((x0 + w * cx, y0 + h * cy), h * r, color=BLUE_LIGHT, lw=0))
    elif v.kind == "text":
        for i in range(4):
            ax.plot([x0, x0 + w * (0.9 - 0.15 * (i % 2))], [y0 + 14 + i * 26] * 2, color=GRID, lw=6,
                    solid_capstyle="round")


def draw(page: Page) -> None:
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=150)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    ax.add_patch(Rectangle((0, 0), W, H, color=PAGE_BG))
    # header
    ax.text(24, 30, page.name, fontsize=17, fontweight="bold", color=INK, va="center")
    ax.text(24, 58, page.question, fontsize=9.5, color=INK2, va="center")
    for i, label in enumerate(["Year", "Country", "Sales channel"]):
        bx = W - 24 - (3 - i) * 150 + 10
        ax.add_patch(FancyBboxPatch((bx, 22), 136, 30, boxstyle="round,pad=0,rounding_size=4",
                                    facecolor=CARD_BG, edgecolor=AXIS, lw=0.8))
        ax.text(bx + 10, 37, f"{label}  ▾", fontsize=8.5, color=INK2, va="center")
    # page tabs
    for i, p in enumerate(PAGES):
        tx = 24 + i * 120
        active = p.number == page.number
        ax.text(tx, H - 8, f"{p.number}. {p.name.split()[0]}", fontsize=7.5,
                color=BLUE if active else INK2, fontweight="bold" if active else "normal")
    for v in page.visuals:
        ax.add_patch(FancyBboxPatch((v.x, v.y), v.w, v.h, boxstyle="round,pad=0,rounding_size=6",
                                    facecolor=CARD_BG, edgecolor=GRID, lw=1))
        if v.kind == "kpi":
            ax.add_patch(Rectangle((v.x, v.y + 8), 3, v.h - 16, color=BLUE, lw=0))
            ax.text(v.x + 14, v.y + 22, v.title, fontsize=8, color=INK2, va="center")
            ax.text(v.x + 14, v.y + 50, "0,000", fontsize=17, color=INK, fontweight="bold", va="center")
            measure = v.measures.split(",")[0]
            ax.text(v.x + 14, v.y + 72, measure, fontsize=6.5, color=INK2, va="center")
            continue
        ax.text(v.x + 14, v.y + 20, v.title, fontsize=9, color=INK, fontweight="bold", va="center")
        ax.text(v.x + 14, v.y + 36, f"{v.kind} · {v.measures}"[:110], fontsize=6.5, color=INK2, va="center")
        _glyph(ax, v)
        ax.text(v.x + 14, v.y + v.h - 12, v.fields[:120], fontsize=6.5, color=INK2, va="center", style="italic")
    path = OUT / "wireframes" / f"{page.number}_{page.name.lower().replace(' ', '_')}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    log.info("wrote %s", path.relative_to(PROJECT_ROOT))


def write_specs() -> None:
    out = ["# Dashboard page specifications", "",
           "_Generated by `python -m src.powerbi_wireframes` together with the wireframes, "
           "so both always match. Field names refer to the Power BI model described in "
           "[README.md](README.md); measures are defined in [measures.dax](measures.dax)._", "",
           f"Every page has the same slicer row at the top right ({SLICERS.split(': ')[1]}), "
           "synced across pages (View > Sync slicers).", ""]
    for p in PAGES:
        slug = f"{p.number}_{p.name.lower().replace(' ', '_')}"
        out += [f"## {p.number}. {p.name}", "", f"**Question it answers:** {p.question}", "",
                f"![{p.name} wireframe](wireframes/{slug}.png)", "",
                "| Visual | Type | Fields | Measures | Notes |", "|---|---|---|---|---|"]
        for v in p.visuals:
            out.append(f"| {v.title} | {'card' if v.kind == 'kpi' else v.kind} | {v.fields} | "
                       f"{v.measures} | {v.note} |")
        out.append("")
    (OUT / "page_specs.md").write_text("\n".join(out), encoding="utf-8")
    log.info("wrote dashboard/page_specs.md")


def run() -> None:
    for page in PAGES:
        draw(page)
    write_specs()


if __name__ == "__main__":
    run()
