"""contracts diagnostic stage: specification-lock snapshot, drift check and controlled move (v0.52.0).

Locks comment-stripped, whitespace-normalized gold SQL digests and crosscheck.toml
specification declarations into an opaque SHA-256 lock file so silent spec
weakening cannot pass undetected. Never stores or prints SQL text, row values or
raw filesystem paths.
"""

from __future__ import annotations

from pathlib import Path

from . import contracts, sql_anti_cheat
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
    """Validate mutually exclusive CLI mode flags and refuse output/input aliasing before touching files."""
    snapshot = getattr(args, "snapshot", None)
    check = getattr(args, "check", None)
    move = getattr(args, "move", None)
    modes = sum(1 for item in (snapshot, check, move) if item)
    if modes != 1:
        raise StageError("contracts: pass exactly one of --snapshot, --check, or --move", EXIT_CONFIG)
    if getattr(args, "force", False) and not snapshot:
        raise StageError("contracts: --force applies only to --snapshot", EXIT_CONFIG)
    gold_id = getattr(args, "gold_id", None)
    to_sql = getattr(args, "to_sql", None)
    if move:
        if not gold_id or not to_sql:
            raise StageError("contracts: --move requires both --gold-id and --to-sql", EXIT_CONFIG)
    elif gold_id or to_sql:
        raise StageError("contracts: --gold-id and --to-sql apply only to --move", EXIT_CONFIG)

    lock_arg = snapshot or check or move
    if not lock_arg:
        return
    lock_path = Path(lock_arg)
    protected: list[Path] = []
    if out is not None:
        out_path = Path(out)
        stage_dir = out_path / "contracts"
        protected.extend([out_path / ".gitignore", stage_dir, stage_dir / "result.json", stage_dir / "result.json.part"])
    cfg_arg = getattr(args, "config", None)
    if snapshot or move:
        if cfg_arg:
            protected.append(Path(cfg_arg))
        else:
            protected.append(Path("crosscheck.toml"))
    for target in protected:
        if _same_path(lock_path, target):
            raise StageError("contracts: lock file cannot alias configuration or stage output", EXIT_CONFIG)


def _check_snapshot_aliases(cfg, lock_path: Path) -> None:
    """Refuse overwriting crosscheck.toml or any configured gold/revision/rule/lineage source with --snapshot."""
    sources = [Path(cfg.path), *(g.sql_path(cfg) for g in cfg.gold)]
    if cfg.source.data_revision_sql_file:
        sources.append(cfg.base_dir() / cfg.source.data_revision_sql_file)
    if isinstance(cfg.verify.gold_lineage, dict) and cfg.verify.gold_lineage.get("ddl"):
        sources.append(cfg.base_dir() / cfg.verify.gold_lineage["ddl"])
    if getattr(cfg, "data_rules", None) is not None and cfg.data_rules.file:
        sources.append(cfg.data_rules.path(cfg))
    if getattr(cfg, "semantic_preflight", None) is not None:
        sources.extend(cfg.semantic_preflight.paths(cfg))
    for src in sources:
        if _same_path(lock_path, src):
            raise contracts.ContractLockError("lock file cannot overwrite configuration or source SQL")


def _graph_digest_check(res: Result, cfg) -> None:
    """The RDFC-1.0 canonical digest of the declaration graph (v0.53.0,
    contracts.graph_digest through the Oxigraph oracle). Recorded beside
    lock_sha256 for cross-tool comparison; not_run without pyoxigraph, and
    never part of the lock file or the drift verdict."""
    try:
        digest = contracts.graph_digest(cfg)
    except Exception as e:  # noqa: BLE001 - the digest is an oracle extra, never a stage failure
        res.add("contracts:graph_digest", "error", "", reason=type(e).__name__)
        return
    if digest is None:
        res.add("contracts:graph_digest", "not_run", "", reason="pyoxigraph_unavailable")
        res.not_proven.append(
            "contracts:graph_digest did not run (pyoxigraph is not installed; "
            "install requirements/reason.txt for the RDFC-1.0 declaration-graph digest)"
        )
        return
    res.add("contracts:graph_digest", "pass", "", algorithm="RDFC-1.0", graph_sha256=digest)


