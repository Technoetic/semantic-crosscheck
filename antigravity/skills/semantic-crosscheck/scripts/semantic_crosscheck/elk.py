"""ELK as a second OWL reasoner, cross-checked against HermiT (v0.48.0, real CLI since v0.53.0).

Why: ELK (https://github.com/liveontologies/elk-reasoner, Apache-2.0) is a
consequence-based reasoner for the OWL 2 EL profile. On a large EL hierarchy it
classifies in seconds where HermiT's tableau search can take minutes or exhaust
memory. SXC keeps HermiT as the reference reasoner and adds ELK as an oracle:
when owl_profile says the generated ontology is EL, ELK's subsumptions are
compared with the asserted subclass axioms and any inference beyond them is
reported, never silently resolved in ELK's favour.

The real ELK 0.6.0 CLI (verified against the pinned distribution in CI) is::

    java -jar elk.jar -i ontology.ofn -c -q -o taxonomy.ofn

It reads OWL functional syntax only (not the RDF/XML owl.save_ontology writes),
so ``functional_text`` exports the generated ontology -- TBox and ABox, the
same axioms owl.build constructs for HermiT -- in functional syntax with full
IRIs (prefixed names cannot carry the ``node/`` individual namespace). The
taxonomy output lists direct parents only (``SubClassOf`` between named
classes, ``EquivalentClasses`` groups, unsatisfiable classes equivalent to
``owl:Nothing``, and an inconsistent ontology as ``owl:Thing`` equivalent to
``owl:Nothing``); ``parse_taxonomy`` turns that into the full subsumption
closure, the unsatisfiable classes and the consistency answer.

Availability is fail-closed: no executable means ``not_run``; a nonzero exit,
a missing taxonomy file or an unparsable taxonomy means ``error``. ELK never
changes a HermiT verdict on its own.
"""

import os
import re
import subprocess
import tempfile
from pathlib import Path

from . import naming, procutil

ELK_JAR_ENV = "SXC_ELK_JAR"
JAVA_ENV = "SXC_JAVA"
TIMEOUT_S = 120
THING = "http://www.w3.org/2002/07/owl#Thing"
NOTHING = "http://www.w3.org/2002/07/owl#Nothing"

# Defined-class kinds whose expression stays inside OWL 2 EL (owl.definition):
# existential restrictions only, no Inverse. owl_profile routes exactly the
# ontologies without complement and without inverse kinds to ELK.
_EL_KINDS = ("has_child", "contains_class", "class_with_child")


class ElkUnavailable(Exception):
    """No ELK executable is configured or it cannot be run."""


def executable(env=None) -> list[str] | None:
    """The command prefix that runs ELK, or None when it is not configured.

    ``SXC_ELK_JAR`` (an absolute path to the ELK jar) wins and runs through
    the Java named by ``SXC_JAVA`` or found on PATH; otherwise an ``elk``
    command on PATH is used and must accept the ELK CLI arguments
    (``-i/-c/-q/-o``). A relative jar path is refused: it would depend on
    the caller's working directory. Lookups never search the current
    directory.
    """
    env = os.environ if env is None else env
    jar = env.get(ELK_JAR_ENV)
    if jar:
        if not (os.path.isabs(jar) and os.path.isfile(jar)):
            return None
        java = env.get(JAVA_ENV)
        if java and os.path.isfile(java):
            return [java, "-jar", jar]
        found = procutil.which("java")
        return [found, "-jar", jar] if found else None
    found = procutil.which("elk")
    return [found] if found else None


