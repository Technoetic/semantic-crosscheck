"""Three-way separation of a disagreement and not-applicable layer accounting (B5)."""

from __future__ import annotations

import ast
import json
import unittest

import pgfixture
from semantic_crosscheck import disagreement, evidence


class DisagreementModuleTest(unittest.TestCase):
    def test_module_imports_no_generator_modules(self):
        path = (
            pgfixture.ROOT
            / "skills"
            / "semantic-crosscheck"
            / "scripts"
            / "semantic_crosscheck"
            / "disagreement.py"
        )
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module.split(".")[0])
                imported.update(alias.name for alias in node.names)
        self.assertEqual(imported & set(evidence.GENERATOR_MODULES), set())


class LayerVocabularyTest(unittest.TestCase):
    def test_statuses_are_closed_and_unknown_values_fail_closed(self):
        self.assertEqual(set(disagreement.LAYER_STATUSES),
                         {"hit", "miss", "not_applicable", "unavailable", "timeout", "error"})
        self.assertEqual(disagreement.normalize_layer_status("hit"), "hit")
        self.assertEqual(disagreement.normalize_layer_status("bogus"), "unavailable")
        self.assertEqual(disagreement.normalize_layer_status(None), "unavailable")
        employment = disagreement.layer_employment({"layers": {"a": {"status": "hit"}, "b": "miss"}})
        self.assertEqual(employment["counts"]["hit"], 1)
        self.assertEqual(employment["counts"]["miss"], 1)

    def test_not_applicable_is_neither_hit_nor_miss(self):
        employment = disagreement.layer_employment(
            {"layers": {"a": "miss", "b": "not_applicable", "c": "miss"}}
        )
        self.assertEqual(employment["declared"], 3)
        self.assertEqual(employment["applicable"], 2)
        self.assertEqual(employment["counts"]["not_applicable"], 1)
        self.assertIn("layers_cannot_address_check",
                      disagreement.not_applicable_caveats(employment))

    def test_absence_proven_only_when_every_applicable_layer_answered(self):
        clean = disagreement.layer_employment({"layers": {"a": "miss", "b": "miss"}})
        self.assertTrue(disagreement.absence_is_proven(clean))
        self.assertIn("absence_proven_by_all_applicable_layers",
                      disagreement.not_applicable_caveats(clean))

        blocked = disagreement.layer_employment({"layers": {"a": "miss", "b": "timeout"}})
        self.assertFalse(disagreement.absence_is_proven(blocked))
        self.assertIn("layers_timed_out", disagreement.not_applicable_caveats(blocked))

        covered = disagreement.layer_employment({"layers": {"a": "miss", "b": "hit"}})
        self.assertFalse(disagreement.absence_is_proven(covered))
        self.assertIn("absence_not_proven_while_a_layer_hit",
                      disagreement.not_applicable_caveats(covered))

        nothing = disagreement.layer_employment({"layers": {}})
        self.assertIsNone(disagreement.absence_is_proven(nothing))
        self.assertEqual(disagreement.not_applicable_caveats(nothing), ["no_layer_declared"])

        inapplicable = disagreement.layer_employment({"layers": {"a": "not_applicable"}})
        self.assertIsNone(disagreement.absence_is_proven(inapplicable))
        self.assertIn("layers_cannot_address_check",
                      disagreement.not_applicable_caveats(inapplicable))


