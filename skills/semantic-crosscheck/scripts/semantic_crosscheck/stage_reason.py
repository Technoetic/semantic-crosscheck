"""reason stage: SHACL against the SQL views, OWL consistency and OWL against SQL (V5), design sections 6 and 7.

Why: build writes every data rule as an SQL view and as a SHACL shape, and its closure table answers what an OWL
ontology of the same rows answers by reasoning. Two layers that disagree mean one of them is wrong; this stage says
which, per shape, per hierarchy and per defined class.

  shacl:<shape>       pySHACL's focus nodes on the rows exported as RDF equal the keys in v_shape_<shape> (set
                      equality; detail: violations, shacl_only, sql_only, value_group). Shapes are validated per
                      value group (shacl_check.groups), so shapes needing different kinds of RDF value on one column
                      are all compared. Shapes without a SHACL form are listed in not_proven: they are checked only
                      in SQL. A shape whose view build did not produce is not_run; a shape whose value group pySHACL
                      could not validate is error. A pass where neither side flagged a key has empty = true, and one
                      not_proven line per run names these checks (shacl:pair:<shape> too; up to MAX_LISTED, then a
                      count), then those whose export held no row at all (group_rows 0; for a pair check
                      rows_exported 0, which counts the run's whole pair export)
  shacl:pair:<shape>  optional verify.shacl_pairs: a shape whose sql_violation is exactly t.<a> <op> t.<b> (op > >= < <=)
                      is translated to sh:lessThan or sh:lessThanOrEquals in a pair shapes graph generated here (never
                      in shapes.ttl) and pySHACL's focus nodes on a separate pair export equal the keys in
                      v_shape_<shape>. not_run unless both columns are smallint, integer, bigint or numeric without
                      NaN or infinities and the target keys are unique (pySHACL orders such values unlike SHACL and
                      PostgreSQL); off, nothing of it runs and every other output is unchanged
  owl:consistency     HermiT finds the ontology of owl.py consistent (detail: individuals, edges, hermit_ms)
  v5:closure:<h>      the OWL closure pairs equal the closure table. not_run unless build's closure:<h> passed with no
                      cycle edges dropped: otherwise the table describes another graph than the one OWL reasons on.
                      A hierarchy without closure pairs on either side passes vacuously (empty = true) and is listed
                      in not_proven
  v5:defined:<name>   the members of a defined class equal its SQL definition (owl.defined_sql); contains_class reads
                      the closure table and has the same precondition as v5:closure. A class without members on either
                      side passes vacuously (empty = true) and is listed in not_proven
  v5:witness:<name>   optional --synthetic-witnesses: configured HermiT and SQL translations each match independently
                      specified members of a small synthetic graph. Source-data vacuity remains not_proven; controls
                      mean absence of entailment, not negative OWL facts
  shacl:gold:<shape> optional --shacl-gold: the plain pySHACL run and the OWL-RL-inference gold run flag the same keys
  owl:elk            optional --elk: on an OWL 2 EL ontology, ELK's inferred subsumptions beyond the asserted subclass
                      axioms; a DL ontology leaves only a not_proven line
  oops:<code>        optional --oops: pitfalls the OOPS! service finds in the generated ontology (Critical fails, the
                      rest pass but are listed); a scan that cannot run leaves oops:scan not_run
  shacl:astrea:<id>  optional --astrea: Astrea-derived shapes (astrea.py) validated with pySHACL against the ontology
                      data graph, compared with the SQL definitions of the defined classes and the edge table; a
                      disagreement never changes a shacl:<id> verdict
  shacl:jena:<group> optional --jena: Apache Jena's SHACL validation of one value group, compared with pySHACL's
                      report on the same graphs (focus, path, component, severity); Jena unavailable leaves the
                      group not_run
  owl:owlrl          optional --owlrl: on an OWL 2 RL ontology, owlrl's forward-chaining closure over the ontology
                      data graph and TBox, compared with the asserted subclass typing; a DL or EL ontology leaves
                      only a not_proven line
  scope:<part>        not_run (reason excluded_by_only) for the part --only leaves out, so a narrowed run never passes
An inconsistent ontology entails every statement, so the V5 checks are then not_run and listed in not_proven.

Prerequisites: build/result.json and build/shapes.ttl of a build of the same configuration (a shapes.ttl that differs
from what the configuration generates is exit 2: rerun build). A missing component is exit 3 naming it, unless --only
leaves its part out: rdflib and pySHACL for shacl, owlready2 and Java (SXC_JAVA or PATH) for owl. The size limits
verify.shacl_max_rows and verify.owl_max_individuals are checked by counting first; a part above its limit leaves
explicit not_run checks and a not_proven explanation. Database reads are READ ONLY transactions; results keep
counts and ids only.
"""

import importlib
import tempfile
from pathlib import Path

from . import db, ident, naming, owl, owl_explain, owl_profile, owl_witness, pyshacl_gold, shacl_check, shapes, stage_build
from . import astrea, elk, oops, owlrl, rdf_ontology, shacl_corpus
from . import pair_binding
from .result import EXIT_CONFIG, EXIT_ENV, Result, StageError, require_stage

PARTS = ("shacl", "owl")
INSTALL = '<python> -m pip install -r "<plugin>/requirements/reason.txt"'
META_ID = "shacl:meta:generated"
BUILD_REASONS = ("shape_not_built", "view_missing", "view_stale", "closure_not_passed", "closure_table_missing")
PAIR_PREFIX = "shacl:pair:"
PAIR_NOTE = ("shacl:pair: a pass means pySHACL and the SQL view flag the same keys on this snapshot for a predicate "
             "t.<a> <op> t.<b> over smallint, integer, bigint or numeric columns without NaN, infinities or repeated "
             "keys; it does not show that the rule itself is right, and Jena compares the same graphs only with "
             "--jena")
EMPTY_SHACL_NOTE = ("neither pySHACL nor the SQL view flagged a key, so a pass shows only that neither engine flagged "
                    "a row of this data, not that both would flag the same violating row")
JENA_TIMEOUT_MS = 30000
ASTREA_NOTE = ("shacl:astrea: a pass means pySHACL's reading of an Astrea-derived shape and the SQL definition of "
               "its defined class (or the edge table, for no_children) flag the same keys on this snapshot; the "
               "shapes are derived from the ontology, not from [[shapes]], and never change a shacl:<id> verdict")
JENA_NOTE = ("shacl:jena: a pass means Apache Jena and pySHACL report the same (focus, path, component, severity) "
             "violations on one value group; the value nodes are not compared here — value-level agreement is the "
             "shacl-corpus stage's job")
OWLRL_NOTE = ("owl:owlrl: a pass means owlrl's RL closure infers exactly the node-class typings the asserted "
              "subclass axioms imply; defined-class membership is outside OWL 2 RL and is not checked here")
