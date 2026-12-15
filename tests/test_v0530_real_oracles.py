"""v0.53.0: real-tool oracles (ELK, Ontop, shacl-engine), the SHACL 1.2 draft
corpus, and the Oxigraph SPARQL oracle with the contracts graph digest.

Unit tests cover the adapters' pure parts and the draft corpus shape. The
real-tool tests register only when their tool is provisioned (the ROBOT
pattern): SXC_ELK_JAR, SXC_SHACL_ENGINE_HOME, or SXC_ONTOP with a test
database; under SXC_TEST_FULLSTACK=1 (the integration job) a missing tool
fails instead of skipping, so the provisioned tools are exercised for real:
ELK classifying the generated ontology, shacl-engine validating through the
shipped Node runner, and Ontop answering SPARQL over a live PostgreSQL JDBC
connection against the demo database.
"""

import os
import tempfile
import types
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import pgfixture
from semantic_crosscheck import (config, contracts, elk, ontop, oxigraph_oracle,
                                 shacl12_corpus, shacl_engine, stage_contracts, stage_ontop)

FULLSTACK = os.environ.get("SXC_TEST_FULLSTACK") == "1"


def el_cfg():
    cfg = config.load(pgfixture.DEMO_CONFIG)
    cfg.ontology.no_children = []
    cfg.ontology.defined = [d for d in cfg.ontology.defined
                            if d.kind in ("has_child", "contains_class", "class_with_child")]
    return cfg


class OxigraphOracleTest(unittest.TestCase):
    def test_query_and_digest_when_available(self):
        if not oxigraph_oracle.available():
            if FULLSTACK:
                self.fail("pyoxigraph must be installed in the integration job")
            self.skipTest("pyoxigraph not installed")
        data = ("@prefix ex: <https://example.org/e#> .\n"
                "ex:a ex:child ex:b . ex:b ex:child ex:c . ex:a ex:name \"A\" .\n")
        got = oxigraph_oracle.query(
            data, "SELECT ?x WHERE { <https://example.org/e#a> <https://example.org/e#child>+ ?x }")
        self.assertEqual(got["status"], "pass")
        self.assertEqual({row["x"]["value"] for row in got["rows"]},
                         {"https://example.org/e#b", "https://example.org/e#c"})
        ask = oxigraph_oracle.query(data, "ASK { <https://example.org/e#a> <https://example.org/e#child> ?y }")
        self.assertEqual((ask["status"], ask["boolean"]), ("pass", True))
        # The RDFC-1.0 digest is blank-node-label and statement-order independent.
        one = oxigraph_oracle.canonical_digest("_:x <https://example.org/e#p> _:y .\n_:y <https://example.org/e#q> \"v\" .\n")
        two = oxigraph_oracle.canonical_digest("_:b <https://example.org/e#q> \"v\" .\n_:a <https://example.org/e#p> _:b .\n")
        self.assertIsNotNone(one)
        self.assertEqual(one, two)
        with self.assertRaises(ValueError):
            oxigraph_oracle.canonical_digest("not turtle {{{")

    def test_not_run_without_pyoxigraph(self):
        with mock.patch.dict("sys.modules", {"pyoxigraph": None}):
            got = oxigraph_oracle.query("", "SELECT ?x WHERE { ?x ?y ?z }")
        self.assertEqual(got["status"], "not_run")


class ContractsGraphDigestTest(unittest.TestCase):
    def test_declaration_graph_is_deterministic_and_value_free(self):
        cfg = config.load(pgfixture.DEMO_CONFIG)
        first = contracts.declaration_graph_ttl(contracts.build_lock(cfg))
        second = contracts.declaration_graph_ttl(contracts.build_lock(cfg))
        self.assertEqual(first, second)
        self.assertIn("sxc-contracts#", first)
        self.assertNotIn("SELECT", first)

    def test_graph_digest_check_records_or_not_runs(self):
        cfg = config.load(pgfixture.DEMO_CONFIG)
        with tempfile.TemporaryDirectory() as temporary:
            args = types.SimpleNamespace(snapshot=str(Path(temporary) / "lock.json"),
                                         check=None, move=None, force=False)
            result = stage_contracts.run(cfg, args, Path(temporary))
        check = {c.id: c for c in result.checks}["contracts:graph_digest"]
        if oxigraph_oracle.available():
            self.assertEqual(check.status, "pass")
            self.assertEqual(check.detail["algorithm"], "RDFC-1.0")
            self.assertEqual(len(check.detail["graph_sha256"]), 64)
            self.assertEqual(check.detail["graph_sha256"], contracts.graph_digest(cfg))
        else:
            self.assertEqual(check.status, "not_run")


class Shacl12CorpusTest(unittest.TestCase):
    def test_cases_are_draft_distinguishing(self):
        self.assertEqual([case.id for case in shacl12_corpus.CASES],
                         ["target_where", "derived_values", "sparql_rule", "explicit_shape_target"])
        for case in shacl12_corpus.CASES:
            self.assertIn("WD", case.spec)

    def test_run_draft_records_every_engine_and_case(self):
        args = types.SimpleNamespace(jena_home=None)
        result = shacl12_corpus.run_draft(args, 30000)
        # Four engines (SemOps joined in v0.54.0) over the four draft cases.
        self.assertEqual(len(result.checks), 16)
        for check in result.checks:
            self.assertIn(check.detail["support"], ("supported", "unsupported", "error", "not_run"))
            if FULLSTACK:
                self.assertEqual(check.status, "pass", check.id)
                self.assertIn(check.detail["support"], ("supported", "unsupported"), check.id)


