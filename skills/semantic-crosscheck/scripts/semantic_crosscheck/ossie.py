"""Apache Ossie (incubating) / Open Semantic Interchange (OSI) YAML export stage (v0.63.0).

Why: crosscheck.toml is the single source of truth for entities, hierarchies,
measures, shapes and ontology declarations, while semantic-layer consumers
increasingly exchange models in the Apache Ossie (incubating) / OSI YAML format
(https://github.com/apache/ossie, Apache-2.0). This standalone diagnostic stage
exports a deterministic OSI v0.1.1 YAML subset using the Python standard library
only -- datasets per entity, relationships from hierarchies/measures/referential
shapes, and metrics from measures -- with an independent readback audit and
explicit partial-preservation / loss disclosure.

Export rules (metadata only, never row values, filter values, or credentials):
  - ``version`` is pinned to ``"0.1.1"`` (Apache Ossie / OSI v0.1.1);
  - trusted SQL (``sql_violation`` predicates, gold SQL), filter values, OWL
    axioms and hierarchy closure semantics are never copied into the export and
    are explicitly inventoried under ``loss_disclosure``;
  - the export file is written atomically and never overwrites the config or
    managed stage outputs.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import textwrap
from pathlib import Path
from typing import Any

from . import constraints
from .result import EXIT_CONFIG, Result, StageError

OSSIE_SPEC_VERSION = "0.1.1"


def _dataset_fields(cfg, entity) -> list[dict[str, Any]]:
    cols = set(entity.key)
    measure_cols: set[str] = set()
    date_cols: set[str] = set()
    for m in cfg.measures.values():
        if m.entity == entity.name:
            cols.add(m.column)
            measure_cols.add(m.column)
            if m.by:
                cols.add(m.by)
            if m.date_column:
                cols.add(m.date_column)
                date_cols.add(m.date_column)
    for h in cfg.hierarchies.values():
        if h.edge == entity.name:
            cols.update((h.parent, h.child, h.quantity))
    for s in cfg.shapes:
        if s.target == entity.name and s.path:
            cols.add(s.path)
    if cfg.ontology.hierarchy and cfg.ontology.class_column:
        h = cfg.hierarchies.get(cfg.ontology.hierarchy)
        if h is not None and h.node == entity.name:
            cols.add(cfg.ontology.class_column)

    ordered = [*entity.key, *sorted(cols.difference(entity.key))]
    fields: list[dict[str, Any]] = []
    for col in ordered:
        role = (
            "primary_key" if col in entity.key
            else "time_dimension" if col in date_cols
            else "measure_column" if col in measure_cols
            else "dimension"
        )
        fields.append({
            "name": col,
            "expression": {"dialects": [{"dialect": "POSTGRESQL", "expression": col}]},
            "dimension": role != "measure_column",
            "role": role,
        })
    return fields


def _relationships(cfg) -> list[dict[str, Any]]:
    rels: list[dict[str, Any]] = []
    seen: set[str] = set()
    for h in sorted(cfg.hierarchies.values(), key=lambda item: item.name):
        node_key = cfg.entities[h.node].key
        for endpoint, col in (("parent", h.parent), ("child", h.child)):
            rel_name = f"hierarchy_{h.name}_{endpoint}"
            if rel_name in seen:
                continue
            seen.add(rel_name)
            rels.append({
                "name": rel_name,
                "from": h.edge,
                "to": h.node,
                "from_columns": [col],
                "to_columns": list(node_key),
                "kind": "hierarchy_edge",
            })
    for m in sorted(cfg.measures.values(), key=lambda item: item.name):
        target_node = m.node
        if not target_node and len(cfg.hierarchies) == 1:
            target_node = next(iter(cfg.hierarchies.values())).node
        if target_node and target_node in cfg.entities and m.entity != target_node and m.by:
            rel_name = f"measure_{m.name}_to_{target_node}"
            if rel_name not in seen:
                seen.add(rel_name)
                rels.append({
                    "name": rel_name,
                    "from": m.entity,
                    "to": target_node,
                    "from_columns": [m.by],
                    "to_columns": list(cfg.entities[target_node].key),
                    "kind": "measure_grain",
                })
    for s in sorted(cfg.shapes, key=lambda item: item.id):
        if s.class_ and s.path and s.class_ in cfg.entities:
            rel_name = f"shape_{s.id}_ref"
            if rel_name not in seen:
                seen.add(rel_name)
                rels.append({
                    "name": rel_name,
                    "from": s.target,
                    "to": s.class_,
                    "from_columns": [s.path],
                    "to_columns": list(cfg.entities[s.class_].key),
                    "kind": "shape_reference",
                })
    return rels


def _metric_entry(measure) -> dict[str, Any]:
    return {
        "name": measure.name,
        "dataset": measure.entity,
        "column": measure.column,
        "aggregation": measure.agg,
        "by": measure.by,
        "node": measure.node,
        "date_column": measure.date_column,
        "closure_join": measure.closure_join,
        "filter_columns": sorted(measure.filter),
        "normalized_filter_columns": sorted(measure.filter_normalized),
        "filter_values_omitted": bool(measure.filter or measure.filter_normalized),
    }


def _loss_disclosure(cfg) -> dict[str, Any]:
    partial_measures = sorted(
        m.name for m in cfg.measures.values() if m.filter or m.filter_normalized or m.closure_join
    )
    omitted_shapes = sorted(s.id for s in cfg.shapes)
    omitted_hierarchies = sorted(cfg.hierarchies)
    omitted_gold = sorted(g.id for g in cfg.gold)
    omitted_owl = sorted(d.name for d in cfg.ontology.defined)
    return {
        "partial_measures": partial_measures,
        "omitted_shapes": omitted_shapes,
        "omitted_hierarchy_closures": omitted_hierarchies,
        "omitted_gold_queries": omitted_gold,
        "omitted_owl_defined_classes": omitted_owl,
        "trusted_sql_omitted": True,
        "filter_values_omitted": bool(any(m.filter or m.filter_normalized for m in cfg.measures.values())),
    }


def _semantic_model(cfg) -> dict[str, Any]:
    datasets = [
        {
            "name": e.name,
            "source": e.table,
            "primary_key": list(e.key),
            "fields": _dataset_fields(cfg, e),
        }
        for e in cfg.entities.values()
    ]
    metrics = [_metric_entry(m) for m in sorted(cfg.measures.values(), key=lambda item: item.name)]
    return {
        "name": "semantic-crosscheck-export",
        "datasets": datasets,
        "relationships": _relationships(cfg),
        "metrics": metrics,
        "loss_disclosure": _loss_disclosure(cfg),
    }


def _header() -> str:
    from . import VERSION
    return (
        f'version: "{OSSIE_SPEC_VERSION}"\n'
        "spec: apache-ossie-osi\n"
        f'generator: "semantic-crosscheck {VERSION}"\n'
        'authoritative_source: "crosscheck.toml"\n'
        'limitations: "Metadata only. Filter values, trusted SQL, hierarchy closure arithmetic, '
        'SHACL rules and OWL axioms are omitted or partial."\n'
    )


def export_yaml(cfg) -> str:
    """Emit deterministic YAML 1.2 with a JSON flow mapping for ``semantic_model``.

    Preserves exact identifier types (including ``on``/``null``) and enables an
    independent pure-stdlib readback audit before publishing.
    """
    payload = json.dumps(_semantic_model(cfg), indent=2, ensure_ascii=False, allow_nan=False)
    return _header() + "semantic_model:\n" + textwrap.indent(payload, "  ") + "\n"


def _readback(text: str) -> dict[str, Any]:
    header, sep, payload = text.partition("\nsemantic_model:\n")
    if not sep or header + "\n" != _header():
        raise ValueError("invalid ossie export header")
    doc = constraints.decode_json(payload)
    if not isinstance(doc, dict) or set(doc) != {
        "name", "datasets", "relationships", "metrics", "loss_disclosure"
    }:
        raise ValueError("invalid ossie semantic_model shape")
    return doc


def audit_export(cfg, text: str) -> dict[str, Any]:
    """Independently read back the exported OSI YAML and verify structural fidelity + loss disclosure."""
    expected_loss = _loss_disclosure(cfg)
    expected_rels = _relationships(cfg)
    expected_datasets = {e.name: (e.table, list(e.key)) for e in cfg.entities.values()}
    expected_metrics = {m.name: _metric_entry(m) for m in cfg.measures.values()}

    datasets_ok = False
    rels_ok = False
    loss_ok = False
    seen_metrics: dict[str, Any] = {}
    unexpected_metrics = 0

    try:
        doc = _readback(text)
        raw_datasets = doc["datasets"]
        if isinstance(raw_datasets, list) and len(raw_datasets) == len(expected_datasets):
            got_ds = {}
            fields_ok = True
            for ds in raw_datasets:
                if not isinstance(ds, dict) or set(ds) != {"name", "source", "primary_key", "fields"}:
                    fields_ok = False
                    break
                name = ds["name"]
                if name in got_ds or name not in cfg.entities:
                    fields_ok = False
                    break
                got_ds[name] = (ds["source"], ds["primary_key"])
                if ds["fields"] != _dataset_fields(cfg, cfg.entities[name]):
                    fields_ok = False
                    break
            datasets_ok = fields_ok and got_ds == expected_datasets
        rels_ok = doc["relationships"] == expected_rels
        loss_ok = doc["loss_disclosure"] == expected_loss
        raw_metrics = doc["metrics"]
        if isinstance(raw_metrics, list):
            for item in raw_metrics:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    unexpected_metrics += 1
                    continue
                if type(item.get("filter_values_omitted")) is not bool:
                    unexpected_metrics += 1
                    continue
                mname = item["name"]
                if mname in seen_metrics or mname not in expected_metrics:
                    unexpected_metrics += 1
                else:
                    seen_metrics[mname] = item
        else:
            unexpected_metrics += 1
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        datasets_ok = False
        rels_ok = False
        loss_ok = False
        seen_metrics = {}
        unexpected_metrics = 1

    missing_or_changed = sorted(
        name for name, exp in expected_metrics.items() if seen_metrics.get(name) != exp
    )
    complete = datasets_ok and rels_ok and loss_ok and not missing_or_changed and unexpected_metrics == 0
    has_loss = bool(
        expected_loss["partial_measures"]
        or expected_loss["omitted_shapes"]
        or expected_loss["omitted_hierarchy_closures"]
        or expected_loss["omitted_gold_queries"]
        or expected_loss["omitted_owl_defined_classes"]
    )
    return {
        "complete": complete,
        "full_coverage": complete and not has_loss,
        "datasets": len(cfg.entities) if datasets_ok else 0,
        "declared_datasets": len(cfg.entities),
        "metrics": len(expected_metrics) - len(missing_or_changed),
        "declared_metrics": len(expected_metrics),
        "relationships": len(expected_rels) if rels_ok else 0,
        "partial_measures": expected_loss["partial_measures"],
        "omitted_shapes_count": len(expected_loss["omitted_shapes"]),
        "omitted_hierarchies_count": len(expected_loss["omitted_hierarchy_closures"]),
        "omitted_gold_count": len(expected_loss["omitted_gold_queries"]),
        "omitted_owl_count": len(expected_loss["omitted_owl_defined_classes"]),
        "missing_or_changed_metrics": missing_or_changed,
        "unexpected_declarations": unexpected_metrics,
        "schema_matches": datasets_ok and rels_ok and loss_ok,
    }


def prepare_run(args, out) -> None:
    export = getattr(args, "export", None)
    if not export:
        raise StageError("ossie: pass --export FILE", EXIT_CONFIG)
    if getattr(args, "config", None) is None:
        raise StageError("ossie: --config is required", EXIT_CONFIG)
    target = Path(export)
    output = Path(out)
    stage = output / "ossie"
    protected = (
        Path(args.config), output, stage, output / ".gitignore",
        stage / "result.json", stage / "result.json.part",
    )
    for other in protected:
        if target.resolve() == other.resolve() or (target.exists() and other.exists() and target.samefile(other)):
            raise StageError("ossie: --export conflicts with the config or a managed output", EXIT_CONFIG)


def run(cfg, args, out) -> Result:
    if cfg is None:
        raise StageError("ossie: --config is required", EXIT_CONFIG)
    prepare_run(args, out)
    res = Result("ossie")
    text = export_yaml(cfg)
    audited = audit_export(cfg, text)
    strict = bool(getattr(args, "require_full_coverage", False))
    res.inputs = {"ossie": {"spec_version": OSSIE_SPEC_VERSION, "require_full_coverage": strict}}

    if audited["complete"]:
        target = Path(args.export)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".sxc-ossie-", delete=False) as f:
                tmp = Path(f.name)
                f.write(text.encode("utf-8"))
            os.replace(tmp, target)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        res.inputs["ossie"]["export_sha256"] = digest
        res.add(
            "ossie:export", "pass", "",
            spec_version=OSSIE_SPEC_VERSION,
            datasets=audited["declared_datasets"],
            metrics=audited["declared_metrics"],
            relationships=audited["relationships"],
            export_sha256=digest,
        )
    else:
        res.add("ossie:export", "fail", "", reason="projection_mismatch")

    covered = audited["full_coverage" if strict else "complete"]
    res.add("ossie:coverage", "pass" if covered else "fail", "", require_full_coverage=strict, **audited)

    if not audited["complete"]:
        res.next_safe_action = "review missing or changed dataset/metric declarations before replacing the OSI export"
    elif not covered:
        res.next_safe_action = (
            "review partial measures and omitted shapes/hierarchies/OWL/gold declarations against crosscheck.toml"
        )
    res.not_proven = [
        "The Apache Ossie (OSI) export is a derived metadata view. crosscheck.toml stays authoritative.",
        "Filter values, trusted SQL, hierarchy closure arithmetic, SHACL rules and OWL axioms are never exported.",
        "No external OSI converter or database engine was executed; export validity is structural readback only.",
    ]
    return res
