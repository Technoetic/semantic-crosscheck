"""v0.54.0: SHACL 1.2 suite lane, SemOps oracle, ROBOT extract/report, Jena SERVICE guard.

Unit tests cover the adapters' pure parts, the suite loader on an original
synthetic mini-suite in the W3C format (no W3C file is copied here), and the
SERVICE refusal. Real-tool tests register only when their tool is
provisioned (the ROBOT pattern); under SXC_TEST_FULLSTACK=1 (the integration
job) a missing tool fails instead of skipping, so the SemOps engine runs the
pinned SHACL 1.2 approved Core lane and ROBOT extracts and reports for real.
"""

import argparse
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pgfixture  # noqa: F401
from semantic_crosscheck import robot, semops_shacl, shacl12_corpus, shacl_corpus, stage_robot
from semantic_crosscheck.result import StageError

FULLSTACK = os.environ.get("SXC_TEST_FULLSTACK") == "1"

PREFIXES = """@prefix ex: <https://example.org/sxc12#> .
@prefix mf: <http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix sht: <http://www.w3.org/ns/shacl-test#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""

CASE = PREFIXES + """
ex:PersonShape rdf:type sh:NodeShape ; sh:targetClass ex:Person ;
  sh:property [ sh:path ex:name ; sh:minCount 1 ] .
<> rdf:type mf:Manifest ; mf:entries ( <name-001> <name-002> ) .
<name-001> rdf:type sht:Validate ; rdfs:label "name 001" ;
  mf:action [ sht:dataGraph <name-001-data.ttl> ; sht:shapesGraph <> ] ;
  mf:requires sht:Core ;
  mf:result [ rdf:type sh:ValidationReport ; sh:conforms "false"^^xsd:boolean ;
    sh:result [ rdf:type sh:ValidationResult ; sh:focusNode ex:alice ;
      sh:resultPath ex:name ; sh:resultSeverity sh:Violation ;
      sh:sourceConstraintComponent sh:MinCountConstraintComponent ;
      sh:sourceShape ex:PersonShape ] ] ;
  mf:status sht:approved .
<name-002> rdf:type sht:Validate ; rdfs:label "name 002 (proposed)" ;
  mf:action [ sht:dataGraph <name-001-data.ttl> ; sht:shapesGraph <> ] ;
  mf:result [ rdf:type sh:ValidationReport ; sh:conforms "true"^^xsd:boolean ] ;
  mf:status sht:proposed .
