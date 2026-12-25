"""SHACL 1.2 Profiling / Inference Rules declaration audit (experimental, opt-in).

The W3C Data Shapes Working Group's SHACL 1.2 Profiling and Inference Rules
documents are Working Drafts, not Recommendations:

- https://www.w3.org/TR/2026/WD-shacl12-profiling-20261123/
- https://www.w3.org/TR/2026/WD-shacl12-inference-rules-20261215/

Notice: this module is an original implementation informed by those drafts
under the W3C Document License 2023
(https://www.w3.org/copyright/document-license-2023/). No specification text
is reproduced or vendored here, and nothing in this stage claims SHACL 1.2
conformance: it audits a strict version 1 JSON *declaration* of a shapes
graph packaging (profiles, their imports, the shapes each profile defines and
uses, inference rules and the triples they produced, and node-expression
evaluation coverage), so packaging and provenance mistakes surface before any
engine runs.

What transfers from the drafts, as declaration discipline only:

- Profiling separates the shapes graph packaging (profile declarations and
  imports) from the shapes themselves, so an import of an undeclared profile,
  an import cycle, or a shape used but defined nowhere is a declaration
  finding, not an engine surprise.
- Inference Rules provenance (``sh:sourceRule``) records which rule produced
  which inferred triples; a rule that produced triples without naming its
  source rule has no provenance, and that is reported as its own finding.
- Node-expression coverage is recorded in the oracle-ledger status vocabulary
  (``accepted`` / ``findings`` / ``refused`` / ``not_run`` /
  ``engine_failure``) so an engine failure is never read as a verdict and a
  ``not_run`` expression is never read as coverage.

A passing audit proves the declaration is internally consistent. It does not
prove the shapes graph conforms to SHACL 1.2, that any rule is sound, or that
an inferred triple is true.
"""

import json
from pathlib import Path

from .oracle_ledger import STATUSES
from .result import EXIT_CONFIG, Result, StageError

SCHEMA = 1
MAX_PROFILES = 1000
MAX_RULES = 10000
MAX_EXPRESSIONS = 10000
MAX_NAMES = 10000
MAX_TEXT = 512
MAX_DECLARATION_BYTES = 16 * 1024 * 1024

_PROFILE_KEYS = {"id", "imports", "shapes_defined", "shapes_used"}
_RULE_KEYS = {"id", "source_rule", "produced_triples"}
_EXPRESSION_KEYS = {"id", "status"}


class DeclarationError(ValueError):
    """A declaration document that does not match the strict version 1 shape."""


def _text(value, field):
    if not isinstance(value, str) or not value or len(value) > MAX_TEXT \
            or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in value):
        raise DeclarationError(f"{field}: expected a non-empty string of at most {MAX_TEXT} characters")
    return value


def _names(value, field):
    if not isinstance(value, list) or len(value) > MAX_NAMES:
        raise DeclarationError(f"{field}: expected a list of at most {MAX_NAMES} names")
    names = [_text(item, field) for item in value]
    if len(set(names)) != len(names):
        raise DeclarationError(f"{field}: duplicate names are not a declaration")
    return names


def _profiles(value):
    if not isinstance(value, list) or len(value) > MAX_PROFILES:
        raise DeclarationError(f"profiles: expected a list of at most {MAX_PROFILES} profiles")
    profiles = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != _PROFILE_KEYS:
            raise DeclarationError("profile: expected exactly id, imports, shapes_defined and shapes_used")
        profile_id = _text(item["id"], "profile id")
        if profile_id in profiles:
            raise DeclarationError(f"profile: duplicate id {profile_id}")
        profiles[profile_id] = {
            "id": profile_id,
            "imports": _names(item["imports"], "imports"),
            "shapes_defined": _names(item["shapes_defined"], "shapes_defined"),
            "shapes_used": _names(item["shapes_used"], "shapes_used"),
        }
    return profiles


