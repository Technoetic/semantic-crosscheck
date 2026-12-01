#!/usr/bin/env python3
"""Mechanical bidirectional doc-vs-code parity gate and adversarial audit report validator.

Adapted from ``shirudo-dev/shirudo`` (``.github/scripts/check-docs.sh`` and
``.agents/skills/security-audit/``, BSD-2-Clause):

1. Reverse Doc -> Code CLI parity: verifies every ``--option`` passed to
   ``sxc.py <stage>`` in fenced code blocks across user-facing docs exists in
   ``sxc.parser()`` for that stage.
2. Bidirectional ``SECURITY.md`` parity: verifies every cited repository path
   exists on disk, documented TLS/env-allowlist/limit/exit-code constants match
   live code (``db.py``, ``cube_run.py``, ``cube_client.py``, ``result.py``),
   and core security modules are backed by security tests.
3. Fail-closed ``semantic-crosscheck/security-audit-report/v1`` validation:
   five-element finding contract, mandatory self-refutation, sibling-path
   variant hunt, bidirectional claim flags, and pairwise-disjoint three-state
   coverage matrix (``read_clean`` / ``not_read`` / ``out_of_scope``).

Python standard library only (imports repo's own ``sxc`` parser and core
constants); zero network or database calls.
"""
from __future__ import annotations

import argparse
import json
import posixpath
import re
import sys
from pathlib import Path
from typing import Any


SCHEMA = "semantic-crosscheck/doc-code-parity/v1"
AUDIT_REPORT_SCHEMA = "semantic-crosscheck/security-audit-report/v1"

_FENCE_RE = re.compile(r"^([`~]{3,})([^\n]*)$")
_FLAG_RE = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]*)")
_BACKTICK_RE = re.compile(r"`([^`\s]+)`")
_SXC_CALL_RE = re.compile(r"(?:^|[\s/\\\"'])sxc\.py\s+(--[a-z][a-z0-9-]*|[a-z][a-z0-9-]*)")
_SHELL_LANGS = frozenset({"", "bash", "sh", "shell", "zsh", "text", "console", "powershell", "pwsh"})
_FINDING_FIVE_ELEMENTS = (
    "adversary_and_input",
    "guard",
    "trust_boundary",
    "broken_goal",
    "observed_result",
)
_VALID_SEVERITIES = frozenset({"blocking", "major", "minor"})
_VALID_STATUSES = frozenset({"open", "fixed"})
_VALID_VERDICTS = frozenset({"PASS", "FAIL"})
_REQUIRED_SECURITY_TESTS: tuple[tuple[str, str], ...] = (
    ("db.py", "test_security_db.py"),
    ("cube_run.py", "test_security_cube.py"),
    ("cube_install.py", "test_security_install.py"),
    ("config.py", "test_security_config.py"),
    ("result.py", "test_result_contract.py"),
)


