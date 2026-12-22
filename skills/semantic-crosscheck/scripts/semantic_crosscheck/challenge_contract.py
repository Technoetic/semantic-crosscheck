"""v0.62.0 opt-in independent challenge contract (openai-bsd untrusted export).

``[challenge]`` pins a human-authored ``challenge.toml`` (schema_version 1) by
SHA-256. The challenge file declares, independently of any produced artifact,
the allowed assumption codes, the allowed dependency whitelist and the expected
gold statement (columns/types/nullability/key/member map).

``sxc.py challenge build --config FILE --out DIR [--catalog SNAPSHOT.json]``
derives the expected check-id statement from the configuration declarations
only and writes ``challenge/challenge.json`` and its dependency manifest.
``sxc.py challenge verify`` (default) treats stage results and reports as
untrusted and emits ``challenge:sources``, ``challenge:statement``,
``challenge:assumptions``, ``challenge:dependencies`` and ``challenge:manifest``.
``sxc.py challenge manifest`` re-snapshots the observed dependency manifest and
reports added/removed/changed counts.

Offline, standard library only, no network call, no new runtime dependency.
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
import tomllib
from pathlib import Path

from . import config as config_mod
from . import signature
from .result import EXIT_CONFIG, Result, StageError, inputs_fingerprint

CHALLENGE_FORMAT = "sxc-challenge/v1"
CHALLENGE_LIMIT = 1024 * 1024
DEPENDENCY_NAMES = ("postgres", "cube", "node", "java", "hermit", "pyshacl", "owlrl", "jena", "elk", "oxigraph",
                    "shacl", "purrdf", "pg8000", "pglast", "z3")
_PIN_FILES = ("requirements/core.txt", "requirements/reason.txt", "requirements/witness.txt",
              "requirements/sql-structure.txt")
_PIN_NAMES = {"pg8000": "pg8000", "owlrl": "owlrl", "pyshacl": "pyshacl", "pyoxigraph": "oxigraph",
              "purrdf": "purrdf", "z3-solver": "z3", "pglast": "pglast"}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _err(msg: str, ref: str = "challenge"):
    raise StageError(f"crosscheck.toml [{ref}]: {msg}", EXIT_CONFIG)


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _sha(value) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _sha_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_spec_bytes(path: Path, label: str = "challenge spec") -> bytes:
    try:
        st = path.lstat()
    except OSError:
        raise StageError(f"challenge: {label} unreadable", EXIT_CONFIG)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > CHALLENGE_LIMIT:
        raise StageError(f"challenge: {label} must be a plain regular file within the size limit", EXIT_CONFIG)
    try:
        return path.read_bytes()
    except OSError:
        raise StageError(f"challenge: {label} unreadable", EXIT_CONFIG)


def parse_challenge(raw: bytes, cfg=None) -> dict:
    try:
        doc = tomllib.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        _err("challenge.toml is malformed TOML")
    if not isinstance(doc, dict) or set(doc) - {"schema_version", "allowed_assumptions", "dependencies", "statement"}:
        _err("challenge.toml has an unknown top-level key (allowed: schema_version, allowed_assumptions, "
             "dependencies, statement)")
    if doc.get("schema_version") != 1 or isinstance(doc.get("schema_version"), bool):
        _err("challenge.toml schema_version must be 1")
    from .report import ASSUMPTION_CODES
    allowed = doc.get("allowed_assumptions", [])
    if not isinstance(allowed, list) or any(not isinstance(a, str) for a in allowed) or len(set(allowed)) != len(allowed):
        _err("challenge allowed_assumptions must be a list of distinct assumption codes")
    unknown = [a for a in allowed if a not in ASSUMPTION_CODES]
    if unknown:
        _err("challenge allowed_assumptions names an unknown assumption code")
    deps = doc.get("dependencies", [])
    if not isinstance(deps, list):
        _err("challenge dependencies must be an array of tables ([[dependencies]])")
    parsed_deps, seen = [], set()
    for i, item in enumerate(deps):
        ref = f"challenge.dependencies[{i}]"
        if not isinstance(item, dict) or set(item) - {"name", "version", "sha256"} or "name" not in item:
            _err("needs name and optional version, sha256", ref)
        name = item["name"]
        if not isinstance(name, str) or name not in DEPENDENCY_NAMES or name in seen:
            _err("name must be a unique dependency from the closed list", ref)
        seen.add(name)
        version = item.get("version", "")
        pin = item.get("sha256", "")
        if not isinstance(version, str) or not isinstance(pin, str):
            _err("version and sha256 must be strings", ref)
        if pin and not _SHA256.fullmatch(pin):
            _err("sha256 must be 64 lowercase hexadecimal digits", ref)
        parsed_deps.append({"name": name, "version": version, "sha256": pin})
    statement = doc.get("statement", {})
    if not isinstance(statement, dict) or set(statement) - {"gold"}:
        _err("challenge statement must be a [statement] table with [[statement.gold]] entries")
    gold_entries = statement.get("gold", [])
    if not isinstance(gold_entries, list):
        _err("challenge statement.gold must be an array of tables")
    parsed_gold, seen_ids = [], set()
    gold_ids = {g.id for g in cfg.gold} if cfg is not None else set()
    for i, item in enumerate(gold_entries):
        ref = f"challenge.statement.gold[{i}]"
        if not isinstance(item, dict) or set(item) - {"id", "key", "columns", "member_map"} or not {"id", "key", "columns"} <= set(item):
            _err("needs id, key and columns (and optional member_map)", ref)
        gid = item["id"]
        if not isinstance(gid, str) or gid in seen_ids or (gold_ids and gid not in gold_ids):
            _err("id must name a unique configured gold id", ref)
        seen_ids.add(gid)
        key = item["key"]
        if not isinstance(key, list) or not key or any(not isinstance(k, str) for k in key):
            _err("key must be a non-empty list of column names", ref)
        cols = item["columns"]
        if not isinstance(cols, list) or not cols:
            _err("columns must be a non-empty list", ref)
        norm_cols = []
        for col in cols:
            if not isinstance(col, dict) or set(col) != {"name", "type", "nullable"}:
                _err("each column needs exactly name, type and nullable", ref)
            if not isinstance(col["name"], str) or not col["name"].strip() or not isinstance(col["type"], str):
                _err("column name and type must be strings", ref)
            if type(col["nullable"]) is not bool:
                _err("column nullable must be a boolean", ref)
            norm_cols.append({"name": col["name"], "type": col["type"], "nullable": col["nullable"]})
        member_map = item.get("member_map", {})
        if not isinstance(member_map, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                                   for k, v in member_map.items()):
            _err("member_map must map gold columns to Cube members", ref)
        parsed_gold.append({"id": gid, "key": list(key), "columns": norm_cols, "member_map": dict(member_map)})
    return {"schema_version": 1, "allowed_assumptions": list(allowed), "dependencies": parsed_deps,
            "statement": {"gold": parsed_gold}}


def load_challenge(cfg) -> tuple[bytes, dict]:
    if cfg is None or getattr(cfg, "challenge", None) is None:
        raise StageError("challenge: [challenge] (spec and sha256) is not configured in crosscheck.toml", EXIT_CONFIG)
    path = cfg.base_dir() / cfg.challenge.spec
    raw = _read_spec_bytes(path)
    if _sha_bytes(raw) != cfg.challenge.sha256:
        raise StageError("challenge: challenge spec sha256 does not match [challenge] sha256", EXIT_CONFIG)
    return raw, parse_challenge(raw, cfg)


def _repo_requirements() -> dict:
    root = Path(__file__).resolve().parents[4]
    found = {}
    for rel in _PIN_FILES:
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            m = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9][0-9A-Za-z.+!-]*)", line)
            if m and m.group(1).lower() in _PIN_NAMES:
                found[_PIN_NAMES[m.group(1).lower()]] = m.group(2)
    return found


def _strict_doc(path: Path) -> dict | None:
    try:
        st = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > 16 * 1024 * 1024:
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
    return doc if isinstance(doc, dict) else None


def observed_dependencies(cfg, out) -> list[dict]:
    """Observed dependency pins: config-pinned Cube, requirement pins and recorded runtime components."""
    deps = {}
    deps["cube"] = {"name": "cube", "version": config_mod.CUBE_VERSION, "sha256": ""}
    pins = _repo_requirements()
    for name, version in pins.items():
        deps[name] = {"name": name, "version": version, "sha256": ""}
    out = Path(out)
    for stage in ("build", "reason", "cube", "verify"):
        doc = _strict_doc(out / stage / "result.json")
        if not doc:
            continue
        runtime = doc.get("runtime_evidence") if isinstance(doc.get("runtime_evidence"), dict) else {}
        components = runtime.get("components") if isinstance(runtime.get("components"), dict) else {}
        pg = components.get("postgres")
        if isinstance(pg, dict):
            for side in pg.values():
                if isinstance(side, dict) and isinstance(side.get("server_version_num"), int):
                    deps["postgres"] = {"name": "postgres", "version": str(side["server_version_num"]), "sha256": ""}
        node = components.get("node_version")
        if isinstance(node, str) and node:
            deps["node"] = {"name": "node", "version": node, "sha256": ""}
        java = components.get("java_version")
        if isinstance(java, str) and java:
            deps["java"] = {"name": "java", "version": java, "sha256": ""}
        hermit = components.get("hermit")
        if isinstance(hermit, dict):
            deps["hermit"] = {"name": "hermit", "version": "", "sha256": str(hermit.get("jar_sha256", ""))}
        cube = components.get("cube")
        if isinstance(cube, dict) and isinstance(cube.get("cube_version"), str):
            deps["cube"] = {"name": "cube", "version": cube["cube_version"], "sha256": ""}
    return [deps[name] for name in sorted(deps)]


def manifest_doc(cfg, out) -> dict:
    rows = observed_dependencies(cfg, out)
    return {"format": "sxc-dependency-manifest/v1", "schema_version": 1, "dependencies": rows}


def manifest_diff(stored: list, current: list) -> dict:
    def index(rows):
        return {r.get("name"): (str(r.get("version", "")), str(r.get("sha256", "")))
                for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str)}
    before, after = index(stored), index(current)
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(n for n in set(before) & set(after) if before[n] != after[n])
    return {"added": len(added), "removed": len(removed), "changed": len(changed),
            "added_ids": added[:10], "removed_ids": removed[:10], "changed_ids": changed[:10]}


def expected_statement(cfg) -> dict:
    """Config-derived expected check ids and allowed prefixes (never read from artifacts)."""
    required = {}
    for g in cfg.gold:
        required.setdefault("verify", []).append(f"v1:{g.id}")
    for h in sorted(cfg.hierarchies):
        required.setdefault("build", []).append(f"closure:{h}")
    for sh in sorted(cfg.shapes, key=lambda s: s.id):
        required.setdefault("build", []).append(f"shape:{sh.id}")
        required.setdefault("reason", []).append(f"shacl:{sh.id}")
    prefixes = ["v2:", "v3:", "v3w:", "v4:", "scope:", "gold_evidence:", "gold_lineage:", "stage:",
                "data_revision:", "runtime_evidence:", "cube:", "owl:", "v5:", "closure_apply:", "closure:",
                "shape:", "shacl:", "rule_view:", "rule_subjects:", "reason:", "challenge:", "signature:",
                "pair:", "guardrail:", "impact:", "census:", "meta_audit:"]
    return {"required": {k: sorted(set(v)) for k, v in sorted(required.items())}, "allowed_prefixes": prefixes}


def challenge_document(cfg, raw_spec: bytes, spec: dict, out) -> dict:
    fingerprint = inputs_fingerprint(cfg)
    statement = expected_statement(cfg)
    body = {
        "format": CHALLENGE_FORMAT,
        "schema_version": 1,
        "challenge_sha256": _sha_bytes(raw_spec),
        "config_sha256": fingerprint["config_sha256"],
        "gold_sha256": fingerprint["gold_sha256"],
        "allowed_assumptions": spec["allowed_assumptions"],
        "dependencies": spec["dependencies"],
        "statement": spec["statement"],
        "expected": statement,
        "counts": {"gold": len(cfg.gold), "hierarchy": len(cfg.hierarchies), "shapes": len(cfg.shapes),
                   "required_check_ids": sum(len(v) for v in statement["required"].values())},
    }
    return {**body, "statement_sha256": _sha(body)}


def _write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, sort_keys=True, indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8", newline="\n")


def _read_results(cfg, out: Path) -> dict:
    from .result_contract import ResultContractError, validate_result
    results = {}
    for stage in ("build", "reason", "cube", "verify"):
        doc = _strict_doc(out / stage / "result.json")
        if doc is None:
            continue
        try:
            validate_result(doc, expected_stage=stage)
        except ResultContractError:
            continue
        results[stage] = doc
    return results


def statement_check(cfg, spec: dict, stored: dict | None, out: Path, snapshot: dict | None = None,
                    results_override: dict | None = None) -> dict:
    """Compare untrusted artifact check ids against the challenge's config-derived expected statement."""
    expected = (stored or {}).get("expected") or expected_statement(cfg)
    results = results_override if results_override is not None else _read_results(cfg, out)
    missing, unknown, outside = [], [], []
    required = expected.get("required", {})
    prefixes = tuple(expected.get("allowed_prefixes", ()))
    for stage, ids in required.items():
        doc = results.get(stage)
        have = {c.get("id") for c in (doc or {}).get("checks", []) if isinstance(c, dict)}
        for cid in ids:
            if cid not in have:
                missing.append(f"{stage}/{cid}")
    for stage, doc in results.items():
        for check in doc.get("checks", []):
            cid = check.get("id")
            if not isinstance(cid, str):
                continue
            in_required = cid in set(required.get(stage, []))
            if not in_required and not cid.startswith(prefixes):
                unknown.append(f"{stage}/{cid}")
            if check.get("status") == "pass" and not in_required and not cid.startswith(prefixes):
                outside.append(f"{stage}/{cid}")
    statement_gold = {g["id"]: g for g in spec.get("statement", {}).get("gold", [])}
    gold_mismatch = []
    gold_checked = 0
    if snapshot is not None:
        for g in cfg.gold:
            declared = statement_gold.get(g.id)
            entry = snapshot.get(g.id)
            if declared is None or entry is None:
                continue
            gold_checked += 1
            if not signature.statement_signature_ok(g, declared, entry):
                gold_mismatch.append(g.id)
    detail = {"expected_required": sum(len(v) for v in required.values()),
              "missing_check_id": len(missing), "missing_ids": missing[:10],
              "unknown_check_id": len(unknown), "unknown_ids": unknown[:10],
              "extra_pass_count": len(outside), "gold_signature_checked": gold_checked,
              "gold_signature_mismatch": len(gold_mismatch), "gold_signature_mismatch_ids": gold_mismatch[:10]}
    ok = not (missing or unknown or gold_mismatch)
    return {"status": "pass" if ok else "fail", **detail}


