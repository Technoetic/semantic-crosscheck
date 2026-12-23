"""Offline DDL-evolution vs fresh-CREATE schema equivalence diagnostic (v0.63.0).

Conceptually informed by DDLCheck (Song et al., PVLDB 18(8):2281, 2025):
checks whether a sequence of DDL evolution statements (``CREATE TABLE`` +
``ALTER TABLE`` column/default/nullability/constraint/rename steps) produces the
same normalized relational schema as a fresh canonical ``CREATE TABLE`` statement.

Original pure Python standard-library parser for a bounded PostgreSQL DDL subset.
No database connection or external SQL parser is required. Audit results emit
counts, booleans and closed-enum diff kinds only -- never raw DDL text, default
literals, or user schema/column identifiers.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

SCHEMA_VERSION = 1
DDL_TEXT_LIMIT = 256 * 1024

DDL_DIFF_KINDS: tuple[str, ...] = (
    "column_missing",
    "column_extra",
    "column_type_mismatch",
    "nullability_mismatch",
    "default_mismatch",
    "column_order_drift",
    "constraint_mismatch",
    "dropped_column_attnum_drift",
)

_TYPE_ALIASES: dict[str, str] = {
    "INT": "integer",
    "INT4": "integer",
    "INTEGER": "integer",
    "BIGINT": "bigint",
    "INT8": "bigint",
    "SMALLINT": "smallint",
    "INT2": "smallint",
    "BOOL": "boolean",
    "BOOLEAN": "boolean",
    "DECIMAL": "numeric",
    "NUMERIC": "numeric",
    "FLOAT8": "double precision",
    "DOUBLE PRECISION": "double precision",
    "FLOAT4": "real",
    "REAL": "real",
    "VARCHAR": "character varying",
    "CHARACTER VARYING": "character varying",
    "CHAR": "character",
    "CHARACTER": "character",
    "TEXT": "text",
    "DATE": "date",
    "TIMESTAMP": "timestamp without time zone",
    "TIMESTAMPTZ": "timestamp with time zone",
    "UUID": "uuid",
    "JSONB": "jsonb",
    "JSON": "json",
}

_IDENT_RE = re.compile(r'^(?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_$]*))')
_CREATE_RE = re.compile(
    r"^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<table>(?:(?:\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*)\.)?(?:\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*))\s*\((?P<body>.*)\)\s*;?\s*\Z",
    re.IGNORECASE | re.DOTALL,
)
_ALTER_RE = re.compile(
    r"^\s*ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?P<table>(?:(?:\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*)\.)?(?:\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*))\s+(?P<actions>.+?)\s*;?\s*\Z",
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class ColumnDef:
    name: str
    data_type: str
    nullable: bool = True
    default: str | None = None
    attnum: int = 1


@dataclass
class TableState:
    name: str
    columns: list[ColumnDef]
    constraints: set[tuple[str, str]]  # (kind, normalized_spec)
    dropped_slots: int = 0
    next_attnum: int = 1


def _strip_comments(sql: str) -> str:
    if not isinstance(sql, str) or not sql.strip() or len(sql) > DDL_TEXT_LIMIT or "\x00" in sql:
        raise ValueError("invalid_ddl_text")
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            nl = sql.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            out.append(" ")
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            end = sql.find("*/", i + 2)
            if end == -1:
                raise ValueError("unclosed_comment")
            i = end + 2
            out.append(" ")
            continue
        if ch == "'":
            out.append(ch)
            i += 1
            closed = False
            while i < n:
                out.append(sql[i])
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        out.append("'")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise ValueError("unclosed_string")
            continue
        if ch == '"':
            out.append(ch)
            i += 1
            closed = False
            while i < n:
                out.append(sql[i])
                if sql[i] == '"':
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise ValueError("unclosed_ident")
            continue
        out.append(ch)
        i += 1
    return "".join(out).strip()


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_sq = False
    in_dq = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_sq:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and text[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                in_sq = False
            i += 1
            continue
        if in_dq:
            buf.append(ch)
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if ch == "'":
            in_sq = True
            buf.append(ch)
        elif ch == '"':
            in_dq = True
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == sep and depth == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _norm_ident(token: str) -> str:
    tok = token.strip()
    if "." in tok:
        tok = tok.split(".")[-1].strip()
    if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"':
        return tok[1:-1]
    return tok.lower()


def _norm_type(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw.strip())
    m = re.match(r"^([A-Za-z ]+?)(\s*\([^)]+\))?\Z", cleaned)
    if not m:
        return cleaned.lower()
    base = m.group(1).strip().upper()
    params = re.sub(r"\s+", "", m.group(2) or "")
    canonical = _TYPE_ALIASES.get(base, base.lower())
    return f"{canonical}{params}"


def _norm_expr(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = re.sub(r"\s+", " ", raw.strip())
    while cleaned.startswith("(") and cleaned.endswith(")"):
        inner = cleaned[1:-1].strip()
        if not inner:
            break
        cleaned = inner
    return cleaned.lower()


def _parse_column_def(clause: str, attnum: int) -> tuple[ColumnDef, list[tuple[str, str]]]:
    m = _IDENT_RE.match(clause.strip())
    if not m:
        raise ValueError("invalid_column_definition")
    col_name = m.group(1) if m.group(1) is not None else m.group(2).lower()
    rest = clause.strip()[m.end():].strip()
    if not rest:
        raise ValueError("missing_column_type")

    # Separate data type from trailing column constraints (NOT NULL, NULL, DEFAULT, PRIMARY KEY, UNIQUE, CHECK).
    kw_match = re.search(
        r"\b(?:NOT\s+NULL|NULL|DEFAULT|PRIMARY\s+KEY|UNIQUE|CHECK|CONSTRAINT)\b",
        rest,
        re.IGNORECASE,
    )
    if kw_match:
        type_str = rest[:kw_match.start()].strip()
        tail = rest[kw_match.start():].strip()
    else:
        type_str = rest
        tail = ""
    if not type_str:
        raise ValueError("missing_column_type")

    nullable = True
    default_expr: str | None = None
    inline_constraints: list[tuple[str, str]] = []

    if re.search(r"\bNOT\s+NULL\b", tail, re.IGNORECASE):
        nullable = False
    if re.search(r"\bPRIMARY\s+KEY\b", tail, re.IGNORECASE):
        nullable = False
        inline_constraints.append(("primary_key", col_name))
    if re.search(r"\bUNIQUE\b", tail, re.IGNORECASE):
        inline_constraints.append(("unique", col_name))
    def_m = re.search(
        r"\bDEFAULT\s+(.+?)(?=\s+\b(?:NOT\s+NULL|NULL|PRIMARY\s+KEY|UNIQUE|CHECK|CONSTRAINT)\b|\Z)",
        tail,
        re.IGNORECASE | re.DOTALL,
    )
    if def_m:
        default_expr = _norm_expr(def_m.group(1))
    chk_m = re.search(r"\bCHECK\s*\((.+)\)", tail, re.IGNORECASE | re.DOTALL)
    if chk_m:
        inline_constraints.append(("check", _norm_expr(chk_m.group(1)) or ""))

    return ColumnDef(col_name, _norm_type(type_str), nullable, default_expr, attnum), inline_constraints


def _parse_table_constraint(clause: str) -> tuple[str, str]:
    body = re.sub(r"^\s*CONSTRAINT\s+(?:\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*)\s+", "", clause.strip(), flags=re.IGNORECASE)
    pk = re.match(r"^PRIMARY\s+KEY\s*\((.+)\)\s*\Z", body, re.IGNORECASE | re.DOTALL)
    if pk:
        cols = ",".join(_norm_ident(c) for c in _split_top_level(pk.group(1)))
        return ("primary_key", cols)
    uq = re.match(r"^UNIQUE\s*\((.+)\)\s*\Z", body, re.IGNORECASE | re.DOTALL)
    if uq:
        cols = ",".join(_norm_ident(c) for c in _split_top_level(uq.group(1)))
        return ("unique", cols)
    chk = re.match(r"^CHECK\s*\((.+)\)\s*\Z", body, re.IGNORECASE | re.DOTALL)
    if chk:
        return ("check", _norm_expr(chk.group(1)) or "")
    raise ValueError("unsupported_table_constraint")


def _parse_create(sql: str) -> TableState:
    clean = _strip_comments(sql)
    m = _CREATE_RE.match(clean)
    if not m:
        raise ValueError("invalid_create_table")
    table_name = _norm_ident(m.group("table"))
    items = _split_top_level(m.group("body"), ",")
    if not items:
        raise ValueError("empty_create_table")

    columns: list[ColumnDef] = []
    constraints_set: set[tuple[str, str]] = set()
    attnum = 1
    for item in items:
        if re.match(r"^(?:CONSTRAINT|PRIMARY\s+KEY|UNIQUE|CHECK)\b", item, re.IGNORECASE):
            kind, spec = _parse_table_constraint(item)
            constraints_set.add((kind, spec))
            if kind == "primary_key":
                pk_cols = set(spec.split(","))
                for col in columns:
                    if col.name in pk_cols:
                        col.nullable = False
        else:
            col_def, inline = _parse_column_def(item, attnum)
            if any(c.name == col_def.name for c in columns):
                raise ValueError("duplicate_column")
            columns.append(col_def)
            constraints_set.update(inline)
            attnum += 1
    return TableState(table_name, columns, constraints_set, dropped_slots=0, next_attnum=attnum)


def _apply_alter(state: TableState, sql: str) -> None:
    clean = _strip_comments(sql)
    m = _ALTER_RE.match(clean)
    if not m:
        raise ValueError("invalid_alter_table")
    if _norm_ident(m.group("table")) != state.name:
        raise ValueError("alter_table_name_mismatch")
    for action in _split_top_level(m.group("actions"), ","):
        act = action.strip()
        # ADD CONSTRAINT ...
        if re.match(r"^ADD\s+(?:CONSTRAINT|PRIMARY\s+KEY|UNIQUE|CHECK)\b", act, re.IGNORECASE):
            body = re.sub(r"^ADD\s+", "", act, flags=re.IGNORECASE)
            kind, spec = _parse_table_constraint(body)
            state.constraints.add((kind, spec))
            if kind == "primary_key":
                pk_cols = set(spec.split(","))
                for col in state.columns:
                    if col.name in pk_cols:
                        col.nullable = False
            continue
        # ADD [COLUMN] ...
        add_m = re.match(r"^ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(.+)\Z", act, re.IGNORECASE | re.DOTALL)
        if add_m:
            col_def, inline = _parse_column_def(add_m.group(1), state.next_attnum)
            if any(c.name == col_def.name for c in state.columns):
                raise ValueError("duplicate_added_column")
            state.columns.append(col_def)
            state.constraints.update(inline)
            state.next_attnum += 1
            continue
        # DROP CONSTRAINT [IF EXISTS] name (best-effort removal by kind/name not tracked by name: flag unsupported if ambiguous)
        if re.match(r"^DROP\s+CONSTRAINT\b", act, re.IGNORECASE):
            raise ValueError("named_drop_constraint_unsupported")
        # DROP [COLUMN] [IF EXISTS] col
        drop_m = re.match(r"^DROP\s+(?:COLUMN\s+)?(?:IF\s+EXISTS\s+)?(?P<col>\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*)\Z", act, re.IGNORECASE)
        if drop_m:
            target = _norm_ident(drop_m.group("col"))
            before_len = len(state.columns)
            state.columns = [c for c in state.columns if c.name != target]
            if len(state.columns) < before_len:
                state.dropped_slots += 1
            continue
        # RENAME [COLUMN] old TO new
        ren_m = re.match(
            r"^RENAME\s+(?:COLUMN\s+)?(?P<old>\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*)\s+TO\s+(?P<new>\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*)\Z",
            act,
            re.IGNORECASE,
        )
        if ren_m:
            old_c = _norm_ident(ren_m.group("old"))
            new_c = _norm_ident(ren_m.group("new"))
            matched = [c for c in state.columns if c.name == old_c]
            if not matched or any(c.name == new_c for c in state.columns):
                raise ValueError("invalid_rename_column")
            matched[0].name = new_c
            updated_c: set[tuple[str, str]] = set()
            for kind, spec in state.constraints:
                if kind in ("primary_key", "unique"):
                    cols = [new_c if x == old_c else x for x in spec.split(",")]
                    updated_c.add((kind, ",".join(cols)))
                else:
                    updated_c.add((kind, spec))
            state.constraints = updated_c
            continue
        # ALTER [COLUMN] col ...
        alt_m = re.match(
            r"^ALTER\s+(?:COLUMN\s+)?(?P<col>\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_$]*)\s+(?P<op>.+)\Z",
            act,
            re.IGNORECASE | re.DOTALL,
        )
        if alt_m:
            cname = _norm_ident(alt_m.group("col"))
            matched = [c for c in state.columns if c.name == cname]
            if not matched:
                raise ValueError("alter_missing_column")
            col = matched[0]
            op = alt_m.group("op").strip()
            if re.fullmatch(r"SET\s+NOT\s+NULL", op, re.IGNORECASE):
                col.nullable = False
            elif re.fullmatch(r"DROP\s+NOT\s+NULL", op, re.IGNORECASE):
                col.nullable = True
            elif re.fullmatch(r"DROP\s+DEFAULT", op, re.IGNORECASE):
                col.default = None
            elif re.match(r"^SET\s+DEFAULT\s+", op, re.IGNORECASE):
                col.default = _norm_expr(re.sub(r"^SET\s+DEFAULT\s+", "", op, flags=re.IGNORECASE))
            elif re.match(r"^(?:SET\s+DATA\s+)?TYPE\s+", op, re.IGNORECASE):
                type_part = re.sub(r"^(?:SET\s+DATA\s+)?TYPE\s+", "", op, flags=re.IGNORECASE)
                type_part = re.split(r"\bUSING\b", type_part, maxsplit=1, flags=re.IGNORECASE)[0]
                col.data_type = _norm_type(type_part)
            else:
                raise ValueError("unsupported_alter_column_op")
            continue
        raise ValueError("unsupported_alter_action")


def compare_ddl_evolution_equivalence(
    evolution_statements: list[str] | tuple[str, ...],
    fresh_create_sql: str,
) -> dict[str, Any]:
    """Compare evolved table schema against fresh canonical CREATE TABLE (DDLCheck, PVLDB 2025).

    Emits counts, booleans and closed-enum diff kinds only -- never raw DDL or column names.
    """
    invalid: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "invalid_input",
        "equivalent": False,
        "logical_equivalent": False,
        "physical_attnum_equivalent": False,
        "evolution_statements": 0,
        "dropped_column_slots": 0,
        "diff_counts": dict.fromkeys(DDL_DIFF_KINDS, 0),
        "diff_kinds": [],
    }
    if not isinstance(evolution_statements, (list, tuple)) or not evolution_statements:
        return invalid
    if not isinstance(fresh_create_sql, str) or any(not isinstance(s, str) for s in evolution_statements):
        return invalid
    try:
        evolved = _parse_create(evolution_statements[0])
        for stmt in evolution_statements[1:]:
            _apply_alter(evolved, stmt)
        fresh = _parse_create(fresh_create_sql)
    except ValueError:
        return invalid

    if evolved.name != fresh.name:
        return invalid

    diff_counts: dict[str, int] = dict.fromkeys(DDL_DIFF_KINDS, 0)
    ev_map = {c.name: c for c in evolved.columns}
    fr_map = {c.name: c for c in fresh.columns}

    for name in fr_map:
        if name not in ev_map:
            diff_counts["column_missing"] += 1
    for name in ev_map:
        if name not in fr_map:
            diff_counts["column_extra"] += 1

    common_ev = [c.name for c in evolved.columns if c.name in fr_map]
    common_fr = [c.name for c in fresh.columns if c.name in ev_map]
    if common_ev != common_fr:
        diff_counts["column_order_drift"] += 1

    for name in common_fr:
        ec = ev_map[name]
        fc = fr_map[name]
        if ec.data_type != fc.data_type:
            diff_counts["column_type_mismatch"] += 1
        if ec.nullable != fc.nullable:
            diff_counts["nullability_mismatch"] += 1
        if ec.default != fc.default:
            diff_counts["default_mismatch"] += 1

    c_sym_diff = evolved.constraints ^ fresh.constraints
    diff_counts["constraint_mismatch"] = len(c_sym_diff)

    if evolved.dropped_slots > 0:
        diff_counts["dropped_column_attnum_drift"] = evolved.dropped_slots

    logical_diffs = sum(
        v for k, v in diff_counts.items() if k != "dropped_column_attnum_drift"
    )
    logical_eq = logical_diffs == 0
    phys_eq = logical_eq and evolved.dropped_slots == 0
    diff_kinds = [k for k in DDL_DIFF_KINDS if diff_counts[k] > 0]

    if phys_eq:
        status = "equivalent"
    elif logical_eq:
        status = "logical_only_attnum_drift"
    else:
        status = "divergent"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "equivalent": phys_eq,
        "logical_equivalent": logical_eq,
        "physical_attnum_equivalent": phys_eq,
        "evolution_statements": len(evolution_statements),
        "evolved_columns": len(evolved.columns),
        "fresh_columns": len(fresh.columns),
        "dropped_column_slots": evolved.dropped_slots,
        "diff_counts": diff_counts,
        "diff_kinds": diff_kinds,
    }


def ddl_equivalence_audit(spec: Any) -> dict[str, Any]:
    """Strict version-1 JSON contract wrapper for ``self-audit --ddl-equivalence FILE``."""
    if not isinstance(spec, dict) or type(spec.get("version")) is not int or spec["version"] != 1:
        return compare_ddl_evolution_equivalence([], "")
    return compare_ddl_evolution_equivalence(spec.get("evolution_ddl"), spec.get("fresh_ddl"))
