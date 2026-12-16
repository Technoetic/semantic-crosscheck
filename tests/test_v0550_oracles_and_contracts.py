"""v0.55.0 tests: ValScope, EPSC, Radar, Logos, PG 18 catalog/snapshot watermarks,
SHACL static preflight, ROBOT extract entailments, rudof oracle, and BioQ/AstroQ contracts.

All pure unit tests run with zero database or external tools. Real-tool tests
(PostgreSQL 17 and ROBOT 1.9.11) register/guard cleanly so zero tests are skipped
under SXC_TEST_FULLSTACK=1 in the CI integration job.
"""

from __future__ import annotations

import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import pgfixture
import sxc
from semantic_crosscheck import (
    bounded_diagnostics,
    config,
    disagreement,
    doctor,
    epistemic_audit,
    plan_compare,
    population_scope,
    robot,
    rudof_shacl,
    runtime_provenance,
    shacl12_corpus,
    shacl_corpus,
    shacl_preflight,
    stage_robot,
    stage_self_audit,
    tlp,
    tlp_reduction,
    valscope,
)
from semantic_crosscheck.result import EXIT_CONFIG, StageError

FULLSTACK = os.environ.get("SXC_TEST_FULLSTACK") == "1"


def _pc_spec(**overrides):
    doc = {
        "schema_version": 1,
        "columns": {"id": "integer", "x": "integer"},
        "rows": [[i, i] for i in range(25)],
        "projection": ["id"],
        "predicate": [{"column": "x", "op": "lt", "value": {"type": "integer", "value": 6}}],
        "index": "x",
        "timezone": "UTC",
    }
    doc.update(overrides)
    return doc


class _FakePrepared:
    def __init__(self, conn, sql):
        self.conn = conn
        self.sql = sql
        self.closed = False

    def run(self, **params):
        return self.conn.run(self.sql, **params)

    def close(self):
        self.closed = True


class _FakePlanEngine:
    def __init__(self, *, answers=None, diverge_cache=True, diverge_raw=True):
        self.answers = list(answers) if answers is not None else [[[i] for i in range(6)]] * 6
        self.diverge_cache = diverge_cache
        self.diverge_raw = diverge_raw
        self.calls = []
        self.closed = False
        self.profile = "sequential"
        self.cache_mode = "auto"
        self.idx = 0

    def prepare(self, sql):
        return _FakePrepared(self, sql)

    def run(self, sql, **params):
        self.calls.append((sql, dict(params)))
        if sql == "SET LOCAL enable_seqscan = off":
            self.profile = "index"
        elif sql == "SET LOCAL enable_seqscan = on":
            self.profile = "sequential"
        elif sql.startswith("SET LOCAL plan_cache_mode = "):
            self.cache_mode = sql.split("=", 1)[1].strip()
        if sql.startswith("EXPLAIN"):
            if plan_compare.RAW_TABLE in sql:
                node = "Seq Scan"
            elif self.cache_mode == "force_generic_plan":
                node = "Seq Scan" if self.diverge_cache else "Index Scan"
            elif self.cache_mode == "force_custom_plan":
                node = "Index Scan"
            elif self.profile == "index" or (self.diverge_raw and plan_compare.TABLE in sql and self.cache_mode == "auto" and self.profile != "sequential"):
                node = "Index Scan"
            else:
                node = "Seq Scan"
            return [[[{"Plan": {"Node Type": node, "Filter": "SECRET_ROW_VALUE"}}]]]
        if sql.startswith("SELECT ") and "pg_temp." in sql:
            out = self.answers[self.idx % len(self.answers)]
            self.idx += 1
            return out
        return []

    def close(self):
        self.closed = True


