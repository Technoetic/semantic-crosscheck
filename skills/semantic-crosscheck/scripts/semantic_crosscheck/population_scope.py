"""Cross-layer population scope and source-separated disagreement guards (B4).

Pure Python standard library with zero generator imports so `measure_oracle.py`
preserves its independence boundary and `grain.py` preserves its 5-statement
database budget.

Only counts, booleans, and closed-enum labels are returned: never table names,
column names, filter values, SQL text, row values, or filesystem paths.
"""

from __future__ import annotations

from typing import Any

SCHEMA_VERSION = 1


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _nonneg_int(value: Any) -> int:
    return value if type(value) is int and value >= 0 else 0


def contract_disagreement(mismatched: list[str], *, fields_checked: int) -> dict[str, Any]:
    """Source-separated agreement record between an authored grain contract and derived config."""
    mismatch_list = list(mismatched)
    return {
        "schema_version": SCHEMA_VERSION,
        "fields_checked": _nonneg_int(fields_checked),
        "agrees": len(mismatch_list) == 0,
        "mismatched_fields": mismatch_list,
        "provenance": {
            "expected": "authored_grain_contract",
            "observed": "derived_config_operation",
        },
    }


def grain_population_scope(actual: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any]:
    """Population comparability metadata for `grain:c<case>:evidence` without extra SQL."""
    filters = _as_dict(actual.get("filters"))
    exact = _as_dict(filters.get("exact"))
    normalized = _as_dict(filters.get("normalized"))
    source_filter_count = len(exact) + len(normalized)
    source_filtered = source_filter_count > 0

    complete = evidence.get("complete") is True
    source_rows = evidence.get("source_rows")
    node_rows = evidence.get("node_rows")
    selected_rows = evidence.get("selected_rows")
    excluded_null_rows = evidence.get("excluded_null_rows")
    filtered_out_rows: int | None
    if (
        complete
        and type(source_rows) is int
        and type(selected_rows) is int
        and type(excluded_null_rows) is int
    ):
        filtered_out_rows = max(0, source_rows - selected_rows - excluded_null_rows)
    else:
        filtered_out_rows = None

    both_rls_observed = ("source_row_security" in evidence) and ("node_row_security" in evidence)
    rls_asymmetry: bool | None
    src_rls = False
    node_rls = False
    if both_rls_observed:
        src_rls = bool(evidence.get("source_row_security") or evidence.get("source_child_partition_row_security"))
        node_rls = bool(evidence.get("node_row_security") or evidence.get("node_child_partition_row_security"))
        rls_asymmetry = src_rls != node_rls
    else:
        rls_asymmetry = None

    raw_orphans = evidence.get("orphan_groups")
    orphan_groups = raw_orphans if complete and type(raw_orphans) is int else None
    raw_without = evidence.get("nodes_without_output")
    nodes_without_output = raw_without if complete and type(raw_without) is int else None

    caveats: list[str] = []
    if not complete:
        caveats.append("incomplete_snapshot_scope")
    if rls_asymmetry is True:
        caveats.append("rls_asymmetry_between_source_and_node")
    elif both_rls_observed and src_rls and node_rls:
        caveats.append("both_sides_rls_enabled")
    if source_filtered:
        caveats.append("source_filtered_against_unfiltered_node")
    if filtered_out_rows is not None and filtered_out_rows > 0:
        caveats.append("source_rows_excluded_by_filter")
    if orphan_groups is not None and orphan_groups > 0:
        caveats.append("orphan_output_groups_absent_from_node")
    if nodes_without_output is not None and nodes_without_output > 0:
        caveats.append("node_keys_without_source_output")

    empty_side = complete and (
        not (type(source_rows) is int and source_rows > 0)
        or not (type(node_rows) is int and node_rows > 0)
        or not (type(selected_rows) is int and selected_rows > 0)
    )
    if empty_side:
        caveats.append("empty_population_side")

    comparable: bool | None
    if not complete or empty_side:
        comparable = None
    elif rls_asymmetry is True or (orphan_groups is not None and orphan_groups > 0):
        comparable = False
    else:
        comparable = True

    return {
        "schema_version": SCHEMA_VERSION,
        "source_filtered": source_filtered,
        "source_filter_count": source_filter_count,
        "filtered_out_rows": filtered_out_rows,
        "rls_asymmetry": rls_asymmetry,
        "orphan_groups": orphan_groups,
        "nodes_without_output": nodes_without_output,
        "population_comparable": comparable,
        "caveats": caveats,
    }


