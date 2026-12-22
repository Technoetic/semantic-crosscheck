"""report stage: one summary of every stage result, for people (report.md) and machines (report.json).

Each stage judges only its own checks, but the question a reviewer or an agent asks is "is the whole pipeline
green for the current data and model, and if not, what do I fix first?". A report that passes because a stage
never ran, or ran before the data it checked was reloaded, would answer that question wrongly. So:
  - Required stages are build, cube and verify, plus reason when the configuration has an [ontology] or any
    [[shapes]] (every stage when there is no configuration to tell). Each gets a `stage:<name>` check: its status
    recomputed from its checks (fail-closed, so a hand-edited result cannot look better), `not_run` with
    reason=missing when it has no result, and at least `not_run` with reason=stale when it is older than a stage it
    depends on. A stage whose own result is not_run (a narrowed run, a build with nothing to build) is no pass.
  - Staleness follows DEPENDS: build after demo; reason and cube after build; verify after build and cube. A stage
    that started before a dependency finished its latest run is stale, so is every stage that depends on a stale
    one, and so is a stage whose run times cannot be read (freshness cannot be shown). A cube result whose `cube:meta`
    recorded another Cube version or SQL planner than cube_run pins is stale (cube_runtime_changed), and so is one
    whose `cube:meta` recorded neither (cube_runtime_missing): it cannot be shown to have been served by the pinned
    Cube and planner.
  - doctor and demo are optional: a stage that did not run is not required, but a result that is present and failed
    still fails the report (a broken privilege model or a failed load is real). An optional stage without a
    decisive result (not_run, or stale) is listed as not proven and does not count.
  - The report lists the checks that did not pass with the crosscheck.toml entry to fix, every not_proven line and
    every next_safe_action, and names the trusted code: `sql_violation` predicates and gold SQL run as written.
  - With a verify result, it also says what kind of evidence each check of an included stage is (evidence.py:
    authored, recomputed, generated, structural, mutation) and repeats what verify recorded about mutant detection,
    facets without authored evidence and comparisons without rows: report.json `evidence`, a `## Evidence` section
    and `  EVIDENCE  ` console lines. This is disclosure only and never changes a status.
The overall status can therefore only be pass when every required stage ran, is current and passed.

An optional [semantic_preflight] table also requires explicitly selected local
contract/plan evidence. That diagnostic stays outside the default pipeline; its
selected-file/content/generator binding and recomputed declarations are checked
separately. Protected report output aliases fail before cleanup or publication.

Without a revision query, everything comes from stage results and local fingerprints and the database is not
contacted. With source.data_revision_sql_file configured, fresh read-only source/Cube probes bind the saved
evidence to the current owner-maintained data revision. A missing, changed or unreadable binding cannot pass.
"""

import json
import time
from datetime import datetime
from pathlib import Path

from . import config, contract_evidence, contracts, cube_run, epistemic_audit, evidence as kinds, metric_evidence, provenance, runtime_provenance
from .result import EXIT_CONFIG, STATUSES, Result, StageError, inputs_fingerprint, load_result
from .result_contract import ResultContractError, invalid_result, validate_result

PIPELINE = ("doctor", "demo", "build", "reason", "cube", "verify")
DEPENDS = {"build": ("demo",), "reason": ("build",), "cube": ("build",), "verify": ("build", "cube")}
ALWAYS_REQUIRED = ("build", "cube", "verify")
SEVERITY = {"pass": 0, "not_run": 1, "fail": 2, "error": 3}
ASSUMPTION_CODES = (
    "accepted_gaps_present",
    "catalog_hygiene_warnings",
    "collation_version_mismatch",
    "data_rules_not_counted",
    "deployed_view_relations_unverified",
    "doctor_not_run",
    "facet_gaps_present",
    "generated_only_mutant_kills",
    "gold_generated_text",
    "gold_no_rows",
    "narrowed_mutation_operators",
    "trusted_sql_present",
    "unattributed_mutant_kills",
    "unbound_data_revision",
    "unbound_runtime_evidence",
    "verification_evidence_missing",
    "view_security_definer",
    "zero_row_authored_checks",
)
_ASSUMPTION_SET = frozenset(ASSUMPTION_CODES)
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
# which recorded inputs a stage depends on (result.inputs_fingerprint keys)
INPUTS = {stage: ("config_sha256", "engine_sha256", "revision_query_sha256") for stage in ("build", "reason", "cube")}
INPUTS["verify"] = ("config_sha256", "gold_sha256", "engine_sha256", "revision_query_sha256")
_INPUT_NAMES = {"config_sha256": "crosscheck.toml", "gold_sha256": "gold SQL",
                "engine_sha256": "verification engine", "revision_query_sha256": "data revision query"}
