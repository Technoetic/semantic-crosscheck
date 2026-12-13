"""Equivalent Expression Transformation (EET) SQL predicate oracle (3-valued logic safe).

Conceptually informed by Zu-Ming Jiang and Zhendong Su, "Detecting Logic Bugs in
Database Engines via Equivalent Expression Transformation" (USENIX OSDI 2024).
Original Python standard library implementation; zero code from any third-party
GPL/external repository is copied or bundled.

Every rewrite rule preserves SQL three-valued logic (TRUE / FALSE / UNKNOWN)
exactly: verified exhaustively in Python over {True, False, None} so NULL never
collapses into FALSE or TRUE.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

# SQL three-valued logic primitives over Python {True, False, None}.
THREE_VALUED_DOMAIN: tuple[bool | None, ...] = (True, False, None)


def sql_not(v: bool | None) -> bool | None:
    return None if v is None else (not v)


def sql_and(a: bool | None, b: bool | None) -> bool | None:
    if a is False or b is False:
        return False
    if a is True and b is True:
        return True
    return None


def sql_or(a: bool | None, b: bool | None) -> bool | None:
    if a is True or b is True:
        return True
    if a is False and b is False:
        return False
    return None


def _eval_and_true(p: bool | None) -> bool | None:
    return sql_and(p, True)


def _eval_or_false(p: bool | None) -> bool | None:
    return sql_or(p, False)


def _eval_case_true(p: bool | None) -> bool | None:
    return p


def _eval_coalesce_self(p: bool | None) -> bool | None:
    return p if p is not None else p


def _eval_and_tautology_3vl(p: bool | None) -> bool | None:
    taut = sql_or(p is not None, p is None)
    return sql_and(p, taut)


def _eval_double_not(p: bool | None) -> bool | None:
    return sql_not(sql_not(p))


def _eval_invalid_2vl_coalesce_false(p: bool | None) -> bool | None:
    """Negative control: COALESCE(p, FALSE) collapses SQL UNKNOWN (None) into FALSE."""
    return False if p is None else p


TRANSFORMS: tuple[tuple[str, str, Callable[[bool | None], bool | None]], ...] = (
    ("and_true", "(({p}) AND TRUE)", _eval_and_true),
    ("or_false", "(({p}) OR FALSE)", _eval_or_false),
    ("case_true", "(CASE WHEN TRUE THEN ({p}) ELSE NULL END)", _eval_case_true),
    ("coalesce_self", "(COALESCE(({p}), ({p})))", _eval_coalesce_self),
    ("and_tautology_3vl", "(({p}) AND ((({p}) IS NOT NULL) OR (({p}) IS NULL)))", _eval_and_tautology_3vl),
    ("double_not", "(NOT (NOT ({p})))", _eval_double_not),
)

TRANSFORM_NAMES: tuple[str, ...] = tuple(name for name, _tpl, _fn in TRANSFORMS)


def verify_3vl_equivalence() -> dict[str, Any]:
    """Exhaustively verify all registered EET transforms preserve SQL 3VL (TRUE/FALSE/UNKNOWN)."""
    results: dict[str, bool] = {}
    for name, _tpl, evaluator in TRANSFORMS:
        results[name] = all(evaluator(v) is v for v in THREE_VALUED_DOMAIN)
    # Negative control: verify an invalid 2VL rewrite fails 3VL equivalence on NULL.
    negative_control_rejected = not all(_eval_invalid_2vl_coalesce_false(v) is v for v in THREE_VALUED_DOMAIN)
    return {
        "schema_version": 1,
        "all_valid": all(results.values()) and negative_control_rejected,
        "negative_control_rejected": negative_control_rejected,
        "transforms": results,
    }


def rewrite_predicate(predicate_sql: str, transform_name: str = "") -> tuple[str, str]:
    """Return (transform_name, rewritten_sql) for one registered 3VL-safe EET rule.

    When transform_name is empty, composes a deterministic chain of two distinct
    3VL-safe rewrites (and_tautology_3vl around case_true) so a single SQL run
    exercises nested boolean/CASE/IS-NULL expression simplification simultaneously.
    """
    if not isinstance(predicate_sql, str) or not predicate_sql.strip():
        raise ValueError("predicate_sql must be non-empty")
    if not transform_name:
        inner = TRANSFORMS[2][1].format(p=predicate_sql)  # case_true
        outer = TRANSFORMS[4][1].format(p=inner)          # and_tautology_3vl
        return "composed_3vl", outer
    for name, template, _fn in TRANSFORMS:
        if name == transform_name:
            return name, template.format(p=predicate_sql)
    raise ValueError(f"unknown EET transform: {transform_name}")


def select_transform(case_index: int) -> str:
    """Deterministically pick a registered 3VL-safe EET transform for a case index."""
    return TRANSFORM_NAMES[case_index % len(TRANSFORM_NAMES)]