@unittest.skipUnless(os.environ.get("SXC_ELK_JAR") or FULLSTACK, "ELK not provisioned")
class RealElkTest(unittest.TestCase):
    def test_real_elk_classifies_the_generated_ontology(self):
        self.assertTrue(os.environ.get("SXC_ELK_JAR"),
                        "SXC_ELK_JAR must name the provisioned ELK jar in the integration job")
        from semantic_crosscheck import owl
        cfg = el_cfg()
        graph = owl.Graph({1: {"product"}, 2: {"component"}, 3: {"raw"}},
                          [(1, 2), (2, 3)])
        got = elk.classify_text(elk.functional_text(cfg, graph))
        self.assertEqual(got["status"], "pass", got["reason"])
        self.assertTrue(got["consistent"])
        iri = cfg.ontology.iri
        self.assertIn((iri + "Composite", iri + "part"), got["subsumptions"])
        self.assertIn((iri + "ContainsRaw", iri + "part"), got["subsumptions"])

    def test_real_elk_reports_inconsistency(self):
        self.assertTrue(os.environ.get("SXC_ELK_JAR"))
        text = ("Ontology(\n"
                "Declaration(Class(<https://example.org/e#A>))\n"
                "Declaration(Class(<https://example.org/e#B>))\n"
                "DisjointClasses(<https://example.org/e#A> <https://example.org/e#B>)\n"
                "ClassAssertion(<https://example.org/e#A> <https://example.org/e#x>)\n"
                "ClassAssertion(<https://example.org/e#B> <https://example.org/e#x>)\n)\n")
        got = elk.classify_text(text)
        self.assertEqual(got["status"], "pass", got["reason"])
        self.assertFalse(got["consistent"])


@unittest.skipUnless(os.environ.get("SXC_SHACL_ENGINE_HOME") or FULLSTACK,
                     "shacl-engine not provisioned")
class RealShaclEngineTest(unittest.TestCase):
    SHAPES = ("@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
              "@prefix ex: <https://example.org/e#> .\n"
              "ex:S a sh:NodeShape ; sh:targetClass ex:Part ;\n"
              "  sh:property [ sh:path ex:qty ; sh:minInclusive 0 ; sh:severity sh:Warning ] ;\n"
              "  sh:property [ sh:path ex:name ; sh:minCount 1 ] .\n")
    DATA = ("@prefix ex: <https://example.org/e#> .\n"
            "ex:p1 a ex:Part ; ex:qty -3 .\n")

    def test_real_runner_validates_and_records_the_conforms_quirk(self):
        self.assertTrue(os.environ.get("SXC_SHACL_ENGINE_HOME"),
                        "SXC_SHACL_ENGINE_HOME must name the provisioned adapter in the integration job")
        got = shacl_engine.validate(self.DATA, self.SHAPES)
        self.assertEqual(got["status"], "pass", got["reason"])
        results = {(item["path"], item["severity"]) for item in got["report"]["results"]}
        self.assertEqual(results, {("https://example.org/e#qty", "http://www.w3.org/ns/shacl#Warning"),
                                   ("https://example.org/e#name", "http://www.w3.org/ns/shacl#Violation")})
        self.assertFalse(got["report"]["conforms"])

    def test_real_runner_rejects_malformed_turtle(self):
        self.assertTrue(os.environ.get("SXC_SHACL_ENGINE_HOME"))
        got = shacl_engine.validate("ex:p1 a", self.SHAPES)
        self.assertEqual(got["status"], "error")


@unittest.skipUnless((os.environ.get("SXC_ONTOP") and pgfixture.available()) or FULLSTACK,
                     "Ontop with a test database not provisioned")
class RealOntopTest(unittest.TestCase):
    """Ontop 5.5.0 over a live PostgreSQL JDBC connection: the mapping and
    ontology SXC generates, answered by the real engine, compared with the
    direct SQL keys of the demo database."""

    @classmethod
    def setUpClass(cls):
        if not os.environ.get("SXC_ONTOP"):
            raise AssertionError("SXC_ONTOP must name the provisioned Ontop CLI in the integration job")
        if not pgfixture.available():
            raise AssertionError("SXC_TEST_ADMIN_DSN must be set in the integration job")
        cls.pg = pgfixture.PgFixture("sxc_t_ontop_real").setup()

    @classmethod
    def tearDownClass(cls):
        cls.pg.teardown()

    def test_ontop_answers_agree_with_direct_sql(self):
        dsn = urllib.parse.urlparse(os.environ["SXC_PG_DSN"])
        password = urllib.parse.unquote(dsn.password or "")
        with tempfile.TemporaryDirectory() as temporary:
            properties = Path(temporary) / "ontop.properties"
            properties.write_text(
                f"jdbc.url=jdbc:postgresql://{dsn.hostname}:{dsn.port or 5432}{dsn.path}\n"
                "jdbc.driver=org.postgresql.Driver\n"
                f"jdbc.user={urllib.parse.unquote(dsn.username or '')}\n"
                f"jdbc.password={password}\n", encoding="utf-8")
            cfg = config.load(pgfixture.DEMO_CONFIG)
            args = types.SimpleNamespace(properties=str(properties), entity=None)
            result = stage_ontop.run(cfg, args, Path(temporary))
        checks = {check.id: check for check in result.checks}
        for entity in ("part", "sales_order"):
            self.assertEqual(checks[f"ontop:{entity}"].status, "pass", checks[f"ontop:{entity}"].detail)
            self.assertGreater(checks[f"ontop:{entity}"].detail["ontop_rows"], 0)
        for entity in ("bom_line", "stock"):
            self.assertEqual(checks[f"ontop:{entity}"].status, "not_run")
            self.assertEqual(checks[f"ontop:{entity}"].detail["reason"], "multi_column_key")
