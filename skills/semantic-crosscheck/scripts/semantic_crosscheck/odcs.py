"""ODCS v3.2.0 export of crosscheck.toml plus a datacontract-cli lint oracle (v0.56.0).

Why: crosscheck.toml is the single source of truth for entities, measures
and shapes, but contract consumers outside this plugin speak the Open Data
Contract Standard (ODCS, https://bitol.io/odcs/, Apache-2.0). This stage
exports a deterministic ODCS v3.2.0 YAML subset with the standard library
only -- schema objects per entity, key properties as dimensions, measures
as measure properties, numeric shape bounds as SQL quality checks -- and
optionally lints the export with the external datacontract-cli
(https://github.com/datacontract/datacontract-cli, MIT, pinned 1.2.12).

Export rules (metadata only, never row values or credentials):
  - ``apiVersion`` is pinned to ``v3.2.0``; ``semanticType`` uses the ODCS
    enumeration (``column``/``measure``/``dimension``) verified against
    datacontract-cli 1.2.12;
  - trusted SQL (``sql_violation`` predicates, gold SQL) is never copied
    into the export; only generated bound checks over declared columns;
  - the export file is written atomically and never overwrites the config.

Adapter contract (external CLI, never bundled):
  - executable is ``SXC_DATACONTRACT`` (an absolute path or a command name)
    or ``datacontract`` on PATH; lookups never search the current directory;
  - ``datacontract lint <file>`` must exit 0 for a pass; absence means the
    lint check is ``not_run`` (``datacontract_unavailable``), never a pass.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from . import procutil
from .result import EXIT_CONFIG, Result, StageError

DATACONTRACT_ENV = "SXC_DATACONTRACT"
ODCS_API_VERSION = "v3.2.0"
PINNED_CLI_VERSION = "1.2.12"
TIMEOUT_S = 120

_PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._#/()-]*$")


def _scalar(value) -> str:
    """One YAML scalar: plain when safe, JSON-quoted otherwise."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    if _PLAIN.match(text) and ": " not in text and " #" not in text:
        return text
    return json.dumps(text, ensure_ascii=False)


def _emit(lines: list[str], indent: int, key: str, value) -> None:
    lines.append(" " * indent + f"{key}: {_scalar(value)}")


def export_yaml(cfg) -> str:
    """Deterministic ODCS v3.2.0 YAML for a loaded crosscheck config."""
    lines: list[str] = []
    _emit(lines, 0, "apiVersion", ODCS_API_VERSION)
    _emit(lines, 0, "kind", "DataContract")
    _emit(lines, 0, "id", "semantic-crosscheck-export")
    _emit(lines, 0, "name", "semantic-crosscheck export")
    from . import VERSION
    _emit(lines, 0, "version", VERSION)
    _emit(lines, 0, "status", "draft")
    lines.append("description:")
    _emit(lines, 2, "purpose", "Exported from crosscheck.toml by semantic-crosscheck.")
    _emit(lines, 2, "usage", "Contract review for the configured semantic layer.")
    _emit(lines, 2, "limitations",
          "Metadata only: no row values, no credentials, no trusted SQL text.")
    _emit(lines, 0, "context",
          "Measure and shape definitions in crosscheck.toml are authoritative; "
          "this export is a derived view.")
    lines.append("schema:")
    measures_by_entity: dict[str, list] = {}
    for measure in cfg.measures.values():
        measures_by_entity.setdefault(measure.entity, []).append(measure)
    shapes_by_target: dict[str, list] = {}
    for shape in cfg.shapes:
        shapes_by_target.setdefault(shape.target, []).append(shape)
    for entity in cfg.entities.values():
        lines.append(f"  - name: {_scalar(entity.name)}")
        _emit(lines, 4, "physicalName", entity.table)
        _emit(lines, 4, "description", f"Entity {entity.name} from crosscheck.toml.")
        lines.append("    properties:")
        for column in entity.key:
            lines.append(f"      - name: {_scalar(column)}")
            _emit(lines, 8, "logicalType", "string")
            _emit(lines, 8, "primaryKey", True)
            _emit(lines, 8, "required", True)
            _emit(lines, 8, "unique", len(entity.key) == 1)
            _emit(lines, 8, "semanticType", "dimension")
        seen = set(entity.key)
        for measure in sorted(measures_by_entity.get(entity.name, []), key=lambda m: m.name):
            if measure.column in seen:
                continue
            seen.add(measure.column)
            lines.append(f"      - name: {_scalar(measure.column)}")
            _emit(lines, 8, "logicalType", "number")
            _emit(lines, 8, "semanticType", "measure")
            _emit(lines, 8, "description",
                  f"Measure {measure.name}: {measure.agg} by {measure.by}.")
            lines.append("        synonyms:")
            lines.append(f"          - synonym: {_scalar(measure.name)}")
        for shape in shapes_by_target.get(entity.name, []):
            if not shape.path or shape.path in seen:
                continue
            seen.add(shape.path)
            lines.append(f"      - name: {_scalar(shape.path)}")
            _emit(lines, 8, "logicalType", "number" if _has_bound(shape) else "string")
            _emit(lines, 8, "semanticType", "column")
            quality = _quality_lines(entity, shape)
            if quality:
                lines.append("        quality:")
                lines.extend(quality)
    lines.append("slaProperties:")
    lines.append("  - property: latency")
    _emit(lines, 4, "value", "1h")
    return "\n".join(lines) + "\n"