TRUSTED_NOTE = ("`sql_violation` predicates and gold SQL files are trusted code from the configuration: the harness "
                "runs them as written (values only as bound parameters) and does not generate or validate them, so "
                "review them like code.")
DATA_RULES_NOTE = ("data rules ([data_rules]) run in the separate data-rules stage; report does not read "
                   "data_rules/result.json, so data-rule findings do not change this verdict")
_TIME = "%Y-%m-%dT%H:%M:%S%z"


def _list(r: dict, key: str) -> list:
    v = r.get(key)
    return v if isinstance(v, list) else []


def _checks(r: dict) -> list[dict]:
    try:
        return validate_result(r)["checks"]
    except ResultContractError:
        return invalid_result()["checks"]


def _worst(a: str, b: str) -> str:
    return a if SEVERITY[a] >= SEVERITY[b] else b


def stage_status(r: dict) -> str:
    """Fail-closed status recomputed from the checks; the recorded status can only make it worse."""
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


def counts(r: dict) -> dict:
    out = {s: 0 for s in STATUSES}
    for c in _checks(r):
        s = c.get("status")
        out[s if s in out else "error"] += 1
    return out


DOCTOR_INPUTS = ("config_sha256", "engine_sha256", "revision_query_sha256")


def required_stages(cfg, *, require_doctor: bool = False) -> list[str]:
    """build, cube and verify; reason with [ontology] or [[shapes]] (or unknown cfg); doctor when opted in."""
    reason = cfg is None or bool(cfg.ontology.hierarchy) or bool(cfg.shapes)
    need_doc = require_doctor or (cfg is not None and getattr(cfg.verify, "doctor_observation", "disclose") == "require")
    required = [s for s in PIPELINE if s in ALWAYS_REQUIRED or (s == "reason" and reason) or (s == "doctor" and need_doc)]
    if cfg is not None and cfg.semantic_preflight is not None:
        required.append(contract_evidence.STAGE)
    return required


def _stage_order(required):
    return (*PIPELINE, contract_evidence.STAGE) if contract_evidence.STAGE in required else PIPELINE


def _brief(detail) -> str:
    if not isinstance(detail, dict):
        return ""
    return " ".join(f"{k}={v}" for k, v in detail.items() if not isinstance(v, (dict, list)))[:200]


def _when(text) -> datetime | None:
    try:
        return datetime.strptime(text, _TIME)
    except (TypeError, ValueError):
        return None


def cube_runtime_staleness(r: dict, current: dict) -> str | None:
    """Fixed stale reason when the `cube:meta` check of a result recorded another Cube version or SQL planner than
    `current` (cube_run.runtime_facts), or not both; None when it agrees or the result has no `cube:meta` (the stage
    stopped before Cube served anything, and its own error keeps it from passing). Since this release every served
    run writes `cube:meta`; an older result that passed without one (a 0.3.0 /meta answering JSON null) is still
    stale, through inputs_changed, because its recorded engine_sha256 differs from the current engine."""
    meta = next((c for c in _checks(r) if c.get("id") == "cube:meta"), None)
    if meta is None:
        return None
    detail = meta.get("detail") if isinstance(meta.get("detail"), dict) else {}
    recorded = {key: detail.get(key) for key in current}
    if any(value is None for value in recorded.values()):
        return "cube_runtime_missing"
    return None if recorded == current else "cube_runtime_changed"


def staleness(results: dict, current_inputs: dict | None = None, current_provenance: dict | None = None,
              current_runtime: dict | None = None, current_cube: dict | None = None, *,
              require_doctor: bool = False) -> dict:
    """{stage: {"after": dependency, "why": key of STALE_WHY}} for every stale stage, decided in pipeline order so
    that a stage depending on a stale stage is stale too. With current_inputs (result.inputs_fingerprint of the
    current configuration), a stage that recorded different or no inputs is stale as well. current_cube is the Cube
    version and SQL planner the cube stage must have recorded (cube_run.runtime_facts of the pinned version when
    None)."""
    if current_cube is None:
        current_cube = cube_run.runtime_facts(config.CUBE_VERSION)
    stale = {}
    for stage in PIPELINE:
        if stage not in results:
            continue
        if current_inputs:
            recorded = results[stage].get("inputs") or {}
            expected_keys = DOCTOR_INPUTS if (stage == "doctor" and require_doctor) else INPUTS.get(stage, ())
            changed = [k for k in expected_keys if recorded.get(k) != current_inputs.get(k)]
            if changed:
                stale[stage] = {"after": _INPUT_NAMES[changed[0]], "why": "inputs_changed"}
                continue
        if stage == "cube":
            why = cube_runtime_staleness(results[stage], current_cube)
            if why:
                stale[stage] = {"after": "Cube runtime", "why": why}
                continue
        if current_provenance is not None and stage in provenance.DATA_STAGES:
            why = provenance.evidence_staleness(results[stage].get("provenance"), current_provenance)
            if why:
                stale[stage] = {"after": "data revision", "why": why}
                continue
        if current_runtime is not None and stage in provenance.DATA_STAGES:
            why = runtime_provenance.evidence_staleness(results[stage].get('runtime_evidence'), current_runtime)
            if why:
                stale[stage] = {'after': 'actual runtime', 'why': why}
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


