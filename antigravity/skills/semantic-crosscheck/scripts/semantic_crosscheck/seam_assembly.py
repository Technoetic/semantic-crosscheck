"""Cross-stage seam assembly continuity and expected gate receipt verification.

Selectively adapts the compositional seam-matching verifier
(``BUILD/check_assembly.py``) and exact expected-output receipt verifier
(``BUILD/check_gate_log.py`` / ``final/EXPECTED_GATE_LINES.tsv``) from
``google-research/symmetric-q-stability-lean`` (Apache-2.0). Original Python
standard library implementation; no external code is copied or bundled.

Emits opaque symbol IDs, check statuses and counts only — never raw values,
SQL text or local paths.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from . import result_contract, shacl_check, sql_anti_cheat
from .result import inputs_fingerprint

SCHEMA_VERSION = 1
MAX_RESULT_BYTES = 4 * 1024 * 1024
_PIPELINE_ORDER = ("build", "reason", "cube", "verify")
_FINGERPRINT_KEYS = ("config_sha256", "engine_sha256", "gold_sha256", "revision_query_sha256")
_DEFAULT_FORBIDDEN_LOG = (
    re.compile(r"^\S+:\d+:\d+:\s*error\b", re.I),
    re.compile(r"^(?:[A-Z0-9_]+_GATE(?:_TEST)?:\s*(?:FAIL|ERROR)\b|(?:FAIL|ERROR)\s*:)"),
    re.compile(r"^Traceback \(most recent call last\):"),
)


def _parse_iso(stamp: Any) -> datetime | None:
    """Parse an offset-aware ISO-8601 timestamp; reject naive timestamps fail-closed."""
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    text = stamp.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt


def _read_stage_doc(out_dir: Path, stage: str) -> tuple[dict[str, Any] | None, str]:
    stage_dir = out_dir / stage
    result_file = stage_dir / "result.json"
    if (
        sql_anti_cheat.is_link_or_reparse(out_dir)
        or sql_anti_cheat.is_link_or_reparse(stage_dir, check_ancestors=False)
        or sql_anti_cheat.is_link_or_reparse(result_file, check_ancestors=False)
    ):
        return None, "symlink_refused"
    if not result_file.is_file():
        return None, "missing"
    try:
        with result_file.open("rb") as stream:
            raw_bytes = stream.read(MAX_RESULT_BYTES + 1)
        if len(raw_bytes) > MAX_RESULT_BYTES or b"\0" in raw_bytes:
            return None, "invalid_result"
        raw = raw_bytes.decode("utf-8")
        doc = result_contract.decode_result(raw, expected_stage=stage)
        return doc, "ok"
    except (OSError, UnicodeDecodeError, result_contract.ResultContractError):
        return None, "invalid_result"


def _check_ids_of(doc: dict[str, Any]) -> set[str]:
    return {c["id"] for c in doc.get("checks", ()) if isinstance(c, dict) and isinstance(c.get("id"), str)}


def _extract_symbols(ids: set[str], prefix_segments: tuple[str, ...]) -> set[str]:
    out: set[str] = set()
    head = ":".join(prefix_segments) + ":"
    for cid in ids:
        if cid.startswith(head):
            tail = cid[len(head):]
            if tail and ":" not in tail:
                out.add(tail)
    return out


def _required_pipeline_stages(cfg: Any) -> tuple[str, ...]:
    if cfg is None:
        return ()
    has_ont = bool(getattr(cfg, "ontology", None) is not None and getattr(cfg.ontology, "hierarchy", ""))
    need_reason = has_ont or bool(getattr(cfg, "shapes", ()))
    return ("build", "reason", "cube", "verify") if need_reason else ("build", "cube", "verify")


def _check_causal_timestamps(docs: dict[str, dict[str, Any]]) -> list[str]:
    issues: list[str] = []
    deps = (
        ("build", "reason"),
        ("build", "cube"),
        ("build", "verify"),
        ("cube", "verify"),
    )
    for upstream, downstream in deps:
        if upstream not in docs or downstream not in docs:
            continue
        up_fin = _parse_iso(docs[upstream].get("finished_at"))
        dn_start = _parse_iso(docs[downstream].get("started_at"))
        if up_fin is None or dn_start is None:
            issues.append(f"unparseable_timestamp:{upstream}->{downstream}")
        elif dn_start < up_fin:
            issues.append(f"non_monotonic:{upstream}->{downstream}")
    return issues


def _check_input_fingerprints(cfg: Any, docs: dict[str, dict[str, Any]]) -> list[str]:
    mismatches: list[str] = []
    live_fp = inputs_fingerprint(cfg) if cfg is not None else None
    fingerprints: dict[str, dict[str, Any]] = {}
    for stage in sorted(docs):
        inp = docs[stage].get("inputs")
        if not isinstance(inp, dict) or not inp:
            if live_fp is not None:
                mismatches.append(f"missing_inputs:{stage}")
            continue
        fingerprints[stage] = {k: inp[k] for k in _FINGERPRINT_KEYS if k in inp}
        if live_fp is not None:
            for key in ("config_sha256", "engine_sha256"):
                if key in live_fp and inp.get(key) != live_fp[key]:
                    mismatches.append(f"live_fingerprint_mismatch:{key}:{stage}")
            if stage == "verify" and "gold_sha256" in live_fp and inp.get("gold_sha256") != live_fp["gold_sha256"]:
                mismatches.append("live_fingerprint_mismatch:gold_sha256:verify")
            if "revision_query_sha256" in live_fp and inp.get("revision_query_sha256") != live_fp["revision_query_sha256"]:
                mismatches.append(f"live_fingerprint_mismatch:revision_query_sha256:{stage}")

    if len(fingerprints) >= 2:
        stages = sorted(fingerprints)
        anchor_stage = stages[0]
        anchor = fingerprints[anchor_stage]
        for stage in stages[1:]:
            for key in _FINGERPRINT_KEYS:
                if key in anchor and key in fingerprints[stage] and anchor[key] != fingerprints[stage][key]:
                    mismatches.append(f"fingerprint_mismatch:{key}:{anchor_stage}!={stage}")
    return mismatches


def verify_seam_assembly(cfg: Any, out_dir: Path) -> dict[str, Any]:
    """Verify symbol-for-symbol seam continuity across build -> reason / cube -> verify."""
    docs: dict[str, dict[str, Any]] = {}
    stage_states: dict[str, str] = {}
    for stage in _PIPELINE_ORDER:
        doc, state = _read_stage_doc(out_dir, stage)
        stage_states[stage] = state
        if doc is not None:
            docs[stage] = doc

    missing_seams: list[str] = []
    extra_seams: list[str] = []
    structural_errors: list[str] = []

    for stage, state in stage_states.items():
        if state in ("symlink_refused", "invalid_result"):
            structural_errors.append(f"{stage}:{state}")

    required_stages = _required_pipeline_stages(cfg)
    for stage in required_stages:
        if stage not in docs:
            missing_seams.append(f"missing_required_stage:{stage}")

    has_ontology = bool(cfg is not None and getattr(cfg, "ontology", None) is not None and cfg.ontology.hierarchy)
    ont_hierarchy = cfg.ontology.hierarchy if has_ontology else ""
    cfg_shapes = {s.id for s in cfg.shapes} if cfg is not None else None
    cfg_hierarchies = set(cfg.hierarchies) if cfg is not None else None
    cfg_golds = {g.id for g in cfg.gold} if cfg is not None else None
    cfg_defined = {d.name for d in cfg.ontology.defined} if has_ontology else set()

    build_ids = _check_ids_of(docs["build"]) if "build" in docs else set()
    reason_ids = _check_ids_of(docs["reason"]) if "reason" in docs else set()
    verify_ids = _check_ids_of(docs["verify"]) if "verify" in docs else set()

    build_shapes = _extract_symbols(build_ids, ("shape",))
    build_closures = _extract_symbols(build_ids, ("closure",))
    reason_shacl = _extract_symbols(reason_ids, ("shacl",))
    reason_closures = _extract_symbols(reason_ids, ("v5", "closure"))
    reason_defined = _extract_symbols(reason_ids, ("v5", "defined"))
    verify_v1 = _extract_symbols(verify_ids, ("v1",))
    verify_oracles = _extract_symbols(verify_ids, ("v3", "closure_oracle"))

    if cfg_shapes is not None and "build" in docs:
        for sid in sorted(cfg_shapes - build_shapes):
            missing_seams.append(f"build_missing_shape:{sid}")
        for sid in sorted(build_shapes - cfg_shapes):
            extra_seams.append(f"build_undeclared_shape:{sid}")

    if cfg_hierarchies is not None and "build" in docs:
        for hid in sorted(cfg_hierarchies - build_closures):
            missing_seams.append(f"build_missing_closure:{hid}")
        for hid in sorted(build_closures - cfg_hierarchies):
            extra_seams.append(f"build_undeclared_closure:{hid}")

    # Cross-stage seam: build -> reason
    if "build" in docs and "reason" in docs:
        expected_owl_closures = ({ont_hierarchy} if has_ontology else set()) if cfg is not None else build_closures
        for hid in sorted(expected_owl_closures - reason_closures):
            missing_seams.append(f"reason_missing_v5_closure:{hid}")
        for hid in sorted(reason_closures - expected_owl_closures):
            extra_seams.append(f"reason_undeclared_v5_closure:{hid}")
        if cfg is not None:
            planned_shacl = {s.id for s in shacl_check.plan(cfg)[0]}
            for sid in sorted(planned_shacl - reason_shacl):
                missing_seams.append(f"reason_missing_shacl:{sid}")
        for sid in sorted(reason_shacl - build_shapes):
            if sid != "meta":
                extra_seams.append(f"reason_undeclared_shacl:{sid}")
        if has_ontology:
            for dname in sorted(cfg_defined - reason_defined):
                missing_seams.append(f"reason_missing_v5_defined:{dname}")
            for dname in sorted(reason_defined - cfg_defined):
                extra_seams.append(f"reason_undeclared_v5_defined:{dname}")

    # Cross-stage seam: build/config -> verify
    if "verify" in docs:
        if cfg_golds is not None:
            for gid in sorted(cfg_golds - verify_v1):
                missing_seams.append(f"verify_missing_v1:{gid}")
            for gid in sorted(verify_v1 - cfg_golds):
                extra_seams.append(f"verify_undeclared_v1:{gid}")
        expected_closures = build_closures if "build" in docs else (cfg_hierarchies or set())
        for hid in sorted(expected_closures - verify_oracles):
            missing_seams.append(f"verify_missing_closure_oracle:{hid}")
        for hid in sorted(verify_oracles - expected_closures):
            extra_seams.append(f"verify_undeclared_closure_oracle:{hid}")

    timestamp_issues = _check_causal_timestamps(docs)
    fingerprint_issues = _check_input_fingerprints(cfg, docs)

    if not docs:
        structural_errors.append("no_pipeline_stage_results")

    passed = not (missing_seams or extra_seams or structural_errors or timestamp_issues or fingerprint_issues)
    return {
        "schema_version": SCHEMA_VERSION,
        "passed": passed,
        "stages_present": sorted(docs),
        "stage_states": stage_states,
        "missing_seams": missing_seams,
        "extra_seams": extra_seams,
        "timestamp_issues": timestamp_issues,
        "fingerprint_issues": fingerprint_issues,
        "structural_errors": structural_errors,
    }


def verify_expected_gate_lines(
    log_text: str,
    expected_lines: tuple[str, ...] | list[str],
    *,
    rc: int = 0,
    forbidden_patterns: tuple[re.Pattern[str], ...] = _DEFAULT_FORBIDDEN_LOG,
) -> dict[str, Any]:
    """Verify a tool/gate stdout receipt against pinned expected lines in order (no truncation/reordering)."""
    problems: list[str] = []
    if rc != 0:
        problems.append(f"nonzero_exit_code:{rc}")
    if not expected_lines:
        problems.append("empty_expected_lines")
    lines = [ln.rstrip("\r") for ln in log_text.splitlines()]
    if not lines:
        problems.append("empty_receipt_log")
    for idx, ln in enumerate(lines, 1):
        for pat in forbidden_patterns:
            if pat.search(ln):
                problems.append(f"forbidden_marker_line:{idx}")
                break

    # Match expected_lines as an ordered subsequence (preserving order and duplicate multiplicity).
    cursor = 0
    missing_expected: list[int] = []
    for exp_idx, want in enumerate(expected_lines):
        found_at = -1
        for pos in range(cursor, len(lines)):
            if lines[pos] == want:
                found_at = pos
                break
        if found_at < 0:
            missing_expected.append(exp_idx)
        else:
            cursor = found_at + 1
    if missing_expected:
        problems.append(f"missing_expected_lines:{len(missing_expected)}")
    return {
        "schema_version": SCHEMA_VERSION,
        "passed": not problems,
        "lines_observed": len(lines),
        "expected_count": len(expected_lines),
        "missing_expected_indices": missing_expected,
        "problems": problems,
    }