GOLD_NOTE = ("shacl:gold: a pass means the plain pySHACL run (inference none) and the gold run (OWL-RL inference) "
             "flag the same keys; a fail means the answer depends on inference the pipeline does not do")
NO_ROW_NOTE = "had no row to check at all (no row was exported for the comparison)"
MAX_LISTED = 10                    # ids named in one not_proven line; the rest are counted
WHY = {   # why the closure table cannot be compared with OWL ({h}: the hierarchy)
    "closure_not_passed": "closure:{h} did not pass in build",
    "cycle_edges_dropped": "build left the edges inside cycles out of the closure of {h} (on_cycle = report), while OWL "
                           "reasons on every edge",
    "closure_table_missing": "the closure table of {h} does not exist; rerun build",
}


def run(cfg, args, out: Path) -> Result:
    out = Path(out)
    only = _only(args)
    if getattr(args, "explain_inconsistency", False):
        owl_explain.validate_args(args)
        if not cfg.ontology.hierarchy:
            raise StageError("--explain-inconsistency requires a configured [ontology] hierarchy", EXIT_CONFIG)
    if getattr(args, "synthetic_witnesses", False) and not cfg.ontology.hierarchy:
        raise StageError("--synthetic-witnesses requires a configured [ontology] hierarchy", EXIT_CONFIG)
    if getattr(args, "astrea", False) and "owl" not in only:
        raise StageError("--astrea requires OWL checks: include owl in --only", EXIT_CONFIG)
    if getattr(args, "astrea", False) and not cfg.ontology.hierarchy:
        raise StageError("--astrea requires a configured [ontology] hierarchy", EXIT_CONFIG)
    if getattr(args, "owlrl", False) and "owl" not in only:
        raise StageError("--owlrl requires OWL checks: include owl in --only", EXIT_CONFIG)
    if getattr(args, "owlrl", False) and not cfg.ontology.hierarchy:
        raise StageError("--owlrl requires a configured [ontology] hierarchy", EXIT_CONFIG)
    if getattr(args, "jena", False) and "shacl" not in only:
        raise StageError("--jena requires SHACL checks: include shacl in --only", EXIT_CONFIG)
    pair_binding.require_pairs(cfg, out, "reason")
    build = require_stage(out, "build")
    planned, skipped = shacl_check.plan(cfg) if "shacl" in only else ([], {})
    pairs = shacl_check.pair_plan(cfg) if "shacl" in only and cfg.verify.shacl_pairs else []
    use_owl = "owl" in only and bool(cfg.ontology.hierarchy)
    if use_owl:
        owl.check_config(cfg)
    ttl = shapes_ttl(cfg, out) if planned or pairs else ""
    java = components(bool(planned) or bool(pairs), use_owl)
    res = Result("reason")
    shacl_ready = bool(planned) and _generated_shapes_preflight(ttl, res)
    if planned and not shacl_ready:
        for s in planned:
            res.add(f"shacl:{s.id}", "not_run", shapes.config_ref(cfg, s), reason="generated_shapes_invalid")
        res.not_proven.append("SHACL row comparisons did not run because generated shapes did not pass the "
                              "shacl-shacl syntax preflight")
    pair_ttl = shapes.pair_shapes_ttl(cfg, pairs) if pairs else ""
    pairs_ready = bool(pairs) and _pair_preflight(cfg, pairs, pair_ttl, res)
    if "shacl" in only:
        _shacl_not_proven(cfg, skipped, res)
    if "owl" in only and not use_owl:
        res.not_proven.append("owl: the configuration has no [ontology] section; the OWL checks were not run")
    if shacl_ready or use_owl or pairs_ready:
        conn = db.connect(cfg.source.dsn_env)
        try:
            if use_owl:
                check_owl_sources(conn, cfg)
            exported = _shacl(conn, cfg, build, planned, ttl, res) if shacl_ready else 0
            if getattr(args, "shacl_gold", False) and shacl_ready:
                _shacl_gold(conn, cfg, ttl, planned, res)
            if getattr(args, "jena", False) and shacl_ready:
                _shacl_jena(conn, cfg, ttl, planned, res, args)
            if pairs_ready:
                _shacl_pairs(conn, cfg, build, out, pairs, pair_ttl, exported, res)
            _empty_shacl_note(res)
            if use_owl:
                _owl(conn, cfg, build, java, res, args)
                if getattr(args, "synthetic_witnesses", False):
                    owl_witness.run(conn, cfg, java, res)
        finally:
            conn.close()
    for part in PARTS:
        if part not in only:
            res.add(f"scope:{part}", "not_run", "", reason="excluded_by_only")
    res.next_safe_action = next_action(cfg, res)
    return res


def _generated_shapes_preflight(ttl: str, res: Result) -> bool:
    try:
        conforms, count = shacl_check.validate_generated_shapes(ttl)
    except Exception:
        res.add(META_ID, "error", "shapes", reason="meta_validation_error")
        return False
    res.add(META_ID, "pass" if conforms else "fail", "shapes", violations=count, profile="shacl-shacl")
    res.not_proven.append("Generated SHACL preflight checks only the available shacl-shacl syntax subset; "
                          "this does not prove complete syntax coverage or business-rule semantics")
    return conforms


# ---- prerequisites --------------------------------------------------------------------------------------
def _only(args) -> list[str]:
    only = list(getattr(args, "only", None) or PARTS)
    bad = [x for x in only if x not in PARTS]
    if bad:
        raise StageError(f"--only accepts {','.join(PARTS)} (got {','.join(bad)})", EXIT_CONFIG)
    if getattr(args, "synthetic_witnesses", False) and "owl" not in only:
        raise StageError("--synthetic-witnesses requires OWL checks: include owl in --only", EXIT_CONFIG)
    if getattr(args, "explain_inconsistency", False) and "owl" not in only:
        raise StageError("--explain-inconsistency requires OWL checks: include owl in --only", EXIT_CONFIG)
    return only


def shapes_ttl(cfg, out: Path) -> str:
    """build/shapes.ttl, which must be what the configuration generates now (otherwise the views are stale too)."""
    f = Path(out) / "build" / "shapes.ttl"
    if not f.is_file():
        raise StageError("run `sxc.py build` first (no build/shapes.ttl in the output directory)", EXIT_CONFIG)
    text = f.read_text(encoding="utf-8")
    if text != shapes.shapes_ttl(cfg)[0]:
        raise StageError("build/shapes.ttl does not match crosscheck.toml (the shapes changed after build): rerun "
                         "`sxc.py build`, then reason", EXIT_CONFIG)
    return text


def _require(module: str, name: str, other: str) -> None:
    try:
        importlib.import_module(module)
    except Exception as e:  # noqa: BLE001 - a package that cannot be imported is as missing as an absent one
        raise StageError(f"{name} is not installed or cannot be imported ({type(e).__name__}): {INSTALL}, or run "
                         f"with --only {other}", EXIT_ENV) from e


