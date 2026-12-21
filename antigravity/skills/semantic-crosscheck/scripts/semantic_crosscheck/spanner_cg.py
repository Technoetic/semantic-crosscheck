"""SpannerCG (cloudspannerecosystem/spannercg, MIT) opt-in contracts: census and impact.

  census  ``sxc.py census --config FILE --root DIR --out DIR`` walks a repository
          root with a closed set of exclusion buckets (tests/examples fixtures
          and generated outputs are excluded by default) and reports name
          collisions and fixture-only reference scope for the authored gold
          SQL and DDL. Only logical labels, sizes, SHA-256 digests and bucket
          counts are recorded; no absolute or relative path string is written.
  impact  ``sxc.py impact --config OLD.toml --config-new NEW.toml --out DIR``
          (and ``report --blast-radius OLD.toml``) diffs two configurations by
          closed path address and maps every changed entry to the stages,
          check id prefixes and gold ids it can affect (blast radius).

No network, no database and no new runtime dependency.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from . import naming
from .result import EXIT_CONFIG, Result, StageError

CENSUS_BUCKETS = (
    "authored",
    "scanned",
    "vcs",
    "output_dir",
    "generated",
    "fixture_default",
    "cache",
    "symlink_blocked",
    "over_limit",
    "config_exclude",
)
CENSUS_FILE_LIMIT = 256 * 1024
CENSUS_MAX_FILES = 50000
_CACHE_DIRS = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".cache"})
_GENERATED_DIRS = frozenset({"node_modules", "dist", "build", "generated"})
_SQL_RELATION = re.compile(r"(?i)\b(?:create\s+(?:or\s+replace\s+)?(?:table|view)\s+(?:if\s+not\s+exists\s+)?)"
                           r"(?:[a-z_][a-z0-9_]*\.)?([a-z_][a-z0-9_]*)")
_REF_RELATION = re.compile(r"(?i)\b(?:from|join)\s+(?:[a-z_][a-z0-9_]*\.)?\"?([a-z_][a-z0-9_]*)\"?")


def _rel_parts(path: Path, root: Path) -> tuple[str, ...]:
    try:
        return path.relative_to(root).parts
    except ValueError:
        return ()


def _is_link(path: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return True
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _bucket(rel_parts: tuple[str, ...], size: int, out_dir: Path | None, root: Path, exclude: list[str],
            include_fixtures: bool) -> str:
    rel = "/".join(rel_parts)
    lower = [p.lower() for p in rel_parts]
    if any(p == ".git" for p in lower):
        return "vcs"
    if any(p == ".sxc" for p in lower):
        return "output_dir"
    if out_dir is not None:
        try:
            if Path(root / rel).resolve().is_relative_to(out_dir.resolve()):
                return "output_dir"
        except (OSError, ValueError):
            pass
    if any(p in _CACHE_DIRS or p.endswith(".egg-info") for p in lower):
        return "cache"
    if any(p in _GENERATED_DIRS for p in lower):
        return "generated"
    if "node_modules" in lower or (len(lower) >= 2 and lower[0] == "cube" and lower[1] == "model"):
        return "generated"
    if any(fnmatch.fnmatchcase(rel, pattern) or fnmatch.fnmatchcase("/".join(rel_parts[1:]), pattern)
           for pattern in exclude):
        return "config_exclude"
    name = lower[-1]
    if not include_fixtures and (any(p in ("tests", "examples", "fixtures", "__fixtures__") for p in lower[:-1])
                                 or name.endswith(("_fixture.sql", ".fixture.sql", "_test.sql"))):
        return "fixture_default"
    if size > CENSUS_FILE_LIMIT:
        return "over_limit"
    return "scanned"


def _file_meta(path: Path) -> tuple[int, str] | None:
    try:
        st = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None
    if st.st_size > CENSUS_FILE_LIMIT:
        return st.st_size, ""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    return st.st_size, hashlib.sha256(raw).hexdigest()


def _read_small(path: Path) -> str:
    try:
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > CENSUS_FILE_LIMIT:
            return ""
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _authored_artifacts(cfg) -> list[tuple[str, Path]]:
    out = [("config", Path(cfg.path))]
    for g in cfg.gold:
        out.append((f"gold:{g.id}", g.sql_path(cfg)))
    lineage = getattr(cfg.verify, "gold_lineage", None)
    if isinstance(lineage, dict) and lineage.get("ddl"):
        out.append(("ddl", cfg.base_dir() / lineage["ddl"]))
    dr = getattr(cfg, "data_rules", None)
    if dr is not None:
        out.append(("data_rules", cfg.base_dir() / dr.file))
    return out


def _stem(name: str) -> str:
    for suffix in (".sql", ".toml", ".json", ".yaml", ".yml", ".md", ".txt"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return name


def prepare_run(args, out):
    stage = getattr(args, "stage", "")
    if stage == "impact":
        prepare_impact(args, out)
    else:
        prepare_census(args, out)


def run(cfg, args, out) -> Result:
    if getattr(args, "stage", "") == "impact":
        return run_impact(cfg, args, out)
    return run_census(cfg, args, out)


def prepare_census(args, out):
    root = getattr(args, "root", None)
    if not root or not Path(root).is_dir():
        raise StageError("census: --root DIR is required and must name a directory", EXIT_CONFIG)


def run_census(cfg, args, out) -> Result:
    res = Result("census")
    root = Path(args.root)
    if _is_link(root) or not root.is_dir():
        raise StageError("census: --root must be a plain directory", EXIT_CONFIG)
    exclude = list((cfg.census or {}).get("exclude", []))
    include_fixtures = bool(getattr(args, "include_fixtures", False))
    authored = _authored_artifacts(cfg)
    authored_paths = set()
    authored_names = set()
    authored_labels = {}
    for label, path in authored:
        try:
            authored_paths.add(path.resolve())
        except OSError:
            pass
        authored_names.add(_stem(path.name))
        if label.startswith("gold:"):
            authored_names.add(label.split(":", 1)[1])
        authored_labels[label] = path
    ddl_text = ""
    lineage = getattr(cfg.verify, "gold_lineage", None)
    if isinstance(lineage, dict) and lineage.get("ddl"):
        ddl_text = _read_small(cfg.base_dir() / lineage["ddl"])
    ddl_relations = {m.group(1).lower() for m in _SQL_RELATION.finditer(ddl_text)}
    authored_names |= ddl_relations
    counts = {b: 0 for b in CENSUS_BUCKETS}
    files = []
    fixture_names = set()
    fixture_relations = set()
    total_bytes = 0
    examined = 0
    seen_labels = {}
    for current, dirs, names in os.walk(root, topdown=True, followlinks=False):
        cur = Path(current)
        dirs[:] = sorted(d for d in dirs if not _is_link(cur / d))
        for name in sorted(names):
            if examined >= CENSUS_MAX_FILES:
                break
            examined += 1
            path = cur / name
            rel_parts = _rel_parts(path, root)
            if not rel_parts:
                continue
            try:
                resolved = path.resolve()
            except OSError:
                resolved = None
            is_authored = resolved in authored_paths if resolved is not None else False
            try:
                size = path.lstat().st_size
            except OSError:
                size = 0
            if _is_link(path):
                bucket = "symlink_blocked"
            elif is_authored:
                bucket = "authored"
            else:
                bucket = _bucket(rel_parts, size, Path(out) if out is not None else None, root, exclude, include_fixtures)
            counts[bucket] += 1
            stem = _stem(name).lower()
            if bucket in ("fixture_default", "generated") or (
                    not include_fixtures and any(p in ("tests", "examples", "fixtures") for p in rel_parts[:-1])):
                fixture_names.add(stem)
                if name.lower().endswith(".sql"):
                    fixture_relations |= {m.group(1).lower() for m in _SQL_RELATION.finditer(_read_small(path))}
            if bucket in ("authored", "scanned", "fixture_default") and bucket != "fixture_default" or \
                    (include_fixtures and bucket == "fixture_default"):
                meta = _file_meta(path)
                if meta is None:
                    continue
                size, digest = meta
                total_bytes += size
                base = name
                key = (bucket, base)
                seen_labels[key] = seen_labels.get(key, 0) + 1
                label = base if seen_labels[key] == 1 else f"{base}#{seen_labels[key]}"
                files.append({"label": label, "bucket": bucket, "size": size, "sha256": digest})
        if examined >= CENSUS_MAX_FILES:
            break
    collisions = sorted(authored_names & fixture_names)
    res.add("census:scan", "pass", "", file_count=len(files), total_bytes=total_bytes, examined=examined,
            bucket_counts=counts, fixture_names=len(fixture_names), include_fixtures=include_fixtures)
    res.add("census:name_collision", "fail" if collisions else "pass", "", collisions=collisions,
            collision_count=len(collisions))
    if collisions:
        res.not_proven.append(f"census:name_collision: {len(collisions)} authored name(s) collide with test fixture or "
                              "generated names; excluded files must not be auto-selected for name resolution")
    entity_relations = {e.table.split(".", 1)[1] for e in cfg.entities.values()}
    known_relations = entity_relations | ddl_relations | authored_names
    generated_relations = set()
    for h in cfg.hierarchies:
        generated_relations.add(f"{h}_closure")
    fixture_only_refs = set()
    for g in cfg.gold:
        text = _read_small(g.sql_path(cfg))
        for m in _REF_RELATION.finditer(text):
            rel = m.group(1).lower()
            if rel in fixture_relations and rel not in known_relations and rel not in generated_relations:
                fixture_only_refs.add(rel)
    res.add("census:reference_scope", "pass", "", fixture_relations=len(fixture_relations),
            fixture_only_references=sorted(fixture_only_refs), fixture_only_count=len(fixture_only_refs))
    if fixture_only_refs:
        res.not_proven.append(f"census:reference_scope: gold SQL references {len(fixture_only_refs)} relation(s) "
                              "defined only in excluded fixture files")
    if out is not None:
        stage_dir = Path(out) / "census"
        try:
            stage_dir.mkdir(parents=True, exist_ok=True)
            payload = {"schema_version": 1, "bucket_counts": counts, "files": sorted(files, key=lambda f: f["label"])}
            (stage_dir / "census.json").write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8", newline="\n")
        except OSError:
            res.add("census:output", "error", "", reason="census_output_unwritable")
    return res


# ---- impact / blast radius -------------------------------------------------------------------------


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def _scalar(v):
    return str(v) if v is not None else None


def config_entries(cfg) -> dict:
    """Closed path address -> SHA-256 digest of the entry's normalized value."""
    out = {}

    def put(path, value):
        out[path] = _sha(value)

    for name in sorted(cfg.entities):
        e = cfg.entities[name]
        put(f"entities.{name}", {"table": e.table, "key": list(e.key)})
    for name in sorted(cfg.hierarchies):
        h = cfg.hierarchies[name]
        for f in ("edge", "node", "parent", "child", "quantity", "max_depth", "on_cycle", "decision"):
            put(f"hierarchies.{name}.{f}", getattr(h, f))
    for sh in sorted(cfg.shapes, key=lambda s: s.id):
        for f in ("target", "path", "class_", "min_exclusive", "min_inclusive", "max_inclusive", "sql_violation",
                  "severity", "fk_ddl", "decision"):
            put(f"shapes.{sh.id}.{f}", _scalar(getattr(sh, f)) if f != "sql_violation" else _sha_text(sh.sql_violation))
    for name in sorted(cfg.measures):
        m = cfg.measures[name]
        for f in ("entity", "column", "agg", "by", "filter", "filter_normalized", "date_column", "closure_join",
                  "node", "decision"):
            put(f"measures.{name}.{f}", getattr(m, f))
    ont = cfg.ontology
    if getattr(ont, "hierarchy", ""):
        put("ontology.hierarchy", ont.hierarchy)
        put("ontology.iri", ont.iri)
        put("ontology.class_column", ont.class_column)
        put("ontology.classes", ont.classes)
        put("ontology.no_children", list(ont.no_children))
        put("ontology.defined", [(d.name, d.kind, d.cls) for d in ont.defined])
    for g in sorted(cfg.gold, key=lambda x: x.id):
        try:
            sql_sha = _sha_text(g.sql_path(cfg).read_text(encoding="utf-8"))
        except OSError:
            sql_sha = "missing"
        put(f"gold.{g.id}.sql", sql_sha)
        for f in ("key", "cube_query", "map", "zero_if_null", "param_sets", "pair_domain", "decision"):
            put(f"gold.{g.id}.{f}", getattr(g, f))
        put(f"gold.{g.id}.params", {k: [p.name, p.strata, p.values_of, p.values, p.hierarchy] for k, p in g.params.items()})
        put(f"gold.{g.id}.expect", [[e.source, e.spec, e.params, e.rows, e.partial] for e in g.expect])
    for f in ("sweep_k", "seed", "mutation_operators", "mutant_bindings", "mutant_max_items", "mutant_observation",
              "shacl_max_rows", "owl_max_individuals", "pair_key_budget", "shacl_pairs", "existence_witness",
              "accepted_gaps", "gold_observation", "doctor_observation", "gold_lineage"):
        put(f"verify.{f}", getattr(cfg.verify, f))
    for f in ("version", "port", "dsn_env", "startup_timeout_s", "query_timeout_s"):
        put(f"cube.{f}", getattr(cfg.cube, f))
    for f in ("dsn_env", "owner_dsn_env", "schemas", "output_schema", "statement_timeout_ms",
              "data_revision_sql_file", "runtime_evidence"):
        put(f"source.{f}", getattr(cfg.source, f))
    return out


