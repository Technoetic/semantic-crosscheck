"""Result contract shared by every stage.

Each stage writes <out>/<stage>/result.json and returns an exit code:
  0 pass, 1 a check failed, 2 configuration error, 3 environment missing.
Only statistics go into results (counts, pass/fail, check ids): never row values, secrets or local paths.
A result file is replaced atomically and removed before its stage runs again, so a reader (report, an agent) never
sees a half-written verdict or an earlier verdict left behind by an interrupted run.
"""

import errno
import json
import os
import stat
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .result_contract import SCHEMA_VERSION, STATUSES, ResultContractError, decode_result

EXIT_PASS, EXIT_FAIL, EXIT_CONFIG, EXIT_ENV = 0, 1, 2, 3
MAX_APPEND_LINE_BYTES = 1024 * 1024
_APPEND_CHUNK_BYTES = 4096
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
_DARWIN_SYSTEM_SYMLINKS = {
    "/var": "private/var",
    "/tmp": "private/tmp",
    "/etc": "private/etc",
}


def _fsync_dir(directory: Path) -> None:
    """Best-effort POSIX parent-directory fsync after atomic rename (Pillai et al., OSDI 2014)."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        dir_fd = os.open(str(directory), flags)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        try:
            os.close(dir_fd)
        except OSError:
            pass


def _is_reparse_or_symlink(st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _REPARSE_FLAG)


def _is_darwin_system_root_alias(candidate: Path) -> bool:
    if sys.platform != "darwin":
        return False
    expected = _DARWIN_SYSTEM_SYMLINKS.get(str(candidate))
    if expected is None:
        return False
    try:
        return os.readlink(str(candidate)) == expected
    except OSError:
        return False


def _validate_ancestors_no_links(path: Path) -> Path:
    if ".." in path.parts:
        raise ValueError("unsafe append log parent directory")
    abs_path = Path(os.path.abspath(os.fspath(path)))
    parent = abs_path.parent
    current = Path(parent.anchor)
    for part in parent.parts[1:]:
        current = current / part
        st = os.lstat(current)
        if _is_reparse_or_symlink(st):
            if _is_darwin_system_root_alias(current):
                continue
            raise ValueError("unsafe append log parent directory")
        if not stat.S_ISDIR(st.st_mode):
            raise ValueError("unsafe append log parent directory")
    return abs_path


def last_line_end(fd: int, *, chunk_size: int = _APPEND_CHUNK_BYTES, size: int | None = None) -> int:
    """Return byte offset immediately after the last ``\\n`` in ``fd`` (or 0).

    Adapted from ``shirudo-dev/shirudo`` ``util/io.c`` (BSD-2-Clause) so
    append-only log writers can truncate crash-truncated partial trailing lines
    before appending new records.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    file_size = os.fstat(fd).st_size if size is None else size
    if file_size <= 0:
        return 0
    pos = file_size
    while pos > 0:
        step = min(chunk_size, pos)
        pos -= step
        os.lseek(fd, pos, os.SEEK_SET)
        chunks: list[bytes] = []
        remaining = step
        while remaining > 0:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        buf = b"".join(chunks)
        idx = buf.rfind(b"\n")
        if idx != -1:
            return pos + idx + 1
    return 0


