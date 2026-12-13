"""Unit tests for v0.52.0 trust gates, contract locks, SQL anti-cheat, seam checks, TCB disclosure and EET."""

from __future__ import annotations

import hashlib
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch

import pgfixture
import sxc
from semantic_crosscheck import (
    config,
    contracts,
    cube_run,
    eet,
    report,
    seam_assembly,
    self_audit,
    sql_anti_cheat,
    tlp,
    tlp_reduction,
)
from semantic_crosscheck.result import Result, inputs_fingerprint

ROOT = pgfixture.ROOT
SXC = ROOT / "skills" / "semantic-crosscheck" / "scripts" / "sxc.py"

BASE_TOML = """version = 1
[source]
schemas = ["sxc_demo"]
[entities.part]
table = "sxc_demo.part"
key = ["part_id"]
[entities.edge]
table = "sxc_demo.edge"
key = ["parent_id", "child_id"]
[hierarchies.bom]
edge = "edge"
node = "part"
parent = "parent_id"
child = "child_id"
quantity = "qty"
[[shapes]]
id = "qty_pos"
target = "edge"
sql_violation = "t.qty <= 0"
[ontology]
hierarchy = "bom"
class_column = "part_class"
classes = { raw = "RawPart", asm = "Assembly" }
no_children = ["raw"]
[[ontology.defined]]
name = "parent_part"
kind = "has_child"
[[gold]]
id = "g1"
sql = "gold.sql"
key = ["qty"]
cube_query = { measures = ["bom_closure.qty"] }
map = { qty = "bom_closure.qty" }
"""


