"""v0.59.0: PurRDF EvalNodeExpr/Infer oracle, RML 1.2 cases, pgvector lane.

The mini-suite is original synthetic Turtle in the W3C format; no W3C
file is copied here. PurRDF needs Python 3.13+, so without it the
EvalNodeExpr/Infer checks must be not_run, never a pass; in the
integration job (Python 3.13, reason requirements installed) the engine
must be present and classify both entries.
"""

import os
import tempfile
import unittest
from pathlib import Path

import pgfixture  # noqa: F401
from semantic_crosscheck import morph_kgc, odcs, pgvector_defaults, purrdf_shacl, shacl12_corpus
from test_v0580_shacl12_lanes import write_lane_suite

FULLSTACK = os.environ.get("SXC_TEST_FULLSTACK") == "1"


class PurrdfSuiteTest(unittest.TestCase):
    def setUp(self):
        try:
            import pyoxigraph  # noqa: F401
        except ImportError:
            if FULLSTACK:
                self.fail("pyoxigraph must be installed in the integration job")
            self.skipTest("pyoxigraph not installed")

    def test_eval_infer_entries_run_through_purrdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_lane_suite(tmp)
            result = shacl12_corpus.run_suite(tmp, True, 30000)
        ids = {check.id: check for check in result.checks}
        for check_id in ("shacl12_suite:purrdf:node-expr/sum-001",
                         "shacl12_suite:purrdf:inference-rules/infer-001"):
            self.assertIn(check_id, ids)
            if purrdf_shacl.available():
                self.assertEqual(ids[check_id].status, "pass")
                self.assertIn(ids[check_id].detail["support"],
                              ("supported", "unsupported"))
            elif FULLSTACK:
                self.fail("purrdf must be installed in the integration job")
            else:
                self.assertEqual(ids[check_id].status, "not_run")
                self.assertEqual(ids[check_id].detail["reason"],
                                 "purrdf_unavailable")
        # The semops lines stay not_run for these kinds (id continuity).
        self.assertEqual(
            ids["shacl12_suite:semops:node-expr/sum-001"].detail["reason"],
            "EvalNodeExpr")

    def test_numeric_terms_compare_by_value(self):
        case = shacl12_corpus.SuiteCase(
            "x", kind="EvalNodeExpr",
            expected_terms=('"42"^^<http://www.w3.org/2001/XMLSchema#integer>',))
        self.assertTrue(shacl12_corpus._terms_supported(
            case, ['"42.0"^^<http://www.w3.org/2001/XMLSchema#decimal>']))
        self.assertFalse(shacl12_corpus._terms_supported(
            case, ['"43"^^<http://www.w3.org/2001/XMLSchema#integer>']))


class PinBumpTest(unittest.TestCase):
    def test_pins(self):
        self.assertEqual(morph_kgc.PINNED_VERSION, "2.11.0")
        self.assertEqual(odcs.PINNED_CLI_VERSION, "1.3.0")
        self.assertEqual(purrdf_shacl.PINNED_VERSION, "5.1.1")

    def test_rml12_cases_are_synthetic(self):
        for case_id in ("csv_reifying_map", "csv_directional_literal"):
            _name, _data, mapping, expected = morph_kgc.CASES[case_id]
            self.assertIn("http://w3id.org/rml/", mapping)
            self.assertTrue(expected)


def fixture(hnsw, probes):
    return {"version": 1, "extversion": "1.0.0", "settings": {
        "hnsw.iterative_scan": hnsw, "ivfflat.probes": probes}}


class PgvectorDefaultsTest(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(pgvector_defaults.classify(
            "hnsw.iterative_scan",
            {"setting": "strict_order", "source": "default"}),
            "matches_1_0_default")
        self.assertEqual(pgvector_defaults.classify(
            "hnsw.iterative_scan", {"setting": "off", "source": "default"}),
            "matches_pre_1_0_default")
        # An explicit pin is pinned whatever value it equals.
        self.assertEqual(pgvector_defaults.classify(
            "ivfflat.probes", {"setting": "-1", "source": "database"}),
            "pinned")
        self.assertEqual(pgvector_defaults.classify(
            "ivfflat.probes", {"setting": "7", "source": "default"}),
            "custom")
        self.assertEqual(pgvector_defaults.classify("ivfflat.probes", None),
                         "unknown")

    def test_changed_default_warns_not_fails(self):
        result = pgvector_defaults.evaluate(fixture(
            {"setting": "strict_order", "source": "default"},
            {"setting": "-1", "source": "default"}), [])
        self.assertEqual(result.status, "pass")
        self.assertTrue(any("1.0.0 default" in line
                            for line in result.not_proven))
        strict = pgvector_defaults.evaluate(fixture(
            {"setting": "strict_order", "source": "default"},
            {"setting": "-1", "source": "default"}), [],
            fail_on_warning=True)
        self.assertEqual(strict.status, "fail")

    def test_missing_value_is_not_run(self):
        result = pgvector_defaults.evaluate(fixture(None, None), [])
        self.assertEqual(result.status, "not_run")

    def test_distance_filter_scan(self):
        sql = (
            "SELECT * FROM items WHERE embedding <-> '[1,2,3]' < 5 "
            "ORDER BY embedding <-> '[1,2,3]' LIMIT 5;\n"
            "SELECT * FROM items ORDER BY embedding <-> '[1,2,3]' LIMIT 5;\n"
            "WITH m AS MATERIALIZED (SELECT *, embedding <-> '[1,2,3]' AS "
            "distance FROM items) SELECT * FROM m WHERE distance < 5;\n"
            "-- WHERE embedding <-> '[1,2,3]' < 5 in a comment\n"
            "SELECT * FROM items WHERE note = 'embedding <-> x < 5';\n")
        lines, high = pgvector_defaults._distance_filter_lines(sql)
        self.assertEqual(lines, [1])
        self.assertEqual(high, [1])

    def test_run_rejects_config_and_missing_fixture(self):
        import argparse

        with self.assertRaises(Exception):
            pgvector_defaults.run(
                None, argparse.Namespace(show="/nonexistent.json", sql=[]),
                None)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text('{"version": 2}', encoding="utf-8")
            with self.assertRaises(Exception):
                pgvector_defaults.run(
                    None, argparse.Namespace(show=str(bad), sql=[]), None)


if __name__ == "__main__":
    unittest.main()
