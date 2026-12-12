"""Astrea membership and path contracts on synthetic BOMs with the actual pySHACL engine."""
import importlib.util
import unittest
from unittest import mock

import pgfixture
from semantic_crosscheck import astrea, config, owl, rdf_ontology, report, shacl_check, stage_reason
from semantic_crosscheck.result import Result


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("rdflib", "pyshacl")),
                     "needs pinned pySHACL and rdflib")
class AstreaRegressionTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(pgfixture.DEMO_CONFIG)
        self.graph = owl.Graph({1: {"product"}, 2: {"raw"}}, [(1, 2)])
        self.members = {"Composite": {"1"}, "UsedAsPart": {"2"}, "ContainsRaw": {"1"}, "ProductUsedAsPart": set()}

    def check_shapes(self):
        result = Result("reason")
        stage_reason._astrea(self.cfg, self.graph, self.members, result)
        self.assertEqual(len(result.checks), 5)
        self.assertEqual(report.stage_status(result.to_dict()), result.status)
        return {c.id.rsplit("-", 1)[1]: c for c in result.checks}

    def test_integer_and_text_keys_preserve_all_defined_memberships(self):
        from rdflib import RDF, URIRef
        for key_type in (int, str):
            with self.subTest(key_type=key_type):
                a, b = key_type(1), key_type(2)
                self.graph = owl.Graph({a: {"assembly"}, b: {"raw"}}, [(a, b)])
                data = rdf_ontology.data_graph(self.cfg, self.graph, self.members)
                for name, keys in self.members.items():
                    target = URIRef(self.cfg.ontology.iri + name)
                    self.assertEqual(set(data.subjects(RDF.type, target)),
                                     {URIRef(astrea._iri(self.cfg, k)) for k in keys})
                checks = self.check_shapes()
                self.assertEqual([checks[name].detail["targets"] for name in ("Composite", "UsedAsPart", "ContainsRaw")],
                                 [1, 1, 1])
                self.assertTrue(all(c.status == "pass" for c in checks.values()))

    def test_missing_node_and_colliding_canonical_keys_are_errors(self):
        for nodes in ({1: {"assembly"}}, {1: {"assembly"}, "1": {"product"}, 2: {"raw"}}):
            with self.subTest(size=len(nodes)):
                self.graph = owl.Graph(nodes, [])
                self.assertTrue(all(c.status == "error" and c.detail["reason"] == "membership_mismatch"
                                    for c in self.check_shapes().values()))

    def test_unavailable_membership_does_not_pass_as_an_empty_class(self):
        del self.members["ContainsRaw"]
        checks = self.check_shapes()
        self.assertEqual(checks["ContainsRaw"].status, "not_run")
        self.assertEqual(checks["UsedAsPart"].status, "pass")

    def test_dropped_target_is_an_error_even_when_the_violation_sets_are_empty(self):
        data = rdf_ontology.data_graph(self.cfg, self.graph, self.members)
        from rdflib import RDF, URIRef
        data.remove((None, RDF.type, URIRef(self.cfg.ontology.iri + "Composite")))
        with mock.patch.object(rdf_ontology, "data_graph", return_value=data):
            check = self.check_shapes()["Composite"]
        self.assertEqual((check.status, check.detail["reason"]), ("error", "membership_mismatch"))

    def test_genuinely_empty_class_is_disclosed(self):
        self.graph = owl.Graph({"01": {"assembly"}}, [])
        result = Result("reason")
        stage_reason._astrea(self.cfg, self.graph, {name: set() for name in self.members}, result)
        self.assertTrue(all(c.detail["targets"] == 0 for c in result.checks))
        self.assertTrue(any("Composite: no target nodes" in note for note in result.not_proven))
        with self.assertRaises(rdf_ontology.MembershipMismatch):
            rdf_ontology.data_graph(self.cfg, self.graph, {"Composite": {"1"}})

    def test_inverse_violation_is_counted_and_compared(self):
        checks = self.check_shapes()
        self.assertTrue(all(c.status == "pass" for c in checks.values()))
        inverse = checks["ProductUsedAsPart"].detail
        self.assertEqual((inverse["expected"], inverse["flagged"], inverse["targets"]), (1, 1, 1))

    def test_inverse_path_compared_by_structure_and_rejects_malformed_variants(self):
        import pyshacl
        from rdflib import BNode, Graph, SH, URIRef
        data = rdf_ontology.data_graph(self.cfg, self.graph, self.members)
        shapes = shacl_check.shapes_graph(astrea.generate_shapes(self.cfg)[0])
        ok, original, _ = pyshacl.validate(data, shacl_graph=shapes, inference="none", allow_warnings=True)
        self.assertFalse(ok)
        result, path = next(original.subject_objects(SH.resultPath))
        edge = original.value(path, SH.inversePath)
        self.assertIsInstance(edge, URIRef)
        wrong = URIRef("urn:wrong")
        for properties in ([(SH.inversePath, edge)], [], [(SH.inversePath, wrong)],
                           [(SH.inversePath, edge), (SH.inversePath, wrong)],
                           [(SH.inversePath, edge), (SH.zeroOrMorePath, edge)]):
            with self.subTest(properties=properties):
                graph = Graph()
                graph += original
                replacement = BNode()
                graph.set((result, SH.resultPath, replacement))
                for predicate, value in properties:
                    graph.add((replacement, predicate, value))
                with mock.patch.object(pyshacl, "validate", return_value=(False, graph, "")):
                    if properties == [(SH.inversePath, edge)]:
                        self.assertIs(shacl_check.validate(data, shapes), graph)
                    else:
                        with self.assertRaises(shacl_check.ValidationError):
                            shacl_check.validate(data, shapes)

    def test_contains_class_requires_one_matching_descendant_among_mixed_classes(self):
        self.graph = owl.Graph({1: {"assembly"}, 2: {"raw"}, 3: {"component"}}, [(1, 2), (1, 3)])
        self.members["UsedAsPart"].add("3")
        check = self.check_shapes()["ContainsRaw"]
        self.assertEqual(check.status, "pass")
        self.assertEqual(check.detail["flagged"], 0)
        self.graph.nodes[2] = {"component"}
        check = self.check_shapes()["ContainsRaw"]
        self.assertEqual(check.status, "pass")
        self.assertEqual(check.detail["flagged"], 1)
