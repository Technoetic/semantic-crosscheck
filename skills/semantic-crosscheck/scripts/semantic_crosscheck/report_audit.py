"""v0.62.0 opt-in Meta-Audit of the report view (openai-bsd T1-T4).

``sxc.py report-audit --config FILE --out DIR`` treats ``report/report.json``,
``report.md``, ``census/census.json`` and other derived documents as an
**untrusted view**. Trusted inputs are the validated stage ``result.json``
files, ``crosscheck.toml``, the gold SQL files and the current input
fingerprint. Every stage status, count, stale entry, evidence kind tally,
assumption code, trusted SQL list and rendered report line is recomputed
independently and compared with the view.

Four checks are emitted with closed finding enums only:

  meta_audit:T1_names         names, status flags, check-id identity, kind labels
  meta_audit:T2_dependencies  check-id edges, trusted_sql classification
                              (ext-project blocking), assumptions, census buckets
  meta_audit:T3_source        report.md byte identity with an independent render,
                              config_ref targets and ranges, completeness
  meta_audit:T4_numbers       root verdict, used marks, counts, staleness

Results record counts, closed enums and at most MAX_IDS logical ids; never a
path or a value. Exit code is 1 when any finding exists. Offline, standard
library only, no network call.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import stat
from datetime import datetime
from pathlib import Path

from . import config, cube_run, evidence as kinds, metric_evidence, provenance, runtime_provenance
from .result import Result, inputs_fingerprint
from .result_contract import ResultContractError, decode_result, invalid_result, validate_result

MAX_IDS = 50
PIPELINE = ("doctor", "demo", "build", "reason", "cube", "verify")
DEPENDS = {"build": ("demo",), "reason": ("build",), "cube": ("build",), "verify": ("build", "cube")}
ALWAYS_REQUIRED = ("build", "cube", "verify")
SEVERITY = {"pass": 0, "not_run": 1, "fail": 2, "error": 3}
STATUSES = ("pass", "fail", "error", "not_run")
ASSUMPTION_CODES = (
    "accepted_gaps_present", "catalog_hygiene_warnings", "collation_version_mismatch",
    "data_rules_not_counted", "deployed_view_relations_unverified", "doctor_not_run",
    "facet_gaps_present", "generated_only_mutant_kills", "gold_generated_text", "gold_no_rows",
    "narrowed_mutation_operators", "trusted_sql_present", "unattributed_mutant_kills",
    "unbound_data_revision", "unbound_runtime_evidence", "verification_evidence_missing",
    "view_security_definer", "zero_row_authored_checks",
)
_ASSUMPTION_SET = frozenset(ASSUMPTION_CODES)
FINDING_ENUMS = (
    "drop_edge", "add_edge", "edge_flag", "ext_drop", "ext_add", "ext_project", "rename",
    "flag_mismatch", "kind_relabel", "source_text", "link_target", "range", "drop_stage",
    "used_off", "used_on", "root", "cone", "dominator", "count_mismatch",
)
CHECKS = (
    ("meta_audit:T1_names", ("flag_mismatch", "rename", "kind_relabel")),
    ("meta_audit:T2_dependencies", ("drop_edge", "add_edge", "edge_flag", "ext_drop", "ext_add", "ext_project")),
    ("meta_audit:T3_source", ("source_text", "link_target", "range", "drop_stage")),
    ("meta_audit:T4_numbers", ("used_off", "used_on", "root", "cone", "dominator", "count_mismatch")),
)
STALE_WHY = {
    "newer": "{stage} ran before the latest {dep} run finished",
    "stale_dependency": "{stage} depends on {dep}, which is stale",
    "no_timestamp": "{stage} or {dep} has no readable run time, so {stage} cannot be shown to be current",
    "inputs_changed": "{stage} ran with a different {dep} than the current files",
    "data_revision_missing": "{stage} has no stable evidence for the configured data revision",
    "data_revision_changed": "{stage} checked a different data revision",
    "data_revision_unavailable": "{stage} cannot be bound to a readable current data revision",
    "runtime_evidence_missing": "{stage} has no stable evidence for the configured actual runtime",
    "runtime_evidence_changed": "{stage} checked a different actual runtime",
    "runtime_evidence_unavailable": "{stage} cannot be bound to the currently available actual runtime",
    "cube_runtime_changed": "{stage} was served by another Cube version or SQL planner than this checkout pins",
    "cube_runtime_missing": "{stage} recorded no Cube version and SQL planner, so it cannot be shown to have been "
                            "served by the pinned ones",
    "contract_evidence_changed": "{stage} has no current binding to the configured contract, plan and generator",
}
INPUTS = {stage: ("config_sha256", "engine_sha256", "revision_query_sha256") for stage in ("build", "reason", "cube")}
INPUTS["verify"] = ("config_sha256", "gold_sha256", "engine_sha256", "revision_query_sha256")
DOCTOR_INPUTS = ("config_sha256", "engine_sha256", "revision_query_sha256")
_INPUT_NAMES = {"config_sha256": "crosscheck.toml", "gold_sha256": "gold SQL",
                "engine_sha256": "verification engine", "revision_query_sha256": "data revision query"}
TRUSTED_NOTE = ("`sql_violation` predicates and gold SQL files are trusted code from the configuration: the harness "
                "runs them as written (values only as bound parameters) and does not generate or validate them, so "
                "review them like code.")
DATA_RULES_NOTE = ("data rules ([data_rules]) run in the separate data-rules stage; report does not read "
                   "data_rules/result.json, so data-rule findings do not change this verdict")
_TIME = "%Y-%m-%dT%H:%M:%S%z"
_VIEW_LIMIT = 16 * 1024 * 1024


# ---- strict untrusted view loading ---------------------------------------------------------------
def _strict_json_bytes(raw: bytes):
    def hook(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate key")
            value[key] = item
        return value

    def reject(_text):
        raise ValueError("non-finite")

    def number(text):
        value = float(text)
        if not math.isfinite(value):
            raise ValueError("non-finite")
        return value

    return json.loads(raw.decode("utf-8"), object_pairs_hook=hook, parse_constant=reject, parse_float=number)


def _plain_read(path: Path) -> bytes | None:
    try:
        st = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > _VIEW_LIMIT:
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def _sha_bytes(raw: bytes | None) -> str:
    return hashlib.sha256(raw).hexdigest() if raw is not None else ""


# ---- independent derivation from trusted inputs ----------------------------------------------------
def _checks(r: dict) -> list[dict]:
    try:
        return validate_result(r)["checks"]
    except ResultContractError:
        return invalid_result()["checks"]


def _worst(a: str, b: str) -> str:
    return a if SEVERITY[a] >= SEVERITY[b] else b


def _stage_status(r: dict) -> str:
    try:
        validate_result(r)
    except ResultContractError:
        return "error"
    states = {c.get("status") for c in _checks(r)}
    if not states:
        status = "not_run"
    elif states - set(STATUSES):
        status = "error"
    else:
        status = max(states, key=SEVERITY.__getitem__)
    recorded = r.get("status")
    if recorded in SEVERITY and SEVERITY[recorded] > SEVERITY[status]:
        return recorded
    return status


def _counts(r: dict) -> dict:
    out = {s: 0 for s in STATUSES}
    for c in _checks(r):
        s = c.get("status")
        out[s if s in out else "error"] += 1
    return out


def _read_results(out: Path) -> dict:
    results = {}
    for stage in PIPELINE:
        path = out / stage / "result.json"
        if not path.is_file():
            continue
        raw = _plain_read(path)
        try:
            if raw is None:
                raise ResultContractError()
            r = decode_result(raw.decode("utf-8"), expected_stage=stage)
        except (UnicodeDecodeError, ValueError, ResultContractError):
            r = None
        if not isinstance(r, dict):
            r = invalid_result()
            r["next_safe_action"] = f"rerun `sxc.py {stage}`: its result.json could not be read"
        results[stage] = r
    return results


def _when(text):
    try:
        return datetime.strptime(text, _TIME)
    except (TypeError, ValueError):
        return None


def _required(cfg) -> list[str]:
    reason = cfg is None or bool(cfg.ontology.hierarchy) or bool(cfg.shapes)
    need_doc = cfg is not None and getattr(cfg.verify, "doctor_observation", "disclose") == "require"
    required = [s for s in PIPELINE if s in ALWAYS_REQUIRED or (s == "reason" and reason) or (s == "doctor" and need_doc)]
    if cfg is not None and cfg.semantic_preflight is not None:
        required.append("semantic_preflight")
    return required


def _order(required):
    return (*PIPELINE, "semantic_preflight") if "semantic_preflight" in required else PIPELINE


def _cube_runtime_staleness(r: dict, current: dict):
    meta = next((c for c in _checks(r) if c.get("id") == "cube:meta"), None)
    if meta is None:
        return None
    detail = meta.get("detail") if isinstance(meta.get("detail"), dict) else {}
    recorded = {key: detail.get(key) for key in current}
    if any(value is None for value in recorded.values()):
        return "cube_runtime_missing"
    return None if recorded == current else "cube_runtime_changed"


def _staleness(results: dict, current_inputs: dict, current_prov: dict, current_runtime: dict, current_cube: dict,
               required: list[str]) -> dict:
    stale = {}
    for stage in PIPELINE:
        if stage not in results:
            continue
        if current_inputs:
            recorded = results[stage].get("inputs") or {}
            expected_keys = INPUTS.get(stage, ())
            changed = [k for k in expected_keys if recorded.get(k) != current_inputs.get(k)]
            if changed:
                stale[stage] = {"after": _INPUT_NAMES[changed[0]], "why": "inputs_changed"}
                continue
        if stage == "cube":
            why = _cube_runtime_staleness(results[stage], current_cube)
            if why:
                stale[stage] = {"after": "Cube runtime", "why": why}
                continue
        if current_prov is not None and stage in provenance.DATA_STAGES:
            why = provenance.evidence_staleness(results[stage].get("provenance"), current_prov)
            if why:
                stale[stage] = {"after": "data revision", "why": why}
                continue
        if current_runtime is not None and stage in provenance.DATA_STAGES:
            why = runtime_provenance.evidence_staleness(results[stage].get("runtime_evidence"), current_runtime)
            if why:
                stale[stage] = {"after": "actual runtime", "why": why}
                continue
        started = _when(results[stage].get("started_at"))
        for dep in DEPENDS.get(stage, ()):
            if dep not in results:
                continue
            finished = _when(results[dep].get("finished_at"))
            if started is None or finished is None:
                why = "no_timestamp"
            elif finished > started:
                why = "newer"
            elif dep in stale:
                why = "stale_dependency"
            else:
                continue
            stale[stage] = {"after": dep, "why": why}
            break
    return stale


def _stale_text(stage: str, info: dict) -> str:
    return STALE_WHY[info["why"]].format(stage=stage, dep=info["after"])


def _counted(status: str, required: bool, stale: dict | None):
    if required:
        return _worst(status, "not_run") if stale else status
    if stale or status == "not_run":
        return None
    return status


def _brief(detail) -> str:
    if not isinstance(detail, dict):
        return ""
    return " ".join(f"{k}={v}" for k, v in detail.items() if not isinstance(v, (dict, list)))[:200]


def _stage_summary(r: dict, status: str, required: bool, stale: dict | None, counted) -> dict:
    return {
        "status": status,
        "counted_as": counted,
        "required": required,
        "stale": dict(stale) if stale else None,
        "counts": _counts(r),
        "failing": [{"id": str(c.get("id", "")), "status": str(c.get("status", "")),
                     "config_ref": str(c.get("config_ref", "")), "detail": _brief(c.get("detail"))}
                    for c in _checks(r) if c.get("status") != "pass"],
        "not_proven": [str(n) for n in (r.get("not_proven") if isinstance(r.get("not_proven"), list) else [])],
        "next_safe_action": str(r.get("next_safe_action", "")),
        "started_at": str(r.get("started_at", "")),
        "finished_at": str(r.get("finished_at", "")),
    }


def _trusted(cfg) -> dict:
    if cfg is None:
        return {"shapes": [], "gold": []}
    return {"shapes": [s.id for s in cfg.shapes if s.sql_violation],
            "gold": [{"id": g.id, "sql": g.sql} for g in cfg.gold]}


def _evidence(results: dict, counted: dict, required: list[str], stale: dict) -> dict:
    included, excluded = {}, []
    for stage in _order(required):
        if stage not in results:
            if stage in required:
                excluded.append({"stage": stage, "why": "missing"})
        elif stage in stale:
            excluded.append({"stage": stage, "why": "stale"})
        elif counted.get(stage) is None:
            excluded.append({"stage": stage, "why": "not_counted"})
        else:
            included[stage] = _checks(results[stage])
    verify = results.get("verify", {})
    try:
        validate_result(verify)
        recorded = verify.get("evidence")
    except ResultContractError:
        recorded = None
    return kinds.summarise(included, excluded, _checks(verify), recorded)


def _next_action(results: dict, counted: dict, required: list[str], stale: dict) -> str:
    if not results:
        after_doc = [r for r in required if r != "doctor"]
        return f"run `sxc.py doctor`, then {', '.join(after_doc)} (for the demo: demo before build), then rerun report"
    todo = [s for s in _order(required) if (s in required and s not in results) or (s in stale and counted.get(s) is not None)]
    for stage in _order(required):
        if stage in todo:
            stale_todo = [s for s in todo if s in results]
            missing = [s for s in todo if s not in results]
            if stale_todo and missing:
                return (f"rerun the stale stages ({', '.join(stale_todo)}) and run the stages that have not run yet "
                        f"({', '.join(missing)}), in the order {', '.join(todo)}, then rerun report")
            if stale_todo:
                return f"rerun the stale stages ({', '.join(stale_todo)}), in this order, then rerun report"
            return f"run the stages that have not run yet ({', '.join(missing)}), in this order, then rerun report"
        status = counted.get(stage)
        if status not in (None, "pass"):
            hint = results[stage].get("next_safe_action") or f"fix its failing checks and rerun `sxc.py {stage}`"
            return f"fix {stage} first ({status}): {hint}"
    return ("every required stage ran after the stages it depends on and passed; rerun the pipeline after changing "
            "crosscheck.toml or the source data")


def _doctor_assumptions(results: dict, summary: dict) -> set:
    found = set()
    stages = summary.get("stages")
    doctor_summary = stages.get("doctor") if isinstance(stages, dict) else None
    if "doctor" not in results or not isinstance(doctor_summary, dict) or doctor_summary.get("counted_as") is None:
        return {"doctor_not_run"}
    for check in _checks(results["doctor"]):
        cid, detail = check.get("id"), check.get("detail")
        if not isinstance(detail, dict):
            continue
        if cid == "pg_version" and detail.get("db_collation_version_mismatch") is True:
            found.add("collation_version_mismatch")
        if isinstance(cid, str) and cid.startswith("privileges:select:"):
            if _pos_int(detail.get("mismatched_column_collations")):
                found.add("collation_version_mismatch")
            relkind = str(detail.get("relkind", ""))
            if relkind == "v" and detail.get("view_security_invoker") is False:
                found.add("view_security_definer")
            hygiene = (
                detail.get("row_security") is True, detail.get("child_partition_row_security") is True, relkind == "f",
                detail.get("child_foreign_partitions") is True, str(detail.get("relpersistence", "p")) == "u",
                detail.get("child_unlogged_partitions") is True, _pos_int(detail.get("unvalidated_constraints")),
                _pos_int(detail.get("child_unvalidated_constraints")), _pos_int(detail.get("not_enforced_constraints")),
                _pos_int(detail.get("child_not_enforced_constraints")),
                _pos_int(detail.get("disabled_constraint_triggers")),
                _pos_int(detail.get("child_disabled_constraint_triggers")), _pos_int(detail.get("invalid_indexes")),
                _pos_int(detail.get("child_invalid_indexes")), _pos_int(detail.get("generated_columns")),
                _pos_int(detail.get("virtual_generated_columns")),
                _pos_int(detail.get("nondeterministic_collation_columns")),
                relkind in ("v", "m") and _pos_int(detail.get("view_volatile_functions")),
                relkind in ("v", "m") and _pos_int(detail.get("view_security_definer_functions")),
                relkind in ("v", "m") and detail.get("view_dep_rls_tables") is True,
                relkind in ("v", "m") and detail.get("view_dep_unlogged_tables") is True,
                relkind in ("v", "m") and detail.get("view_dep_foreign_tables") is True,
                relkind in ("v", "m") and detail.get("view_dep_unpopulated_mvs") is True,
                relkind in ("r", "p") and detail.get("has_rules") is True,
            )
            if any(hygiene):
                found.add("catalog_hygiene_warnings")
    return found


def _pos_int(value) -> bool:
    return type(value) is int and value > 0


def _evidence_assumptions(results: dict, summary: dict) -> set:
    found = set()
    ev = summary.get("evidence")
    if "verify" not in results or not isinstance(ev, dict):
        return found
    if not ev.get("observation_recorded", False):
        return {"verification_evidence_missing"}
    if ev.get("gold_generated_text"):
        found.add("gold_generated_text")
    if ev.get("gold_no_rows"):
        found.add("gold_no_rows")
    if ev.get("zero_row_checks"):
        found.add("zero_row_authored_checks")
    mut = ev.get("mutation") if isinstance(ev.get("mutation"), dict) else {}
    if _pos_int(mut.get("killed_generated_only")):
        found.add("generated_only_mutant_kills")
    if _pos_int(mut.get("unattributed")):
        found.add("unattributed_mutant_kills")
    if mut.get("operators_not_selected"):
        found.add("narrowed_mutation_operators")
    facets = ev.get("facets") if isinstance(ev.get("facets"), dict) else {}
    if _pos_int(mut.get("accepted")) or facets.get("accepted"):
        found.add("accepted_gaps_present")
    if facets.get("gaps"):
        found.add("facet_gaps_present")
    return found


def _has_collation_drift(runtime_obj) -> bool:
    if not isinstance(runtime_obj, dict):
        return False
    components = runtime_obj.get("components")
    if not isinstance(components, dict):
        return False
    pg = components.get("postgres")
    if not isinstance(pg, dict):
        return False
    return any(isinstance(side, dict) and side.get("collation_version_mismatch") is True for side in pg.values())


def _deployed_lineage_unverified(results: dict, summary: dict, cfg) -> bool:
    cfg_lineage = cfg is not None and getattr(getattr(cfg, "verify", None), "gold_lineage", None) is not None
    verify_res = results.get("verify")
    if not isinstance(verify_res, dict):
        return cfg_lineage
    stages = summary.get("stages")
    verify_meta = stages.get("verify") if isinstance(stages, dict) else None
    verify_stale = isinstance(verify_meta, dict) and bool(verify_meta.get("stale"))
    deployed = next((c for c in _checks(verify_res) if c.get("id") == "gold_lineage:deployed_relations"), None)
    if deployed is not None:
        return verify_stale or deployed.get("status") != "pass"
    ev = summary.get("evidence")
    ev_lineage = isinstance(ev, dict) and bool(ev.get("gold_lineage"))
    raw_gold = (verify_res.get("evidence") or {}).get("gold") if isinstance(verify_res.get("evidence"), dict) else None
    recorded_lineage = isinstance(raw_gold, list) and any(isinstance(x, dict) and "lineage" in x for x in raw_gold)
    return cfg_lineage or ev_lineage or recorded_lineage


def _active_assumptions(summary: dict, results: dict, cfg) -> list[str]:
    found = set()
    prov = summary.get("provenance")
    if isinstance(prov, dict) and prov.get("binding") == "unbound":
        found.add("unbound_data_revision")
    rt = summary.get("runtime_evidence")
    if isinstance(rt, dict) and rt.get("binding") == "unbound":
        found.add("unbound_runtime_evidence")
    if _has_collation_drift(rt):
        found.add("collation_version_mismatch")
    for stage_result in results.values():
        if isinstance(stage_result, dict) and _has_collation_drift(stage_result.get("runtime_evidence")):
            found.add("collation_version_mismatch")
    found.update(_doctor_assumptions(results, summary))
    found.update(_evidence_assumptions(results, summary))
    if _deployed_lineage_unverified(results, summary, cfg):
        found.add("deployed_view_relations_unverified")
    trusted = summary.get("trusted_sql") if isinstance(summary.get("trusted_sql"), dict) else {}
    if trusted.get("shapes") or trusted.get("gold"):
        found.add("trusted_sql_present")
    if getattr(cfg, "data_rules", None) is not None:
        found.add("data_rules_not_counted")
    return sorted(found)


def _derive(cfg, out: Path, view: dict) -> dict:
    results = _read_results(out)
    fingerprint = inputs_fingerprint(cfg)
    required = _required(cfg)
    try:
        current_prov = provenance.current_probe(cfg)
    except provenance.RevisionError as problem:
        current_prov = {"schema_version": 1, "binding": "error", "reason": problem.reason}
    try:
        current_runtime = runtime_provenance.current_probe(cfg)
    except runtime_provenance.RuntimeEvidenceError as problem:
        current_runtime = {"schema_version": 1, "binding": "error", "reason": problem.reason}
    cube_version = cfg.cube.version if cfg is not None else config.CUBE_VERSION
    stale = _staleness(results, fingerprint, current_prov, current_runtime, cube_run.runtime_facts(cube_version), required)
    statuses = {stage: _stage_status(r) for stage, r in results.items()}
    counted = {stage: _counted(statuses[stage], stage in required, stale.get(stage)) for stage in results}
    stages = {stage: _stage_summary(results[stage], statuses[stage], stage in required, stale.get(stage), counted[stage])
              for stage in results}
    missing_required = [s for s in required if s not in results]
    not_run = [s for s in _order(required) if s not in results]
    overall = "pass"
    any_check = False
    for stage in _order(required):
        if stage in results:
            if counted.get(stage) is not None:
                overall = _worst(overall, counted[stage])
                any_check = True
        elif stage in required:
            overall = _worst(overall, "not_run")
            any_check = True
    if not any_check:
        overall = "not_run"
    not_proven = [provenance.UNBOUND_NOTE if current_prov.get("binding") == "unbound" else provenance.BOUND_NOTE]
    if current_runtime.get("binding") != "unbound":
        not_proven.append(runtime_provenance.BOUND_NOTE)
    if getattr(cfg, "data_rules", None) is not None:
        not_proven.append(DATA_RULES_NOTE)
    for stage in _order(required):
        if stage not in results:
            if stage == "doctor":
                not_proven.append("stage doctor was not run, so the check role's privileges (read-only on the "
                                  "source tables) and the optional components were not verified")
            continue
        if counted[stage] is None:
            why = (_stale_text(stage, stale[stage]) if stage in stale
                   else f"its own status is {statuses[stage]}")
            not_proven.append(f"stage {stage} is optional for this configuration and has no decisive result ({why}); "
                              "it does not count towards the overall status")
    derived = {
        "status": overall, "required": required, "stages": stages, "not_run": not_run,
        "missing_required": missing_required, "stale": [{"stage": s, **info} for s, info in stale.items()],
        "not_proven": not_proven, "trusted_sql": _trusted(cfg), "provenance": current_prov,
        "runtime_evidence": current_runtime, "next_safe_action": _next_action(results, counted, required, stale),
    }
    if "verify" in results:
        derived["evidence"] = _evidence(results, counted, required, stale)
        if cfg is not None and cfg.measures:
            derived["metric_evidence"] = metric_evidence.summarize(
                cfg, results.get("verify"), derived["evidence"], "verify" in stale)
    derived["active_assumptions"] = _active_assumptions(derived, results, cfg)
    if isinstance(view.get("assumption_policy"), dict):
        raw_permitted = view["assumption_policy"].get("permitted")
        permitted = sorted({c for c in raw_permitted if isinstance(c, str) and c in _ASSUMPTION_SET}) \
            if isinstance(raw_permitted, list) else []
        active = derived["active_assumptions"]
        disallowed = [c for c in active if c not in permitted]
        derived["assumption_policy"] = {"schema_version": 1, "permitted": permitted, "active": active,
                                        "disallowed": disallowed, "passed": not disallowed}
        if disallowed:
            derived["status"] = _worst(derived["status"], "fail")
            if not any(s.get("status") not in ("pass", None) for s in stages.values()):
                derived["next_safe_action"] = (
                    f"resolve disallowed assumptions ({', '.join(disallowed)}) or explicitly allow them with "
                    "--permitted-assumptions, then rerun report")
        else:
            derived["status"] = _worst(derived["status"], "pass") if derived["status"] == "not_run" else derived["status"]
    return {"results": results, "fingerprint": fingerprint, "stale": stale, "statuses": statuses, "counted": counted,
            "summary": derived}


# ---- independent report.md renderer -------------------------------------------------------------
def _md(text) -> str:
    return str(text).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _status_cell(stage: str, summary: dict) -> str:
    s = summary["stages"].get(stage)
    if s is None:
        return "not run (required)" if stage in summary["required"] else "not run (optional)"
    cell = s["status"]
    if s["stale"]:
        cell += f", stale (after {s['stale']['after']})"
    if s["counted_as"] is None:
        cell += ", optional, not counted"
    return cell


def _render_md(summary: dict, generated_at: str, config_name: str) -> str:
    lines = ["# semantic-crosscheck report", "",
             f"Overall: **{summary['status'].upper()}**"
             + (f", config `{_md(config_name)}`" if config_name else "")
             + f", generated {generated_at}", ""]
    if summary.get("metric_evidence"):
        lines.extend(metric_evidence.markdown(summary["metric_evidence"]))
    lines += [f"Required stages: {', '.join(summary['required'])}. The overall status passes only when each of them "
             "ran after the stages it depends on and passed.", "",
             "| Stage | Status | Pass | Fail | Error | Not run | Not proven | Finished |",
             "|---|---|---:|---:|---:|---:|---:|---|"]
    for stage in _order(summary["required"]):
        s = summary["stages"].get(stage)
        if s is None:
            lines.append(f"| {stage} | {_status_cell(stage, summary)} | | | | | | |")
            continue
        c = s["counts"]
        lines.append(f"| {stage} | {_md(_status_cell(stage, summary))} | {c['pass']} | {c['fail']} | {c['error']} "
                     f"| {c['not_run']} | {len(s['not_proven'])} | {_md(s['finished_at'])} |")
    lines += ["", "## Missing or stale stages", ""]
    stale = {item["stage"]: item for item in summary["stale"]}
    blockers = []
    for stage in _order(summary["required"]):
        if stage in summary["missing_required"]:
            blockers.append(f"- {stage}: required, but it has not run (no {stage}/result.json)")
        elif stage in stale and summary["stages"][stage]["counted_as"] is not None:
            blockers.append(f"- {stage}: stale ({_md(_stale_text(stage, stale[stage]))}); rerun it")
    lines += blockers or ["None."]
    lines += ["", "## Checks that did not pass", ""]
    failing = [(stage, f) for stage, s in summary["stages"].items() for f in s["failing"]]
    for stage, f in failing:
        fix = f", fix `{_md(f['config_ref'])}`" if f["config_ref"] else ""
        brief = f": {_md(f['detail'])}" if f["detail"] else ""
        lines.append(f"- {stage}: `{f['status']}` `{_md(f['id'])}`{fix}{brief}")
    if not failing:
        lines.append("None.")
    if "evidence" in summary:
        lines += [""] + kinds.render_md(summary["evidence"])[:-1]
    if "assumption_policy" in summary:
        policy = summary["assumption_policy"]
        lines += [
            "", "## Assumption policy", "",
            f"- Policy verdict: **{'PASS' if policy['passed'] else 'FAIL'}**",
            f"- Permitted assumptions: {', '.join(policy['permitted']) or 'none'}",
            f"- Active assumptions: {', '.join(policy['active']) or 'none'}",
            f"- Disallowed assumptions: {', '.join(policy['disallowed']) or 'none'}",
        ]
    lines += ["", "## Not proven", ""]
    gaps = [f"{stage}: {n}" for stage, s in summary["stages"].items() for n in s["not_proven"]]
    gaps += [f"report: {n}" for n in summary["not_proven"]]
    lines += [f"- {_md(n)}" for n in gaps] or ["Nothing listed."]
    binding = summary.get("provenance", {}).get("binding", "unbound")
    lines += ["", f"Data revision binding: **{_md(binding)}**. Only revision hashes are retained."]
    runtime_binding = summary.get("runtime_evidence", {}).get("binding", "unbound")
    lines += ["", f"Actual runtime binding: **{_md(runtime_binding)}**. Only normalized versions and artifact/setting "
                  f"hashes are retained."]
    if runtime_binding == "unbound":
        lines += ["", runtime_provenance.UNBOUND_NOTE + "."]
    lines += ["", "## Next safe actions", ""]
    actions = [f"{stage}: {s['next_safe_action']}" for stage, s in summary["stages"].items()
               if s["next_safe_action"]]
    actions.append(f"report: {summary['next_safe_action']}")
    lines += [f"- {_md(a)}" for a in actions]
    lines += ["", "## Trusted code", "", TRUSTED_NOTE, ""]
    trusted = summary["trusted_sql"]
    lines += [f"- shape `{_md(s)}` (sql_violation)" for s in trusted["shapes"]]
    lines += [f"- gold `{_md(g['id'])}`: `{_md(g['sql'])}`" for g in trusted["gold"]]
    if not trusted["shapes"] and not trusted["gold"]:
        lines.append("- none in this configuration")
    return "\n".join(lines) + "\n"


# ---- view comparison helpers ---------------------------------------------------------------------
def _ref_kind(ref: str, cfg) -> tuple[str, str]:
    """('range'|'other'|'invalid', target) for a config_ref string."""
    if not isinstance(ref, str) or not ref.strip():
        return "invalid", ""
    m = re.match(r"^(gold|shapes)\[(\d+)\]", ref)
    if m:
        index = int(m.group(2))
        limit = len(cfg.gold) if m.group(1) == "gold" else len(cfg.shapes)
        if index < 0 or index >= limit:
            return "range", ref
        return "other", ref
    return "other", ref


def _existing_ref(ref: str, cfg) -> bool:
    if not isinstance(ref, str) or not ref.strip():
        return False
    checks = (
        (r"^gold\[\d+\]\s+\S+", lambda: True),
        (r"^shapes\[\d+\]\s+\S+", lambda: True),
        (r"^measures\.[a-z_][a-z0-9_]*$", lambda m=None: True),
    )
    if any(re.match(p, ref) for p, _ in checks):
        m = re.match(r"^(measures|hierarchies|entities|verify)\.([a-z_][a-z0-9_]*)", ref)
        if m and m.group(1) == "measures":
            return m.group(2) in cfg.measures
        if m and m.group(1) == "hierarchies":
            return m.group(2) in cfg.hierarchies
        if m and m.group(1) == "entities":
            return m.group(2) in cfg.entities
        if m and m.group(1) == "verify":
            return True
        return True
    return False


def _failing_diff(derived_stages: dict, view_stages: dict) -> dict:
    renames, add_edges, drop_edges, flags = [], [], [], []
    for stage, ds in derived_stages.items():
        if stage not in view_stages or not isinstance(view_stages.get(stage), dict):
            continue
        vs = view_stages[stage]
        vfail = [f for f in vs.get("failing", []) if isinstance(f, dict)] if isinstance(vs.get("failing"), list) else []
        dfail = {f["id"]: f for f in ds["failing"]}
        vids = [str(f.get("id")) for f in vfail]
        unknown = [i for i in vids if i not in dfail]
        missing = [i for i in dfail if i not in vids]
        if unknown and missing and len(unknown) == len(missing):
            renames.extend((stage, i) for i in sorted(unknown))
        else:
            add_edges.extend((stage, i) for i in unknown)
            drop_edges.extend((stage, i) for i in missing)
        for f in vfail:
            cid = str(f.get("id"))
            if cid in dfail and f.get("status") != dfail[cid]["status"]:
                flags.append((stage, cid))
    return {"renames": renames, "add_edges": add_edges, "drop_edges": drop_edges, "flags": flags}


def _group_counts(ids: list[str]) -> tuple[dict, list[str]]:
    counts = {}
    for item in ids:
        enum = item.split(":", 1)[0]
        counts[enum] = counts.get(enum, 0) + 1
    return counts, sorted(ids)[:MAX_IDS]


def audit(cfg, out: Path) -> Result:
    out = Path(out)
    res = Result("report_audit")
    report_path = out / "report.json"
    md_path = out / "report.md"
    report_raw = _plain_read(report_path)
    md_raw = _plain_read(md_path)
    view_sha = {"report.json": _sha_bytes(report_raw), "report.md": _sha_bytes(md_raw)}
    for rel, name in (("census/census.json", "census.json"), ("impact/blast_radius.json", "blast_radius.json")):
        view_sha[name] = _sha_bytes(_plain_read(out / rel))
    res.inputs = {"report_audit": {"view_sha256": view_sha}}
    view = None
    if report_raw is not None:
        try:
            view = _strict_json_bytes(report_raw)
        except (UnicodeDecodeError, ValueError):
            view = None
    if not isinstance(view, dict):
        for cid, _enums in CHECKS:
            res.add(cid, "not_run", "", reason="view_missing")
        res.not_proven.append("report-audit: report.json is missing, unreadable or not strict JSON; "
                              "nothing was audited")
        return res
    derived = _derive(cfg, out, view)
    dsum = derived["summary"]
    results = derived["results"]
    findings = {cid: [] for cid, _ in CHECKS}

    def add(check_id: str, enum: str, ident: str) -> None:
        findings[check_id].append(f"{enum}:{ident}")

    view_stages = view.get("stages") if isinstance(view.get("stages"), dict) else {}
    derived_stages = dsum["stages"]
    diff = _failing_diff(derived_stages, view_stages)

    # ---- T1 names ---------------------------------------------------------------------------------
    t1 = "meta_audit:T1_names"
    for stage, ds in derived_stages.items():
        if stage not in view_stages or not isinstance(view_stages.get(stage), dict):
            continue
        vs = view_stages[stage]
        if vs.get("status") != ds["status"]:
            add(t1, "flag_mismatch", f"{stage}.status")
        if vs.get("required") != ds["required"]:
            add(t1, "flag_mismatch", f"{stage}.required")
        if vs.get("counted_as") != ds["counted_as"]:
            add(t1, "flag_mismatch", f"{stage}.counted_as")
    for stage, cid in diff["renames"]:
        add(t1, "rename", f"{stage}/{cid}")
    for stage, cid in diff["flags"]:
        add(t1, "flag_mismatch", f"{stage}/{cid}")
    for stage in view_stages:
        if stage not in derived_stages:
            add(t1, "rename", f"stage:{stage}")
    if "evidence" in dsum and isinstance(view.get("evidence"), dict):
        expected_kind = {}
        for kind, entry in (dsum["evidence"].get("kinds") or {}).items():
            for stage, ids in (entry.get("ids") or {}).items():
                for cid in ids:
                    expected_kind[(stage, cid)] = kind
        view_kinds = view["evidence"].get("kinds") if isinstance(view["evidence"].get("kinds"), dict) else {}
        for kind, entry in view_kinds.items():
            if not isinstance(entry, dict):
                continue
            for stage, ids in (entry.get("ids") or {}).items() if isinstance(entry.get("ids"), dict) else ():
                for cid in ids if isinstance(ids, list) else ():
                    if (stage, cid) in expected_kind and expected_kind[(stage, cid)] != kind:
                        add(t1, "kind_relabel", f"{stage}/{cid}")
        if dsum["evidence"].get("gold_generated_text") != view["evidence"].get("gold_generated_text"):
            add(t1, "kind_relabel", "gold_generated_text")

    # ---- T2 dependencies --------------------------------------------------------------------------
    t2 = "meta_audit:T2_dependencies"
    for stage, cid in diff["add_edges"]:
        add(t2, "add_edge", f"{stage}/{cid}")
    for stage, cid in diff["drop_edges"]:
        add(t2, "drop_edge", f"{stage}/{cid}")
    vtrusted = view.get("trusted_sql") if isinstance(view.get("trusted_sql"), dict) else {}
    dtrusted = dsum["trusted_sql"]
    dshapes = set(dtrusted["shapes"])
    vshapes = [s for s in vtrusted.get("shapes", []) if isinstance(s, str)] if isinstance(vtrusted.get("shapes"), list) else []
    for s in sorted(dshapes - set(vshapes)):
        add(t2, "ext_drop", f"shape:{s}")
    for s in sorted(set(vshapes) - dshapes):
        add(t2, "ext_project", f"shape:{s}")
    dgold = {g["id"]: g["sql"] for g in dtrusted["gold"]}
    vgold_raw = vtrusted.get("gold", []) if isinstance(vtrusted.get("gold"), list) else []
    vgold = {str(g.get("id")): str(g.get("sql", "")) for g in vgold_raw if isinstance(g, dict)}
    for gid in sorted(dgold):
        if gid not in vgold:
            add(t2, "ext_drop", f"gold:{gid}")
        elif vgold[gid] != dgold[gid]:
            add(t2, "ext_project", f"gold:{gid}")
    for gid in sorted(vgold):
        if gid not in dgold:
            add(t2, "ext_project", f"gold:{gid}")
    if isinstance(view.get("assumption_policy"), dict) and isinstance(dsum.get("assumption_policy"), dict):
        vactive = view["assumption_policy"].get("active") if isinstance(view["assumption_policy"].get("active"), list) else []
        dactive = dsum["assumption_policy"]["active"]
        for code in dactive:
            if code not in vactive:
                add(t2, "ext_drop", f"assumption:{code}")
        for code in vactive:
            if not isinstance(code, str) or code not in _ASSUMPTION_SET or code not in dactive:
                add(t2, "ext_add", f"assumption:{code}")
    census_raw = _plain_read(out / "census" / "census.json")
    if census_raw is not None:
        try:
            census = _strict_json_bytes(census_raw)
        except (UnicodeDecodeError, ValueError):
            census = None
        if isinstance(census, dict) and isinstance(census.get("files"), list):
            gold_names = {Path(g.sql).name for g in cfg.gold}
            for entry in census["files"]:
                if not isinstance(entry, dict):
                    continue
                label, bucket = entry.get("label"), entry.get("bucket")
                if isinstance(label, str) and label in gold_names and bucket in (
                        "fixture_default", "generated", "config_exclude", "output_cache"):
                    add(t2, "ext_project", f"census:{label}")
                if bucket == "scanned" and isinstance(label, str) and (
                        label.startswith("fixture_") or label.endswith(("_fixture.sql", ".fixture.sql", "_test.sql"))):
                    add(t2, "ext_project", f"census:{label}")

    # ---- T3 source --------------------------------------------------------------------------------
    t3 = "meta_audit:T3_source"
    md_text = None
    if md_raw is not None:
        try:
            md_text = md_raw.decode("utf-8")
        except UnicodeDecodeError:
            md_text = None
    generated_at = view.get("generated_at") if isinstance(view.get("generated_at"), str) else ""
    config_name = view.get("config") if isinstance(view.get("config"), str) else (cfg.path.name if cfg is not None else "")
    expected_md = _render_md(dsum, generated_at, config_name)
    if md_text is None or md_text != expected_md:
        add(t3, "source_text", "report.md")
    for stage, ds in derived_stages.items():
        if stage not in view_stages or not isinstance(view_stages.get(stage), dict):
            continue
        dfail = {f["id"]: f for f in ds["failing"]}
        vfail = view_stages[stage].get("failing") if isinstance(view_stages[stage].get("failing"), list) else []
        for f in vfail:
            if not isinstance(f, dict):
                continue
            cid = str(f.get("id"))
            if cid not in dfail:
                continue
            vref = str(f.get("config_ref", ""))
            if vref == dfail[cid]["config_ref"]:
                continue
            kind, _target = _ref_kind(vref, cfg)
            if kind == "range":
                add(t3, "range", f"{stage}/{cid}")
            else:
                add(t3, "link_target", f"{stage}/{cid}")
    fp = derived["fingerprint"]
    for stage, r in results.items():
        rec = r.get("inputs") if isinstance(r.get("inputs"), dict) else {}
        if rec.get("config_sha256") and rec["config_sha256"] != fp.get("config_sha256"):
            add(t3, "source_text", f"{stage}.config")
        if rec.get("gold_sha256") and rec["gold_sha256"] != fp.get("gold_sha256"):
            add(t3, "source_text", f"{stage}.gold")
    for stage in derived_stages:
        if stage not in view_stages:
            add(t3, "drop_stage", stage)

    # ---- T4 numbers -------------------------------------------------------------------------------
    t4 = "meta_audit:T4_numbers"
    if view.get("required") != dsum["required"]:
        add(t4, "root", "required")
    if view.get("status") != dsum["status"]:
        add(t4, "root", "status")
    if view.get("next_safe_action") != dsum["next_safe_action"]:
        add(t4, "root", "next_safe_action")
    if "evidence" in dsum and isinstance(view.get("evidence"), dict):
        d_inc = [s for s in dsum["evidence"]["included_stages"]]
        v_inc_raw = view["evidence"].get("included_stages")
        v_inc = [s for s in v_inc_raw if isinstance(s, str)] if isinstance(v_inc_raw, list) else []
        for s in d_inc:
            if s not in v_inc:
                add(t4, "used_off", s)
        for s in v_inc:
            if s not in d_inc:
                add(t4, "used_on", s)
        d_exc = {x["stage"] for x in dsum["evidence"]["excluded_stages"]}
        v_exc_raw = view["evidence"].get("excluded_stages")
        v_exc = {x.get("stage") for x in v_exc_raw if isinstance(x, dict)} if isinstance(v_exc_raw, list) else set()
        for s in d_exc - v_exc:
            add(t4, "used_on", f"excluded:{s}")
        for s in v_exc - d_exc:
            add(t4, "used_off", f"excluded:{s}")
        vkinds = view["evidence"].get("kinds") if isinstance(view["evidence"].get("kinds"), dict) else {}
        dkinds = dsum["evidence"]["kinds"]
        for k in sorted(set(dkinds) | set(vkinds)):
            for s in STATUSES:
                want = dkinds.get(k, {}).get(s, 0) if isinstance(dkinds.get(k), dict) else 0
                got = vkinds.get(k, {}).get(s, 0) if isinstance(vkinds.get(k), dict) else 0
                if want != got:
                    add(t4, "cone", f"kinds.{k}.{s}")
        for key in ("mutation", "facets"):
            dv, vv = dsum["evidence"].get(key), view["evidence"].get(key)
            if isinstance(dv, dict) and isinstance(vv, dict):
                for sub in sorted(set(dv) | set(vv)):
                    a, b = dv.get(sub), vv.get(sub)
                    if isinstance(a, (int, str)) and isinstance(b, (int, str)) and not isinstance(a, bool) \
                            and not isinstance(b, bool) and a != b:
                        add(t4, "cone", f"evidence.{key}.{sub}")
    for stage, ds in derived_stages.items():
        if stage in view_stages and isinstance(view_stages[stage], dict):
            if view_stages[stage].get("counts") != ds["counts"]:
                add(t4, "cone", f"{stage}.counts")
    if "metric_evidence" in dsum and view.get("metric_evidence") != dsum["metric_evidence"]:
        add(t4, "cone", "metric_evidence")
    d_stale = {(item["stage"], item["after"], item["why"]) for item in dsum["stale"]}
    v_stale_raw = view.get("stale")
    if isinstance(v_stale_raw, list):
        v_stale = {(item.get("stage"), item.get("after"), item.get("why")) for item in v_stale_raw if isinstance(item, dict)}
    else:
        v_stale = set()
    for item in sorted(d_stale - v_stale, key=str):
        add(t4, "dominator", f"stale:{item[0]}")
    for item in sorted(v_stale - d_stale, key=str):
        add(t4, "dominator", f"stale:{item[0]}")
    if isinstance(view.get("blast_radius"), dict) and isinstance(view["blast_radius"].get("gold_ids"), list):
        for gid in view["blast_radius"]["gold_ids"]:
            if isinstance(gid, str) and gid not in {g.id for g in cfg.gold}:
                add(t4, "cone", f"blast_radius.gold:{gid}")

    for check_id, enums in CHECKS:
        items = findings[check_id]
        counts, _ = _group_counts(items)
        detail = {enum: counts.get(enum, 0) for enum in enums}
        detail_counts = {enum: counts[enum] for enum in sorted(counts)}
        detail["finding_counts"] = detail_counts
        detail["finding_total"] = len(items)
        detail["finding_ids"] = sorted(items)[:MAX_IDS]
        res.add(check_id, "fail" if items else "pass", "", **detail)
    if any(findings[cid] for cid, _ in CHECKS):
        res.next_safe_action = ("rerun report from the current stage results or inspect the reported view files; "
                               "report-audit found tampered or stale report view data")
    return res


def prepare_run(args, out):
    if not getattr(args, "config", None):
        return None
    return None


def _precheck_view(out: Path) -> None:
    """Refuse symlinked, non-regular or malformed view files with exit 2 (never echo a path)."""
    from .result import EXIT_CONFIG, StageError
    for rel in ("report.json", "report.md", "census/census.json", "impact/blast_radius.json"):
        path = out / rel
        try:
            st = path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            raise StageError("report-audit: view file is unreadable", EXIT_CONFIG)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise StageError("report-audit: view file must be a plain regular file (links refused)", EXIT_CONFIG)
        if st.st_size > _VIEW_LIMIT:
            raise StageError("report-audit: view file exceeds the size limit", EXIT_CONFIG)
    raw = _plain_read(out / "report.json") if (out / "report.json").exists() else None
    if raw is not None:
        try:
            doc = _strict_json_bytes(raw)
        except (UnicodeDecodeError, ValueError):
            raise StageError("report-audit: report.json is malformed, duplicate-key or non-finite JSON", EXIT_CONFIG)
        if not isinstance(doc, dict):
            raise StageError("report-audit: report.json must be a JSON object", EXIT_CONFIG)


def run(cfg, args, out) -> Result:
    _precheck_view(Path(out))
    return audit(cfg, out)


# ---- deterministic synthetic baseline (used by tools/report_mutation_check.py and tests) ------------
_BASELINE_CONFIG = '''version = 1
[source]
schemas = ["synthetic"]
[entities.item]
table = "synthetic.item"
key = ["id"]
[entities.node]
table = "synthetic.node"
key = ["id"]
[entities.edge]
table = "synthetic.edge"
key = ["id"]
[hierarchies.h]
edge = "edge"
node = "node"
parent = "p"
child = "c"
quantity = "q"
[[gold]]
id = "q01"
sql = "q01.sql"
key = ["id"]
[gold.cube_query]
dimensions = ["item.id"]
[gold.map]
id = "item.id"
[[gold]]
id = "q02"
sql = "q02.sql"
key = ["id"]
[gold.cube_query]
dimensions = ["item.id"]
[gold.map]
id = "item.id"
'''


def build_baseline(base: Path, extra_config: str = "") -> tuple[Path, Path]:
    """Create a fixed offline project, synthetic stage results and the default report view under base."""
    from types import SimpleNamespace
    from . import report
    base = Path(base)
    project = base / "project"
    project.mkdir(parents=True, exist_ok=True)
    (project / "q01.sql").write_text("SELECT 1 AS id\\n", encoding="utf-8", newline="\n")
    (project / "q02.sql").write_text("SELECT 2 AS id\\n", encoding="utf-8", newline="\n")
    cfg_path = project / "crosscheck.toml"
    cfg_path.write_text(_BASELINE_CONFIG + extra_config, encoding="utf-8", newline="\n")
    cfg = config.load(cfg_path)
    out = base / "out"
    fingerprint = inputs_fingerprint(cfg)
    runtime = cube_run.runtime_facts(config.CUBE_VERSION)

    def write(stage: str, checks: list, started: str, finished: str, next_action: str = "") -> None:
        r = Result(stage)
        for cid, status, ref, detail in checks:
            r.add(cid, status, ref, **detail)
        r.started_at = started
        r.finished_at = finished
        r.inputs = dict(fingerprint)
        r.next_safe_action = next_action
        d = out / stage
        d.mkdir(parents=True, exist_ok=True)
        (d / "result.json").write_text(json.dumps(r.to_dict(), ensure_ascii=False, indent=1) + "\n",
                                       encoding="utf-8", newline="\n")

    day = "2026-12-22T00:00:0"
    write("build", [("closure:h", "pass", "hierarchies.h", {"closure_applied": True}),
                    ("closure_apply:h", "pass", "hierarchies.h", {})], day + "0+0000", day + "1+0000")
    write("cube", [("cube:model", "pass", "", {"cubes": 2, "members": 4}),
                   ("cube:meta", "pass", "", {"cubes": 2, "model_public": 4, "meta_members": 4, "missing": 0,
                                              "extra": 0, **runtime}),
                   ("cube:gold_members:q01", "fail", "gold[0] q01", {"members": 1, "missing": 1, "hidden": 0,
                                                                     "malformed": 0})],
          day + "2+0000", day + "3+0000", "fix gold[0] q01 cube members")
    write("verify", [("v1:q01", "pass", "gold[0] q01", {"rows_compared": 1}),
                     ("v1:q02", "pass", "gold[1] q02", {"rows_compared": 1})], day + "4+0000", day + "5+0000")
    write("reason", [("shacl:meta:generated", "pass", "", {})],
          "2026-12-21T23:59:59+0000", "2026-12-22T00:00:00+0000")
    args = SimpleNamespace(permitted_assumptions=None, epistemic_audit=False, spec_lock=None, require_doctor=False,
                           failure_attribution=False, blast_radius=None, guardrail_check=None,
                           challenge_check=None, pair_check=False)
    report.run(cfg, args, out)
    summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
    active = report.active_assumptions(summary, report.read_results(out), cfg)
    args.permitted_assumptions = sorted(active)
    report_res = report.run(cfg, args, out)
    report_res.write(out)
    return cfg_path, out
