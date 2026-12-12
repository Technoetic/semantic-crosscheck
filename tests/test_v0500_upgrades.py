"""Unit tests for the v0.50.0 upgrades: ROBOT, Astrea, Jena/TopBraid,
owlrl and RDFUnit. No database, no Java, no network: every external
executable is a stub runner, and every unavailable oracle is exercised
through its not_run path. The one exception is owlrl, which runs for
real in a /tmp venv (pip install owlrl rdflib) and is skipped here
when it is not installed; test_v0500_owlrl_live.py covers it live
against the demo configuration.
"""

import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pgfixture  # noqa: F401  (puts the scripts directory on sys.path)

from semantic_crosscheck import (astrea, config, owl_profile, owlrl, rdf_ontology,
                                 rdfunit, robot, shacl_corpus, stage_rdfunit, stage_robot)


def demo_cfg():
    return config.load(pgfixture.DEMO_CONFIG)


def el_cfg():
    """A configuration whose ontology fits OWL 2 EL: existential
    restrictions only, no complement, no inverse."""
    cfg = demo_cfg()
    cfg.ontology.no_children = []
    cfg.ontology.defined = [d for d in cfg.ontology.defined if d.kind in ("has_child", "contains_class")]
    return cfg


def rl_cfg():
    """A configuration whose ontology fits OWL 2 RL but not EL: the
    complement axiom (no_children) stays, so EL fails, and there is no
    defined class, so the existential restriction never reaches
    superclass position and RL holds."""
    cfg = demo_cfg()
    cfg.ontology.defined = []
    return cfg


class FakeCompleted:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


# The ROBOT plain report, in the shape of the example at
# https://robot.obolibrary.org/examples/release-diff.txt.
DIFF_TEXT = """2 axioms in left ontology but not in right ontology:
- SubClassOf(<http://example.org/A> <http://example.org/B>)
- SubClassOf(<http://example.org/C> <http://example.org/D>)
1 axioms in right ontology but not in left ontology:
+ SubClassOf(<http://example.org/A> <http://example.org/E>)
"""


def writing_runner(path_texts, returncode=0, stdout=""):
    """A stub subprocess runner that writes {path: text} when called and
    returns the given exit code. The caller reads the files the runner
    wrote back through the adapter's return values."""
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        for path, text in path_texts(command).items():
            Path(path).write_text(text, encoding="utf-8")
        return FakeCompleted(returncode, stdout)

    run.calls = calls
    return run


def diff_report_runner(text=DIFF_TEXT, returncode=0):
    def texts(command):
        out = command[command.index("--output") + 1]
        return {out: text}
    return writing_runner(texts, returncode)


def profile_runner(violations="", returncode=0):
    def texts(command):
        out = command[command.index("--output") + 1]
        return {out: violations} if returncode != 0 else {}
    return writing_runner(texts, returncode)


def verify_runner(result_files=(), returncode=0):
    def texts(command):
        out_dir = Path(command[command.index("--output-dir") + 1])
        return {out_dir / name: "passed" for name in result_files}
    return writing_runner(texts, returncode)


