"""Value-Semantics-Aware SQL Metamorphic Oracle (ValScope, v0.55.0).

Conceptually informed by Lin Li et al., "ValScope: Finding Logic Bugs in
Database Engines via Value-Semantics-Aware Metamorphic Testing" (USENIX OSDI
2026 Best Paper). Original Python standard-library implementation; zero code
from any third-party repository is copied or bundled.

Every algebraic rewrite preserves exact numeric values and SQL NULL semantics
over finite Decimal/int/None values, and the boolean-to-value indicator lifting
preserves SQL three-valued logic (TRUE / FALSE / UNKNOWN) identically.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

VALUE_DOMAIN: tuple[Decimal | None, ...] = (
    None,
    Decimal("-10.5"),
    Decimal("-1"),
    Decimal("0"),
    Decimal("1"),
    Decimal("42.25"),
)

THREE_VALUED_DOMAIN: tuple[bool | None, ...] = (True, False, None)


def _eval_add_zero(x: Decimal | None) -> Decimal | None:
    return None if x is None else x + Decimal(0)


def _eval_mul_one(x: Decimal | None) -> Decimal | None:
    return None if x is None else x * Decimal(1)


def _eval_coalesce_self(x: Decimal | None) -> Decimal | None:
    return x if x is not None else x


def _eval_case_null_guard(x: Decimal | None) -> Decimal | None:
    return x if x is not None else None


def _eval_double_neg(x: Decimal | None) -> Decimal | None:
    return None if x is None else -(-x)


def _eval_invalid_coalesce_zero(x: Decimal | None) -> Decimal | None:
    """Negative control: COALESCE(x, 0) turns SQL NULL into 0, distorting aggregates."""
    return Decimal(0) if x is None else x


def _eval_value_indicator_predicate(p: bool | None) -> bool | None:
    """3VL-exact lifting: ((CASE WHEN p THEN 1 WHEN NOT p THEN 0 ELSE NULL END) + 0) = 1."""
    if p is True:
        indicator: int | None = 1
    elif p is False:
        indicator = 0
    else:
        indicator = None
    if indicator is None:
        return None
    return (indicator + 0) == 1


VALUE_TRANSFORMS: tuple[tuple[str, str, Callable[[Decimal | None], Decimal | None]], ...] = (
    ("add_zero", "(({x}) + 0)", _eval_add_zero),
    ("mul_one", "(({x}) * 1)", _eval_mul_one),
    ("coalesce_self", "(COALESCE(({x}), ({x})))", _eval_coalesce_self),
    ("case_null_guard", "(CASE WHEN ({x}) IS NOT NULL THEN ({x}) ELSE NULL END)", _eval_case_null_guard),
    ("double_neg", "(-(-(({x}))))", _eval_double_neg),
)

VALUE_TRANSFORM_NAMES: tuple[str, ...] = tuple(name for name, _tpl, _fn in VALUE_TRANSFORMS)


def verify_value_equivalence() -> dict[str, Any]:
    """Exhaustively verify all ValScope value transforms and 3VL indicator lifting."""
    results: dict[str, bool] = {}
    for name, _tpl, evaluator in VALUE_TRANSFORMS:
        results[name] = all(evaluator(v) == v and ((evaluator(v) is None) == (v is None)) for v in VALUE_DOMAIN)
    indicator_3vl_valid = all(_eval_value_indicator_predicate(v) is v for v in THREE_VALUED_DOMAIN)
    negative_control_rejected = not all(
        _eval_invalid_coalesce_zero(v) == v and ((_eval_invalid_coalesce_zero(v) is None) == (v is None))
        for v in VALUE_DOMAIN
    )
    return {
        "schema_version": 1,
        "all_valid": all(results.values()) and indicator_3vl_valid and negative_control_rejected,
        "indicator_3vl_valid": indicator_3vl_valid,
        "negative_control_rejected": negative_control_rejected,
        "transforms": results,
    }


def rewrite_value_expression(expr_sql: str, transform_name: str = "") -> tuple[str, str]:
    """Return (transform_name, rewritten_sql) preserving exact numeric/NULL value semantics."""
    if not isinstance(expr_sql, str) or not expr_sql.strip():
        raise ValueError("expr_sql must be non-empty")
    if not transform_name:
        step1 = VALUE_TRANSFORMS[0][1].format(x=expr_sql)  # add_zero
        step2 = VALUE_TRANSFORMS[1][1].format(x=step1)     # mul_one
        step3 = VALUE_TRANSFORMS[3][1].format(x=step2)     # case_null_guard
        return "composed_value_semantics", step3
    for name, template, _fn in VALUE_TRANSFORMS:
        if name == transform_name:
            return name, template.format(x=expr_sql)
    raise ValueError(f"unknown ValScope transform: {transform_name}")


def rewrite_value_predicate(predicate_sql: str) -> tuple[str, str]:
    """Lift a SQL 3VL predicate into exact integer value-domain comparison preserving NULL."""
    if not isinstance(predicate_sql, str) or not predicate_sql.strip():
        raise ValueError("predicate_sql must be non-empty")
    rewritten = (
        f"(((CASE WHEN ({predicate_sql}) THEN 1 WHEN NOT ({predicate_sql}) THEN 0 ELSE NULL END) + 0) = 1)"
    )
    return "value_indicator_3vl", rewritten


def rewrite_aggregate_expression(agg_func: str, column_sql: str) -> tuple[str, str]:
    """Return (transform_name, rewritten_aggregate_sql) preserving exact aggregate value semantics.

    COUNT(*) uses a constant non-NULL indicator expression so NULL rows remain counted.
    COUNT(col) uses type-agnostic NULL-preserving COALESCE/CASE so non-numeric columns work.
    SUM/MIN/MAX(col) apply composed exact numeric algebraic identity transforms (+0, *1, NULL guard).
    """
    fn = agg_func.lower()
    if fn not in ("count", "sum", "min", "max"):
        raise ValueError(f"unsupported aggregate function: {agg_func}")
    if column_sql == "*":
        if fn != "count":
            raise ValueError("star argument is valid only for COUNT")
        return "count_star_case_indicator", "COUNT(CASE WHEN TRUE THEN (1 + 0) ELSE NULL END)"
    if not isinstance(column_sql, str) or not column_sql.strip():
        raise ValueError("column_sql must be non-empty")
    if fn == "count":
        inner = VALUE_TRANSFORMS[2][1].format(x=column_sql)  # coalesce_self (type-agnostic)
        guarded = VALUE_TRANSFORMS[3][1].format(x=inner)     # case_null_guard
        return "count_col_null_guard", f"COUNT({guarded})"
    name, rewritten_col = rewrite_value_expression(column_sql)
    return f"{fn}_{name}", f"{fn.upper()}({rewritten_col})"


def check_value_invariance(baseline_value: Any, transformed_value: Any) -> dict[str, Any]:
    """Verify exact value invariance without floating-point coercion."""
    if baseline_value is None or transformed_value is None:
        equal = baseline_value is None and transformed_value is None
        return {
            "schema_version": 1,
            "equal": equal,
            "null_parity": equal,
            "reason": "exact_null_match" if equal else "null_asymmetry",
        }
    if isinstance(baseline_value, bool) or isinstance(transformed_value, bool):
        return {
            "schema_version": 1,
            "equal": False,
            "null_parity": True,
            "reason": "non_numeric_boolean",
        }
    if not isinstance(baseline_value, (int, Decimal)) or not isinstance(transformed_value, (int, Decimal)):
        return {
            "schema_version": 1,
            "equal": False,
            "null_parity": True,
            "reason": "non_exact_numeric_type",
        }
    b_dec = Decimal(baseline_value)
    t_dec = Decimal(transformed_value)
    if not b_dec.is_finite() or not t_dec.is_finite():
        return {
            "schema_version": 1,
            "equal": False,
            "null_parity": True,
            "reason": "non_finite_numeric",
        }
    equal = b_dec == t_dec
    return {
        "schema_version": 1,
        "equal": equal,
        "null_parity": True,
        "reason": "exact_value_match" if equal else "value_divergence",
    }
