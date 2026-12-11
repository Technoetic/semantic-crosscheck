"""Unit tests for v0.49.0 correlated tension, Mondrian conformal, readiness, null control,
supersession cycles, serving freshness, and ordered-window scope diagnostics.
"""

from __future__ import annotations

import ast
import json
import unittest

import pgfixture
from semantic_crosscheck import disagreement, evidence, population_scope


class GeneratorBoundaryTest(unittest.TestCase):
    def test_disagreement_and_population_scope_import_no_generator_modules(self):
        scripts_dir = (
            pgfixture.ROOT
            / "skills"
            / "semantic-crosscheck"
            / "scripts"
            / "semantic_crosscheck"
        )
        for mod_name in ("disagreement.py", "population_scope.py"):
            tree = ast.parse((scripts_dir / mod_name).read_text(encoding="utf-8"))
            imported: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imported.add(node.module.split(".")[0])
                    imported.update(alias.name for alias in node.names)
            self.assertEqual(imported & set(evidence.GENERATOR_MODULES), set(), mod_name)


class CorrelatedThreeCorneredHatTest(unittest.TestCase):
    def test_reduces_identically_to_weighted_when_uncorrelated(self):
        values = {"a": 10.0, "b": 10.0, "c": 13.0}
        sigmas = {"a": 0.1, "b": 0.1, "c": 0.1}
        weighted = disagreement.three_cornered_hat_weighted(values, sigmas)
        corr = disagreement.three_cornered_hat_correlated(values, sigmas)
        self.assertEqual(corr["error_kind"], weighted["error_kind"])
        self.assertEqual(corr["isolated_sources"], weighted["isolated_sources"])
        self.assertEqual(corr["max_z_excluded"], weighted["max_z_excluded"])
        self.assertFalse(corr["correlated"])

    def test_positive_correlation_prevents_false_unambiguous_tension(self):
        # Uncorrelated z_c = 0.38 / sqrt(0.01 + 0.005) = 3.1027 > 3.0 -> unambiguous.
        # With rho(a, b) = 0.9, Var(mu_ab) = 0.0095 -> z_c = 0.38 / sqrt(0.0195) = 2.7213 <= 3.0 -> unresolved.
        values = {"a": 10.0, "b": 10.0, "c": 10.38}
        sigmas = {"a": 0.1, "b": 0.1, "c": 0.1}
        uncorr = disagreement.three_cornered_hat_weighted(values, sigmas)
        self.assertEqual(uncorr["error_kind"], "unambiguous")

        corr = disagreement.three_cornered_hat_correlated(
            values, sigmas, correlations={("a", "b"): 0.9}
        )
        self.assertEqual(corr["error_kind"], "unresolved")
        self.assertEqual(corr["isolated_sources"], 0)
        self.assertTrue(corr["correlated"])

    def test_shared_cohort_collapsing_prevents_false_three_witness_triangulation(self):
        # Three raw sources, but a & b share cohort_shared -> only 2 independent cohorts!
        res = disagreement.three_cornered_hat_correlated(
            {"a": 10.0, "b": 10.0, "c": 20.0},
            {"a": 0.1, "b": 0.1, "c": 0.1},
            cohorts={"a": "secret_cohort_alpha", "b": "secret_cohort_alpha", "c": "secret_cohort_beta"},
        )
        self.assertEqual(res["error_kind"], "unresolved")
        self.assertEqual(res["reason"], "too_few_independent_cohorts")
        self.assertEqual(res["raw_sources"], 3)
        self.assertEqual(res["effective_sources"], 2)
        self.assertEqual(res["collapsed_cohorts"], 1)
        self.assertIn("shared_cohort_collapsed", res["caveats"])
        payload = json.dumps(res)
        self.assertNotIn("secret_cohort_alpha", payload)
        self.assertNotIn("secret_cohort_beta", payload)

    def test_four_sources_with_one_shared_cohort_collapses_to_three_non_shrinking(self):
        # a1 & a2 share a cohort (value 10.0, sigma 0.1 -> collapsed sigma 0.1, NOT 0.0707)
        res = disagreement.three_cornered_hat_correlated(
            {"a1": 10.0, "a2": 10.0, "b": 10.0, "c": 12.0},
            {"a1": 0.1, "a2": 0.1, "b": 0.1, "c": 0.1},
            cohorts={"a1": "c1", "a2": "c1", "b": "c2", "c": "c3"},
        )
        self.assertEqual(res["error_kind"], "unambiguous")
        self.assertEqual(res["raw_sources"], 4)
        self.assertEqual(res["effective_sources"], 3)
        self.assertEqual(res["collapsed_cohorts"], 1)
        self.assertIn("shared_cohort_collapsed", res["caveats"])

    def test_self_estimate_and_measured_uncertainties_refuse_mixing(self):
        mixed = disagreement.three_cornered_hat_correlated(
            {"a": 10.0, "b": 10.0, "c": 15.0},
            {"a": 0.1, "b": 0.1, "c": 0.1},
            uncertainty_origins={"a": "measured", "b": "measured", "c": "self_estimate"},
        )
        self.assertEqual(mixed["error_kind"], "undetermined")
        self.assertEqual(mixed["reason"], "incompatible_uncertainty_origins")
        self.assertIn("mixed_self_estimate_and_measured", mixed["caveats"])

        all_self = disagreement.three_cornered_hat_correlated(
            {"a": 10.0, "b": 10.0, "c": 15.0},
            {"a": 0.1, "b": 0.1, "c": 0.1},
            uncertainty_origins={"a": "self_estimate", "b": "self_estimate", "c": "self_estimate"},
        )
        self.assertEqual(all_self["error_kind"], "unambiguous")
        self.assertIn("self_estimate_only", all_self["caveats"])

    def test_invalid_or_non_pd_correlation_matrix_fails_closed(self):
        values = {"a": 10.0, "b": 10.0, "c": 10.0}
        sigmas = {"a": 0.1, "b": 0.1, "c": 0.1}
        # Non-PD: rho(a,b)=0.9, rho(b,c)=0.9, rho(a,c)=-0.9 -> det < 0
        bad_pd = {("a", "b"): 0.9, ("b", "c"): 0.9, ("a", "c"): -0.9}
        res = disagreement.three_cornered_hat_correlated(values, sigmas, correlations=bad_pd)
        self.assertEqual(res["error_kind"], "undetermined")
        self.assertEqual(res["reason"], "invalid_correlation_matrix")

        # Asymmetric nested dict
        asym = {"a": {"b": 0.5}, "b": {"a": 0.2}}
        res_asym = disagreement.three_cornered_hat_correlated(values, sigmas, correlations=asym)
        self.assertEqual(res_asym["reason"], "invalid_correlation_matrix")

        # Correlation |rho| >= 1
        res_one = disagreement.three_cornered_hat_correlated(
            values, sigmas, correlations={("a", "b"): 1.0}
        )
        self.assertEqual(res_one["reason"], "invalid_correlation_matrix")