def components(shacl: bool, use_owl: bool) -> str | None:
    """Import the packages the selected parts need (exit 3 naming the missing one); returns the java executable."""
    if shacl:
        _require("rdflib", "rdflib", "owl")
        _require("pyshacl", "pySHACL", "owl")
    if not use_owl:
        return None
    _require("owlready2", "owlready2", "shacl")
    java = owl.java_executable()
    if not java:
        raise StageError("Java is not available for HermiT: set SXC_JAVA to the java executable or put java on PATH "
                         "(Java 11 or later), or run with --only shacl", EXIT_ENV)
    return java


def check_owl_sources(conn, cfg) -> None:
    """The node and edge tables of the ontology's hierarchy exist with the configured columns (exit 2) and the check
    role can read them (exit 3), checked in the catalogs before any row is read."""
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    node, edge = cfg.entities[h.node], cfg.entities[h.edge]
    needed = [(f"entities.{h.node}", node.table, node.key[:1]), (f"hierarchies.{h.name}", edge.table, [h.parent, h.child])]
    if cfg.ontology.class_column:
        needed.append(("ontology.class_column", node.table, [cfg.ontology.class_column]))
    found = {}
    for ref, table, cols in needed:
        if table not in found:
            schema, name = ident.split(table)
            r = db.rows(conn, stage_build.SOURCE_SQL, s=schema, t=name)
            found[table] = r[0] if r else None
        info = found[table]
        if not info or not info["found"]:
            raise StageError(f"crosscheck.toml [{ref}]: table {table} does not exist in the connected database", EXIT_CONFIG)
        if not (info["usage"] and info["readable"]):
            raise StageError(f"the check role cannot read {table} (used by [{ref}]): grant it USAGE on the schema "
                             "and SELECT on the table", EXIT_ENV)
        missing = [c for c in cols if c not in info["columns"]]
        if missing:
            raise StageError(f"crosscheck.toml [{ref}]: column {missing[0]} not found in {table}", EXIT_CONFIG)


def _build_check(build: dict, check_id: str) -> dict:
    for c in build.get("checks", []):
        if isinstance(c, dict) and c.get("id") == check_id:
            return c
    return {}


def _db_error(e: Exception) -> str:
    """SQLSTATE of a database error; any other exception propagates."""
    code = shapes.sqlstate(e)
    if not code:
        raise e
    return code


def _empty(*sides) -> dict:
    """{"empty": True} for a comparison of sets that are all empty (a pass that compared nothing), else {}: the detail
    key V1 uses for a comparison with no row on either side. It never changes a status."""
    return {} if any(sides) else {"empty": True}


def _cut(ids: list) -> str:
    """Ids for a line: at most MAX_LISTED, then how many more."""
    text = ", ".join(ids[:MAX_LISTED])
    return text + (f", and {len(ids) - MAX_LISTED} more" if len(ids) > MAX_LISTED else "")


# ---- SHACL ------------------------------------------------------------------------------------------------
def _shacl_not_proven(cfg, skipped: dict, res: Result) -> None:
    if not cfg.shapes:
        res.not_proven.append("shacl: the configuration has no [[shapes]] entries")
    for s in cfg.shapes:
        if s.id in skipped:
            res.not_proven.append(f"shacl:{s.id}: no SHACL form ({skipped[s.id]}); checked only in SQL (shape:{s.id} in build)")


def _shacl(conn, cfg, build: dict, planned: list, ttl: str, res: Result) -> int:
    """The shape comparisons; returns the rows they counted against verify.shacl_max_rows (0 after a database
    error), to which the property-pair export adds its own."""
    try:
        compared = shacl_check.run(conn, cfg, ttl)
    except shacl_check.TooManyRows as e:
        for shape in planned:
            res.add(f"shacl:{shape.id}", "not_run", shapes.config_ref(cfg, shape),
                    reason="resource_limit", rows=e.rows, limit=e.limit)
        res.not_proven.append(f"shacl: {e.rows} rows to export exceed verify.shacl_max_rows = {e.limit}; no shape was "
                              "compared with SHACL")
        return e.rows
    except Exception as e:  # noqa: BLE001 - database errors become error checks with their SQLSTATE
        code = _db_error(e)
        for s in planned:
            res.add(f"shacl:{s.id}", "error", shapes.config_ref(cfg, s), sqlstate=code)
        return 0
    for s in planned:
        ref, got = shapes.config_ref(cfg, s), compared[s.id]
        if "validation_error" in got:   # only the shapes of the value group pySHACL could not validate
            res.add(f"shacl:{s.id}", "error", ref, reason="validation_failure", exception=got["validation_error"],
                    value_group=got["group"])
            continue
        built = _build_check(build, f"shape:{s.id}").get("status")
        if built not in ("pass", "fail"):
            res.add(f"shacl:{s.id}", "not_run", ref, reason="shape_not_built", build_status=built or "absent")
            res.not_proven.append(f"shacl:{s.id}: not compared (shape:{s.id} in build is {built or 'absent'}, so there "
                                  "is no view to compare with)")
            continue
        if got["sql_keys"] is None:
            res.add(f"shacl:{s.id}", "not_run", ref, reason="view_missing", build_status=built)
            res.not_proven.append(f"shacl:{s.id}: not compared ({naming.shape_view(cfg, s.id)} does not exist; rerun build)")
            continue
        flagged, viewed = got["shacl_keys"], got["sql_keys"]
        res.add(f"shacl:{s.id}", "pass" if flagged == viewed else "fail", ref, violations=len(viewed),
                shacl_focus_nodes=len(flagged), shacl_only=len(flagged - viewed), sql_only=len(viewed - flagged),
                severity=s.severity, kind=shapes.kind(s), rows_exported=got["rows"], value_group=got["group"],
                group_rows=got["group_rows"], view=naming.shape_view(cfg, s.id), **_empty(flagged, viewed))
    return next(iter(compared.values()))["rows"] if compared else 0


