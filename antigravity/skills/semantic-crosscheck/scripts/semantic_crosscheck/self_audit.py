"""Offline negative-control falsification, AST assert hygiene and optimize guard.

Selectively adapts the Tier-1 fast adversarial falsification protocol
(``crosscheck/q9_audit_bundle/run_fast_adversarial_audit.py``), built-in AST
source hygiene audit (``crosscheck/qhalf/cert_yu_gm_arb.py``) and opt-in
``python -O`` refusal guard from ``google-research/symmetric-q-stability-lean``
(Apache-2.0). Original Python standard library implementation; no external code
is copied or bundled.

Runs entirely inside an ephemeral temporary directory with synthetic fixtures —
never mutates repository or user files and never emits local filesystem paths,
SQL text or row values.
"""

from __future__ import annotations

import ast
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from . import config, contracts, cube_run, eet, report, result_contract, seam_assembly, sql_anti_cheat
from .result import Result, inputs_fingerprint

SCHEMA_VERSION = 1

_SYNTHETIC_CONFIG = """version = 1
[source]
schemas = ["sxc_demo"]
[entities.part]
table = "sxc_demo.part"
key = ["part_id"]
[entities.edge]
table = "sxc_demo.edge"
key = ["parent_id", "child_id"]
[hierarchies.bom]
edge = "edge"
node = "part"
parent = "parent_id"
child = "child_id"
quantity = "qty"
[[shapes]]
id = "qty_pos"
target = "edge"
sql_violation = "t.qty <= 0"
[[gold]]
id = "g1"
sql = "gold.sql"
key = ["qty"]
cube_query = { measures = ["bom_closure.qty"] }
map = { qty = "bom_closure.qty" }
"""


def check_optimize_guard(*, forbid_optimize: bool = False) -> dict[str, Any]:
    """Check whether Python -O optimization is active when explicitly forbidden."""
    env_forbid = os.environ.get("SXC_FORBID_OPTIMIZE", "").strip() == "1"
    enforced = bool(forbid_optimize or env_forbid)
    debug_on = bool(__debug__)
    passed = (not enforced) or debug_on
    return {
        "schema_version": SCHEMA_VERSION,
        "enforced": enforced,
        "python_debug": debug_on,
        "passed": passed,
        "reason": "" if passed else "REFUSED: python -O optimization is forbidden by --forbid-optimize",
    }


def scan_ast_no_assert(package_dir: Path | None = None) -> dict[str, Any]:
    """Verify runtime semantic_crosscheck Python modules contain zero bare assert statements."""
    root = package_dir if package_dir is not None else Path(__file__).resolve().parent
    files_scanned = 0
    offenders: list[dict[str, Any]] = []
    for py_file in sorted(root.glob("*.py")):
        if sql_anti_cheat.is_link_or_reparse(py_file, check_ancestors=False):
            offenders.append({"module": py_file.name, "line": 0})
            continue
        files_scanned += 1
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                offenders.append({"module": py_file.name, "line": int(node.lineno)})
    return {
        "schema_version": SCHEMA_VERSION,
        "passed": files_scanned > 0 and not offenders,
        "files_scanned": files_scanned,
        "assert_count": len(offenders),
        "offenders": offenders,
    }


def _write_synth_stage(
    out: Path,
    stage: str,
    checks: list[dict[str, Any]],
    *,
    started: str,
    finished: str,
    inputs: dict[str, Any],
    status_override: str | None = None,
) -> None:
    res = Result(stage, started_at=started, finished_at=finished, inputs=dict(inputs))
    for item in checks:
        res.add(item["id"], item["status"], "", **item.get("detail", {}))
    doc = res.to_dict()
    if status_override is not None:
        doc["status"] = status_override
    stage_dir = out / stage
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "result.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _tamper_result_contract() -> tuple[bool, bool]:
    dup_rejected = False
    try:
        result_contract.decode_result('{"checks":[],"checks":[]}')
    except result_contract.ResultContractError:
        dup_rejected = True

    nan_rejected = False
    try:
        result_contract.decode_result('{"checks":[{"id":"a","status":"pass","detail":{"x":NaN}}]}')
    except result_contract.ResultContractError:
        nan_rejected = True
    return dup_rejected, nan_rejected