def stale_text(stage: str, info: dict) -> str:
    return STALE_WHY[info["why"]].format(stage=stage, dep=info["after"])


def read_results(out: Path) -> dict:
    """Stage results present in out, in pipeline order; an unreadable result becomes a synthetic error result."""
    results = {}
    for stage in PIPELINE:
        try:
            r = load_result(out, stage)
        except (OSError, ValueError):
            r = False
        if r is None:
            continue
        if not isinstance(r, dict):
            r = invalid_result()
            r["next_safe_action"] = f"rerun `sxc.py {stage}`: its result.json could not be read"
        results[stage] = r
    return results


def counted_status(status: str, required: bool, stale: dict | None) -> str | None:
    """The status a stage contributes to the overall verdict, or None when an optional stage does not count."""
    if required:
        return _worst(status, "not_run") if stale else status
    if stale or status == "not_run":
        return None
    return status


def _trusted(cfg) -> dict:
    if cfg is None:
        return {"shapes": [], "gold": []}
    return {"shapes": [s.id for s in cfg.shapes if s.sql_violation],
            "gold": [{"id": g.id, "sql": g.sql} for g in cfg.gold]}


def _add_stage_checks(res: Result, results: dict, statuses: dict, required: list[str], stale: dict,
                      counted: dict) -> None:
    for stage in _stage_order(required):
        if stage not in results:
            if stage in required:
                res.add(f"stage:{stage}", "not_run", "", reason="missing", required=True)
            elif stage == "doctor":
                res.not_proven.append("stage doctor was not run, so the check role's privileges (read-only on the "
                                      "source tables) and the optional components were not verified")
            continue
        r = results[stage]
        if counted[stage] is None:
            why = stale_text(stage, stale[stage]) if stage in stale else f"its own status is {statuses[stage]}"
            res.not_proven.append(f"stage {stage} is optional for this configuration and has no decisive result ({why}); "
                                  "it does not count towards the overall status")
            continue
        first_bad = next((c for c in _checks(r) if c.get("status") != "pass"), {})
        detail = {**counts(r), "not_proven": len(_list(r, "not_proven")), "required": stage in required}
        if stage in stale:
            detail.update(reason="stale", after=stale[stage]["after"], why=stale[stage]["why"], last_status=statuses[stage])
        res.add(f"stage:{stage}", counted[stage], str(first_bad.get("config_ref", "")), **detail)


def _evidence(results: dict, counted: dict, required: list[str], stale: dict) -> dict:
    """The `evidence` key of report.json (only with a verify result): the checks of every included stage by evidence
    kind, and what verify recorded about mutants, facets, zero rows and gold text. A stage is included when it has a
    result that counts towards the verdict and is not stale; a stale stage, a required stage without a result and an
    optional stage that does not count are listed as excluded."""
    included, excluded = {}, []
    for stage in _stage_order(required):
        if stage not in results:
            if stage in required:
                excluded.append({"stage": stage, "why": "missing"})
        elif stage in stale:
            excluded.append({"stage": stage, "why": "stale"})
        elif counted.get(stage) is None:
            excluded.append({"stage": stage, "why": "not_counted"})
        else:
            included[stage] = _checks(results[stage])
    verify = results["verify"]
    try:
        validate_result(verify)
        recorded = verify.get("evidence")
    except ResultContractError:
        recorded = None
    return kinds.summarise(included, excluded, _checks(verify), recorded)


