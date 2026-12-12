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


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate evidence field")
        result[key] = value
    return result


def check_evidence(doc, tag, commit, checksum):
    if (doc["repository"] != REPO or doc["release"] != tag
            or doc["commit"] != commit or doc["archive"]["sha256"] != checksum):
        raise ValueError("wrong repository, version, source or ZIP digest")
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
    check_evidence(json.loads(raw, object_pairs_hook=_unique), tag, commit, sha)
    with tempfile.TemporaryDirectory() as tmp:
        built = archive.build_release_zip(repo, commit, Path(tmp) / name,
                                          source_date_epoch=archive.commit_epoch(repo, commit))
        if sha != built["sha256"]:
            raise ValueError("archive does not match the local tag")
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
