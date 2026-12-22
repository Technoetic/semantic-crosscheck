"""Evidence kinds: what the two sides of a check are, for every check id of the pipeline stages and report.

A check's kind says who or what produced each side, not whether a side is right:

  authored      one side is the rows of a gold SQL file a person wrote, with no generated text in it
  recomputed    one side is recomputed from source rows by code that imports no generator module
  generated     both sides come from crosscheck.toml through generators, or one generated layer meets itself
  structural    one side only: a rule on the data, the configuration, the environment, the served model, the scope
  mutation      a V4 mutant check (what detected the mutant is recorded separately)
  unclassified  no rule matched; never counted as authored or recomputed

RULES is ordered and the first matching rule wins. There is no default row: an id no rule names is unclassified. An
id pattern is a tuple of id segments (a literal, a `<placeholder>` for one segment, or `*` for one or more segments),
so no pattern here is an id-shaped string; render_table() writes them the way docs/design.md section 6 does, and a
unit test keeps the table in docs/design.md section 8 equal to it.

The only kind a stage records is the kind of a gold query, which applies to `v1:<gold>` and `v2:<gold>:<stratum>`.
It can lower authored to generated, never raise anything (check_kind). V4 suite items take the same kinds
(item_kind); detection names the kind of the item that killed a mutant, and v4_violations finds a V4 check whose
detection does not follow from it. summarise() is the `evidence` key of report.json: every check of an included stage
counted once under its kind, and what verify's evidence object recorded about mutants, facets, zero rows and gold
text, read only when it has the expected shape (observation); render_md() and console_lines() write the report.md
section and the `  EVIDENCE  ` console lines from it. This module imports no engine module.
"""

import re
from dataclasses import dataclass

KINDS = ("authored", "recomputed", "generated", "structural", "mutation", "unclassified")
RULE_VERSION = 1
# A side that imports one of these at module level is not recomputed.
GENERATOR_MODULES = ("cube_gen", "closure", "shapes", "shape_q", "mutate", "owl")
ANY_STAGE = "any"
WILDCARD = "*"
GOLD_KINDS = ("authored", "generated")


@dataclass(frozen=True)
class Rule:
    """One registry row.

    stages: stage names as the command line spells them, or ("any",) for every stage in STAGES.
    ids: id patterns (tuples of segments); None means every id of these stages.
    recorded: the kind of a gold query recorded by verify may lower this row's kind (check_kind).
    module: for a recomputed row, the module that computes its independent side.
    """
    stages: tuple
    ids: tuple | None
    kind: str
    why: str
    note: str = ""
    recorded: bool = False
    module: str = ""


RULES = (
    Rule((ANY_STAGE,),
         (("stage",), ("data_revision", "stable"), ("data_revision", "current"), ("runtime_evidence", "stable"),
          ("runtime_evidence", "current")),
         "structural", "the stage run and its data and runtime revisions: one side"),
    Rule(("doctor", "demo", "cube", "semantic-preflight", "report"), None,
         "structural", "the environment, the demo load, the served model, an offline preflight, report bookkeeping: "
                       "one side"),
    Rule(("build",), (("shape", "<id>"), ("closure", "<h>"), ("rule_view", "<id>"), ("rule_subjects", "view")),
         "structural", "a rule on the source data, or the build's own outcome: one side"),
    Rule(("build",), (("closure_apply", "<h>"),),
         "generated", "the closure table against a recomputation by the same builder in the same transaction"),
    Rule(("reason",),
         (("shacl", "meta", "generated"), ("owl", "consistency"), ("owl", "explanation"), ("scope", "shacl"),
          ("scope", "owl"), ("v5", "witness", "<name>"), ("oops", "<code>"), ("oops", "scan")),
         "structural", "the generated shapes' syntax, the ontology's consistency, parts left out, synthetic graphs "
                       "the engine wrote, and an external pitfall scan's judgement on the generated ontology: one "
                       "side, not this data"),
    Rule(("reason",), (("shacl", "pair", "<id>"), ("shacl", "<id>"), ("shacl", "gold", "<id>"),
                       ("shacl", "astrea", "<id>"), ("shacl", "jena", "<group>"),
                       ("owl", "elk"), ("owl", "owlrl"), ("v5", "defined", "<name>"), ("v5", "closure", "<h>")),
         "generated", "both sides come from one shape entry or one ontology definition; the OWL closure is built by "
                      "the ontology generator and compared with the generated closure table (a second engine is "
                      "not an independent side)"),
    Rule(("verify",), (("v1", "<gold>"), ("v2", "<gold>", "<stratum>")),
         "authored", "one side is the rows of a gold SQL file a person wrote; authored says who wrote it, not that "
                     "it is right", note="generated when the gold SQL contains generated text, unclassified without "
                                         "a recorded gold kind", recorded=True),
    Rule(("verify",), (("v3", "closure_oracle", "<h>"),),
         "recomputed", "the raw edges recomputed in Python by code that imports no generator module",
         module="closure_oracle"),
    Rule(("verify",), (("v3", WILDCARD), ("v3w", WILDCARD)),
         "generated", "Cube against SQL built from the configuration by generator code (the measure filter, the "
                      "closure table), or Cube against Cube"),
    Rule(("verify",),
         (("v4", "suite"), ("scope", "v1"), ("scope", "v2"), ("scope", "v3"), ("scope", "v4"),
          ("scope", "gold", "<gold>"), ("gold_evidence", "<element>"), ("gold_lineage", "deployed_relations")),
         "structural", "scope, suite coverage, element evidence and deployed relation structure"),
    Rule(("verify",), (("v4", "<operator>", "<target>"),),
         "mutation", "a broken copy of the generated model served to the suite; pass means a suite item failed "
                     "against it"),
    Rule(("reason",), (("reason", "subset", "jena", "<group>"),),
         "generated", "the fast engine's accepted set checked as a subset of the reference oracle's accepted set "
                      "over one generated shape and data graph (a second engine is not an independent side)"),
    Rule(("decisions", "claims", "universes", "census", "impact", "error-report", "guardrail", "constant-sensitivity",
          "report-audit", "challenge", "signature", "pairs"),
         None,
         "structural", "an optional offline diagnostic contract over local declarations, files or receipts: one side"),
)
STAGES = frozenset(s for rule in RULES for s in rule.stages if s != ANY_STAGE)


