"""SHACL 1.2 Working Draft corpus: draft cases and per-engine support records (v0.53.0).

SHACL 1.2 is a Working Draft family (Core WD 2026-10-14, Node Expressions,
Inference Rules), not a Recommendation: syntax and semantics can still
change. This module is preparation, not implementation. It holds a small
fixed corpus of draft-feature cases with hand-written expected reports
(under the draft semantics) and records, per engine (pySHACL, Apache Jena,
shacl-engine, and since v0.54.0 the SemOps Rust engine), whether the engine
already matches the draft expectation (``supported``), runs but answers
differently (``unsupported``), errors, or is unavailable (``not_run``). An
unsupported draft feature is a recorded fact, never a conformance failure
of the engine or of SXC: the check passes when the outcome was classified,
and the support status is in its detail. SemOps is the positive control:
it already supports targetWhere, derived values and explicit shape targets
(measured 2026-12-15 against shacl 0.34.2), which proves the hand-written
expectations are attainable; its inference-rule case stays unsupported,
because rules do not run under the default inference and the wheel's rule
runner rejects the draft rule's prefix declaration.

Since v0.54.0 the module also runs the official SHACL 1.2 test suite
(``shacl-corpus --shacl12-suite``): the w3c/data-shapes checkout is read
in place and digest-pinned exactly like the SHACL 1.0 suite (W3C Software
and Document License; no suite file is copied into this repository), and
the SemOps engine is recorded per approved case against the suite's own
expected report. Since v0.58.0 every lane the suite's top manifest
includes is enumerated (core, sparql, node-expr, inference-rules, ui;
the sparql-rl directory is not in that manifest and stays out), pinned
2026-12-19 ahead of the Data Shapes WG charter expiry 2026-12-31. Only
``sht:Validate`` entries run: ``sht:EvalNodeExpr`` and ``sht:Infer``
entries need a node-expression evaluator and an inference runner no
recorded engine exposes, so they are ``not_run`` with their entry type as
the reason, never silently dropped. A ``sht:Failure`` expected result
runs too: support means the engine actually failed. Only the SemOps
engine runs the suite: it is in-process and fast, while the subprocess
engines would make hundreds of cases a process-per-case matrix; they
keep the four-case draft matrix above. A case whose expected path is a blank node (complex paths)
is compared on (focus, component, severity) only, because no two engines
render a complex path alike; the conforms flag is recorded but does not
decide support (SemOps, like shacl-engine, reports conforms=false for
Warning-only reports). Manifests are parsed with pyoxigraph, not rdflib:
suite files use RDF 1.2 reifier syntax rdflib cannot read.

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
import urllib.parse

from . import owl, rudof_shacl, semops_shacl, shacl_corpus, shacl_engine
from .result import EXIT_CONFIG, EXIT_ENV, Result, StageError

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

ENGINES = ("pyshacl", "jena", "shacl-engine", "semops")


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
        elif engine == "semops":
            got = semops_shacl.validate(case.data, case.shapes)
            if got["status"] != "pass":
                return got["status"], None, None, got["reason"]
            tuples, conforms = tuple(got["tuples"]), got["conforms"]
        elif engine == "rudof":
            got = rudof_shacl.validate(case.data, case.shapes, timeout=max(1, timeout_ms // 1000))
            if got["status"] != "pass":
                return got["status"], None, None, got["reason"]
            tuples, conforms = tuple(got["tuples"]), got["conforms"]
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
    include_rudof = bool(getattr(args, "include_rudof", False))
    engines = (*ENGINES, "rudof") if include_rudof else ENGINES
    with tempfile.TemporaryDirectory(prefix="sxc-shacl12-") as temporary:
        root = Path(temporary)
        for case in CASES:
            for engine in engines:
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


# The official SHACL 1.2 suite, every lane its top manifest includes. The
# checkout is the same w3c/data-shapes pin the SHACL 1.0 suite uses
# (shacl_corpus.W3C_SUITE_COMMIT); the digest covers every Turtle file under
# those lanes, framed like shacl_corpus.suite_digest, and alone decides
# "pinned". Core case ids keep their pre-v0.58.0 form (no lane prefix) so
# check ids stay continuous; other lanes carry their lane as prefix.
SHACL12_TESTS = "shacl12-test-suite/tests/"
SHACL12_LANES = ("core", "sparql", "node-expr", "inference-rules", "ui")
SHACL12_SUITE_SHA256 = "70cd081dfafdf0dbadaec4fa175e4edb848e390ec083edde960460247479ab2a"
_SUITE_BASE = "http://sxc.invalid/shacl12-suite/"
_MF = "http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#"
_SHT = "http://www.w3.org/ns/shacl-test#"
_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
_MAX_SUITE_FILES = 1024
_MAX_SUITE_FILE_BYTES = 1048576


@dataclass(frozen=True)
class SuiteCase:
    id: str
    reason: str = ""
    data: str = ""
    shapes: str = ""
    conforms: bool | None = None
    # Expected (focus, path-or-None, component, severity); path None means
    # the suite's path is a blank node (complex path) or absent, so that
    # result is compared without a path.
    expected: tuple = ()
    # The suite expects the engine to fail (mf:result sht:Failure).
    expected_failure: bool = False


def _suite_files(root):
    """{suite-relative path: bytes} for every Turtle file under the lanes
    the suite's top manifest includes, bounded like the SHACL 1.0 suite
    reads. A missing top manifest is a StageError: the argument does not
    name a data-shapes checkout."""
    root = Path(root)
    tests = root.joinpath(*SHACL12_TESTS.split("/"))
    if not (tests / "manifest.ttl").is_file():
        raise StageError("--shacl12-suite must name a w3c/data-shapes checkout containing "
                         "shacl12-test-suite/tests/manifest.ttl", EXIT_ENV)
    real = root.resolve()
    files = {}
    paths = [path for lane in SHACL12_LANES
             for path in sorted((tests / lane).rglob("*.ttl"))]
    for path in paths:
        if len(files) >= _MAX_SUITE_FILES or path.stat().st_size > _MAX_SUITE_FILE_BYTES:
            raise StageError("the SHACL 1.2 suite exceeds the file count or file size limit", EXIT_CONFIG)
        if not path.resolve().is_relative_to(real):
            raise StageError("the SHACL 1.2 suite escapes its checkout", EXIT_CONFIG)
        files[path.relative_to(root).as_posix()] = path.read_bytes()
    return files


def _suite_store(pyoxigraph, files, rel):
    store = pyoxigraph.Store()
    store.load(files[rel], pyoxigraph.RdfFormat.TURTLE,
               base_iri=_SUITE_BASE + urllib.parse.quote(rel))
    return store


def _select(store, query):
    return list(store.query(query))


def _one(store, subject, predicate):
    rows = _select(store, f"SELECT ?o WHERE {{ <{subject}> <{predicate}> ?o }}")
    return rows[0]["o"] if len(rows) == 1 else None


def _relative(iri):
    """The suite-relative path an IRI resolved against _SUITE_BASE names, or
    None outside the included lanes."""
    if not iri.startswith(_SUITE_BASE):
        return None
    rel = urllib.parse.unquote(iri[len(_SUITE_BASE):])
    segments = rel.split("/")
    if not rel.startswith(SHACL12_TESTS) or rel[len(SHACL12_TESTS):].split("/")[0] \
            not in SHACL12_LANES or any(
            s in ("", ".", "..") or any(c in s for c in "\\:\0") for s in segments):
        return None
    return rel


def _suite_case(store, entry, files):
    """Classify one manifest entry. Only approved
    sht:Validate entries with in-lane Turtle graphs and a readable expected
    report are runnable; everything else carries its reason."""
    rel = entry[len(_SUITE_BASE + SHACL12_TESTS):] \
        if entry.startswith(_SUITE_BASE + SHACL12_TESTS) else entry
    case_id = rel[len("core/"):] if rel.startswith("core/") else rel
    if not shacl_corpus._SAFE_ID.fullmatch(case_id):
        return SuiteCase(case_id, "unsafe_case_id")
    types = {row["o"].value for row in _select(
        store, f"SELECT ?o WHERE {{ <{entry}> <{_RDF}type> ?o }}") if hasattr(row["o"], "value")}
    if _SHT + "Validate" not in types:
        # EvalNodeExpr/Infer/EvalOrder entries are enumerated and recorded
        # not_run: no recorded engine exposes the evaluator they need.
        kind = next((name for name in ("EvalNodeExpr", "Infer", "EvalOrder")
                     if _SHT + name in types), "unsupported_entry_type")
        return SuiteCase(case_id, kind)
    status = _one(store, entry, _MF + "status")
    if status is None or getattr(status, "value", None) != _SHT + "approved":
        return SuiteCase(case_id, "status_not_approved")
    rows = _select(store, f"SELECT ?d ?g WHERE {{ <{entry}> <{_MF}action> ?a . "
                          f"?a <{_SHT}dataGraph> ?d . ?a <{_SHT}shapesGraph> ?g }}")
    if len(rows) != 1:
        return SuiteCase(case_id, "missing_graph")
    data = _relative(rows[0]["d"].value) if hasattr(rows[0]["d"], "value") else None
    shapes = _relative(rows[0]["g"].value) if hasattr(rows[0]["g"], "value") else None
    if data is None or shapes is None or data not in files or shapes not in files:
        return SuiteCase(case_id, "outside_suite")
    failure = _one(store, entry, _MF + "result")
    if failure is not None and getattr(failure, "value", None) == _SHT + "Failure":
        return SuiteCase(case_id, "", data, shapes, None, (), True)
    rows = _select(store, f"SELECT ?c WHERE {{ <{entry}> <{_MF}result> ?r . ?r <{SH}conforms> ?c }}")
    if len(rows) != 1 or not hasattr(rows[0]["c"], "value"):
        return SuiteCase(case_id, "malformed_expected")
    conforms = rows[0]["c"].value == "true"
    expected = []
    for row in _select(store, f"SELECT ?f ?p ?comp ?sev WHERE {{ <{entry}> <{_MF}result> ?r . "
                              f"?r <{SH}result> ?res . ?res <{SH}focusNode> ?f ; "
                              f"<{SH}sourceConstraintComponent> ?comp ; <{SH}resultSeverity> ?sev . "
                              f"OPTIONAL {{ ?res <{SH}resultPath> ?p }} }}"):
        if not all(hasattr(row[name], "value") for name in ("f", "comp", "sev")):
            return SuiteCase(case_id, "malformed_expected")
        path = row["p"].value if row["p"] is not None and hasattr(row["p"], "value") \
            and "://" in row["p"].value else None
        expected.append((row["f"].value, path, row["comp"].value, row["sev"].value))
    expected.sort(key=lambda t: (t[0], t[1] or "", t[2], t[3]))
    return SuiteCase(case_id, "", data, shapes, conforms, tuple(expected))


def load_shacl12_suite(root):
    """(cases, files, sha256) for every included lane of a checkout.

    Manifests are followed through mf:include from the top manifest; a
    manifest that is missing or unparsable makes the suite unusable
    (StageError), because its entries could not be enumerated. Parsing is
    pyoxigraph's: suite files use RDF 1.2 reifier syntax rdflib rejects.
    Without pyoxigraph the suite cannot load at all, which is an
    environment error, not a support record.
    """
    try:
        import pyoxigraph
    except ImportError:
        raise StageError("--shacl12-suite requires pyoxigraph (requirements/reason.txt) "
                         "to parse the suite manifests", EXIT_ENV) from None
    files = _suite_files(root)
    cases, visited = {}, set()

    def manifest(rel, depth):
        if rel in visited:
            return
        visited.add(rel)
        if depth > 32 or rel not in files:
            raise StageError("a SHACL 1.2 suite manifest is missing or too deeply nested", EXIT_CONFIG)
        try:
            store = _suite_store(pyoxigraph, files, rel)
        except Exception:
            raise StageError("a SHACL 1.2 suite manifest is not valid Turtle", EXIT_CONFIG) from None
        me = _SUITE_BASE + urllib.parse.quote(rel)
        types = {row["o"].value for row in _select(
            store, f"SELECT ?o WHERE {{ <{me}> <{_RDF}type> ?o }}") if hasattr(row["o"], "value")}
        if _MF + "Manifest" not in types:
            raise StageError("an included SHACL 1.2 suite file is not a test manifest", EXIT_CONFIG)
        for row in _select(store, f"SELECT ?e WHERE {{ <{me}> <{_MF}entries> ?l . "
                                  f"?l <{_RDF}rest>* ?n . ?n <{_RDF}first> ?e }}"):
            if not hasattr(row["e"], "value"):
                continue
            case = _suite_case(store, row["e"].value, files)
            cases[case.id] = SuiteCase(case.id, "duplicate_entry") if case.id in cases else case
        for row in _select(store, f"SELECT ?o WHERE {{ <{me}> <{_MF}include> ?o }}"):
            target = _relative(row["o"].value) if hasattr(row["o"], "value") else None
            if target is None or not target.endswith(".ttl"):
                raise StageError("a SHACL 1.2 suite manifest includes a file outside the included lanes",
                                 EXIT_CONFIG)
            manifest(target, depth + 1)

    for lane in SHACL12_LANES:
        manifest(SHACL12_TESTS + lane + "/manifest.ttl", 0)
    return (tuple(cases[key] for key in sorted(cases)), files,
            shacl_corpus.suite_digest(files))


def _suite_supported(case, tuples):
    """Whether the engine's tuples match the suite expectation. A result
    whose expected path is None (absent or a complex path) is compared on
    (focus, component, severity); the rest compare whole tuples."""
    if len(tuples) != len(case.expected):
        return False
    remaining = list(tuples)
    for focus, path, component, severity in case.expected:
        for index, got in enumerate(remaining):
            if got[0] == focus and got[2] == component and got[3] == severity \
                    and (path is None or got[1] == path):
                del remaining[index]
                break
        else:
            return False
    return not remaining


def run_suite(root, allow_unpinned, timeout_ms) -> Result:
    """The ``shacl-corpus --shacl12-suite`` mode: the SemOps engine recorded
    per approved case of the official SHACL 1.2 suite lanes, against the
    suite's own expected reports. Like the draft matrix, a case passes when
    its outcome was classified (supported/unsupported); an engine error or
    a missing engine stays error/not_run. An unpinned suite runs nothing
    unless explicitly allowed, and an allowed one can never pass."""
    cases, files, sha256 = load_shacl12_suite(root)
    pinned = sha256 == SHACL12_SUITE_SHA256
    runnable = pinned or allow_unpinned
    result = Result("shacl_corpus")
    result.inputs = {"shacl12_suite_commit": shacl_corpus.W3C_SUITE_COMMIT if pinned else "",
                     "shacl12_suite_sha256": sha256, "shacl12_suite_files": len(files),
                     "shacl12_suite_pinned": pinned, "semops_version": semops_shacl.version() or ""}
    approved = [case for case in cases if not case.reason]
    result.not_proven.append(
        f"SHACL 1.2 official suite, lanes {', '.join(SHACL12_LANES)} "
        f"({len(approved)} runnable of {len(cases)} entries; EvalNodeExpr/Infer/EvalOrder and "
        "unapproved entries are not_run), SemOps engine only: this records one engine's draft "
        "support against the suite's expected reports. It is not SHACL 1.2 conformance (the "
        "drafts and the suite still move; pinned 2026-12-19 ahead of the Data Shapes WG "
        "charter expiry 2026-12-31), not the other engines, and not SXC's exporter.")
    if not pinned:
        result.not_proven.append(
            "The SHACL 1.2 suite content digest differs from the pinned commit, so its expected "
            "reports are not verified as the suite's; "
            + ("results are not comparable with the recorded baseline and the stage cannot pass "
               "(shacl12_suite:suite)." if allow_unpinned
               else "no case was run (--allow-unpinned-suite runs it anyway)."))
    with tempfile.TemporaryDirectory(prefix="sxc-shacl12-suite-") as temporary:
        copy = Path(temporary).resolve()
        if runnable:
            for rel, data in files.items():
                path = copy.joinpath(*rel.split("/"))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        for case in cases:
            check_id = f"shacl12_suite:semops:{case.id}"
            if not runnable:
                result.add(check_id, "not_run", "", reason="suite_not_pinned")
                continue
            if case.reason:
                result.add(check_id, "not_run", "", reason=case.reason)
                continue
            got = semops_shacl.validate_files(copy.joinpath(*case.data.split("/")),
                                              copy.joinpath(*case.shapes.split("/")))
            if case.expected_failure and got["status"] != "not_run":
                support = "supported" if got["status"] == "error" else "unsupported"
                result.add(check_id, "pass", "", support=support, expected_failure=True,
                           reason=got["reason"])
                continue
            if got["status"] != "pass":
                result.add(check_id, got["status"], "", support=got["status"], reason=got["reason"])
                continue
            support = "supported" if _suite_supported(case, got["tuples"]) else "unsupported"
            result.add(check_id, "pass", "", support=support,
                       expected_violations=len(case.expected),
                       actual_violations=len(got["tuples"]), conforms=got["conforms"],
                       expected_conforms=case.conforms)
    if not pinned and allow_unpinned:
        result.add("shacl12_suite:suite", "not_run", "", reason="suite_not_pinned")
    result.next_safe_action = (
        "Read the suite matrix as draft tracking only; re-pin and re-check it when the "
        "SHACL 1.2 drafts, the suite, or the SemOps engine moves.")
    return result