class ValScopeOracleTest(unittest.TestCase):
    def test_value_equivalence_self_check_and_negative_control(self):
        check = valscope.verify_value_equivalence()
        self.assertTrue(check["all_valid"])
        self.assertTrue(check["indicator_3vl_valid"])
        self.assertTrue(check["negative_control_rejected"])
        self.assertTrue(all(check["transforms"].values()))

    def test_rewrites_and_invariance(self):
        name, expr = valscope.rewrite_value_expression("x")
        self.assertEqual(name, "composed_value_semantics")
        self.assertIn("+ 0", expr)
        self.assertIn("* 1", expr)

        p_name, pred = valscope.rewrite_value_predicate("x > 0")
        self.assertEqual(p_name, "value_indicator_3vl")
        self.assertIn("CASE WHEN", pred)

        a_name, a_sql = valscope.rewrite_aggregate_expression("count", "*")
        self.assertEqual(a_name, "count_star_case_indicator")
        self.assertTrue(a_sql.startswith("COUNT("))
        self.assertTrue(valscope.rewrite_aggregate_expression("count", '"qty"')[1].startswith("COUNT("))
        self.assertTrue(valscope.rewrite_aggregate_expression("sum", '"qty"')[1].startswith("SUM("))
        self.assertTrue(valscope.rewrite_aggregate_expression("min", '"qty"')[1].startswith("MIN("))
        self.assertTrue(valscope.rewrite_aggregate_expression("max", '"qty"')[1].startswith("MAX("))
        with self.assertRaises(ValueError):
            valscope.rewrite_aggregate_expression("avg", '"qty"')
        with self.assertRaises(ValueError):
            valscope.rewrite_aggregate_expression("sum", "*")

        self.assertTrue(valscope.check_value_invariance(Decimal("10.00"), Decimal("10"))["equal"])
        self.assertTrue(valscope.check_value_invariance(None, None)["equal"])
        self.assertFalse(valscope.check_value_invariance(None, 0)["equal"])
        self.assertFalse(valscope.check_value_invariance(1, 2)["equal"])
        self.assertFalse(valscope.check_value_invariance(True, 1)["equal"])
        self.assertFalse(valscope.check_value_invariance(1.0, 1)["equal"])
        self.assertFalse(valscope.check_value_invariance(Decimal("NaN"), Decimal("NaN"))["equal"])

    def test_tlp_and_reduction_support_valscope(self):
        parsed = sxc.parser().parse_args(["tlp", "--spec", "x.json", "--oracle", "valscope"])
        self.assertEqual(parsed.oracle, "valscope")
        self.assertIn("valscope", tlp.CHECK_IDS)
        self.assertIn("valscope.py", tlp_reduction._SOURCES)
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "spec.json"
            sp.write_text(json.dumps({
                "schema_version": 1,
                "scenario": "nulls",
                "relation_sql": "SELECT part_id, qty FROM stock",
                "predicate_sql": "qty > 0",
                "aggregate": {"function": "sum", "column": "qty"},
            }), encoding="utf-8")
            spec = tlp.load_spec(sp)
        replay = tlp.make_replay(spec, 7, 0, oracle="valscope")
        self.assertEqual(replay["format"], "sxc-synthetic-valscope")
        self.assertEqual(replay["oracle"], "valscope")
        decoded = tlp.decode_replay(json.dumps(replay), spec, 7, oracle="valscope")
        self.assertEqual(decoded["tables_sha256"], replay["tables_sha256"])
        sql = tlp._valscope_query(spec)
        self.assertIn("sxc_vs_transformed", sql)
        self.assertIn("valscope_document", sql)

        bad_payload = {
            "baseline": [{"id": 1, "__sxc_tlp_p": True}],
            "partitioned": [{"id": 1, "__sxc_tlp_p": False}],
            "baseline_aggregate": Decimal("10"),
            "partition_aggregate": Decimal("0"),
            "aggregate_type": "numeric",
        }
        sig = tlp_reduction.signature(bad_payload, "valscope")
        self.assertEqual(sig["oracle"], "valscope")
        tlp_reduction._signature(sig, "valscope")