def _stage(stage: str) -> str:
    return stage.replace("_", "-")


def _matches(pattern: tuple, segments: list) -> bool:
    if not all(segments):
        return False
    if pattern and pattern[-1] == WILDCARD:
        head = pattern[:-1]
        if len(segments) <= len(head):
            return False
    elif len(segments) != len(pattern):
        return False
    else:
        head = pattern
    for want, got in zip(head, segments):
        if not want.startswith("<") and want != got:
            return False
    return True


def rule_of(stage: str, check_id: str) -> Rule | None:
    """The first rule naming this check id in this stage, or None (the id is unclassified)."""
    stage = _stage(stage)
    if stage not in STAGES or not isinstance(check_id, str):
        return None
    segments = check_id.split(":")
    for rule in RULES:
        if ANY_STAGE not in rule.stages and stage not in rule.stages:
            continue
        if rule.ids is None or any(_matches(p, segments) for p in rule.ids):
            return rule
    return None


def kind_of(stage: str, check_id: str) -> str:
    """The registry kind of a check id (a gold query's recorded kind is applied by check_kind)."""
    rule = rule_of(stage, check_id)
    return rule.kind if rule else "unclassified"


def gold_kinds(entries) -> tuple[dict, int]:
    """Gold id -> authored or generated from the gold entries a verify result recorded, and how many were overridden.

    authored only when the recorded kind is authored and generated_text is an empty list; generated otherwise. An
    entry recorded above what that allows (authored with generated text, or a value other than authored and
    generated) counts as generated and as overridden. Entries without a string id are left out, so their checks stay
    unclassified. A gold id recorded twice takes the lower kind.
    """
    kinds, overridden = {}, 0
    for entry in entries if isinstance(entries, list) else ():
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            continue
        recorded, text = entry.get("kind"), entry.get("generated_text")
        lineage = entry.get("lineage", "no_observed_dependency")
        if isinstance(text, list) and not text and lineage not in ("no_observed_dependency", "generated_dependency"):
            kind = "unclassified"
        elif recorded == "authored" and isinstance(text, list) and not text and lineage == "no_observed_dependency":
            kind = "authored"
        else:
            kind = "generated"
            overridden += recorded != "generated"
        previous = kinds.get(entry["id"])
        if "generated" in (previous, kind):
            kind = "generated"
        elif "unclassified" in (previous, kind):
            kind = "unclassified"
        kinds[entry["id"]] = kind
    return kinds, overridden


def check_kind(stage: str, check_id: str, golds: dict) -> str:
    """The kind a check counts as: the registry kind, lowered for v1/v2 by the gold kinds of gold_kinds().

    v1:<gold> and v2:<gold>:<stratum> take the gold's kind (generated for a value other than authored), and are
    unclassified when the gold has none. Every other check keeps its registry kind whatever golds says.
    """
    rule = rule_of(stage, check_id)
    if rule is None:
        return "unclassified"
    if not rule.recorded:
        return rule.kind
    recorded = golds.get(check_id.split(":")[1]) if isinstance(golds, dict) else None
    if recorded in (None, "unclassified"):
        return "unclassified"
    return "authored" if recorded == "authored" else "generated"


# ---- V4 suite items --------------------------------------------------------------------------------
def _gold_of(item_id: str) -> str | None:
    """The gold id of a gold suite item (v1:<gold> or v2:<gold>:<stratum>[<j>]), None for any other item."""
    segments = item_id.split(":") if isinstance(item_id, str) else []
    if segments and ((segments[0] == "v1" and len(segments) == 2) or (segments[0] == "v2" and len(segments) == 3)) \
            and all(segments[1:]):
        return segments[1]
    return None


def item_kind(item_id: str, golds: dict) -> str:
    """The kind of a V4 suite item: a gold item takes its gold's stored kind (unclassified when none is stored),
    a v3 item (chunk and null suffixes included) is generated, anything else is unclassified."""
    gold = _gold_of(item_id)
    if gold is not None:
        kind = golds.get(gold)
        return kind if kind in GOLD_KINDS else "unclassified"
    segments = item_id.split(":") if isinstance(item_id, str) else []
    if len(segments) > 1 and segments[0] == "v3" and all(segments[1:]):
        return "generated"
    return "unclassified"


