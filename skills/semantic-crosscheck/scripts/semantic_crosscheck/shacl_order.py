"""SHACL validation ordering, after Trav-SHACL (v0.48.0).

Why: pySHACL validates a whole data graph at once, so the order in which
shapes are checked does not change its answer — but it changes how much work
is wasted when a run fails part-way, and how much a human reads before the
first failure. Trav-SHACL (https://github.com/SDM-TIB/Trav-SHACL, WWW 2021)
shows the same idea at the engine level: plan the traversal order of the
shape schema, evaluate the most selective shapes first, and rewrite the
queries so intermediate results stay small, reporting up to 28.93x faster
validation on their benchmarks.

Trav-SHACL is GPL-3.0, so no Trav-SHACL code is copied or integrated here:
only the idea is borrowed, reimplemented from the paper's description.
What this module does, in SXC's own terms:

  - ``order_groups``: the value groups shacl_check.groups produces are
    validated cheapest-first (fewest exported rows first). A group whose
    validation fails therefore fails after the cheap groups have already
    answered, instead of after the expensive ones, and a run that hits the
    row cap has the cheap answers in hand. The grouping itself is unchanged;
    only the validation order changes, and the per-shape results are keyed
    by shape id, so the order never changes an answer.
  - ``estimate_cost``: the cost model a group order is built on — the rows
    the group exports (the same count shacl_check.count_rows computes) —
    plus the number of shapes in the group as a tie-breaker. The model is
    deliberately the same count the row cap already uses, so no new
    statistics are collected and no estimate can contradict the cap.

The module is pure: it takes group names, row counts and shape counts and
returns an order. shacl_check.run applies it; nothing else needs to know.
The shacl_check import is lazy (inside validation_order) so this module
never creates an import cycle with shacl_check.
"""

def estimate_cost(rows: int, shape_count: int) -> tuple[int, int]:
    """The cost of validating one value group: (exported rows, shape count).
    Rows dominate — exporting and validating rows is the work — and the shape
    count breaks ties deterministically."""
    return (rows, shape_count)


def order_groups(grouped, rows: dict) -> list:
    """``grouped`` (the [(name, shapes)] of shacl_check.groups) in validation
    order: cheapest group first. ``rows`` maps each group name to its exported
    row count (the counts shacl_check._limited_fetch computes). Groups with
    no row count are treated as costless and come first, so a missing count
    can never push a group behind an expensive one by accident."""
    return sorted(grouped, key=lambda item: estimate_cost(rows.get(item[0], 0), len(item[1])))


def validation_order(cfg, planned) -> list[str]:
    """The value-group labels of ``planned`` shapes in validation order, when
    row counts are unknown: every group costs the same, so the order is the
    configuration order shacl_check.groups already produces. This is the
    degenerate case of order_groups, kept so callers can ask for an order
    before any row is counted."""
    from . import shacl_check
    return [name for name, _members in shacl_check.groups(planned)]