def _shacl_gold(conn, cfg, ttl: str, planned: list, res: Result) -> None:
    """The opt-in pySHACL gold comparison (``sxc.py reason --shacl-gold``).

    Each value group's data graph is validated twice — once plain
    (inference none, as _shacl does) and once with OWL-RL inference
    (pyshacl_gold) — and the two runs are compared shape by shape. A
    ``shacl:gold:<id>`` check passes when the runs agree and fails when they
    do not; a group pySHACL could not validate, or an oracle that is not
    installed, leaves its shapes not_run. This re-reads the rows in a second
    read-only snapshot, so the gold answers are from a later snapshot than
    the _shacl answers when the data changes between them; a disagreement
    caused by that is still reported, never silently dropped. A gold failure
    never changes a shacl:<id> verdict.
    """
    if not pyshacl_gold.available():
        for s in planned:
            res.add(pyshacl_gold.gold_check_id(s.id), "not_run", shapes.config_ref(cfg, s),
                    reason="gold_oracle_unavailable")
        res.not_proven.append("shacl:gold did not run (pySHACL is not installed here)")
        return
    if conn is None:
        # No database to export graphs from (direct callers and tests pass
        # None): the gold comparison cannot run, so its shapes stay not_run
        # instead of crashing in export_graphs' read-only transaction.
        for s in planned:
            res.add(pyshacl_gold.gold_check_id(s.id), "not_run", shapes.config_ref(cfg, s),
                    reason="db_unavailable")
        res.not_proven.append("shacl:gold did not run (no database connection)")
        return
    try:
        graphs = shacl_check.export_graphs(conn, cfg)
    except shacl_check.TooManyRows as e:
        for s in planned:
            res.add(pyshacl_gold.gold_check_id(s.id), "not_run", shapes.config_ref(cfg, s),
                    reason="resource_limit", rows=e.rows, limit=e.limit)
        return
    except Exception as e:  # noqa: BLE001 - a database error leaves every gold check errored, like _shacl
        code = _db_error(e)
        for s in planned:
            res.add(pyshacl_gold.gold_check_id(s.id), "error", shapes.config_ref(cfg, s), sqlstate=code)
        return
    graph_of_shapes = shacl_check.shapes_graph(ttl)
    grouped = shacl_check.groups(planned)
    for name, members in grouped:
        try:
            plain = shacl_check.validate(graphs[name], graph_of_shapes)
            gold = pyshacl_gold.gold_validate(graphs[name], graph_of_shapes)
        except Exception as e:  # noqa: BLE001 - one group's failure must not hide the other groups' answers
            error = str(e) if isinstance(e, shacl_check.ValidationError) else type(e).__name__
            for s in members:
                res.add(pyshacl_gold.gold_check_id(s.id), "error", shapes.config_ref(cfg, s),
                        reason="validation_failure", exception=error, value_group=name)
            continue
        compared = pyshacl_gold.compare_runs(cfg, members, plain, gold)
        for s in members:
            got = compared[s.id]
            res.add(pyshacl_gold.gold_check_id(s.id), "pass" if got["agree"] else "fail",
                    shapes.config_ref(cfg, s), plain_keys=len(got["plain_keys"] or ()),
                    gold_keys=len(got["gold_keys"] or ()), plain_only=len(got["plain_only"]),
                    gold_only=len(got["gold_only"]), value_group=name)
    res.not_proven.append(GOLD_NOTE)


def _no_row(c) -> bool:
    """Whether an empty SHACL comparison had no row to check at all, by its detail: the value group of a shacl:<id>
    check exported no row (group_rows 0: no row of its target entity or of any other entity the group reads), or the
    pair export of a shacl:pair:<id> check held none (rows_exported 0: shacl_check.run_pairs counts the rows of every
    pair entity compared in the run, the same number for each pair check). A shape whose target is empty while another
    entity of its value group, or for a pair check another compared pair entity, has rows is not named here: its
    detail does not say so."""
    key = "rows_exported" if c.id.startswith(PAIR_PREFIX) else "group_rows"
    return c.detail.get(key) == 0


def _empty_shacl_note(res: Result) -> None:
    """One not_proven line for every shacl:<id> and shacl:pair:<id> check of this run that passed with no key flagged
    by either side (detail empty = true), naming those that had no row to check at all."""
    empty = [c for c in res.checks if c.id.startswith("shacl:") and c.id != META_ID and c.detail.get("empty")]
    if not empty:
        return
    no_row = [c.id for c in empty if _no_row(c)]
    res.not_proven.append(f"{_cut([c.id for c in empty])}: {EMPTY_SHACL_NOTE}"
                          + (f"; {_cut(no_row)} {NO_ROW_NOTE}" if no_row else ""))


# ---- property pairs (verify.shacl_pairs) -------------------------------------------------------------------
def _pair_base(s) -> dict:
    _a, op, _b = shapes.pair_form(s)
    path, param, other = shapes.pair_constraint(s)
    return {"op": op, "constraint": param, "path_column": path, "compare_column": other}


def _pair_not_run(cfg, s, res: Result, reason: str, **detail) -> None:
    res.add(f"shacl:pair:{s.id}", "not_run", shapes.config_ref(cfg, s), reason=reason, **detail, **_pair_base(s))
    res.not_proven.append(f"{PAIR_PREFIX}{s.id}: not compared ({reason}); shacl:{s.id} stays checked only in SQL")


def _pair_preflight(cfg, pairs: list, pair_ttl: str, res: Result) -> bool:
    """The generated pair shapes through the same shacl-shacl preflight as shapes.ttl. On failure every pair check
    is not_run (generated_shapes_invalid) and no pair row is read; shacl:meta:generated stays about shapes.ttl."""
    try:
        conforms, count = shacl_check.validate_generated_shapes(pair_ttl)
        detail = {"meta_violations": count}
    except Exception:  # noqa: BLE001 - a fixed code, never the engine's message
        conforms, detail = False, {"meta_error": "meta_validation_error"}
    if not conforms:
        for s in pairs:
            _pair_not_run(cfg, s, res, "generated_shapes_invalid", **detail)
    return conforms


def _build_sql(out: Path) -> str:
    """build/build.sql as written (no newline translation), '' when absent."""
    f = Path(out) / "build" / "build.sql"
    return f.read_bytes().decode("utf-8") if f.is_file() else ""


def _view_statement(cfg, s) -> str:
    """The statement build records in build.sql when it creates the shape's view from the configuration as it is now."""
    return f"CREATE OR REPLACE VIEW {ident.qualified(naming.shape_view(cfg, s.id))} AS\n{shapes.violation_sql(cfg, s)};"