def _tamper_report_gates(root: Path, cfg: Any, fp: dict[str, Any]) -> tuple[bool, bool, bool]:
    cube_rt = cube_run.runtime_facts(cfg.cube.version)
    args = SimpleNamespace(require_doctor=False, permitted_assumptions=None, epistemic_audit=False, spec_lock=None)

    # 1. Forged "status": "pass" on a stage with a failing check -> report must fail closed.
    out_forged = root / "out_forged"
    out_forged.mkdir()
    _write_synth_stage(out_forged, "build", [{"id": "closure:bom", "status": "fail"}],
                       started="2026-12-13T00:00:00+0000", finished="2026-12-13T00:00:01+0000",
                       inputs=fp, status_override="pass")
    _write_synth_stage(out_forged, "reason", [{"id": "shacl:qty_pos", "status": "pass"}],
                       started="2026-12-13T00:00:02+0000", finished="2026-12-13T00:00:03+0000", inputs=fp)
    _write_synth_stage(out_forged, "cube", [{"id": "cube:meta", "status": "pass", "detail": dict(cube_rt)}],
                       started="2026-12-13T00:00:02+0000", finished="2026-12-13T00:00:03+0000", inputs=fp)
    _write_synth_stage(out_forged, "verify", [{"id": "v1:g1", "status": "pass"}],
                       started="2026-12-13T00:00:04+0000", finished="2026-12-13T00:00:05+0000", inputs=fp)
    res_forged = report.run(cfg, args, out_forged)
    forged_rejected = res_forged.status == "fail" and res_forged.exit_code() == 1

    # 2. Stale dependency timestamp (verify ran before build finished) -> report must reject.
    out_stale = root / "out_stale"
    out_stale.mkdir()
    _write_synth_stage(out_stale, "build", [{"id": "closure:bom", "status": "pass"}],
                       started="2026-12-13T00:00:10+0000", finished="2026-12-13T00:00:11+0000", inputs=fp)
    _write_synth_stage(out_stale, "reason", [{"id": "shacl:qty_pos", "status": "pass"}],
                       started="2026-12-13T00:00:12+0000", finished="2026-12-13T00:00:13+0000", inputs=fp)
    _write_synth_stage(out_stale, "cube", [{"id": "cube:meta", "status": "pass", "detail": dict(cube_rt)}],
                       started="2026-12-13T00:00:12+0000", finished="2026-12-13T00:00:13+0000", inputs=fp)
    _write_synth_stage(out_stale, "verify", [{"id": "v1:g1", "status": "pass"}],
                       started="2026-12-13T00:00:04+0000", finished="2026-12-13T00:00:05+0000", inputs=fp)
    res_stale = report.run(cfg, args, out_stale)
    stale_rejected = res_stale.status != "pass" and res_stale.exit_code() == 1

    # 3. Missing required stage (cube omitted) -> report must reject.
    out_missing = root / "out_missing"
    out_missing.mkdir()
    _write_synth_stage(out_missing, "build", [{"id": "closure:bom", "status": "pass"}],
                       started="2026-12-13T00:00:00+0000", finished="2026-12-13T00:00:01+0000", inputs=fp)
    _write_synth_stage(out_missing, "reason", [{"id": "shacl:qty_pos", "status": "pass"}],
                       started="2026-12-13T00:00:02+0000", finished="2026-12-13T00:00:03+0000", inputs=fp)
    _write_synth_stage(out_missing, "verify", [{"id": "v1:g1", "status": "pass"}],
                       started="2026-12-13T00:00:04+0000", finished="2026-12-13T00:00:05+0000", inputs=fp)
    res_missing = report.run(cfg, args, out_missing)
    missing_rejected = res_missing.status == "not_run" and res_missing.exit_code() == 1
    return forged_rejected, stale_rejected, missing_rejected


