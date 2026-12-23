"""v0.63.0 Track 1 tests: SQLWitness saturation/pool, ParSEval branch coverage,
SQLution order/set-op classification, LensAudit identifiability, detectability floor,
open-set failure attribution, and stratified falsification matrix with clean-input FPR.

Pure Python, zero database/network/external tools, never skipped.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import config, cube_run, epistemic_audit, report, self_audit, sql_refutation
from semantic_crosscheck.result import EXIT_CONFIG, Result, inputs_fingerprint

BASE_CONFIG = """version = 1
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
[[gold]]
id = "g1"
sql = "gold.sql"
key = ["qty"]
cube_query = { measures = ["bom_closure.qty"] }
map = { qty = "bom_closure.qty" }
"""


class SqlRefutationTest(unittest.TestCase):
    def test_candidate_pool_extracts_numeric_and_date_boundaries_ignoring_comments(self):
        ref = (
            "SELECT id FROM orders -- WHERE amount > 999999\n"
            "WHERE qty >= 10 AND price <= 2.50 AND ordered_on = DATE '2026-12-22'"
        )
        cand = "/* 888888 */ SELECT id FROM orders WHERE qty > 9 AND label = 'SECRET_TAG'"
        pool = sql_refutation.extract_candidate_pool(ref, cand)
        self.assertIn(9, pool["integers"])
        self.assertIn(10, pool["integers"])
        self.assertIn(11, pool["integers"])
        self.assertNotIn(999999, pool["integers"])
        self.assertNotIn(888888, pool["integers"])
        self.assertIn("2.49", pool["decimals"])
        self.assertIn("2.5", pool["decimals"])
        self.assertIn("2.51", pool["decimals"])
        self.assertIn("2026-12-21", pool["dates"])
        self.assertIn("2026-12-22", pool["dates"])
        self.assertIn("2026-12-23", pool["dates"])
        self.assertEqual(pool["counts"]["string_literals_seen"], 2)

        for bad in ("SELECT 'unclosed", "SELECT /* unclosed", "SELECT \x00"):
            with self.assertRaises(ValueError):
                sql_refutation.extract_candidate_pool(bad, "SELECT 1")

    def test_saturation_estimator_good_turing_and_rule_of_three_early_stop(self):
        # Singletons present -> not saturated
        not_sat = sql_refutation.evaluate_saturation(
            [["b1"], ["b2"], ["b3"], ["b4"]],
            target_miss_prob=0.1,
            min_samples=4,
            stagnation_window=2,
        )
        self.assertEqual(not_sat["decision"], "continue")
        self.assertFalse(not_sat["saturated"])
        self.assertEqual(not_sat["estimator"], "good_turing")
        self.assertEqual(not_sat["singleton_branches"], 4)

        # Every branch seen repeatedly over 65 samples -> Rule-of-Three bound <= 0.05 and stagnant
        samples = [["SECRET_BR_A", "SECRET_BR_B"] for _ in range(65)]
        sat = sql_refutation.evaluate_saturation(
            samples, target_miss_prob=0.05, min_samples=10, stagnation_window=10
        )
        self.assertEqual(sat["decision"], "coverage_saturated")
        self.assertTrue(sat["saturated"])
        self.assertEqual(sat["estimator"], "rule_of_three")
        self.assertLessEqual(sat["estimated_unseen_prob"], 0.05)
        self.assertNotIn("SECRET_BR_", json.dumps(sat))

        # Invalid parameters fail closed
        self.assertEqual(
            sql_refutation.evaluate_saturation("bad")["decision"],
            "invalid_input",
        )
        self.assertEqual(
            sql_refutation.evaluate_saturation([["a"]], target_miss_prob=0.0)["decision"],
            "invalid_input",
        )

    def test_branch_coverage_separates_non_empty_witnesses_from_vacuous_fixtures(self):
        vac = sql_refutation.evaluate_branch_coverage(
            ["b1", "b2"],
            [{"branches": ["b1", "b2"], "ref_rows": 0, "cand_rows": 0}],
        )
        self.assertEqual(vac["status"], "vacuous_only")
        self.assertEqual(vac["covered_branches"], 0)
        self.assertEqual(vac["vacuous_fixture_count"], 1)

        covered = sql_refutation.evaluate_branch_coverage(
            ["SECRET_B1", "SECRET_B2"],
            [
                {"branches": ["SECRET_B1"], "ref_rows": 3, "cand_rows": 3},
                {"branches": ["SECRET_B2"], "ref_rows": 2, "cand_rows": 1, "distinguishes": True},
            ],
        )
        self.assertEqual(covered["status"], "covered")
        self.assertEqual(covered["branch_coverage_ratio"], 1.0)
        self.assertEqual(covered["non_empty_witness_count"], 2)
        self.assertEqual(covered["distinguishing_fixture_count"], 1)
        self.assertNotIn("SECRET_B", json.dumps(covered))

    def test_sqlution_order_modes_and_set_operators(self):
        # Neither ordered (nested window ORDER BY ignored at top level!)
        c_unord = sql_refutation.classify_sql_equivalence_case(
            "SELECT id, ROW_NUMBER() OVER (ORDER BY id) FROM a LEFT OUTER JOIN b ON a.id = b.id",
            "SELECT id, 1 FROM a INTERSECT SELECT id, 1 FROM b EXCEPT ALL SELECT id, 1 FROM c",
        )
        self.assertEqual(c_unord["order_mode"], "both_unordered")
        self.assertEqual(c_unord["equivalence_regime"], "bag_with_set_ops")
        self.assertFalse(c_unord["order_sensitivity_risk"])
        self.assertEqual(c_unord["set_operators"], ["except_all", "intersect"])
        self.assertEqual(c_unord["outer_joins"], ["left_join"])

        # One side ordered + LIMIT -> order_mismatch_with_limit
        c_one = sql_refutation.classify_sql_equivalence_case(
            "SELECT id FROM a ORDER BY id LIMIT 10",
            "SELECT id FROM a FETCH FIRST 10 ROWS ONLY",
        )
        self.assertEqual(c_one["order_mode"], "one_ordered")
        self.assertEqual(c_one["equivalence_regime"], "order_mismatch_with_limit")
        self.assertTrue(c_one["order_sensitivity_risk"])

        # Both ordered -> ordered_list
        c_both = sql_refutation.classify_sql_equivalence_case(
            "SELECT id FROM a ORDER BY id",
            "SELECT id FROM a ORDER BY id DESC",
        )
        self.assertEqual(c_both["order_mode"], "both_ordered")
        self.assertEqual(c_both["equivalence_regime"], "ordered_list")
        self.assertFalse(c_both["order_sensitivity_risk"])

    def test_cli_self_audit_refutation_audit_and_alias_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec_ok = root / "ref_ok.json"
            spec_ok.write_text(json.dumps({
                "version": 1,
                "reference_sql": "SELECT id FROM secret_tbl WHERE qty > 5",
                "candidate_sql": "SELECT id FROM secret_tbl WHERE qty >= 6",
                "observed_branches": [["b1", "b2"] for _ in range(65)],
                "declared_branches": ["b1", "b2"],
                "fixtures": [{"branches": ["b1", "b2"], "ref_rows": 2, "cand_rows": 2}],
            }), encoding="utf-8")
            out_dir = root / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sxc.main(["self-audit", "--refutation-audit", str(spec_ok), "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc, 0)
            doc = json.loads((out_dir / "self_audit" / "result.json").read_text(encoding="utf-8"))
            chk = next(c for c in doc["checks"] if c["id"] == "self_audit:sql_refutation")
            self.assertEqual(chk["status"], "pass")
            self.assertEqual(chk["detail"]["audit_status"], "saturated_covered")
            self.assertNotIn("secret_tbl", json.dumps(doc))

            # Refuted witness exits 1 with fail
            spec_refuted = root / "ref_fail.json"
            spec_refuted.write_text(json.dumps({
                "version": 1,
                "declared_branches": ["b1"],
                "fixtures": [{"branches": ["b1"], "ref_rows": 2, "cand_rows": 1, "distinguishes": True}],
            }), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc2 = sxc.main(["self-audit", "--refutation-audit", str(spec_refuted), "--out", str(root / "out2"), "--quiet"])
            self.assertEqual(rc2, 1)
            doc2 = json.loads((root / "out2" / "self_audit" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(doc2["checks"][0]["status"], "fail")
            self.assertEqual(doc2["checks"][0]["detail"]["audit_status"], "refuted")

            # Output aliasing refused with EXIT_CONFIG
            alias = out_dir / "self_audit" / "result.json"
            with contextlib.redirect_stderr(io.StringIO()):
                rc_alias = sxc.main(["self-audit", "--refutation-audit", str(alias), "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc_alias, EXIT_CONFIG)


class IdentifiabilityAndStratifiedAuditTest(unittest.TestCase):
    def _write_stage(self, out: Path, stage: str, checks, *, started: str, finished: str, inputs: dict, ev=None):
        res = Result(stage, started_at=started, finished_at=finished, inputs=dict(inputs))
        for cid, st, detail in checks:
            res.add(cid, st, "", **detail)
        if ev is not None:
            res.evidence = ev
        d = out / stage
        d.mkdir(parents=True, exist_ok=True)
        (d / "result.json").write_text(json.dumps(res.to_dict(), indent=1) + "\n", encoding="utf-8")

    def test_lensaudit_identifiability_in_epistemic_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gold.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8")
            cfg_p = root / "crosscheck.toml"
            cfg_p.write_text(BASE_CONFIG, encoding="utf-8")
            cfg = config.load(cfg_p)
            fp = inputs_fingerprint(cfg)
            cube_rt = cube_run.runtime_facts(cfg.cube.version)
            out = root / "out"
            out.mkdir()
            self._write_stage(out, "build", [("closure:bom", "pass", {})],
                              started="2026-12-22T10:00:00+0000", finished="2026-12-22T10:00:01+0000", inputs=fp)
            self._write_stage(out, "cube", [("cube:meta", "pass", dict(cube_rt))],
                              started="2026-12-22T10:00:02+0000", finished="2026-12-22T10:00:03+0000", inputs=fp)
            self._write_stage(
                out, "verify",
                [
                    ("v1:g1", "pass", {"empty": True, "gold_rows": 0, "cube_rows": 0}),
                    ("v4:measure_agg_to_max:qty", "pass", {"detection": "generated_only", "killed_by": "v3:total:qty"}),
                    ("v3:total:m_qty.value", "pass", {"below_detectability_floor": True}),
                ],
                started="2026-12-22T10:00:04+0000", finished="2026-12-22T10:00:05+0000", inputs=fp,
            )
            args = SimpleNamespace(require_doctor=False, permitted_assumptions=None, epistemic_audit=True)
            report.run(cfg, args, out)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            md = (out / "report.md").read_text(encoding="utf-8")
            ident = summary["epistemic_audit"]["identifiability"]
            self.assertEqual(ident["status"], "fit_pass_but_underdetermined")
            self.assertGreaterEqual(ident["underdetermined_count"], 3)
            self.assertEqual(ident["by_reason"]["vacuous_zero_row_pass"], 1)
            self.assertEqual(ident["by_reason"]["single_row_per_key_agg_unidentifiable"], 1)
            self.assertEqual(ident["by_reason"]["below_detectability_floor"], 1)
            self.assertIn("fit_pass_but_underdetermined", md)

            # Default report still omits epistemic_audit entirely
            args_default = SimpleNamespace(require_doctor=False, permitted_assumptions=None, epistemic_audit=False)
            report.run(cfg, args_default, out)
            summary_def = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertNotIn("epistemic_audit", summary_def)

    def test_detectability_floor_and_open_set_failure_classification(self):
        self.assertEqual(epistemic_audit.detectability_floor_check(0.02, 0.1)["status"], "below_detectability_floor")
        self.assertEqual(epistemic_audit.detectability_floor_check(0.5, 0.1)["status"], "detectable")
        self.assertEqual(epistemic_audit.detectability_floor_check(float("nan"), 0.1)["status"], "invalid_input")
        self.assertEqual(epistemic_audit.detectability_floor_check(0.5, 0.0)["status"], "invalid_input")

        self.assertEqual(len(epistemic_audit.FAILURE_AXES), 4)
        self.assertIn("out_of_taxonomy", epistemic_audit.OPEN_SET_FAILURE_AXES)
        classified = epistemic_audit.open_set_failure_classify(
            [
                {"status": "fail", "reason": "value_mismatch", "confidence": 0.95},
                {"status": "error", "reason": "timeout", "confidence": 0.99},
                {"status": "not_run", "reason": "stale", "confidence": 0.95},
                {"status": "fail", "reason": "SECRET_NOVEL_DEFECT", "confidence": 0.95},
                {"status": "fail", "reason": "value_mismatch", "confidence": 0.30},
            ],
            known_reasons={"value_mismatch", "timeout"},
            min_confidence=0.80,
        )
        self.assertEqual(classified["status"], "out_of_taxonomy_present")
        self.assertEqual(classified["counts"]["substantive_disagreement"], 1)
        self.assertEqual(classified["counts"]["parse_or_execution_error"], 1)
        self.assertEqual(classified["counts"]["procedure_omission"], 1)
        self.assertEqual(classified["out_of_taxonomy_count"], 2)
        self.assertEqual(classified["conformal_abstained_count"], 1)
        self.assertNotIn("SECRET_NOVEL_DEFECT", json.dumps(classified))

    def test_stratified_falsification_suite_and_cli(self):
        # Existing 8-control suite stays backward-compatible
        base = self_audit.run_falsification_suite()
        self.assertTrue(base["passed"])
        self.assertEqual(base["controls_total"], 8)

        # Stratified 4x3 matrix + clean-input FPR
        strat = self_audit.run_stratified_falsification_suite()
        self.assertTrue(strat["passed"])
        self.assertEqual(strat["tampered_total"], 12)
        self.assertEqual(strat["tampered_detected"], 12)
        self.assertEqual(strat["detection_rate"], 1.0)
        self.assertEqual(strat["clean_total"], 4)
        self.assertEqual(strat["clean_false_positives"], 0)
        self.assertEqual(strat["clean_fpr"], 0.0)
        self.assertEqual(set(strat["by_error_class"]), set(self_audit.STRATIFIED_ERROR_CLASSES))
        self.assertEqual(set(strat["by_severity"]), set(self_audit.STRATIFIED_SEVERITIES))

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sxc.main(["self-audit", "--stratified-falsify", "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc, 0)
            doc = json.loads((out_dir / "self_audit" / "result.json").read_text(encoding="utf-8"))
            chk = next(c for c in doc["checks"] if c["id"] == "self_audit:stratified_falsify")
            self.assertEqual(chk["status"], "pass")
            self.assertEqual(chk["detail"]["clean_fpr"], 0.0)


if __name__ == "__main__":
    unittest.main()
