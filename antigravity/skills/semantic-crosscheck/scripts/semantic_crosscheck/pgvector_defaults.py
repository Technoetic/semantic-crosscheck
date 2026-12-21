"""pgvector 1.0.0 default-change, tail-recall and boundary diagnostics (v0.59.0-v0.60.0).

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
1.0.0 default from an administrator's explicit pin), optionally scans
SQL files (``--sql FILE``, repeatable) lexically for WHERE-clause
distance filters (operator forms, function forms such as
``l2_distance(...)``, and non-materialized CTE aliases), and optionally
evaluates a captured exact-vs-ANN recall fixture (``--recall FILE``,
v0.60.0) for per-query tail recall (informed by RCheck, arXiv:2608.25185,
and Rivestack/pgvector-bench) and vector boundary invariants (informed
by VDBFuzz, MeTMaP arXiv:2402.14480, and representation provenance
auditing arXiv:2601.11415).

A changed default or recall/boundary warning is a recorded fact, not a
failure: checks pass with the classification in the detail and a
``not_proven`` warning line, unless ``--fail-on-warning`` is given.
Structural corruption (truncated recall results, duplicate result IDs,
dimension mismatch, non-finite or invalid bit vectors) always fails
closed. Missing or unknown fixture values are ``not_run`` (fail-closed),
never a pass.

Only counts, line numbers, closed-enum labels and rounded dimensionless
statistics are emitted: never SQL text, raw vectors, result IDs or
local filesystem paths.
"""

from __future__ import annotations

from decimal import Decimal
import math
import re
from pathlib import Path
from typing import Any

from . import constraints
from .result import EXIT_CONFIG, Result, StageError
from .sql_anti_cheat import is_link_or_reparse

MAX_FIXTURE_BYTES = 256 * 1024
MAX_SQL_BYTES = 1024 * 1024
MAX_RECALL_BYTES = 4 * 1024 * 1024
MAX_RECALL_QUERIES = 100_000
MAX_VECTOR_DIMS = 16_384
HALFVEC_MAX_FINITE = 65504.0
DEFAULT_NORM_FLOOR = 1e-12
DEFAULT_MIN_MEAN_RECALL = 0.9
DEFAULT_MIN_TAIL_RECALL = 0.5
LOW_SELECTIVITY_CUTOFF = 0.1

VALID_METRICS = frozenset({"l2", "cosine", "inner_product", "l1", "hamming", "jaccard"})
VALID_VECTOR_TYPES = frozenset({"vector", "halfvec", "sparsevec", "bit"})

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
_DISTANCE_FN_NAMES = (
    "l2_distance",
    "inner_product",
    "cosine_distance",
    "l1_distance",
    "hamming_distance",
    "jaccard_distance",
)
# Linear-time anchored function-call matcher (no optional prefix backtracking).
_DISTANCE_FN_RE = re.compile(
    r'(?<![A-Za-z0-9_])(?:"(?:' + "|".join(_DISTANCE_FN_NAMES) + r')"'
    r"|\b(?:" + "|".join(_DISTANCE_FN_NAMES) + r")\b)\s*\(",
    re.IGNORECASE,
)
_DOLLAR_TAG_RE = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")
_WHERE_RE = re.compile(r"\bWHERE\b", re.IGNORECASE)
_CLAUSE_END_RE = re.compile(
    r"\b(?:GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT|OFFSET|UNION|INTERSECT|EXCEPT|"
    r"WINDOW|FETCH|FOR\s+UPDATE|FOR\s+SHARE|WHERE|SELECT)\b|;",
    re.IGNORECASE,
)
_ORDER_CLAUSE_RE = re.compile(
    r"\bORDER\s+BY\b(?P<body>[^;]*?)(?:\b(?:LIMIT|OFFSET|FETCH|FOR\s+UPDATE|FOR\s+SHARE)\b|;|$)",
    re.IGNORECASE | re.DOTALL,
)
_LIMIT_RE = re.compile(r"\b(?:LIMIT|FETCH\s+(?:FIRST|NEXT))\b", re.IGNORECASE)
_CTE_HEADER_RE = re.compile(
    r'(?<![A-Za-z0-9_"])(?:"[A-Za-z_][A-Za-z0-9_]*"|\b[A-Za-z_][A-Za-z0-9_]*\b)'
    r"\s+AS\s+(?:(NOT\s+MATERIALIZED|MATERIALIZED)\s+)?\(",
    re.IGNORECASE,
)
_TRAILING_AS_RE = re.compile(
    r'\bAS\s+(?:"([A-Za-z_][A-Za-z0-9_]*)"|([A-Za-z_][A-Za-z0-9_]*))\s*$',
    re.IGNORECASE,
)
_FN_COMPARE_RE = re.compile(
    r"(?:\bDIST_FN\b\s*(?:<=|>=|<|>|\bBETWEEN\b)|(?:<=|>=|<|>)\s*\bDIST_FN\b)",
    re.IGNORECASE,
)
_SELECT_KW_RE = re.compile(r"\bSELECT\b", re.IGNORECASE)
_FROM_KW_RE = re.compile(r"\bFROM\b", re.IGNORECASE)


def classify(setting: str, entry: Any) -> str:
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