def _tamper_contract_and_anti_cheat(root: Path, cfg_path: Path, cfg: Any) -> tuple[bool, bool]:
    lock_path = root / "contracts.lock.json"
    contracts.write_lock(lock_path, contracts.build_lock(cfg))
    clean_check = contracts.verify_lock(cfg, lock_path)

    # Mutate gold.sql by weakening predicate -> verify_lock must reject.
    gold_file = root / "gold.sql"
    original_sql = gold_file.read_text(encoding="utf-8")
    gold_file.write_text("SELECT 2 AS qty\n", encoding="utf-8", newline="\n")
    try:
        drifted_check = contracts.verify_lock(config.load(cfg_path), lock_path)
    finally:
        gold_file.write_text(original_sql, encoding="utf-8", newline="\n")
    contract_rejected = bool(clean_check["passed"]) and (not drifted_check["passed"]) and "gold:g1" in drifted_check["drifted"]

    # Lexical anti-cheat: forbidden token in comment/string passes; real, escape-smuggled & quoted calls fail.
    benign = sql_anti_cheat.scan_sql("gold:g1", "SELECT 1 -- RANDOM() SET LOCAL\nWHERE 'DROP TABLE' <> ''")
    malicious = sql_anti_cheat.scan_sql("gold:g1", "SELECT RANDOM() AS qty")
    escaped = sql_anti_cheat.scan_sql("gold:g1", r"SELECT E'\'', RANDOM() -- '")
    quoted = sql_anti_cheat.scan_sql("gold:g1", 'SELECT "random"() AS qty')
    anti_cheat_ok = (
        bool(benign["passed"])
        and (not malicious["passed"]) and malicious["forbidden"][0]["token"] == "RANDOM"
        and (not escaped["passed"])
        and (not quoted["passed"])
    )
    return contract_rejected, anti_cheat_ok


def _tamper_seam_receipt_and_eet(root: Path, cfg: Any, fp: dict[str, Any]) -> bool:
    out_seam = root / "out_seam"
    out_seam.mkdir()
    _write_synth_stage(out_seam, "build",
                       [{"id": "shape:qty_pos", "status": "pass"}, {"id": "closure:bom", "status": "pass"}],
                       started="2026-12-13T00:00:00+0000", finished="2026-12-13T00:00:01+0000", inputs=fp)
    # Intentionally omit v3:closure_oracle:bom from verify -> seam check must catch it.
    _write_synth_stage(out_seam, "verify", [{"id": "v1:g1", "status": "pass"}],
                       started="2026-12-13T00:00:04+0000", finished="2026-12-13T00:00:05+0000", inputs=fp)
    seam_res = seam_assembly.verify_seam_assembly(cfg, out_seam)
    seam_rejected = (not seam_res["passed"]) and "verify_missing_closure_oracle:bom" in seam_res["missing_seams"]

    # Truncated gate receipt must be rejected while exact receipt passes.
    expected = ("GATE_SUMMARY: OK scope=decls", "GATE_SUMMARY: OK scope=modules")
    ok_log = seam_assembly.verify_expected_gate_lines("\n".join(expected) + "\n", expected, rc=0)
    trunc_log = seam_assembly.verify_expected_gate_lines(expected[0] + "\n", expected, rc=0)
    receipt_ok = bool(ok_log["passed"]) and (not trunc_log["passed"])

    eet_ok = bool(eet.verify_3vl_equivalence()["all_valid"]) and all(
        eet.rewrite_predicate("qty > 0", eet.select_transform(i))[0] == eet.TRANSFORM_NAMES[i]
        for i in range(len(eet.TRANSFORM_NAMES))
    )
    return seam_rejected and receipt_ok and eet_ok


def run_falsification_suite() -> dict[str, Any]:
    """Run all 8 offline negative-control tamper checks in an ephemeral directory."""
    with tempfile.TemporaryDirectory(prefix="sxc_falsify_") as tmp:
        root = Path(tmp)
        (root / "gold.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8", newline="\n")
        cfg_path = root / "crosscheck.toml"
        cfg_path.write_text(_SYNTHETIC_CONFIG, encoding="utf-8", newline="\n")
        cfg = config.load(cfg_path)
        fp = inputs_fingerprint(cfg)

        dup_rej, nan_rej = _tamper_result_contract()
        forged_rej, stale_rej, missing_rej = _tamper_report_gates(root, cfg, fp)
        contract_rej, anti_cheat_ok = _tamper_contract_and_anti_cheat(root, cfg_path, cfg)
        seam_receipt_eet_ok = _tamper_seam_receipt_and_eet(root, cfg, fp)

    controls = {
        "duplicate_json_key_rejected": dup_rej,
        "nonfinite_json_rejected": nan_rej,
        "forged_pass_status_rejected": forged_rej,
        "stale_dependency_rejected": stale_rej,
        "missing_required_stage_rejected": missing_rej,
        "contract_drift_rejected": contract_rej,
        "sql_anti_cheat_rejected": anti_cheat_ok,
        "seam_receipt_and_eet_3vl_verified": seam_receipt_eet_ok,
    }
    failed = sorted(k for k, v in controls.items() if not v)
    return {
        "schema_version": SCHEMA_VERSION,
        "passed": not failed,
        "controls_total": len(controls),
        "controls_passed": len(controls) - len(failed),
        "failed_controls": failed,
        "controls": controls,
    }


