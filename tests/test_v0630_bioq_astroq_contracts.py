"""v0.63.0 Track 3 tests: unabsorbed BioQ & AstroQ offline epistemic contracts and
the 7-state `policy_locked` layer vocabulary.

Pure Python, zero database/network/external tools, never skipped.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import disagreement
from semantic_crosscheck.result import EXIT_CONFIG


class ExtendedLayerVocabularyTest(unittest.TestCase):
    def test_six_state_vocabulary_unchanged_and_policy_locked_blocks_absence_proof(self):
        self.assertEqual(
            set(disagreement.LAYER_STATUSES),
            {"hit", "miss", "not_applicable", "unavailable", "timeout", "error"},
        )
        self.assertEqual(len(disagreement.EXTENDED_LAYER_STATUSES), 7)
        self.assertIn("policy_locked", disagreement.EXTENDED_LAYER_STATUSES)
        self.assertEqual(disagreement.normalize_layer_status_extended("policy_locked"), "policy_locked")
        self.assertEqual(disagreement.normalize_layer_status_extended("unknown_x"), "unavailable")

        locked = disagreement.layer_employment_extended({
            "layers": {"SECRET_OPEN": "miss", "SECRET_EMBARGOED": {"status": "policy_locked"}},
        })
        self.assertEqual(locked["counts"]["policy_locked"], 1)
        self.assertFalse(locked["absence_proven"])
        self.assertIn("layers_policy_locked", locked["caveats"])
        self.assertNotIn("SECRET_", json.dumps(locked))

        clean = disagreement.layer_employment_extended({
            "layers": {"a": "miss", "b": "not_applicable", "c": "miss"},
        })
        self.assertTrue(clean["absence_proven"])


class BioQContractsTest(unittest.TestCase):
    def test_two_stage_engine_merge_audit(self):
        ok = disagreement.two_stage_engine_merge_audit({
            "stages": {"primary": "ok", "secondary": "ok"},
            "items": [{"found_by": "both"}, {"found_by": "primary"}],
        })
        self.assertEqual(ok["status"], "verified")
        self.assertTrue(ok["passed"])

        # Regime shift disclosed -> passes with regime_shift status & caveat
        shift_ok = disagreement.two_stage_engine_merge_audit({
            "stages": {"primary": "ok", "secondary": "ok"},
            "regime": "primary_no_hit",
            "items": [{"found_by": "secondary"}],
        })
        self.assertEqual(shift_ok["status"], "regime_shift")
        self.assertTrue(shift_ok["passed"])
        self.assertIn("primary_no_hit_secondary_leads_only", shift_ok["caveats"])

        # Undisclosed regime shift -> fails
        shift_bad = disagreement.two_stage_engine_merge_audit({
            "stages": {"primary": "ok", "secondary": "ok"},
            "items": [{"found_by": "secondary"}],
        })
        self.assertEqual(shift_bad["status"], "undisclosed_regime_shift")
        self.assertFalse(shift_bad["passed"])

        # Synthetic blended score forbidden
        blended = disagreement.two_stage_engine_merge_audit({
            "stages": {"primary": "ok", "secondary": "ok"},
            "items": [{"found_by": "both", "blended_score": True}],
        })
        self.assertEqual(blended["status"], "blended_score_violation")

        # Fail-closed atomicity: partial items returned when secondary errored -> violation
        leak = disagreement.two_stage_engine_merge_audit({
            "stages": {"primary": "ok", "secondary": "timeout"},
            "items": [{"found_by": "primary"}],
        })
        self.assertEqual(leak["status"], "fail_closed_violation")
        self.assertIn("partial_single_stage_leak", leak["caveats"])

        # Properly fail-closed empty output on stage failure
        fc_empty = disagreement.two_stage_engine_merge_audit({
            "stages": {"primary": "ok", "secondary": "error"},
            "items": [],
        })
        self.assertEqual(fc_empty["status"], "stage_unavailable")

    def test_hierarchy_rollup_audit_and_dag_anti_subtraction(self):
        ok = disagreement.hierarchy_rollup_audit({
            "is_dag": True,
            "subtraction_used": False,
            "nodes": [
                {"rollup_count": 10, "exact_count": 2, "child_rollup_sum": 12},
                {"rollup_count": 6, "exact_count": 6, "child_rollup_sum": 0},
            ],
        })
        self.assertEqual(ok["status"], "verified")
        self.assertEqual(ok["overlap_nodes"], 1)
        self.assertIn("multi_parent_overlap_detected", ok["caveats"])

        bad_sub = disagreement.hierarchy_rollup_audit({
            "is_dag": True,
            "subtraction_used": True,
            "nodes": [{"rollup_count": 10, "exact_count": 2}],
        })
        self.assertEqual(bad_sub["status"], "invalid_dag_subtraction")
        self.assertIn("dag_overlap_subtraction_forbidden", bad_sub["caveats"])

        bad_mono = disagreement.hierarchy_rollup_audit({
            "nodes": [{"rollup_count": 3, "exact_count": 5}],
        })
        self.assertEqual(bad_mono["status"], "monotonicity_violation")

        bad_exact = disagreement.hierarchy_rollup_audit({
            "nodes": [{"rollup_count": 10}],
        })
        self.assertEqual(bad_exact["status"], "missing_exact_separation")

    def test_split_half_replication_and_applicability_3vl(self):
        rep_ok = disagreement.split_half_replication_audit({
            "disjoint_halves": True, "shared_units": 0,
            "half_a_n": 20, "half_b_n": 20, "agreement": 0.85,
            "min_agreement": 0.7, "non_independent_disclosed": True,
        })
        self.assertEqual(rep_ok["status"], "replicated")
        self.assertEqual(rep_ok["tolerance_basis"], "threshold")

        self.assertEqual(
            disagreement.split_half_replication_audit({
                "disjoint_halves": True, "shared_units": 2,
                "half_a_n": 20, "half_b_n": 20, "agreement": 0.9,
                "non_independent_disclosed": True,
            })["status"],
            "non_disjoint_violation",
        )
        self.assertEqual(
            disagreement.split_half_replication_audit({
                "disjoint_halves": True, "half_a_n": 20, "half_b_n": 20,
                "agreement": 0.9, "non_independent_disclosed": False,
            })["status"],
            "non_independence_undisclosed",
        )
        self.assertEqual(
            disagreement.split_half_replication_audit({
                "disjoint_halves": True, "half_a_n": 2, "half_b_n": 20,
                "agreement": 0.9, "non_independent_disclosed": True,
            })["status"],
            "underpowered",
        )

        # Applicability / 3VL / NR / lower_bound / ga-vs-evalue
        app_ok = disagreement.applicability_3vl_audit({
            "derived_booleans": [{"value": "unknown"}, {"value": "true"}],
            "sentinels": [{"status": "NR"}, {"status": "reported"}],
            "domain_checks": [{"in_domain": False, "verdict": "abstain"}, {"in_domain": True, "verdict": "pass"}],
            "truncated": True,
            "coverage": "lower_bound",
            "call_tiers": [{"mode": "ga"}, {"mode": "evalue"}],
        })
        self.assertEqual(app_ok["status"], "partial_lower_bound")
        self.assertTrue(app_ok["passed"])

        app_bad = disagreement.applicability_3vl_audit({
            "derived_booleans": [{"value": "false", "coerced_unknown_to_false": True}],
            "sentinels": [{"status": "null", "nr_collapsed_to_null": True}],
            "domain_checks": [{"in_domain": False, "verdict": "pass"}],
            "truncated": True,
            "coverage": "complete",
            "call_tiers": [{"mode": "ga", "conflated": True}],
        })
        self.assertEqual(app_bad["status"], "violation")
        self.assertEqual(app_bad["violation_count"], 5)


class AstroQContractsAndCliTest(unittest.TestCase):
    def test_reference_calibration_and_build_flip_manifest_audits(self):
        cal_ok = disagreement.reference_calibration_audit({
            "reference_present": True,
            "bias_disclosed": True,
            "residuals": [{"forward": 1.0, "inverse": 1.02, "tolerance": 0.05}],
        })
        self.assertEqual(cal_ok["status"], "calibrated")
        self.assertEqual(cal_ok["max_abs_bias"], 0.02)
        self.assertEqual(cal_ok["tolerance_basis"], "threshold")

        self.assertEqual(
            disagreement.reference_calibration_audit({
                "reference_present": False, "bias_disclosed": False, "residuals": [],
            })["status"],
            "missing_reference",
        )
        self.assertEqual(
            disagreement.reference_calibration_audit({
                "reference_present": True, "bias_disclosed": False,
                "residuals": [{"forward": 1.0, "inverse": 1.02, "tolerance": 0.05}],
            })["status"],
            "undisclosed_bias",
        )
        self.assertEqual(
            disagreement.reference_calibration_audit({
                "reference_present": True, "bias_disclosed": True,
                "residuals": [{"forward": 1.0, "inverse": 1.2, "tolerance": 0.05}],
            })["status"],
            "bias_exceeds_tolerance",
        )

        # Build-flip manifest & redistribution & upcoming deprecations
        good_sha = "a" * 64
        flip_ok = disagreement.build_flip_manifest_audit({
            "flip_basis": {
                "chunk_counts_match": True,
                "chunk_ranges_tile_sky": True,
                "sentinel_invariants_ok": True,
            },
            "manifest": {"bytes": 4096, "sha256": good_sha, "count": 100, "format": "parquet"},
            "redistribution_status": "open",
            "behind_upstream": False,
            "upcoming_deprecations": [
                {"in_engine": True, "has_replacement": True, "has_sunset_date": True},
            ],
        })
        self.assertEqual(flip_ok["status"], "verified")
        self.assertNotIn(good_sha, json.dumps(flip_ok))

        self.assertEqual(
            disagreement.build_flip_manifest_audit({
                "flip_basis": {"chunk_counts_match": False, "chunk_ranges_tile_sky": True, "sentinel_invariants_ok": True},
                "redistribution_status": "open",
            })["status"],
            "flip_incomplete",
        )
        self.assertEqual(
            disagreement.build_flip_manifest_audit({
                "flip_basis": {"chunk_counts_match": True, "chunk_ranges_tile_sky": True, "sentinel_invariants_ok": True},
                "redistribution_status": "unconfirmed",
            })["status"],
            "redistribution_unconfirmed",
        )
        self.assertEqual(
            disagreement.build_flip_manifest_audit({
                "flip_basis": {"chunk_counts_match": True, "chunk_ranges_tile_sky": True, "sentinel_invariants_ok": True},
                "redistribution_status": "open",
                "upcoming_deprecations": [{"in_engine": True, "has_replacement": False, "has_sunset_date": False}],
            })["status"],
            "deprecation_unmapped",
        )

    def test_cli_self_audit_epistemic_contracts_bundle_and_alias_protection(self):
        bundle = {
            "version": 1,
            "two_stage_merge": {
                "stages": {"primary": "ok", "secondary": "ok"},
                "items": [{"found_by": "both"}],
            },
            "hierarchy_rollup": {
                "is_dag": False,
                "subtraction_used": False,
                "nodes": [{"rollup_count": 5, "exact_count": 2}],
            },
            "split_half": {
                "disjoint_halves": True, "half_a_n": 10, "half_b_n": 10,
                "agreement": 0.9, "non_independent_disclosed": True,
            },
            "applicability_3vl": {
                "derived_booleans": [{"value": "unknown"}],
                "sentinels": [{"status": "NR"}],
            },
            "reference_calibration": {
                "reference_present": True, "bias_disclosed": True,
                "residuals": [{"forward": 1.0, "inverse": 1.0, "tolerance": 0.0}],
            },
            "build_flip_manifest": {
                "flip_basis": {
                    "chunk_counts_match": True,
                    "chunk_ranges_tile_sky": True,
                    "sentinel_invariants_ok": True,
                },
                "redistribution_status": "open",
            },
            "extended_layers": {"layers": {"a": "miss", "b": "hit"}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle_p = root / "contracts.json"
            bundle_p.write_text(json.dumps(bundle), encoding="utf-8")
            out_dir = root / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sxc.main(["self-audit", "--epistemic-contracts", str(bundle_p), "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc, 0)
            doc = json.loads((out_dir / "self_audit" / "result.json").read_text(encoding="utf-8"))
            chk = next(c for c in doc["checks"] if c["id"] == "self_audit:epistemic_contracts")
            self.assertEqual(chk["status"], "pass")
            self.assertEqual(chk["detail"]["contracts_evaluated"], 7)

            # Policy-locked layer turns bundle verdict to not_run (exit 1)
            bundle["extended_layers"] = {"layers": {"a": "miss", "b": "policy_locked"}}
            bundle_locked = root / "contracts_locked.json"
            bundle_locked.write_text(json.dumps(bundle), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc_lock = sxc.main([
                    "self-audit", "--epistemic-contracts", str(bundle_locked),
                    "--out", str(root / "out_lock"), "--quiet",
                ])
            self.assertEqual(rc_lock, 1)
            doc_lock = json.loads((root / "out_lock" / "self_audit" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(doc_lock["checks"][0]["status"], "not_run")

            # Alias refusal
            alias = out_dir / "self_audit" / "result.json"
            with contextlib.redirect_stderr(io.StringIO()):
                rc_alias = sxc.main(["self-audit", "--epistemic-contracts", str(alias), "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc_alias, EXIT_CONFIG)


if __name__ == "__main__":
    unittest.main()
