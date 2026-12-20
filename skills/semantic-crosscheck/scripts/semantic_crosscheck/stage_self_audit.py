"""self-audit diagnostic stage: falsification, AST assert check, SQL anti-cheat and seam check (v0.52.0).

Exercises semantic-crosscheck's own verification gates offline without mutating
any tracked file, scans gold SQL and shape predicates for forbidden/restricted
tokens outside comments and strings, and verifies cross-stage seam continuity.
Never emits raw SQL text, row values or local filesystem paths.
"""

from __future__ import annotations

from pathlib import Path

from . import constraints, disagreement, seam_assembly, self_audit, shacl_preflight, sql_anti_cheat
from .result import EXIT_CONFIG, Result, StageError

_REVISIT_FILE_LIMIT = 16 * 1024 * 1024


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
    revisit_before = getattr(args, "revisit_before", None)
    revisit_after = getattr(args, "revisit_after", None)
    control_balance = getattr(args, "control_balance", None)
    repr_audit = getattr(args, "representation_audit", None)
    query_prov = getattr(args, "query_provenance", None)
    fail_on_reg = bool(getattr(args, "fail_on_regression", False))
    if (allowlist or allow_sha) and not anti_cheat:
        raise StageError("self-audit: --allowlist and --allowlist-sha256 require --sql-anti-cheat", EXIT_CONFIG)
    if allow_sha and not allowlist:
        raise StageError("self-audit: --allowlist-sha256 requires --allowlist", EXIT_CONFIG)
    if bool(revisit_before) != bool(revisit_after):
        raise StageError("self-audit: --revisit-before and --revisit-after must be passed together", EXIT_CONFIG)
    if getattr(args, "fail_on_coverage_loss", False) and not revisit_before:
        raise StageError("self-audit: --fail-on-coverage-loss requires both revisit files", EXIT_CONFIG)
    if fail_on_reg and not revisit_before:
        raise StageError("self-audit: --fail-on-regression requires --revisit-before and --revisit-after", EXIT_CONFIG)
    if out is not None:
        out_path = Path(out)
        stage_dir = out_path / "self_audit"
        targets = (out_path / ".gitignore", stage_dir / "result.json", stage_dir / "result.json.part")
        for opt_name, val in (
            ("--allowlist", allowlist),
            ("--revisit-before", revisit_before),
            ("--revisit-after", revisit_after),
            ("--control-balance", control_balance),
            ("--representation-audit", repr_audit),
            ("--query-provenance", query_prov),
        ):
            if not val:
                continue
            src = Path(val)
            for target in targets:
                if _same_path(src, target):
                    raise StageError(f"self-audit: {opt_name} cannot alias stage output", EXIT_CONFIG)