def assumptions_check(cfg, spec: dict, out: Path) -> dict:
    allowed = set(spec.get("allowed_assumptions", []))
    report_doc = _strict_doc(Path(out) / "report.json")
    active = None
    if report_doc is not None:
        policy = report_doc.get("assumption_policy")
        if isinstance(policy, dict) and isinstance(policy.get("active"), list):
            active = [a for a in policy["active"] if isinstance(a, str)]
    if active is None:
        return {"status": "not_run", "reason": "report_assumptions_unavailable", "allowed": len(allowed),
                "active": 0, "disallowed": 0}
    disallowed = sorted(set(active) - allowed)
    return {"status": "pass" if not disallowed else "fail", "allowed": len(allowed), "active": len(active),
            "disallowed": len(disallowed), "disallowed_ids": disallowed[:10]}


def dependencies_check(cfg, spec: dict, out: Path) -> dict:
    observed = observed_dependencies(cfg, out)
    declared = {d["name"]: d for d in spec.get("dependencies", [])}
    not_allowed, mismatch = [], []
    seen = set()
    for dep in observed:
        name = dep["name"]
        seen.add(name)
        want = declared.get(name)
        if want is None:
            not_allowed.append(name)
            continue
        if want.get("version") and want["version"] != dep.get("version"):
            mismatch.append(name)
        if want.get("sha256") and want["sha256"] != dep.get("sha256"):
            mismatch.append(name)
    unused = sorted(set(declared) - seen)
    ok = not (not_allowed or mismatch)
    return {"status": "pass" if ok else "fail", "observed": len(observed), "allowed": len(declared),
            "dependency_not_allowed": len(not_allowed), "not_allowed_ids": not_allowed[:10],
            "dependency_mismatch": len(mismatch), "mismatch_ids": sorted(set(mismatch))[:10],
            "unused": len(unused), "unused_ids": unused[:10]}


