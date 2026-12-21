"""v0.61.0 tests: ASTRA opt-in contracts (decisions/excluded, claims quote+artifact, universes delta).

Pure Python, zero database/network/tool, never skipped.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import astra_spec, config, contracts
from semantic_crosscheck.result import EXIT_CONFIG, StageError

ROOT = pgfixture.ROOT
DEMO = ROOT / "demo"

# The v0.60.0 specification-lock digest of demo/crosscheck.toml: a configuration without the new tables must keep it.
DEMO_LOCK_V0600 = "0a18c002d8a453ef4e5b7fac9d003d11938f3e8a6333f24c1b110119bc43f2dc"


def _copy_demo(tmp: str) -> Path:
    dest = Path(tmp) / "demo"
    shutil.copytree(DEMO, dest)
    return dest


def _append(cfg_path: Path, text: str) -> None:
    cfg_path.write_text(cfg_path.read_text(encoding="utf-8") + text, encoding="utf-8")


class _Args:
    decisions_md = None
    artifacts: list = []
    lock = None
    write_lock = None
    out_root = None


class DecisionsV0610Test(unittest.TestCase):
    def test_excluded_selection_is_rejected_without_echoing_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _copy_demo(tmp) / "crosscheck.toml"
            _append(cfg_path, '''
[decisions.agg]
[decisions.agg.options.sum]
[decisions.agg.options.max]
excluded = "max loses additivity"

[measures.extra_measure]
entity = "stock"
column = "qty"
agg = "sum"
by = "part_id"
decision = "agg.max"
''')
            with self.assertRaises(StageError) as ctx:
                config.load(cfg_path)
            self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)
            msg = str(ctx.exception)
            self.assertIn("agg.max", msg)
            self.assertNotIn("additivity", msg)

    def test_excluded_must_be_nonempty_string_and_options_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _copy_demo(tmp) / "crosscheck.toml"
            _append(cfg_path, '''
[decisions.bad]
[decisions.bad.options.a]
excluded = true
''')
            with self.assertRaises(StageError) as ctx:
                config.load(cfg_path)
            self.assertIn("excluded", str(ctx.exception))
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _copy_demo(tmp) / "crosscheck.toml"
            _append(cfg_path, '''
[decisions.empty]
label = "no options"
''')
            with self.assertRaises(StageError) as ctx:
                config.load(cfg_path)
            self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)

    def test_string_no_is_a_valid_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _copy_demo(tmp) / "crosscheck.toml"
            _append(cfg_path, '''
[decisions.case]
[decisions.case.options.pick]
[decisions.case.options.other]
excluded = "no"
''')
            cfg = config.load(cfg_path)
            self.assertEqual(cfg.decisions["case"].options["other"].excluded, "no")
            self.assertEqual(cfg.decisions["case"].selectable(), ["pick"])

    def test_decisions_diagnostic_counts_ids_and_separates_human_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _copy_demo(tmp) / "crosscheck.toml"
            _append(cfg_path, '''
[decisions.agg]
rationale = "sum keeps additivity"
[decisions.agg.options.sum]
label = "SUM over rows"
[decisions.agg.options.max]
excluded = "max drops rows"
[decisions.agg.options.min]
excluded = "min hides spikes"
''')
            cfg = config.load(cfg_path)
            args = _Args()
            args.decisions_md = str(Path(tmp) / "decisions.md")
            res = astra_spec.run_decisions(cfg, args, Path(tmp) / "out")
            self.assertEqual(res.status, "pass")
            by_id = {c.id: c for c in res.checks}
            self.assertEqual(by_id["decisions:options"].detail["excluded_count"], 2)
            self.assertEqual(by_id["decisions:covered"].detail["uncovered"], ["agg"])
            payload = json.dumps(res.to_dict())
            self.assertNotIn("max drops rows", payload)
            self.assertNotIn("sum keeps additivity", payload)
            for option in cfg.decisions["agg"].options.values():
                if option.excluded:
                    self.assertIn(hashlib.sha256(option.excluded.encode()).hexdigest(), payload)
            md = Path(args.decisions_md).read_text(encoding="utf-8")
            self.assertIn("max drops rows", md)
            self.assertIn("sum keeps additivity", md)

    def test_empty_decisions_stage_is_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = config.load(DEMO / "crosscheck.toml")
            res = astra_spec.run_decisions(cfg, _Args(), Path(tmp))
            self.assertEqual(res.checks[0].id, "decisions:options")
            self.assertEqual(res.checks[0].status, "not_run")
            self.assertEqual(res.checks[0].detail["reason"], "no_decisions")

    def test_lock_unchanged_without_astra_tables_and_extended_with_them(self):
        cfg = config.load(DEMO / "crosscheck.toml")
        lock = contracts.build_lock(cfg)
        self.assertEqual(lock["lock_sha256"], DEMO_LOCK_V0600)
        self.assertFalse([k for k in lock["declarations"] if k.startswith("astra.")])
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _copy_demo(tmp) / "crosscheck.toml"
            _append(cfg_path, '''
[decisions.agg]
[decisions.agg.options.sum]
[decisions.agg.options.max]
excluded = "loses additivity"
''')
            lock2 = contracts.build_lock(config.load(cfg_path))
            self.assertIn("astra.decisions", lock2["declarations"])
            self.assertNotEqual(lock2["lock_sha256"], DEMO_LOCK_V0600)


class ClaimsV0610Test(unittest.TestCase):
    SOURCE = "alpha beta\nalpha beta\ngamma\n"

    def _config_with_claims(self, tmp, exact: str, prefix: str = "", suffix: str = "") -> Path:
        root = _copy_demo(tmp)
        source = root / "sources" / "paper.txt"
        source.parent.mkdir()
        source.write_text(self.SOURCE, encoding="utf-8", newline="\n")
        pin = hashlib.sha256(source.read_bytes()).hexdigest()
        quote_parts = [f"exact = {json.dumps(exact)}"]
        if prefix:
            quote_parts.append(f"prefix = {json.dumps(prefix)}")
        if suffix:
            quote_parts.append(f"suffix = {json.dumps(suffix)}")
        quote_toml = ", ".join(quote_parts)
        _append(root / "crosscheck.toml", f'''
[claims]
sources = [{{ id = "paper", file = "sources/paper.txt", sha256 = "{pin}" }}]
[[prior_insights]]
id = "p1"
claim = "an exact passage justifies the model"
evidence = [{{ id = "e1", doi = "10.1000/xyz", source = "paper", quote = {{ {quote_toml} }} }}]
''')
        return root / "crosscheck.toml"

    def _run(self, cfg_path, out, args=None):
        cfg = config.load(cfg_path)
        return astra_spec.run_claims(cfg, args or _Args(), Path(out))

    def test_exact_quote_with_prefix_and_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._config_with_claims(tmp, "alpha beta\n", "\n", "gamma")
            res = self._run(cfg_path, Path(tmp) / "out")
            quote = next(c for c in res.checks if c.id == "claims:quote")
            self.assertEqual(quote.status, "pass")
            self.assertEqual(quote.detail["verified"], 1)
            payload = json.dumps(res.to_dict())
            self.assertNotIn("alpha", payload)
            self.assertNotIn("10.1000", payload)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._config_with_claims(tmp, "alpha beta\nalpha beta\ngamma", "X")
            res = self._run(cfg_path, Path(tmp) / "out")
            quote = next(c for c in res.checks if c.id == "claims:quote")
            self.assertEqual(quote.status, "fail")
            self.assertEqual(quote.detail["mismatched"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._config_with_claims(tmp, "alpha betA\ngamma")
            res = self._run(cfg_path, Path(tmp) / "out")
            self.assertEqual(next(c for c in res.checks if c.id == "claims:quote").status, "fail")

    def test_repeated_quote_needs_confirmation_without_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = self._config_with_claims(tmp, "alpha beta")
            res = self._run(cfg_path, Path(tmp) / "out")
            quote = next(c for c in res.checks if c.id == "claims:quote")
            self.assertEqual(quote.status, "pass")
            self.assertTrue(quote.detail["needs_confirmation"])
            self.assertEqual(quote.detail["ambiguous"], 1)
            self.assertTrue(any("ambiguous_quote" in line for line in res.not_proven))

    def test_missing_source_is_not_proven(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            _append(root / "crosscheck.toml", '''
[[prior_insights]]
id = "p1"
claim = "citation without local source"
evidence = [{ id = "e1", url = "https://example.org/paper", quote = { exact = "text" } }]
''')
            res = self._run(root / "crosscheck.toml", Path(tmp) / "out")
            quote = next(c for c in res.checks if c.id == "claims:quote")
            self.assertEqual(quote.status, "not_run")
            self.assertEqual(quote.detail["reason"], "quote_source_unavailable")
            self.assertTrue(any("quote_source_unavailable" in line for line in res.not_proven))

    def test_linked_and_oversize_and_mismatched_sources_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            target = root / "paper.txt"
            target.write_text("hello", encoding="utf-8")
            (root / "link.txt").symlink_to(target)
            (root / "big.txt").write_text("x" * (astra_spec.CLAIMS_SOURCE_LIMIT + 1), encoding="utf-8")
            cases = [
                ("link.txt", "link.txt", hashlib.sha256(b"hello").hexdigest(), "source_linked"),
                ("big.txt", "big.txt", hashlib.sha256(b"x").hexdigest(), "source_over_limit"),
                ("paper.txt", "paper.txt", hashlib.sha256(b"different").hexdigest(), "source_hash_mismatch"),
            ]
            for label, file_name, pin, reason in cases:
                cfg_path = root / "crosscheck.toml"
                cfg_path.write_text((DEMO / "crosscheck.toml").read_text(encoding="utf-8") + f'''
[claims]
sources = [{{ id = "s", file = "{file_name}", sha256 = "{pin}" }}]
[[findings]]
id = "f1"
claim = "finding"
evidence = [{{ id = "e1", artifact = "gold:q01_explosion", source = "s", quote = {{ exact = "hello" }} }}]
''', encoding="utf-8")
                res = self._run(cfg_path, Path(tmp) / label.replace(".", "_"))
                quote = next(c for c in res.checks if c.id == "claims:quote")
                self.assertEqual(quote.status, "not_run")
                self.assertEqual(quote.detail["reason"], reason)

    def test_artifact_match_drift_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            _append(root / "crosscheck.toml", '''
[[findings]]
id = "f1"
claim = "gold artifact binding"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
''')
            cfg_path = root / "crosscheck.toml"
            out = Path(tmp) / "out"
            lock = Path(tmp) / "claims.lock"
            args = _Args()
            args.write_lock = str(lock)
            res = self._run(cfg_path, out, args)
            art = next(c for c in res.checks if c.id == "claims:artifact")
            self.assertEqual(art.status, "not_run")
            self.assertEqual(art.detail["reason"], "claims_lock_unavailable")
            self.assertTrue(lock.is_file())
            # Now compare against the pinned lock: match
            args2 = _Args()
            args2.lock = str(lock)
            self.assertTrue((DEMO / "gold" / "q01_explosion.sql").is_file())
            res2 = self._run(cfg_path, out, args2)
            self.assertEqual(next(c for c in res2.checks if c.id == "claims:artifact").status, "pass")
            # Drift: mutate the gold SQL file -> artifact digest differs
            (root / "gold" / "q01_explosion.sql").write_text("SELECT 1; -- changed\n", encoding="utf-8")
            res3 = self._run(cfg_path, out, args2)
            art3 = next(c for c in res3.checks if c.id == "claims:artifact")
            self.assertEqual(art3.status, "fail")
            self.assertEqual(art3.detail["drifted"], 1)
            # parse-time shape rejections
            for bad in (
                '[[findings]]\nid="x"\nclaim="c"\nevidence=[{id="e", doi="https://doi.org/10.1/x"}]\n',
                '[[findings]]\nid="x"\nclaim="c"\nevidence=[{id="e", doi="10.1000/x", url="https://example.org/x"}]\n',
                '[[findings]]\nid="x"\nclaim="c"\nevidence=[{id="e", url="http://example.org/x"}]\n',
                '[[findings]]\nid="x"\nclaim="c"\nevidence=[{id="e", artifact="gold:q01_explosion", quote={exact=""}}]\n',
                '[[findings]]\nid="x"\nclaim="c"\nevidence=[{id="e", artifact="gold:q01_explosion", quote={prefix="p"}}]\n',
            ):
                with tempfile.TemporaryDirectory() as t2:
                    r2 = _copy_demo(t2)
                    (r2 / "crosscheck.toml").write_text(
                        (DEMO / "crosscheck.toml").read_text(encoding="utf-8") + bad, encoding="utf-8")
                    with self.assertRaises(StageError) as ctx:
                        config.load(r2 / "crosscheck.toml")
                    self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)

    def test_claims_lock_is_deterministic_and_digest_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            _append(root / "crosscheck.toml", '''
[[findings]]
id = "f1"
claim = "gold artifact binding"
evidence = [{ id = "e1", artifact = "gold:q01_explosion" }]
''')
            cfg = config.load(root / "crosscheck.toml")
            a = astra_spec.claims_lock_document(cfg, None, {})
            b = astra_spec.claims_lock_document(cfg, None, {})
            self.assertEqual(a, b)
            lock = contracts.build_lock(cfg)
            self.assertIn("astra.claims", lock["declarations"])


class UniversesV0610Test(unittest.TestCase):
    BASE_TABLES = '''
[decisions.agg]
[decisions.agg.options.sum]
[decisions.agg.options.max]
excluded = "max loses additivity"
[decisions.case]
[decisions.case.options.upper]
[decisions.case.options.lower]

[decisions.agg.options.sum.overrides]
"measures.on_hand.agg" = "sum"
[decisions.agg.options.max.overrides]
"measures.on_hand.agg" = "max"
'''

    def _universe_cfg(self, tmp, extra: str) -> tuple[Path, config.Config]:
        root = _copy_demo(tmp)
        _append(root / "crosscheck.toml", self.BASE_TABLES + extra)
        return root / "crosscheck.toml", config.load(root / "crosscheck.toml")

    def test_inheritance_delta_and_effective_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, cfg = self._universe_cfg(tmp, '''
[universes.base]
decisions = { agg = "sum", case = "upper" }
[universes.alt]
derived_from = "base"
decisions = { case = "lower" }
''')
            base = astra_spec.universe_info(cfg, "base")
            alt = astra_spec.universe_info(cfg, "alt")
            self.assertEqual(alt["derived_from"], "base")
            self.assertNotEqual(base["selection_sha256"], alt["selection_sha256"])
            self.assertEqual(astra_spec.resolve_decision_selection(cfg.decisions, cfg.universes, "alt"),
                             {"agg": "sum", "case": "lower"})
            effective, info = config.with_universe(cfg, "alt")
            self.assertEqual(effective.measures["on_hand"].agg, "sum")
            self.assertEqual(info["delta_sha256"], alt["delta_sha256"])

    def test_rejections_cycle_unknown_excluded_missing_and_bad_override(self):
        cases = [
            '[universes.a]\nderived_from = "b"\ndecisions = { agg = "sum", case = "upper" }\n'
            '[universes.b]\nderived_from = "a"\ndecisions = {}\n',
            '[universes.a]\nderived_from = "missing"\ndecisions = { agg = "sum", case = "upper" }\n',
            '[universes.a]\ndecisions = { agg = "max", case = "upper" }\n',
            '[universes.a]\ndecisions = { agg = "sum" }\n',
        ]
        for extra in cases:
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(StageError) as ctx:
                    self._universe_cfg(tmp, extra)
                self.assertEqual(ctx.exception.exit_code, EXIT_CONFIG)
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_demo(tmp)
            _append(root / "crosscheck.toml", '''
[decisions.bad]
[decisions.bad.options.a]
[decisions.bad.options.a.overrides]
"source.schemas" = "other"
[universes.base]
decisions = { bad = "a" }
''')
            with self.assertRaises(StageError) as ctx:
                config.load(root / "crosscheck.toml")
            self.assertIn("override", str(ctx.exception))

    def test_universes_stale_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, cfg = self._universe_cfg(tmp, '''
[universes.base]
decisions = { agg = "sum", case = "upper" }
[universes.alt]
derived_from = "base"
decisions = { case = "lower" }
''')
            out_root = Path(tmp) / "universes"
            for uid in ("base", "alt"):
                stage = out_root / uid / "verify"
                stage.mkdir(parents=True)
                info = astra_spec.universe_info(cfg, uid)
                doc = {"schema_version": 1, "stage": "verify", "status": "pass",
                       "checks": [{"id": "v1:q01_explosion", "status": "pass", "detail": {}, "config_ref": ""}],
                       "inputs": {"config_sha256": "x", "universe": info}}
                (stage / "result.json").write_text(json.dumps(doc), encoding="utf-8")

            UArgs = type("UArgs", (), {"out_root": str(out_root)})
            res = astra_spec.run_universes(cfg, UArgs(), Path(tmp) / "out")
            stale = next(c for c in res.checks if c.id == "universes:stale")
            self.assertEqual(stale.status, "pass")
            self.assertEqual(stale.detail["current_universes"], ["alt", "base"])
            self.assertEqual(stale.detail["stale_universes"], [])

            # Change a decision of the baseline: both recorded universes no longer match -> stale
            changed = cfg_path.read_text(encoding="utf-8").replace(
                'decisions = { agg = "sum", case = "upper" }', 'decisions = { agg = "sum", case = "lower" }')
            cfg_path.write_text(changed, encoding="utf-8")
            cfg2 = config.load(cfg_path)
            res2 = astra_spec.run_universes(cfg2, UArgs(), Path(tmp) / "out")
            stale2 = next(c for c in res2.checks if c.id == "universes:stale")
            self.assertIn("alt", stale2.detail["stale_universes"])
            self.assertEqual(stale2.detail["reason"], "universe_base_changed")
            self.assertTrue(any("NOT_RUN:stale" in line for line in res2.not_proven))

    def test_universes_stage_requires_out_root_and_reports_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, cfg = self._universe_cfg(tmp, '''
[universes.base]
decisions = { agg = "sum", case = "upper" }
''')
            UArgs = type("UArgs", (), {"out_root": str(Path(tmp) / "does-not-exist")})
            res = astra_spec.run_universes(cfg, UArgs(), Path(tmp) / "out")
            stale = next(c for c in res.checks if c.id == "universes:stale")
            self.assertEqual(stale.status, "not_run")
            self.assertEqual(stale.detail["reason"], "out_root_missing")

    def test_cli_accepts_universe_option(self):
        parser = sxc.parser()
        args = parser.parse_args(["verify", "--config", "x.toml", "--universe", "alt"])
        self.assertEqual(args.universe, "alt")
        args2 = parser.parse_args(["verify", "--config", "x.toml"])
        self.assertIsNone(args2.universe)
        for stage in ("decisions", "claims", "universes", "census", "impact", "error-report", "guardrail",
                      "constant-sensitivity"):
            self.assertIn(stage, sxc.STAGES)


if __name__ == "__main__":
    unittest.main()
