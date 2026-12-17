"""Documentation checks: links resolve, and lineage references exist in the warehouse."""
from __future__ import annotations

import re
from urllib.parse import unquote

import pytest
from sqlalchemy import text

from src.config import PROJECT_ROOT

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", ".pytest_cache"}
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)|!\[[^\]]*\]\(([^)\s]+)\)")


def _markdown_files():
    for p in PROJECT_ROOT.rglob("*.md"):
        if not SKIP_DIRS.intersection(p.relative_to(PROJECT_ROOT).parts):
            yield p


def test_every_relative_link_in_markdown_resolves():
    broken = []
    for md in _markdown_files():
        body = re.sub(r"```.*?```", "", md.read_text(encoding="utf-8"), flags=re.S)
        for m in LINK.finditer(body):
            target = m.group(1) or m.group(2)
            if re.match(r"^(https?:|mailto:|#)", target):
                continue
            path = unquote(target.split("#", 1)[0])
            if not (md.parent / path).exists():
                broken.append(f"{md.relative_to(PROJECT_ROOT)} -> {target}")
    assert not broken, "broken links:\n" + "\n".join(broken)


def _db_ready() -> bool:
    try:
        from src.utils import get_engine
        with get_engine().connect() as conn:
            return conn.execute(text("SELECT to_regclass('mart.customer_rfm')")).scalar() is not None
    except Exception:
        return False


@pytest.mark.skipif(not _db_ready(), reason="warehouse not built")
def test_lineage_references_exist_in_the_warehouse():
    from src.utils import get_engine
    doc = (PROJECT_ROOT / "docs" / "data_lineage.md").read_text(encoding="utf-8")
    refs = set(re.findall(r"`((?:raw|staging|dw|mart|audit)\.[a-z_]+(?:\.[a-z_]+)?)`", doc))
    assert len(refs) > 30
    with get_engine().connect() as conn:
        cols = {f"{s}.{t}.{c}" for s, t, c in conn.execute(text(
            "SELECT n.nspname, c.relname, a.attname FROM pg_attribute a "
            "JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname IN ('raw','staging','dw','mart','audit') AND a.attnum > 0 AND NOT a.attisdropped"))}
    tables = {c.rsplit(".", 1)[0] for c in cols}
    missing = sorted(r for r in refs if r not in (cols if r.count(".") == 2 else tables))
    assert not missing, f"lineage references not in the warehouse: {missing}"


@pytest.mark.skipif(not _db_ready(), reason="warehouse not built")
def test_presentation_builds_from_the_warehouse(monkeypatch):
    from src import build_deck
    monkeypatch.setattr(build_deck, "count_tests", lambda: 1)
    prs = build_deck.build(build_deck.load_data())
    assert len(prs.slides) == 15
    texts = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "$144,195,838.50" in texts
    assert not re.search(r"\bNone\b(?! of)|\bnan\b", texts), "a missing value reached a slide"
