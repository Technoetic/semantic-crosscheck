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


class LayerAccountingIntegrationTest(unittest.TestCase):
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
