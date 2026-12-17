"""Read-only database login for Power BI.

Power BI connects with its own login that can only SELECT from the reporting
schemas (dw and mart). It cannot see raw, staging or audit, and cannot change
anything. The pipeline's own user (PGUSER) is never put into Power BI.

  python -m src.reporting_access      create the login (or reset its password) and grant access

Settings (environment / .env):
  POWERBI_USER      login name, default powerbi_reader
  POWERBI_PASSWORD  its password (required to create the login; never stored in code)

The dw schema is dropped and recreated by `--rebuild`, which removes grants, so the
load step calls grant_read_access() after every load. It does nothing when the
login does not exist yet.
"""
from __future__ import annotations

import os

from psycopg import sql
from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.utils import get_engine, get_logger

log = get_logger("reporting_access")

REPORTING_SCHEMAS = ("dw", "mart")


def reader_name() -> str:
    return os.getenv("POWERBI_USER", "powerbi_reader")


def role_exists(engine: Engine, role: str) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :r)"),
                                 {"r": role}).scalar())


def _execute(engine: Engine, statements: list[sql.Composable]) -> None:
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cur:
            for stmt in statements:
                cur.execute(stmt)
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


def grant_read_access(engine: Engine, role: str | None = None) -> bool:
    """Grant SELECT on every table and view in dw and mart. Returns False if the role is missing."""
    role = role or reader_name()
    if not role_exists(engine, role):
        return False
    r = sql.Identifier(role)
    stmts: list[sql.Composable] = []
    for schema in REPORTING_SCHEMAS:
        s = sql.Identifier(schema)
        stmts += [sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(s, r),
                  sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(s, r)]
    _execute(engine, stmts)
    log.info("granted read access on %s to %s", ", ".join(REPORTING_SCHEMAS), role)
    return True


def ensure_reader(engine: Engine, password: str, role: str | None = None) -> None:
    """Create the read-only login, or reset its password, then grant access."""
    role = role or reader_name()
    r = sql.Identifier(role)
    pw = sql.Literal(password)
    if role_exists(engine, role):
        stmt = sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(r, pw)
        log.info("login %s exists: password reset", role)
    else:
        stmt = sql.SQL("CREATE ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                       "NOINHERIT CONNECTION LIMIT 10 PASSWORD {}").format(r, pw)
        log.info("creating login %s", role)
    db = sql.Identifier(engine.url.database)
    _execute(engine, [stmt, sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db, r)])
    grant_read_access(engine, role)


def main() -> None:
    password = os.getenv("POWERBI_PASSWORD")
    if not password:
        raise SystemExit("Set POWERBI_PASSWORD in .env first (see .env.example)")
    ensure_reader(get_engine(), password)


if __name__ == "__main__":
    main()
