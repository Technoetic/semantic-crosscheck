"""Run the diff adapter against a pinned, external ROBOT JAR on synthetic ontologies."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import pgfixture
from semantic_crosscheck import config, owl, robot


if os.environ.get("SXC_TEST_ROBOT_JAR") or os.environ.get("SXC_TEST_FULLSTACK"):
    class RobotCliTest(unittest.TestCase):
        @staticmethod
        def run_jar(command, **kwargs):
            jar = Path(os.environ["SXC_TEST_ROBOT_JAR"]).resolve(strict=True)
            java = os.environ.get("SXC_JAVA") or "java"
            return subprocess.run([java, "-jar", str(jar), *command[1:]], **kwargs)

        def test_generated_bom_is_in_dl_and_rules_see_its_edges(self):
            cfg = config.load(pgfixture.DEMO_CONFIG)
            graph = owl.Graph({1: {"assembly"}, 2: {"raw"}}, [(1, 2)])
            with tempfile.TemporaryDirectory(prefix="sxc owl ") as tmp:
                path = owl.save_ontology(cfg, graph, Path(tmp) / "bom.owl")
                result = robot.validate_profile(str(path), "DL", exe="robot", runner=self.run_jar)
                self.assertEqual((result["status"], result["conforms"]), ("pass", True))
                query = Path(tmp) / "rule.rq"
                predicate = (cfg.ontology.iri or owl.naming.DEFAULT_IRI) + cfg.ontology.hierarchy
                for prop, passed in [(predicate, False), ("urn:absent", True)]:
                    query.write_text(f"SELECT ?part WHERE {{ ?part <{prop}> ?child }}", encoding="utf-8")
                    result = robot.verify(str(path), str(query), exe="robot", runner=self.run_jar)
                    self.assertEqual((result["status"], result["passed"]), ("pass", passed))

        def test_identical_one_sided_and_two_sided(self):
            with tempfile.TemporaryDirectory(prefix="sxc robot ") as tmp:
                def ontology(name, *classes):
                    path = Path(tmp) / (name + ".ofn")
                    body = "".join(f"Declaration(Class(<https://example.org/bom#{c}>))\n" for c in classes)
                    path.write_text(f"Ontology(<https://example.org/bom>\n{body})\n", encoding="utf-8")
                    return str(path)

                left = ontology("left", "Part")
                cases = [
                    (ontology("same", "Part"), 0, 0),
                    (ontology("added", "Part", "Product"), 0, 1),
                    (ontology("replaced", "Assembly"), 1, 1),
                ]
                for right, removed, added in cases:
                    with self.subTest(removed=removed, added=added):
                        result = robot.diff(left, right, exe="robot", runner=self.run_jar)
                        self.assertEqual(result["status"], "pass")
                        self.assertEqual(result["changed"], bool(removed or added))
                        self.assertEqual(len(result["left_only"]), removed)
                        self.assertEqual(len(result["right_only"]), added)
