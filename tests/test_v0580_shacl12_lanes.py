"""v0.58.0: SHACL 1.2 suite pin 4198021 and all-lane enumeration.

The loader now enumerates every lane the suite's top manifest includes
(core, sparql, node-expr, inference-rules, ui). Only sht:Validate entries
run; sht:Failure expectations run as expected engine failures;
sht:EvalNodeExpr / sht:Infer / sht:EvalOrder entries are recorded
not_run with their entry type as the reason. Core case ids keep their
pre-0.58.0 form. The mini-suite below is original synthetic Turtle in
the W3C format; no W3C file is copied here.
"""

import os
import tempfile
import unittest
from pathlib import Path

import pgfixture  # noqa: F401
from semantic_crosscheck import semops_shacl, shacl12_corpus

FULLSTACK = os.environ.get("SXC_TEST_FULLSTACK") == "1"

PREFIXES = """@prefix ex: <https://example.org/sxc12#> .
@prefix mf: <http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix shnex: <http://www.w3.org/ns/shacl-node-expr#> .
@prefix sht: <http://www.w3.org/ns/shacl-test#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""

CORE_CASE = PREFIXES + """
ex:PersonShape rdf:type sh:NodeShape ; sh:targetClass ex:Person ;
  sh:property [ sh:path ex:name ; sh:minCount 1 ] .
ex:alice rdf:type ex:Person .
<> rdf:type mf:Manifest ; mf:entries ( <name-001> ) .
<name-001> rdf:type sht:Validate ; rdfs:label "name 001" ;
  mf:action [ sht:dataGraph <> ; sht:shapesGraph <> ] ;
  mf:requires sht:Core ;
  mf:result [ rdf:type sh:ValidationReport ; sh:conforms "false"^^xsd:boolean ;
    sh:result [ rdf:type sh:ValidationResult ; sh:focusNode ex:alice ;
      sh:resultPath ex:name ; sh:resultSeverity sh:Violation ;
      sh:sourceConstraintComponent sh:MinCountConstraintComponent ;
      sh:sourceShape ex:PersonShape ] ] ;
  mf:status sht:approved .
"""

SPARQL_CASE = PREFIXES + """
ex:Shape rdf:type sh:NodeShape ; sh:targetNode ex:alice ;
  sh:sparql [ sh:select "SELECT $this WHERE { $this ex:name ?name }" ] .
<> rdf:type mf:Manifest ; mf:entries ( <failure-001> ) .
<failure-001> rdf:type sht:Validate ; rdfs:label "expected failure" ;
  mf:action [ sht:dataGraph <> ; sht:shapesGraph <> ] ;
  mf:requires sht:SPARQLValidation ;
  mf:result sht:Failure ;
  mf:status sht:approved .
"""

NODE_EXPR_CASE = PREFIXES + """
<> rdf:type mf:Manifest ; mf:entries ( <sum-001> ) .
<sum-001> rdf:type sht:EvalNodeExpr ; rdfs:label "sum" ;
  mf:action [ sht:nodeExpr [ shnex:sum ( 4 5 3 ) ] ] ;
  mf:requires sht:NodeExpr ;
  mf:result ( 12 ) ;
  mf:status sht:approved .
"""

INFER_CASE = PREFIXES + """
<> rdf:type mf:Manifest ; mf:entries ( <infer-001> ) .
<infer-001> rdf:type sht:Infer ; rdfs:label "infer" ;
  mf:action [ sht:dataGraph <> ; sht:shapesGraph <> ] ;
  mf:requires sht:InferenceRules ;
  mf:result ( ( ex:a ex:b ex:c ) ) ;
  mf:status sht:approved .
"""


def write_lane_suite(root):
    tests = Path(root) / "shacl12-test-suite" / "tests"
    lanes = {"core": CORE_CASE, "sparql": SPARQL_CASE,
             "node-expr": NODE_EXPR_CASE, "inference-rules": INFER_CASE}
    (tests).mkdir(parents=True)
    (tests / "manifest.ttl").write_text(
        PREFIXES + "<> rdf:type mf:Manifest .\n", encoding="utf-8")
    for lane in shacl12_corpus.SHACL12_LANES:
        (tests / lane).mkdir()
        if lane in lanes:
            (tests / lane / "manifest.ttl").write_text(
                PREFIXES + "<> rdf:type mf:Manifest ; mf:include <case-001.ttl> .\n",
                encoding="utf-8")
            (tests / lane / "case-001.ttl").write_text(lanes[lane], encoding="utf-8")
        else:
            (tests / lane / "manifest.ttl").write_text(
                PREFIXES + "<> rdf:type mf:Manifest .\n", encoding="utf-8")
    return root


class Shacl12LanesTest(unittest.TestCase):
    def setUp(self):
        try:
            import pyoxigraph  # noqa: F401
        except ImportError:
            if FULLSTACK:
                self.fail("pyoxigraph must be installed in the integration job")
            self.skipTest("pyoxigraph not installed")

    def test_lane_enumeration_and_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_lane_suite(tmp)
            cases, _files, _sha = shacl12_corpus.load_shacl12_suite(tmp)
        by_id = {case.id: case for case in cases}
        # Core ids keep their pre-0.58.0 form; other lanes carry the lane.
        self.assertEqual(by_id["name-001"].reason, "")
        self.assertTrue(by_id["sparql/failure-001"].expected_failure)
        self.assertEqual(by_id["sparql/failure-001"].reason, "")
        # Since v0.59.0 EvalNodeExpr/Infer entries are runnable PurRDF cases.
        self.assertEqual(by_id["node-expr/sum-001"].reason, "")
        self.assertEqual(by_id["node-expr/sum-001"].kind, "EvalNodeExpr")
        self.assertEqual(by_id["inference-rules/infer-001"].reason, "")
        self.assertEqual(by_id["inference-rules/infer-001"].kind, "Infer")

    def test_lane_run_records_not_run_reasons(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_lane_suite(tmp)
            result = shacl12_corpus.run_suite(tmp, True, 30000)
        ids = {check.id: check for check in result.checks}
        self.assertEqual(ids["shacl12_suite:suite"].status, "not_run")
        for check_id, reason in (
                ("shacl12_suite:semops:node-expr/sum-001", "EvalNodeExpr"),
                ("shacl12_suite:semops:inference-rules/infer-001", "Infer")):
            self.assertEqual(ids[check_id].status, "not_run")
            self.assertEqual(ids[check_id].detail["reason"], reason)
        if semops_shacl.available():
            core = ids["shacl12_suite:semops:name-001"]
            self.assertEqual((core.status, core.detail["support"]), ("pass", "supported"))
            failure = ids["shacl12_suite:semops:sparql/failure-001"]
            self.assertEqual(failure.status, "pass")
            self.assertIn(failure.detail["support"], ("supported", "unsupported"))
            self.assertTrue(failure.detail["expected_failure"])
        elif FULLSTACK:
            self.fail("the SemOps shacl engine must be installed in the integration job")


if __name__ == "__main__":
    unittest.main()
