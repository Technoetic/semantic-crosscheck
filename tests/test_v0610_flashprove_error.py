"""v0.61.0 tests: FlashProve contracts (L-inf vs self-drift, close-variant, guardrail receipts, subset acceptance).

Pure Python, zero database/network/tool, never skipped.
"""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import disagreement, epistemic_audit, flashprove, pgvector_defaults, report
from semantic_crosscheck.result import EXIT_CONFIG, Result, StageError

ROOT = pgfixture.ROOT
DEMO = ROOT / "demo"


def _copy_demo(tmp: str) -> Path:
    dest = Path(tmp) / "demo"
    shutil.copytree(DEMO, dest)
    return dest


def _report_args(**overrides):
    base = dict(permitted_assumptions=None, epistemic_audit=False, spec_lock=None, require_doctor=False,
                failure_attribution=False, blast_radius=None, guardrail_check=None)
    base.update(overrides)
    return SimpleNamespace(**base)


def _write_results(out: Path, *, cfg_path=None, verify_detail=None):
    from semantic_crosscheck import config as config_mod
    from semantic_crosscheck.result import inputs_fingerprint
    out.mkdir(parents=True, exist_ok=True)
    fingerprint = inputs_fingerprint(config_mod.load(cfg_path)) if cfg_path else {}
    build = Result("build", inputs=dict(fingerprint))
    build.add("shape:qty_positive", "pass", "shapes[1] qty_positive")
    build.add("closure:has_component", "pass", "hierarchies.has_component")
    build.write(out)
    reason = Result("reason", inputs=dict(fingerprint))
    reason.add("shacl:meta:generated", "pass")
    reason.add("v5:closure:has_component", "pass")
    reason.write(out)
    cube = Result("cube", inputs=dict(fingerprint))
    cube.add("cube:model", "pass")
    cube.write(out)
    verify = Result("verify", inputs=dict(fingerprint))
    verify.add("v1:q01_explosion", "pass", "gold.q01_explosion", empty=False)
    verify.add("v3:total:m_on_hand.value", "pass", "measures.on_hand")
    verify.add("v4:suite", "pass")
    if verify_detail:
        verify.add(verify_detail["id"], verify_detail["status"], verify_detail.get("config_ref", ""),
                   **verify_detail.get("detail", {}))
    verify.write(out)


