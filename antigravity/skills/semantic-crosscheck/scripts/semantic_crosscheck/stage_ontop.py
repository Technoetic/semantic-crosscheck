"""Ontop diagnostic stage: SPARQL-to-SQL answers against direct SQL (v0.48.0).

Why: the reason stage compares a PostgreSQL closure, SHACL shapes, an OWL
ontology and a Cube model against gold SQL, but it has no independent SPARQL
implementation. Ontop (https://github.com/ontop/ontop, Apache-2.0) translates
a SPARQL query over a virtual RDF graph into SQL over the same relational
tables, without copying the data into RDF. This stage asks Ontop the
membership question for each configured entity ("which rows are members of
this class") and compares its answers with the keys a direct SQL read of the
entity's table returns. A disagreement means Ontop's translation and SXC's
own reading of the table differ on some row, and the disagreeing rows are
named in the check detail.

Ontop is Java and is NOT bundled. The stage needs two things the user
supplies:

  - an Ontop executable: ``SXC_ONTOP`` or ``ontop`` on PATH;
  - a JDBC properties file (``--properties FILE``): Ontop connects to the
    database itself, and SXC never hands it the DSN password. Without a
    properties file every entity is ``not_run`` (``ontop_properties_missing``).

The stage is diagnostic: its checks (``ontop:<entity>``) are not part of the
default report verdict. A run that cannot reach Ontop, or whose properties
file is missing, leaves every entity ``not_run``; an Ontop error leaves the
affected entities ``error`` with the exit status only. Ontop's answers and
the direct SQL read use different snapshots, so a disagreement on a changing
table is reported, never silently dropped.
"""

from pathlib import Path

from . import canon, db, ident, ontop, shapes
from .result import EXIT_CONFIG, Result, StageError


def prepare_run(args, out):
    """CLI preflight: --entity names must be plain identifiers (existence is
    checked against the configuration in run), and --properties must name a
    file when given. It reads no database and mutates nothing."""
    try:
        for entity in getattr(args, "entity", None) or []:
            ident.check(entity)
        properties = getattr(args, "properties", None)
        if properties and not Path(properties).is_file():
            raise ValueError("properties is not a file")
    except (OSError, TypeError, ValueError, AttributeError):
        raise StageError("ontop: invalid --entity or --properties", EXIT_CONFIG) from None


def _entities(cfg, wanted):
    """The entities to compare, in configuration order: the --entity list
    when given (unknown names are a configuration error), else every
    single-column-key entity. Multi-column-key entities cannot be addressed
    by one IRI template (ontop.build_obda_mapping) and are not_run with a
    reason instead of being silently skipped."""
    if wanted:
        for name in wanted:
            if name not in cfg.entities:
                raise StageError(f"ontop: unknown entity {name!r}", EXIT_CONFIG)
        return list(wanted)
    return list(cfg.entities)


def _direct_keys(conn, cfg, entity: str) -> set:
    """The key text of an entity's table, from one direct SQL read: text keys
    exact, other types in canonical lexical form (canon.key), booleans as
    true/false -- the same text ontop.answer_keys recovers from the answer
    IRIs. A NULL key stays a distinct marker: Ontop's IRI template produces
    no triple for it, so it disagrees instead of vanishing."""
    ent = cfg.entities[entity]
    key = ident.quote(ent.key[0])
    rows = conn.run(f"SELECT t.{key} FROM {ident.qualified(ent.table)} t") or []
    keys = set()
    for row in rows:
        value = canon.key(row[0])
        if value is None:
            keys.add("<NULL>")
        elif isinstance(value, bool):
            keys.add("true" if value else "false")
        else:
            keys.add(str(value))
    return keys


def run(cfg, args, out: Path) -> Result:
    """One ontop:<entity> check per entity. The mapping and the minimal
    ontology are generated from the configuration; Ontop answers the
    membership SPARQL for each entity; the answers are compared with the
    direct SQL keys of the same entity."""
    res = Result("ontop")
    entities = _entities(cfg, list(getattr(args, "entity", None) or []))
    if not entities:
        res.not_proven.append("ontop: the configuration has no entities")
        return res
    exe = ontop.executable()
    if not exe:
        for entity in entities:
            res.add(f"ontop:{entity}", "not_run", f"entities.{entity}", reason="ontop_unavailable")
        res.not_proven.append("ontop did not run (no Ontop executable: set SXC_ONTOP or put ontop on PATH)")
        return res
    properties = getattr(args, "properties", None)
    if not properties:
        for entity in entities:
            res.add(f"ontop:{entity}", "not_run", f"entities.{entity}", reason="ontop_properties_missing")
        res.not_proven.append("ontop did not run (no JDBC properties file: pass --properties FILE; "
                              "SXC never hands Ontop the DSN password)")
        return res
    mapping = ontop.build_obda_mapping(cfg)
    ontology = ontop.ontology_text(cfg)
    try:
        conn = db.connect(cfg.source.dsn_env)
    except Exception as e:  # noqa: BLE001 - a database error leaves every entity errored, with the SQLSTATE only
        code = shapes.sqlstate(e)
        if not code:
            raise e
        for entity in entities:
            res.add(f"ontop:{entity}", "error", f"entities.{entity}", sqlstate=code)
        return res
    try:
        for entity in entities:
            ref = f"entities.{entity}"
            if len(cfg.entities[entity].key) != 1:
                res.add(f"ontop:{entity}", "not_run", ref, reason="multi_column_key")
                res.not_proven.append(f"ontop:{entity}: not compared (multi-column key has no single IRI template)")
                continue
            try:
                direct = _direct_keys(conn, cfg, entity)
            except Exception as e:  # noqa: BLE001 - one entity's read error ends only that entity
                code = shapes.sqlstate(e)
                if not code:
                    raise e
                res.add(f"ontop:{entity}", "error", ref, sqlstate=code)
                continue
            got = ontop.run_query(ontop.sparql_membership(cfg, entity), mapping, ontology,
                                  exe=exe, properties=properties)
            if got["status"] != "pass":
                res.add(f"ontop:{entity}", "error" if got["status"] == "error" else "not_run", ref,
                        reason="ontop_error" if got["status"] == "error" else "ontop_unavailable",
                        exception=got["reason"])
                continue
            compared = ontop.compare_answers(ontop.answer_keys(cfg, entity, got["rows"]), direct)
            res.add(f"ontop:{entity}", "pass" if compared["agree"] else "fail", ref,
                    ontop_rows=len(got["rows"]), sxc_rows=len(direct),
                    ontop_only=len(compared["ontop_only"]), sxc_only=len(compared["sxc_only"]))
    finally:
        conn.close()
    return res