def _open_checked_append_fd(path: Path, *, create: bool, mode: int = 0o600) -> tuple[int, bool]:
    path = _validate_ancestors_no_links(path)
    pre_st: os.stat_result | None
    try:
        pre_st = os.lstat(path)
    except FileNotFoundError:
        pre_st = None
    if pre_st is not None:
        if _is_reparse_or_symlink(pre_st) or not stat.S_ISREG(pre_st.st_mode) or pre_st.st_nlink > 1:
            raise ValueError("unsafe append log target")

    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    created = False
    fd = -1
    try:
        if create and pre_st is None:
            try:
                fd = os.open(os.fspath(path), flags | os.O_CREAT | os.O_EXCL, mode)
                created = True
            except FileExistsError:
                pre_st = os.lstat(path)
                if _is_reparse_or_symlink(pre_st) or not stat.S_ISREG(pre_st.st_mode) or pre_st.st_nlink > 1:
                    raise ValueError("unsafe append log target")
                fd = os.open(os.fspath(path), flags)
        else:
            fd = os.open(os.fspath(path), flags)
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or fst.st_nlink > 1:
            raise ValueError("unsafe append log target")
        if pre_st is not None and os.name != "nt" and (fst.st_ino != pre_st.st_ino or fst.st_dev != pre_st.st_dev):
            raise ValueError("append log target changed during open")
        if os.name == "nt":
            post_st = os.lstat(path)
            if _is_reparse_or_symlink(post_st) or not stat.S_ISREG(post_st.st_mode) or post_st.st_nlink > 1:
                raise ValueError("unsafe append log target")
            if fst.st_ino and post_st.st_ino:
                if fst.st_ino != post_st.st_ino:
                    raise ValueError("append log target changed during open")
                if fst.st_dev and post_st.st_dev and fst.st_dev != post_st.st_dev:
                    raise ValueError("append log target changed during open")
        return fd, created
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        raise


def _validate_append_payload(
    line: str | bytes,
    *,
    max_line_bytes: int,
    allow_empty: bool,
) -> bytes:
    if isinstance(line, str):
        raw = line.encode("utf-8")
    elif isinstance(line, (bytes, bytearray)):
        raw = bytes(line)
        raw.decode("utf-8")
    else:
        raise TypeError("line must be str or bytes")
    if not allow_empty and len(raw) == 0:
        raise ValueError("empty append line refused")
    if len(raw) > max_line_bytes:
        raise ValueError("append line exceeds max_line_bytes")
    if b"\n" in raw or b"\r" in raw or b"\x00" in raw:
        raise ValueError("append line contains embedded newline, CR, or NUL")
    return raw


def reset_append_log(path: str | Path, *, mode: int = 0o600) -> None:
    """Create or truncate ``path`` to 0 bytes fail-closed without following symlinks or hardlinks."""
    target = Path(path)
    fd, created = _open_checked_append_fd(target, create=True, mode=mode)
    try:
        os.ftruncate(fd, 0)
        os.fsync(fd)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    if created:
        _fsync_dir(target.parent)


def trim_partial_trailing_line(path: str | Path, *, create: bool = False, mode: int = 0o600) -> int:
    """Truncate any crash-truncated partial trailing line in ``path`` and return trimmed bytes."""
    target = Path(path)
    if not create and not target.exists() and not target.is_symlink():
        return 0
    fd, created = _open_checked_append_fd(target, create=create, mode=mode)
    try:
        size = os.fstat(fd).st_size
        clean_end = last_line_end(fd, size=size)
        trimmed = size - clean_end
        if trimmed > 0:
            os.ftruncate(fd, clean_end)
            os.fsync(fd)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    if created:
        _fsync_dir(target.parent)
    return trimmed


def append_line_durable(
    path: str | Path,
    line: str | bytes,
    *,
    mode: int = 0o600,
    max_line_bytes: int = MAX_APPEND_LINE_BYTES,
    allow_empty: bool = False,
    fsync_parent: bool = True,
) -> dict[str, int | bool]:
    """Durably append one complete newline-terminated line with crash-tail recovery and rollback."""
    target = Path(path)
    payload = _validate_append_payload(line, max_line_bytes=max_line_bytes, allow_empty=allow_empty)
    frame = payload + b"\n"
    fd, created = _open_checked_append_fd(target, create=True, mode=mode)
    try:
        size = os.fstat(fd).st_size
        clean_end = last_line_end(fd, size=size)
        truncated_bytes = size - clean_end
        if truncated_bytes > 0:
            os.ftruncate(fd, clean_end)
            os.fsync(fd)
        os.lseek(fd, clean_end, os.SEEK_SET)
        try:
            written = 0
            view = memoryview(frame)
            while written < len(frame):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError(errno.EIO, "short write")
                written += n
            os.fsync(fd)
        except OSError:
            try:
                os.ftruncate(fd, clean_end)
                os.fsync(fd)
            except OSError:
                pass
            raise
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    if created and fsync_parent:
        _fsync_dir(target.parent)
    return {
        "bytes_written": len(frame),
        "clean_end": clean_end,
        "truncated_bytes": truncated_bytes,
        "had_partial_tail": truncated_bytes > 0,
        "new_size": clean_end + len(frame),
        "created": created,
    }


