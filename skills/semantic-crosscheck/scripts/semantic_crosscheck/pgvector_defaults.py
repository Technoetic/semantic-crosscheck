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
dimension mismatch, non-finite vectors) always fails closed. Missing or
unknown fixture values are ``not_run`` (fail-closed), never a pass.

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
from .sql_anti_cheat import is_link_or_reparse, strip_sql_comments_and_strings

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
_DISTANCE_FN_RE = re.compile(
    r"(?:(?:\"[A-Za-z_][A-Za-z0-9_]*\"|[A-Za-z_][A-Za-z0-9_]*)\s*\.\s*)?"
    r"(?:\"(?:" + "|".join(_DISTANCE_FN_NAMES) + r")\"|\b(?:" + "|".join(_DISTANCE_FN_NAMES) + r"))\s*\(",
    re.IGNORECASE,
)
_WHERE_RE = re.compile(r"\bWHERE\b", re.IGNORECASE)
_CLAUSE_END_RE = re.compile(
    r"\b(?:GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT|OFFSET|UNION|INTERSECT|EXCEPT|"
    r"WINDOW|FETCH|FOR\s+UPDATE|FOR\s+SHARE)\b|;",
    re.IGNORECASE,
)
_ORDER_CLAUSE_RE = re.compile(
    r"\bORDER\s+BY\b(?P<body>[^;]*?)(?:\b(?:LIMIT|OFFSET|FETCH|FOR\s+UPDATE|FOR\s+SHARE)\b|;|$)",
    re.IGNORECASE | re.DOTALL,
)
_LIMIT_RE = re.compile(r"\b(?:LIMIT|FETCH\s+(?:FIRST|NEXT))\b", re.IGNORECASE)
_CTE_HEADER_RE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s+AS\s+(?:(NOT\s+MATERIALIZED|MATERIALIZED)\s+)?\(",
    re.IGNORECASE,
)
_ALIAS_AFTER_DIST_RE = re.compile(
    r"(?:DIST_OP|DIST_FN)(?:(?!\bFROM\b)[^,;])*?\bAS\s+\"?([A-Za-z_][A-Za-z0-9_]*)\"?",
    re.IGNORECASE,
)
_FN_COMPARE_RE = re.compile(
    r"(?:\bDIST_FN\b\s*(?:<=|>=|<|>|\bBETWEEN\b)|(?:<=|>=|<|>)\s*\bDIST_FN\b)",
    re.IGNORECASE,
)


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


def _find_matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _mask_distance_functions(text: str) -> str:
    """Replace pgvector function-form calls `l2_distance(...)` with ` DIST_FN `."""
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
        out.append(text[pos:match.start()])
        out.append(" DIST_FN ")
        pos = close_paren + 1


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
        modifier = re.sub(r"\s+", " ", (match.group(2) or "").strip().upper())
        body = statement[open_paren + 1:close_paren]
        if modifier != "MATERIALIZED":
            masked_body = re.sub(_DISTANCE_OP, " DIST_OP ", _mask_distance_functions(body))
            aliases = {m.group(1).lower() for m in _ALIAS_AFTER_DIST_RE.finditer(masked_body)}
            if aliases:
                spans.append((open_paren, close_paren, aliases))
        pos = close_paren + 1
    return spans


def _statement_orders_by_distance(statement: str, cte_aliases: set[str]) -> bool:
    for match in _ORDER_CLAUSE_RE.finditer(statement):
        body = match.group("body")
        if re.search(_DISTANCE_OP, body) or _DISTANCE_FN_RE.search(body):
            return True
        for alias in cte_aliases:
            if re.search(r"\b" + re.escape(alias) + r"\b", body, re.IGNORECASE):
                return True
    return False