def _write_stage(
    out: Path,
    stage: str,
    checks: list[tuple[str, str, dict]],
    *,
    started: str,
    finished: str,
    inputs: dict,
) -> None:
    res = Result(stage, started_at=started, finished_at=finished, inputs=dict(inputs))
    for cid, st, detail in checks:
        res.add(cid, st, "", **detail)
    stage_dir = out / stage
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "result.json").write_text(
        json.dumps(res.to_dict(), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )


class ContractLockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sxc_contracts_")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "gold.sql").write_text(
            "-- initial comment\nSELECT 1 AS qty\n",
            encoding="utf-8",
            newline="\n",
        )
        self.cfg_path = self.root / "crosscheck.toml"
        self.cfg_path.write_text(BASE_TOML, encoding="utf-8", newline="\n")
        self.cfg = config.load(self.cfg_path)
        self.lock_path = self.root / "contracts.lock.json"
        self.out = self.root / "out"

    def test_snapshot_ignores_comments_and_whitespace_but_catches_statement_drift(self):
        lock_doc = contracts.build_lock(self.cfg)
        contracts.write_lock(self.lock_path, lock_doc)
        raw_lock = self.lock_path.read_text(encoding="utf-8")
        # Never store raw SQL or local paths in the lock file.
        self.assertNotIn("SELECT 1", raw_lock)
        self.assertNotIn(str(self.root), raw_lock)

        # Comment-only and whitespace edits must still match.
        (self.root / "gold.sql").write_text(
            "/* block /* nested */ comment */\n   SELECT   1\nAS   qty -- trailing\n",
            encoding="utf-8",
            newline="\n",
        )
        res_ws = contracts.verify_lock(config.load(self.cfg_path), self.lock_path)
        self.assertTrue(res_ws["passed"])
        self.assertTrue(res_ws["integrity_ok"])

        # Real 1-token semantic weakening must fail closed.
        (self.root / "gold.sql").write_text("SELECT 2 AS qty\n", encoding="utf-8", newline="\n")
        res_drift = contracts.verify_lock(config.load(self.cfg_path), self.lock_path)
        self.assertTrue(res_drift["integrity_ok"])
        self.assertFalse(res_drift["passed"])
        self.assertEqual(res_drift["drifted"], ["gold:g1"])

    def test_tampered_lock_self_digest_or_duplicate_json_key_rejected(self):
        contracts.write_lock(self.lock_path, contracts.build_lock(self.cfg))
        doc = json.loads(self.lock_path.read_text(encoding="utf-8"))
        doc["declarations"]["entity:part"] = "0" * 64
        self.lock_path.write_text(json.dumps(doc), encoding="utf-8")
        res = contracts.verify_lock(self.cfg, self.lock_path)
        self.assertFalse(res["integrity_ok"])
        self.assertFalse(res["passed"])

        self.lock_path.write_text('{"format":"a","format":"b"}', encoding="utf-8")
        res_dup = contracts.verify_lock(self.cfg, self.lock_path)
        self.assertFalse(res_dup["integrity_ok"])

    def test_controlled_move_allows_identical_sql_and_refuses_changed_sql(self):
        contracts.write_lock(self.lock_path, contracts.build_lock(self.cfg))
        (self.root / "queries").mkdir()
        (self.root / "queries" / "g1_moved.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8", newline="\n")
        moved_toml = BASE_TOML.replace('sql = "gold.sql"', 'sql = "queries/g1_moved.sql"')
        self.cfg_path.write_text(moved_toml, encoding="utf-8", newline="\n")
        cfg_moved = config.load(self.cfg_path)

        # Before --move, verify_lock flags unapproved relocation.
        before = contracts.verify_lock(cfg_moved, self.lock_path)
        self.assertFalse(before["passed"])
        self.assertEqual(before["relocated_unapproved"], ["g1"])

        # Controlled move succeeds because normalized SQL digest matches.
        moved_info = contracts.move_gold_in_lock(cfg_moved, self.lock_path, "g1", "queries/g1_moved.sql")
        self.assertNotEqual(moved_info["previous_lock_sha256"], moved_info["new_lock_sha256"])
        self.assertTrue(contracts.verify_lock(cfg_moved, self.lock_path)["passed"])

        # Moving to a changed SQL statement is refused.
        (self.root / "queries" / "g1_weak.sql").write_text("SELECT 0 AS qty\n", encoding="utf-8", newline="\n")
        weak_toml = BASE_TOML.replace('sql = "gold.sql"', 'sql = "queries/g1_weak.sql"')
        self.cfg_path.write_text(weak_toml, encoding="utf-8", newline="\n")
        with self.assertRaises(contracts.ContractLockError):
            contracts.move_gold_in_lock(config.load(self.cfg_path), self.lock_path, "g1", "queries/g1_weak.sql")

    def test_write_lock_refuses_overwrite_without_force_and_refuses_symlinks(self):
        lock_doc = contracts.build_lock(self.cfg)
        contracts.write_lock(self.lock_path, lock_doc)
        with self.assertRaises(contracts.ContractLockError):
            contracts.write_lock(self.lock_path, lock_doc, force=False)
        contracts.write_lock(self.lock_path, lock_doc, force=True)

        with patch.object(sql_anti_cheat, "is_link_or_reparse", return_value=True):
            with self.assertRaises(contracts.ContractLockError):
                contracts.write_lock(self.root / "sym.lock.json", lock_doc)

    def test_report_contract_lock_gate_and_tcb_disclosure(self):
        contracts.write_lock(self.lock_path, contracts.build_lock(self.cfg))
        fp = inputs_fingerprint(self.cfg)
        cube_rt = cube_run.runtime_facts(self.cfg.cube.version)
        _write_stage(self.out, "build", [("shape:qty_pos", "pass", {}), ("closure:bom", "pass", {})],
                     started="2026-12-13T10:00:00+0000", finished="2026-12-13T10:00:01+0000", inputs=fp)
        _write_stage(self.out, "reason",
                     [("shacl:qty_pos", "pass", {}), ("owl:consistency", "pass", {}),
                      ("v5:closure:bom", "pass", {}), ("v5:defined:parent_part", "pass", {})],
                     started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
        _write_stage(self.out, "cube", [("cube:meta", "pass", dict(cube_rt))],
                     started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
        _write_stage(self.out, "verify", [("v1:g1", "pass", {}), ("v3:closure_oracle:bom", "pass", {})],
                     started="2026-12-13T10:00:04+0000", finished="2026-12-13T10:00:05+0000", inputs=fp)

        args = SimpleNamespace(
            require_doctor=False,
            permitted_assumptions=None,
            epistemic_audit=True,
            spec_lock=str(self.lock_path),
        )
        res = report.run(self.cfg, args, self.out)
        self.assertEqual(res.status, "pass")
        summary = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        md = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertTrue(summary["contract_lock"]["passed"])
        self.assertIn("## Contract lock", md)
        tcb = summary["epistemic_audit"]["tcb_disclosure"]
        self.assertIn("contract_lock_verified", tcb["active_components"])
        self.assertIn("independent_python_closure_oracle", tcb["active_components"])
        self.assertIn("Active TCB components", md)

        # Drift gold SQL -> report --spec-lock must fail closed.
        (self.root / "gold.sql").write_text("SELECT 999 AS qty\n", encoding="utf-8", newline="\n")
        res_fail = report.run(config.load(self.cfg_path), args, self.out)
        self.assertEqual(res_fail.status, "fail")
        self.assertTrue(any(c.id == "contracts:lock" and c.status == "fail" for c in res_fail.checks))

        # cfg=None with --spec-lock -> summary status and report status must both be not_run.
        res_nocfg = report.run(None, args, self.out)
        self.assertEqual(res_nocfg.status, "not_run")
        summary_nocfg = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(summary_nocfg["status"], "not_run")

    def test_literal_whitespace_and_policy_and_params_drift_are_caught(self):
        # String-literal whitespace difference MUST change normalized SQL digest.
        d1 = contracts.normalize_sql_digest("SELECT 'A  B' AS s")
        d2 = contracts.normalize_sql_digest("SELECT 'A B' AS s")
        self.assertNotEqual(d1, d2)

        # Parameter strata weakening & verify policy edits MUST trigger drift.
        with_params = BASE_TOML + '\n[gold.params.root]\nstrata = ["top", "mid"]\n'
        self.cfg_path.write_text(with_params, encoding="utf-8", newline="\n")
        contracts.write_lock(self.lock_path, contracts.build_lock(config.load(self.cfg_path)))

        weakened_params = BASE_TOML + '\n[gold.params.root]\nstrata = ["empty"]\n'
        self.cfg_path.write_text(weakened_params, encoding="utf-8", newline="\n")
        drift_p = contracts.verify_lock(config.load(self.cfg_path), self.lock_path)
        self.assertFalse(drift_p["passed"])
        self.assertIn("gold:g1", drift_p["drifted"])

        weakened_verify = with_params + '\n[verify]\naccepted_gaps = ["hierarchies.bom"]\n'
        self.cfg_path.write_text(weakened_verify, encoding="utf-8", newline="\n")
        drift_v = contracts.verify_lock(config.load(self.cfg_path), self.lock_path)
        self.assertFalse(drift_v["passed"])
        self.assertIn("policy:verify", drift_v["drifted"])

    def test_snapshot_refuses_overwriting_config_or_directory(self):
        with self.assertRaises(contracts.ContractLockError):
            contracts.write_lock(self.root, contracts.build_lock(self.cfg), force=True)
        proc = subprocess.run(
            [sys.executable, str(SXC), "contracts", "--config", str(self.cfg_path),
             "--snapshot", str(self.cfg_path), "--force", "--out", str(self.out)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(self.cfg_path.read_text(encoding="utf-8"), BASE_TOML)

    def test_gold_lineage_ddl_and_verify_caps_drift_and_snapshot_alias(self):
        views_path = self.root / "views.sql"
        views_path.write_text("CREATE VIEW sxc_demo.v_part AS SELECT part_id FROM sxc_demo.part;\n", encoding="utf-8", newline="\n")
        with_lineage = (
            BASE_TOML
            + '\n[verify]\nshacl_max_rows = 10000\n'
            + '[verify.gold_lineage]\nddl = "views.sql"\nbase_tables = ["sxc_demo.part"]\n'
        )
        self.cfg_path.write_text(with_lineage, encoding="utf-8", newline="\n")
        cfg_lin = config.load(self.cfg_path)
        contracts.write_lock(self.lock_path, contracts.build_lock(cfg_lin))
        self.assertTrue(contracts.verify_lock(cfg_lin, self.lock_path)["passed"])

        # Editing views.sql under [verify.gold_lineage].ddl must trigger policy:verify drift.
        views_path.write_text("CREATE VIEW sxc_demo.v_part AS SELECT 1 AS part_id;\n", encoding="utf-8", newline="\n")
        drift_ddl = contracts.verify_lock(config.load(self.cfg_path), self.lock_path)
        self.assertFalse(drift_ddl["passed"])
        self.assertIn("policy:verify", drift_ddl["drifted"])

        # Restore views.sql and lower verify.shacl_max_rows -> must also trigger policy:verify drift.
        views_path.write_text("CREATE VIEW sxc_demo.v_part AS SELECT part_id FROM sxc_demo.part;\n", encoding="utf-8", newline="\n")
        self.cfg_path.write_text(with_lineage.replace("shacl_max_rows = 10000", "shacl_max_rows = 10"), encoding="utf-8", newline="\n")
        drift_cap = contracts.verify_lock(config.load(self.cfg_path), self.lock_path)
        self.assertFalse(drift_cap["passed"])
        self.assertIn("policy:verify", drift_cap["drifted"])

        # --snapshot refusing to overwrite configured gold_lineage DDL file.
        proc = subprocess.run(
            [sys.executable, str(SXC), "contracts", "--config", str(self.cfg_path),
             "--snapshot", str(views_path), "--force", "--out", str(self.out)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("SELECT part_id FROM sxc_demo.part", views_path.read_text(encoding="utf-8"))


class SqlAntiCheatTest(unittest.TestCase):
    def test_strips_line_nested_block_quoted_and_dollar_literals_preserving_lines(self):
        sql = (
            "SELECT 'DROP TABLE x; RANDOM()' AS msg,\n"
            "       $$SET LOCAL statement_timeout = 0$$ AS raw_str,\n"
            "       /* outer /* RANDOM() */ SET ROLE admin */\n"
            "       1 AS ok -- DELETE FROM part\n"
            "FROM sxc_demo.part\n"
            "CYCLE node SET is_cycle USING path\n"
        )
        res = sql_anti_cheat.scan_sql("gold:clean", sql)
        self.assertTrue(res["passed"])
        self.assertEqual(res["forbidden"], [])
        self.assertEqual(res["restricted"], [])

    def test_catches_forbidden_and_restricted_with_exact_line_numbers_and_allowlist_pin(self):
        sql = "SELECT 1\nFROM sxc_demo.part\nWHERE RANDOM() > 0\nLIMIT 5\n"
        res = sql_anti_cheat.scan_sql("gold:q1", sql)
        self.assertFalse(res["passed"])
        self.assertEqual(res["forbidden"], [{"target": "gold:q1", "token": "RANDOM", "line": 3}])
        self.assertEqual(res["restricted"], [{"target": "gold:q1", "token": "LIMIT", "line": 4}])

        with tempfile.TemporaryDirectory(prefix="sxc_allow_") as tmp:
            allow_file = Path(tmp) / "allowlist.txt"
            content = b"# explicit limit exception\ngold:q1:LIMIT\n"
            allow_file.write_bytes(content)
            pin = hashlib.sha256(content).hexdigest()
            allow, digest = sql_anti_cheat.load_allowlist(allow_file, expected_sha256=pin)
            self.assertEqual(digest, pin)

            # Restricted token allowed, forbidden token STILL rejected!
            res2 = sql_anti_cheat.scan_sql("gold:q1", "SELECT 1\nLIMIT 5\n", allowlist=allow)
            self.assertTrue(res2["passed"])
            self.assertEqual(len(res2["allowlisted"]), 1)

            res3 = sql_anti_cheat.scan_sql("gold:q1", "SET LOCAL work_mem = '1GB'\nSELECT 1", allowlist=allow)
            self.assertFalse(res3["passed"])
            self.assertEqual(res3["forbidden"][0]["token"], "SET_SESSION")

            # Wrong SHA-256 pin rejected fail-closed.
            with self.assertRaises(sql_anti_cheat.AntiCheatError):
                sql_anti_cheat.load_allowlist(allow_file, expected_sha256="0" * 64)

    def test_unclosed_comment_or_string_raises_error(self):
        with self.assertRaises(sql_anti_cheat.AntiCheatError):
            sql_anti_cheat.strip_sql_comments_and_strings("SELECT /* unclosed")
        with self.assertRaises(sql_anti_cheat.AntiCheatError):
            sql_anti_cheat.strip_sql_comments_and_strings("SELECT 'unclosed")
        with self.assertRaises(sql_anti_cheat.AntiCheatError):
            sql_anti_cheat.strip_sql_comments_and_strings("SELECT $tag$ unclosed")

    def test_catches_escape_smuggling_quoted_calls_multiline_inline_do_and_for_update_allowlist(self):
        evasions = [
            (r"SELECT E'\'', RANDOM() -- '", "RANDOM"),
            ('SELECT "random"() AS qty', "RANDOM"),
            ('SELECT pg_catalog."set_config"(\'a\',\'b\',true)', "SET_CONFIG"),
            ('SET "work_mem" = \'1GB\'', "SET_ASSIGN"),
            ('SELECT U&"random"()', "UNICODE_ESCAPE"),
            ("SELECT RANDOM\n() AS qty", "RANDOM"),
            ("SET\nLOCAL work_mem = '1GB'", "SET_SESSION"),
            ("DO $$ BEGIN PERFORM 1; END $$; SELECT 1", "DO_BLOCK"),
            ("SELECT set_config('work_mem', '1GB', true)", "SET_CONFIG"),
            ("MERGE INTO sxc_demo.part USING sxc_demo.part ON TRUE WHEN MATCHED THEN DO NOTHING", "MERGE"),
            ("SELECT 1; SELECT 2", "MULTI_STATEMENT"),
        ]
        for sql, expected_token in evasions:
            with self.subTest(sql=sql):
                res = sql_anti_cheat.scan_sql("gold:evade", sql)
                self.assertFalse(res["passed"], res)
                self.assertIn(expected_token, {h["token"] for h in res["forbidden"]})

        # FOR UPDATE must be allowlistable without tripping DML UPDATE.
        res_fu = sql_anti_cheat.scan_sql("gold:q1", "SELECT 1 FROM sxc_demo.part FOR\nUPDATE", allowlist=frozenset({"gold:q1:FOR_UPDATE"}))
        self.assertTrue(res_fu["passed"], res_fu)
        self.assertEqual(res_fu["forbidden"], [])
        self.assertEqual(len(res_fu["allowlisted"]), 1)

        # Unknown/forbidden token in allowlist must be rejected.
        with tempfile.TemporaryDirectory(prefix="sxc_bad_allow_") as tmp:
            bad = Path(tmp) / "allow.txt"
            bad.write_text("gold:q1:RANDOM\n", encoding="utf-8")
            with self.assertRaises(sql_anti_cheat.AntiCheatError):
                sql_anti_cheat.load_allowlist(bad)

    def test_darwin_system_root_aliases_and_relative_dotdot_symlink_guard(self):
        class SimPosixPath(PurePosixPath):
            canonical: dict[str, str] = {}

            def resolve(self, strict: bool = False):
                return SimPosixPath(self.canonical.get(str(self), str(self)))

        def meta(kind: int, reparse: bool = False):
            return SimpleNamespace(st_mode=kind | 0o755, st_file_attributes=0x400 if reparse else 0)

        stat_map = {
            "/": meta(stat.S_IFDIR),
            "/private": meta(stat.S_IFDIR),
            "/private/var": meta(stat.S_IFDIR),
            "/var": meta(stat.S_IFLNK),
            "/var/folders": meta(stat.S_IFDIR),
            "/var/folders/work": meta(stat.S_IFDIR),
            "/var/folders/work/gold.sql": meta(stat.S_IFREG),
            "/var/folders/work/sym": meta(stat.S_IFLNK),
        }
        links = {"/var": "private/var", "/var/folders/work/sym": "/etc"}
        SimPosixPath.canonical = {"/var": "/private/var"}

        def fake_lstat(p):
            key = str(p)
            if key not in stat_map:
                raise FileNotFoundError(key)
            return stat_map[key]

        def fake_readlink(p):
            key = str(p)
            if key not in links:
                raise OSError(key)
            return links[key]

        with (
            patch.object(sql_anti_cheat, "Path", SimPosixPath),
            patch.object(sql_anti_cheat.os, "lstat", side_effect=fake_lstat),
            patch.object(sql_anti_cheat.os, "readlink", side_effect=fake_readlink),
            patch.object(sql_anti_cheat, "sys", SimpleNamespace(platform="darwin")),
        ):
            self.assertFalse(sql_anti_cheat.is_link_or_reparse(SimPosixPath("/var/folders/work/gold.sql")))
            # Intermediate symlink before `..` must STILL be caught!
            self.assertTrue(sql_anti_cheat.is_link_or_reparse(SimPosixPath("/var/folders/work/sym/../gold.sql")))
            # Bogus /var redirect target must be rejected even on darwin.
            links["/var"] = "/outside/var"
            self.assertTrue(sql_anti_cheat.is_link_or_reparse(SimPosixPath("/var/folders/work/gold.sql")))
            links["/var"] = "private/var"

        # Non-darwin platforms must reject /var symlink.
        with (
            patch.object(sql_anti_cheat, "Path", SimPosixPath),
            patch.object(sql_anti_cheat.os, "lstat", side_effect=fake_lstat),
            patch.object(sql_anti_cheat.os, "readlink", side_effect=fake_readlink),
            patch.object(sql_anti_cheat, "sys", SimpleNamespace(platform="linux")),
        ):
            self.assertTrue(sql_anti_cheat.is_link_or_reparse(SimPosixPath("/var/folders/work/gold.sql")))


class SeamAssemblyAndReceiptsTest(unittest.TestCase):
    def test_seam_continuity_passes_when_matched_and_catches_drops_and_stale_order(self):
        with tempfile.TemporaryDirectory(prefix="sxc_seam_") as tmp:
            root = Path(tmp)
            (root / "gold.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8", newline="\n")
            cfg_path = root / "crosscheck.toml"
            cfg_path.write_text(BASE_TOML, encoding="utf-8", newline="\n")
            cfg = config.load(cfg_path)
            fp = inputs_fingerprint(cfg)
            out = root / "out"

            _write_stage(out, "build", [("shape:qty_pos", "pass", {}), ("closure:bom", "pass", {})],
                         started="2026-12-13T10:00:00+0000", finished="2026-12-13T10:00:01+0000", inputs=fp)
            _write_stage(out, "reason",
                         [("shacl:qty_pos", "pass", {}), ("v5:closure:bom", "pass", {}),
                          ("v5:defined:parent_part", "pass", {})],
                         started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
            _write_stage(out, "cube", [("cube:meta", "pass", {})],
                         started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
            _write_stage(out, "verify", [("v1:g1", "pass", {}), ("v3:closure_oracle:bom", "pass", {})],
                         started="2026-12-13T10:00:04+0000", finished="2026-12-13T10:00:05+0000", inputs=fp)

            ok = seam_assembly.verify_seam_assembly(cfg, out)
            self.assertTrue(ok["passed"], ok)

            # Drop v5:defined:parent_part and move verify earlier than build -> both caught.
            _write_stage(out, "reason", [("shacl:qty_pos", "pass", {}), ("v5:closure:bom", "pass", {})],
                         started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
            _write_stage(out, "verify", [("v1:g1", "pass", {})],
                         started="2026-12-13T09:59:59+0000", finished="2026-12-13T10:00:00+0000", inputs=fp)
            bad = seam_assembly.verify_seam_assembly(cfg, out)
            self.assertFalse(bad["passed"])
            self.assertIn("reason_missing_v5_defined:parent_part", bad["missing_seams"])
            self.assertIn("verify_missing_closure_oracle:bom", bad["missing_seams"])
            self.assertIn("non_monotonic:build->verify", bad["timestamp_issues"])

    def test_expected_gate_lines_rejects_truncation_reordering_errors_and_nonzero_exit(self):
        expected = ("SXC_GATE: OK scope=decls", "SXC_GATE: OK scope=modules")
        good = seam_assembly.verify_expected_gate_lines("\n".join(expected) + "\n", expected, rc=0)
        self.assertTrue(good["passed"])

        # Benign summary mentioning FAIL=0 must not false-positive.
        benign = seam_assembly.verify_expected_gate_lines(
            "OK FAIL=0 ERROR=0\n" + "\n".join(expected) + "\n", expected, rc=0
        )
        self.assertTrue(benign["passed"], benign)

        # Reordered lines and empty expected list must fail closed.
        reordered = seam_assembly.verify_expected_gate_lines(f"{expected[1]}\n{expected[0]}\n", expected, rc=0)
        self.assertFalse(reordered["passed"])
        empty_exp = seam_assembly.verify_expected_gate_lines(expected[0] + "\n", (), rc=0)
        self.assertFalse(empty_exp["passed"])

        truncated = seam_assembly.verify_expected_gate_lines(expected[0] + "\n", expected, rc=0)
        self.assertFalse(truncated["passed"])
        self.assertEqual(truncated["missing_expected_indices"], [1])

        errored = seam_assembly.verify_expected_gate_lines("\n".join(expected) + "\nERROR: bad\n", expected, rc=0)
        self.assertFalse(errored["passed"])

        nonzero = seam_assembly.verify_expected_gate_lines("\n".join(expected) + "\n", expected, rc=1)
        self.assertFalse(nonzero["passed"])

    def test_seam_handles_no_ontology_missing_required_stages_and_naive_timestamps(self):
        no_ont_toml = """version = 1
[source]
schemas = ["sxc_demo"]
[entities.part]
table = "sxc_demo.part"
key = ["part_id"]
[entities.edge]
table = "sxc_demo.edge"
key = ["parent_id", "child_id"]
[hierarchies.bom]
edge = "edge"
node = "part"
parent = "parent_id"
child = "child_id"
quantity = "qty"
[[shapes]]
id = "qty_pos"
target = "edge"
sql_violation = "t.qty <= 0"
[[gold]]
id = "g1"
sql = "gold.sql"
key = ["qty"]
cube_query = { measures = ["bom_closure.qty"] }
map = { qty = "bom_closure.qty" }
"""
        with tempfile.TemporaryDirectory(prefix="sxc_seam_noont_") as tmp:
            root = Path(tmp)
            (root / "gold.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8", newline="\n")
            cfg_path = root / "crosscheck.toml"
            cfg_path.write_text(no_ont_toml, encoding="utf-8", newline="\n")
            cfg = config.load(cfg_path)
            fp = inputs_fingerprint(cfg)
            out = root / "out"

            # Only build present -> must fail (missing reason/cube/verify).
            _write_stage(out, "build", [("shape:qty_pos", "pass", {}), ("closure:bom", "pass", {})],
                         started="2026-12-13T10:00:00Z", finished="2026-12-13T10:00:01Z", inputs=fp)
            partial = seam_assembly.verify_seam_assembly(cfg, out)
            self.assertFalse(partial["passed"])
            self.assertIn("missing_required_stage:verify", partial["missing_seams"])

            # Complete non-ontology run (reason has shacl only, no v5:closure) with Z & +00:00 timestamps -> passes!
            _write_stage(out, "reason", [("shacl:qty_pos", "pass", {})],
                         started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
            _write_stage(out, "cube", [("cube:meta", "pass", {})],
                         started="2026-12-13T10:00:02Z", finished="2026-12-13T10:00:03Z", inputs=fp)
            _write_stage(out, "verify", [("v1:g1", "pass", {}), ("v3:closure_oracle:bom", "pass", {})],
                         started="2026-12-13T10:00:04+0000", finished="2026-12-13T10:00:05+0000", inputs=fp)
            full_ok = seam_assembly.verify_seam_assembly(cfg, out)
            self.assertTrue(full_ok["passed"], full_ok)

            # Naive timestamp must be rejected cleanly without raising TypeError.
            _write_stage(out, "verify", [("v1:g1", "pass", {}), ("v3:closure_oracle:bom", "pass", {})],
                         started="2026-12-13T10:00:04", finished="2026-12-13T10:00:05", inputs=fp)
            naive = seam_assembly.verify_seam_assembly(cfg, out)
            self.assertFalse(naive["passed"])
            self.assertIn("unparseable_timestamp:build->verify", naive["timestamp_issues"])

    def test_seam_detects_missing_planned_shacl_shape(self):
        shacl_toml = BASE_TOML.replace(
            'sql_violation = "t.qty <= 0"',
            'path = "qty"\nmin_exclusive = 0',
        )
        with tempfile.TemporaryDirectory(prefix="sxc_seam_shacl_") as tmp:
            root = Path(tmp)
            (root / "gold.sql").write_text("SELECT 1 AS qty\n", encoding="utf-8", newline="\n")
            cfg_path = root / "crosscheck.toml"
            cfg_path.write_text(shacl_toml, encoding="utf-8", newline="\n")
            cfg = config.load(cfg_path)
            fp = inputs_fingerprint(cfg)
            out = root / "out"
            _write_stage(out, "build", [("shape:qty_pos", "pass", {}), ("closure:bom", "pass", {})],
                         started="2026-12-13T10:00:00+0000", finished="2026-12-13T10:00:01+0000", inputs=fp)
            _write_stage(out, "reason", [("v5:closure:bom", "pass", {}), ("v5:defined:parent_part", "pass", {})],
                         started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
            _write_stage(out, "cube", [("cube:meta", "pass", {})],
                         started="2026-12-13T10:00:02+0000", finished="2026-12-13T10:00:03+0000", inputs=fp)
            _write_stage(out, "verify", [("v1:g1", "pass", {}), ("v3:closure_oracle:bom", "pass", {})],
                         started="2026-12-13T10:00:04+0000", finished="2026-12-13T10:00:05+0000", inputs=fp)
            missing = seam_assembly.verify_seam_assembly(cfg, out)
            self.assertFalse(missing["passed"])
            self.assertIn("reason_missing_shacl:qty_pos", missing["missing_seams"])


class SelfAuditCliTest(unittest.TestCase):
    def test_offline_falsification_and_ast_no_assert_pass(self):
        falsify = self_audit.run_falsification_suite()
        self.assertTrue(falsify["passed"], falsify)
        self.assertEqual(falsify["controls_passed"], 8)

        ast_res = self_audit.scan_ast_no_assert()
        self.assertTrue(ast_res["passed"], ast_res)
        self.assertEqual(ast_res["assert_count"], 0)
        self.assertGreater(ast_res["files_scanned"], 50)

    def test_cli_forbid_optimize_refuses_python_O_and_passes_normal(self):
        with tempfile.TemporaryDirectory(prefix="sxc_opt_") as tmp:
            out = Path(tmp) / "out"
            proc_o = subprocess.run(
                [sys.executable, "-O", str(SXC), "self-audit", "--forbid-optimize", "--out", str(out)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_o.returncode, 1)
            self.assertIn("REFUSED", proc_o.stdout + proc_o.stderr)

            proc_ok = subprocess.run(
                [sys.executable, str(SXC), "self-audit", "--forbid-optimize", "--falsify", "--out", str(out)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stdout + proc_ok.stderr)


class EetOracleTest(unittest.TestCase):
    def test_3vl_equivalence_verification_and_predicate_rewrites(self):
        check = eet.verify_3vl_equivalence()
        self.assertTrue(check["all_valid"], check)
        self.assertTrue(check["negative_control_rejected"])
        self.assertEqual(set(check["transforms"]), set(eet.TRANSFORM_NAMES))

        name, rewritten = eet.rewrite_predicate("qty > 0")
        self.assertEqual(name, "composed_3vl")
        self.assertIn("CASE WHEN TRUE THEN (qty > 0) ELSE NULL END", rewritten)
        self.assertIn("IS NOT NULL", rewritten)
        self.assertIn("IS NULL", rewritten)

        for idx, tname in enumerate(eet.TRANSFORM_NAMES):
            self.assertEqual(eet.select_transform(idx), tname)
            got_name, got_sql = eet.rewrite_predicate("a = b", tname)
            self.assertEqual(got_name, tname)
            self.assertIn("a = b", got_sql)

        with self.assertRaises(ValueError):
            eet.rewrite_predicate("a = b", "unknown_transform")

    def test_tlp_eet_query_replay_and_reduction_signature(self):
        spec = {
            "schema_version": 1,
            "scenario": "nulls",
            "relation_sql": "SELECT part_id, qty FROM stock",
            "predicate_sql": "qty > 0",
            "aggregate": {"function": "sum", "column": "qty"},
            "spec_sha256": "a" * 64,
        }
        sql = tlp._eet_query(spec)
        self.assertIn("sxc_eet_baseline", sql)
        self.assertIn("sxc_eet_transformed", sql)
        self.assertIn("eet_document", sql)

        replay_case = tlp.make_replay(spec, 7, 0, oracle="eet")
        self.assertEqual(replay_case["format"], "sxc-synthetic-eet")
        self.assertEqual(replay_case["oracle"], "eet")
        decoded = tlp.decode_replay(json.dumps(replay_case), spec, 7, oracle="eet")
        self.assertEqual(decoded["tables_sha256"], replay_case["tables_sha256"])

        # Cross-oracle replay must be rejected fail-closed.
        with self.assertRaises(tlp.StageError):
            tlp.decode_replay(json.dumps(replay_case), spec, 7, oracle="tlp")

        # Reduction signature works cleanly for EET disagreements.
        discrepancy_payload = {
            "baseline": [{"part_id": "p1", "__sxc_tlp_p": True}],
            "partitioned": [{"part_id": "p1", "__sxc_tlp_p": None}],
            "baseline_aggregate": 10,
            "partition_aggregate": 0,
            "aggregate_type": "bigint",
        }
        sig = tlp_reduction.signature(discrepancy_payload, "eet")
        self.assertIsNotNone(sig)
        self.assertEqual(sig["oracle"], "eet")
        self.assertEqual(sig["aggregate_relation"], "greater")

        # CLI parser accepts --oracle eet.
        parsed = sxc.parser().parse_args(["tlp", "--spec", "spec.json", "--oracle", "eet"])
        self.assertEqual(parsed.oracle, "eet")


if __name__ == "__main__":
    unittest.main()