def _read_revisit_json(path_str: str):
    abs_path = Path(path_str).absolute()
    if sql_anti_cheat.is_link_or_reparse(abs_path) or not abs_path.is_file():
        raise ValueError("revisit_file_unavailable")
    with abs_path.open("rb") as stream:
        raw = stream.read(_REVISIT_FILE_LIMIT + 1)
    if not raw or len(raw) > _REVISIT_FILE_LIMIT:
        raise ValueError("revisit_file_size_limit")
    return constraints.decode_json(raw.decode("utf-8"))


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
    run_shacl_preflight = bool(getattr(args, "shacl_preflight", False))
    revisit_before = getattr(args, "revisit_before", None)
    revisit_after = getattr(args, "revisit_after", None)
    run_revisit = bool(revisit_before and revisit_after)
    control_balance_path = getattr(args, "control_balance", None)
    repr_audit_path = getattr(args, "representation_audit", None)
    query_prov_path = getattr(args, "query_provenance", None)
    if not (
        run_falsify
        or run_anti_cheat
        or run_seam
        or run_shacl_preflight
        or run_revisit
        or control_balance_path
        or repr_audit_path
        or query_prov_path
    ):
        run_falsify = True

    if run_anti_cheat and cfg is None:
        raise StageError("self-audit: --sql-anti-cheat requires --config", EXIT_CONFIG)
    if run_shacl_preflight and cfg is None:
        raise StageError("self-audit: --shacl-preflight requires --config", EXIT_CONFIG)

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

    if run_shacl_preflight:
        preflight = shacl_preflight.analyze_shapes(cfg)
        res.add(
            "self_audit:shacl_preflight",
            "pass" if preflight["passed"] else "fail",
            "shapes",
            shapes_analyzed=preflight["shapes_analyzed"],
            unsatisfiable_count=preflight["unsatisfiable_count"],
            pair_cycle_count=preflight["pair_cycle_count"],
            subsumed_count=preflight["subsumed_count"],
            duplicate_count=preflight["duplicate_count"],
            unsatisfiable=preflight["unsatisfiable"],
            pair_cycles=preflight["pair_cycles"],
            subsumed=preflight["subsumed"],
            duplicates=preflight["duplicates"],
        )
        res.not_proven.append(
            "self-audit: SHACL static preflight checks numeric bound intervals and property-pair inequality "
            "cycles offline; it does not evaluate arbitrary custom sql_violation predicates or external RDF shapes"
        )

    if run_revisit:
        try:
            before_doc = _read_revisit_json(revisit_before)
            after_doc = _read_revisit_json(revisit_after)
            diff_res = disagreement.revisit_diff(before_doc, after_doc)
        except (OSError, UnicodeError, ValueError, TypeError):
            res.add("self_audit:revisit_diff", "error", "", reason="invalid_revisit_json")
        else:
            if diff_res["status"] == "invalid_input":
                res.add("self_audit:revisit_diff", "error", "", reason="invalid_revisit_schema")
            else:
                fail_reg = bool(getattr(args, "fail_on_regression", False))
                require_coverage = bool(getattr(args, "fail_on_coverage_loss", False))
                if (fail_reg and diff_res["regressed"]) or (require_coverage and diff_res["coverage_lost"]):
                    status = "fail"
                elif require_coverage and diff_res["coverage_mode"] != "effective":
                    status = "not_run"
                    res.next_safe_action = "supply two report.json files with counted_as for every recorded stage"
                else:
                    status = "pass"
                res.add(
                    "self_audit:revisit_diff",
                    status,
                    "",
                    diff_status=diff_res["status"],
                    regressed=diff_res["regressed"],
                    new_findings_revealed=diff_res["new_findings_revealed"],
                    counts=diff_res["counts"],
                    coverage_mode=diff_res["coverage_mode"],
                    coverage_lost=diff_res["coverage_lost"][:20],
                    coverage_restored=diff_res["coverage_restored"][:20],
                    excluded=diff_res["excluded"][:20],
                    revealed=diff_res["revealed"][:20],
                    appeared=diff_res["appeared"][:20],
                    vanished=diff_res["vanished"][:20],
                    changed=diff_res["changed"][:20],
                )

    if control_balance_path:
        try:
            cb_doc = _read_revisit_json(control_balance_path)
            cb_res = disagreement.control_balance_audit(cb_doc)
        except (OSError, UnicodeError, ValueError, TypeError, ArithmeticError):
            res.add("self_audit:control_balance", "error", "", reason="invalid_control_balance_json")
        else:
            cb_st = cb_res["status"]
            if cb_st == "undetermined":
                status = "error"
            elif cb_st == "underpowered":
                status = "not_run"
            elif cb_st == "balanced":
                status = "pass"
            else:
                status = "fail"
            cb_detail = {k: v for k, v in cb_res.items() if k != "status"}
            res.add("self_audit:control_balance", status, "", audit_status=cb_st, **cb_detail)

    if repr_audit_path:
        try:
            rp_doc = _read_revisit_json(repr_audit_path)
            rp_res = disagreement.representation_provenance_audit(rp_doc)
        except (OSError, UnicodeError, ValueError, TypeError, ArithmeticError):
            res.add("self_audit:representation_provenance", "error", "", reason="invalid_representation_json")
        else:
            rp_st = rp_res["status"]
            status = "pass" if rp_st == "healthy" else ("error" if rp_st == "invalid_input" else "fail")
            rp_detail = {k: v for k, v in rp_res.items() if k != "status"}
            res.add("self_audit:representation_provenance", status, "", audit_status=rp_st, **rp_detail)

    if query_prov_path:
        try:
            qp_doc = _read_revisit_json(query_prov_path)
            qp_res = disagreement.query_provenance_audit(qp_doc)
        except (OSError, UnicodeError, ValueError, TypeError, ArithmeticError):
            res.add("self_audit:query_provenance", "error", "", reason="invalid_query_provenance_json")
        else:
            qp_st = qp_res["status"]
            status = "pass" if qp_st == "verified" else ("error" if qp_st == "undetermined" else "fail")
            qp_detail = {k: v for k, v in qp_res.items() if k != "status"}
            res.add("self_audit:query_provenance", status, "", audit_status=qp_st, **qp_detail)

    return res
