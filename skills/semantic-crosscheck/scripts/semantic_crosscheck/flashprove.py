"""FlashProve (Anthropic, 2026-12-17) opt-in contracts.

Three pure-stdlib, offline contracts:

  numeric error report  ``sxc.py error-report --spec FILE``: ``L-inf`` worst-case
                        error (max_abs_error plus mean and p50/p95/p99/p99.5)
                        reported beside a self-drift baseline (a repeated
                        recomputation series) as ``numeric_error_basis``. An
                        average alone can hide a tail, so the mean is reported
                        explicitly labelled and never alone. Verdict:
                        ``within_self_drift`` | ``exceeds_self_drift`` |
                        ``undetermined_no_baseline`` | ``invalid_input``.
  tolerance basis       Threshold/approximation passes carry
                        ``tolerance_basis`` (exact | bounded_error | threshold),
                        ``tolerance_kind``, ``tolerance_value`` and
                        ``close_variant_possible: true``. A close variant inside
                        the tolerance can also pass; equivalence is not proven.
                        ``epistemic_audit`` routes such passes to
                        ``needs_confirmation`` (``close_variant_pass``).
  guardrail receipts    ``sxc.py guardrail commit --config FILE --receipt FILE``
                        pre-commits config/engine/rules/safeguard-spec/scope
                        hashes. ``sxc.py guardrail receipt --out DIR --commit FILE``
                        binds the executed check id set and outcome counts of
                        the stage results to that commitment, and
                        ``report --guardrail-check FILE`` verifies the
                        commit <-> receipt <-> results three-way match. Fast
                        engine subset acceptance (``reason --subset-acceptance``)
                        is ``fast_accepts_not_in_reference == 0`` with
                        reference-only acceptance disclosed, never a failure.

A receipt proves a rule set was executed as committed; it does not prove the
safeguard's effectiveness or the legitimacy of the safeguard policy.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from .result import EXIT_CONFIG, Result, StageError, inputs_fingerprint
from .result_contract import ResultContractError, validate_result

GUARDRAIL_COMMIT_FORMAT = "sxc-guardrail-commit/v1"
GUARDRAIL_RECEIPT_FORMAT = "sxc-guardrail-receipt/v1"
TOLERANCE_BASES = ("exact", "bounded_error", "threshold")
ERROR_VERDICTS = ("within_self_drift", "exceeds_self_drift", "undetermined_no_baseline", "invalid_input")
GUARDRAIL_STAGES = ("build", "reason", "cube", "verify")
SAFEGUARD_NOTE = ("guardrail: this receipt proves that the committed safeguard rules were executed on the recorded "
                  "results; it does not prove their effectiveness or the legitimacy of the safeguard policy")
CLOSE_VARIANT_TEMPLATE = ("approximate pass: a close variant within tolerance can also pass; equivalence is not proven")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
FILE_LIMIT = 4 * 1024 * 1024


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _sha(value) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _strict_json(raw: bytes, label: str):
    def hook(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate key")
            out[k] = v
        return out

    def reject(text):
        raise ValueError("non-finite number")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=hook, parse_constant=reject)
    except (UnicodeDecodeError, ValueError):
        raise StageError(f"{label}: malformed or duplicate-key JSON", EXIT_CONFIG)


def _read_bounded(path: Path, label: str) -> bytes:
    try:
        st = path.lstat()
    except OSError:
        raise StageError(f"{label}: file unreadable", EXIT_CONFIG)
    if not path.is_file() or path.is_symlink() or st.st_size > FILE_LIMIT:
        raise StageError(f"{label}: file must be a plain regular file within the size limit", EXIT_CONFIG)
    try:
        return path.read_bytes()
    except OSError:
        raise StageError(f"{label}: file unreadable", EXIT_CONFIG)


# ---- numeric error report -------------------------------------------------------------------------


def _is_number(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def _quantile(sorted_values: list[float], p: float) -> float:
    n = len(sorted_values)
    if n == 0:
        return 0.0
    rank = max(1, math.ceil(p * n))
    return sorted_values[min(rank, n) - 1]


def _stats(values: list[float]) -> dict:
    ordered = sorted(values)
    n = len(ordered)
    return {
        "count": n,
        "max_abs_error": round(max(ordered), 6) if n else 0.0,
        "mean_abs_error": round(sum(ordered) / n, 6) if n else 0.0,
        "p50": round(_quantile(ordered, 0.50), 6),
        "p95": round(_quantile(ordered, 0.95), 6),
        "p99": round(_quantile(ordered, 0.99), 6),
        "p99_5": round(_quantile(ordered, 0.995), 6),
        "mean_label": "mean alone can hide the tail; read with max_abs_error and p99_5",
    }


def numeric_error_report(doc) -> dict:
    """Validate a version-1 error input and build the L-inf vs self-drift report. Raises ValueError."""
    if not isinstance(doc, dict) or doc.get("version") != 1:
        raise ValueError("unsupported input")
    pairs = doc.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        raise ValueError("pairs must be a non-empty list")
    seen = set()
    errors = []
    for item in pairs:
        if not isinstance(item, dict):
            raise ValueError("pair must be an object")
        key = item.get("key")
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError("pair key must be a unique non-empty string")
        seen.add(key)
        expected, actual = item.get("expected"), item.get("actual")
        if not _is_number(expected) or not _is_number(actual):
            raise ValueError("expected and actual must be finite numbers")
        errors.append(abs(float(actual) - float(expected)))
    worst = _stats(errors)
    drift_raw = doc.get("self_drift")
    drift = None
    if drift_raw is not None:
        if isinstance(drift_raw, dict):
            drift_raw = drift_raw.get("values")
        if not isinstance(drift_raw, list) or not drift_raw or not all(_is_number(v) and v >= 0 for v in drift_raw):
            raise ValueError("self_drift must be a non-empty list of non-negative finite differences")
        drift = _stats([float(v) for v in drift_raw])
    if drift is None:
        verdict = "undetermined_no_baseline"
    elif worst["p99_5"] > drift["p99_5"]:
        verdict = "exceeds_self_drift"
    else:
        verdict = "within_self_drift"
    return {"schema_version": 1, "verdict": verdict, "worst_case": worst, "self_drift": drift,
            "exceeds_self_drift": verdict == "exceeds_self_drift", "has_self_drift_baseline": drift is not None}


def numeric_error_basis_from_result(doc) -> dict | None:
    """Read the compact ``numeric_error_basis`` block from an error_report result, or None."""
    if not isinstance(doc, dict):
        return None
    detail = None
    try:
        checks = validate_result(doc)["checks"]
    except ResultContractError:
        return None
    for check in checks:
        if check.get("id") == "error_report:verdict" and isinstance(check.get("detail"), dict):
            detail = check["detail"]
            break
    if not isinstance(detail, dict):
        return None
    worst = detail.get("worst_case") if isinstance(detail.get("worst_case"), dict) else {}
    drift = detail.get("self_drift") if isinstance(detail.get("self_drift"), dict) else None
    verdict = detail.get("verdict")
    if verdict not in ERROR_VERDICTS:
        return None
    return {
        "schema_version": 1,
        "verdict": verdict,
        "exceeds_self_drift": verdict == "exceeds_self_drift",
        "worst_case_p99_5": worst.get("p99_5"),
        "max_abs_error": worst.get("max_abs_error"),
        "mean_abs_error": worst.get("mean_abs_error"),
        "self_drift_p99_5": drift.get("p99_5") if isinstance(drift, dict) else None,
    }


def prepare_error_report(args, out):
    spec = getattr(args, "spec", None)
    if not spec or not Path(spec).is_file():
        raise StageError("error-report: --spec FILE is required and must name a file", EXIT_CONFIG)


def run_error_report(cfg, args, out) -> Result:
    res = Result("error_report")
    raw = _read_bounded(Path(args.spec), "error-report")
    try:
        doc = _strict_json(raw, "error-report")
        report = numeric_error_report(doc)
    except (StageError, ValueError):
        res.add("error_report:verdict", "error", "", verdict="invalid_input", reason="invalid_input")
        return res
    worst = report["worst_case"]
    drift = report["self_drift"]
    res.inputs = {"error_report": {"spec_sha256": hashlib.sha256(raw).hexdigest()}}
    res.add("error_report:worst_case", "pass", "", **worst,
            tolerance_basis="bounded_error",
            tolerance_kind="self_drift_p99_5" if drift else "none",
            tolerance_value=drift["p99_5"] if drift else None,
            close_variant_possible=bool(drift))
    if drift is None:
        res.add("error_report:self_drift", "not_run", "", reason="undetermined_no_baseline")
        res.not_proven.append("error_report: no self-drift baseline was supplied; the verdict is undetermined_no_baseline")
    else:
        res.add("error_report:self_drift", "pass", "", **drift)
    verdict = report["verdict"]
    res.add("error_report:verdict", "fail" if verdict == "exceeds_self_drift" else "pass", "", verdict=verdict,
            exceeds_self_drift=report["exceeds_self_drift"], worst_case=worst, self_drift=drift,
            tolerance_basis="bounded_error" if drift else "exact")
    if verdict == "exceeds_self_drift":
        res.not_proven.append("error_report: worst-case L-inf error exceeds the self-drift baseline")
    return res


# ---- tolerance basis (close variant) --------------------------------------------------------------


def tolerance_detail(basis: str, kind: str, value=None) -> dict:
    """Structured tolerance detail for a passing check; exact passes carry no close-variant flag."""
    if basis not in TOLERANCE_BASES:
        raise ValueError("unknown tolerance basis")
    if basis == "exact":
        return {"tolerance_basis": "exact"}
    return {"tolerance_basis": basis, "tolerance_kind": kind,
            "tolerance_value": round(float(value), 6) if isinstance(value, (int, float)) and not isinstance(value, bool) else value,
            "close_variant_possible": True}


def close_variant_line(check_id: str, detail: dict) -> str:
    return (f"{CLOSE_VARIANT_TEMPLATE} (check {check_id}, tolerance_basis={detail.get('tolerance_basis')}, "
            f"tolerance={detail.get('tolerance_kind')}={detail.get('tolerance_value')})")


# ---- guardrail receipts ---------------------------------------------------------------------------


def _rules_and_safeguard(cfg) -> tuple[str, str]:
    from . import contracts
    try:
        lock = contracts.build_lock(cfg)
    except Exception:  # noqa: BLE001 - sanitized configuration error
        raise StageError("guardrail: the configuration lock could not be computed", EXIT_CONFIG) from None
    rules_sha = lock["lock_sha256"]
    shapes = sorted(
        [sh.id, sh.severity, hashlib.sha256(sh.sql_violation.encode("utf-8")).hexdigest(),
         str(sh.min_exclusive), str(sh.min_inclusive), str(sh.max_inclusive)] for sh in cfg.shapes)
    verify = {f: getattr(cfg.verify, f) for f in ("mutation_operators", "accepted_gaps", "gold_observation",
                                                   "shacl_pairs", "existence_witness")}
    safeguard = _sha({"shapes": shapes, "verify": verify})
    return rules_sha, safeguard


def _scope(args) -> dict:
    def _list(name):
        value = getattr(args, name, None)
        if value is None:
            return []
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return sorted(str(v) for v in value)
    return {"only": _list("only"), "gold": _list("gold"), "operators": _list("operators")}


def _commitment(config_sha: str, engine_sha: str, rules_sha: str, safeguard_sha: str, scope: dict,
                challenge_sha: str = "") -> str:
    payload = {"config_sha256": config_sha, "engine_sha256": engine_sha, "rules_sha256": rules_sha,
               "safeguard_spec_sha256": safeguard_sha, "scope": scope}
    if challenge_sha:
        payload["challenge_sha256"] = challenge_sha
    return _sha(payload)


def guardrail_commit(cfg, args) -> dict:
    rules_sha, safeguard_sha = _rules_and_safeguard(cfg)
    inputs = inputs_fingerprint(cfg)
    scope = _scope(args)
    challenge_sha = ""
    challenge_path = getattr(args, "challenge", None)
    if challenge_path:
        raw = _read_bounded(Path(challenge_path), "guardrail challenge")
        challenge_sha = hashlib.sha256(raw).hexdigest()
    body = {
        "format": GUARDRAIL_COMMIT_FORMAT,
        "schema_version": 1,
        "config_sha256": inputs["config_sha256"],
        "engine_sha256": inputs["engine_sha256"],
        "rules_sha256": rules_sha,
        "safeguard_spec_sha256": safeguard_sha,
        "scope": scope,
    }
    if challenge_sha:
        body["challenge_sha256"] = challenge_sha
    return {**body, "commitment": _commitment(body["config_sha256"], body["engine_sha256"], rules_sha,
                                               safeguard_sha, scope, challenge_sha)}


def _results_executed(out: Path) -> tuple[list[str], dict, dict]:
    """Executed check ids, outcome counts and per-stage inputs fingerprints from stage results under out."""
    ids = []
    outcomes = {"pass": 0, "fail": 0, "error": 0, "not_run": 0}
    stages = {}
    inputs = {}
    for stage in GUARDRAIL_STAGES:
        path = out / stage / "result.json"
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            checks = validate_result(doc)["checks"]
        except (OSError, ValueError, ResultContractError):
            continue
        stages[stage] = len(checks)
        rec = doc.get("inputs") if isinstance(doc.get("inputs"), dict) else {}
        inputs[stage] = {k: rec.get(k, "") for k in ("config_sha256", "engine_sha256", "gold_sha256")}
        for check in checks:
            cid = check.get("id")
            if isinstance(cid, str):
                ids.append(cid)
            status = check.get("status")
            if status in outcomes:
                outcomes[status] += 1
    return sorted(ids), outcomes, {"stages": stages, "inputs": inputs}


def prepare_guardrail(args, out):
    action = getattr(args, "action", None)
    if action not in ("commit", "receipt"):
        raise StageError("guardrail: action must be commit or receipt", EXIT_CONFIG)
    if action == "commit":
        receipt = getattr(args, "receipt", None)
        if not receipt or not str(receipt).strip():
            raise StageError("guardrail commit: --receipt FILE is required", EXIT_CONFIG)
    else:
        commit = getattr(args, "commit", None)
        if not commit or not Path(commit).is_file():
            raise StageError("guardrail receipt: --commit FILE is required and must name a file", EXIT_CONFIG)


def run_guardrail_commit(cfg, args, out) -> Result:
    res = Result("guardrail")
    commit = guardrail_commit(cfg, args)
    target = Path(args.receipt)
    try:
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise OSError("unsafe")
        target.write_text(json.dumps(commit, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8", newline="\n")
    except OSError:
        res.add("guardrail:commit", "error", "", reason="commit_unwritable")
        return res
    res.inputs = {"guardrail": {"action": "commit", "commitment": commit["commitment"]}}
    res.add("guardrail:commit", "pass", "", commitment=commit["commitment"],
            config_sha256=commit["config_sha256"], engine_sha256=commit["engine_sha256"],
            rules_sha256=commit["rules_sha256"], safeguard_spec_sha256=commit["safeguard_spec_sha256"],
            scope_entries=sum(len(v) for v in commit["scope"].values()))
    return res


def run_guardrail_receipt(cfg, args, out) -> Result:
    res = Result("guardrail")
    commit_path = Path(args.commit)
    try:
        commit = _strict_json(_read_bounded(commit_path, "guardrail"), "guardrail commit")
    except StageError:
        res.add("guardrail:receipt", "error", "", reason="commit_unreadable")
        return res
    if not isinstance(commit, dict) or commit.get("format") != GUARDRAIL_COMMIT_FORMAT:
        res.add("guardrail:receipt", "fail", "", reason="commit_format_invalid")
        return res
    rules_sha, safeguard_sha = _rules_and_safeguard(cfg)
    inputs = inputs_fingerprint(cfg)
    scope = commit.get("scope") if isinstance(commit.get("scope"), dict) else {}
    challenge_sha = commit.get("challenge_sha256", "") if isinstance(commit.get("challenge_sha256", ""), str) else ""
    commitment_now = _commitment(inputs["config_sha256"], inputs["engine_sha256"], rules_sha, safeguard_sha, scope,
                                 challenge_sha)
    mismatch_fields = []
    if commit.get("config_sha256") != inputs["config_sha256"]:
        mismatch_fields.append("config_sha256")
    if commit.get("engine_sha256") != inputs["engine_sha256"]:
        mismatch_fields.append("engine_sha256")
    if commit.get("rules_sha256") != rules_sha:
        mismatch_fields.append("rules_sha256")
    if commit.get("safeguard_spec_sha256") != safeguard_sha:
        mismatch_fields.append("safeguard_spec_sha256")
    committed = commit.get("commitment")
    commit_ok = (not mismatch_fields) and committed == commitment_now == _commitment(
        commit.get("config_sha256"), commit.get("engine_sha256"), commit.get("rules_sha256"),
        commit.get("safeguard_spec_sha256"), scope, challenge_sha)
    ids, outcomes, stage_info = _results_executed(Path(out))
    receipt = {
        "format": GUARDRAIL_RECEIPT_FORMAT,
        "schema_version": 1,
        "commitment": committed,
        "commit": commit,
        "executed_check_ids_sha256": _sha(ids),
        "executed_check_count": len(ids),
        "outcome_counts_sha256": _sha(outcomes),
        "outcome_counts": outcomes,
        "stages": stage_info["stages"],
        "stage_inputs_fingerprint": _sha(stage_info["inputs"]),
    }
    receipt_path = Path(getattr(args, "receipt", None) or (Path(out) / "guardrail" / "receipt.json"))
    try:
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(json.dumps(receipt, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                                encoding="utf-8", newline="\n")
        written = True
    except OSError:
        written = False
    res.inputs = {"guardrail": {"action": "receipt", "commitment": committed,
                                "receipt_sha256": _sha(receipt) if written else ""}}
    res.add("guardrail:receipt", "pass" if (commit_ok and written) else "fail", "",
            commitment_match=commit_ok, mismatch_fields=mismatch_fields, executed_checks=len(ids),
            stages=sorted(stage_info["stages"]), receipt_written=written)
    res.not_proven.append(SAFEGUARD_NOTE)
    return res


def report_guardrail_check(receipt_path: Path, cfg, out: Path, results: dict) -> dict:
    """Three-way check of commit <-> receipt <-> current stage results under out (for report --guardrail-check)."""
    try:
        receipt = _strict_json(_read_bounded(receipt_path, "guardrail"), "guardrail receipt")
    except StageError:
        return {"status": "fail", "reason": "receipt_unreadable"}
    if not isinstance(receipt, dict) or receipt.get("format") != GUARDRAIL_RECEIPT_FORMAT or receipt.get("schema_version") != 1:
        return {"status": "fail", "reason": "receipt_format_invalid"}
    commit = receipt.get("commit")
    if not isinstance(commit, dict) or commit.get("format") != GUARDRAIL_COMMIT_FORMAT:
        return {"status": "fail", "reason": "commit_format_invalid"}
    try:
        rules_sha, safeguard_sha = _rules_and_safeguard(cfg)
        inputs = inputs_fingerprint(cfg)
    except StageError:
        return {"status": "fail", "reason": "current_rules_unavailable"}
    scope = commit.get("scope") if isinstance(commit.get("scope"), dict) else {}
    challenge_sha = commit.get("challenge_sha256", "") if isinstance(commit.get("challenge_sha256", ""), str) else ""
    commitment_now = _commitment(inputs["config_sha256"], inputs["engine_sha256"], rules_sha, safeguard_sha, scope,
                                 challenge_sha)
    fields = {}
    if commit.get("config_sha256") != inputs["config_sha256"]:
        fields["config_sha256"] = "changed"
    if commit.get("engine_sha256") != inputs["engine_sha256"]:
        fields["engine_sha256"] = "changed"
    if commit.get("rules_sha256") != rules_sha:
        fields["rules_sha256"] = "changed"
    if commit.get("safeguard_spec_sha256") != safeguard_sha:
        fields["safeguard_spec_sha256"] = "changed"
    commitment_ok = (not fields and receipt.get("commitment") == commit.get("commitment") == commitment_now)
    ids, outcomes, stage_info = _results_executed(out)
    executed_ok = receipt.get("executed_check_ids_sha256") == _sha(ids)
    outcomes_ok = receipt.get("outcome_counts_sha256") == _sha(outcomes)
    stages_ok = receipt.get("stages") == stage_info["stages"]
    ok = commitment_ok and executed_ok and outcomes_ok and stages_ok
    return {"status": "pass" if ok else "fail", "commitment_match": commitment_ok, "executed_ids_match": executed_ok,
            "outcome_counts_match": outcomes_ok, "stages_match": stages_ok,
            "mismatch_fields": sorted(fields), "executed_checks": len(ids)}


# ---- fast engine subset acceptance ----------------------------------------------------------------


def subset_acceptance(fast_violations: set, reference_violations: set) -> dict:
    """Fast engine accepted set must be a subset of the reference oracle accepted set.

    Both arguments are violation tuples over the same finite universe: accepted = universe - violations.
    fast_accepts_not_in_reference = reference_violations - fast_violations; reference_only_accepts =
    fast_violations - reference_violations (disclosed, never a failure).
    """
    fast_only = len(set(reference_violations) - set(fast_violations))
    reference_only = len(set(fast_violations) - set(reference_violations))
    return {"fast_accepts_not_in_reference": fast_only, "reference_only_accepts": reference_only,
            "status": "pass" if fast_only == 0 else "fail",
            "reference_only_disclosed": reference_only > 0}


def prepare_run(args, out):
    prepare_guardrail(args, out)


def run(cfg, args, out) -> Result:
    if getattr(args, "action", None) == "commit":
        return run_guardrail_commit(cfg, args, out)
    return run_guardrail_receipt(cfg, args, out)