class ThreeCorneredHatTest(unittest.TestCase):
    def test_bias_in_one_source_is_singled_out(self):
        reading = disagreement.three_cornered_hat({"a": 20.0, "b": 10.03, "c": 9.97})
        self.assertEqual(reading["error_kind"], "unambiguous")
        self.assertEqual(reading["isolated_sources"], 1)
        self.assertEqual(reading["sources"], 3)

    def test_a_biased_source_does_not_condemn_the_other_two(self):
        reading = disagreement.three_cornered_hat({"a": 20.0, "b": 10.0, "c": 10.0})
        self.assertEqual(reading["error_kind"], "unambiguous")
        self.assertEqual(reading["isolated_sources"], 1)

    def test_agreeing_three_sources_show_no_split(self):
        reading = disagreement.three_cornered_hat({"a": 10.0, "b": 10.0, "c": 10.0})
        self.assertEqual(reading["error_kind"], "unresolved")
        self.assertEqual(reading["isolated_sources"], 0)

    def test_two_sources_alone_are_unresolved(self):
        reading = disagreement.three_cornered_hat({"a": 1.0, "b": 2.0}, min_sources=3)
        self.assertEqual(reading["error_kind"], "unresolved")
        self.assertEqual(reading["reason"], "too_few_sources")

    def test_values_are_never_echoed(self):
        reading = disagreement.three_cornered_hat({"secret_firm": 123.456, "b": 1.0, "c": 1.0})
        payload = json.dumps(reading)
        self.assertNotIn("secret_firm", payload)
        self.assertNotIn("123.456", payload)

    def test_pair_uses_the_third_only_when_it_is_given(self):
        sep = disagreement.error_separation(1.0, 2.0, third=1.0)
        self.assertEqual(sep["error_kind"], "unambiguous")
        self.assertTrue(sep["third_used"])
        sep2 = disagreement.error_separation(1.0, 2.0)
        self.assertEqual(sep2["error_kind"], "mutual")
        self.assertFalse(sep2["third_used"])
        self.assertEqual(disagreement.error_separation(None, 2.0, 3.0)["reason"], "missing_value")