def functional_text(cfg, graph) -> str:
    """The generated ontology (owl.build's axioms) in OWL functional syntax.

    Only the EL fragment is exported: subclass axioms, pairwise disjointness,
    the transitive closure property with its edge sub-property, domain/range,
    defined classes of the EL kinds, and the ABox (class assertions and edge
    assertions, individuals named ``<iri>node/n<i>`` exactly as owl.build
    names them). A configuration outside that fragment (``no_children``
    complement, inverse defined kinds) raises ValueError instead of exporting
    a different ontology than HermiT reasons over; owl_profile.route keeps
    such configurations away from ELK in the first place.
    """
    o = cfg.ontology
    if o.no_children:
        raise ValueError("ontology.no_children is OWL 2 DL, not EL; ELK cannot classify it")
    bad = sorted({d.kind for d in o.defined if d.kind not in _EL_KINDS})
    if bad:
        raise ValueError(f"defined kinds {bad} use Inverse(edge), which OWL 2 EL forbids")
    h = cfg.hierarchies[o.hierarchy]
    base = o.iri or naming.DEFAULT_IRI

    def iri(name):
        return f"<{base}{name}>"

    node_cls = iri(h.node)
    classes = {value: iri(name) for value, name in o.classes.items()}
    edge = iri(naming.owl_edge_property(h.name))
    closure = iri(naming.owl_closure_property(h.name))
    lines = [f"Ontology(<{base.rstrip('#/')}>"]
    lines.append(f"Declaration(Class({node_cls}))")
    for cls in classes.values():
        lines.append(f"Declaration(Class({cls}))")
    for d in o.defined:
        lines.append(f"Declaration(Class({iri(d.name)}))")
    lines.append(f"Declaration(ObjectProperty({edge}))")
    lines.append(f"Declaration(ObjectProperty({closure}))")
    for cls in classes.values():
        lines.append(f"SubClassOf({cls} {node_cls})")
    if len(classes) > 1:
        lines.append(f"DisjointClasses({' '.join(classes.values())})")
    lines.append(f"TransitiveObjectProperty({closure})")
    lines.append(f"SubObjectPropertyOf({edge} {closure})")
    lines.append(f"ObjectPropertyDomain({edge} {node_cls})")
    lines.append(f"ObjectPropertyRange({edge} {node_cls})")
    for d in o.defined:
        if d.kind == "has_child":
            expr = f"ObjectIntersectionOf({node_cls} ObjectSomeValuesFrom({edge} <{THING}>))"
        elif d.kind == "contains_class":
            expr = f"ObjectIntersectionOf({node_cls} ObjectSomeValuesFrom({closure} {classes[d.cls]}))"
        else:  # class_with_child
            expr = f"ObjectIntersectionOf({classes[d.cls]} ObjectSomeValuesFrom({edge} <{THING}>))"
        lines.append(f"EquivalentClasses({iri(d.name)} {expr})")
    individuals = {}

    def individual(key):
        if key not in individuals:
            individuals[key] = iri(f"node/n{len(individuals)}")
            lines.append(f"Declaration(NamedIndividual({individuals[key]}))")
        return individuals[key]

    for key, values in graph.nodes.items():
        ind = individual(key)
        asserted = [classes[v] for v in sorted(values) if v in classes] or [node_cls]
        for cls in asserted:
            lines.append(f"ClassAssertion({cls} {ind})")
    for key in graph.outside():
        individual(key)
    for parent, child in graph.edges:
        lines.append(f"ObjectPropertyAssertion({edge} {individual(parent)} {individual(child)})")
    lines.append(")")
    return "\n".join(lines) + "\n"


_SUBCLASS = re.compile(r"^SubClassOf\(<([^>]*)> <([^>]*)>\)$")
_EQUIVALENT = re.compile(r"^EquivalentClasses\((.*)\)$")
_IRI = re.compile(r"<([^>]*)>")