def _shacl_pairs(conn, cfg, build: dict, out: Path, pairs: list, pair_ttl: str, rows_before: int, res: Result) -> None:
    """One shacl:pair:<id> check per shape with a pair form, in configuration order, after the shape comparisons.
    A shape is compared only when build created its view from the predicate as configured now (shape_not_built,
    view_stale otherwise); run_pairs decides the rest in its own read-only snapshot, so a pair query can never turn
    a shacl:<id> check into an error. A database error there, even on one entity, makes every shape that reached
    run_pairs an error with its SQLSTATE, as _shacl does for the shape comparisons. The not-proven line of a shape
    changes only when its pair check passed or failed."""
    recorded, decided, eligible = _build_sql(out), {}, []
    for s in pairs:
        built = _build_check(build, f"shape:{s.id}").get("status")
        if built not in ("pass", "fail"):
            decided[s.id] = {"reason": "shape_not_built", "build_status": built or "absent"}
        elif _view_statement(cfg, s) not in recorded:
            decided[s.id] = {"reason": "view_stale", "build_status": built}
        else:
            eligible.append(s)
    try:
        decided.update(shacl_check.run_pairs(conn, cfg, eligible, pair_ttl, rows_before) if eligible else {})
    except Exception as e:  # noqa: BLE001 - database errors become error checks with their SQLSTATE
        code = _db_error(e)
        decided.update({s.id: {"sqlstate": code} for s in eligible})
    compared = False
    for s in pairs:
        cid, ref, got = f"shacl:pair:{s.id}", shapes.config_ref(cfg, s), decided[s.id]
        if "reason" in got:
            _pair_not_run(cfg, s, res, **got)
        elif "sqlstate" in got:
            res.add(cid, "error", ref, sqlstate=got["sqlstate"], **_pair_base(s))
        elif "validation_error" in got:
            res.add(cid, "error", ref, reason="validation_failure", exception=got["validation_error"], **_pair_base(s))
        else:
            flagged, viewed = got["shacl_keys"], got["sql_keys"]
            base = _pair_base(s)
            res.add(cid, "pass" if flagged == viewed else "fail", ref, **base, column_types=got["column_types"],
                    violations=len(viewed), shacl_focus_nodes=len(flagged), shacl_only=len(flagged - viewed),
                    sql_only=len(viewed - flagged), rows_exported=got["rows"], severity=s.severity,
                    view=naming.shape_view(cfg, s.id), **_empty(flagged, viewed))
            a, op, b = shapes.pair_form(s)
            old = f"shacl:{s.id}: no SHACL form (sql_violation); checked only in SQL (shape:{s.id} in build)"
            new = (f"shacl:{s.id}: no SHACL form in build/shapes.ttl (sql_violation); its predicate t.{a} {op} t.{b} "
                   f"was compared with pySHACL as sh:{base['constraint']} by {cid}")
            res.not_proven[:] = [new if line == old else line for line in res.not_proven]
            compared = True
    if compared:
        res.not_proven.append(PAIR_NOTE)


# ---- OWL and V5 -------------------------------------------------------------------------------------------
def _closure_reason(conn, cfg, build: dict, h) -> str:
    """'' when the closure table can be compared with OWL, else why not (a key of WHY)."""
    c = _build_check(build, f"closure:{h.name}")
    if c.get("status") != "pass":
        return "closure_not_passed"
    if (c.get("detail") or {}).get("dropped_cycle_edges"):
        return "cycle_edges_dropped"
    if not owl.closure_table_exists(conn, cfg):
        return "closure_table_missing"
    return ""


def _v5_ids(cfg) -> list[tuple[str, str]]:
    h = cfg.ontology.hierarchy
    return [(f"v5:closure:{h}", f"hierarchies.{h}")] + [(f"v5:defined:{d.name}", f"ontology.defined[{j}]")
                                                        for j, d in enumerate(cfg.ontology.defined)]


def _v5_not_run(cfg, res: Result, reason: str) -> None:
    for cid, ref in _v5_ids(cfg):
        res.add(cid, "not_run", ref, reason=reason)


def _owl(conn, cfg, build: dict, java: str, res: Result, args=None) -> None:
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    why = _closure_reason(conn, cfg, build, h)
    try:
        graph, sql_pairs, sql_members = owl.read(conn, cfg, closure_ready=not why)
    except owl.TooManyIndividuals as e:
        res.add("owl:consistency", "not_run", "ontology", reason="resource_limit",
                individuals=e.individuals, limit=e.limit)
        _v5_not_run(cfg, res, "resource_limit")
        res.not_proven.append(f"owl: {e.individuals} individuals exceed verify.owl_max_individuals = {e.limit}; the OWL "
                              "checks were not run")
        return
    except Exception as e:  # noqa: BLE001 - database errors become an error check with their SQLSTATE
        res.add("owl:consistency", "error", "ontology", sqlstate=_db_error(e))
        _v5_not_run(cfg, res, "owl_not_run")
        res.not_proven.append("v5: owl:consistency could not run, so the V5 comparisons were not run")
        return
    try:
        r = owl.reason(cfg, graph, java)
    except owl.ReasonerError as e:
        res.add("owl:consistency", "error", "ontology", reason="reasoner_error", exception=str(e))
        _v5_not_run(cfg, res, "owl_not_run")
        res.not_proven.append("v5: HermiT gave no answer, so the V5 comparisons were not run")
        return
    res.add("owl:consistency", "pass" if r.consistent else "fail", "ontology", individuals=r.individuals,
            node_rows=r.node_rows, outside_node_table=r.outside_node_table, edges=r.edges, hermit_ms=r.hermit_ms)
    if not r.consistent:
        if getattr(args, "explain_inconsistency", False):
            owl_explain.run(cfg, graph, java, args, res)
        _v5_not_run(cfg, res, "inconsistent")
        res.not_proven.append("v5: the ontology is inconsistent and so entails every statement; the V5 comparisons "
                              "were not run")
        return
    cid, ref = _v5_ids(cfg)[0]
    if why:
        res.add(cid, "not_run", ref, reason=why)
        res.not_proven.append(f"{cid}: not compared ({WHY[why].format(h=h.name)})")
    else:
        res.add(cid, "pass" if r.closure == sql_pairs else "fail", ref, owl_pairs=len(r.closure), sql_pairs=len(sql_pairs),
                owl_only=len(r.closure - sql_pairs), sql_only=len(sql_pairs - r.closure),
                **_empty(r.closure, sql_pairs))
        if not r.closure and not sql_pairs:
            res.not_proven.append(f"{cid}: the hierarchy has no closure pair in OWL or in SQL, so the comparison holds "
                                  "vacuously")
    for (cid, ref), d in zip(_v5_ids(cfg)[1:], cfg.ontology.defined):
        if d.name not in sql_members:
            res.add(cid, "not_run", ref, reason=why, kind=d.kind)
            res.not_proven.append(f"{cid}: not compared, its SQL definition reads the closure table "
                                  f"({WHY[why].format(h=h.name)})")
            continue
        found, defined = r.members[d.name], sql_members[d.name]
        res.add(cid, "pass" if found == defined else "fail", ref, kind=d.kind, owl_members=len(found),
                sql_members=len(defined), owl_only=len(found - defined), sql_only=len(defined - found),
                outside_node_table=r.outside[d.name], **_empty(found, defined))
        if not found and not defined:
            res.not_proven.append(f"{cid}: the class has no members in OWL or in SQL, so the comparison holds vacuously")
    if getattr(args, "elk", False):
        _elk_crosscheck(cfg, graph, res)
    if getattr(args, "oops", False):
        _oops_scan(cfg, graph, res)
    if getattr(args, "astrea", False):
        _astrea(cfg, graph, sql_members, res)
    if getattr(args, "owlrl", False):
        _owlrl_check(cfg, graph, res)