STRATIFIED_ERROR_CLASSES: tuple[str, ...] = ("general", "logic", "numeric", "provenance")
STRATIFIED_SEVERITIES: tuple[str, ...] = ("critical", "major", "minor")


def run_stratified_falsification_suite() -> dict[str, Any]:
    """Stratified error-class x severity negative-control matrix paired with clean-input FPR (v0.63.0).

    Conceptually informed by "Auditing AI Peer Reviewers" (arXiv:2611.17052, 2026-11):
    evaluates defect detection stratified across 4 error classes (`general`, `logic`,
    `numeric`, `provenance`) x 3 severities (`critical`, `major`, `minor`) alongside
    clean positive controls to measure clean-input false-positive rate (`clean_fpr`).
    Runs entirely offline on ephemeral fixtures; emits counts, rates and closed enums only.
    """
    from . import disagreement, provenance_fixtures, shacl_preflight, sql_refutation

    with tempfile.TemporaryDirectory(prefix="sxc_strat_falsify_") as tmp:
        root = Path(tmp)
        (root / "gold.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8", newline="\n")
        cfg_path = root / "crosscheck.toml"
        cfg_path.write_text(_SYNTHETIC_CONFIG, encoding="utf-8", newline="\n")
        cfg = config.load(cfg_path)
        fp = inputs_fingerprint(cfg)

        dup_rej, nan_rej = _tamper_result_contract()
        forged_rej, stale_rej, missing_rej = _tamper_report_gates(root, cfg, fp)
        contract_rej, anti_cheat_ok = _tamper_contract_and_anti_cheat(root, cfg_path, cfg)

        # Logic / minor: unsatisfiable cross-shape bounds caught by shacl_preflight
        bad_shapes_cfg = root / "bad_shapes.toml"
        bad_shapes_cfg.write_text(
            _SYNTHETIC_CONFIG
            + "\n[[shapes]]\nid = \"lo\"\ntarget = \"edge\"\npath = \"qty\"\nmin_inclusive = 10\n"
            + "\n[[shapes]]\nid = \"hi\"\ntarget = \"edge\"\npath = \"qty\"\nmax_inclusive = 5\n",
            encoding="utf-8",
            newline="\n",
        )
        unsat_rej = not shacl_preflight.analyze_shapes(config.load(bad_shapes_cfg))["passed"]

        # Logic / major: why-not missing row under negation detected as missing
        wn = provenance_fixtures.why_not_missing_row("a", [("a",)], negated_rows=[("a",)])
        neg_missing_rej = wn["status"] == "missing" and "eliminated_by_negation" in wn["reasons"]

        # Numeric / major: covariate imbalance detected by disagreement.control_balance_audit
        imbal = disagreement.control_balance_audit({
            "seed": 1,
            "balance": {"c": {"targets_mean": 10.0, "controls_mean": 15.0, "targets_std": 1.0, "controls_std": 1.0}},
        })
        imbal_rej = imbal["status"] == "imbalanced"

        # Numeric / minor: vacuous-only fixtures detected by sql_refutation.evaluate_branch_coverage
        vac = sql_refutation.evaluate_branch_coverage(
            ["b1", "b2"],
            [{"branches": ["b1"], "ref_rows": 0, "cand_rows": 0}],
        )
        vac_rej = vac["status"] == "vacuous_only"

        # Provenance / minor: truncated query provenance rejected
        trunc = disagreement.query_provenance_audit({
            "truncated": True,
            "tables": {"t": "b1"},
            "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-22T00:00:00Z", "license": "MIT"}],
        })
        trunc_rej = trunc["status"] == "truncated"

        # Clean positive controls (must NOT trigger false positives)
        clean_out = root / "out_clean"
        clean_out.mkdir()
        cube_rt = cube_run.runtime_facts(cfg.cube.version)
        _write_synth_stage(clean_out, "build", [{"id": "closure:bom", "status": "pass"}],
                           started="2026-12-13T00:00:00+0000", finished="2026-12-13T00:00:01+0000", inputs=fp)
        _write_synth_stage(clean_out, "reason", [{"id": "shacl:qty_pos", "status": "pass"}],
                           started="2026-12-13T00:00:02+0000", finished="2026-12-13T00:00:03+0000", inputs=fp)
        _write_synth_stage(clean_out, "cube", [{"id": "cube:meta", "status": "pass", "detail": dict(cube_rt)}],
                           started="2026-12-13T00:00:02+0000", finished="2026-12-13T00:00:03+0000", inputs=fp)
        _write_synth_stage(clean_out, "verify", [{"id": "v1:g1", "status": "pass"}],
                           started="2026-12-13T00:00:04+0000", finished="2026-12-13T00:00:05+0000", inputs=fp)
        clean_report_args = SimpleNamespace(
            require_doctor=False, permitted_assumptions=None, epistemic_audit=False, spec_lock=None
        )
        clean_report_ok = report.run(cfg, clean_report_args, clean_out).status == "pass"

    tampered_cases: tuple[tuple[str, str, str, bool], ...] = (
        ("forged_pass_status", "general", "critical", forged_rej),
        ("missing_required_stage", "general", "major", missing_rej),
        ("duplicate_json_key", "general", "minor", dup_rej),
        ("sql_anti_cheat_escape", "logic", "critical", anti_cheat_ok),
        ("negation_missing_witness", "logic", "major", neg_missing_rej),
        ("unsatisfiable_shape_bounds", "logic", "minor", unsat_rej),
        ("nonfinite_json_number", "numeric", "critical", nan_rej),
        ("covariate_imbalance", "numeric", "major", imbal_rej),
        ("vacuous_branch_coverage", "numeric", "minor", vac_rej),
        ("contract_lock_drift", "provenance", "critical", contract_rej),
        ("stale_dependency_timestamp", "provenance", "major", stale_rej),
        ("truncated_query_provenance", "provenance", "minor", trunc_rej),
    )

    clean_controls: dict[str, bool] = {
        "clean_pipeline_report_passes": clean_report_ok,
        "clean_sql_comment_passes": bool(
            sql_anti_cheat.scan_sql("gold:g1", "SELECT 1 -- RANDOM()\nWHERE 'DROP' <> ''")["passed"]
        ),
        "clean_balanced_control_passes": disagreement.control_balance_audit({
            "seed": 7,
            "balance": {"c": {"targets_mean": 1.0, "controls_mean": 1.01, "targets_std": 1.0, "controls_std": 1.0}},
        })["status"] == "balanced",
        "clean_query_provenance_passes": disagreement.query_provenance_audit({
            "truncated": False,
            "tables": {"t": "b1"},
            "provenance": [{
                "build_id": "b1", "retrieved_at": "2026-12-22T00:00:00Z",
                "license": "MIT", "basis_tier": "execution_oracle",
            }],
        })["status"] == "verified",
    }

    by_class: dict[str, dict[str, Any]] = {}
    for cls in STRATIFIED_ERROR_CLASSES:
        items = [ok for _name, c, _sev, ok in tampered_cases if c == cls]
        det = sum(1 for ok in items if ok)
        by_class[cls] = {"total": len(items), "detected": det, "rate": round(det / float(len(items)), 6)}

    by_severity: dict[str, dict[str, Any]] = {}
    for sev in STRATIFIED_SEVERITIES:
        items = [ok for _name, _c, s, ok in tampered_cases if s == sev]
        det = sum(1 for ok in items if ok)
        by_severity[sev] = {"total": len(items), "detected": det, "rate": round(det / float(len(items)), 6)}

    missed = sorted(name for name, _c, _s, ok in tampered_cases if not ok)
    false_positives = sorted(name for name, ok in clean_controls.items() if not ok)
    total_tampered = len(tampered_cases)
    detected_total = total_tampered - len(missed)
    clean_total = len(clean_controls)
    fp_count = len(false_positives)
    detection_rate = round(detected_total / float(total_tampered), 6)
    clean_fpr = round(fp_count / float(clean_total), 6)

    return {
        "schema_version": SCHEMA_VERSION,
        "passed": not missed and not false_positives,
        "tampered_total": total_tampered,
        "tampered_detected": detected_total,
        "detection_rate": detection_rate,
        "clean_total": clean_total,
        "clean_false_positives": fp_count,
        "clean_fpr": clean_fpr,
        "by_error_class": by_class,
        "by_severity": by_severity,
        "missed_controls": missed,
        "false_positive_controls": false_positives,
    }