def _rules(value):
    if not isinstance(value, list) or len(value) > MAX_RULES:
        raise DeclarationError(f"inference_rules: expected a list of at most {MAX_RULES} rules")
    rules = []
    seen = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != _RULE_KEYS:
            raise DeclarationError("inference rule: expected exactly id, source_rule and produced_triples")
        rule_id = _text(item["id"], "rule id")
        if rule_id in seen:
            raise DeclarationError(f"inference rule: duplicate id {rule_id}")
        seen.add(rule_id)
        source = item["source_rule"]
        if source is not None:
            source = _text(source, "source_rule")
        produced = item["produced_triples"]
        if isinstance(produced, bool) or not isinstance(produced, int) or produced < 0:
            raise DeclarationError("produced_triples: expected a non-negative integer")
        rules.append({"id": rule_id, "source_rule": source, "produced_triples": produced})
    return rules


def _expressions(value):
    if not isinstance(value, list) or len(value) > MAX_EXPRESSIONS:
        raise DeclarationError(f"node_expressions: expected a list of at most {MAX_EXPRESSIONS} expressions")
    expressions = []
    seen = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != _EXPRESSION_KEYS:
            raise DeclarationError("node expression: expected exactly id and status")
        expr_id = _text(item["id"], "node expression id")
        if expr_id in seen:
            raise DeclarationError(f"node expression: duplicate id {expr_id}")
        seen.add(expr_id)
        if item["status"] not in STATUSES:
            raise DeclarationError(f"status: expected one of {', '.join(STATUSES)}")
        expressions.append({"id": expr_id, "status": item["status"]})
    return expressions


def validate_declaration(document):
    """Validate a parsed declaration; returns profiles (by id), rules and expressions."""
    if not isinstance(document, dict) or set(document) != {"schema", "profiles",
                                                           "inference_rules", "node_expressions"}:
        raise DeclarationError("declaration: expected exactly schema, profiles, "
                               "inference_rules and node_expressions")
    if document["schema"] != SCHEMA:
        raise DeclarationError(f"schema: expected {SCHEMA}")
    return (_profiles(document["profiles"]), _rules(document["inference_rules"]),
            _expressions(document["node_expressions"]))


def audit(profiles, rules, expressions):
    """Declaration findings: imports, shape definition/use, provenance, coverage."""
    unknown_imports = sorted({imp for p in profiles.values() for imp in p["imports"]
                              if imp not in profiles})
    # Import cycles: iterative DFS over declared profiles only.
    cycles = []
    state = {}  # id -> 1 visiting, 2 done
    for root in profiles:
        if state.get(root):
            continue
        stack = [(root, iter(profiles[root]["imports"]))]
        state[root] = 1
        path = [root]
        while stack:
            node, edges = stack[-1]
            advanced = False
            for nxt in edges:
                if nxt not in profiles or state.get(nxt) == 2:
                    continue
                if state.get(nxt) == 1:
                    cycles.append(nxt)
                    continue
                state[nxt] = 1
                path.append(nxt)
                stack.append((nxt, iter(profiles[nxt]["imports"])))
                advanced = True
                break
            if not advanced:
                state[node] = 2
                stack.pop()
                path.pop()
    defined = {shape for p in profiles.values() for shape in p["shapes_defined"]}
    used = {shape for p in profiles.values() for shape in p["shapes_used"]}
    # A shape defined by two profiles is ambiguous packaging, not reuse.
    owners = {}
    for p in profiles.values():
        for shape in p["shapes_defined"]:
            owners.setdefault(shape, []).append(p["id"])
    multiply_defined = sorted(shape for shape, ids in owners.items() if len(ids) > 1)
    without_provenance = sorted(r["id"] for r in rules
                                if r["produced_triples"] > 0 and r["source_rule"] is None)
    coverage = {status: 0 for status in STATUSES}
    for expr in expressions:
        coverage[expr["status"]] += 1
    return {
        "profiles": len(profiles),
        "unknown_imports": unknown_imports,
        "import_cycles": sorted(set(cycles)),
        "shapes_defined": len(defined),
        "shapes_used": len(used),
        "used_not_defined": sorted(used - defined),
        "defined_not_used": sorted(defined - used),
        "multiply_defined": multiply_defined,
        "rules": len(rules),
        "produced_triples": sum(r["produced_triples"] for r in rules),
        "rules_without_provenance": without_provenance,
        "node_expressions": len(expressions),
        "coverage": coverage,
    }


