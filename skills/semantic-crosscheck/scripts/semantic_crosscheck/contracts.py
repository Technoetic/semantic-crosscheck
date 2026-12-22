"""Specification-lock and statement-drift guard for crosscheck.toml and gold SQL.

Selectively adapts the comment-stripped, whitespace-normalized blueprint
statement-drift lock (``scripts/contracts.py``) and SHA-256 specification digest
lock (``LOCKS/SPEC_GATE_DIGESTS.tsv``) from
``google-research/symmetric-q-stability-lean`` (Apache-2.0). Original Python
standard library implementation; no external code is copied or bundled.

Never stores or echoes raw SQL text, row values or local filesystem paths in
lock files or verification outputs — only canonical SHA-256 digests, opaque
declaration IDs, normalized relative SQL references and counts.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from decimal import Decimal
from pathlib import Path, PureWindowsPath
from typing import Any

from . import sql_anti_cheat

SCHEMA_VERSION = 1
FORMAT = "sxc-contracts-lock/v1"
MAX_LOCK_BYTES = 2 * 1024 * 1024
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_LOCK_TOP_KEYS = frozenset({"format", "schema_version", "declarations", "gold_paths", "lock_sha256"})


class ContractLockError(ValueError):
    """Sanitized contract-lock error (never includes raw SQL or paths)."""


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_canonical_json_bytes(value)).hexdigest()


def _validate_relative_path(raw_path: str, label: str) -> str:
    """Require a clean config-relative POSIX path with no traversal, drive anchor or control chars."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ContractLockError(f"invalid relative {label} path")
    norm = raw_path.replace("\\", "/")
    parts = norm.split("/")
    if (
        any(part in ("", ".", "..") for part in parts)
        or any(ord(ch) < 32 for ch in norm)
        or ":" in norm
        or PureWindowsPath(raw_path).anchor
        or Path(raw_path).is_absolute()
    ):
        raise ContractLockError(f"{label} path must be relative without traversal")
    return norm


def _normalize_unquoted_sql(sql: str) -> str:
    """Strip SQL comments and collapse whitespace ONLY outside quoted/dollar-quoted literals."""
    if not isinstance(sql, str) or "\0" in sql:
        raise ContractLockError("invalid SQL text")
    out: list[str] = []
    i = 0
    n = len(sql)
    pending_space = False

    def _emit_space() -> None:
        nonlocal pending_space
        if out:
            pending_space = True

    def _flush_space() -> None:
        nonlocal pending_space
        if pending_space:
            out.append(" ")
            pending_space = False

    while i < n:
        ch = sql[i]
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            _emit_space()
        elif sql.startswith("/*", i):
            _, i = sql_anti_cheat._consume_block_comment(sql, i)
            _emit_space()
        elif sql_anti_cheat._is_escape_string_start(sql, i):
            start = i
            _, i = sql_anti_cheat._consume_quoted(sql, i + 1, "'", escape_backslash=True)
            _flush_space()
            out.append(sql[start:i])
        elif ch in ("'", '"'):
            start = i
            _, i = sql_anti_cheat._consume_quoted(sql, i, ch)
            _flush_space()
            out.append(sql[start:i])
        elif ch == "$":
            match = sql_anti_cheat._DOLLAR_TAG_RE.match(sql, i)
            if match is not None:
                start = i
                _, i = sql_anti_cheat._consume_dollar_quoted(sql, i, match.group(0))
                _flush_space()
                out.append(sql[start:i])
            else:
                _flush_space()
                out.append(ch)
                i += 1
        elif ch.isspace():
            _emit_space()
            i += 1
        else:
            _flush_space()
            out.append(ch)
            i += 1
    return "".join(out)


