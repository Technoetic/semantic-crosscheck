"""rdfunit diagnostic stage: schema-derived minimum-count tests (v0.50.0).

Why: reason and verify can pass vacuously on an empty layer (limitation
(b)): a comparison of two empty sets holds, and the run says so only in
a NOT PROVEN line. This stage runs the tests rdfunit.generate_tests
derives from the configuration — one per entity, "this class must have
at least one row" — against the same database, so an empty layer fails
here explicitly instead of passing silently elsewhere.

The stage is diagnostic: its checks (``rdfunit:<entity>``) are not part
of the default report verdict. A database error leaves only the
affected entity ``error`` with its SQLSTATE. The SPARQL form of each
test is recorded in the check detail (``sparql``) so a reader can run
the same question against a SPARQL endpoint; only the SQL form is
executed here.
"""

from . import db, rdfunit
from .result import Result


def prepare_run(args, out):
    """CLI preflight: --minimum must be at least 1. It reads no database
    and mutates nothing."""
    from .result import EXIT_CONFIG, StageError
    minimum = getattr(args, "minimum", rdfunit.DEFAULT_MINIMUM)
    if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum < 1:
        raise StageError("rdfunit: --minimum must be an integer of at least 1", EXIT_CONFIG)


def run(cfg, args, out) -> Result:
    """One rdfunit:<entity> check per entity, in configuration order.
    An entity with no rows fails (count 0); an entity whose count cannot
    be read is error with its SQLSTATE."""
    res = Result("rdfunit")
    tests = rdfunit.generate_tests(cfg, getattr(args, "minimum", rdfunit.DEFAULT_MINIMUM))
    if not tests:
        res.not_proven.append("rdfunit: the configuration has no entities")
        return res
    try:
        conn = db.connect(cfg.source.dsn_env)
    except Exception as e:  # noqa: BLE001 - a database error leaves every entity errored, with the SQLSTATE only
        from . import shapes
        code = shapes.sqlstate(e)
        if not code:
            raise e
        for test in tests:
            res.add(test["id"], "error", f"entities.{test['entity']}", sqlstate=code)
        return res
    try:
        results = rdfunit.run_tests(conn, cfg, tests)
    finally:
        conn.close()
    for test in tests:
        got = results[test["id"]]
        detail = {"count": got["count"], "minimum": got["minimum"], "sparql": test["sparql"]}
        if got["status"] == "error":
            res.add(test["id"], "error", f"entities.{test['entity']}", sqlstate=got.get("sqlstate", ""), **detail)
        else:
            res.add(test["id"], got["status"], f"entities.{test['entity']}", **detail)
    empty = rdfunit.empty_entities(results)
    if empty:
        res.not_proven.append(f"rdfunit: {', '.join(empty)} {'has' if len(empty) == 1 else 'have'} no rows: "
                              "any comparison over an empty layer holds vacuously, so treat its pass as unproven "
                              "until rows exist")
    return res