class RobotTest(unittest.TestCase):
    def test_parse_diff_example_shape(self):
        got = robot.parse_diff(DIFF_TEXT)
        self.assertEqual(got["left_only"], [
            "SubClassOf(<http://example.org/A> <http://example.org/B>)",
            "SubClassOf(<http://example.org/C> <http://example.org/D>)"])
        self.assertEqual(got["right_only"], ["SubClassOf(<http://example.org/A> <http://example.org/E>)"])

    def test_parse_diff_requires_explicit_agreement(self):
        self.assertEqual(robot.parse_diff("Ontologies are identical\n"), {"left_only": [], "right_only": []})
        for invalid in ("", "0 axioms in left ontology but not in right ontology:\n"):
            with self.assertRaises(ValueError):
                robot.parse_diff(invalid)

    def test_parse_diff_rejects_lines_outside_sections(self):
        text = ("ROBOT diff\n- not an axiom\n"
                "1 axioms in right ontology but not in left ontology:\n"
                "+ SubClassOf(<http://example.org/A> <http://example.org/B>)\n")
        with self.assertRaises(ValueError):
            robot.parse_diff(text)

    def test_diff_reports_changed_axioms(self):
        runner = diff_report_runner()
        got = robot.diff("left.owl", "right.owl", exe="robot", runner=runner)
        self.assertEqual(got["status"], "pass")
        self.assertTrue(got["changed"])
        self.assertEqual(len(got["left_only"]), 2)
        self.assertEqual(len(got["right_only"]), 1)
        self.assertEqual(runner.calls[0][:2], ["robot", "diff"])
        self.assertIn("--format", runner.calls[0])
        self.assertIn("plain", runner.calls[0])

    def test_diff_agreement_is_read_from_report_not_exit_code(self):
        got = robot.diff("left.owl", "right.owl", exe="robot",
                         runner=diff_report_runner(text="Ontologies are identical\n", returncode=0))
        self.assertEqual((got["status"], got["changed"]), ("pass", False))

    def test_diff_nonzero_exit_is_error(self):
        got = robot.diff("left.owl", "right.owl", exe="robot", runner=diff_report_runner(returncode=2))
        self.assertEqual(got["status"], "error")
        self.assertIn("2", got["reason"])

    def test_diff_without_executable_is_not_run(self):
        with mock.patch.object(robot, "executable", return_value=None):
            got = robot.diff("left.owl", "right.owl", exe=None, runner=diff_report_runner())
        self.assertEqual(got["status"], "not_run")

    def test_summarize_diff_caps_listed_axioms(self):
        parsed = {"left_only": [f"Axiom {i}" for i in range(15)], "right_only": []}
        summary = robot.summarize_diff(parsed)
        self.assertEqual(summary["left_only"], 15)
        self.assertEqual(len(summary["left_axioms"]), 10)
        self.assertEqual(summary["right_only"], 0)

    def test_validate_profile_conforms(self):
        got = robot.validate_profile("ont.owl", "EL", exe="robot", runner=profile_runner(returncode=0))
        self.assertEqual((got["status"], got["conforms"], got["violations"]), ("pass", True, []))

    def test_validate_profile_lists_violations(self):
        got = robot.validate_profile("ont.owl", "EL", exe="robot",
                                     runner=profile_runner(violations="SubClassOf(<http://example.org/A> ObjectSomeValuesFrom(<http://example.org/p> <http://example.org/B>))\n", returncode=1))
        self.assertEqual(got["status"], "pass")
        self.assertFalse(got["conforms"])
        self.assertEqual(len(got["violations"]), 1)

    def test_validate_profile_rejects_unknown_profile(self):
        with self.assertRaises(ValueError):
            robot.validate_profile("ont.owl", "XY", exe="robot", runner=profile_runner())

    def test_verify_passes(self):
        got = robot.verify("ont.owl", "queries", exe="robot",
                           runner=verify_runner(result_files=("rule1.txt",), returncode=0))
        self.assertEqual((got["status"], got["passed"], got["result_files"]),
                         ("pass", True, ["rule1.txt"]))

    def test_verify_failed_rules_are_a_pass_with_passed_false(self):
        got = robot.verify("ont.owl", "queries", exe="robot",
                           runner=verify_runner(result_files=("rule1.txt",), returncode=1))
        self.assertEqual((got["status"], got["passed"]), ("pass", False))

    def test_verify_error_without_results_is_error(self):
        got = robot.verify("ont.owl", "queries", exe="robot", runner=verify_runner(returncode=1))
        self.assertEqual(got["status"], "error")

    def test_executable_prefers_sxc_robot(self):
        import tempfile
        with tempfile.NamedTemporaryFile() as tmp:
            with mock.patch.dict("os.environ", {"SXC_ROBOT": tmp.name}, clear=False):
                self.assertEqual(robot.executable(), tmp.name)


