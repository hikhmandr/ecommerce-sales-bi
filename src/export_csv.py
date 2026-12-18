"""Export the Power BI model's 14 tables to CSV, for loading Power BI without a database.

Writes to dashboard/csv/ (git-ignored):
  <table>.csv            one file per Power BI table, same names and columns as the
                         PostgreSQL connection (dashboard/power_query.m)
  manifest.json          row counts and money totals per file, checked after writing
and generates dashboard/power_query_csv.m: the same queries, reading the CSV folder,
with every column typed from the warehouse catalog.

CSV format: UTF-8, comma-separated, header row, '.' decimal separator, ISO dates,
booleans as true/false, NULL as an empty field. The M code parses with culture
en-US, so it works on Windows set to any regional format (e.g. Indonesian, which
uses ',' as the decimal separator).

Usage:  python -m src.export_csv
"""
from __future__ import annotations

import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

from psycopg import sql
from sqlalchemy import text

from src.config import PROJECT_ROOT
from src.utils import get_engine, get_logger

log = get_logger("export_csv")
OUT_DIR = PROJECT_ROOT / "dashboard" / "csv"
M_FILE = PROJECT_ROOT / "dashboard" / "power_query_csv.m"

# Power BI table name -> (schema, relation). Same mapping as dashboard/power_query.m.
TABLES = {
    "dim_date": ("dw", "dim_date"),
    "dim_customer": ("dw", "dim_customer"),
    "dim_geography": ("dw", "dim_geography"),
    "dim_product": ("dw", "dim_product"),
    "dim_sales_channel": ("dw", "dim_sales_channel"),
    "dim_marketing": ("dw", "dim_marketing"),
    "dim_payment_method": ("dw", "dim_payment_method"),
    "dim_order_status": ("dw", "dim_order_status"),
    "dim_fulfillment": ("dw", "dim_fulfillment"),
    "fact_orders": ("dw", "fact_orders"),
    "fact_sales": ("dw", "fact_sales"),
    "customer_rfm": ("mart", "v_customer_rfm"),
    "product_abc": ("mart", "v_product_abc"),
    "cohort_retention": ("mart", "v_cohort_retention"),
}
# Same list as LoadTable in dashboard/power_query.m: typed as Fixed Decimal (exact to the cent).
MONEY = {"gross_sales", "discount_amount", "merchandise_sales", "tax_amount", "shipping_cost",
         "net_sales", "product_cost", "profit", "unit_price", "list_price", "unit_cost",
         "unit_margin", "acquisition_cost", "monetary", "lifetime_profit", "avg_order_value"}


def m_type(column: str, data_type: str) -> str:
    if column in MONEY:
        return "Currency.Type"
    return {
        "smallint": "Int64.Type", "integer": "Int64.Type", "bigint": "Int64.Type",
        "numeric": "type number", "double precision": "type number", "real": "type number",
        "boolean": "type logical", "date": "type date",
        "timestamp without time zone": "type datetime", "timestamp with time zone": "type datetimezone",
    }.get(data_type, "type text")


def columns(conn, schema: str, relation: str) -> list[tuple[str, str]]:
    rows = conn.execute(text("""
        SELECT column_name, data_type FROM information_schema.columns
        WHERE table_schema = :s AND table_name = :t AND column_name NOT LIKE 'dw\\_%'
        ORDER BY ordinal_position"""), {"s": schema, "t": relation}).fetchall()
    if not rows:
        raise RuntimeError(f"{schema}.{relation} not found: build the warehouse first (python -m src.pipeline)")
    return [(c, d) for c, d in rows]


def export_table(raw_conn, schema: str, relation: str, cols: list[tuple[str, str]], path: Path) -> None:
    select_list = sql.SQL(", ").join(
        # booleans as true/false (COPY would write t/f); timestamps without time zone in ISO form
        sql.SQL("{c}::text AS {c}").format(c=sql.Identifier(c)) if d == "boolean"
        else sql.SQL("to_char({c}, 'YYYY-MM-DD\"T\"HH24:MI:SS') AS {c}").format(c=sql.Identifier(c))
        if d.startswith("timestamp") else sql.Identifier(c)
        for c, d in cols)
    copy = sql.SQL("COPY (SELECT {cols} FROM {rel}) TO STDOUT WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')").format(
        cols=select_list, rel=sql.Identifier(schema, relation))
    with raw_conn.cursor() as cur, path.open("wb") as fh:
        with cur.copy(copy) as cp:
            for chunk in cp:
                fh.write(chunk)


def check_file(path: Path, cols: list[tuple[str, str]]) -> dict:
    """Re-read the written file: row count and exact money totals, compared with SQL afterwards."""
    money = [c for c, _ in cols if c in MONEY]
    totals = {c: Decimal(0) for c in money}
    rows = 0
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if [c for c, _ in cols] != reader.fieldnames:
            raise RuntimeError(f"{path.name}: header does not match the table columns")
        for row in reader:
            rows += 1
            for c in money:
                if row[c]:
                    totals[c] += Decimal(row[c])
    return {"rows": rows, "money_totals": {c: str(v) for c, v in totals.items()}}


