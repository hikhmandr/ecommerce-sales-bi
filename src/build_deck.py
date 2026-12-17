"""Build the project presentation (PowerPoint, plus PDF when LibreOffice is available).

Every chart and most numbers are read from the live warehouse: the insight charts
run the same catalogue queries (sql/08_analytical_queries.sql, by id) that
docs/sql_analysis.md and docs/business_insights.md quote, so the deck cannot drift
from the analysis. The few figures that are measurements of the pipeline itself
(run times) are quoted from docs/etl_pipeline.md.

Usage:  python -m src.build_deck            writes presentation/ecommerce_sales_bi.pptx
        python -m src.build_deck --pdf      also converts it to PDF with LibreOffice
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt
from sqlalchemy import text

from src import run_analysis
from src.config import PROJECT_ROOT
from src.utils import get_engine, get_logger

log = get_logger("build_deck")
OUT_DIR = PROJECT_ROOT / "presentation"
PPTX = OUT_DIR / "ecommerce_sales_bi.pptx"
REPO_URL = "github.com/hikhmandr/ecommerce-sales-bi"

# Palette: data colours are the validated first two categorical slots used in dashboard/theme.json.
NAVY, INK, MUTED = RGBColor(0x14, 0x21, 0x3D), RGBColor(0x1F, 0x29, 0x37), RGBColor(0x5B, 0x65, 0x75)
BLUE, ORANGE = RGBColor(0x25, 0x7D, 0xE0), RGBColor(0xF4, 0x72, 0x30)
TINT, GRID, WHITE = RGBColor(0xEE, 0xF3, 0xFA), RGBColor(0xD0, 0xD7, 0xE2), RGBColor(0xFF, 0xFF, 0xFF)
ICE = RGBColor(0xC9, 0xD6, 0xEA)
HEAD, BODY = "Cambria", "Calibri"
W, H = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.6)


# ------------------------------------------------------------------ data
def query_rows(conn, query_id: str) -> list[dict]:
    q = next(q for q in run_analysis.parse_queries() if q.query_id == query_id)
    result = conn.execute(text(q.sql))
    return [dict(zip(result.keys(), r)) for r in result.fetchall()]


def scalar(conn, sql: str):
    return conn.execute(text(sql)).scalar()


def load_data() -> dict:
    with get_engine().connect() as conn:
        d = {q: query_rows(conn, q) for q in ("Q16", "Q21", "Q25", "Q26", "Q27")}
        d["revenue_orders"] = scalar(conn, "SELECT sum(net_sales) FROM mart.v_recognised_orders")
        d["revenue_lines"] = scalar(conn, """SELECT sum(fs.net_sales) FROM dw.fact_sales fs
            JOIN dw.dim_order_status s USING (order_status_key) WHERE s.is_revenue_recognised""")
        d["revenue_kpi"] = scalar(conn, "SELECT net_sales FROM mart.v_kpi_summary")
        d["revenue_fanout"] = scalar(conn, """SELECT sum(o.net_sales) FROM dw.fact_orders o
            JOIN dw.fact_sales fs USING (order_id)
            JOIN dw.dim_order_status s ON s.order_status_key = o.order_status_key
            WHERE s.is_revenue_recognised""")
        d["counts"] = conn.execute(text("""SELECT
            (SELECT count(*) FROM dw.fact_orders) AS orders,
            (SELECT count(*) FROM dw.fact_sales) AS lines,
            (SELECT count(*) FROM dw.dim_customer WHERE customer_key > 0) AS customers,
            (SELECT count(*) FROM dw.dim_product WHERE product_key > 0) AS products,
            (SELECT count(*) FILTER (WHERE NOT is_header_reconciled) FROM dw.fact_orders) AS allocated_orders""")).mappings().one()
    d["queries"] = len(run_analysis.parse_queries())
    d["tests"] = count_tests()
    return d


def count_tests() -> int | None:
    try:
        out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts="],
                             cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=120).stdout
        return sum(1 for line in out.splitlines() if "::" in line)
    except Exception:  # noqa: BLE001 - the count is decoration, not data
        return None


def money_m(v) -> str:
    return f"${Decimal(v) / Decimal(1_000_000):,.2f}M"


def money_k(v) -> str:
    return f"${Decimal(v) / Decimal(1_000):,.0f}K"


def pct(v, digits: int = 1) -> str:
    return f"{Decimal(v) * 100:.{digits}f}%"


# ------------------------------------------------------------------ drawing helpers
def text_box(slide, x, y, w, h, paragraphs, size=16, color=INK, font=BODY, bold=False,
             align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, space_after=6, name=None):
    """paragraphs: str, or list of str / (str, dict) where dict overrides size/color/bold/font."""
    box = slide.shapes.add_textbox(x, y, w, h)
    if name:
        box.name = name
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    items = [paragraphs] if isinstance(paragraphs, str) else paragraphs
    for i, item in enumerate(items):
        txt, opt = (item, {}) if isinstance(item, str) else item
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(opt.get("space_after", space_after))
        run = p.add_run()
        run.text = txt
        f = run.font
        f.size = Pt(opt.get("size", size))
        f.bold = opt.get("bold", bold)
        f.italic = opt.get("italic", False)
        f.name = opt.get("font", font)
        f.color.rgb = opt.get("color", color)
    return box


def bullets(slide, x, y, w, h, items, size=16, color=INK):
    box = slide.shapes.add_textbox(x, y, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(10)
        pPr = p._p.get_or_add_pPr()
        pPr.set("marL", str(Emu(Inches(0.25))))
        pPr.set("indent", str(-Emu(Inches(0.25))))
        bu = pPr.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}buChar", {"char": "•"})
        pPr.append(bu)
        head, _, rest = item.partition(": ")
        if rest:
            r = p.add_run(); r.text = head + ": "; r.font.bold = True
            r.font.size, r.font.name, r.font.color.rgb = Pt(size), BODY, color
            r = p.add_run(); r.text = rest
        else:
            r = p.add_run(); r.text = item
        r.font.size, r.font.name, r.font.color.rgb = Pt(size), BODY, color
    return box


def card(slide, x, y, w, h, fill=TINT, name=None):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    shp.adjustments[0] = 0.08
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    shp.line.fill.background()
    shp.shadow.inherit = False
    if name:
        shp.name = name
    return shp


def stat(slide, x, y, w, h, number, label, number_color=NAVY, fill=TINT, label_color=MUTED):
    card(slide, x, y, w, h, fill=fill, name=f"stat {number}")
    pad = Inches(0.25)
    text_box(slide, x + pad, y + Inches(0.2), w - 2 * pad, Inches(0.8), number, size=34,
             color=number_color, font=HEAD, bold=True)
    text_box(slide, x + pad, y + Inches(1.0), w - 2 * pad, h - Inches(1.15), label, size=14, color=label_color)


def new_slide(prs, title=None, dark=False, source=None, number=True):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background.fill
    bg.solid()
    bg.fore_color.rgb = NAVY if dark else WHITE
    if title:
        text_box(slide, MARGIN, Inches(0.45), W - 2 * MARGIN, Inches(0.9), title, size=32,
                 color=WHITE if dark else INK, font=HEAD, bold=True, anchor=MSO_ANCHOR.BOTTOM, name="Title")
    if source:
        text_box(slide, MARGIN, Inches(6.95), Inches(10.5), Inches(0.3), source, size=10,
                 color=ICE if dark else MUTED, name="Source")
    if number:
        text_box(slide, W - MARGIN - Inches(1), Inches(6.95), Inches(1), Inches(0.3),
                 str(len(prs.slides)), size=10, color=ICE if dark else MUTED, align=PP_ALIGN.RIGHT)
    return slide


def notes(slide, txt: str) -> None:
    slide.notes_slide.notes_text_frame.text = txt


def picture(slide, path: Path, x, y, max_w, max_h):
    from PIL import Image
    iw, ih = Image.open(path).size
    scale = min(max_w / iw, max_h / ih)
    w, h = int(iw * scale), int(ih * scale)
    pic = slide.shapes.add_picture(str(path), x + (max_w - w) // 2, y + (max_h - h) // 2, w, h)
    return pic


def style_chart(chart, number_format, legend=False, value_max=None, value_min=None):
    chart.font.name, chart.font.size = BODY, Pt(12)
    chart.font.color.rgb = MUTED
    chart.has_title = False
    chart.has_legend = legend
    if legend:
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(12)
    va, ca = chart.value_axis, chart.category_axis
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = GRID
    va.major_gridlines.format.line.width = Pt(0.75)
    va.format.line.fill.background()
    va.tick_labels.number_format = number_format
    va.tick_labels.number_format_is_linked = False
    va.tick_labels.font.size = Pt(11)
    if value_max is not None:
        va.maximum_scale = value_max
    if value_min is not None:
        va.minimum_scale = value_min
    ca.format.line.color.rgb = GRID
    ca.tick_labels.font.size = Pt(12)
    ca.has_major_gridlines = False
    plot = chart.plots[0]
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format, dl.number_format_is_linked = number_format, False
    dl.font.size, dl.font.color.rgb = Pt(11), INK
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    return plot


def fill_series(series, color):
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = color


def arrow(slide, x1, y1, x2, y2, color=MUTED):
    conn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x1, y1, x2, y2)
    conn.line.color.rgb, conn.line.width = color, Pt(1.75)
    ln = conn.line._get_or_add_ln()
    ln.append(ln.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd",
                             {"type": "triangle", "w": "med", "len": "med"}))
    return conn


def flow(slide) -> None:
    """Architecture as native shapes (the Graphviz version is too wide to read at slide size)."""
    steps = [("CSV files", "Kaggle, 4 files", "extract.py", RGBColor(0xEE, 0xF2, 0xF6)),
             ("raw", "source as text", "clean.py", RGBColor(0xFD, 0xF0, 0xE8)),
             ("staging", "typed, cleaned", "load.py", RGBColor(0xFD, 0xF0, 0xE8)),
             ("dw", "star schema", "07 SQL", RGBColor(0xFB, 0xD9, 0xC4)),
             ("mart", "KPI views", "Import", RGBColor(0xFB, 0xD9, 0xC4)),
             ("Power BI", "5 pages", "", RGBColor(0xE3, 0xF7, 0xF2)),
             ("Insights", "11 decisions", "", RGBColor(0xE3, 0xF7, 0xF2))]
    bw, gap, y, bh = Inches(1.45), Inches(0.33), Inches(1.75), Inches(1.15)
    for i, (name, sub, via, fill) in enumerate(steps):
        x = MARGIN + i * (bw + gap)
        card(slide, x, y, bw, bh, fill=fill, name=f"flow {name}")
        text_box(slide, x, y + Inches(0.2), bw, Inches(0.45), name, size=18, font=HEAD, bold=True,
                 align=PP_ALIGN.CENTER, color=NAVY)
        text_box(slide, x, y + Inches(0.68), bw, Inches(0.35), sub, size=13, align=PP_ALIGN.CENTER, color=MUTED)
        if i < len(steps) - 1:
            arrow(slide, x + bw + Inches(0.04), y + bh // 2, x + bw + gap - Inches(0.04), y + bh // 2)
        if via:
            text_box(slide, x + bw - Inches(0.3), y + bh + Inches(0.08), gap + Inches(0.6), Inches(0.3), via,
                     size=11, align=PP_ALIGN.CENTER, color=MUTED)
    vx = MARGIN + (bw + gap)
    vw = 4 * bw + 3 * gap
    card(slide, vx, Inches(3.4), vw, Inches(1.05), fill=RGBColor(0xFF, 0xF7, 0xE0), name="validation band")
    text_box(slide, vx + Inches(0.25), Inches(3.5), vw - Inches(0.5), Inches(0.9), [
        ("validate.py checks raw → mart on every run", {"size": 15, "bold": True, "space_after": 2}),
        ("46 rules, 40 blocking · results and every step logged in the audit schema · a failure stops the run",
         {"size": 13, "color": MUTED}),
    ], anchor=MSO_ANCHOR.MIDDLE)


# ------------------------------------------------------------------ slides
def build(d: dict) -> Presentation:
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    c = d["counts"]

    # 1. Title
    s = new_slide(prs, dark=True, number=False)
    text_box(s, MARGIN, Inches(1.7), Inches(11), Inches(1.2), "E-Commerce Sales BI", size=54,
             color=WHITE, font=HEAD, bold=True)
    text_box(s, MARGIN, Inches(2.95), Inches(11), Inches(1.2),
             "From raw CSV files to a trusted PostgreSQL warehouse, a reconciled Power BI model and 11 business decisions",
             size=22, color=ICE)
    text_box(s, MARGIN, Inches(4.9), Inches(11.5), Inches(1.2), [
        ("Python · PostgreSQL · SQL · Power BI · pytest · GitHub Actions", {"size": 16, "color": WHITE}),
        (REPO_URL, {"size": 16, "color": ICE}),
        ("Data: public Kaggle dataset of simulated e-commerce transactions, 2021–2025. "
         "The engineering is real; the insights describe this dataset, not a real company.",
         {"size": 12, "color": ICE}),
    ])
    notes(s, "Portfolio project for BI / data analyst roles. One sentence: I took messy order data, built a "
             "warehouse that every number reconciles to, and turned it into decisions with their value at stake.")

    # 2. Problem
    s = new_slide(prs, "The problem: reports that do not agree with each other",
                  source="Source: data profile and data quality report (docs/data_profile.md, docs/data_quality_report.md)")
    stat(s, MARGIN, Inches(1.7), Inches(3.8), Inches(2.1), f"{c['allocated_orders'] / c['orders']:.2%}",
         f"of orders ({c['allocated_orders']:,}) have line items that do not add up to the order total: $15.26M of difference")
    stat(s, MARGIN, Inches(4.1), Inches(3.8), Inches(2.1), "37.85%",
         "of customer rows carry a wrong lifetime value or order count in the source export")
    text_box(s, Inches(4.9), Inches(1.7), Inches(7.8), Inches(0.5), "Questions leadership could not answer reliably",
             size=20, font=HEAD, bold=True)
    bullets(s, Inches(4.9), Inches(2.35), Inches(7.8), Inches(4.3), [
        "Trend: how are revenue and profit moving, and is a weak month a real decline?",
        "Channels: which sales and marketing channels bring profitable revenue?",
        "Customers: do they come back, and who is worth winning back?",
        "Products: which products drive revenue and which drive margin?",
        "Markets: which countries are growing?",
        "Operations: what do returns, discounts and late deliveries cost?",
    ], size=18)
    notes(s, "Before any dashboard, the data had to be made trustworthy: order headers and lines disagreed, and the "
             "precomputed customer metrics were stale. Six business questions drove every design decision after this.")

    # 3. Architecture
    s = new_slide(prs, "What I built: one command from CSV files to decisions",
                  source="Source: docs/data_architecture.md · run with: python -m src.pipeline")
    flow(s)
    chips = [("2 facts · 9 dims", "star schema in PostgreSQL"),
             ("46 rules", "data-quality checks, 40 blocking"),
             (f"{d['queries']} queries", "SQL analysis with real output"),
             ("48 measures", "Power BI model, reconciled to SQL")]
    cw, gap = Inches(2.85), Inches(0.27)
    for i, (num, lab) in enumerate(chips):
        x = MARGIN + i * (cw + gap)
        card(s, x, Inches(4.85), cw, Inches(1.75))
        text_box(s, x + Inches(0.25), Inches(5.0), cw - Inches(0.5), Inches(0.6), num, size=26, font=HEAD,
                 bold=True, color=NAVY)
        text_box(s, x + Inches(0.25), Inches(5.7), cw - Inches(0.5), Inches(0.8), lab, size=14, color=MUTED)
    notes(s, "Layers: raw keeps the source as text, staging is typed and cleaned, dw is the star schema, mart holds "
             "the KPI definitions once. Validation runs on every layer and a failure stops the run.")

    # 4. Data quality
    s = new_slide(prs, "Fix the source before modelling it",
                  source="Source: docs/data_quality_report.md · revenue bridge to the publisher's own total")
    bullets(s, MARGIN, Inches(1.7), Inches(5.6), Inches(4.9), [
        "Allocation: where lines disagreed with their order, header amounts were allocated to lines in proportion, "
        "in exact cents, so lines always sum to the order",
        "Recompute, don't trust: customer value and order counts are rebuilt from order history",
        "Rejects are kept: invalid rows go to an audit table with the rule that failed, never silently dropped",
        "Rules that fire: 46 checks run on every load; tests corrupt data on purpose to prove each rule catches it",
        "Two of my own defects caught: two early versions of the allocation were wrong, one found by a rule",
    ], size=15)
    picture(s, PROJECT_ROOT / "docs" / "images" / "revenue_bridge.png", Inches(6.6), Inches(1.7),
            Inches(6.1), Inches(4.9))
    notes(s, "The order header matched the publisher's revenue figure to the cent, so the header is the source of "
             "truth. The bridge on the right explains every dollar between all orders placed and recognised revenue.")

    # 5. Warehouse
    s = new_slide(prs, "Two grains, one set of dimensions",
                  source="Source: docs/data_warehouse.md · warehouse/star_schema.png")
    picture(s, PROJECT_ROOT / "warehouse" / "star_schema.png", MARGIN, Inches(1.55), Inches(6.6), Inches(5.2))
    bullets(s, Inches(7.5), Inches(1.75), Inches(5.2), Inches(5.0), [
        f"fact_orders: one row per order ({c['orders']:,}): revenue, delivery, ratings, returns",
        f"fact_sales: one row per order line ({c['lines']:,}): products, categories, brands",
        "Conformed dimensions: both facts filter by the same customer, date, channel and geography",
        "Unknown members (key -1): no fact row is ever dropped by a join",
        "SCD Type 1: the source has no attribute history, so Type 2 would track nothing",
        "Idempotent load: a rerun writes 0 rows; a changed row is rewritten in place",
    ], size=15)
    notes(s, "Order-level measures like rating or delivery days would be repeated on every line in a single "
             "line-level fact and double counted. Two facts at their natural grain avoid that.")

    # 6. Reconciliation
    rev = d["revenue_orders"]
    s = new_slide(prs, "Every layer returns the same revenue, to the cent",
                  source="Source: live warehouse queries; Power BI target from dashboard/reconciliation.md (check R1)")
    text_box(s, MARGIN, Inches(1.7), Inches(6), Inches(1.0), f"${rev:,.2f}", size=44, font=HEAD, bold=True, color=NAVY)
    text_box(s, MARGIN, Inches(2.65), Inches(6), Inches(0.5), "recognised revenue (Completed orders), 2021–2025",
             size=16, color=MUTED)
    rows = [("Source of the number", "Value", "Matches"),
            ("fact_orders (order grain)", f"${d['revenue_orders']:,.2f}", "✓"),
            ("fact_sales (line grain)", f"${d['revenue_lines']:,.2f}", "✓" if d["revenue_lines"] == rev else "✗"),
            ("mart.v_kpi_summary", f"${d['revenue_kpi']:,.2f}", "✓" if d["revenue_kpi"] == rev else "✗"),
            ("Power BI [Net Sales] (target R1)", f"${rev:,.2f}", "to verify")]
    tbl = s.shapes.add_table(len(rows), 3, MARGIN, Inches(3.4), Inches(6.6), Inches(2.6)).table
    for j, wid in enumerate((Inches(3.4), Inches(2.2), Inches(1.0))):
        tbl.columns[j].width = wid
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if i == 0 else (TINT if i % 2 else WHITE)
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT if j else PP_ALIGN.LEFT
            r = p.add_run(); r.text = val
            r.font.size, r.font.name, r.font.bold = Pt(16), BODY, i == 0
            r.font.color.rgb = WHITE if i == 0 else INK
    fan = Decimal(d["revenue_fanout"]) / Decimal(rev)
    stat(s, Inches(7.7), Inches(1.7), Inches(5.0), Inches(2.1), f"{fan:.2f}×",
         "what joining the two facts directly would report: the classic fan-out trap, documented and tested",
         number_color=ORANGE)
    stat(s, Inches(7.7), Inches(4.05), Inches(5.0), Inches(2.1), "14 checks",
         "pair each Power BI measure with the SQL that must produce the same number (money to the cent)")
    notes(s, "Trust is the product. The same revenue comes out of both facts and the reporting layer, and the "
             "dashboard has a written list of numbers it must match before anyone sees it.")

    # 7. Engineering
    s = new_slide(prs, "A pipeline you can schedule and leave alone",
                  source="Source: measured runs in docs/etl_pipeline.md (PostgreSQL 16 in a small container)")
    stat(s, MARGIN, Inches(1.7), Inches(3.8), Inches(2.2), "67 s → 4 s", "full rebuild vs a rerun with nothing changed")
    stat(s, Inches(4.75), Inches(1.7), Inches(3.8), Inches(2.2), "1 row", "rewritten in the warehouse after one product was renamed")
    stat(s, Inches(8.9), Inches(1.7), Inches(3.83), Inches(2.2), f"{d['tests']} tests" if d["tests"] else "pytest",
         "unit, warehouse and corruption tests; CI builds every SQL file on an empty database")
    bullets(s, MARGIN, Inches(4.35), W - 2 * MARGIN, Inches(2.4), [
        "Incremental at three levels: file hashes, a fingerprint of inputs plus code, and row-level upserts",
        "Safe to schedule: an advisory lock prevents overlapping runs; exit code 1 means bad data, 2 means an error",
        "Auditable: every run, step, file and rule result is stored in the audit schema",
    ], size=19)
    notes(s, "These are measured numbers, not estimates. The point for a hiring manager: this runs unattended and "
             "tells you when it should not be trusted.")

    # 8. Dashboard
    s = new_slide(prs, "Power BI: five pages, each answering one question",
                  source="Wireframe generated from the page specification (dashboard/page_specs.md); report screenshots replace it after the build")
    picture(s, PROJECT_ROOT / "dashboard" / "wireframes" / "1_executive_overview.png", MARGIN, Inches(1.6),
            Inches(7.4), Inches(5.0))
    bullets(s, Inches(8.3), Inches(1.75), Inches(4.4), Inches(5.0), [
        "Executive: are we on track, and what needs attention?",
        "Sales: which months, channels and campaigns drive revenue?",
        "Customers: who comes back, and who is at risk?",
        "Products: what sells, and what earns?",
        "Geographic: how do markets compare on profit before tax?",
        "Read-only login: the report sees only the warehouse and reporting views",
    ], size=15)
    notes(s, "Import mode over a direct PostgreSQL connection. Measures implement the same locked KPI definitions "
             "as the SQL views, so the two cannot disagree without a reconciliation check failing.")

    # 9. Insight: tax
    q25 = [r for r in d["Q25"] if r["country"] != "All countries"][::-1]  # bar charts draw the first category at the bottom
    tot = next(r for r in d["Q25"] if r["country"] == "All countries")
    s = new_slide(prs, "Insight: the reported profit includes sales tax",
                  source="Source: Q25 (docs/sql_analysis.md) · margin before tax = (merchandise value − product cost) ÷ merchandise value")
    cd = CategoryChartData()
    cd.categories = [f"{r['country']} ({pct(r['tax_rate'], 0)} tax)" for r in q25]
    cd.add_series("Margin before tax", [float(r["margin_ex_tax"]) for r in q25])
    cd.add_series("Reported margin", [float(r["reported_margin"]) for r in q25])
    ch = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, MARGIN, Inches(1.55), Inches(7.6), Inches(5.25), cd).chart
    plot = style_chart(ch, "0%", legend=True, value_max=0.55, value_min=0)
    ch.value_axis.major_unit = 0.1
    plot.gap_width, plot.overlap = 60, -10
    fill_series(plot.series[0], BLUE)
    fill_series(plot.series[1], ORANGE)
    text_box(s, Inches(8.6), Inches(1.7), Inches(4.1), Inches(5.0), [
        (pct(tot["tax_share_of_profit"]), {"size": 40, "font": HEAD, "bold": True, "color": NAVY}),
        (f"of reported gross profit is sales tax ({money_m(tot['tax_in_profit'])} of {money_m(tot['reported_gross_profit'])})",
         {"size": 15, "color": MUTED, "space_after": 18}),
        ("Reported margin ranks countries by their tax rate. Before tax, every country earns about the same.",
         {"size": 16, "space_after": 12}),
        ("Action: compare markets on Profit before Tax, now a reconciled Power BI measure.", {"size": 16, "bold": True}),
    ])
    notes(s, "This changed one of my own earlier findings: the USA looked like the least profitable market. "
             "It was a tax artefact. The data owner should confirm the profit definition.")

    # 10. Insight: returns
    ret = [r for r in d["Q26"] if r["status_group"] == "Returned"]
    q27 = {r["lever"]: r for r in d["Q27"]}
    r_all, r_op = q27["Returned orders 2025"], q27["Returned 2025 for operational reasons"]
    s = new_slide(prs, "Insight: returns are rising, and half are fixable",
                  source="Source: Q26, Q27, Q20 · Return Rate = returned ÷ (recognised + returned) orders · change 2021→2025 tested: z = "
                         f"{ret[-1]['z_vs_2021']}")
    cd = CategoryChartData()
    cd.categories = [str(r["year_number"]) for r in ret]
    cd.add_series("Return Rate", [float(r["return_rate_kpi"]) for r in ret])
    ch = s.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, MARGIN, Inches(1.55), Inches(7.0), Inches(5.25), cd).chart
    plot = style_chart(ch, "0.0%", value_min=0.07, value_max=0.082)  # a line, not bars, so a non-zero baseline is honest
    ch.value_axis.major_unit = 0.002
    plot.data_labels.position = XL_LABEL_POSITION.ABOVE
    ser = plot.series[0]
    ser.smooth = False
    ser.format.line.color.rgb, ser.format.line.width = BLUE, Pt(2.5)
    ser.marker.size = 9
    ser.marker.format.fill.solid()
    ser.marker.format.fill.fore_color.rgb = BLUE
    ser.marker.format.line.color.rgb = WHITE
    text_box(s, Inches(8.0), Inches(1.7), Inches(4.7), Inches(5.0), [
        (money_m(r_all["net_sales"]), {"size": 40, "font": HEAD, "bold": True, "color": NAVY}),
        (f"of 2025 orders were returned ({r_all['volume']:,} orders)", {"size": 15, "color": MUTED, "space_after": 14}),
        (money_m(r_op["net_sales"]), {"size": 40, "font": HEAD, "bold": True, "color": ORANGE}),
        ("returned for operational reasons: damaged, defective, wrong product, late", {"size": 15, "color": MUTED, "space_after": 14}),
        ("Action: root-cause review by warehouse and supplier; target the 2021 rate (about $0.20M a year).",
         {"size": 16, "bold": True}),
    ])
    notes(s, "The axis starts at 6% to show a half-point change; the labels carry the values. Customers whose first "
             "order was returned came back as often as anyone, so the cost is the lost sale, not the customer.")

    # 11. Insight: discounts
    q16 = d["Q16"]
    deep, deep_loss = q27["Recognised lines at 40%+ discount 2025"], q27["Loss-making lines at 40%+ discount 2025"]
    ref = q27["Recognised revenue 2025 (reference)"]
    s = new_slide(prs, "Insight: discounts of 40% or more earn almost nothing",
                  source="Source: Q16 (all years, margin before tax), Q27 (2025) · the margin effect is arithmetic; the effect on volume needs a test")
    cd = CategoryChartData()
    cd.categories = [r["discount_band"] for r in q16]
    cd.add_series("Margin before tax", [float(r["margin_before_tax"]) for r in q16])
    ch = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, MARGIN, Inches(1.55), Inches(7.0), Inches(5.25), cd).chart
    plot = style_chart(ch, "0%", value_min=0, value_max=0.5)
    ch.value_axis.major_unit = 0.1
    plot.gap_width = 70
    fill_series(plot.series[0], BLUE)
    last = plot.series[0].points[len(q16) - 1]
    last.format.fill.solid()
    last.format.fill.fore_color.rgb = ORANGE
    text_box(s, Inches(8.0), Inches(1.7), Inches(4.7), Inches(5.0), [
        (pct(Decimal(deep["net_sales"]) / Decimal(ref["net_sales"])), {"size": 40, "font": HEAD, "bold": True, "color": NAVY}),
        ("of 2025 revenue came from lines discounted 40% or more", {"size": 15, "color": MUTED, "space_after": 14}),
        (pct(Decimal(deep["profit_before_tax"]) / Decimal(ref["profit_before_tax"])),
         {"size": 40, "font": HEAD, "bold": True, "color": ORANGE}),
        (f"of profit before tax; {deep_loss['volume']:,} of those lines lost {money_k(-deep_loss['profit_before_tax'])}",
         {"size": 15, "color": MUTED, "space_after": 14}),
        ("Action: cap at 40% and block below-cost lines, tested on a holdout group first.", {"size": 16, "bold": True}),
    ])
    notes(s, f"Bounds, not a forecast: losing every 40%+ line would cost {money_m(deep['net_sales'])} of revenue but only "
             f"{money_k(deep['profit_before_tax'])} of profit; pricing the loss-making lines at break-even would add up to "
             f"{money_k(-deep_loss['profit_before_tax'])}.")

    # 12. Insight: noise
    q21 = d["Q21"]
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    s = new_slide(prs, "Insight: the weak months are noise, not decline",
                  source="Source: Q21 · z = change ÷ standard error of the difference between two sums of orders · |z| < 2 is normal variation")
    cd = CategoryChartData()
    cd.categories = [months[r["month_number"] - 1] for r in q21]
    cd.add_series("z-score, 2025 vs 2024", [float(r["z_score"]) for r in q21])
    ch = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, MARGIN, Inches(1.55), Inches(7.6), Inches(5.25), cd).chart
    plot = style_chart(ch, "0.0", value_min=-3, value_max=3)
    ch.value_axis.major_unit = 1
    ch.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
    plot.gap_width = 60
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    fill_series(plot.series[0], BLUE)
    for i, r in enumerate(q21):
        if abs(r["z_score"]) >= 2:
            pt = plot.series[0].points[i]
            pt.format.fill.solid()
            pt.format.fill.fore_color.rgb = ORANGE
    worst = min(q21, key=lambda r: r["change"])
    text_box(s, Inches(8.6), Inches(1.7), Inches(4.1), Inches(5.0), [
        (f"{sum(1 for r in q21 if r['change'] < 0)} of 12", {"size": 40, "font": HEAD, "bold": True, "color": NAVY}),
        (f"months were below 2024; the worst, {months[worst['month_number'] - 1]}, by {money_k(-worst['change'])} "
         f"(z = {worst['z_score']})", {"size": 15, "color": MUTED, "space_after": 14}),
        ("None of the declines is beyond normal variation. Only August's rise crosses 2, and one month in twelve "
         "is expected to by chance.", {"size": 16, "space_after": 12}),
        ("Action: add ±2 standard-error control limits to the monthly chart before reacting.", {"size": 16, "bold": True}),
    ])
    notes(s, "This answers 'why is revenue declining in certain months': mostly, it is not. Reacting to noise with "
             "discounts would be expensive, as the previous slide shows.")

    # 13. Recommendations
    pend = q27["Pending orders 2025, paid but not completed"]
    s = new_slide(prs, "Recommendations and the value behind each",
                  source="Source: docs/business_insights.md · values are 2025 bases from Q27; scenarios state their assumptions · no cost data, so values are gross")
    recs = [("Recommendation", "Evidence", "Value at stake (2025)"),
            ("Report Profit before Tax; compare markets on it", "Arithmetic (Q25)",
             f"{money_m(tot['tax_in_profit'])} of reported profit is tax"),
            ("Reconcile paid orders stuck in Pending; alert after 14 days", "Arithmetic (Q26, Q27)",
             f"{pend['volume']:,} orders, {money_m(pend['net_sales'])}"),
            ("Root-cause operational returns; target the 2021 rate", "Trend test (Q26), z = 2.4", "≈ $0.20M a year"),
            ("Cap discounts at 40%, tested on a holdout", "Arithmetic + test (Q16, Q27)",
             f"−{money_k(deep['profit_before_tax'])} to +{money_k(-deep_loss['profit_before_tax'])} profit"),
            ("Win back At Risk customers, with a control group", "Descriptive (Q10)", "$63K revenue per point reactivated"),
            ("Control limits on monthly reporting", "Noise test (Q21)", "Fewer false alarms")]
    tbl = s.shapes.add_table(len(recs), 3, MARGIN, Inches(1.65), W - 2 * MARGIN, Inches(4.9)).table
    for j, wid in enumerate((Inches(5.6), Inches(3.1), Inches(3.43))):
        tbl.columns[j].width = wid
    for i, row in enumerate(recs):
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if i == 0 else (TINT if i % 2 else WHITE)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            r = p.add_run(); r.text = val
            r.font.size, r.font.name, r.font.bold = Pt(15), BODY, i == 0 or j == 2
            r.font.color.rgb = WHITE if i == 0 else INK
    notes(s, "Every row traces to a query. Two findings were honest nulls and are in the report too: nothing in a "
             "customer's first order predicts whether they return, and no market grows beyond chance.")

    # 14. Limits and next steps
    s = new_slide(prs, "What the data cannot tell us, and what comes next",
                  source="Source: docs/business_insights.md (limits), README (status)")
    card(s, MARGIN, Inches(1.7), Inches(5.85), Inches(4.9))
    card(s, Inches(6.88), Inches(1.7), Inches(5.85), Inches(4.9))
    text_box(s, MARGIN + Inches(0.3), Inches(1.95), Inches(5.3), Inches(0.5), "Limits", size=22, font=HEAD, bold=True)
    bullets(s, MARGIN + Inches(0.3), Inches(2.6), Inches(5.3), Inches(3.9), [
        "Simulated data: flat trends and even retention are typical of generated data",
        "No costs or spend: impacts are gross; return on ad spend cannot be computed",
        "No experiments: findings are associations, so actions come with a test",
        "Unclear source labels: the profit definition and Default_Campaign need the data owner",
    ], size=18)
    text_box(s, Inches(7.18), Inches(1.95), Inches(5.3), Inches(0.5), "Next steps", size=22, font=HEAD, bold=True)
    bullets(s, Inches(7.18), Inches(2.6), Inches(5.3), Inches(3.9), [
        "Finish the Power BI build and sign off the 14 reconciliation checks",
        "Run the discount-cap and win-back tests to measure causal effects",
        "Add spend and cost data to move from gross value to return on investment",
        "At larger scale: partition the facts, add incremental refresh, move SQL models to dbt",
    ], size=18)
    notes(s, "Being clear about limits is part of the deliverable: a recommendation without its uncertainty is how "
             "teams end up chasing noise.")

    # 15. Close
    s = new_slide(prs, dark=True, number=False)
    text_box(s, MARGIN, Inches(2.0), Inches(11), Inches(1.0), "Reproduce it in one command", size=40, font=HEAD,
             bold=True, color=WHITE)
    text_box(s, MARGIN, Inches(3.2), Inches(11), Inches(2.5), [
        ("python -m src.pipeline --docs", {"size": 24, "font": "Courier New", "color": WHITE, "space_after": 18}),
        ("Builds the warehouse, runs 46 data-quality checks, and regenerates the data dictionary, diagrams, "
         "analysis output and dashboard specs from the data. This deck: python -m src.build_deck.",
         {"size": 18, "color": ICE, "space_after": 24}),
        (REPO_URL, {"size": 18, "color": WHITE}),
    ])
    notes(s, "Close by offering to walk through any layer: the allocation method, the star schema, the reconciliation "
             "checks, or a specific recommendation.")
    return prs


def to_pdf(pptx: Path) -> Path | None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        log.warning("LibreOffice not found: skipped the PDF")
        return None
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(pptx.parent), str(pptx)],
                   check=True, timeout=300)
    return pptx.with_suffix(".pdf")


# Slides shown in the README, exported from the PDF so they match the deck.
README_SLIDES = {9: "insight_profit_includes_tax", 12: "insight_monthly_noise"}


def export_readme_images(pdf: Path) -> None:
    if not shutil.which("pdftoppm"):
        log.warning("pdftoppm not found: README slide images not refreshed")
        return
    for page, name in README_SLIDES.items():
        subprocess.run(["pdftoppm", "-png", "-r", "100", "-f", str(page), "-l", str(page), "-singlefile",
                        str(pdf), str(PROJECT_ROOT / "docs" / "images" / name)], check=True)
    log.info("refreshed %d README images in docs/images", len(README_SLIDES))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pdf", action="store_true", help="also convert to PDF with LibreOffice")
    args = ap.parse_args(argv)
    OUT_DIR.mkdir(exist_ok=True)
    prs = build(load_data())
    prs.core_properties.title = "E-Commerce Sales BI"
    prs.core_properties.author = "hikhmandr"
    prs.save(PPTX)
    log.info("wrote %s (%d slides)", PPTX.relative_to(PROJECT_ROOT), len(prs.slides))
    if args.pdf and (pdf := to_pdf(PPTX)):
        log.info("wrote %s", pdf.relative_to(PROJECT_ROOT))
        export_readme_images(pdf)
    return 0


if __name__ == "__main__":
    sys.exit(main())