def _shacl_jena(conn, cfg, ttl: str, planned: list, res: Result, args=None) -> None:
    """The opt-in Jena cross-engine comparison (``sxc.py reason --jena``).

    Each value group's data graph is validated twice — once with pySHACL
    (shacl_check.validate, as _shacl does) and once with Apache Jena
    (shacl_corpus.validate_jena) — and the two reports are compared as
    (focus, path, component, severity) tuples (shacl_corpus.report_tuples
    and violation_tuples). A ``shacl:jena:<group>`` check passes when the
    tuple sets agree and fails when they do not; a group Jena could not
    validate, or an engine that is not installed, leaves its check
    not_run. This re-reads the rows in a second read-only snapshot, so
    the Jena answers are from a later snapshot than the _shacl answers
    when the data changes between them; a disagreement caused by that is
    still reported, never silently dropped. A Jena disagreement never
    changes a shacl:<id> verdict.
    """
    import os
    from pathlib import Path as _Path
    home = getattr(args, "jena_home", None) or os.environ.get("SXC_JENA_HOME")
    java = owl.java_executable()
    grouped = shacl_check.groups(planned)
    subset_mode = bool(getattr(args, "subset_acceptance", False))
    if not home or not _Path(home).is_dir() or not list(_Path(home).glob("lib/jena-shacl-*.jar")) or not java:
        for name, _members in grouped:
            res.add(f"shacl:jena:{name}", "not_run", "ontology", reason="jena_unavailable")
            if subset_mode:
                res.add(f"reason:subset:jena:{name}", "not_run", "ontology", reason="jena_unavailable")
        res.not_proven.append("shacl:jena did not run (no Apache Jena distribution: set --jena-home or "
                              "SXC_JENA_HOME, and Java on PATH or SXC_JAVA)")
        return
    try:
        graphs = shacl_check.export_graphs(conn, cfg)
    except shacl_check.TooManyRows as e:
        for name, _members in grouped:
            res.add(f"shacl:jena:{name}", "not_run", "ontology", reason="resource_limit",
                    rows=e.rows, limit=e.limit)
        return
    except Exception as e:  # noqa: BLE001 - database errors become error checks with their SQLSTATE
        code = _db_error(e)
        for name, _members in grouped:
            res.add(f"shacl:jena:{name}", "error", "ontology", sqlstate=code)
        return
    shape_graph = shacl_check.shapes_graph(ttl)
    for name, _members in grouped:
        try:
            py_report = shacl_check.validate(graphs[name], shape_graph)
            py_tuples = shacl_corpus.violation_tuples(py_report)
        except Exception as e:  # noqa: BLE001 - one group's failure must not hide the other groups' answers
            res.add(f"shacl:jena:{name}", "error", "ontology", reason="validation_failure",
                    exception=type(e).__name__, value_group=name)
            continue
        with tempfile.TemporaryDirectory(prefix="sxc_jena_") as tmp:
            data_path = _Path(tmp) / "data.ttl"
            shapes_path = _Path(tmp) / "shapes.ttl"
            data_path.write_text(graphs[name].serialize(format="turtle"), encoding="utf-8")
            shapes_path.write_text(ttl, encoding="utf-8")
            try:
                jena = shacl_corpus.validate_jena(_Path(home), java, data_path, shapes_path, JENA_TIMEOUT_MS)
                jena_tuples = {(t[0], t[1], t[2], t[3]) for t in jena.violations}
            except Exception as e:  # noqa: BLE001 - a Jena failure leaves only this group not_run
                res.add(f"shacl:jena:{name}", "not_run", "ontology", reason="jena_error",
                        exception=type(e).__name__, value_group=name)
                continue
        res.add(f"shacl:jena:{name}", "pass" if py_tuples == jena_tuples else "fail", "ontology",
                value_group=name, pyshacl_violations=len(py_tuples), jena_violations=len(jena_tuples),
                pyshacl_only=len(py_tuples - jena_tuples), jena_only=len(jena_tuples - py_tuples))
        if subset_mode:
            from . import flashprove
            subset = flashprove.subset_acceptance(py_tuples, jena_tuples)
            res.add(f"reason:subset:jena:{name}", subset["status"], "ontology", value_group=name,
                    fast_accepts_not_in_reference=subset["fast_accepts_not_in_reference"],
                    reference_only_accepts=subset["reference_only_accepts"],
                    reference_only_disclosed=subset["reference_only_disclosed"])
            if subset["reference_only_accepts"] > 0:
                res.not_proven.append(f"reason:subset:jena:{name}: the reference oracle accepted "
                                      f"{subset['reference_only_accepts']} item(s) the fast engine flagged "
                                      "(reference_only_accepts; conservative difference, not a failure)")
    res.not_proven.append(JENA_NOTE)


def _astrea(cfg, graph, sql_members: dict, res: Result) -> None:
    """The opt-in Astrea-derived shape comparison (``sxc.py reason
    --astrea``).

    The shapes astrea.generate_shapes derives from the ontology are
    validated with pySHACL against the ontology data graph
    (rdf_ontology.data_graph, enriched with the SQL defined-class
    memberships) and compared shape by shape with the violating keys
    astrea.expected_violations computes from the graph and the SQL
    definitions. A ``shacl:astrea:<id>`` check passes when the two agree
    and fails when they do not; a configuration with no derived shape
    leaves only a not_proven line. A pySHACL that cannot run leaves the
    shapes not_run. An Astrea disagreement never changes a shacl:<id>
    verdict, and a defined class whose SQL members could not be read
    (contains_class without a closure table) leaves its shape not_run.
    """
    ttl, described = astrea.generate_shapes(cfg)
    if not described:
        res.not_proven.append("shacl:astrea: the ontology implies no derived shape (no defined classes and no "
                              "no_children values); nothing was compared")
        return
    if importlib.util.find_spec("rdflib") is None or importlib.util.find_spec("pyshacl") is None:
        for d in described:
            res.add(f"shacl:astrea:{d['id']}", "not_run", d["ref"], reason="pyshacl_unavailable")
        res.not_proven.append("shacl:astrea did not run (rdflib and pySHACL are not installed here)")
        return
    try:
        conforms, count = shacl_check.validate_generated_shapes(ttl)
    except Exception:
        for d in described:
            res.add(f"shacl:astrea:{d['id']}", "error", d["ref"], reason="meta_validation_error")
        return
    if not conforms:
        for d in described:
            res.add(f"shacl:astrea:{d['id']}", "not_run", d["ref"], reason="generated_shapes_invalid",
                    meta_violations=count)
        res.not_proven.append("shacl:astrea did not run because the derived shapes failed the shacl-shacl "
                              "syntax preflight")
        return
    try:
        data = rdf_ontology.data_graph(cfg, graph, defined_members=sql_members)
    except rdf_ontology.MembershipMismatch:
        for d in described:
            res.add(f"shacl:astrea:{d['id']}", "error", d["ref"], reason="membership_mismatch")
        return
    except ValueError as e:
        for d in described:
            res.add(f"shacl:astrea:{d['id']}", "not_run", d["ref"], reason="resource_limit",
                    exception=type(e).__name__)
        return
    try:
        report = shacl_check.validate(data, shacl_check.shapes_graph(ttl))
    except Exception as e:  # noqa: BLE001 - a validation failure leaves every Astrea shape errored
        for d in described:
            res.add(f"shacl:astrea:{d['id']}", "error", d["ref"], reason="validation_failure",
                    exception=type(e).__name__)
        return
    actual = astrea.focus_keys(report, astrea.shape_iris(cfg, described))
    expected = astrea.expected_violations(cfg, graph, sql_members)
    compared = astrea.compare(expected, actual)
    from rdflib import RDF, URIRef
    base = cfg.ontology.iri or naming.DEFAULT_IRI
    defined = {base + cls.name: cls.name for cls in cfg.ontology.defined}
    for d in described:
        cid = f"shacl:astrea:{d['id']}"
        targets = sum(1 for _ in data.subjects(RDF.type, URIRef(d["target"])))
        name = defined.get(d["target"])
        if name is not None:
            if name not in sql_members:
                res.add(cid, "not_run", d["ref"], reason="sql_members_unavailable")
                res.not_proven.append(f"{cid}: the SQL definition could not be evaluated")
                continue
            if targets != len(sql_members[name]):
                res.add(cid, "error", d["ref"], reason="membership_mismatch")
                continue
        if not targets:
            res.not_proven.append(f"{cid}: no target nodes on this snapshot")
        got = compared[d["id"]]
        res.add(cid, "pass" if got["agree"] else "fail", d["ref"], targets=targets,
                kind=d["kind"], source=d["source"], expected=len(expected[d["id"]]),
                flagged=len(actual[d["id"]]), expected_only=len(got["expected_only"]),
                actual_only=len(got["actual_only"]))
    res.not_proven.append(ASTREA_NOTE)


