"""Unit tests for the v0.48.0 external oracles: Ontop, pySHACL gold, ELK, OOPS!,
Trav-SHACL ordering and shacl-engine. No database, no Java, no network: every
external executable is a stub runner or a stub opener, and every unavailable
oracle is exercised through its not_run path."""

import json
import subprocess
import unittest
import urllib.error
from types import SimpleNamespace
from unittest import mock

import pgfixture  # noqa: F401  (puts the scripts directory on sys.path)

from semantic_crosscheck import (config, elk, ontop, oops, owl_profile, pyshacl_gold,
                                 shacl_check, shacl_engine, shacl_order)


def demo_cfg():
    return config.load(pgfixture.DEMO_CONFIG)


def el_cfg():
    """A configuration whose ontology fits OWL 2 EL: existential restrictions
    only, no complement, no inverse."""
    cfg = demo_cfg()
    cfg.ontology.no_children = []
    cfg.ontology.defined = [d for d in cfg.ontology.defined if d.kind in ("has_child", "contains_class")]
    return cfg


class FakeCompleted:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def stub_runner(stdout="", returncode=0):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return FakeCompleted(returncode, stdout)

    run.calls = calls
    return run


class OwlProfileTest(unittest.TestCase):
    def test_demo_config_is_dl(self):
        got = owl_profile.detect_profile(demo_cfg())
        self.assertEqual(got["profile"], "DL")
        self.assertFalse(got["elk_applicable"])
        self.assertTrue(any("complement" in r for r in got["reasons"]))
        self.assertTrue(any("Inverse" in r for r in got["reasons"]))

    def test_el_config_routes_to_elk_with_hermit_crosscheck(self):
        got = owl_profile.route(el_cfg())
        self.assertEqual((got["profile"], got["primary"], got["crosscheck"]),
                         ("EL", "elk", "hermit"))
        self.assertTrue(got["elk_applicable"])

    def test_dl_config_routes_to_hermit_only(self):
        got = owl_profile.route(demo_cfg())
        self.assertEqual((got["primary"], got["crosscheck"]), ("hermit", None))