class EpscRadarPlanCompareTest(unittest.TestCase):
    def test_default_plan_compare_sends_no_epsc_or_radar_statements(self):
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "spec.json"
            sp.write_text(json.dumps(_pc_spec()), encoding="utf-8")
            eng = _FakePlanEngine()
            args = SimpleNamespace(spec=str(sp), dsn_env="SXC_TEST_ADMIN_DSN", statement_timeout_ms=1000, quiet=True)
            with mock.patch.object(plan_compare.db, "connect", return_value=eng):
                res = plan_compare.run(None, args, Path(tmp))
        self.assertEqual(res.status, "pass")
        self.assertEqual([c.id for c in res.checks], ["plan_compare.consistency"])
        sqls = "\n".join(q for q, _ in eng.calls)
        self.assertNotIn("plan_cache_mode", sqls)
        self.assertNotIn(plan_compare.RAW_TABLE, sqls)

    def test_prepared_cache_and_raw_metadata_pass_and_detect_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "spec.json"
            sp.write_text(json.dumps(_pc_spec()), encoding="utf-8")
            eng = _FakePlanEngine()
            args = SimpleNamespace(
                spec=str(sp), dsn_env="SXC_TEST_ADMIN_DSN", statement_timeout_ms=1000,
                quiet=True, prepared_cache=True, raw_metadata=True,
            )
            with mock.patch.object(plan_compare.db, "connect", return_value=eng):
                res = plan_compare.run(None, args, Path(tmp))
            self.assertEqual(res.status, "pass")
            by_id = {c.id: c for c in res.checks}
            self.assertEqual(set(by_id), {
                "plan_compare.consistency", "plan_compare.prepared_cache", "plan_compare.raw_metadata",
            })
            self.assertTrue(by_id["plan_compare.prepared_cache"].detail["multiset_equal"])
            self.assertTrue(by_id["plan_compare.raw_metadata"].detail["multiset_equal"])
            self.assertNotIn("SECRET_ROW_VALUE", json.dumps(res.to_dict()))
            sqls = "\n".join(q for q, _ in eng.calls)
            self.assertIn("SET LOCAL plan_cache_mode = force_generic_plan", sqls)
            self.assertIn("SET LOCAL plan_cache_mode = force_custom_plan", sqls)
            self.assertIn("EXPLAIN (GENERIC_PLAN, FORMAT JSON)", sqls)
            self.assertIn(plan_compare.RAW_TABLE, sqls)
            self.assertNotIn(f'CREATE INDEX "{plan_compare.INDEX}" ON pg_temp."{plan_compare.RAW_TABLE}"', sqls)
            self.assertNotIn(f'ANALYZE pg_temp."{plan_compare.RAW_TABLE}"', sqls)

            # Divergence in prepared_cache fails explicitly.
            bad_eng = _FakePlanEngine(answers=[[[1]], [[1]], [[1]], [[1], [2]], [[1]], [[1]]])
            with mock.patch.object(plan_compare.db, "connect", return_value=bad_eng):
                bad_res = plan_compare.run(None, args, Path(tmp))
            bad_by_id = {c.id: c for c in bad_res.checks}
            self.assertEqual(bad_by_id["plan_compare.prepared_cache"].status, "fail")
            self.assertFalse(bad_by_id["plan_compare.prepared_cache"].detail["multiset_equal"])

    def test_bounded_diagnostics_parses_and_rejects_duplicate_flags(self):
        parsed = bounded_diagnostics._arguments(
            ["plan-compare", "--spec", "a.json", "--prepared-cache", "--raw-metadata"],
            "plan-compare",
        )
        self.assertTrue(parsed.prepared_cache)
        self.assertTrue(parsed.raw_metadata)
        with self.assertRaises(bounded_diagnostics._Invalid):
            bounded_diagnostics._arguments(
                ["plan-compare", "--spec", "a.json", "--prepared-cache", "--prepared-cache"],
                "plan-compare",
            )


class LogosTieSensitiveScopeTest(unittest.TestCase):
    def test_deterministic_tie_sensitive_and_unordered_limit(self):
        det = population_scope.tie_sensitive_order_scope({
            "has_order_by": True,
            "has_limit": True,
            "order_by_columns": ["created_at", "id"],
            "unique_key_columns": ["id"],
        })
        self.assertEqual(det["status"], "deterministic")
        self.assertIs(det["order_deterministic"], True)
        self.assertIs(det["unique_tie_breaker_present"], True)
        self.assertNotIn("created_at", json.dumps(det))

        unord = population_scope.tie_sensitive_order_scope({"has_order_by": False, "has_limit": True, "limit": 10})
        self.assertEqual(unord["status"], "unordered_limit")
        self.assertIs(unord["order_deterministic"], False)
        self.assertIn("limit_without_order_by", unord["caveats"])

        tie = population_scope.tie_sensitive_order_scope({
            "has_order_by": True,
            "has_limit": True,
            "order_by_columns": ["score"],
            "unique_key_columns": [["tenant_id", "row_id"]],
            "ties_observed": 3,
        })
        self.assertEqual(tie["status"], "tie_sensitive")
        self.assertIs(tie["order_deterministic"], False)
        self.assertIn("tie_breaker_missing", tie["caveats"])
        self.assertIn("observed_ties_at_limit_boundary", tie["caveats"])
        self.assertNotIn("tenant_id", json.dumps(tie))

        und = population_scope.tie_sensitive_order_scope("bad")  # type: ignore[arg-type]
        self.assertEqual(und["status"], "undetermined")

        # Observed ties override unique_tie_breaker_present (e.g. nullable UNIQUE / post-JOIN fanout)
        tie_with_key = population_scope.tie_sensitive_order_scope({
            "has_order_by": True,
            "has_limit": False,
            "order_by_columns": ["id"],
            "unique_key_columns": ["id"],
            "ties_observed": 2,
        })
        self.assertEqual(tie_with_key["status"], "tie_sensitive")
        self.assertIs(tie_with_key["order_deterministic"], False)
        self.assertIn("observed_ties_in_order_by", tie_with_key["caveats"])


