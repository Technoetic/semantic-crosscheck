"""v0.62.0 opt-in paired-artifact source_id cross binding (meta-models/muse-inference).

With ``[pairs] bind = true`` every stage writes ``<stage>/source.json`` beside its artifact::

    {"format": "sxc-source-id/v1", "stage": "build", "source_id": "<sha256>",
     "artifact": "build/shapes.ttl", "artifact_sha256": "<sha256>"}

``source_id`` is the canonical SHA-256 of the configuration's input fingerprint
(config, gold SQL, engine, revision query and optional universe digest). Paired
downstream stages (``reason``, ``cube``, ``verify``) refuse to start (exit 2)
when the predecessor's recorded ``source_id`` differs from the current one or
its ``source.json`` is missing (``pair_source_missing``). ``sxc.py pairs``
re-checks every pair on disk without running a stage and discloses legacy
artifacts without a ``source.json`` as ``not_run`` / ``not_proven``.

Without ``[pairs]`` nothing is written, checked or changed. Zero new runtime
dependencies, no network call, no absolute paths in results.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from .result import EXIT_CONFIG, Result, StageError, inputs_fingerprint

SOURCE_FORMAT = "sxc-source-id/v1"
SOURCE_LIMIT = 64 * 1024
PAIR_NAMES = ("build->reason", "build->cube", "cube->verify", "gold->verify",
              "claims_lock->artifact", "challenge->verify")
PREDECESSORS = {"reason": ("build",), "cube": ("build",), "verify": ("build", "cube")}
# stage -> (logical artifact label, path relative to the output directory)
ARTIFACTS = {
    "build": ("build/shapes.ttl", "build/shapes.ttl"),
    "reason": ("reason/result.json", "reason/result.json"),
    "cube": ("cube/model.json", "cube/model.json"),
    "verify": ("verify/result.json", "verify/result.json"),
}
_HEX64 = frozenset("0123456789abcdef")


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _sha_text(value) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _valid_sha(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX64 for c in value)


def source_id_from_inputs(inputs: dict, extra: dict | None = None) -> str:
    keys = ("config_sha256", "gold_sha256", "engine_sha256", "revision_query_sha256")
    payload = {k: str(inputs.get(k, "")) for k in keys}
    if extra:
        payload["extra"] = extra
    return _sha_text(payload)


def source_id(cfg, extra: dict | None = None) -> str:
    return source_id_from_inputs(inputs_fingerprint(cfg), extra)


def _pair_enabled(cfg) -> bool:
    return cfg is not None and getattr(cfg, "pairs", None) is not None and cfg.pairs.bind is True


def _sha_file(path: Path) -> str:
    try:
        st = path.lstat()
    except OSError:
        return ""
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > 512 * 1024 * 1024:
        return ""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _write_json_atomic(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".source-", suffix=".part", dir=path.parent)
    part = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(doc, sort_keys=True, indent=1, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def write_source(cfg, out, stage: str, inputs: dict, extra: dict | None = None) -> Path | None:
    """Write the stage's ``source.json`` beside its artifact when [pairs] bind = true."""
    if not _pair_enabled(cfg) or stage not in ARTIFACTS:
        return None
    label, rel = ARTIFACTS[stage]
    artifact = Path(out) / rel
    digest = _sha_file(artifact)
    if not digest:
        return None
    doc = {"format": SOURCE_FORMAT, "stage": stage, "source_id": source_id_from_inputs(inputs, extra),
           "artifact": label, "artifact_sha256": digest}
    target = Path(out) / stage / "source.json"
    try:
        if target.is_symlink():
            return None
        _write_json_atomic(target, doc)
    except OSError:
        return None
    return target


