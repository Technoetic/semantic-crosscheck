"""PurRDF as the SHACL 1.2 node-expression / inference-rule oracle (v0.59.0).

Why: the official SHACL 1.2 test suite enumerates ``sht:EvalNodeExpr``
(276 entries) and ``sht:Infer`` (42 entries) beside the ``sht:Validate``
entries the SemOps engine records, and until v0.59.0 no recorded engine
exposed the evaluator or rule runner those entries need, so they were
``not_run``. PurRDF (PyPI ``purrdf`` 5.1.1, MIT OR Apache-2.0 OR
MulanPSL-2.0; a Rust RDF/SHACL engine with a Python wheel) exposes both
as public surface: ``purrdf.shacl.eval_node_expr`` evaluates one node
expression against a data graph, and ``purrdf.shacl.apply_rules`` runs
SHACL inference rules and returns only the inferred triples.

Measured 2026-12-19 against the pinned suite (w3c/data-shapes
``4198021``) with this adapter's comparison rules (numeric literals
compared by value, blank nodes up to isomorphism): EvalNodeExpr 264/276
supported, Infer 41/42 supported. The unsupported entries are recorded
facts, not conformance failures: SHACL 1.2 is a Working Draft family and
the suite still moves. Known divergences: an evaluation error is
sometimes an empty output list instead of a raised error (7 entries
expecting ``sht:Failure``), multi-valued ``coalesce``/``if`` arguments
raise instead of being skipped (3), custom ``listParameter`` scope
semantics differ (2), and a ``runOnce`` rule shared by two shapes runs
per shape instead of per focus node (1 Infer entry). There is no
EvalOrder surface, so the ui lane's EvalOrder entries stay ``not_run``.

The wheel requires Python 3.13+, so it is pinned in
requirements/reason.txt behind a ``python_version >= "3.13"`` marker and
imported lazily: on older interpreters, or without the wheel, every
entry point reports ``not_run`` and nothing else changes. The runtime
stays standard-library-only unless the reason requirements are
installed.
"""

PINNED_VERSION = "5.1.1"

# Bounded like the other oracles: an answer larger than this is an error,
# not an unbounded in-memory list.
MAX_OUTPUTS = 100_000
MAX_INFERRED_BYTES = 16 * 1024 * 1024


def available() -> bool:
    """Whether the PurRDF wheel can be imported here (Python 3.13+)."""
    try:
        from purrdf import shacl  # noqa: F401
    except ImportError:
        return False
    return True


def version() -> str | None:
    """The installed purrdf version, or None when unavailable."""
    try:
        import importlib.metadata

        return importlib.metadata.version("purrdf")
    except Exception:
        return None


def eval_node_expr(shapes_text, data_nt, entry_iri, focus_nt, scope, base_iri) -> dict:
    """Evaluate one suite entry's anonymous node expression.

    The expression is named by walking ``mf:action``/``sht:nodeExpr`` from
    the entry IRI inside the shapes text, which is how the suite writes
    it. ``{"status": "pass" | "not_run" | "error", "outputs": [NT term
    strings], "reason": str}``; ``pass`` means the engine answered,
    agreement with the suite expectation is the caller's comparison. An
    engine rejection is ``error`` with the exception type only.
    """
    try:
        from purrdf import shacl
    except ImportError:
        return {"status": "not_run", "outputs": [], "reason": "purrdf_unavailable"}
    kwargs = {
        "expr_at": entry_iri,
        "expr_via": [
            "http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#action",
            "http://www.w3.org/ns/shacl-test#nodeExpr",
        ],
        "shapes_base": base_iri,
    }
    if scope:
        kwargs["scope"] = dict(scope)
    try:
        got = shacl.eval_node_expr(shapes_text, data_nt, None, focus_nt, **kwargs)
    except Exception as exc:  # engine rejection; type only, never its message
        return {"status": "error", "outputs": [], "reason": type(exc).__name__}
    outputs = [str(term) for term in got.get("outputs", [])]
    if len(outputs) > MAX_OUTPUTS:
        return {"status": "error", "outputs": [], "reason": "output_too_large"}
    return {"status": "pass", "outputs": outputs, "reason": ""}


def apply_rules(data_nt, shapes_text, base_iri) -> dict:
    """Run SHACL inference rules; only the inferred triples come back.

    ``{"status": "pass" | "not_run" | "error", "inferred": NT text,
    "reason": str}``. Blank-node labels in the inferred graph are not
    stable across runs, so callers compare up to isomorphism.
    """
    try:
        from purrdf import shacl
    except ImportError:
        return {"status": "not_run", "inferred": "", "reason": "purrdf_unavailable"}
    try:
        got = shacl.apply_rules(data_nt, shapes_text, shapes_base=base_iri)
    except Exception as exc:  # engine rejection; type only, never its message
        return {"status": "error", "inferred": "", "reason": type(exc).__name__}
    inferred = str(got.get("inferred", ""))
    if len(inferred.encode("utf-8")) > MAX_INFERRED_BYTES:
        return {"status": "error", "inferred": "", "reason": "output_too_large"}
    return {"status": "pass", "inferred": inferred, "reason": ""}