def prepare_run(args, out):
    return None


def run_challenge(cfg, args, out) -> Result:
    res = Result("challenge")
    out = Path(out)
    action = getattr(args, "action", None) or "verify"
    raw_spec, spec = load_challenge(cfg)
    if action == "build":
        fingerprint = inputs_fingerprint(cfg)
        snapshot = None
        catalog = getattr(args, "catalog", None)
        if catalog and Path(catalog).is_file():
            snapshot = signature.validate_snapshot(signature._strict_json(
                signature._read_bounded(Path(catalog), "catalog snapshot"), "catalog snapshot"))
        doc = challenge_document(cfg, raw_spec, spec, out)
        manifest = manifest_doc(cfg, out)
        try:
            _write_json(out / "challenge" / "challenge.json", doc)
            _write_json(out / "challenge" / "challenge.manifest.json", manifest)
            written = True
        except OSError:
            written = False
        res.inputs = {"challenge": {"action": "build", "challenge_sha256": doc["challenge_sha256"],
                                    "statement_sha256": doc["statement_sha256"]}}
        res.add("challenge:sources", "pass", "challenge", challenge_sha256=doc["challenge_sha256"],
                config_sha256=fingerprint["config_sha256"], gold_sha256=fingerprint["gold_sha256"])
        res.add("challenge:output", "pass" if written else "error", "challenge",
                reason="" if written else "challenge_unwritable", manifest_entries=len(manifest["dependencies"]))
        res.not_proven.append("challenge: build wrote the config-derived statement; run `sxc.py challenge verify` "
                              "against the stage artifacts")
        if snapshot is not None:
            res.not_proven.append("challenge: catalog snapshot accepted for signature checks")
        return res
    if action == "manifest":
        manifest = manifest_doc(cfg, out)
        try:
            _write_json(out / "challenge" / "challenge.manifest.json", manifest)
            written = True
        except OSError:
            written = False
        res.inputs = {"challenge": {"action": "manifest", "challenge_sha256": _sha_bytes(raw_spec)}}
        res.add("challenge:manifest", "pass" if written else "error", "challenge",
                entries=len(manifest["dependencies"]), added=0, removed=0, changed=0,
                **({} if written else {"reason": "manifest_unwritable"}))
        return res
    # verify (default)
    fingerprint = inputs_fingerprint(cfg)
    stored = _strict_doc(out / "challenge" / "challenge.json")
    sources_problems = []
    if stored is None:
        sources_problems.append("challenge_document_missing")
    else:
        if stored.get("format") != CHALLENGE_FORMAT or stored.get("schema_version") != 1:
            sources_problems.append("challenge_document_invalid")
        if stored.get("challenge_sha256") != cfg.challenge.sha256:
            sources_problems.append("challenge_sha256_mismatch")
        if stored.get("config_sha256") != fingerprint["config_sha256"]:
            sources_problems.append("config_changed")
        if stored.get("gold_sha256") != fingerprint["gold_sha256"]:
            sources_problems.append("gold_changed")
        if stored.get("statement_sha256") != _sha({k: v for k, v in stored.items() if k != "statement_sha256"}):
            sources_problems.append("statement_digest_mismatch")
    results = _read_results(cfg, out)
    for stage, doc in results.items():
        recorded = doc.get("inputs") if isinstance(doc.get("inputs"), dict) else {}
        if recorded.get("config_sha256") and recorded["config_sha256"] != fingerprint["config_sha256"]:
            sources_problems.append("stage_config_mismatch")
        if stage == "verify" and recorded.get("gold_sha256") and recorded["gold_sha256"] != fingerprint["gold_sha256"]:
            sources_problems.append("stage_gold_mismatch")
    res.inputs = {"challenge": {"action": "verify", "challenge_sha256": _sha_bytes(raw_spec),
                                "statement_sha256": (stored or {}).get("statement_sha256", "")}}
    res.add("challenge:sources",
            "pass" if not sources_problems else "fail", "challenge",
            challenge_sha256=_sha_bytes(raw_spec), config_sha256=fingerprint["config_sha256"],
            gold_sha256=fingerprint["gold_sha256"], mismatch_count=len(sources_problems),
            problems=sorted(set(sources_problems))[:10])
    snapshot = None
    catalog = getattr(args, "catalog", None)
    if catalog and Path(catalog).is_file():
        snapshot = signature.validate_snapshot(signature._strict_json(
            signature._read_bounded(Path(catalog), "catalog snapshot"), "catalog snapshot"))
    st = statement_check(cfg, spec, stored, out, snapshot=snapshot, results_override=results or None)
    if st["gold_signature_checked"] == 0 and spec.get("statement", {}).get("gold"):
        res.not_proven.append("challenge: no catalog snapshot was supplied; gold elaborated signatures in "
                              "statement.gold were not compared")
    res.add("challenge:statement", st.pop("status"), "challenge", **st)
    a = assumptions_check(cfg, spec, out)
    res.add("challenge:assumptions", a.pop("status"), "challenge", **a)
    if "reason" in a:
        res.not_proven.append("challenge: report assumption policy is unavailable; allowed assumptions were not "
                              "checked against an observed report")
    d = dependencies_check(cfg, spec, out)
    res.add("challenge:dependencies", d.pop("status"), "challenge", **d)
    stored_manifest = _strict_doc(out / "challenge" / "challenge.manifest.json")
    if stored_manifest is None or not isinstance(stored_manifest.get("dependencies"), list):
        res.add("challenge:manifest", "not_run", "challenge", reason="manifest_missing")
        res.not_proven.append("challenge: run `sxc.py challenge build` or `sxc.py challenge manifest` to pin the "
                              "dependency manifest")
    else:
        diff = manifest_diff(stored_manifest["dependencies"], observed_dependencies(cfg, out))
        res.add("challenge:manifest", "pass" if not (diff["added"] or diff["removed"] or diff["changed"]) else "fail",
                "challenge", **diff)
    return res