class ElkTest(unittest.TestCase):
    def test_executable_prefers_jar_env_and_refuses_relative_jar(self):
        with mock.patch.dict("os.environ", {"SXC_ELK_JAR": "relative/elk.jar"}, clear=False):
            self.assertIsNone(elk.executable())
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(elk.executable())

    def test_parse_taxonomy_closes_direct_parents_and_equivalences(self):
        # The real ELK taxonomy lists direct parents only; equivalence groups
        # are mutual, unsatisfiable classes are equivalent to owl:Nothing.
        text = (
            "Ontology(\n"
            "Declaration(Class(<https://example.org/e#A>))\n"
            "EquivalentClasses(<https://example.org/e#A> <https://example.org/e#B>)\n"
            "SubClassOf(<https://example.org/e#B> <https://example.org/e#C>)\n"
            "EquivalentClasses(<http://www.w3.org/2002/07/owl#Nothing> <https://example.org/e#D>)\n"
            ")\n"
        )
        got = elk.parse_taxonomy(text)
        self.assertEqual(got["subsumptions"], {
            ("https://example.org/e#A", "https://example.org/e#B"),
            ("https://example.org/e#B", "https://example.org/e#A"),
            ("https://example.org/e#A", "https://example.org/e#C"),
            ("https://example.org/e#B", "https://example.org/e#C"),
        })
        self.assertEqual(got["unsatisfiable"], ["https://example.org/e#D"])
        self.assertTrue(got["consistent"])

    def test_parse_taxonomy_rejects_unknown_lines_and_reads_inconsistency(self):
        with self.assertRaises(ValueError):
            elk.parse_taxonomy("Ontology(\nSubClassOf(ex:A ex:B)\n)\n")
        text = ("Ontology(\nEquivalentClasses(<http://www.w3.org/2002/07/owl#Nothing> "
                "<http://www.w3.org/2002/07/owl#Thing> <https://example.org/e#A>)\n)\n")
        got = elk.parse_taxonomy(text)
        self.assertFalse(got["consistent"])
        self.assertEqual(got["unsatisfiable"], ["https://example.org/e#A"])

    def test_functional_text_exports_the_el_fragment_with_abox(self):
        from semantic_crosscheck import owl
        cfg = el_cfg()
        graph = owl.Graph({1: {"product"}, 2: {"raw"}}, [(1, 2)])
        text = elk.functional_text(cfg, graph)
        self.assertIn("SubClassOf(<https://example.org/sxc-demo#Product> "
                      "<https://example.org/sxc-demo#part>)", text)
        self.assertIn("DisjointClasses(", text)
        self.assertIn("EquivalentClasses(<https://example.org/sxc-demo#Composite> "
                      "ObjectIntersectionOf(", text)
        self.assertIn("ClassAssertion(<https://example.org/sxc-demo#Product> "
                      "<https://example.org/sxc-demo#node/n0>)", text)
        self.assertIn("ObjectPropertyAssertion(<https://example.org/sxc-demo#has_component> "
                      "<https://example.org/sxc-demo#node/n0> "
                      "<https://example.org/sxc-demo#node/n1>)", text)
        with self.assertRaises(ValueError):
            elk.functional_text(demo_cfg(), graph)  # DL: no_children + inverse kinds

    def test_classify_with_stub_reads_the_taxonomy_file(self):
        def run(command, **_kwargs):
            taxonomy = command[command.index("-o") + 1]
            with open(taxonomy, "w", encoding="utf-8") as stream:
                stream.write("Ontology(\nSubClassOf(<https://example.org/e#A> "
                             "<https://example.org/e#B>)\n)\n")
            return FakeCompleted(0, "")

        calls = []

        def runner(command, **kwargs):
            calls.append(command)
            return run(command, **kwargs)

        got = elk.classify("/tmp/onto.ofn", exe=["elk"], runner=runner)
        self.assertEqual(got["status"], "pass")
        self.assertEqual(got["subsumptions"],
                         {("https://example.org/e#A", "https://example.org/e#B")})
        self.assertEqual(calls[0][:4], ["elk", "-i", "/tmp/onto.ofn", "-c"])

    def test_classify_without_taxonomy_file_is_error(self):
        got = elk.classify("/tmp/onto.ofn", exe=["elk"], runner=stub_runner())
        self.assertEqual(got["status"], "error")

    def test_classify_without_executable_is_not_run(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            got = elk.classify("/tmp/onto.ofn", exe=None, runner=stub_runner())
        self.assertEqual(got["status"], "not_run")

    def test_classify_nonzero_exit_is_error(self):
        got = elk.classify("/tmp/onto.ofn", exe=["elk"], runner=stub_runner(returncode=2))
        self.assertEqual(got["status"], "error")

    def test_classify_timeout_is_not_run(self):
        def run(_command, **_kwargs):
            raise subprocess.TimeoutExpired("elk", 120)

        got = elk.classify("/tmp/onto.ofn", exe=["elk"], runner=run)
        self.assertEqual(got["status"], "not_run")

    def test_crosscheck_names_both_directions(self):
        got = elk.crosscheck({("a", "b"), ("b", "c")}, {("a", "b")})
        self.assertFalse(got["agree"])
        self.assertEqual(got["elk_only"], [("b", "c")])
        self.assertEqual(got["hermit_only"], [])


class OntopTest(unittest.TestCase):
    def test_mapping_covers_entities_and_edges(self):
        text = ontop.build_obda_mapping(demo_cfg())
        self.assertIn("[MappingDeclaration]", text)
        # The real 5.5.0 parser: prefix without angle brackets, no comment lines.
        self.assertIn("ex:\thttps://example.org/sxc-demo#", text)
        self.assertNotIn("#", "\n".join(line for line in text.splitlines()
                                         if not line.startswith("ex:")))
        for entity in ("part", "sales_order"):
            self.assertIn(f"mappingId\tentity-{entity}", text)
        # bom_line and stock have multi-column keys: not mapped, reported apart.
        for entity in ("bom_line", "stock"):
            self.assertNotIn(f"mappingId\tentity-{entity}", text)
        self.assertEqual(ontop.skipped_entities(demo_cfg()), ["bom_line", "stock"])
        self.assertIn("mappingId\tedge-has_component", text)
        self.assertIn("ex:part/{part_id} a ex:part .", text)

    def test_mapping_skips_multi_column_keys(self):
        cfg = demo_cfg()
        cfg.entities["wide"] = config.Entity(name="wide", table="sxc_demo.wide", key=["a", "b"])
        text = ontop.build_obda_mapping(cfg)
        self.assertNotIn("mappingId\tentity-wide", text)
        self.assertIn("wide", ontop.skipped_entities(cfg))

    def test_answer_keys_decode_the_iri_template_suffix(self):
        cfg = demo_cfg()
        rows = ["https://example.org/sxc-demo#part/p1",
                "https://example.org/sxc-demo#part/a%20b",
                "urn:unrelated"]
        self.assertEqual(ontop.answer_keys(cfg, "part", rows), {"p1", "a b", "urn:unrelated"})

    def test_sparql_membership_asks_for_the_class(self):
        sparql = ontop.sparql_membership(demo_cfg(), "part")
        self.assertIn("https://example.org/sxc-demo#part", sparql)
        self.assertIn("SELECT ?x", sparql)

    def test_sql_comparison_ignores_case_and_spacing(self):
        got = ontop.compare_sql("SELECT  a\nFROM t;", "select a from t")
        self.assertTrue(got["equal"])

    def test_run_query_with_stub_returns_rows(self):
        calls = []

        def runner(command, **_kwargs):
            calls.append(command)
            output = command[command.index("-o") + 1]
            with open(output, "w", encoding="utf-8") as stream:
                stream.write("x\nhttps://example.org/sxc-demo#part/p1\n")
            return FakeCompleted(0, "")

        got = ontop.run_query("SELECT ?x WHERE { ?x a <c> . }", "mapping", "ontology",
                              exe="ontop", runner=runner)
        self.assertEqual(got["status"], "pass")
        self.assertEqual(got["rows"], ["https://example.org/sxc-demo#part/p1"])
        self.assertEqual(calls[0][:2], ["ontop", "query"])

    def test_run_query_fails_closed_on_exit_zero_with_exception(self):
        # The real CLI exits 0 even when it fails with a stack trace.
        runner = stub_runner("", returncode=0)
        runner_result = FakeCompleted(0, "", "java.lang.Exception: boom\n")
        got = ontop.run_query("SELECT ?x WHERE {}", "m", "o", exe="ontop",
                              runner=lambda *a, **k: runner_result)
        self.assertEqual(got["status"], "error")
        got = ontop.run_query("SELECT ?x WHERE {}", "m", "o", exe="ontop", runner=runner)
        self.assertEqual(got["status"], "error")  # no output file written

    def test_run_query_without_executable_is_not_run(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            got = ontop.run_query("SELECT ?x WHERE {}", "m", "o", exe=None, runner=stub_runner())
        self.assertEqual(got["status"], "not_run")
        self.assertIsNone(got["command"])

    def test_compare_answers_names_both_directions(self):
        got = ontop.compare_answers(["a", "b"], ["b", "c"])
        self.assertFalse(got["agree"])
        self.assertEqual((got["ontop_only"], got["sxc_only"]), (["a"], ["c"]))


class PyshaclGoldTest(unittest.TestCase):
    def test_gold_check_ids_are_namespaced(self):
        self.assertEqual(pyshacl_gold.gold_check_id("qty"), "shacl:gold:qty")

    def test_missing_run_is_never_agreement(self):
        got = pyshacl_gold.compare_runs(demo_cfg(), demo_cfg().shapes, None, None)
        self.assertTrue(all(not entry["agree"] for entry in got.values()))

    def test_gold_validate_without_pyshacl_is_a_validation_error(self):
        # This VM has no pySHACL: the gold run must fail closed, not crash.
        with self.assertRaises(shacl_check.ValidationError):
            pyshacl_gold.gold_validate(None, "")

    def test_available_is_a_bool(self):
        self.assertIsInstance(pyshacl_gold.available(), bool)


class OopsTest(unittest.TestCase):
    def test_request_wraps_ontology_in_cdata(self):
        body = oops.build_request("<rdf:RDF/>", pitfalls=[2, 4, 5])
        self.assertIn("<![CDATA[<rdf:RDF/>]]>", body)
        self.assertIn("<Pitfalls>2,4,5</Pitfalls>", body)
        self.assertIn("<OutputFormat>XML</OutputFormat>", body)

    def test_parse_response_reads_pitfalls(self):
        text = ('<OOPSResponse><Pitfall code="P04" importance="Minor">'
                '<pitfallName>Creating unconnected ontology elements</pitfallName>'
                '<AffectedElement>ex:Orphan</AffectedElement></Pitfall></OOPSResponse>')
        got = oops.parse_response(text)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["code"], got[0]["importance"]), ("P04", "Minor"))
        self.assertEqual(got[0]["affected"], ["ex:Orphan"])
        self.assertEqual(got[0]["sxc_concern"], "ontology.hierarchy")

    def test_parse_response_with_no_pitfalls_is_empty(self):
        self.assertEqual(oops.parse_response("<OOPSResponse/>"), [])
        self.assertEqual(oops.parse_response("not xml at all"), [])

    def test_scan_with_stub_opener_passes_on_minor_only(self):
        body = ('<OOPSResponse><Pitfall code="P04" importance="Minor">'
                '<pitfallName>x</pitfallName></Pitfall></OOPSResponse>')

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return body.encode("utf-8")

        got = oops.scan("<rdf/>", url="https://example.invalid/rest", opener=lambda *a, **k: FakeResponse())
        self.assertEqual(got["status"], "pass")
        self.assertEqual(len(got["pitfalls"]), 1)

    def test_scan_with_critical_pitfall_fails(self):
        body = ('<OOPSResponse><Pitfall code="P02" importance="Critical">'
                '<pitfallName>x</pitfallName></Pitfall></OOPSResponse>')

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return body.encode("utf-8")

        got = oops.scan("<rdf/>", url="https://example.invalid/rest", opener=lambda *a, **k: FakeResponse())
        self.assertEqual(got["status"], "fail")

    def test_scan_without_network_is_not_run(self):
        def opener(*args, **kwargs):
            raise urllib.error.URLError("no network")

        got = oops.scan("<rdf/>", url="https://example.invalid/rest", opener=opener)
        self.assertEqual((got["status"], got["pitfalls"]), ("not_run", []))

    def test_endpoint_env_overrides_default(self):
        with mock.patch.dict("os.environ", {"SXC_OOPS_ENDPOINT": "https://oops.example/rest"}):
            self.assertEqual(oops.endpoint(), "https://oops.example/rest")
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(oops.endpoint(), oops.DEFAULT_ENDPOINT)