"""

DATA = PREFIXES + "ex:alice rdf:type ex:Person .\n"


def write_mini_suite(root):
    tests = Path(root) / "shacl12-test-suite" / "tests"
    core = tests / "core"
    (core / "node").mkdir(parents=True)
    (tests / "manifest.ttl").write_text(
        PREFIXES + "<> rdf:type mf:Manifest ; mf:include <core/manifest.ttl> .\n", encoding="utf-8")
    for lane in ("sparql", "node-expr", "inference-rules", "ui"):
        (tests / lane).mkdir()
        (tests / lane / "manifest.ttl").write_text(
            PREFIXES + "<> rdf:type mf:Manifest .\n", encoding="utf-8")
    (core / "manifest.ttl").write_text(
        PREFIXES + "<> rdf:type mf:Manifest ; mf:include <node/manifest.ttl> .\n", encoding="utf-8")
    (core / "node" / "manifest.ttl").write_text(
        PREFIXES + "<> rdf:type mf:Manifest ; mf:include <name-001.ttl> .\n", encoding="utf-8")
    (core / "node" / "name-001.ttl").write_text(CASE, encoding="utf-8")
    (core / "node" / "name-001-data.ttl").write_text(DATA, encoding="utf-8")
    return root


class SemopsOracleTest(unittest.TestCase):
    def require_semops(self):
        if not semops_shacl.available():
            if FULLSTACK:
                self.fail("the SemOps shacl engine must be installed in the integration job")
            self.skipTest("shacl (SemOps) not installed")

    def test_validate_tuples_and_conforms(self):
        self.require_semops()
        got = semops_shacl.validate(
            "@prefix ex: <https://example.org/e#> . ex:alice a ex:Person .",
            "@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix ex: <https://example.org/e#> ."
            " ex:S a sh:NodeShape ; sh:targetClass ex:Person ;"
            " sh:property [ sh:path ex:name ; sh:minCount 1 ] .")
        self.assertEqual(got["status"], "pass")
        self.assertFalse(got["conforms"])
        self.assertEqual(got["tuples"], [("https://example.org/e#alice", "https://example.org/e#name",
                                          "http://www.w3.org/ns/shacl#MinCountConstraintComponent",
                                          "http://www.w3.org/ns/shacl#Violation")])
        self.assertEqual(semops_shacl.version(), "0.35.0")

    def test_draft_matrix_positive_control(self):
        self.require_semops()
        args = argparse.Namespace(jena_home=None)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SXC_JENA_HOME", None)
            result = shacl12_corpus.run_draft(args, 30000)
        semops = {check.id: check for check in result.checks if ":semops:" in check.id}
        self.assertEqual(len(semops), 4)
        for case_id in ("target_where", "derived_values", "explicit_shape_target"):
            check = semops[f"shacl12:semops:{case_id}"]
            self.assertEqual((check.status, check.detail["support"]), ("pass", "supported"), case_id)
        # Inference rules do not run under the default inference="none", and
        # the wheel's rule runner rejects the draft rule's prefix declaration
        # under inference="rules" (measured 2026-12-15): unsupported, recorded.
        rule = semops["shacl12:semops:sparql_rule"]
        self.assertEqual((rule.status, rule.detail["support"]), ("pass", "unsupported"))


class Shacl12SuiteLoaderTest(unittest.TestCase):
    def setUp(self):
        # Manifest parsing is pyoxigraph's (RDF 1.2 reifier syntax); the unit
        # job installs no reason requirements, so these skip there and fail
        # under FULLSTACK, where pyoxigraph is provisioned.
        try:
            import pyoxigraph  # noqa: F401
        except ImportError:
            if FULLSTACK:
                self.fail("pyoxigraph must be installed in the integration job")
            self.skipTest("pyoxigraph not installed")

    def test_mini_suite_classification_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_mini_suite(tmp)
            cases, files, sha256 = shacl12_corpus.load_shacl12_suite(tmp)
        self.assertEqual(len(files), 8)
        self.assertRegex(sha256, r"^[0-9a-f]{64}$")
        by_id = {case.id: case for case in cases}
        self.assertEqual(by_id["node/name-001"].reason, "")
        self.assertEqual(by_id["node/name-001"].expected,
                         (("https://example.org/sxc12#alice", "https://example.org/sxc12#name",
                           "http://www.w3.org/ns/shacl#MinCountConstraintComponent",
                           "http://www.w3.org/ns/shacl#Violation"),))
        self.assertEqual(by_id["node/name-002"].reason, "status_not_approved")

    def test_mini_suite_run_unpinned_and_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_mini_suite(tmp)
            refused = shacl12_corpus.run_suite(tmp, False, 30000)
            self.assertTrue(all(check.status == "not_run" for check in refused.checks))
            self.assertFalse(refused.inputs["shacl12_suite_pinned"])
            allowed = shacl12_corpus.run_suite(tmp, True, 30000)
        ids = {check.id: check for check in allowed.checks}
        self.assertEqual(ids["shacl12_suite:suite"].status, "not_run")
        self.assertEqual(ids["shacl12_suite:semops:node/name-002"].detail["reason"],
                         "status_not_approved")
        case = ids["shacl12_suite:semops:node/name-001"]
        if semops_shacl.available():
            self.assertEqual((case.status, case.detail["support"]), ("pass", "supported"))
        elif FULLSTACK:
            self.fail("the SemOps shacl engine must be installed in the integration job")
        else:
            self.assertEqual(case.status, "not_run")

    def test_missing_lane_is_environment_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(StageError):
                shacl12_corpus.load_shacl12_suite(tmp)

    def test_pinned_constants(self):
        self.assertRegex(shacl12_corpus.SHACL12_SUITE_SHA256, r"^[0-9a-f]{64}$")
        self.assertRegex(shacl_corpus.W3C_SUITE_COMMIT, r"^[0-9a-f]{40}$")


@unittest.skipUnless(os.environ.get("SXC_W3C_SHACL_SUITE") or FULLSTACK,
                     "the pinned W3C checkout is provisioned only in the integration job")
class Shacl12SuiteRealTest(unittest.TestCase):
    def test_all_lanes_matrix(self):
        root = os.environ["SXC_W3C_SHACL_SUITE"]
        result = shacl12_corpus.run_suite(root, False, 30000)
        self.assertTrue(result.inputs["shacl12_suite_pinned"],
                        "SXC_W3C_SHACL_SUITE must hold the pinned commit")
        self.assertEqual(result.inputs["semops_version"], "0.35.0")
        self.assertEqual(result.inputs["purrdf_version"], "5.1.1")
        supports = {}
        for check in result.checks:
            supports[check.detail.get("support")] = supports.get(check.detail.get("support"), 0) + 1
        # Measured 2026-12-19 on the pinned suite (4198021), all lanes
        # (609 entries). SemOps shacl 0.35.0 Validate: core 137
        # supported / 24 unsupported / 1 error, sparql 71 / 16 / 10,
        # node-expr 6 / 2, inference-rules 0 / 6 (214 / 48 / 11).
        # PurRDF 5.1.1 (since v0.59.0) EvalNodeExpr 264 / 9 / 3 and
        # Infer 41 / 1 / 0 add 305 / 10 / 3. EvalOrder, unapproved
        # entries and the semops lines of EvalNodeExpr/Infer entries
        # are not_run (no support detail).
        self.assertEqual(supports, {"supported": 519, "unsupported": 58,
                                    "error": 14, None: 336})


class JenaServiceGuardTest(unittest.TestCase):
    def test_service_shapes_refused_before_jena(self):
        with tempfile.TemporaryDirectory() as tmp:
            shapes = Path(tmp) / "shapes.ttl"
            shapes.write_text(
                '@prefix sh: <http://www.w3.org/ns/shacl#> . ex:S a sh:NodeShape ;'
                ' sh:target [ a sh:SPARQLTarget ; sh:select "SELECT ?this WHERE {'
                ' SERVICE <http://127.0.0.1:9/sparql> { ?this a ?c } }" ] .',
                encoding="utf-8")
            data = Path(tmp) / "data.ttl"
            data.write_text("", encoding="utf-8")
            with self.assertRaises(shacl_corpus.CorpusError) as caught:
                shacl_corpus.validate_jena(Path(tmp), "java", data, shapes, 1000)
            self.assertEqual(caught.exception.reason, "sparql_service_blocked")


class RobotExtractReportTest(unittest.TestCase):
    def test_parse_report_counts(self):
        parsed = robot.parse_report(
            "Level\tRule Name\tSubject\tProperty\tValue\n"
            "ERROR\tmissing_label\thttps://example.org/ont#Dog\trdfs:label\t\n"
            "WARN\tmissing_definition\thttps://example.org/ont#Dog\tIAO:0000115\t\n")
        self.assertEqual(parsed, {"levels": {"ERROR": 1, "WARN": 1},
                                  "rules": {"missing_label": 1, "missing_definition": 1},
                                  "violations": 2})
        with self.assertRaises(ValueError):
            robot.parse_report("not a report\n")

    def test_extract_and_report_with_fake_runner(self):
        def runner(command, **kwargs):
            out = Path(command[command.index("--output") + 1])
            if command[1] == "extract":
                out.write_text("<owl:Ontology/>", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, "", "")
            out.write_text("Level\tRule Name\tSubject\tProperty\tValue\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        got = robot.extract("ont.owl", "STAR", ["https://example.org/ont#Dog"],
                            exe="robot", runner=runner)
        self.assertEqual((got["status"], got["terms"]), ("pass", 1))
        self.assertGreater(got["module_bytes"], 0)
        got = robot.report("ont.owl", "ERROR", exe="robot", runner=runner)
        self.assertEqual((got["status"], got["passed"], got["violations"]), ("pass", True, 0))
        with self.assertRaises(ValueError):
            robot.extract("ont.owl", "MIREOT", ["x"], exe="robot", runner=runner)
        with self.assertRaises(ValueError):
            robot.report("ont.owl", "FATAL", exe="robot", runner=runner)

    def test_prepare_run_validates_options(self):
        base = {"other_config": __file__, "profile": "auto", "verify_queries": None,
                "extract_method": None, "report_fail_on": None}
        stage_robot.prepare_run(argparse.Namespace(**base), None)
        for bad in ({"extract_method": "MIREOT"}, {"report_fail_on": "FATAL"}):
            with self.assertRaises(StageError):
                stage_robot.prepare_run(argparse.Namespace(**{**base, **bad}), None)


if os.environ.get("SXC_TEST_ROBOT_JAR") or FULLSTACK:
    class RobotExtractReportCliTest(unittest.TestCase):
        @staticmethod
        def run_jar(command, **kwargs):
            jar = Path(os.environ["SXC_TEST_ROBOT_JAR"]).resolve(strict=True)
            java = os.environ.get("SXC_JAVA") or "java"
            return subprocess.run([java, "-jar", str(jar), *command[1:]], **kwargs)

        def test_extract_and_report_on_synthetic_ontology(self):
            with tempfile.TemporaryDirectory() as tmp:
                ont = Path(tmp) / "ont.owl"
                ont.write_text(
                    "@prefix : <https://example.org/ont#> .\n"
                    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
                    "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
                    "<https://example.org/ont> a owl:Ontology .\n"
                    ":Animal a owl:Class .\n"
                    ":Dog a owl:Class ; rdfs:subClassOf :Animal .\n",
                    encoding="utf-8")
                got = robot.extract(str(ont), "STAR", ["https://example.org/ont#Dog"],
                                    exe="robot", runner=self.run_jar)
                self.assertEqual(got["status"], "pass", got["reason"])
                got = robot.report(str(ont), "ERROR", exe="robot", runner=self.run_jar)
                self.assertEqual(got["status"], "pass", got["reason"])
                # No labels, title, license or description: ROBOT's QC fails it.
                self.assertFalse(got["passed"])
                self.assertGreater(got["levels"].get("ERROR", 0), 0)
                self.assertIn("missing_label", got["rules"])
