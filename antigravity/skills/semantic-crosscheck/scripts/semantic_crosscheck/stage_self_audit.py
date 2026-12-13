"""self-audit diagnostic stage: falsification, AST assert check, SQL anti-cheat and seam check (v0.52.0).

Exercises semantic-crosscheck's own verification gates offline without mutating
any tracked file, scans gold SQL and shape predicates for forbidden/restricted
tokens outside comments and strings, and verifies cross-stage seam continuity.
Never emits raw SQL text, row values or local filesystem paths.
"""

from __future__ import annotations

from pathlib import Path

from . import seam_assembly, self_audit, sql_anti_cheat
from .result import EXIT_CONFIG, Result, StageError


def _same_path(left: Path, right: Path) -> bool:
    try:
        if left.resolve() == right.resolve():
            return True
    except OSError:
        pass
    try:
        return left.exists() and right.exists() and left.samefile(right)
    except OSError:
        return False


def prepare_run(args, out) -> None:
    """Validate CLI option combinations and refuse output aliasing before touching files."""
    allowlist = getattr(args, "allowlist", None)
    allow_sha = getattr(args, "allowlist_sha256", "")
    anti_cheat = bool(getattr(args, "sql_anti_cheat", False))
    if (allowlist or allow_sha) and not anti_cheat:
        raise StageError("self-audit: --allowlist and --allowlist-sha256 require --sql-anti-cheat", EXIT_CONFIG)
    if allow_sha and not allowlist:
        raise StageError("self-audit: --allowlist-sha256 requires --allowlist", EXIT_CONFIG)
    if allowlist and out is not None:
        allow_path = Path(allowlist)
        out_path = Path(out)
        stage_dir = out_path / "self_audit"
        for target in (out_path / ".gitignore", stage_dir / "result.json", stage_dir / "result.json.part"):
            if _same_path(allow_path, target):
                raise StageError("self-audit: --allowlist cannot alias stage output", EXIT_CONFIG)


def run(cfg, args, out) -> Result:
    """Run selected offline self-audit checks (default: --falsify + AST zero-assert check)."""
    res = Result("self_audit")
    setattr(res, "_suppress_paths", True)

    guard = self_audit.check_optimize_guard(forbid_optimize=bool(getattr(args, "forbid_optimize", False)))
    if guard["enforced"]:
        res.add(
            "self_audit:optimize_guard",
            "pass" if guard["passed"] else "fail",
            "",
            python_debug=guard["python_debug"],
            reason=guard["reason"],
        )
        if not guard["passed"]:
            res.next_safe_action = "Rerun without python -O (or unset SXC_FORBID_OPTIMIZE)."
            return res

    run_falsify = bool(getattr(args, "falsify", False))
    run_anti_cheat = bool(getattr(args, "sql_anti_cheat", False))
    run_seam = bool(getattr(args, "seam_check", False))
    if not (run_falsify or run_anti_cheat or run_seam):
        run_falsify = True

    if run_anti_cheat and cfg is None:
        raise StageError("self-audit: --sql-anti-cheat requires --config", EXIT_CONFIG)

    if run_falsify:
        falsify = self_audit.run_falsification_suite()
        res.add(
            "self_audit:falsify",
            "pass" if falsify["passed"] else "fail",
            "",
            controls_total=falsify["controls_total"],
            controls_passed=falsify["controls_passed"],
            failed_controls=falsify["failed_controls"],
        )
        ast_res = self_audit.scan_ast_no_assert()
        res.add(
            "self_audit:ast_no_assert",
            "pass" if ast_res["passed"] else "fail",
            "",
            files_scanned=ast_res["files_scanned"],
            assert_count=ast_res["assert_count"],
        )
        res.not_proven.append(
            "self-audit: negative-control falsification exercises a bounded synthetic tamper suite; passing does not "
            "exclude untested defect classes"
        )

    if run_anti_cheat:
        allow_arg = getattr(args, "allowlist", None)
        allow_sha = getattr(args, "allowlist_sha256", "") or ""
        try:
            scan = sql_anti_cheat.scan_config(
                cfg,
                allowlist_path=Path(allow_arg) if allow_arg else None,
                allowlist_sha256=allow_sha,
            )
        except sql_anti_cheat.AntiCheatError as exc:
            res.add("self_audit:sql_anti_cheat", "fail", "", reason=str(exc))
        else:
            res.add(
                "self_audit:sql_anti_cheat",
                "pass" if scan["passed"] else "fail",
                "",
                targets_scanned=scan["targets_scanned"],
                forbidden_count=scan["forbidden_count"],
                restricted_count=scan["restricted_count"],
                allowlisted_count=scan["allowlisted_count"],
                error_count=scan["error_count"],
                forbidden=scan["forbidden"],
                restricted=scan["restricted"],
                errors=scan["errors"],
                allowlist_sha256=scan["allowlist_sha256"],
            )
        res.not_proven.append(
            "self-audit: lexical SQL anti-cheat scans known forbidden and restricted tokens after comment/string "
            "stripping; it is not a full PostgreSQL parser or SQL sandbox"
        )

    if run_seam:
        seam = seam_assembly.verify_seam_assembly(cfg, Path(out))
        res.add(
            "self_audit:seam_assembly",
            "pass" if seam["passed"] else "fail",
            "",
            stages_present=seam["stages_present"],
            missing_count=len(seam["missing_seams"]),
            extra_count=len(seam["extra_seams"]),
            timestamp_issue_count=len(seam["timestamp_issues"]),
            fingerprint_issue_count=len(seam["fingerprint_issues"]),
            structural_error_count=len(seam["structural_errors"]),
            missing_seams=seam["missing_seams"],
            extra_seams=seam["extra_seams"],
            timestamp_issues=seam["timestamp_issues"],
            fingerprint_issues=seam["fingerprint_issues"],
            structural_errors=seam["structural_errors"],
        )

    return res
