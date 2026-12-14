"""SHACL 1.2 Working Draft corpus: draft cases and per-engine support records (v0.53.0).

SHACL 1.2 is a Working Draft family (Core WD 2026-10-14, Node Expressions,
Inference Rules), not a Recommendation: syntax and semantics can still
change. This module is preparation, not implementation. It holds a small
fixed corpus of draft-feature cases with hand-written expected reports
(under the draft semantics) and records, per engine (pySHACL, Apache Jena,
shacl-engine), whether the engine already matches the draft expectation
(``supported``), runs but answers differently (``unsupported``), errors, or
is unavailable (``not_run``). An unsupported draft feature is a recorded
fact, never a conformance failure of the engine or of SXC: the check passes
when the outcome was classified, and the support status is in its detail.

Cases, each designed so the draft answer differs from the SHACL 1.0 answer:

  - ``target_where``: ``sh:targetWhere`` (Core 3.1.3.6) targets the nodes
    conforming to a where-shape; a 1.0 engine finds no target at all.
  - ``derived_values``: a derived property through ``sh:values`` with a
    ``shnex:pathValues`` node expression (Core property shapes, Node
    Expressions); a 1.0 engine ignores the expression and counts only
    asserted values.
  - ``sparql_rule``: an inference rule (``sh:rule``/``sh:SPARQLRule``,
    Inference Rules draft, continuing SHACL-AF) derives the triple a
    minCount constraint then sees; without rule execution the constraint
    fails.
  - ``explicit_shape_target``: ``sh:shape`` in the data graph (Core
    3.1.3.7) targets one node; a 1.0 engine finds no target.

Comparison is over (focus, path, component, severity) tuples, the same
four fields the reason stage's Jena comparison uses; value nodes are not
compared here. The conforms flag is recorded but does not decide support:
shacl-engine 1.1.6 reports conforms=false for Warning-only reports, which
is its own quirk, not draft semantics.
"""

from dataclasses import dataclass
import importlib.util
import os
from pathlib import Path
import tempfile

from . import owl, shacl_corpus, shacl_engine
from .result import Result

SH = shacl_corpus.SH
NS = "https://example.org/sxc-shacl12#"
_PREFIXES = (
    "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
    "@prefix shnex: <http://www.w3.org/ns/shacl-node-expr#> .\n"
    f"@prefix ex: <{NS}> .\n"
)
_MIN_COUNT = SH + "MinCountConstraintComponent"
_VIOLATION = SH + "Violation"


@dataclass(frozen=True)
class DraftCase:
    id: str
    feature: str
    spec: str
    data: str
    shapes: str
    # Expected (focus, path, component, severity) tuples under the draft.
    expected: tuple


def _case(case_id, feature, spec, data, shapes, expected):
    return DraftCase(case_id, feature, spec, _PREFIXES + data, _PREFIXES + shapes, tuple(sorted(expected)))


CASES = (
    _case(
        "target_where", "sh:targetWhere", "SHACL 1.2 Core WD 2026-10-14, 3.1.3.6",
        """
        ex:bob a ex:Person ; ex:age 20 .
        ex:alice a ex:Person ; ex:age 12 .
        """,
        """
        ex:AdultPerson a sh:NodeShape ;
            sh:targetWhere [
                sh:class ex:Person ;
                sh:property [ sh:path ex:age ; sh:minInclusive 18 ]
            ] ;
            sh:property [ sh:path ex:votedFor ; sh:minCount 1 ] .
        """,
        [(NS + "bob", NS + "votedFor", _MIN_COUNT, _VIOLATION)],
    ),
    _case(
        "derived_values", "sh:values derived property (shnex:pathValues)",
        "SHACL 1.2 Core WD 2026-10-14, property shapes; SHACL 1.2 Node Expressions WD",
        """
        ex:p1 a ex:Part ; ex:child ex:p2 .
        ex:p2 a ex:Part .
        """,
        """
        ex:PartShape a sh:NodeShape ;
            sh:targetClass ex:Part ;
            sh:property [
                sh:path ex:derivedChild ;
                sh:values [ shnex:pathValues ex:child ] ;
                sh:minCount 1
            ] .
        """,
        [(NS + "p2", NS + "derivedChild", _MIN_COUNT, _VIOLATION)],
    ),
    _case(
        "sparql_rule", "sh:rule inference (sh:SPARQLRule)",
        "SHACL 1.2 Inference Rules WD (continuing SHACL-AF rules)",
        """
        ex:p1 a ex:Part ; ex:child ex:p2 .
        ex:p2 a ex:Component .
        """,
        """
        ex:ComponentShape a sh:NodeShape ;
            sh:targetClass ex:Component ;
            sh:rule [
                a sh:SPARQLRule ;
                sh:construct "CONSTRUCT { ?child ex:childOf ?parent } WHERE { ?parent ex:child ?child }" ;
                sh:prefixes ex:
            ] ;
            sh:property [ sh:path ex:childOf ; sh:minCount 1 ] .
        """,
        [],
    ),
    _case(
        "explicit_shape_target", "sh:shape explicit target",
        "SHACL 1.2 Core WD 2026-10-14, 3.1.3.7",
        """
        ex:alice sh:shape ex:NamedShape .
        ex:bob ex:name "Bob" .
        """,
        """
        ex:NamedShape a sh:NodeShape ;
            sh:property [ sh:path ex:name ; sh:minCount 1 ] .
        """,
        [(NS + "alice", NS + "name", _MIN_COUNT, _VIOLATION)],
    ),
)

