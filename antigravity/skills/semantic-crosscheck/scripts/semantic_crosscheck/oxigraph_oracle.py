"""Oxigraph/pyoxigraph as an embedded SPARQL oracle (v0.53.0).

Why: SXC's SPARQL answers so far came from subprocess oracles (Ontop over
JDBC, Jena through the corpus) or from rdflib inside pySHACL. Oxigraph
(https://github.com/oxigraph/oxigraph, MIT/Apache-2.0) is an independent
Rust SPARQL engine that embeds as the ``pyoxigraph`` wheel, so a membership
or closure question can be answered in-process, with no Java, no Node and
no database connection, and compared against the SQL answer. It also
implements RDF Dataset Canonicalization (RDFC-1.0), which gives the
specification lock a graph digest that does not depend on blank-node labels
or serialization order (contracts.graph_digest).

pyoxigraph is an optional dependency (requirements/reason.txt), imported
lazily: without it every entry point reports ``not_run`` and nothing else
changes. The runtime stays standard-library-only unless the reason
requirements are installed.
"""

import hashlib

# Bounded like the other oracles: an answer set larger than this is an error,
# not an unbounded in-memory list.
MAX_ROWS = 100_000


def available() -> bool:
    """Whether pyoxigraph can be imported in this environment."""
    try:
        import pyoxigraph  # noqa: F401
    except ImportError:
        return False
    return True


def _term(term) -> dict:
    """One RDF term as {"value", "datatype", "language"} (datatype/language
    None when absent; blank nodes keep their label as the value)."""
    datatype = getattr(term, "datatype", None)
    return {"value": term.value,
            "datatype": datatype.value if datatype is not None else None,
            "language": getattr(term, "language", None)}


def query(data_ttl: str, sparql: str, *, max_rows: int = MAX_ROWS) -> dict:
    """Run one SPARQL SELECT/ASK over a Turtle data graph, in-process.

    {"status": "pass" | "not_run" | "error", "rows": [{var: term, ...}],
    "boolean": bool | None, "reason": str}. ``pass`` means Oxigraph parsed
    the graph and answered; agreement with SXC is the caller's comparison.
    A malformed graph or query is ``error`` with the exception type only.
    """
    try:
        import pyoxigraph
    except ImportError:
        return {"status": "not_run", "rows": [], "boolean": None,
                "reason": "pyoxigraph is not installed (requirements/reason.txt)"}
    try:
        store = pyoxigraph.Store()
        store.load(data_ttl, pyoxigraph.RdfFormat.TURTLE)
        result = store.query(sparql)
        if isinstance(result, pyoxigraph.QueryBoolean):
            return {"status": "pass", "rows": [], "boolean": bool(result), "reason": ""}
        variables = [v.value for v in result.variables]
        rows = []
        for solution in result:
            if len(rows) >= max_rows:
                return {"status": "error", "rows": [], "boolean": None,
                        "reason": f"more than {max_rows} answer rows"}
            rows.append({name: _term(solution[name]) if solution[name] is not None else None
                         for name in variables})
    except Exception as e:  # noqa: BLE001 - a parse/query failure is an oracle error, not a crash
        return {"status": "error", "rows": [], "boolean": None, "reason": type(e).__name__}
    return {"status": "pass", "rows": rows, "boolean": None, "reason": ""}


def canonical_nquads(data_ttl: str, *, ntriples: bool = False) -> str | None:
    """The RDFC-1.0 canonical N-Quads form of a Turtle or strict N-Triples graph, lines sorted,
    or None when pyoxigraph is unavailable. Two graphs that differ only in
    blank-node labels or triple order canonicalize to the same text.
    Raises ValueError on a malformed graph."""
    try:
        import pyoxigraph
    except ImportError:
        return None
    try:
        syntax = pyoxigraph.RdfFormat.N_TRIPLES if ntriples else pyoxigraph.RdfFormat.TURTLE
        dataset = pyoxigraph.Dataset(pyoxigraph.parse(data_ttl, syntax))
        dataset.canonicalize(pyoxigraph.CanonicalizationAlgorithm.RDFC_1_0)
        text = pyoxigraph.serialize(dataset, format=pyoxigraph.RdfFormat.N_QUADS).decode("utf-8")
    except Exception as e:  # noqa: BLE001 - normalised to the documented ValueError
        raise ValueError(f"cannot canonicalize graph: {type(e).__name__}") from e
    # Only ASCII newlines delimit N-Quads. splitlines() would change literal contents.
    lines = sorted(line for line in text.split("\n") if line)
    return "\n".join(lines) + ("\n" if lines else "")


def canonical_digest(data_ttl: str) -> str | None:
    """SHA-256 of canonical_nquads, or None when pyoxigraph is unavailable."""
    text = canonical_nquads(data_ttl)
    if text is None:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
