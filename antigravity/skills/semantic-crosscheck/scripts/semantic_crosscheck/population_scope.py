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
    filters = actual.get("filters") if isinstance(actual.get("filters"), dict) else {}
    exact = filters.get("exact") if isinstance(filters.get("exact"), dict) else {}
    normalized = filters.get("normalized") if isinstance(filters.get("normalized"), dict) else {}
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

    cube_query = spec.get("cube_query") if isinstance(spec.get("cube_query"), dict) else {}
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
