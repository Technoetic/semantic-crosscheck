"""Morph-KGC RML materialization as an optional oracle (v0.56.0).

Why: the semantic layer derives RDF from relational sources, but nothing
cross-checks that derivation against an independent R2RML/RML engine.
Morph-KGC (https://github.com/morph-kgc/morph-kgc, Apache-2.0, pinned
2.11.0 since v0.59.0) materializes mappings to N-Triples; this stage runs
fixed synthetic
cases through it and compares the normalized triple set with independently
authored expectations. In graph mode, a fourth case uses a shared blank
node and all cases must parse as N-Triples before RDFC-1.0 comparison.

The upstream RML test-case corpus (kg-construct/rml-core) is CC-BY-SA-4.0,
so no corpus files are vendored here; the cases below are synthetic and
authored for this repository. Morph-KGC is never a declared dependency: it runs only through an
external Python that has it installed. Since v0.59.0 two cases use the
RML 1.2 vocabulary (``http://w3id.org/rml/``): a reifying map over a
non-asserted base (triple term) and a directional language-tagged
literal. RML-Core/IO/FNML are Final Community Group Reports, not W3C
Recommendations; the cases record engine support, not conformance.

Adapter contract (external process, never bundled):
  - interpreter is ``SXC_MORPH_KGC_PYTHON`` (an absolute path) or, when the
    variable is unset, the current interpreter if it can import morph_kgc;
  - each case writes its data, mapping and INI config to a fresh temporary
    directory and runs ``<python> -m morph_kgc config.ini`` there;
  - availability is fail-closed: no interpreter with morph_kgc means every
    case is ``not_run`` (``morph_kgc_unavailable``); timeout means
    ``not_run``; nonzero exit, oversized or unparseable output means
    ``error``; a triple-set difference means ``fail`` with counts only.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import oxigraph_oracle, procutil
from .result import EXIT_CONFIG, Result, StageError

MORPH_KGC_ENV = "SXC_MORPH_KGC_PYTHON"
PINNED_VERSION = "2.11.0"
TIMEOUT_S = 120
MAX_OUTPUT_BYTES = 16 * 1024 * 1024
MAX_TRIPLES = 100_000

_PREFIXES = """@prefix rr: <http://www.w3.org/ns/r2rml#> .
@prefix rml: <http://semweb.mmlab.be/ns/rml#> .
@prefix ql: <http://semweb.mmlab.be/ns/ql#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <https://example.org/sxc#> .
"""

# Synthetic cases authored for this repository (no upstream corpus files:
# kg-construct/rml-core test cases are CC-BY-SA-4.0). Each case is
# (data filename, data text, mapping text, expected N-Triples lines).
CASES = {
    "csv_hierarchy": (
        "nodes.csv",
        "id,name,parent\n1,root,\n2,child,1\n3,leaf,2\n",
        _PREFIXES + """
<#NodeMap> a rr:TriplesMap ;
  rml:logicalSource [ rml:source "nodes.csv" ; rml:referenceFormulation ql:CSV ] ;
  rr:subjectMap [ rr:template "https://example.org/sxc#node/{id}" ; rr:class ex:Node ] ;
  rr:predicateObjectMap [ rr:predicate ex:name ; rr:objectMap [ rml:reference "name" ] ] ;
  rr:predicateObjectMap [ rr:predicate ex:parent ;
    rr:objectMap [ rr:template "https://example.org/sxc#node/{parent}" ] ] .
""",
        [
            '<https://example.org/sxc#node/1> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Node> .',
            '<https://example.org/sxc#node/1> <https://example.org/sxc#name> "root" .',
            '<https://example.org/sxc#node/2> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Node> .',
            '<https://example.org/sxc#node/2> <https://example.org/sxc#name> "child" .',
            '<https://example.org/sxc#node/2> <https://example.org/sxc#parent> <https://example.org/sxc#node/1> .',
            '<https://example.org/sxc#node/3> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Node> .',
            '<https://example.org/sxc#node/3> <https://example.org/sxc#name> "leaf" .',
            '<https://example.org/sxc#node/3> <https://example.org/sxc#parent> <https://example.org/sxc#node/2> .',
        ],
    ),
    "json_typed_literal": (
        "stock.json",
        '[{"part": "p1", "qty": 5}, {"part": "p2", "qty": 0}]\n',
        _PREFIXES + """