class OwlProfileRLTest(unittest.TestCase):
    def test_demo_config_is_dl_not_rl(self):
        got = owl_profile.detect_profile(demo_cfg())
        self.assertEqual(got["profile"], "DL")
        self.assertFalse(got["elk_applicable"])
        self.assertFalse(got["owlrl_applicable"])

    def test_el_config_is_el_not_rl(self):
        got = owl_profile.detect_profile(el_cfg())
        self.assertEqual(got["profile"], "EL")
        self.assertTrue(got["elk_applicable"])
        self.assertFalse(got["owlrl_applicable"])

    def test_complement_without_defined_classes_is_rl(self):
        cfg = rl_cfg()
        self.assertTrue(cfg.ontology.no_children)  # the complement axiom stays
        got = owl_profile.detect_profile(cfg)
        self.assertEqual(got["profile"], "RL")
        self.assertFalse(got["elk_applicable"])
        self.assertTrue(got["owlrl_applicable"])
        self.assertTrue(any("complement" in r for r in got["reasons"]))

    def test_rl_config_routes_to_hermit_with_owlrl_oracle(self):
        got = owl_profile.route(rl_cfg())
        self.assertEqual((got["profile"], got["primary"], got["crosscheck"]),
                         ("RL", "hermit", None))
        self.assertTrue(got["owlrl_applicable"])

    def test_defined_class_with_inverse_is_dl_not_rl(self):
        cfg = demo_cfg()
        cfg.ontology.no_children = []
        cfg.ontology.defined = [d for d in cfg.ontology.defined if d.kind == "has_parent"]
        got = owl_profile.detect_profile(cfg)
        self.assertEqual(got["profile"], "DL")
        self.assertFalse(got["owlrl_applicable"])


class AstreaTest(unittest.TestCase):
    def test_generate_shapes_covers_every_kind(self):
        ttl, described = astrea.generate_shapes(demo_cfg())
        kinds = {d["kind"] for d in described}
        # The demo configuration defines has_child, has_parent,
        # contains_class and class_used_as_part, and no_children.
        self.assertTrue({"no_children", "has_child", "has_parent", "contains_class",
                         "class_used_as_part"} <= kinds)
        self.assertIn("sh:maxCount 0", ttl)  # no_children
        self.assertIn("sh:minCount 1", ttl)  # defined kinds
        self.assertIn("sh:inversePath", ttl)  # has_parent / class_used_as_part
        for d in described:
            self.assertTrue(d["id"].startswith("astrea-"))
            self.assertTrue(d["ref"].startswith("ontology."))
        # class_with_child is the fifth defined kind; the demo does not
        # use it, so add one and check it generates.
        cfg = demo_cfg()
        cfg.ontology.defined.append(config.Defined(name="ProductWithChild", kind="class_with_child",
                                                   cls="product"))
        _ttl, described = astrea.generate_shapes(cfg)
        self.assertIn("class_with_child", {d["kind"] for d in described})

    def test_generate_shapes_empty_without_ontology(self):
        cfg = demo_cfg()
        cfg.ontology.defined = []
        cfg.ontology.no_children = []
        ttl, described = astrea.generate_shapes(cfg)
        self.assertEqual((ttl, described), ("", []))

    def test_shape_iris_match_generated_ids(self):
        cfg = demo_cfg()
        _ttl, described = astrea.generate_shapes(cfg)
        iris = astrea.shape_iris(cfg, described)
        self.assertEqual(set(iris), {d["id"] for d in described})
        for iri in iris.values():
            self.assertTrue(iri.startswith("http"))

    def test_expected_violations_uses_sql_members_not_shapes(self):
        cfg = demo_cfg()
        # Node 2 (product) has child node 1 (raw); node 3 (component) is alone.
        graph = SimpleNamespace(nodes={1: {"raw"}, 2: {"product"}, 3: {"component"}},
                                edges=[(2, 1)])
        # SQL defined-class memberships are canonical keys (canon.key form).
        sql_members = {"Composite": {"2"}, "UsedAsPart": {"1"}, "ContainsRaw": {"2"}}
        got = astrea.expected_violations(cfg, graph, sql_members)
        # Composite has a child, UsedAsPart has a parent, ContainsRaw
        # reaches a raw node through the closure, and the raw node has no
        # children: none of those shapes should flag anything.
        for sid in ("astrea-has-child-Composite", "astrea-has-parent-UsedAsPart",
                    "astrea-contains-class-ContainsRaw", "astrea-no-children-raw"):
            self.assertEqual(got[sid], set(), sid)
        # ProductUsedAsPart targets product nodes without a parent; node 2
        # has no parent, so it is the only expected violation.
        self.assertEqual(got["astrea-class-used-as-part-ProductUsedAsPart"],
                         {astrea._iri(cfg, "2")})

    def test_compare_marks_missing_shape_a_disagreement(self):
        got = astrea.compare({"a": {1}}, {"b": {1}})
        self.assertFalse(got["a"]["agree"])
        self.assertFalse(got["b"]["agree"])

    def test_compare_agrees_on_equal_sets(self):
        got = astrea.compare({"a": {1, 2}}, {"a": {1, 2}})
        self.assertTrue(got["a"]["agree"])
        self.assertEqual((got["a"]["expected_only"], got["a"]["actual_only"]), ([], []))


class RdfOntologyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        if importlib.util.find_spec("rdflib") is None:
            raise unittest.SkipTest("rdflib is not installed here; pip install rdflib")
    def test_data_graph_types_every_node(self):
        cfg = demo_cfg()
        graph = SimpleNamespace(nodes={1: {"leaf"}, 2: {"branch"}}, edges=[(2, 1)])
        g = rdf_ontology.data_graph(cfg, graph)
        from rdflib import URIRef
        from rdflib.namespace import RDF
        typed = list(g.triples((None, RDF.type, None)))
        self.assertEqual(len(typed), 2)
        subjects = {str(s) for s, _p, _o in typed}
        self.assertEqual(len(subjects), 2)
        # The one edge triple is present, between the two node IRIs.
        edge = URIRef("https://example.org/sxc-demo#has_component")
        self.assertEqual(len(list(g.triples((None, edge, None)))), 1)

    def test_closure_pairs_caps_at_limit(self):
        with self.assertRaises(ValueError):
            rdf_ontology.closure_pairs([(i, i + 1) for i in range(700)])

    def test_tbox_triples_subclass_edges_and_domain(self):
        cfg = demo_cfg()
        triples = rdf_ontology.tbox_triples(cfg)
        from rdflib.namespace import OWL, RDF, RDFS
        self.assertTrue(any(p == RDFS.subClassOf for _s, p, _o in triples))
        self.assertTrue(any(p == RDFS.subPropertyOf for _s, p, _o in triples))
        self.assertTrue(any(o == OWL.TransitiveProperty for _s, _p, o in triples))
        self.assertTrue(any(p == RDFS.domain for _s, p, _o in triples))


class OwlrlTest(unittest.TestCase):
    def test_available_matches_import(self):
        import importlib.util
        self.assertEqual(owlrl.available(), importlib.util.find_spec("owlrl") is not None)

    @unittest.skipUnless(owlrl.available(), "owlrl is not installed here; pip install owlrl rdflib")
    def test_closure_infers_subclass_typing(self):
        import rdflib
        from rdflib import URIRef
        from rdflib.namespace import RDF, RDFS
        g = rdflib.Graph()
        a, b, node = URIRef("http://example.org/A"), URIRef("http://example.org/B"), URIRef("http://example.org/Node")
        ind = URIRef("http://example.org/ind/1")
        g.add((a, RDFS.subClassOf, node))
        g.add((ind, RDF.type, a))
        inferred = owlrl.inferred_types(g, "http://example.org/Node")
        self.assertEqual(inferred, {"http://example.org/ind/1"})

    @unittest.skipUnless(owlrl.available(), "owlrl is not installed here; pip install owlrl rdflib")
    def test_closure_filters_axiomatic_triples(self):
        import rdflib
        from rdflib import URIRef
        from rdflib.namespace import RDF
        g = rdflib.Graph()
        ind = URIRef("http://example.org/ind/1")
        g.add((ind, RDF.type, URIRef("http://example.org/A")))
        added = owlrl.closure(g)
        subjects = {str(s) for s, _p, _o in added}
        self.assertTrue(all(s.startswith("http://example.org/ind/") for s in subjects))

    def test_compare_types_reports_both_directions(self):
        got = owlrl.compare_types({"a", "b"}, {"b", "c"})
        self.assertFalse(got["agree"])
        self.assertEqual((got["expected_only"], got["inferred_only"]), (["a"], ["c"]))


