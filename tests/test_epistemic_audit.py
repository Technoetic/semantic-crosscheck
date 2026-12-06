"""Unit tests for opt-in report --epistemic-audit (B1 wiring, B2 basis, B3 triage)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pgfixture
import sxc
from semantic_crosscheck import config, cube_run, epistemic_audit, evidence as kinds, report
from semantic_crosscheck.result import Result, inputs_fingerprint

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


def _write_stage(
    out: Path,
    stage: str,
    checks: list[tuple[str, str, dict]],
    *,
    started: str,
    finished: str,
    inputs: dict | None = None,
    evidence: dict | None = None,
) -> None:
    res = Result(stage, started_at=started, finished_at=finished, inputs=dict(inputs or {}))
    for cid, st, detail in checks:
        res.add(cid, st, "", **detail)
    if evidence is not None:
        res.evidence = evidence
    stage_dir = out / stage
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "result.json").write_text(
        json.dumps(res.to_dict(), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _authored_verify_evidence(
    *,
    gold_kind: str = "authored",
    zero_row_checks: list[str] | None = None,
    mutation: dict | None = None,
) -> dict:
    return {
        "schema_version": 1,
        "rule_version": kinds.RULE_VERSION,
        "mode": "disclose",
        "scope": "full",
        "gold": [{"id": "g1", "kind": gold_kind, "generated_text": [], "lineage": "no_observed_dependency"}],
        "mutation": mutation or {
            "operators_selected": len(kinds.MUTATION_OPERATORS),
            "operators_not_selected": [],
            "killed_authored": 0,
            "killed_generated_only": 0,
            "unattributed": 0,
            "accepted": 0,
            "survived": 0,
            "not_judged": 0,
            "equivalent": 0,
            "not_applicable": 0,
            "generated_only": [],
        },
        "facets": [],
        "facets_reason": "",
        "zero_row_checks": list(zero_row_checks or []),
        "empty_stratum_zero_row_checks": [],
        "gold_no_rows": [],
    }


class EpistemicAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sxc_epistemic_")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "gold.sql").write_text("SELECT 1 AS part_id\n", encoding="utf-8")
        self.cfg_path = self.root / "crosscheck.toml"
        self.cfg_path.write_text(BASE_CONFIG, encoding="utf-8")
        self.cfg = config.load(self.cfg_path)
        self.out = self.root / "out"
        self.out.mkdir()
        self.fp = inputs_fingerprint(self.cfg)
        self.cube_rt = cube_run.runtime_facts(self.cfg.cube.version)

    def _populate_clean_pipeline(
        self,
        *,
        verify_checks: list[tuple[str, str, dict]] | None = None,
        verify_evidence: dict | None = None,
        build_checks: list[tuple[str, str, dict]] | None = None,
    ) -> None:
        _write_stage(
            self.out,
            "build",
            build_checks if build_checks is not None else [("closure:bom", "pass", {})],
            started="2026-12-06T10:00:00+0000",
            finished="2026-12-06T10:00:01+0000",
            inputs=self.fp,
        )
        _write_stage(
            self.out,
            "cube",
            [("cube:model", "pass", {}), ("cube:meta", "pass", dict(self.cube_rt))],
            started="2026-12-06T10:00:02+0000",
            finished="2026-12-06T10:00:03+0000",
            inputs=self.fp,
        )
        _write_stage(
            self.out,
            "verify",
            verify_checks
            if verify_checks is not None
            else [
                ("v1:g1", "pass", {"empty": False, "gold_rows": 3, "cube_rows": 3}),
                ("v3:closure_oracle:bom", "pass", {}),
            ],
            started="2026-12-06T10:00:04+0000",
            finished="2026-12-06T10:00:05+0000",
            inputs=self.fp,
            evidence=verify_evidence if verify_evidence is not None else _authored_verify_evidence(),
        )

    def _run_report(self, *, epistemic: bool = True, permitted: str | None = None):
        args = SimpleNamespace(
            require_doctor=False,
            permitted_assumptions=permitted,
            epistemic_audit=epistemic,
        )
        res = report.run(self.cfg, args, self.out)
        summary = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        markdown = (self.out / "report.md").read_text(encoding="utf-8")
        return res, summary, markdown

    def test_cli_parser_accepts_epistemic_audit_flag(self):
        parsed = sxc.parser().parse_args(["report", "--epistemic-audit"])
        self.assertTrue(parsed.epistemic_audit)
        parsed_default = sxc.parser().parse_args(["report"])
        self.assertFalse(parsed_default.epistemic_audit)

    def test_default_report_omits_epistemic_audit_entirely(self):
        self._populate_clean_pipeline()
        res, summary, markdown = self._run_report(epistemic=False)
        self.assertEqual(res.status, "pass")
        self.assertNotIn("epistemic_audit", summary)
        self.assertNotIn("## Epistemic audit", markdown)
        self.assertFalse(any(c.id == "epistemic:wiring" for c in res.checks))

    def test_clean_full_pipeline_has_strong_basis_complete_wiring_and_true_agreement(self):
        self._populate_clean_pipeline()
        res, summary, markdown = self._run_report(epistemic=True)
        self.assertEqual(res.status, "pass")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["schema_version"], 1)
        self.assertTrue(ep["wiring_completeness"]["complete"])
        self.assertTrue(ep["wiring_completeness"]["wiring_ok"])
        self.assertEqual(ep["wiring_completeness"]["unwired_unknown"], [])
        self.assertEqual(ep["wiring_completeness"]["unclassified_check_ids"], [])
        self.assertEqual(ep["verdict_basis"]["basis"], "PASS:authored+recomputed")
        self.assertTrue(ep["verdict_basis"]["has_independent_evidence"])
        self.assertIn(ep["verdict_basis"]["basis"], epistemic_audit.VERDICT_BASES)
        self.assertIs(ep["discrepancy_triage"]["all_checked_agree"], True)
        self.assertEqual(ep["discrepancy_triage"]["counts"]["unexplained_mismatch"], 0)
        self.assertEqual(ep["discrepancy_triage"]["counts"]["needs_confirmation"], 0)
        self.assertIn("## Epistemic audit", markdown)
        self.assertIn("PASS:authored+recomputed", markdown)
        self.assertNotIn(str(self.root), json.dumps(ep))
        self.assertNotIn(str(self.root), markdown)

    def test_known_optional_stage_on_disk_is_disclosed_without_failing_wiring(self):
        self._populate_clean_pipeline()
        _write_stage(
            self.out,
            "data_rules",
            [("data_rules:snapshot", "pass", {})],
            started="2026-12-06T10:00:06+0000",
            finished="2026-12-06T10:00:07+0000",
        )
        res, summary, markdown = self._run_report(epistemic=True)
        self.assertEqual(res.status, "pass")
        wiring = summary["epistemic_audit"]["wiring_completeness"]
        self.assertEqual(wiring["unwired_known_optional"], ["data_rules"])
        self.assertEqual(wiring["unwired_unknown"], [])
        self.assertTrue(wiring["wiring_ok"])
        self.assertTrue(wiring["complete"])
        self.assertIn("Unwired known optional stages on disk: data_rules", markdown)

    def test_unknown_unwired_stage_directory_fails_wiring_and_sets_false_agreement(self):
        self._populate_clean_pipeline()
        _write_stage(
            self.out,
            "mystery_stage",
            [("stage", "pass", {})],
            started="2026-12-06T10:00:06+0000",
            finished="2026-12-06T10:00:07+0000",
        )
        res, summary, markdown = self._run_report(epistemic=True)
        self.assertEqual(res.status, "fail")
        wiring_check = next(c for c in res.checks if c.id == "epistemic:wiring")
        self.assertEqual(wiring_check.status, "fail")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["wiring_completeness"]["unwired_unknown"], ["mystery_stage"])
        self.assertFalse(ep["wiring_completeness"]["wiring_ok"])
        self.assertFalse(ep["wiring_completeness"]["complete"])
        self.assertEqual(ep["verdict_basis"]["basis"], "FAIL:wiring")
        self.assertIs(ep["discrepancy_triage"]["all_checked_agree"], False)
        self.assertIn("mystery_stage", markdown)

    def test_invalid_stage_dir_name_is_sanitized_and_symlinks_are_ignored(self):
        self._populate_clean_pipeline()
        weird = self.out / "SECRET Weird Dir!"
        weird.mkdir()
        (weird / "result.json").write_text('{"stage":"x","status":"pass","checks":[]}\n', encoding="utf-8")
        res, summary, markdown = self._run_report(epistemic=True)
        self.assertEqual(res.status, "fail")
        wiring = summary["epistemic_audit"]["wiring_completeness"]
        self.assertEqual(wiring["unwired_unknown"], ["<unrecognized_stage_dir>"])
        self.assertNotIn("SECRET", json.dumps(summary))
        self.assertNotIn("SECRET", markdown)

        # Clean up weird dir; verify symlink/reparse directories are never traversed.
        (weird / "result.json").unlink()
        weird.rmdir()
        fake_link = self.out / "linked_stage"
        fake_link.mkdir()
        (fake_link / "result.json").write_text('{"stage":"x","status":"pass","checks":[]}\n', encoding="utf-8")
        real_check = epistemic_audit._is_reparse_or_symlink

        def fake_reparse(path: Path):
            if path.name == "linked_stage":
                return True, None
            return real_check(path)

        with patch.object(epistemic_audit, "_is_reparse_or_symlink", side_effect=fake_reparse):
            res2, summary2, _ = self._run_report(epistemic=True)
        self.assertEqual(res2.status, "pass")
        self.assertNotIn("linked_stage", summary2["epistemic_audit"]["wiring_completeness"]["observed_on_disk"])

    def test_unregistered_check_id_fails_wiring(self):
        self._populate_clean_pipeline(
            build_checks=[("closure:bom", "pass", {}), ("phantom:unregistered", "pass", {})]
        )
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "fail")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["wiring_completeness"]["unclassified_check_ids"], ["build/phantom:unregistered"])
        self.assertFalse(ep["wiring_completeness"]["wiring_ok"])
        self.assertEqual(ep["verdict_basis"]["basis"], "FAIL:wiring")
        self.assertIs(ep["discrepancy_triage"]["all_checked_agree"], False)

    def test_pass_verdict_bases_distinguish_authored_recomputed_vacuous_generated_and_structural(self):
        cases = [
            (
                "PASS:authored_only",
                True,
                [("v1:g1", "pass", {"empty": False, "gold_rows": 2, "cube_rows": 2})],
                _authored_verify_evidence(),
                True,
            ),
            (
                "PASS:recomputed_only",
                True,
                [("v3:closure_oracle:bom", "pass", {})],
                _authored_verify_evidence(),
                True,
            ),
            (
                "PASS:vacuous_authored",
                False,
                [("v1:g1", "pass", {"empty": True, "gold_rows": 0, "cube_rows": 0})],
                _authored_verify_evidence(zero_row_checks=["v1:g1"]),
                None,
            ),
            (
                "PASS:generated_only",
                False,
                [("v3:total:m_qty.value", "pass", {})],
                _authored_verify_evidence(),
                True,
            ),
            (
                "PASS:structural_only",
                False,
                [("gold_lineage:deployed_relations", "pass", {})],
                _authored_verify_evidence(),
                True,
            ),
        ]
        for expected_basis, expected_indep, v_checks, v_ev, expected_agree in cases:
            with self.subTest(basis=expected_basis):
                self._populate_clean_pipeline(verify_checks=v_checks, verify_evidence=v_ev)
                res, summary, _ = self._run_report(epistemic=True)
                self.assertEqual(res.status, "pass")
                basis = summary["epistemic_audit"]["verdict_basis"]
                self.assertEqual(basis["basis"], expected_basis)
                self.assertIs(basis["has_independent_evidence"], expected_indep)
                self.assertIn(basis["basis"], epistemic_audit.VERDICT_BASES)
                self.assertIs(summary["epistemic_audit"]["discrepancy_triage"]["all_checked_agree"], expected_agree)

    def test_fail_not_run_and_error_bases_plus_tri_state_triage(self):
        # 1. Missing required stage -> NOT_RUN:missing_required, all_checked_agree is None.
        _write_stage(
            self.out,
            "build",
            [("closure:bom", "pass", {})],
            started="2026-12-06T10:00:00+0000",
            finished="2026-12-06T10:00:01+0000",
            inputs=self.fp,
        )
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "not_run")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["verdict_basis"]["basis"], "NOT_RUN:missing_required")
        self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])
        self.assertFalse(ep["wiring_completeness"]["complete"])

        # 2. Stale required stage -> NOT_RUN:stale, all_checked_agree is None,
        # and stale passing checks must NEVER count as current independent evidence.
        self._populate_clean_pipeline()
        _write_stage(
            self.out,
            "build",
            [("closure:bom", "pass", {})],
            started="2026-12-06T10:00:10+0000",
            finished="2026-12-06T10:00:11+0000",
            inputs=self.fp,
        )
        res, summary, markdown = self._run_report(epistemic=True)
        self.assertEqual(res.status, "not_run")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["verdict_basis"]["basis"], "NOT_RUN:stale")
        self.assertFalse(ep["verdict_basis"]["has_independent_evidence"])
        self.assertEqual(ep["verdict_basis"]["authored_non_empty_pass"], 0)
        self.assertEqual(ep["verdict_basis"]["recomputed_pass"], 0)
        self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])
        self.assertIn("independent evidence: `False`", markdown)

        # 3. Narrowed/incomplete verify (not_run check) -> NOT_RUN:incomplete, all_checked_agree is None.
        self._populate_clean_pipeline(
            verify_checks=[
                ("v1:g1", "pass", {"empty": False}),
                ("scope:v4", "not_run", {"reason": "excluded_by_only"}),
            ]
        )
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "not_run")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["verdict_basis"]["basis"], "NOT_RUN:incomplete")
        self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])

        # 4. Runtime error check (no fail) -> ERROR:runtime, all_checked_agree is None.
        self._populate_clean_pipeline(verify_checks=[("v1:g1", "error", {"reason": "timeout"})])
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "error")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["verdict_basis"]["basis"], "ERROR:runtime")
        self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])

        # 5. Failure bases by kind -> all_checked_agree is False.
        fail_cases = [
            ("FAIL:authored", [("v1:g1", "fail", {"mismatched_columns": 1})]),
            ("FAIL:recomputed", [("v3:closure_oracle:bom", "fail", {})]),
            ("FAIL:mutation", [("v4:closure_depth_shift:bom", "fail", {"detection": "none"})]),
            ("FAIL:generated", [("v3:total:m_qty.value", "fail", {})]),
            ("FAIL:structural", [("gold_lineage:deployed_relations", "fail", {})]),
        ]
        for expected_basis, checks in fail_cases:
            with self.subTest(expected_basis=expected_basis):
                self._populate_clean_pipeline(verify_checks=checks)
                res, summary, _ = self._run_report(epistemic=True)
                self.assertEqual(res.status, "fail")
                ep = summary["epistemic_audit"]
                self.assertEqual(ep["verdict_basis"]["basis"], expected_basis)
                self.assertIs(ep["discrepancy_triage"]["all_checked_agree"], False)

    def test_triage_distinguishes_explained_accepted_from_needs_confirmation(self):
        # Warning shape + declared_null_as_zero + report-mode cycle edges dropped -> explained_or_accepted,
        # while all_checked_agree stays True because no unconfirmed or failing items exist.
        self._populate_clean_pipeline(
            build_checks=[
                ("closure:bom", "pass", {}),
                ("shape:stock_nonnegative", "pass", {"severity": "warning", "violations": 2}),
            ],
            verify_checks=[
                ("v1:g1", "pass", {"empty": False, "declared_null_as_zero": 1}),
                ("v3:closure_oracle:bom", "pass", {"dropped_cycle_edges": 1}),
            ],
        )
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "pass")
        triage = summary["epistemic_audit"]["discrepancy_triage"]
        self.assertIs(triage["all_checked_agree"], True)
        self.assertEqual(triage["counts"]["explained_or_accepted"], 3)
        reasons = {item["reason"] for item in triage["explained_or_accepted"]}
        self.assertEqual(
            reasons,
            {"warning_shape_violations", "declared_zero_if_null", "cycle_edges_dropped_report_mode"},
        )

        # Generated-only V4 kill -> needs_confirmation, all_checked_agree becomes None.
        self._populate_clean_pipeline(
            verify_checks=[
                ("v1:g1", "pass", {"empty": False}),
                ("v4:closure_depth_shift:bom", "pass", {"killed_by": "v3:total:bom", "detection": "generated_only"}),
            ],
            verify_evidence=_authored_verify_evidence(
                mutation={
                    "operators_selected": len(kinds.MUTATION_OPERATORS),
                    "operators_not_selected": [],
                    "killed_authored": 0,
                    "killed_generated_only": 1,
                    "unattributed": 0,
                    "accepted": 0,
                    "survived": 0,
                    "not_judged": 0,
                    "equivalent": 0,
                    "not_applicable": 0,
                    "generated_only": ["v4:closure_depth_shift:bom"],
                }
            ),
        )
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "pass")
        triage = summary["epistemic_audit"]["discrepancy_triage"]
        self.assertIsNone(triage["all_checked_agree"])
        self.assertTrue(any(item["reason"] == "v4_generated_only" for item in triage["needs_confirmation"]))

    def test_malformed_verify_evidence_leaves_gold_unclassified_and_agreement_null(self):
        self._populate_clean_pipeline(
            verify_checks=[("v1:g1", "pass", {"empty": False})],
            verify_evidence={"schema_version": 1},
        )
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "pass")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["verdict_basis"]["basis"], "PASS:structural_only")
        self.assertFalse(ep["verdict_basis"]["has_independent_evidence"])
        self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])
        self.assertTrue(
            any(
                item["reason"] == "unclassified_evidence_kind"
                for item in ep["discrepancy_triage"]["needs_confirmation"]
            )
        )

    def test_forged_v4_detection_evidence_is_rejected_by_epistemic_audit(self):
        # Forged verify/result.json: claims detection="authored" for a v3 generated killer,
        # with schema-valid evidence asserting killed_authored=1. evidence._split_follows rejects it;
        # epistemic_audit must match and refuse to credit authored evidence or agree=True.
        self._populate_clean_pipeline(
            verify_checks=[
                ("v1:g1", "pass", {"empty": False}),
                ("v4:closure_depth_shift:bom", "pass", {"killed_by": "v3:total:bom", "detection": "authored"}),
            ],
            verify_evidence=_authored_verify_evidence(
                mutation={
                    "operators_selected": len(kinds.MUTATION_OPERATORS),
                    "operators_not_selected": [],
                    "killed_authored": 1,
                    "killed_generated_only": 0,
                    "unattributed": 0,
                    "accepted": 0,
                    "survived": 0,
                    "not_judged": 0,
                    "equivalent": 0,
                    "not_applicable": 0,
                    "generated_only": [],
                }
            ),
        )
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "pass")
        self.assertFalse(summary["evidence"]["observation_recorded"])
        ep = summary["epistemic_audit"]
        self.assertFalse(ep["verdict_basis"]["has_independent_evidence"])
        self.assertEqual(ep["verdict_basis"]["authored_non_empty_pass"], 0)
        self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])
        reasons = {item["reason"] for item in ep["discrepancy_triage"]["needs_confirmation"]}
        self.assertIn("unclassified_evidence_kind", reasons)
        self.assertIn("v4_detection_mismatch", reasons)

    def test_empty_stage_checks_and_worse_top_level_stage_status_never_agree_true(self):
        # Case A: build with checks=[] -> report is not_run (exit 1); all_checked_agree must be None.
        self._populate_clean_pipeline(build_checks=[])
        res, summary, _ = self._run_report(epistemic=True)
        self.assertEqual(res.status, "not_run")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["verdict_basis"]["basis"], "NOT_RUN:incomplete")
        self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])
        self.assertTrue(
            any(
                item["check_id"] == "stage:build" and item["reason"] == "stage_not_run"
                for item in ep["discrepancy_triage"]["needs_confirmation"]
            )
        )

        # Case B: verify records top-level status='fail' despite passing checks -> all_checked_agree must be False.
        self._populate_clean_pipeline()
        verify_path = self.out / "verify" / "result.json"
        doc = json.loads(verify_path.read_text(encoding="utf-8"))
        doc["status"] = "fail"
        verify_path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        res2, summary2, _ = self._run_report(epistemic=True)
        self.assertEqual(res2.status, "fail")
        ep2 = summary2["epistemic_audit"]
        self.assertEqual(ep2["verdict_basis"]["basis"], "FAIL:structural")
        self.assertIs(ep2["discrepancy_triage"]["all_checked_agree"], False)
        self.assertTrue(
            any(
                item["check_id"] == "stage:verify" and item["status"] == "fail"
                for item in ep2["discrepancy_triage"]["unexplained_mismatch"]
            )
        )

        # Case C: verify records top-level status='error' despite passing checks -> all_checked_agree must be None.
        doc["status"] = "error"
        verify_path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        res3, summary3, _ = self._run_report(epistemic=True)
        self.assertEqual(res3.status, "error")
        ep3 = summary3["epistemic_audit"]
        self.assertEqual(ep3["verdict_basis"]["basis"], "ERROR:runtime")
        self.assertIsNone(ep3["discrepancy_triage"]["all_checked_agree"])
        self.assertTrue(
            any(
                item["check_id"] == "stage:verify" and item["reason"] == "stage_status_error"
                for item in ep3["discrepancy_triage"]["needs_confirmation"]
            )
        )

    def test_combining_epistemic_audit_with_permitted_assumptions_fail(self):
        self._populate_clean_pipeline()
        res, summary, _ = self._run_report(epistemic=True, permitted="none")
        self.assertEqual(res.status, "fail")
        ep = summary["epistemic_audit"]
        self.assertEqual(ep["verdict_basis"]["basis"], "FAIL:structural")
        self.assertIs(ep["discrepancy_triage"]["all_checked_agree"], False)
        self.assertTrue(
            any(item["check_id"] == "assumptions:permitted" for item in ep["discrepancy_triage"]["unexplained_mismatch"])
        )


if __name__ == "__main__":
    unittest.main()