def _no_duplicates(pairs):
    document = {}
    for key, value in pairs:
        if key in document:
            raise DeclarationError(f"duplicate key: {key}")
        document[key] = value
    return document


def prepare_run(args, out):
    declaration = getattr(args, "declaration", None)
    if not declaration:
        raise StageError("shacl12-profile requires --declaration FILE", EXIT_CONFIG)
    source = Path(declaration)
    if out is not None:
        target = Path(out) / "shacl12_profile" / "result.json"
        if source.resolve() == target.resolve() or (source.exists() and target.exists()
                                                     and source.samefile(target)):
            raise StageError("diagnostic output aliases an input", EXIT_CONFIG)


def run(cfg, args, out):
    """Audit a SHACL 1.2 profile/inference declaration (Working Draft discipline only)."""
    res = Result("shacl12_profile")
    path = Path(args.declaration)
    try:
        raw = path.read_bytes()
    except OSError:
        raise StageError(f"--declaration {path.name}: no such file (check the path; nothing was run)",
                         EXIT_CONFIG) from None
    if len(raw) > MAX_DECLARATION_BYTES:
        res.add("shacl12_profile:schema", "fail", "", reason="declaration_too_large", bytes=len(raw))
        return res
    try:
        profiles, rules, expressions = validate_declaration(
            json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates))
    except (UnicodeDecodeError, json.JSONDecodeError, DeclarationError) as exc:
        res.add("shacl12_profile:schema", "fail", "", reason=type(exc).__name__)
        return res
    found = audit(profiles, rules, expressions)
    res.add("shacl12_profile:schema", "pass", "", profiles=found["profiles"],
            rules=found["rules"], node_expressions=found["node_expressions"])
    if found["unknown_imports"] or found["import_cycles"]:
        res.add("shacl12_profile:imports", "fail", "",
                unknown_imports=len(found["unknown_imports"]),
                import_cycles=len(found["import_cycles"]))
    else:
        res.add("shacl12_profile:imports", "pass", "", profiles=found["profiles"])
    if found["used_not_defined"] or found["multiply_defined"]:
        res.add("shacl12_profile:shapes", "fail", "",
                used_not_defined=len(found["used_not_defined"]),
                multiply_defined=len(found["multiply_defined"]),
                defined_not_used=len(found["defined_not_used"]))
    else:
        res.add("shacl12_profile:shapes", "pass", "",
                shapes_defined=found["shapes_defined"], shapes_used=found["shapes_used"],
                defined_not_used=len(found["defined_not_used"]))
    if found["rules_without_provenance"]:
        res.add("shacl12_profile:inference_provenance", "fail", "",
                rules_without_provenance=len(found["rules_without_provenance"]),
                produced_triples=found["produced_triples"])
    elif not found["rules"]:
        res.add("shacl12_profile:inference_provenance", "not_run", "", reason="no_rules_declared")
    else:
        res.add("shacl12_profile:inference_provenance", "pass", "",
                rules=found["rules"], produced_triples=found["produced_triples"])
    coverage = found["coverage"]
    if coverage["engine_failure"]:
        res.add("shacl12_profile:node_expression_coverage", "fail", "",
                engine_failure=coverage["engine_failure"], accepted=coverage["accepted"],
                not_run=coverage["not_run"])
    elif coverage["findings"] or coverage["refused"]:
        res.add("shacl12_profile:node_expression_coverage", "fail", "",
                findings=coverage["findings"], refused=coverage["refused"],
                accepted=coverage["accepted"], not_run=coverage["not_run"])
    elif coverage["not_run"] or not coverage["accepted"]:
        res.add("shacl12_profile:node_expression_coverage", "not_run", "",
                accepted=coverage["accepted"], not_run=coverage["not_run"],
                reason="no_accepted_expression" if not coverage["accepted"] else "expression_not_run")
    else:
        res.add("shacl12_profile:node_expression_coverage", "pass", "",
                accepted=coverage["accepted"])
    res.not_proven.append("SHACL 1.2 Profiling and Inference Rules are Working Drafts; "
                          "a consistent declaration is not SHACL 1.2 conformance and "
                          "provenance does not prove an inferred triple is true")
    return res