class RdfunitTest(unittest.TestCase):
    def _cfg(self):
        cfg = demo_cfg()
        return cfg

    def test_generate_tests_one_per_entity(self):
        cfg = self._cfg()
        tests = rdfunit.generate_tests(cfg)
        self.assertEqual([t["entity"] for t in tests], list(cfg.entities))
        for t in tests:
            self.assertEqual(t["minimum"], 1)
            self.assertTrue(t["id"].startswith("rdfunit:"))
            self.assertTrue(t["sparql"].startswith("ASK { ?s a <"))
            self.assertIn("SELECT count(*) FROM", t["sql"])

    def test_generate_tests_rejects_minimum_below_one(self):
        with self.assertRaises(ValueError):
            rdfunit.generate_tests(self._cfg(), minimum=0)

    def test_run_tests_pass_and_fail(self):
        cfg = self._cfg()
        counts = {ent.table: 0 if i == 0 else 3
                  for i, ent in enumerate(cfg.entities.values())}
        conn = FakeConn(counts)
        tests = rdfunit.generate_tests(cfg)
        got = rdfunit.run_tests(conn, cfg, tests)
        first = tests[0]["id"]
        self.assertEqual(got[first]["status"], "fail")
        self.assertEqual(got[first]["count"], 0)
        for t in tests[1:]:
            self.assertEqual(got[t["id"]]["status"], "pass")
            self.assertEqual(got[t["id"]]["count"], 3)

    def test_run_tests_database_error_is_error_not_pass(self):
        cfg = self._cfg()
        conn = FakeConn({}, error="42P01")
        tests = rdfunit.generate_tests(cfg)
        got = rdfunit.run_tests(conn, cfg, tests)
        for t in tests:
            self.assertEqual(got[t["id"]]["status"], "error")
            self.assertEqual(got[t["id"]]["sqlstate"], "42P01")

    def test_empty_entities_lists_only_zero_counts(self):
        results = {"rdfunit:a": {"status": "fail", "count": 0},
                   "rdfunit:b": {"status": "fail", "count": 2},
                   "rdfunit:c": {"status": "pass", "count": 5}}
        self.assertEqual(rdfunit.empty_entities(results), ["rdfunit:a"])


class FakeConn:
    """A stand-in database connection: counts are keyed by entity table
    name; error raises a psycopg-style error carrying a SQLSTATE."""

    def __init__(self, counts, error=None):
        self.counts = counts
        self.error = error
        self.closed = False

    def run(self, sql):
        if self.error:
            raise FakeDbError(self.error)
        for name, count in self.counts.items():
            # ident.qualified quotes the table ("sxc_demo"."part"), so
            # match on the unquoted table name.
            if name.split(".")[-1] in sql:
                return [(count,)]
        return [(0,)]

    def close(self):
        self.closed = True


class FakeDbError(Exception):
    """A stand-in psycopg error: shapes.sqlstate reads e.args[0]["C"]."""

    def __init__(self, sqlstate):
        self.sqlstate = sqlstate
        super().__init__({"C": sqlstate})


class StageRdfunitTest(unittest.TestCase):
    def test_stage_fails_empty_entity(self):
        cfg = demo_cfg()
        counts = {ent.table: 0 for ent in cfg.entities.values()}
        conn = FakeConn(counts)
        with mock.patch("semantic_crosscheck.stage_rdfunit.db.connect", return_value=conn):
            res = stage_rdfunit.run(cfg, SimpleNamespace(minimum=1), out=None)
        checks = {c.id: c for c in res.checks}
        self.assertTrue(all(c.status == "fail" for c in checks.values()))
        self.assertTrue(any("no rows" in n for n in res.not_proven))

    def test_stage_errors_when_database_unavailable(self):
        cfg = demo_cfg()
        with mock.patch("semantic_crosscheck.stage_rdfunit.db.connect", side_effect=FakeDbError("08001")):
            res = stage_rdfunit.run(cfg, SimpleNamespace(minimum=1), out=None)
        self.assertTrue(all(c.status == "error" for c in res.checks))
        self.assertTrue(all(c.detail.get("sqlstate") == "08001" for c in res.checks))

    def test_prepare_run_rejects_minimum_below_one(self):
        from semantic_crosscheck.result import StageError
        with self.assertRaises(StageError):
            stage_rdfunit.prepare_run(SimpleNamespace(minimum=0), out=None)