def _owlrl_check(cfg, graph, res: Result) -> None:
    """The opt-in owlrl RL-oracle comparison (``sxc.py reason --owlrl``).

    Only an OWL 2 RL ontology is routed to owlrl (owl_profile.route); a
    DL or EL ontology leaves a not_proven line and no check, because RL
    rules cannot see the complement and existential restrictions those
    ontologies use. On an RL ontology the data graph plus the TBox
    triples are closed with owlrl and the inferred node-class typings
    are compared with the typings the asserted subclass axioms imply:
    every individual asserted with an ontology class must be inferred
    as a node-class member, and nothing else may be. owlrl never
    changes a HermiT verdict: this check is a second opinion on the
    subclass fragment RL can see, and a disagreement is reported here
    for a human to look at.
    """
    route = owl_profile.route(cfg)
    if not route["owlrl_applicable"]:
        res.not_proven.append("owl:owlrl did not run (the ontology is OWL 2 "
                              f"{route['profile']}, not RL, so RL rules cannot see its restrictions)")
        return
    if not owlrl.available():
        res.add("owl:owlrl", "not_run", "ontology", reason="owlrl_unavailable", profile="RL")
        res.not_proven.append("owl:owlrl did not run (owlrl is not installed here: pip install owlrl rdflib)")
        return
    try:
        data = rdf_ontology.data_graph(cfg, graph)
        for triple in rdf_ontology.tbox_triples(cfg):
            data.add(triple)
    except ValueError as e:
        res.add("owl:owlrl", "not_run", "ontology", reason="resource_limit", exception=type(e).__name__)
        return
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    base = cfg.ontology.iri or naming.DEFAULT_IRI
    node_iri = base + h.node
    expected = set()
    for key, values in graph.nodes.items():
        if any(v in cfg.ontology.classes for v in values):
            expected.add(naming.rdf_node(cfg, h.node, [key]))
    try:
        inferred = owlrl.inferred_types(data, node_iri)
    except RuntimeError as e:
        res.add("owl:owlrl", "error", "ontology", reason="owlrl_error", exception=str(e))
        return
    compared = owlrl.compare_types(expected, inferred)
    res.add("owl:owlrl", "pass" if compared["agree"] else "fail", "ontology", profile="RL",
            expected=len(expected), inferred=len(inferred),
            expected_only=len(compared["expected_only"]), inferred_only=len(compared["inferred_only"]))
    res.not_proven.append(OWLRL_NOTE)


def _elk_crosscheck(cfg, graph, res: Result) -> None:
    """The opt-in ELK cross-check (``sxc.py reason --elk``).

    Only an OWL 2 EL ontology is routed to ELK (owl_profile.route); a DL
    ontology leaves a not_proven line and no check, because ELK cannot
    classify it. On an EL ontology the generated ontology is exported in OWL
    functional syntax (elk.functional_text, the same axioms HermiT reasons
    over) and the real ELK CLI classifies it: ``owl:elk`` passes when ELK
    runs and finds the ontology consistent, with the subsumptions it inferred
    beyond the asserted subclass axioms in its detail; an ELK inconsistency
    answer fails this check. ELK never changes a HermiT verdict: this check
    is a second opinion on the class hierarchy, and a disagreement between
    ELK's inferred subsumptions and the asserted ones is reported here for a
    human to look at.
    """
    route = owl_profile.route(cfg)
    if not route["elk_applicable"]:
        res.not_proven.append("owl:elk did not run (the ontology is OWL 2 DL, not EL, so ELK cannot classify it)")
        return
    if not elk.executable():
        res.add("owl:elk", "not_run", "ontology", reason="elk_unavailable", profile="EL")
        res.not_proven.append("owl:elk did not run (no ELK executable: set SXC_ELK_JAR or put elk on PATH)")
        return
    try:
        got = elk.classify_text(elk.functional_text(cfg, graph))
    except Exception as e:  # noqa: BLE001 - exporting the ontology is the only part that can raise here
        res.add("owl:elk", "error", "ontology", reason="ontology_export_error", exception=type(e).__name__)
        return
    if got["status"] != "pass":
        res.add("owl:elk", "error" if got["status"] == "error" else "not_run", "ontology",
                reason="elk_error" if got["status"] == "error" else "elk_unavailable",
                exception=got["reason"], profile="EL")
        return
    base = cfg.ontology.iri or naming.DEFAULT_IRI
    h = cfg.hierarchies[cfg.ontology.hierarchy]
    asserted = {(base + name, base + h.node) for name in cfg.ontology.classes.values()}
    inferred = sorted(f"{sub} -> {sup}" for sub, sup in got["subsumptions"] if (sub, sup) not in asserted)
    res.add("owl:elk", "pass" if got["consistent"] else "fail", "ontology", profile="EL",
            consistent=got["consistent"], unsatisfiable=got["unsatisfiable"][:MAX_LISTED],
            unsatisfiable_total=len(got["unsatisfiable"]),
            subsumptions=len(got["subsumptions"]),
            inferred=inferred[:MAX_LISTED], inferred_total=len(inferred))
    if not got["consistent"]:
        res.not_proven.append("owl:elk: ELK found the generated ontology inconsistent "
                              "(owl:Thing equivalent to owl:Nothing); compare with the HermiT "
                              "consistency answer before trusting either")
    elif inferred:
        res.not_proven.append(f"owl:elk: ELK inferred {len(inferred)} subsumption(s) beyond the asserted subclass "
                              "axioms; compare them with the HermiT answers before trusting either")


