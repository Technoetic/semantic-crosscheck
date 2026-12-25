"""Opt-in epistemic audit for the report stage (B1-B3).

Three pure-stdlib analyses attached to `report.json` and `report.md` only when
`--epistemic-audit` is passed (leaving default report outputs byte-identical):

  B1  wiring_completeness  Four-set self-audit comparing required stages,
                           registered pipeline stages, on-disk stage result
                           directories under `--out`, and stages included in
                           the verdict, plus unregistered check IDs.
  B2  verdict_basis        Closed-enum composite basis separating strong
                           independent evidence (`PASS:authored+recomputed`)
                           from vacuous, generated-only, structural-only,
                           failed, stale, missing, or errored outcomes.
  B3  discrepancy_triage   Three-way epistemic partition (`unexplained_mismatch`,
                           `needs_confirmation`, `explained_or_accepted`) with a
                           tri-state `all_checked_agree` (`True`, `False`, or
                           `None` when partial failure, missing/stale stages,
                           wiring gaps, or unconfirmed passes remain).

Only counts, booleans, closed-enum labels, check IDs and validated stage names
are emitted: never row values, SQL text, credentials, or filesystem paths.
"""

from __future__ import annotations

import math
import os
import re
import stat
from pathlib import Path
from typing import Any

from . import evidence as kinds
from .result_contract import ResultContractError, invalid_result, validate_result

SCHEMA_VERSION = 1

PIPELINE_STAGES: tuple[str, ...] = ("doctor", "demo", "build", "reason", "cube", "verify")

# Standalone / optional stages that legitimately write `<dir>/result.json`
# under an output directory outside the default operational report pipeline.
KNOWN_OPTIONAL_DISK_STAGES: frozenset[str] = frozenset({
    "boundary_schema",
    "census",
    "challenge",
    "claims",
    "constant_sensitivity",
    "contracts",
    "counterexample",
    "cube_install",
    "cube_replay",
    "data_rules",
    "decisions",
    "demo",
    "doctor",
    "error_report",
    "oracle_ledger",
    "expect",
    "grain",
    "guardrail",
    "impact",
    "knowledge_evolution",
    "measure_oracle",
    "morph_kgc",
    "odcs",
    "okf",
    "ontop",
    "ossie",
    "pgvector_defaults",
    "plan_compare",
    "rdfunit",
    "report_audit",
    "robot",
    "self_audit",
    "semantic_preflight",
    "shacl12_profile",
    "sssom",
    "mapping_evidence",
    "shacl_corpus",
    "shacl_repair",
    "signature",
    "sql_structure",
    "tlp",
    "universes",
    "pairs",
})

VERDICT_BASES: tuple[str, ...] = (
    "PASS:authored+recomputed",
    "PASS:authored_only",
    "PASS:recomputed_only",
    "PASS:vacuous_authored",
    "PASS:generated_only",
    "PASS:structural_only",
    "FAIL:authored",
    "FAIL:recomputed",
    "FAIL:mutation",
    "FAIL:generated",
    "FAIL:wiring",
    "FAIL:structural",
    "NOT_RUN:missing_required",
    "NOT_RUN:stale",
    "NOT_RUN:incomplete",
    "ERROR:runtime",
)

_SAFE_STAGE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_INVALID_DIR_TOKEN = "<unrecognized_stage_dir>"
_REPORT_PROBE_IDS = frozenset({"data_revision:current", "runtime_evidence:current"})
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_reparse_or_symlink(path: Path) -> tuple[bool, os.stat_result | None]:
    try:
        if path.is_symlink():
            return True, None
        st = os.lstat(path)
    except OSError:
        return True, None
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0):
        return True, None
    if getattr(st, "st_file_attributes", 0) & _REPARSE_FLAG:
        return True, None
    return False, st


def _is_plain_dir(path: Path) -> bool:
    """True only for a real, non-symlink, non-reparse directory."""
    blocked, st = _is_reparse_or_symlink(path)
    return not blocked and st is not None and stat.S_ISDIR(st.st_mode)


