"""Astrea-style SHACL generation from the ontology (v0.50.0).

Why: the SHACL generator (shapes.py) only covers what [[shapes]] entries
say — sh:class, numeric bounds and pair comparisons — while the ontology
the same configuration generates already states constraints the shapes
never express: defined classes are existential restrictions, and
ontology.no_children is a complement. Astrea (Cimmino et al., ESWC 2020,
https://github.com/oeg-upm/astrea, Apache-2.0) generates SHACL shapes
from OWL ontologies through a mapping of ontology constraints to SHACL
constraints. This module borrows that mapping *idea* and reimplements it
for the constructs owl.build generates; no Astrea code is used, and the
Astrea-KG mapping dataset (CC BY-NC-SA 4.0) is never copied — the five
mappings below are written from the OWL 2 and SHACL specifications, not
from the dataset:

  ============  =================================  ========================
  OWL construct (owl.build)                       SHACL constraint
  ============  =================================  ========================
  ``C SubClassOf not (edge some Thing)``          ``sh:maxCount 0`` on the
  (ontology.no_children)                          edge property
  ``D EquivalentTo (node and edge some Thing)``   ``sh:minCount 1`` on the
  (defined kind has_child)                        edge property
  ``D EquivalentTo (node and Inverse(edge)        ``sh:minCount 1`` on
  some Thing)`` (defined kind has_parent)         ``sh:inversePath`` of edge
  ``D EquivalentTo (node and closure some C)``    ``sh:minCount 1`` and
  (defined kind contains_class)                   ``sh:class C`` on the
                                                  closure property
  ``D EquivalentTo (C and edge some Thing)``      ``sh:minCount 1`` on the
  (defined kind class_with_child)                 edge property, target C
  ``D EquivalentTo (C and Inverse(edge)           ``sh:minCount 1`` on
  some Thing)`` (defined kind class_used_as_part) ``sh:inversePath``, target C
  ============  =================================  ========================

``generate_shapes(cfg)`` is pure: it reads the configuration and returns
Turtle text plus one description per derived shape (its id, the OWL
axiom it comes from and its configuration reference). It never reads the
database and never runs a validator, so it is safe to call from doctor
and report. The reason stage validates the derived shapes with pySHACL
against the ontology data graph (rdf_ontology.data_graph) and compares
the focus keys with the SQL definitions (owl.defined_sql / the edge
table), exactly the way v5:defined compares HermiT with SQL:
``expected_violations`` computes the violating keys from the graph
itself, so the comparison never trusts the shapes to define their own
expected answer.
"""

import re

from . import naming, rdf_ontology, shapes

_ID_BAD = re.compile(r"[^A-Za-z0-9_.\-]")
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


def _safe(value: str) -> str:
    """A shape-id fragment: anything outside [A-Za-z0-9_.-] becomes '_'.
    Two different names can sanitise to one id; generate_shapes keeps
    the first and drops the later duplicate instead of emitting two
    shapes with one id."""
    return _ID_BAD.sub("_", value)


def _shape_iri(cfg, shape_id: str) -> str:
    base = cfg.ontology.iri or naming.DEFAULT_IRI
    return base + "astrea-shape/" + shape_id


def _property_iri(cfg, shape_id: str) -> str:
    return _shape_iri(cfg, shape_id) + "/property"


def _node_shape(cfg, shape_id: str, target_iri: str, prop_lines: list[str]) -> str:
    lines = [
        shapes.turtle_iri(_shape_iri(cfg, shape_id)),
        "    a sh:NodeShape ;",
        f"    sh:targetClass {shapes.turtle_iri(target_iri)} ;",
        f"    sh:property {shapes.turtle_iri(_property_iri(cfg, shape_id))} ;",
        "    sh:severity sh:Violation .",
        "",
        shapes.turtle_iri(_property_iri(cfg, shape_id)),
        "    a sh:PropertyShape ;",
    ]
    lines += [f"    {line} ;" for line in prop_lines]
    lines.append("    sh:severity sh:Violation .")
    return "\n".join(lines)


def _edge_path(cfg) -> str:
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    base = cfg.ontology.iri or naming.DEFAULT_IRI
    return shapes.turtle_iri(base + naming.owl_edge_property(h.name))


def _closure_path(cfg) -> str:
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    base = cfg.ontology.iri or naming.DEFAULT_IRI
    return shapes.turtle_iri(base + naming.owl_closure_property(h.name))