def normalize_sql_digest(sql: str) -> str:
    """SHA-256 digest of comment-stripped SQL with whitespace normalized only outside literals."""
    try:
        normalized = _normalize_unquoted_sql(sql)
    except sql_anti_cheat.AntiCheatError as exc:
        raise ContractLockError(str(exc)) from exc
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _scalar_token(value: Any) -> Any:
    if isinstance(value, Decimal):
        return f"dec:{format(value.normalize(), 'f')}"
    if isinstance(value, (list, tuple)):
        return [_scalar_token(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _scalar_token(v) for k, v in sorted(value.items())}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _read_bounded_file_bytes(path: Path, label: str) -> bytes:
    if sql_anti_cheat.is_link_or_reparse(path) or not path.is_file():
        raise ContractLockError(f"unreadable {label} file")
    try:
        with path.open("rb") as stream:
            raw = stream.read(sql_anti_cheat.MAX_SQL_BYTES + 1)
    except OSError as exc:
        raise ContractLockError(f"unreadable {label} file") from exc
    if len(raw) > sql_anti_cheat.MAX_SQL_BYTES or b"\0" in raw:
        raise ContractLockError(f"{label} file invalid or exceeds size limit")
    return raw


def _read_sql_file_text(path: Path, label: str = "gold SQL") -> str:
    raw = _read_bounded_file_bytes(path, label)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractLockError(f"{label} file is not valid UTF-8") from exc


def _collect_source_and_verify_policies(cfg: Any, out: dict[str, str]) -> None:
    src = cfg.source
    rev_digest = ""
    if src.data_revision_sql_file:
        rev_text = _read_sql_file_text(cfg.base_dir() / src.data_revision_sql_file, "data revision SQL")
        rev_digest = normalize_sql_digest(rev_text)
    out["policy:source"] = _sha256_json({
        "schemas": list(src.schemas),
        "output_schema": src.output_schema,
        "runtime_evidence": bool(src.runtime_evidence),
        "data_revision_sql_sha256": rev_digest,
    })

    ver = cfg.verify
    lineage_payload: Any = None
    if isinstance(ver.gold_lineage, dict):
        lineage_copy = dict(ver.gold_lineage)
        ddl_file = lineage_copy.get("ddl")
        if isinstance(ddl_file, str) and ddl_file:
            ddl_text = _read_sql_file_text(cfg.base_dir() / ddl_file, "gold lineage DDL")
            lineage_copy["ddl_sha256"] = normalize_sql_digest(ddl_text)
        lineage_payload = _scalar_token(lineage_copy)
    out["policy:verify"] = _sha256_json({
        "sweep_k": ver.sweep_k,
        "seed": ver.seed,
        "mutation_operators": _scalar_token(ver.mutation_operators),
        "mutant_bindings": ver.mutant_bindings,
        "mutant_max_items": ver.mutant_max_items,
        "mutant_observation": ver.mutant_observation,
        "shacl_max_rows": ver.shacl_max_rows,
        "owl_max_individuals": ver.owl_max_individuals,
        "pair_key_budget": ver.pair_key_budget,
        "shacl_pairs": bool(ver.shacl_pairs),
        "existence_witness": bool(ver.existence_witness),
        "accepted_gaps": _scalar_token(ver.accepted_gaps),
        "gold_observation": ver.gold_observation,
        "doctor_observation": ver.doctor_observation,
        "gold_lineage": lineage_payload,
    })

    dr = getattr(cfg, "data_rules", None)
    if dr is not None:
        dr_file = getattr(dr, "file", "")
        dr_sha = hashlib.sha256(_read_bounded_file_bytes(cfg.base_dir() / dr_file, "data rules")).hexdigest() if dr_file else ""
        out["policy:data_rules"] = _sha256_json({
            "file_sha256": dr_sha,
            "views": bool(getattr(dr, "views", False)),
            "require_examples": bool(getattr(dr, "require_examples", False)),
        })

    sp = getattr(cfg, "semantic_preflight", None)
    if sp is not None:
        c_path, p_path = sp.paths(cfg)
        out["policy:semantic_preflight"] = _sha256_json({
            "contract_sha256": hashlib.sha256(_read_bounded_file_bytes(c_path, "preflight contract")).hexdigest(),
            "plan_sha256": hashlib.sha256(_read_bounded_file_bytes(p_path, "preflight plan")).hexdigest(),
        })


def _collect_entity_declarations(cfg: Any, out: dict[str, str]) -> None:
    for name in sorted(cfg.entities):
        ent = cfg.entities[name]
        out[f"entity:{name}"] = _sha256_json({"table": ent.table, "key": list(ent.key)})


def _collect_hierarchy_declarations(cfg: Any, out: dict[str, str]) -> None:
    for name in sorted(cfg.hierarchies):
        h = cfg.hierarchies[name]
        out[f"hierarchy:{name}"] = _sha256_json({
            "edge": h.edge,
            "node": h.node,
            "parent": h.parent,
            "child": h.child,
            "quantity": h.quantity,
            "max_depth": h.max_depth,
            "on_cycle": h.on_cycle,
        })


def _collect_shape_declarations(cfg: Any, out: dict[str, str]) -> None:
    for shape in sorted(cfg.shapes, key=lambda s: s.id):
        sql_digest = normalize_sql_digest(shape.sql_violation) if shape.sql_violation else ""
        out[f"shape:{shape.id}"] = _sha256_json({
            "target": shape.target,
            "path": shape.path,
            "class": shape.class_,
            "min_exclusive": _scalar_token(shape.min_exclusive),
            "min_inclusive": _scalar_token(shape.min_inclusive),
            "max_inclusive": _scalar_token(shape.max_inclusive),
            "sql_violation_sha256": sql_digest,
            "severity": shape.severity,
        })


def _collect_measure_and_ontology(cfg: Any, out: dict[str, str]) -> None:
    for name in sorted(cfg.measures):
        m = cfg.measures[name]
        out[f"measure:{name}"] = _sha256_json({
            "entity": m.entity,
            "column": m.column,
            "agg": m.agg,
            "by": m.by,
            "filter": _scalar_token(m.filter),
            "filter_normalized": _scalar_token(m.filter_normalized),
            "date_column": m.date_column,
            "closure_join": m.closure_join,
            "node": m.node,
        })
    ont = getattr(cfg, "ontology", None)
    if ont is not None and getattr(ont, "hierarchy", ""):
        out["ontology:root"] = _sha256_json({
            "iri": ont.iri,
            "hierarchy": ont.hierarchy,
            "class_column": ont.class_column,
            "classes": _scalar_token(ont.classes),
            "no_children": sorted(ont.no_children),
        })
        for defined in sorted(ont.defined, key=lambda d: d.name):
            out[f"defined:{defined.name}"] = _sha256_json({
                "kind": defined.kind,
                "class": defined.cls,
            })


def _param_token(param: Any) -> dict[str, Any]:
    return {
        "name": getattr(param, "name", ""),
        "strata": list(getattr(param, "strata", ())),
        "values_of": getattr(param, "values_of", ""),
        "values": _scalar_token(getattr(param, "values", ())),
        "hierarchy": getattr(param, "hierarchy", ""),
    }


def _spec_source_token(spec_source: Any) -> Any:
    if spec_source is None:
        return None
    if isinstance(spec_source, dict):
        return _scalar_token(spec_source)
    return _scalar_token({
        k: getattr(spec_source, k)
        for k in sorted(vars(spec_source))
        if not k.startswith("_")
    })


def _collect_gold_declarations(cfg: Any, out: dict[str, str], gold_paths: dict[str, str]) -> None:
    for gold in sorted(cfg.gold, key=lambda g: g.id):
        rel_sql = _validate_relative_path(gold.sql, "gold SQL")
        sql_text = _read_sql_file_text(gold.sql_path(cfg), "gold SQL")
        sql_digest = normalize_sql_digest(sql_text)
        expect_digests = [
            _sha256_json({
                "source": ex.source,
                "spec": ex.spec,
                "params": _scalar_token(ex.params),
                "partial": bool(ex.partial),
                "rows": _scalar_token(ex.rows),
                "fixture_sha256": ex.fixture_sha256,
                "spec_source": _spec_source_token(getattr(ex, "spec_source", None)),
            })
            for ex in gold.expect
        ]
        params_payload = {k: _param_token(v) for k, v in sorted((gold.params or {}).items())}
        out[f"gold:{gold.id}"] = _sha256_json({
            "sql_sha256": sql_digest,
            "key": list(gold.key),
            "cube_query": _scalar_token(gold.cube_query),
            "map": _scalar_token(gold.map),
            "zero_if_null": list(gold.zero_if_null),
            "params": params_payload,
            "param_sets": _scalar_token(gold.param_sets),
            "pair_domain": _scalar_token(getattr(gold, "pair_domain", None)),
            "expect_digests": expect_digests,
        })
        gold_paths[gold.id] = rel_sql


def _collect_astra_declarations(cfg: Any, out: dict[str, str]) -> None:
    """v0.61.0: decisions/claims/universes tokens appear only when those tables are configured, so a
    configuration without them keeps the exact v0.60.0 lock document and digest."""
    from . import astra_spec
    decisions = getattr(cfg, "decisions", None) or {}
    if decisions:
        out["astra.decisions"] = astra_spec.decisions_digest(decisions)
        selections = astra_spec.decision_selections(cfg)
        if selections:
            out["astra.decisions.selections"] = astra_spec._sha(sorted(selections))
    prior = getattr(cfg, "prior_insights", None) or []
    findings = getattr(cfg, "findings", None) or []
    sources = getattr(cfg, "claim_sources", None) or []
    if prior or findings:
        editions = getattr(cfg, "claim_editions", None)
        out["astra.claims"] = astra_spec.claims_digest(
            prior, findings, sources, editions if isinstance(editions, list) else [])
    elif getattr(cfg, "claim_editions", None):
        out["astra.claims"] = astra_spec.claims_digest(prior, findings, sources, cfg.claim_editions)
    universes = getattr(cfg, "universes", None) or {}
    if universes:
        out["astra.universes"] = astra_spec.universes_digest(cfg)


def build_lock(cfg: Any) -> dict[str, Any]:
    """Compute a deterministic, SQL-free specification lock document for cfg."""
    declarations: dict[str, str] = {}
    gold_paths: dict[str, str] = {}
    _collect_source_and_verify_policies(cfg, declarations)
    _collect_entity_declarations(cfg, declarations)
    _collect_hierarchy_declarations(cfg, declarations)
    _collect_shape_declarations(cfg, declarations)
    _collect_measure_and_ontology(cfg, declarations)
    _collect_gold_declarations(cfg, declarations, gold_paths)
    _collect_astra_declarations(cfg, declarations)

    ordered_decls = {k: declarations[k] for k in sorted(declarations)}
    ordered_paths = {k: gold_paths[k] for k in sorted(gold_paths)}
    body = {
        "format": FORMAT,
        "schema_version": SCHEMA_VERSION,
        "declarations": ordered_decls,
        "gold_paths": ordered_paths,
    }
    return {**body, "lock_sha256": _sha256_json(body)}


# The declaration graph is the RDF form of a lock's declarations: one triple
# per declaration (its digest) plus one per gold path. Its RDFC-1.0
# canonical digest (oxigraph_oracle, v0.53.0) is an extension beside the v1
# lock format, not a field of it: the lock file stays byte-identical whether
# or not pyoxigraph is installed, and the graph digest is recorded in stage
# results for cross-tool comparison instead.
GRAPH_IRI = "https://example.org/sxc-contracts#"


def declaration_graph_ttl(lock_doc: dict[str, Any]) -> str:
    """A lock document's declarations and gold paths as a Turtle graph.
    Declaration ids and paths are percent-encoded into IRIs; digests and
    paths are string literals. No SQL text or row values appear."""
    import urllib.parse

    def iri(kind: str, name: str) -> str:
        return f"<{GRAPH_IRI}{kind}/{urllib.parse.quote(name, safe='')}>"

    def literal(text: str) -> str:
        return json.dumps(text, ensure_ascii=False)

    lines = [f"@prefix sxc: <{GRAPH_IRI}> .", ""]
    for name, digest in sorted(lock_doc["declarations"].items()):
        lines.append(f"{iri('declaration', name)} sxc:digest {literal(digest)} .")
    for name, path in sorted(lock_doc["gold_paths"].items()):
        lines.append(f"{iri('gold', name)} sxc:path {literal(path)} .")
    return "\n".join(lines) + "\n"


def graph_digest(cfg: Any) -> str | None:
    """The RDFC-1.0 canonical SHA-256 of cfg's declaration graph, or None
    when pyoxigraph is unavailable. Deterministic for a given configuration
    and independent of declaration order; a changed declaration or gold
    path changes the digest, exactly as it changes lock_sha256."""
    from . import oxigraph_oracle

    return oxigraph_oracle.canonical_digest(declaration_graph_ttl(build_lock(cfg)))


def _strict_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ContractLockError("duplicate key in lock file")
        out[k] = v
    return out


def _reject_constant(_text: str) -> Any:
    raise ContractLockError("non-finite constant in lock file")


def _finite_float(text: str) -> float:
    val = float(text)
    if not math.isfinite(val):
        raise ContractLockError("non-finite number in lock file")
    return val


def load_lock(path: Path) -> dict[str, Any]:
    """Load and self-verify a specification lock file (fail-closed)."""
    if sql_anti_cheat.is_link_or_reparse(path) or not path.is_file():
        raise ContractLockError("lock file missing or unreadable")
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_LOCK_BYTES + 1)
    except OSError as exc:
        raise ContractLockError("lock file unreadable") from exc
    if not raw or len(raw) > MAX_LOCK_BYTES or b"\0" in raw:
        raise ContractLockError("lock file empty, invalid or exceeds size limit")
    try:
        doc = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_strict_object_pairs,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError) as exc:
        raise ContractLockError("malformed lock JSON") from exc

    if not isinstance(doc, dict) or set(doc) != _LOCK_TOP_KEYS:
        raise ContractLockError("lock file missing required fields")
    if doc["format"] != FORMAT or type(doc["schema_version"]) is not int or doc["schema_version"] != SCHEMA_VERSION:
        raise ContractLockError("unsupported lock format or schema version")
    decls = doc["declarations"]
    gold_paths = doc["gold_paths"]
    lock_sha = doc["lock_sha256"]
    if (not isinstance(decls, dict) or not isinstance(gold_paths, dict)
            or not isinstance(lock_sha, str) or not _SHA256_RE.fullmatch(lock_sha)):
        raise ContractLockError("invalid lock declarations or digest")
    for k, v in decls.items():
        if not isinstance(k, str) or not isinstance(v, str) or not _SHA256_RE.fullmatch(v):
            raise ContractLockError("invalid declaration entry in lock")
    for k, v in gold_paths.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise ContractLockError("invalid gold path entry in lock")
        _validate_relative_path(v, "gold SQL")
    body = {
        "format": doc["format"],
        "schema_version": doc["schema_version"],
        "declarations": {k: decls[k] for k in sorted(decls)},
        "gold_paths": {k: gold_paths[k] for k in sorted(gold_paths)},
    }
    if _sha256_json(body) != lock_sha:
        raise ContractLockError("lock self-digest mismatch (file altered)")
    return doc


