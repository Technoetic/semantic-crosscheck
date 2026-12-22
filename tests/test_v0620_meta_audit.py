"""v0.62.0 tests: openai-bsd Meta-Audit (report-audit T1-T4) and the 19-fold mutation harness.

Pure Python, zero database/network/tool, never skipped.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

import pgfixture  # noqa: F401
import sxc
from semantic_crosscheck import config, report, report_audit
from semantic_crosscheck.result import EXIT_CONFIG

ROOT = pgfixture.ROOT


def _tool():
    path = ROOT / "tools" / "report_mutation_check.py"
    spec = importlib.util.spec_from_file_location("report_mutation_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MetaAuditTest(unittest.TestCase):
    def test_baseline_audit_passes_all_four_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, out = report_audit.build_baseline(Path(tmp))
            cfg = config.load(cfg_path)
            res = report_audit.audit(cfg, out)
            self.assertEqual(res.status, "pass")
            self.assertEqual([c.id for c in res.checks],
                             ["meta_audit:T1_names", "meta_audit:T2_dependencies",
                              "meta_audit:T3_source", "meta_audit:T4_numbers"])
            for check in res.checks:
                self.assertEqual(check.detail["finding_total"], 0)
            self.assertEqual(res.inputs["report_audit"]["view_sha256"]["report.md"],
                             __import__("hashlib").sha256((out / "report.md").read_bytes()).hexdigest())

    def test_cli_report_audit_writes_result_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, out = report_audit.build_baseline(Path(tmp))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sxc.main(["report-audit", "--config", str(cfg_path), "--out", str(out), "--quiet"])
            self.assertEqual(code, 0)
            doc = json.loads((out / "report_audit" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["status"], "pass")
            self.assertEqual(len(doc["checks"]), 4)
            self.assertNotIn(str(tmp), json.dumps(doc))
            # tamper one number: exit 1 and cone finding
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            summary["stages"]["build"]["counts"]["pass"] += 1
            (out / "report.json").write_text(json.dumps(summary), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sxc.main(["report-audit", "--config", str(cfg_path), "--out", str(out), "--quiet"])
            self.assertEqual(code, 1)
            doc = json.loads((out / "report_audit" / "result.json").read_text(encoding="utf-8"))
            t4 = next(c for c in doc["checks"] if c["id"] == "meta_audit:T4_numbers")
            self.assertEqual(t4["status"], "fail")
            self.assertEqual(t4["detail"]["finding_counts"].get("cone"), 1)

    def test_symlink_duplicate_key_and_nonfinite_view_are_refused_without_path_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, out = report_audit.build_baseline(Path(tmp))
            report_path = out / "report.json"
            original = report_path.read_text(encoding="utf-8")
            target = Path(tmp) / "real.json"
            target.write_text(original, encoding="utf-8")
            report_path.unlink()
            report_path.symlink_to(target)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sxc.main(["report-audit", "--config", str(cfg_path), "--out", str(out), "--quiet"])
            self.assertEqual(code, EXIT_CONFIG)
            doc = json.loads((out / "report_audit" / "result.json").read_text(encoding="utf-8"))
            self.assertNotIn(str(tmp), json.dumps(doc))
            report_path.unlink()
            report_path.write_text('{"status": "pass", "status": "fail"}', encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sxc.main(["report-audit", "--config", str(cfg_path), "--out", str(out), "--quiet"])
            self.assertEqual(code, EXIT_CONFIG)
            report_path.write_text(original.replace('"status": "fail"', '"status": NaN', 1), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sxc.main(["report-audit", "--config", str(cfg_path), "--out", str(out), "--quiet"])
            self.assertEqual(code, EXIT_CONFIG)

    def test_default_report_outputs_unchanged_and_no_audit_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path, out = report_audit.build_baseline(Path(tmp))
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertNotIn("meta_audit", md)
            summary = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertNotIn("report_audit", summary)
            self.assertNotIn("pair_check", summary)
            self.assertNotIn("challenge_check", summary)

    def test_mutation_harness_detects_all_nineteen_with_minimality(self):
        code, lines = _tool().run()
        self.assertEqual(code, 0, "\n".join(lines))
        self.assertEqual(lines[0], "BASELINE pass: 4 of 4 meta_audit checks pass")
        self.assertEqual(lines[-1], "19 of 19 mutations detected")
        detected = [line for line in lines if line.startswith("DETECTED ")]
        self.assertEqual(len(detected), 19)
        self.assertFalse([line for line in lines if line.startswith(("MISSED", "MINIMALITY-FAIL"))])

    def test_cli_mutation_tool_summary_line(self):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            code = _tool().main(["--quiet"])
        self.assertEqual(code, 0)
        self.assertEqual(buf.getvalue().strip(), "19 of 19 mutations detected")


if __name__ == "__main__":
    unittest.main()