@dataclass
class Check:
    id: str
    status: str                      # pass | fail | error | not_run
    detail: dict = field(default_factory=dict)   # counts and ids only
    config_ref: str = ""             # the crosscheck.toml entry to fix when it fails

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f"bad status {self.status}")


@dataclass
class Result:
    stage: str
    checks: list = field(default_factory=list)
    not_proven: list = field(default_factory=list)
    next_safe_action: str = ""
    started_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    finished_at: str = ""
    inputs: dict = field(default_factory=dict)   # inputs_fingerprint() of the configuration the stage ran with
    provenance: dict = field(default_factory=lambda: {"schema_version": 1, "binding": "unbound"})
    runtime_evidence: dict = field(default_factory=lambda: {"schema_version": 1, "binding": "unbound"})

    def add(self, check_id: str, status: str, config_ref: str = "", **detail) -> Check:
        c = Check(check_id, status, detail, config_ref)
        self.checks.append(c)
        return c

    @property
    def status(self) -> str:
        """Fail-closed: only an all-pass stage passes; anything not run is not a pass."""
        if not self.checks:
            return "not_run"
        states = {c.status for c in self.checks}
        if "error" in states:
            return "error"
        if "fail" in states:
            return "fail"
        if "not_run" in states:
            return "not_run"
        return "pass"

    def exit_code(self) -> int:
        return {"pass": EXIT_PASS, "fail": EXIT_FAIL, "not_run": EXIT_FAIL}.get(self.status, EXIT_FAIL)

    def to_dict(self) -> dict:
        """The result file's content. `evidence` (what verify observed about its gold queries) is not a field: it is
        written only when a stage set it, so the files of every other stage stay as they were."""
        d = asdict(self)
        d["schema_version"] = SCHEMA_VERSION
        d["status"] = self.status
        evidence = getattr(self, "evidence", None)
        if evidence is not None:
            d["evidence"] = evidence
        coverage = getattr(self, "coverage", None)
        if coverage is not None:
            d["coverage"] = coverage
        return d

    def write(self, out_dir: str | Path) -> Path:
        self.finished_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=1)
        p = Path(out_dir) / self.stage
        p.mkdir(parents=True, exist_ok=True)
        f = p / "result.json"
        # Exclusive creation avoids truncating an input hardlinked at the old
        # predictable result.json.part path. Replacement still stays atomic.
        fd, name = tempfile.mkstemp(prefix='.result-', suffix='.part', dir=p)
        part = Path(name)
        try:
            try:
                stream = os.fdopen(fd, 'w', encoding='utf-8', newline='\n')
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            with stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(part, f)
            _fsync_dir(p)
        finally:
            part.unlink(missing_ok=True)
        return f


class StageError(Exception):
    """Raised for configuration (exit 2) or environment (exit 3) problems."""

    def __init__(self, message: str, exit_code: int):
        super().__init__(message)
        self.exit_code = exit_code


def inputs_fingerprint(cfg, *, lineage_snapshot=None) -> dict:
    """SHA-256 of the configuration file and of the gold SQL files (in gold order). report compares a stage's recorded
    fingerprint with the current files, so editing crosscheck.toml or a gold query without rerunning makes the
    earlier results stale instead of letting them pass."""
    import hashlib
    from .provenance import engine_fingerprint, revision_query_fingerprint

    if cfg is None:
        return {}
    config = hashlib.sha256(Path(cfg.path).read_bytes()).hexdigest()
    gold = hashlib.sha256()
    for g in cfg.gold:
        gold.update(g.id.encode("utf-8") + b"\0")
        p = g.sql_path(cfg)
        gold.update(p.read_bytes() if p.is_file() else b"<missing>")
        gold.update(b"\0")
    if getattr(getattr(cfg, "verify", None), "gold_lineage", None) is not None:
        from . import gold_lineage
        raw, = gold_lineage.capture(cfg) if lineage_snapshot is None else lineage_snapshot
        gold.update(b"\0sxc-gold-lineage-v1\0")
        gold.update(b"missing" if raw is None else b"present\0" + raw)
    return {"config_sha256": config, "gold_sha256": gold.hexdigest(),
            "engine_sha256": engine_fingerprint(), "revision_query_sha256": revision_query_fingerprint(cfg)}


