"""Check a downloaded release against a trusted local tag and its recorded CI results."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

if __package__:
    from . import build_release_zip as archive
else:
    import build_release_zip as archive


REPO = "https://github.com/Technoetic/semantic-crosscheck"
V2_SCHEMA = "semantic-crosscheck-release/v2"
INTEGRATION_JOB = "integration / PostgreSQL 17, HermiT, Cube, Jena, ELK, Ontop, shacl-engine, demo end to end"
EXPECTED_JOBS = ({
    f"unit / {os} / Python {python}"
    for os in ("ubuntu-latest", "windows-latest", "macos-15-intel", "macos-15")
    for python in ("3.11", "3.13")
} | {INTEGRATION_JOB, "whitespace and leak scan", "static quality checks"})


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def _positive(value):
    return type(value) is int and value > 0


def check_v2(doc, tag, commit, tree, tag_object):
    if (doc["tree"] != tree or doc["tag_object"] != tag_object
            or not _sha(tree) or not _sha(tag_object) or not _positive(doc["pr_number"])):
        raise ValueError("tag object or release tree mismatch")
    runs = doc["runs"]
    expected = {"pull_request": "pull_request", "main_push": "push", "tag_dispatch": "workflow_dispatch"}
    if set(runs) != set(expected):
        raise ValueError("unexpected release CI event set")
    ids = []
    for label, event in expected.items():
        run = runs[label]
        ids.append(run["id"])
        if (not _positive(run["id"]) or not _positive(run["run_attempt"])
                or run["event"] != event or run["workflow"] != ".github/workflows/tests.yml"
                or run["tree"] != tree or not _sha(run["head_sha"])
                or run["url"] != f"{REPO}/actions/runs/{run['id']}"
                or run["conclusion"] != "success"):
            raise ValueError("invalid CI run identity")
        if label == "pull_request":
            if not isinstance(run["ref"], str) or not run["ref"]:
                raise ValueError("missing PR ref")
        elif run["head_sha"] != commit or run["ref"] != ("main" if label == "main_push" else tag):
            raise ValueError("release job source mismatch")
        jobs = run["jobs"]
        if (len(jobs) != len(EXPECTED_JOBS) or {j["name"] for j in jobs} != EXPECTED_JOBS
                or len({j["id"] for j in jobs}) != len(jobs)
                or any(not _positive(j["id"]) or not _positive(j["run_attempt"])
                       or j["run_attempt"] > run["run_attempt"] or j["conclusion"] != "success" for j in jobs)):
            raise ValueError("incomplete CI jobs")
        stats = run["integration"]
        if (not _positive(stats["run"]) or any(type(stats[k]) is not int or stats[k] != 0
                for k in ("failures", "errors", "skipped")) or stats["checkout_tree"] != tree
                or not _sha(stats["checkout_sha"])
                or (label != "pull_request" and stats["checkout_sha"] != commit)):
            raise ValueError("incomplete integration test results")
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate CI runs")


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate evidence field")
        result[key] = value
    return result


def check_evidence(doc, tag, commit, checksum, *, tree=None, tag_object=None):
    if (doc["repository"] != REPO or doc["release"] != tag
            or doc["commit"] != commit or doc["archive"]["sha256"] != checksum):
        raise ValueError("wrong repository, version, source or ZIP digest")
    if doc.get("schema") == V2_SCHEMA:
        check_v2(doc, tag, commit, tree, tag_object)
        return
    if "schema" in doc:
        raise ValueError("unsupported release evidence schema")
    for event in ("pull_request", "main_push", "tag_push"):
        run = doc["runs"][event]
        jobs = run["jobs"]
        if event != "pull_request" and run["head_sha"] != commit:
            raise ValueError("release job source mismatch")
        if run["conclusion"] != "success" or not jobs or any(j["conclusion"] != "success" for j in jobs):
            raise ValueError("incomplete CI results")
        if not run["url"].startswith(REPO + "/actions/runs/"):
            raise ValueError("unexpected workflow repository")
        stats = run["integration"]
        if (type(stats["run"]) is not int or stats["run"] < 1
                or any(stats[k] != 0 for k in ("failures", "errors", "skipped"))):
            raise ValueError("incomplete integration test results")


def verify(folder, tag, repo=archive.ROOT):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError("expected a stable release tag")
    commit = archive.resolve_commit(repo, "refs/tags/" + tag)
    version = archive.resolve_version(repo, commit)
    if version != tag[1:]:
        raise ValueError("tag and plugin versions differ")
    name = f"semantic-crosscheck-{version}.zip"
    files = [folder / n for n in (name, "verification.json", "SHA256SUMS")]
    if any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError("release asset missing or not a regular file")
    zip_file, evidence, sums = files
    sha = hashlib.sha256(zip_file.read_bytes()).hexdigest()
    raw = evidence.read_bytes()
    expected = f"{sha}  {name}\n{hashlib.sha256(raw).hexdigest()}  verification.json\n"
    if sums.read_bytes() != expected.encode("ascii"):
        raise ValueError("invalid checksums")
    doc = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(doc, dict):
        raise ValueError("release evidence must be an object")
    tree = None
    tag_object = None
    if doc.get("schema") == V2_SCHEMA:
        ref = "refs/tags/" + tag
        if archive._git(repo, "cat-file", "-t", ref).strip() != b"tag":
            raise ValueError("v2 release tag must be annotated")
        tag_object = archive._git(repo, "rev-parse", ref).decode("ascii").strip()
        tag_header = archive._git(repo, "cat-file", "-p", tag_object).split(b"\n\n", 1)[0].splitlines()
        if (f"object {commit}".encode() not in tag_header or b"type commit" not in tag_header
                or f"tag {tag}".encode() not in tag_header):
            raise ValueError("annotated tag must directly name the release commit")
        tree = archive._git(repo, "rev-parse", commit + "^{tree}").decode("ascii").strip()
    check_evidence(doc, tag, commit, sha, tree=tree, tag_object=tag_object)
    with tempfile.TemporaryDirectory() as tmp:
        built = archive.build_release_zip(repo, commit, Path(tmp) / name,
                                          source_date_epoch=archive.commit_epoch(repo, commit))
        if sha != built["sha256"]:
            raise ValueError("archive does not match the local tag")
    if doc.get("schema") == V2_SCHEMA and any(
        type(doc["archive"][key]) is not int or doc["archive"][key] != built[key]
        for key in ("files", "bytes", "source_date_epoch")
    ):
        raise ValueError("archive metadata does not match the local tag")
    return {"tag": tag, "commit": commit, "sha256": sha, "files": built["files"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.directory, args.tag)
    except (KeyError, TypeError, ValueError, RuntimeError, OSError):
        parser.exit(1, "Release verification failed. Check the local tag and all three release files.\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
