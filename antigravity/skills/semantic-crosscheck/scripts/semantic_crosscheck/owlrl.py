"""owlrl as the OWL 2 RL oracle (v0.50.0).

Why: owl_profile routes EL ontologies to ELK and everything else to
HermiT, but the OWL 2 RL profile has no oracle at all: an ontology that
fits RL (no complement, no defined class whose definition uses an
existential restriction) is still reasoned over in full DL. owlrl
(https://github.com/RDFLib/OWL-RL, W3C Software and Document Notice
and License — verified against the project's LICENSE.txt, which grants
copying, modification and distribution provided the full NOTICE is
included) implements OWL 2 RL and RDFS inference as forward chaining
over an RDFLib graph, in pure Python. This adapter runs its
DeductiveClosure over the ontology data graph (rdf_ontology) plus the
TBox triples and reads back what RL infers, so the RL route has an
answer to compare with HermiT's instead of a syntactic claim.

owlrl is NOT a runtime dependency: it is an optional external oracle
(``pip install owlrl rdflib``), exactly like pySHACL. The adapter:

  - ``available()``: True only when both ``owlrl`` and ``rdflib``
    import;
  - ``closure(graph)``: the triples owlrl's OWL-RL closure adds to a
    copy of ``graph`` (the input graph is never mutated), filtered to
    triples whose subject is one of the graph's own subjects: the raw
    closure also materialises the RDFS/OWL axiomatic triples (datatype
    declarations, reflexive owl:sameAs for every term), which are true
    of every graph and would drown the inferred facts a caller compares;
  - ``inferred_types(graph, class_iri)``: the individuals the closure
    newly types with ``class_iri`` — the one comparison the reason
    stage makes: every individual asserted with an ontology class must
    be inferred as a member of the node class through the subclass
    axioms, and nothing else may be.

A disagreement never changes a HermiT verdict: ``owl:owlrl`` is a
second opinion on the subclass fragment RL can see. Defined-class
membership is outside RL (every defined kind uses an existential
restriction as a superclass), so the check says so in not_proven
instead of pretending RL checked it.
"""

import importlib.util

NODE_CLASS = "node"


def available() -> bool:
    """True when owlrl and rdflib both import."""
    return (importlib.util.find_spec("owlrl") is not None
            and importlib.util.find_spec("rdflib") is not None)


def closure(graph):
    """The triples owlrl's OWL-RL closure adds to a copy of ``graph``,
    filtered to triples whose subject is already a subject of the
    graph: the unfiltered closure carries the RDFS/OWL axiomatic
    triples (every datatype declared, every term owl:sameAs itself),
    which no caller compares. Raises RuntimeError when owlrl or
    rdflib is not installed; the input graph is not mutated."""
    if not available():
        raise RuntimeError("owlrl is not installed: pip install owlrl rdflib")
    import copy
    import owlrl
    work = copy.deepcopy(graph)
    subjects = {s for s, _p, _o in graph}
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(work)
    return {t for t in set(work) - set(graph) if t[0] in subjects}


def inferred_types(graph, class_iri: str) -> set:
    """The individuals the RL closure newly types with ``class_iri``:
    {subject IRI strings} of the inferred (subject, rdf:type,
    class_iri) triples. Raises RuntimeError when owlrl is missing."""
    from rdflib import URIRef
    from rdflib.namespace import RDF
    target = URIRef(class_iri)
    return {str(s) for s, p, o in closure(graph) if p == RDF.type and o == target}


def compare_types(expected: set, inferred: set) -> dict:
    """Agreement between the individuals expected to carry a type and
    the ones RL inferred: {"agree": bool, "expected_only": [...],
    "inferred_only": [...]}."""
    return {"agree": expected == inferred,
            "expected_only": sorted(expected - inferred),
            "inferred_only": sorted(inferred - expected)}
