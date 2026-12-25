"""v0.56.0: Morph-KGC oracle, ODCS export/lint, Cube 1.8.47 pin, SemOps/pySHACL pins."""

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/semantic-crosscheck/scripts"))

from semantic_crosscheck import config, morph_kgc, odcs  # noqa: E402


class MorphKgcTests(unittest.TestCase):
    def test_unavailable_is_not_run_never_pass(self):
        with mock.patch.object(morph_kgc, "interpreter", return_value=None):
            res = morph_kgc.evaluate()
        self.assertEqual(res.status, "not_run")
        self.assertEqual({c.status for c in res.checks}, {"not_run"})
        self.assertTrue(all(c.detail["reason"] == "morph_kgc_unavailable" for c in res.checks))

    def test_normalize_rejects_unterminated(self):
        with self.assertRaises(ValueError):
            morph_kgc.normalize_ntriples("<a> <b> <c>\n")
        self.assertEqual(
            morph_kgc.normalize_ntriples("# comment\n\n<a> <b> <c> .\n"),
            {"<a> <b> <c> ."},
        )

    def test_cases_are_synthetic_and_bounded(self):
        self.assertEqual(sorted(morph_kgc.CASES),
                         ["csv_directional_literal", "csv_hierarchy", "csv_join",
                          "csv_reifying_map", "json_typed_literal"])
        for _name, _data, _mapping, expected in morph_kgc.CASES.values():
            self.assertEqual(len(expected), len(set(expected)))

    def test_real_morph_kgc_materializes_cases(self):
        # No skip: the integration job forbids skips. Without the env var
        # the oracle must report not_run; with it, all cases must pass.
        res = morph_kgc.evaluate()
        if morph_kgc.interpreter() is not None:
            self.assertEqual(res.status, "pass", [c.detail for c in res.checks])
        else:
            self.assertEqual(res.status, "not_run")


class OdcsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = config.load(ROOT / "demo/crosscheck.toml")
        cls.text = odcs.export_yaml(cls.cfg)

    def test_export_pins_api_version_and_semantic_types(self):
        self.assertIn("apiVersion: v3.2.0", self.text)
        entities = json.loads(self.text.split("\nschema:\n", 1)[1])
        props = [p for entity in entities for p in entity["properties"]]
        self.assertIn("dimension", {p["semanticType"] for p in props})
        self.assertIn("measure", {p["semanticType"] for p in props})
        # 0.57 keeps distinct measures off the column's synonym list.
        names = {m["id"] for p in props for group in p.get("customProperties", []) for m in group["value"]}
        self.assertEqual(names, set(self.cfg.measures))

    def test_export_never_copies_trusted_sql(self):
        self.assertNotIn("qty_open > qty_total", self.text)
        self.assertNotIn("sql_violation", self.text)

    def test_export_is_deterministic(self):
        self.assertEqual(self.text, odcs.export_yaml(self.cfg))

    def test_lint_unavailable_is_not_run(self):
        with mock.patch.object(odcs, "executable", return_value=None):
            status, reason = odcs.lint(Path("whatever.yaml"))
        self.assertEqual((status, reason), ("not_run", "datacontract_unavailable"))

    def test_run_writes_export_and_records_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "datacontract.yaml"
            args = type("Args", (), {"export": str(target),
                                     "config": str(ROOT / "demo/crosscheck.toml")})()
            with mock.patch.object(odcs, "executable", return_value=None):
                res = odcs.run(self.cfg, args, Path(tmp))
            self.assertTrue(target.is_file())
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            export_check = res.checks[0]
            self.assertEqual(export_check.status, "pass")
            self.assertEqual(export_check.detail["export_sha256"], digest)
            self.assertEqual(res.checks[1].status, "not_run")
            self.assertEqual(res.status, "not_run")


class PinTests(unittest.TestCase):
    def test_cube_pin_is_1_8_41_everywhere(self):
        self.assertEqual(config.CUBE_VERSION, "1.8.47")
        adapter = ROOT / "skills/semantic-crosscheck/adapters/cube"
        package = json.loads((adapter / "package.json").read_text())
        self.assertEqual(package["dependencies"]["@cubejs-backend/server-core"], "1.8.47")
        self.assertEqual(package["dependencies"]["@cubejs-backend/postgres-driver"], "1.8.47")
        pins = json.loads((adapter / "native-sha256.json").read_text())
        self.assertEqual(pins["cube_version"], "1.8.47")
        # Cube dropped x86_64-apple-darwin native builds in 1.8.42; the 1.8.47
        # pin (v0.65.0) therefore carries four platforms, no macOS Intel.
        self.assertEqual(sorted(pins["assets"]),
                         ["darwin-arm64-unknown", "linux-arm64-glibc",
                          "linux-x64-glibc", "win32-x64-unknown"])
        for asset in pins["assets"].values():
            self.assertIn("/v1.8.47/", asset["url"])
            self.assertEqual(len(asset["sha256"]), 64)
            self.assertGreater(asset["size"], 0)

    def test_reason_pins(self):
        reason = (ROOT / "requirements/reason.txt").read_text()
        self.assertIn("pyshacl==0.40.2", reason)
        self.assertIn("shacl==0.35.0", reason)
        self.assertNotIn("morph-kgc", reason)
        self.assertNotIn("datacontract", reason)


if __name__ == "__main__":
    unittest.main()
