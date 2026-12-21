"""v0.61.0 tests: Physics First Exam contracts (altered-constant sensitivity and failure attribution axes).

Pure Python, zero database/network/tool, never skipped.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import config, constant_sensitivity, epistemic_audit, mutate, mutation_fixtures, report
from semantic_crosscheck.result import inputs_fingerprint, Result

ROOT = pgfixture.ROOT
DEMO = ROOT / "demo"


def _copy_demo(tmp: str) -> Path:
    dest = Path(tmp) / "demo"
    shutil.copytree(DEMO, dest)
    return dest


def _report_args(**overrides):
    base = dict(permitted_assumptions=None, epistemic_audit=False, spec_lock=None, require_doctor=False,
                failure_attribution=True, blast_radius=None, guardrail_check=None)
    base.update(overrides)
    return SimpleNamespace(**base)


class AlteredConstantV0610Test(unittest.TestCase):
    def test_default_mutation_operators_are_unchanged(self):
        self.assertEqual(mutate.OPERATORS, (
            "closure_depth_shift", "closure_path_count_one", "closure_qty_single_path",
            "measure_filter_drop", "measure_normalization_drop", "measure_agg_to_max",
            "dated_shift_one_day", "closure_join_swap", "closure_end_swap",
        ))
        self.assertEqual(mutation_fixtures.SUPPORTED_OPERATORS, mutate.OPERATORS)
        cfg = config.load(DEMO / "crosscheck.toml")
        self.assertEqual(cfg.verify.mutation_operators, "default")
        self.assertEqual(mutation_fixtures.ALTERED_CONSTANT_KINDS,
                         ("shape_bound_shift", "filter_scale", "date_window_shift", "ratio_scale", "inequality_flip"))

    def test_generate_altered_fixtures_straddle_boundaries(self):
        for kind in mutation_fixtures.ALTERED_CONSTANT_KINDS:
            a = mutation_fixtures.generate_altered(kind, 7, 0)
            b = mutation_fixtures.generate_altered(kind, 7, 0)
            self.assertEqual(a, b)
            self.assertEqual(a["kind"], kind)
            self.assertTrue(any(a["fixture"].values()))
            self.assertIn("original", a["boundary"])
            self.assertIn("altered", a["boundary"])
        with self.assertRaises(Exception):
            mutation_fixtures.generate_altered("unknown_kind", 7, 0)

    def _hardcoded_config(self, tmp: str) -> Path:
        root = _copy_demo(tmp)
        q03 = root / "gold" / "q03_stock.sql"
        q03.write_text(q03.read_text(encoding="utf-8") + "\n-- hardcoded boundary probe\nAND s.qty >= 0\n",
                       encoding="utf-8")
        cfg_path = root / "crosscheck.toml"
        text = cfg_path.read_text(encoding="utf-8").replace(
            '[gold.params.part_class]\nvalues_of = "part.part_class"\n',
            '[gold.params.part_class]\nvalues_of = "part.part_class"\n'
            '[[gold.expect]]\nsource = "authored"\nspec = "spec section 1"\n'
            'params = { part_class = "component" }\n'
            'rows = [{ part_id = "P-1", part_class = "component", on_hand = 1, consigned = 0 }]\n', 1)
        cfg_path.write_text(text, encoding="utf-8")
        return cfg_path

    def test_constants_extracted_and_hardcoded_gold_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = config.load(DEMO / "crosscheck.toml")
            constants = constant_sensitivity.extract_constants(cfg)
            kinds = {c["kind"] for c in constants}
            self.assertIn("shape_bound_shift", kinds)
            self.assertIn("inequality_flip", kinds)
            plan = constant_sensitivity.sensitivity_plan(cfg, 4)
            self.assertEqual(plan["cases_per_constant"], 4)
            self.assertTrue(all(len(c["cases"]) == 4 for c in plan["constants"]))
            payload = json.dumps(plan)
            self.assertNotIn("0.0", payload.replace('"value_digest"', ""))  # raw values are not written, only digests
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._hardcoded_config(tmp)
            cfg = config.load(cfg_path)
            out = Path(tmp) / "out"
            res = constant_sensitivity.run_constant_sensitivity(cfg, SimpleNamespace(cases=4), out)
            by_id = {c.id: c for c in res.checks}
            self.assertEqual(by_id["constant_sensitivity:plan"].status, "pass")
            hardcoded = [cid for cid in by_id if cid.startswith("alter:hardcoded_constant:")]
            self.assertTrue(hardcoded)
            self.assertTrue(any("stock_nonnegative" in cid for cid in hardcoded))
            self.assertEqual(by_id[hardcoded[0]].status, "fail")
            inert = [cid for cid in by_id if cid.startswith("alter:inert_expectation:")]
            self.assertEqual(inert, ["alter:inert_expectation:q03_stock"])
            self.assertTrue(any("inert_expectation" in line for line in res.not_proven))
            self.assertTrue((out / "constant_sensitivity" / "plan.json").is_file())
            payload = json.dumps(res.to_dict())
            self.assertNotIn("qty >= 0", payload)

    def test_sensitive_gold_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = config.load(DEMO / "crosscheck.toml")
            res = constant_sensitivity.run_constant_sensitivity(cfg, SimpleNamespace(cases=4), Path(tmp))
            self.assertEqual(res.status, "pass", [(c.id, c.status) for c in res.checks])
            self.assertTrue(all(not c.id.startswith("alter:hardcoded_constant:") for c in res.checks))

    def test_classify_sql_recognises_placeholder_and_column_expression(self):
        constant = {"kind": "shape_bound_shift", "value": "10", "mutated": "11", "column_ref": "bom_line.qty_per"}
        self.assertEqual(constant_sensitivity.classify_sql("SELECT 1 FROM t WHERE qty_per > 10", constant),
                         "hardcoded_constant")
        self.assertEqual(constant_sensitivity.classify_sql("SELECT 1 FROM t WHERE qty_per > $1", constant), "sensitive")
        self.assertEqual(constant_sensitivity.classify_sql("SELECT 1 FROM t WHERE qty_per > other_col", constant),
                         "sensitive")
        self.assertEqual(constant_sensitivity.classify_sql("SELECT 1 FROM t WHERE other_col > 10", constant),
                         "sensitive")
        flip = {"kind": "inequality_flip", "value": "0", "mutated": "0", "column_ref": "bom_line.qty_per"}
        self.assertEqual(constant_sensitivity.classify_sql("SELECT 1 FROM t WHERE qty_per > 0", flip), "sensitive")

    def test_cli_options(self):
        args = sxc.parser().parse_args(["constant-sensitivity", "--config", "c.toml", "--cases", "8"])
        self.assertEqual(args.cases, 8)


class FailureAttributionV0610Test(unittest.TestCase):
    def _out(self, tmp: str, verify_checks, build_checks):
        cfg_path = _copy_demo(tmp) / "crosscheck.toml"
        out = Path(tmp) / "out"
        out.mkdir()
        cfg = config.load(cfg_path)
        fp = inputs_fingerprint(cfg)
        build = Result("build", inputs=dict(fp))
        for cid, st, ref, detail in build_checks:
            build.add(cid, st, ref, **detail)
        build.write(out)
        reason = Result("reason", inputs=dict(fp))
        reason.add("shacl:meta:generated", "pass")
        reason.write(out)
        cube = Result("cube", inputs=dict(fp))
        cube.add("cube:model", "pass")
        cube.write(out)
        verify = Result("verify", inputs=dict(fp))
        for cid, st, ref, detail in verify_checks:
            verify.add(cid, st, ref, **detail)
        verify.write(out)
        return cfg, out

    def test_axes_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, out = self._out(
                tmp,
                verify_checks=[
                    ("v1:q01_explosion", "fail", "gold.q01_explosion", {}),
                    ("v1:q02_where_used", "pass", "gold.q02_where_used", {}),
                    ("v2:q03_stock:top", "not_run", "gold.q03_stock", {"reason": "excluded_by_option"}),
                    ("v3:total:m_on_hand.value", "error", "measures.on_hand", {"sqlstate": "42P01"}),
                    ("v3:total:m_consigned.value", "pass", "measures.consigned",
                     {"tolerance_basis": "threshold", "tolerance_kind": "min_tail_recall", "tolerance_value": 0.5,
                      "close_variant_possible": True}),
                    ("v4:suite", "pass", "", {}),
                ],
                build_checks=[("shape:qty_positive", "pass", "shapes[1] qty_positive", {}),
                              ("closure:has_component", "not_run", "hierarchies.has_component", {})],
            )
            report.run(cfg, _report_args(failure_attribution=True), out)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            block = summary["failure_attribution"]
            self.assertEqual(block["axes"], ["parse_or_execution_error", "procedure_omission",
                                             "substantive_disagreement", "undetermined"])
            self.assertGreaterEqual(block["counts"]["parse_or_execution_error"], 1)
            self.assertGreaterEqual(block["counts"]["procedure_omission"], 2)  # excluded_by_option + close_variant
            self.assertGreaterEqual(block["counts"]["substantive_disagreement"], 1)
            self.assertGreaterEqual(block["counts"]["undetermined"], 1)
            self.assertIn("verify/v1:q01_explosion", block["by_axis"]["substantive_disagreement"]["top_ids"])
            self.assertIn("verify/v3:total:m_on_hand.value", block["by_axis"]["parse_or_execution_error"]["top_ids"])
            self.assertIn("verify/v2:q03_stock:top", block["by_axis"]["procedure_omission"]["top_ids"])
            self.assertIn("build/closure:has_component", block["by_axis"]["undetermined"]["top_ids"])
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("## Failure attribution", md)
            self.assertIn("parse_or_execution_error", md)

    def test_error_report_exceeds_maps_to_procedure_omission(self):
        with tempfile.TemporaryDirectory() as tmp:
            err = {"id": "error_report:verdict", "status": "fail",
                   "detail": {"verdict": "exceeds_self_drift", "exceeds_self_drift": True}}
            block = epistemic_audit.failure_attribution(
                {"missing_required": [], "stale": [], "required": ["verify"]},
                {"error_report": {"checks": [{"id": err["id"], "status": "fail", "detail": err["detail"]}]}},
                {"error_report": "fail"}, {},
            )
            self.assertEqual(block["counts"]["procedure_omission"], 1)

    def test_default_report_has_no_failure_attribution(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, out = self._out(tmp, [("v1:q01_explosion", "pass", "gold.q01_explosion", {})], [])
            report.run(cfg, _report_args(failure_attribution=False), out)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertNotIn("failure_attribution", summary)
            self.assertNotIn("## Failure attribution", (out / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