def _measure_member(name: str) -> str:
    return naming.member(naming.cube_measure(name), naming.MEASURE_VALUE)


def impact_report(old_cfg, new_cfg) -> dict:
    """Diff two configurations by closed path address and map changes to affected stages/checks."""
    old = config_entries(old_cfg)
    new = config_entries(new_cfg)
    changed = []
    for path in sorted(set(old) | set(new)):
        if old.get(path) != new.get(path):
            changed.append({"path": path, "before": old.get(path, ""), "after": new.get(path, ""),
                            "change": "added" if path not in old else "removed" if path not in new else "changed"})
    stages = set()
    prefixes = set()
    gold_ids = set()
    concrete = set()
    for entry in changed:
        parts = entry["path"].split(".")
        head = parts[0]
        if head in ("entities", "hierarchies"):
            stages.add("build")
            prefixes.add("closure:")
            if head == "hierarchies" and len(parts) >= 2 and parts[1] in new_cfg.hierarchies:
                h = parts[1]
                concrete.add(f"closure:{h}")
                prefixes.update({f"v3:closure_oracle:{h}", f"v4:closure_*:{h}", f"v5:closure:{h}"})
                concrete.add(f"v3:closure_oracle:{h}")
        elif head == "shapes":
            stages.add("reason")
            sid = parts[1] if len(parts) > 1 else ""
            prefixes.update({"shacl:", "shacl:pair:"})
            concrete.add(f"shacl:{sid}")
            if any(s.id == sid for s in new_cfg.shapes):
                concrete.add(f"shacl:{sid}")
            for h in new_cfg.hierarchies:
                prefixes.add(f"v5:closure:{h}")
        elif head == "measures":
            stages.update({"reason", "cube", "verify"})
            m = parts[1] if len(parts) > 1 else ""
            prefixes.update({"v3:", "v4:"})
            if m in new_cfg.measures:
                prefixes.update({"cube:", f"v4:measure_agg_to_max:{m}"})
                concrete.add(f"v4:measure_agg_to_max:{m}")
                try:
                    concrete.add(f"v3:total:{_measure_member(m)}")
                except Exception:
                    pass
            if head == "measures" and len(parts) > 2 and parts[2] == "closure_join":
                for h in new_cfg.hierarchies:
                    concrete.add(f"v5:closure:{h}")
        elif head == "ontology":
            stages.update({"reason", "verify"})
            prefixes.update({"v5:defined:", "v5:closure:", "v3:", "v4:"})
            for d in new_cfg.ontology.defined:
                concrete.add(f"v5:defined:{d.name}")
            for h in new_cfg.hierarchies:
                concrete.add(f"v5:closure:{h}")
        elif head == "gold":
            stages.add("verify")
            gid = parts[1] if len(parts) > 1 else ""
            gold_ids.add(gid)
            prefixes.update({f"v1:{gid}", f"v2:{gid}:", "v4:"})
            concrete.update({f"v1:{gid}"})
        elif head in ("verify", "source"):
            stages.add("verify")
            prefixes.update({"scope:", "v4:"})
        elif head == "cube":
            stages.add("cube")
            prefixes.update({"cube:"})
            concrete.add("cube:meta")
    ordered = [s for s in ("build", "reason", "cube", "verify") if s in stages]
    return {
        "schema_version": 1,
        "changed_entries": changed,
        "changed_count": len(changed),
        "must_rerun_stages": ordered,
        "reusable_stages": [s for s in ("build", "reason", "cube", "verify") if s not in stages],
        "check_id_prefixes": sorted(prefixes),
        "gold_ids": sorted(g for g in gold_ids if g),
        "concrete_check_ids": sorted(concrete),
        "check_id_total": len(concrete) + len(prefixes),
    }