def discard(out_dir: str | Path, stage: str) -> None:
    """Remove a stage's previous result.json before the stage runs again."""
    (Path(out_dir) / stage / "result.json").unlink(missing_ok=True)


def load_result(out_dir: str | Path, stage: str) -> dict | None:
    """Validated legacy/v1 result, or None; malformed evidence raises safe ValueError."""
    f = Path(out_dir) / stage / "result.json"
    if not f.is_file():
        return None
    try:
        raw = f.read_text(encoding="utf-8")
    except UnicodeError:
        raise ResultContractError() from None
    return decode_result(raw, expected_stage=stage)


def check_status(out_dir: str | Path, stage: str, check_id: str) -> str | None:
    """Status of one check of an earlier stage ('pass', 'fail', ...), or None when absent."""
    r = load_result(out_dir, stage)
    if not r:
        return None
    for c in r.get("checks", []):
        if c.get("id") == check_id:
            return c.get("status")
    return None


def require_stage(out_dir: str | Path, stage: str) -> dict:
    """Result of a prerequisite stage; raises StageError(exit 2) when that stage has not been run."""
    r = load_result(out_dir, stage)
    if r is None:
        raise StageError(f"run `sxc.py {stage}` first (no {stage}/result.json in the output directory)", EXIT_CONFIG)
    return r


_MAX_OWN_VERDICT_BYTES = 4 * 1024 * 1024


def argv_option(argv, names: tuple[str, ...], *, option_strings: tuple[str, ...] = (), unresolved=None):
    """Extract the last value of an option in `names` from raw CLI tokens without invoking argparse."""
    tokens = list(argv or ())
    if "--" in tokens:
        tokens = tokens[:tokens.index("--")]
    found = None
    for index, token in enumerate(tokens):
        if not isinstance(token, str):
            continue
        opt, sep, val = token.partition("=")
        matched = opt in names
        if not matched and option_strings and opt.startswith("--") and len(opt) > 2:
            hits = [cand for cand in option_strings if cand.startswith(opt)]
            if len(hits) == 1 and hits[0] in names:
                matched = True
            elif len(hits) > 1 and any(h in names for h in hits):
                found = unresolved
                continue
        if matched:
            if sep:
                found = val if val else unresolved
            elif index + 1 < len(tokens) and isinstance(tokens[index + 1], str) and not tokens[index + 1].startswith("-"):
                found = tokens[index + 1]
            else:
                found = unresolved
    return found


def _is_linked(path: Path) -> bool:
    try:
        return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())
    except OSError:
        return True


def _darwin_alias(path: Path) -> bool:
    import stat as stat_mod
    import sys
    targets = {"/var": "/private/var", "/tmp": "/private/tmp"}
    if sys.platform != "darwin" or path.as_posix() not in targets:
        return False
    try:
        meta = path.lstat()
        if not stat_mod.S_ISLNK(meta.st_mode):
            return False
        expected = Path(targets[path.as_posix()])
        target = path.readlink()
        if not target.is_absolute():
            target = path.parent / target
        actual = expected.lstat()
        return (
            target == expected
            and stat_mod.S_ISDIR(actual.st_mode)
            and not bool(getattr(actual, "st_file_attributes", 0) & 0x400)
            and path.resolve(strict=True) == expected
        )
    except OSError:
        return False


def _real_existing_dir(path: Path) -> bool:
    try:
        cur = path.absolute()
        if not cur.exists() or _is_linked(cur) or not cur.is_dir():
            return False
        for parent in cur.parents:
            if _is_linked(parent) and not _darwin_alias(parent):
                return False
        return True
    except OSError:
        return False


