"""The generated ontology as RDF triples, without a reasoner (v0.50.0).

Why: several v0.50.0 oracles need the ontology and its rows as an RDF
graph, but owl.read returns an owlready2-free Graph of node keys, class
values and edge pairs, and owl.build needs owlready2 and a reasoner to
answer anything. This module builds the same facts as plain rdflib
triples, so a pure-Python oracle (owlrl) or a SHACL validator (pySHACL
over Astrea-derived shapes) can run on them without Java:

  - ``data_graph(cfg, graph, defined_members=None)``: every node-table
    row as an individual, typed with its ontology classes when it has
    class values and with the node class otherwise (exactly the asserted
    types owl.build assigns), edge pairs as triples on the OWL edge
    property, and the transitive closure pairs on the closure property.
    When ``defined_members`` is given (``{defined class name: {keys}}``,
    the SQL memberships owl.read returns), members also carry their
    defined-class type: defined classes are inferred, never asserted,
    so without those types a shape targeting a defined class would
    match nothing.
  - ``tbox_triples(cfg)``: the configuration's TBox as triples: each
    ontology class a subclass of the node class, the edge property a
    sub-property of the closure property, the closure property
    transitive, and the edge property's domain and range the node class.

The graph is bounded: the transitive closure is computed in Python and
refuses to materialise more than MAX_CLOSURE_PAIRS pairs, so a large
hierarchy cannot turn an oracle call into an unbounded expansion. The
reason stage already limits individuals with verify.owl_max_individuals
before owl.read returns the graph this builds from.
"""

from . import canon, naming

MAX_CLOSURE_PAIRS = 200000


class MembershipMismatch(ValueError):
    """A canonical SQL key cannot be linked to exactly one graph node."""


def _base(cfg) -> str:
    return cfg.ontology.iri or naming.DEFAULT_IRI


def _class_iri(cfg, name: str) -> str:
    return _base(cfg) + name


def _node_iri(cfg, key) -> str:
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    return naming.rdf_node(cfg, h.node, [key])


def closure_pairs(edges) -> set:
    """The transitive closure of distinct (parent, child) pairs. Raises
    ValueError past MAX_CLOSURE_PAIRS pairs instead of expanding
    unboundedly."""
    children = {}
    for parent, child in edges:
        children.setdefault(parent, set()).add(child)
    pairs = set()
    for start in children:
        seen, frontier = set(), set(children[start])
        while frontier:
            nxt = set()
            for node in frontier:
                if node in seen:
                    continue
                seen.add(node)
                pairs.add((start, node))
                if len(pairs) > MAX_CLOSURE_PAIRS:
                    raise ValueError(f"closure exceeds {MAX_CLOSURE_PAIRS} pairs")
                nxt |= children.get(node, set())
            frontier = nxt - seen
    return pairs


def data_graph(cfg, graph, defined_members=None):
    """An rdflib Graph of the ontology's rows and edges (see module
    docstring). ``graph`` is owl.read's Graph; ``defined_members`` is
    {defined class name: {node keys}} or None. Raises ValueError when
    the closure is too large to materialise."""
    import rdflib
    from rdflib import URIRef
    from rdflib.namespace import RDF
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    node_cls = URIRef(_class_iri(cfg, h.node))
    edge = URIRef(_base(cfg) + naming.owl_edge_property(h.name))
    closure = URIRef(_base(cfg) + naming.owl_closure_property(h.name))
    g = rdflib.Graph()
    classes = {value: URIRef(_class_iri(cfg, name)) for value, name in cfg.ontology.classes.items()}
    # owl.read retains native node keys, but its SQL members use canon.key.
    # Map once and reuse the exact subject that received the base types.
    subjects = {}
    for key, values in graph.nodes.items():
        ind = URIRef(_node_iri(cfg, key))
        if defined_members is not None:
            canonical = canon.key(key)
            if canonical in subjects:
                raise MembershipMismatch()
            subjects[canonical] = ind
        typed = [classes[v] for v in sorted(values) if v in classes]
        for cls in typed or [node_cls]:
            g.add((ind, RDF.type, cls))
    if defined_members:
        for name, members in defined_members.items():
            defined_iri = URIRef(_class_iri(cfg, name))
            for key in members:
                subject = subjects.get(canon.key(key))
                if subject is None:
                    raise MembershipMismatch()
                g.add((subject, RDF.type, defined_iri))
    for parent, child in graph.edges:
        if parent in graph.nodes and child in graph.nodes:
            g.add((URIRef(_node_iri(cfg, parent)), edge, URIRef(_node_iri(cfg, child))))
    for parent, child in closure_pairs(graph.edges):
        if parent in graph.nodes and child in graph.nodes:
            g.add((URIRef(_node_iri(cfg, parent)), closure, URIRef(_node_iri(cfg, child))))
    return g


def tbox_triples(cfg) -> set:
    """The configuration's TBox as (subject, predicate, object) URIRef
    triples: ontology classes subclass the node class, the edge property
    is a sub-property of the transitive closure property, and the edge
    property's domain and range are the node class."""
    from rdflib import URIRef
    from rdflib.namespace import OWL, RDF, RDFS
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    base = _base(cfg)
    node_cls = URIRef(_class_iri(cfg, h.node))
    edge = URIRef(base + naming.owl_edge_property(h.name))
    closure = URIRef(base + naming.owl_closure_property(h.name))
    out = {(edge, RDFS.subPropertyOf, closure),
           (closure, RDF.type, OWL.TransitiveProperty),
           (edge, RDFS.domain, node_cls), (edge, RDFS.range, node_cls)}
    for name in cfg.ontology.classes.values():
        out.add((URIRef(_class_iri(cfg, name)), RDFS.subClassOf, node_cls))
    return out