def parse_taxonomy(text: str) -> dict:
    """ELK's taxonomy file as {"subsumptions", "unsatisfiable", "consistent"}.

    The taxonomy lists direct parents and equivalence groups only, so the
    subsumptions are the reachability closure over both, with reflexive pairs
    and pairs touching owl:Thing/owl:Nothing removed. Classes equivalent to
    owl:Nothing are the unsatisfiable ones; owl:Thing equivalent to
    owl:Nothing means the ontology is inconsistent. A line that is neither a
    declaration nor one of the two axiom forms raises ValueError: silently
    ignoring taxonomy content could hide subsumptions.
    """
    parents = {}
    groups = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("Ontology(", "Declaration(", ")")):
            continue
        match = _SUBCLASS.match(line)
        if match:
            parents.setdefault(match.group(1), set()).add(match.group(2))
            continue
        match = _EQUIVALENT.match(line)
        if match:
            members = _IRI.findall(match.group(1))
            if len(members) != len(match.group(1).split()):
                raise ValueError(f"unparsable EquivalentClasses line: {line[:80]}")
            groups.append(members)
            continue
        raise ValueError(f"unparsable taxonomy line: {line[:80]}")
    unsatisfiable = set()
    consistent = True
    for members in groups:
        if NOTHING in members:
            unsatisfiable.update(m for m in members if m not in (NOTHING, THING))
            if THING in members:
                consistent = False
        for member in members:
            parents.setdefault(member, set()).update(m for m in members if m != member)
    subsumptions = set()
    for start in parents:
        seen, stack = set(), list(parents[start])
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            stack.extend(parents.get(node, ()))
        for sup in seen:
            if sup != start and THING not in (start, sup) and NOTHING not in (start, sup):
                subsumptions.add((start, sup))
    return {"subsumptions": subsumptions, "unsatisfiable": sorted(unsatisfiable),
            "consistent": consistent}


def classify(ontology_path, exe=None, *, timeout: int = TIMEOUT_S,
             runner=subprocess.run) -> dict:
    """{"status": "pass" | "not_run" | "error", "subsumptions": set,
    "unsatisfiable": [...], "consistent": bool | None, "reason": str}.

    Runs the real ELK CLI on a functional-syntax ontology file and parses the
    taxonomy it writes. ``pass`` means ELK ran and its taxonomy parsed; it
    says nothing about agreement with HermiT (see crosscheck). ``not_run``
    covers a missing executable and a timeout; ``error`` covers a nonzero
    exit, a missing taxonomy file or an unparsable taxonomy.
    """
    exe = executable() if exe is None else exe
    empty = {"subsumptions": set(), "unsatisfiable": [], "consistent": None}
    if not exe:
        return {"status": "not_run", **empty,
                "reason": "no ELK executable: set SXC_ELK_JAR or put elk on PATH"}
    with tempfile.TemporaryDirectory(prefix="sxc_elk_") as tmp:
        taxonomy = Path(tmp) / "taxonomy.ofn"
        command = [*exe, "-i", str(ontology_path), "-c", "-q", "-o", str(taxonomy)]
        try:
            completed = runner(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"status": "not_run", **empty, "reason": f"ELK timed out after {timeout}s"}
        except OSError as e:
            return {"status": "error", **empty, "reason": type(e).__name__}
        if completed.returncode != 0:
            return {"status": "error", **empty,
                    "reason": f"ELK exited with status {completed.returncode}"}
        if not taxonomy.is_file():
            return {"status": "error", **empty, "reason": "ELK wrote no taxonomy file"}
        try:
            parsed = parse_taxonomy(taxonomy.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return {"status": "error", **empty, "reason": f"unparsable taxonomy: {e}"}
    return {"status": "pass", **parsed, "reason": ""}


def classify_text(ontology_text: str, exe=None, **kwargs) -> dict:
    """classify() on functional-syntax ontology text: writes it to a private
    temporary file (removed afterwards) and classifies that file."""
    with tempfile.TemporaryDirectory(prefix="sxc_elk_") as tmp:
        path = Path(tmp) / "ontology.ofn"
        path.write_text(ontology_text, encoding="utf-8")
        return classify(path, exe, **kwargs)


def crosscheck(elk_subsumptions, hermit_subsumptions) -> dict:
    """Agreement between ELK's subsumptions and HermiT's.

    {"agree": bool, "elk_only": [...], "hermit_only": [...]}. The two sets
    are compared as plain (sub, super) IRI pairs; an empty pair of sets
    agrees. A disagreement is a report item, never a verdict change: the
    caller decides what it means for the run.
    """
    elk, hermit = set(elk_subsumptions), set(hermit_subsumptions)
    return {"agree": elk == hermit,
            "elk_only": sorted(elk - hermit),
            "hermit_only": sorted(hermit - elk)}