def _inverse_edge_path(cfg) -> str:
    return f"[ sh:inversePath {_edge_path(cfg)} ]"


def generate_shapes(cfg) -> tuple[str, list[dict]]:
    """(Turtle text, [descriptions]) of the shapes the ontology implies.

    Each description is {"id", "kind", "target", "source", "ref"}: the
    shape id (``astrea-<kind>-<name>``), the Astrea mapping kind, the
    target class IRI, the OWL axiom in words, and the configuration
    reference (``ontology.defined[j]`` / ``ontology.no_children[j]``).
    A configuration with no defined classes and no no_children values
    yields no shapes and an empty Turtle body.
    """
    if not cfg.ontology.hierarchy:
        return "", []
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    base = cfg.ontology.iri or naming.DEFAULT_IRI
    node_iri = base + h.node
    blocks, described, seen = [], [], set()

    def emit(shape_id, kind, target_iri, source, ref, prop_lines):
        if shape_id in seen:
            return
        seen.add(shape_id)
        blocks.append(_node_shape(cfg, shape_id, target_iri, prop_lines))
        described.append({"id": shape_id, "kind": kind, "target": target_iri,
                          "source": source, "ref": ref})

    for j, value in enumerate(cfg.ontology.no_children):
        cls = cfg.ontology.classes.get(value)
        if cls is None:
            continue
        target = base + cls
        emit(f"astrea-no-children-{_safe(value)}", "no_children", target,
             f"{cls} SubClassOf not (edge some Thing)", f"ontology.no_children[{j}]",
             [f"sh:path {_edge_path(cfg)}", "sh:maxCount 0"])
    for j, d in enumerate(cfg.ontology.defined):
        ref = f"ontology.defined[{j}]"
        if d.kind == "has_child":
            emit(f"astrea-has-child-{_safe(d.name)}", "has_child", base + d.name,
                 f"{d.name} EquivalentTo (node and edge some Thing)", ref,
                 [f"sh:path {_edge_path(cfg)}", "sh:minCount 1"])
        elif d.kind == "has_parent":
            emit(f"astrea-has-parent-{_safe(d.name)}", "has_parent", base + d.name,
                 f"{d.name} EquivalentTo (node and Inverse(edge) some Thing)", ref,
                 [f"sh:path {_inverse_edge_path(cfg)}", "sh:minCount 1"])
        elif d.kind == "contains_class":
            cls = cfg.ontology.classes.get(d.cls)
            if cls is None:
                continue
            emit(f"astrea-contains-class-{_safe(d.name)}", "contains_class", base + d.name,
                 f"{d.name} EquivalentTo (node and closure some {cls})", ref,
                 [f"sh:path {_closure_path(cfg)}", "sh:minCount 1",
                  f"sh:class {shapes.turtle_iri(base + cls)}"])
        elif d.kind == "class_with_child":
            cls = cfg.ontology.classes.get(d.cls)
            if cls is None:
                continue
            emit(f"astrea-class-with-child-{_safe(d.name)}", "class_with_child", base + cls,
                 f"{d.name} EquivalentTo ({cls} and edge some Thing)", ref,
                 [f"sh:path {_edge_path(cfg)}", "sh:minCount 1"])
        elif d.kind == "class_used_as_part":
            cls = cfg.ontology.classes.get(d.cls)
            if cls is None:
                continue
            emit(f"astrea-class-used-as-part-{_safe(d.name)}", "class_used_as_part", base + cls,
                 f"{d.name} EquivalentTo ({cls} and Inverse(edge) some Thing)", ref,
                 [f"sh:path {_inverse_edge_path(cfg)}", "sh:minCount 1"])
    if not blocks:
        return "", []
    header = [
        "# semantic-crosscheck: Astrea-style shapes derived from the ontology in crosscheck.toml",
        "# (v0.50.0; mapping idea only, no Astrea code or Astrea-KG data). Edit the configuration,",
        "# not this text: the shapes are generated from [ontology] at reason time and never written",
        "# to build/shapes.ttl.",
        f"@prefix sh: {shapes.turtle_iri(shapes.SH)} .",
    ]
    return "\n".join(header) + "\n\n" + "\n\n".join(blocks) + "\n", described