def _fsync_parent_dir(parent: Path) -> None:
    o_dir = getattr(os, "O_DIRECTORY", 0)
    if not o_dir:
        return
    try:
        dir_fd = os.open(str(parent), os.O_RDONLY | o_dir)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def write_lock(path: Path, lock_doc: dict[str, Any], *, force: bool = False) -> None:
    """Atomically write lock_doc, refusing symlinks, directories and accidental overwrites."""
    if sql_anti_cheat.is_link_or_reparse(path):
        raise ContractLockError("refusing to write through symbolic link")
    if path.exists():
        if path.is_dir():
            raise ContractLockError("lock target is a directory")
        if not force:
            raise ContractLockError("lock file already exists (pass --force to overwrite)")
    parent = path.parent
    if sql_anti_cheat.is_link_or_reparse(parent):
        raise ContractLockError("refusing to write into symbolic link directory")
    try:
        parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(lock_doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".sxc_lock_", suffix=".tmp", dir=str(parent))
    except OSError as exc:
        raise ContractLockError("unable to create lock file") from exc
    tmp_path = Path(tmp_name)
    closed = False
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            closed = True
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        _fsync_parent_dir(parent)
    except OSError as exc:
        if not closed:
            os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise ContractLockError("unable to write lock file") from exc
    except Exception:
        if not closed:
            os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise


def verify_lock(cfg: Any, lock_path: Path) -> dict[str, Any]:
    """Compare live cfg declarations against a pinned lock file."""
    try:
        locked = load_lock(lock_path)
    except ContractLockError as exc:
        return {
            "schema_version": SCHEMA_VERSION,
            "integrity_ok": False,
            "passed": False,
            "reason": str(exc),
            "locked_count": 0,
            "current_count": 0,
            "drifted": [],
            "removed": [],
            "added": [],
            "relocated_unapproved": [],
            "lock_sha256": "",
            "current_sha256": "",
        }
    try:
        current = build_lock(cfg)
    except (ContractLockError, sql_anti_cheat.AntiCheatError, OSError) as exc:
        return {
            "schema_version": SCHEMA_VERSION,
            "integrity_ok": True,
            "passed": False,
            "reason": str(exc) if isinstance(exc, (ContractLockError, sql_anti_cheat.AntiCheatError)) else "unreadable specification input",
            "locked_count": len(locked["declarations"]),
            "current_count": 0,
            "drifted": [],
            "removed": [],
            "added": [],
            "relocated_unapproved": [],
            "lock_sha256": locked["lock_sha256"],
            "current_sha256": "",
        }

    locked_decls: dict[str, str] = locked["declarations"]
    current_decls: dict[str, str] = current["declarations"]
    locked_keys = set(locked_decls)
    current_keys = set(current_decls)

    removed = sorted(locked_keys - current_keys)
    added = sorted(current_keys - locked_keys)
    drifted = sorted(k for k in (locked_keys & current_keys) if locked_decls[k] != current_decls[k])

    locked_paths: dict[str, str] = locked["gold_paths"]
    current_paths: dict[str, str] = current["gold_paths"]
    relocated = sorted(
        gid for gid in (set(locked_paths) & set(current_paths))
        if locked_paths[gid] != current_paths[gid]
    )

    passed = not (removed or added or drifted or relocated)
    return {
        "schema_version": SCHEMA_VERSION,
        "integrity_ok": True,
        "passed": passed,
        "reason": "" if passed else "specification_drift",
        "locked_count": len(locked_decls),
        "current_count": len(current_decls),
        "drifted": drifted,
        "removed": removed,
        "added": added,
        "relocated_unapproved": relocated,
        "lock_sha256": locked["lock_sha256"],
        "current_sha256": current["lock_sha256"],
    }


