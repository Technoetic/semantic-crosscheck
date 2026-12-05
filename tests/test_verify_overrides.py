"""Unit tests for caller-enforced verify CLI override flags and deployed-lineage guidance."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture
import sxc
from semantic_crosscheck import config, gold_lineage, stage_verify
from semantic_crosscheck.result import EXIT_CONFIG, Result, StageError


def _write_minimal_lineage_config(root: Path, *, check_deployed: bool = False) -> config.Config:
    (root / "gold").mkdir(parents=True, exist_ok=True)
    (root / "gold" / "views.sql").write_text(
        "CREATE VIEW audit.orders AS SELECT * FROM source.orders;\n",
        encoding="utf-8",
    )
    (root / "gold" / "q01.sql").write_text(
        "SELECT id, qty FROM audit.orders;\n",
        encoding="utf-8",
    )
    toml = (
        "version = 1\n"
        "[source]\n"
        'schemas = ["source"]\n'
        "[entities.order]\n"
        'table = "source.orders"\n'
        'key = ["id"]\n'
        "[verify]\n"
        'gold_observation = "disclose"\n'
        "[verify.gold_lineage]\n"
        'ddl = "gold/views.sql"\n'
        'base_tables = ["source.orders"]\n'
        f"check_deployed = {'true' if check_deployed else 'false'}\n"
        "[[gold]]\n"
        'id = "q01"\n'
        'sql = "gold/q01.sql"\n'
        'key = "id"\n'
        'cube_query = { measures = ["order.count"], dimensions = ["order.id"] }\n'
        'map = { id = "order.id", qty = "order.count" }\n'
    )
    cfg_path = root / "crosscheck.toml"
    cfg_path.write_text(toml, encoding="utf-8")
    return config.load(cfg_path)


class VerifyOverridesTest(unittest.TestCase):
    def test_cli_parser_defaults_and_opt_in_flags(self):
        default_args = sxc.parser().parse_args(["verify"])
        self.assertEqual(default_args.stage, "verify")
        self.assertFalse(default_args.require_gold_observation)
        self.assertFalse(default_args.check_deployed)

        override_args = sxc.parser().parse_args(
            ["verify", "--require-gold-observation", "--check-deployed"]
        )
        self.assertTrue(override_args.require_gold_observation)
        self.assertTrue(override_args.check_deployed)

    def test_check_deployed_override_fails_closed_when_gold_lineage_unconfigured(self):
        cfg = config.load(pgfixture.DEMO_CONFIG)
        self.assertIsNone(cfg.verify.gold_lineage)
        with tempfile.TemporaryDirectory() as td:
            args = SimpleNamespace(
                only=None,
                gold=None,
                require_gold_observation=False,
                check_deployed=True,
            )
            with self.assertRaises(StageError) as ctx:
                stage_verify.run(cfg, args, Path(td))
            self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)
            self.assertIn("gold_lineage", str(ctx.exception))

    def test_verify_overrides_force_require_mode_and_deployed_check_without_mutating_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = _write_minimal_lineage_config(root, check_deployed=False)
            out = root / ".sxc"
            model = {"cubes": []}

            default_runner = stage_verify._Verify(cfg, out, model, list(stage_verify.PARTS))
            self.assertEqual(default_runner.mode, "disclose")
            self.assertIsNotNone(default_runner.lineage)
            self.assertIsNone(default_runner.lineage.deployed)
            self.assertNotIn("caller_overrides", default_runner.evidence_object())

            forced_require = stage_verify._Verify(
                cfg, out, model, list(stage_verify.PARTS), force_require=True
            )
            self.assertEqual(forced_require.mode, "require")
            self.assertIsNone(forced_require.lineage.deployed)
            self.assertEqual(
                forced_require.evidence_object()["caller_overrides"],
                ["require_gold_observation"],
            )

            forced_both = stage_verify._Verify(
                cfg,
                out,
                model,
                list(stage_verify.PARTS),
                force_require=True,
                force_deployed=True,
            )
            self.assertEqual(forced_both.mode, "require")
            self.assertIsNotNone(forced_both.lineage.deployed)
            self.assertEqual(
                forced_both.evidence_object()["caller_overrides"],
                ["check_deployed", "require_gold_observation"],
            )

    def test_lineage_check_deployed_keyword_overrides_config_false(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = _write_minimal_lineage_config(root, check_deployed=False)
            snapshot = gold_lineage.capture(cfg)
            off = gold_lineage.Lineage(cfg, snapshot, check_deployed=False)
            self.assertIsNone(off.deployed)
            forced = gold_lineage.Lineage(cfg, snapshot, check_deployed=True)
            self.assertIsNotNone(forced.deployed)

    def test_deployed_relations_not_run_next_action_is_specific(self):
        res = Result("verify")
        res.add(
            "gold_lineage:deployed_relations",
            "not_run",
            "verify.gold_lineage",
            matched=0,
            mismatched=0,
            unknown=1,
        )
        action = stage_verify._next_action(res)
        self.assertIn("gold_lineage:deployed_relations", action)
        self.assertIn("PostgreSQL 17", action)
        self.assertIn("verify.gold_lineage", action)


if __name__ == "__main__":
    unittest.main()
