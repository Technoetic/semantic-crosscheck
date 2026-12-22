"""v0.62.0 tests: openai/math history.md withdrawal / edition provenance and knowledge-evolution history ops.

Pure Python, zero database/network/tool, never skipped.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import astra_spec, config, contracts, knowledge_evolution, report
from semantic_crosscheck.result import EXIT_CONFIG, StageError

ROOT = pgfixture.ROOT
DEMO = ROOT / "demo"


def _copy_demo(tmp: str) -> Path:
    dest = Path(tmp) / "demo"
    shutil.copytree(DEMO, dest)
    return dest


def _append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def _args():
    return SimpleNamespace(artifacts=[], lock=None, write_lock=None)


class ClaimsHistoryTest(unittest.TestCase):
    def _with_history(self, tmp: str, body: str) -> Path:
        root = _copy_demo(tmp)
        source = root / "sources"
        source.mkdir()
        (source / "a.txt").write_text("alpha\n" * 4, encoding="utf-8")
        pin = hashlib.sha256((source / "a.txt").read_bytes()).hexdigest()
        cfg_path = root / "crosscheck.toml"
        _append(cfg_path, "\n[claims]\nsources = ["
              f'{{ id = "s1", file = "sources/a.txt", sha256 = "{pin}" }}]\n' + body)
        return cfg_path

    def _run(self, cfg_path: Path, tmp: str):
        cfg = config.load(cfg_path)
        res = astra_spec.run_claims(cfg, _args(), Path(tmp) / "out")
        return cfg, res

    def test_withdrawn_with_gap_and_retraction_passes_without_prose_or_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._with_history(tmp, '''
[[prior_insights]]
id = "p1"
claim = "first finding"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
status = "withdrawn"
status_reason = "the gap is explained here"
retraction_url = "https://example.org/retracted-paper"
edition = "2026-12-19"
[[claims.editions]]
claim = "p1"
edition = 1
source = "s1"
gap_reason = "the gap is explained here"
''')
            cfg, res = self._run(cfg_path, tmp)
            by_id = {c.id: c for c in res.checks}
            self.assertEqual(by_id["claims:status"].status, "pass")
            self.assertEqual(by_id["claims:revisions"].status, "pass")
            self.assertEqual(by_id["claims:status"].detail["withdrawn_count"], 1)
            self.assertEqual(by_id["claims:revisions"].detail["needs_confirmation"], False)
            payload = json.dumps(res.to_dict())
            self.assertNotIn("the gap is explained here", payload)
            self.assertNotIn("https://example.org/retracted-paper", payload)
            for field in ("status_reason_sha256", "retraction_url_sha256"):
                self.assertTrue(by_id["claims:status"].detail[field])
            self.assertTrue(by_id["claims:revisions"].detail["gap_reason_sha256"])
            lock = astra_spec.claims_lock_document(cfg, Path(tmp) / "out", {})
            self.assertEqual(lock["editions"][0]["claim"], "p1")

    def test_withdrawn_requires_https_retraction_url_and_reason(self):
        for tail in ('status = "withdrawn"\nstatus_reason = "gap"\n',
                     'status = "withdrawn"\nstatus_reason = "gap"\nretraction_url = "http://example.org/r"\n',
                     'status = "withdrawn"\nretraction_url = "https://example.org/r"\n'):
            with self.subTest(tail=tail.splitlines()[0]):
                with tempfile.TemporaryDirectory() as tmp:
                    cfg_path = self._with_history(tmp, f'''
[[prior_insights]]
id = "p1"
claim = "c"
evidence = [{{ id = "e1", artifact = "gold:q01_explosion" }}]
{tail}''')
                    with self.assertRaises(StageError) as ctx:
                        config.load(cfg_path)
                    self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)

    def test_superseded_by_unknown_self_or_cycle_is_exit_2(self):
        bodies = (
            'status = "superseded"\nsuperseded_by = "missing"',
            'status = "superseded"\nsuperseded_by = "p1"',
        )
        for body in bodies:
            with self.subTest(body=body):
                with tempfile.TemporaryDirectory() as tmp:
                    cfg_path = self._with_history(tmp, f'''
[[prior_insights]]
id = "p1"
claim = "c"
evidence = [{{ id = "e1", artifact = "gold:q01_explosion" }}]
{body}
''')
                    with self.assertRaises(StageError) as ctx:
                        config.load(cfg_path)
                    self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._with_history(tmp, '''
[[prior_insights]]
id = "p1"
claim = "c"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
status = "superseded"
superseded_by = "p2"
[[prior_insights]]
id = "p2"
claim = "c2"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
status = "superseded"
superseded_by = "p1"
''')
            # both targets are non-active, so this is refused
            with self.assertRaises(StageError) as ctx:
                config.load(cfg_path)
            self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)

    def test_missing_previous_edition_source_fails_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._with_history(tmp, '''
[[prior_insights]]
id = "p1"
claim = "c"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
[[claims.editions]]
claim = "p1"
edition = 1
source = "s1"
[[claims.editions]]
claim = "p1"
edition = 2
source = "s2"
supersedes = 1
''')
            cfg, res = self._run(cfg_path, tmp)
            rev = next(c for c in res.checks if c.id == "claims:revisions")
            self.assertEqual(rev.status, "fail")
            self.assertEqual(rev.detail["previous_edition_missing"], 1)
            self.assertEqual(rev.detail["previous_edition_missing_ids"], ["p1"])

    def test_namespace_mismatch_is_disclosed_with_needs_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._with_history(tmp, '''
[[prior_insights]]
id = "p1"
claim = "c"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
[[claims.editions]]
claim = "p1"
edition = 1
source = "s1"
namespace = "Old.Namespace"
fix_note = "namespace adjusted on 2026-10-29"
''')
            _cfg, res = self._run(cfg_path, tmp)
            rev = next(c for c in res.checks if c.id == "claims:revisions")
            self.assertEqual(rev.status, "pass")
            self.assertEqual(rev.detail["namespace_mismatch_count"], 1)
            self.assertTrue(rev.detail["needs_confirmation"])
            self.assertTrue(any("namespace_mismatch" in line for line in res.not_proven))

    def test_decision_and_claim_evidence_referencing_withdrawn_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._with_history(tmp, '''
[[prior_insights]]
id = "p1"
claim = "withdrawn one"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
status = "withdrawn"
status_reason = "gap"
retraction_url = "https://example.org/r"
[[prior_insights]]
id = "p2"
claim = "cites p1"
evidence = [{ id = "e1", artifact = "claim:p1" }]
[decisions.p1]
[decisions.p1.options.keep]
[decisions.p1.options.drop]
excluded = "withdrawn"
''')
            cfg_path.write_text(cfg_path.read_text(encoding="utf-8").replace(
                "agg = \"sum\"\nby = \"part_id\"", "agg = \"sum\"\nby = \"part_id\"\ndecision = \"p1.keep\"", 1),
                encoding="utf-8")
            _cfg, res = self._run(cfg_path, tmp)
            ref = next(c for c in res.checks if c.id == "claims:withdrawn_ref")
            self.assertEqual(ref.status, "fail")
            self.assertIn("p1", ref.detail["withdrawn_refs"])
            self.assertGreaterEqual(ref.detail["references"], 1)

    def test_plain_claims_result_and_lock_are_byte_identical_to_v0610(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._with_history(tmp, '''
[[prior_insights]]
id = "p1"
claim = "plain claim"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
''')
            cfg, res = self._run(cfg_path, tmp)
            ids = [c.id for c in res.checks]
            self.assertEqual(ids, ["claims:shape", "claims:quote", "claims:artifact"])
            lock = astra_spec.claims_lock_document(cfg, Path(tmp) / "out", {})
            self.assertNotIn("editions", lock)
            expected_digest = astra_spec.claims_digest(cfg.prior_insights, cfg.findings, cfg.claim_sources)
            self.assertEqual(lock["claims_digest"], expected_digest)
            extended_digest = astra_spec.claims_digest(cfg.prior_insights, cfg.findings, cfg.claim_sources, ())
            self.assertEqual(expected_digest, extended_digest)
            base_lock = contracts.build_lock(cfg)["declarations"]["astra.claims"]
            cfg.prior_insights[0].status = "withdrawn"
            cfg.prior_insights[0].status_reason = "r"
            cfg.prior_insights[0].retraction_url = "https://example.org/r"
            self.assertNotEqual(contracts.build_lock(cfg)["declarations"]["astra.claims"], base_lock)


class KnowledgeEvolutionHistoryTest(unittest.TestCase):
    def test_history_operations_replay_passes(self):
        self.assertEqual(knowledge_evolution.HISTORY_OPERATIONS, ("withdraw_spec", "supersede_spec"))
        self.assertEqual(knowledge_evolution._OPERATIONS,
                         ("normal", "change_spec", "delete_spec", "restore_spec", "retire_case"))
        res = knowledge_evolution.evaluate_history()
        self.assertEqual(res.status, "pass")
        self.assertEqual(len(res.checks), 5)
        for check in res.checks:
            self.assertEqual(check.status, "pass", check.id)
        plain = knowledge_evolution.evaluate()
        self.assertEqual(plain.status, "pass")
        self.assertEqual(len(plain.checks), 26)

    def test_cli_history_flag_and_default_unchanged(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sxc.main(["knowledge-evolution", "--out", tmp, "--history", "--quiet"])
            self.assertEqual(code, 0)
            doc = json.loads((Path(tmp) / "knowledge_evolution" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["status"], "pass")
            self.assertEqual(len(doc["checks"]), 5)
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sxc.main(["knowledge-evolution", "--out", tmp, "--quiet"])
            self.assertEqual(code, 0)
            doc = json.loads((Path(tmp) / "knowledge_evolution" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(len(doc["checks"]), 26)

    def test_history_parser_option(self):
        args = sxc.parser().parse_args(["knowledge-evolution", "--history"])
        self.assertTrue(args.history)


if __name__ == "__main__":
    unittest.main()
