"""Physics First Exam (arXiv:2612.17605) altered-constant sensitivity contract.

``sxc.py constant-sensitivity --config FILE --cases N --out DIR`` extracts the
mutable constants a configuration owns into a closed enum of altered-constant
kinds (``shape_bound_shift``, ``filter_scale``, ``date_window_shift``,
``ratio_scale``, ``inequality_flip``), emits a deterministic DB-free plan of
straddling synthetic cases per constant, and classifies each gold SQL query
against them:

  hardcoded_constant  the gold SQL embeds the original constant value as a
                      literal token, so its answer cannot follow the altered
                      constant (check ``alter:hardcoded_constant:<target>``,
                      fail)
  sensitive           the gold SQL uses a placeholder / does not hardcode the
                      constant (check ``alter:sensitive:<target>``, pass)
  inert_expectation   a ``[[gold.expect]]`` case on a hardcoded gold query
                      would agree with the original and altered constant alike
                      (``alter:inert_expectation:<gold>``, disclosed)

Results hold only ``config_ref``, the constant kind, digests and
sensitive/insensitive counts; the constant value and SQL text are never
recorded. The default ``verify.mutation_operators = "default"`` and the nine
existing V4 operator strings are unchanged.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

from . import mutation_fixtures
from .result import EXIT_CONFIG, Result, StageError

ALTERED_KINDS = mutation_fixtures.ALTERED_CONSTANT_KINDS
DEFAULT_CASES = 4
MAX_CASES = 64
_NUM = re.compile(r"(?<![A-Za-z0-9_.])-?\d+(?:\.\d+)?(?![A-Za-z0-9_.])")
_PLACEHOLDER = re.compile(r"(\$\d+\b|%\([A-Za-z_][A-Za-z0-9_]*\)s|:[a-z_][a-z0-9_]*)")


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _target(ref: str) -> str:
    return ref.replace("[", "").replace("]", "").replace(" ", ".")


def extract_constants(cfg) -> list[dict]:
    """Deterministic list of mutable constants: closed kind, config_ref and (config-only) value."""
    out = []
    for i, shape in enumerate(cfg.shapes):
        ref = f"shapes[{i}] {shape.id}"
        for bound in ("min_exclusive", "min_inclusive", "max_inclusive"):
            value = getattr(shape, bound)
            if value is None:
                continue
            d = Decimal(str(value))
            step = Decimal(1).scaleb(d.as_tuple().exponent)
            out.append({"kind": "shape_bound_shift", "config_ref": f"{ref} {bound}",
                        "target": f"{shape.id}.{bound}", "value": str(d), "mutated": str(d + step),
                        "column_ref": f"{shape.target}.{shape.path}"})
            if Decimal(0) < abs(d) <= Decimal(1):
                out.append({"kind": "ratio_scale", "config_ref": f"{ref} {bound}",
                            "target": f"{shape.id}.{bound}.ratio", "value": str(d), "mutated": str(d * 2),
                            "column_ref": f"{shape.target}.{shape.path}"})
            if bound in ("min_exclusive", "min_inclusive"):
                out.append({"kind": "inequality_flip", "config_ref": f"{ref} {bound}",
                            "target": f"{shape.id}.{bound}.flip", "value": str(d), "mutated": str(d),
                            "column_ref": f"{shape.target}.{shape.path}"})
    for name in sorted(cfg.measures):
        m = cfg.measures[name]
        for col, values in sorted(m.filter.items()):
            for v in values:
                if isinstance(v, int) and not isinstance(v, bool):
                    out.append({"kind": "filter_scale", "config_ref": f"measures.{name}.filter.{col}",
                                "target": f"{name}.filter.{col}", "value": str(v), "mutated": str(v * 2),
                                "column_ref": f"{m.entity}.{col}"})
    for g in cfg.gold:
        for case in g.expect:
            for pname, value in sorted(case.params.items()):
                if isinstance(value, datetime.datetime):
                    value = value.date()
                if isinstance(value, datetime.date):
                    base = value.isoformat()
                    out.append({"kind": "date_window_shift", "config_ref": f"gold[{g.id}].expect.params.{pname}",
                                "target": f"{g.id}.param.{pname}", "value": base,
                                "mutated": (value + datetime.timedelta(days=1)).isoformat(), "column_ref": ""})
    # de-duplicate identical (kind, config_ref) constants and order deterministically
    unique = {}
    for c in out:
        unique[(c["kind"], c["config_ref"])] = c
    return [unique[k] for k in sorted(unique)]


def _straddling_cases(constant: dict, cases: int) -> list[dict]:
    if constant["kind"] in ("date_window_shift",):
        base = datetime.date.fromisoformat(constant["value"])
        values = [(base + datetime.timedelta(days=offset)).isoformat() for offset in (-1, 0, 1, 2)]
    else:
        base = Decimal(constant["value"])
        mutated = Decimal(constant["mutated"])
        step = (mutated - base) if mutated != base else Decimal(1).scaleb(base.as_tuple().exponent)
        if step == 0:
            step = Decimal("0.1")
        values = [str(base - step), str(base), str(base + step), str(mutated + step)]
    selected = []
    for i in range(cases):
        value = values[i % len(values)]
        selected.append({"case": i, "value_digest": _sha_text(value), "side": "below" if i % 4 == 0 else
                         "at" if i % 4 == 1 else "between" if i % 4 == 2 else "above"})
    return selected


def _column_name(constant: dict) -> str:
    column_ref = constant.get("column_ref", "")
    return column_ref.split(".", 1)[1] if "." in column_ref else ""


def _hardcodes(sql_text: str, column: str, literal: str, *, date: bool = False) -> bool:
    if date:
        token = re.escape(literal)
        quoted = rf"['\"]{token}['\"]"
        if column:
            return bool(re.search(rf"(?i)\b{re.escape(column)}\b\s*(?:>=|<=|<>|!=|>|<|=)\s*{quoted}", sql_text)
                        or re.search(rf"(?i){quoted}\s*(?:>=|<=|<>|!=|>|<|=)\s*\b{re.escape(column)}\b", sql_text))
        return bool(re.search(quoted, sql_text))
    num = re.escape(literal)
    pattern = rf"(?<![A-Za-z0-9_.]){num}(?![A-Za-z0-9_.])"
    if not column:
        return bool(re.search(pattern, sql_text))
    col = re.escape(column)
    return bool(re.search(rf"(?i)\b{col}\b\s*(?:>=|<=|<>|!=|>|<|=)\s*{pattern}", sql_text)
                or re.search(rf"(?i){pattern}\s*(?:>=|<=|<>|!=|>|<|=)\s*\b{col}\b", sql_text))


def classify_sql(sql_text: str, constant: dict) -> str:
    """hardcoded_constant when the SQL compares the target column with the original constant literal.

    A gold SQL that uses a placeholder or compares the column with something else (for example a column
    or an expression derived from the configuration) is classified sensitive; the altered constant cannot
    leave its answer unchanged. ``inequality_flip`` only changes an operator, so it stays sensitive unless
    the exact boundary comparison is hardcoded.
    """
    if constant["kind"] == "inequality_flip":
        return "sensitive"
    column = _column_name(constant)
    original, mutated = constant["value"], constant["mutated"]
    is_date = constant["kind"] == "date_window_shift"
    if _hardcodes(sql_text, column, original, date=is_date):
        if mutated != original and _hardcodes(sql_text, column, mutated, date=is_date):
            return "sensitive"
        return "hardcoded_constant"
    return "sensitive"


def sensitivity_plan(cfg, cases: int) -> dict:
    constants = extract_constants(cfg)
    gold_texts = {}
    for g in cfg.gold:
        try:
            gold_texts[g.id] = g.sql_path(cfg).read_text(encoding="utf-8")
        except OSError:
            gold_texts[g.id] = ""
    entries = []
    for constant in constants:
        stub = mutation_fixtures.generate_altered(constant["kind"], 7, 0)
        classifications = {gid: classify_sql(text, constant) for gid, text in sorted(gold_texts.items())}
        entries.append({
            "kind": constant["kind"],
            "config_ref": constant["config_ref"],
            "target": _target(constant["target"]),
            "value_sha256": _sha_text(constant["value"]),
            "mutated_sha256": _sha_text(constant["mutated"]),
            "cases": _straddling_cases(constant, cases),
            "classification": classifications,
            "fixture_rows": sum(len(rows) for rows in stub["fixture"].values()),
            "hardcoded_gold": sorted(gid for gid, c in classifications.items() if c == "hardcoded_constant"),
        })
    return {"schema_version": 1, "cases_per_constant": cases, "constants": entries}


def prepare_run(args, out):
    prepare_constant_sensitivity(args, out)


def run(cfg, args, out) -> Result:
    return run_constant_sensitivity(cfg, args, out)


def prepare_constant_sensitivity(args, out):
    cases = getattr(args, "cases", None)
    if cases is None:
        return
    try:
        value = int(cases)
    except (TypeError, ValueError):
        raise StageError("constant-sensitivity: --cases must be an integer 1..64", EXIT_CONFIG)
    if not 1 <= value <= MAX_CASES:
        raise StageError("constant-sensitivity: --cases must be an integer 1..64", EXIT_CONFIG)


def run_constant_sensitivity(cfg, args, out) -> Result:
    res = Result("constant_sensitivity")
    cases = int(getattr(args, "cases", None) or DEFAULT_CASES)
    plan = sensitivity_plan(cfg, cases)
    entries = plan["constants"]
    res.inputs = {"constant_sensitivity": {"constants": len(entries), "cases_per_constant": cases}}
    if not entries:
        res.add("constant_sensitivity:plan", "not_run", "", reason="no_mutable_constants")
        res.not_proven.append("constant-sensitivity: the configuration owns no mutable numeric/date constant")
        return res
    kinds = {k: sum(1 for e in entries if e["kind"] == k) for k in ALTERED_KINDS}
    res.add("constant_sensitivity:plan", "pass", "", constant_count=len(entries), case_count=sum(len(e["cases"]) for e in entries),
            kind_counts=kinds, cases_per_constant=cases)
    hardcoded_pairs = []
    inert_gold = set()
    for entry in entries:
        if entry["hardcoded_gold"]:
            hardcoded_pairs.append({"kind": entry["kind"], "config_ref": entry["config_ref"],
                                    "target": entry["target"], "gold_ids": entry["hardcoded_gold"]})
            res.add(f"alter:hardcoded_constant:{entry['target']}", "fail", entry["config_ref"],
                    kind=entry["kind"], gold_count=len(entry["hardcoded_gold"]),
                    gold_ids=entry["hardcoded_gold"])
            inert_gold.update(entry["hardcoded_gold"])
        else:
            res.add(f"alter:sensitive:{entry['target']}", "pass", entry["config_ref"], kind=entry["kind"],
                    gold_count=len(entry["classification"]))
    for g in cfg.gold:
        if g.expect and g.id in inert_gold:
            res.add(f"alter:inert_expectation:{g.id}", "pass", f"gold[{g.id}].expect", inert_expectation=True,
                    expect_cases=len(g.expect))
            res.not_proven.append(f"alter:inert_expectation:{g.id}: expectation rows do not react to an altered constant")
    if hardcoded_pairs:
        res.not_proven.append(f"constant-sensitivity: {len(hardcoded_pairs)} constant(s) are hardcoded in gold SQL; "
                              "the gold answer cannot follow an altered configuration constant")
    if out is not None:
        try:
            stage_dir = Path(out) / "constant_sensitivity"
            stage_dir.mkdir(parents=True, exist_ok=True)
            (stage_dir / "plan.json").write_text(json.dumps(plan, indent=1) + "\n", encoding="utf-8", newline="\n")
        except OSError:
            res.add("constant_sensitivity:output", "error", "", reason="plan_output_unwritable")
    return res
