"""Tests for v0.38.0 shirudo-inspired hardening:

1. Crash-safe append-only log tail recovery & rollback in result.py (wired into cube_run.py server.log)
2. Reverse doc-vs-code CLI parity & bidirectional SECURITY.md parity in tools/check_doc_parity.py
3. Fail-closed adversarial security audit report validator (semantic-crosscheck/security-audit-report/v1)
"""
from __future__ import annotations

import errno
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import pgfixture

ROOT = pgfixture.ROOT
TOOLS_DIR = str(ROOT / "tools")
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import check_doc_parity as doc_parity  # noqa: E402
from semantic_crosscheck import cube_run, result  # noqa: E402


def _valid_audit_report() -> dict:
    return {
        "schema": doc_parity.AUDIT_REPORT_SCHEMA,
        "verdict": "PASS",
        "claims_checked": {"forward_checked": True, "reverse_checked": True},
        "coverage": {
            "read_clean": [
                "skills/semantic-crosscheck/scripts/semantic_crosscheck/result.py",
                "skills/semantic-crosscheck/scripts/semantic_crosscheck/cube_run.py",
                "tools/check_doc_parity.py",
            ],
            "not_read": ["demo/crosscheck.toml"],
            "out_of_scope": ["upstream-postgres-server"],
        },
        "findings": [
            {
                "severity": "major",
                "status": "fixed",
                "adversary_and_input": "Crash-truncated partial line left in server.log before restart",
                "guard": "result.last_line_end and result.trim_partial_trailing_line",
                "trust_boundary": "append-only log crash consistency",
                "broken_goal": "Complete newline-framed log records across restarts",
                "observed_result": "Partial tail truncated cleanly before next append",
                "refutation_attempted": True,
                "refutation_summary": "Verified raw bytes before and after simulated mid-line write failure.",
                "variant_hunt_paths": [
                    "skills/semantic-crosscheck/scripts/semantic_crosscheck/result.py",
                    "skills/semantic-crosscheck/scripts/semantic_crosscheck/cube_run.py",
                ],
            }
        ],
    }


class AppendLogDurabilityTest(unittest.TestCase):
    def test_append_line_durable_recovers_partial_tail_across_chunk_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "server.log"
            r1 = result.append_line_durable(log, "SXC_READY 4000")
            self.assertTrue(r1["created"])
            self.assertEqual(r1["truncated_bytes"], 0)

            torn = b"SXC_CUBE_ERROR " + b"x" * 9000
            with open(log, "ab") as fh:
                fh.write(torn)

            r2 = result.append_line_durable(log, "SXC_CONSOLE ok")
            self.assertTrue(r2["had_partial_tail"])
            self.assertEqual(r2["truncated_bytes"], len(torn))
            self.assertEqual(log.read_bytes(), b"SXC_READY 4000\nSXC_CONSOLE ok\n")

    def test_trim_partial_trailing_line_handles_first_line_without_newline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "server.log"
            self.assertEqual(result.trim_partial_trailing_line(log), 0)
            self.assertFalse(log.exists())

            self.assertEqual(result.trim_partial_trailing_line(log, create=True), 0)
            self.assertTrue(log.is_file())

            log.write_bytes(b"TORN_FIRST_LINE")
            trimmed = result.trim_partial_trailing_line(log)
            self.assertEqual(trimmed, len(b"TORN_FIRST_LINE"))
            self.assertEqual(log.read_bytes(), b"")

    def test_write_and_fsync_errors_roll_back_via_ftruncate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "rollback.log"
            base = b"SXC_READY 4000\n"
            log.write_bytes(base)

            real_write = os.write

            def _partial_then_fail(fd: int, data) -> int:
                raw = bytes(data)
                real_write(fd, raw[:4])
                raise OSError(errno.EIO, "simulated disk fault")

            with mock.patch("semantic_crosscheck.result.os.write", side_effect=_partial_then_fail):
                with self.assertRaises(OSError):
                    result.append_line_durable(log, "SXC_ERROR partial")
            self.assertEqual(log.read_bytes(), base)

            real_fsync = os.fsync
            calls = {"n": 0}

            def _fail_first_fsync(fd: int) -> None:
                calls["n"] += 1
                if calls["n"] == 1:
                    raise OSError(errno.EIO, "simulated fsync fault")
                real_fsync(fd)

            with mock.patch("semantic_crosscheck.result.os.fsync", side_effect=_fail_first_fsync):
                with self.assertRaises(OSError):
                    result.append_line_durable(log, "SXC_ERROR fsync")
            self.assertEqual(log.read_bytes(), base)

    def test_rejects_control_bytes_oversized_hardlink_and_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "strict.log"
            for bad in ("a\nb", "a\rb", "a\x00b", ""):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        result.append_line_durable(log, bad)
            with self.assertRaises(ValueError):
                result.append_line_durable(log, "x" * 65, max_line_bytes=64)
            self.assertFalse(log.exists())

            real = Path(tmp) / "real.log"
            real.write_bytes(b"ok\n")
            hard = Path(tmp) / "hard.log"
            try:
                os.link(real, hard)
            except OSError:
                hard = None
            if hard is not None:
                with self.assertRaises(ValueError):
                    result.append_line_durable(hard, "denied")
                hard.unlink()

            sym = Path(tmp) / "sym.log"
            try:
                os.symlink(real, sym)
            except OSError:
                sym = None
            if sym is not None:
                with self.assertRaises(ValueError):
                    result.append_line_durable(sym, "denied")