class StageRobotTest(unittest.TestCase):
    def test_stage_not_run_without_robot(self):
        cfg = demo_cfg()
        other = demo_cfg()
        args = SimpleNamespace(other_config="other.toml", profile="auto", verify_queries=None)
        with mock.patch("semantic_crosscheck.stage_robot.config.load", return_value=other), \
             mock.patch("semantic_crosscheck.stage_robot.robot.executable", return_value=None):
            res = stage_robot.run(cfg, args, out=None)
        self.assertTrue(all(c.status == "not_run" for c in res.checks))
        self.assertTrue(any("robot did not run" in n for n in res.not_proven))

    def test_prepare_run_requires_other_config_file(self):
        from semantic_crosscheck.result import StageError
        with self.assertRaises(StageError):
            stage_robot.prepare_run(SimpleNamespace(other_config="missing.toml", profile="auto",
                                                    verify_queries=None), out=None)

    def test_prepare_run_rejects_unknown_profile(self):
        from semantic_crosscheck.result import StageError
        with mock.patch("pathlib.Path.is_file", return_value=True):
            with self.assertRaises(StageError):
                stage_robot.prepare_run(SimpleNamespace(other_config="other.toml", profile="XY",
                                                        verify_queries=None), out=None)


class ShaclCorpusViolationTuplesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        if importlib.util.find_spec("rdflib") is None:
            raise unittest.SkipTest("rdflib is not installed here; pip install rdflib")
    def test_violation_tuples_from_pyshacl_style_report(self):
        import rdflib
        from rdflib import BNode, Literal, URIRef
        from rdflib.namespace import RDF
        SH = "http://www.w3.org/ns/shacl#"
        g = rdflib.Graph()
        root = BNode()
        g.add((root, RDF.type, URIRef(SH + "ValidationReport")))
        g.add((root, URIRef(SH + "conforms"), Literal(False)))
        result = BNode()
        g.add((root, URIRef(SH + "result"), result))
        g.add((result, RDF.type, URIRef(SH + "ValidationResult")))
        g.add((result, URIRef(SH + "focusNode"), URIRef("http://example.org/node/1")))
        g.add((result, URIRef(SH + "resultPath"), URIRef("http://example.org/p")))
        g.add((result, URIRef(SH + "sourceConstraintComponent"), URIRef(SH + "MinCountConstraintComponent")))
        g.add((result, URIRef(SH + "resultSeverity"), URIRef(SH + "Violation")))
        got = shacl_corpus.violation_tuples(g)
        self.assertEqual(got, {("http://example.org/node/1", "http://example.org/p",
                                SH + "MinCountConstraintComponent", SH + "Violation")})

    def test_violation_tuples_tolerates_missing_path(self):
        import rdflib
        from rdflib import BNode, URIRef
        from rdflib.namespace import RDF
        SH = "http://www.w3.org/ns/shacl#"
        g = rdflib.Graph()
        result = BNode()
        g.add((result, RDF.type, URIRef(SH + "ValidationResult")))
        g.add((result, URIRef(SH + "focusNode"), URIRef("http://example.org/node/1")))
        g.add((result, URIRef(SH + "sourceConstraintComponent"), URIRef(SH + "ClassConstraintComponent")))
        g.add((result, URIRef(SH + "resultSeverity"), URIRef(SH + "Violation")))
        got = shacl_corpus.violation_tuples(g)
        self.assertEqual(got, {("http://example.org/node/1", None,
                                SH + "ClassConstraintComponent", SH + "Violation")})


if __name__ == "__main__":
    unittest.main()
