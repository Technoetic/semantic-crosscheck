"""Unit tests for B4 cross-layer population scope and source-separated disagreement guards."""

from __future__ import annotations

import ast
import json
import tempfile
import unittest
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pgfixture
from semantic_crosscheck import config, evidence, grain, measure_oracle, population_scope
from test_grain import CONFIG as GRAIN_CONFIG, document as grain_document
from test_measure_oracle import CONFIG as ORACLE_CONFIG, document as oracle_document, install_cube


class PopulationScopeModuleTest(unittest.TestCase):
    def test_population_scope_imports_no_generator_modules(self):
        path = (
            pgfixture.ROOT
            / "skills"
            / "semantic-crosscheck"
            / "scripts"
            / "semantic_crosscheck"
            / "population_scope.py"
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

    def test_contract_disagreement_separates_expected_and_observed_provenance(self):
        ok = population_scope.contract_disagreement([], fields_checked=8)
        self.assertTrue(ok["agrees"])
        self.assertEqual(ok["fields_checked"], 8)
        self.assertEqual(ok["mismatched_fields"], [])
        self.assertEqual(ok["provenance"]["expected"], "authored_grain_contract")
        self.assertEqual(ok["provenance"]["observed"], "derived_config_operation")

        bad = population_scope.contract_disagreement(["group_by", "filters"], fields_checked=8)
        self.assertFalse(bad["agrees"])
        self.assertEqual(bad["mismatched_fields"], ["group_by", "filters"])

    def test_grain_population_scope_detects_filters_rls_asymmetry_orphans_and_incomplete(self):
        unfiltered = {"filters": {"exact": {}, "normalized": {}}}
        clean_ev = {
            "complete": True,
            "source_rows": 10,
            "node_rows": 5,
            "selected_rows": 10,
            "excluded_null_rows": 0,
            "orphan_groups": 0,
            "nodes_without_output": 0,
            "source_row_security": False,
            "node_row_security": False,
        }
        scope = population_scope.grain_population_scope(unfiltered, clean_ev)
        self.assertTrue(scope["population_comparable"])
        self.assertFalse(scope["source_filtered"])
        self.assertEqual(scope["filtered_out_rows"], 0)
        self.assertFalse(scope["rls_asymmetry"])
        self.assertEqual(scope["caveats"], [])

        # Filtered source with rows excluded and node keys without output -> still comparable with caveats.
        filtered_actual = {"filters": {"exact": {"SECRET_COL": ["SECRET_VAL"]}, "normalized": {"OTHER_COL": ["X"]}}}
        filtered_ev = dict(clean_ev, selected_rows=6, excluded_null_rows=1, nodes_without_output=2)
        fscope = population_scope.grain_population_scope(filtered_actual, filtered_ev)
        self.assertTrue(fscope["population_comparable"])
        self.assertTrue(fscope["source_filtered"])
        self.assertEqual(fscope["source_filter_count"], 2)
        self.assertEqual(fscope["filtered_out_rows"], 3)
        self.assertIn("source_filtered_against_unfiltered_node", fscope["caveats"])
        self.assertIn("source_rows_excluded_by_filter", fscope["caveats"])
        self.assertIn("node_keys_without_source_output", fscope["caveats"])
        dumped = json.dumps(fscope)
        self.assertNotIn("SECRET_COL", dumped)
        self.assertNotIn("SECRET_VAL", dumped)

        # RLS asymmetry -> not comparable (False).
        rls_ev = dict(clean_ev, source_row_security=True, node_row_security=False)
        rscope = population_scope.grain_population_scope(unfiltered, rls_ev)
        self.assertFalse(rscope["population_comparable"])
        self.assertTrue(rscope["rls_asymmetry"])
        self.assertIn("rls_asymmetry_between_source_and_node", rscope["caveats"])

        # Orphan groups -> not comparable (False).
        orphan_ev = dict(clean_ev, orphan_groups=2)
        oscope = population_scope.grain_population_scope(unfiltered, orphan_ev)
        self.assertFalse(oscope["population_comparable"])
        self.assertIn("orphan_output_groups_absent_from_node", oscope["caveats"])

        # Early exit on source RLS before node was inspected -> rls_asymmetry must be None (never false True).
        early_rls = population_scope.grain_population_scope(
            unfiltered,
            {
                "source_row_security": True,
                "source_child_partition_row_security": False,
                "reason": "row_level_security",
                "complete": False,
            },
        )
        self.assertIsNone(early_rls["rls_asymmetry"])
        self.assertIsNone(early_rls["population_comparable"])
        self.assertEqual(early_rls["caveats"], ["incomplete_snapshot_scope"])

        # Incomplete snapshot or empty side -> undetermined (None).
        inc_scope = population_scope.grain_population_scope(unfiltered, {"complete": False, "reason": "row_budget"})
        self.assertIsNone(inc_scope["population_comparable"])
        self.assertIsNone(inc_scope["filtered_out_rows"])
        self.assertIsNone(inc_scope["rls_asymmetry"])
        self.assertIn("incomplete_snapshot_scope", inc_scope["caveats"])

        empty_scope = population_scope.grain_population_scope(unfiltered, dict(clean_ev, selected_rows=0))
        self.assertIsNone(empty_scope["population_comparable"])
        self.assertIn("empty_population_side", empty_scope["caveats"])

    def test_measure_oracle_population_scope_caveats(self):
        spec = {
            "where": [{"column": "SECRET_STATUS", "operator": "eq", "type": "text", "value": "SECRET_FIRM"}],
            "cube_query": {"measures": ["m_orders.value"]},
        }
        answer = {"source_rows": 10, "qualifying_rows": 4, "non_null_values": 3}
        scope = population_scope.measure_oracle_population_scope(spec, answer)
        self.assertEqual(scope["raw_predicate_count"], 1)
        self.assertEqual(scope["cube_filter_count"], 0)
        self.assertEqual(scope["filtered_out_rows"], 6)
        self.assertIn("raw_filtered_cube_unfiltered", scope["population_caveats"])
        self.assertIn("rows_excluded_before_aggregation", scope["population_caveats"])
        self.assertNotIn("SECRET_STATUS", json.dumps(scope))
        self.assertNotIn("SECRET_FIRM", json.dumps(scope))

        # Time window asymmetry + cube filtered / raw unfiltered.
        asym_spec = {
            "where": [],
            "time_window": {"column": "ts", "start": "2026-01-01", "end": "2026-02-01"},
            "cube_query": {
                "measures": ["m_orders.value"],
                "filters": [{"member": "m_orders.status", "operator": "equals", "values": ["FIRM"]}],
            },
        }
        asym = population_scope.measure_oracle_population_scope(
            asym_spec, {"source_rows": 5, "qualifying_rows": 0, "non_null_values": 0}
        )
        self.assertIn("time_window_asymmetry", asym["population_caveats"])
        self.assertIn("cube_filtered_raw_unfiltered", asym["population_caveats"])
        self.assertIn("zero_qualifying_rows", asym["population_caveats"])

        # Empty source and all-null values + related_exists / latest_by.
        empty = population_scope.measure_oracle_population_scope(
            {"where": [], "related_exists": {"entity": "l"}, "cube_query": {"measures": ["m.v"]}},
            {"source_rows": 0, "qualifying_rows": 0, "non_null_values": 0},
        )
        self.assertTrue(empty["raw_has_related_exists"])
        self.assertIn("raw_scoped_by_related_exists", empty["population_caveats"])
        self.assertIn("empty_source_population", empty["population_caveats"])

        nulls = population_scope.measure_oracle_population_scope(
            {"where": [], "latest_by": {"entity_key": "id"}, "cube_query": {"measures": ["m.v"]}},
            {"source_rows": 2, "qualifying_rows": 2, "non_null_values": 0},
        )
        self.assertTrue(nulls["raw_has_latest_by"])
        self.assertIn("raw_scoped_by_latest_by", nulls["population_caveats"])
        self.assertIn("all_null_measure_values", nulls["population_caveats"])


class PopulationScopeStageIntegrationTest(unittest.TestCase):
    def test_grain_stage_attaches_source_disagreement_without_leak(self):
        with tempfile.TemporaryDirectory(prefix="sxc_grain_b4_") as tmp:
            root = Path(tmp)
            cfg_path = root / "config.toml"
            cfg_path.write_text(GRAIN_CONFIG, encoding="utf-8")
            cfg = config.load(cfg_path)
            doc = grain_document()
            doc["contracts"][0]["group_by"] = ["fact_id"]
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(doc), encoding="utf-8")
            result = grain.run(cfg, SimpleNamespace(spec=str(spec_path), max_rows=100000), root)
            self.assertEqual(result.status, "fail")
            contract_check = next(c for c in result.checks if c.id == "grain:c0001:contract")
            sd = contract_check.detail["source_disagreement"]
            self.assertFalse(sd["agrees"])
            self.assertEqual(sd["fields_checked"], 8)
            self.assertEqual(sd["mismatched_fields"], ["group_by"])
            payload = json.dumps(result.to_dict())
            self.assertNotIn("grain_fact", payload)
            self.assertNotIn("fact_id", payload)

    def test_measure_oracle_stage_attaches_population_scope_without_leak(self):
        with tempfile.TemporaryDirectory(prefix="sxc_oracle_b4_") as tmp:
            root = Path(tmp)
            cfg_path = root / "crosscheck.toml"
            cfg_path.write_text(ORACLE_CONFIG, encoding="utf-8")
            cfg = config.load(cfg_path)
            install_cube(cfg, root)
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(oracle_document()), encoding="utf-8")

            @contextmanager
            def serve(_cfg, _run_dir):
                yield SimpleNamespace(load=lambda _query: [{"m_orders.value": "13"}])

            answer = {"value": Decimal(13), "source_rows": 5, "qualifying_rows": 2, "non_null_values": 2}
            with (
                patch.object(measure_oracle, "_source", return_value=answer),
                patch.object(measure_oracle.cube_run, "serve", side_effect=serve),
            ):
                result = measure_oracle.run(cfg, SimpleNamespace(spec=str(spec_path)), root)
            self.assertEqual(result.status, "pass")
            pop = result.checks[0].detail["population_scope"]
            self.assertEqual(pop["raw_predicate_count"], 1)
            self.assertEqual(pop["cube_filter_count"], 0)
            self.assertEqual(pop["filtered_out_rows"], 3)
            self.assertIn("raw_filtered_cube_unfiltered", pop["population_caveats"])
            payload = json.dumps(result.to_dict())
            self.assertNotIn("FIRM", payload)
            self.assertNotIn("oracle_orders", payload)


if __name__ == "__main__":
    unittest.main()
