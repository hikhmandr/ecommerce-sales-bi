"""Run the analytical query catalogue and write docs/sql_analysis.md.

Each query in sql/08_analytical_queries.sql carries @query / @question / @logic /
@decision / @finding annotations. This script runs every query against the
warehouse and writes a markdown report with the question, the SQL, the real
output and the finding, so the documented numbers always come from a run.

Usage:  python -m src.run_analysis [--check]
  --check  fail (exit 1) if a query errors or a finding is still a placeholder
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text

from src.config import PROJECT_ROOT
from src.utils import get_engine, get_logger

log = get_logger("run_analysis")

QUERY_FILE = PROJECT_ROOT / "sql" / "08_analytical_queries.sql"
REPORT_FILE = PROJECT_ROOT / "docs" / "sql_analysis.md"
MAX_ROWS = 40

_SPLIT = re.compile(r"^--\s*@query\s+(?=Q\d+\b)", re.MULTILINE)
_ANNOTATION = re.compile(r"^--\s*@(\w+)\s+(.*)$", re.MULTILINE)
PLACEHOLDER = "PLACEHOLDER"


@dataclass
class Query:
    query_id: str
    title: str
    sql: str
    notes: dict[str, str] = field(default_factory=dict)


def parse_queries(path: Path = QUERY_FILE) -> list[Query]:
    """Split the file at '-- @query Qnn Title' lines and read the annotations."""
    chunks = _SPLIT.split(path.read_text(encoding="utf-8"))[1:]
    queries: list[Query] = []
    for chunk in chunks:
        header, _, _ = chunk.partition("\n")
        query_id, _, title = header.strip().partition(" ")
        notes = {k: v.strip() for k, v in _ANNOTATION.findall(chunk)}
        sql_lines = [ln for ln in chunk.splitlines()[1:] if not ln.lstrip().startswith("--")]
        sql = "\n".join(sql_lines).strip()
        for key in ("question", "logic", "decision", "finding"):
            if key not in notes:
                raise ValueError(f"{query_id}: missing @{key}")
        queries.append(Query(query_id, title.strip(), sql, notes))
    ids = [q.query_id for q in queries]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate query ids in {path.name}")
    return queries


def _fmt(value, column: str = "") -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return f"{value:,}" if abs(value) >= 1000 else str(value)
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    if isinstance(value, int) and not isinstance(value, bool):
        # years, ranks and numbers-as-labels read better without separators
        if any(tag in column for tag in ("year", "rank", "number", "months")):
            return str(value)
        return f"{value:,}"
    return str(value).replace("|", "\\|")


def to_markdown(columns: list[str], rows: list[tuple]) -> str:
    out = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    out += ["| " + " | ".join(_fmt(v, c) for v, c in zip(row, columns)) + " |" for row in rows[:MAX_ROWS]]
    if len(rows) > MAX_ROWS:
        out.append(f"\n_{len(rows) - MAX_ROWS} more rows not shown._")
    return "\n".join(out)


def run(check: bool = False) -> int:
    queries = parse_queries()
    engine = get_engine()
    sections: list[str] = []
    problems: list[str] = []
    with engine.connect() as conn:
        for q in queries:
            try:
                result = conn.execute(text(q.sql))
                columns, rows = list(result.keys()), result.fetchall()
            except Exception as exc:  # noqa: BLE001 - report every failing query, then fail
                conn.rollback()
                problems.append(f"{q.query_id} failed: {exc.__class__.__name__}: {exc}")
                log.error("%s failed: %s", q.query_id, exc)
                continue
            if q.notes["finding"] == PLACEHOLDER:
                problems.append(f"{q.query_id} has no finding yet")
            log.info("%s %s: %d rows", q.query_id, q.title, len(rows))
            sections.append("\n".join([
                f"## {q.query_id}. {q.title}",
                "",
                f"**Business question.** {q.notes['question']}",
                "",
                f"**Logic.** {q.notes['logic']}",
                "",
                "<details><summary>SQL</summary>",
                "",
                "```sql",
                q.sql,
                "```",
                "</details>",
                "",
                "**Output** (real run)",
                "",
                to_markdown(columns, rows),
                "",
                f"**Finding.** {q.notes['finding']}",
                "",
                f"**Decision supported.** {q.notes['decision']}",
                "",
            ]))

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    toc = "\n".join(f"- [{q.query_id}. {q.title}](#{_anchor(q)})" for q in queries)
    report = "\n".join([
        "# SQL analysis: questions, queries and real results",
        "",
        f"_Generated by `python -m src.run_analysis` from `sql/08_analytical_queries.sql` on {stamp}. "
        "Do not edit by hand: edit the SQL file and regenerate._",
        "",
        "All revenue figures are recognised (Completed) orders unless a query says otherwise. "
        "Ratios are shown as fractions (0.4144 = 41.44%). The data is a simulated dataset (see `data/README.md`), "
        "so findings describe this dataset; they are not claims about a real company.",
        "",
        toc,
        "",
        *sections,
    ])
    REPORT_FILE.write_text(report, encoding="utf-8")
    log.info("wrote %s (%d queries)", REPORT_FILE.relative_to(PROJECT_ROOT), len(sections))

    for p in problems:
        log.warning(p)
    if check and problems:
        return 1
    return 0


def _anchor(q: Query) -> str:
    slug = f"{q.query_id}. {q.title}".lower()
    slug = re.sub(r"[^\w\- ]", "", slug)
    return slug.replace(" ", "-")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail on query errors or placeholder findings")
    sys.exit(run(check=parser.parse_args().check))