class MondrianConformalTest(unittest.TestCase):
    def test_calibrated_and_shortfall_strata_without_leaking_names(self):
        cal = {
            "secret_stratum_a": [float(i) for i in range(1, 21)],  # n=20, alpha=0.1 -> rank=ceil(18.9)=19 -> q=19.0
            "secret_stratum_b": [0.1 * i for i in range(1, 21)],  # q=1.9
        }
        good_test = {
            "secret_stratum_a": [1.0, 5.0, 10.0, 18.0, 19.0, 2.0, 3.0, 4.0, 6.0, 25.0],  # 9/10 covered
            "secret_stratum_b": [0.2, 0.5, 1.0, 1.5, 1.8, 0.3, 0.4, 0.6, 0.7, 0.8],       # 10/10 covered
        }
        res = disagreement.mondrian_conformal_check(cal, good_test, alpha=0.1, min_per_stratum=10)
        self.assertEqual(res["status"], "calibrated")
        self.assertEqual(res["strata_evaluated"], 2)
        self.assertEqual(res["covered_test"], 19)
        self.assertEqual(res["exceeded_test"], 1)
        self.assertEqual(res["empirical_coverage"], 0.95)
        payload = json.dumps(res)
        self.assertNotIn("secret_stratum_a", payload)
        self.assertNotIn("secret_stratum_b", payload)

        bad_test = {
            "secret_stratum_a": [30.0, 40.0, 50.0, 60.0],
            "secret_stratum_b": [5.0, 6.0, 7.0, 8.0],
        }
        short = disagreement.mondrian_conformal_check(cal, bad_test, alpha=0.1, min_per_stratum=10)
        self.assertEqual(short["status"], "coverage_shortfall")
        self.assertEqual(short["empirical_coverage"], 0.0)
        self.assertIn("coverage_below_nominal", short["caveats"])

    def test_underpowered_stratum_when_rank_exceeds_n_is_not_vacuously_calibrated(self):
        # n=10 with alpha=0.05 -> ceil(11 * 0.95) = 11 > 10 -> underpowered!
        res = disagreement.mondrian_conformal_check(
            [1.0] * 10, [1.0, 2.0], alpha=0.05, min_per_stratum=5
        )
        self.assertEqual(res["status"], "underpowered")
        self.assertEqual(res["strata_underpowered"], 1)
        self.assertEqual(res["strata_evaluated"], 0)
        self.assertIn("strata_underpowered", res["caveats"])

    def test_negative_or_invalid_residuals_fail_closed(self):
        res = disagreement.mondrian_conformal_check([0.1, -0.5, 0.2], [0.1], alpha=0.1, min_per_stratum=1)
        self.assertEqual(res["status"], "undetermined")
        self.assertEqual(res["reason"], "invalid_residual_values")
        bad_alpha = disagreement.mondrian_conformal_check([1.0], [1.0], alpha=1.5)
        self.assertEqual(bad_alpha["status"], "undetermined")