def _is_plain_file(path: Path) -> bool:
    """True only for a real, non-symlink, non-reparse regular file."""
    blocked, st = _is_reparse_or_symlink(path)
    return not blocked and st is not None and stat.S_ISREG(st.st_mode)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _safe_checks(result_doc: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        return list(validate_result(result_doc)["checks"])
    except ResultContractError:
        return list(invalid_result()["checks"])


def _scan_disk_stages(out: Path) -> list[str]:
    """Return sorted relative stage dir names holding a plain result.json (excluding report)."""
    if not _is_plain_dir(out):
        return []
    found: set[str] = set()
    try:
        entries = list(out.iterdir())
    except OSError:
        return []
    for entry in entries:
        name = entry.name
        if name == "report":
            continue
        if not _is_plain_dir(entry):
            continue
        if not _is_plain_file(entry / "result.json"):
            continue
        found.add(name if _SAFE_STAGE_NAME.fullmatch(name) else _INVALID_DIR_TOKEN)
    return sorted(found)


def _unregistered_checks(results: dict[str, dict[str, Any]], counted: dict[str, str | None]) -> list[str]:
    """Return sorted `stage/check_id` entries that no rule in evidence.RULES recognizes."""
    missing: set[str] = set()
    for stage, doc in results.items():
        if counted.get(stage) is None:
            continue
        for check in _safe_checks(doc):
            cid = check.get("id")
            if not isinstance(cid, str) or cid == "result_file":
                continue
            if kinds.rule_of(stage, cid) is None:
                missing.add(f"{stage}/{cid}")
    return sorted(missing)


def wiring_completeness(
    out: Path,
    results: dict[str, dict[str, Any]],
    required: list[str],
    counted: dict[str, str | None],
    stale: dict[str, Any],
) -> dict[str, Any]:
    """B1: four-set self-audit of expected, registered, on-disk, and verdict-included stages."""
    expected_stages = list(required)
    registered_stages = sorted(set(PIPELINE_STAGES) | set(expected_stages))
    observed_on_disk = _scan_disk_stages(Path(out))
    included_in_verdict = [stage for stage in results if counted.get(stage) is not None]
    registered_missing_stages = [stage for stage in expected_stages if stage not in results]
    stale_required_stages = [stage for stage in expected_stages if stage in stale]

    known_active = set(results) | set(expected_stages)
    unwired_known_optional = sorted(
        stage for stage in observed_on_disk
        if stage not in known_active and stage in KNOWN_OPTIONAL_DISK_STAGES
    )
    unwired_unknown = sorted(
        stage for stage in observed_on_disk
        if stage not in known_active and stage not in KNOWN_OPTIONAL_DISK_STAGES
    )
    unclassified_check_ids = _unregistered_checks(results, counted)
    wiring_ok = not unwired_unknown and not unclassified_check_ids
    complete = wiring_ok and not registered_missing_stages and not stale_required_stages

    return {
        "schema_version": SCHEMA_VERSION,
        "expected_stages": expected_stages,
        "registered_stages": registered_stages,
        "observed_on_disk": observed_on_disk,
        "included_in_verdict": included_in_verdict,
        "registered_missing_stages": registered_missing_stages,
        "stale_required_stages": stale_required_stages,
        "unwired_known_optional": unwired_known_optional,
        "unwired_unknown": unwired_unknown,
        "unclassified_check_ids": unclassified_check_ids,
        "wiring_ok": wiring_ok,
        "complete": complete,
    }


def _gold_kinds_map(
    results: dict[str, dict[str, Any]],
    counted: dict[str, str | None],
    summary: dict[str, Any],
    stale: dict[str, Any],
) -> dict[str, str]:
    """Extract verified gold evidence kinds only from a fresh, consistent verify result."""
    if "verify" in stale or counted.get("verify") is None or "verify" not in results:
        return {}
    ev_summary = summary.get("evidence")
    if isinstance(ev_summary, dict) and ev_summary.get("observation_recorded") is not True:
        return {}
    verify_doc = results["verify"]
    try:
        validated = validate_result(verify_doc)
    except ResultContractError:
        return {}
    obs = kinds.verified_observation(validated["checks"], verify_doc.get("evidence"))
    if obs is None:
        return {}
    golds, _ = kinds.gold_kinds(obs["gold"])
    return golds


def _zero_row_id_set(summary: dict[str, Any]) -> set[str]:
    ev = summary.get("evidence")
    if not isinstance(ev, dict):
        return set()
    ids: set[str] = set()
    for key in ("zero_row_checks", "empty_stratum_zero_row_checks"):
        raw = ev.get(key)
        if isinstance(raw, list):
            ids.update(item for item in raw if isinstance(item, str))
    return ids


def _is_zero_row_check(cid: str, detail: dict[str, Any], zero_ids: set[str]) -> bool:
    if cid in zero_ids:
        return True
    if detail.get("empty") is True or detail.get("empty_stratum") is True:
        return True
    bindings = detail.get("bindings")
    empty_bindings = detail.get("empty_bindings")
    return type(bindings) is int and type(empty_bindings) is int and bindings > 0 and empty_bindings == bindings


def _select_pass_basis(
    authored_non_empty: int,
    authored_zero_row: int,
    recomputed: int,
    generated: int,
) -> str:
    if authored_non_empty > 0 and recomputed > 0:
        return "PASS:authored+recomputed"
    if authored_non_empty > 0:
        return "PASS:authored_only"
    if recomputed > 0:
        return "PASS:recomputed_only"
    if authored_zero_row > 0:
        return "PASS:vacuous_authored"
    if generated > 0:
        return "PASS:generated_only"
    return "PASS:structural_only"


def _select_fail_basis(failed_kinds: set[str], wiring_ok: bool) -> str:
    for kind, label in (
        ("authored", "FAIL:authored"),
        ("recomputed", "FAIL:recomputed"),
        ("mutation", "FAIL:mutation"),
        ("generated", "FAIL:generated"),
    ):
        if kind in failed_kinds:
            return label
    if not wiring_ok:
        return "FAIL:wiring"
    return "FAIL:structural"


def verdict_basis(
    status: str,
    summary: dict[str, Any],
    results: dict[str, dict[str, Any]],
    counted: dict[str, str | None],
    wiring: dict[str, Any],
    stale: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """B2: closed-enum composite basis explaining what evidence produced `status`."""
    stale_map = stale if stale is not None else {}
    golds = _gold_kinds_map(results, counted, summary, stale_map)
    zero_ids = _zero_row_id_set(summary)
    authored_non_empty = 0
    authored_zero_row = 0
    recomputed = 0
    generated = 0
    structural = 0
    mutation = 0
    failed_kinds: set[str] = set()

    for stage, doc in results.items():
        if counted.get(stage) is None:
            continue
        stage_stale = stage in stale_map
        for check in _safe_checks(doc):
            cid = check.get("id")
            st = check.get("status")
            detail = _as_dict(check.get("detail"))
            if not isinstance(cid, str):
                continue
            kind = kinds.check_kind(stage, cid, golds)
            if st == "fail":
                failed_kinds.add(kind)
            elif st == "pass" and not stage_stale:
                if kind == "authored":
                    if _is_zero_row_check(cid, detail, zero_ids):
                        authored_zero_row += 1
                    else:
                        authored_non_empty += 1
                elif kind == "recomputed":
                    recomputed += 1
                elif kind == "generated":
                    generated += 1
                elif kind == "structural":
                    structural += 1
                elif kind == "mutation":
                    mutation += 1

    if status == "error":
        basis = "ERROR:runtime"
    elif status == "fail":
        basis = _select_fail_basis(failed_kinds, bool(wiring.get("wiring_ok", True)))
    elif status == "not_run":
        if summary.get("missing_required"):
            basis = "NOT_RUN:missing_required"
        elif wiring.get("stale_required_stages"):
            basis = "NOT_RUN:stale"
        else:
            basis = "NOT_RUN:incomplete"
    else:
        basis = _select_pass_basis(authored_non_empty, authored_zero_row, recomputed, generated)

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "basis": basis,
        "has_independent_evidence": (authored_non_empty > 0) or (recomputed > 0),
        "authored_non_empty_pass": authored_non_empty,
        "authored_zero_row_pass": authored_zero_row,
        "recomputed_pass": recomputed,
        "generated_pass": generated,
        "structural_pass": structural,
        "mutation_pass": mutation,
    }


def _classify_passing_check(
    stage: str,
    cid: str,
    kind: str,
    detail: dict[str, Any],
    golds: dict[str, str],
    zero_ids: set[str],
    needs_confirmation: list[dict[str, str]],
    explained: list[dict[str, str]],
) -> None:
    if kind == "unclassified":
        needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "unclassified_evidence_kind"})
    if detail.get("tolerance_basis") not in (None, "exact"):
        needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "close_variant_pass"})
    if detail.get("truncated") is True:
        needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "truncated_result_pass"})
    if detail.get("build_mismatch") is True:
        needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "build_mismatch_pass"})
    if (
        detail.get("degenerate_input") is True
        or detail.get("constant_values") is True
        or (type(detail.get("zero_norm_vectors")) is int and detail["zero_norm_vectors"] > 0)
    ):
        needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "degenerate_input_pass"})
    if kind == "authored" and _is_zero_row_check(cid, detail, zero_ids):
        needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "zero_row_pass"})
    elif kind != "authored" and detail.get("empty") is True:
        needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "empty_comparison_pass"})

    if kind == "mutation":
        effective_det = kinds.detection(detail.get("killed_by"), golds)
        recorded_det = detail.get("detection")
        if recorded_det != effective_det:
            needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "v4_detection_mismatch"})
        elif effective_det in ("generated_only", "unattributed", "none"):
            needs_confirmation.append({"stage": stage, "check_id": cid, "reason": f"v4_{effective_det}"})

    if detail.get("severity") == "warning" and type(detail.get("violations")) is int and detail["violations"] > 0:
        explained.append({"stage": stage, "check_id": cid, "reason": "warning_shape_violations"})
    if type(detail.get("declared_null_as_zero")) is int and detail["declared_null_as_zero"] > 0:
        explained.append({"stage": stage, "check_id": cid, "reason": "declared_zero_if_null"})
    if type(detail.get("dropped_cycle_edges")) is int and detail["dropped_cycle_edges"] > 0:
        explained.append({"stage": stage, "check_id": cid, "reason": "cycle_edges_dropped_report_mode"})
    if cid.startswith("gold_evidence:") and type(detail.get("accepted")) is int and detail["accepted"] > 0:
        explained.append({"stage": stage, "check_id": cid, "reason": "accepted_facet_gaps"})


