"""v0.60.0 tests: pgvector function/CTE scan, tail-recall and boundary diagnostics,
compare truncation/build provenance, epistemic audit guards, and offline contracts.

All tests are pure Python (zero database, network or external tools) and never skip,
so both the unit matrix and the no-skip integration job execute every test.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import compare, config, cube_run, disagreement, epistemic_audit, evidence as kinds, pgvector_defaults, report
from semantic_crosscheck.result import EXIT_CONFIG, Result, StageError, inputs_fingerprint


def _pg_fixture(hnsw_setting="off", hnsw_source="database", probes_setting="1", probes_source="database"):
    return {
        "version": 1,
        "extversion": "1.0.0",
        "settings": {
            "hnsw.iterative_scan": {"setting": hnsw_setting, "source": hnsw_source},
            "ivfflat.probes": {"setting": probes_setting, "source": probes_source},
        },
    }


def _gold_stub():
    return SimpleNamespace(
        id="g_trunc",
        key=["k"],
        map={"k": "c.k", "v": "c.v"},
        zero_if_null=[],
        sql_path=lambda _cfg: Path("unused.sql"),
    )


class PgvectorSqlScanV0600Test(unittest.TestCase):
    def test_function_form_and_non_materialized_cte_scans(self):
        sql = (
            "SELECT id FROM items WHERE l2_distance(embedding, '[1,2,3]') < 5 "
            "ORDER BY l2_distance(embedding, '[1,2,3]') LIMIT 5;\n"
            "SELECT id FROM items WHERE 0.25 >= public.cosine_distance(embedding, normalize($1));\n"
            "WITH cand AS (\n"
            "  SELECT id, embedding <-> '[1,2,3]' AS dist FROM items\n"
            ")\n"
            "SELECT id FROM cand WHERE dist < 4 ORDER BY dist LIMIT 10;\n"
            "WITH safe_m AS MATERIALIZED (\n"
            "  SELECT id, embedding <-> '[1,2,3]' AS dist FROM items\n"
            ")\n"
            "SELECT id FROM safe_m WHERE dist < 4 ORDER BY dist LIMIT 10;\n"
            "WITH no_alias AS (\n"
            "  SELECT id, embedding <-> '[1,2,3]' FROM items AS t\n"
            ")\n"
            "SELECT id FROM no_alias WHERE t < 4;\n"
            "SELECT id FROM items ORDER BY cosine_distance(embedding, $1) LIMIT 5;\n"
        )
        scanned = pgvector_defaults._scan_distance_filters(sql)
        self.assertEqual(scanned["function_filters"], 2)
        self.assertEqual(scanned["non_materialized_cte_filters"], 1)
        self.assertEqual(scanned["operator_filters"], 0)
        self.assertEqual(scanned["lines"], [1, 2, 6])
        self.assertEqual(scanned["high_risk"], [1, 6])

        res = pgvector_defaults.evaluate(_pg_fixture(), [sql], fail_on_warning=True)
        self.assertEqual(res.status, "fail")
        chk = next(c for c in res.checks if c.id == "pgvector:distance_filter")
        self.assertEqual(chk.detail["function_filters"], 2)
        self.assertEqual(chk.detail["non_materialized_cte_filters"], 1)
        self.assertNotIn("safe_m", json.dumps(res.to_dict()))
        self.assertNotIn("normalize", json.dumps(res.to_dict()))

    def test_not_materialized_cte_explicit_keyword_flagged(self):
        sql = (
            "WITH c AS NOT MATERIALIZED ("
            "SELECT id, l1_distance(v, $1) AS score FROM t"
            ") SELECT id FROM c WHERE score <= 3 ORDER BY score FETCH FIRST 5 ROWS ONLY;\n"
        )
        scanned = pgvector_defaults._scan_distance_filters(sql)
        self.assertEqual(scanned["non_materialized_cte_filters"], 1)
        self.assertEqual(scanned["lines"], [1])
        self.assertEqual(scanned["high_risk"], [1])

    def test_audit_regressions_quoted_ids_cte_where_bounds_cast_and_linear_time(self):
        # M1.1: double-quoted identifiers and reversed schema-qualified function call
        sql_quoted = (
            'SELECT id FROM items WHERE 5 > "public"."l2_distance"(embedding, \'[1,2,3]\');\n'
            'WITH "cand" AS (SELECT id, CAST(embedding <-> \'[1,2,3]\' AS float8) AS "dist", '
            'ROUND(l2_distance(embedding, $1), 2) AS rounded_d FROM items)\n'
            'SELECT id FROM "cand" WHERE "dist" < 4 ORDER BY "dist" LIMIT 5;\n'
        )
        sc_q = pgvector_defaults._scan_distance_filters(sql_quoted)
        self.assertEqual(sc_q["function_filters"], 1)
        self.assertEqual(sc_q["non_materialized_cte_filters"], 1)
        self.assertEqual(sc_q["lines"], [1, 3])
        self.assertEqual(sc_q["high_risk"], [3])

        # M1.2: CTE WHERE does not bleed into outer WHERE (no false positive on line 2)
        sql_bleed = (
            "WITH filtered AS (\n"
            "  SELECT id, embedding FROM items WHERE active = true\n"
            ")\n"
            "SELECT id FROM filtered WHERE l2_distance(embedding, $1) < 5 "
            "ORDER BY l2_distance(embedding, $1) LIMIT 5;\n"
        )
        sc_b = pgvector_defaults._scan_distance_filters(sql_bleed)
        self.assertEqual(sc_b["lines"], [4])
        self.assertEqual(sc_b["function_filters"], 1)

        # M1.4: earlier CTE WHERE must not match a later CTE's alias
        sql_order = (
            "WITH a AS (SELECT id FROM t WHERE dist < 4),\n"
            "     b AS (SELECT id, embedding <-> $1 AS dist FROM t)\n"
            "SELECT * FROM a JOIN b USING (id);\n"
        )
        sc_o = pgvector_defaults._scan_distance_filters(sql_order)
        self.assertEqual(sc_o["lines"], [])

        # B3: linear-time behavior on adversarial long inputs (no quadratic ReDoS)
        t0 = time.monotonic()
        pgvector_defaults._scan_distance_filters("SELECT " + ("a" * 30_000) + " FROM t;")
        pgvector_defaults._scan_distance_filters(
            "WITH c AS (SELECT " + ("embedding <-> $1 + " * 500) + "0 FROM t) SELECT * FROM c;"
        )
        self.assertLess(time.monotonic() - t0, 2.0)

        # Minor 1: unclosed SQL comment/string/NUL raises StageError(EXIT_CONFIG)
        for bad_sql in ("SELECT /* unclosed", "SELECT 'unclosed", "SELECT \x00"):
            with self.assertRaises(StageError) as ctx:
                pgvector_defaults._scan_distance_filters(bad_sql)
            self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)


class PgvectorTailRecallAndBoundaryTest(unittest.TestCase):
    def test_tail_masked_by_mean_and_low_selectivity(self):
        # 9 perfect queries + 1 zero-hit low-selectivity query -> mean 0.90 >= 0.90, p10 0.0 < 0.50
        queries = [
            {"exact_ids": ["SECRET_A", "SECRET_B"], "ann_ids": ["SECRET_A", "SECRET_B"], "filter_selectivity": 0.5}
            for _ in range(9)
        ]
        queries.append(
            {"exact_ids": ["SECRET_X", "SECRET_Y"], "ann_ids": ["MISS_1", "MISS_2"], "filter_selectivity": 0.02}
        )
        recall_doc = {"version": 1, "k": 2, "queries": queries}
        stats = pgvector_defaults.evaluate_tail_recall(recall_doc, min_mean_recall=0.9, min_tail_recall=0.5)
        self.assertEqual(stats["queries_evaluated"], 10)
        self.assertEqual(stats["mean_recall"], 0.9)
        self.assertEqual(stats["p10_recall"], 0.0)
        self.assertEqual(stats["min_recall"], 0.0)
        self.assertTrue(stats["tail_masked_by_mean"])
        self.assertEqual(stats["zero_hit_queries"], 1)
        self.assertEqual(stats["low_selectivity_queries"], 1)
        self.assertEqual(stats["low_selectivity_under_recall"], 1)
        self.assertNotIn("SECRET_", json.dumps(stats))

        res_warn = pgvector_defaults.evaluate(_pg_fixture(), [], recall_fixture=recall_doc)
        self.assertEqual(res_warn.status, "pass")
        self.assertTrue(any("tail recall masked by mean" in line for line in res_warn.not_proven))
        self.assertNotIn("SECRET_", json.dumps(res_warn.to_dict()))

        res_strict = pgvector_defaults.evaluate(_pg_fixture(), [], recall_fixture=recall_doc, fail_on_warning=True)
        self.assertEqual(res_strict.status, "fail")
        chk = next(c for c in res_strict.checks if c.id == "pgvector:tail_recall")
        self.assertEqual(chk.status, "fail")

    def test_vacuous_truncated_and_duplicate_ids_fail_closed(self):
        all_vacuous = {"version": 1, "k": 5, "queries": [{"exact_ids": [], "ann_ids": []}]}
        res_vac = pgvector_defaults.evaluate(_pg_fixture(), [], recall_fixture=all_vacuous)
        chk_vac = next(c for c in res_vac.checks if c.id == "pgvector:tail_recall")
        self.assertEqual(chk_vac.status, "not_run")
        self.assertEqual(chk_vac.detail["reason"], "no_nonvacuous_queries")

        trunc_doc = {
            "version": 1,
            "k": 2,
            "queries": [{"exact_ids": [1, 2], "ann_ids": [1, 2], "truncated": True}],
        }
        res_trunc = pgvector_defaults.evaluate(_pg_fixture(), [], recall_fixture=trunc_doc, fail_on_warning=False)
        chk_trunc = next(c for c in res_trunc.checks if c.id == "pgvector:tail_recall")
        self.assertEqual(chk_trunc.status, "fail")
        self.assertEqual(chk_trunc.detail["truncated_queries"], 1)

        dup_doc = {
            "version": 1,
            "k": 2,
            "queries": [{"exact_ids": [1, 2], "ann_ids": [1, 1]}],
        }
        res_dup = pgvector_defaults.evaluate(_pg_fixture(), [], recall_fixture=dup_doc, fail_on_warning=False)
        chk_dup = next(c for c in res_dup.checks if c.id == "pgvector:tail_recall")
        self.assertEqual(chk_dup.status, "fail")
        self.assertEqual(chk_dup.detail["duplicate_id_queries"], 1)

    def test_boundary_invariants_and_cli_execution(self):
        recall_doc = {
            "version": 1,
            "k": 2,
            "metric": "cosine",
            "queries": [
                {"exact_ids": [1, 2], "ann_ids": [1, 2], "query_vector": [0.0, 0.0, 0.0], "vector_type": "vector"},
                {"exact_ids": [1, 2], "ann_ids": [1, 2], "query_vector": [0.5, 0.5, 0.5], "vector_type": "vector"},
                {"exact_ids": [1, 2], "ann_ids": [1, 2], "query_vector": [70000.0, 1.0, 2.0], "vector_type": "halfvec"},
            ],
        }
        b_stats = pgvector_defaults.evaluate_boundary_invariants(recall_doc)
        self.assertIsNotNone(b_stats)
        self.assertEqual(b_stats["zero_norm_cosine"], 1)
        self.assertEqual(b_stats["degenerate_near_zero_norm"], 1)
        self.assertEqual(b_stats["constant_vectors"], 2)  # [0,0,0] and [0.5,0.5,0.5]
        self.assertEqual(b_stats["halfvec_overflow"], 1)
        self.assertFalse(b_stats["has_structural_error"])
        self.assertTrue(b_stats["has_boundary_warning"])

        dim_mismatch = {
            "version": 1,
            "k": 1,
            "queries": [
                {"exact_ids": [1], "ann_ids": [1], "query_vector": [1.0, 2.0]},
                {"exact_ids": [1], "ann_ids": [1], "query_vector": [1.0, 2.0, 3.0]},
            ],
        }
        res_dim = pgvector_defaults.evaluate(_pg_fixture(), [], recall_fixture=dim_mismatch)
        chk_dim = next(c for c in res_dim.checks if c.id == "pgvector:boundary_invariants")
        self.assertEqual(chk_dim.status, "fail")
        self.assertEqual(chk_dim.detail["dimension_mismatch"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            show_p = root / "show.json"
            recall_p = root / "recall.json"
            out_dir = root / "out"
            show_p.write_text(json.dumps(_pg_fixture()), encoding="utf-8")
            recall_p.write_text(json.dumps(recall_doc), encoding="utf-8")
            rc = sxc.main([
                "pgvector-defaults", "--show", str(show_p), "--recall", str(recall_p),
                "--min-mean-recall", "0.9", "--min-tail-recall", "0.5",
                "--fail-on-warning", "--out", str(out_dir), "--quiet",
            ])
            self.assertEqual(rc, 1)
            result_doc = json.loads((out_dir / "pgvector_defaults" / "result.json").read_text(encoding="utf-8"))
            by_id = {c["id"]: c for c in result_doc["checks"]}
            self.assertEqual(by_id["pgvector:tail_recall"]["status"], "pass")
            self.assertEqual(by_id["pgvector:boundary_invariants"]["status"], "fail")
            self.assertNotIn("70000", json.dumps(result_doc))

            # Aliasing --recall to pgvector_defaults/result.json must be refused before execution.
            alias_target = out_dir / "pgvector_defaults" / "result.json"
            rc_alias = sxc.main([
                "pgvector-defaults", "--show", str(show_p), "--recall", str(alias_target),
                "--out", str(out_dir), "--quiet",
            ])
            self.assertEqual(rc_alias, EXIT_CONFIG)

            # Duplicate JSON key in recall fixture is rejected fail-closed.
            dup_json = root / "dup.json"
            dup_json.write_text('{"version": 1, "k": 1, "k": 2, "queries": []}', encoding="utf-8")
            with self.assertRaises(StageError) as ctx:
                pgvector_defaults._load_recall_fixture(dup_json)
            self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)

            # B1: CLI usage failure must NEVER delete or overwrite --sql or --allowlist aliasing result.json.
            sql_target = out_dir / "pgvector_defaults" / "result.json"
            sentinel_sql = "-- SENTINEL_DO_NOT_OVERWRITE\nSELECT 1;\n"
            sql_target.write_text(sentinel_sql, encoding="utf-8")
            buf_err = io.StringIO()
            with contextlib.redirect_stderr(buf_err):
                rc_bad_usage = sxc.main([
                    "pgvector-defaults", "--show", str(show_p), "--sql", str(sql_target),
                    "--out", str(out_dir), "--min-mean-recall", "not-a-float", "--quiet",
                ])
            self.assertEqual(rc_bad_usage, EXIT_CONFIG)
            self.assertEqual(sql_target.read_text(encoding="utf-8"), sentinel_sql)

            # B2: pgvector-defaults never leaks local filesystem paths to stdout/stderr.
            buf_out = io.StringIO()
            with contextlib.redirect_stdout(buf_out):
                rc_ok = sxc.main(["pgvector-defaults", "--show", str(show_p), "--out", str(root / "secret_dir")])
            self.assertEqual(rc_ok, 0)
            self.assertNotIn("secret_dir", buf_out.getvalue())
            self.assertNotIn(str(root), buf_out.getvalue())

    def test_audit_regressions_version_bool_unrounded_threshold_and_dim_counts(self):
        # M3.1: version must be exact int 1 (reject bool True and float 1.0)
        for bad_ver in (True, 1.0, "1"):
            with self.assertRaises(StageError):
                pgvector_defaults.evaluate_tail_recall(
                    {"version": bad_ver, "k": 1, "queries": [{"exact_ids": [1], "ann_ids": [1]}]}
                )

        # M3.2: unrounded recall 2/3 < 0.6666668 must fail under --fail-on-warning
        two_thirds = {
            "version": 1, "k": 3,
            "queries": [{"exact_ids": [1, 2, 3], "ann_ids": [1, 2, 9]}],
        }
        res_unr = pgvector_defaults.evaluate(
            _pg_fixture(), [], recall_fixture=two_thirds,
            min_mean_recall=0.6666668, min_tail_recall=0.5, fail_on_warning=True,
        )
        self.assertEqual(res_unr.status, "fail")
        chk_unr = next(c for c in res_unr.checks if c.id == "pgvector:tail_recall")
        self.assertTrue(chk_unr.detail["mean_below_threshold"])

        # M3.3: every mismatched vector counted (not only the first distinct wrong length)
        three_bad = {
            "version": 1, "k": 1, "dimension": 3,
            "queries": [
                {"exact_ids": [1], "ann_ids": [1], "dimension": 3, "query_vector": [1.0, 2.0]},
                {"exact_ids": [1], "ann_ids": [1], "dimension": 3, "query_vector": [3.0, 4.0]},
                {"exact_ids": [1], "ann_ids": [1], "dimension": 3, "query_vector": [5.0, 6.0]},
            ],
        }
        b_three = pgvector_defaults.evaluate_boundary_invariants(three_bad)
        self.assertEqual(b_three["dimension_mismatch"], 3)

        # Minor 1: invalid bit coordinates, explicit null metric, invalid filter_selectivity on vacuous query
        bit_bad = {
            "version": 1, "k": 1, "vector_type": "bit",
            "queries": [{"exact_ids": [1], "ann_ids": [1], "query_vector": [0, 2, 1]}],
        }
        b_bit = pgvector_defaults.evaluate_boundary_invariants(bit_bad)
        self.assertEqual(b_bit["invalid_bit_vectors"], 1)
        self.assertTrue(b_bit["has_structural_error"])
        with self.assertRaises(StageError):
            pgvector_defaults.evaluate_boundary_invariants(
                {"version": 1, "k": 1, "queries": [{"exact_ids": [1], "ann_ids": [1], "metric": None}]}
            )
        with self.assertRaises(StageError):
            pgvector_defaults.evaluate_tail_recall(
                {"version": 1, "k": 1, "queries": [{"exact_ids": [], "ann_ids": [], "filter_selectivity": 2.0}]}
            )


class CompareTruncationAndBuildProvenanceTest(unittest.TestCase):
    def test_default_compare_rows_keys_unchanged(self):
        gold = _gold_stub()
        out = compare.compare_rows(gold, [{"k": 1, "v": 10}], [{"k": 1, "v": 10}])
        self.assertTrue(out["pass"])
        self.assertNotIn("truncated", out)
        self.assertNotIn("build_provenance", out)

    def test_truncation_and_build_provenance_fail_closed(self):
        gold = _gold_stub()
        trunc = compare.compare_rows(
            gold, [{"k": 1, "v": 10}], [{"k": 1, "v": 10}],
            gold_truncated=True,
        )
        self.assertFalse(trunc["pass"])
        self.assertTrue(trunc["truncated"])
        self.assertEqual(trunc["truncated_sides"], ["gold"])

        aligned = compare.compare_rows(
            gold, [{"k": 1, "v": 10}], [{"k": 1, "v": 10}],
            gold_table_builds={"secret_orders": "build_20261220"},
            cube_table_builds={"secret_orders": "build_20261220"},
        )
        self.assertTrue(aligned["pass"])
        self.assertTrue(aligned["build_provenance"]["aligned"])
        self.assertEqual(aligned["build_provenance"]["shared_tables"], 1)
        self.assertNotIn("secret_orders", json.dumps(aligned))
        self.assertNotIn("build_20261220", json.dumps(aligned))

        mismatched = compare.compare_rows(
            gold, [{"k": 1, "v": 10}], [{"k": 1, "v": 10}],
            gold_table_builds={"secret_orders": "build_old"},
            cube_table_builds={"secret_orders": "build_new"},
        )
        self.assertFalse(mismatched["pass"])
        self.assertTrue(mismatched["build_mismatch"])
        self.assertEqual(mismatched["build_provenance"]["mismatches"], 1)

        # Minor 2: trimmed-key mismatch caught and non-bool truncation flag rejected
        padded = compare.compare_rows(
            gold, [{"k": 1, "v": 10}], [{"k": 1, "v": 10}],
            gold_table_builds={"orders": "b1", "items": "b_old"},
            cube_table_builds={"orders": "b1", " items ": "b_new"},
        )
        self.assertFalse(padded["pass"])
        self.assertEqual(padded["build_provenance"]["mismatches"], 1)
        with self.assertRaises(ValueError):
            compare.compare_rows(gold, [], [], gold_truncated=None)  # type: ignore[arg-type]

    def test_gold_row_limit_error_detail(self):
        err = compare.GoldRowLimitError("SECRET_ROW_VALUE")
        det = compare.error_detail(err)
        self.assertEqual(det, {"error": "GoldRowLimitError", "gold": "row_limit", "truncated": True})
        self.assertNotIn("SECRET_ROW_VALUE", json.dumps(det))

    def test_gold_rows_enforces_max_rows_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            sql_file = Path(tmp) / "g.sql"
            sql_file.write_text("SELECT 1 AS k, 10 AS v\n", encoding="utf-8")
            gold = SimpleNamespace(
                id="g_lim", key=["k"], map={"k": "c.k", "v": "c.v"},
                zero_if_null=[], sql_path=lambda _cfg: sql_file,
            )
            cfg = SimpleNamespace(source=SimpleNamespace(statement_timeout_ms=5000))

            class _FakePS:
                columns = [{"name": "k"}, {"name": "v"}]

                def run(self, **_params):
                    return [(1, 10), (2, 20)]

                def close(self):
                    pass

            class _FakeConn:
                def run(self, _sql):
                    return []

                def prepare(self, _sql):
                    return _FakePS()

            rows = compare.gold_rows(_FakeConn(), cfg, gold, {}, max_rows=3)
            self.assertEqual(len(rows), 2)
            with self.assertRaises(compare.GoldRowLimitError):
                compare.gold_rows(_FakeConn(), cfg, gold, {}, max_rows=2)
            with self.assertRaises(ValueError):
                compare.gold_rows(_FakeConn(), cfg, gold, {}, max_rows=0)


class EpistemicAuditV0600Test(unittest.TestCase):
    def test_optional_v056_v059_stages_and_truncated_or_degenerate_passes(self):
        self.assertTrue({"morph_kgc", "odcs", "pgvector_defaults"} <= epistemic_audit.KNOWN_OPTIONAL_DISK_STAGES)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gold.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8")
            cfg_path = root / "crosscheck.toml"
            cfg_path.write_text(
                'version = 1\n[source]\nschemas = ["sxc_demo"]\n'
                '[entities.part]\ntable = "sxc_demo.part"\nkey = ["part_id"]\n'
                '[entities.edge]\ntable = "sxc_demo.edge"\nkey = ["parent_id", "child_id"]\n'
                '[hierarchies.bom]\nedge = "edge"\nnode = "part"\nparent = "parent_id"\nchild = "child_id"\nquantity = "qty"\n'
                '[[gold]]\nid = "g1"\nsql = "gold.sql"\nkey = ["qty"]\n'
                'cube_query = { measures = ["bom_closure.qty"] }\nmap = { qty = "bom_closure.qty" }\n',
                encoding="utf-8",
            )
            cfg = config.load(cfg_path)
            out = root / "out"
            out.mkdir()
            fp = inputs_fingerprint(cfg)
            rt = cube_run.runtime_facts(cfg.cube.version)

            def write_stage(stage, checks, started, finished, inputs=None, ev=None):
                r = Result(stage, started_at=started, finished_at=finished, inputs=dict(inputs or {}))
                for cid, st, det in checks:
                    r.add(cid, st, "", **det)
                if ev is not None:
                    r.evidence = ev
                d = out / stage
                d.mkdir(parents=True, exist_ok=True)
                (d / "result.json").write_text(json.dumps(r.to_dict(), indent=1) + "\n", encoding="utf-8")

            ev = {
                "schema_version": 1, "rule_version": kinds.RULE_VERSION, "mode": "disclose", "scope": "full",
                "gold": [{"id": "g1", "kind": "authored", "generated_text": [], "lineage": "no_observed_dependency"}],
                "mutation": {
                    "operators_selected": len(kinds.MUTATION_OPERATORS), "operators_not_selected": [],
                    "killed_authored": 0, "killed_generated_only": 0, "unattributed": 0, "accepted": 0,
                    "survived": 0, "not_judged": 0, "equivalent": 0, "not_applicable": 0, "generated_only": [],
                },
                "facets": [], "facets_reason": "", "zero_row_checks": [],
                "empty_stratum_zero_row_checks": [], "gold_no_rows": [],
            }
            write_stage("build", [("closure:bom", "pass", {})], "2026-12-20T00:00:00+0000", "2026-12-20T00:00:01+0000", fp)
            write_stage("cube", [("cube:model", "pass", {}), ("cube:meta", "pass", dict(rt))],
                        "2026-12-20T00:00:02+0000", "2026-12-20T00:00:03+0000", fp)
            write_stage("verify", [("v1:g1", "pass", {"empty": False, "truncated": True, "degenerate_input": True})],
                        "2026-12-20T00:00:04+0000", "2026-12-20T00:00:05+0000", fp, ev)
            write_stage("pgvector_defaults", [("pgvector:hnsw_iterative_scan", "pass", {})],
                        "2026-12-20T00:00:06+0000", "2026-12-20T00:00:07+0000")
            write_stage("odcs", [("odcs:export", "pass", {})],
                        "2026-12-20T00:00:06+0000", "2026-12-20T00:00:07+0000")

            res = report.run(cfg, SimpleNamespace(require_doctor=False, permitted_assumptions=None, epistemic_audit=True), out)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(res.status, "pass")
            ep = summary["epistemic_audit"]
            self.assertEqual(ep["wiring_completeness"]["unwired_unknown"], [])
            self.assertEqual(ep["wiring_completeness"]["unwired_known_optional"], ["odcs", "pgvector_defaults"])
            self.assertIsNone(ep["discrepancy_triage"]["all_checked_agree"])
            reasons = {item["reason"] for item in ep["discrepancy_triage"]["needs_confirmation"]}
            self.assertIn("truncated_result_pass", reasons)
            self.assertIn("degenerate_input_pass", reasons)


class DisagreementV0600ContractsAndSelfAuditCliTest(unittest.TestCase):
    def test_representation_provenance_audit(self):
        healthy = disagreement.representation_provenance_audit({
            "vectors": [[1.0, 2.0, 3.0], [2.5, -1.0, 0.5]],
            "weights_loaded": True,
            "checkpoint_sha256": "a" * 64,
        })
        self.assertEqual(healthy["status"], "healthy")
        self.assertTrue(healthy["healthy"])
        self.assertTrue(healthy["checkpoint_bound"])

        uninit = disagreement.representation_provenance_audit({
            "vectors": [[1e-13, -1e-13, 0.0], [0.0, 1e-14, 0.0]],
        })
        self.assertEqual(uninit["status"], "uninitialized")
        self.assertEqual(uninit["zero_norm_vectors"], 2)

        unloaded = disagreement.representation_provenance_audit({
            "vectors": [[1.0, 2.0], [3.0, 4.0]],
            "weights_loaded": False,
        })
        self.assertEqual(unloaded["status"], "uninitialized")
        self.assertIn("weights_not_loaded", unloaded["caveats"])

        collapsed = disagreement.representation_provenance_audit({
            "vectors": [[1.0, 2.0], [1.0, 2.0]],
        })
        self.assertEqual(collapsed["status"], "degenerate")
        self.assertTrue(collapsed["collapsed_feature_spread"])

        bad_dim = disagreement.representation_provenance_audit({
            "vectors": [[1.0, 2.0], [1.0, 2.0, 3.0]],
        })
        self.assertEqual(bad_dim["status"], "invalid_input")
        self.assertIn("dimension_mismatch", bad_dim["caveats"])

    def test_control_balance_audit(self):
        balanced = disagreement.control_balance_audit({
            "seed": 42,
            "targets_requested": 100,
            "targets_matched": 100,
            "candidates_per_target": {"min": 5, "median": 12, "max": 30},
            "balance": {
                "SECRET_COVARIATE_MAG": {
                    "targets_mean": 10.0, "controls_mean": 10.04,
                    "targets_std": 1.0, "controls_std": 1.0,
                    "tolerance": 0.1, "tolerance_kind": "standardized",
                },
                "SECRET_RAW_SERIES": {
                    "targets": [1.0, 2.0, 3.0, 4.0],
                    "controls": [1.05, 1.95, 3.05, 3.95],
                    "tolerance": 0.1, "tolerance_kind": "standardized",
                },
            },
        })
        self.assertEqual(balanced["status"], "balanced")
        self.assertTrue(balanced["balanced"])
        self.assertTrue(balanced["seeded"])
        self.assertEqual(balanced["covariates_checked"], 2)
        self.assertNotIn("SECRET_", json.dumps(balanced))

        imbalanced = disagreement.control_balance_audit({
            "balance": {
                "g_mag": {
                    "targets_mean": 10.0, "controls_mean": 12.0,
                    "targets_std": 1.0, "controls_std": 1.0,
                    "tolerance": 0.1, "tolerance_kind": "standardized",
                },
            },
        })
        self.assertEqual(imbalanced["status"], "imbalanced")
        self.assertFalse(imbalanced["seeded"])
        self.assertIn("unseeded_sampling", imbalanced["caveats"])
        self.assertIn("covariate_imbalance", imbalanced["caveats"])

        shortfall = disagreement.control_balance_audit({
            "seed": 1,
            "shortfall": 3,
            "balance": {"c": {"targets_mean": 1.0, "controls_mean": 1.0, "targets_std": 1.0, "controls_std": 1.0}},
        })
        self.assertEqual(shortfall["status"], "shortfall")
        self.assertEqual(shortfall["shortfall"], 3)

        thin = disagreement.control_balance_audit({
            "seed": 1,
            "candidates_per_target": {"min": 0, "median": 2, "max": 5},
            "balance": {"c": {"targets_mean": 1.0, "controls_mean": 1.0, "targets_std": 1.0, "controls_std": 1.0}},
        })
        self.assertEqual(thin["status"], "underpowered")
        self.assertTrue(thin["thin_pool"])

        bad = disagreement.control_balance_audit({"seed": "bad", "balance": {"c": {"targets_mean": 1, "controls_mean": 1, "targets_std": 1, "controls_std": 1}}})
        self.assertEqual(bad["status"], "undetermined")

        # B4: overflow/underflow safety (never fail-open "balanced", never NaN/Inf JSON, never uncaught OverflowError)
        huge_imbalance = disagreement.control_balance_audit({
            "seed": 1,
            "balance": {"c": {"targets_mean": 1e205, "controls_mean": 0.0, "targets_std": 1e200, "controls_std": 1e200}},
        })
        self.assertEqual(huge_imbalance["status"], "imbalanced")
        self.assertFalse(huge_imbalance["balanced"])
        self.assertEqual(huge_imbalance["max_abs_smd"], 100000.0)

        tiny_balanced = disagreement.control_balance_audit({
            "seed": 1,
            "balance": {"c": {"targets_mean": 1e-202, "controls_mean": 0.0, "targets_std": 1e-200, "controls_std": 1e-200}},
        })
        self.assertEqual(tiny_balanced["status"], "balanced")
        self.assertNotIn("zero_variance_covariate_mismatch", tiny_balanced["caveats"])

        extreme_diff = disagreement.control_balance_audit({
            "seed": 1,
            "balance": {"c": {"targets_mean": 1e308, "controls_mean": -1e308, "targets_std": 1e200, "controls_std": 1e200}},
        })
        self.assertEqual(extreme_diff["status"], "undetermined")
        json.dumps(extreme_diff, allow_nan=False)

        # Exact finite hypot computation avoids OverflowError on [1e308, -1e308].
        raw_hypot = disagreement.control_balance_audit({
            "seed": 1,
            "balance": {"c": {"targets": [1e308, -1e308], "controls": [0.0, 0.0]}},
        })
        self.assertEqual(raw_hypot["status"], "balanced")
        self.assertEqual(raw_hypot["max_abs_smd"], 0.0)
        json.dumps(raw_hypot, allow_nan=False)

        # True diff overflow on raw series fails closed as undetermined with strict finite JSON.
        raw_overflow = disagreement.control_balance_audit({
            "seed": 1,
            "balance": {"c": {"targets": [1e308, 1e308], "controls": [-1e308, -1e308]}},
        })
        self.assertEqual(raw_overflow["status"], "undetermined")
        json.dumps(raw_overflow, allow_nan=False)

        # Minor 3: zero targets -> underpowered; single invalid targets_requested -> undetermined
        zero_t = disagreement.control_balance_audit({
            "seed": 1, "targets_requested": 0, "targets_matched": 0,
            "balance": {"c": {"targets_mean": 1.0, "controls_mean": 1.0, "targets_std": 1.0, "controls_std": 1.0}},
        })
        self.assertEqual(zero_t["status"], "underpowered")
        self.assertEqual(disagreement.control_balance_audit({
            "seed": 1, "targets_requested": -5,
            "balance": {"c": {"targets_mean": 1.0, "controls_mean": 1.0, "targets_std": 1.0, "controls_std": 1.0}},
        })["status"], "undetermined")

    def test_query_provenance_audit(self):
        verified = disagreement.query_provenance_audit({
            "truncated": False,
            "tables": {"SECRET_TBL": "build_20261220"},
            "reference_tables": {"SECRET_TBL": "build_20261220"},
            "provenance": [
                {"build_id": "build_20261220", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT", "basis_tier": "execution_oracle"},
            ],
            "reported_counts": {"matched_rows": 42},
            "artifact_counts": {"matched_rows": 42},
        })
        self.assertEqual(verified["status"], "verified")
        self.assertTrue(verified["verified"])
        self.assertEqual(verified["execution_backed_share"], 1.0)
        self.assertFalse(verified["static_only_warning"])
        self.assertNotIn("SECRET_TBL", json.dumps(verified))
        self.assertNotIn("build_20261220", json.dumps(verified))

        truncated = disagreement.query_provenance_audit({
            "truncated": True,
            "tables": {"t": "b1"},
            "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT"}],
        })
        self.assertEqual(truncated["status"], "truncated")
        self.assertFalse(truncated["verified"])

        mismatch = disagreement.query_provenance_audit({
            "truncated": False,
            "tables": {"t": "b1"},
            "reference_tables": {"t": "b2"},
            "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT"}],
        })
        self.assertEqual(mismatch["status"], "build_mismatch")

        bad_bind = disagreement.query_provenance_audit({
            "truncated": False,
            "tables": {"t": "b1"},
            "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT", "basis_tier": "static_declaration"}],
            "reported_counts": {"rows": 100},
            "artifact_counts": {"rows": 99},
        })
        self.assertEqual(bad_bind["status"], "binding_mismatch")
        self.assertTrue(bad_bind["static_only_warning"])

        # M2.1: omitted basis_tier never defaults to execution_oracle
        undeclared = disagreement.query_provenance_audit({
            "truncated": False,
            "tables": {"t": "b1"},
            "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT"}],
        })
        self.assertEqual(undeclared["execution_backed_share"], 0.0)
        self.assertEqual(undeclared["undeclared_basis_records"], 1)
        self.assertTrue(undeclared["static_only_warning"])
        self.assertIn("undeclared_basis_tier", undeclared["caveats"])

        # M2.2: stripped-key collision in tables fails closed as undetermined
        colliding = disagreement.query_provenance_audit({
            "truncated": False,
            "tables": {"orders": "build_BAD", " orders ": "build_GOOD"},
            "reference_tables": {"orders": "build_GOOD"},
            "provenance": [{"build_id": "build_GOOD", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT", "basis_tier": "execution_oracle"}],
        })
        self.assertEqual(colliding["status"], "undetermined")

        # M2.3: 64-bit integer count difference caught exactly via Decimal
        big_int_mismatch = disagreement.query_provenance_audit({
            "truncated": False,
            "tables": {"t": "b1"},
            "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT", "basis_tier": "execution_oracle"}],
            "reported_counts": {"rows": 9007199254740993},
            "artifact_counts": {"rows": 9007199254740992},
        })
        self.assertEqual(big_int_mismatch["status"], "binding_mismatch")
        self.assertEqual(big_int_mismatch["binding_mismatches"], 1)

    def test_self_audit_cli_executes_v0600_contracts_and_guards_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cb_p = root / "cb.json"
            rp_p = root / "rp.json"
            qp_p = root / "qp.json"
            out_dir = root / "out"
            cb_p.write_text(json.dumps({
                "seed": 7,
                "balance": {"c1": {"targets_mean": 1.0, "controls_mean": 1.02, "targets_std": 1.0, "controls_std": 1.0}},
            }), encoding="utf-8")
            rp_p.write_text(json.dumps({
                "vectors": [[1.0, 2.0], [3.0, -1.0]],
                "weights_loaded": True,
            }), encoding="utf-8")
            qp_p.write_text(json.dumps({
                "truncated": False,
                "tables": {"tbl": "b1"},
                "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT"}],
            }), encoding="utf-8")

            rc = sxc.main([
                "self-audit",
                "--control-balance", str(cb_p),
                "--representation-audit", str(rp_p),
                "--query-provenance", str(qp_p),
                "--out", str(out_dir), "--quiet",
            ])
            self.assertEqual(rc, 0)
            doc = json.loads((out_dir / "self_audit" / "result.json").read_text(encoding="utf-8"))
            by_id = {c["id"]: c for c in doc["checks"]}
            self.assertEqual(by_id["self_audit:control_balance"]["status"], "pass")
            self.assertEqual(by_id["self_audit:representation_provenance"]["status"], "pass")
            self.assertEqual(by_id["self_audit:query_provenance"]["status"], "pass")

            # Output aliasing refused before touching stage output.
            alias = out_dir / "self_audit" / "result.json"
            rc_alias = sxc.main(["self-audit", "--control-balance", str(alias), "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc_alias, EXIT_CONFIG)

            # B1: --allowlist aliasing self_audit/result.json on bad CLI usage must NOT overwrite allowlist.
            sentinel_allow = "g1:TEMP\n"
            alias.write_text(sentinel_allow, encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                rc_allow_alias = sxc.main([
                    "self-audit", "--sql-anti-cheat", "--allowlist", str(alias),
                    "--out", str(out_dir), "--bogus-flag", "--quiet",
                ])
            self.assertEqual(rc_allow_alias, EXIT_CONFIG)
            self.assertEqual(alias.read_text(encoding="utf-8"), sentinel_allow)

            # Malformed JSON and invalid contracts produce explicit error checks.
            bad_json = root / "bad.json"
            bad_json.write_text("{not-json", encoding="utf-8")
            rc_err = sxc.main([
                "self-audit",
                "--control-balance", str(bad_json),
                "--representation-audit", str(bad_json),
                "--query-provenance", str(bad_json),
                "--out", str(root / "out_err"), "--quiet",
            ])
            self.assertEqual(rc_err, 1)
            err_doc = json.loads((root / "out_err" / "self_audit" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual({c["id"]: c["status"] for c in err_doc["checks"]}, {
                "self_audit:control_balance": "error",
                "self_audit:representation_provenance": "error",
                "self_audit:query_provenance": "error",
            })

            # Additional edge cases: zero-variance mismatch, absolute tolerance, incomplete provenance.
            zvar = disagreement.control_balance_audit({
                "seed": 1,
                "balance": {"x": {"targets_mean": 5.0, "controls_mean": 5.5, "targets_std": 0.0, "controls_std": 0.0}},
            })
            self.assertEqual(zvar["status"], "imbalanced")
            self.assertIn("zero_variance_covariate_mismatch", zvar["caveats"])

            abs_ok = disagreement.control_balance_audit({
                "seed": 1,
                "balance": {"x": {"targets_mean": 5.0, "controls_mean": 5.2, "targets_std": 0.5, "controls_std": 0.5, "tolerance": 0.25, "tolerance_kind": "absolute"}},
            })
            self.assertEqual(abs_ok["status"], "balanced")

            inc = disagreement.query_provenance_audit({
                "truncated": False,
                "tables": {"t": "b1"},
                "provenance": [{"build_id": "b1", "retrieved_at": "", "license": "MIT"}],
            })
            self.assertEqual(inc["status"], "incomplete")
            self.assertEqual(inc["incomplete_records"], 1)

            no_trunc_flag = disagreement.query_provenance_audit({
                "tables": {"t": "b1"},
                "provenance": [{"build_id": "b1", "retrieved_at": "2026-12-20T00:00:00Z", "license": "MIT"}],
            })
            self.assertEqual(no_trunc_flag["status"], "undetermined")


if __name__ == "__main__":
    unittest.main()