<#StockMap> a rr:TriplesMap ;
  rml:logicalSource [ rml:source "stock.json" ; rml:referenceFormulation ql:JSONPath ;
    rml:iterator "$[*]" ] ;
  rr:subjectMap [ rr:template "https://example.org/sxc#part/{part}" ; rr:class ex:Part ] ;
  rr:predicateObjectMap [ rr:predicate ex:qty ;
    rr:objectMap [ rml:reference "qty" ; rr:datatype xsd:integer ] ] .
""",
        [
            '<https://example.org/sxc#part/p1> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Part> .',
            '<https://example.org/sxc#part/p1> <https://example.org/sxc#qty> "5"^^<http://www.w3.org/2001/XMLSchema#integer> .',
            '<https://example.org/sxc#part/p2> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Part> .',
            '<https://example.org/sxc#part/p2> <https://example.org/sxc#qty> "0"^^<http://www.w3.org/2001/XMLSchema#integer> .',
        ],
    ),
    "csv_join": (
        "orders.csv",
        "order_id,part_id\n10,p1\n11,p2\n",
        _PREFIXES + """
<#OrderMap> a rr:TriplesMap ;
  rml:logicalSource [ rml:source "orders.csv" ; rml:referenceFormulation ql:CSV ] ;
  rr:subjectMap [ rr:template "https://example.org/sxc#order/{order_id}" ; rr:class ex:Order ] ;
  rr:predicateObjectMap [ rr:predicate ex:forPart ;
    rr:objectMap [ rr:template "https://example.org/sxc#part/{part_id}" ] ] .
""",
        [
            '<https://example.org/sxc#order/10> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Order> .',
            '<https://example.org/sxc#order/10> <https://example.org/sxc#forPart> <https://example.org/sxc#part/p1> .',
            '<https://example.org/sxc#order/11> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Order> .',
            '<https://example.org/sxc#order/11> <https://example.org/sxc#forPart> <https://example.org/sxc#part/p2> .',
        ],
    ),
}

_RML12_PREFIXES = """@prefix rml: <http://w3id.org/rml/> .
@prefix ex: <https://example.org/sxc#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""

CASES["csv_reifying_map"] = (
    "claims.csv",
    "id,name,certainty\n1,root,0.9\n",
    _RML12_PREFIXES + """
<#Base> a rml:NonAssertedTriplesMap ;
  rml:logicalSource [ rml:source "claims.csv" ; rml:referenceFormulation rml:CSV ] ;
  rml:subjectMap [ rml:template "https://example.org/sxc#node/{id}" ] ;
  rml:predicateObjectMap [ rml:predicate ex:name ; rml:objectMap [ rml:reference "name" ] ] .
<#Claim> a rml:TriplesMap ;
  rml:logicalSource [ rml:source "claims.csv" ; rml:referenceFormulation rml:CSV ] ;
  rml:subjectMap [ rml:template "https://example.org/sxc#claim/{id}" ] ;
  rml:reifyingMap <#Base> ;
  rml:predicateObjectMap [ rml:predicate ex:certainty ;
    rml:objectMap [ rml:reference "certainty" ; rml:datatype xsd:decimal ] ] .
""",
    [
        '<https://example.org/sxc#claim/1> <http://www.w3.org/1999/02/22-rdf-syntax-ns#reifies> '
        '<<( <https://example.org/sxc#node/1> <https://example.org/sxc#name> "root" )>> .',
        '<https://example.org/sxc#claim/1> <https://example.org/sxc#certainty> '
        '"0.9"^^<http://www.w3.org/2001/XMLSchema#decimal> .',
    ],
)
CASES["csv_directional_literal"] = (
    "labels.csv",
    "id,label\n1,hello\n",
    _RML12_PREFIXES + """
<#Node> a rml:TriplesMap ;
  rml:logicalSource [ rml:source "labels.csv" ; rml:referenceFormulation rml:CSV ] ;
  rml:subjectMap [ rml:template "https://example.org/sxc#node/{id}" ] ;
  rml:predicateObjectMap [ rml:predicate ex:label ;
    rml:objectMap [ rml:reference "label" ; rml:language "ar" ; rml:direction "rtl" ] ] .
""",
    [
        '<https://example.org/sxc#node/1> <https://example.org/sxc#label> "hello"@ar--rtl .',
    ],
)