def _load_stage_options(repo_root: Path) -> tuple[set[str], dict[str, set[str]]]:
    scripts_dir = str(repo_root / "skills" / "semantic-crosscheck" / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import sxc

    parser = sxc.parser()
    top_opts = {
        opt
        for action in parser._actions
        for opt in action.option_strings
        if opt.startswith("--")
    } | {"--help"}
    stage_opts: dict[str, set[str]] = {}
    for action in parser._actions:
        if action.dest == "stage" and isinstance(action.choices, dict):
            for stage, sub_parser in action.choices.items():
                opts = {
                    opt
                    for sub_action in sub_parser._actions
                    for opt in sub_action.option_strings
                    if opt.startswith("--")
                }
                stage_opts[str(stage)] = opts | {"--help"}
    if not stage_opts:
        raise RuntimeError("missing stage subparsers")
    return top_opts, stage_opts


def _iter_fenced_blocks(text: str) -> list[tuple[str, list[tuple[int, str]]]]:
    blocks: list[tuple[str, list[tuple[int, str]]]] = []
    open_fence: str | None = None
    open_lang = ""
    current: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if open_fence is None:
            m = _FENCE_RE.match(stripped)
            if m:
                open_fence = m.group(1)
                open_lang = m.group(2).strip().lower()
                current = []
        elif stripped.startswith(open_fence[0] * len(open_fence)) and stripped.strip(open_fence[0]) == "":
            blocks.append((open_lang, current))
            open_fence = None
            current = []
        else:
            current.append((lineno, line))
    return blocks


def _join_continuations(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    buf = ""
    start = 0
    for lineno, raw in lines:
        s = raw.strip()
        if not buf:
            if not s or s.startswith("#"):
                continue
            start = lineno
            buf = s
        else:
            buf = f"{buf} {s}"
        if buf.endswith("\\") and not buf.endswith("\\\\"):
            buf = buf[:-1].rstrip()
        else:
            out.append((start, buf))
            buf = ""
    if buf:
        out.append((start, buf))
    return out


def _active_docs(repo_root: Path) -> list[Path]:
    docs: list[Path] = []
    for rel in ("README.md", "SECURITY.md", "skills/semantic-crosscheck/SKILL.md"):
        p = repo_root / rel
        if p.is_file():
            docs.append(p)
    for folder in ("commands", "docs", "docs/reference", "skills/semantic-crosscheck/references"):
        d = repo_root / folder
        if d.is_dir():
            docs.extend(sorted(p for p in d.glob("*.md") if p.is_file()))
    return docs


def _check_fenced_segment(
    seg: str,
    rel_doc: str,
    lineno: int,
    top_opts: set[str],
    stage_opts: dict[str, set[str]],
    unknown_stages: list[dict[str, Any]],
    phantom_flags: list[dict[str, Any]],
) -> int:
    m = _SXC_CALL_RE.search(seg)
    if not m:
        return 0
    token = m.group(1)
    tail = seg[m.end():]
    if token.startswith("--"):
        for fl in (token, *_FLAG_RE.findall(tail)):
            if fl not in top_opts:
                phantom_flags.append({"doc": rel_doc, "line": lineno, "stage": "<top-level>", "flag": fl})
        return 1
    if token not in stage_opts:
        unknown_stages.append({"doc": rel_doc, "line": lineno, "stage": token})
        return 0
    found = _FLAG_RE.findall(tail)
    if not found:
        return 0
    allowed = stage_opts[token]
    for fl in found:
        if fl not in allowed:
            phantom_flags.append({"doc": rel_doc, "line": lineno, "stage": token, "flag": fl})
    return 1


def check_fenced_cli_flags(repo_root: Path) -> dict[str, Any]:
    """Verify every ``sxc.py <stage> --flag`` (and top-level flag) in fenced doc blocks exists in ``sxc.parser()``."""
    top_opts, stage_opts = _load_stage_options(repo_root)
    docs = _active_docs(repo_root)
    invocations_checked = 0
    phantom_flags: list[dict[str, Any]] = []
    unknown_stages: list[dict[str, Any]] = []

    for doc in docs:
        rel_doc = doc.relative_to(repo_root).as_posix()
        text = doc.read_text(encoding="utf-8")
        for lang, blk_lines in _iter_fenced_blocks(text):
            if lang not in _SHELL_LANGS:
                continue
            for lineno, cmd in _join_continuations(blk_lines):
                for seg in re.split(r"\s*(?:&&|\|\||;|\|)\s*", cmd):
                    invocations_checked += _check_fenced_segment(
                        seg, rel_doc, lineno, top_opts, stage_opts, unknown_stages, phantom_flags
                    )

    ok = not (phantom_flags or unknown_stages)
    return {
        "ok": ok,
        "docs_checked": len(docs),
        "invocations_checked": invocations_checked,
        "unknown_stages": unknown_stages,
        "phantom_doc_flags": phantom_flags,
    }


def _resolve_security_ref(repo_root: Path, token: str) -> bool:
    if (repo_root / token).exists():
        return True
    if token.endswith("/") and (repo_root / token.rstrip("/")).is_dir():
        return True
    if token == "native-sha256.json":
        return (repo_root / "skills" / "semantic-crosscheck" / "adapters" / "cube" / token).is_file()
    return False


def check_security_claims_parity(repo_root: Path) -> dict[str, Any]:
    """Verify bidirectional ``SECURITY.md`` threat-model <-> code constants & security tests."""
    scripts_dir = str(repo_root / "skills" / "semantic-crosscheck" / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from semantic_crosscheck import cube_client, cube_run, db, result

    sec_path = repo_root / "SECURITY.md"
    if not sec_path.is_file():
        return {"ok": False, "error": "missing_security_md"}
    sec_text = sec_path.read_text(encoding="utf-8")

    # 1. Forward: backticked repository file paths in SECURITY.md exist
    broken_paths: list[str] = []
    checked_paths = 0
    for tok in sorted(set(_BACKTICK_RE.findall(sec_text))):
        if tok.startswith(("http://", "https://", "postgresql://", "postgres://")):
            continue
        is_repo_ref = tok.startswith(("tools/", "docs/", "requirements/", ".githooks/")) or tok == "native-sha256.json"
        if not is_repo_ref:
            continue
        checked_paths += 1
        if not _resolve_security_ref(repo_root, tok):
            broken_paths.append(tok)

    # 2. Exact constant parity between SECURITY.md and live code
    missing_constants: list[str] = []
    for mode in db.SSLMODES:
        if f"`{mode}`" not in sec_text:
            missing_constants.append(f"sslmode:{mode}")
    for param in db.UNSUPPORTED_SSL:
        if f"`{param}`" not in sec_text:
            missing_constants.append(f"unsupported_ssl:{param}")
    for param in db.UNSUPPORTED_LIBPQ_SECURITY:
        if f"`{param}`" not in sec_text:
            missing_constants.append(f"unsupported_libpq_security:{param}")
    for env_var in sorted(cube_run.INHERITED_ENV_ALLOWLIST):
        if f"`{env_var}`" not in sec_text:
            missing_constants.append(f"env_allowlist:{env_var}")
    if cube_run.SQL_PLANNER_VAR not in sec_text:
        missing_constants.append(f"planner_var:{cube_run.SQL_PLANNER_VAR}")
    if f"{cube_client.DEFAULT_LIMIT:,}" not in sec_text:
        missing_constants.append(f"cube_default_limit:{cube_client.DEFAULT_LIMIT}")
    if f"exit {result.EXIT_ENV}" not in sec_text:
        missing_constants.append(f"exit_env:{result.EXIT_ENV}")

    # 3. Reverse: core security modules have dedicated test files
    missing_tests: list[str] = []
    for mod_name, test_file in _REQUIRED_SECURITY_TESTS:
        if not (repo_root / "skills" / "semantic-crosscheck" / "scripts" / "semantic_crosscheck" / mod_name).is_file():
            broken_paths.append(mod_name)
        if not (repo_root / "tests" / test_file).is_file():
            missing_tests.append(test_file)

    ok = not (broken_paths or missing_constants or missing_tests)
    return {
        "ok": ok,
        "checked_paths": checked_paths,
        "broken_security_paths": sorted(set(broken_paths)),
        "missing_constants": missing_constants,
        "missing_security_tests": missing_tests,
    }


def _nonempty_str(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _normalize_coverage_path(raw: str) -> str:
    stripped = raw.strip().replace("\\", "/")
    if not stripped:
        return ""
    norm = posixpath.normpath(stripped)
    while norm.startswith("./"):
        norm = norm[2:]
    return norm or stripped


def _parse_str_list(val: Any) -> list[str] | None:
    if not isinstance(val, list):
        return None
    out: list[str] = []
    for item in val:
        if not _nonempty_str(item):
            return None
        out.append(item.strip())
    return out


def _validate_coverage(coverage: Any, verdict: Any, errors: list[str]) -> int:
    if not isinstance(coverage, dict):
        errors.append("missing_coverage_matrix")
        return 0
    sets: dict[str, set[str]] = {}
    for bucket in ("read_clean", "not_read", "out_of_scope"):
        parsed = _parse_str_list(coverage.get(bucket))
        if parsed is None:
            errors.append(f"invalid_coverage_{bucket}")
        else:
            sets[bucket] = {_normalize_coverage_path(p) for p in parsed}
    if len(sets) != 3:
        return 0
    if verdict == "PASS" and not sets["read_clean"]:
        errors.append("pass_requires_nonempty_read_clean")
    for a, b in (("read_clean", "not_read"), ("read_clean", "out_of_scope"), ("not_read", "out_of_scope")):
        if sets[a] & sets[b]:
            errors.append(f"overlapping_coverage:{a}&{b}")
    return len(sets["read_clean"])


def _validate_findings(findings: Any, errors: list[str]) -> tuple[int, int]:
    if not isinstance(findings, list):
        errors.append("findings_must_be_list")
        return 0, 0
    open_high = 0
    for idx, item in enumerate(findings):
        if not isinstance(item, dict):
            errors.append(f"finding_{idx}_not_object")
            continue
        sev = item.get("severity")
        status = item.get("status")
        if sev not in _VALID_SEVERITIES:
            errors.append(f"finding_{idx}_invalid_severity")
        if status not in _VALID_STATUSES:
            errors.append(f"finding_{idx}_invalid_status")
        if sev in ("blocking", "major") and status == "open":
            open_high += 1
        for field in _FINDING_FIVE_ELEMENTS:
            if not _nonempty_str(item.get(field)):
                errors.append(f"finding_{idx}_missing_{field}")
        if item.get("refutation_attempted") is not True:
            errors.append(f"finding_{idx}_missing_self_refutation")
        if not _nonempty_str(item.get("refutation_summary")):
            errors.append(f"finding_{idx}_missing_refutation_summary")
        if not _parse_str_list(item.get("variant_hunt_paths")):
            errors.append(f"finding_{idx}_missing_variant_hunt_paths")
    return len(findings), open_high


def validate_audit_report(report: Any) -> dict[str, Any]:
    """Fail-closed validator for ``semantic-crosscheck/security-audit-report/v1``."""
    if not isinstance(report, dict):
        return {"ok": False, "errors": ["report_must_be_object"]}
    errors: list[str] = []
    if report.get("schema") != AUDIT_REPORT_SCHEMA:
        errors.append("invalid_schema")
    verdict = report.get("verdict")
    if verdict not in _VALID_VERDICTS:
        errors.append("invalid_verdict")
    claims = report.get("claims_checked")
    if not isinstance(claims, dict):
        errors.append("missing_claims_checked")
    else:
        if claims.get("forward_checked") is not True:
            errors.append("forward_claims_not_checked")
        if claims.get("reverse_checked") is not True:
            errors.append("reverse_claims_not_checked")
    read_clean_count = _validate_coverage(report.get("coverage"), verdict, errors)
    finding_count, open_high = _validate_findings(report.get("findings"), errors)
    if verdict == "PASS" and open_high > 0:
        errors.append("pass_with_open_blocking_or_major_finding")
    return {
        "ok": len(errors) == 0,
        "verdict": verdict if verdict in _VALID_VERDICTS else None,
        "read_clean_count": read_clean_count,
        "finding_count": finding_count,
        "open_high_severity": open_high,
        "errors": errors,
    }


def _loads_strict_json(raw: str) -> Any:
    def _no_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"duplicate_json_key:{k}")
            out[k] = v
        return out

    def _reject_const(token: str) -> Any:
        raise ValueError(f"non_finite_json_constant:{token}")

    return json.loads(raw, object_pairs_hook=_no_dups, parse_constant=_reject_const)


def run_parity_gate(repo_root: Path, *, audit_report_path: Path | None = None) -> dict[str, Any]:
    cli_res = check_fenced_cli_flags(repo_root)
    sec_res = check_security_claims_parity(repo_root)
    audit_res = None
    if audit_report_path is not None:
        try:
            parsed = _loads_strict_json(audit_report_path.read_text(encoding="utf-8"))
        except OSError as exc:
            audit_res = {"ok": False, "verdict": None, "errors": [f"invalid_audit_json:{type(exc).__name__}"]}
        except ValueError as exc:
            audit_res = {"ok": False, "verdict": None, "errors": [f"invalid_audit_json:{exc}"]}
        else:
            audit_res = validate_audit_report(parsed)
    ok = (
        cli_res["ok"]
        and sec_res["ok"]
        and (audit_res is None or (audit_res["ok"] and audit_res.get("verdict") == "PASS"))
    )
    return {
        "schema": SCHEMA,
        "status": "pass" if ok else "fail",
        "fenced_cli_parity": cli_res,
        "security_claims_parity": sec_res,
        "audit_report": audit_res,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify reverse doc-vs-code CLI parity, SECURITY.md constant parity, and audit reports."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory.",
    )
    parser.add_argument(
        "--audit-report",
        type=Path,
        default=None,
        help="Optional adversarial security audit report JSON to validate fail-closed.",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    args = parser.parse_args(argv)
    try:
        report = run_parity_gate(args.repo, audit_report_path=args.audit_report)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"schema": SCHEMA, "status": "error", "error": type(exc).__name__}))
        return 2
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        cli = report["fenced_cli_parity"]
        sec = report["security_claims_parity"]
        print(
            f"[{report['status'].upper()}] fenced_cli(invocations={cli['invocations_checked']}, "
            f"phantom={len(cli['phantom_doc_flags'])}) "
            f"security(paths={sec['checked_paths']}, broken={len(sec['broken_security_paths'])}, "
            f"missing_constants={len(sec['missing_constants'])})"
        )
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