def _next_action(results: dict, counted: dict, required: list[str], stale: dict) -> str:
    """The first thing to do, in pipeline order: fix a stage that is current and did not pass, or (re)run the stages
    that are stale or missing."""
    if not results:
        after_doc = [r for r in required if r != "doctor"]
        return f"run `sxc.py doctor`, then {', '.join(after_doc)} (for the demo: demo before build), then rerun report"
    todo = [s for s in _stage_order(required) if (s in required and s not in results) or (s in stale and counted.get(s) is not None)]
    for stage in _stage_order(required):
        if stage in todo:
            if stage == contract_evidence.STAGE:
                return ('Run `sxc.py semantic-preflight --config FILE --contract CONFIGURED_CONTRACT '
                        '--plan CONFIGURED_PLAN` with the configured files, then rerun report.')
            return _rerun_action(todo, results)
        status = counted.get(stage)
        if status not in (None, "pass"):
            hint = results[stage].get("next_safe_action") or f"fix its failing checks and rerun `sxc.py {stage}`"
            return f"fix {stage} first ({status}): {hint}"
    return ("every required stage ran after the stages it depends on and passed; rerun the pipeline after changing "
            "crosscheck.toml or the source data")


def _rerun_action(todo: list[str], results: dict) -> str:
    stale = [s for s in todo if s in results]
    missing = [s for s in todo if s not in results]
    if stale and missing:
        return (f"rerun the stale stages ({', '.join(stale)}) and run the stages that have not run yet "
                f"({', '.join(missing)}), in the order {', '.join(todo)}, then rerun report")
    if stale:
        return f"rerun the stale stages ({', '.join(stale)}), in this order, then rerun report"
    return f"run the stages that have not run yet ({', '.join(missing)}), in this order, then rerun report"


def _stage_summary(r: dict, status: str, required: bool, stale: dict | None, counted: str | None) -> dict:
    return {
        "status": status,
        "counted_as": counted,
        "required": required,
        "stale": dict(stale) if stale else None,
        "counts": counts(r),
        "failing": [{"id": str(c.get("id", "")), "status": str(c.get("status", "")),
                     "config_ref": str(c.get("config_ref", "")), "detail": _brief(c.get("detail"))}
                    for c in _checks(r) if c.get("status") != "pass"],
        "not_proven": [str(n) for n in _list(r, "not_proven")],
        "next_safe_action": str(r.get("next_safe_action", "")),
        "started_at": str(r.get("started_at", "")),
        "finished_at": str(r.get("finished_at", "")),
    }


def _md(text) -> str:
    return str(text).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def parse_permitted_assumptions(raw) -> frozenset[str] | None:
    """Parse opt-in --permitted-assumptions CSV (or 'none') against ASSUMPTION_CODES."""
    if raw is None:
        return None
    if isinstance(raw, str):
        tokens = [part.strip() for part in raw.split(",")]
    elif isinstance(raw, (list, tuple, set, frozenset)):
        tokens = [str(part).strip() for part in raw]
    else:
        raise StageError("--permitted-assumptions must be a comma-separated list of assumption codes or 'none'",
                         EXIT_CONFIG)
    if not tokens or any(not tok for tok in tokens):
        raise StageError("--permitted-assumptions must not be empty; pass 'none' for an empty allowlist", EXIT_CONFIG)
    if "none" in tokens:
        if len(tokens) != 1:
            raise StageError("--permitted-assumptions: 'none' cannot be combined with other assumption codes",
                             EXIT_CONFIG)
        return frozenset()
    unknown = sorted(set(tokens) - _ASSUMPTION_SET)
    if unknown:
        raise StageError(f"--permitted-assumptions: unknown assumption code(s): {', '.join(unknown)}", EXIT_CONFIG)
    return frozenset(tokens)


def _pos_int(value) -> bool:
    return type(value) is int and value > 0


def _has_runtime_collation_drift(runtime_obj) -> bool:
    if not isinstance(runtime_obj, dict):
        return False
    components = runtime_obj.get("components")
    if not isinstance(components, dict):
        return False
    pg = components.get("postgres")
    if not isinstance(pg, dict):
        return False
    return any(isinstance(side, dict) and side.get("collation_version_mismatch") is True for side in pg.values())