def prepare_impact(args, out):
    new = getattr(args, "config_new", None)
    if not new or not Path(new).is_file():
        raise StageError("impact: --config-new FILE is required and must name a file", EXIT_CONFIG)


def run_impact(cfg, args, out) -> Result:
    from . import config
    res = Result("impact")
    try:
        new_cfg = config.load(args.config_new)
    except StageError:
        raise
    report = impact_report(cfg, new_cfg)
    res.add("impact:config", "pass", "verify",
            changed_count=report["changed_count"], must_rerun=report["must_rerun_stages"],
            reusable=report["reusable_stages"], check_id_prefixes=report["check_id_prefixes"],
            gold_ids=report["gold_ids"], check_id_total=report["check_id_total"])
    res.inputs = {"blast_radius": report}
    if out is not None:
        try:
            stage_dir = Path(out) / "impact"
            stage_dir.mkdir(parents=True, exist_ok=True)
            (stage_dir / "blast_radius.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
        except OSError:
            res.add("impact:output", "error", "", reason="impact_output_unwritable")
    return res


def render_md(report: dict) -> list[str]:
    """Markdown lines for the opt-in ``## Blast radius`` report section."""
    lines = ["## Blast radius", "",
             f"- Changed entries: {report.get('changed_count', 0)}",
             f"- Must rerun stages: {', '.join(report.get('must_rerun_stages', [])) or 'none'}",
             f"- Reusable stages: {', '.join(report.get('reusable_stages', [])) or 'none'}",
             f"- Gold ids: {', '.join(report.get('gold_ids', [])) or 'none'}",
             f"- Check id prefixes: {', '.join(report.get('check_id_prefixes', [])) or 'none'}"]
    for entry in report.get("changed_entries", [])[:20]:
        lines.append(f"- `{entry['path']}` ({entry['change']})")
    return lines
