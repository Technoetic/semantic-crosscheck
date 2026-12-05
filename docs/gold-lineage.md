# Gold SQL view lineage

When a reference query reads a view that reads the generated output, a matching Cube result can give the impression that two independent definitions agree. The optional relation check follows the view definitions supplied alongside the project. This check runs during ordinary `verify` and affects how `report` counts V1, V2, and mutant detections.

Declare a local PostgreSQL SQL file relative to the configuration and list the physical tables you have verified as the independent sources. An empty base list is valid.

```toml
[verify.gold_lineage]
ddl = "gold/reviewed_views.sql"
base_tables = ["source.orders"]
```

For example, this file declares a generated path and an independent path.

```sql
CREATE VIEW audit.expanded AS SELECT * FROM sxc_out.parts_closure;
CREATE VIEW audit.indirect AS SELECT * FROM audit.expanded;
CREATE VIEW audit.orders AS SELECT * FROM source.orders;
```

Install the pinned optional PostgreSQL 17 parser from `requirements/sql-structure.txt` in the verification environment. Run the normal verify and report stages. The DDL is parsed offline. These statements never run against the database.

| Gold SELECT source | Recorded lineage | Effect |
| --- | --- | --- |
| `audit.indirect` | `generated_dependency` | Counts as generated evidence. |
| `audit.orders` | `no_observed_dependency` | The declared relation graph reaches a listed base table. The normal generated-text check still applies. |
| An undeclared relation | `unresolved` | Cannot count as authored evidence. |

Verify records one of these fixed labels per gold ID. Report groups the IDs by label. Absence of a traced edge establishes only what this supplied DDL and base-table list show. Confirm that the definitions and base-table classifications match the deployment. The report guards freshness using the captured DDL bytes in the gold-input fingerprint. Editing the DDL requires a new verify run.

The supported profile is a file of at most 64 ordinary schema-qualified `CREATE VIEW ... AS SELECT` statements, with up to 256 explicitly named base tables and 64 KiB each of DDL or gold SQL. Use qualifying schema names for relations. Nonrecursive SELECT CTEs can refer to earlier CTEs and subqueries can refer to visible CTEs. A missing parser or file, unsupported DDL, conflicting definitions, cycles, table-valued functions, recursive CTEs, unknown scalar functions or exhausted traversal bounds leave the affected query unresolved. Common aggregate functions are interpreted with their ordinary PostgreSQL meaning. The check follows relation references; dynamic SQL, implicit dependencies through casts/operators and the production search path require separate review.

Each gold SELECT gets its own allowance of 10,000 visits to the parsed query tree and a maximum traversal depth of 64 (root at depth zero). These limits include SQL syntax as well as references to views. The checker parses the supplied definitions once and follows each use of a view at its actual position in the query. If either limit is exceeded, the whole query is recorded as `unresolved`, even if an earlier branch reached a generated relation. Running a shorter query first or repeating the same query gives the same lineage classification. In the absence of a separate direct generated-text match, an unresolved query contributes to the report's `unclassified` evidence.

The project considered multi-statement relation lineage in [SQLLineage](https://github.com/reata/sqllineage/blob/c6fdc6455423f3147c73de1c7bf1a31d1a5bb5be/README.md#L60). The implementation reuses this plugin's existing optional pglast binding.

## Compare the deployment

Set `check_deployed = true` inside `[verify.gold_lineage]` and run the usual `verify` command. The default is false. The check role needs schema usage and table-level SELECT on the declared objects. The verifier queries the PostgreSQL 17 catalogs in a short read-only repeatable-read transaction under the configured statement timeout. It compares each ordinary view's set of direct relation dependencies and confirms that each declared base is an ordinary or partitioned table. A view that still returns the same columns after switching from a source table to a generated table will have a different edge set.

`gold_lineage:deployed_relations` reports counts of matched, mismatched and unknown objects. A mismatch fails the check. Missing visibility, an unsupported server major or definition, a missing object, or a catalog result exceeding 4,096 rows leaves coverage unknown. A query through a mismatched or unknown relation receives unresolved lineage. The report records the observation made during verify; rerun verify after a schema change.

Caller-enforced CLI overrides (since v0.43.0): pass `--check-deployed` to `sxc.py verify` to force `check_deployed = true` regardless of the value written in `crosscheck.toml` (exits 2 with `EXIT_CONFIG` if `[verify.gold_lineage]` is absent from the configuration), and pass `--require-gold-observation` to force `verify.gold_observation = "require"` from the invocation. Active overrides are recorded under `evidence.caller_overrides` in `verify/result.json`. In `report --permitted-assumptions`, when `[verify.gold_lineage]` is configured or recorded without a passing `gold_lineage:deployed_relations` check, the closed-enum assumption `deployed_view_relations_unverified` is emitted so callers cannot silently accept offline-only DDL lineage.

Matching edges establish relation identity only. Filter changes, different columns of the same table, operator and function behavior, and later concurrent DDL require separate evidence. The approach draws on Stripe's catalog query for view dependencies. [pg-schema-diff v1.0.9](https://github.com/stripe/pg-schema-diff/blob/9ada4710c28718312557c84cca1be4b2557eed54/internal/queries/queries.sql#L487-L553)
