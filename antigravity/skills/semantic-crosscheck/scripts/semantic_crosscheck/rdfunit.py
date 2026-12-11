"""Schema-derived SPARQL quality tests, RDFUnit-style (v0.50.0).

Why: a comparison of two empty layers passes vacuously (limitation (b)):
reason lists nineteen NOT PROVEN lines for checks that compared nothing,
and a run with no rows at all still reports pass. RDFUnit (Kontokostas
et al., WWW 2014, https://github.com/AKSW/RDFUnit, Apache-2.0) generates
test cases from a schema — Data Quality Test Patterns (DQTP) turned into
SPARQL queries — and runs them against an endpoint. This module borrows
that *idea* and reimplements it for a configuration: no RDFUnit code is
used, and the RDFUnit tool itself is not invoked (its upstream
maintenance is sparse — the repository was last updated in September
2025 — so SXC does not take a runtime dependency on it).

Each entity gets one minimum-count test: the DQTP "a class must have at
least N instances", with N = 1 unless the caller passes a larger
minimum. The test is generated twice, in the two forms the pipeline
already speaks:

  - SPARQL (``sparql``): ``ASK { ?s a <class> }`` — the form an
    endpoint would run; kept as text, never executed here, so a reader
    can take it to any SPARQL endpoint;
  - SQL (``sql``): ``SELECT count(*) FROM <table>`` — the form this
    stage executes, in the same read-only transaction as every other
    stage, so the count is the snapshot the comparisons read.

``run_tests`` executes the SQL form and reports one result per test:
pass when the count reaches the minimum, fail when it does not — an
empty layer fails here instead of passing vacuously elsewhere. A test
whose SQL errors (a missing table, an unreadable view) is an error,
never a pass: absence of evidence is not evidence of absence.
"""

from . import ident, naming

DEFAULT_MINIMUM = 1


def generate_tests(cfg, minimum: int = DEFAULT_MINIMUM) -> list[dict]:
    """One minimum-count test per entity, in configuration order:
    {"id": "rdfunit:<entity>", "entity": name, "minimum": n,
    "sparql": "ASK { ?s a <class> }", "sql": "SELECT count(*) FROM
    <table>"}. The class IRI is the entity's RDF class
    (naming.rdf_entity_class); the SQL reads the entity's table with
    the project's own identifier quoting."""
    if minimum < 1:
        raise ValueError(f"minimum must be at least 1 (got {minimum!r})")
    tests = []
    for name in cfg.entities:
        ent = cfg.entities[name]
        tests.append({
            "id": f"rdfunit:{name}",
            "entity": name,
            "minimum": minimum,
            "sparql": f"ASK {{ ?s a <{naming.rdf_entity_class(cfg, name)}> }}",
            "sql": f"SELECT count(*) FROM {ident.qualified(ent.table)}",
        })
    return tests


def run_tests(conn, cfg, tests: list[dict]) -> dict[str, dict]:
    """Execute the SQL form of each generated test on one read-only
    connection: {test id: {"status": "pass" | "fail" | "error",
    "count": int | None, "minimum": int, "reason": str}}. A database
    error leaves only that test errored, with its SQLSTATE; it never
    turns an empty layer into a pass."""
    from . import shapes
    out = {}
    for test in tests:
        try:
            rows = conn.run(test["sql"])
        except Exception as e:  # noqa: BLE001 - one entity's read error ends only that test
            code = shapes.sqlstate(e)
            if not code:
                raise e
            out[test["id"]] = {"status": "error", "count": None, "minimum": test["minimum"],
                               "reason": "", "sqlstate": code}
            continue
        count = int(rows[0][0]) if rows else 0
        out[test["id"]] = {"status": "pass" if count >= test["minimum"] else "fail",
                           "count": count, "minimum": test["minimum"], "reason": ""}
    return out


def empty_entities(results: dict) -> list[str]:
    """The ids of the tests that failed because their layer is empty
    (count 0), in result order: the vacuity gate's headline."""
    return [tid for tid, got in results.items()
            if got["status"] == "fail" and got.get("count") == 0]
