"""Real optional PG17 parser, ordinary verify evidence, and conservative failure states."""
import json
import unittest
from unittest.mock import patch

import pgfixture  # makes the plugin package importable
import test_verify_evidence as verify_suite
from semantic_crosscheck import config, evidence, gold_lineage, sql_structure
from semantic_crosscheck.result import StageError, inputs_fingerprint


DDL = b"""
CREATE VIEW audit.one AS SELECT * FROM sxc_out.generated;
CREATE VIEW audit.two AS WITH q AS (SELECT * FROM audit.one) SELECT * FROM q;
CREATE VIEW audit.base_view AS SELECT * FROM source.orders;
CREATE VIEW audit.loop1 AS SELECT * FROM audit.loop2;
CREATE VIEW audit.loop2 AS SELECT * FROM audit.loop1;
"""
SPEC = {"ddl": "reviewed.sql", "base_tables": ["source.orders"]}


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
