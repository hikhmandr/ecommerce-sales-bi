"""Validate step: run the data-quality rule catalogue and record the results.

Rules live in SQL files (one source of truth, also runnable with psql). Each
rule is annotated with @rule / @severity / @threshold / @description and
returns a single `violations` number.

* ERROR rule over its threshold  -> the run FAILS (pipeline stops)
* WARN rule over its threshold   -> logged as a warning (known issue got worse)
* Results of every rule go to audit.dq_results for trend monitoring.

Usage:  python -m src.validate [rule_file.sql ...]   (default: staging + dw + mart rule files)
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text

from src.audit import tracked_run
from src.config import PROJECT_ROOT
from src.utils import get_engine, get_logger

log = get_logger("validate")

DEFAULT_RULE_FILES = [PROJECT_ROOT / "sql" / "03_data_quality.sql",
                      PROJECT_ROOT / "sql" / "06_dw_quality.sql",
                      PROJECT_ROOT / "sql" / "09_mart_quality.sql"]
# a rule starts at a line "-- @rule RULE_ID" (an upper-case id alone on the line)
_RULE_SPLIT = re.compile(r"^--\s*@rule\s+(?=[A-Z][A-Z0-9_]*\s*$)", re.MULTILINE)
_ANNOTATION = re.compile(r"^--\s*@(\w+)\s+(.*)$", re.MULTILINE)
# optional file-level line "-- layer: dw" names the layer the rules check
_LAYER = re.compile(r"^--\s*layer:\s*(\w+)", re.MULTILINE)


class DataQualityError(RuntimeError):
    """Raised when one or more ERROR rules fail."""


@dataclass(frozen=True)
class Rule:
    rule_id: str
    severity: str
    threshold: int
    description: str
    sql: str
    layer: str


@dataclass(frozen=True)
class RuleResult:
    rule: Rule
    violations: int

    @property
    def passed(self) -> bool:
        return self.violations <= self.rule.threshold


def parse_rules(sql_text: str, layer: str) -> list[Rule]:
    """Split a rule file into Rule objects. Text before the first @rule is a header."""
    rules = []
    for block in _RULE_SPLIT.split(sql_text)[1:]:
        block = "-- @rule " + block
        meta = {k: v.strip() for k, v in _ANNOTATION.findall(block)}
        body = "\n".join(line for line in block.splitlines()
                         if not line.lstrip().startswith("--")).strip().rstrip(";")
        severity = meta.get("severity", "ERROR").upper()
        if severity not in {"ERROR", "WARN", "INFO"}:
            raise ValueError(f"rule {meta.get('rule')}: unknown severity {severity}")
        if not body:
            raise ValueError(f"rule {meta.get('rule')}: no SQL")
        rules.append(Rule(meta["rule"], severity, int(meta.get("threshold", 0)),
                          meta.get("description", ""), body, layer))
    _check_unique(rules)
    return rules


def _check_unique(rules: list[Rule]) -> None:
    ids = [r.rule_id for r in rules]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise ValueError(f"duplicate rule ids: {sorted(duplicates)}")


def load_rules(files: list[Path]) -> list[Rule]:
    rules: list[Rule] = []
    for path in files:
        sql_text = path.read_text(encoding="utf-8")
        match = _LAYER.search(sql_text)
        rules.extend(parse_rules(sql_text, match.group(1) if match else "staging"))
    _check_unique(rules)
    return rules


def run(files: list[Path] | None = None) -> list[RuleResult]:
    engine = get_engine()
    rules = load_rules(files or DEFAULT_RULE_FILES)
    results: list[RuleResult] = []
    with tracked_run(engine, "validate", log) as (run_id, summary):
        with engine.connect() as conn:
            for rule in rules:
                violations = int(conn.execute(text(rule.sql)).scalar() or 0)
                results.append(RuleResult(rule, violations))
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO audit.dq_results (run_id, rule_id, layer, severity, description, violations, passed)
                VALUES (:run, :id, :layer, :sev, :desc, :v, :p)"""),
                [{"run": run_id, "id": r.rule.rule_id, "layer": r.rule.layer, "sev": r.rule.severity,
                  "desc": r.rule.description, "v": r.violations, "p": r.passed} for r in results])
        for r in results:
            status = "PASS" if r.passed else "FAIL"
            level = log.info if r.passed else (log.error if r.rule.severity == "ERROR" else log.warning)
            level("%-4s %-5s %-32s violations=%-7d threshold=%d", status, r.rule.severity,
                  r.rule.rule_id, r.violations, r.rule.threshold)
        failed_errors = [r.rule.rule_id for r in results if not r.passed and r.rule.severity == "ERROR"]
        summary.update(rules=len(results), passed=sum(r.passed for r in results), failed_errors=failed_errors)
        if failed_errors:
            raise DataQualityError(f"{len(failed_errors)} ERROR rule(s) failed: {failed_errors}")
    return results


if __name__ == "__main__":
    paths = [Path(p) for p in sys.argv[1:]] or None
    try:
        run(paths)
    except DataQualityError:
        sys.exit(1)
