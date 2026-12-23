"""v0.63.0 Track 2 tests: Apache Ossie (OSI v0.1.1) export stage, SHACL 1.2 2026-12 WD
tracking + SRL stratification + eyeleng adapter, OWL x SHACL OWA-vs-CWA hazard preflight,
Why-Not provenance witness, and DDLCheck DDL evolution equivalence.

Pure Python, zero database/network/external tools, never skipped.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import (
    config,
    ddl_equivalence,
    epistemic_audit,
    ossie,
    provenance_fixtures,
    shacl12_corpus,
    shacl_preflight,
)
from semantic_crosscheck.result import EXIT_CONFIG

ROOT = pgfixture.ROOT


class OssieStageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = config.load(ROOT / "demo/crosscheck.toml")
        cls.text = ossie.export_yaml(cls.cfg)

    def test_ossie_export_is_deterministic_preserves_model_and_discloses_losses(self):
        self.assertIn('version: "0.1.1"', self.text)
        self.assertIn("spec: apache-ossie-osi", self.text)
        self.assertEqual(self.text, ossie.export_yaml(self.cfg))
        # Never leaks trusted SQL predicates or raw filter values
        self.assertNotIn("qty_open > qty_total", self.text)
        self.assertNotIn("sql_violation", self.text)

        audited = ossie.audit_export(self.cfg, self.text)
        self.assertTrue(audited["complete"])
        self.assertFalse(audited["full_coverage"])
        self.assertEqual(audited["datasets"], len(self.cfg.entities))
        self.assertEqual(audited["metrics"], len(self.cfg.measures))
        self.assertGreater(audited["relationships"], 0)
        self.assertGreater(audited["omitted_shapes_count"], 0)
        self.assertGreater(audited["omitted_hierarchies_count"], 0)
        self.assertGreater(audited["omitted_gold_count"], 0)

        # Tampering the export is caught by independent readback
        tampered = self.text.replace('"aggregation": "sum"', '"aggregation": "max"', 1)
        bad_audit = ossie.audit_export(self.cfg, tampered)
        self.assertFalse(bad_audit["complete"])
        self.assertTrue(bad_audit["missing_or_changed_metrics"])

    def test_ossie_cli_writes_export_enforces_strict_coverage_and_blocks_aliasing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export_p = root / "model.ossie.yaml"
            out_dir = root / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sxc.main([
                    "ossie", "--config", str(ROOT / "demo/crosscheck.toml"),
                    "--export", str(export_p), "--out", str(out_dir), "--quiet",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(export_p.is_file())
            doc = json.loads((out_dir / "ossie" / "result.json").read_text(encoding="utf-8"))
            by_id = {c["id"]: c for c in doc["checks"]}
            self.assertEqual(by_id["ossie:export"]["status"], "pass")
            self.assertEqual(
                by_id["ossie:export"]["detail"]["export_sha256"],
                hashlib.sha256(export_p.read_bytes()).hexdigest(),
            )
            self.assertEqual(by_id["ossie:coverage"]["status"], "pass")
            self.assertIn("ossie", epistemic_audit.KNOWN_OPTIONAL_DISK_STAGES)

            # --require-full-coverage fails on demo config due to omitted shapes/hierarchies/gold
            with contextlib.redirect_stdout(io.StringIO()):
                rc_strict = sxc.main([
                    "ossie", "--config", str(ROOT / "demo/crosscheck.toml"),
                    "--export", str(export_p), "--require-full-coverage",
                    "--out", str(root / "out_strict"), "--quiet",
                ])
            self.assertEqual(rc_strict, 1)

            # Aliasing --export with --config or stage result.json is refused with EXIT_CONFIG
            with contextlib.redirect_stderr(io.StringIO()):
                rc_alias = sxc.main([
                    "ossie", "--config", str(ROOT / "demo/crosscheck.toml"),
                    "--export", str(out_dir / "ossie" / "result.json"),
                    "--out", str(out_dir), "--quiet",
                ])
            self.assertEqual(rc_alias, EXIT_CONFIG)

            # Minimal entity-only config passes --require-full-coverage
            min_cfg = root / "minimal.toml"
            min_cfg.write_text(
                'version = 1\n[source]\nschemas = ["sxc_demo"]\n'
                '[entities.part]\ntable = "sxc_demo.part"\nkey = ["part_id"]\n',
                encoding="utf-8",
            )
            min_export = root / "minimal.ossie.yaml"
            with contextlib.redirect_stdout(io.StringIO()):
                rc_min = sxc.main([
                    "ossie", "--config", str(min_cfg),
                    "--export", str(min_export), "--require-full-coverage",
                    "--out", str(root / "out_min"), "--quiet",
                ])
            self.assertEqual(rc_min, 0)


class Shacl12AndOntologyHazardsTest(unittest.TestCase):
    def test_shacl12_2026_12_specs_srl_stratification_and_eyeleng_opt_in(self):
        # Original 4 draft cases, 4 engines, and suite pin stay untouched
        self.assertEqual(len(shacl12_corpus.CASES), 4)
        self.assertEqual(shacl12_corpus.ENGINES, ("pyshacl", "jena", "shacl-engine", "semops"))
        self.assertEqual(len(shacl12_corpus.SHACL12_SUITE_SHA256), 64)

        spec_ids = {s["id"] for s in shacl12_corpus.WD_2026_12_SPECS}
        self.assertEqual(spec_ids, {"shacl12-profiling", "sparql12-rl"})
        self.assertEqual(len(shacl12_corpus.DRAFT_2026_12_CASES), 2)

        # Stratifiable rule set
        strat_ok = shacl12_corpus.check_srl_stratification([
            {"head": "reach", "pos_body": ["edge"], "neg_body": []},
            {"head": "reach", "pos_body": ["edge", "reach"], "neg_body": []},
            {"head": "leaf", "pos_body": ["node"], "neg_body": ["reach"]},
        ])
        self.assertTrue(strat_ok["stratifiable"])
        self.assertEqual(strat_ok["status"], "stratifiable")
        self.assertEqual(strat_ok["negative_cycle_count"], 0)

        # Unstratifiable negative cycle (p depends negatively on q, q depends positively on p)
        strat_bad = shacl12_corpus.check_srl_stratification([
            {"head": "SECRET_P", "pos_body": [], "neg_body": ["SECRET_Q"]},
            {"head": "SECRET_Q", "pos_body": ["SECRET_P"], "neg_body": []},
        ])
        self.assertFalse(strat_bad["stratifiable"])
        self.assertEqual(strat_bad["status"], "unstratifiable_negative_cycle")
        self.assertGreater(strat_bad["negative_cycle_count"], 0)
        self.assertNotIn("SECRET_", json.dumps(strat_bad))

        # CLI parser accepts --include-eyeleng and fail-closes to not_run when absent
        parsed = sxc.parser().parse_args(["shacl-corpus", "--shacl12", "--include-eyeleng"])
        self.assertTrue(parsed.include_eyeleng)
        with mock.patch.object(shacl12_corpus, "eyeleng_executable", return_value=None):
            self.assertFalse(shacl12_corpus.eyeleng_available())
            got = shacl12_corpus._eyeleng_validate(shacl12_corpus.CASES[0], 5000)
            self.assertEqual((got["status"], got["reason"]), ("not_run", "eyeleng_unavailable"))

    def test_owl_shacl_owa_cwa_hazards_and_shacl_preflight_wiring(self):
        demo_cfg = config.load(ROOT / "demo/crosscheck.toml")
        haz = shacl_preflight.analyze_ontology_shacl_hazards(demo_cfg)
        self.assertTrue(haz["ontology_configured"])
        self.assertTrue(haz["has_hazards"])
        self.assertGreater(haz["by_kind"]["owa_cwa_negation_hazard"], 0)
        self.assertGreater(haz["by_kind"]["inferred_class_target_drift"], 0)
        self.assertGreater(haz["by_kind"]["closure_materialization_dependency"], 0)

        # Config without [ontology] reports zero ontology hazards
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain_cfg = root / "plain.toml"
            plain_cfg.write_text(
                'version = 1\n[source]\nschemas = ["sxc_demo"]\n'
                '[entities.part]\ntable = "sxc_demo.part"\nkey = ["part_id"]\n'
                '[[shapes]]\nid = "qty_pos"\ntarget = "part"\npath = "qty"\nmin_inclusive = 0\n',
                encoding="utf-8",
            )
            haz_none = shacl_preflight.analyze_ontology_shacl_hazards(config.load(plain_cfg))
            self.assertFalse(haz_none["ontology_configured"])
            self.assertEqual(haz_none["hazard_count"], 0)

            out_dir = root / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sxc.main([
                    "self-audit", "--config", str(ROOT / "demo/crosscheck.toml"),
                    "--shacl-preflight", "--out", str(out_dir), "--quiet",
                ])
            self.assertEqual(rc, 0)
            doc = json.loads((out_dir / "self_audit" / "result.json").read_text(encoding="utf-8"))
            chk = next(c for c in doc["checks"] if c["id"] == "self_audit:shacl_preflight")
            self.assertEqual(chk["status"], "pass")
            self.assertGreater(chk["detail"]["ontology_hazard_count"], 0)


class WhyNotProvenanceAndDdlCheckTest(unittest.TestCase):
    def test_why_not_missing_row_covers_3vl_filter_join_and_negation(self):
        # Present
        p = provenance_fixtures.why_not_missing_row(
            "a", [("a",), ("b",)], negated_rows=[("b",)], filter_value="a", join_keys=[("a",)]
        )
        self.assertEqual(p["status"], "present")
        self.assertEqual(p["reasons"], ["present"])
        self.assertEqual(p["minimal_repair_actions"], ["none"])

        # Eliminated by stratified negation
        neg = provenance_fixtures.why_not_missing_row(
            "SECRET_KEY", [("SECRET_KEY",)], negated_rows=[("SECRET_KEY",)]
        )
        self.assertEqual(neg["status"], "missing")
        self.assertEqual(neg["reasons"], ["eliminated_by_negation"])
        self.assertEqual(neg["minimal_repair_actions"], ["remove_negated_row"])
        self.assertNotIn("SECRET_KEY", json.dumps(neg))

        # SQL 3VL: NULL = 'x' is UNKNOWN, not ordinary filtered_out
        null_3vl = provenance_fixtures.why_not_missing_row(None, [(None,)], filter_value="x")
        self.assertEqual(null_3vl["status"], "missing")
        self.assertEqual(null_3vl["reasons"], ["null_predicate_unknown"])
        self.assertEqual(null_3vl["minimal_repair_actions"], ["handle_null_3vl"])

        # Absent + unmatched join + filtered out
        multi = provenance_fixtures.why_not_missing_row(
            "c", [("a",)], filter_value="a", join_keys=[("a",)]
        )
        self.assertEqual(multi["reasons"], ["absent_from_base", "filtered_out", "unmatched_join_key"])

    def test_ddl_evolution_equivalence_and_cli(self):
        # Exact physical + logical equivalence
        eq = ddl_equivalence.compare_ddl_evolution_equivalence(
            [
                "CREATE TABLE orders (id INT PRIMARY KEY, amt NUMERIC(10, 2) DEFAULT 0);",
                "ALTER TABLE orders ALTER COLUMN amt SET NOT NULL;",
                "ALTER TABLE orders ADD COLUMN status TEXT DEFAULT 'open';",
            ],
            "CREATE TABLE orders (id INTEGER NOT NULL PRIMARY KEY, amt DECIMAL(10,2) NOT NULL DEFAULT 0, status TEXT DEFAULT 'open');",
        )
        self.assertEqual(eq["status"], "equivalent")
        self.assertTrue(eq["equivalent"])
        self.assertTrue(eq["logical_equivalent"])
        self.assertEqual(eq["diff_kinds"], [])

        # Dropped column creates physical attnum drift despite logical equivalence
        att = ddl_equivalence.compare_ddl_evolution_equivalence(
            [
                "CREATE TABLE orders (id INT PRIMARY KEY, legacy TEXT, amt INT NOT NULL);",
                "ALTER TABLE orders DROP COLUMN legacy;",
            ],
            "CREATE TABLE orders (id INT PRIMARY KEY, amt INT NOT NULL);",
        )
        self.assertEqual(att["status"], "logical_only_attnum_drift")
        self.assertTrue(att["logical_equivalent"])
        self.assertFalse(att["physical_attnum_equivalent"])
        self.assertEqual(att["dropped_column_slots"], 1)
        self.assertEqual(att["diff_kinds"], ["dropped_column_attnum_drift"])

        # Type, nullability, default, order, and constraint divergences without leaking identifiers
        div = ddl_equivalence.compare_ddl_evolution_equivalence(
            [
                "CREATE TABLE secret_tbl (secret_b TEXT, secret_a INT DEFAULT 1);",
                "ALTER TABLE secret_tbl RENAME COLUMN secret_a TO secret_a2;",
            ],
            "CREATE TABLE secret_tbl (secret_a2 BIGINT NOT NULL DEFAULT 2, secret_b TEXT UNIQUE);",
        )
        self.assertEqual(div["status"], "divergent")
        self.assertFalse(div["logical_equivalent"])
        for kind in (
            "column_type_mismatch",
            "nullability_mismatch",
            "default_mismatch",
            "column_order_drift",
            "constraint_mismatch",
        ):
            self.assertIn(kind, div["diff_kinds"])
        self.assertNotIn("secret_tbl", json.dumps(div))
        self.assertNotIn("secret_a2", json.dumps(div))

        # CLI self-audit --ddl-equivalence
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec_p = root / "ddl.json"
            spec_p.write_text(json.dumps({
                "version": 1,
                "evolution_ddl": [
                    "CREATE TABLE t (id INT PRIMARY KEY);",
                    "ALTER TABLE t ADD COLUMN qty INT NOT NULL DEFAULT 0;",
                ],
                "fresh_ddl": "CREATE TABLE t (id INTEGER PRIMARY KEY, qty INTEGER NOT NULL DEFAULT 0);",
            }), encoding="utf-8")
            out_dir = root / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sxc.main(["self-audit", "--ddl-equivalence", str(spec_p), "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc, 0)
            doc = json.loads((out_dir / "self_audit" / "result.json").read_text(encoding="utf-8"))
            chk = next(c for c in doc["checks"] if c["id"] == "self_audit:ddl_equivalence")
            self.assertEqual(chk["status"], "pass")

            # Alias refusal
            alias = out_dir / "self_audit" / "result.json"
            with contextlib.redirect_stderr(io.StringIO()):
                rc_alias = sxc.main(["self-audit", "--ddl-equivalence", str(alias), "--out", str(out_dir), "--quiet"])
            self.assertEqual(rc_alias, EXIT_CONFIG)


if __name__ == "__main__":
    unittest.main()
