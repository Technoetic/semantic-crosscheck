"""v0.64.0 tests: oracle execution ledger (retry chains, gate verdicts, engine failure kept
distinct from findings/refusal) and diagnostic stage maturity labels.

Pure Python, zero database/network/external tools, never skipped.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import oracle_ledger, stage_maturity


def _run(oracle="semops", attempts=None):
    return {"oracle": oracle, "pinned_version": "0.35.0", "command": ["shacl", "validate"],
            "attempts": attempts if attempts is not None else [{"status": "accepted", "duration_ms": 10, "gate": "pass"}]}


class LedgerValidationTest(unittest.TestCase):
    def test_retry_chain_recovers_and_counts(self):
        records = oracle_ledger.validate_ledger({"schema": 1, "runs": [_run(attempts=[
            {"status": "engine_failure", "duration_ms": 5, "exit_code": 1, "reason": "timeout"},
            {"status": "accepted", "duration_ms": 7, "exit_code": 0, "gate": "pass"}])]})
        self.assertEqual(records[0]["final_status"], "accepted")
        self.assertEqual(records[0]["retries"], 1)
        self.assertEqual(records[0]["total_duration_ms"], 12)

    def test_gate_failure_demotes_accepted_to_findings(self):
        records = oracle_ledger.validate_ledger({"schema": 1, "runs": [_run(attempts=[
            {"status": "accepted", "duration_ms": 5, "gate": "fail"}])]})
        self.assertEqual(records[0]["final_status"], "findings")

    def test_engine_failure_is_its_own_status(self):
        records = oracle_ledger.validate_ledger({"schema": 1, "runs": [
            _run("a", [{"status": "engine_failure", "duration_ms": 1}]),
            _run("b", [{"status": "findings", "duration_ms": 1}]),
            _run("c", [{"status": "refused", "duration_ms": 0}]),
            _run("d", [{"status": "not_run", "duration_ms": 0}])]})
        summary = oracle_ledger.summarize(records)
        self.assertEqual(summary["counts"], {"accepted": 0, "findings": 1, "refused": 1,
                                             "not_run": 1, "engine_failure": 1})
        self.assertEqual(summary["engine_failure_oracles"], ["a"])

    def test_strict_shape_rejections(self):
        bad = [
            {"schema": 2, "runs": []},
            {"schema": 1, "runs": [], "extra": 1},
            {"schema": 1, "runs": [{**_run(), "final_status": "accepted"}]},
            {"schema": 1, "runs": [_run(attempts=[{"status": "ok", "duration_ms": 1}])]},
            {"schema": 1, "runs": [_run(attempts=[{"status": "accepted", "duration_ms": -1}])]},
            {"schema": 1, "runs": [_run(attempts=[{"status": "accepted", "duration_ms": True}])]},
            {"schema": 1, "runs": [_run(attempts=[])]},
            {"schema": 1, "runs": [{**_run(), "command": []}]},
            {"schema": 1, "runs": [{**_run(), "pinned_version": ""}]},
        ]
        for document in bad:
            with self.subTest(document=str(document)[:60]):
                with self.assertRaises(oracle_ledger.LedgerError):
                    oracle_ledger.validate_ledger(document)

    def test_non_finite_and_control_characters_rejected(self):
        for document in (
                {"schema": 1, "runs": [_run(attempts=[{"status": "accepted",
                                                       "duration_ms": float("nan")}])]},
                {"schema": 1, "runs": [_run(attempts=[{"status": "accepted",
                                                       "duration_ms": float("inf")}])]},
                {"schema": 1, "runs": [{**_run(), "oracle": "evil\nname"}]}):
            with self.assertRaises(oracle_ledger.LedgerError):
                oracle_ledger.validate_ledger(document)

    def test_timed_attempt_records_engine_failure_without_message(self):
        def boom():
            raise RuntimeError("secret row value")
        value, record = oracle_ledger.timed_attempt(boom)
        self.assertIsNone(value)
        self.assertEqual(record["status"], "engine_failure")
        self.assertEqual(record["reason"], "RuntimeError")
        value, record = oracle_ledger.timed_attempt(lambda: 42, gate="pass")
        self.assertEqual(value, 42)
        self.assertEqual(record["status"], "accepted")


class LedgerStageTest(unittest.TestCase):
    def _stage(self, document):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.json"
            ledger.write_text(json.dumps(document), encoding="utf-8")
            args = SimpleNamespace(ledger=str(ledger))
            return oracle_ledger.run(None, args, Path(tmp))

    def test_all_accepted_passes(self):
        res = self._stage({"schema": 1, "runs": [_run()]})
        self.assertEqual(res.status, "pass")
        self.assertEqual(res.exit_code(), 0)

    def test_engine_failure_fails_separately_from_verdict(self):
        res = self._stage({"schema": 1, "runs": [
            _run(attempts=[{"status": "engine_failure", "duration_ms": 1}])]})
        by_id = {c.id: c.status for c in res.checks}
        self.assertEqual(by_id["oracle_ledger:engine_failures"], "fail")
        self.assertEqual(by_id["oracle_ledger:verdict"], "not_run")
        self.assertEqual(res.exit_code(), 1)

    def test_invalid_ledger_fails_schema_check(self):
        res = self._stage({"schema": 1, "runs": [{"oracle": "x"}]})
        self.assertEqual(res.checks[0].id, "oracle_ledger:schema")
        self.assertEqual(res.checks[0].status, "fail")

    def test_cli_stage_is_registered_and_standalone(self):
        self.assertIn("oracle-ledger", sxc.STAGES)
        self.assertIn("oracle-ledger", sxc.DIAGNOSTIC_STAGES)
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.json"
            ledger.write_text(json.dumps({"schema": 1, "runs": [_run()]}), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = sxc.main(["oracle-ledger", "--ledger", str(ledger), "--out", tmp])
            self.assertEqual(code, 0)
            result = json.loads((Path(tmp) / "oracle_ledger" / "result.json").read_text())
            self.assertEqual(result["status"], "pass")


class MaturityRegistryTest(unittest.TestCase):
    def test_every_stage_is_labeled_exactly_once(self):
        self.assertEqual(stage_maturity.validate_registry(sxc.STAGES), [])
        grouped = stage_maturity.summarize()
        self.assertEqual(sum(len(v) for v in grouped.values()), len(sxc.STAGES))
        self.assertIn("verify", grouped["stable"])
        self.assertIn("oracle-ledger", grouped["experimental"])

    def test_unlabeled_stage_is_a_problem(self):
        problems = stage_maturity.validate_registry({**sxc.STAGES, "new-stage": "x"})
        self.assertEqual(problems, ["unlabeled stage: new-stage"])

    def test_definitions_cover_levels(self):
        self.assertEqual(set(stage_maturity.DEFINITIONS), set(stage_maturity.LEVELS))


if __name__ == "__main__":
    unittest.main()
