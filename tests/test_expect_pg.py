"""Integration: the `expect` stage on a dedicated fixture database with PostgreSQL 17 and the pinned Cube.

The test plays the user: it creates a throw-away database, loads examples/expect/fixture.sql into it itself (sxc
never runs fixture SQL) and runs the example configuration, whose authored cases pass. A copy with one wrong expected
quantity, which the gold SQL and Cube agree against, fails that case as common_mode. A copy whose gold SQL and
hierarchy both read the wrong quantity column (line_no for qty_per), with the authored rows unchanged, is the shared
mistake V1 accepts: gold and Cube agree and both cases fail as common_mode. No run writes the operational build/ or
cube/ results, and no result holds a fixture value. Skipped unless SXC_TEST_ADMIN_DSN names a
superuser connection, node is on PATH and the Cube adapter is installed (as tests/test_cube_stage.py).
"""

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse, urlunparse

import pgfixture
from semantic_crosscheck import config, cube_run, db

try:
    expect = importlib.import_module("semantic_crosscheck.expect")
except ModuleNotFoundError:
    expect = None

ENABLED = pgfixture.available() and shutil.which("node") is not None and cube_run.installed(cube_run.cube_home())
EXAMPLE = pgfixture.ROOT / "examples" / "expect"
DEMO_GOLD = pgfixture.ROOT / "demo" / "gold" / "q01_explosion.sql"
FIXTURE_ENV = "SXC_T_EXPECT_FIXTURE_DSN"
FIXTURE_VALUES = ("P-100", "A-200", "C-300", "R-400", "Product P")


def statements(path: Path) -> list[str]:
    """The statements of a plain SQL file (no semicolons inside literals), comment lines dropped."""
    text = "\n".join(line for line in path.read_text(encoding="utf-8").split("\n") if not line.lstrip().startswith("--"))
    return [s.strip() for s in text.split(";") if s.strip()]


