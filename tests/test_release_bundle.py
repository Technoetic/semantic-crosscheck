"""Missing, stale and internally inconsistent draft artifacts must block publication."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import verify_release_bundle as bundle


class ReleaseBundleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.dir = self.repo / "assets"
        self.dir.mkdir()
        self.tag = "v1.2.3"
        self.zip = self.dir / "semantic-crosscheck-1.2.3.zip"
        self.proof = self.dir / "verification.json"
        self.sums = self.dir / "SHA256SUMS"
        code = self.repo / "skills/semantic-crosscheck/scripts/semantic_crosscheck/__init__.py"
        code.parent.mkdir(parents=True)
        code.write_bytes(b'VERSION = "1.2.3"\n')

        def git(*args):
            subprocess.check_call(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                                   "-c", "core.autocrlf=false",
                                   "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", *args], cwd=self.repo)

        git("init", "-q")
        git("add", "skills")
        git("commit", "-qm", "sample")
        git("tag", self.tag)
        build = bundle.archive.build_release_zip(self.repo, self.tag, self.zip)
        self.doc = {
            "repository": bundle.REPO, "release": self.tag, "commit": build["commit"],
            "archive": {"sha256": build["sha256"]},
            "runs": {key: {"head_sha": build["commit"], "conclusion": "success",
                           "url": bundle.REPO + "/actions/runs/1", "jobs": [{"conclusion": "success"}],
                           "integration": {"run": 1, "errors": 0, "failures": 0, "skipped": 0}}
                     for key in ("pull_request", "main_push", "tag_push")},
        }
        self.write_bundle()

    def write_bundle(self):
        self.proof.write_bytes(json.dumps(self.doc).encode())
        self.sums.write_bytes("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                      for p in (self.zip, self.proof)).encode())

    def check(self):
        return bundle.verify(self.dir, self.tag, self.repo)

    def test_three_assets_required_and_rebuild_matches(self):
        self.assertEqual(self.check()["files"], 1)
        for path in (self.zip, self.proof, self.sums):
            data = path.read_bytes()
            path.unlink()
            with self.assertRaises(ValueError):
                self.check()
            path.write_bytes(data + b" ")
            with self.assertRaises(ValueError):
                self.check()
            path.write_bytes(data)
        self.zip.write_bytes(b"unrelated archive")
        self.doc["archive"]["sha256"] = hashlib.sha256(self.zip.read_bytes()).hexdigest()
        self.write_bundle()
        with self.assertRaisesRegex(ValueError, "local tag"):
            self.check()

    def test_missing_run_stale_commit_and_skipped_tests(self):
        run = self.doc["runs"]["tag_push"]
        for key, value in (("head_sha", "b" * 40), ("jobs", []), ("conclusion", "cancelled")):
            old = run[key]
            run[key] = value
            self.write_bundle()
            with self.assertRaises(ValueError):
                self.check()
            run[key] = old
        run["integration"]["skipped"] = 1
        self.write_bundle()
        with self.assertRaises(ValueError):
            self.check()