def _scan_distance_filters(sql: str) -> dict[str, Any]:
    """Scan SQL for WHERE-clause distance filters (operator, function, non-materialized CTE)."""
    stripped = strip_sql_comments_and_strings(sql)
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
            end_match = _CLAUSE_END_RE.search(statement, start)
            end = end_match.start() if end_match else len(statement)
            clause = statement[start:end]

            # 1. Operator form (v0.59.0): `<-> <#> <=> <+> <~> <%>` with comparison.
            op_masked = re.sub(_DISTANCE_OP, " DIST ", clause)
            has_op = " DIST " in op_masked and bool(re.search(r"<=|>=|<|>|\bBETWEEN\b", op_masked, re.IGNORECASE))

            # 2. Function form (v0.60.0): `l2_distance(...)` etc. directly compared.
            fn_masked = _mask_distance_functions(clause)
            has_fn = bool(_FN_COMPARE_RE.search(fn_masked))

            # 3. Non-materialized CTE alias (v0.60.0): outer WHERE filtering an unmaterialized distance alias.
            has_cte = False
            if cte_spans:
                outer_aliases: set[str] = set()
                for c_start, c_end, names in cte_spans:
                    if not (c_start <= match.start() <= c_end):
                        outer_aliases |= names
                for alias in outer_aliases:
                    pat = re.compile(
                        r"(?:\b" + re.escape(alias) + r"\b\s*(?:<=|>=|<|>|\bBETWEEN\b)|"
                        r"(?:<=|>=|<|>)\s*\b" + re.escape(alias) + r"\b)",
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
    if is_link_or_reparse(path):
        raise StageError(f"pgvector-defaults: {label} cannot be a symlink or reparse point", EXIT_CONFIG)
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except OSError:
        raise StageError(f"pgvector-defaults: {label} {path.name}: no such file", EXIT_CONFIG) from None
    if len(raw) > limit:
        raise StageError(f"pgvector-defaults: {label} exceeds the size limit", EXIT_CONFIG)
    return raw


def _load_fixture(path: Path) -> dict[str, Any]:
    raw = _read_bounded_bytes(path, MAX_FIXTURE_BYTES, "--show")
    try:
        fixture = constraints.decode_json(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise StageError("pgvector-defaults: fixture is not valid JSON", EXIT_CONFIG) from None
    if not isinstance(fixture, dict) or fixture.get("version") != 1 \
            or not isinstance(fixture.get("settings"), dict):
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
    if not isinstance(doc, dict) or doc.get("version") != 1:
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
    if not isinstance(recall_fixture, dict) or recall_fixture.get("version") != 1:
        raise StageError("pgvector-defaults: recall fixture must be version 1", EXIT_CONFIG)
    k = recall_fixture.get("k")
    queries = recall_fixture.get("queries")
    if type(k) is not int or k < 1 or not isinstance(queries, list) or not queries:
        raise StageError("pgvector-defaults: recall fixture needs positive k and non-empty queries", EXIT_CONFIG)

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
        sel = entry.get("filter_selectivity")
        if sel is not None:
            sel_f = _as_finite_float(sel)
            if sel_f is None or sel_f < 0.0 or sel_f > 1.0:
                raise StageError("pgvector-defaults: filter_selectivity must be finite in [0, 1]", EXIT_CONFIG)
            if sel_f <= LOW_SELECTIVITY_CUTOFF:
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
    tail_masked = mean_val >= min_mean and p10_val < min_tail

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
    if declared_dim is not None and (type(declared_dim) is not int or declared_dim < 1 or declared_dim > MAX_VECTOR_DIMS):
        raise StageError("pgvector-defaults: recall fixture dimension must be a positive integer", EXIT_CONFIG)

    vectors_checked = 0
    non_finite_vectors = 0
    dimension_mismatch = 0
    zero_norm_cosine = 0
    degenerate_near_zero_norm = 0
    constant_vectors = 0
    halfvec_overflow = 0
    observed_dims: set[int] = set()
    if declared_dim is not None:
        observed_dims.add(declared_dim)

    for entry in queries:
        if not isinstance(entry, dict):
            continue
        metric = entry.get("metric", recall_fixture.get("metric"))
        if metric is not None and (not isinstance(metric, str) or metric not in VALID_METRICS):
            raise StageError("pgvector-defaults: unknown vector distance metric", EXIT_CONFIG)
        vtype = entry.get("vector_type", recall_fixture.get("vector_type", "vector"))
        if vtype is not None and (not isinstance(vtype, str) or vtype not in VALID_VECTOR_TYPES):
            raise StageError("pgvector-defaults: unknown pgvector vector_type", EXIT_CONFIG)
        entry_dim = entry.get("dimension")
        if entry_dim is not None:
            if type(entry_dim) is not int or entry_dim < 1 or entry_dim > MAX_VECTOR_DIMS:
                raise StageError("pgvector-defaults: query dimension must be a positive integer", EXIT_CONFIG)
            if observed_dims and entry_dim not in observed_dims:
                dimension_mismatch += 1
            observed_dims.add(entry_dim)
        vec = entry.get("query_vector")
        if vec is None:
            continue
        if not isinstance(vec, list) or not vec or len(vec) > MAX_VECTOR_DIMS:
            raise StageError("pgvector-defaults: query_vector must be a non-empty list within dimension limits", EXIT_CONFIG)
        vectors_checked += 1
        if observed_dims and len(vec) not in observed_dims:
            dimension_mismatch += 1
        observed_dims.add(len(vec))
        nums: list[float] = []
        bad_num = False
        for coord in vec:
            val = _as_finite_float(coord)
            if val is None:
                bad_num = True
                break
            nums.append(val)
        if bad_num:
            non_finite_vectors += 1
            continue
        norm = math.sqrt(sum(v * v for v in nums))
        if vtype != "bit" and norm <= norm_floor:
            degenerate_near_zero_norm += 1
            if metric == "cosine":
                zero_norm_cosine += 1
        if vtype != "bit" and len(nums) >= 2 and (max(nums) - min(nums)) <= norm_floor:
            constant_vectors += 1
        if vtype == "halfvec" and max(abs(v) for v in nums) > HALFVEC_MAX_FINITE:
            halfvec_overflow += 1

    has_structural_error = non_finite_vectors > 0 or dimension_mismatch > 0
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
            elif recall_stats["mean_recall"] < recall_stats["min_mean_threshold"] \
                    or recall_stats["p10_recall"] < recall_stats["min_tail_threshold"]:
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
        res.add("pgvector:tail_recall", recall_status, "", **recall_stats)

        boundary = evaluate_boundary_invariants(recall_fixture)
        if boundary is not None:
            if boundary["has_structural_error"]:
                b_status = "fail"
                warnings.append(
                    f"pgvector boundary structural error (non_finite={boundary['non_finite_vectors']}, "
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


def prepare_run(args: Any, out: Any) -> None:
    """Diagnostic contract: no config, and inputs must not alias outputs."""
    if getattr(args, "config", None) is not None or getattr(args, "spec", None) is not None:
        raise StageError("pgvector-defaults uses a captured fixture, not --config", EXIT_CONFIG)
    if out is not None:
        outputs = [
            Path(out) / "pgvector_defaults" / name
            for name in ("result.json", "result.json.part")
        ]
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
                if source.resolve() == target.resolve() or (
                    source.exists() and target.exists() and source.samefile(target)
                ):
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