@unittest.skipUnless(ENABLED, "needs SXC_TEST_ADMIN_DSN, node on PATH and an installed Cube adapter (SXC_CUBE_HOME)")
class ExpectPgTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = f"sxc_t_expect_{os.getpid()}"
        admin = pgfixture._admin()
        try:
            admin.run(f'DROP DATABASE IF EXISTS "{cls.database}" WITH (FORCE)')
            admin.run(f'CREATE DATABASE "{cls.database}"')
        finally:
            admin.close()
        cls.addClassCleanup(cls.drop)
        parsed = urlparse(os.environ[pgfixture.ADMIN_ENV])
        cls.env = patch.dict(os.environ, {FIXTURE_ENV: urlunparse(parsed._replace(path="/" + cls.database))})
        cls.env.start()
        cls.addClassCleanup(cls.env.stop)
        for name in ("SXC_PG_DSN", "SXC_PG_OWNER_DSN"):   # the example's operational variables (restored after)
            os.environ.pop(name, None)
        conn = db.connect(FIXTURE_ENV)
        try:
            with db.write_tx(conn):
                for statement in statements(EXAMPLE / "fixture.sql"):
                    conn.run(statement)
        finally:
            conn.close()

    @classmethod
    def drop(cls):
        admin = pgfixture._admin()
        try:
            admin.run(f'DROP DATABASE IF EXISTS "{cls.database}" WITH (FORCE)')
        finally:
            admin.close()

    def setUp(self):
        self.assertIsNotNone(expect, "the expect stage (semantic_crosscheck.expect) is missing")

    def cli(self, stage, path, out, env, *extra, code=0):
        command = [sys.executable, str(pgfixture.SCRIPTS / "sxc.py"), stage, "--config", str(path),
                   "--out", str(out), "--quiet", *extra]
        proc = subprocess.run(command, env=env, capture_output=True, timeout=180)
        self.assertTrue((out / stage / "result.json").is_file(), (proc.stdout, proc.stderr))
        receipt = json.loads((out / stage / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(proc.returncode, code, receipt["checks"])
        return receipt

    def test_date_window_shared_omission_and_unchanged_total(self):
        example = pgfixture.ROOT / "examples" / "parameter-window"
        conn = db.connect(FIXTURE_ENV)
        try:
            with db.write_tx(conn):
                for statement in statements(example / "fixture.sql"):
                    conn.run(statement)
        finally:
            conn.close()

        with tempfile.TemporaryDirectory() as tmp:
            copied = Path(tmp) / "inputs"
            shutil.copytree(example, copied)
            path = copied / "crosscheck.toml"
            for omit_end in (False, True):
                if omit_end:
                    # Both queries keep the same lower bound, part and status filters.
                    sql = copied / "firm_by_part.sql"
                    sentence = "  AND due_on <= CAST(:date_to AS date)"
                    text = sql.read_text(encoding="utf-8")
                    self.assertEqual(text.count(sentence), 1)
                    sql.write_text(text.replace(sentence, ""), encoding="utf-8")
                    text = path.read_text(encoding="utf-8")
                    before = '    { member = "m_firm_qty_dated.ts", operator = "beforeOrOnDate", values = [":date_to"] },'
                    self.assertEqual(text.count(before), 1)
                    path.write_text(text.replace(before, ""), encoding="utf-8")
                out = Path(tmp) / ("omitted-end" if omit_end else "correct")
                fixture_env = os.environ.copy()
                test_db = fixture_env[FIXTURE_ENV]
                comparison_env = dict(fixture_env, SXC_PG_DSN=test_db, SXC_PG_OWNER_DSN=test_db)
                operational = out / "comparison"
                self.cli("cube", path, operational, comparison_env)
                # The scoped command leaves V1/V3/V4 not_run, even when V2 passes.
                checked = self.cli("verify", path, operational, comparison_env, "--only", "v2", "--gold", "firm_window", code=1)
                by_id = {c["id"]: c["status"] for c in checked["checks"]}
                self.assertEqual(by_id["v2:firm_window:param_sets"], "pass")
                counts = checked["evidence"]["parameter_pair_coverage"]["firm_window"]["pairs"]
                self.assertEqual((counts["feasible"], counts["nonempty_match"], counts["mismatch"]), (4, 4, 0))
                judged = self.cli("expect", path, out / "authored", fixture_env, "--allow-fixture-database",
                             "--dsn-env", FIXTURE_ENV, code=int(omit_end))
                cases = [c for c in judged["checks"] if c["id"].startswith("expect:firm_window[")]
                self.assertEqual([c["status"] for c in cases], ["fail" if omit_end else "pass", "pass", "pass", "pass"])
                self.assertTrue(all(c["detail"]["gold_equals_cube"] for c in cases))
                if omit_end:
                    self.assertEqual(cases[0]["detail"]["reason"], "common_mode")

    def test_temporal_bom_boundaries_multiplicity_and_empty(self):
        example = pgfixture.ROOT / "examples" / "temporal-bom"
        conn = db.connect(FIXTURE_ENV)
        try:
            with db.write_tx(conn):
                for statement in statements(example / "fixture.sql"):
                    conn.run(statement)
                # The set of days covered by a component loses the number of lines covering each day.
                conn.run("""
                    CREATE TABLE sxc_temporal.part_coverage AS
                    SELECT row_number() OVER (ORDER BY component, lower(spell)) AS line_id,
                           component, lower(spell) AS valid_from, upper(spell) AS valid_until
                    FROM (SELECT component, unnest(range_agg(daterange(valid_from, valid_until, '[)'))) AS spell
                          FROM sxc_temporal.bom_line GROUP BY component) AS unioned
                """)
        finally:
            conn.close()
        fixture_env = os.environ.copy()
        comparison_env = dict(fixture_env, SXC_PG_DSN=fixture_env[FIXTURE_ENV],
                              SXC_PG_OWNER_DSN=fixture_env[FIXTURE_ENV])
        cases = {
            "correct": ([], []),
            "inclusive-end": ([2, 3], [1]),
            "collapsed": ([1], [0]),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for variant, (scalar_failures, grouped_failures) in cases.items():
                with self.subTest(variant=variant):
                    work = Path(tmp) / variant
                    copied = work / "input"
                    shutil.copytree(example, copied)
                    path = copied / "crosscheck.toml"
                    if variant != "correct":
                        if variant == "inclusive-end":
                            old_sql, new_sql = "valid_until >", "valid_until >="
                            old_cube, new_cube = '"afterDate"', '"afterOrOnDate"'
                        else:
                            old_sql, new_sql = "count(*)", "count(DISTINCT component)"
                            old_cube, new_cube = '"sxc_temporal.bom_line"', '"sxc_temporal.part_coverage"'
                        for sql in copied.glob("*.sql"):
                            if sql.name != "fixture.sql":
                                text = sql.read_text(encoding="utf-8")
                                self.assertEqual(text.count(old_sql), 1)
                                sql.write_text(text.replace(old_sql, new_sql), encoding="utf-8")
                        text = path.read_text(encoding="utf-8")
                        self.assertIn(old_cube, text)
                        path.write_text(text.replace(old_cube, new_cube), encoding="utf-8")
                    operational = work / "comparison"
                    self.cli("cube", path, operational, comparison_env)
                    v2 = self.cli("verify", path, operational, comparison_env, "--only", "v2",
                                  "--gold", "active_lines", code=1)
                    self.assertIn(("v2:active_lines:param_sets", "pass"), [(c["id"], c["status"]) for c in v2["checks"]])
                    result = self.cli("expect", path, work / "authored", fixture_env, "--allow-fixture-database",
                                      "--dsn-env", FIXTURE_ENV, code=int(variant != "correct"))
                    by_id = {c["id"]: c for c in result["checks"]}
                    for query, num_cases, failures in [("active_lines", 4, scalar_failures),
                                                       ("active_components", 2, grouped_failures)]:
                        for index in range(num_cases):
                            c = by_id[f"expect:{query}[{index}]"]
                            self.assertTrue(c["detail"]["gold_equals_cube"], c)
                            self.assertEqual(c["status"], "fail" if index in failures else "pass", c)
                            if index in failures:
                                self.assertEqual(c["detail"]["reason"], "common_mode", c)
                    if variant == "correct":
                        for query, index, expected_size in [("active_lines", 3, 1), ("active_components", 1, 0)]:
                            detail = by_id[f"expect:{query}[{index}]"]["detail"]
                            self.assertEqual([detail[k] for k in ("gold_rows", "cube_rows", "expected_rows")],
                                             [expected_size] * 3)

    def run_expect(self, cfg, out: Path):
        res = expect.run(cfg, SimpleNamespace(dsn_env=FIXTURE_ENV, allow_fixture_database=True), out)
        text = json.dumps(res.to_dict())
        for value in FIXTURE_VALUES + (self.database,):
            self.assertNotIn(value, text)
        self.assertFalse((out / "build").exists() or (out / "cube").exists(), "operational output written")
        self.assertTrue((out / "expect" / "cube" / "model.json").is_file())
        return res, {c.id: c for c in res.checks}

    def test_the_authored_example_passes_on_its_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            res, checks = self.run_expect(config.load(EXAMPLE / "crosscheck.toml"), Path(tmp))
        self.assertEqual(res.status, "pass", res.to_dict())
        self.assertLessEqual({"expect:fixture", "expect:build", "expect:cube", "expect:q01_explosion[0]",
                              "expect:q01_explosion[1]"}, set(checks))
        first, partial = checks["expect:q01_explosion[0]"].detail, checks["expect:q01_explosion[1]"].detail
        self.assertEqual((first["expected_rows"], first["gold_rows"], first["cube_rows"], first["independent"]), (3, 3, 3, True))
        self.assertEqual((partial["partial"], partial["columns"]), (True, 2))
        self.assertEqual(checks["expect:cube"].detail["cube_version"], config.CUBE_VERSION)

    def test_a_wrong_expected_row_shared_by_gold_and_cube_is_common_mode(self):
        text = (EXAMPLE / "crosscheck.toml").read_text(encoding="utf-8")
        wrong = text.replace('sql = "../../demo/gold/q01_explosion.sql"', 'sql = "q01_explosion.sql"')
        wrong = wrong.replace("path_count = 2, qty = 28 }", "path_count = 2, qty = 27 }")
        self.assertEqual(wrong.count("q01_explosion.sql"), 1)
        self.assertNotIn("qty = 28 }", wrong)
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(DEMO_GOLD, Path(tmp) / "q01_explosion.sql")
            path = Path(tmp) / "crosscheck.toml"
            path.write_text(wrong, encoding="utf-8")
            res, checks = self.run_expect(config.load(path), Path(tmp) / "out")
        case = checks["expect:q01_explosion[0]"]
        self.assertEqual((res.status, case.status, case.detail["reason"]), ("fail", "fail", "common_mode"))
        self.assertTrue(case.detail["gold_equals_cube"])
        self.assertFalse(case.detail["gold_equals_expected"] or case.detail["cube_equals_expected"])
        self.assertEqual(case.detail["cube_vs_expected"]["mismatched_columns"], {"qty": 1})
        self.assertEqual(checks["expect:q01_explosion[1]"].status, "pass")
        self.assertTrue(checks["expect:fixture"].detail["locked"])

    def test_a_mistake_the_gold_sql_and_the_configuration_share_is_common_mode(self):
        text = (EXAMPLE / "crosscheck.toml").read_text(encoding="utf-8")
        shared = text.replace('sql = "../../demo/gold/q01_explosion.sql"', 'sql = "q01_explosion.sql"')
        shared = shared.replace('quantity = "qty_per"', 'quantity = "line_no"')
        gold = DEMO_GOLD.read_text(encoding="utf-8")
        self.assertEqual(gold.count("sum(qty_per)"), 1)
        self.assertEqual(shared.count('quantity = "line_no"'), 1)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "q01_explosion.sql").write_text(gold.replace("sum(qty_per)", "sum(line_no)"), encoding="utf-8")
            path = Path(tmp) / "crosscheck.toml"
            path.write_text(shared, encoding="utf-8")
            res, checks = self.run_expect(config.load(path), Path(tmp) / "out")
        self.assertEqual(checks["expect:build"].status, "pass", res.to_dict())
        for cid in ("expect:q01_explosion[0]", "expect:q01_explosion[1]"):
            case = checks[cid]
            self.assertEqual((case.status, case.detail["reason"]), ("fail", "common_mode"), case.detail)
            self.assertTrue(case.detail["gold_equals_cube"])   # what V1 sees: the two sides agree
            self.assertFalse(case.detail["gold_equals_expected"] or case.detail["cube_equals_expected"])
        self.assertEqual(checks["expect:fixture"].status, "pass")


if __name__ == "__main__":
    unittest.main()