def suite_rank(item_id: str, golds: dict) -> int:
    """0: authored gold items and gold items of unknown kind; 1: generated gold items; 2: every other item."""
    if _gold_of(item_id) is None:
        return 2
    return 1 if item_kind(item_id, golds) == "generated" else 0


def order_suite(items, golds: dict, key=lambda item: item[0]) -> list:
    """The suite items as a new list, stably sorted by suite_rank of key(item) (the item id).

    Authored gold items run first, so the first failing item tells whether a gold item detected a mutant. Without a
    generated gold the planned order (gold items, then v3 items) is unchanged.
    """
    return sorted(items, key=lambda item: suite_rank(key(item), golds))


# ---- V4 attribution --------------------------------------------------------------------------------
# What detected a mutant: the kind of the first suite item that failed against it. Exact for the replayed bindings
# only, and only because authored gold items run first (order_suite) and the suite stops at the first item that does
# not pass: generated_only means every replayed authored gold item ran and passed against the mutant.
DETECTIONS = ("authored", "generated_only", "unattributed", "none")
_DETECTION = {"authored": "authored", "generated": "generated_only", "unclassified": "unattributed"}
# Each selected mutant lands in exactly one bucket (the order of the keys in verify's evidence object).
MUTANT_BUCKETS = ("killed_authored", "killed_generated_only", "unattributed", "accepted", "survived", "not_judged",
                  "equivalent", "not_applicable")
_REMEDIES = {
    "measure_agg_to_max": "a gold query that returns one row per key of {m} cannot see this change, because the measure "
                          "cube holds one pre-aggregated row per key; add a gold query that aggregates {m} over more "
                          "than one key",
    "measure_filter_drop": "add a gold query, stratum or parameter set whose keys have source rows that the filter of "
                           "{m} excludes",
    "measure_normalization_drop": "add a gold query, stratum or parameter set whose keys have source rows that the "
                                  "filter of {m} excludes",
    "dated_shift_one_day": "add a parameter set whose date range starts or ends on a date with rows of {m}",
}
GENERIC_REMEDY = "add a gold query, stratum or parameter set that would detect it"


def detection(killed_by, golds: dict) -> str:
    """The detection of a V4 mutant from its killed_by item: authored, generated_only (a generated item), unattributed
    (an item of no known kind) or none (no item killed it)."""
    if not killed_by:
        return "none"
    return _DETECTION[item_kind(killed_by, golds)]


def remedy(operator: str, target: str) -> str:
    """What would let a gold query detect a mutant of this operator on this measure (the tail of its not_proven line)."""
    text = _REMEDIES.get(operator)
    return text.format(m="measures." + target) if text else GENERIC_REMEDY


def v4_violations(result) -> list:
    """V4 checks whose detection does not follow from their killing item: a missing detection, an authored detection
    whose killer is not an authored gold item (a v3 item above all), or any other mismatch. The gold kinds come from the
    result's own evidence object, lowered as report lowers them, so a recorded kind cannot raise a detection.

    result: a Result or its dictionary (a result.json). An empty list means no V4 pass can be read as a gold
    detection unless an authored gold item failed against the mutant."""
    data = result.to_dict() if callable(getattr(result, "to_dict", None)) else result
    data = data if isinstance(data, dict) else {}
    recorded = data.get("evidence")
    golds, _overridden = gold_kinds(recorded.get("gold") if isinstance(recorded, dict) else None)
    out = []
    for check in data.get("checks") or ():
        cid = check.get("id") if isinstance(check, dict) else None
        detail = check.get("detail") if isinstance(check, dict) else None
        if not isinstance(cid, str) or not isinstance(detail, dict) or "killed_by" not in detail:
            continue
        segments = cid.split(":")
        if len(segments) != 3 or segments[0] != "v4":
            continue
        killer, got = detail["killed_by"], detail.get("detection")
        wrong = got != detection(killer, golds)
        if got == "authored" and (not isinstance(killer, str) or killer.startswith("v3:")
                                  or item_kind(killer, golds) != "authored"):
            wrong = True
        if wrong:
            out.append(cid)
    return out


# ---- facets ----------------------------------------------------------------------------------------
# A facet is a part of a measure, hierarchy or class dimension that a gold query can compare. Its id names the
# generated Cube member it stands for, a whole cube (`<cube>.*`) or a join (`<cube>+<measure cube>`); the names follow
# naming.py (a unit test keeps them equal). The generated model holds no other joins: entity cubes have none of their
# own, a node entity joins its measures and the closure joins its ends and the measures declared with closure_join.
MUTATION_OPERATORS = ("closure_depth_shift", "closure_path_count_one", "closure_qty_single_path", "measure_filter_drop",
                      "measure_normalization_drop", "measure_agg_to_max", "dated_shift_one_day", "closure_join_swap",
                      "closure_end_swap")
FACET_REASONS = ("not_in_model", "no_values", "no_rows_compared", "gold_not_run", "generated_text", "filter_only",
                 "lineage_unresolved", "generated_dependency",
                 "no_gold_reads")
