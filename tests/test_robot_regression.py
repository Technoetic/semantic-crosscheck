"""Regression checks for complete ROBOT reports and a shared graph snapshot."""

import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pgfixture  # puts the scripts directory on sys.path

from semantic_crosscheck import config, owl, robot, stage_robot


LEFT = "0 axioms in left ontology but not in right ontology:\n"
RIGHT = "0 axioms in right ontology but not in left ontology:\n"


class DiffEvidenceTest(unittest.TestCase):
    def test_complete_reports(self):
        empty = {"left_only": [], "right_only": []}
        self.assertEqual(robot.parse_diff("Ontologies are identical\r\n"), empty)
        self.assertEqual(robot.parse_diff(LEFT + "\n" + RIGHT), empty)
        for noun in ("axiom", "axioms"):
            with self.subTest(noun=noun):
                report = LEFT + "\n" + RIGHT.replace("0 axioms", "1 " + noun) + "+ Declaration(Class(<urn:t>))\n"
                self.assertEqual(robot.parse_diff(report),
                                 {"left_only": [], "right_only": ["Declaration(Class(<urn:t>))"]})

    def test_exit_zero_without_complete_report_is_an_error(self):
        two = LEFT.replace("0 axioms", "2 axioms")
        cases = [
            "", "  \r\n", "unrecognized report", "Ontologies are identical\n+ extra",
            LEFT, RIGHT, RIGHT + LEFT, LEFT + RIGHT + RIGHT, LEFT + RIGHT + "unexpected",
            two, two + "- one\n" + RIGHT, LEFT + RIGHT + "+ excess",
            two + "- one\n+ wrong side\n" + RIGHT, two + "- one\n- \n" + RIGHT,
            two + "- one\n- two\n", LEFT + RIGHT.replace("0 axioms", "-1 axioms"),
        ]
        for text in cases:
            with self.subTest(report=text):
                runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, text))
                got = robot.diff("a", "b", exe="robot", runner=runner)
                self.assertEqual((got["status"], got["reason"]), ("error", "invalid_diff_report"))
                self.assertEqual((got["left_only"], got["right_only"]), ([], []))

    def test_broken_report_file_cannot_be_replaced_by_stdout(self):
        for data in (b"", b"\xff", b"confidential malformed text"):
            def run(argv, **kwargs):
                Path(argv[argv.index("--output") + 1]).write_bytes(data)
                return subprocess.CompletedProcess(argv, 0, "Ontologies are identical")

            with self.subTest(data=data):
                got = robot.diff("a", "b", exe="robot", runner=run)
                self.assertEqual((got["status"], got["reason"]), ("error", "invalid_diff_report"))


class SnapshotConnection:
    """Simulate a writer committing a node after the first graph's edge query."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.rows = [(1, "product")]
        self.snapshot = None
        self.begins = []
        self.rollbacks = 0
        self.closed = False

    def run(self, sql, **params):
        if sql.startswith("BEGIN"):
            self.begins.append(sql)
            self.snapshot = list(self.rows) if "REPEATABLE READ" in sql else self.rows
        elif sql == "ROLLBACK":
            self.snapshot = None
            self.rollbacks += 1
        elif sql == owl.SNAPSHOT_SQL:
            self.snapshot = list(self.rows)
        elif sql.startswith("SET LOCAL statement_timeout"):
            return
        elif sql == owl.individuals_sql(self.cfg):
            return [(len(self.snapshot),)]
        elif sql == owl.nodes_sql(self.cfg):
            return list(self.snapshot)
        elif sql == owl.edges_sql(self.cfg):
            if len(self.rows) == 1:
                self.rows.append((2, "raw"))
            return []
        else:
            raise AssertionError("unexpected query")

    def close(self):
        self.closed = True


class SharedSnapshotTest(unittest.TestCase):
    def test_both_views_precede_concurrent_commit_and_snapshot_ends_before_save(self):
        cfg = config.load(pgfixture.DEMO_CONFIG)
        conn = SnapshotConnection(cfg)
        seen = []

        def save(conf, graph, path):
            self.assertIsNone(conn.snapshot)
            seen.append((conf, set(graph.nodes)))
            return path

        other = config.load(pgfixture.DEMO_CONFIG)
        args = SimpleNamespace(other_config="other.toml", profile="DL")
        with (mock.patch.object(stage_robot.config, "load", return_value=other),
              mock.patch.object(stage_robot.db, "connect", return_value=conn),
              mock.patch.object(owl, "save_ontology", side_effect=save),
              mock.patch.object(robot, "executable", return_value="robot"),
              mock.patch.object(robot, "diff", return_value={
                  "status": "pass", "changed": False, "left_only": [], "right_only": []}),
              mock.patch.object(robot, "validate_profile", return_value={
                  "status": "pass", "conforms": True, "violations": []})):
            result = stage_robot.run(cfg, args, out=None)
        self.assertEqual(result.status, "pass")
        self.assertEqual(len(conn.rows), 2)
        self.assertEqual(seen, [(cfg, {1}), (other, {1})])
        self.assertEqual(conn.begins, ["BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"])
        self.assertEqual(conn.rollbacks, 1)
        self.assertTrue(conn.closed)