def _probe(python: str) -> str | None:
    """The morph_kgc version importable by `python`, or None."""
    try:
        proc = subprocess.run(
            [python, "-c",
             "import importlib.metadata as m; print(m.version('morph-kgc'))"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    version = proc.stdout.strip()
    return version or None


def interpreter(env=None) -> tuple[str, str] | None:
    """(python, morph-kgc version) for the oracle, or None when unavailable."""
    env = os.environ if env is None else env
    configured = env.get(MORPH_KGC_ENV)
    candidates = []
    if configured:
        resolved = procutil.which(configured)
        if resolved:
            candidates.append(resolved)
    elif sys.executable:
        candidates.append(sys.executable)
    for candidate in candidates:
        version = _probe(candidate)
        if version:
            return candidate, version
    return None


def available(env=None) -> bool:
    return interpreter(env) is not None


def normalize_ntriples(text: str) -> set[str]:
    """Sorted-set normalization: strip, drop blanks/comments, require the
    terminating dot. Blank-node labels are kept verbatim, so cases that
    would generate blank nodes cannot pass by accident."""
    triples = set()
    # N-Triples delimiters are CR and LF. Unicode line separators may be literal data.
    for line in text.replace("\r", "\n").split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.endswith("."):
            raise ValueError("unterminated_triple")
        triples.add(stripped)
        if len(triples) > MAX_TRIPLES:
            raise ValueError("too_many_triples")
    return triples


def materialize(python: str, data_name: str, data_text: str, mapping_text: str) -> set[str]:
    """Run one case through Morph-KGC; raise ValueError with a reason code."""
    with tempfile.TemporaryDirectory(prefix="sxc-morph-kgc-") as tmp:
        root = Path(tmp)
        (root / data_name).write_text(data_text, encoding="utf-8", newline="\n")
        (root / "mapping.ttl").write_text(mapping_text, encoding="utf-8", newline="\n")
        (root / "config.ini").write_text(
            "[CONFIGURATION]\noutput_file=out.nt\noutput_format=N-TRIPLES\n"
            "number_of_processes=1\n\n[DataSource1]\nmappings=mapping.ttl\n",
            encoding="utf-8", newline="\n",
        )
        try:
            proc = subprocess.run(
                [python, "-m", "morph_kgc", "config.ini"],
                cwd=root, capture_output=True, text=True, timeout=TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("morph_kgc_timeout") from None
        except OSError:
            raise ValueError("morph_kgc_unavailable") from None
        if proc.returncode != 0:
            raise ValueError("morph_kgc_failed")
        out = root / "out.nt"
        if not out.is_file():
            raise ValueError("morph_kgc_no_output")
        raw = out.read_bytes()
        if len(raw) > MAX_OUTPUT_BYTES:
            raise ValueError("morph_kgc_output_too_large")
        return normalize_ntriples(raw.decode("utf-8"))


# This case is meaningful only with graph comparison. A producer chooses its own
# blank-node labels. Both predicates must still share the very same subject.
_GRAPH_CASES = {
    "csv_blank_node": (
        "part.csv",
        "id,name\np1,bolt\n",
        _PREFIXES + """
<#AnonymousPart> a rr:TriplesMap ;
  rml:logicalSource [ rml:source "part.csv" ; rml:referenceFormulation ql:CSV ] ;
  rr:subjectMap [ rr:template "node{id}" ; rr:termType rr:BlankNode ; rr:class ex:Part ] ;
  rr:predicateObjectMap [ rr:predicate ex:name ; rr:objectMap [ rml:reference "name" ] ] .
""",
        [
            '_:part <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://example.org/sxc#Part> .',
            '_:part <https://example.org/sxc#name> "bolt" .',
        ],
    )
}


def compare_triples(actual: set[str], expected: set[str], *, rdf_isomorphic: bool = False) -> tuple[str, dict]:
    """Keep lexical diagnostics even when the RDFC-1.0 result decides the verdict."""
    detail = {"lexical_equal": actual == expected, "expected_triples": len(expected),
              "actual_triples": len(actual)}
    if not rdf_isomorphic:
        if actual == expected:
            return "pass", {"triples": len(expected)}
        return "fail", {"expected_triples": len(expected), "actual_triples": len(actual),
                        "missing": len(expected - actual), "unexpected": len(actual - expected)}
    try:
        lhs = oxigraph_oracle.canonical_nquads("\n".join(sorted(actual)), ntriples=True)
        rhs = oxigraph_oracle.canonical_nquads("\n".join(sorted(expected)), ntriples=True)
    except ValueError:
        return "error", dict(detail, reason="ntriples_canonicalization_failed")
    if lhs is None or rhs is None:
        return "not_run", dict(detail, reason="pyoxigraph_unavailable")
    return ("pass" if lhs == rhs else "fail"), dict(detail, graph_equal=lhs == rhs)


def evaluate(env=None, *, rdf_isomorphic: bool = False) -> Result:
    cases = {**CASES, **_GRAPH_CASES} if rdf_isomorphic else CASES
    res = Result("morph_kgc")
    found = interpreter(env)
    if found is None:
        for case_id in cases:
            res.add(f"morph_kgc:{case_id}", "not_run", "", reason="morph_kgc_unavailable",
                    pinned_version=PINNED_VERSION)
        res.next_safe_action = (
            f"install morph-kgc=={PINNED_VERSION} in a separate environment and set "
            f"{MORPH_KGC_ENV} to that Python, then rerun morph-kgc"
        )
    else:
        python, version = found
        for case_id, (data_name, data_text, mapping_text, expected) in cases.items():
            try:
                actual = materialize(python, data_name, data_text, mapping_text)
            except ValueError as exc:
                reason = str(exc)
                status = "not_run" if reason in ("morph_kgc_timeout", "morph_kgc_unavailable") else "error"
                res.add(f"morph_kgc:{case_id}", status, "", reason=reason,
                        morph_kgc_version=version)
                continue
            status, detail = compare_triples(actual, set(expected), rdf_isomorphic=rdf_isomorphic)
            res.add(f"morph_kgc:{case_id}", status, "", morph_kgc_version=version, **detail)
            if detail.get("reason") == "pyoxigraph_unavailable":
                res.next_safe_action = "install the pinned pyoxigraph in the harness environment and rerun morph-kgc"
    res.inputs = {"morph_kgc": {"pinned_version": PINNED_VERSION, "cases": sorted(cases),
                                "corpus": "synthetic (upstream RML test cases are CC-BY-SA-4.0, not vendored)"}}
    res.not_proven = [
        "Synthetic cases check the materialization oracle wiring only; they do not prove a production mapping.",
        "Morph-KGC is an external optional process; its absence is not_run, never a pass.",
    ]
    if rdf_isomorphic:
        res.inputs["morph_kgc"]["comparison"] = "rdfc-1.0"
        res.not_proven.append("RDFC-1.0 checks graph equality for the fixtures only. It does not infer OWL entailment.")
    else:
        res.not_proven.append("Lexical mode keeps blank-node labels verbatim. Use --rdf-isomorphic for graph equality.")
    return res


def prepare_run(args, out):
    if getattr(args, "config", None) is not None or getattr(args, "spec", None) is not None:
        raise StageError("morph-kgc uses only fixed synthetic cases", EXIT_CONFIG)


def run(cfg=None, args=None, out=None):
    if cfg is not None:
        raise StageError("morph-kgc rejects configuration", EXIT_CONFIG)
    if args is not None:
        prepare_run(args, out)
    return evaluate(rdf_isomorphic=bool(getattr(args, "rdf_isomorphic", False)))