def discrepancy_triage(
    summary: dict[str, Any],
    results: dict[str, dict[str, Any]],
    counted: dict[str, str | None],
    wiring: dict[str, Any],
    report_checks: list[dict[str, Any]] | None = None,
    stale: dict[str, Any] | None = None,
    effective_status: str | None = None,
) -> dict[str, Any]:
    """B3: three-way epistemic triage and tri-state `all_checked_agree` (`True|False|None`)."""
    stale_map = stale if stale is not None else {}
    stale_required = set(wiring.get("stale_required_stages", ()))
    golds = _gold_kinds_map(results, counted, summary, stale_map)
    zero_ids = _zero_row_id_set(summary)
    mismatches: list[dict[str, str]] = []
    needs_confirmation: list[dict[str, str]] = []
    explained: list[dict[str, str]] = []

    for stage in wiring.get("registered_missing_stages", ()):
        needs_confirmation.append({"stage": stage, "check_id": f"stage:{stage}", "reason": "missing_required_stage"})
    for stage in wiring.get("stale_required_stages", ()):
        needs_confirmation.append({"stage": stage, "check_id": f"stage:{stage}", "reason": "stale_required_stage"})

    for stage, doc in results.items():
        stage_counted = counted.get(stage)
        if stage_counted is None:
            continue
        stage_stale = stage in stale_map
        has_fail = False
        has_error = False
        has_not_run = False
        for check in _safe_checks(doc):
            cid = check.get("id")
            st = check.get("status")
            detail = _as_dict(check.get("detail"))
            if not isinstance(cid, str):
                continue
            kind = kinds.check_kind(stage, cid, golds)
            if st == "fail":
                has_fail = True
                mismatches.append({"stage": stage, "check_id": cid, "kind": kind, "status": "fail"})
            elif st == "error":
                has_error = True
                needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "stage_error"})
            elif st == "not_run":
                has_not_run = True
                needs_confirmation.append({"stage": stage, "check_id": cid, "reason": "check_not_run"})
            elif st == "pass" and not stage_stale:
                _classify_passing_check(stage, cid, kind, detail, golds, zero_ids, needs_confirmation, explained)

        if stage_counted == "fail" and not has_fail:
            mismatches.append({"stage": stage, "check_id": f"stage:{stage}", "kind": "structural", "status": "fail"})
        elif stage_counted == "error" and not has_error:
            needs_confirmation.append({"stage": stage, "check_id": f"stage:{stage}", "reason": "stage_status_error"})
        elif stage_counted == "not_run" and stage not in stale_required and not has_not_run:
            needs_confirmation.append({"stage": stage, "check_id": f"stage:{stage}", "reason": "stage_not_run"})

    for check in report_checks or ():
        cid = check.get("id")
        st = check.get("status")
        if not isinstance(cid, str):
            continue
        if cid in ("epistemic:wiring", "assumptions:permitted", "contracts:lock") and st == "fail":
            mismatches.append({"stage": "report", "check_id": cid, "kind": "structural", "status": "fail"})
        elif cid in _REPORT_PROBE_IDS and st == "error":
            needs_confirmation.append({"stage": "report", "check_id": cid, "reason": "report_probe_error"})

    status_to_check = effective_status if effective_status is not None else summary.get("status")
    if mismatches:
        agree: bool | None = False
    elif needs_confirmation or not wiring.get("complete") or status_to_check != "pass":
        agree = None
    else:
        agree = True

    return {
        "schema_version": SCHEMA_VERSION,
        "all_checked_agree": agree,
        "counts": {
            "unexplained_mismatch": len(mismatches),
            "needs_confirmation": len(needs_confirmation),
            "explained_or_accepted": len(explained),
        },
        "unexplained_mismatch": mismatches,
        "needs_confirmation": needs_confirmation,
        "explained_or_accepted": explained,
    }


