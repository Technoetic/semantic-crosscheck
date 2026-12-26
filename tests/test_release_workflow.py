"""Offline negative controls for repository-scoped release workflow evidence."""
import argparse
import copy
import io
import os
from pathlib import Path
import sys
import subprocess
import urllib.error
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import release_workflow as flow
from tools import verify_release_bundle as bundle

COMMIT = "a" * 40
PR_COMMIT = "b" * 40
TREE = "c" * 40
TAG_OBJECT = "d" * 40
TAG = "v1.2.3"


def log(commit=COMMIT, tree=TREE, ran=23):
    lines = [
        f"integration source: commit={commit} tree={tree}",
        f"Ran {ran} tests in 1.234s",
        "OK",
        f"integration tests: run={ran}, skipped=0, failures=0, errors=0",
    ]
    return ("\n".join("2026-12-26T00:00:00.1234567Z " + line for line in lines) + "\n").encode()


class LogTest(unittest.TestCase):
    def test_actual_source_and_unittest_numbers(self):
        self.assertEqual(flow.parse_log(log(), TREE), {
            "run": 23, "skipped": 0, "failures": 0, "errors": 0,
            "checkout_sha": COMMIT, "checkout_tree": TREE,
        })

    def test_no_inferred_or_partial_success(self):
        for raw in (
            log(tree="e" * 40),
            log().replace(b"Ran 23", b"Ran 22"),
            log().replace(b"skipped=0", b"skipped=1"),
            log().replace(b"OK\n", b"OK (skipped=1)\n"),
            log().replace(b"Ran 23 tests in 1.234s\n", b""),
            log() + log(),
            log().replace(b"integration source:", b"echo integration source:"),
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                flow.parse_log(raw, TREE)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.id = 100
        self.run = {
            "id": self.id, "workflow_id": 1, "path": flow.WORKFLOW, "name": "Tests",
            "event": "push", "head_branch": "main", "head_sha": COMMIT,
            "status": "completed", "conclusion": "success",
            "head_repository": {"full_name": flow.SLUG}, "repository": {"full_name": flow.SLUG},
            "html_url": f"{flow.REPO}/actions/runs/{self.id}", "run_attempt": 2,
        }
        self.jobs = [{
            "id": i + 200, "name": name, "run_id": self.id, "head_sha": COMMIT,
            "status": "completed", "conclusion": "success", "run_attempt": 1,
            "steps": [{"name": "Unit and integration tests (no skips)", "conclusion": "success"}],
        } for i, name in enumerate(sorted(flow.EXPECTED_JOBS))]

    def invoke(self, raw=None):
        with patch.object(flow, "api", side_effect=[
            self.run, {"total_count": len(self.jobs), "jobs": self.jobs}, self.run,
        ]), patch.object(flow, "temporary_download", return_value=raw if raw is not None else log()):
            return flow.validate_run(self.id, "push", "main", COMMIT, TREE, 1)

    def test_success_preserves_job_attempts(self):
        result = self.invoke()
        self.assertEqual(result["run_attempt"], 2)
        self.assertEqual({job["run_attempt"] for job in result["jobs"]}, {1})
        self.assertEqual(result["integration"]["run"], 23)

    def test_every_identity_is_checked(self):
        for key, invalid in (
            ("workflow_id", 2), ("event", "workflow_dispatch"), ("head_branch", TAG),
            ("head_sha", PR_COMMIT), ("status", "in_progress"), ("conclusion", "cancelled"),
            ("path", ".github/workflows/unrelated.yml"), ("html_url", f"{flow.REPO}/actions/runs/9"),
        ):
            with self.subTest(key=key):
                old = self.run[key]
                self.run[key] = invalid
                with self.assertRaises(ValueError):
                    self.invoke()
                self.run[key] = old

    def test_failed_missing_duplicate_or_wrong_head_jobs_block(self):
        original = copy.deepcopy(self.jobs)
        for mutate in (
            lambda jobs: jobs.pop(),
            lambda jobs: jobs[0].update(conclusion="failure"),
            lambda jobs: jobs[0].update(name=jobs[1]["name"]),
            lambda jobs: jobs[0].update(head_sha=PR_COMMIT),
            lambda jobs: jobs[0].update(run_attempt=3),
            lambda jobs: next(j for j in jobs if j["name"] == flow.INTEGRATION_JOB).update(steps=[]),
        ):
            self.jobs = copy.deepcopy(original)
            mutate(self.jobs)
            with self.assertRaises(ValueError):
                self.invoke()

    def test_actual_non_pr_checkout_must_equal_release_commit(self):
        with self.assertRaises(ValueError):
            self.invoke(log(commit=PR_COMMIT))


class TemporaryDownloadTest(unittest.TestCase):
    url = f"https://api.github.com/{flow.BASE}/actions/jobs/123/logs"
    endpoint = f"{flow.BASE}/actions/jobs/123/logs"
    location = "https://example.org/temporary?signature=secret-value"

    def response(self, payload):
        return io.BytesIO(payload)

    def error(self, code, *, redirect=False):
        return urllib.error.HTTPError(self.url, code, "redacted",
                                      {"Location": self.location} if redirect else {}, io.BytesIO())

    def invoke(self, opener, endpoint=None):
        with patch.dict(os.environ, {"GH_TOKEN": "synthetic-test-token"}), \
                patch.object(flow.urllib.request, "build_opener", return_value=opener):
            return flow.temporary_download(endpoint or self.endpoint)

    def test_redirect_drops_authorization_and_preserves_bytes(self):
        opener = Mock()
        opener.open.side_effect = [self.error(302, redirect=True), self.response(b"actual log")]
        self.assertEqual(self.invoke(opener), b"actual log")
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual(requests[0].full_url, self.url)
        self.assertEqual(requests[0].get_header("Authorization"), "Bearer synthetic-test-token")
        self.assertEqual(requests[0].get_header("Accept"), "application/vnd.github+json")
        self.assertEqual(requests[1].full_url, self.location)
        self.assertIsNone(requests[1].get_header("Authorization"))

    def test_direct_bytes_are_supported(self):
        opener = Mock()
        opener.open.return_value = self.response(b"direct")
        self.assertEqual(self.invoke(opener), b"direct")
        self.assertEqual(opener.open.call_count, 1)

    def test_release_asset_uses_binary_accept_and_rejects_other_endpoint(self):
        opener = Mock()
        opener.open.return_value = self.response(b"asset")
        endpoint = f"{flow.BASE}/releases/assets/123"
        self.assertEqual(self.invoke(opener, endpoint), b"asset")
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, f"https://api.github.com/{endpoint}")
        self.assertEqual(request.get_header("Accept"), "application/octet-stream")
        with self.assertRaisesRegex(ValueError, "unexpected authenticated download endpoint"):
            self.invoke(opener, "repos/other/repo/actions/jobs/123/logs")
        self.assertEqual(opener.open.call_count, 1)

    def test_expired_redirect_reobtains_location(self):
        opener = Mock()
        opener.open.side_effect = [self.error(302, redirect=True), self.error(403),
                                   self.error(302, redirect=True), self.response(b"fresh")]
        with patch.object(flow.time, "sleep") as sleep:
            self.assertEqual(self.invoke(opener), b"fresh")
        self.assertEqual(opener.open.call_count, 4)
        self.assertEqual(sleep.call_count, 1)

    def test_api_error_fails_closed_and_redacts_credentials(self):
        opener = Mock()
        opener.open.side_effect = self.error(403)
        with self.assertRaisesRegex(RuntimeError, "^GitHub API failed: HTTP 403$"):
            self.invoke(opener)
        self.assertEqual(opener.open.call_count, 1)

    def test_non_https_redirect_rejected(self):
        self.location = "http://example.org/temporary?signature=secret-value"
        opener = Mock()
        opener.open.side_effect = self.error(302, redirect=True)
        with self.assertRaisesRegex(ValueError, "^invalid temporary download location$"):
            self.invoke(opener)
        self.assertEqual(opener.open.call_count, 1)

    def test_oversize_and_retry_limit(self):
        opener = Mock()
        opener.open.return_value = self.response(b"long")
        with patch.object(flow, "MAX_ASSET", 3), self.assertRaisesRegex(ValueError, "size limit"):
            self.invoke(opener)
        opener.reset_mock()
        opener.open.side_effect = [self.error(503) for _ in range(3)]
        with patch.object(flow.time, "sleep"), self.assertRaisesRegex(RuntimeError, "HTTP 503"):
            self.invoke(opener)
        self.assertEqual(opener.open.call_count, 3)


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        runs = {}
        for n, (key, event, ref) in enumerate((
            ("pull_request", "pull_request", "release/test"),
            ("main_push", "push", "main"),
            ("tag_dispatch", "workflow_dispatch", TAG),
        ), start=1):
            runs[key] = {
                "id": n, "run_attempt": 1, "event": event, "ref": ref,
                "workflow": flow.WORKFLOW, "head_sha": PR_COMMIT if n == 1 else COMMIT,
                "tree": TREE, "conclusion": "success", "url": f"{flow.REPO}/actions/runs/{n}",
                "jobs": [{"id": i + 100 * n, "name": name, "conclusion": "success", "run_attempt": 1}
                         for i, name in enumerate(sorted(flow.EXPECTED_JOBS), start=1)],
                "integration": flow.parse_log(log(commit=PR_COMMIT if n == 1 else COMMIT), TREE),
            }
        self.doc = {
            "schema": bundle.V2_SCHEMA, "repository": flow.REPO, "release": TAG, "commit": COMMIT,
            "tree": TREE, "tag_object": TAG_OBJECT, "pr_number": 99,
            "archive": {"sha256": "0" * 64}, "runs": runs,
        }

    def check(self, doc):
        bundle.check_evidence(doc, TAG, COMMIT, "0" * 64, tree=TREE, tag_object=TAG_OBJECT)

    def test_v2_exact_success(self):
        self.check(self.doc)

    def test_v2_bundle_requires_annotated_tag_and_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            code = repo / "skills/semantic-crosscheck/scripts/semantic_crosscheck/__init__.py"
            code.parent.mkdir(parents=True)
            code.write_text('VERSION = "1.2.3"\n', encoding="utf-8")

            def git(*args):
                return subprocess.check_output([
                    "git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", *args,
                ], cwd=repo).decode().strip()

            git("init", "-q")
            git("add", "skills")
            git("commit", "-qm", "test")
            git("tag", "-am", "release test", TAG)
            commit = git("rev-parse", "HEAD")
            tree = git("rev-parse", "HEAD^{tree}")
            tag_object = git("rev-parse", TAG)
            for run in self.doc["runs"].values():
                run.update(head_sha=commit, tree=tree)
                run["integration"].update(checkout_sha=commit, checkout_tree=tree)
            args = argparse.Namespace(tag=TAG, commit=commit, pr_number=99)
            folder = repo / "assets"
            folder.mkdir()
            flow.bundle_files(args, tree, tag_object, self.doc["runs"], repo, folder)
            # Release evidence and checksum manifests must use identical LF bytes
            # on Windows and POSIX; verification must not normalize CRLF.
            for filename in ("verification.json", "SHA256SUMS"):
                raw = (folder / filename).read_bytes()
                self.assertTrue(raw.endswith(b"\n"))
                self.assertNotIn(b"\r", raw)
            self.assertEqual(bundle.verify(folder, TAG, repo)["commit"], commit)
            git("tag", "-d", TAG)
            git("tag", TAG)
            with self.assertRaisesRegex(ValueError, "annotated"):
                bundle.verify(folder, TAG, repo)

    def test_unsound_evidence_rejected(self):
        for mutate in (
            lambda d: d.update(tree="e" * 40),
            lambda d: d.update(tag_object="e" * 40),
            lambda d: d.update(schema="new"),
            lambda d: d["runs"]["tag_dispatch"].update(event="push"),
            lambda d: d["runs"]["tag_dispatch"].update(head_sha=PR_COMMIT),
            lambda d: d["runs"]["tag_dispatch"]["integration"].update(skipped=False),
            lambda d: d["runs"]["tag_dispatch"]["integration"].update(run=0),
            lambda d: d["runs"]["tag_dispatch"]["integration"].update(checkout_tree="e" * 40),
            lambda d: d["runs"]["tag_dispatch"]["jobs"].pop(),
            lambda d: d["runs"].update(tag_push=d["runs"].pop("tag_dispatch")),
        ):
            doc = copy.deepcopy(self.doc)
            mutate(doc)
            with self.assertRaises(ValueError):
                self.check(doc)


class PublicationBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.args = argparse.Namespace(tag=TAG, commit=COMMIT, pr_number=99)

    def test_tag_is_create_only_and_explicit_dispatch(self):
        with patch.object(flow, "preflight"), patch.object(flow, "ref", return_value={
            "object": {"sha": COMMIT},
        }), patch.object(flow, "annotated_tag"), patch.object(flow, "api", side_effect=[
            None, {"sha": TAG_OBJECT}, {}, None,
        ]) as api:
            flow.prepare(self.args, TREE)
        self.assertEqual([c.args[0] for c in api.call_args_list], [
            f"{flow.BASE}/git/ref/tags/{TAG}", f"{flow.BASE}/git/tags", f"{flow.BASE}/git/refs",
            f"{flow.BASE}/actions/workflows/tests.yml/dispatches",
        ])
        self.assertEqual(api.call_args_list[-1].kwargs["body"], {"ref": TAG})
        with patch.object(flow, "preflight", side_effect=ValueError("bad run")), patch.object(flow, "api") as api:
            with self.assertRaises(ValueError):
                flow.prepare(self.args, TREE)
            api.assert_not_called()

    def test_failed_draft_download_blocks_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            notes = repo / "docs" / "releases" / f"{TAG}.md"
            notes.parent.mkdir(parents=True)
            notes.write_text("Canonical notes\n")
            with patch.object(flow, "annotated_tag", return_value=TAG_OBJECT), \
                    patch.object(flow.archive, "resolve_commit", return_value=COMMIT), \
                    patch.object(flow.archive, "_git", return_value=TAG_OBJECT.encode()), \
                    patch.object(flow, "preflight", return_value={}), \
                    patch.object(flow, "bundle_files", return_value=[]), \
                    patch.object(flow, "api", return_value={"id": 5, "draft": True}) as api, \
                    patch.object(flow, "release_state", return_value={"assets": []}), \
                    patch.object(flow, "download_bundle", side_effect=ValueError("bad download")):
                with self.assertRaises(ValueError):
                    flow.publish(self.args, repo, TREE)
                self.assertTrue(all(c.kwargs.get("method") != "PATCH" for c in api.call_args_list))

    def test_already_published_exact_release_is_verified_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            notes = repo / "docs" / "releases" / f"{TAG}.md"
            notes.parent.mkdir(parents=True)
            notes.write_text("Canonical notes\n")
            with patch.object(flow, "annotated_tag", return_value=TAG_OBJECT), \
                    patch.object(flow.archive, "resolve_commit", return_value=COMMIT), \
                    patch.object(flow.archive, "_git", return_value=TAG_OBJECT.encode()), \
                    patch.object(flow, "preflight", return_value={}), \
                    patch.object(flow, "bundle_files", return_value=[]), \
                    patch.object(flow, "find_release", return_value={"id": 5, "draft": False}), \
                    patch.object(flow, "release_state", return_value={"assets": []}) as state, \
                    patch.object(flow, "download_bundle") as download, \
                    patch.object(flow, "api") as api:
                flow.publish(self.args, repo, TREE)
                api.assert_not_called()
                self.assertIs(state.call_args.kwargs["draft"], False)
                self.assertIs(download.call_args.kwargs["public"], True)

    def test_draft_asset_snapshot_detects_replacement(self):
        old = {"assets": [{"id": 1, "name": "verification.json", "size": 2,
                           "digest": "sha256:old", "state": "uploaded"}]}
        new = {"assets": [{**old["assets"][0], "id": 2, "digest": "sha256:new"}]}
        self.assertNotEqual(flow.asset_snapshot(old), flow.asset_snapshot(new))

    def test_partial_draft_discovery_is_read_only(self):
        draft = {"id": 7, "tag_name": TAG, "draft": True}
        with patch.object(flow, "api", side_effect=[None, [draft]]) as api:
            self.assertEqual(flow.find_release(TAG), draft)
            self.assertEqual(len(api.call_args_list), 2)

    def test_public_retry_is_bounded_and_only_transport(self):
        opener = Mock()
        url = f"{flow.REPO}/releases/download/{TAG}/verification.json"
        opener.open.side_effect = urllib.error.HTTPError(url, 404, "not ready", {}, None)
        with patch.object(flow.time, "sleep") as sleep, self.assertRaises(urllib.error.HTTPError):
            flow.public_download(opener, url)
        self.assertEqual(opener.open.call_count, 5)
        self.assertEqual(sleep.call_count, 4)

    def test_draft_asset_wrong_size_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "verification.json"
            asset = {"id": 1, "name": path.name, "state": "uploaded", "size": 3}
            with patch.object(flow, "temporary_download", return_value=b"bad!"):
                with self.assertRaises(ValueError):
                    flow.download_asset(asset, path, public=False, tag=TAG)
                self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