def _strict_load(path: Path) -> dict | None:
    try:
        st = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > SOURCE_LIMIT:
        return None

    def hook(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError()
            value[key] = item
        return value

    def reject(_text):
        raise ValueError()

    try:
        doc = json.loads(path.read_bytes().decode("utf-8"), object_pairs_hook=hook, parse_constant=reject)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("format") != SOURCE_FORMAT:
        return None
    if doc.get("stage") not in ARTIFACTS or not _valid_sha(doc.get("source_id")):
        return None
    label, _rel = ARTIFACTS[doc["stage"]]
    if doc.get("artifact") != label or not _valid_sha(doc.get("artifact_sha256")):
        return None
    return doc


def _read_source(out: Path, stage: str) -> dict | None:
    return _strict_load(Path(out) / stage / "source.json")


def require_pairs(cfg, out, stage: str, extra: dict | None = None) -> None:
    """Startup refusal: a downstream pair whose predecessor source_id differs stops with exit 2."""
    if not _pair_enabled(cfg) or stage not in PREDECESSORS:
        return
    expected = source_id(cfg, extra)
    for pred in PREDECESSORS[stage]:
        name = f"{pred}->{stage}"
        path = Path(out) / pred / "source.json"
        if not path.is_file():
            raise StageError(f"pair {name}: pair_source_missing (run `sxc.py {pred}` with [pairs] bind = true "
                             "before this stage)", EXIT_CONFIG)
        doc = _strict_load(path)
        if doc is None or doc.get("stage") != pred:
            raise StageError(f"pair {name}: pair_source_invalid", EXIT_CONFIG)
        if doc.get("source_id") != expected:
            raise StageError(f"pair {name}: source_id mismatch ({expected[:12]} != {doc['source_id'][:12]})",
                             EXIT_CONFIG)


def _artifact_present(out: Path, stage: str) -> bool:
    _label, rel = ARTIFACTS[stage]
    return (Path(out) / rel).is_file()


def check_pairs(cfg, out) -> dict:
    """Count-only pair binding evaluation over the artifacts on disk (shared by the pairs diagnostic and report)."""
    out = Path(out)
    docs = {stage: _read_source(out, stage) for stage in ARTIFACTS}
    invalid = sorted(stage for stage in ARTIFACTS if docs[stage] is None
                     and (out / stage / "source.json").exists())
    present = {stage: doc for stage, doc in docs.items() if doc is not None}
    current = source_id(cfg) if cfg is not None else ""
    comparisons = 0
    mismatched = []
    if "build" in present and "reason" in present:
        comparisons += 1
        if present["build"]["source_id"] != present["reason"]["source_id"]:
            mismatched.append("build->reason")
    if "build" in present and "cube" in present:
        comparisons += 1
        if present["build"]["source_id"] != present["cube"]["source_id"]:
            mismatched.append("build->cube")
    if "cube" in present and "verify" in present:
        comparisons += 1
        if present["cube"]["source_id"] != present["verify"]["source_id"]:
            mismatched.append("cube->verify")
    if "verify" in present and current:
        comparisons += 1
        if present["verify"]["source_id"] != current:
            mismatched.append("gold->verify")
    challenge_doc = None
    challenge_path = out / "challenge" / "challenge.json"
    if getattr(cfg, "challenge", None) is not None and challenge_path.is_file():
        try:
            raw = challenge_path.read_bytes()
            if len(raw) <= 4 * 1024 * 1024:
                challenge_doc = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            challenge_doc = None
    if isinstance(challenge_doc, dict) and present.get("verify") is not None and current:
        comparisons += 1
        if (challenge_doc.get("challenge_sha256") != cfg.challenge.sha256
                or present["verify"]["source_id"] != current):
            mismatched.append("challenge->verify")
    digest_mismatch = []
    checked = 0
    for stage, doc in present.items():
        checked += 1
        _label, rel = ARTIFACTS[stage]
        actual = _sha_file(out / rel)
        if not actual or actual != doc["artifact_sha256"]:
            digest_mismatch.append(stage)
    legacy = sorted(stage for stage in ARTIFACTS if stage not in present and _artifact_present(out, stage))
    return {"present": sorted(present), "invalid": invalid, "comparisons": comparisons,
            "mismatched": sorted(mismatched), "digest_checked": checked, "digest_mismatch": sorted(digest_mismatch),
            "legacy": legacy, "current_source_id": current}


def prepare_run(args, out):
    if not getattr(args, "config", None):
        return None
    return None


def run_pairs(cfg, args, out) -> Result:
    res = Result("pairs")
    if not _pair_enabled(cfg):
        res.add("pair:source_binding", "not_run", "pairs", reason="pairs_not_enabled")
        res.add("pair:artifact_digest", "not_run", "pairs", reason="pairs_not_enabled")
        res.add("pair:legacy", "not_run", "pairs", reason="source_id_absent")
        res.not_proven.append("pairs: [pairs] bind = true is not configured; no paired artifact source_id was checked")
        res.inputs = {"pairs": {"bind": False}}
        return res
    info = check_pairs(cfg, out)
    res.inputs = {"pairs": {"bind": True}}
    if info["mismatched"] or info["invalid"]:
        status = "fail"
        reason = ""
    elif info["comparisons"] == 0:
        status, reason = "not_run", "source_id_absent"
    else:
        status, reason = "pass", ""
    detail = {"comparisons": info["comparisons"], "mismatched": len(info["mismatched"]),
              "mismatched_pairs": info["mismatched"][:10], "invalid": len(info["invalid"]),
              "invalid_stages": info["invalid"][:10], "present_stages": info["present"]}
    if reason:
        detail["reason"] = reason
    res.add("pair:source_binding", status, "pairs", **detail)
    if status == "not_run":
        res.not_proven.append("pairs: no paired source.json was found; run the stages with [pairs] bind = true "
                              "to bind source_id")
    if info["digest_mismatch"] or info["invalid"]:
        d_status = "fail"
    elif info["digest_checked"] == 0:
        d_status = "not_run"
    else:
        d_status = "pass"
    d_detail = {"artifacts": info["digest_checked"], "mismatched": len(info["digest_mismatch"]),
                "mismatched_stages": info["digest_mismatch"][:10]}
    if d_status == "not_run":
        d_detail["reason"] = "source_id_absent"
    res.add("pair:artifact_digest", d_status, "pairs", **d_detail)
    if d_status == "not_run":
        res.not_proven.append("pairs: no source.json artifact digest was observed (source_id_absent)")
    if info["legacy"]:
        res.add("pair:legacy", "not_run", "pairs", legacy_stages=info["legacy"][:10], reason="source_id_absent")
        res.not_proven.append(f"pairs: {len(info['legacy'])} artifact(s) have no source.json (source_id_absent): "
                              "legacy artifacts are not silently trusted")
    else:
        res.add("pair:legacy", "pass", "pairs", legacy_stages=[])
    # expose the shared evaluation for report --pair-check
    res.pair_info = info
    return res


def run(cfg, args, out) -> Result:
    return run_pairs(cfg, args, out)


def report_pair_check(cfg, out) -> dict:
    """Compact summary attached to report.json by ``report --pair-check``."""
    if not _pair_enabled(cfg):
        return {"status": "not_run", "reason": "pairs_not_enabled", "comparisons": 0, "mismatched": 0}
    info = check_pairs(cfg, out)
    if info["mismatched"] or info["invalid"]:
        status = "fail"
    elif info["comparisons"] == 0:
        status = "not_run"
    else:
        status = "pass"
    return {"status": status, "comparisons": info["comparisons"], "mismatched": len(info["mismatched"]),
            "mismatched_pairs": info["mismatched"][:10], "legacy_stages": info["legacy"][:10]}
