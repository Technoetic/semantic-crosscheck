"""Offline SQL equivalence refutation, branch coverage and order/set-op classification (v0.63.0).

Pure Python standard-library module requiring neither PostgreSQL nor external solvers.
Conceptually informed by (paper principles only; zero external code copied):
  - SQLWitness (Junwen An & Manuel Rigger, arXiv:2610.22442, Apache-2.0):
    query-aware literal boundary candidate pool extraction and statistical
    branch-coverage saturation estimator (Good-Turing / Rule-of-Three miss
    probability bound + stagnation window) for early-stop refutation decisions.
  - ParSEval (Chen et al., PVLDB 18(11) 2025, doi:10.14778/3749646.3749727;
    paper principles only, no repository license): logical branch-coverage ratio
    and non-empty distinguishing witness accounting vs vacuous zero-row fixtures.
  - SQLution (Haoran Ding et al., PVLDB 20(4) 2026-12, arXiv:2611.28516,
    Apache-2.0; paper principles only): ordered-bag three-case classification
    (neither / one_side / both top-level ORDER BY) plus set-operator and outer-join
    regime classification.

Diagnostic audit outputs emit counts, ratios, booleans and closed-enum labels only;
never raw SQL text, string literals, branch labels or row values.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import datetime as dt
import math
import re
from typing import Any

SCHEMA_VERSION = 1
SQL_TEXT_LIMIT = 256 * 1024

ORDER_MODES: tuple[str, ...] = ("both_unordered", "one_ordered", "both_ordered")
EQUIVALENCE_REGIMES: tuple[str, ...] = (
    "ordered_list",
    "order_mismatch_with_limit",
    "order_asymmetry_without_limit",
    "bag_with_set_ops",
    "bag_standard",
)
SATURATION_DECISIONS: tuple[str, ...] = (
    "coverage_saturated",
    "continue",
    "invalid_input",
)
BRANCH_COVERAGE_STATUSES: tuple[str, ...] = (
    "covered",
    "partial",
    "vacuous_only",
    "invalid_input",
)
REFUTATION_AUDIT_STATUSES: tuple[str, ...] = (
    "refuted",
    "saturated_covered",
    "order_risk",
    "vacuous",
    "incomplete",
    "invalid_input",
)

_DATE_LITERAL_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})\Z")
_INT_TOKEN_RE = re.compile(r"^[0-9]{1,18}\Z")
_NUM_TOKEN_RE = re.compile(r"^(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_DOLLAR_TAG_RE = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$")


def _finite_number(value: Any) -> float | None:
    if type(value) is bool or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _nonneg_int(value: Any) -> int | None:
    if type(value) is not int or value < 0:
        return None
    return value


def _tokenize_sql(sql: str) -> list[tuple[str, str, int]]:
    """Linear-time SQL lexical scanner stripping comments and tracking paren depth.

    Returns a list of ``(kind, value, depth)`` tuples where ``kind`` is one of
    ``word``, ``number``, ``string``, ``punct``, ``op``. Raises ``ValueError``
    on NUL bytes, oversized text, or unterminated strings/comments.
    """
    if not isinstance(sql, str) or not sql.strip() or len(sql) > SQL_TEXT_LIMIT or "\x00" in sql:
        raise ValueError("invalid_sql_text")
    n = len(sql)
    i = 0
    depth = 0
    tokens: list[tuple[str, str, int]] = []
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        # Line comment: -- ...
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            nl = sql.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue
        # Block comment: /* ... */ (supports PostgreSQL nested block comments)
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            nest = 1
            i += 2
            while i < n and nest > 0:
                if sql[i] == "/" and i + 1 < n and sql[i + 1] == "*":
                    nest += 1
                    i += 2
                elif sql[i] == "*" and i + 1 < n and sql[i + 1] == "/":
                    nest -= 1
                    i += 2
                else:
                    i += 1
            if nest != 0:
                raise ValueError("unclosed_block_comment")
            continue
        # Dollar-quoted string: $tag$...$tag$
        if ch == "$":
            m = _DOLLAR_TAG_RE.match(sql, i)
            if m is not None:
                tag = m.group(0)
                end = sql.find(tag, m.end())
                if end == -1:
                    raise ValueError("unclosed_dollar_string")
                tokens.append(("string", sql[m.end():end], depth))
                i = end + len(tag)
                continue
        # E'...' or '...' string literal
        if ch in ("'",) or (ch in ("E", "e") and i + 1 < n and sql[i + 1] == "'"):
            escaped = ch in ("E", "e")
            i += 2 if escaped else 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = sql[i]
                if escaped and c == "\\" and i + 1 < n:
                    buf.append(sql[i + 1])
                    i += 2
                    continue
                if c == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        buf.append("'")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise ValueError("unclosed_string_literal")
            tokens.append(("string", "".join(buf), depth))
            continue
        # Double-quoted identifier
        if ch == '"':
            i += 1
            closed = False
            buf_id: list[str] = []
            while i < n:
                c = sql[i]
                if c == '"':
                    if i + 1 < n and sql[i + 1] == '"':
                        buf_id.append('"')
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf_id.append(c)
                i += 1
            if not closed:
                raise ValueError("unclosed_quoted_identifier")
            tokens.append(("ident", "".join(buf_id), depth))
            continue
        if ch == "(":
            tokens.append(("punct", "(", depth))
            depth += 1
            i += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            tokens.append(("punct", ")", depth))
            i += 1
            continue
        if ch in (",", ";", "."):
            tokens.append(("punct", ch, depth))
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and sql[i + 1].isdigit()):
            start = i
            while i < n and (sql[i].isdigit() or sql[i] == "."):
                i += 1
            if i < n and sql[i] in ("e", "E"):
                j = i + 1
                if j < n and sql[j] in ("+", "-"):
                    j += 1
                if j < n and sql[j].isdigit():
                    i = j
                    while i < n and sql[i].isdigit():
                        i += 1
            tokens.append(("number", sql[start:i], depth))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            tokens.append(("word", sql[start:i].upper(), depth))
            continue
        # Operators
        if i + 1 < n and sql[i:i + 2] in ("<=", ">=", "<>", "!=", "::", "||"):
            tokens.append(("op", sql[i:i + 2], depth))
            i += 2
            continue
        tokens.append(("op", ch, depth))
        i += 1
    return tokens


def extract_candidate_pool(reference_sql: str, candidate_sql: str, *, max_pool: int = 64) -> dict[str, Any]:
    """Extract query-aware numeric/date boundary candidates (SQLWitness, arXiv:2610.22442).

    Scans both queries lexically (comments stripped) and produces exact boundary
    neighbors (``v - 1, v, v + 1``, ``0``) for integer/decimal/ISO-date literals.
    Note: callers that serialize into result.json should retain only the summary
    counts (never string literals or raw SQL).
    """
    cap = max(1, min(int(max_pool), 512))
    ints: set[int] = set()
    decimals: set[str] = set()
    dates: set[str] = set()
    string_literals_seen = 0
    comparison_ops = 0

    for sql in (reference_sql, candidate_sql):
        tokens = _tokenize_sql(sql)
        for idx, (kind, val, _depth) in enumerate(tokens):
            if kind == "op" and val in ("=", "<", ">", "<=", ">=", "<>", "!="):
                comparison_ops += 1
            if kind == "number":
                signed = val
                if idx > 0 and tokens[idx - 1][0] == "op" and tokens[idx - 1][1] == "-":
                    prev_kind = tokens[idx - 2][0] if idx > 1 else "op"
                    if prev_kind in ("op", "punct", "word"):
                        signed = "-" + val
                if _INT_TOKEN_RE.fullmatch(val):
                    num = int(signed)
                    if -(2**31) <= num < 2**31:
                        for cand in (num - 1, num, num + 1, 0):
                            if -(2**31) <= cand < 2**31 and len(ints) < cap:
                                ints.add(cand)
                elif _NUM_TOKEN_RE.fullmatch(val):
                    try:
                        dec = Decimal(signed)
                    except InvalidOperation:
                        continue
                    if dec.is_finite():
                        exp = dec.as_tuple().exponent
                        quantum = Decimal(10) ** exp if isinstance(exp, int) and -12 <= exp <= 6 else Decimal("0.01")
                        for cand_d in (dec - quantum, dec, dec + quantum, Decimal("0")):
                            if len(decimals) < cap:
                                decimals.add(format(cand_d.normalize(), "f"))
            elif kind == "string":
                string_literals_seen += 1
                m = _DATE_LITERAL_RE.fullmatch(val)
                if m is not None:
                    try:
                        d = dt.date(int(m[1]), int(m[2]), int(m[3]))
                    except ValueError:
                        continue
                    ord_v = d.toordinal()
                    for delta in (-1, 0, 1):
                        cand_ord = ord_v + delta
                        if dt.date.min.toordinal() <= cand_ord <= dt.date.max.toordinal() and len(dates) < cap:
                            dates.add(dt.date.fromordinal(cand_ord).isoformat())

    return {
        "schema_version": SCHEMA_VERSION,
        "integers": sorted(ints),
        "decimals": sorted(decimals),
        "dates": sorted(dates),
        "counts": {
            "integer_candidates": len(ints),
            "decimal_candidates": len(decimals),
            "date_candidates": len(dates),
            "string_literals_seen": string_literals_seen,
            "comparison_operators": comparison_ops,
        },
    }


def evaluate_saturation(
    observed_branch_sets: Any,
    *,
    target_miss_prob: float = 0.05,
    min_samples: int = 8,
    stagnation_window: int = 8,
) -> dict[str, Any]:
    """Statistical branch-coverage saturation estimator (SQLWitness, arXiv:2610.22442).

    Given a sequence of per-sample covered branch/predicate ID iterables, estimates
    the probability ``p_hat`` of discovering an unseen branch on the next sample via
    Good-Turing (``singletons / total_observations`` when singletons > 0) or the
    Rule-of-Three upper bound (``3 / total_observations`` when every observed branch
    has been hit >= 2 times), paired with a stagnation window check.
    Emits counts, bounds and closed-enum decisions only (never branch identifiers).
    """
    invalid: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "decision": "invalid_input",
        "saturated": False,
        "samples_observed": 0,
        "unique_branches": 0,
        "singleton_branches": 0,
        "total_branch_hits": 0,
        "stagnation_samples": 0,
        "estimated_unseen_prob": None,
        "target_miss_prob": None,
        "estimator": "none",
    }
    target_p = _finite_number(target_miss_prob)
    min_s = _nonneg_int(min_samples)
    stag_w = _nonneg_int(stagnation_window)
    if (
        not isinstance(observed_branch_sets, (list, tuple))
        or target_p is None
        or not (0.0 < target_p <= 1.0)
        or min_s is None
        or min_s < 1
        or stag_w is None
        or stag_w < 1
    ):
        return invalid

    freq: dict[str, int] = {}
    samples_observed = 0
    stagnation = 0
    total_hits = 0

    for sample in observed_branch_sets:
        if not isinstance(sample, (list, tuple, set, frozenset)):
            return invalid
        samples_observed += 1
        discovered_new = False
        seen_in_sample: set[str] = set()
        for item in sample:
            if not isinstance(item, str) or not item.strip():
                return invalid
            key = item.strip()
            if key in seen_in_sample:
                continue
            seen_in_sample.add(key)
            total_hits += 1
            prev = freq.get(key, 0)
            if prev == 0:
                discovered_new = True
            freq[key] = prev + 1
        if discovered_new:
            stagnation = 0
        else:
            stagnation += 1

    if samples_observed == 0:
        return {
            "schema_version": SCHEMA_VERSION,
            "decision": "continue",
            "saturated": False,
            "samples_observed": 0,
            "unique_branches": 0,
            "singleton_branches": 0,
            "total_branch_hits": 0,
            "stagnation_samples": 0,
            "estimated_unseen_prob": 1.0,
            "target_miss_prob": round(target_p, 6),
            "estimator": "none",
        }

    singletons = sum(1 for count in freq.values() if count == 1)
    if total_hits == 0:
        p_hat = 1.0
        estimator = "empty_coverage"
    elif singletons > 0:
        p_hat = min(1.0, singletons / float(total_hits))
        estimator = "good_turing"
    else:
        # Zero singletons observed: use conservative Rule-of-Three upper bound over samples.
        p_hat = min(1.0, 3.0 / float(max(samples_observed, 1)))
        estimator = "rule_of_three"

    saturated = (
        len(freq) > 0
        and samples_observed >= min_s
        and stagnation >= stag_w
        and p_hat <= target_p
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "decision": "coverage_saturated" if saturated else "continue",
        "saturated": saturated,
        "samples_observed": samples_observed,
        "unique_branches": len(freq),
        "singleton_branches": singletons,
        "total_branch_hits": total_hits,
        "stagnation_samples": stagnation,
        "estimated_unseen_prob": round(p_hat, 6),
        "target_miss_prob": round(target_p, 6),
        "estimator": estimator,
    }


def evaluate_branch_coverage(declared_branches: Any, fixtures: Any) -> dict[str, Any]:
    """Logical branch-coverage & non-empty distinguishing witness accounting (ParSEval, PVLDB 2025).

    Each fixture dict declares:
      - ``branches``: list of branch IDs covered on this fixture
      - ``ref_rows`` / ``cand_rows``: non-negative integer output row counts
      - ``distinguishes`` (optional bool): whether the fixture separates reference vs candidate
    Separates real non-empty coverage from vacuous zero-row agreements without echoing branch names.
    """
    invalid: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "invalid_input",
        "declared_branches": 0,
        "covered_branches": 0,
        "uncovered_branches": 0,
        "branch_coverage_ratio": None,
        "fixtures_evaluated": 0,
        "non_empty_witness_count": 0,
        "vacuous_fixture_count": 0,
        "distinguishing_fixture_count": 0,
    }
    if not isinstance(declared_branches, (list, tuple, set, frozenset)) or not isinstance(fixtures, (list, tuple)):
        return invalid
    declared: set[str] = set()
    for b in declared_branches:
        if not isinstance(b, str) or not b.strip():
            return invalid
        declared.add(b.strip())
    if not declared:
        return invalid

    covered: set[str] = set()
    non_empty = 0
    vacuous = 0
    distinguishing = 0
    for fx in fixtures:
        if not isinstance(fx, dict):
            return invalid
        ref_rows = _nonneg_int(fx.get("ref_rows"))
        cand_rows = _nonneg_int(fx.get("cand_rows"))
        if ref_rows is None or cand_rows is None:
            return invalid
        dist = fx.get("distinguishes", False)
        if type(dist) is not bool:
            return invalid
        br_list = fx.get("branches", [])
        if not isinstance(br_list, (list, tuple, set, frozenset)):
            return invalid
        fx_branches: set[str] = set()
        for b in br_list:
            if not isinstance(b, str) or not b.strip():
                return invalid
            fx_branches.add(b.strip())
        if ref_rows == 0 and cand_rows == 0:
            vacuous += 1
        else:
            non_empty += 1
            covered.update(fx_branches & declared)
        if dist:
            distinguishing += 1

    cov_count = len(covered)
    decl_count = len(declared)
    ratio = round(cov_count / float(decl_count), 6)
    if fixtures and non_empty == 0:
        status = "vacuous_only"
    elif cov_count == decl_count and non_empty > 0:
        status = "covered"
    else:
        status = "partial"
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "declared_branches": decl_count,
        "covered_branches": cov_count,
        "uncovered_branches": decl_count - cov_count,
        "branch_coverage_ratio": ratio,
        "fixtures_evaluated": len(fixtures),
        "non_empty_witness_count": non_empty,
        "vacuous_fixture_count": vacuous,
        "distinguishing_fixture_count": distinguishing,
    }


def _inspect_query_features(sql: str) -> dict[str, Any]:
    tokens = _tokenize_sql(sql)
    top_order_by = False
    top_limit = False
    top_distinct = False
    set_ops: set[str] = set()
    outer_joins: set[str] = set()

    total = len(tokens)
    for idx, (kind, val, depth) in enumerate(tokens):
        if kind != "word":
            continue
        nxt = tokens[idx + 1] if idx + 1 < total else ("", "", -1)
        nxt2 = tokens[idx + 2] if idx + 2 < total else ("", "", -1)
        if depth == 0:
            if val == "ORDER" and nxt[0] == "word" and nxt[1] == "BY":
                top_order_by = True
            elif val == "LIMIT" or (val == "FETCH" and nxt[0] == "word" and nxt[1] in ("FIRST", "NEXT")):
                top_limit = True
            elif val == "DISTINCT":
                top_distinct = True
        if val in ("UNION", "INTERSECT", "EXCEPT"):
            if nxt[0] == "word" and nxt[1] == "ALL":
                set_ops.add(f"{val.lower()}_all")
            else:
                set_ops.add(val.lower())
        if val in ("LEFT", "RIGHT", "FULL"):
            if (nxt[0] == "word" and nxt[1] == "JOIN") or (
                nxt[0] == "word" and nxt[1] == "OUTER" and nxt2[0] == "word" and nxt2[1] == "JOIN"
            ):
                outer_joins.add(f"{val.lower()}_join")

    return {
        "top_order_by": top_order_by,
        "top_limit": top_limit,
        "top_distinct": top_distinct,
        "set_operators": sorted(set_ops),
        "outer_joins": sorted(outer_joins),
    }


def classify_sql_equivalence_case(reference_sql: str, candidate_sql: str) -> dict[str, Any]:
    """Ordered-bag three-case & set-operator equivalence classifier (SQLution, PVLDB 2026).

    Classifies top-level ORDER BY presence into three cases:
      - ``both_unordered``: bag/multiset equivalence
      - ``one_ordered``: asymmetric top-level ORDER BY (order-sensitive risk if LIMIT/FETCH present)
      - ``both_ordered``: ordered-bag / list equivalence
    Also inventories set operators (UNION/INTERSECT/EXCEPT) and outer joins without
    leaking SQL text.
    """
    ref = _inspect_query_features(reference_sql)
    cand = _inspect_query_features(candidate_sql)
    ref_ord = ref["top_order_by"]
    cand_ord = cand["top_order_by"]
    if ref_ord and cand_ord:
        order_mode = "both_ordered"
    elif ref_ord or cand_ord:
        order_mode = "one_ordered"
    else:
        order_mode = "both_unordered"

    set_ops = sorted(set(ref["set_operators"]) | set(cand["set_operators"]))
    outer_joins = sorted(set(ref["outer_joins"]) | set(cand["outer_joins"]))
    any_limit = ref["top_limit"] or cand["top_limit"]

    if order_mode == "both_ordered":
        regime = "ordered_list"
    elif order_mode == "one_ordered":
        regime = "order_mismatch_with_limit" if any_limit else "order_asymmetry_without_limit"
    elif set_ops:
        regime = "bag_with_set_ops"
    else:
        regime = "bag_standard"

    return {
        "schema_version": SCHEMA_VERSION,
        "order_mode": order_mode,
        "equivalence_regime": regime,
        "order_sensitivity_risk": order_mode == "one_ordered",
        "has_limit_reference": ref["top_limit"],
        "has_limit_candidate": cand["top_limit"],
        "has_distinct_reference": ref["top_distinct"],
        "has_distinct_candidate": cand["top_distinct"],
        "set_operators": set_ops,
        "outer_joins": outer_joins,
    }


def refutation_audit(spec: Any) -> dict[str, Any]:
    """Unified offline SQL refutation, saturation, branch-coverage and SQLution audit contract.

    Accepts a strict version-1 dict with optional sections:
      - ``reference_sql`` and ``candidate_sql`` (both strings; analyzed locally, never echoed)
      - ``observed_branches`` (list of per-sample branch ID lists) + optional saturation parameters
      - ``declared_branches`` + ``fixtures`` (ParSEval non-empty coverage)
    Returns metadata-only counts, ratios and closed-enum verdict without leaking SQL or values.
    """
    invalid: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "invalid_input",
        "passed": False,
        "caveats": ["invalid_refutation_spec"],
    }
    if not isinstance(spec, dict) or type(spec.get("version")) is not int or spec["version"] != 1:
        return invalid

    has_sql = "reference_sql" in spec or "candidate_sql" in spec
    has_sat = "observed_branches" in spec
    has_cov = "declared_branches" in spec or "fixtures" in spec
    if not (has_sql or has_sat or has_cov):
        return invalid

    caveats: list[str] = []
    out: dict[str, Any] = {"schema_version": SCHEMA_VERSION}

    order_risk = False
    if has_sql:
        ref_sql = spec.get("reference_sql")
        cand_sql = spec.get("candidate_sql")
        if not isinstance(ref_sql, str) or not isinstance(cand_sql, str):
            return invalid
        try:
            sqlution = classify_sql_equivalence_case(ref_sql, cand_sql)
            pool = extract_candidate_pool(ref_sql, cand_sql)
        except ValueError:
            return invalid
        out["order_mode"] = sqlution["order_mode"]
        out["equivalence_regime"] = sqlution["equivalence_regime"]
        out["set_operators"] = sqlution["set_operators"]
        out["outer_joins"] = sqlution["outer_joins"]
        out["candidate_pool_counts"] = pool["counts"]
        if sqlution["order_sensitivity_risk"]:
            order_risk = True
            caveats.append("one_sided_order_by_asymmetry")
        if sqlution["equivalence_regime"] == "order_mismatch_with_limit":
            caveats.append("order_mismatch_with_limit")

    saturated = False
    if has_sat:
        sat = evaluate_saturation(
            spec.get("observed_branches"),
            target_miss_prob=spec.get("target_miss_prob", 0.05),
            min_samples=spec.get("min_samples", 8),
            stagnation_window=spec.get("stagnation_window", 8),
        )
        if sat["decision"] == "invalid_input":
            return invalid
        out["saturation"] = sat
        saturated = sat["saturated"]
        if not saturated:
            caveats.append("coverage_not_saturated")

    refuted = False
    vacuous_only = False
    covered_all = True
    if has_cov:
        cov = evaluate_branch_coverage(spec.get("declared_branches"), spec.get("fixtures"))
        if cov["status"] == "invalid_input":
            return invalid
        out["branch_coverage"] = cov
        refuted = cov["distinguishing_fixture_count"] > 0
        vacuous_only = cov["status"] == "vacuous_only"
        covered_all = cov["status"] == "covered"
        if vacuous_only:
            caveats.append("vacuous_zero_row_fixtures_only")
        elif cov["status"] == "partial":
            caveats.append("incomplete_branch_coverage")
        if cov["vacuous_fixture_count"] > 0 and not vacuous_only:
            caveats.append("some_vacuous_fixtures_present")

    if refuted:
        status = "refuted"
    elif vacuous_only:
        status = "vacuous"
    elif order_risk:
        status = "order_risk"
    elif (not has_sat or saturated) and (not has_cov or covered_all):
        status = "saturated_covered"
    else:
        status = "incomplete"

    out["status"] = status
    out["passed"] = status == "saturated_covered"
    out["caveats"] = caveats
    return out