CLASS_ELEMENT = "ontology.class_column"
ANY_CUBE = "*"   # the cube of the class facet when no entity cube of the model holds the class column
_HIERARCHY_OPERATORS = {"closure_qty_single_path": "qty", "closure_path_count_one": "path_count",
                        "closure_depth_shift": "min_depth"}
_MEASURE_OPERATORS = {   # operator -> (applies to the measure, facet member of the measure cube)
    "measure_filter_drop": (lambda m: bool(m.filter), "value"),
    "measure_normalization_drop": (lambda m: bool(m.filter_normalized), "value"),
    "measure_agg_to_max": (lambda m: m.agg in ("sum", "count"), "value"),
    "dated_shift_one_day": (lambda m: bool(m.date_column), "ts"),
    "closure_join_swap": (lambda m: bool(m.closure_join), ""),
}


@dataclass(frozen=True)
class Facet:
    """kind member: compared when `member` is compared; cube: any member of `cube`; join: a member of `cube` together
    with `member` (the measure value). `cubes` must all be in the model, otherwise the facet's reason is not_in_model.
    Rows count as holding values through `member` (member, join) or any compared member of `cube` (cube)."""
    element: str
    id: str
    kind: str
    cube: str
    member: str
    cubes: tuple

    def compared(self, members) -> bool:
        cubes = {m.split(".", 1)[0] for m in members}
        if self.kind == "member":
            return self.member in members
        if self.kind == "cube":
            return self.cube in cubes
        return self.cube in cubes and self.member in members

    def value_members(self, members) -> list:
        """The members whose value_rows tell whether compared rows held a value of this facet."""
        if self.kind == "cube":
            return sorted(m for m in members if m.split(".", 1)[0] == self.cube)
        return [self.member] if self.member in members else []


def _measure_cube(m: str) -> str:
    return f"m_{m}"


def _closure(h: str) -> str:
    return f"{h}_closure"


def _only_hierarchy(cfg) -> str:
    return next(iter(cfg.hierarchies)) if len(cfg.hierarchies) == 1 else ""


def facets(cfg, model: dict | None = None) -> list[Facet]:
    """Every facet of the configuration, by element: measures, hierarchies, then ontology.class_column.

    The class facets are `<entity>.<class_column>` for every entity cube of the model whose dimensions hold the class
    column; without a model (configuration validation) for every entity. When no entity cube of the model holds it,
    one facet `*.<class_column>` stands for the class column (its cube `*` is never in a model, so its reason is
    not_in_model), so a configured class column is never left out of the facets."""
    out = []
    for m in cfg.measures.values():
        el, mc = f"measures.{m.name}", _measure_cube(m.name)
        value = f"{mc}.value"
        out.append(Facet(el, value, "member", mc, value, (mc,)))
        if m.date_column:
            out.append(Facet(el, f"{mc}.ts", "member", mc, f"{mc}.ts", (mc,)))
        h = _only_hierarchy(cfg)
        if m.closure_join and h:
            c = _closure(h)
            out.append(Facet(el, f"{c}+{mc}", "join", c, value, (c, mc)))
        node = cfg.entities.get(m.node) if m.node else None
        if node is not None and not m.date_column and len(node.key) == 1:
            out.append(Facet(el, f"{m.node}+{mc}", "join", m.node, value, (m.node, mc)))
    for h in cfg.hierarchies:
        el, c = f"hierarchies.{h}", _closure(h)
        for name in ("qty", "path_count", "min_depth", "max_depth", "pairs"):
            out.append(Facet(el, f"{c}.{name}", "member", c, f"{c}.{name}", (c,)))
        for end in (f"{h}_ancestor", f"{h}_descendant"):
            out.append(Facet(el, f"{end}.*", "cube", end, "", (end,)))
    column = cfg.ontology.class_column
    if column:
        dims = None
        if model is not None:
            dims = {c.get("name"): {d.get("name") for d in c.get("dimensions", [])} for c in model.get("cubes", [])}
        held = [e for e in cfg.entities if dims is None or column in dims.get(e, set())]
        for e in held:
            out.append(Facet(CLASS_ELEMENT, f"{e}.{column}", "member", e, f"{e}.{column}", (e,)))
        if not held:
            out.append(Facet(CLASS_ELEMENT, f"{ANY_CUBE}.{column}", "member", ANY_CUBE, f"{ANY_CUBE}.{column}",
                             (ANY_CUBE,)))
    return out


def operator_targets(cfg) -> list[tuple[str, str]]:
    """(operator, target) of every V4 mutant the configuration has when every operator is selected, in the order of
    mutate's plan: hierarchy operators target each hierarchy, measure operators each measure they apply to."""
    out = []
    for op in MUTATION_OPERATORS:
        if op in _MEASURE_OPERATORS:
            applies = _MEASURE_OPERATORS[op][0]
            out.extend((op, m.name) for m in cfg.measures.values() if applies(m))
        else:
            out.extend((op, h) for h in cfg.hierarchies)
    return out


