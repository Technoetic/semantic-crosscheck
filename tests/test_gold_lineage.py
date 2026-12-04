"""Real optional PG17 parser, ordinary verify evidence, and conservative failure states."""
import json
import unittest
from unittest.mock import patch

import pgfixture  # makes the plugin package importable
import test_verify_evidence as verify_suite
from semantic_crosscheck import config, evidence, gold_catalog, gold_lineage, sql_structure
from semantic_crosscheck.result import StageError, inputs_fingerprint


DDL = b"""
CREATE VIEW audit.one AS SELECT * FROM sxc_out.generated;
CREATE VIEW audit.two AS WITH q AS (SELECT * FROM audit.one) SELECT * FROM q;
CREATE VIEW audit.base_view AS SELECT * FROM source.orders;
CREATE VIEW audit.loop1 AS SELECT * FROM audit.loop2;
CREATE VIEW audit.loop2 AS SELECT * FROM audit.loop1;
"""
SPEC = {"ddl": "reviewed.sql", "base_tables": ["source.orders"]}


def view_chain(sink):
    views = []
    source = sink
    for index in range(1, 19):
        name = f"audit.v{index}"
        views.append(f"CREATE VIEW {name} AS SELECT * FROM {source};")
        source = name
    return "\n".join(views).encode()