class ReadinessNullSupersessionFreshnessScopeTest(unittest.TestCase):
    def test_claim_readiness_separates_claim_allowed_from_descriptive(self):
        emp_ok = disagreement.layer_employment({"layers": {"sql": "miss", "shacl": "miss"}})
        triage_ok = disagreement.disagreement_triage(
            {"items": ["explained_or_accepted"], "checks": [{"status": "no_item"}]}
        )
        ready = disagreement.claim_readiness(
            {
                "layer_employment": emp_ok,
                "triage": triage_ok,
                "population_comparable": True,
                "ordered_window_truncated": False,
                "null_control_passed": True,
                "serving_current": True,
                "has_supersession_cycle": False,
            }
        )
        self.assertEqual(ready["verdict"], "claim_ready")
        self.assertTrue(ready["claim_allowed"])
        self.assertTrue(ready["descriptive_claim_allowed"])
        self.assertEqual(ready["blocking_reasons"], [])

        desc_only = disagreement.claim_readiness(
            {
                "layer_employment": emp_ok,
                "population_comparable": False,
                "ordered_window_truncated": True,
                "serving_current": False,
            }
        )
        self.assertEqual(desc_only["verdict"], "descriptive_only")
        self.assertFalse(desc_only["claim_allowed"])
        self.assertTrue(desc_only["descriptive_claim_allowed"])
        self.assertIn("population_not_comparable", desc_only["blocking_reasons"])
        self.assertIn("ordered_window_truncated", desc_only["blocking_reasons"])
        self.assertIn("serving_behind_build", desc_only["blocking_reasons"])

        empty = disagreement.claim_readiness({})
        self.assertEqual(empty["verdict"], "blocked")
        self.assertFalse(empty["descriptive_claim_allowed"])

    def test_null_control_summary_exact_smoothing_and_underpowered_guard(self):
        # 99 null rates all below observed -> p = (1 + 0) / 100 = 0.01 <= 0.05
        sig = disagreement.null_control_summary(0.95, [0.1] * 99, alpha=0.05)
        self.assertEqual(sig["status"], "signal_above_null")
        self.assertTrue(sig["above_null"])
        self.assertEqual(sig["empirical_p"], 0.01)

        # Observed inside null bulk
        flat = disagreement.null_control_summary(0.1, [0.5] * 99, alpha=0.05)
        self.assertEqual(flat["status"], "indistinguishable_from_null")
        self.assertFalse(flat["above_null"])
        self.assertEqual(flat["empirical_p"], 1.0)

        # Too few permutations: N=9 -> min p = 0.1 > 0.05 -> underpowered
        low_n = disagreement.null_control_summary(0.99, [0.1] * 9, alpha=0.05)
        self.assertEqual(low_n["status"], "underpowered")
        self.assertIsNone(low_n["above_null"])
        self.assertIn("too_few_permutations_for_alpha", low_n["caveats"])

    def test_supersession_audit_detects_cycles_hops_and_unmapped_without_echoing_ids(self):
        acyclic = disagreement.supersession_audit(
            {"secret_old_1": "secret_mid", "secret_mid": "secret_live", "secret_live": None}
        )
        self.assertEqual(acyclic["status"], "acyclic")
        self.assertFalse(acyclic["has_cycle"])
        self.assertEqual(acyclic["max_hops"], 2)
        self.assertEqual(acyclic["unmapped_targets"], 0)
        self.assertNotIn("secret_old_1", json.dumps(acyclic))

        cyclic = disagreement.supersession_audit(
            {
                "id_a": "id_b",
                "id_b": "id_a",
                "id_self": "id_self",
                "id_ext": "unknown_terminal_id",
            }
        )
        self.assertEqual(cyclic["status"], "cycle_detected")
        self.assertTrue(cyclic["has_cycle"])
        self.assertEqual(cyclic["cycles_detected"], 2)
        self.assertEqual(cyclic["self_loops"], 1)
        self.assertEqual(cyclic["cycle_nodes"], 3)
        self.assertEqual(cyclic["unmapped_targets"], 1)
        self.assertIn("unmapped_targets_live_or_never_issued", cyclic["caveats"])
        payload = json.dumps(cyclic)
        self.assertNotIn("unknown_terminal_id", payload)
        self.assertNotIn("id_a", payload)

    def test_serving_freshness_audit_checks_guards_and_drift_without_echoing_tokens(self):
        good = disagreement.serving_freshness_audit(
            {
                "build_generation": "gen_secret_20261211_a",
                "serving_generation": "gen_secret_20261211_a",
                "age_seconds": 300,
                "max_age_seconds": 3600,
                "guard_checks": [{"name": "canary_guard_1", "status": "pass"}, {"status": "pass"}],
            }
        )
        self.assertEqual(good["status"], "current_and_guarded")
        self.assertTrue(good["serving_current"])
        self.assertFalse(good["stale"])
        self.assertTrue(good["flip_safe"])
        payload = json.dumps(good)
        self.assertNotIn("gen_secret_20261211_a", payload)
        self.assertNotIn("canary_guard_1", payload)

        behind = disagreement.serving_freshness_audit(
            {
                "build_generation": "gen_2",
                "serving_generation": "gen_1",
                "guard_checks": [{"status": "pass"}],
            }
        )
        self.assertEqual(behind["status"], "serving_behind_build")
        self.assertFalse(behind["serving_current"])
        self.assertTrue(behind["flip_safe"])

        failed_guard = disagreement.serving_freshness_audit(
            {
                "build_generation": "gen_2",
                "serving_generation": "gen_2",
                "guard_checks": [{"status": "pass"}, {"status": "fail"}],
            }
        )
        self.assertEqual(failed_guard["status"], "guard_failed")
        self.assertFalse(failed_guard["flip_safe"])

    def test_ordered_window_scope_blocks_extrema_and_inference_on_truncated_windows(self):
        trunc = population_scope.ordered_window_scope(
            {
                "scope_kind": "ordered_window",
                "returned_rows": 100,
                "total_rows": 5000,
                "limit": 100,
                "ordered_by_declared": True,
            }
        )
        self.assertTrue(trunc["truncated"])
        self.assertFalse(trunc["extrema_valid"])
        self.assertFalse(trunc["population_inference_valid"])
        self.assertIn("ordered_window_truncated", trunc["caveats"])
        self.assertIn("extrema_and_tail_unreliable", trunc["caveats"])

        full = population_scope.ordered_window_scope(
            {"scope_kind": "full", "returned_rows": 500, "total_rows": 500}
        )
        self.assertFalse(full["truncated"])
        self.assertTrue(full["extrema_valid"])
        self.assertTrue(full["population_inference_valid"])

        sample = population_scope.ordered_window_scope(
            {"scope_kind": "uniform_sample", "returned_rows": 200, "total_rows": 5000}
        )
        self.assertTrue(sample["truncated"])
        self.assertFalse(sample["extrema_valid"])
        self.assertTrue(sample["population_inference_valid"])

    def test_audit_regressions_scale_invariance_lollipop_determinism_conformal_and_fail_closed(self):
        # B-2: lollipop paths entering a cycle must be insertion-order independent and report 0 finite hops
        fwd = disagreement.supersession_audit({"a": "b", "b": "c", "c": "d", "d": "c"})
        rev = disagreement.supersession_audit({"b": "c", "a": "b", "c": "d", "d": "c"})
        self_lol_fwd = disagreement.supersession_audit({"a": "b", "b": "c", "c": "d", "d": "e", "e": "e"})
        self_lol_rev = disagreement.supersession_audit({"d": "e", "c": "d", "b": "c", "a": "b", "e": "e"})
        self.assertEqual(fwd["max_hops"], 0)
        self.assertEqual(rev["max_hops"], 0)
        self.assertEqual(self_lol_fwd["max_hops"], 0)
        self.assertEqual(self_lol_rev["max_hops"], 0)

        # B-3: scale-invariant Cholesky matches weighted reduction at sigma = 1e-6 and correlated rho=0.995
        vals_small = {"a": 1e-5, "b": 1e-5, "c": 2e-5}
        sigs_small = {"a": 1e-6, "b": 1e-6, "c": 1e-6}
        w_small = disagreement.three_cornered_hat_weighted(vals_small, sigs_small)
        c_small = disagreement.three_cornered_hat_correlated(vals_small, sigs_small)
        self.assertEqual(c_small["error_kind"], w_small["error_kind"])
        self.assertEqual(c_small["max_z_excluded"], w_small["max_z_excluded"])
        self.assertFalse(c_small["correlated"])
        c_high_rho = disagreement.three_cornered_hat_correlated(
            {"a": 1e-4, "b": 1e-4, "c": 2e-4},
            {"a": 1e-5, "b": 1e-5, "c": 1e-5},
            correlations={("a", "b"): 0.995},
        )
        self.assertEqual(c_high_rho["error_kind"], "unambiguous")

        # M-1: claim_readiness fails closed on unknown/malformed inputs without raising TypeError
        for bad in (
            {"foo": "bar"},
            {"layer_employment": None},
            {"layer_employment": {"counts": {"unavailable": "bad"}, "applicable": 1}},
            {"population_comparable": "false"},
            {"ordered_window_truncated": None},
            {"has_supersession_cycle": None},
        ):
            r = disagreement.claim_readiness(bad)
            self.assertFalse(r["claim_allowed"], repr(bad))

        # M-2: exact nominal 1/3 coverage is calibrated (no rounding false shortfall) and alpha=0.7 has no ceil drift
        cal_10 = [float(i) for i in range(1, 10)]  # n=9, alpha=0.7 -> (9+1)*0.3 = 3 exactly -> q=3.0
        res_07 = disagreement.mondrian_conformal_check(cal_10, [3.0, 4.0, 5.0], alpha=0.7, min_per_stratum=5)
        self.assertEqual(res_07["status"], "calibrated")
        self.assertEqual(res_07["covered_test"], 1)  # 3.0 <= 3.0 only; drift rank=4 would have covered 4.0 too
        res_third = disagreement.mondrian_conformal_check(
            [float(i) for i in range(1, 21)], [1.0, 99.0, 99.0], alpha=1.0 - (1.0 / 3.0), min_per_stratum=5
        )
        self.assertEqual(res_third["status"], "calibrated")

        # m-1: min_sources=2, conflicting tuple/nested correlations, extreme cohort sigma
        two_src = disagreement.three_cornered_hat_correlated(
            {"a": 1.0, "b": 2.0}, {"a": 0.1, "b": 0.1}, min_sources=2
        )
        self.assertEqual(two_src["reason"], "too_few_sources")
        conflict = disagreement.three_cornered_hat_correlated(
            {"a": 1.0, "b": 1.0, "c": 1.0},
            {"a": 0.1, "b": 0.1, "c": 0.1},
            correlations={("a", "b"): 0.9, "a": {"b": 0.1}},
        )
        self.assertEqual(conflict["reason"], "invalid_correlation_matrix")
        tiny_cohort = disagreement.three_cornered_hat_correlated(
            {"a1": 1e-199, "a2": 1e-199, "b": 1e-199, "c": 2e-199},
            {"a1": 1e-200, "a2": 1e-200, "b": 1e-200, "c": 1e-200},
            cohorts={"a1": "c1", "a2": "c1", "b": "c2", "c": "c3"},
        )
        self.assertIn(tiny_cohort["error_kind"], ("unambiguous", "unresolved", "mutual", "undetermined"))

        # m-2: empty/missing/inconsistent ordered_window_scope returns None validity
        empty_u = population_scope.ordered_window_scope(
            {"scope_kind": "uniform_sample", "returned_rows": 0, "total_rows": 0}
        )
        self.assertIsNone(empty_u["extrema_valid"])
        missing_full = population_scope.ordered_window_scope({"scope_kind": "full"})
        self.assertIsNone(missing_full["extrema_valid"])
        incons = population_scope.ordered_window_scope(
            {"scope_kind": "full", "returned_rows": 150, "total_rows": 100}
        )
        self.assertIsNone(incons["extrema_valid"])
        self.assertIn("inconsistent_row_counts", incons["caveats"])

        # m-3: explicit invalid age_seconds blocks flip_safe
        bad_age = disagreement.serving_freshness_audit(
            {
                "build_generation": "g1",
                "serving_generation": "g1",
                "age_seconds": -10,
                "max_age_seconds": 60,
                "guard_checks": ["pass"],
            }
        )
        self.assertFalse(bad_age["flip_safe"])
        self.assertEqual(bad_age["status"], "undetermined")
        self.assertIn("invalid_freshness_telemetry", bad_age["caveats"])


if __name__ == "__main__":
    unittest.main()