def _oops_scan(cfg, graph, res: Result) -> None:
    """The opt-in OOPS! design scan (``sxc.py reason --oops``).

    The generated ontology is uploaded to the OOPS! service (or
    SXC_OOPS_ENDPOINT), so this flag must only be used when that is
    acceptable. Every pitfall found becomes an ``oops:<code>`` check: fail
    for Critical, pass for Important/Minor (they are still listed). A scan
    that cannot run leaves a single ``oops:scan`` not_run check and changes
    nothing else.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="sxc_oops_") as tmp:
            path = owl.save_ontology(cfg, graph, Path(tmp) / "ontology.owl")
            text = path.read_text(encoding="utf-8")
    except Exception as e:  # noqa: BLE001 - saving the ontology is the only part that can raise here
        res.add("oops:scan", "error", "ontology", reason="ontology_save_error", exception=type(e).__name__)
        return
    got = oops.scan(text)
    if got["status"] == "not_run":
        res.add("oops:scan", "not_run", "ontology", reason="oops_unavailable", exception=got["reason"])
        res.not_proven.append("oops:scan did not run (the OOPS! service could not be reached)")
        return
    if not got["pitfalls"]:
        res.add("oops:scan", "pass", "ontology", pitfalls=0)
        return
    for pitfall in got["pitfalls"]:
        res.add(f"oops:{pitfall['code']}", "fail" if pitfall["importance"].lower() == "critical" else "pass",
                "ontology", importance=pitfall["importance"], name=pitfall["name"],
                affected=len(pitfall["affected"]), sxc_concern=pitfall["sxc_concern"])
    res.not_proven.append("oops: the generated ontology was uploaded to the OOPS! service for this scan")


# ---- next action ------------------------------------------------------------------------------------------
def _error_action(c) -> str:
    code = c.detail.get("sqlstate")
    if code:
        hint = ("raise source.statement_timeout_ms" if code == "57014"
                else f"fix [{c.config_ref}] in crosscheck.toml or the check role's privileges")
        return f"{c.id} hit a database error (SQLSTATE {code}): {hint}, then rerun reason"
    if c.detail.get("reason") == "reasoner_error":
        return ("HermiT did not run: check Java with `sxc.py doctor --require reason` (SXC_JAVA or java on PATH, Java 11 "
                "or later), then rerun reason")
    if c.id.startswith(PAIR_PREFIX):
        return (f"{c.id}: pySHACL could not validate the property-pair shapes generated by reason: rerun reason, and "
                "report a defect with the exception type if it persists (verify.shacl_pairs = false leaves them out)")
    return f"{c.id}: pySHACL could not validate build/shapes.ttl: rerun build, then reason"


def next_action(cfg, res: Result) -> str:
    """One sentence for the agent: the first error, else every disagreement to look at, else what blocks a check."""
    checks = [c for c in res.checks if not c.id.startswith("scope:")]
    narrowed = len(checks) < len(res.checks)
    if not checks:
        return ("nothing was compared (see not_proven): add [[shapes]] with a SHACL form or an [ontology] section, or "
                "raise the verify limits, then rerun reason" + (" without --only" if narrowed else ""))
    errors = [c for c in checks if c.status == "error"]
    if errors:
        return _error_action(errors[0])
    failed = [c for c in checks if c.status == "fail"]
    clauses = []
    if any(c.id == META_ID for c in failed):
        clauses.append("generated SHACL failed the syntax preflight: review the shapes generator and [[shapes]] "
                       "configuration, then rerun build")
    if any(c.id == "owl:consistency" for c in failed):
        h = cfg.hierarchies[cfg.ontology.hierarchy]
        clauses.append(f"the rows contradict the ontology (an item of an ontology.no_children class with a child, or a key "
                       f"with two disjoint classes): fix the rows of {cfg.entities[h.edge].table} or "
                       f"{cfg.entities[h.node].table}, or the [ontology] entry")
    views = [c.detail["view"] for c in failed if c.id.startswith("shacl:") and c.id != META_ID]
    if views:
        clauses.append(f"SHACL and SQL disagree on which rows violate a shape: compare the keys in {', '.join(views)} with "
                       "the rule (NULL handling, key types, numeric column types; see references/pitfalls.md), fix the "
                       "[[shapes]] entries and rerun build")
    for c in failed:
        if c.id.startswith("v5:closure:"):
            clauses.append(f"the OWL closure differs from {naming.closure_table(cfg, c.id.split(':', 2)[2])}: rerun build, "
                           "and report a defect with the counts if it persists")
    refs = [c.config_ref for c in failed if c.id.startswith("v5:defined:")]
    if refs:
        clauses.append(f"defined classes differ from their SQL definitions: check ontology.class_column, ontology.classes "
                       f"and the kind and class of {', '.join(refs)}")
    if any(c.id.startswith("v5:witness:") for c in failed):
        clauses.append("synthetic defined-class translations differ from the independent expected memberships: "
                       "review the OWL and SQL definitions named by the v5:witness checks")
    if clauses:
        return "; ".join(clauses) + "; then rerun reason"
    reasons = {c.detail.get("reason") for c in checks if c.status == "not_run"}
    if reasons & set(BUILD_REASONS):
        return "some checks need a passing build: fix the build failures, rerun `sxc.py build`, then rerun reason"
    if "resource_limit" in reasons:
        return ("selected checks exceeded a resource limit: review verify.shacl_max_rows, verify.owl_max_individuals "
                "and the input size, then rerun reason" + (" without --only" if narrowed else ""))
    if "cycle_edges_dropped" in reasons:
        return ("the closure leaves out the edges inside cycles (on_cycle = report): fix the cycles in the data so V5 "
                "compares the whole hierarchy, then rerun build and reason")
    if reasons & {"configuration_gap", "configured_class_unsatisfiable", "synthetic_inconsistent", "no_defined_classes"}:
        return ("some synthetic witnesses could not run with the configured ontology: review the v5:witness reasons "
                "and the referenced ontology.defined entries, then rerun reason")
    if narrowed:
        return ("--only left a part of reason out (the scope:* check): rerun reason without --only before reporting a "
                "result")
    # last: the causes of these stay in the data or the schema, so they would hide every clause after them on each run
    pair_reasons = {c.detail.get("reason") for c in checks if c.status == "not_run" and c.id.startswith(PAIR_PREFIX)}
    if pair_reasons:
        return (f"some shacl:pair checks could not compare their predicate with SHACL ({', '.join(sorted(pair_reasons))}): "
                "those rules stay checked only in SQL and reason cannot pass while they are not_run; see each check's "
                "reason (column types, NaN or infinities, repeated keys, the pair-shape preflight), or set "
                "verify.shacl_pairs = false, then rerun reason")
    return "run `sxc.py cube` to generate the Cube model and check that Cube serves it"
