"""pgvector 1.0.0 default-change detection (v0.59.0).

pgvector 1.0.0 (2026-12-08, PostgreSQL License) changed two defaults
that silently change query results on upgrade:

- ``hnsw.iterative_scan``: ``off`` -> ``strict_order`` (iterative index
  scans enabled by default for HNSW; the upstream upgrade notes warn
  this can regress queries with a distance filter, e.g.
  ``WHERE embedding <-> '[1,2,3]' < 5 ORDER BY embedding <-> '[1,2,3]'
  LIMIT 5``, and recommend moving the distance filter outside a
  materialized CTE or pinning ``hnsw.iterative_scan = off``);
- ``ivfflat.probes``: ``1`` -> ``-1`` (meaning ``sqrt(lists)``).

This diagnostic stage never connects to a database. It reads a captured
fixture (``--show FILE``: ``pg_settings`` rows plus
``pg_extension.extversion``, because a bare SHOW value cannot tell a
1.0.0 default from an administrator's explicit pin) and, optionally,
SQL files (``--sql FILE``, repeatable) scanned lexically for the
distance-filter pattern the upgrade notes warn about. A changed default
is a recorded fact, not a failure: checks pass with the classification
in the detail and a ``not_proven`` warning line, unless
``--fail-on-warning`` is given. Missing or unknown fixture values are
``not_run`` (fail-closed), never a pass.

Capture SQL (run in a session that has touched the vector type once, so
the GUCs exist)::

    SELECT json_build_object(
      'version', 1,
      'extversion', (SELECT extversion FROM pg_extension WHERE extname = 'vector'),
      'settings', (SELECT json_object_agg(name, json_build_object(
          'setting', setting, 'boot_val', boot_val, 'source', source))
        FROM pg_settings
        WHERE name IN ('hnsw.iterative_scan', 'ivfflat.probes')));

The distance-filter scan is lexical (comments and strings stripped,
counts and line numbers only, never SQL text): a distance operator
(``<-> <#> <=> <+> <~> <%>``) combined with a comparison inside a WHERE
clause. ORDER BY-only distance operators and the recommended
materialized-CTE alias form (``distance < 5`` outside) do not match.
Function-form distances (``l2_distance(...) < 5``), views, functions
and dynamic SQL are outside the scan and recorded as not proven.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .result import EXIT_CONFIG, Result, StageError
from .sql_anti_cheat import strip_sql_comments_and_strings

MAX_FIXTURE_BYTES = 256 * 1024
MAX_SQL_BYTES = 1024 * 1024

# setting -> (pre-1.0 default, 1.0.0 default)
_DEFAULTS = {
    "hnsw.iterative_scan": ("off", "strict_order"),
    "ivfflat.probes": ("1", "-1"),
}
_CHECK_IDS = {
    "hnsw.iterative_scan": "pgvector:hnsw_iterative_scan",
    "ivfflat.probes": "pgvector:ivfflat_probes",
}
_DISTANCE_OP = r"(?:<->|<#>|<=>|<\+>|<~>|<%>)"
_WHERE_RE = re.compile(r"\bWHERE\b", re.IGNORECASE)
_CLAUSE_END_RE = re.compile(
    r"\b(?:GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT|OFFSET|UNION|INTERSECT|EXCEPT|"
    r"WINDOW|FETCH|FOR\s+UPDATE|FOR\s+SHARE)\b|;",
    re.IGNORECASE)
_ORDER_DISTANCE_RE = re.compile(
    r"\bORDER\s+BY\b[^;]*" + _DISTANCE_OP, re.IGNORECASE | re.DOTALL)
_LIMIT_RE = re.compile(r"\bLIMIT\b", re.IGNORECASE)


def classify(setting: str, entry) -> str:
    """One fixture entry against the known defaults.

    ``matches_pre_1_0_default`` / ``matches_1_0_default`` only when the
    value is the default *and* pg_settings says it came from the default
    (source ``default``); an explicitly set value is ``pinned`` whatever
    it equals; anything else is ``custom``. A missing or malformed entry
    is ``unknown``."""
    if not isinstance(entry, dict):
        return "unknown"
    value = entry.get("setting")
    if not isinstance(value, str) or not value:
        return "unknown"
    pre, current = _DEFAULTS[setting]
    source = entry.get("source")
    if source == "default":
        if value == current:
            return "matches_1_0_default"
        if value == pre:
            return "matches_pre_1_0_default"
        return "custom"
    if isinstance(source, str) and source:
        return "pinned"
    return "unknown"


def _distance_filter_lines(sql: str) -> tuple[list[int], list[int]]:
    """(distance-filter line numbers, high-risk subset) in one SQL text.

    High-risk is the upstream example's shape: the same statement also
    orders by a distance operator with a LIMIT."""
    stripped = strip_sql_comments_and_strings(sql)
    lines, high_risk = [], []
    for match in _WHERE_RE.finditer(stripped):
        start = match.end()
        end_match = _CLAUSE_END_RE.search(stripped, start)
        end = end_match.start() if end_match else len(stripped)
        clause = stripped[start:end]
        # A distance operator combined with a comparison, either side:
        # `embedding <-> $1 < 5` or `5 > embedding <-> $1`. The operator
        # itself contains < and >, so mask it before looking.
        masked = re.sub(_DISTANCE_OP, " DIST ", clause)
        if " DIST " not in masked:
            continue
        if not re.search(r"<=|>=|<|>", masked):
            continue
        line = stripped.count("\n", 0, match.start()) + 1
        stmt_start = stripped.rfind(";", 0, match.start()) + 1
        stmt_end = stripped.find(";", end)
        statement = stripped[stmt_start:stmt_end if stmt_end != -1 else len(stripped)]
        lines.append(line)
        if _ORDER_DISTANCE_RE.search(statement) and _LIMIT_RE.search(statement):
            high_risk.append(line)
    return lines, high_risk


def _load_fixture(path: Path) -> dict:
    try:
        raw = path.read_bytes()
    except OSError:
        raise StageError(f"pgvector-defaults: --show {path.name}: no such file",
                         EXIT_CONFIG) from None
    if len(raw) > MAX_FIXTURE_BYTES:
        raise StageError("pgvector-defaults: fixture exceeds the size limit", EXIT_CONFIG)
    try:
        fixture = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise StageError("pgvector-defaults: fixture is not valid JSON", EXIT_CONFIG) from None
    if not isinstance(fixture, dict) or fixture.get("version") != 1 \
            or not isinstance(fixture.get("settings"), dict):
        raise StageError("pgvector-defaults: fixture must be a version 1 capture "
                         "(see docs/pgvector-defaults.md)", EXIT_CONFIG)
    return fixture


def evaluate(fixture: dict, sql_texts: list[str], *, fail_on_warning: bool = False) -> Result:
    res = Result("pgvector_defaults")
    settings = fixture["settings"]
    extversion = fixture.get("extversion")
    warnings = []
    for setting, (pre, current) in _DEFAULTS.items():
        entry = settings.get(setting)
        classification = classify(setting, entry)
        detail = {"setting": setting, "classification": classification,
                  "pre_1_0_default": pre, "default_1_0": current}
        if isinstance(entry, dict) and isinstance(entry.get("setting"), str):
            detail["value"] = entry["setting"]
        if isinstance(entry, dict) and isinstance(entry.get("source"), str):
            detail["source"] = entry["source"]
        if classification == "unknown":
            res.add(_CHECK_IDS[setting], "not_run", "", reason="fixture_value_unknown",
                    **detail)
            continue
        if classification == "matches_1_0_default":
            warnings.append(
                f"{setting} is at the pgvector 1.0.0 default ({current}), not the "
                f"pre-1.0 default ({pre}): results can differ from a pre-1.0 database "
                "with no explicit setting. Pin it explicitly to keep the old behavior.")
        elif classification == "matches_pre_1_0_default":
            warnings.append(
                f"{setting} is at the pre-1.0 default ({pre}): after a pgvector 1.0.0 "
                f"upgrade it becomes {current} unless pinned explicitly.")
        status = "fail" if (fail_on_warning and classification in
                            ("matches_1_0_default", "matches_pre_1_0_default")) else "pass"
        res.add(_CHECK_IDS[setting], status, "", **detail)
    if sql_texts:
        all_lines, all_high = [], []
        for text in sql_texts:
            lines, high = _distance_filter_lines(text)
            all_lines.extend(lines)
            all_high.extend(high)
        if all_lines:
            warnings.append(
                f"{len(all_lines)} distance-filter pattern(s) in WHERE clauses "
                f"({len(all_high)} with ORDER BY distance + LIMIT, the shape the "
                "pgvector 1.0.0 upgrade notes warn can regress under iterative "
                "HNSW scans): move the filter outside a materialized CTE or pin "
                "hnsw.iterative_scan explicitly.")
        status = "fail" if (fail_on_warning and all_lines) else "pass"
        res.add("pgvector:distance_filter", status, "",
                distance_filters=len(all_lines), high_risk=len(all_high),
                lines=all_lines[:100])
    res.inputs = {"pgvector_defaults": {
        "extversion": extversion if isinstance(extversion, str) else "",
        "sql_files": len(sql_texts), "fail_on_warning": fail_on_warning}}
    res.not_proven = warnings + [
        "Fixture-based detection only: no database was contacted, and a captured "
        "fixture proves the settings at capture time, not now.",
        "The distance-filter scan is lexical and operator-form only; function-form "
        "distances, views, functions and dynamic SQL are not scanned.",
    ]
    res.next_safe_action = (
        "Pin hnsw.iterative_scan / ivfflat.probes explicitly (ALTER DATABASE ... SET) "
        "before or after the pgvector 1.0.0 upgrade so the choice is recorded, and "
        "re-capture the fixture to confirm.")
    return res


def prepare_run(args, out):
    """Diagnostic contract: no config, and inputs must not alias outputs."""
    if getattr(args, "config", None) is not None or getattr(args, "spec", None) is not None:
        raise StageError("pgvector-defaults uses a captured fixture, not --config",
                         EXIT_CONFIG)
    if out is not None:
        outputs = [Path(out) / "pgvector_defaults" / name
                   for name in ("result.json", "result.json.part")]
        inputs = [getattr(args, "show", None), *(getattr(args, "sql", []) or [])]
        for value in inputs:
            if not value:
                continue
            source = Path(value)
            for target in outputs:
                if source.resolve() == target.resolve() or (
                        source.exists() and target.exists()
                        and source.samefile(target)):
                    raise StageError("pgvector-defaults output aliases an input",
                                     EXIT_CONFIG)


def run(cfg=None, args=None, out=None):
    if cfg is not None:
        raise StageError("pgvector-defaults rejects configuration", EXIT_CONFIG)
    show = getattr(args, "show", None)
    if not show:
        raise StageError("pgvector-defaults needs --show FILE (captured fixture)",
                         EXIT_CONFIG)
    fixture = _load_fixture(Path(show))
    sql_texts = []
    for name in getattr(args, "sql", []) or []:
        path = Path(name)
        try:
            raw = path.read_bytes()
        except OSError:
            raise StageError(f"pgvector-defaults: --sql {path.name}: no such file",
                             EXIT_CONFIG) from None
        if len(raw) > MAX_SQL_BYTES:
            raise StageError("pgvector-defaults: SQL file exceeds the size limit",
                             EXIT_CONFIG)
        sql_texts.append(raw.decode("utf-8", errors="replace"))
    return evaluate(fixture, sql_texts,
                    fail_on_warning=bool(getattr(args, "fail_on_warning", False)))