class WeightedThreeCorneredHatTest(unittest.TestCase):
    def test_a_source_with_a_large_error_is_not_condemned(self):
        reading = disagreement.three_cornered_hat_weighted(
            {"a": 10.0, "b": 10.0, "c": 13.0},
            {"a": 0.1, "b": 0.1, "c": 1.2},
        )
        self.assertEqual(reading["error_kind"], "unresolved")
        self.assertEqual(reading["isolated_sources"], 0)
        self.assertEqual(reading["reason"], "ok")

    def test_the_same_gap_with_a_small_error_is_separated(self):
        reading = disagreement.three_cornered_hat_weighted(
            {"a": 10.0, "b": 10.0, "c": 13.0},
            {"a": 0.1, "b": 0.1, "c": 0.1},
        )
        self.assertEqual(reading["error_kind"], "unambiguous")
        self.assertEqual(reading["isolated_sources"], 1)
        self.assertGreater(reading["max_z_excluded"], 3.0)

    def test_weighted_reading_does_not_change_the_unweighted_conclusion(self):
        values = {"a": 20.0, "b": 10.03, "c": 9.97}
        plain = disagreement.three_cornered_hat(values)
        weighted = disagreement.three_cornered_hat_weighted(values, {"a": 0.1, "b": 0.1, "c": 0.1})
        self.assertEqual(plain["error_kind"], weighted["error_kind"])

    def test_relative_scale_is_a_fraction_of_each_value(self):
        values = {"a": 30.0, "b": 10.0, "c": 10.0}
        uncertainties = {"a": 0.01, "b": 1.0, "c": 1.0}
        relative = disagreement.three_cornered_hat_weighted(values, uncertainties, scale="relative")
        self.assertEqual(relative["uncertainty_scale"], "relative")
        self.assertEqual(relative["error_kind"], "unresolved")
        absolute = disagreement.three_cornered_hat_weighted(values, uncertainties)
        self.assertEqual(absolute["error_kind"], "unambiguous")

    def test_a_missing_or_nonpositive_error_makes_the_reading_undetermined(self):
        for uncertainties in ({"a": 0.1, "b": 0.1}, {"a": 0.1, "b": 0.0, "c": 0.1},
                              {"a": 0.1, "b": -0.1, "c": 0.1}, {"a": 0.1, "b": "x", "c": 0.1}):
            reading = disagreement.three_cornered_hat_weighted({"a": 1.0, "b": 1.0, "c": 1.0},
                                                               uncertainties)
            self.assertEqual(reading["error_kind"], "undetermined")
            self.assertEqual(reading["reason"], "uncertainty_missing_or_invalid")
        self.assertEqual(
            disagreement.three_cornered_hat_weighted({"a": 1.0, "b": 1.0, "c": 1.0},
                                                     {"a": 1, "b": 1, "c": 1}, scale="bogus")["reason"],
            "uncertainty_missing_or_invalid",
        )

    def test_too_few_sources_and_values_are_never_echoed(self):
        reading = disagreement.three_cornered_hat_weighted({"a": 1.0, "b": 2.0},
                                                           {"a": 0.1, "b": 0.1})
        self.assertEqual(reading["reason"], "too_few_sources")
        reading = disagreement.three_cornered_hat_weighted(
            {"secret_firm": 123.456, "b": 1.0, "c": 1.0}, {"secret_firm": 0.01, "b": 0.01, "c": 0.01}
        )
        payload = json.dumps(reading)
        self.assertNotIn("secret_firm", payload)
        self.assertNotIn("123.456", payload)



    def test_triage_keeps_explained_items_beside_the_rest(self):
        triage = disagreement.disagreement_triage(
            {
                "items": ["unexplained", "unexplained", "needs_confirmation"],
                "checks": [{"status": "explains"}],
            }
        )
        self.assertEqual(triage["items"], 3)
        self.assertEqual(triage["unexplained"], 1)
        self.assertEqual(triage["explained_or_accepted"], 1)
        self.assertEqual(triage["needs_confirmation"], 1)
        self.assertEqual(triage["item_counts"]["unexplained"], 2)
        self.assertEqual(triage["explanations"], "complete")
        self.assertIn("items_need_confirmation", triage["caveats"])

    def test_a_check_that_did_not_run_is_not_agreement(self):
        triage = disagreement.disagreement_triage(
            {"items": ["unexplained"], "checks": [{"status": "skipped"}, {"status": "failed"}]}
        )
        self.assertEqual(triage["explanations"], "partial")
        self.assertIsNone(triage["all_checks_agree"])
        self.assertEqual(triage["unexplained"], 1)
        self.assertEqual(triage["checks"]["answered"], 0)
        self.assertIn("unexplained_while_a_check_did_not_run", triage["caveats"])

    def test_readings_are_classified_without_new_numbers(self):
        values = {"a": 20.0, "b": 10.03, "c": 9.97}
        triage = disagreement.disagreement_triage(
            {
                "items": [
                    {"answer": disagreement.three_cornered_hat(values)},
                    {"answer": disagreement.three_cornered_hat({"a": 1.0, "b": 2.0}, min_sources=3)},
                    {"answer": disagreement.three_cornered_hat_weighted({"a": 1.0, "b": 1.0, "c": 1.0},
                                                                       {"a": 1.0, "b": 1.0})},
                ],
                "checks": [],
            }
        )
        self.assertEqual(triage["item_counts"]["unexplained"], 1)
        self.assertEqual(triage["item_counts"]["needs_confirmation"], 2)
        self.assertEqual(triage["explanations"], "no_check")
        self.assertIsNone(triage["all_checks_agree"])
        self.assertIn("no_explanation_check", triage["caveats"])

    def test_explanation_without_an_item_and_unreadable_items_are_disclosed(self):
        triage = disagreement.disagreement_triage(
            {"items": [42, {"answer": {"error_kind": "bogus"}}], "checks": [{"status": "explains"}]}
        )
        self.assertEqual(triage["unexplained"], 0)
        self.assertEqual(triage["explained_or_accepted"], 1)
        self.assertIn("item_class_unreadable", triage["caveats"])
        self.assertIn("check_explained_without_item", triage["caveats"])

    def test_a_check_that_found_nothing_is_complete_agreement(self):
        triage = disagreement.disagreement_triage(
            {"items": ["unexplained"], "checks": [{"status": "explains"}, {"status": "no_item"}]}
        )
        self.assertEqual(triage["explanations"], "complete")
        self.assertTrue(triage["all_checks_agree"])
        self.assertEqual(triage["checks"]["answered"], 2)

    def test_triage_counts_checks_and_never_echoes_them(self):
        triage = disagreement.disagreement_triage(
            {"items": ["unexplained"], "checks": [{"name": "secret_rule", "status": "explains"}]}
        )
        payload = json.dumps(triage)
        self.assertNotIn("secret_rule", payload)
        self.assertEqual(disagreement.ITEM_CLASSES,
                         ("unexplained", "needs_confirmation", "explained_or_accepted"))

    def test_employment_record_reports_counts_only(self):
        spec = {"layers": {"layer_one": "hit", "layer_two": "not_applicable", "layer_three": "error"}}
        employment = disagreement.layer_employment(spec)
        payload = json.dumps(employment)
        self.assertNotIn("layer_one", payload)
        self.assertEqual(employment["counts"]["hit"], 1)
        self.assertEqual(employment["counts"]["not_applicable"], 1)
        self.assertEqual(employment["counts"]["error"], 1)
        self.assertEqual(disagreement.SCHEMA_VERSION, 1)


if __name__ == "__main__":
    unittest.main()
