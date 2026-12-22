"""v0.62.0 opt-in fully elaborated statement signature comparison (openai-bsd).

``sxc.py signature --config FILE --catalog SNAPSHOT.json --out DIR [--gold ID] [--write-lock FILE]``
reads a bounded observed catalog snapshot (gold result column names, PostgreSQL types,
nullability, source names/types, defaults) and the generated ``cube/model.json`` (member
kind, sql, primary_key), expands both sides into a normalized elaborated signature and
reports differences under closed ``diff_kind`` names: ``implicit_cast``, ``alias``,
``default``, ``type``, ``nullability``, ``key``, ``column_order``.

Explicit casts are disclosed as information only. A missing catalog snapshot is
``not_run`` + ``not_proven`` (``catalog_snapshot_missing``); nothing is guessed.
Offline, standard library only (the optional pglast parser is not required), no
network call, default verify/report outputs are unchanged.
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path

from .result import EXIT_CONFIG, Result, StageError

CATALOG_FORMAT = "sxc-catalog-snapshot/v1"
SIGNATURE_LOCK_FORMAT = "sxc-signature-lock/v1"
SNAPSHOT_LIMIT = 4 * 1024 * 1024
DIFF_KINDS = ("implicit_cast", "alias", "default", "type", "nullability", "key", "column_order")
_COLUMN_KEYS = frozenset({"name", "type", "nullable", "source_name", "source_type", "explicit_cast",
                          "has_default", "default_kind", "cube_nullable"})


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _sha(value) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _strict_json(raw: bytes, label: str):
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
        return json.loads(raw.decode("utf-8"), object_pairs_hook=hook, parse_constant=reject)
    except (UnicodeDecodeError, ValueError):
        raise StageError(f"signature: {label} malformed or duplicate-key JSON", EXIT_CONFIG)


def _read_bounded(path: Path, label: str) -> bytes:
    try:
        st = path.lstat()
    except OSError:
        raise StageError(f"signature: {label} unreadable", EXIT_CONFIG)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > SNAPSHOT_LIMIT:
        raise StageError(f"signature: {label} must be a plain regular file within the size limit", EXIT_CONFIG)
    try:
        return path.read_bytes()
    except OSError:
        raise StageError(f"signature: {label} unreadable", EXIT_CONFIG)


def normalize_type(text: str) -> str:
    """Standard PostgreSQL type spelling: integer/bigint/smallint, numeric(p,s), text/varchar(n),
    timestamptz/timestamp/date/time, boolean, or a collapsed lower-case name."""
    t = " ".join(str(text).strip().lower().replace("(", " ( ").replace(")", " ) ").replace(",", " , ").split())
    t = t.replace("( ", "(").replace(" )", ")").replace(" ,", ",")
    aliases = {
        "int": "integer", "int4": "integer", "integer": "integer", "serial": "integer", "serial4": "integer",
        "int8": "bigint", "bigint": "bigint", "bigserial": "bigint", "serial8": "bigint",
        "int2": "smallint", "smallint": "smallint", "smallserial": "smallint",
        "bool": "boolean", "boolean": "boolean",
        "timestamptz": "timestamptz", "timestamp with time zone": "timestamptz",
        "timestamp": "timestamp", "timestamp without time zone": "timestamp",
        "text": "text", "varchar": "text", "character varying": "text", "char": "text", "character": "text",
    }
    if t in aliases:
        return aliases[t]
    m = re.fullmatch(r"(?:numeric|decimal)\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\)", t)
    if m:
        return f"numeric({m.group(1)},{m.group(2)})" if m.group(2) is not None else f"numeric({m.group(1)})"
    if t in ("numeric", "decimal"):
        return "numeric"
    m = re.fullmatch(r"(?:varchar|character varying)\s*\(\s*(\d+)\s*\)", t)
    if m:
        return "text"
    m = re.fullmatch(r"(?:char|character)\s*\(\s*(\d+)\s*\)", t)
    if m:
        return "text"
    return t


def type_family(normalized: str) -> str:
    """Cube member comparison family; ``timestamp`` (without time zone) stays distinct from ``time``."""
    if normalized in ("integer", "bigint", "smallint", "numeric") or normalized.startswith("numeric("):
        return "number"
    if normalized in ("boolean",):
        return "boolean"
    if normalized == "timestamptz":
        return "time"
    if normalized in ("timestamp", "time", "timetz"):
        return "timestamp"
    if normalized in ("text", "date"):
        return "time" if normalized == "date" else "string"
    return "string"


def validate_snapshot(doc) -> dict:
    if not isinstance(doc, dict) or doc.get("schema_version") != 1 or set(doc) - {"schema_version", "gold"}:
        raise StageError("signature: catalog snapshot must be schema_version 1 with gold", EXIT_CONFIG)
    gold = doc.get("gold")
    if not isinstance(gold, dict):
        raise StageError("signature: catalog snapshot gold must be a table", EXIT_CONFIG)
    out = {}
    for gid, entry in gold.items():
        if not isinstance(gid, str) or not isinstance(entry, dict) or set(entry) - {"columns", "key"}:
            raise StageError("signature: catalog snapshot gold entry is malformed", EXIT_CONFIG)
        cols = entry.get("columns")
        if not isinstance(cols, list) or not cols:
            raise StageError("signature: catalog snapshot columns must be a non-empty list", EXIT_CONFIG)
        columns = []
        seen = set()
        for col in cols:
            if not isinstance(col, dict) or set(col) - _COLUMN_KEYS or not {"name", "type", "nullable"} <= set(col):
                raise StageError("signature: catalog snapshot column needs name, type and nullable", EXIT_CONFIG)
            name, ctype, nullable = col["name"], col["type"], col["nullable"]
            if not isinstance(name, str) or not name.strip() or name in seen:
                raise StageError("signature: catalog snapshot column names must be unique strings", EXIT_CONFIG)
            seen.add(name)
            if not isinstance(ctype, str) or not ctype.strip() or type(nullable) is not bool:
                raise StageError("signature: catalog snapshot column type/nullable is malformed", EXIT_CONFIG)
            for key in ("source_name", "source_type", "default_kind"):
                if key in col and not isinstance(col[key], str):
                    raise StageError("signature: catalog snapshot column field is malformed", EXIT_CONFIG)
            for key in ("explicit_cast", "has_default"):
                if key in col and type(col[key]) is not bool:
                    raise StageError("signature: catalog snapshot column field is malformed", EXIT_CONFIG)
            if "cube_nullable" in col and type(col["cube_nullable"]) is not bool:
                raise StageError("signature: catalog snapshot column field is malformed", EXIT_CONFIG)
            columns.append(dict(col))
        key = entry.get("key", [])
        if not isinstance(key, list) or any(not isinstance(k, str) for k in key):
            raise StageError("signature: catalog snapshot key must be a list of column names", EXIT_CONFIG)
        out[gid] = {"columns": columns, "key": list(key)}
    return out


def gold_signature(gold, entry: dict) -> dict:
    """Normalized gold side for one gold query from its catalog snapshot entry."""
    cols = []
    for col in entry["columns"]:
        norm = normalize_type(col["type"])
        source_type = col.get("source_type")
        implicit = bool(source_type and normalize_type(source_type) != norm and not col.get("explicit_cast", False))
        explicit = bool(source_type and normalize_type(source_type) != norm and col.get("explicit_cast", False))
        alias = bool(col.get("source_name") and col["source_name"] != col["name"])
        has_default = bool(col.get("has_default") or col.get("default_kind"))
        cols.append({
            "name": col["name"],
            "type": norm,
            "family": type_family(norm),
            "nullable": bool(col["nullable"]),
            "source_name": col.get("source_name", ""),
            "source_type": normalize_type(source_type) if source_type else "",
            "implicit_cast": implicit,
            "explicit_cast": explicit,
            "alias": alias,
            "default": has_default,
            "cube_nullable": col.get("cube_nullable"),
        })
    return {"gold": gold.id, "columns": cols, "key": list(entry.get("key", gold.key))}


def cube_signature(gold, model: dict) -> dict:
    """Normalized Cube side for one gold query from cube/model.json and gold.map."""
    lookup = {}
    for cube in model.get("cubes", []) if isinstance(model, dict) else []:
        if not isinstance(cube, dict):
            continue
        cname = cube.get("name")
        for dim in cube.get("dimensions", []) or []:
            if isinstance(dim, dict) and isinstance(dim.get("name"), str):
                lookup[f"{cname}.{dim['name']}"] = ("dimension", dim)
        for measure in cube.get("measures", []) or []:
            if isinstance(measure, dict) and isinstance(measure.get("name"), str):
                lookup[f"{cname}.{measure['name']}"] = ("measure", measure)
    cols = []
    for col, member in gold.map.items():
        kind, defn = lookup.get(member, (None, None))
        if kind is None:
            kind_value = "missing"
            sql = ""
            primary = False
            member_nullable = None
        elif kind == "dimension":
            kind_value = str(defn.get("type", "string"))
            sql = str(defn.get("sql", ""))
            primary = bool(defn.get("primary_key", False))
            member_nullable = defn.get("nullable") if type(defn.get("nullable")) is bool else None
        else:
            meta = defn.get("meta") if isinstance(defn.get("meta"), dict) else {}
            kind_value = str(meta.get("sxc_kind") or ("number" if defn.get("type") in ("sum", "count", "avg")
                                                        else "string"))
            sql = str(defn.get("sql", ""))
            primary = bool(defn.get("primary_key", False))
            member_nullable = defn.get("nullable") if type(defn.get("nullable")) is bool else None
        cols.append({"name": col, "member": member, "kind": kind_value, "sql": sql,
                     "primary_key": primary, "nullable": member_nullable})
    return {"gold": gold.id, "columns": cols, "key_members": [gold.map.get(k, "") for k in gold.key]}


def elaborated_signature(sig: dict, side: str, gold_key=()) -> dict:
    """Projection shared by both sides: column name, comparison kind and nullability, in order."""
    names = set(gold_key or sig.get("key", ()) or ())
    if side == "gold":
        columns = [{"name": c["name"], "kind": c["family"], "nullable": c["nullable"]} for c in sig["columns"]]
    else:
        columns = [{"name": c["name"], "kind": c["kind"], "nullable": c["nullable"]} for c in sig["columns"]]
    return {"gold": sig["gold"], "columns": columns,
            "key": [c["name"] for c in columns if c["name"] in names]}


def compare_signatures(gold, gold_sig: dict, cube_sig: dict, cube_nullable: dict | None = None) -> dict:
    """Closed diff_kind counts and ids for one gold query."""
    counts = {k: 0 for k in DIFF_KINDS}
    cols = gold_sig["columns"]
    cube_cols = {c["name"]: c for c in cube_sig["columns"]}
    if [c["name"] for c in cols] != [c["name"] for c in cube_sig["columns"]]:
        counts["column_order"] += 1
    if list(gold_sig["key"]) != list(gold.key):
        counts["key"] += 1
    for col in cols:
        if col["implicit_cast"]:
            counts["implicit_cast"] += 1
        if col["alias"]:
            counts["alias"] += 1
        if col["default"]:
            counts["default"] += 1
        member = cube_cols.get(col["name"])
        if member is None:
            counts["type"] += 1
            continue
        if member["kind"] != col["family"]:
            counts["type"] += 1
        expected_nullable = col["nullable"]
        observed = col.get("cube_nullable")
        if observed is None and cube_nullable and col["name"] in cube_nullable:
            observed = cube_nullable[col["name"]]
        if observed is None and member.get("nullable") is not None:
            observed = member["nullable"]
        if observed is not None and bool(observed) != expected_nullable:
            counts["nullability"] += 1
    gold_nullable = {c["name"]: c["nullable"] for c in cols}
    cube_overrides = cube_nullable or {}
    resolved_cube = {"gold": cube_sig["gold"], "columns": [
        {**c, "nullable": (c.get("nullable") if c.get("nullable") is not None
                           else cube_overrides.get(c["name"], gold_nullable.get(c["name"])))}
        for c in cube_sig["columns"]]}
    gold_elab = _sha(elaborated_signature(gold_sig, "gold", gold.key))
    cube_elab = _sha(elaborated_signature(resolved_cube, "cube", gold.key))
    return {"diff_kind_counts": counts, "diff_total": sum(counts.values()),
            "elaborated_signature_sha256": {"gold": gold_elab, "cube": cube_elab},
            "digest_equal": gold_elab == cube_elab,
            "explicit_cast_count": sum(1 for c in cols if c["explicit_cast"])}


def _load_model(out: Path) -> dict | None:
    path = Path(out) / "cube" / "model.json"
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
        if len(raw) > SNAPSHOT_LIMIT:
            return None
        doc = _strict_json(raw, "cube model")
    except (OSError, StageError):
        return None
    return doc if isinstance(doc, dict) else None


def signature_lock_document(cfg, results: dict) -> dict:
    body = {"format": SIGNATURE_LOCK_FORMAT, "schema_version": 1,
            "gold": {gid: results[gid] for gid in sorted(results)}}
    return {**body, "lock_sha256": _sha(body)}


def prepare_run(args, out):
    for name in ("catalog", "write_lock", "gold"):
        pass
    gold = getattr(args, "gold", None)
    if gold is not None and not str(gold).strip():
        raise StageError("signature: --gold needs a gold id", EXIT_CONFIG)
    lock = getattr(args, "write_lock", None)
    if lock is not None and not str(lock).strip():
        raise StageError("signature: --write-lock needs a file path", EXIT_CONFIG)


def run_signature(cfg, args, out) -> Result:
    res = Result("signature")
    wanted = getattr(args, "gold", None)
    golds = list(cfg.gold)
    if wanted:
        golds = [g for g in golds if g.id == wanted]
        if not golds:
            raise StageError("signature: --gold names an unknown gold id", EXIT_CONFIG)
    out = Path(out)
    catalog_arg = getattr(args, "catalog", None)
    snapshot = None
    if catalog_arg and Path(catalog_arg).is_file():
        snapshot = validate_snapshot(_strict_json(_read_bounded(Path(catalog_arg), "catalog snapshot"),
                                                  "catalog snapshot"))
    res.inputs = {"signature": {"snapshot_sha256": hashlib.sha256(
        Path(catalog_arg).read_bytes()).hexdigest() if snapshot is not None else "",
        "gold_count": len(golds)}}
    if snapshot is None:
        res.add("signature:elaborated", "not_run", "challenge", reason="catalog_snapshot_missing")
        res.add("signature:mismatch", "not_run", "challenge", reason="catalog_snapshot_missing")
        res.not_proven.append("signature: no readable catalog snapshot (catalog_snapshot_missing); "
                              "elaborated statement signatures were not derived")
        return res
    model = _load_model(out)
    if model is None:
        res.add("signature:elaborated", "not_run", "challenge", reason="cube_model_missing")
        res.add("signature:mismatch", "not_run", "challenge", reason="cube_model_missing")
        res.not_proven.append("signature: cube/model.json is missing or unreadable (cube_model_missing); "
                              "Cube signatures were not derived")
        return res
    absent = [g.id for g in golds if g.id not in snapshot]
    if absent:
        res.add("signature:elaborated", "not_run", "challenge", reason="catalog_gold_missing",
                missing_ids=absent[:10])
        res.add("signature:mismatch", "not_run", "challenge", reason="catalog_gold_missing")
        res.not_proven.append(f"signature: {len(absent)} gold query id(s) are absent from the catalog snapshot")
        return res
    totals = {k: 0 for k in DIFF_KINDS}
    mismatch_ids = []
    rows = {}
    explicit_total = 0
    for g in golds:
        gold_sig = gold_signature(g, snapshot[g.id])
        cube_sig = cube_signature(g, model)
        cube_nullable = {c["name"]: c["cube_nullable"] for c in gold_sig["columns"]
                         if c.get("cube_nullable") is not None}
        cmp = compare_signatures(g, gold_sig, cube_sig, cube_nullable)
        for k in DIFF_KINDS:
            totals[k] += cmp["diff_kind_counts"][k]
        explicit_total += cmp["explicit_cast_count"]
        if cmp["diff_total"] or not cmp["digest_equal"]:
            mismatch_ids.append(g.id)
        rows[g.id] = {"gold_signature_sha256": _sha(gold_sig), "cube_signature_sha256": _sha(cube_sig),
                      "elaborated_signature_sha256": cmp["elaborated_signature_sha256"],
                      "diff_kind_counts": cmp["diff_kind_counts"], "diff_total": cmp["diff_total"]}
    res.add("signature:elaborated", "pass", "challenge", gold_count=len(golds),
            explicit_cast_count=explicit_total, mismatch_count=len(mismatch_ids))
    if mismatch_ids:
        res.add("signature:mismatch", "fail", "challenge", mismatch_count=len(mismatch_ids),
                mismatch_gold_ids=mismatch_ids[:10], **{k: totals[k] for k in DIFF_KINDS},
                diff_kind_counts=totals, diff_total=sum(totals.values()))
        res.next_safe_action = ("align the gold column names/types, casts, defaults or key order with the Cube "
                                "model (or the catalog snapshot), then rerun signature")
    else:
        res.add("signature:mismatch", "pass", "challenge", mismatch_count=0,
                **{k: totals[k] for k in DIFF_KINDS}, diff_kind_counts=totals, diff_total=0)
    lock_path = getattr(args, "write_lock", None)
    if lock_path:
        try:
            target = Path(lock_path)
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise OSError("unsafe lock target")
            doc = signature_lock_document(cfg, rows)
            target.write_text(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                              encoding="utf-8", newline="\n")
            res.add("signature:lock", "pass", "", lock_sha256=doc["lock_sha256"], gold_count=len(rows))
        except OSError:
            res.add("signature:lock", "error", "", reason="signature_lock_unwritable")
    return res


def run(cfg, args, out) -> Result:
    return run_signature(cfg, args, out)


def statement_signature_ok(gold, entry: dict, snapshot_entry: dict) -> bool:
    """Whether a gold's snapshot signature matches one [[statement.gold]] declaration."""
    declared = entry.get("columns", [])
    observed = snapshot_entry["columns"]
    if len(declared) != len(observed):
        return False
    for want, got in zip(declared, observed):
        if want.get("name") != got.get("name"):
            return False
        if normalize_type(want.get("type", "")) != normalize_type(got.get("type", "")):
            return False
        if bool(want.get("nullable")) != bool(got.get("nullable")):
            return False
    return True