ENGINES = ("pyshacl", "jena", "shacl-engine")


def _tuples(report):
    """(focus, path, component, severity) tuples of a shacl_corpus.Report."""
    out = []
    for focus, path, component, severity, _value in report.violations:
        out.append((focus[1] if focus[0] == "iri" else str(focus),
                    path[1] if path[0] == "iri" else None,
                    component, severity))
    return tuple(sorted(out))


def _engine_tuples(engine, case, home, java, timeout_ms, root):
    """(status, tuples, conforms, reason) for one engine on one case:
    status is supported/unsupported/error/not_run."""
    try:
        if engine == "pyshacl":
            if importlib.util.find_spec("pyshacl") is None or importlib.util.find_spec("rdflib") is None:
                return "not_run", None, None, "pyshacl_unavailable"
            data, shapes = root / "data.ttl", root / "shapes.ttl"
            data.write_text(case.data, encoding="utf-8")
            shapes.write_text(case.shapes, encoding="utf-8")
            report = shacl_corpus.validate_pyshacl_files(data, shapes, timeout_ms,
                                                         parse=shacl_corpus.parse_w3c_report)
            tuples, conforms = _tuples(report), report.conforms
        elif engine == "jena":
            if home is None or not java:
                return "not_run", None, None, "jena_unavailable"
            data, shapes = root / "data.ttl", root / "shapes.ttl"
            data.write_text(case.data, encoding="utf-8")
            shapes.write_text(case.shapes, encoding="utf-8")
            report = shacl_corpus.validate_jena(home, java, data, shapes, timeout_ms,
                                                parse=shacl_corpus.parse_w3c_report)
            tuples, conforms = _tuples(report), report.conforms
        else:
            got = shacl_engine.validate(case.data, case.shapes,
                                        timeout=max(1, timeout_ms // 1000))
            if got["status"] != "pass":
                return got["status"], None, None, got["reason"]
            report = got["report"]
            tuples = tuple(sorted((item["focusNode"], item["path"], item["component"], item["severity"])
                                   for item in report["results"]))
            conforms = report["conforms"]
    except shacl_corpus.CorpusError as problem:
        return "error", None, None, problem.reason
    except Exception:  # noqa: BLE001 - an engine failure is a recorded outcome, not a crash
        return "error", None, None, "validation_failed"
    return ("supported" if tuples == case.expected else "unsupported"), tuples, conforms, ""


def run_draft(args, timeout_ms) -> Result:
    """The ``shacl-corpus --shacl12`` mode: one check per engine and draft
    case, ``shacl12:<engine>:<case>``, recording the support status. Each
    engine is independently optional; a missing engine is not_run, never a
    stage error, because the point is the support matrix itself."""
    result = Result("shacl_corpus")
    result.not_proven.append(
        "SHACL 1.2 is a Working Draft: these cases record per-engine support for draft features "
        "(targetWhere, derived values, inference rules, explicit shape targets) against hand-written "
        "draft expectations. Unsupported means the engine does not implement the draft feature yet; "
        "it is not a conformance failure, and the draft semantics may still change."
    )
    configured = getattr(args, "jena_home", None) or os.environ.get("SXC_JENA_HOME")
    home = Path(configured) if configured else None
    if home is not None and not ((home / "lib").is_dir() and list((home / "lib").glob("jena-shacl-*.jar"))):
        home = None
    java = owl.java_executable() if home is not None else None
    with tempfile.TemporaryDirectory(prefix="sxc-shacl12-") as temporary:
        root = Path(temporary)
        for case in CASES:
            for engine in ENGINES:
                support, tuples, conforms, reason = _engine_tuples(
                    engine, case, home.resolve() if home else None, java, timeout_ms, root)
                detail = {"support": support, "feature": case.feature, "spec": case.spec,
                          "expected_violations": len(case.expected)}
                if tuples is not None:
                    detail["actual_violations"] = len(tuples)
                    detail["conforms"] = conforms
                if reason:
                    detail["reason"] = reason
                status = "pass" if support in ("supported", "unsupported") else support
                result.add(f"shacl12:{engine}:{case.id}", status, "", **detail)
    result.next_safe_action = (
        "Read the support matrix as draft tracking only; re-check it when the SHACL 1.2 drafts "
        "or an engine release moves."
    )
    return result