class DocSecurityParityAndAuditReportTest(unittest.TestCase):
    def test_live_repo_passes_doc_and_security_parity_gate(self) -> None:
        report = doc_parity.run_parity_gate(ROOT)
        self.assertEqual(report["status"], "pass", json.dumps(report, indent=2))
        self.assertTrue(report["fenced_cli_parity"]["ok"])
        self.assertGreaterEqual(report["fenced_cli_parity"]["invocations_checked"], 40)
        self.assertTrue(report["security_claims_parity"]["ok"])
        self.assertGreaterEqual(report["security_claims_parity"]["checked_paths"], 8)

    def test_detects_phantom_sxc_flag_in_fenced_doc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp)
            # Reuse the real parser via repo's skills path; populate minimal README with phantom stage & top-level flags
            (fake / "README.md").write_text(
                "```bash\n"
                "python skills/semantic-crosscheck/scripts/sxc.py doctor --phantom-flag\n"
                "python skills/semantic-crosscheck/scripts/sxc.py --phantom-top\n"
                "```\n",
                encoding="utf-8",
            )
            with mock.patch.object(doc_parity, "_load_stage_options", return_value=doc_parity._load_stage_options(ROOT)):
                res = doc_parity.check_fenced_cli_flags(fake)
            self.assertFalse(res["ok"])
            self.assertEqual(len(res["phantom_doc_flags"]), 2)
            self.assertEqual(
                {entry["flag"] for entry in res["phantom_doc_flags"]},
                {"--phantom-flag", "--phantom-top"},
            )

    def test_validate_audit_report_enforces_five_elements_refutation_variants_and_coverage(self) -> None:
        good = _valid_audit_report()
        self.assertTrue(doc_parity.validate_audit_report(good)["ok"])

        bad_guard = json.loads(json.dumps(good))
        bad_guard["findings"][0]["guard"] = ""
        self.assertIn("finding_0_missing_guard", doc_parity.validate_audit_report(bad_guard)["errors"])

        bad_refute = json.loads(json.dumps(good))
        bad_refute["findings"][0]["refutation_attempted"] = False
        self.assertIn("finding_0_missing_self_refutation", doc_parity.validate_audit_report(bad_refute)["errors"])

        bad_variants = json.loads(json.dumps(good))
        bad_variants["findings"][0]["variant_hunt_paths"] = []
        self.assertIn("finding_0_missing_variant_hunt_paths", doc_parity.validate_audit_report(bad_variants)["errors"])

        for sneaky in (
            "./tools\\check_doc_parity.py",
            "tools//check_doc_parity.py",
            "tools/./check_doc_parity.py",
            "docs/../tools/check_doc_parity.py",
        ):
            with self.subTest(sneaky=sneaky):
                bad_cov = json.loads(json.dumps(good))
                bad_cov["coverage"]["not_read"].append(sneaky)
                self.assertIn("overlapping_coverage:read_clean&not_read", doc_parity.validate_audit_report(bad_cov)["errors"])

        bad_open = json.loads(json.dumps(good))
        bad_open["findings"][0]["status"] = "open"
        self.assertIn("pass_with_open_blocking_or_major_finding", doc_parity.validate_audit_report(bad_open)["errors"])

    def test_cli_with_audit_report_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "audit.json"
            p.write_text(json.dumps(_valid_audit_report()), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = doc_parity.main(["--repo", str(ROOT), "--audit-report", str(p), "--json"])
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertEqual(json.loads(buf.getvalue())["status"], "pass")

            # Structurally valid report with verdict="FAIL" must still fail the gate (exit 1)
            fail_p = Path(tmp) / "audit-fail.json"
            fail_report = _valid_audit_report()
            fail_report["verdict"] = "FAIL"
            fail_report["findings"][0]["status"] = "open"
            fail_p.write_text(json.dumps(fail_report), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = doc_parity.main(["--repo", str(ROOT), "--audit-report", str(fail_p), "--json"])
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(buf.getvalue())["status"], "fail")

            # Duplicate JSON keys (e.g., verdict:"FAIL" then verdict:"PASS") must fail closed
            dup_p = Path(tmp) / "audit-dup.json"
            raw_pass = json.dumps(_valid_audit_report())
            dup_raw = raw_pass.replace('"verdict": "PASS"', '"verdict": "FAIL", "verdict": "PASS"', 1)
            dup_p.write_text(dup_raw, encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = doc_parity.main(["--repo", str(ROOT), "--audit-report", str(dup_p), "--json"])
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(buf.getvalue())["status"], "fail")

    def test_reset_append_log_and_cube_serve_refuse_unsafe_targets_and_truncate_utf8(self) -> None:
        # Exercise the multi-byte UTF-8 boundary truncation slow path explicitly
        oversized = "가" * 100  # 300 UTF-8 bytes > 100-byte limit
        trimmed = cube_run._truncate_utf8_bytes(oversized, limit=100)
        self.assertLess(len(trimmed), len(oversized))
        self.assertEqual(len(trimmed.encode("utf-8")), 99)  # 33 complete 3-byte chars, never split mid-char
        self.assertTrue(oversized.startswith(trimmed))

        with tempfile.TemporaryDirectory() as tmp:
            # reset_append_log refuses hardlinked victim without truncating victim bytes
            victim = Path(tmp) / "victim.log"
            victim.write_bytes(b"PRECIOUS_DATA\n")
            run_dir = Path(tmp) / "run"
            (run_dir / "model").mkdir(parents=True)
            unsafe_log = run_dir / "server.log"
            try:
                os.link(victim, unsafe_log)
            except OSError:
                unsafe_log = None
            if unsafe_log is not None:
                with self.assertRaises(ValueError):
                    result.reset_append_log(unsafe_log)
                self.assertEqual(victim.read_bytes(), b"PRECIOUS_DATA\n")

                fake_cfg = mock.MagicMock()
                fake_cfg.cube.version = "1.8.41"
                with (
                    mock.patch.object(cube_run, "install_state", return_value="ok"),
                    mock.patch.object(cube_run.procutil, "which", return_value="node"),
                    mock.patch.object(cube_run.subprocess, "Popen") as popen_mock,
                ):
                    with self.assertRaises(ValueError):
                        with cube_run.serve(fake_cfg, run_dir, log_path=unsafe_log):
                            pass
                    popen_mock.assert_not_called()
                self.assertEqual(victim.read_bytes(), b"PRECIOUS_DATA\n")

            # Depth >= 2 ancestor junction / symlink traversal must fail closed
            outside = Path(tmp) / "outside"
            (outside / "sub").mkdir(parents=True)
            outside_log = outside / "sub" / "server.log"
            outside_log.write_bytes(b"KEEP_ME\n")
            link_dir = Path(tmp) / "link_dir"
            link_created = False
            if os.name == "nt":
                import subprocess
                proc = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link_dir), str(outside)],
                    capture_output=True,
                    check=False,
                )
                link_created = proc.returncode == 0
            else:
                try:
                    os.symlink(outside, link_dir)
                    link_created = True
                except OSError:
                    link_created = False
            if link_created:
                nested = link_dir / "sub" / "server.log"
                with self.assertRaises(ValueError):
                    result.reset_append_log(nested)
                with self.assertRaises(ValueError):
                    result.append_line_durable(nested, "denied")
                self.assertEqual(outside_log.read_bytes(), b"KEEP_ME\n")
                if os.name == "nt":
                    os.rmdir(link_dir)
                else:
                    link_dir.unlink()


if __name__ == "__main__":
    unittest.main()
