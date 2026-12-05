"""Point-in-time comparison of declared gold relation edges with the PostgreSQL 17 catalog."""
import json

from . import db


MAX_ROWS = 4096
# A LEFT join preserves the distinction between an empty edge set and a missing
# object, rule, or privilege. DISTINCT collapses column-level dependencies.
_EDGES = """
SELECT DISTINCT wanted.ns, wanted.rel, c.relkind,
       pg_catalog.has_schema_privilege(n.oid, 'USAGE')
         AND pg_catalog.has_table_privilege(c.oid, 'SELECT') AS readable,
       rw.oid IS NOT NULL AS has_rule, ref_ns.nspname, ref.relname
FROM pg_catalog.jsonb_to_recordset(CAST(:wanted AS pg_catalog.jsonb)) AS wanted(ns text, rel text)
LEFT JOIN pg_catalog.pg_namespace n ON n.nspname = wanted.ns
LEFT JOIN pg_catalog.pg_class c ON c.relnamespace = n.oid AND c.relname = wanted.rel
LEFT JOIN pg_catalog.pg_rewrite rw ON c.relkind = 'v' AND rw.ev_class = c.oid
      AND rw.rulename = '_RETURN' AND rw.ev_type = '1'
LEFT JOIN pg_catalog.pg_depend dep ON dep.classid = 'pg_catalog.pg_rewrite'::regclass
      AND dep.objid = rw.oid AND dep.refclassid = 'pg_catalog.pg_class'::regclass
      AND dep.deptype = 'n' AND dep.refobjid <> c.oid
LEFT JOIN pg_catalog.pg_class ref ON ref.oid = dep.refobjid
LEFT JOIN pg_catalog.pg_namespace ref_ns ON ref_ns.oid = ref.relnamespace
LIMIT :row_limit
"""


def check(engine, conn, timeout_ms):
    """Only fixed states and counts leave this module. Failure closes the opt-in credit gate."""
    requested = set(engine.views) | {tuple(name.split(".")) for name in engine.tables}
    states = dict.fromkeys(requested, "unknown")
    inspected = False
    if engine.ready:
        try:
            with db.read_only(conn, timeout_ms, isolation="repeatable read"):
                if db.server_version_num(conn) // 10000 == 17:
                    names = [{"ns": ns, "rel": rel} for ns, rel in sorted(requested)]
                    rows = conn.run(_EDGES, wanted=json.dumps(names), row_limit=MAX_ROWS + 1)
                    if len(rows) <= MAX_ROWS:
                        grouped = {}
                        for ns, rel, kind, readable, has_rule, ref_ns, ref in rows:
                            grouped.setdefault((ns, rel), []).append((kind, readable, has_rule, ref_ns, ref))
                        for name in requested:
                            if name in grouped:
                                states[name] = _compare(engine, name, grouped[name])
                        inspected = True
        except Exception:
            # Catalog errors may quote private relation names or connection details.
            states = dict.fromkeys(requested, "unknown")
    engine.deployed = states
    counts = {state: list(states.values()).count(state) for state in ("matched", "mismatched", "unknown")}
    status = "fail" if counts["mismatched"] else ("not_run" if counts["unknown"] or not inspected or not states else "pass")
    return status, counts


def _compare(engine, name, rows):
    kind, readable, has_rule, _, _ = rows[0]
    if not kind or not readable:
        return "unknown"
    if name not in engine.views:
        return "matched" if kind in ("r", "p") else "mismatched"
    if kind != "v":
        return "mismatched"
    if not has_rule:
        return "unknown"
    expected = engine.direct_relations(name)
    if expected is None:
        return "unknown"
    actual = {(ns, rel) for _, _, _, ns, rel in rows if rel is not None}
    return "matched" if expected == actual else "mismatched"