def _protected_resolved_set(protected_paths, config_hint) -> tuple[set[Path], bytes]:
    resolved: set[Path] = set()
    items = list(protected_paths or ())
    if config_hint is not None:
        items.append(config_hint)
    candidates = []
    for item in items:
        if not item:
            continue
        candidates.append(item)
        if isinstance(item, str) and item.startswith("-") and "=" in item:
            _, _, rhs = item.partition("=")
            if rhs:
                candidates.append(rhs)
    for item in candidates:
        try:
            p = Path(item)
            resolved.add(p.resolve())
            resolved.add(p.absolute())
        except (OSError, RuntimeError, TypeError, ValueError):
            continue
    cfg_bytes = b""
    if config_hint is not None:
        try:
            cp = Path(config_hint)
            if not _is_linked(cp) and cp.is_file():
                st = cp.stat()
                if st.st_size <= _MAX_OWN_VERDICT_BYTES:
                    raw_cfg = cp.read_bytes()
                    cfg_bytes = b"\n".join(
                        line for line in raw_cfg.splitlines() if not line.lstrip().startswith(b"#")
                    )
        except OSError:
            cfg_bytes = b"result.json report.json report.md"
    return resolved, cfg_bytes


def _unlinked_regular_bytes(target: Path, protected: set[Path]) -> bytes | None:
    import stat as stat_mod
    try:
        if _is_linked(target):
            return None
        if target.resolve() in protected or target.absolute() in protected:
            return None
        st = os.lstat(target)
        if not stat_mod.S_ISREG(st.st_mode) or st.st_nlink != 1:
            return None
        if st.st_size <= 0 or st.st_size > _MAX_OWN_VERDICT_BYTES:
            return None
        return target.read_bytes()
    except OSError:
        return None


def discard_own_verdict(out_dir: str | Path | None, stage: str, *, protected_paths=(), config_hint=None) -> bool:
    """Remove <out>/<stage>/result.json only when it is an unlinked, non-aliased v1 Result receipt for `stage`."""
    if not out_dir or not stage:
        return False
    out_path = Path(out_dir)
    stage_dir = out_path / stage
    if not _real_existing_dir(out_path) or not _real_existing_dir(stage_dir):
        return False
    protected, cfg_bytes = _protected_resolved_set(protected_paths, config_hint)
    if b"result.json" in cfg_bytes:
        return False
    target = stage_dir / "result.json"
    raw = _unlinked_regular_bytes(target, protected)
    if raw is None:
        return False
    try:
        doc = json.loads(raw.decode("utf-8"))
        if not isinstance(doc, dict) or doc.get("schema_version") != SCHEMA_VERSION or doc.get("stage") != stage:
            return False
        if not isinstance(doc.get("provenance"), dict) or not isinstance(doc.get("runtime_evidence"), dict):
            return False
        decode_result(raw.decode("utf-8"), expected_stage=stage)
    except (UnicodeError, ValueError, TypeError, ResultContractError):
        return False
    try:
        target.unlink()
        return True
    except OSError:
        return False


def discard_own_report(out_dir: str | Path | None, *, protected_paths=(), config_hint=None) -> None:
    """Remove prior own report.json, report.md and report/result.json when non-aliased and unlinked."""
    if not out_dir:
        return
    out_path = Path(out_dir)
    if not _real_existing_dir(out_path):
        return
    protected, cfg_bytes = _protected_resolved_set(protected_paths, config_hint)
    if b"report.json" not in cfg_bytes:
        rj = out_path / "report.json"
        raw = _unlinked_regular_bytes(rj, protected)
        if raw is not None:
            try:
                doc = json.loads(raw.decode("utf-8"))
                req_keys = {"status", "stages", "required", "trusted_sql", "provenance", "runtime_evidence"}
                if isinstance(doc, dict) and req_keys <= set(doc):
                    rj.unlink()
            except (UnicodeError, ValueError, TypeError, OSError):
                pass
    if b"report.md" not in cfg_bytes:
        rm = out_path / "report.md"
        raw = _unlinked_regular_bytes(rm, protected)
        if raw is not None:
            try:
                txt = raw.decode("utf-8").replace("\r\n", "\n")
                if txt.startswith("# semantic-crosscheck report\n") and "\n| Stage | Status |" in txt:
                    rm.unlink()
            except (UnicodeError, OSError):
                pass
    discard_own_verdict(out_path, "report", protected_paths=protected_paths, config_hint=config_hint)