def _active_check_ids(doc: dict[str, Any]) -> set[str]:
    return {
        c["id"]
        for c in _safe_checks(doc)
        if isinstance(c, dict) and isinstance(c.get("id"), str) and c.get("status") != "not_run"
    }


def tcb_disclosure(
    summary: dict[str, Any],
    results: dict[str, dict[str, Any]],
    counted: dict[str, str | None],
    stale: dict[str, Any],
    report_checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Closed-enum active Trusted Computing Base (TCB) disclosure for current non-stale executed checks."""
    stale_set = set(stale)
    active_stages = {
        stage
        for stage in results
        if counted.get(stage) is not None and stage not in stale_set
    }
    components: set[str] = set()
    if any(s in active_stages and _active_check_ids(results[s]) for s in ("build", "verify", "reason")):
        components.add("postgresql")
    if any(s in active_stages and _active_check_ids(results[s]) for s in ("cube", "verify")):
        components.add("cube_core")
    if "reason" in active_stages:
        reason_ids = _active_check_ids(results["reason"])
        if any(cid.startswith("shacl:") and not cid.startswith("shacl:jena:") for cid in reason_ids):
            components.add("pyshacl")
        if any(cid.startswith("shacl:jena:") for cid in reason_ids):
            components.add("apache_jena_shacl")
        if any(cid.startswith(("owl:consistency", "owl:explanation", "v5:")) for cid in reason_ids):
            components.add("owlready2_hermit")
        if "owl:elk" in reason_ids:
            components.add("elk_reasoner")
        if "owl:owlrl" in reason_ids:
            components.add("owlrl_reasoner")
    trusted = _as_dict(summary.get("trusted_sql"))
    if trusted.get("gold") and "verify" in active_stages:
        components.add("authored_gold_sql")
    if trusted.get("shapes") and ("build" in active_stages or "reason" in active_stages):
        components.add("authored_sql_violation")
    if "verify" in active_stages:
        verify_ids = _active_check_ids(results["verify"])
        if any(cid.startswith("v3:closure_oracle:") for cid in verify_ids):
            components.add("independent_python_closure_oracle")
    if _as_dict(summary.get("runtime_evidence")).get("binding") == "bound":
        components.add("runtime_evidence_bound")
    if _as_dict(summary.get("provenance")).get("binding") == "bound":
        components.add("data_revision_bound")
    if any(c.get("id") == "contracts:lock" and c.get("status") == "pass" for c in (report_checks or ())):
        components.add("contract_lock_verified")
    ordered = sorted(components)
    return {
        "schema_version": SCHEMA_VERSION,
        "component_count": len(ordered),
        "active_components": ordered,
    }


def _nonneg_count(mapping: dict[str, Any], key: str) -> int:
    val = mapping.get(key, 0)
    return val if type(val) is int and val >= 0 else 0


def verdict_transferability(basis: dict[str, Any], triage: dict[str, Any]) -> dict[str, Any]:
    """Asymmetric verdict transferability (v0.55.0, informed by BioQ `/abag_reliability`).

    A confirmed failure or unexplained mismatch transfers across snapshots
    (`information_value = "high"`); a passing result on a finite data snapshot
    is strictly `snapshot_specific` and never comparable to external benchmarks.
    """
    basis_map = _as_dict(basis)
    triage_map = _as_dict(triage)
    st = str(basis_map.get("status", ""))
    counts = _as_dict(triage_map.get("counts"))
    unexplained = counts.get("unexplained_mismatch")
    has_mismatch = type(unexplained) is int and unexplained > 0
    if st == "fail" or has_mismatch:
        info_value = "high"
        transfers = True
        reason = "falsification_transfers"
    elif st == "pass" and triage_map.get("all_checked_agree") is True:
        info_value = "snapshot_specific"
        transfers = False
        reason = "finite_snapshot_pass_does_not_transfer"
    else:
        info_value = "undetermined"
        transfers = False
        reason = "incomplete_or_unconfirmed_outcome"
    return {
        "schema_version": SCHEMA_VERSION,
        "information_value": info_value,
        "transfers_across_snapshots": transfers,
        "comparable_to_external_benchmarks": False,
        "reason": reason,
    }


def evidence_basis_breakdown(basis: dict[str, Any]) -> dict[str, Any]:
    """Decompose passing checks into `own_basis` vs `via_basis` and `generated_only_share` (v0.55.0).

    Informed by BioQ `/ot_stage_basis` (`own_basis` vs `via`) and BioQ `/go`
    (`iea_only` share): distinguishes directly observed independent evidence
    (authored non-empty + recomputed) from generated-vs-generated, structural,
    or vacuous paths so high pass counts do not mask generated-only coverage.
    """
    basis_map = _as_dict(basis)
    authored_non_empty = _nonneg_count(basis_map, "authored_non_empty_pass")
    authored_zero_row = _nonneg_count(basis_map, "authored_zero_row_pass")
    recomputed = _nonneg_count(basis_map, "recomputed_pass")
    generated = _nonneg_count(basis_map, "generated_pass")
    structural = _nonneg_count(basis_map, "structural_pass")
    mutation = _nonneg_count(basis_map, "mutation_pass")

    own_basis = authored_non_empty + recomputed
    via_basis = generated + structural + authored_zero_row
    total = own_basis + via_basis + mutation
    generated_only_share = round(generated / total, 6) if total > 0 else None
    independent_share = round(own_basis / total, 6) if total > 0 else None
    generated_majority_warning = generated_only_share is not None and generated_only_share > 0.5
    return {
        "schema_version": SCHEMA_VERSION,
        "own_basis": own_basis,
        "via_basis": via_basis,
        "mutation_basis": mutation,
        "total_pass_checks": total,
        "generated_only_share": generated_only_share,
        "independent_share": independent_share,
        "generated_majority_warning": generated_majority_warning,
    }


def _numeric_error_basis(out: Path) -> dict[str, Any] | None:
    """Read error_report/result.json (a known optional diagnostic) when it carries a numeric error basis."""
    from . import flashprove
    path = Path(out) / "error_report" / "result.json"
    if not path.is_file():
        return None
    try:
        doc = _read_json(path)
    except Exception:
        return None
    return flashprove.numeric_error_basis_from_result(doc)


def _read_json(path: Path) -> Any:
    import json
    if not _is_plain_file(path) or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError()
    return json.loads(path.read_text(encoding="utf-8"))


def approximation_block(
    summary: dict[str, Any],
    results: dict[str, dict[str, Any]],
    counted: dict[str, str | None],
    stale: dict[str, Any],
) -> dict[str, Any]:
    """Non-exact (threshold/bounded_error) passing checks: a close variant inside tolerance can also pass."""
    by_basis: dict[str, int] = {}
    items: list[dict[str, Any]] = []
    for stage, doc in results.items():
        if counted.get(stage) is None or stage in stale:
            continue
        for check in _safe_checks(doc):
            cid = check.get("id")
            if check.get("status") != "pass" or not isinstance(cid, str):
                continue
            detail = _as_dict(check.get("detail"))
            basis = detail.get("tolerance_basis")
            if basis in (None, "exact"):
                continue
            basis_text = str(basis)
            by_basis[basis_text] = by_basis.get(basis_text, 0) + 1
            items.append({"stage": stage, "check_id": cid, "tolerance_basis": basis_text,
                          "tolerance_kind": str(detail.get("tolerance_kind", "")),
                          "tolerance_value": detail.get("tolerance_value")})
    return {"schema_version": SCHEMA_VERSION, "non_exact_pass_count": len(items),
            "by_basis": dict(sorted(by_basis.items())), "checks": items[:50]}


def _numeric_basis_extra(out: Path) -> dict[str, Any] | None:
    basis = _numeric_error_basis(out)
    return basis


IDENTIFIABILITY_STATUSES: tuple[str, ...] = (
    "identifiable",
    "fit_pass_but_underdetermined",
    "not_applicable",
)
IDENTIFIABILITY_REASONS: tuple[str, ...] = (
    "vacuous_zero_row_pass",
    "single_row_per_key_agg_unidentifiable",
    "degenerate_constant_input",
    "below_detectability_floor",
    "equivalent_or_unobserved_mutant",
)


def identifiability_audit(
    summary: dict[str, Any],
    results: dict[str, dict[str, Any]],
    counted: dict[str, str | None],
    stale: dict[str, Any],
) -> dict[str, Any]:
    """Zero-residual parameter degeneracy audit (v0.63.0, informed by LensAudit arXiv:2612.04426).

    Flags current passing checks where observed residual/discrepancy is zero yet the
    underlying semantic or measure parameters remain underdetermined (`fit_pass_but_underdetermined`):
      - vacuous zero-row passes (empty=True or zero_row_checks)
      - single-row-per-key aggregation degeneracy (measure_agg_to_max not killed by authored gold)
      - degenerate/constant inputs or zero-norm vectors
      - passing checks flagged below the detectability floor (arXiv:2609.00095)
      - equivalent mutants or unexercised facet gaps under a passing verdict
    Metadata only: check IDs, counts and closed-enum reason codes.
    """
    zero_ids = _zero_row_id_set(summary)
    by_reason: dict[str, int] = dict.fromkeys(IDENTIFIABILITY_REASONS, 0)
    flagged: list[dict[str, str]] = []
    passing_checked = 0

    for stage, doc in results.items():
        if counted.get(stage) is None or stage in stale:
            continue
        for check in _safe_checks(doc):
            cid = check.get("id")
            if check.get("status") != "pass" or not isinstance(cid, str):
                continue
            passing_checked += 1
            detail = _as_dict(check.get("detail"))
            if _is_zero_row_check(cid, detail, zero_ids):
                by_reason["vacuous_zero_row_pass"] += 1
                flagged.append({"stage": stage, "check_id": cid, "reason": "vacuous_zero_row_pass"})
            if cid.startswith("v4:measure_agg_to_max:") and detail.get("detection") in ("generated_only", "unattributed"):
                by_reason["single_row_per_key_agg_unidentifiable"] += 1
                flagged.append({
                    "stage": stage, "check_id": cid,
                    "reason": "single_row_per_key_agg_unidentifiable",
                })
            if (
                detail.get("degenerate_input") is True
                or detail.get("constant_values") is True
                or (type(detail.get("zero_norm_vectors")) is int and detail["zero_norm_vectors"] > 0)
            ):
                by_reason["degenerate_constant_input"] += 1
                flagged.append({"stage": stage, "check_id": cid, "reason": "degenerate_constant_input"})
            if detail.get("below_detectability_floor") is True:
                by_reason["below_detectability_floor"] += 1
                flagged.append({"stage": stage, "check_id": cid, "reason": "below_detectability_floor"})

    ev = _as_dict(summary.get("evidence"))
    mut = _as_dict(ev.get("mutation"))
    equiv_muts = _nonneg_count(mut, "equivalent")
    facets = _as_dict(ev.get("facets"))
    facet_gaps = facets.get("gaps") if isinstance(facets.get("gaps"), list) else []
    if equiv_muts > 0:
        by_reason["equivalent_or_unobserved_mutant"] += equiv_muts
        flagged.append({"stage": "verify", "check_id": "v4:suite", "reason": "equivalent_or_unobserved_mutant"})
    if facet_gaps:
        by_reason["equivalent_or_unobserved_mutant"] += len(facet_gaps)
        flagged.append({"stage": "verify", "check_id": "gold_evidence:facets", "reason": "equivalent_or_unobserved_mutant"})

    total_flagged = sum(by_reason.values())
    if total_flagged > 0:
        ident_status = "fit_pass_but_underdetermined"
    elif passing_checked > 0:
        ident_status = "identifiable"
    else:
        ident_status = "not_applicable"
    return {
        "schema_version": SCHEMA_VERSION,
        "status": ident_status,
        "passing_checks_inspected": passing_checked,
        "underdetermined_count": total_flagged,
        "by_reason": by_reason,
        "flagged": flagged[:50],
    }


def audit(
    out: Path,
    status: str,
    summary: dict[str, Any],
    results: dict[str, dict[str, Any]],
    required: list[str],
    counted: dict[str, str | None],
    stale: dict[str, Any],
    report_checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute the complete opt-in epistemic audit block for `report.json`."""
    wiring = wiring_completeness(out, results, required, counted, stale)
    effective_status = status
    if not wiring["wiring_ok"] and status in ("pass", "not_run"):
        effective_status = "fail"
    checks_with_wiring = list(report_checks or ())
    if not any(c.get("id") == "epistemic:wiring" for c in checks_with_wiring):
        checks_with_wiring.append({
            "id": "epistemic:wiring",
            "status": "pass" if wiring["wiring_ok"] else "fail",
        })
    basis = verdict_basis(effective_status, summary, results, counted, wiring, stale)
    triage = discrepancy_triage(
        summary,
        results,
        counted,
        wiring,
        checks_with_wiring,
        stale=stale,
        effective_status=effective_status,
    )
    numeric = _numeric_basis_extra(out)
    if numeric is not None and numeric.get("exceeds_self_drift") is True:
        triage["needs_confirmation"].append(
            {"stage": "error_report", "check_id": "error_report:verdict", "reason": "error_exceeds_self_drift"})
        triage["counts"]["needs_confirmation"] += 1
        if triage["all_checked_agree"] is True:
            triage["all_checked_agree"] = None
    tcb = tcb_disclosure(summary, results, counted, stale, checks_with_wiring)
    transferability = verdict_transferability(basis, triage)
    basis_breakdown = evidence_basis_breakdown(basis)
    identifiability = identifiability_audit(summary, results, counted, stale)
    approx = approximation_block(summary, results, counted, stale)
    block = {
        "schema_version": SCHEMA_VERSION,
        "wiring_completeness": wiring,
        "verdict_basis": basis,
        "discrepancy_triage": triage,
        "tcb_disclosure": tcb,
        "verdict_transferability": transferability,
        "evidence_basis_breakdown": basis_breakdown,
        "identifiability": identifiability,
    }
    if approx["non_exact_pass_count"]:
        block["approximation"] = approx
    if numeric is not None:
        block["numeric_error_basis"] = numeric
    return block


FAILURE_AXES: tuple[str, ...] = (
    "parse_or_execution_error",
    "procedure_omission",
    "substantive_disagreement",
    "undetermined",
)
PROCEDURE_OMISSION_REASONS: frozenset[str] = frozenset({
    "truncated_result_pass",
    "build_mismatch_pass",
    "degenerate_input_pass",
    "empty_comparison_pass",
    "close_variant_pass",
    "error_exceeds_self_drift",
    "missing_required_stage",
    "stale_required_stage",
    "stage_not_run",
    "stale",
    "universe_base_changed",
    "quote_source_unavailable",
    "artifact_missing",
    "artifact_unpinned",
    "claims_lock_unavailable",
    "excluded_by_option",
    "excluded_by_only",
    "excluded_by_gold",
})


def failure_attribution(
    summary: dict[str, Any],
    results: dict[str, dict[str, Any]],
    counted: dict[str, str | None],
    stale: dict[str, Any],
    report_checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """v0.61.0: classify every non-passing check (and tolerance/approximation passes) on four failure axes.

    parse_or_execution_error  error status, parse/SQL/HTTP/Cube/resource failure
    procedure_omission        verification procedure skipped or unconfirmed (truncation, build mismatch, empty
                              comparison, narrowed scope, missing/stale stage, uncorrected tolerance, stale universe)
    substantive_disagreement  value mismatch (fail)
    undetermined              not run without a classifiable reason
    Only counts, check ids and reason codes are emitted; no free text.
    """
    buckets: dict[str, list[dict[str, str]]] = {axis: [] for axis in FAILURE_AXES}
    for stage in (summary.get("missing_required") or []):
        buckets["procedure_omission"].append({"stage": str(stage), "check_id": f"stage:{stage}",
                                               "reason": "missing_required_stage"})
    for item in (summary.get("stale") or []):
        if isinstance(item, dict) and isinstance(item.get("stage"), str):
            buckets["procedure_omission"].append({"stage": item["stage"], "check_id": f"stage:{item['stage']}",
                                                   "reason": "stale_required_stage"})
    for stage, doc in results.items():
        if counted.get(stage) is None:
            continue
        stage_stale = stage in stale
        for check in _safe_checks(doc):
            cid = check.get("id")
            st = check.get("status")
            detail = _as_dict(check.get("detail"))
            if not isinstance(cid, str):
                continue
            reason = str(detail.get("reason", "")) if isinstance(detail.get("reason"), str) else ""
            if st == "pass":
                if detail.get("tolerance_basis") not in (None, "exact"):
                    buckets["procedure_omission"].append({"stage": stage, "check_id": cid,
                                                           "reason": "close_variant_pass"})
                continue
            if st == "error":
                axis = "parse_or_execution_error"
            elif st == "fail":
                if cid == "error_report:verdict" and detail.get("exceeds_self_drift") is True:
                    buckets["procedure_omission"].append({"stage": stage, "check_id": cid,
                                                           "reason": "error_exceeds_self_drift"})
                    continue
                axis = "substantive_disagreement"
            else:  # not_run
                if stage_stale or reason in PROCEDURE_OMISSION_REASONS or cid.startswith("scope:"):
                    axis = "procedure_omission"
                else:
                    axis = "undetermined"
            buckets[axis].append({"stage": stage, "check_id": cid, "reason": reason or str(st or "")})
        if stage_stale and counted.get(stage) is not None:
            buckets["procedure_omission"].append({"stage": stage, "check_id": f"stage:{stage}", "reason": "stale"})
    for check in report_checks or ():
        cid = check.get("id")
        st = check.get("status")
        if not isinstance(cid, str) or st == "pass":
            continue
        axis = "parse_or_execution_error" if st == "error" else "substantive_disagreement" if st == "fail" else "undetermined"
        buckets[axis].append({"stage": "report", "check_id": cid, "reason": str(st or "")})
    counts = {axis: len(items) for axis, items in buckets.items()}
    return {
        "schema_version": SCHEMA_VERSION,
        "axes": list(FAILURE_AXES),
        "counts": counts,
        "by_axis": {axis: {"count": counts[axis],
                           "top_ids": [_md_safe(f"{i['stage']}/{i['check_id']}") for i in buckets[axis][:10]],
                           "reason_codes": sorted({i["reason"] for i in buckets[axis] if i["reason"]})}
                    for axis in FAILURE_AXES},
    }


def render_failure_attribution_md(block: dict[str, Any]) -> list[str]:
    counts = block.get("counts", {})
    lines = ["## Failure attribution", ""]
    for axis in FAILURE_AXES:
        info = (block.get("by_axis") or {}).get(axis, {})
        top = ", ".join(f"`{x}`" for x in info.get("top_ids", [])) or "none"
        lines.append(f"- `{axis}`: {counts.get(axis, 0)} (top: {top})")
    return lines


def _md_safe(text: str) -> str:
    return text.replace("\r", " ").replace("\n", " ").replace("`", "'").replace("|", "/")


def render_md(epistemic: dict[str, Any]) -> list[str]:
    """Render the Markdown lines for the `## Epistemic audit` report section."""
    wiring = epistemic["wiring_completeness"]
    basis = epistemic["verdict_basis"]
    triage = epistemic["discrepancy_triage"]
    counts = triage["counts"]
    agree_val = triage["all_checked_agree"]
    agree_text = "true" if agree_val is True else "false" if agree_val is False else "null (undetermined)"
    lines = [
        "## Epistemic audit",
        "",
        f"- Verdict basis: `{_md_safe(str(basis['basis']))}` (independent evidence: `{basis['has_independent_evidence']}`)",
        f"- All checked agree: `{agree_text}` "
        f"(unexplained_mismatch={counts['unexplained_mismatch']}, "
        f"needs_confirmation={counts['needs_confirmation']}, "
        f"explained_or_accepted={counts['explained_or_accepted']})",
        f"- Wiring completeness: `complete={wiring['complete']}`, `wiring_ok={wiring['wiring_ok']}` "
        f"(expected={len(wiring['expected_stages'])}, included={len(wiring['included_in_verdict'])}, "
        f"on_disk={len(wiring['observed_on_disk'])})",
    ]
    if wiring["unwired_known_optional"]:
        items = ", ".join(_md_safe(str(x)) for x in wiring["unwired_known_optional"])
        lines.append(f"- Unwired known optional stages on disk: {items}")
    if wiring["unwired_unknown"]:
        items = ", ".join(_md_safe(str(x)) for x in wiring["unwired_unknown"])
        lines.append(f"- Unwired unknown stages on disk: {items}")
    if wiring["unclassified_check_ids"]:
        items = ", ".join(_md_safe(str(x)) for x in wiring["unclassified_check_ids"])
        lines.append(f"- Unclassified check IDs: {items}")
    tcb = epistemic.get("tcb_disclosure")
    if isinstance(tcb, dict):
        comps = ", ".join(_md_safe(str(x)) for x in tcb.get("active_components", ())) or "none"
        lines.append(f"- Active TCB components ({tcb.get('component_count', 0)}): {comps}")
    transfer = epistemic.get("verdict_transferability")
    if isinstance(transfer, dict):
        lines.append(
            f"- Verdict transferability: `information_value={_md_safe(str(transfer.get('information_value', '')))}` "
            f"(transfers_across_snapshots=`{transfer.get('transfers_across_snapshots')}`)"
        )
    breakdown = epistemic.get("evidence_basis_breakdown")
    if isinstance(breakdown, dict):
        lines.append(
            f"- Evidence basis breakdown: `own_basis={breakdown.get('own_basis', 0)}`, "
            f"`via_basis={breakdown.get('via_basis', 0)}`, "
            f"`generated_only_share={breakdown.get('generated_only_share')}`"
        )
    ident = epistemic.get("identifiability")
    if isinstance(ident, dict):
        lines.append(
            f"- Identifiability: `status={_md_safe(str(ident.get('status', '')))}`, "
            f"`underdetermined_count={ident.get('underdetermined_count', 0)}`"
        )
    approx = epistemic.get("approximation")
    if isinstance(approx, dict):
        lines.append(
            f"- Approximation (non-exact passes): `{approx.get('non_exact_pass_count', 0)}` "
            f"by basis `{approx.get('by_basis', {})}`: a close variant within tolerance can also pass"
        )
    numeric = epistemic.get("numeric_error_basis")
    if isinstance(numeric, dict):
        lines.append(
            f"- Numeric error basis: `verdict={_md_safe(str(numeric.get('verdict', '')))}`, "
            f"`worst_case_p99_5={numeric.get('worst_case_p99_5')}`, "
            f"`self_drift_p99_5={numeric.get('self_drift_p99_5')}`"
        )
    return lines


OPEN_SET_FAILURE_AXES: tuple[str, ...] = (*FAILURE_AXES, "out_of_taxonomy")


def detectability_floor_check(
    observed_signal: Any,
    floor: Any,
    *,
    upper_limit: Any = None,
) -> dict[str, Any]:
    """Classify whether an observed signal/effect lies above the observable detectability floor (v0.63.0).

    Conceptually informed by arXiv:2609.00095 (non-detection floor): a zero-discrepancy
    observation below the resolution/detectability floor cannot distinguish absence from
    an undetectable effect (`below_detectability_floor`). Finite numeric validation only.
    """
    invalid: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "invalid_input",
        "detectable": False,
        "below_detectability_floor": False,
        "signal_to_floor_ratio": None,
    }
    if type(observed_signal) is bool or type(floor) is bool:
        return invalid
    if not isinstance(observed_signal, (int, float)) or not isinstance(floor, (int, float)):
        return invalid
    sig = float(observed_signal)
    flr = float(floor)
    if not (math.isfinite(sig) and math.isfinite(flr)) or sig < 0.0 or flr <= 0.0:
        return invalid
    ulim: float | None = None
    if upper_limit is not None:
        if type(upper_limit) is bool or not isinstance(upper_limit, (int, float)):
            return invalid
        ulim = float(upper_limit)
        if not math.isfinite(ulim) or ulim < 0.0:
            return invalid
    ratio = sig / flr
    if not math.isfinite(ratio):
        return invalid
    effective_below = sig < flr or (ulim is not None and ulim < flr)
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "below_detectability_floor" if effective_below else "detectable",
        "detectable": not effective_below,
        "below_detectability_floor": effective_below,
        "signal_to_floor_ratio": round(ratio, 6),
    }