def _strip_comments_and_string_literals(sql: str) -> str:
    """Strip SQL comments and string/dollar literals while preserving newlines and quoted identifiers."""
    if "\x00" in sql:
        raise StageError("pgvector-defaults: SQL input contains NUL byte", EXIT_CONFIG)
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        # Line comment -- ...
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            while i < n and sql[i] != "\n":
                out.append(" ")
                i += 1
            continue
        # Nested block comment /* ... */
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            depth = 1
            out.extend((" ", " "))
            i += 2
            while i < n and depth > 0:
                if sql[i] == "/" and i + 1 < n and sql[i + 1] == "*":
                    depth += 1
                    out.extend((" ", " "))
                    i += 2
                elif sql[i] == "*" and i + 1 < n and sql[i + 1] == "/":
                    depth -= 1
                    out.extend((" ", " "))
                    i += 2
                else:
                    out.append("\n" if sql[i] == "\n" else " ")
                    i += 1
            if depth != 0:
                raise StageError("pgvector-defaults: unclosed block comment in SQL input", EXIT_CONFIG)
            continue
        # Single-quoted string literal (including E'...' escape strings)
        if ch == "'" or (ch in ("E", "e") and i + 1 < n and sql[i + 1] == "'"
                         and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_"))):
            escape_mode = ch in ("E", "e")
            if escape_mode:
                out.append(" ")
                i += 1
            out.append(" ")
            i += 1
            closed = False
            while i < n:
                c = sql[i]
                if escape_mode and c == "\\" and i + 1 < n:
                    out.append(" ")
                    out.append("\n" if sql[i + 1] == "\n" else " ")
                    i += 2
                    continue
                if c == "'":
                    out.append(" ")
                    i += 1
                    if i < n and sql[i] == "'":
                        out.append(" ")
                        i += 1
                        continue
                    closed = True
                    break
                out.append("\n" if c == "\n" else " ")
                i += 1
            if not closed:
                raise StageError("pgvector-defaults: unclosed string literal in SQL input", EXIT_CONFIG)
            continue
        # Dollar-quoted string literal $tag$...$tag$
        if ch == "$":
            m = _DOLLAR_TAG_RE.match(sql, i)
            if m:
                tag = m.group(0)
                end = sql.find(tag, m.end())
                if end < 0:
                    raise StageError("pgvector-defaults: unclosed dollar-quoted literal in SQL input", EXIT_CONFIG)
                for c in sql[i:end + len(tag)]:
                    out.append("\n" if c == "\n" else " ")
                i = end + len(tag)
                continue
        # Double-quoted identifier: preserve intact, skipping escaped "" pairs
        if ch == '"':
            out.append('"')
            i += 1
            closed = False
            while i < n:
                c = sql[i]
                out.append(c)
                i += 1
                if c == '"':
                    if i < n and sql[i] == '"':
                        out.append('"')
                        i += 1
                        continue
                    closed = True
                    break
            if not closed:
                raise StageError("pgvector-defaults: unclosed quoted identifier in SQL input", EXIT_CONFIG)
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _find_matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    in_quote = False
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            if in_quote and i + 1 < n and text[i + 1] == '"':
                i += 2
                continue
            in_quote = not in_quote
        elif not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return -1


def _consume_schema_prefix(text: str, fn_start: int) -> int:
    """Walk backwards from a function name in O(k) to include an immediate `schema.` qualifier."""
    j = fn_start - 1
    while j >= 0 and text[j].isspace():
        j -= 1
    if j < 0 or text[j] != ".":
        return fn_start
    j -= 1
    while j >= 0 and text[j].isspace():
        j -= 1
    if j < 0:
        return fn_start
    if text[j] == '"':
        k = j - 1
        while k >= 0:
            if text[k] == '"':
                if k > 0 and text[k - 1] == '"':
                    k -= 2
                    continue
                return k
            k -= 1
        return fn_start
    if text[j].isalnum() or text[j] == "_":
        k = j
        while k > 0 and (text[k - 1].isalnum() or text[k - 1] == "_"):
            k -= 1
        if text[k].isalpha() or text[k] == "_":
            return k
    return fn_start


def _mask_distance_functions(text: str) -> str:
    """Replace pgvector function-form calls `[schema.]l2_distance(...)` with ` DIST_FN ` in O(N)."""
    out: list[str] = []
    pos = 0
    while True:
        match = _DISTANCE_FN_RE.search(text, pos)
        if not match:
            out.append(text[pos:])
            return "".join(out)
        open_paren = match.end() - 1
        close_paren = _find_matching_paren(text, open_paren)
        if close_paren < 0:
            out.append(text[pos:])
            return "".join(out)
        start = max(pos, _consume_schema_prefix(text, match.start()))
        out.append(text[pos:start])
        out.append(" DIST_FN ")
        pos = close_paren + 1


def _top_level_select_items(body: str) -> list[str]:
    """Extract top-level SELECT ... FROM projection items from a CTE body in O(N)."""
    select_start = -1
    depth = 0
    in_quote = False
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch == '"':
            if in_quote and i + 1 < n and body[i + 1] == '"':
                i += 2
                continue
            in_quote = not in_quote
        elif not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif depth == 0 and ch in ("S", "s"):
                m = _SELECT_KW_RE.match(body, i)
                if m and (i == 0 or not (body[i - 1].isalnum() or body[i - 1] == "_")):
                    select_start = m.end()
                    break
        i += 1
    if select_start < 0:
        return []

    items: list[str] = []
    item_start = select_start
    depth = 0
    in_quote = False
    i = select_start
    while i < n:
        ch = body[i]
        if ch == '"':
            if in_quote and i + 1 < n and body[i + 1] == '"':
                i += 2
                continue
            in_quote = not in_quote
        elif not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif depth == 0:
                if ch == ",":
                    items.append(body[item_start:i])
                    item_start = i + 1
                elif ch in ("F", "f"):
                    m = _FROM_KW_RE.match(body, i)
                    if m and (i == 0 or not (body[i - 1].isalnum() or body[i - 1] == "_")):
                        items.append(body[item_start:i])
                        return items
        i += 1
    items.append(body[item_start:n])
    return items


def _non_materialized_cte_aliases(statement: str) -> list[tuple[int, int, set[str]]]:
    """Return `(body_start, body_end, aliases)` for non-materialized CTEs carrying distance expressions."""
    spans: list[tuple[int, int, set[str]]] = []
    pos = 0
    while True:
        match = _CTE_HEADER_RE.search(statement, pos)
        if not match:
            break
        open_paren = match.end() - 1
        close_paren = _find_matching_paren(statement, open_paren)
        if close_paren < 0:
            break
        modifier = re.sub(r"\s+", " ", (match.group(1) or "").strip().upper())
        body = statement[open_paren + 1:close_paren]
        if modifier != "MATERIALIZED":
            aliases: set[str] = set()
            for item in _top_level_select_items(body):
                masked_item = re.sub(_DISTANCE_OP, " DIST_OP ", _mask_distance_functions(item))
                if " DIST_OP " not in masked_item and " DIST_FN " not in masked_item:
                    continue
                as_match = _TRAILING_AS_RE.search(item)
                if as_match:
                    alias = (as_match.group(1) or as_match.group(2) or "").lower()
                    if alias:
                        aliases.add(alias)
            if aliases:
                spans.append((open_paren, close_paren, aliases))
        pos = close_paren + 1
    return spans


def _where_clause_end(statement: str, start: int) -> int:
    """Find the end of a WHERE clause at paren depth 0 without crossing enclosing parens or clauses."""
    depth = 0
    in_quote = False
    i = start
    n = len(statement)
    while i < n:
        ch = statement[i]
        if ch == '"':
            if in_quote and i + 1 < n and statement[i + 1] == '"':
                i += 2
                continue
            in_quote = not in_quote
            i += 1
            continue
        if not in_quote:
            if ch == "(":
                depth += 1
                i += 1
                continue
            if ch == ")":
                if depth == 0:
                    return i
                depth -= 1
                i += 1
                continue
            if depth == 0:
                if ch == ";":
                    return i
                if ch.isalpha() and (i == start or not (statement[i - 1].isalnum() or statement[i - 1] == "_")):
                    if _CLAUSE_END_RE.match(statement, i):
                        return i
        i += 1
    return n


def _alias_token_pattern(alias: str) -> str:
    esc = re.escape(alias)
    return r'(?:"' + esc + r'"|\b' + esc + r"\b)"


def _statement_orders_by_distance(statement: str, cte_aliases: set[str]) -> bool:
    for match in _ORDER_CLAUSE_RE.finditer(statement):
        body = match.group("body")
        if re.search(_DISTANCE_OP, body) or _DISTANCE_FN_RE.search(body):
            return True
        for alias in cte_aliases:
            if re.search(_alias_token_pattern(alias), body, re.IGNORECASE):
                return True
    return False


def _scan_distance_filters(sql: str) -> dict[str, Any]:
    """Scan SQL for WHERE-clause distance filters (operator, function, non-materialized CTE)."""
    stripped = _strip_comments_and_string_literals(sql)
    lines: list[int] = []
    high_risk: list[int] = []
    operator_count = 0
    function_count = 0
    cte_count = 0

    stmt_start = 0
    n = len(stripped)
    while stmt_start < n:
        semi = stripped.find(";", stmt_start)
        stmt_end = semi if semi != -1 else n
        statement = stripped[stmt_start:stmt_end]
        cte_spans = _non_materialized_cte_aliases(statement)
        all_cte_aliases: set[str] = set()
        for _a, _b, names in cte_spans:
            all_cte_aliases |= names
        has_order_limit = _statement_orders_by_distance(statement, all_cte_aliases) and bool(_LIMIT_RE.search(statement))

        for match in _WHERE_RE.finditer(statement):
            start = match.end()
            end = _where_clause_end(statement, start)
            clause = statement[start:end]

            # 1. Operator form (v0.59.0): `<-> <#> <=> <+> <~> <%>` with comparison.
            op_masked = re.sub(_DISTANCE_OP, " DIST ", clause)
            has_op = " DIST " in op_masked and bool(re.search(r"<=|>=|<|>|\bBETWEEN\b", op_masked, re.IGNORECASE))

            # 2. Function form (v0.60.0): `l2_distance(...)` etc. directly compared.
            fn_masked = _mask_distance_functions(clause)
            has_fn = bool(_FN_COMPARE_RE.search(fn_masked))

            # 3. Non-materialized CTE alias (v0.60.0): WHERE following a non-materialized CTE.
            has_cte = False
            if cte_spans:
                outer_aliases: set[str] = set()
                for _c_start, c_end, names in cte_spans:
                    if match.start() > c_end:
                        outer_aliases |= names
                for alias in outer_aliases:
                    tok = _alias_token_pattern(alias)
                    pat = re.compile(
                        r"(?:" + tok + r"\s*(?:<=|>=|<|>|\bBETWEEN\b)|(?:<=|>=|<|>)\s*" + tok + r")",
                        re.IGNORECASE,
                    )
                    if pat.search(clause):
                        has_cte = True
                        break

            if not (has_op or has_fn or has_cte):
                continue

            if has_op:
                operator_count += 1
            if has_fn:
                function_count += 1
            if has_cte:
                cte_count += 1

            abs_offset = stmt_start + match.start()
            line = stripped.count("\n", 0, abs_offset) + 1
            lines.append(line)
            if has_order_limit:
                high_risk.append(line)

        stmt_start = stmt_end + 1

    return {
        "lines": lines,
        "high_risk": high_risk,
        "operator_filters": operator_count,
        "function_filters": function_count,
        "non_materialized_cte_filters": cte_count,
    }


def _distance_filter_lines(sql: str) -> tuple[list[int], list[int]]:
    """(distance-filter line numbers, high-risk subset) in one SQL text."""
    scanned = _scan_distance_filters(sql)
    return scanned["lines"], scanned["high_risk"]


def _read_bounded_bytes(path: Path, limit: int, label: str) -> bytes:
    if is_link_or_reparse(path) or not path.is_file():
        raise StageError(f"pgvector-defaults: {label}: unreadable or missing regular file", EXIT_CONFIG)
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except OSError:
        raise StageError(f"pgvector-defaults: {label}: unreadable file", EXIT_CONFIG) from None
    if len(raw) > limit:
        raise StageError(f"pgvector-defaults: {label} exceeds the size limit", EXIT_CONFIG)
    return raw


def _is_version_one(doc: Any) -> bool:
    return isinstance(doc, dict) and type(doc.get("version")) is int and doc["version"] == 1


def _load_fixture(path: Path) -> dict[str, Any]:
    raw = _read_bounded_bytes(path, MAX_FIXTURE_BYTES, "--show")
    try:
        fixture = constraints.decode_json(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise StageError("pgvector-defaults: fixture is not valid JSON", EXIT_CONFIG) from None
    if not _is_version_one(fixture) or not isinstance(fixture.get("settings"), dict):
        raise StageError(
            "pgvector-defaults: fixture must be a version 1 capture "
            "(see docs/pgvector-defaults.md)",
            EXIT_CONFIG,
        )
    return fixture


def _load_recall_fixture(path: Path) -> dict[str, Any]:
    raw = _read_bounded_bytes(path, MAX_RECALL_BYTES, "--recall")
    try:
        doc = constraints.decode_json(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise StageError("pgvector-defaults: recall fixture is not valid strict JSON", EXIT_CONFIG) from None
    if not _is_version_one(doc):
        raise StageError("pgvector-defaults: recall fixture must be version 1", EXIT_CONFIG)
    k = doc.get("k")
    if type(k) is not int or k < 1:
        raise StageError("pgvector-defaults: recall fixture needs positive integer k", EXIT_CONFIG)
    queries = doc.get("queries")
    if not isinstance(queries, list) or not queries or len(queries) > MAX_RECALL_QUERIES:
        raise StageError("pgvector-defaults: recall fixture needs a non-empty queries list within limits", EXIT_CONFIG)
    return doc


def _as_finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        num = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return num if math.isfinite(num) else None


def _validate_threshold(value: Any, name: str) -> float:
    num = _as_finite_float(value)
    if num is None or num < 0.0 or num > 1.0:
        raise StageError(f"pgvector-defaults: {name} must be a finite number in [0, 1]", EXIT_CONFIG)
    return num


def _id_list(raw: Any) -> tuple[bool, list[str], bool]:
    """Validate an ID list of strings/ints; returns `(valid, normalized_ids, has_duplicates)`."""
    if not isinstance(raw, list):
        return False, [], False
    seen: set[str] = set()
    out: list[str] = []
    has_dup = False
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (str, int)):
            return False, [], False
        token = f"i:{item}" if isinstance(item, int) else f"s:{item}"
        if token in seen:
            has_dup = True
        else:
            seen.add(token)
            out.append(token)
    return True, out, has_dup


def evaluate_tail_recall(
    recall_fixture: dict[str, Any],
    *,
    min_mean_recall: float = DEFAULT_MIN_MEAN_RECALL,
    min_tail_recall: float = DEFAULT_MIN_TAIL_RECALL,
) -> dict[str, Any]:
    """Compute exact per-query recall@k and tail-collapse diagnostics (RCheck, arXiv:2608.25185).

    Emits counts, booleans and rounded dimensionless statistics only; never IDs or raw values.
    """
    min_mean = _validate_threshold(min_mean_recall, "--min-mean-recall")
    min_tail = _validate_threshold(min_tail_recall, "--min-tail-recall")
    if not _is_version_one(recall_fixture):
        raise StageError("pgvector-defaults: recall fixture must be version 1", EXIT_CONFIG)
    k = recall_fixture.get("k")
    queries = recall_fixture.get("queries")
    if type(k) is not int or k < 1 or not isinstance(queries, list) or not queries or len(queries) > MAX_RECALL_QUERIES:
        raise StageError("pgvector-defaults: recall fixture needs positive k and bounded non-empty queries", EXIT_CONFIG)

    recalls: list[float] = []
    vacuous = 0
    duplicate_id_queries = 0
    truncated_queries = 0
    zero_hit = 0
    under_recall = 0
    low_selectivity_queries = 0
    low_selectivity_under_recall = 0

    for entry in queries:
        if not isinstance(entry, dict):
            raise StageError("pgvector-defaults: each recall query must be an object", EXIT_CONFIG)
        trunc = entry.get("truncated", False)
        if type(trunc) is not bool:
            raise StageError("pgvector-defaults: query truncated flag must be boolean", EXIT_CONFIG)
        if trunc:
            truncated_queries += 1
        ok_ex, exact_ids, dup_ex = _id_list(entry.get("exact_ids"))
        ok_an, ann_ids, dup_an = _id_list(entry.get("ann_ids"))
        if not ok_ex or not ok_an:
            raise StageError("pgvector-defaults: exact_ids and ann_ids must be lists of strings or integers", EXIT_CONFIG)
        if dup_ex or dup_an:
            duplicate_id_queries += 1
        sel_f: float | None = None
        if "filter_selectivity" in entry:
            sel_f = _as_finite_float(entry["filter_selectivity"])
            if sel_f is None or sel_f < 0.0 or sel_f > 1.0:
                raise StageError("pgvector-defaults: filter_selectivity must be finite in [0, 1]", EXIT_CONFIG)
        if not exact_ids:
            vacuous += 1
            continue
        exact_top = set(exact_ids[:k])
        ann_top = set(ann_ids[:k])
        denom = min(k, len(exact_top))
        hits = len(exact_top & ann_top)
        recall = hits / denom
        recalls.append(recall)
        if hits == 0:
            zero_hit += 1
        if recall < min_tail:
            under_recall += 1
        if sel_f is not None and sel_f <= LOW_SELECTIVITY_CUTOFF:
            low_selectivity_queries += 1
            if recall < min_tail:
                low_selectivity_under_recall += 1

    evaluated = len(recalls)
    if evaluated == 0:
        return {
            "k": k,
            "queries_total": len(queries),
            "queries_evaluated": 0,
            "vacuous_queries": vacuous,
            "duplicate_id_queries": duplicate_id_queries,
            "truncated_queries": truncated_queries,
            "mean_recall": None,
            "min_recall": None,
            "p10_recall": None,
            "recall_std": None,
            "tail_gap": None,
            "zero_hit_queries": 0,
            "zero_hit_rate": None,
            "under_recall_queries": 0,
            "low_selectivity_queries": low_selectivity_queries,
            "low_selectivity_under_recall": low_selectivity_under_recall,
            "tail_masked_by_mean": False,
            "mean_below_threshold": False,
            "p10_below_threshold": False,
            "min_mean_threshold": min_mean,
            "min_tail_threshold": min_tail,
        }

    ordered = sorted(recalls)
    mean_val = sum(ordered) / evaluated
    p10_idx = max(0, math.ceil(0.1 * evaluated) - 1)
    p10_val = ordered[p10_idx]
    min_val = ordered[0]
    variance = sum((r - mean_val) ** 2 for r in ordered) / evaluated
    std_val = math.sqrt(variance)
    mean_below = mean_val < min_mean
    p10_below = p10_val < min_tail
    tail_masked = (not mean_below) and p10_below

    return {
        "k": k,
        "queries_total": len(queries),
        "queries_evaluated": evaluated,
        "vacuous_queries": vacuous,
        "duplicate_id_queries": duplicate_id_queries,
        "truncated_queries": truncated_queries,
        "mean_recall": round(mean_val, 6),
        "min_recall": round(min_val, 6),
        "p10_recall": round(p10_val, 6),
        "recall_std": round(std_val, 6),
        "tail_gap": round(mean_val - p10_val, 6),
        "zero_hit_queries": zero_hit,
        "zero_hit_rate": round(zero_hit / evaluated, 6),
        "under_recall_queries": under_recall,
        "low_selectivity_queries": low_selectivity_queries,
        "low_selectivity_under_recall": low_selectivity_under_recall,
        "tail_masked_by_mean": tail_masked,
        "mean_below_threshold": mean_below,
        "p10_below_threshold": p10_below,
        "min_mean_threshold": min_mean,
        "min_tail_threshold": min_tail,
    }


def evaluate_boundary_invariants(
    recall_fixture: dict[str, Any],
    *,
    norm_floor: float = DEFAULT_NORM_FLOOR,
) -> dict[str, Any] | None:
    """Audit vector boundary invariants (VDBFuzz, MeTMaP, representation provenance arXiv:2601.11415).

    Returns ``None`` when no query carries vector/metric/type/dimension metadata so
    recall-only fixtures stay clean. Emits counts and booleans only; never raw vectors.
    """
    floor = _as_finite_float(norm_floor)
    if floor is None or floor < 0.0:
        raise StageError("pgvector-defaults: norm_floor must be finite and non-negative", EXIT_CONFIG)
    queries = recall_fixture.get("queries")
    if not isinstance(queries, list):
        return None
    has_meta = any(
        isinstance(q, dict) and any(key in q for key in ("query_vector", "metric", "vector_type", "dimension"))
        for q in queries
    )
    if not has_meta:
        return None

    declared_dim = recall_fixture.get("dimension")
    if "dimension" in recall_fixture:
        if type(declared_dim) is not int or declared_dim < 1 or declared_dim > MAX_VECTOR_DIMS:
            raise StageError("pgvector-defaults: recall fixture dimension must be a positive integer", EXIT_CONFIG)
    if "metric" in recall_fixture:
        top_metric = recall_fixture["metric"]
        if not isinstance(top_metric, str) or top_metric not in VALID_METRICS:
            raise StageError("pgvector-defaults: unknown vector distance metric", EXIT_CONFIG)
    if "vector_type" in recall_fixture:
        top_vtype = recall_fixture["vector_type"]
        if not isinstance(top_vtype, str) or top_vtype not in VALID_VECTOR_TYPES:
            raise StageError("pgvector-defaults: unknown pgvector vector_type", EXIT_CONFIG)

    vectors_checked = 0
    non_finite_vectors = 0
    invalid_bit_vectors = 0
    dimension_mismatch = 0
    zero_norm_cosine = 0
    degenerate_near_zero_norm = 0
    constant_vectors = 0
    halfvec_overflow = 0
    expected_dim: int | None = declared_dim
    observed_dims: set[int] = set()
    if declared_dim is not None:
        observed_dims.add(declared_dim)

    for entry in queries:
        if not isinstance(entry, dict):
            continue
        if "metric" in entry:
            metric = entry["metric"]
            if not isinstance(metric, str) or metric not in VALID_METRICS:
                raise StageError("pgvector-defaults: unknown vector distance metric", EXIT_CONFIG)
        else:
            metric = recall_fixture.get("metric")
        if "vector_type" in entry:
            vtype = entry["vector_type"]
            if not isinstance(vtype, str) or vtype not in VALID_VECTOR_TYPES:
                raise StageError("pgvector-defaults: unknown pgvector vector_type", EXIT_CONFIG)
        else:
            vtype = recall_fixture.get("vector_type", "vector")

        entry_dim: int | None = None
        if "dimension" in entry:
            entry_dim = entry["dimension"]
            if type(entry_dim) is not int or entry_dim < 1 or entry_dim > MAX_VECTOR_DIMS:
                raise StageError("pgvector-defaults: query dimension must be a positive integer", EXIT_CONFIG)
            if expected_dim is None:
                expected_dim = entry_dim
            elif entry_dim != expected_dim:
                dimension_mismatch += 1
            observed_dims.add(entry_dim)

        vec = entry.get("query_vector")
        if vec is None:
            continue
        if not isinstance(vec, list) or not vec or len(vec) > MAX_VECTOR_DIMS:
            raise StageError("pgvector-defaults: query_vector must be a non-empty list within dimension limits", EXIT_CONFIG)
        vectors_checked += 1
        vec_len = len(vec)
        if expected_dim is None:
            expected_dim = vec_len
        elif vec_len != expected_dim or (entry_dim is not None and vec_len != entry_dim):
            dimension_mismatch += 1
        observed_dims.add(vec_len)

        nums: list[float] = []
        bad_num = False
        bad_bit = False
        for coord in vec:
            if vtype == "bit":
                if type(coord) is not int or coord not in (0, 1):
                    bad_bit = True
                    break
                nums.append(float(coord))
            else:
                val = _as_finite_float(coord)
                if val is None:
                    bad_num = True
                    break
                nums.append(val)
        if bad_bit:
            invalid_bit_vectors += 1
            continue
        if bad_num:
            non_finite_vectors += 1
            continue

        norm = math.hypot(*nums)
        if vtype != "bit" and norm <= floor:
            degenerate_near_zero_norm += 1
            if metric == "cosine":
                zero_norm_cosine += 1
        if vtype != "bit" and len(nums) >= 2 and (max(nums) - min(nums)) <= floor:
            constant_vectors += 1
        if vtype == "halfvec" and max(abs(v) for v in nums) > HALFVEC_MAX_FINITE:
            halfvec_overflow += 1

    has_structural_error = non_finite_vectors > 0 or invalid_bit_vectors > 0 or dimension_mismatch > 0
    has_boundary_warning = (
        zero_norm_cosine > 0
        or degenerate_near_zero_norm > 0
        or constant_vectors > 0
        or halfvec_overflow > 0
    )
    return {
        "vectors_checked": vectors_checked,
        "distinct_dimensions": len(observed_dims),
        "non_finite_vectors": non_finite_vectors,
        "invalid_bit_vectors": invalid_bit_vectors,
        "dimension_mismatch": dimension_mismatch,
        "zero_norm_cosine": zero_norm_cosine,
        "degenerate_near_zero_norm": degenerate_near_zero_norm,
        "constant_vectors": constant_vectors,
        "halfvec_overflow": halfvec_overflow,
        "has_structural_error": has_structural_error,
        "has_boundary_warning": has_boundary_warning,
    }


def evaluate(
    fixture: dict[str, Any],
    sql_texts: list[str],
    *,
    fail_on_warning: bool = False,
    recall_fixture: dict[str, Any] | None = None,
    min_mean_recall: float = DEFAULT_MIN_MEAN_RECALL,
    min_tail_recall: float = DEFAULT_MIN_TAIL_RECALL,
) -> Result:
    res = Result("pgvector_defaults")
    setattr(res, "_suppress_paths", True)
    settings = fixture["settings"]
    extversion = fixture.get("extversion")
    warnings: list[str] = []
    for setting, (pre, current) in _DEFAULTS.items():
        entry = settings.get(setting)
        classification = classify(setting, entry)
        detail: dict[str, Any] = {
            "setting": setting,
            "classification": classification,
            "pre_1_0_default": pre,
            "default_1_0": current,
        }
        if isinstance(entry, dict) and isinstance(entry.get("setting"), str):
            detail["value"] = entry["setting"]
        if isinstance(entry, dict) and isinstance(entry.get("source"), str):
            detail["source"] = entry["source"]
        if classification == "unknown":
            res.add(_CHECK_IDS[setting], "not_run", "", reason="fixture_value_unknown", **detail)
            continue
        if classification == "matches_1_0_default":
            warnings.append(
                f"{setting} is at the pgvector 1.0.0 default ({current}), not the "
                f"pre-1.0 default ({pre}): results can differ from a pre-1.0 database "
                "with no explicit setting. Pin it explicitly to keep the old behavior."
            )
        elif classification == "matches_pre_1_0_default":
            warnings.append(
                f"{setting} is at the pre-1.0 default ({pre}): after a pgvector 1.0.0 "
                f"upgrade it becomes {current} unless pinned explicitly."
            )
        status = "fail" if (fail_on_warning and classification in
                            ("matches_1_0_default", "matches_pre_1_0_default")) else "pass"
        res.add(_CHECK_IDS[setting], status, "", **detail)

    if sql_texts:
        all_lines: list[int] = []
        all_high: list[int] = []
        op_total = fn_total = cte_total = 0
        for text in sql_texts:
            scanned = _scan_distance_filters(text)
            all_lines.extend(scanned["lines"])
            all_high.extend(scanned["high_risk"])
            op_total += scanned["operator_filters"]
            fn_total += scanned["function_filters"]
            cte_total += scanned["non_materialized_cte_filters"]
        if all_lines:
            warnings.append(
                f"{len(all_lines)} distance-filter pattern(s) in WHERE clauses "
                f"(operator={op_total}, function={fn_total}, non_materialized_cte={cte_total}; "
                f"{len(all_high)} with ORDER BY distance + LIMIT, the shape the "
                "pgvector 1.0.0 upgrade notes warn can regress under iterative "
                "HNSW scans): move the filter outside a MATERIALIZED CTE or pin "
                "hnsw.iterative_scan explicitly."
            )
        status = "fail" if (fail_on_warning and all_lines) else "pass"
        res.add(
            "pgvector:distance_filter",
            status,
            "",
            distance_filters=len(all_lines),
            operator_filters=op_total,
            function_filters=fn_total,
            non_materialized_cte_filters=cte_total,
            high_risk=len(all_high),
            lines=all_lines[:100],
        )

    if recall_fixture is not None:
        recall_stats = evaluate_tail_recall(
            recall_fixture,
            min_mean_recall=min_mean_recall,
            min_tail_recall=min_tail_recall,
        )
        recall_warn = False
        if recall_stats["truncated_queries"] > 0 or recall_stats["duplicate_id_queries"] > 0:
            recall_status = "fail"
            warnings.append(
                f"pgvector tail-recall fixture contains invalid measurements "
                f"(truncated_queries={recall_stats['truncated_queries']}, "
                f"duplicate_id_queries={recall_stats['duplicate_id_queries']}); "
                "truncated or duplicated rankings cannot pass."
            )
        elif recall_stats["queries_evaluated"] == 0:
            recall_status = "not_run"
            recall_stats["reason"] = "no_nonvacuous_queries"
            warnings.append(
                "pgvector tail-recall fixture had zero non-vacuous queries; empty exact sets never count as recall 1.0."
            )
        else:
            if recall_stats["tail_masked_by_mean"]:
                recall_warn = True
                warnings.append(
                    f"pgvector tail recall masked by mean (mean={recall_stats['mean_recall']} >= "
                    f"{recall_stats['min_mean_threshold']}, but p10={recall_stats['p10_recall']} < "
                    f"{recall_stats['min_tail_threshold']}): individual queries suffer severe ANN under-recall."
                )
            elif recall_stats["mean_below_threshold"] or recall_stats["p10_below_threshold"]:
                recall_warn = True
                warnings.append(
                    f"pgvector recall below threshold (mean={recall_stats['mean_recall']}, "
                    f"p10={recall_stats['p10_recall']}, min={recall_stats['min_recall']})."
                )
            if recall_stats["zero_hit_queries"] > 0:
                recall_warn = True
                warnings.append(
                    f"pgvector zero-hit ANN queries detected ({recall_stats['zero_hit_queries']} of "
                    f"{recall_stats['queries_evaluated']})."
                )
            recall_status = "fail" if (fail_on_warning and recall_warn) else "pass"
        if recall_status == "pass":
            # v0.61.0 FlashProve close-variant disclosure: a threshold pass is not an equivalence proof.
            recall_stats = {**recall_stats, "tolerance_basis": "threshold", "tolerance_kind": "min_tail_recall",
                            "tolerance_value": round(float(recall_stats["min_tail_threshold"]), 6),
                            "close_variant_possible": True}
        res.add("pgvector:tail_recall", recall_status, "", **recall_stats)

        boundary = evaluate_boundary_invariants(recall_fixture)
        if boundary is not None:
            if boundary["has_structural_error"]:
                b_status = "fail"
                warnings.append(
                    f"pgvector boundary structural error (non_finite={boundary['non_finite_vectors']}, "
                    f"invalid_bit={boundary['invalid_bit_vectors']}, "
                    f"dimension_mismatch={boundary['dimension_mismatch']})."
                )
            else:
                if boundary["has_boundary_warning"]:
                    warnings.append(
                        f"pgvector boundary anomalies detected (zero_norm_cosine={boundary['zero_norm_cosine']}, "
                        f"near_zero_norm={boundary['degenerate_near_zero_norm']}, "
                        f"constant={boundary['constant_vectors']}, halfvec_overflow={boundary['halfvec_overflow']})."
                    )
                b_status = "fail" if (fail_on_warning and boundary["has_boundary_warning"]) else "pass"
            res.add("pgvector:boundary_invariants", b_status, "", **boundary)

    res.inputs = {
        "pgvector_defaults": {
            "extversion": extversion if isinstance(extversion, str) else "",
            "sql_files": len(sql_texts),
            "recall_fixture": recall_fixture is not None,
            "fail_on_warning": fail_on_warning,
        }
    }
    res.not_proven = warnings + [
        "Fixture-based detection only: no database was contacted, and a captured "
        "fixture proves the settings and recall sample at capture time, not now.",
        "The distance-filter scan covers operator forms, pgvector distance functions and "
        "non-materialized CTE aliases lexically; views, stored functions and dynamic SQL are not scanned.",
    ]
    res.next_safe_action = (
        "Pin hnsw.iterative_scan / ivfflat.probes explicitly (ALTER DATABASE ... SET) "
        "before or after the pgvector 1.0.0 upgrade so the choice is recorded, and "
        "re-capture the fixture to confirm."
    )
    return res


def _same_path(left: Path, right: Path) -> bool:
    try:
        if left.resolve() == right.resolve():
            return True
    except OSError:
        pass
    try:
        return left.exists() and right.exists() and left.samefile(right)
    except OSError:
        return False


def prepare_run(args: Any, out: Any) -> None:
    """Diagnostic contract: no config, and inputs must not alias outputs."""
    if getattr(args, "config", None) is not None or getattr(args, "spec", None) is not None:
        raise StageError("pgvector-defaults uses a captured fixture, not --config", EXIT_CONFIG)
    if out is not None:
        out_path = Path(out)
        stage_dir = out_path / "pgvector_defaults"
        outputs = (
            out_path / ".gitignore",
            stage_dir / "result.json",
            stage_dir / "result.json.part",
        )
        inputs = [
            getattr(args, "show", None),
            getattr(args, "recall", None),
            *(getattr(args, "sql", []) or []),
        ]
        for value in inputs:
            if not value:
                continue
            source = Path(value)
            for target in outputs:
                if _same_path(source, target):
                    raise StageError("pgvector-defaults output aliases an input", EXIT_CONFIG)


def run(cfg: Any = None, args: Any = None, out: Any = None) -> Result:
    if cfg is not None:
        raise StageError("pgvector-defaults rejects configuration", EXIT_CONFIG)
    show = getattr(args, "show", None)
    if not show:
        raise StageError("pgvector-defaults needs --show FILE (captured fixture)", EXIT_CONFIG)
    fixture = _load_fixture(Path(show))
    sql_texts: list[str] = []
    for name in getattr(args, "sql", []) or []:
        raw = _read_bounded_bytes(Path(name), MAX_SQL_BYTES, "--sql")
        sql_texts.append(raw.decode("utf-8", errors="replace"))
    recall_path = getattr(args, "recall", None)
    recall_fixture = _load_recall_fixture(Path(recall_path)) if recall_path else None
    min_mean = _validate_threshold(getattr(args, "min_mean_recall", DEFAULT_MIN_MEAN_RECALL), "--min-mean-recall")
    min_tail = _validate_threshold(getattr(args, "min_tail_recall", DEFAULT_MIN_TAIL_RECALL), "--min-tail-recall")
    return evaluate(
        fixture,
        sql_texts,
        fail_on_warning=bool(getattr(args, "fail_on_warning", False)),
        recall_fixture=recall_fixture,
        min_mean_recall=min_mean,
        min_tail_recall=min_tail,
    )