class ShaclOrderTest(unittest.TestCase):
    def test_cheapest_group_validates_first(self):
        grouped = [("main", ["a", "b"]), ("extra:1", ["c"])]
        rows = {"main": 1000, "extra:1": 10}
        self.assertEqual([name for name, _ in shacl_order.order_groups(grouped, rows)],
                         ["extra:1", "main"])

    def test_ties_break_on_shape_count(self):
        grouped = [("main", ["a", "b"]), ("extra:1", ["c"])]
        rows = {"main": 10, "extra:1": 10}
        self.assertEqual([name for name, _ in shacl_order.order_groups(grouped, rows)],
                         ["extra:1", "main"])

    def test_validation_order_without_counts_is_configuration_order(self):
        planned = demo_cfg().shapes
        self.assertEqual(shacl_order.validation_order(demo_cfg(), planned),
                         [name for name, _ in shacl_check.groups(planned)])


class ShaclEngineTest(unittest.TestCase):
    def test_parse_report_accepts_conforming_json(self):
        report = shacl_engine.parse_report(json.dumps(
            {"conforms": False, "results": [{"focusNode": "ex:n1", "sourceShape": "ex:s1"}]}))
        self.assertFalse(report["conforms"])
        self.assertEqual(len(report["results"]), 1)

    def test_parse_report_rejects_malformed_reports(self):
        for bad in ('{"conforms": true}', '{"conforms": "yes", "results": []}',
                    '{"conforms": true, "results": [{"focusNode": 1}]}', "not json"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    shacl_engine.parse_report(bad)

    def test_focus_keys_ignore_unmapped_source_shapes(self):
        report = {"conforms": False, "results": [
            {"focusNode": "ex:n1", "sourceShape": "ex:shape/qty/p"},
            {"focusNode": "ex:n2", "sourceShape": "ex:other"}]}
        got = shacl_engine.focus_keys_by_shape(report, {"qty": "ex:shape/qty/p"})
        self.assertEqual(got, {"qty": {"ex:n1"}})

    def test_validate_with_stub_returns_parsed_report(self):
        runner = stub_runner(json.dumps({"conforms": True, "results": []}))
        got = shacl_engine.validate("@prefix ex: <urn:x#> .", "shapes", exe="shacl-engine", runner=runner)
        self.assertEqual(got["status"], "pass")
        self.assertTrue(got["report"]["conforms"])
        self.assertEqual(runner.calls[0][:2], ["shacl-engine", "validate"])

    def test_validate_without_executable_is_not_run(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            got = shacl_engine.validate("data", "shapes", exe=None, runner=stub_runner())
        self.assertEqual(got["status"], "not_run")

    def test_compare_names_both_directions(self):
        got = shacl_engine.compare_with_pyshacl({"s": {"a", "b"}}, {"s": {"b", "c"}})
        self.assertFalse(got["s"]["agree"])
        self.assertEqual((got["s"]["engine_only"], got["s"]["pyshacl_only"]), (["a"], ["c"]))


from semantic_crosscheck import (config, elk, ontop, oops, owl_profile, pyshacl_gold,
                                 shacl_check, shacl_engine, shacl_order, stage_ontop, stage_reason)
from semantic_crosscheck.result import Result


class FakeConn:
    """A connection whose run() answers key reads from a fixed table."""

    def __init__(self, keys):
        self.keys = keys  # {table: [key, ...]}

    def run(self, sql, **_params):
        plain = sql.replace('"', "")
        for table, keys in self.keys.items():
            if table in plain:
                return [(k,) for k in keys]
        return []

    def close(self):
        pass


class StageOntopTest(unittest.TestCase):
    def setUp(self):
        self.cfg = demo_cfg()
        self.args = SimpleNamespace(entity=[], properties="ontop.properties")
        self.out = None

    def run_stage(self, keys, ontop_rows, exe="ontop"):
        conn = FakeConn(keys)
        with (mock.patch.object(stage_ontop.db, "connect", return_value=conn),
              mock.patch.object(ontop, "executable", return_value=exe),
              mock.patch.object(ontop, "run_query",
                                return_value={"status": "pass", "rows": ontop_rows, "reason": "",
                                              "command": ["ontop", "query"]})):
            return stage_ontop.run(self.cfg, self.args, self.out)

    def test_agreement_passes(self):
        keys = {"sxc_demo.part": ["p1", "p2"]}
        iris = [self.cfg.ontology.iri + "part/" + k for k in ("p1", "p2")]
        res = self.run_stage(keys, iris)
        check = next(c for c in res.checks if c.id == "ontop:part")
        self.assertEqual(check.status, "pass")

    def test_disagreement_fails_and_counts(self):
        keys = {"sxc_demo.part": ["p1", "p2"]}
        iris = [self.cfg.ontology.iri + "part/" + k for k in ("p1",)]
        res = self.run_stage(keys, iris)
        check = next(c for c in res.checks if c.id == "ontop:part")
        self.assertEqual(check.status, "fail")
        self.assertEqual(check.detail["sxc_only"], 1)

    def test_multi_column_key_is_not_run(self):
        res = self.run_stage({"sxc_demo.bom_line": []}, [])
        check = next(c for c in res.checks if c.id == "ontop:bom_line")
        self.assertEqual((check.status, check.detail["reason"]), ("not_run", "multi_column_key"))

    def test_missing_executable_leaves_everything_not_run(self):
        res = self.run_stage({"sxc_demo.part": ["p1"]}, [], exe=None)
        self.assertTrue(all(c.status == "not_run" for c in res.checks))
        self.assertTrue(any("ontop_unavailable" in (c.detail.get("reason") or "") for c in res.checks))

    def test_missing_properties_leaves_everything_not_run(self):
        self.args.properties = ""
        res = self.run_stage({"sxc_demo.part": ["p1"]}, [])
        check = next(c for c in res.checks if c.id == "ontop:part")
        self.assertEqual((check.status, check.detail["reason"]), ("not_run", "ontop_properties_missing"))

    def test_unknown_entity_is_a_configuration_error(self):
        from semantic_crosscheck.result import StageError
        self.args.entity = ["no_such_entity"]
        with self.assertRaises(StageError):
            stage_ontop.run(self.cfg, self.args, self.out)

    def test_prepare_run_rejects_bad_properties_path(self):
        from semantic_crosscheck.result import StageError
        args = SimpleNamespace(entity=["part"], properties="/nonexistent/ontop.properties")
        with self.assertRaises(StageError):
            stage_ontop.prepare_run(args, self.out)


class ReasonWiringTest(unittest.TestCase):
    def test_shacl_gold_without_oracle_is_not_run(self):
        cfg = demo_cfg()
        res = Result("reason")
        stage_reason._shacl_gold(None, cfg, "", cfg.shapes, res)
        gold = [c for c in res.checks if c.id.startswith("shacl:gold:")]
        self.assertEqual(len(gold), len(cfg.shapes))
        self.assertTrue(all(c.status == "not_run" for c in gold))

    def test_elk_crosscheck_on_dl_config_leaves_only_a_note(self):
        res = Result("reason")
        stage_reason._elk_crosscheck(demo_cfg(), None, res)
        self.assertEqual([c for c in res.checks if c.id == "owl:elk"], [])
        self.assertTrue(any("DL" in line for line in res.not_proven))

    def test_elk_crosscheck_on_el_config_without_executable_is_not_run(self):
        res = Result("reason")
        with mock.patch.dict("os.environ", {}, clear=True):
            stage_reason._elk_crosscheck(el_cfg(), None, res)
        check = next(c for c in res.checks if c.id == "owl:elk")
        self.assertEqual((check.status, check.detail["reason"]), ("not_run", "elk_unavailable"))

    def test_oops_scan_without_owlready_is_an_error_not_a_crash(self):
        res = Result("reason")
        stage_reason._oops_scan(el_cfg(), None, res)
        check = next(c for c in res.checks if c.id == "oops:scan")
        self.assertEqual(check.status, "error")


class EvidenceKindTest(unittest.TestCase):
    def test_new_reason_ids_are_classified(self):
        from semantic_crosscheck import evidence
        self.assertEqual(evidence.kind_of("reason", "shacl:gold:no_negative_qty"), "generated")
        self.assertEqual(evidence.kind_of("reason", "owl:elk"), "generated")
        self.assertEqual(evidence.kind_of("reason", "oops:P02"), "structural")
        self.assertEqual(evidence.kind_of("reason", "oops:scan"), "structural")


class CliParseTest(unittest.TestCase):
    def test_ontop_stage_parses(self):
        import sxc
        args = sxc.parser().parse_args(["ontop", "--config", "demo/crosscheck.toml",
                                        "--properties", "ontop.properties", "--entity", "part"])
        self.assertEqual((args.stage, args.entity, args.properties),
                         ("ontop", ["part"], "ontop.properties"))

    def test_reason_flags_parse(self):
        import sxc
        args = sxc.parser().parse_args(["reason", "--config", "demo/crosscheck.toml",
                                        "--shacl-gold", "--elk", "--oops"])
        self.assertTrue(args.shacl_gold and args.elk and args.oops)


if __name__ == "__main__":
    unittest.main()