class Pg18TemporalAndSnapshotDriftTest(unittest.TestCase):
    def test_doctor_temporal_constraints_version_gating_and_warnings(self):
        pg17_sql = doctor._privileges_sql(170000)
        self.assertIn("temporal_constraints", pg17_sql)
        self.assertIn("child_temporal_constraints", pg17_sql)
        self.assertNotIn("conperiod", pg17_sql)

        pg18_sql = doctor._privileges_sql(180000)
        self.assertIn("conperiod", pg18_sql)

        warnings = doctor.catalog_warnings("orders", {
            "table_exists": True,
            "temporal_constraints": 1,
            "child_temporal_constraints": 2,
        })
        self.assertTrue(any("WITHOUT OVERLAPS" in w for w in warnings))
        self.assertTrue(any("child partition" in w and "conperiod" in w for w in warnings))

    def test_snapshot_watermark_comparison_modes(self):
        base = {
            "schema_version": 1,
            "snapshot_sha256": "a" * 64,
            "schema_count": 1,
            "table_count": 4,
            "tuple_ins": 100,
            "tuple_upd": 10,
            "tuple_del": 5,
        }
        same = runtime_provenance.compare_snapshot_watermarks(base, dict(base))
        self.assertEqual((same["status"], same["drifted"], same["snapshot_changed"]), ("stable", False, False))

        adv = runtime_provenance.compare_snapshot_watermarks(base, {**base, "snapshot_sha256": "b" * 64})
        self.assertEqual((adv["status"], adv["drifted"], adv["snapshot_changed"]), ("snapshot_advanced", False, True))

        drifted = runtime_provenance.compare_snapshot_watermarks(base, {**base, "tuple_ins": 105})
        self.assertEqual((drifted["status"], drifted["drifted"], drifted["delta_ins"]), ("drifted", True, 5))

        reset = runtime_provenance.compare_snapshot_watermarks(base, {**base, "tuple_ins": 0})
        self.assertEqual((reset["status"], reset["reason"]), ("undetermined", "pg_stat_reset_detected"))

        bad = runtime_provenance.compare_snapshot_watermarks({}, base)
        self.assertEqual((bad["status"], bad["drifted"]), ("undetermined", None))
        bad_digest = runtime_provenance.compare_snapshot_watermarks({**base, "snapshot_sha256": "not-hex"}, base)
        self.assertEqual((bad_digest["status"], bad_digest["reason"]), ("undetermined", "invalid_snapshot_digest"))
        bad_neg = runtime_provenance.compare_snapshot_watermarks({**base, "tuple_ins": -1}, base)
        self.assertEqual((bad_neg["status"], bad_neg["reason"]), ("undetermined", "invalid_counter_type"))


class ShaclStaticPreflightTest(unittest.TestCase):
    def _cfg_with_shapes(self, shape_list):
        return SimpleNamespace(
            entities={
                "part": config.Entity("part", "s.part", ["part_id"]),
                "edge": config.Entity("edge", "s.edge", ["parent_id", "child_id"]),
            },
            shapes=shape_list,
        )

    def test_unsatisfiable_bounds_subsumption_duplicates_and_pair_cycles(self):
        clean_cfg = config.load(pgfixture.DEMO_CONFIG)
        clean = shacl_preflight.analyze_shapes(clean_cfg)
        self.assertTrue(clean["passed"])
        self.assertEqual(clean["unsatisfiable_count"], 0)
        self.assertEqual(clean["pair_cycle_count"], 0)

        Shape = config.Shape
        bad_cfg = self._cfg_with_shapes([
            Shape("single_bad", "edge", "qty", min_inclusive=Decimal("10"), max_inclusive=Decimal("5")),
            Shape("strict_eq_bad", "edge", "price", min_exclusive=Decimal("5"), max_inclusive=Decimal("5")),
            Shape("cross_lo", "edge", "weight", min_inclusive=Decimal("20")),
            Shape("cross_hi", "edge", "weight", max_inclusive=Decimal("10")),
            Shape("sub_tight", "edge", "rate", min_inclusive=Decimal("10")),
            Shape("sub_weak", "edge", "rate", min_inclusive=Decimal("0")),
            Shape("warn_only", "edge", "rate", min_inclusive=Decimal("5"), severity="warning"),
            Shape("dup_a", "edge", "dup_col", min_inclusive=Decimal("1")),
            Shape("dup_b", "edge", "dup_col", min_inclusive=Decimal("1")),
            Shape("dup_with_sql", "edge", "dup_col", min_inclusive=Decimal("1"), sql_violation="t.x > 0"),
            Shape("cyc_1", "edge", "", sql_violation="t.a >= t.b"),
            Shape("cyc_2", "edge", "", sql_violation="t.b > t.a"),
        ])
        got = shacl_preflight.analyze_shapes(bad_cfg)
        self.assertFalse(got["passed"])
        self.assertEqual(got["unsatisfiable_count"], 3)
        self.assertEqual(got["pair_cycle_count"], 1)
        self.assertEqual(got["subsumed_count"], 1)
        self.assertEqual(got["duplicate_count"], 1)

    def test_affected_shapes_for_update_and_cli_integration(self):
        Shape = config.Shape
        cfg = self._cfg_with_shapes([
            Shape("s_qty", "edge", "qty", min_exclusive=Decimal("0")),
            Shape("s_ref", "edge", "child_id", class_="part"),
            Shape("s_pair", "edge", "", sql_violation="t.open_qty > t.total_qty"),
            Shape("s_sql", "edge", "", sql_violation="t.flag = 'bad'"),
        ])
        imp_qty = shacl_preflight.affected_shapes_for_update(cfg, "edge", ["qty"])
        self.assertEqual(imp_qty["affected_shape_ids"], ["s_qty", "s_sql"])
        self.assertEqual(imp_qty["unaffected_shape_ids"], ["s_pair", "s_ref"])
        self.assertEqual(imp_qty["conservative_sql_count"], 1)

        imp_part = shacl_preflight.affected_shapes_for_update(cfg, "part", ["part_id"])
        self.assertEqual(imp_part["affected_shape_ids"], ["s_ref"])

        with tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(
                falsify=False, forbid_optimize=False, sql_anti_cheat=False,
                seam_check=False, shacl_preflight=True,
                revisit_before=None, revisit_after=None, fail_on_regression=False,
            )
            res = stage_self_audit.run(config.load(pgfixture.DEMO_CONFIG), args, Path(tmp))
        self.assertEqual(res.status, "pass")
        self.assertEqual([c.id for c in res.checks], ["self_audit:shacl_preflight"])