def measure_oracle_population_scope(spec: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    """Population scope comparison metadata between raw oracle spec and Cube query."""
    where = spec.get("where")
    raw_predicate_count = len(where) if isinstance(where, list) else 0
    raw_has_time_window = "time_window" in spec
    raw_has_related_exists = "related_exists" in spec
    raw_has_latest_by = "latest_by" in spec

    cube_query = _as_dict(spec.get("cube_query"))
    cube_filters = cube_query.get("filters")
    cube_filter_count = len(cube_filters) if isinstance(cube_filters, list) else 0
    cube_has_time_dimension = bool(cube_query.get("timeDimensions"))

    source_rows = _nonneg_int(answer.get("source_rows"))
    qualifying_rows = _nonneg_int(answer.get("qualifying_rows"))
    non_null_values = _nonneg_int(answer.get("non_null_values"))
    filtered_out_rows = max(0, source_rows - qualifying_rows)

    caveats: list[str] = []
    if raw_has_time_window != cube_has_time_dimension:
        caveats.append("time_window_asymmetry")
    if raw_predicate_count > 0 and cube_filter_count == 0:
        caveats.append("raw_filtered_cube_unfiltered")
    elif raw_predicate_count == 0 and cube_filter_count > 0:
        caveats.append("cube_filtered_raw_unfiltered")
    if raw_has_related_exists:
        caveats.append("raw_scoped_by_related_exists")
    if raw_has_latest_by:
        caveats.append("raw_scoped_by_latest_by")
    if source_rows == 0:
        caveats.append("empty_source_population")
    elif qualifying_rows == 0:
        caveats.append("zero_qualifying_rows")
    elif non_null_values == 0:
        caveats.append("all_null_measure_values")
    if filtered_out_rows > 0:
        caveats.append("rows_excluded_before_aggregation")

    return {
        "schema_version": SCHEMA_VERSION,
        "raw_predicate_count": raw_predicate_count,
        "raw_has_time_window": raw_has_time_window,
        "raw_has_related_exists": raw_has_related_exists,
        "raw_has_latest_by": raw_has_latest_by,
        "cube_filter_count": cube_filter_count,
        "cube_has_time_dimension": cube_has_time_dimension,
        "filtered_out_rows": filtered_out_rows,
        "population_caveats": caveats,
    }


WINDOW_SCOPE_KINDS = ("full", "ordered_window", "uniform_sample")


def ordered_window_scope(spec: dict[str, Any]) -> dict[str, Any]:
    """Distinguish a truncated ordered window from a full population or uniform sample (v0.49.0).

    Informed by BioQ `/variant` (`ordered_window` truncation warning): when a
    layer returns a `LIMIT`/cursor-ordered prefix rather than the full table or
    a uniform random sample, extrema (`min`/`max`/`nearest`) and tail/rate
    inference are systematically biased and must not be read as population facts.

    Returns counts, booleans, and closed-enum labels only.
    """
    if not isinstance(spec, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "scope_kind": "unknown",
            "returned_rows": 0,
            "total_rows": None,
            "limit": None,
            "truncated": None,
            "extrema_valid": None,
            "population_inference_valid": None,
            "caveats": ["invalid_spec"],
        }

    raw_kind = spec.get("scope_kind")
    scope_kind = raw_kind if isinstance(raw_kind, str) and raw_kind in WINDOW_SCOPE_KINDS else "unknown"
    raw_returned = spec.get("returned_rows")
    returned_valid = type(raw_returned) is int and raw_returned >= 0
    returned = raw_returned if returned_valid else 0
    raw_total = spec.get("total_rows")
    total: int | None = raw_total if type(raw_total) is int and raw_total >= 0 else None
    raw_limit = spec.get("limit")
    limit: int | None = raw_limit if type(raw_limit) is int and raw_limit > 0 else None
    ordered_declared = spec.get("ordered_by_declared") is True

    inconsistent = returned_valid and total is not None and returned > total
    truncated: bool | None
    if inconsistent or not returned_valid:
        truncated = None
    elif total is not None:
        truncated = returned < total
    elif limit is not None and returned >= limit:
        truncated = True
    elif scope_kind == "full" and limit is None:
        truncated = False
    else:
        truncated = None

    caveats: list[str] = []
    if scope_kind == "unknown":
        caveats.append("unknown_scope_kind")
    if not returned_valid:
        caveats.append("returned_rows_missing_or_invalid")
    elif returned == 0:
        caveats.append("empty_returned_rows")
    if inconsistent:
        caveats.append("inconsistent_row_counts")
    if total is None and scope_kind != "full":
        caveats.append("total_rows_unknown")
    if scope_kind == "ordered_window" and not ordered_declared:
        caveats.append("ordering_undeclared")
    if truncated is True:
        caveats.append("ordered_window_truncated" if scope_kind == "ordered_window" else "population_truncated")

    extrema_valid: bool | None
    inference_valid: bool | None
    if scope_kind == "unknown" or inconsistent or not returned_valid or returned == 0:
        extrema_valid = None
        inference_valid = None
    elif scope_kind == "full":
        if truncated is False:
            extrema_valid = True
            inference_valid = True
        elif truncated is True:
            extrema_valid = False
            inference_valid = False
            caveats.append("extrema_and_tail_unreliable")
        else:
            extrema_valid = None
            inference_valid = None
    elif scope_kind == "uniform_sample":
        # A uniform sample supports unbiased population rate estimation, but sample extrema underestimate population extrema.
        extrema_valid = False if truncated is not False else True
        inference_valid = True
        if extrema_valid is False:
            caveats.append("sample_extrema_not_population_extrema")
    else:  # ordered_window
        if truncated is False:
            extrema_valid = True
            inference_valid = True
        else:
            extrema_valid = False
            inference_valid = False
            caveats.append("extrema_and_tail_unreliable")

    return {
        "schema_version": SCHEMA_VERSION,
        "scope_kind": scope_kind,
        "returned_rows": returned,
        "total_rows": total,
        "limit": limit,
        "truncated": truncated,
        "extrema_valid": extrema_valid,
        "population_inference_valid": inference_valid,
        "caveats": caveats,
    }


def _normalize_col_set(items: Any) -> set[str]:
    if not isinstance(items, (list, tuple, set, frozenset)):
        return set()
    return {item.strip().lower() for item in items if isinstance(item, str) and item.strip()}


def _normalize_unique_keys(raw: Any) -> list[set[str]]:
    if not isinstance(raw, (list, tuple)):
        return []
    if raw and all(isinstance(item, str) for item in raw):
        cols = _normalize_col_set(raw)
        return [cols] if cols else []
    keys: list[set[str]] = []
    for entry in raw:
        cols = _normalize_col_set(entry)
        if cols:
            keys.append(cols)
    return keys


def tie_sensitive_order_scope(spec: dict[str, Any]) -> dict[str, Any]:
    """Detect tie-sensitive ORDER BY / LIMIT nondeterminism (v0.55.0).

    Conceptually informed by Logos (arXiv:2608.15709, 2026): a Top-K query with
    LIMIT whose ORDER BY columns do not cover a unique/primary key can return
    different valid rows across engines or plans whenever ties exist at the
    cutoff boundary. Never echoes column names or SQL text.
    """
    if not isinstance(spec, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "has_order_by": False,
            "has_limit": False,
            "order_by_column_count": 0,
            "unique_key_count": 0,
            "unique_tie_breaker_present": None,
            "ties_observed": None,
            "order_deterministic": None,
            "caveats": ["invalid_spec"],
        }

    order_cols = _normalize_col_set(spec.get("order_by_columns"))
    unique_keys = _normalize_unique_keys(spec.get("unique_key_columns"))
    has_order_by = spec.get("has_order_by") is True or bool(order_cols)
    has_limit = spec.get("has_limit") is True or (type(spec.get("limit")) is int and spec["limit"] > 0)
    raw_ties = spec.get("ties_observed")
    ties_observed: int | None = raw_ties if type(raw_ties) is int and raw_ties >= 0 else None

    unique_tie_breaker_present: bool | None
    if not has_order_by:
        unique_tie_breaker_present = False if has_limit else None
    elif not unique_keys:
        unique_tie_breaker_present = None
    else:
        unique_tie_breaker_present = any(key <= order_cols for key in unique_keys)

    tie_caveat = "observed_ties_at_limit_boundary" if has_limit else "observed_ties_in_order_by"
    caveats: list[str] = []
    if has_limit and not has_order_by:
        caveats.extend(["limit_without_order_by", "tie_sensitive_top_k"])
        status = "unordered_limit"
        order_deterministic: bool | None = False
    elif has_order_by and ties_observed is not None and ties_observed > 0:
        if unique_tie_breaker_present is False:
            caveats.append("tie_breaker_missing")
        elif unique_tie_breaker_present is None:
            caveats.append("unique_key_undeclared")
        if has_limit:
            caveats.append("tie_sensitive_top_k")
        caveats.append(tie_caveat)
        status = "tie_sensitive"
        order_deterministic = False
    elif has_order_by and unique_tie_breaker_present is True:
        status = "deterministic"
        order_deterministic = True
    elif has_order_by and unique_tie_breaker_present is False:
        caveats.append("tie_breaker_missing")
        if has_limit:
            caveats.append("tie_sensitive_top_k")
        status = "tie_sensitive"
        order_deterministic = False
    elif has_order_by and not unique_keys:
        caveats.append("unique_key_undeclared")
        if has_limit:
            caveats.append("tie_sensitive_top_k")
        status = "undetermined"
        order_deterministic = None
    else:
        status = "deterministic"
        order_deterministic = True

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "has_order_by": has_order_by,
        "has_limit": has_limit,
        "order_by_column_count": len(order_cols),
        "unique_key_count": len(unique_keys),
        "unique_tie_breaker_present": unique_tie_breaker_present,
        "ties_observed": ties_observed,
        "order_deterministic": order_deterministic,
        "caveats": caveats,
    }