def sql_totals(conn, schema: str, relation: str, cols: list[tuple[str, str]]) -> dict:
    money = [c for c, _ in cols if c in MONEY]
    parts = ["count(*) AS rows"] + [f'coalesce(sum("{c}"), 0) AS "{c}"' for c in money]
    r = conn.execute(text(f'SELECT {", ".join(parts)} FROM "{schema}"."{relation}"')).mappings().one()
    return {"rows": r["rows"], "money_totals": {c: str(Decimal(r[c])) for c in money}}


def render_m(catalog: dict[str, list[tuple[str, str]]]) -> str:
    out = [
        "// =====================================================================",
        "// power_query_csv.m: Power Query (M) for the CSV version of the model.",
        "// GENERATED by src/export_csv.py from the warehouse catalog: do not edit by hand.",
        "//",
        "// Same 14 tables, names and columns as power_query.m (the PostgreSQL version),",
        "// so measures.dax, the relationships and the reconciliation checks are unchanged.",
        "//",
        "// How to use (Power BI Desktop > Home > Transform data):",
        "//   1. Create the parameter CsvFolder: the folder holding the CSV files, ending in \\",
        "//      (Home > Manage Parameters > New, type Text), or paste its block as a Blank Query.",
        "//   2. Create the function LoadCsv (Blank Query > Advanced Editor), then right-click it",
        "//      and untick Enable load.",
        "//   3. For each table block: New Source > Blank Query, rename it to the table name,",
        "//      open Advanced Editor, paste the block. Then Close & Apply.",
        "//",
        "// Parsing uses culture en-US, so '.' is always the decimal separator whatever the",
        "// Windows regional setting (important for Indonesian or European formats).",
        "// =====================================================================",
        "",
        "// ---------------------------------------------------------------- query: CsvFolder (parameter)",
        '"C:\\ecommerce-sales-bi-csv\\" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]',
        "",
        "// ---------------------------------------------------------------- query: LoadCsv (function; disable load)",
        "(name as text, types as list) as table =>",
        "let",
        '    Source = Csv.Document(File.Contents(CsvFolder & name & ".csv"),',
        '        [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        "    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
        "    // an empty field is NULL in the warehouse",
        "    Nulls = Table.TransformColumns(Promoted, {}, each if _ = \"\" then null else _),",
        '    Typed = Table.TransformColumnTypes(Nulls, types, "en-US")',
        "in",
        "    Typed",
    ]
    for name, cols in catalog.items():
        types = ",\n        ".join(f'{{"{c}", {m_type(c, d)}}}' for c, d in cols)
        body = f'LoadCsv("{name}", {{\n        {types}\n    }})'
        out += ["", f"// query: {name}"]
        if name == "fact_sales":
            out += [
                "// adds the discount band used on the Product page (same bands as SQL query Q16)",
                "let",
                f"    T = {body},",
                '    Banded = Table.AddColumn(T, "discount_band", each',
                '        if [discount_rate] = 0 then "0%"',
                '        else if [discount_rate] < 0.10 then "0-10%"',
                '        else if [discount_rate] < 0.20 then "10-20%"',
                '        else if [discount_rate] < 0.30 then "20-30%"',
                '        else if [discount_rate] < 0.40 then "30-40%"',
                '        else "40%+", type text),',
                '    Sort = Table.AddColumn(Banded, "discount_band_sort", each',
                "        if [discount_rate] = 0 then 0",
                "        else if [discount_rate] < 0.10 then 1",
                "        else if [discount_rate] < 0.20 then 2",
                "        else if [discount_rate] < 0.30 then 3",
                "        else if [discount_rate] < 0.40 then 4",
                "        else 5, Int64.Type)",
                "in",
                "    Sort",
            ]
        else:
            out.append(body)
    return "\n".join(out) + "\n"


def run() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    engine = get_engine()
    catalog, manifest, problems = {}, {}, []
    with engine.connect() as conn:
        raw = conn.connection.driver_connection
        for name, (schema, relation) in TABLES.items():
            cols = columns(conn, schema, relation)
            catalog[name] = cols
            path = OUT_DIR / f"{name}.csv"
            export_table(raw, schema, relation, cols, path)
            raw.commit()
            written, expected = check_file(path, cols), sql_totals(conn, schema, relation, cols)
            if written != expected:
                problems.append(f"{name}: file {written} != warehouse {expected}")
            manifest[name] = {"source": f"{schema}.{relation}", **written,
                              "bytes": path.stat().st_size}
            log.info("%-18s %9d rows  %6.1f MB", name, written["rows"], path.stat().st_size / 1e6)
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    M_FILE.write_text(render_m(catalog), encoding="utf-8")
    log.info("wrote %s and %s", OUT_DIR.relative_to(PROJECT_ROOT), M_FILE.relative_to(PROJECT_ROOT))
    if problems:
        for p in problems:
            log.error(p)
        return 1
    log.info("check passed: every file has the same rows and money totals as the warehouse")
    return 0


if __name__ == "__main__":
    sys.exit(run())
