"""v0.61.0 tests: SpannerCG contracts (census scan boundary and blast-radius impact).

Pure Python, zero database/network/tool, never skipped.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import config, report, spanner_cg
from semantic_crosscheck.result import inputs_fingerprint

ROOT = pgfixture.ROOT
DEMO = ROOT / "demo"


def _copy_demo(tmp: str) -> Path:
    dest = Path(tmp) / "repo"
    shutil.copytree(DEMO, dest)
    return dest


def _append(cfg_path: Path, text: str) -> None:
    cfg_path.write_text(cfg_path.read_text(encoding="utf-8") + text, encoding="utf-8")


def _report_args(**overrides):
    base = dict(permitted_assumptions=None, epistemic_audit=False, spec_lock=None, require_doctor=False,
                failure_attribution=False, blast_radius=None, guardrail_check=None)
    base.update(overrides)
    return SimpleNamespace(**base)


class CensusV0610Test(unittest.TestCase):
    def test_buckets_collision_and_no_path_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_demo(tmp)
            out = Path(tmp) / "out"
            # fixture with the same basename as gold id q01_explosion and a fixture relation
            (repo / "tests").mkdir()
            (repo / "tests" / "q01_explosion.sql").write_text(
                "CREATE TABLE fixture_ledger (id int);\nSELECT * FROM fixture_ledger;\n", encoding="utf-8")
            (repo / ".git").mkdir()
            (repo / ".git" / "config").write_text("[core]\n", encoding="utf-8")
            (repo / "__pycache__").mkdir()
            (repo / "__pycache__" / "x.pyc").write_bytes(b"\0")
            (repo / "node_modules" / "pkg").mkdir(parents=True)
            (repo / "node_modules" / "pkg" / "index.js").write_text("module.exports = 1;\n", encoding="utf-8")
            (repo / "big.sql").write_text("x" * (spanner_cg.CENSUS_FILE_LIMIT + 1), encoding="utf-8")
            (repo / "link.sql").symlink_to(repo / "gold" / "q01_explosion.sql")
            (repo / "notes.md").write_text("hello\n", encoding="utf-8")
            cfg_path = repo / "crosscheck.toml"
            _append(cfg_path, '\n[census]\nexclude = ["*.md"]\n')
            cfg = config.load(cfg_path)
            res = spanner_cg.run_census(cfg, SimpleNamespace(root=str(repo), include_fixtures=False), out)
            by_id = {c.id: c for c in res.checks}
            scan = by_id["census:scan"].detail
            self.assertEqual(scan["bucket_counts"]["vcs"], 1)
            self.assertEqual(scan["bucket_counts"]["cache"], 1)
            self.assertEqual(scan["bucket_counts"]["generated"], 1)
            self.assertEqual(scan["bucket_counts"]["over_limit"], 1)
            self.assertEqual(scan["bucket_counts"]["symlink_blocked"], 1)
            self.assertEqual(scan["bucket_counts"]["config_exclude"], 1)
            self.assertEqual(scan["bucket_counts"]["fixture_default"], 1)
            self.assertEqual(scan["bucket_counts"]["authored"], 6)
            collision = by_id["census:name_collision"]
            self.assertEqual(collision.status, "fail")
            self.assertIn("q01_explosion", collision.detail["collisions"])
            payload = json.dumps(res.to_dict())
            self.assertNotIn(str(repo), payload)
            self.assertNotIn("tests/", payload)
            self.assertNotIn("node_modules/", payload)
            census = json.loads((out / "census" / "census.json").read_text(encoding="utf-8"))
            labels = {f["label"] for f in census["files"]}
            self.assertIn("q01_explosion.sql", labels)
            self.assertNotIn(str(repo), json.dumps(census))
            self.assertNotIn("/", "".join(labels))

    def test_include_fixtures_and_reference_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_demo(tmp)
            out = Path(tmp) / "out"
            (repo / "tests").mkdir()
            (repo / "tests" / "fixture_a.sql").write_text(
                "CREATE TABLE fixture_ledger (id int);\n", encoding="utf-8")
            (repo / "gold" / "q01_explosion.sql").write_text(
                "SELECT id FROM fixture_ledger;\n", encoding="utf-8")
            cfg = config.load(repo / "crosscheck.toml")
            res = spanner_cg.run_census(cfg, SimpleNamespace(root=str(repo), include_fixtures=False), out)
            by_id = {c.id: c for c in res.checks}
            self.assertEqual(by_id["census:reference_scope"].detail["fixture_only_references"], ["fixture_ledger"])
            self.assertTrue(any("fixture_scope" in line or "fixture" in line for line in res.not_proven))
            self.assertEqual(by_id["census:scan"].detail["bucket_counts"]["fixture_default"], 1)
            res2 = spanner_cg.run_census(cfg, SimpleNamespace(root=str(repo), include_fixtures=True), out)
            self.assertEqual(next(c for c in res2.checks if c.id == "census:scan").detail["bucket_counts"]
                             ["fixture_default"], 0)

    def test_prepare_requires_root(self):
        from semantic_crosscheck.result import EXIT_CONFIG, StageError
        with self.assertRaises(StageError) as ctx:
            spanner_cg.prepare_run(SimpleNamespace(stage="census", root=None), Path("."))
        self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)


class ImpactV0610Test(unittest.TestCase):
    def _pair(self, tmp: str):
        root = _copy_demo(tmp)
        old = config.load(root / "crosscheck.toml")
        return root / "crosscheck.toml", old

    def test_measure_agg_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, old = self._pair(tmp)
            text = cfg_path.read_text(encoding="utf-8")
            cfg_path.write_text(text.replace("[measures.on_hand]\nentity = \"stock\"\ncolumn = \"qty\"\nagg = \"sum\"",
                                             "[measures.on_hand]\nentity = \"stock\"\ncolumn = \"qty\"\nagg = \"max\""),
                                encoding="utf-8")
            new = config.load(cfg_path)
            rep = spanner_cg.impact_report(old, new)
            self.assertIn("cube", rep["must_rerun_stages"])
            self.assertIn("verify", rep["must_rerun_stages"])
            self.assertIn("build", rep["reusable_stages"])
            self.assertIn("measures.on_hand.agg", [e["path"] for e in rep["changed_entries"]])
            self.assertIn("v4:measure_agg_to_max:on_hand", rep["concrete_check_ids"])
            self.assertIn("v3:total:m_on_hand.value", rep["concrete_check_ids"])
            self.assertTrue(any(p.startswith("v3:") for p in rep["check_id_prefixes"]))
            self.assertGreater(rep["check_id_total"], 0)

    def test_hierarchy_and_gold_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, old = self._pair(tmp)
            text = cfg_path.read_text(encoding="utf-8").replace('on_cycle = "error"', 'on_cycle = "report"')
            cfg_path.write_text(text, encoding="utf-8")
            new = config.load(cfg_path)
            rep = spanner_cg.impact_report(old, new)
            self.assertIn("build", rep["must_rerun_stages"])
            self.assertIn("closure:has_component", rep["concrete_check_ids"])
            self.assertIn("v3:closure_oracle:has_component", rep["concrete_check_ids"])
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, old = self._pair(tmp)
            gold_file = cfg_path.parent / "gold" / "q01_explosion.sql"
            alt = cfg_path.parent / "gold" / "q01_explosion_v2.sql"
            alt.write_text(gold_file.read_text(encoding="utf-8") + "\n-- revised SQL\n", encoding="utf-8")
            text = cfg_path.read_text(encoding="utf-8").replace(
                'sql = "gold/q01_explosion.sql"', 'sql = "gold/q01_explosion_v2.sql"', 1)
            cfg_path.write_text(text, encoding="utf-8")
            new = config.load(cfg_path)
            rep = spanner_cg.impact_report(old, new)
            self.assertEqual(rep["must_rerun_stages"], ["verify"])
            self.assertEqual(rep["reusable_stages"], ["build", "reason", "cube"])
            self.assertEqual(rep["gold_ids"], ["q01_explosion"])
            self.assertIn("v1:q01_explosion", rep["concrete_check_ids"])

    def test_no_change_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, old = self._pair(tmp)
            rep = spanner_cg.impact_report(old, config.load(DEMO / "crosscheck.toml"))
            self.assertEqual(rep["changed_entries"], [])
            self.assertEqual(rep["must_rerun_stages"], [])
            self.assertEqual(rep["reusable_stages"], ["build", "reason", "cube", "verify"])

    def test_report_blast_radius_and_default_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            cfg_path = root / "crosscheck.toml"
            old_path = root / "old.toml"
            shutil.copy(cfg_path, old_path)
            text = cfg_path.read_text(encoding="utf-8").replace(
                '[measures.on_hand]\nentity = "stock"\ncolumn = "qty"\nagg = "sum"',
                '[measures.on_hand]\nentity = "stock"\ncolumn = "qty"\nagg = "max"')
            cfg_path.write_text(text, encoding="utf-8")
            out = Path(tmp) / "out"
            cfg = config.load(cfg_path)
            fp = inputs_fingerprint(cfg)
            from semantic_crosscheck.result import Result
            for stage, checks in (("build", [("shape:qty_positive", "pass")]),
                                  ("reason", [("shacl:meta:generated", "pass")]),
                                  ("cube", [("cube:model", "pass")]),
                                  ("verify", [("v1:q01_explosion", "pass")])):
                r = Result(stage, inputs=dict(fp))
                for cid, st in checks:
                    r.add(cid, st)
                r.write(out)
            report.run(cfg, _report_args(blast_radius=str(old_path)), out)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertIn("blast_radius", summary)
            self.assertEqual([e["path"] for e in summary["blast_radius"]["changed_entries"]],
                             ["measures.on_hand.agg"])
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("## Blast radius", md)
            self.assertIn("measures.on_hand.agg", md)
            # default report (no --blast-radius) carries no blast radius block or section
            out2 = Path(tmp) / "out2"
            for stage, checks in (("build", [("shape:qty_positive", "pass")]),
                                  ("reason", [("shacl:meta:generated", "pass")]),
                                  ("cube", [("cube:model", "pass")]),
                                  ("verify", [("v1:q01_explosion", "pass")])):
                r = Result(stage, inputs=dict(fp))
                for cid, st in checks:
                    r.add(cid, st)
                r.write(out2)
            rep2 = report.run(cfg, _report_args(), out2)
            s2 = json.loads((out2 / "report.json").read_text(encoding="utf-8"))
            self.assertNotIn("blast_radius", s2)
            self.assertNotIn("## Blast radius", (out2 / "report.md").read_text(encoding="utf-8"))
            self.assertNotIn("impact:config", [c.id for c in rep2.checks])

    def test_impact_stage_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            old_path = root / "crosscheck.toml"
            new_path = root / "new.toml"
            new_path.write_text(old_path.read_text(encoding="utf-8").replace(
                'on_cycle = "error"', 'on_cycle = "report"'), encoding="utf-8")
            cfg = config.load(old_path)
            out = Path(tmp) / "out"
            res = spanner_cg.run_impact(cfg, SimpleNamespace(config_new=str(new_path)), out)
            self.assertEqual(res.status, "pass")
            self.assertEqual(res.checks[0].id, "impact:config")
            self.assertTrue((out / "impact" / "blast_radius.json").is_file())
            args = sxc.parser().parse_args(["impact", "--config", str(old_path), "--config-new", str(new_path)])
            self.assertEqual(args.config_new, str(new_path))


if __name__ == "__main__":
    unittest.main()