def operator_facet(cfg, operator: str, target: str) -> str:
    """The facet a V4 mutant changes, or "" for an unknown operator."""
    if operator in _HIERARCHY_OPERATORS:
        return f"{_closure(target)}.{_HIERARCHY_OPERATORS[operator]}"
    if operator == "closure_end_swap":
        return f"{target}_descendant.*"
    if operator == "closure_join_swap":
        return f"{_closure(_only_hierarchy(cfg))}+{_measure_cube(target)}"
    if operator in _MEASURE_OPERATORS:
        return f"{_measure_cube(target)}.{_MEASURE_OPERATORS[operator][1]}"
    return ""


def accepted_names(cfg) -> set[str]:
    """What verify.accepted_gaps may name: elements (measures.<m>, hierarchies.<h>, ontology.class_column when set),
    facets of the configuration, and V4 check ids of a known operator on a target it applies to."""
    names = {f"measures.{m}" for m in cfg.measures} | {f"hierarchies.{h}" for h in cfg.hierarchies}
    if cfg.ontology.class_column:
        names.add(CLASS_ELEMENT)
    names |= {f.id for f in facets(cfg)}
    names |= {"v4:" + op + ":" + target for op, target in operator_targets(cfg)}
    return names


# ---- report ----------------------------------------------------------------------------------------
# report sorts every check of an included stage under its kind and repeats what verify's evidence object recorded. It
# reads only the keys below, checks their types and values and copies counts, ids, facet ids and reason codes only.
# An evidence object that is missing, does not have this shape, holds a value outside its closed set or an id with a
# character _ID does not allow (a line break above all), or whose mutation split does not follow from the V4 checks
# of the same result counts as not recorded (V1/V2 then count as unclassified).
REPORT_KINDS = ("authored", "recomputed", "generated", "structural", "mutation")
FACET_STATUSES = ("compared", "detected", "accepted", "gap")
MAX_LISTED = 10
_STATUSES = ("pass", "fail", "error", "not_run")
_ID_LISTS = ("zero_row_checks", "empty_stratum_zero_row_checks", "gold_no_rows")
_ID = re.compile(r"[A-Za-z0-9_.:*+\[\]-]+")   # check, gold and facet ids: no space, no control character
_SIDES = {
    "authored": "gold SQL a person wrote (no verbatim generated text found) against the served model; {zero} of them "
                "compared no row; v1 repeats the first binding of v2",
    "recomputed": "a recomputation from source rows by code that imports no generator",
    "generated": "two layers generated from crosscheck.toml (also by a second engine), or one generated layer with "
                 "itself",
    "structural": "one side only: a rule on the data, the configuration, the environment, the served model",
    "mutation": "broken copies of the model; pass = killed{split}",
    "unclassified": "no evidence rule names these checks; never counted as authored or recomputed",
}
_INTRO = (
    "Every check of an included stage counts once, under the kind of evidence it is (docs/design.md, section 8,\n"
    "\"Evidence kinds\"). Only authored and recomputed checks compare generated layers with something the "
    "generators did\nnot produce. \"Authored\" says who wrote one side, not that it is right. Compared with rows is "
    "not detection: only an\nauthored mutant kill shows that a change of a facet is seen. Paraphrased copies of "
    "generated SQL are not "
    "detected.\nAuthored expected rows (`expect`) are not read by report.")
_NOT_JUDGED = {
    "not_recorded": "not judged (the verify result has no evidence section)",
    "narrowed": "not judged (narrowed verify run)",
    "v4_not_run": "not judged (V4 was left out of this narrowed verify run)",
}


def _count(v) -> bool:
    return type(v) is int and v >= 0


