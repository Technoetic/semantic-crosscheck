"""Declared and deployed relations may share a name and columns but have different dependencies."""
from types import SimpleNamespace
import unittest

import pgfixture
from semantic_crosscheck import db, gold_catalog, gold_lineage, sql_structure


@unittest.skipUnless(pgfixture.available() and sql_structure._parser(), "requires disposable PG17 and pglast")
class GoldCatalogPgTest(unittest.TestCase):
    def test_changed_edges_and_missing_select(self):
        pg = pgfixture.PgFixture("sxc_t_gold_catalog").setup()
        self.addCleanup(pg.teardown)
        admin = pgfixture._admin(pg.name)
        self.addCleanup(admin.close)
        check = pg.check_conn()
        self.addCleanup(check.close)
        admin.run("CREATE TABLE sxc_out.substitute AS SELECT part_id FROM sxc_demo.part WITH NO DATA")
        admin.run("CREATE VIEW sxc_demo.reviewed AS SELECT part_id FROM sxc_demo.part")
        admin.run("GRANT SELECT ON sxc_demo.reviewed TO xc_check")
        admin.run("CREATE VIEW sxc_demo.outer_review AS SELECT part_id FROM sxc_demo.reviewed")
        admin.run("GRANT SELECT ON sxc_demo.outer_review TO xc_check")

        config = SimpleNamespace(source=SimpleNamespace(output_schema="sxc_out"), verify=SimpleNamespace(
            gold_lineage={"base_tables": ["sxc_demo.part"], "check_deployed": True}))
        ddl = (b"CREATE VIEW sxc_demo.reviewed AS SELECT part_id FROM sxc_demo.part;"
               b"CREATE VIEW sxc_demo.outer_review AS SELECT part_id FROM sxc_demo.reviewed;")
        engine = gold_lineage.Lineage(config, (ddl,))
        query = "SELECT part_id FROM sxc_demo.outer_review"

        def observe():
            return gold_catalog.check(engine, check, 3000), engine.classify(query)

        self.assertEqual(observe(), (("pass", {"matched": 3, "mismatched": 0, "unknown": 0}), gold_lineage.CLEAR))
        admin.run("CREATE OR REPLACE VIEW sxc_demo.reviewed AS SELECT part_id FROM sxc_out.substitute")
        self.assertEqual(observe(), (("fail", {"matched": 2, "mismatched": 1, "unknown": 0}), gold_lineage.UNKNOWN))
        admin.run("REVOKE SELECT ON sxc_demo.reviewed FROM xc_check")
        self.assertEqual(observe(), (("not_run", {"matched": 2, "mismatched": 0, "unknown": 1}), gold_lineage.UNKNOWN))
        self.assertEqual(db.scalar(check, "SELECT 1"), 1)