class NumericErrorReportV0610Test(unittest.TestCase):
    def test_outlier_is_captured_beyond_the_mean(self):
        doc = {"version": 1, "pairs": [
            {"key": "a", "expected": 1.0, "actual": 1.0},
            {"key": "b", "expected": 1.0, "actual": 1.0},
            {"key": "c", "expected": 1.0, "actual": 1.0},
            {"key": "d", "expected": 1.0, "actual": 6.0},
        ]}
        rep = flashprove.numeric_error_report(doc)
        self.assertEqual(rep["verdict"], "undetermined_no_baseline")
        worst = rep["worst_case"]
        self.assertEqual(worst["max_abs_error"], 5.0)
        self.assertEqual(worst["mean_abs_error"], 1.25)
        self.assertEqual(worst["p50"], 0.0)
        self.assertEqual(worst["p99_5"], 5.0)
        self.assertIn("mean alone", worst["mean_label"])

    def test_self_drift_branches(self):
        pairs = [{"key": "a", "expected": 0.0, "actual": 0.5}, {"key": "b", "expected": 0.0, "actual": 0.0}]
        within = flashprove.numeric_error_report({"version": 1, "pairs": pairs, "self_drift": [0.6, 0.7]})
        self.assertEqual(within["verdict"], "within_self_drift")
        exceeds = flashprove.numeric_error_report({"version": 1, "pairs": pairs, "self_drift": [0.1, 0.2]})
        self.assertEqual(exceeds["verdict"], "exceeds_self_drift")
        self.assertTrue(exceeds["exceeds_self_drift"])

    def test_invalid_inputs_are_rejected(self):
        bad_docs = [
            {"version": 2, "pairs": [{"key": "a", "expected": 0, "actual": 0}]},
            {"version": 1, "pairs": []},
            {"version": 1, "pairs": [{"key": "a", "expected": 0, "actual": float("nan")}]},
            {"version": 1, "pairs": [{"key": "a", "expected": 0, "actual": True}]},
            {"version": 1, "pairs": [{"key": "a", "expected": 0, "actual": 0},
                                     {"key": "a", "expected": 1, "actual": 1}]},
            {"version": 1, "pairs": [{"key": "a", "expected": 0, "actual": 0}], "self_drift": [-1]},
        ]
        for doc in bad_docs:
            with self.assertRaises(ValueError):
                flashprove.numeric_error_report(doc)

    def test_stage_and_duplicate_key_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "err.json"
            spec.write_text(json.dumps({"version": 1, "pairs": [
                {"key": "a", "expected": 1, "actual": 1}, {"key": "b", "expected": 1, "actual": 3}],
                "self_drift": [0.1, 0.1, 0.2]}), encoding="utf-8")
            res = flashprove.run_error_report(None, SimpleNamespace(spec=str(spec)), Path(tmp))
            by_id = {c.id: c for c in res.checks}
            self.assertEqual(by_id["error_report:verdict"].detail["verdict"], "exceeds_self_drift")
            self.assertEqual(by_id["error_report:verdict"].status, "fail")
            self.assertEqual(by_id["error_report:worst_case"].detail["tolerance_basis"], "bounded_error")
            self.assertTrue(by_id["error_report:worst_case"].detail["close_variant_possible"])
            self.assertNotIn("3", json.dumps(by_id["error_report:verdict"].detail["verdict"]))
            dup = Path(tmp) / "dup.json"
            dup.write_text('{"version":1,"pairs":[{"key":"a","expected":1,"actual":1,"actual":2}]}', encoding="utf-8")
            dup_res = flashprove.run_error_report(None, SimpleNamespace(spec=str(dup)), Path(tmp))
            self.assertEqual(dup_res.status, "error")
            self.assertEqual(dup_res.checks[0].detail["verdict"], "invalid_input")
            nan = Path(tmp) / "nan.json"
            nan.write_text('{"version":1,"pairs":[{"key":"a","expected":1,"actual":NaN}]}', encoding="utf-8")
            self.assertEqual(flashprove.run_error_report(None, SimpleNamespace(spec=str(nan)), Path(tmp)).status,
                             "error")

    def test_no_baseline_is_undetermined(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "err.json"
            spec.write_text(json.dumps({"version": 1, "pairs": [{"key": "a", "expected": 1, "actual": 1}]}),
                            encoding="utf-8")
            res = flashprove.run_error_report(None, SimpleNamespace(spec=str(spec)), Path(tmp))
            by_id = {c.id: c for c in res.checks}
            self.assertEqual(by_id["error_report:verdict"].detail["verdict"], "undetermined_no_baseline")
            self.assertEqual(by_id["error_report:self_drift"].status, "not_run")
            self.assertEqual(by_id["error_report:self_drift"].detail["reason"], "undetermined_no_baseline")


class CloseVariantV0610Test(unittest.TestCase):
    def test_threshold_pass_carries_close_variant_flag(self):
        balanced = disagreement.control_balance_audit({
            "seed": 7, "balance": {"c": {"targets_mean": 1.0, "controls_mean": 1.02, "targets_std": 1.0,
                                         "controls_std": 1.0}}})
        self.assertEqual(balanced["status"], "balanced")
        self.assertEqual(balanced["tolerance_basis"], "threshold")
        self.assertTrue(balanced["close_variant_possible"])
        self.assertEqual(balanced["tolerance_kind"], "smd_tolerance")
        imbalanced = disagreement.control_balance_audit({
            "seed": 7, "balance": {"c": {"targets_mean": 0.0, "controls_mean": 5.0, "targets_std": 1.0,
                                         "controls_std": 1.0}}})
        self.assertNotIn("tolerance_basis", imbalanced)

    def test_pgvector_tail_recall_pass_gets_tolerance_fields(self):
        queries = [{"exact_ids": ["A", "B"], "ann_ids": ["A", "B"]} for _ in range(4)]
        fixture = {
            "version": 1, "extversion": "1.0.0",
            "settings": {"hnsw.iterative_scan": {"setting": "off", "source": "database"},
                         "ivfflat.probes": {"setting": "1", "source": "database"}},
        }
        res = pgvector_defaults.evaluate(fixture, [], recall_fixture={"version": 1, "k": 2, "queries": queries})
        chk = next(c for c in res.checks if c.id == "pgvector:tail_recall")
        self.assertEqual(chk.status, "pass")
        self.assertEqual(chk.detail["tolerance_basis"], "threshold")
        self.assertTrue(chk.detail["close_variant_possible"])
        self.assertEqual(chk.detail["tolerance_kind"], "min_tail_recall")

    def test_report_epistemic_close_variant_and_numeric_basis(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _copy_demo(tmp) / "crosscheck.toml"
            out = Path(tmp) / "out"
            _write_results(out, cfg_path=cfg, verify_detail={
                "id": "v3:total:m_consigned.value", "status": "pass", "config_ref": "measures.consigned",
                "detail": {"tolerance_basis": "threshold", "tolerance_kind": "min_tail_recall",
                           "tolerance_value": 0.5, "close_variant_possible": True}})
            err = out / "error_report"
            err.mkdir()
            doc = Result("error_report")
            doc.add("error_report:verdict", "fail", "", verdict="exceeds_self_drift", exceeds_self_drift=True,
                    worst_case={"p99_5": 4.0, "max_abs_error": 4.0, "mean_abs_error": 1.0}, self_drift={"p99_5": 0.2},
                    tolerance_basis="bounded_error")
            doc.write(out)
            from semantic_crosscheck import config as config_mod
            res = report.run(config_mod.load(cfg), _report_args(epistemic_audit=True), out)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            ep = summary["epistemic_audit"]
            self.assertEqual(ep["approximation"]["non_exact_pass_count"], 1)
            self.assertEqual(ep["approximation"]["by_basis"], {"threshold": 1})
            self.assertEqual(ep["numeric_error_basis"]["verdict"], "exceeds_self_drift")
            reasons = {(n["check_id"], n["reason"]) for n in ep["discrepancy_triage"]["needs_confirmation"]}
            self.assertIn(("v3:total:m_consigned.value", "close_variant_pass"), reasons)
            self.assertIn(("error_report:verdict", "error_exceeds_self_drift"), reasons)
            self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("approximate pass: a close variant within tolerance can also pass; equivalence is not proven",
                          md)
            self.assertIn("## Epistemic audit", md)
            # default report (no option) has no new sections
            out2 = Path(tmp) / "out2"
            _write_results(out2, cfg_path=cfg)
            report.run(config_mod.load(cfg), _report_args(), out2)
            md2 = (out2 / "report.md").read_text(encoding="utf-8")
            self.assertNotIn("## Failure attribution", md2)
            self.assertNotIn("## Blast radius", md2)
            self.assertNotIn("## Epistemic audit", md2)
            summary2 = json.loads((out2 / "report.json").read_text(encoding="utf-8"))
            for key in ("epistemic_audit", "failure_attribution", "blast_radius"):
                self.assertNotIn(key, summary2)


class GuardrailV0610Test(unittest.TestCase):
    def test_commit_receipt_and_three_way_report_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _copy_demo(tmp) / "crosscheck.toml"
            out = Path(tmp) / "out"
            _write_results(out, cfg_path=cfg_path)
            commit_path = Path(tmp) / "commit.json"
            res_commit = flashprove.run_guardrail_commit(
                __import__("semantic_crosscheck.config", fromlist=["load"]).load(cfg_path),
                SimpleNamespace(receipt=str(commit_path), only=["v1"], gold=["q01_explosion"], operators=None), out)
            self.assertEqual(res_commit.status, "pass")
            from semantic_crosscheck import config as config_mod
            cfg = config_mod.load(cfg_path)
            res_receipt = flashprove.run_guardrail_receipt(
                cfg, SimpleNamespace(commit=str(commit_path), receipt=None), out)
            self.assertEqual(res_receipt.status, "pass")
            receipt_path = out / "guardrail" / "receipt.json"
            self.assertTrue(receipt_path.is_file())
            self.assertIn("does not prove their effectiveness", " ".join(res_receipt.not_proven))
            rep = report.run(cfg, _report_args(guardrail_check=str(receipt_path)), out)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            guard = [c for c in rep.checks if c.id == "guardrail:receipt"]
            self.assertTrue(guard)
            self.assertEqual(guard[0].status, "pass")
            self.assertIn("does not prove their effectiveness", " ".join(summary["not_proven"]))

            # Add a check to a result after the receipt: executed id set differs -> fail
            verify_path = out / "verify" / "result.json"
            doc = json.loads(verify_path.read_text(encoding="utf-8"))
            doc["checks"].append({"id": "v1:extra", "status": "pass", "detail": {}, "config_ref": ""})
            verify_path.write_text(json.dumps(doc), encoding="utf-8")
            rep2 = report.run(cfg, _report_args(guardrail_check=str(receipt_path)), out)
            guard2 = [c for c in rep2.checks if c.id == "guardrail:receipt"][0]
            self.assertEqual(guard2.status, "fail")
            self.assertFalse(guard2.detail["executed_ids_match"])

    def test_rule_change_after_commit_fails_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            cfg_path = root / "crosscheck.toml"
            out = Path(tmp) / "out"
            _write_results(out, cfg_path=cfg_path)
            commit_path = Path(tmp) / "commit.json"
            from semantic_crosscheck import config as config_mod
            flashprove.run_guardrail_commit(config_mod.load(cfg_path),
                                            SimpleNamespace(receipt=str(commit_path)), out)
            # Rule change after the commitment: a new shape entry changes [shapes]
            cfg_path.write_text(cfg_path.read_text(encoding="utf-8") + '''
[[shapes]]
id = "extra_rule"
target = "stock"
path = "qty"
max_inclusive = 1000000
''', encoding="utf-8")
            res = flashprove.run_guardrail_receipt(config_mod.load(cfg_path),
                                                   SimpleNamespace(commit=str(commit_path), receipt=None), out)
            self.assertEqual(res.status, "fail")
            self.assertIn("rules_sha256", res.checks[0].detail["mismatch_fields"])
            self.assertIn("safeguard_spec_sha256", res.checks[0].detail["mismatch_fields"])

    def test_unreadable_commit_is_sanitized_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            out = Path(tmp) / "out"
            _write_results(out, cfg_path=root / "crosscheck.toml")
            from semantic_crosscheck import config as config_mod
            bad = Path(tmp) / "bad.json"
            bad.write_text('{"format":"x"}', encoding="utf-8")
            res = flashprove.run_guardrail_receipt(config_mod.load(root / "crosscheck.toml"),
                                                   SimpleNamespace(commit=str(bad), receipt=None), out)
            self.assertEqual(res.status, "fail")

    def test_subset_acceptance(self):
        fast = {("A", "p", "MinCount", "Violation")}
        reference = {("A", "p", "MinCount", "Violation"), ("B", "p", "MinCount", "Violation")}
        fast_only = flashprove.subset_acceptance(fast, reference)
        self.assertEqual(fast_only["status"], "fail")
        self.assertEqual(fast_only["fast_accepts_not_in_reference"], 1)
        ref_only = flashprove.subset_acceptance(reference, fast)
        self.assertEqual(ref_only["status"], "pass")
        self.assertEqual(ref_only["reference_only_accepts"], 1)
        self.assertTrue(ref_only["reference_only_disclosed"])

    def test_cli_reason_and_report_flags_exist(self):
        parser = sxc.parser()
        args = parser.parse_args(["reason", "--jena", "--subset-acceptance"])
        self.assertTrue(args.subset_acceptance)
        rep = parser.parse_args(["report", "--failure-attribution", "--blast-radius", "old.toml",
                                 "--guardrail-check", "receipt.json"])
        self.assertTrue(rep.failure_attribution)
        self.assertEqual(rep.blast_radius, "old.toml")
        self.assertEqual(rep.guardrail_check, "receipt.json")
        guard = parser.parse_args(["guardrail", "commit", "--config", "c.toml", "--receipt", "r.json"])
        self.assertEqual(guard.action, "commit")


if __name__ == "__main__":
    unittest.main()