def _strings(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _ids(v) -> bool:
    return _strings(v) and all(_ID.fullmatch(x) for x in v)


def _facet_row(row) -> bool:
    """A facet row: a plain facet id, a known status, and a reason of the closed set for a gap ("" otherwise)."""
    if not isinstance(row, dict) or not isinstance(row.get("facet"), str) or not _ID.fullmatch(row["facet"]):
        return False
    status, reason = row.get("status"), row.get("reason")
    return status in FACET_STATUSES and (reason in FACET_REASONS if status == "gap" else reason == "")


def _gold_ids(gold: list) -> bool:
    """Every gold entry report would read (a dictionary with a string id) has a plain id."""
    return all(_ID.fullmatch(e["id"]) for e in gold if isinstance(e, dict) and isinstance(e.get("id"), str))


def _mutation(m) -> dict | None:
    if not isinstance(m, dict) or not _count(m.get("operators_selected")) \
            or not _strings(m.get("operators_not_selected")) or not _strings(m.get("generated_only")) \
            or not all(_count(m.get(b)) for b in MUTANT_BUCKETS):
        return None
    left_out = m["operators_not_selected"]
    if not set(left_out) <= set(MUTATION_OPERATORS) or len(set(left_out)) != len(left_out) \
            or m["operators_selected"] + len(left_out) != len(MUTATION_OPERATORS) \
            or not all(_is_v4_mutant(x) and _ID.fullmatch(x) for x in m["generated_only"]):
        return None
    return {"operators_selected": m["operators_selected"], "operators_not_selected": list(m["operators_not_selected"]),
            **{b: m[b] for b in MUTANT_BUCKETS}, "generated_only": list(m["generated_only"])}


def observation(recorded) -> dict | None:
    """The parts of verify's evidence object report reads, or None when it is missing or malformed (another schema or
    rule version, a key missing or of the wrong type, facets on a narrowed run or none on a full one). Keys report
    does not read are never copied."""
    if not isinstance(recorded, dict) or type(recorded.get("schema_version")) is not int \
            or recorded["schema_version"] != 1 or type(recorded.get("rule_version")) is not int \
            or recorded["rule_version"] != RULE_VERSION:
        return None
    mode, scope, gold = recorded.get("mode"), recorded.get("scope"), recorded.get("gold")
    facets, reason = recorded.get("facets"), recorded.get("facets_reason")
    mutation = _mutation(recorded.get("mutation"))
    if mode not in ("disclose", "require") or not isinstance(gold, list) or not _gold_ids(gold) \
            or mutation is None or not all(_ids(recorded.get(k)) for k in _ID_LISTS):
        return None
    if scope == "full":
        if not isinstance(facets, list) or not all(_facet_row(r) for r in facets) or reason != "":
            return None
    elif scope != "narrowed" or facets is not None or reason != "narrowed":
        return None
    return {"mode": mode, "scope": scope, "gold": gold, "facets": facets, "facets_reason": reason,
            **{k: list(recorded[k]) for k in _ID_LISTS}, "mutation": mutation}


def _is_v4_mutant(cid) -> bool:
    segments = cid.split(":") if isinstance(cid, str) else []
    return len(segments) == 3 and segments[0] == "v4" and all(segments)


def _split_follows(obs: dict, verify_checks: list, recorded) -> bool:
    """Whether the recorded mutant split follows from the V4 mutant checks of the same verify result: no V4 check
    whose detection does not follow from its killer (v4_violations), no mutant check id twice, and the buckets that
    verify derives from the checks alone hold exactly as many mutants as those checks say. accepted, unattributed and
    killed_generated_only also depend on verify.accepted_gaps, so only their sum and the generated_only ids are
    checked; not_judged also counts mutants without a check (no passing suite item), so it is a lower bound."""
    mutants = [c for c in verify_checks if isinstance(c, dict) and _is_v4_mutant(c.get("id"))]
    checks = {c["id"]: (c.get("status"), c.get("detail") if isinstance(c.get("detail"), dict) else {}) for c in mutants}
    if len(checks) != len(mutants) or v4_violations({"checks": verify_checks, "evidence": recorded}):
        return False
    judged = {cid: d for cid, (st, d) in checks.items() if st not in ("not_run", "error")}
    authored = sum(1 for d in judged.values() if d.get("killed_by") and d.get("detection") == "authored")
    survived = sum(1 for cid, d in judged.items() if not d.get("killed_by") and checks[cid][0] == "fail")
    m = obs["mutation"]
    generated = m["generated_only"]
    return (m["killed_authored"] == authored and m["survived"] == survived
            and m["killed_generated_only"] + m["unattributed"] + m["accepted"] == len(judged) - authored - survived
            and m["not_judged"] >= len(checks) - len(judged)
            and len(generated) == m["killed_generated_only"] and len(set(generated)) == len(generated)
            and all(x in judged and judged[x].get("killed_by") and judged[x].get("detection") == "generated_only"
                    for x in generated))


def verified_observation(verify_checks: list, recorded) -> dict | None:
    """Validated verify observation consistent with its own V4 mutant checks, or None."""
    obs = observation(recorded)
    if obs is None or not _split_follows(obs, verify_checks, recorded):
        return None
    return obs


def summarise(included: dict, excluded: list, verify_checks: list, recorded) -> dict:
    """The `evidence` key of report.json.

    included: stage -> its checks, for the stages that count (in pipeline order); excluded: [{"stage", "why"}] for the
    stages left out (stale, missing, not_counted); verify_checks: the checks of the verify result; recorded: its
    `evidence` value. Every check of an included stage counts once under check_kind (gold kinds only from a readable
    evidence object of an included verify, so they can only lower v1/v2). What verify recorded about mutants, facets,
    zero rows and gold text is repeated only when verify is included and its evidence is readable; otherwise the
    mutation split holds only not_judged (every V4 mutant check) and facets is None, with the reason why."""
    obs = verified_observation(verify_checks, recorded)
    seen = obs if "verify" in included else None
    golds, overridden = gold_kinds(seen["gold"]) if seen else ({}, 0)
    tally = {k: {"counts": dict.fromkeys(_STATUSES, 0), "ids": {}} for k in KINDS}
    for stage, checks in included.items():
        for c in checks:
            cid = c.get("id") if isinstance(c, dict) else None
            status = c.get("status") if isinstance(c, dict) else None
            kind = check_kind(stage, cid, golds) if isinstance(cid, str) else "unclassified"
            tally[kind]["counts"][status if status in _STATUSES else "error"] += 1
            tally[kind]["ids"].setdefault(stage, []).append(str(cid))
    authored = set(tally["authored"]["ids"].get("verify", []))
    zero = {k: [i for i in seen[k] if i in authored] if seen else [] for k in _ID_LISTS[:2]}
    kinds = {}
    for k in KINDS:
        if k == "unclassified" and not any(tally[k]["counts"].values()):
            continue
        entry = dict(tally[k]["counts"])
        if k == "authored":
            entry["zero_row"] = len(zero["zero_row_checks"]) + len(zero["empty_stratum_zero_row_checks"])
        entry["ids"] = tally[k]["ids"]
        kinds[k] = entry
    not_judged = "not_recorded" if obs is None else "not_included" if seen is None else ""
    if not_judged:
        mutation, mutation_reason = {"not_judged": sum(_is_v4_mutant(c.get("id")) for c in verify_checks
                                                       if isinstance(c, dict))}, not_judged
        facets, facets_reason = None, not_judged
    else:
        v4_left_out = any(isinstance(c, dict) and c.get("id") == "scope:v4" for c in verify_checks)
        mutation, mutation_reason = ({"not_judged": 0}, "v4_not_run") if v4_left_out else (seen["mutation"], "")
        facets, facets_reason = None, seen["facets_reason"]
        if seen["facets"] is not None:
            rows = seen["facets"]
            facets = {"total": len(rows), "compared": sum(r["status"] == "compared" for r in rows),
                      "detected": sum(r["status"] == "detected" for r in rows),
                      "accepted": [r["facet"] for r in rows if r["status"] == "accepted"],
                      "gaps": [{"facet": r["facet"], "reason": r["reason"]} for r in rows if r["status"] == "gap"]}
    result = {
        "schema_version": 1, "rule_version": RULE_VERSION,
        "included_stages": list(included), "excluded_stages": [dict(x) for x in excluded],
        "observation_recorded": obs is not None, "mode": obs["mode"] if obs else None,
        "kinds": kinds, "overridden": overridden,
        "mutation": mutation, "mutation_reason": mutation_reason,
        "facets": facets, "facets_reason": facets_reason,
        "zero_row_checks": list(seen["zero_row_checks"]) if seen else [],
        "empty_stratum_zero_row_checks": list(seen["empty_stratum_zero_row_checks"]) if seen else [],
        "gold_no_rows": list(seen["gold_no_rows"]) if seen else [],
        "gold_generated_text": [g for g, k in golds.items() if k == "generated"],
    }
    if seen:
        rows = [g for g in seen["gold"] if isinstance(g, dict) and isinstance(g.get("id"), str)
                and g["id"] in golds and "lineage" in g]
        if rows:
            states = ("generated_dependency", "unresolved", "no_observed_dependency")
            result["gold_lineage"] = {state: sorted({g["id"] for g in rows if
                (g["lineage"] if g["lineage"] in states else "unresolved") == state}) for state in states}
            text_ids = {g["id"] for g in rows if g.get("generated_text")}
            indirect_only = set(result["gold_lineage"]["generated_dependency"]) - text_ids
            result["gold_generated_text"] = [g for g in result["gold_generated_text"] if g not in indirect_only]
    return result


def _cut(ids: list) -> str:
    """Ids for a line: at most MAX_LISTED, then how many more."""
    text = ", ".join(ids[:MAX_LISTED])
    return text + (f", and {len(ids) - MAX_LISTED} more" if len(ids) > MAX_LISTED else "")


def _md(text) -> str:
    return str(text).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _not_judged(ev: dict, reason: str) -> str:
    if reason == "not_included":
        why = next((x.get("why") for x in ev["excluded_stages"] if x.get("stage") == "verify"), "")
        return f"not judged (verify is not included: {why})"
    return _NOT_JUDGED[reason]


def _zero_ids(ev: dict) -> tuple[list, list]:
    """The authored checks of the two zero-row lists (the ids counted in kinds.authored.zero_row)."""
    authored = set(ev["kinds"]["authored"]["ids"].get("verify", []))
    return ([i for i in ev["zero_row_checks"] if i in authored],
            [i for i in ev["empty_stratum_zero_row_checks"] if i in authored])


def _mutant_head(m: dict) -> str:
    ops = m["operators_not_selected"]
    return (f"{m['operators_selected']} of {len(MUTATION_OPERATORS)} operators selected"
            + (f"; not selected: {_cut(ops)}" if ops else ""))


def _mutant_parts(m: dict, authored: str, equivalent: str) -> list[str]:
    ids = m["generated_only"]
    return [f"{m['killed_authored']} killed with {authored}",
            f"{m['killed_generated_only']} killed by generated checks only" + (f" ({_cut(ids)})" if ids else ""),
            f"{m['unattributed']} unattributed", f"{m['accepted']} accepted", f"{m['survived']} survived",
            f"{m['not_judged']} not judged", f"{m['equivalent']} {equivalent}", f"{m['not_applicable']} not applicable"]


def _facet_parts(f: dict) -> tuple[str, str, list]:
    head = (f"{f['compared']} of {f['total']} compared with rows holding values by authored gold SQL",
            f"{f['detected']} more detected by an authored mutant kill")
    gaps = _cut([f"{g['facet']} ({g['reason']})" for g in f["gaps"]]) or "none"
    return head, gaps, f["accepted"]


def render_md(ev: dict) -> list[str]:
    """The `## Evidence` section of report.md (placed before `## Not proven`), from summarise()."""
    lines = ["## Evidence", "", *_INTRO.split("\n"), "",
             "| Kind | What the two sides are | Pass | Fail | Error | Not run |", "|---|---|---:|---:|---:|---:|"]
    m = ev["mutation"]
    split = (f": {m['killed_authored']} with an authored detection, {m['killed_generated_only']} by generated checks "
             "only") if not ev["mutation_reason"] else ""
    for k, entry in ev["kinds"].items():
        side = _SIDES[k].format(zero=entry.get("zero_row", 0), split=split)
        lines.append(f"| {k} | {side} | {entry['pass']} | {entry['fail']} | {entry['error']} | {entry['not_run']} |")
    lines.append("")
    if ev["mutation_reason"]:
        lines.append(f"- Mutants: {_not_judged(ev, ev['mutation_reason'])}.")
    else:
        lines.append(f"- Mutants ({_md(_mutant_head(m))}): "
                     + "; ".join(_md(p) for p in _mutant_parts(m, "an authored detection", "equivalent on this data"))
                     + ".")
    if ev["facets"] is None:
        lines.append(f"- Facets: {_not_judged(ev, ev['facets_reason'])}.")
    else:
        head, gaps, accepted = _facet_parts(ev["facets"])
        lines.append(f"- Facets: {'; '.join(head)}; no authored evidence: {_md(gaps)}; accepted: "
                     f"{_md(_cut(accepted)) or 'none'}.")
    zero, empty = _zero_ids(ev)
    lines.append(f"- Authored checks that compared no row: {len(zero)}" + (f" ({_md(_cut(zero))})" if zero else "")
                 + f"; in strata named `empty`: {len(empty)}" + (f" ({_md(_cut(empty))})" if empty else "")
                 + f". Gold queries that compared no row: {_md(_cut(ev['gold_no_rows'])) or 'none'}.")
    lines.append(f"- Gold SQL with generated text: {_md(_cut(ev['gold_generated_text'])) or 'none'}.")
    if ev.get("gold_lineage"):
        for state, ids in ev["gold_lineage"].items():
            lines.append(f"- Gold relation lineage ({state}): {_md(_cut(ids)) or 'none'}.")
    excluded = ", ".join(f"{x['stage']} ({x['why']})" for x in ev["excluded_stages"])
    lines.append(f"- Stages not included: {_md(excluded) or 'none'}.")
    return lines + [""]


def console_lines(ev: dict) -> list[str]:
    """The report console lines printed as `  EVIDENCE  <line>` after the NOT PROVEN lines (not with --quiet)."""
    kinds = ev["kinds"]
    zero, empty = _zero_ids(ev)
    parts = []
    for k, entry in kinds.items():
        n = entry["pass"] + entry["fail"] + entry["error"] + entry["not_run"]
        parts.append(f"{k} {entry['pass']}/{n}" + (f" ({len(zero)}+{len(empty)} compared no row)" if k == "authored"
                                                   else ""))
    lines = ["checks by kind (pass of all): " + ", ".join(parts)]
    m = ev["mutation"]
    if ev["mutation_reason"]:
        lines.append(f"mutants: {_not_judged(ev, ev['mutation_reason'])}")
    else:
        lines.append(f"mutants ({_mutant_head(m)}): "
                     + ", ".join(_mutant_parts(m, "authored detection", "equivalent")))
    if ev["facets"] is None:
        lines.append(f"facets: {_not_judged(ev, ev['facets_reason'])}")
    else:
        head, gaps, accepted = _facet_parts(ev["facets"])
        lines.append(f"facets: {', '.join(head)}; no authored evidence: {gaps}"
                     + (f"; accepted: {_cut(accepted)}" if accepted else ""))
    lines.append(f"zero rows: {len(zero)} authored check(s) compared no row" + (f" ({_cut(zero)})" if zero else "")
                 + (f", {len(empty)} more in strata named empty" if empty else "")
                 + f"; gold queries that compared no row: {_cut(ev['gold_no_rows']) or 'none'}"
                 + f"; gold SQL with generated text: {_cut(ev['gold_generated_text']) or 'none'}")
    for state, ids in ev.get("gold_lineage", {}).items():
        lines.append(f"gold relation lineage ({state}): {_cut(ids) or 'none'}")
    if ev["excluded_stages"]:
        lines.append("not included: " + ", ".join(f"{x['stage']} ({x['why']})" for x in ev["excluded_stages"]))
    if not ev["observation_recorded"]:
        lines.append("observation not recorded: the verify result has no readable evidence section")
    return lines


# ---- documentation ---------------------------------------------------------------------------------
def pattern_text(pattern: tuple) -> str:
    return ":".join(pattern)


def render_table() -> str:
    """The registry as the Markdown table of docs/design.md section 8, "Evidence kinds"."""
    lines = ["| # | Stage | Check ids | Kind | Why |", "|---|---|---|---|---|"]
    for number, rule in enumerate(RULES, 1):
        ids = "every id" if rule.ids is None else ", ".join("`" + pattern_text(p) + "`" for p in rule.ids)
        kind = rule.kind + (" (" + rule.note + ")" if rule.note else "")
        lines.append("| " + " | ".join((str(number), ", ".join(rule.stages), ids, kind, rule.why)) + " |")
    return "\n".join(lines)
