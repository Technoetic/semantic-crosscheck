"""ODCS v3.2.0 export of crosscheck.toml plus a datacontract-cli lint oracle (v0.56.0).

Why: crosscheck.toml is the single source of truth for entities, measures
and shapes, but contract consumers outside this plugin speak the Open Data
Contract Standard (ODCS, https://bitol.io/odcs/, Apache-2.0). This stage
exports a deterministic ODCS v3.2.0 YAML subset with the standard library
only -- schema objects per entity, key properties as dimensions, measures
as measure properties, numeric shape bounds as SQL quality checks -- and
optionally lints the export with the external datacontract-cli
(https://github.com/datacontract/datacontract-cli, MIT, pinned 1.3.0).

Export rules (metadata only, never row values or credentials):
  - ``apiVersion`` is pinned to ``v3.2.0``; ``semanticType`` uses the ODCS
    enumeration (``column``/``measure``/``dimension``) verified against
    datacontract-cli 1.3.0;
  - the v3.2.0 delta (RFC 0034/0038/0041/0042) is audited as
    ``odcs:v320_delta``: the export carries a contract-level ``context``
    block (instructions and constraints only -- no ``verifiedStatements``
    are fabricated, and any present in an audited document are counted as
    claims, never as verification evidence), ``synonyms`` entries keep the
    required ``synonym`` shape, and a ``vector`` logical type must declare
    positive ``dimensions`` in ``logicalTypeOptions`` with a known
    ``distanceMetric`` when one is named;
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
import subprocess
import tempfile
import textwrap
from pathlib import Path

from . import constraints, ident, procutil, shapes
from .result import EXIT_CONFIG, Result, StageError

DATACONTRACT_ENV = "SXC_DATACONTRACT"
ODCS_API_VERSION = "v3.2.0"
PINNED_CLI_VERSION = "1.3.0"
TIMEOUT_S = 120

def _quality(cfg, shape) -> dict:
    """Count violations of finite bounds, including those on a key or measure."""
    column = ident.quote(shape.path)
    table = ident.qualified(cfg.entities[shape.target].table)
    inverse = {">": "<=", ">=": "<", "<=": ">"}
    conditions = [f"{column} {inverse[op]} {num}" for op, _, num in shapes.bounds(cfg, shape)]
    return {
        "type": "sql", "name": shape.id,
        "query": f"SELECT COUNT(*) FROM {table} WHERE " + " OR ".join(conditions),
        "mustBe": 0, "severity": "warning" if shape.severity == "warning" else "error",
    }


def _binding(measure) -> dict:
    """Only structural metadata. Filter values are intentionally not part of the contract."""
    return {
        "id": measure.name, "aggregate": measure.agg, "by": measure.by, "node": measure.node,
        "dateColumn": measure.date_column, "closureJoin": measure.closure_join,
        "filterColumns": sorted(measure.filter), "normalizedFilterColumns": sorted(measure.filter_normalized),
        "filterValuesOmitted": bool(measure.filter or measure.filter_normalized),
    }


def _schema(cfg) -> list[dict]:
    """Group physical properties without collapsing independent declarations."""
    groups: dict[tuple, list] = {}
    checks: dict[tuple, list] = {}
    columns = {e.name: set(e.key) for e in cfg.entities.values()}
    for m in sorted(cfg.measures.values(), key=lambda m: m.name):
        columns[m.entity].add(m.column)
        groups.setdefault((m.entity, m.column), []).append(_binding(m))
    for s in sorted(cfg.shapes, key=lambda s: s.id):
        if s.path:
            columns[s.target].add(s.path)
            if shapes.has_bounds(s):
                checks.setdefault((s.target, s.path), []).append(_quality(cfg, s))
    schema = []
    for e in cfg.entities.values():
        props = []
        for name in [*e.key, *sorted(columns[e.name].difference(e.key))]:
            bindings = groups.get((e.name, name), [])
            quality = checks.get((e.name, name), [])
            prop = {"name": name, "logicalType": "number" if bindings or quality else "string"}
            if name in e.key:
                prop.update(primaryKey=True, required=True, unique=len(e.key) == 1, semanticType="dimension")
            else:
                prop["semanticType"] = "measure" if bindings else "column"
            if bindings:
                prop["customProperties"] = [{"property": "sxcMeasures", "value": bindings}]
                # Never describe two distinct measures as synonymous with each other.
                if len(bindings) == 1 and name not in e.key:
                    prop["synonyms"] = [{"synonym": bindings[0]["id"]}]
            if quality:
                prop["quality"] = quality
            props.append(prop)
        schema.append({"name": e.name, "physicalName": e.table, "properties": props})
    return schema


def _header() -> str:
    from . import VERSION
    return (
        f"apiVersion: {ODCS_API_VERSION}\n"
        "kind: DataContract\n"
        "id: semantic-crosscheck-export\n"
        "name: semantic-crosscheck export\n"
        f"version: {VERSION}\n"
        "status: draft\n"
        "description:\n"
        "  purpose: Exported from crosscheck.toml by semantic-crosscheck.\n"
        "  usage: Review the configured semantic layer. crosscheck.toml remains authoritative.\n"
        '  limitations: "Metadata only. Filter values, credentials and trusted SQL are omitted."\n'
        "context:\n"
        "  instructions: >\n"
        "    Review the configured semantic layer. crosscheck.toml remains authoritative;\n"
        "    this contract is a derived metadata view.\n"
        "  constraints:\n"
        "    - id: metadata-only\n"
        "      constraint: Do not treat this export as data; filter values, credentials and\n"
        "        trusted SQL are omitted and must not be reconstructed from it.\n"
    )


def export_yaml(cfg) -> str:
    """Emit YAML 1.2 with a JSON flow collection for the complete schema.

    This preserves identifier types (including 'on' or 'null') and permits a
    standard-library readback of the exact materialized schema before publishing.
    """
    schema = json.dumps(_schema(cfg), indent=2, ensure_ascii=False, allow_nan=False)
    return _header() + "schema:\n" + textwrap.indent(schema, "  ") + "\n"


def _inventory(text: str) -> tuple[dict, dict, dict]:
    """Read only our emitted schema format. Never attempt to parse arbitrary YAML."""
    header, sep, payload = text.partition("\nschema:\n")
    if not sep or header + "\n" != _header():
        raise ValueError("invalid export header")
    schema = constraints.decode_json(payload)
    if not isinstance(schema, list):
        raise ValueError("invalid schema")
    entities: dict[str, str] = {}
    properties = {}
    entries = {}
    for entity in schema:
        name = entity["name"]
        if set(entity) != {"name", "physicalName", "properties"} or not isinstance(entity["properties"], list):
            raise ValueError("invalid entity")
        if name in entities:
            raise ValueError("duplicate entity")
        entities[name] = entity["physicalName"]
        for prop in entity["properties"]:
            column = prop["name"]
            if (name, column) in properties:
                raise ValueError("duplicate column")
            properties[name, column] = prop
            for field in ("customProperties", "quality"):
                if field in prop and (not isinstance(prop[field], list) or not prop[field]):
                    raise ValueError("invalid declaration group")
            groups = prop.get("customProperties", [])
            if len(groups) > 1:
                raise ValueError("duplicate extension")
            for ext in groups:
                if (set(ext) != {"property", "value"} or ext["property"] != "sxcMeasures"
                        or not isinstance(ext["value"], list) or not ext["value"]):
                    raise ValueError("unexpected extension")
                for binding in ext["value"]:
                    if type(binding["filterValuesOmitted"]) is not bool:
                        raise ValueError("invalid omission flag")
                    key = ("measure", binding["id"])
                    if key in entries:
                        raise ValueError("duplicate measure")
                    entries[key] = (name, column, binding)
            for rule in prop.get("quality", []):
                if type(rule["mustBe"]) is not int:  # False and 0 must not compare equal.
                    raise ValueError("invalid quality target")
                key = ("rule", rule["name"])
                if key in entries:
                    raise ValueError("duplicate rule")
                entries[key] = (name, column, rule)
    return entities, properties, entries


def _matches_columns(cfg, props, bounds) -> bool:
    """Reconstruct the expected column roles directly from declarations."""
    measures: dict[tuple, list] = {}
    for m in cfg.measures.values():
        measures.setdefault((m.entity, m.column), []).append(m.name)
    numeric = {(s.target, s.path) for s in bounds}
    expected = {(e.name, col) for e in cfg.entities.values() for col in e.key}
    expected.update(measures)
    expected.update((s.target, s.path) for s in cfg.shapes if s.path)
    if expected != props.keys():
        return False
    for key, prop in props.items():
        entity, col = key
        pk = cfg.entities[entity].key
        ids = measures.get(key, [])
        role = "dimension" if col in pk else "measure" if ids else "column"
        kind = "number" if ids or key in numeric else "string"
        fields = {"name": col, "semanticType": role, "logicalType": kind}
        if col in pk:
            fields.update(primaryKey=True, required=True, unique=len(pk) == 1)
        elif len(ids) == 1:
            fields["synonyms"] = [{"synonym": ids[0]}]
        metadata = {k: v for k, v in prop.items() if k not in ("customProperties", "quality")}
        if fields != metadata or any(type(metadata[k]) is not type(v) for k, v in fields.items()):
            return False
    return True


def audit_export(cfg, text: str) -> dict:
    """Check the supported projection, not just the validity of the ODCS envelope.

    Walk original declarations directly, independent of the grouping and emission order.
    Only source identifiers and counts are disclosed, never input SQL or filter values.
    """
    bounds = [s for s in cfg.shapes if any(v is not None for v in
              (s.min_exclusive, s.min_inclusive, s.max_inclusive))]
    partial = sorted(m.name for m in cfg.measures.values() if m.filter or m.filter_normalized)
    bound_ids = {s.id for s in bounds}
    unsupported = sorted(s.id for s in cfg.shapes if s.id not in bound_ids)
    mixed = sorted(s.id for s in bounds if s.class_ or s.sql_violation)
    try:
        entities, props, entries = _inventory(text)
        model_ok = entities == {e.name: e.table for e in cfg.entities.values()}
        model_ok = model_ok and _matches_columns(cfg, props, bounds)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        entries, model_ok = {}, False
    missing_measures = sorted(m.name for m in cfg.measures.values()
                              if entries.pop(("measure", m.name), None) != (m.entity, m.column, _binding(m)))
    missing_rules = sorted(s.id for s in bounds if entries.pop(("rule", s.id), None) !=
                           (s.target, s.path, _quality(cfg, s)))
    complete = model_ok and not (entries or missing_measures or missing_rules)
    return {
        "complete": complete,
        "full_coverage": complete and not (partial or mixed or unsupported),
        "measures": len(cfg.measures) - len(missing_measures),
        "numeric_rules": len(bounds) - len(missing_rules),
        "declared_measures": len(cfg.measures), "declared_numeric_rules": len(bounds),
        "partial_measures": partial, "partial_shapes": mixed, "unsupported_shapes": unsupported,
        "missing_or_changed_measures": missing_measures, "missing_or_changed_rules": missing_rules,
        "unexpected_declarations": len(entries), "schema_matches": model_ok,
    }


SEMANTIC_TYPES = ("column", "measure", "dimension")
DISTANCE_METRICS = ("cosine", "euclidean", "dotProduct", "manhattan", "hamming")


def audit_v320_delta(schema, context=None) -> dict:
    """Audit the ODCS v3.2.0 delta fields of a parsed schema (and context block).

    ``semanticType`` must stay inside the v3.2.0 enumeration, ``synonyms``
    entries must carry the required ``synonym`` text, and a ``vector``
    logical type must declare positive integer ``dimensions`` (the pgvector
    column width it would be checked against) with a known ``distanceMetric``
    when named. ``verifiedStatements`` in a context block are counted as
    claims: this audit never treats them as verification evidence.
    """
    findings = []
    counts = {"properties": 0, "semantic_types": 0, "synonyms": 0,
              "vector_properties": 0, "verified_statement_claims": 0}
    if isinstance(context, dict):
        statements = context.get("verifiedStatements") or []
        if isinstance(statements, list):
            counts["verified_statement_claims"] = len(statements)
    for entity in schema if isinstance(schema, list) else []:
        if not isinstance(entity, dict):
            findings.append("entity_not_object")
            continue
        for prop in entity.get("properties") or []:
            if not isinstance(prop, dict):
                findings.append("property_not_object")
                continue
            counts["properties"] += 1
            semantic_type = prop.get("semanticType")
            if semantic_type is not None:
                counts["semantic_types"] += 1
                if semantic_type not in SEMANTIC_TYPES:
                    findings.append("semantic_type_outside_enumeration")
            for entry in prop.get("synonyms") or []:
                counts["synonyms"] += 1
                if not isinstance(entry, dict) or not isinstance(entry.get("synonym"), str) \
                        or not entry["synonym"]:
                    findings.append("synonym_without_text")
            if prop.get("logicalType") == "vector":
                counts["vector_properties"] += 1
                options = prop.get("logicalTypeOptions") or {}
                dimensions = options.get("dimensions") if isinstance(options, dict) else None
                if isinstance(dimensions, bool) or not isinstance(dimensions, int) \
                        or dimensions <= 0:
                    findings.append("vector_without_positive_dimensions")
                metric = options.get("distanceMetric") if isinstance(options, dict) else None
                if metric is not None and metric not in DISTANCE_METRICS:
                    findings.append("vector_unknown_distance_metric")
    return {"ok": not findings, "findings": sorted(set(findings)), **counts}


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
    output = Path(out)
    stage = output / "odcs"
    protected = (Path(args.config), output, stage, output / ".gitignore", stage / "result.json",
                 stage / "result.json.part")
    for other in protected:
        if target.resolve() == other.resolve() or (target.exists() and other.exists() and target.samefile(other)):
            raise StageError("odcs: --export conflicts with the config or a managed output", EXIT_CONFIG)


def run(cfg, args, out) -> Result:
    if cfg is None:
        raise StageError("odcs: --config is required", EXIT_CONFIG)
    prepare_run(args, out)
    res = Result("odcs")
    text = export_yaml(cfg)
    audited = audit_export(cfg, text)
    strict = bool(getattr(args, "require_full_coverage", False))
    res.inputs = {"odcs": {"api_version": ODCS_API_VERSION, "require_full_coverage": strict}}
    if audited["complete"]:
        target = Path(args.export)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".sxc-odcs-", delete=False) as f:
                tmp = Path(f.name)
                f.write(text.encode("utf-8"))
            os.replace(tmp, target)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        res.inputs["odcs"]["export_sha256"] = digest
        res.add("odcs:export", "pass", "", api_version=ODCS_API_VERSION,
                entities=len(cfg.entities), measures=len(cfg.measures),
                shapes=len(cfg.shapes), export_sha256=digest)
        status, reason = lint(target)
    else:
        res.add("odcs:export", "fail", "", reason="projection_mismatch")
        status, reason = "not_run", "projection_mismatch"
    detail = {"pinned_cli_version": PINNED_CLI_VERSION}
    if reason:
        detail["reason"] = reason
    res.add("odcs:datacontract_lint", status, "", **detail)
    covered = audited["full_coverage" if strict else "complete"]
    res.add("odcs:coverage", "pass" if covered else "fail", "", require_full_coverage=strict, **audited)
    try:
        delta = audit_v320_delta(json.loads(text.partition("\nschema:\n")[2]),
                                 context={"instructions": "exported"})
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        delta = {"ok": False, "findings": ["unparseable_export"], "properties": 0,
                 "semantic_types": 0, "synonyms": 0, "vector_properties": 0,
                 "verified_statement_claims": 0}
    res.add("odcs:v320_delta", "pass" if delta["ok"] else "fail", "",
            findings=",".join(delta["findings"]), properties=delta["properties"],
            semantic_types=delta["semantic_types"], synonyms=delta["synonyms"],
            vector_properties=delta["vector_properties"],
            verified_statement_claims=delta["verified_statement_claims"])
    if not audited["complete"]:
        res.next_safe_action = "review missing or changed declaration IDs before replacing the contract"
    elif not covered:
        res.next_safe_action = "review partial and unsupported declarations against the original configuration"
    elif status == "not_run":
        res.next_safe_action = (
            f"install datacontract-cli=={PINNED_CLI_VERSION} and set {DATACONTRACT_ENV} "
            "or put datacontract on PATH, then rerun odcs"
        )
    res.not_proven = [
        "The ODCS export is a derived metadata view. crosscheck.toml stays authoritative.",
        "datacontract lint validates the export document only. No data checks have been executed.",
        "Trusted SQL, filter values and row values are never exported. Consumers may ignore customProperties.",
        "ODCS context verifiedStatements, where present, are claims by the contract author, "
        "not verification evidence; this export fabricates none.",
    ]
    return res