def move_gold_in_lock(cfg: Any, lock_path: Path, gold_id: str, new_rel_sql: str) -> dict[str, Any]:
    """Relocate a locked gold SQL path ONLY when its normalized SQL digest is unchanged."""
    norm_new = _validate_relative_path(new_rel_sql, "--to-sql")
    locked = load_lock(lock_path)
    decl_key = f"gold:{gold_id}"
    if decl_key not in locked["declarations"] or gold_id not in locked["gold_paths"]:
        raise ContractLockError("gold id not present in lock")
    target_gold = next((g for g in cfg.gold if g.id == gold_id), None)
    if target_gold is None:
        raise ContractLockError("gold id not present in configuration")
    if _validate_relative_path(target_gold.sql, "gold SQL") != norm_new:
        raise ContractLockError("configuration gold sql path does not match --to-sql")
    current = build_lock(cfg)
    if current["declarations"].get(decl_key) != locked["declarations"][decl_key]:
        raise ContractLockError("refused move: normalized gold contract statement changed")
    updated_paths = dict(locked["gold_paths"])
    updated_paths[gold_id] = norm_new
    body = {
        "format": FORMAT,
        "schema_version": SCHEMA_VERSION,
        "declarations": {k: locked["declarations"][k] for k in sorted(locked["declarations"])},
        "gold_paths": {k: updated_paths[k] for k in sorted(updated_paths)},
    }
    updated_lock = {**body, "lock_sha256": _sha256_json(body)}
    write_lock(lock_path, updated_lock, force=True)
    return {
        "gold_id": gold_id,
        "previous_lock_sha256": locked["lock_sha256"],
        "new_lock_sha256": updated_lock["lock_sha256"],
    }