def _has_bound(shape) -> bool:
    return any(getattr(shape, attr) is not None
               for attr in ("min_exclusive", "min_inclusive", "max_inclusive"))


def _quality_lines(entity, shape) -> list[str]:
    """Generated bound check for one numeric shape; trusted SQL never copied."""
    conditions = []
    if shape.min_exclusive is not None:
        conditions.append(f"{shape.path} <= {shape.min_exclusive}")
    if shape.min_inclusive is not None:
        conditions.append(f"{shape.path} < {shape.min_inclusive}")
    if shape.max_inclusive is not None:
        conditions.append(f"{shape.path} > {shape.max_inclusive}")
    if not conditions:
        return []
    query = f"SELECT COUNT(*) FROM {entity.table} WHERE " + " OR ".join(conditions)
    return [
        "          - type: sql",
        f"            name: {_scalar(shape.id)}",
        f"            query: {_scalar(query)}",
        "            mustBe: 0",
    ]


def executable(env=None) -> str | None:
    env = os.environ if env is None else env
    configured = env.get(DATACONTRACT_ENV)
    if configured:
        return configured if os.path.isabs(configured) and os.path.isfile(configured) \
            else procutil.which(configured)
    return procutil.which("datacontract")


def available(env=None) -> bool:
    return executable(env) is not None


def lint(path: Path, env=None) -> tuple[str, str]:
    """(status, reason) for `datacontract lint <path>`."""
    exe = executable(env)
    if exe is None:
        return "not_run", "datacontract_unavailable"
    try:
        proc = subprocess.run([exe, "lint", str(path)], capture_output=True,
                              text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return "not_run", "datacontract_timeout"
    except OSError:
        return "not_run", "datacontract_unavailable"
    if proc.returncode == 0:
        return "pass", ""
    return "fail", "datacontract_lint_failed"


def prepare_run(args, out) -> None:
    export = getattr(args, "export", None)
    if not export:
        raise StageError("odcs: pass --export FILE", EXIT_CONFIG)
    if getattr(args, "config", None) is None:
        raise StageError("odcs: --config is required", EXIT_CONFIG)
    target = Path(export)
    if target.resolve() == Path(args.config).resolve():
        raise StageError("odcs: --export must not overwrite the config", EXIT_CONFIG)


def run(cfg, args, out) -> Result:
    if cfg is None:
        raise StageError("odcs: --config is required", EXIT_CONFIG)
    prepare_run(args, out)
    res = Result("odcs")
    text = export_yaml(cfg)
    target = Path(args.export)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    res.add("odcs:export", "pass", "", api_version=ODCS_API_VERSION,
            entities=len(cfg.entities), measures=len(cfg.measures),
            shapes=len(cfg.shapes), export_sha256=digest)
    status, reason = lint(target)
    detail = {"pinned_cli_version": PINNED_CLI_VERSION}
    if reason:
        detail["reason"] = reason
    res.add("odcs:datacontract_lint", status, "", **detail)
    if status == "not_run":
        res.next_safe_action = (
            f"install datacontract-cli=={PINNED_CLI_VERSION} and set {DATACONTRACT_ENV} "
            "or put datacontract on PATH, then rerun odcs"
        )
    res.inputs = {"odcs": {"api_version": ODCS_API_VERSION, "export_sha256": digest}}
    res.not_proven = [
        "The ODCS export is a derived metadata view; crosscheck.toml stays authoritative.",
        "datacontract lint validates the export document only, not the data behind it.",
        "Trusted SQL text and row values are never exported.",
    ]
    return res