def shape_iris(cfg, described: list[dict]) -> dict:
    """{shape id: property-shape IRI} for a generate_shapes description
    list, for reading focus nodes out of a validation report."""
    return {d["id"]: _property_iri(cfg, d["id"]) for d in described}


def focus_keys(report, iris: dict) -> dict[str, set]:
    """{shape id: {focus node IRI, ...}} from a pySHACL validation report
    graph (shacl_check.validate's return): results whose sh:sourceShape
    is one of the derived property shapes. Results of any other shape
    are ignored, so a report over a larger shapes graph cannot leak
    another shape's focus nodes into an Astrea check."""
    from rdflib import URIRef
    from .shapes import SH
    out = {sid: set() for sid in iris}
    by_source = {iri: sid for sid, iri in iris.items()}
    for r in report.subjects(URIRef(RDF_TYPE), URIRef(SH + "ValidationResult")):
        sid = by_source.get(str(report.value(r, URIRef(SH + "sourceShape"))))
        if sid is not None:
            focus = report.value(r, URIRef(SH + "focusNode"))
            if focus is not None:
                out[sid].add(str(focus))
    return out


def _members(cfg, graph, class_value: str) -> set:
    """Node keys in canonical form whose class-column values include
    ``class_value``."""
    from . import canon
    return {canon.key(key) for key, values in graph.nodes.items() if class_value in values}


def _iri(cfg, key) -> str:
    """The node IRI of a canonical key."""
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    return naming.rdf_node(cfg, h.node, [key])


def expected_violations(cfg, graph, sql_members: dict) -> dict[str, set]:
    """{shape id: {focus node IRI, ...}} the derived shapes should flag,
    computed from the graph and the SQL defined-class memberships — never
    from the shapes themselves. ``sql_members`` is owl.read's
    {defined class name: {canonical keys}}; every key here is canonical
    (canon.key form, the form rdf_node builds IRIs from), so a raw
    integer key 1 and its canonical "1" compare equal on both sides."""
    from . import canon
    ckey = canon.key
    children = {ckey(parent) for parent, _child in graph.edges}
    parents = {ckey(child) for _parent, child in graph.edges}
    successors = {}
    for parent, child in rdf_ontology.closure_pairs(graph.edges):
        successors.setdefault(ckey(parent), set()).add(ckey(child))
    out = {}
    for j, value in enumerate(cfg.ontology.no_children):
        if value not in cfg.ontology.classes:
            continue
        out[f"astrea-no-children-{_safe(value)}"] = {_iri(cfg, key) for key in _members(cfg, graph, value)
                                                     if key in children}
    for d in cfg.ontology.defined:
        members = sql_members.get(d.name, set())
        if d.kind == "has_child":
            out[f"astrea-has-child-{_safe(d.name)}"] = {_iri(cfg, key) for key in members
                                                        if key not in children}
        elif d.kind == "has_parent":
            out[f"astrea-has-parent-{_safe(d.name)}"] = {_iri(cfg, key) for key in members
                                                         if key not in parents}
        elif d.kind == "contains_class":
            cls_members = _members(cfg, graph, d.cls)
            out[f"astrea-contains-class-{_safe(d.name)}"] = {
                _iri(cfg, key) for key in members
                if not (successors.get(key, set()) & cls_members)}
        elif d.kind == "class_with_child":
            out[f"astrea-class-with-child-{_safe(d.name)}"] = {
                _iri(cfg, key) for key in _members(cfg, graph, d.cls) if key not in children}
        elif d.kind == "class_used_as_part":
            out[f"astrea-class-used-as-part-{_safe(d.name)}"] = {
                _iri(cfg, key) for key in _members(cfg, graph, d.cls) if key not in parents}
    return out


def compare(expected: dict, actual: dict) -> dict[str, dict]:
    """Per shape, the agreement between the expected violating focus
    nodes and the ones pySHACL flagged: {"agree": bool,
    "expected_only": [...], "actual_only": [...]}. A shape missing on
    either side is a disagreement, never an agreement."""
    out = {}
    for sid in sorted(set(expected) | set(actual)):
        e, a = expected.get(sid), actual.get(sid)
        if e is None or a is None:
            out[sid] = {"agree": False, "expected_only": [], "actual_only": []}
        else:
            out[sid] = {"agree": e == a, "expected_only": sorted(e - a), "actual_only": sorted(a - e)}
    return out