class LineageTest(verify_suite.VerifyRun):
    def setUp(self):
        super().setUp()
        self.cfg.verify.gold_lineage = SPEC.copy()
        self.ddl = self.tmp / SPEC["ddl"]
        self.ddl.write_bytes(DDL)

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_nested_independent_and_unresolved_paths(self):
        engine = gold_lineage.Lineage(self.cfg, gold_lineage.capture(self.cfg))
        for text, status in [
            ("SELECT * FROM sxc_out.generated", "generated_dependency"),
            ("SELECT * FROM audit.two", "generated_dependency"),
            ("SELECT * FROM audit.loop1", "unresolved"),
            ("SELECT * FROM audit.absent", "unresolved"),
            ("SELECT * FROM base_view", "unresolved"),
            ("SELECT * FROM audit.base_view WHERE id=:id", "no_observed_dependency"),
            ("SELECT count(*) FROM source.orders", "no_observed_dependency"),
            ("SELECT private_fn(id) FROM source.orders", "unresolved"),
            ("SELECT x.id FROM audit.base_view x JOIN audit.two y USING(id)", "generated_dependency"),
            ("WITH q AS (SELECT * FROM audit.two) SELECT * FROM source.orders", "no_observed_dependency"),
            ("WITH q AS (SELECT * FROM audit.base_view) SELECT * FROM (SELECT * FROM q) x", "no_observed_dependency"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(engine.classify(text), status)

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_view_depth_is_independent_of_prior_gold_queries(self):
        for sink, known in [("source.orders", "no_observed_dependency"),
                            ("sxc_out.generated", "generated_dependency")]:
            snapshot = (view_chain(sink),)
            queries = [(f"SELECT * FROM audit.v{n}", known if n <= 13 else "unresolved")
                       for n in (10, 12, 13, 14, 18)]
            # At v13 the maximum visited AST depth is 61. Each enclosing WITH adds one.
            wrapped = "SELECT * FROM audit.v13"
            for i in range(1, 5):
                wrapped = f"WITH q AS ({wrapped}) SELECT * FROM q"
                queries.append((wrapped, known if i <= 3 else "unresolved"))
            for sql, expected in queries:
                self.assertEqual(gold_lineage.Lineage(self.cfg, snapshot).classify(sql), expected)
            for order in (queries, list(reversed(queries))):
                engine = gold_lineage.Lineage(self.cfg, snapshot)
                for sql, expected in order + order:
                    with self.subTest(sink=sink, sql=sql):
                        self.assertEqual(engine.classify(sql), expected)

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_repeated_view_references_share_one_query_work_limit(self):
        sources = ", ".join(f"audit.v10 AS t{i}" for i in range(62))
        for sink, known in [("source.orders", "no_observed_dependency"),
                            ("sxc_out.generated", "generated_dependency")]:
            engine = gold_lineage.Lineage(self.cfg, (view_chain(sink),))
            # The PG17 trees for these similar queries take 9,999, 10,000 and 10,001 visits.
            inside = "SELECT DISTINCT * FROM " + sources
            boundary = "SELECT t1.* FROM " + sources
            outside = boundary + ", source.orders AS extra"
            for sql, expected in ((inside, known), (boundary, known), (outside, "unresolved"), (boundary, known)):
                with self.subTest(sink=sink, expected=expected):
                    self.assertEqual(engine.classify(sql), expected)

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_a_generated_sibling_does_not_hide_depth_exhaustion(self):
        snapshot = (view_chain("source.orders") + b"\nCREATE VIEW audit.served AS SELECT * FROM sxc_out.generated;",)
        engine = gold_lineage.Lineage(self.cfg, snapshot)
        for other, expected in (("audit.absent", "generated_dependency"), ("audit.v18", "unresolved")):
            for sources in (f"audit.served, {other}", f"{other}, audit.served"):
                self.assertEqual(engine.classify("SELECT * FROM " + sources), expected)

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_report_does_not_credit_a_deep_gold_query_after_a_shallow_one(self):
        for sink in ("source.orders", "sxc_out.generated"):
            self.ddl.write_bytes(view_chain(sink))
            self.gold_file("q01_explosion", "SELECT * FROM audit.v10")
            self.gold_file("q03_stock", "SELECT * FROM audit.v18")
            res = self.verify(only=["v1", "v2"], gold=["q01_explosion", "q03_stock"])
            checks = res.to_dict()["checks"]
            summary = evidence.summarise({"verify": checks}, [], checks, res.evidence)
            with self.subTest(sink=sink):
                row = self.gold(res, "q03_stock")
                self.assertEqual((row["lineage"], row["kind"]), ("unresolved", "unclassified"))
                self.assertIn("q03_stock", summary["gold_lineage"]["unresolved"])
                ids = summary["kinds"]["unclassified"]["ids"]["verify"]
                self.assertIn("v1:q03_stock", ids)
                self.assertIn("v2:q03_stock:values", ids)

    def test_missing_parser_or_file_invalidates_authored_credit(self):
        for raw in [None, b"bad input", DDL]:
            with patch.object(sql_structure, "_parser", return_value=None):
                engine = gold_lineage.Lineage(self.cfg, (raw,))
                self.assertEqual(engine.classify("SELECT 1"), "unresolved")
        with patch.object(sql_structure, "_parser", return_value=None):
            self.gold_file("q03_stock", "SELECT * FROM audit.absent")
            r = self.verify(only=["v1"], gold=["q03_stock"])
        rows = r.evidence["gold"]
        self.assertEqual(rows[0]["lineage"], "unresolved")
        kinds, _ = evidence.gold_kinds(rows)
        self.assertEqual(evidence.check_kind("verify", "v1:q03_stock", kinds), "unclassified")
        self.assertEqual(evidence.item_kind("v1:q03_stock", kinds), "unclassified")

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_verify_evidence_and_fingerprint(self):
        for table, state, kind in [("audit.two", "generated_dependency", "generated"),
                                   ("audit.base_view", "no_observed_dependency", "authored"),
                                   ("audit.absent", "unresolved", "unclassified")]:
            self.gold_file("q03_stock", "SELECT * FROM " + table)
            res = self.verify(only=["v1"], gold=["q03_stock"])
            rows = res.evidence["gold"]
            self.assertEqual((rows[0]["lineage"], rows[0]["kind"]), (state, kind))
            self.assertNotIn(table, json.dumps(rows))
            self.assertEqual(evidence.gold_kinds(rows)[0]["q03_stock"], kind)
            checks = res.to_dict()["checks"]
            summary = evidence.summarise({"verify": checks}, [], checks, res.evidence)
            self.assertEqual(summary["gold_lineage"][state], ["q03_stock"])
            self.assertIn(state, "\n".join(evidence.render_md(summary)))
            self.assertEqual(summary["gold_generated_text"], [])
        original = gold_lineage.capture(self.cfg)
        first = inputs_fingerprint(self.cfg, lineage_snapshot=original)
        self.ddl.write_bytes(b"CREATE VIEW audit.one AS SELECT * FROM source.orders;")
        self.assertNotEqual(first["gold_sha256"], inputs_fingerprint(self.cfg)["gold_sha256"])
        self.assertEqual(first, inputs_fingerprint(self.cfg, lineage_snapshot=original))
        self.ddl.unlink()
        self.assertEqual(gold_lineage.capture(self.cfg), (None,))

    def test_config_profile(self):
        demo = pgfixture.DEMO_CONFIG.read_bytes()
        for ddl, tables in [("../outside.sql", '[]'), ("ok.sql", '["missing_schema"]'), ("wrong.txt", '[]')]:
            tail = ('\n[verify.gold_lineage]\nddl = "' + ddl + '"\nbase_tables = ' + tables + '\n').encode()
            with self.assertRaises(StageError):
                config.loads(demo + tail, pgfixture.DEMO_CONFIG)
        good = b'\n[verify.gold_lineage]\nddl = "gold/views.sql"\nbase_tables = ["source.orders"]\n'
        self.assertEqual(config.loads(demo + good, pgfixture.DEMO_CONFIG).verify.gold_lineage["base_tables"],
                         ["source.orders"])
        with self.assertRaises(StageError):
            config.loads(demo + good + b'check_deployed = "yes"\n', pgfixture.DEMO_CONFIG)

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_deployed_mismatch_removes_authored_credit_through_an_outer_view(self):
        self.cfg.verify.gold_lineage["check_deployed"] = True
        self.ddl.write_bytes(b"CREATE VIEW audit.one AS SELECT * FROM source.orders;"
                             b"CREATE VIEW audit.two AS SELECT * FROM audit.one;")
        self.gold_file("q03_stock", "SELECT * FROM audit.two")
        rows = [("audit", "one", "v", True, True, "sxc_out", "orders"),
                ("audit", "two", "v", True, True, "audit", "one"),
                ("source", "orders", "r", True, False, None, None)]
        with patch.object(verify_suite.FakeConn, "run", create=True,
                          side_effect=lambda sql, **kw: rows if sql == gold_catalog._EDGES else []), \
                patch.object(gold_catalog.db, "server_version_num", return_value=170000):
            res = self.verify(only=["v1"], gold=["q03_stock"])
        row = self.gold(res, "q03_stock")
        self.assertEqual((row["kind"], row["lineage"]), ("unclassified", "unresolved"))
        check = next(c for c in res.checks if c.id == "gold_lineage:deployed_relations")
        self.assertEqual((check.status, check.detail), ("fail", {"matched": 2, "mismatched": 1, "unknown": 0}))
        self.assertNotIn("sxc_out", json.dumps(check.detail))

    @unittest.skipUnless(sql_structure._parser(), "optional PG17 parser")
    def test_deployed_unavailable_never_confirms_a_base(self):
        self.cfg.verify.gold_lineage["check_deployed"] = True
        engine = gold_lineage.Lineage(self.cfg, (b"",))
        self.assertEqual(engine.classify("SELECT * FROM source.orders"), gold_lineage.UNKNOWN)
        matching = ("source", "orders", "r", True, False, None, None)
        for scenario, version, response in [
            ("unreadable catalog", 170000, PermissionError("private catalog name")),
            ("missing object", 170000, []),
            ("over budget", 170000, [matching] * (gold_catalog.MAX_ROWS + 1)),
            ("unsupported server", 180000, [matching]),
        ]:
            def run(sql, **params):
                if sql != gold_catalog._EDGES:
                    return []
                if isinstance(response, Exception):
                    raise response
                return response

            with self.subTest(scenario=scenario), \
                    patch.object(verify_suite.FakeConn, "run", create=True, side_effect=run), \
                    patch.object(gold_catalog.db, "server_version_num", return_value=version):
                # A later failed observation must revoke an earlier match in the same engine.
                engine.deployed = {("source", "orders"): "matched"}
                self.assertEqual(gold_catalog.check(engine, verify_suite.FakeConn(), 1000),
                                 ("not_run", {"matched": 0, "mismatched": 0, "unknown": 1}))
                self.assertEqual(engine.classify("SELECT * FROM source.orders"), gold_lineage.UNKNOWN)