def open_set_failure_classify(
    records: Any,
    *,
    known_reasons: frozenset[str] | set[str] | None = None,
    min_confidence: float | None = None,
) -> dict[str, Any]:
    """Open-set failure attribution with explicit `out_of_taxonomy` rejection (v0.63.0).

    Conceptually informed by ASTRANet (arXiv:2607.08044) open-set rejection and
    conformal pipeline combination (arXiv:2607.07272): extends the four-axis failure
    taxonomy with an explicit `out_of_taxonomy` bucket when a record has an unrecognized
    status/reason or falls below a conformal confidence threshold (`min_confidence`).
    Emits counts and closed-enum labels only; never echoes untrusted free text.
    """
    invalid: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "invalid_input",
        "axes": list(OPEN_SET_FAILURE_AXES),
        "counts": dict.fromkeys(OPEN_SET_FAILURE_AXES, 0),
        "total_classified": 0,
        "out_of_taxonomy_count": 0,
        "conformal_abstained_count": 0,
    }
    if not isinstance(records, (list, tuple)):
        return invalid
    conf_thresh: float | None = None
    if min_confidence is not None:
        if type(min_confidence) is bool or not isinstance(min_confidence, (int, float)):
            return invalid
        conf_thresh = float(min_confidence)
        if not math.isfinite(conf_thresh) or not (0.0 <= conf_thresh <= 1.0):
            return invalid

    known_set = frozenset(known_reasons) if known_reasons is not None else None
    counts: dict[str, int] = dict.fromkeys(OPEN_SET_FAILURE_AXES, 0)
    conformal_abstained = 0

    for item in records:
        if not isinstance(item, dict):
            return invalid
        st = item.get("status")
        reason = item.get("reason", "")
        if not isinstance(st, str) or not isinstance(reason, str):
            return invalid
        conf = item.get("confidence")
        if conf is not None:
            if type(conf) is bool or not isinstance(conf, (int, float)):
                return invalid
            conf_f = float(conf)
            if not math.isfinite(conf_f) or not (0.0 <= conf_f <= 1.0):
                return invalid
        else:
            conf_f = None

        if conf_thresh is not None and conf_f is not None and conf_f < conf_thresh:
            counts["out_of_taxonomy"] += 1
            conformal_abstained += 1
            continue

        if st not in ("fail", "error", "not_run", "pass"):
            counts["out_of_taxonomy"] += 1
            continue

        if known_set is not None and reason and reason not in known_set and reason not in PROCEDURE_OMISSION_REASONS:
            counts["out_of_taxonomy"] += 1
            continue

        if st == "pass":
            continue
        if st == "error":
            counts["parse_or_execution_error"] += 1
        elif st == "fail":
            counts["substantive_disagreement"] += 1
        elif reason in PROCEDURE_OMISSION_REASONS:
            counts["procedure_omission"] += 1
        else:
            counts["undetermined"] += 1

    total = sum(counts.values())
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "out_of_taxonomy_present" if counts["out_of_taxonomy"] > 0 else "closed_set",
        "axes": list(OPEN_SET_FAILURE_AXES),
        "counts": counts,
        "total_classified": total,
        "out_of_taxonomy_count": counts["out_of_taxonomy"],
        "conformal_abstained_count": conformal_abstained,
    }