class RobotExtractEntailmentsTest(unittest.TestCase):
    def test_seed_entailment_diff_and_fake_runner(self):
        seeds = ["https://example.org/ont#Dog", "https://example.org/ont#Animal"]
        ok_diff = {
            "left_only": ["SubClassOf(<https://example.org/ont#Cat> <https://example.org/ont#Animal>)"],
            "right_only": [
                "Declaration(Class(<http://www.w3.org/2002/07/owl#Thing>))",
                "SubClassOf(<https://example.org/ont#Animal> <http://www.w3.org/2002/07/owl#Thing>)",
            ],
        }
        res_ok = robot.seed_entailment_diff(ok_diff, seeds)
        self.assertTrue(res_ok["entailments_preserved"])
        self.assertEqual(res_ok["seed_entailments_lost"], 0)
        self.assertEqual(res_ok["spurious_entailments"], 0)

        lost_diff = {
            "left_only": ["SubClassOf(<https://example.org/ont#Dog> <https://example.org/ont#Animal>)"],
            "right_only": [],
        }
        res_lost = robot.seed_entailment_diff(lost_diff, seeds)
        self.assertFalse(res_lost["entailments_preserved"])
        self.assertEqual(res_lost["seed_entailments_lost"], 1)

        spur_diff = {
            "left_only": [],
            "right_only": ["SubClassOf(<https://example.org/ont#Animal> <https://example.org/ont#Dog>)"],
        }
        res_spur = robot.seed_entailment_diff(spur_diff, seeds)
        self.assertFalse(res_spur["entailments_preserved"])
        self.assertEqual(res_spur["spurious_entailments"], 1)

        def fake_runner(command, **kwargs):
            sub = command[1]
            out = Path(command[command.index("--output") + 1])
            if sub in ("extract", "reason"):
                out.write_text("<owl:Ontology/>", encoding="utf-8")
            elif sub == "diff":
                out.write_text("Ontologies are identical\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        got = robot.extract_and_verify("ont.owl", "STAR", seeds, reasoner="elk", exe="robot", runner=fake_runner)
        self.assertEqual(got["status"], "pass")
        self.assertTrue(got["entailments_preserved"])

        with self.assertRaises(StageError):
            stage_robot.prepare_run(argparse.Namespace(
                other_config=__file__, profile="auto", verify_queries=None,
                extract_method=None, verify_extract=True, report_fail_on=None,
            ), None)


class RudofOracleTest(unittest.TestCase):
    def test_parse_validate_and_shacl12_include_rudof(self):
        sample_json = json.dumps({
            "conforms": False,
            "results": [
                {
                    "focus_node": "<https://example.org/e#alice>",
                    "result_path": "<https://example.org/e#name>",
                    "source_constraint_component": "sh:MinCountConstraintComponent",
                    "severity": "sh:Violation",
                }
            ],
        })
        conforms, tuples = rudof_shacl.parse_json_report(sample_json)
        self.assertFalse(conforms)
        self.assertEqual(tuples, [(
            "https://example.org/e#alice",
            "https://example.org/e#name",
            "http://www.w3.org/ns/shacl#MinCountConstraintComponent",
            "http://www.w3.org/ns/shacl#Violation",
        )])
        with self.assertRaises(ValueError):
            rudof_shacl.parse_json_report("{}")
        with self.assertRaises(ValueError):
            rudof_shacl.parse_json_report('{"conforms":true,"conforms":false}')
        with self.assertRaises(ValueError):
            rudof_shacl.parse_json_report(json.dumps({
                "conforms": False,
                "results": [{"focus_node": {}, "source_constraint_component": "sh:MinCount", "severity": "sh:Violation"}],
            }))
        with self.assertRaises(ValueError):
            rudof_shacl.parse_json_report(json.dumps({
                "conforms": False,
                "results": [{"focus_node": "", "source_constraint_component": "sh:MinCount", "severity": "sh:Violation"}],
            }))

        def fake_runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, sample_json, "")

        got = rudof_shacl.validate("data", "shapes", exe="rudof", runner=fake_runner)
        self.assertEqual(got["status"], "pass")
        self.assertFalse(got["conforms"])
        self.assertEqual(len(got["tuples"]), 1)

        missing = rudof_shacl.validate("data", "shapes", exe="")
        self.assertEqual((missing["status"], missing["reason"]), ("not_run", "rudof_unavailable"))

        with mock.patch.object(rudof_shacl, "executable", return_value=None):
            res_with = shacl12_corpus.run_draft(argparse.Namespace(jena_home=None, include_rudof=True), 30000)
        rudof_checks = [c for c in res_with.checks if ":rudof:" in c.id]
        self.assertEqual(len(rudof_checks), 4)
        self.assertEqual(len(res_with.checks), 20)
        self.assertTrue(all(c.status == "not_run" for c in rudof_checks))

        with self.assertRaises(StageError) as caught:
            shacl_corpus.run(None, argparse.Namespace(timeout_ms=30000, shacl12=False, include_rudof=True), Path("."))
        self.assertEqual(caught.exception.exit_code, EXIT_CONFIG)


