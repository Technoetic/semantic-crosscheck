"""Tests for the deterministic Antigravity CLI (agy) plugin package."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pgfixture
import test_packaging
from semantic_crosscheck import VERSION

ROOT = pgfixture.ROOT
AGY_DIR = ROOT / "antigravity"
BUILDER_PATH = ROOT / "tools" / "build_antigravity_package.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_antigravity_package", BUILDER_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load build_antigravity_package")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class AntigravityPackageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder = _load_builder()
        cls.pkg = cls.builder.build_package(ROOT)

    def test_committed_package_matches_fresh_build_byte_for_byte(self):
        diffs = self.builder.compare(self.pkg.files, AGY_DIR)
        self.assertEqual(diffs, [])

    def test_manifest_fields_version_and_proof_promise_hygiene(self):
        manifest = json.loads((AGY_DIR / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["$schema"], "https://antigravity.google/schemas/v1/plugin.json")
        self.assertEqual(manifest["name"], "semantic-crosscheck")
        self.assertEqual(manifest["version"], VERSION)
        self.assertEqual(manifest["license"], "MIT")
        self.assertIn("antigravity", manifest["keywords"])
        self.assertIsNone(test_packaging.PROOF_PROMISE.search(manifest["description"]))
        self.assertTrue(manifest["suggestedPrompts"])
        for prompt in manifest["suggestedPrompts"]:
            self.assertIsNone(test_packaging.PROOF_PROMISE.search(prompt))

    def test_skills_cover_shared_skill_and_all_commands_within_agy_limits(self):
        command_names = sorted(p.stem for p in (ROOT / "commands").glob("*.md"))
        skill_dirs = sorted(p.name for p in (AGY_DIR / "skills").iterdir() if p.is_dir())
        self.assertEqual(skill_dirs, sorted(["semantic-crosscheck", *command_names]))
        self.assertTrue((AGY_DIR / "skills" / "semantic-crosscheck" / "references" / "optional-stages.md").is_file())
        for name in skill_dirs:
            skill_md = AGY_DIR / "skills" / name / "SKILL.md"
            text = skill_md.read_text(encoding="utf-8")
            with self.subTest(skill=name):
                self.assertNotIn("${CLAUDE_PLUGIN_ROOT}", text)
                self.assertNotIn("$ARGUMENTS", text)
                body_bytes = self.builder.skill_body_bytes(text)
                self.assertLessEqual(body_bytes, self.builder.MAX_SKILL_BODY_BYTES)
                fm = test_packaging.frontmatter(skill_md)
                self.assertEqual(test_packaging.scalar(fm["name"]), name)
                desc = test_packaging.scalar(fm["description"])
                self.assertLessEqual(len(desc), self.builder.MAX_DESCRIPTION_CHARS)
                self.assertIsNone(test_packaging.PROOF_PROMISE.search(desc))
                if name != "semantic-crosscheck":
                    self.assertEqual(fm.get("disable-model-invocation"), "true")

    def test_relative_links_inside_package_resolve(self):
        for rel, data in self.pkg.files.items():
            if not rel.endswith(".md"):
                continue
            text = data.decode("utf-8")
            for start, end in self.builder.link_destinations(text):
                target = text[start:end]
                if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target_path = (AGY_DIR / rel).parent / target.split("#", 1)[0]
                with self.subTest(file=rel, link=target):
                    self.assertTrue(target_path.exists(), f"broken link {target} in {rel}")

    def test_packaged_sxc_cli_runs_version_and_matches_root_engine(self):
        pkg_sxc = AGY_DIR / "skills" / "semantic-crosscheck" / "scripts" / "sxc.py"
        root_sxc = ROOT / "skills" / "semantic-crosscheck" / "scripts" / "sxc.py"
        self.assertEqual(
            pkg_sxc.read_bytes(),
            root_sxc.read_bytes().replace(b"\r\n", b"\n"),
        )
        proc = subprocess.run(
            [sys.executable, str(pkg_sxc), "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(VERSION, proc.stdout)

    def test_readme_and_docs_pin_antigravity_install_url_and_no_machine_paths(self):
        expected_install = (
            f"agy plugin install https://github.com/Technoetic/semantic-crosscheck/tree/v{VERSION}/antigravity"
        )
        for path in (ROOT / "README.md", ROOT / "docs" / "antigravity.md", AGY_DIR / "README.md"):
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.name):
                self.assertIn(expected_install, text)
                self.assertIsNone(re.search(r"\b[A-Za-z]:[\\/]", text))
                self.assertIsNone(re.search(r"(?:/Users|/home)/[A-Za-z]", text))

    def test_write_package_refuses_unrelated_directory_and_cli_check_passes(self):
        with tempfile.TemporaryDirectory() as td:
            unrelated = Path(td) / "not-a-plugin"
            unrelated.mkdir()
            (unrelated / "keep.txt").write_text("do not delete", encoding="utf-8")
            with self.assertRaises(self.builder.BuildError):
                self.builder.write_package(self.pkg.files, unrelated)
            self.assertTrue((unrelated / "keep.txt").is_file())
        proc = subprocess.run(
            [sys.executable, str(BUILDER_PATH), "check"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_resolve_link_and_write_tree_reject_traversal_and_unsafe_paths(self):
        for bad_target in (
            r"docs/..\..\outside.md",
            "docs/..%5c..%5coutside.md",
            "%2fetc/passwd",
            "../outside.md",
            "docs/a\x00b.md",
            "docs/C:secret.md",
        ):
            with self.subTest(bad_target=bad_target):
                with self.assertRaises(self.builder.BuildError):
                    self.builder._resolve_link("README.md", bad_target)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for bad_rel in ("../escape.txt", r"a\b.txt", "/abs.txt", "C:drive.txt", "a\x00b.txt"):
                with self.subTest(bad_rel=bad_rel):
                    with self.assertRaises(self.builder.BuildError):
                        self.builder._write_tree({bad_rel: b"x"}, root)

    def test_symlink_and_reparse_refusals(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / "pkg"
            folder.mkdir()
            (folder / "plugin.json").write_text(
                json.dumps(
                    {
                        "$schema": self.builder.SCHEMA_URL,
                        "name": self.builder.PACKAGE_NAME,
                    }
                ),
                encoding="utf-8",
            )
            self.assertTrue(self.builder._is_generated_package(folder))
            with mock.patch.object(self.builder, "_is_link", return_value=True):
                self.assertFalse(self.builder._is_generated_package(folder))
                with self.assertRaises(self.builder.BuildError):
                    self.builder.write_package(self.pkg.files, folder)
                with self.assertRaises(self.builder.BuildError):
                    self.builder.compare(self.pkg.files, folder)


if __name__ == "__main__":
    unittest.main()
