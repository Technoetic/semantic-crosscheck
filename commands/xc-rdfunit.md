---
description: "Run schema-derived minimum-count tests so an empty layer fails instead of passing vacuously"
argument-hint: "[--minimum N] [--out DIR] [--quiet]"
---

Run the optional diagnostic `rdfunit` stage. It generates one minimum-count test per entity from the configuration — "this class must have at least N rows" — and runs it against the same database, so an empty layer fails here explicitly instead of passing silently in a comparison of two empty sets.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" rdfunit --config crosscheck.toml
```

- Each `rdfunit:<entity>` check passes when the entity's table has at least `--minimum` rows (default 1) and fails when it has fewer. A count of 0 is listed in `not_proven`: any comparison over an empty layer holds vacuously, so treat its pass as unproven until rows exist.
- The SPARQL form of each test (`ASK { ?s a <class> }`) is recorded in the check detail so a reader can run the same question against a SPARQL endpoint; only the SQL form (`SELECT count(*) FROM <table>`) is executed here, in the same read-only transaction as every other stage.
- The idea is borrowed from RDFUnit's Data Quality Test Patterns (Kontokostas et al., WWW 2014, Apache-2.0); RDFUnit itself is not invoked and no RDFUnit code is used.
- A database error leaves the affected entities `error` with the SQLSTATE only.
- `--out DIR` defaults to `.sxc` next to the configuration; `--quiet` prints only the summary.

The stage is diagnostic: its checks are not part of the default `report` verdict. See [the RDFUnit contract](../docs/rdfunit.md).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