def _doctor_assumptions(results: dict, summary: dict) -> set[str]:
    found: set[str] = set()
    stages = summary.get("stages")
    doctor_summary = stages.get("doctor") if isinstance(stages, dict) else None
    if "doctor" not in results or not isinstance(doctor_summary, dict) or doctor_summary.get("counted_as") is None:
        found.add("doctor_not_run")
        return found
    for check in _checks(results["doctor"]):
        cid = check.get("id")
        detail = check.get("detail")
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
            hygiene_flags = (
                detail.get("row_security") is True,
                detail.get("child_partition_row_security") is True,
                relkind == "f",
                detail.get("child_foreign_partitions") is True,
                str(detail.get("relpersistence", "p")) == "u",
                detail.get("child_unlogged_partitions") is True,
                _pos_int(detail.get("unvalidated_constraints")),
                _pos_int(detail.get("child_unvalidated_constraints")),
                _pos_int(detail.get("not_enforced_constraints")),
                _pos_int(detail.get("child_not_enforced_constraints")),
                _pos_int(detail.get("disabled_constraint_triggers")),
                _pos_int(detail.get("child_disabled_constraint_triggers")),
                _pos_int(detail.get("invalid_indexes")),
                _pos_int(detail.get("child_invalid_indexes")),
                _pos_int(detail.get("generated_columns")),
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
            if any(hygiene_flags):
                found.add("catalog_hygiene_warnings")
    return found


def _evidence_assumptions(results: dict, summary: dict) -> set[str]:
    found: set[str] = set()
    ev = summary.get("evidence")
    if "verify" not in results or not isinstance(ev, dict):
        return found
    if not ev.get("observation_recorded", False):
        found.add("verification_evidence_missing")
        return found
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


def _verify_has_recorded_lineage(verify_res: dict) -> bool:
    raw_ev = verify_res.get("evidence")
    if not isinstance(raw_ev, dict):
        return False
    raw_gold = raw_ev.get("gold")
    return isinstance(raw_gold, list) and any(isinstance(row, dict) and "lineage" in row for row in raw_gold)


def _deployed_lineage_unverified(results: dict, summary: dict, cfg) -> bool:
    """True when deployed view-relation lineage is configured/observed without a current passing catalog check."""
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
    return cfg_lineage or ev_lineage or _verify_has_recorded_lineage(verify_res)


def active_assumptions(summary: dict, results: dict, cfg) -> list[str]:
    """Derive sorted closed-enum active trust assumptions from structured report receipts only."""
    found: set[str] = set()
    prov = summary.get("provenance")
    if isinstance(prov, dict) and prov.get("binding") == "unbound":
        found.add("unbound_data_revision")
    rt = summary.get("runtime_evidence")
    if isinstance(rt, dict) and rt.get("binding") == "unbound":
        found.add("unbound_runtime_evidence")
    if _has_runtime_collation_drift(rt):
        found.add("collation_version_mismatch")
    for stage_result in results.values():
        if isinstance(stage_result, dict) and _has_runtime_collation_drift(stage_result.get("runtime_evidence")):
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


def render_md(summary: dict) -> str:
    lines = ["# semantic-crosscheck report", "",
             f"Overall: **{summary['status'].upper()}**"
             + (f", config `{_md(summary['config'])}`" if summary["config"] else "")
             + f", generated {summary['generated_at']}", ""]
    if summary.get("metric_evidence"):
        lines.extend(metric_evidence.markdown(summary["metric_evidence"]))
    lines += [f"Required stages: {', '.join(summary['required'])}. The overall status passes only when each of them "
             "ran after the stages it depends on and passed.", "",
             "| Stage | Status | Pass | Fail | Error | Not run | Not proven | Finished |",
             "|---|---|---:|---:|---:|---:|---:|---|"]
    for stage in _stage_order(summary["required"]):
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
    for stage in _stage_order(summary["required"]):
        if stage in summary["missing_required"]:
            blockers.append(f"- {stage}: required, but it has not run (no {stage}/result.json)")
        elif stage in stale and summary["stages"][stage]["counted_as"] is not None:
            blockers.append(f"- {stage}: stale ({_md(stale_text(stage, stale[stage]))}); rerun it")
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

    if "epistemic_audit" in summary:
        lines += [""] + epistemic_audit.render_md(summary["epistemic_audit"])

    if "contract_lock" in summary:
        lock = summary["contract_lock"]
        lines += [
            "", "## Contract lock", "",
            f"- Contract lock verdict: **{'PASS' if lock['passed'] else 'FAIL'}**",
            f"- Declarations locked: {lock['locked_count']} (current: {lock['current_count']})",
            f"- Drifted: {len(lock['drifted'])}, removed: {len(lock['removed'])}, "
            f"added: {len(lock['added'])}, relocated: {len(lock['relocated_unapproved'])}",
        ]

    if "blast_radius" in summary:
        from . import spanner_cg
        lines += [""] + spanner_cg.render_md(summary["blast_radius"])

    if "failure_attribution" in summary:
        lines += [""] + epistemic_audit.render_failure_attribution_md(summary["failure_attribution"])

    lines += ["", "## Not proven", ""]
    gaps = [f"{stage}: {n}" for stage, s in summary["stages"].items() for n in s["not_proven"]]
    gaps += [f"report: {n}" for n in summary["not_proven"]]
    lines += [f"- {_md(n)}" for n in gaps] or ["Nothing listed."]

    binding = summary.get("provenance", {}).get("binding", "unbound")
    lines += ["", f"Data revision binding: **{_md(binding)}**. Only revision hashes are retained."]
    runtime_binding = summary.get('runtime_evidence', {}).get('binding', 'unbound')
    lines += ["", f"Actual runtime binding: **{_md(runtime_binding)}**. Only normalized versions and artifact/setting hashes are retained."]
    if runtime_binding == 'unbound':
        lines += ["", runtime_provenance.UNBOUND_NOTE + '.']

    lines += ["", "## Next safe actions", ""]
    actions = [f"{stage}: {s['next_safe_action']}" for stage, s in summary["stages"].items() if s["next_safe_action"]]
    actions.append(f"report: {summary['next_safe_action']}")
    lines += [f"- {_md(a)}" for a in actions]

    lines += ["", "## Trusted code", "", TRUSTED_NOTE, ""]
    trusted = summary["trusted_sql"]
    lines += [f"- shape `{_md(s)}` (sql_violation)" for s in trusted["shapes"]]
    lines += [f"- gold `{_md(g['id'])}`: `{_md(g['sql'])}`" for g in trusted["gold"]]
    if not trusted["shapes"] and not trusted["gold"]:
        lines.append("- none in this configuration")
    return "\n".join(lines) + "\n"


def run(cfg, args, out: Path) -> Result:
    out = Path(out)
    permitted_assumptions = parse_permitted_assumptions(getattr(args, "permitted_assumptions", None))
    run_epistemic_audit = bool(getattr(args, "epistemic_audit", False))
    failure_attribution_flag = bool(getattr(args, "failure_attribution", False))
    blast_radius_path = getattr(args, "blast_radius", None)
    guardrail_check_path = getattr(args, "guardrail_check", None)
    blast_radius_old = config.load(blast_radius_path) if (blast_radius_path and cfg is not None) else None
    spec_lock_path = getattr(args, "spec_lock", None)
    if cfg is not None and cfg.semantic_preflight is not None:
        contract_evidence.preflight(cfg, out)
    res = Result("report")
    results = read_results(out)
    need_doctor = bool(getattr(args, "require_doctor", False)) or (
        cfg is not None and getattr(cfg.verify, "doctor_observation", "disclose") == "require"
    )
    required = required_stages(cfg, require_doctor=need_doctor)
    evidence = contract_evidence.inspect(cfg, out) if contract_evidence.STAGE in required else None
    try:
        current = provenance.current_probe(cfg)
    except provenance.RevisionError as problem:
        current = {"schema_version": 1, "binding": "error", "reason": problem.reason}
        res.add("data_revision:current", "error", "source.data_revision_sql_file", reason=problem.reason)
    res.provenance = current
    res.not_proven.append(provenance.UNBOUND_NOTE if current["binding"] == "unbound" else provenance.BOUND_NOTE)
    try:
        current_runtime = runtime_provenance.current_probe(cfg)
    except runtime_provenance.RuntimeEvidenceError as problem:
        current_runtime = {'schema_version': 1, 'binding': 'error', 'reason': problem.reason}
        res.add('runtime_evidence:current', 'error', 'source.runtime_evidence', reason=problem.reason)
    res.runtime_evidence = current_runtime
    if current_runtime['binding'] != 'unbound':
        res.not_proven.append(runtime_provenance.BOUND_NOTE)
    cube_version = cfg.cube.version if cfg is not None else config.CUBE_VERSION
    stale = staleness(results, inputs_fingerprint(cfg), current, current_runtime, cube_run.runtime_facts(cube_version), require_doctor=need_doctor)
    if evidence is not None:
        evidence.refresh()
        if evidence.result is not None:
            results[contract_evidence.STAGE] = evidence.result
        if evidence.stale:
            stale[contract_evidence.STAGE] = evidence.stale
        res.not_proven.append(contract_evidence.NOTE)
    if getattr(cfg, "data_rules", None) is not None:
        res.not_proven.append(DATA_RULES_NOTE)
    base_checks = list(res.checks)
    base_not_proven = list(res.not_proven)

    def assemble():
        res.checks = list(base_checks)
        res.not_proven = list(base_not_proven)
        statuses = {stage: stage_status(r) for stage, r in results.items()}
        # Malformed optional evidence cannot disappear as a stale execution.
        counted = {stage: ('error' if any(c['id'] == 'result_file' and c['status'] == 'error' for c in _checks(r))
                           else counted_status(statuses[stage], stage in required, stale.get(stage)))
                   for stage, r in results.items()}
        _add_stage_checks(res, results, statuses, required, stale, counted)
        res.next_safe_action = _next_action(results, counted, required, stale)
        summary = {
            "status": res.status,
            "generated_at": time.strftime(_TIME),
            "config": cfg.path.name if cfg is not None else "",
            "required": required,
            "stages": {stage: _stage_summary(r, statuses[stage], stage in required, stale.get(stage), counted[stage])
                       for stage, r in results.items()},
            "not_run": [s for s in _stage_order(required) if s not in results],
            "missing_required": [s for s in required if s not in results],
            "stale": [{"stage": s, **info} for s, info in stale.items()],
            "not_proven": res.not_proven,
            "trusted_sql": _trusted(cfg),
            "provenance": current,
            "runtime_evidence": current_runtime,
            "next_safe_action": res.next_safe_action,
        }
        # Console evidence is a dynamic attribute. Result serialises only its dataclass fields.
        res._evidence_lines = []
        if "verify" in results:
            summary["evidence"] = _evidence(results, counted, required, stale)
            res._evidence_lines = kinds.console_lines(summary["evidence"])
        if cfg is not None and cfg.measures:
            summary["metric_evidence"] = metric_evidence.summarize(
                cfg, results.get("verify"), summary.get("evidence"), "verify" in stale)
        if permitted_assumptions is not None:
            active = active_assumptions(summary, results, cfg)
            disallowed = [code for code in active if code not in permitted_assumptions]
            policy_passed = not disallowed
            res.add("assumptions:permitted", "pass" if policy_passed else "fail", "",
                    permitted=sorted(permitted_assumptions), active=active, disallowed=disallowed)
            summary["assumption_policy"] = {
                "schema_version": 1,
                "permitted": sorted(permitted_assumptions),
                "active": active,
                "disallowed": disallowed,
                "passed": policy_passed,
            }
            summary["status"] = res.status
            if not policy_passed and not any(
                c.status != "pass" for c in res.checks if c.id != "assumptions:permitted"
            ):
                action = (f"resolve disallowed assumptions ({', '.join(disallowed)}) or explicitly allow them with "
                          "--permitted-assumptions, then rerun report")
                res.next_safe_action = action
                summary["next_safe_action"] = action
        if spec_lock_path:
            if cfg is None:
                res.add("contracts:lock", "not_run", "", reason="config_required")
                summary["status"] = res.status
                if not any(c.status != "pass" for c in res.checks if c.id != "contracts:lock"):
                    action = "pass --config with --spec-lock so the report can verify the pinned specification lock"
                    res.next_safe_action = action
                    summary["next_safe_action"] = action
            else:
                lock_rep = contracts.verify_lock(cfg, Path(spec_lock_path))
                res.add(
                    "contracts:lock",
                    "pass" if lock_rep["passed"] else "fail",
                    "",
                    integrity_ok=lock_rep["integrity_ok"],
                    locked_count=lock_rep["locked_count"],
                    current_count=lock_rep["current_count"],
                    drifted_count=len(lock_rep["drifted"]),
                    removed_count=len(lock_rep["removed"]),
                    added_count=len(lock_rep["added"]),
                    relocated_count=len(lock_rep["relocated_unapproved"]),
                    lock_sha256=lock_rep["lock_sha256"],
                )
                summary["contract_lock"] = lock_rep
                summary["status"] = res.status
                if not lock_rep["passed"] and not any(
                    c.status != "pass" for c in res.checks if c.id != "contracts:lock"
                ):
                    action = (
                        "inspect specification drift against the pinned specification lock "
                        "(sxc.py contracts --check), restore unintended edits or re-snapshot after review"
                    )
                    res.next_safe_action = action
                    summary["next_safe_action"] = action
        if guardrail_check_path:
            from . import flashprove
            if cfg is None:
                res.add("guardrail:receipt", "not_run", "", reason="config_required")
            else:
                gr = flashprove.report_guardrail_check(Path(guardrail_check_path), cfg, out, results)
                res.add("guardrail:receipt", gr.pop("status"), "", **gr)
                res.not_proven.append(flashprove.SAFEGUARD_NOTE)
            summary["status"] = res.status
        if blast_radius_path:
            if cfg is None or blast_radius_old is None:
                res.add("impact:config", "not_run", "", reason="config_required")
            else:
                from . import spanner_cg
                br = spanner_cg.impact_report(blast_radius_old, cfg)
                res.add("impact:config", "pass", "", changed_count=br["changed_count"],
                        must_rerun=br["must_rerun_stages"], reusable=br["reusable_stages"],
                        check_id_prefixes=br["check_id_prefixes"], gold_ids=br["gold_ids"],
                        check_id_total=br["check_id_total"])
                summary["blast_radius"] = br
            summary["status"] = res.status
        if run_epistemic_audit:
            report_check_views = [{"id": c.id, "status": c.status} for c in res.checks]
            ep = epistemic_audit.audit(
                out,
                res.status,
                summary,
                results,
                required,
                counted,
                stale,
                report_check_views,
            )
            wiring = ep["wiring_completeness"]
            res.add(
                "epistemic:wiring",
                "pass" if wiring["wiring_ok"] else "fail",
                "",
                complete=wiring["complete"],
                expected=len(wiring["expected_stages"]),
                included=len(wiring["included_in_verdict"]),
                on_disk=len(wiring["observed_on_disk"]),
                unwired_unknown=wiring["unwired_unknown"],
                unclassified_check_ids=wiring["unclassified_check_ids"],
            )
            summary["epistemic_audit"] = ep
            approx = ep.get("approximation")
            if isinstance(approx, dict):
                for item in approx.get("checks", []):
                    res.not_proven.append(
                        "approximate pass: a close variant within tolerance can also pass; equivalence is not proven "
                        f"(check {item.get('check_id')}, tolerance_basis={item.get('tolerance_basis')}, "
                        f"tolerance={item.get('tolerance_kind')}={item.get('tolerance_value')})")
                summary["not_proven"] = res.not_proven
            summary["status"] = res.status
            if not wiring["wiring_ok"] and not any(
                c.status != "pass" for c in res.checks if c.id != "epistemic:wiring"
            ):
                action = (
                    "inspect unwired unknown stage artifacts or unclassified check IDs reported under "
                    "epistemic_audit.wiring_completeness, then rerun report"
                )
                res.next_safe_action = action
                summary["next_safe_action"] = action
        if failure_attribution_flag:
            summary["failure_attribution"] = epistemic_audit.failure_attribution(
                summary, results, counted, stale, [{"id": c.id, "status": c.status} for c in res.checks])
        if getattr(args, "pair_check", False):
            from . import pair_binding
            pair_info = pair_binding.report_pair_check(cfg, out)
            res.add("pair:source_binding", pair_info["status"], "pairs",
                    comparisons=pair_info.get("comparisons", 0),
                    mismatched=pair_info.get("mismatched", 0),
                    mismatched_pairs=pair_info.get("mismatched_pairs", []),
                    legacy_stages=pair_info.get("legacy_stages", []),
                    **({} if "reason" not in pair_info else {"reason": pair_info["reason"]}))
            summary["pair_check"] = pair_info
            summary["status"] = res.status
        challenge_check_path = getattr(args, "challenge_check", None)
        if challenge_check_path:
            from . import challenge_contract
            cc = challenge_contract.report_challenge_check(Path(challenge_check_path))
            status = cc.pop("status")
            res.add("challenge:summary", status, "challenge", **cc)
            summary["challenge_check"] = {"status": status, **cc}
            summary["status"] = res.status
        return summary

    def changed():
        if evidence is None:
            return False
        previous = evidence.result
        evidence.refresh()
        if evidence.result is previous:
            return False
        results[contract_evidence.STAGE] = evidence.result
        stale.pop(contract_evidence.STAGE, None)
        return True

    # A late input/result change invalidates this capture permanently. Rebuild
    # the summary with an error rather than recapturing and accepting a new pass.
    summary = assemble()
    markdown = render_md(summary)
    if changed():
        summary = assemble()
        markdown = render_md(summary)
    out.mkdir(parents=True, exist_ok=True)
    def publish():
        if evidence is not None:
            contract_evidence.preflight(cfg, out)
        (out / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        (out / "report.md").write_text(markdown, encoding="utf-8", newline="\n")
    publish()
    if changed():
        summary = assemble()
        markdown = render_md(summary)
        publish()
    if evidence is not None:
        # Retain the same capture through CLI Result publication. Dynamic
        # attributes are not serialized by Result's dataclass envelope.
        res._contract_evidence = evidence
        res._contract_report_outputs = contract_evidence.capture_outputs((out / 'report.json', out / 'report.md'))
    return res