def run(cfg, args, _out) -> Result:
    """Execute snapshot, drift check, or controlled gold-path move."""
    if cfg is None:
        raise StageError("contracts: --config is required", EXIT_CONFIG)
    res = Result("contracts")
    setattr(res, "_suppress_paths", True)

    snapshot_arg = getattr(args, "snapshot", None)
    check_arg = getattr(args, "check", None)
    move_arg = getattr(args, "move", None)

    if snapshot_arg:
        lock_path = Path(snapshot_arg)
        try:
            _check_snapshot_aliases(cfg, lock_path)
            lock_doc = contracts.build_lock(cfg)
            contracts.write_lock(lock_path, lock_doc, force=bool(getattr(args, "force", False)))
        except (contracts.ContractLockError, sql_anti_cheat.AntiCheatError, OSError) as exc:
            reason = str(exc) if isinstance(exc, (contracts.ContractLockError, sql_anti_cheat.AntiCheatError)) else "unable to write lock file"
            res.add("contracts:snapshot", "fail", "", reason=reason)
            return res
        res.add(
            "contracts:snapshot",
            "pass",
            "",
            declarations=len(lock_doc["declarations"]),
            gold_files=len(lock_doc["gold_paths"]),
            lock_sha256=lock_doc["lock_sha256"],
        )
        _graph_digest_check(res, cfg)
        res.not_proven.append(
            "contracts: a lock pins specification digests against later drift; it does not establish that the locked "
            "business rules or gold SQL are correct"
        )
        return res

    if check_arg:
        report = contracts.verify_lock(cfg, Path(check_arg))
        res.add(
            "contracts:integrity",
            "pass" if report["integrity_ok"] else "fail",
            "",
            reason=report["reason"] if not report["integrity_ok"] else "",
            lock_sha256=report["lock_sha256"],
        )
        if report["integrity_ok"]:
            res.add(
                "contracts:drift",
                "pass" if report["passed"] else "fail",
                "",
                locked_count=report["locked_count"],
                current_count=report["current_count"],
                drifted_count=len(report["drifted"]),
                removed_count=len(report["removed"]),
                added_count=len(report["added"]),
                relocated_count=len(report["relocated_unapproved"]),
                drifted=report["drifted"],
                removed=report["removed"],
                added=report["added"],
                relocated_unapproved=report["relocated_unapproved"],
                lock_sha256=report["lock_sha256"],
                current_sha256=report["current_sha256"],
            )
        else:
            res.add("contracts:drift", "not_run", "", reason="lock_integrity_failed")
        _graph_digest_check(res, cfg)
        if not report["passed"]:
            res.next_safe_action = (
                "Inspect drifted, removed, added or relocated declarations against the approved specification lock, "
                "restore unintended edits, or re-snapshot only after review."
            )
        res.not_proven.append(
            "contracts: zero drift means the specification matches the pinned lock; it does not establish business "
            "correctness or database agreement"
        )
        return res

    # Controlled relocation (--move)
    if not move_arg:
        raise StageError("contracts: pass exactly one of --snapshot, --check, or --move", EXIT_CONFIG)
    lock_path = Path(move_arg)
    try:
        _check_snapshot_aliases(cfg, lock_path)
        moved = contracts.move_gold_in_lock(cfg, lock_path, args.gold_id, args.to_sql)
    except (contracts.ContractLockError, sql_anti_cheat.AntiCheatError, OSError) as exc:
        reason = str(exc) if isinstance(exc, (contracts.ContractLockError, sql_anti_cheat.AntiCheatError)) else "unable to update lock file"
        res.add("contracts:move", "fail", "", reason=reason)
        return res
    res.add(
        "contracts:move",
        "pass",
        "",
        gold_id=moved["gold_id"],
        previous_lock_sha256=moved["previous_lock_sha256"],
        new_lock_sha256=moved["new_lock_sha256"],
    )
    return res
