"""Repository-owned, exact-source GitHub release preparation and publication.

Only run from the main-branch manual release workflows. All authority is the
job-scoped GitHub token; recorded evidence is fetched from GitHub, not supplied
as assertions by the dispatcher. No tags or assets are overwritten.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

if __package__:
    from .verify_release_bundle import REPO, V2_SCHEMA, EXPECTED_JOBS, INTEGRATION_JOB, verify
    from . import build_release_zip as archive
else:
    from verify_release_bundle import REPO, V2_SCHEMA, EXPECTED_JOBS, INTEGRATION_JOB, verify
    import build_release_zip as archive

SLUG = "Technoetic/semantic-crosscheck"
BASE = f"repos/{SLUG}"
WORKFLOW = ".github/workflows/tests.yml"
SOURCE_RE = re.compile(r"^integration source: commit=([0-9a-f]{40}) tree=([0-9a-f]{40})$")
STATS_RE = re.compile(r"^integration tests: run=([1-9][0-9]*), skipped=0, failures=0, errors=0$")
RAN_RE = re.compile(r"^Ran ([1-9][0-9]*) tests? in [0-9]+(?:\.[0-9]+)?s$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\d(?:\.\d+)?Z ")
MAX_ASSET = 100 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value), "invalid commit/tree SHA")
    return value


def number(value):
    require(type(value) is int and value > 0, "invalid numeric GitHub identifier")
    return value


def gh(endpoint, *, method="GET", body=None, accept=None, file=None, content_type=None, missing=False):
    command = ["gh", "api", "--method", method, endpoint]
    if accept:
        command += ["--header", f"Accept: {accept}"]
    if content_type:
        command += ["--header", f"Content-Type: {content_type}"]
    data = None
    if body is not None:
        command += ["--input", "-"]
        data = json.dumps(body).encode()
    if file is not None:
        command += ["--input", str(file)]
    result = subprocess.run(command, input=data, capture_output=True, timeout=180)
    if result.returncode:
        if missing and b"(HTTP 404)" in result.stderr:
            return None
        # The API error may contain arbitrary remote content. Don't print it.
        raise RuntimeError(f"GitHub API request failed: {method} {endpoint}")
    return result.stdout


def api(endpoint, **kwargs):
    raw = gh(endpoint, **kwargs)
    return json.loads(raw) if raw else None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Inspect GitHub's temporary-download redirect before making another request."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def temporary_download(endpoint):
    """Obtain the exact GitHub log or asset bytes, never forwarding the job token.

    GitHub may respond with bytes or with an expiring HTTPS Location. Fetch a
    fresh Location for each bounded retry. Never print signed URLs or bodies.
    """
    require(re.fullmatch(rf"{BASE}/(?:actions/jobs/[1-9][0-9]*/logs|releases/assets/[1-9][0-9]*)",
                         endpoint), "unexpected authenticated download endpoint")
    # Logs and binary release assets have different documented media types.
    # Logs reject octet-stream (HTTP 415); assets require it for raw bytes.
    accept = ("application/vnd.github+json" if endpoint.endswith("/logs")
              else "application/octet-stream")
    token = os.environ.get("GH_TOKEN")
    require(token, "repository workflow token missing")
    opener = urllib.request.build_opener(NoRedirect())
    for attempt in range(3):
        stage = "GitHub API"
        status = None
        try:
            request = urllib.request.Request(f"https://api.github.com/{endpoint}", headers={
                "Authorization": f"Bearer {token}", "Accept": accept,
                "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "semantic-crosscheck-release",
            })
            try:
                with opener.open(request, timeout=60) as response:
                    return bounded_download(response)
            except urllib.error.HTTPError as exc:
                if exc.code not in (301, 302, 303, 307, 308):
                    raise
                with exc:
                    location = exc.headers.get("Location", "")
                parts = urlsplit(location)
                require(parts.scheme == "https" and parts.hostname
                        and not parts.username and not parts.password and not parts.fragment,
                        "invalid temporary download location")
            stage = "temporary download"
            # An entirely new request intentionally carries no Authorization.
            with opener.open(urllib.request.Request(location, headers={
                "User-Agent": "semantic-crosscheck-release",
            }), timeout=60) as response:
                return bounded_download(response)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            retry = status in (429, 500, 502, 503, 504) or (
                stage == "temporary download" and status in (403, 404, 410)
            )
            if not retry:
                raise RuntimeError(f"{stage} failed: HTTP {status}") from None
        except (urllib.error.URLError, TimeoutError):
            pass
        if attempt < 2:
            time.sleep(3)
    raise RuntimeError(f"{stage} failed after retries: HTTP {status or 'transport error'}")


def bounded_download(response):
    raw = response.read(MAX_ASSET + 1)
    require(len(raw) <= MAX_ASSET, "download exceeds size limit")
    return raw


def ref(endpoint):
    return api(f"{BASE}/git/ref/{endpoint}")


def get_tree(commit):
    return sha(api(f"{BASE}/git/commits/{sha(commit)}")["tree"]["sha"])


def parse_log(raw, tree):
    """Require exactly one actual integration summary, unittest OK and source receipt."""
    lines = [TIMESTAMP_RE.sub("", line).strip() for line in raw.decode("utf-8").splitlines()]
    sources = [m.groups() for line in lines if (m := SOURCE_RE.fullmatch(line))]
    stats = [int(m[1]) for line in lines if (m := STATS_RE.fullmatch(line))]
    ran = [int(m[1]) for line in lines if (m := RAN_RE.fullmatch(line))]
    require(len(sources) == 1 and sources[0][1] == tree, "integration checked-out tree mismatch/missing")
    require(len(stats) == 1 and ran == stats and lines.count("OK") == 1,
            "missing or contradictory no-skip unittest log evidence")
    source_index = lines.index(f"integration source: commit={sources[0][0]} tree={tree}")
    stats_index = lines.index(f"integration tests: run={stats[0]}, skipped=0, failures=0, errors=0")
    ran_index = next(i for i, line in enumerate(lines) if RAN_RE.fullmatch(line))
    require(source_index < ran_index < lines.index("OK") < stats_index, "unexpected integration log order")
    return {"run": stats[0], "skipped": 0, "failures": 0, "errors": 0,
            "checkout_sha": sources[0][0], "checkout_tree": tree}


def matches_repo(data):
    return data["full_name"].lower() == SLUG.lower()


def validate_run(run_id, event, branch, commit, tree, workflow_id):
    run_id = number(run_id)
    run = api(f"{BASE}/actions/runs/{run_id}")
    require(run["id"] == run_id and run["workflow_id"] == workflow_id
            and run["path"].split("@", 1)[0] == WORKFLOW
            and run["name"] == "Tests" and run["event"] == event
            and run["head_branch"] == branch and run["head_sha"] == commit
            and run["status"] == "completed" and run["conclusion"] == "success"
            and matches_repo(run["head_repository"]) and matches_repo(run["repository"])
            and run["html_url"] == f"{REPO}/actions/runs/{run_id}", "unexpected or unsuccessful Tests run")
    attempt = number(run["run_attempt"])
    data = api(f"{BASE}/actions/runs/{run_id}/jobs?filter=latest&per_page=100")
    jobs = data["jobs"]
    require(data["total_count"] == len(jobs) == len(EXPECTED_JOBS)
            and {j["name"] for j in jobs} == EXPECTED_JOBS
            and all(j["run_id"] == run_id and j["head_sha"] == commit
                    and j["status"] == "completed" and j["conclusion"] == "success" for j in jobs),
            "incomplete or unexpected Tests jobs")
    integration = next(j for j in jobs if j["name"] == INTEGRATION_JOB)
    require(any(s["name"] == "Unit and integration tests (no skips)" and s["conclusion"] == "success"
                for s in integration["steps"]), "integration test step missing or unsuccessful")
    log = temporary_download(f"{BASE}/actions/jobs/{number(integration['id'])}/logs")
    result = parse_log(log, tree)
    if event != "pull_request":
        require(result["checkout_sha"] == commit, "integration checkout commit mismatch")
    # Reruns may retain successful jobs from earlier attempts. Preserve their actual IDs/attempts.
    recorded_jobs = [
        {"id": number(j["id"]), "name": j["name"], "conclusion": j["conclusion"],
         "run_attempt": number(j["run_attempt"])} for j in sorted(jobs, key=lambda j: j["name"])
    ]
    require(len({j["id"] for j in recorded_jobs}) == len(jobs)
            and all(j["run_attempt"] <= attempt for j in recorded_jobs), "invalid job attempt evidence")
    current = api(f"{BASE}/actions/runs/{run_id}")
    require(current["run_attempt"] == attempt and current["status"] == "completed"
            and current["conclusion"] == "success", "Tests rerun started during verification")
    return {"id": run_id, "run_attempt": attempt, "event": event, "ref": branch,
            "workflow": WORKFLOW, "head_sha": commit, "tree": tree, "conclusion": "success",
            "url": run["html_url"], "jobs": recorded_jobs, "integration": result}


def verify_main(tag, commit, repo):
    require(re.fullmatch(r"v\d+\.\d+\.\d+", tag), "expected stable tag")
    sha(commit)
    require(os.environ.get("GITHUB_REPOSITORY", "").lower() == SLUG.lower()
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_SHA") == commit
            and archive.resolve_commit(repo, "HEAD") == commit
            and ref("heads/main")["object"]["sha"] == commit, "main source does not match the requested SHA")
    require(archive.resolve_version(repo, commit) == tag[1:], "tag differs from source version")
    require((repo / "docs" / "releases" / f"{tag}.md").is_file(), "canonical release notes missing")
    return get_tree(commit)


def preflight(args, tree):
    pr = api(f"{BASE}/pulls/{number(args.pr_number)}")
    require(pr["number"] == args.pr_number and pr["merged"] is True
            and pr["merge_commit_sha"] == args.commit and pr["base"]["ref"] == "main"
            and matches_repo(pr["base"]["repo"]) and matches_repo(pr["head"]["repo"]),
            "PR is not the merged source of this release")
    pr_commit = sha(pr["head"]["sha"])
    require(get_tree(pr_commit) == tree, "merged PR head and release trees differ")
    workflow = api(f"{BASE}/actions/workflows/tests.yml")
    require(workflow["path"] == WORKFLOW and workflow["state"] == "active", "Tests workflow unavailable")
    workflow_id = number(workflow["id"])
    runs = {
        "pull_request": validate_run(args.pr_run, "pull_request", pr["head"]["ref"], pr_commit, tree, workflow_id),
        "main_push": validate_run(args.main_run, "push", "main", args.commit, tree, workflow_id),
    }
    if hasattr(args, "tag_run"):
        runs["tag_dispatch"] = validate_run(args.tag_run, "workflow_dispatch", args.tag, args.commit, tree, workflow_id)
    require(len({r["id"] for r in runs.values()}) == len(runs), "duplicate Tests runs")
    return runs


def annotated_tag(tag, commit):
    data = ref(f"tags/{tag}")
    require(data["ref"] == f"refs/tags/{tag}" and data["object"]["type"] == "tag",
            "release tag is not annotated")
    object_id = sha(data["object"]["sha"])
    tag_object = api(f"{BASE}/git/tags/{object_id}")
    require(tag_object["sha"] == object_id and tag_object["tag"] == tag
            and tag_object["object"]["type"] == "commit" and tag_object["object"]["sha"] == commit,
            "release tag points to a different commit")
    return object_id


def prepare(args, tree):
    preflight(args, tree)
    require(ref("heads/main")["object"]["sha"] == args.commit, "main moved")
    # Never replace an immutable ref. A safe rerun can dispatch an already-created exact annotated tag.
    existing = api(f"{BASE}/git/ref/tags/{args.tag}", missing=True)
    if existing is None:
        tagged = api(f"{BASE}/git/tags", method="POST", body={
            "tag": args.tag, "message": f"Semantic Crosscheck {args.tag}",
            "object": args.commit, "type": "commit",
            "tagger": {"name": "github-actions[bot]",
                       "email": "41898282+github-actions[bot]@users.noreply.github.com",
                       "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        })
        api(f"{BASE}/git/refs", method="POST",
            body={"ref": f"refs/tags/{args.tag}", "sha": sha(tagged["sha"])})
    annotated_tag(args.tag, args.commit)
    api(f"{BASE}/actions/workflows/tests.yml/dispatches", method="POST", body={"ref": args.tag})
    print(f"Annotated tag {args.tag} checked; explicitly dispatched Tests on this tag.")


def bundle_files(args, tree, tag_object, runs, repo, folder):
    name = f"semantic-crosscheck-{args.tag[1:]}.zip"
    build = archive.build_release_zip(repo, f"refs/tags/{args.tag}", folder / name,
                                      source_date_epoch=archive.commit_epoch(repo, args.commit))
    evidence = {
        "schema": V2_SCHEMA, "repository": REPO, "release": args.tag, "commit": args.commit,
        "tree": tree, "tag_object": tag_object, "pr_number": args.pr_number,
        "archive": {k: build[k] for k in ("sha256", "files", "bytes", "source_date_epoch")},
        "runs": runs,
    }
    proof = folder / "verification.json"
    proof.write_bytes((json.dumps(evidence, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    paths = [folder / name, proof, folder / "SHA256SUMS"]
    paths[-1].write_bytes("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in paths[:2]
    ).encode("ascii"))
    verify(folder, args.tag, repo)
    return paths


def release_state(release_id, args, body, *, draft):
    doc = api(f"{BASE}/releases/{number(release_id)}")
    require(doc["id"] == release_id and doc["tag_name"] == args.tag
            and doc["target_commitish"] in (args.commit, "main")
            and doc["name"] == f"semantic-crosscheck {args.tag}"
            and doc["body"] == body and doc["draft"] is draft and doc["prerelease"] is False,
            "release state or canonical metadata mismatch")
    return doc


def public_download(opener, url):
    """A new public release may take seconds to propagate; retry transport only."""
    for attempt in range(5):
        try:
            with opener.open(url, timeout=60) as response:
                return response.read(MAX_ASSET + 1)
        except urllib.error.HTTPError as exc:
            if exc.code not in (404, 429, 500, 502, 503, 504) or attempt == 4:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
        time.sleep(5)
    raise RuntimeError("public asset download did not complete")


def find_release(tag):
    # The tag endpoint may not find an existing draft. Check the authenticated
    # release listing as well, preserving a partial draft for safe retries.
    existing = api(f"{BASE}/releases/tags/{tag}", missing=True)
    if existing is not None:
        return existing
    for page in range(1, 21):
        releases = api(f"{BASE}/releases?per_page=100&page={page}")
        matches = [release for release in releases if release["tag_name"] == tag]
        require(len(matches) <= 1, "duplicate release tag")
        if matches:
            return matches[0]
        if len(releases) < 100:
            return None
    raise ValueError("release listing exceeds review limit")


def download_asset(asset, target, *, public, tag):
    asset_id = number(asset["id"])
    require(asset["name"] == target.name and asset["state"] == "uploaded"
            and 0 < asset["size"] <= MAX_ASSET, "unexpected release asset")
    if public:
        url = f"{REPO}/releases/download/{tag}/{target.name}"
        require(asset["browser_download_url"] == url, "unexpected public asset URL")
        # This deliberately has no GitHub credentials, and rejects non-HTTPS redirects.
        class HttpsRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                require(newurl.startswith("https://"), "insecure public download redirect")
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        opener = urllib.request.build_opener(HttpsRedirect())
        raw = public_download(opener, url)
    else:
        raw = temporary_download(f"{BASE}/releases/assets/{asset_id}")
    require(len(raw) == asset["size"], "downloaded asset size mismatch")
    target.write_bytes(raw)


def download_bundle(doc, paths, folder, args, repo, *, public):
    assets = doc["assets"]
    require(len(assets) == len(paths) and {a["name"] for a in assets} == {p.name for p in paths},
            "unexpected release asset set")
    for path in paths:
        asset = next(a for a in assets if a["name"] == path.name)
        downloaded = folder / path.name
        download_asset(asset, downloaded, public=public, tag=args.tag)
        require(hashlib.sha256(downloaded.read_bytes()).digest() == hashlib.sha256(path.read_bytes()).digest(),
                "downloaded bytes differ from the approved bundle")
    verify(folder, args.tag, repo)


def asset_snapshot(doc):
    return sorted((a["id"], a["name"], a["size"], a.get("digest"), a["state"])
                  for a in doc["assets"])


def publish(args, repo, tree):
    tag_object = annotated_tag(args.tag, args.commit)
    require(archive.resolve_commit(repo, f"refs/tags/{args.tag}") == args.commit
            and archive._git(repo, "rev-parse", f"refs/tags/{args.tag}").decode().strip() == tag_object,
            "local annotated tag mismatch")
    runs = preflight(args, tree)
    body = (repo / "docs" / "releases" / f"{args.tag}.md").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        paths = bundle_files(args, tree, tag_object, runs, repo, folder)
        existing = find_release(args.tag)
        if existing is None:
            existing = api(f"{BASE}/releases", method="POST", body={
                "tag_name": args.tag, "target_commitish": args.commit, "name": f"semantic-crosscheck {args.tag}",
                "body": body, "draft": True, "prerelease": False,
            })
        release_id = number(existing["id"])
        if existing["draft"] is False:
            # Publication may have succeeded before a transient readback error.
            # Only exact-source, exact-byte read-only re-verification is allowed.
            with tempfile.TemporaryDirectory() as public_dir:
                download_bundle(release_state(release_id, args, body, draft=False), paths,
                                Path(public_dir), args, repo, public=True)
            print(f"Existing public release verified without mutation: {REPO}/releases/tag/{args.tag}")
            return
        doc = release_state(release_id, args, body, draft=True)
        require(len(doc["assets"]) == len({a["name"] for a in doc["assets"]})
                and {a["name"] for a in doc["assets"]} <= {p.name for p in paths},
                "existing draft has unrelated assets")
        # Safe retry: keep exact existing bytes, never replace an asset.
        with tempfile.TemporaryDirectory() as retry:
            for path in paths:
                asset = next((a for a in doc["assets"] if a["name"] == path.name), None)
                if asset is not None:
                    target = Path(retry) / path.name
                    download_asset(asset, target, public=False, tag=args.tag)
                    require(target.read_bytes() == path.read_bytes(), "existing draft asset differs")
                else:
                    content_type = "application/zip" if path.suffix == ".zip" else "application/octet-stream"
                    gh(f"https://uploads.github.com/{BASE}/releases/{release_id}/assets?name={path.name}",
                       method="POST", file=path, content_type=content_type)
        with tempfile.TemporaryDirectory() as draft_dir:
            verified_draft = release_state(release_id, args, body, draft=True)
            download_bundle(verified_draft, paths, Path(draft_dir), args, repo, public=False)
        require(ref("heads/main")["object"]["sha"] == args.commit
                and annotated_tag(args.tag, args.commit) == tag_object,
                "main or tag changed before publication")
        # A completed rerun may supersede evidence between building and publishing.
        require(preflight(args, tree) == runs, "CI evidence changed before publication")
        require(ref("heads/main")["object"]["sha"] == args.commit
                and annotated_tag(args.tag, args.commit) == tag_object,
                "main or tag changed during final verification")
        require(asset_snapshot(release_state(release_id, args, body, draft=True))
                == asset_snapshot(verified_draft), "verified draft assets changed before publication")
        api(f"{BASE}/releases/{release_id}", method="PATCH", body={"draft": False})
        with tempfile.TemporaryDirectory() as public_dir:
            download_bundle(release_state(release_id, args, body, draft=False), paths,
                            Path(public_dir), args, repo, public=True)
        print(f"Public release verified: {REPO}/releases/tag/{args.tag}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="operation", required=True)
    for command in ("prepare", "publish"):
        sub = subs.add_parser(command)
        sub.add_argument("--tag", required=True)
        sub.add_argument("--commit", required=True)
        sub.add_argument("--pr-number", type=int, required=True)
        sub.add_argument("--pr-run", type=int, required=True)
        sub.add_argument("--main-run", type=int, required=True)
        if command == "publish":
            sub.add_argument("--tag-run", type=int, required=True)
    args = parser.parse_args()
    try:
        tree = verify_main(args.tag, args.commit, archive.ROOT)
        if args.operation == "prepare":
            prepare(args, tree)
        else:
            publish(args, archive.ROOT, tree)
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Release step failed closed: {exc}\n")


if __name__ == "__main__":
    main()
