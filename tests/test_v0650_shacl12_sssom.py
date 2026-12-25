"""v0.65.0 tests: SHACL 1.2 profile/inference declaration audit and SSSOM provenance audit.

Pure Python, zero database/network/external tools, never skipped.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import odcs, shacl12_profile, sssom, stage_maturity


def _declaration(**overrides):
    document = {
        "schema": 1,
        "profiles": [{"id": "core", "imports": [], "shapes_defined": ["ex:A"],
                      "shapes_used": ["ex:A"]}],
        "inference_rules": [{"id": "r1", "source_rule": "ex:rule1", "produced_triples": 3}],
        "node_expressions": [{"id": "e1", "status": "accepted"}],
    }
    document.update(overrides)
    return document


class Shacl12ProfileTest(unittest.TestCase):
    def test_consistent_declaration_passes(self):
        profiles, rules, expressions = shacl12_profile.validate_declaration(_declaration())
        found = shacl12_profile.audit(profiles, rules, expressions)
        self.assertEqual(found["unknown_imports"], [])
        self.assertEqual(found["used_not_defined"], [])
        self.assertEqual(found["coverage"]["accepted"], 1)

    def test_unknown_import_and_cycle_are_findings(self):
        profiles, rules, expressions = shacl12_profile.validate_declaration(_declaration(profiles=[
            {"id": "a", "imports": ["b", "missing"], "shapes_defined": [], "shapes_used": []},
            {"id": "b", "imports": ["a"], "shapes_defined": [], "shapes_used": []},
        ]))
        found = shacl12_profile.audit(profiles, rules, expressions)
        self.assertEqual(found["unknown_imports"], ["missing"])
        self.assertEqual(len(found["import_cycles"]), 1)

    def test_used_not_defined_and_multiply_defined(self):
        profiles, rules, expressions = shacl12_profile.validate_declaration(_declaration(profiles=[
            {"id": "a", "imports": [], "shapes_defined": ["ex:A"], "shapes_used": ["ex:B"]},
            {"id": "b", "imports": [], "shapes_defined": ["ex:A"], "shapes_used": []},
        ]))
        found = shacl12_profile.audit(profiles, rules, expressions)
        self.assertEqual(found["used_not_defined"], ["ex:B"])
        self.assertEqual(found["multiply_defined"], ["ex:A"])

    def test_produced_triples_without_source_rule_lack_provenance(self):
        profiles, rules, expressions = shacl12_profile.validate_declaration(_declaration(
            inference_rules=[{"id": "r1", "source_rule": None, "produced_triples": 2},
                             {"id": "r2", "source_rule": None, "produced_triples": 0}]))
        found = shacl12_profile.audit(profiles, rules, expressions)
        self.assertEqual(found["rules_without_provenance"], ["r1"])

    def test_strict_shape_rejections(self):
        bad = [
            {"schema": 2, "profiles": [], "inference_rules": [], "node_expressions": []},
            _declaration(profiles=[{"id": "a", "imports": [], "shapes_defined": []}]),
            _declaration(node_expressions=[{"id": "e1", "status": "ok"}]),
            _declaration(inference_rules=[{"id": "r1", "source_rule": None,
                                           "produced_triples": True}]),
            _declaration(profiles=[{"id": "a", "imports": ["x", "x"],
                                    "shapes_defined": [], "shapes_used": []}]),
        ]
        for document in bad:
            with self.assertRaises(shacl12_profile.DeclarationError):
                shacl12_profile.validate_declaration(document)

    def test_stage_run_engine_failure_is_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "decl.json"
            path.write_text(json.dumps(_declaration(
                node_expressions=[{"id": "e1", "status": "engine_failure"}])), encoding="utf-8")
            res = shacl12_profile.run(None, SimpleNamespace(declaration=str(path)), Path(tmp))
            checks = {c.id: c.status for c in res.checks}
            self.assertEqual(checks["shacl12_profile:node_expression_coverage"], "fail")
            self.assertEqual(checks["shacl12_profile:inference_provenance"], "pass")


HEADER = "subject_id\tpredicate_id\tobject_id\tmapping_justification\n"


class SssomTest(unittest.TestCase):
    def test_lexical_exact_match_is_an_overclaim(self):
        rows = sssom.parse_mappings(HEADER + "ex:A\tskos:exactMatch\tex:B\tsemapv:LexicalMatching\n")
        found = sssom.audit(rows)
        self.assertEqual(found["lexical_overclaims"], 1)
        self.assertEqual(found["strong_predicates"], 1)

    def test_manual_curation_exact_match_passes(self):
        rows = sssom.parse_mappings(
            HEADER + "ex:A\tskos:exactMatch\tex:B\tsemapv:ManualMappingCuration\n"
                     "ex:C\tskos:closeMatch\tex:D\tsemapv:LexicalMatching\n")
        found = sssom.audit(rows)
        self.assertEqual(found["lexical_overclaims"], 0)
        self.assertEqual(found["justified"], 2)

    def test_unknown_justification_and_duplicates(self):
        rows = sssom.parse_mappings(
            HEADER + "ex:A\tskos:closeMatch\tex:B\tsemapv:Guessing\n"
                     "ex:A\tskos:closeMatch\tex:B\tsemapv:Guessing\n")
        found = sssom.audit(rows)
        self.assertEqual(found["unknown_justifications"], 2)
        self.assertEqual(found["duplicate_rows"], 1)

    def test_strict_shape_rejections(self):
        bad = [
            "subject_id\tpredicate_id\n",
            HEADER + "ex:A\tskos:closeMatch\tex:B\n",
            HEADER.replace("mapping_justification", "justification")
            + "ex:A\tskos:closeMatch\tex:B\tsemapv:LexicalMatching\n",
            HEADER.rstrip("\n") + "\tconfidence\n"
            + "ex:A\tskos:closeMatch\tex:B\tsemapv:LexicalMatching\t1.5\n",
        ]
        for text in bad:
            with self.assertRaises(sssom.MappingError):
                sssom.parse_mappings(text)

    def test_export_is_sorted_and_round_trips(self):
        rows = sssom.parse_mappings(
            HEADER + "ex:C\tskos:closeMatch\tex:D\tsemapv:LexicalMatching\n"
                     "ex:A\tskos:exactMatch\tex:B\tsemapv:ManualMappingCuration\n")
        exported = sssom.export_tsv(rows)
        again = sssom.parse_mappings(exported)
        self.assertEqual([r["subject_id"] for r in again], ["ex:A", "ex:C"])
        self.assertEqual(sssom.export_tsv(again), exported)

    def test_new_stages_are_labeled_experimental(self):
        self.assertEqual(stage_maturity.validate_registry(sxc.STAGES), [])
        grouped = stage_maturity.summarize()
        self.assertIn("shacl12-profile", grouped["experimental"])
        self.assertIn("sssom", grouped["experimental"])


class OdcsDeltaTest(unittest.TestCase):
    def test_delta_audit_accepts_v320_fields(self):
        schema = [{"name": "t", "physicalName": "t", "properties": [
            {"name": "id", "logicalType": "string", "semanticType": "dimension"},
            {"name": "total", "logicalType": "number", "semanticType": "measure",
             "synonyms": [{"synonym": "revenue"}]},
            {"name": "embedding", "logicalType": "vector", "semanticType": "column",
             "logicalTypeOptions": {"dimensions": 1536, "distanceMetric": "cosine",
                                    "embeddingModel": "example-embed"}},
        ]}]
        found = odcs.audit_v320_delta(schema, context={
            "verifiedStatements": [{"question": "q?", "answer": "a"}]})
        self.assertTrue(found["ok"])
        self.assertEqual(found["vector_properties"], 1)
        self.assertEqual(found["verified_statement_claims"], 1)

    def test_delta_audit_rejects_bad_fields(self):
        schema = [{"name": "t", "properties": [
            {"name": "x", "logicalType": "vector", "semanticType": "metric",
             "synonyms": [{"locale": "en"}],
             "logicalTypeOptions": {"dimensions": 0, "distanceMetric": "jaccard"}},
        ]}]
        found = odcs.audit_v320_delta(schema)
        self.assertFalse(found["ok"])
        self.assertEqual(set(found["findings"]),
                         {"semantic_type_outside_enumeration", "synonym_without_text",
                          "vector_without_positive_dimensions",
                          "vector_unknown_distance_metric"})

    def test_export_carries_context_without_fabricated_statements(self):
        header = odcs._header()
        self.assertIn("context:", header)
        self.assertNotIn("verifiedStatements", header)


if __name__ == "__main__":
    unittest.main()