class BioqAstroqContractsTest(unittest.TestCase):
    def test_epistemic_transferability_and_evidence_basis_breakdown(self):
        fail_tr = epistemic_audit.verdict_transferability(
            {"status": "fail"}, {"all_checked_agree": False, "counts": {"unexplained_mismatch": 1}}
        )
        self.assertEqual(fail_tr["information_value"], "high")
        self.assertTrue(fail_tr["transfers_across_snapshots"])
        self.assertFalse(fail_tr["comparable_to_external_benchmarks"])

        pass_tr = epistemic_audit.verdict_transferability(
            {"status": "pass"}, {"all_checked_agree": True, "counts": {"unexplained_mismatch": 0}}
        )
        self.assertEqual(pass_tr["information_value"], "snapshot_specific")
        self.assertFalse(pass_tr["transfers_across_snapshots"])

        bd = epistemic_audit.evidence_basis_breakdown({
            "authored_non_empty_pass": 1,
            "authored_zero_row_pass": 0,
            "recomputed_pass": 1,
            "generated_pass": 6,
            "structural_pass": 2,
            "mutation_pass": 0,
        })
        self.assertEqual((bd["own_basis"], bd["via_basis"], bd["total_pass_checks"]), (2, 8, 10))
        self.assertEqual(bd["generated_only_share"], 0.6)
        self.assertTrue(bd["generated_majority_warning"])

        md_lines = epistemic_audit.render_md({
            "wiring_completeness": {
                "complete": True, "wiring_ok": True,
                "expected_stages": ["build"], "included_in_verdict": ["build"], "observed_on_disk": ["build"],
                "unwired_known_optional": [], "unwired_unknown": [], "unclassified_check_ids": [],
            },
            "verdict_basis": {"basis": "PASS:authored+recomputed", "has_independent_evidence": True},
            "discrepancy_triage": {
                "all_checked_agree": True,
                "counts": {"unexplained_mismatch": 0, "needs_confirmation": 0, "explained_or_accepted": 0},
            },
            "tcb_disclosure": {"component_count": 1, "active_components": ["postgresql"]},
            "verdict_transferability": pass_tr,
            "evidence_basis_breakdown": bd,
        })
        md = "\n".join(md_lines)
        self.assertIn("snapshot_specific", md)
        self.assertIn("own_basis=2", md)

    def test_validate_stratum_labels_refuses_unknown_without_echoing_labels(self):
        ok = disagreement.validate_stratum_labels(["north", "south"], ["north", "south", "west"])
        self.assertTrue(ok["valid"])
        self.assertEqual(ok["status"], "valid")

        bad = disagreement.validate_stratum_labels(["north", "SECRET_TYPO_STRATUM"], ["north", "south"])
        self.assertFalse(bad["valid"])
        self.assertEqual(bad["status"], "unknown_stratum_label")
        self.assertEqual(bad["unknown_count"], 1)
        self.assertIn("refuse_vacuous_zero_row_pass", bad["caveats"])
        self.assertNotIn("SECRET_TYPO_STRATUM", json.dumps(bad))

    def test_clustered_null_guard(self):
        clean = disagreement.clustered_null_guard({
            "null_model": "iid", "sample_count": 100, "cluster_count": 100, "autocorrelation_lag1": 0.05,
        })
        self.assertTrue(clean["confident"])
        self.assertEqual(clean["status"], "iid_assumptions_unflagged")

        clustered = disagreement.clustered_null_guard({
            "null_model": "iid", "sample_count": 100, "cluster_count": 10, "autocorrelation_lag1": 0.65,
        })
        self.assertFalse(clustered["confident"])
        self.assertEqual(clustered["status"], "null_model_misspecified")
        self.assertGreater(clustered["design_effect_estimate"], 1.0)
        self.assertIn("shared_cluster_dependence", clustered["caveats"])
        self.assertIn("autocorrelation_exceeds_threshold", clustered["caveats"])

        aware = disagreement.clustered_null_guard({
            "null_model": "block_bootstrap", "sample_count": 100, "cluster_count": 10, "autocorrelation_lag1": 0.65,
        })
        self.assertTrue(aware["confident"])
        self.assertEqual(aware["status"], "dependence_aware_null")

        # Fail closed on invalid explicit non-None fields
        for bad_spec in (
            {"null_model": "iid", "sample_count": 100, "cluster_count": 0},
            {"null_model": "iid", "sample_count": 100, "cluster_count": "bad"},
            {"null_model": "iid", "sample_count": 100, "autocorrelation_lag1": float("nan")},
            {"null_model": "iid", "sample_count": 100, "effective_sample_size": -5},
            {"null_model": "iid", "sample_count": 100, "effective_sample_size": 200},
        ):
            got_bad = disagreement.clustered_null_guard(bad_spec)
            self.assertFalse(got_bad["confident"], bad_spec)
            self.assertEqual(got_bad["status"], "undetermined", bad_spec)

    def test_revisit_diff_and_self_audit_cli(self):
        before = {
            "stage": "verify",
            "checks": [
                {"id": "v1:g1", "status": "pass"},
                {"id": "v1:g2", "status": "fail"},
                {"id": "v1:g3", "status": "pass"},
                {"id": "v1:g4", "status": "not_run"},
            ],
        }
        after = {
            "stage": "verify",
            "checks": [
                {"id": "v1:g1", "status": "pass"},
                {"id": "v1:g2", "status": "pass"},
                {"id": "v1:g3", "status": "fail"},
                {"id": "v1:g4", "status": "fail"},
                {"id": "v1:g5", "status": "pass"},
            ],
        }
        diff = disagreement.revisit_diff(before, after)
        self.assertEqual(diff["status"], "regressed")
        self.assertTrue(diff["regressed"])
        self.assertTrue(diff["new_findings_revealed"])
        self.assertEqual(diff["counts"]["unchanged"], 1)
        self.assertEqual(diff["counts"]["vanished"], 1)
        self.assertEqual(diff["counts"]["appeared"], 1)
        self.assertEqual(diff["counts"]["revealed"], 2)
        self.assertEqual(diff["counts"]["revealed_fail"], 1)
        self.assertEqual(diff["counts"]["revealed_pass"], 1)

        # Duplicate check IDs are rejected as invalid_input
        dup_doc = {"stage": "verify", "checks": [{"id": "v1:g1", "status": "pass"}, {"id": "v1:g1", "status": "fail"}]}
        self.assertEqual(disagreement.revisit_diff(dup_doc, after)["status"], "invalid_input")

        # CLI self-audit --revisit-before / --revisit-after
        with tempfile.TemporaryDirectory() as tmp:
            p_before = Path(tmp) / "before.json"
            p_after = Path(tmp) / "after.json"
            p_before.write_text(json.dumps(before), encoding="utf-8")
            p_after.write_text(json.dumps(after), encoding="utf-8")
            out_dir = Path(tmp) / "out"
            rc = sxc.main([
                "self-audit", "--revisit-before", str(p_before),
                "--revisit-after", str(p_after), "--fail-on-regression",
                "--out", str(out_dir), "--quiet",
            ])
            self.assertEqual(rc, 1)
            result_doc = json.loads((out_dir / "self_audit" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result_doc["checks"][0]["id"], "self_audit:revisit_diff")
            self.assertEqual(result_doc["checks"][0]["status"], "fail")


@unittest.skipUnless(pgfixture.available() or FULLSTACK, "PostgreSQL test server not provisioned")
class LivePgV0550Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not pgfixture.available():
            raise AssertionError("SXC_TEST_ADMIN_DSN must be set under FULLSTACK")
        cls.pg = pgfixture.PgFixture("sxc_t_v0550").setup()

    @classmethod
    def tearDownClass(cls):
        cls.pg.teardown()

    def test_live_valscope_epsc_radar_and_snapshot_watermark(self):
        conn = self.pg.check_conn()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tlp_spec_path = Path(tmp) / "vs.json"
                tlp_spec_path.write_text(json.dumps({
                    "schema_version": 1,
                    "scenario": "nulls",
                    "relation_sql": "SELECT part_id, qty FROM stock",
                    "predicate_sql": "qty > 0",
                    "aggregate": {"function": "sum", "column": "qty"},
                }), encoding="utf-8")
                tlp_spec = tlp.load_spec(tlp_spec_path)
                case = tlp.make_replay(tlp_spec, 7, 0, oracle="valscope")
                ans = tlp.evaluate(conn, case["tables"], tlp_spec, 10000, oracle="valscope")
                self.assertTrue(ans["equal"])

                pc_spec_path = Path(tmp) / "pc.json"
                pc_spec_path.write_text(json.dumps(_pc_spec()), encoding="utf-8")
                pc_spec = plan_compare.load_spec(pc_spec_path)
                plan_compare._setup(conn, pc_spec, 5000, create_raw=True)
                pc_st, pc_det = plan_compare.evaluate_prepared_cache(conn, pc_spec, 5000, setup=False)
                self.assertEqual(pc_st, "pass", pc_det)
                self.assertTrue(pc_det["multiset_equal"])
                rm_st, rm_det = plan_compare.evaluate_raw_metadata(conn, pc_spec, 5000, setup=False)
                self.assertEqual(rm_st, "pass", rm_det)
                self.assertTrue(rm_det["multiset_equal"])

                wm1 = runtime_provenance.capture_snapshot_watermark(conn, ["sxc_demo"])
                self.assertGreater(wm1["table_count"], 0)
                wm2 = runtime_provenance.capture_snapshot_watermark(conn, ["sxc_demo"])
                cmp_res = runtime_provenance.compare_snapshot_watermarks(wm1, wm2)
                self.assertIn(cmp_res["status"], ("stable", "snapshot_advanced"))
                self.assertIs(cmp_res["drifted"], False)
        finally:
            conn.close()


if os.environ.get("SXC_TEST_ROBOT_JAR") or FULLSTACK:
    class LiveRobotExtractEntailmentsTest(unittest.TestCase):
        @staticmethod
        def run_jar(command, **kwargs):
            jar = Path(os.environ["SXC_TEST_ROBOT_JAR"]).resolve(strict=True)
            java = os.environ.get("SXC_JAVA") or "java"
            return subprocess.run([java, "-jar", str(jar), *command[1:]], **kwargs)

        def test_extract_and_verify_preserves_seed_entailments(self):
            with tempfile.TemporaryDirectory() as tmp:
                ont = Path(tmp) / "ont.owl"
                ont.write_text(
                    "@prefix : <https://example.org/ont#> .\n"
                    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
                    "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
                    "<https://example.org/ont> a owl:Ontology .\n"
                    ":Living a owl:Class .\n"
                    ":Animal a owl:Class ; rdfs:subClassOf :Living .\n"
                    ":Dog a owl:Class ; rdfs:subClassOf :Animal .\n"
                    ":Plant a owl:Class ; rdfs:subClassOf :Living .\n",
                    encoding="utf-8",
                )
                seeds = ["https://example.org/ont#Dog", "https://example.org/ont#Animal"]
                got = robot.extract_and_verify(
                    str(ont), "STAR", seeds, reasoner="elk", exe="robot", runner=self.run_jar,
                )
                self.assertEqual(got["status"], "pass", got["reason"])
                self.assertTrue(got["entailments_preserved"], got)
                self.assertEqual(got["seed_entailments_lost"], 0)
                self.assertEqual(got["spurious_entailments"], 0)


if __name__ == "__main__":
    unittest.main()
