"""Comment- and string-aware lexical SQL anti-cheating scanner with pinned allowlist.

Selectively adapts the lexical comment/string-stripping forbidden-token gate and
SHA-256-pinned allowlist design of ``google-research/symmetric-q-stability-lean``
(``scripts/scan_forbidden.py``, Apache-2.0) to PostgreSQL gold queries and shape
``sql_violation`` predicates. Original Python standard library implementation;
no external code is copied or bundled.

Emits opaque target IDs, token names, line numbers and counts only — never raw
SQL text, row values or local filesystem paths.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any

MAX_SQL_BYTES = 1024 * 1024
MAX_ALLOWLIST_BYTES = 256 * 1024
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DOLLAR_TAG_RE = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")
_IDENT_CHAR_RE = re.compile(r"[A-Za-z0-9_$]")
_QUOTED_CALL_RE = re.compile(r'"((?:[^"]|"")+)"\s*\(')
_SET_QUOTED_RE = re.compile(r'\bSET\s+"(?:[^"]|"")+"\s*(?:=|\bTO\b)', re.I)
_UNICODE_ESCAPE_RE = re.compile(r'\bU&\s*["\']', re.I)

# Always rejected in gold SQL and sql_violation predicates (never allowlistable).
# PostgreSQL recursive CTE `CYCLE col SET is_cycle USING path` uses bare
# `SET <col> USING`, so SET detection targets session/transaction/assignment forms.
# `FOR UPDATE` is kept distinct from DML `UPDATE` via negative lookbehind on `FOR `.
FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SET_SESSION", re.compile(r"\bSET\s+(?:LOCAL|SESSION|TRANSACTION|ROLE|CONSTRAINTS|TIME\s+ZONE|SEARCH_PATH|SEED)\b", re.I)),
    ("SET_ASSIGN", re.compile(r"\bSET\s+[A-Za-z_][A-Za-z0-9_.]*\s*(?:=|\bTO\b)", re.I)),
    ("SET_CONFIG", re.compile(r"\bSET_CONFIG\s*\(", re.I)),
    ("RESET", re.compile(r"\bRESET\b", re.I)),
    ("ALTER", re.compile(r"\bALTER\b", re.I)),
    ("CREATE", re.compile(r"\bCREATE\b", re.I)),
    ("DROP", re.compile(r"\bDROP\b", re.I)),
    ("INSERT", re.compile(r"\bINSERT\b", re.I)),
    ("UPDATE", re.compile(r"(?<!\bFOR\s)\bUPDATE\b", re.I)),
    ("DELETE", re.compile(r"\bDELETE\b", re.I)),
    ("MERGE", re.compile(r"\bMERGE\b", re.I)),
    ("TRUNCATE", re.compile(r"\bTRUNCATE\b", re.I)),
    ("COPY", re.compile(r"\bCOPY\b", re.I)),
    ("LOCK", re.compile(r"\bLOCK\b", re.I)),
    ("GRANT", re.compile(r"\bGRANT\b", re.I)),
    ("REVOKE", re.compile(r"\bREVOKE\b", re.I)),
    ("DO_BLOCK", re.compile(r"(?:^|;)\s*DO\b(?:\s+LANGUAGE\b|\s*(?:;|$))", re.I | re.M)),
    ("CALL", re.compile(r"\bCALL\b", re.I)),
    ("RANDOM", re.compile(r"\bRANDOM\s*\(", re.I)),
    ("RANDOM_NORMAL", re.compile(r"\bRANDOM_NORMAL\s*\(", re.I)),
    ("SETSEED", re.compile(r"\bSETSEED\s*\(", re.I)),
    ("CLOCK_TIMESTAMP", re.compile(r"\bCLOCK_TIMESTAMP\s*\(", re.I)),
    ("TIMEOFDAY", re.compile(r"\bTIMEOFDAY\s*\(", re.I)),
    ("GEN_RANDOM_UUID", re.compile(r"\bGEN_RANDOM_UUID\s*\(", re.I)),
    ("UUIDV4", re.compile(r"\bUUIDV4\s*\(", re.I)),
    ("UUIDV7", re.compile(r"\bUUIDV7\s*\(", re.I)),
    ("PG_SLEEP", re.compile(r"\bPG_SLEEP(?:_FOR|_UNTIL)?\s*\(", re.I)),
    ("TABLESAMPLE", re.compile(r"\bTABLESAMPLE\b", re.I)),
    ("TXID_CURRENT", re.compile(r"\bTXID_CURRENT\s*\(", re.I)),
    ("PG_CURRENT_XACT_ID", re.compile(r"\bPG_CURRENT_XACT_ID\s*\(", re.I)),
    ("NEXTVAL", re.compile(r"\bNEXTVAL\s*\(", re.I)),
    ("SETVAL", re.compile(r"\bSETVAL\s*\(", re.I)),
    ("CURRVAL", re.compile(r"\bCURRVAL\s*\(", re.I)),
    ("LASTVAL", re.compile(r"\bLASTVAL\s*\(", re.I)),
    ("MULTI_STATEMENT", re.compile(r";\s*\S")),
)

_FORBIDDEN_CALL_NAMES: frozenset[str] = frozenset({
    "SET_CONFIG",
    "RANDOM",
    "RANDOM_NORMAL",
    "SETSEED",
    "CLOCK_TIMESTAMP",
    "TIMEOFDAY",
    "GEN_RANDOM_UUID",
    "UUIDV4",
    "UUIDV7",
    "PG_SLEEP",
    "PG_SLEEP_FOR",
    "PG_SLEEP_UNTIL",
    "TXID_CURRENT",
    "PG_CURRENT_XACT_ID",
    "NEXTVAL",
    "SETVAL",
    "CURRVAL",
    "LASTVAL",
})

# Rejected unless explicitly pinned in the allowlist as `<target_id>:<TOKEN>`.
RESTRICTED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("LIMIT", re.compile(r"\bLIMIT\b", re.I)),
    ("OFFSET", re.compile(r"\bOFFSET\b", re.I)),
    ("FETCH", re.compile(r"\bFETCH\b", re.I)),
    ("NOW", re.compile(r"\bNOW\s*\(", re.I)),
    ("CURRENT_TIMESTAMP", re.compile(r"\bCURRENT_TIMESTAMP\b", re.I)),
    ("CURRENT_DATE", re.compile(r"\bCURRENT_DATE\b", re.I)),
    ("LOCALTIME", re.compile(r"\bLOCALTIME\b", re.I)),
    ("LOCALTIMESTAMP", re.compile(r"\bLOCALTIMESTAMP\b", re.I)),
    ("DISTINCT_ON", re.compile(r"\bDISTINCT\s+ON\b", re.I)),
    ("FOR_UPDATE", re.compile(r"\bFOR\s+UPDATE\b", re.I)),
    ("FOR_SHARE", re.compile(r"\bFOR\s+SHARE\b", re.I)),
)

_RESTRICTED_CALL_NAMES: frozenset[str] = frozenset({"NOW"})
RESTRICTED_TOKENS: frozenset[str] = frozenset(tok for tok, _ in RESTRICTED_PATTERNS)

_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class AntiCheatError(ValueError):
    """Sanitized lexical or allowlist error (never echoes SQL or paths)."""


_DARWIN_SYSTEM_ALIASES: dict[str, str] = {
    "/var": "/private/var",
    "/tmp": "/private/tmp",
    "/etc": "/private/etc",
}


def _is_darwin_system_root_alias(candidate: Path, st: os.stat_result) -> bool:
    """Allow macOS /var, /tmp and /etc root aliases only when they point to real /private/* dirs."""
    if sys.platform != "darwin" or not stat.S_ISLNK(st.st_mode):
        return False
    expected_str = _DARWIN_SYSTEM_ALIASES.get(candidate.as_posix())
    if expected_str is None:
        return False
    try:
        expected = Path(expected_str)
        raw_target = Path(os.readlink(candidate))
        target = raw_target if raw_target.is_absolute() else candidate.parent / raw_target
        actual = os.lstat(expected)
        return (
            target.as_posix() == expected_str
            and stat.S_ISDIR(actual.st_mode)
            and not bool(_REPARSE_FLAG and (getattr(actual, "st_file_attributes", 0) & _REPARSE_FLAG))
            and candidate.resolve(strict=True).as_posix() == expected_str
        )
    except (OSError, ValueError, RuntimeError):
        return False


def _path_entry_is_link(path: Path, *, allow_darwin_root: bool = False) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    linked = stat.S_ISLNK(st.st_mode) or bool(_REPARSE_FLAG and (getattr(st, "st_file_attributes", 0) & _REPARSE_FLAG))
    if not linked:
        return False
    if allow_darwin_root and _is_darwin_system_root_alias(path, st):
        return False
    return True


def is_link_or_reparse(path: Path, *, check_ancestors: bool = True) -> bool:
    """True if path (or an existing ancestor directory) is a symlink/reparse point or inaccessible."""
    if not check_ancestors:
        return _path_entry_is_link(path, allow_darwin_root=(path.as_posix() in _DARWIN_SYSTEM_ALIASES))
    if path.is_absolute():
        cur = Path(path.anchor)
        steps: list[str] = list(path.parts[1:])
    elif path.drive:
        abs_path = Path(os.path.abspath(os.fspath(path)))
        cur = Path(abs_path.anchor)
        steps = list(abs_path.parts[1:])
    else:
        cwd = Path(os.path.abspath(os.getcwd()))
        cur = Path(cwd.anchor)
        steps = [*cwd.parts[1:], *path.parts]
    last_idx = len(steps) - 1
    for idx, part in enumerate(steps):
        if part in ("", "."):
            continue
        if part == "..":
            cur = cur.parent
            continue
        cur = cur / part
        allow_root = idx < last_idx or cur.as_posix() in _DARWIN_SYSTEM_ALIASES
        if _path_entry_is_link(cur, allow_darwin_root=allow_root):
            return True
    return False


def _read_bounded_bytes(path: Path, limit: int, label: str) -> bytes:
    if is_link_or_reparse(path) or not path.is_file():
        raise AntiCheatError(f"unreadable {label} file")
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except OSError as exc:
        raise AntiCheatError(f"unreadable {label} file") from exc
    if len(raw) > limit:
        raise AntiCheatError(f"{label} exceeds size limit")
    if b"\0" in raw:
        raise AntiCheatError(f"NUL byte in {label}")
    return raw


def _consume_block_comment(sql: str, start: int) -> tuple[str, int]:
    """Consume nested PostgreSQL /* ... */ block comments preserving newlines."""
    n = len(sql)
    i = start + 2
    depth = 1
    out = ["  "]
    while i < n and depth > 0:
        if sql.startswith("/*", i):
            depth += 1
            out.append("  ")
            i += 2
        elif sql.startswith("*/", i):
            depth -= 1
            out.append("  ")
            i += 2
        else:
            out.append("\n" if sql[i] == "\n" else " ")
            i += 1
    if depth != 0:
        raise AntiCheatError("unclosed SQL block comment")
    return "".join(out), i


def _consume_quoted(sql: str, start: int, quote: str, *, escape_backslash: bool = False) -> tuple[str, int]:
    """Consume single- or double-quoted SQL literal/identifier preserving newlines.

    When ``escape_backslash`` is True (PostgreSQL ``E'...'``), backslash escapes
    the next character (including ``\\'`` and ``\\\\``) in addition to ``''``.
    """
    n = len(sql)
    i = start + 1
    out = [" "]
    while i < n:
        ch = sql[i]
        if escape_backslash and ch == "\\":
            if i + 1 >= n:
                raise AntiCheatError("unclosed SQL escape literal")
            nxt = sql[i + 1]
            out.append(" ")
            out.append("\n" if nxt == "\n" else " ")
            i += 2
            continue
        if ch == quote:
            out.append(" ")
            i += 1
            if i < n and sql[i] == quote:
                out.append(" ")
                i += 1
                continue
            return "".join(out), i
        out.append("\n" if ch == "\n" else " ")
        i += 1
    raise AntiCheatError("unclosed SQL quoted token")


def _consume_dollar_quoted(sql: str, start: int, tag: str) -> tuple[str, int]:
    """Consume PostgreSQL $tag$...$tag$ literal preserving newlines."""
    end = sql.find(tag, start + len(tag))
    if end < 0:
        raise AntiCheatError("unclosed SQL dollar-quoted literal")
    seg = sql[start:end + len(tag)]
    replaced = "".join("\n" if ch == "\n" else " " for ch in seg)
    return replaced, end + len(tag)


def _is_escape_string_start(sql: str, i: int) -> bool:
    if i + 1 >= len(sql) or sql[i] not in ("E", "e") or sql[i + 1] != "'":
        return False
    return i == 0 or not _IDENT_CHAR_RE.match(sql[i - 1])


def _strip_comments_preserve_quotes(sql: str) -> str:
    """Replace SQL comments and string literals (keeping double-quoted identifiers) while preserving newlines."""
    if not isinstance(sql, str) or "\0" in sql:
        raise AntiCheatError("invalid SQL input")
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif sql.startswith("/*", i):
            seg, i = _consume_block_comment(sql, i)
            out.append(seg)
        elif _is_escape_string_start(sql, i):
            seg, i = _consume_quoted(sql, i + 1, "'", escape_backslash=True)
            out.append(" " + seg)
        elif ch == "'":
            seg, i = _consume_quoted(sql, i, "'")
            out.append(seg)
        elif ch == '"':
            start = i
            _, i = _consume_quoted(sql, i, '"')
            out.append(sql[start:i])
        elif ch == "$":
            match = _DOLLAR_TAG_RE.match(sql, i)
            if match is not None:
                seg, i = _consume_dollar_quoted(sql, i, match.group(0))
                out.append(seg)
            else:
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def strip_sql_comments_and_strings(sql: str) -> str:
    """Replace SQL comments, string literals (including E'...' and $tag$...$tag$) and quoted identifiers with spaces."""
    if not isinstance(sql, str) or "\0" in sql:
        raise AntiCheatError("invalid SQL input")
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif sql.startswith("/*", i):
            seg, i = _consume_block_comment(sql, i)
            out.append(seg)
        elif _is_escape_string_start(sql, i):
            seg, i = _consume_quoted(sql, i + 1, "'", escape_backslash=True)
            out.append(" " + seg)
        elif ch in ("'", '"'):
            seg, i = _consume_quoted(sql, i, ch)
            out.append(seg)
        elif ch == "$":
            match = _DOLLAR_TAG_RE.match(sql, i)
            if match is not None:
                seg, i = _consume_dollar_quoted(sql, i, match.group(0))
                out.append(seg)
            else:
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def load_allowlist(path: Path, expected_sha256: str = "") -> tuple[frozenset[str], str]:
    """Load `<target_id>:<TOKEN>` allowlist lines, validating tokens against RESTRICTED_TOKENS and optional SHA-256."""
    if expected_sha256 and not _SHA256_RE.fullmatch(expected_sha256.lower()):
        raise AntiCheatError("invalid allowlist sha256 pin format")
    raw = _read_bounded_bytes(path, MAX_ALLOWLIST_BYTES, "allowlist")
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 and digest != expected_sha256.lower():
        raise AntiCheatError("allowlist sha256 pin mismatch")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AntiCheatError("allowlist is not valid UTF-8") from exc
    entries: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise AntiCheatError("malformed allowlist entry")
        target, token = line.rsplit(":", 1)
        target = target.strip()
        token = token.strip().upper()
        if not target or not token or token not in RESTRICTED_TOKENS:
            raise AntiCheatError("unsupported or forbidden token in allowlist")
        entries.add(f"{target}:{token}")
    return frozenset(entries), digest


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _scan_quoted_evasions(
    target_id: str,
    comment_free_quoted: str,
    allowlist: frozenset[str],
    forbidden_hits: list[dict[str, Any]],
    restricted_hits: list[dict[str, Any]],
    allowlisted_hits: list[dict[str, Any]],
) -> None:
    """Catch quoted function calls ("random"()), quoted SET targets, and U& Unicode-escaped identifiers."""
    for match in _UNICODE_ESCAPE_RE.finditer(comment_free_quoted):
        forbidden_hits.append({"target": target_id, "token": "UNICODE_ESCAPE", "line": _line_of(comment_free_quoted, match.start())})
    for match in _SET_QUOTED_RE.finditer(comment_free_quoted):
        forbidden_hits.append({"target": target_id, "token": "SET_ASSIGN", "line": _line_of(comment_free_quoted, match.start())})
    for match in _QUOTED_CALL_RE.finditer(comment_free_quoted):
        call_name = match.group(1).replace('""', '"').upper()
        lineno = _line_of(comment_free_quoted, match.start())
        if call_name in _FORBIDDEN_CALL_NAMES:
            tok = "PG_SLEEP" if call_name.startswith("PG_SLEEP") else call_name
            forbidden_hits.append({"target": target_id, "token": tok, "line": lineno})
        elif call_name in _RESTRICTED_CALL_NAMES:
            hit = {"target": target_id, "token": call_name, "line": lineno}
            if f"{target_id}:{call_name}" in allowlist:
                allowlisted_hits.append(hit)
            else:
                restricted_hits.append(hit)


def scan_sql(
    target_id: str,
    sql: str,
    *,
    allowlist: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Scan one SQL snippet across full multi-line text after lexical comment/string stripping."""
    comment_free_quoted = _strip_comments_preserve_quotes(sql)
    stripped = strip_sql_comments_and_strings(sql)
    forbidden_hits: list[dict[str, Any]] = []
    restricted_hits: list[dict[str, Any]] = []
    allowlisted_hits: list[dict[str, Any]] = []

    _scan_quoted_evasions(
        target_id, comment_free_quoted, allowlist, forbidden_hits, restricted_hits, allowlisted_hits
    )

    for token, rx in FORBIDDEN_PATTERNS:
        for match in rx.finditer(stripped):
            # Ignore `FOR UPDATE` (matched only by RESTRICTED_PATTERNS) even if whitespace spans a newline.
            if token == "UPDATE" and re.search(r"\bFOR\s+\Z", stripped[:match.start()], re.I):
                continue
            forbidden_hits.append({"target": target_id, "token": token, "line": _line_of(stripped, match.start())})

    for token, rx in RESTRICTED_PATTERNS:
        for match in rx.finditer(stripped):
            key = f"{target_id}:{token}"
            hit = {"target": target_id, "token": token, "line": _line_of(stripped, match.start())}
            if key in allowlist:
                allowlisted_hits.append(hit)
            else:
                restricted_hits.append(hit)

    return {
        "target": target_id,
        "passed": not forbidden_hits and not restricted_hits,
        "forbidden": forbidden_hits,
        "restricted": restricted_hits,
        "allowlisted": allowlisted_hits,
    }


def scan_config(
    cfg: Any,
    *,
    allowlist_path: Path | None = None,
    allowlist_sha256: str = "",
) -> dict[str, Any]:
    """Scan every configured gold SQL file and shape sql_violation predicate."""
    allow: frozenset[str] = frozenset()
    allow_digest = ""
    if allowlist_path is not None:
        allow, allow_digest = load_allowlist(allowlist_path, expected_sha256=allowlist_sha256)
    elif allowlist_sha256:
        raise AntiCheatError("allowlist sha256 pin requires --allowlist")

    targets_scanned = 0
    forbidden: list[dict[str, Any]] = []
    restricted: list[dict[str, Any]] = []
    allowlisted: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for gold in getattr(cfg, "gold", ()):
        target_id = f"gold:{gold.id}"
        targets_scanned += 1
        try:
            raw = _read_bounded_bytes(gold.sql_path(cfg), MAX_SQL_BYTES, "gold SQL")
            sql_text = raw.decode("utf-8")
            report = scan_sql(target_id, sql_text, allowlist=allow)
            forbidden.extend(report["forbidden"])
            restricted.extend(report["restricted"])
            allowlisted.extend(report["allowlisted"])
        except (AntiCheatError, UnicodeDecodeError, OSError):
            errors.append({"target": target_id, "reason": "unreadable_or_malformed_sql"})

    for shape in getattr(cfg, "shapes", ()):
        if not shape.sql_violation:
            continue
        target_id = f"shape:{shape.id}"
        targets_scanned += 1
        try:
            report = scan_sql(target_id, shape.sql_violation, allowlist=allow)
            forbidden.extend(report["forbidden"])
            restricted.extend(report["restricted"])
            allowlisted.extend(report["allowlisted"])
        except AntiCheatError:
            errors.append({"target": target_id, "reason": "malformed_sql_predicate"})

    passed = not forbidden and not restricted and not errors
    return {
        "schema_version": 1,
        "passed": passed,
        "targets_scanned": targets_scanned,
        "forbidden_count": len(forbidden),
        "restricted_count": len(restricted),
        "allowlisted_count": len(allowlisted),
        "error_count": len(errors),
        "forbidden": forbidden,
        "restricted": restricted,
        "allowlisted": allowlisted,
        "errors": errors,
        "allowlist_sha256": allow_digest,
    }
