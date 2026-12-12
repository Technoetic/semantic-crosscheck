"""Run the diff adapter against a pinned, external ROBOT JAR on synthetic ontologies."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import pgfixture  # noqa: F401 - configure the source import path
from semantic_crosscheck import robot


if os.environ.get("SXC_TEST_ROBOT_JAR") or os.environ.get("SXC_TEST_FULLSTACK"):
    class RobotCliTest(unittest.TestCase):
        def test_identical_one_sided_and_two_sided(self):
            jar = Path(os.environ["SXC_TEST_ROBOT_JAR"]).resolve(strict=True)
            java = os.environ.get("SXC_JAVA") or "java"

            def run_jar(command, **kwargs):
                return subprocess.run([java, "-jar", str(jar), *command[1:]], **kwargs)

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
                        result = robot.diff(left, right, exe="robot", runner=run_jar)
                        self.assertEqual(result["status"], "pass")
                        self.assertEqual(result["changed"], bool(removed or added))
                        self.assertEqual(len(result["left_only"]), removed)
                        self.assertEqual(len(result["right_only"]), added)
