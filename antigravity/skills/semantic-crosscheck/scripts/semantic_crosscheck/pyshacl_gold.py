"""pySHACL as the gold SHACL oracle (v0.48.0).

Why: stage_reason already validates the generated shapes with pySHACL, but it
validates them with ``inference="none"`` and compares the result only against
the SQL views. That makes pySHACL one side of a comparison whose other side is
the same configuration. The gold promotion runs pySHACL a second time, as an
independent oracle, with RDFS/OWL-RL inference enabled (``inference="owlrl"``,
the option pySHACL documents for reasoning before validation), and compares
the two runs shape by shape. A shape whose plain run and whose inference run
disagree is a shape whose answer depends on inference the pipeline does not
do — exactly the kind of hidden assumption the gold comparison is for.

This module does not replace shacl_check: it reuses its ``validate`` and
``focus_keys`` (same report parsing, same focus-node mapping) and only adds
the second run and the per-shape agreement. pySHACL and rdflib are imported
lazily, so importing this module never requires them; ``available()`` reports
whether the gold run can execute here.

Wiring: the reason stage runs the gold comparison only under
``sxc.py reason --shacl-gold`` (opt-in, like ``--shacl-pairs``). It never
changes a verdict on its own: disagreements are added as
``shacl:gold:<shape>`` report entries (pass when the two runs agree, fail
when they do not, not_run when the oracle is unavailable), and the report
carries them as evidence, the same way ``shacl:pair`` entries are carried.
"""

from . import shacl_check

GOLD_PREFIX = "shacl:gold:"


def available() -> bool:
    """Whether the gold run can execute here (pySHACL and rdflib import)."""
    try:
        import pyshacl  # noqa: F401
        import rdflib  # noqa: F401
        return True
    except Exception:  # noqa: BLE001 - any import failure is "unavailable"
        return False


def gold_validate(data_graph, shacl, *, inference: str = "owlrl"):
    """pySHACL's results graph for the same data and shapes, with inference.

    ``inference`` is passed straight to pySHACL (``"owlrl"`` by default:
    RDFS plus OWL 2 RL reasoning before validation; ``"rdfs"`` is the
    lighter alternative). The report is parsed with the same strict parser
    shacl_check.validate uses, so a malformed report is a ValidationError
    here exactly as there.
    """
    try:
        import pyshacl
        graph = shacl_check.shapes_graph(shacl) if isinstance(shacl, str) else shacl
        returned = pyshacl.validate(data_graph, shacl_graph=graph, inference=inference,
                                    allow_warnings=True)
        return shacl_check._validate_report(data_graph, graph, returned)
    except Exception:
        raise shacl_check.ValidationError("malformed_report") from None


def compare_runs(cfg, planned, plain_results, gold_results) -> dict[str, dict]:
    """Per planned shape, the agreement between the plain run and the gold
    run: {"agree": bool, "plain_keys": set, "gold_keys": set,
    "plain_only": [...], "gold_only": [...]} (keys in canon.key form, as
    shacl_check.focus_keys returns them). A shape the plain run could not
    validate (no entry in plain_results) is reported with ``agree`` False and
    the missing side as None, so a missing answer is never read as agreement.
    """
    plain = shacl_check.focus_keys(cfg, planned, plain_results) if plain_results is not None else {}
    gold = shacl_check.focus_keys(cfg, planned, gold_results) if gold_results is not None else {}
    out = {}
    for s in planned:
        p = plain.get(s.id) if plain_results is not None else None
        g = gold.get(s.id) if gold_results is not None else None
        if p is None or g is None:
            out[s.id] = {"agree": False, "plain_keys": p, "gold_keys": g,
                         "plain_only": sorted(p - g) if p is not None and g is not None else [],
                         "gold_only": sorted(g - p) if p is not None and g is not None else []}
        else:
            out[s.id] = {"agree": p == g, "plain_keys": p, "gold_keys": g,
                         "plain_only": sorted(p - g), "gold_only": sorted(g - p)}
    return out


def gold_check_id(shape_id: str) -> str:
    """The report id of a shape's gold comparison."""
    return GOLD_PREFIX + shape_id
