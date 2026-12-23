"""Small offline reference operations for the authored provenance fixture corpus.

This is independently written executable arithmetic, not an extraction of the
Lean development or an SQL evaluator. Rows have exactly one text-or-NULL column.
The PostgreSQL bridge is characterized only by the companion synthetic tests.
Nothing here participates in normal verification or establishes query equivalence.
"""

from collections import Counter
from typing import Any


def bag(rows) -> Counter:
    """Count one-column text-or-NULL rows, without conflating duplicates or NULL."""
    counts = Counter()
    for row in rows:
        if (not isinstance(row, (list, tuple)) or len(row) != 1
                or (row[0] is not None and not isinstance(row[0], str))):
            raise ValueError('expected one-column text-or-NULL rows')
        counts[tuple(row)] += 1
    return counts


def distinct(rows) -> Counter:
    """One copy of every input row; NULLs form one duplicate group here."""
    return Counter({row: 1 for row in bag(rows)})


def except_bag(left, right, *, all_rows: bool = False) -> Counter:
    """EXCEPT uses presence; EXCEPT ALL subtracts counts, saturating at zero."""
    lhs, rhs = bag(left), bag(right)
    if all_rows:
        return lhs - rhs
    return Counter({row: 1 for row in lhs if row not in rhs})


def select_equal(rows, literal) -> Counter:
    """A text SQL equality filter keeps TRUE only; equality with NULL is UNKNOWN."""
    if literal is not None and not isinstance(literal, str):
        raise ValueError('expected a text-or-NULL literal')
    return Counter({row: count for row, count in bag(rows).items()
                    if literal is not None and row[0] is not None and row[0] == literal})


def select_null(rows) -> Counter:
    """IS NULL keeps NULL rows, including their original multiplicities."""
    return Counter({row: count for row, count in bag(rows).items() if row[0] is None})


def dedup_diff_annotations(left, right) -> dict:
    """Nat annotations for only `(Dedup R1) Diff R2`, with base annotations 1.

    Each left dedup slot retains the sum of its base annotations, minus the
    matching right annotations using truncated subtraction. Values are annotation
    weights, NOT SQL output-row counts; zero-weight slots remain explicit. NULL,
    arbitrary annotations, nested expressions and general provenance are excluded.
    """
    lhs, rhs = bag(left), bag(right)
    if (None,) in lhs or (None,) in rhs:
        raise ValueError('the annotation example requires non-null text rows')
    return {row: max(count - rhs[row], 0) for row, count in lhs.items()}


WHY_NOT_REASONS: tuple[str, ...] = (
    'present',
    'absent_from_base',
    'filtered_out',
    'null_predicate_unknown',
    'eliminated_by_negation',
    'unmatched_join_key',
)
WHY_NOT_REPAIR_ACTIONS: tuple[str, ...] = (
    'none',
    'insert_base_row',
    'adjust_filter_predicate',
    'handle_null_3vl',
    'remove_negated_row',
    'insert_join_key',
)


def why_not_missing_row(
    expected_key: str | None,
    base_rows: list[tuple[str | None]] | tuple[tuple[str | None], ...],
    *,
    negated_rows: list[tuple[str | None]] | tuple[tuple[str | None], ...] | None = None,
    filter_value: str | None = None,
    join_keys: list[tuple[str | None]] | tuple[tuple[str | None], ...] | None = None,
) -> dict[str, Any]:
    """Why(-Not)-provenance witness for one expected row under filter, join and stratified negation (v0.63.0).

    Conceptually informed by "Why(-Not)-Provenance for Datalog with Negation"
    (KR 2026, doi:10.24963/kr.2026/19) and linear Datalog-to-SQL compilation
    (arXiv:2609.06301). Evaluates one-column text-or-NULL rows with SQL 3VL
    equality semantics (NULL = literal is UNKNOWN, never TRUE or FALSE) and
    stratified EXCEPT / NOT EXISTS negation. Emits closed-enum witness reasons,
    repair actions and counts only -- never echoes row values or literals.
    """
    if expected_key is not None and not isinstance(expected_key, str):
        raise ValueError('expected_key must be str or None')
    if filter_value is not None and not isinstance(filter_value, str):
        raise ValueError('filter_value must be str or None')

    base_bag = bag(base_rows)
    neg_bag = bag(negated_rows) if negated_rows is not None else Counter()
    join_bag = bag(join_keys) if join_keys is not None else None

    target = (expected_key,)
    base_mult = int(base_bag[target])
    neg_mult = int(neg_bag[target])
    join_mult = int(join_bag[target]) if join_bag is not None else None

    reasons: list[str] = []
    repairs: list[str] = []

    if base_mult == 0:
        reasons.append('absent_from_base')
        repairs.append('insert_base_row')

    if filter_value is not None:
        if expected_key is None:
            reasons.append('null_predicate_unknown')
            repairs.append('handle_null_3vl')
        elif expected_key != filter_value:
            reasons.append('filtered_out')
            repairs.append('adjust_filter_predicate')

    if join_bag is not None:
        if expected_key is None:
            if 'null_predicate_unknown' not in reasons:
                reasons.append('null_predicate_unknown')
                repairs.append('handle_null_3vl')
        elif join_mult == 0:
            reasons.append('unmatched_join_key')
            repairs.append('insert_join_key')

    if neg_mult > 0:
        reasons.append('eliminated_by_negation')
        repairs.append('remove_negated_row')

    if not reasons:
        return {
            'schema_version': 1,
            'status': 'present',
            'reasons': ['present'],
            'minimal_repair_actions': ['none'],
            'base_multiplicity': base_mult,
            'negated_multiplicity': neg_mult,
            'join_multiplicity': join_mult,
        }

    return {
        'schema_version': 1,
        'status': 'missing',
        'reasons': reasons,
        'minimal_repair_actions': repairs,
        'base_multiplicity': base_mult,
        'negated_multiplicity': neg_mult,
        'join_multiplicity': join_mult,
    }