def prepare(args, out):
    return prepare_run(args, out)


def run(cfg, args, out) -> Result:
    return run_challenge(cfg, args, out)


def report_challenge_check(path: Path) -> dict:
    """Summary of a challenge/result.json attached by ``report --challenge-check FILE``."""
    doc = _strict_doc(Path(path))
    if doc is None or not isinstance(doc.get("checks"), list):
        return {"status": "fail", "reason": "challenge_result_unreadable"}
    wanted = ("challenge:sources", "challenge:statement", "challenge:assumptions", "challenge:dependencies",
              "challenge:manifest")
    checks = {}
    for check in doc["checks"]:
        if isinstance(check, dict) and check.get("id") in wanted:
            checks[check["id"]] = str(check.get("status", "error"))
    missing = [w for w in wanted if w not in checks]
    ok = not missing and all(v == "pass" for v in checks.values())
    return {"status": "pass" if ok else "fail", "checks": {w: checks.get(w, "missing") for w in wanted},
            "missing": missing, "failing": sorted(k for k, v in checks.items() if v != "pass")}


def verify_statement_check(cfg, spec: dict, verify_doc: dict) -> dict:
    """Verify-stage challenge:statement check: gold v1/scope ids and declared statement.gold vs config."""
    expected = expected_statement(cfg)
    st = statement_check(cfg, spec, {"expected": {"required": {"verify": expected["required"].get("verify", [])},
                                                 "allowed_prefixes": expected["allowed_prefixes"]}},
                         Path("."), snapshot=None, results_override={"verify": verify_doc})
    mismatch = 0
    for item in spec.get("statement", {}).get("gold", []):
        g = next((x for x in cfg.gold if x.id == item["id"]), None)
        if g is None or item["key"] != list(g.key):
            mismatch += 1
        elif item.get("member_map") and item["member_map"] != g.map:
            mismatch += 1
    if mismatch:
        st["status"] = "fail"
    st["statement_config_mismatch"] = mismatch
    return st
