"""Offline SHACL static satisfiability, subsumption and update-impact preflight (v0.55.0).

Conceptually informed by:
  - Paolo Pareti et al., "SHACL2FOL: Satisfiability and Containment for SHACL"
    (arXiv:2406.08018, Apache-2.0);
  - "SHACL Validation under Graph Updates" (arXiv:2508.00137, 2025).

Original pure-stdlib implementation requiring neither rdflib nor an external
theorem prover. Analyzes configured `[[shapes]]` entries offline before any
database or validator execution:
  1. Single-shape and cross-shape numeric bound satisfiability (`min_inclusive`,
     `min_exclusive`, `max_inclusive`) using exact `Decimal` arithmetic.
  2. Redundant/subsumed numeric bounds across shapes targeting the same
     `(entity, column)`.
  3. Contradictory property-pair inequality cycles (`shapes.pair_form`).
  4. Exact duplicate shape declarations on the same `(entity, column)`.
  5. Update-regression impact analysis (`affected_shapes_for_update`) returning
     the minimal set of shape IDs whose evaluation can change when specific
     columns of an entity are modified.

Never emits row values, raw SQL text or filesystem paths: only shape IDs,
counts, booleans and closed-enum labels.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from . import shapes

SCHEMA_VERSION = 1


def _bound_interval(cfg, shape) -> tuple[tuple[Decimal, bool] | None, tuple[Decimal, bool] | None]:
    """Return ((lower_val, lower_inclusive) | None, (upper_val, upper_inclusive) | None)."""
    lower: tuple[Decimal, bool] | None = None
    upper: tuple[Decimal, bool] | None = None
    for op, _prop, num in shapes.bounds(cfg, shape):
        val = Decimal(num)
        if op == ">":
            if lower is None or val > lower[0] or (val == lower[0] and lower[1]):
                lower = (val, False)
        elif op == ">=":
            if lower is None or val > lower[0]:
                lower = (val, True)
        elif op == "<=":
            if upper is None or val < upper[0]:
                upper = (val, True)
    return lower, upper


def _interval_unsatisfiable(
    lower: tuple[Decimal, bool] | None,
    upper: tuple[Decimal, bool] | None,
) -> bool:
    if lower is None or upper is None:
        return False
    low_val, low_inc = lower
    high_val, high_inc = upper
    if low_val > high_val:
        return True
    if low_val == high_val and not (low_inc and high_inc):
        return True
    return False


def _tighter_lower(
    first: tuple[Decimal, bool] | None,
    second: tuple[Decimal, bool] | None,
) -> tuple[Decimal, bool] | None:
    if first is None:
        return second
    if second is None:
        return first
    if second[0] > first[0] or (second[0] == first[0] and first[1] and not second[1]):
        return second
    return first


def _tighter_upper(
    first: tuple[Decimal, bool] | None,
    second: tuple[Decimal, bool] | None,
) -> tuple[Decimal, bool] | None:
    if first is None:
        return second
    if second is None:
        return first
    if second[0] < first[0] or (second[0] == first[0] and first[1] and not second[1]):
        return second
    return first


def _pair_valid_edge(form: tuple[str, str, str]) -> tuple[str, str, bool]:
    """Convert violation predicate `t.a <op> t.b` into valid-row edge `(u, v, strict)` meaning `u < v` or `u <= v`."""
    a, op, b = form
    if op == ">":
        return a, b, False   # violation a > b  => valid a <= b
    if op == ">=":
        return a, b, True    # violation a >= b => valid a < b
    if op == "<":
        return b, a, False   # violation a < b  => valid b <= a
    return b, a, True        # violation a <= b => valid b < a


def _detect_strict_inequality_cycles(edges: list[tuple[str, str, bool, str]]) -> list[dict[str, Any]]:
    """Detect cycles containing >=1 strict `<` edge in O(V * E) via Bellman-Ford.

    Assigns weight -1 to strict `<` edges and 0 to `<=` edges: a cycle with at
    least one strict edge has strictly negative total weight, so a single
    Bellman-Ford relaxation pass over a super-source detects every unsatisfiable
    strongly connected cycle deterministically in polynomial time.
    """
    if not edges:
        return []
    nodes = sorted({u for u, _v, _s, _sid in edges} | {v for _u, v, _s, _sid in edges})
    dist: dict[str, int] = dict.fromkeys(nodes, 0)
    pred: dict[str, tuple[str, str] | None] = dict.fromkeys(nodes, None)

    for _ in range(len(nodes) - 1):
        changed = False
        for u, v, strict, sid in edges:
            w = -1 if strict else 0
            if dist[u] + w < dist[v]:
                dist[v] = dist[u] + w
                pred[v] = (u, sid)
                changed = True
        if not changed:
            return []

    found: list[dict[str, Any]] = []
    seen_cycles: set[tuple[str, ...]] = set()
    for u, v, strict, sid in edges:
        w = -1 if strict else 0
        if dist[u] + w >= dist[v]:
            continue
        # Walk back |V| steps on a copy including the relaxing edge to land strictly on a negative cycle.
        local_pred = dict(pred)
        local_pred[v] = (u, sid)
        cur = v
        for _ in range(len(nodes)):
            step = local_pred.get(cur)
            if step is None:
                break
            cur = step[0]
        cycle_shapes: set[str] = set()
        start = cur
        walker = start
        for _ in range(len(nodes) + 1):
            step = local_pred.get(walker)
            if step is None:
                break
            prev_node, edge_sid = step
            cycle_shapes.add(edge_sid)
            walker = prev_node
            if walker == start:
                break
        if not cycle_shapes:
            cycle_shapes.add(sid)
        canon_key = tuple(sorted(cycle_shapes))
        if canon_key not in seen_cycles:
            seen_cycles.add(canon_key)
            found.append({
                "kind": "pair_inequality_cycle",
                "shape_ids": list(canon_key),
            })
    return found


def analyze_shapes(cfg) -> dict[str, Any]:
    """Run pure-stdlib static satisfiability, subsumption and conflict analysis on `cfg.shapes`."""
    all_shapes = list(getattr(cfg, "shapes", ()) or ())
    unsatisfiable: list[dict[str, Any]] = []
    subsumed: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    pair_cycles: list[dict[str, Any]] = []

    by_target_path: dict[tuple[str, str], list[tuple[Any, tuple[Decimal, bool] | None, tuple[Decimal, bool] | None]]] = {}
    pair_edges_by_target: dict[str, list[tuple[str, str, bool, str]]] = {}

    for shape in all_shapes:
        if shapes.has_bounds(shape):
            low, high = _bound_interval(cfg, shape)
            if _interval_unsatisfiable(low, high):
                unsatisfiable.append({
                    "kind": "single_shape_unsatisfiable_bounds",
                    "shape_ids": [shape.id],
                })
            if shape.path:
                by_target_path.setdefault((shape.target, shape.path), []).append((shape, low, high))

        form = shapes.pair_form(shape)
        if form is not None and getattr(shape, "severity", "violation") != "warning":
            u, v, strict = _pair_valid_edge(form)
            pair_edges_by_target.setdefault(shape.target, []).append((u, v, strict, shape.id))

    # Cross-shape bound satisfiability, duplicate detection and bound subsumption per (target, path)
    for (_target, _path), group in sorted(by_target_path.items()):
        if len(group) < 2:
            continue
        # Cross-shape satisfiability across violation-severity shapes
        strict_group = [(s, lo, hi) for s, lo, hi in group if getattr(s, "severity", "violation") != "warning"]
        combined_low: tuple[Decimal, bool] | None = None
        combined_high: tuple[Decimal, bool] | None = None
        low_owner = ""
        high_owner = ""
        for s, lo, hi in strict_group:
            next_low = _tighter_lower(combined_low, lo)
            if next_low != combined_low:
                combined_low = next_low
                low_owner = s.id
            next_high = _tighter_upper(combined_high, hi)
            if next_high != combined_high:
                combined_high = next_high
                high_owner = s.id
        if (low_owner and high_owner and low_owner != high_owner
                and _interval_unsatisfiable(combined_low, combined_high)):
            unsatisfiable.append({
                "kind": "cross_shape_unsatisfiable_bounds",
                "shape_ids": sorted([low_owner, high_owner]),
            })

        # Pairwise duplicate and subsumption detection (matching severity, class, and sql_violation only)
        for i in range(len(group)):
            s1, lo1, hi1 = group[i]
            sev1 = getattr(s1, "severity", "violation")
            sql1 = (s1.sql_violation or "").strip()
            for j in range(i + 1, len(group)):
                s2, lo2, hi2 = group[j]
                sev2 = getattr(s2, "severity", "violation")
                sql2 = (s2.sql_violation or "").strip()
                if sev1 != sev2 or sql1 != sql2 or (s1.class_ or "") != (s2.class_ or ""):
                    continue
                if lo1 == lo2 and hi1 == hi2:
                    duplicates.append({
                        "kind": "duplicate_shape_bounds",
                        "shape_ids": sorted([s1.id, s2.id]),
                    })
                    continue
                if sql1:
                    continue
                # Check if s1 strictly subsumes s2 (every value satisfying s1 satisfies s2)
                s1_tighter_low = lo2 is None or (lo1 is not None and _tighter_lower(lo1, lo2) == lo1)
                s1_tighter_high = hi2 is None or (hi1 is not None and _tighter_upper(hi1, hi2) == hi1)
                s2_tighter_low = lo1 is None or (lo2 is not None and _tighter_lower(lo1, lo2) == lo2)
                s2_tighter_high = hi1 is None or (hi2 is not None and _tighter_upper(hi1, hi2) == hi2)
                if s1_tighter_low and s1_tighter_high:
                    subsumed.append({
                        "kind": "subsumed_shape_bounds",
                        "tighter_shape_id": s1.id,
                        "weaker_shape_id": s2.id,
                    })
                elif s2_tighter_low and s2_tighter_high:
                    subsumed.append({
                        "kind": "subsumed_shape_bounds",
                        "tighter_shape_id": s2.id,
                        "weaker_shape_id": s1.id,
                    })

    for _target, edges in sorted(pair_edges_by_target.items()):
        pair_cycles.extend(_detect_strict_inequality_cycles(edges))

    passed = not unsatisfiable and not pair_cycles
    return {
        "schema_version": SCHEMA_VERSION,
        "passed": passed,
        "shapes_analyzed": len(all_shapes),
        "unsatisfiable_count": len(unsatisfiable),
        "pair_cycle_count": len(pair_cycles),
        "subsumed_count": len(subsumed),
        "duplicate_count": len(duplicates),
        "unsatisfiable": unsatisfiable,
        "pair_cycles": pair_cycles,
        "subsumed": subsumed,
        "duplicates": duplicates,
    }


def affected_shapes_for_update(cfg, entity: str, columns: Iterable[str]) -> dict[str, Any]:
    """Compute incremental SHACL re-validation scope for a column update (arXiv:2508.00137).

    Returns shape IDs whose validation outcome can depend on modifying `columns`
    of `entity` (direct path match, property-pair column match, referenced
    `class_` key modification, or opaque `sql_violation` on the same entity).
    Never echoes column names or raw SQL.
    """
    all_shapes = list(getattr(cfg, "shapes", ()) or ())
    col_set = {c.strip() for c in columns if isinstance(c, str) and c.strip()}
    ent_obj = cfg.entities.get(entity) if hasattr(cfg, "entities") and isinstance(cfg.entities, dict) else None
    ent_keys = set(getattr(ent_obj, "key", ()) or ()) if ent_obj is not None else set()
    key_modified = bool(col_set & ent_keys) or not col_set

    affected: list[str] = []
    unaffected: list[str] = []
    conservative_sql: list[str] = []

    for shape in all_shapes:
        hit = False
        if shape.target == entity:
            if not col_set:
                hit = True
            elif shape.path and shape.path in col_set:
                hit = True
            else:
                form = shapes.pair_form(shape)
                if form is not None:
                    if form[0] in col_set or form[2] in col_set:
                        hit = True
                elif shape.sql_violation:
                    # Opaque custom SQL predicate on the updated entity: conservatively affected.
                    hit = True
                    conservative_sql.append(shape.id)
        if not hit and shape.class_ == entity and key_modified:
            # Referential sh:class depends on the referenced entity's key column set.
            hit = True

        if hit:
            affected.append(shape.id)
        else:
            unaffected.append(shape.id)

    total = len(all_shapes)
    ratio = round(len(affected) / total, 6) if total > 0 else 0.0
    return {
        "schema_version": SCHEMA_VERSION,
        "total_shapes": total,
        "affected_count": len(affected),
        "unaffected_count": len(unaffected),
        "conservative_sql_count": len(conservative_sql),
        "impact_ratio": ratio,
        "affected_shape_ids": sorted(affected),
        "unaffected_shape_ids": sorted(unaffected),
    }


ONTOLOGY_SHACL_HAZARD_KINDS: tuple[str, ...] = (
    "owa_cwa_negation_hazard",
    "inferred_class_target_drift",
    "closure_materialization_dependency",
)


def analyze_ontology_shacl_hazards(cfg) -> dict[str, Any]:
    """Offline OWL x SHACL OWA-vs-CWA interaction hazard audit (v0.63.0).

    Conceptually informed by Oudshoorn, Ortiz & Simkus, "SHACL Validation in the
    Presence of Ontologies" (Artificial Intelligence Vol. 352, 2026-01,
    arXiv:2507.12286): flags configured shapes whose closed-world SHACL validation
    outcome can diverge between the raw asserted graph and an OWL-inferred graph:
      1. ``owa_cwa_negation_hazard``: a SHACL referential/custom shape targets the
         ontology node entity when OWL ``no_children`` / negative axioms apply
         (open-world absence vs closed-world violation flip).
      2. ``inferred_class_target_drift``: a shape targets the ontology node entity
         when OWL ``defined`` classes exist (inferred typings can expand targets;
         recommends cross-checking with ``reason --shacl-gold``).
      3. ``closure_materialization_dependency``: a shape targets the ontology node
         or edge entity while ``contains_class`` defined classes depend on
         transitive hierarchy closure materialization.

    Metadata only: shape IDs, counts and closed-enum hazard kinds (never SQL or paths).
    """
    ontology = getattr(cfg, "ontology", None)
    hierarchies = getattr(cfg, "hierarchies", None) or {}
    all_shapes = list(getattr(cfg, "shapes", ()) or ())
    by_kind: dict[str, int] = dict.fromkeys(ONTOLOGY_SHACL_HAZARD_KINDS, 0)
    hazards: list[dict[str, str]] = []

    if ontology is None or not getattr(ontology, "hierarchy", ""):
        return {
            "schema_version": SCHEMA_VERSION,
            "ontology_configured": False,
            "hazard_count": 0,
            "has_hazards": False,
            "by_kind": by_kind,
            "hazards": hazards,
        }

    hier = hierarchies.get(ontology.hierarchy) if isinstance(hierarchies, dict) else None
    node_entity = getattr(hier, "node", "") if hier is not None else ""
    edge_entity = getattr(hier, "edge", "") if hier is not None else ""
    defined_list = list(getattr(ontology, "defined", ()) or ())
    no_children_list = list(getattr(ontology, "no_children", ()) or ())
    has_contains_class = any(getattr(d, "kind", "") == "contains_class" for d in defined_list)

    for shape in sorted(all_shapes, key=lambda s: s.id):
        targets_node = bool(node_entity) and (shape.target == node_entity or shape.class_ == node_entity)
        targets_edge = bool(edge_entity) and shape.target == edge_entity

        if no_children_list and (targets_node or targets_edge) and (shape.class_ or shape.sql_violation):
            by_kind["owa_cwa_negation_hazard"] += 1
            hazards.append({"kind": "owa_cwa_negation_hazard", "shape_id": shape.id})

        if defined_list and targets_node:
            by_kind["inferred_class_target_drift"] += 1
            hazards.append({"kind": "inferred_class_target_drift", "shape_id": shape.id})

        if has_contains_class and (targets_node or targets_edge):
            by_kind["closure_materialization_dependency"] += 1
            hazards.append({"kind": "closure_materialization_dependency", "shape_id": shape.id})

    total = len(hazards)
    return {
        "schema_version": SCHEMA_VERSION,
        "ontology_configured": True,
        "hazard_count": total,
        "has_hazards": total > 0,
        "by_kind": by_kind,
        "hazards": hazards[:100],
    }
