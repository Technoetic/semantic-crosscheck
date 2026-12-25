# crosscheck.toml reference

Since v0.15.0: the optional [OKF metadata profile](../../../docs/okf.md)
uses explicit local configuration and selected Gold contracts without new
configuration keys. Export/preview never changes configuration, executes SQL,
or contributes operational report authority. Business-source paths/labels are
represented only by binding hashes in exported metadata.

`crosscheck.toml` is the single source of truth for every stage. The generated SQL, SHACL shapes, Cube
model and OWL ontology are derived from it; when a check fails, fix this file (or the gold SQL, or the
data), never the generated output. The demo configuration `demo/crosscheck.toml` uses every section.

Validation runs before any stage does work. An invalid entry stops the run with exit code 2 and a
message that names the entry where it can, for example `crosscheck.toml [measures.on_hand]: ...`.
Unknown option keys are rejected at the top level (only the tables below exist) and in `[source]`,
`[entities.*]`, `[hierarchies.*]`, `[[shapes]]`, `[measures.*]`, `[ontology]`, `[[ontology.defined]]`,
`[cube]`, `[verify]`, `[[gold]]`, `[gold.params.*]`, `[[gold.expect]]` and `[data_rules]`. User-defined keys in mappings such as
`ontology.classes`, measure filters, `gold.map` and parameter bindings remain supported; they are not option
names. The file is read as UTF-8, with or without a byte order mark.

## Conventions

- **Identifiers** (entity, hierarchy, measure, shape and gold ids, schema, table and column names) must
  be plain lower-case SQL identifiers: `^[a-z_][a-z0-9_]{0,62}$`. They are quoted when used in SQL;
  mixed-case or quoted names in the database are not supported.
- **Tables** are schema-qualified: `"schema.table"`.
- **Cube members** are written `cube.member`, for example `"m_on_hand.value"`. Cube names come from
  the configuration: `<entity>`, `<h>_closure`, `<h>_ancestor`, `<h>_descendant` and `m_<measure>`.
- **Credentials are never stored here.** `source.dsn_env`, `source.owner_dsn_env` and `cube.dsn_env`
  hold the NAME of an environment variable (`[A-Za-z_][A-Za-z0-9_]*`) that holds the DSN. Any other value
  is refused without being repeated in the message (which adds a hint when the value looks like a DSN),
  and a key named `dsn` or containing `password` is rejected in `[source]` and `[cube]`.
- **Integers** are type-checked: booleans, floats and strings are refused, and the limits in the tables
  below apply.
- Paths (`gold.sql`) are relative to the directory of `crosscheck.toml`. The output directory defaults
  to `.sxc` next to it.

## Top level

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | integer | required | Format version. Only `1` is supported. |

The other top-level keys are the tables `source`, `entities`, `hierarchies`, `shapes`, `measures`,
`ontology`, `cube`, `verify` and `gold`, and the optional `semantic_preflight` and `data_rules`; any other key
is exit 2.

## `[source]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `dsn_env` | string | `"SXC_PG_DSN"` | Name of the environment variable holding the check role's DSN (`postgresql://user@host:port/database`). |
| `owner_dsn_env` | string | `"SXC_PG_OWNER_DSN"` | Name of the environment variable holding the loader role's DSN; used only by `demo`. |
| `schemas` | list of strings | required | Source schemas. Every entity table must be in one of them. |
| `output_schema` | string | `"sxc_out"` | Schema owned by the check role, where closures, cycle examples and `v_shape_<id>` views are created. Must differ from every source schema. |
| `statement_timeout_ms` | integer | `60000` | `statement_timeout` for the stages' database transactions; at least 1000. A build waiting for another build of the same output schema counts against it. |
| `data_revision_sql_file` | string | `""` | Optional configuration-relative trusted SQL file returning exactly one nonempty text revision. Start/end probes and report freshness checks record only its hash. |
| `runtime_evidence` | boolean | `False` | Opt into actual full-pipeline runtime binding at build/reason/cube/verify boundaries and report. Requires both PG roles, Node, Java, HermiT and the selected installed Cube adapter. Missing or changed evidence fails closed. |

When `data_revision_sql_file` is configured, the source owner must update a never-reused, monotonically
advancing revision in the same transaction as **every** relevant data change. The probe must cover all
referenced source data; a partial counter or a manually changed environment value is insufficient.
If Cube uses a different DSN, both endpoints must return the same revision. Changed/missing bindings
invalidate evidence; probe failure cannot certify freshness. The contract does not share an MVCC
snapshot between independent SQL/Cube sessions and depends on the owner's revision discipline.
Without a probe, existing verdicts remain compatible and data freshness is explicitly `unbound` /
`not_proven`. Engine and probe-file fingerprints also participate in evidence freshness.
The engine fingerprint covers plugin Python/CLI sources, adapter source/lock inputs, Python version
and direct Python package-version metadata. By itself it does not identify the actual PostgreSQL,
Node.js or Java executable version, or establish an authenticated/tamper-proof evidence chain. Results produced
before this fingerprint existed must be rerun; compatibility applies to new runs without a revision probe.

### Actual runtime binding (opt-in)

```toml
[source]
# Keep the other required source keys.
runtime_evidence = true
```

This option observes each connected PostgreSQL source/Cube endpoint's `server_version_num` and
hashes allowlisted session/database semantics (timezone, date/interval style, encoding, collation,
database locale/ICU rules and collation versions, string/float/bytea settings, text-search
configuration and search path). Nullable locale/rule metadata is preserved exactly in the hash. The two
endpoint observations must agree. It records normalized versions from the actual selected Node and
Java executables, hashes the HermiT JAR and actual classpath contents used by owlready2, and hashes the selected Cube
adapter, native artifact and installed dependency contents. Package pins alone are insufficient.
Only normalized versions, fixed identifiers, counts and hashes are retained; no DSNs, hostnames,
local paths, raw process output or database setting values are saved.

The contract covers the **complete pipeline**, including a `build` run in this mode: all listed
components must already be available. No dependency install or service startup occurs. Version probes
have short deadlines and bounded output; artifact traversal has file/size limits and unsupported
links fail closed. npm `.bin` launch conveniences are excluded because the adapter starts Node and
`server.js` directly. Full installed-content hashing adds I/O at each stage boundary and report.
In this mode, nonempty `JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS` or `_JAVA_OPTIONS` are rejected with
a fixed reason code: otherwise injected JVM options/agents could affect HermiT without appearing in
the selected classpath evidence. Their contents are never retained. The default disabled mode keeps
the existing environment behavior.

A missing, errored or changed probe cannot preserve a previous PASS. Reports reject legacy evidence
without the runtime binding when this option is enabled. With `false` (default), no new runtime
database/subprocess probes occur, and the report explicitly labels actual runtime binding `unbound`.
Other operations, such as configured data-revision probes or normal stage work, still perform their
own existing I/O. Runtime fingerprints are observed boundary evidence, not binary attestation,
protection against between-probe replacement, or a shared PostgreSQL/Cube MVCC snapshot.

A DSN may carry the password in the URL (percent-encoded: reserved characters such as `/ # ? @ : %` in the
user name or password must be encoded); when it does not, `PGPASSWORD` is used. TLS settings go in the
DSN (case-insensitive parameter keys, no duplicate `sslmode`/`sslrootcert`): `?sslmode=disable|allow|prefer|require|verify-ca|verify-full`
and `sslrootcert=<file>` (or `system`), or via `PGSSLMODE` / `PGSSLROOTCERT` when omitted from the DSN; see
SECURITY.md for what each mode verifies (Cube refuses explicit `allow`/`prefer` with exit 3 rather than downgrading
to plaintext). `sslcert`, `sslkey`, `sslpassword`, `sslcrl`, `sslcrldir`, `sslcertmode`, `channel_binding`,
`sslnegotiation`, `target_session_attrs`, `sslminprotocolversion`, `sslmaxprotocolversion`, `gssencmode`,
`require_auth` and their `PG*` environment variables are refused. A malformed DSN is exit 3 naming only the variable.

## `[entities.<name>]`

One table per entity. `<name>` is an identifier and becomes the entity's Cube name and RDF class.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `table` | string | required | `"schema.table"`; the schema must be listed in `source.schemas`. |
| `key` | list of strings | required | Key columns identifying a row. A single-column key becomes the Cube primary key; a composite key gets a hidden synthetic key. Node entities and `class` targets need a single-column key. |

## `[hierarchies.<name>]`

A parent/child relation stored in an edge entity. `<name>` names the closure table `<name>_closure`,
the cycles table `<name>_cycles`, the Cube cubes `<name>_closure`, `<name>_ancestor` and
`<name>_descendant`, and the OWL properties `<name>` and `<name>_plus`.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `edge` | string | required | Entity holding one row per parent/child line. Several lines between the same pair form one edge whose quantity is their sum. |
| `node` | string | required | Entity whose single-column key identifies the nodes. |
| `parent` | string | required | Parent column of the edge entity. |
| `child` | string | required | Child column of the edge entity. |
| `quantity` | string | required | Quantity column of the edge entity. The closure's `qty` is the sum over all paths of the product of the edge quantities. |
| `max_depth` | integer | `32` | Longest path the closure may contain, 1 to 64. A longer path fails `closure:<h>` instead of being truncated. |
| `on_cycle` | string | `"error"` | `"error"`: a cycle fails `closure:<h>` and leaves the closure table untouched. `"report"`: edges inside each cycle are dropped, the rest is closed, and the cycles are reported. |
| `decision` | string | `""` | Since v0.61.0, optional ASTRA decision selection `"<decision>.<option>"` declared under `[decisions]`; selecting an excluded option is exit 2 naming ids only. |

## `[[shapes]]`

Data rules. Each shape becomes a SQL view `v_shape_<id>` with the key columns of the violating rows and,
when it has a SHACL form, a node shape in `build/shapes.ttl`. A shape needs at least one of `class`, a
bound, or `sql_violation`; when it has several, a row violating any of them violates the shape.

`reason` compares a shape with SHACL only when it has a separate SHACL form. A shape with `sql_violation`
(also when it has `class` or bounds as well) has none and is reported as not proven, "checked only in SQL",
instead of compared. Since 0.11.0, `verify.shacl_pairs = true` also compares a shape whose only
constraint is an `sql_violation` of exactly the form `t.<a> <op> t.<b>` as a SHACL property pair
(`shacl:pair:<id>`, below). A shape that combines `class` with bounds is compared: `build/shapes.ttl` gives it
two property shapes (`sh:class` on the column, the bounds on the same value written as a number), and a
row that violates either one violates the shape, as in its view. Its target and class-entity rows count
against `verify.shacl_max_rows` (releases up to 0.5.0 did not export such shapes).

Shapes on the same `target` and `path` that need different kinds of RDF value (a `class` shape and a
bound shape, or `class` shapes naming different entities; a shape with `class` and bounds counts as a `class`
shape here, since its bounds read a separate value predicate) are all compared: `reason` puts each shape in
the first value group in which its column carries no other kind of value, and validates each group on its own
data graph. Without such a shared column every shape is in one group (`main`) and the export is the same
as without groups. A shape that collides opens an extra group (`extra:1`, `extra:2`, ...), which exports
its target rows (and referenced keys) again; `verify.shacl_max_rows` counts the rows of all groups
together, so adding a colliding shape can push the export over the limit, and then every SHACL check,
not only the new shape's, is `not_run` (`resource_limit`).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `id` | string | required | Identifier, unique among shapes. |
| `target` | string | required | Entity whose rows are checked. |
| `path` | string | `""` | Column of the target checked by `class` and the bounds. |
| `class` | string | `""` | Referential rule: a non-null `path` value must be a key of this entity (single-column key). SHACL form: `sh:class`. |
| `min_exclusive` | number | none | `path` must be greater than this. SHACL form: `sh:minExclusive`. |
| `min_inclusive` | number | none | `path` must be at least this. SHACL form: `sh:minInclusive`. |
| `max_inclusive` | number | none | `path` must be at most this. SHACL form: `sh:maxInclusive`. |
| `sql_violation` | string | `""` | Trusted SQL predicate over the alias `t` that is true for violating rows, for example `"t.qty_open > t.qty_total"`. It has no SHACL form, so `reason` lists the shape as not proven. Since 0.11.0, with `verify.shacl_pairs = true` a predicate of exactly `t.<a> <op> t.<b>` is also compared (`shacl:pair:<id>`). Reports label it as trusted SQL. |
| `severity` | string | `"violation"` | `"violation"` fails `shape:<id>` when rows violate it; `"warning"` passes and reports the count. |
| `fk_ddl` | string | `"none"` | `"review_only"` writes a `NOT VALID` foreign-key statement for a `class` shape to `build/fk_review.sql`, for a person to review. It is never executed. |
| `decision` | string | `""` | Since v0.61.0, optional ASTRA decision selection `"<decision>.<option>"`. |

Bounds accept integers, floats or numeric strings and are compared as exact decimals. NULL values never
violate `class` or bound rules (SHACL treats a missing value as no value).

## `[measures.<name>]`

Aggregated values per node key, exposed as the Cube cube `m_<name>` with the dimension `key` and the
measure `value`.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `entity` | string | required | Entity holding the rows to aggregate. |
| `column` | string | required | Column to aggregate. |
| `agg` | string | required | `"sum"`, `"count"`, `"min"` or `"max"`. |
| `by` | string | required | Grain column; its values are node keys. Rows with a NULL grain are not part of the measure. |
| `filter` | table of lists | `{}` | Exact match on raw values, for example `{ status = ["FIRM"] }`. Values are strings or integers; each list is non-empty. |
| `filter_normalized` | table of lists | `{}` | Match on `upper(btrim(column))`. Values must already be upper-case and trimmed strings. A column cannot be in both filters. |
| `date_column` | string | `""` | Makes the measure row-level with a time dimension `ts`, for date-window gold queries. Date and timestamp-without-time-zone columns are exposed as UTC timestamps. |
| `closure_join` | string | `""` | `"ancestor"` or `"descendant"`: join the measure to that end of the closure cube. Needs exactly one hierarchy; not allowed with `date_column`. |
| `decision` | string | `""` | Since v0.61.0, optional ASTRA decision selection `"<decision>.<option>"`. |
| `node` | string | `""` | Entity whose key `by` refers to. Defaults to the node entity of the only hierarchy. |

## `[ontology]`

Optional. When present, `reason` builds an OWL ontology for one hierarchy (and `report` then requires
`reason`, as it does when there are `[[shapes]]`).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `iri` | string | `"https://example.org/sxc#"` | Base IRI for classes, properties, rows and shapes; an http(s) IRI ending with `#` or `/`. |
| `hierarchy` | string | required | Hierarchy modelled in OWL. |
| `class_column` | string | `""` | Column of the node entity holding the class value. V3 `additive` tests group the sum/count measures by it on every cube Cube joins through many-to-one or one-to-one steps (the node cube and the closure's ancestor and descendant copies); without it there are none. |
| `classes` | table of strings | `{}` | Column value to OWL class name, for example `{ raw = "RawMaterial" }`. Names match `^[A-Za-z_][A-Za-z0-9_]*$` and are distinct; the classes are pairwise disjoint subclasses of the node class. |
| `no_children` | list of strings | `[]` | Class values (keys of `classes`) whose items must not have children; each becomes the axiom `C SubClassOf not (<h> some Thing)`. A value may appear only once. |
| `defined` | list of tables | `[]` | Defined classes, written as `[[ontology.defined]]` entries (below). |

### `[[ontology.defined]]`

Defined classes compared with their SQL definition (`v5:defined:<name>`).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | required | OWL class name, distinct from the `classes` names. |
| `kind` | string | required | `"has_child"`, `"has_parent"`, `"contains_class"`, `"class_with_child"` or `"class_used_as_part"`. |
| `class` | string | `""` | Key of `classes`; required for `contains_class`, `class_with_child` and `class_used_as_part`. |

| kind | OWL definition | SQL definition (node-table rows only) |
|---|---|---|
| `has_child` | Node and (`<h>` some Thing) | parents of at least one edge |
| `has_parent` | Node and (inverse `<h>` some Thing) | children of at least one edge |
| `contains_class` | Node and (`<h>_plus` some C) | ancestors in the closure of a node of class C |
| `class_with_child` | C and (`<h>` some Thing) | parents of class C |
| `class_used_as_part` | C and (inverse `<h>` some Thing) | children of class C |

## `[cube]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | string | `"1.8.47"` | Cube release. Must equal the release this version of semantic-crosscheck pins (the adapter's lockfile and native hashes belong to it). |
| `port` | integer | `0` | Port on 127.0.0.1, 0 to 65535; `0` lets the adapter pick a free port. |
| `dsn_env` | string | `""` | Name of the environment variable with the DSN Cube uses; empty means `source.dsn_env`. Sessions are forced read-only either way. |
| `startup_timeout_s` | integer | `90` | Seconds to wait for the adapter to become ready; at least 1. |
| `query_timeout_s` | integer | `120` | Seconds to wait for one Cube query, including "Continue wait" polling; at least 1. It is also the `statement_timeout` of every Cube database session and Cube's own query timeout, so an abandoned query stops in PostgreSQL too. |

## `[verify]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `gold_lineage` | table | none | Set `ddl` to a config-relative SQL file of reviewed views and `base_tables` to verified schema-qualified physical tables. Optional `check_deployed = true` also compares direct relation dependencies with the PG17 catalog during verify. Unresolved paths lose authored credit. See [Gold view lineage](../../../docs/gold-lineage.md). |
| `sweep_k` | integer | `40` | Parameter values per gold query in V2, spread over its strata (k = ceil(sweep_k / strata) per stratum). At least 1. |
| `seed` | integer | `7` | Seed of the deterministic sampling order `md5(id \|\| seed), id` (strata and the 2,000-key sample of large V3 pair tests). Any integer. |
| `mutation_operators` | string or list | `"default"` | `"default"` or a list of V4 operator names: `closure_depth_shift`, `closure_path_count_one`, `closure_qty_single_path`, `measure_filter_drop`, `measure_normalization_drop`, `measure_agg_to_max`, `dated_shift_one_day`, `closure_join_swap`, `closure_end_swap`. An unknown name is exit 2 as soon as the verify stage starts, before any check runs. |
| `mutant_bindings` | integer | `3` | Bindings per stratum replayed against each mutant. At least 1. |
| `mutant_observation` | string | `"first"` | Since 0.24.0. `"first"` retains early stopping. Opt-in `"all"` observes every selected baseline-passing suite item within `mutant_max_items`, while keeping the first non-pass authoritative result. Writes diagnostic-only `verify/mutation-matrix.json`; errors and not-run cells are not detections. Increased execution cost; no report authority. Any other value is exit 2. |
| `mutant_max_items` | integer | `10000` | Logical replay items per mutant, counting each pair chunk and NULL group separately. At least 1; one error retry is within the same item. Without an earlier non-pass, exhaustion is `not_run` (`suite_budget`). In optional `all` observation an earlier non-pass remains authoritative when the later budget exhausts; the receipt is partial. Unexecuted items remain in `verify/mutation-coverage.json`. |
| `shacl_max_rows` | integer | `200000` | Upper bound on the rows exported to RDF for the SHACL comparison; at least 1. Above it each planned shape is `not_run` (`resource_limit`), with an explanation in `not_proven`; reason and report cannot pass. |
| `owl_max_individuals` | integer | `50000` | Upper bound on the individuals (node keys and edge endpoints) given to HermiT; at least 1. Above it OWL consistency and V5 checks are `not_run` (`resource_limit`), with an explanation in `not_proven`; reason and report cannot pass. |
| `shacl_pairs` | boolean | `False` | Since 0.11.0. Opt in to `shacl:pair:<id>` in `reason`: a shape whose only constraint is an `sql_violation` that is, as a whole, `t.<a> <op> t.<b>` with `>`, `>=`, `<` or `<=` (two different plain column names; no comment, cast, parenthesis, constant, `=` or `<>`) is translated to `sh:lessThanOrEquals` or `sh:lessThan` and compared with pySHACL on a separate export, against `v_shape_<id>`. Both columns must be of the base types `smallint`, `integer`, `bigint` or `numeric` (a domain over them is `column_type`) without NaN or infinities and the target keys unique; otherwise the check is `not_run` (`column_type`, `non_finite_values`, `duplicate_keys`), and reason and report cannot pass: change the column type or the data, or set `shacl_pairs = false`. The pair rows count against `shacl_max_rows` after the shape export (above it the pair checks are `not_run`, `resource_limit`). With the option on and a pair-form shape configured, `reason` needs rdflib and pySHACL (exit 3) and reads a `build/shapes.ttl` that matches the configuration (exit 2), even when no other shape is compared. `build/shapes.ttl` and every other check are unchanged; `false` runs none of it. |
| `pair_key_budget` | integer | `2000` | The largest distinct key count for which the baseline V3 run of a pair test compares every key, in chunks of 2,000 plus the NULL key group, instead of the 2,000-key sample; at least 2000, the default, which keeps the sample. The Cube queries grow with the number of chunks, and every key up to the budget is read in one statement under `source.statement_timeout_ms` (a timeout makes the test an `error`) and held in memory, so size it to the memory and time available; each Cube query reads its own snapshot (listed in `not_proven`). V4 replays every bounded baseline chunk and the NULL group using the retained key partition; only above this budget does it keep the sample. |
| `existence_witness` | boolean | `False` | Since 0.11.0. `true` adds a separate check `v3w:pair_witness:<member>+<member>` to every sampled or chunked V3 pair test: for each asked key that Cube's together answer holds but an alone answer leaves out, it reads in PostgreSQL whether the measure has a row satisfying its `cube_gen.where_sql` (for the closure `qty`, whether the closure table has the key), once in the key-read snapshot and once after the Cube queries, binding the same texts Cube's equals filter receives. Pass: every such key has no row and an empty (NULL) together value; fail: a key with rows in both reads, or one without rows but with a non-empty together value; not_run (`witness_incomplete`), only when no key fails, since a failing key takes precedence: a key missing from the together answer, a failed cast, another failed statement (`witness_error`), a change between the two reads or a member no configuration measure backs (`not_witnessed`); not_run (`pair_error`): a witnessed pair test that is an `error` after its key read. `asked_keys`, `incomplete_keys`, `undecided_keys` and `together_absent` count keys; the other labels count absences, one per key and measure an alone answer left out. It reuses the configuration's filters and reads only the keys an alone answer left out, so a pass shows that those keys have no qualifying row under the same filters, not data completeness, and keys an alone answer holds are not witnessed. Pair tests of at most 2,000 keys compare every key unfiltered and get no witness check. The pair test's own status, its D95 bound and V4 are unchanged, also when the witness fails; `false`, the default, changes no output. |
| `accepted_gaps` | list of strings | `[]` | Since 0.23.0. Known gaps of authored evidence. Each entry names an element (`measures.<m>`, `hierarchies.<h>`, or `ontology.class_column` when it is set), one of its facets (for example `m_<m>.value`, `m_<m>.ts`, `<node>+m_<m>`, `<h>_closure.qty`, `<h>_descendant.*`, `<entity>.<class_column>`), or a V4 check `v4:<operator>:<target>` of an operator on a target it applies to; anything else is exit 2 (the message gives the entry's position, not the entry). A facet without authored evidence that is listed here (or whose element is) is `accepted` in `verify/result.json` and gets the not_proven line "accepted by verify.accepted_gaps, so this is not proven" instead of the gap line. In disclose mode it never changes a status; in require mode (`gold_observation`) a listed kill stays `pass` and a listed facet is not a gap. |
| `gold_observation` | string | `"disclose"` | Since 0.23.0. `"disclose"` (the default) only discloses what authored evidence covers (the not_proven lines and the `evidence` key of `verify/result.json`) and changes no status. `"require"` (opt-in) turns those disclosures into statuses, and only ever a pass into a fail or not_run: a `v4:<operator>:<target>` mutant that only a check between generated layers (or of no known kind) killed is `fail` (`generated_only`, `unattributed`), or `not_run` (`suite_incomplete`) when suite items were left out; on full-scope runs every measure, hierarchy and `ontology.class_column` gets a check `gold_evidence:<element>`; a passing `v1:<gold>` of a gold query whose every comparison had zero rows is `not_run` (`no_rows_compared`); a not_proven line names the operators `mutation_operators` leaves out. `accepted_gaps` keeps a listed kill passing and a listed gap from failing. Any other value is exit 2. |
| `doctor_observation` | string | `"disclose"` | Since 0.26.0. `"disclose"` (the default) leaves `doctor` optional in `report` (recording a `not_proven` note when `doctor` did not run, while still failing if a present `doctor` result failed). `"require"` (opt-in; also available per run as `sxc.py report --require-doctor`) adds `doctor` to the required stages of `report` and checks its recorded `config_sha256`, `engine_sha256` and `revision_query_sha256`, so a missing, unconfigured, stale or non-passing `doctor` result prevents `report` from passing. Any other value is exit 2. |

## `[[gold]]`

Hand-written reference queries. The gold SQL is trusted code; it should compute its answer
independently (for example with its own recursive CTE instead of reading the generated closure table),
otherwise a shared mistake goes unnoticed.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `id` | string | required | Identifier, unique among gold queries. |
| `sql` | string | required | Path of the SQL file, relative to `crosscheck.toml`, read as UTF-8 with or without a byte order mark. One statement; parameters are written `:name` and bound as values (`stream` and `types` are reserved names); the query runs in a read-only transaction. |
| `key` | string or list of strings | required | Gold column(s) forming a unique row key. Each must be in `map`. |
| `cube_query` | table | `{}` | The Cube query: `dimensions`, `measures`, `filters`, `timeDimensions` (a `dateRange`, no `granularity`). Every string equal to `:<param>` is replaced by the binding, also inside lists. |
| `map` | table of strings | required | Gold column to Cube member. Must cover exactly the `cube_query` dimensions and measures. Each column is compared in the form of its member's Cube type: `string` as exact text, `number` as an exact decimal, `time` as a UTC timestamp, `boolean` as a boolean. |
| `zero_if_null` | list of strings | `[]` | Gold columns the gold SQL coalesces to 0; a Cube NULL counts as 0 there. The only declared equivalence. |
| `params` | table | `{}` | At most one swept parameter, as `[gold.params.<name>]` with exactly one of `strata` (list of `top`, `mid`, `leaf`, `leaf_parent`, `deep`, `shared`, `empty`; optional `hierarchy`), `values_of` (`"entity.column"`: every distinct non-null value) or `values` (explicit list). |
| `param_sets` | list of tables | `[]` | Explicit bindings for multi-parameter queries, for example `[{ date_from = "2026-01-01", date_to = "2026-03-31" }]`. Not together with `params`. |
| `pair_domain` | table | none | Independent finite `values` per parameter, optional partial `exclude` assignments and optional `triples` of three named axes. V2 reports coverage and observed outcomes for the supplied `param_sets`. [Configuration and limits](../../../docs/parameter-pair-coverage.md) |
| `decision` | string | `""` | Since v0.61.0, optional ASTRA decision selection `"<decision>.<option>"`. |
| `expect` | list of tables | `[]` | Literal expected-row cases, as `[[gold.expect]]` (below). Only the `expect` stage runs them; every stage validates them, and editing one changes `crosscheck.toml`, so `report` treats earlier operational results as stale until they are rerun. |

Without `params` and `param_sets` a gold query has one binding, `all`. An empty stratum is reported as
not proven, not as a failure. A binding whose gold and Cube rows are both empty passes; since 0.23.0
`verify/result.json` lists every V1/V2 check that compared no row (`zero_row_checks`; those of a stratum named
`empty`, which many gold queries answer with no row by design, in `empty_stratum_zero_row_checks`), and a gold query
whose every comparison that ran had zero rows on both sides gets a not proven line: add a binding, stratum or
parameter set with rows. With `verify.gold_observation = "require"` its passing `v1:<gold>` is `not_run`
(`no_rows_compared`).

Since 0.23.0 verify reads each gold SQL file for text copied from the generated layers: the output schema used as a
qualifier, the bare name of a generated relation (`<h>_closure`, `<h>_cycles`, `v_shape_<id>`, `v_rule_<id>`,
`v_rules_subjects`; any rule view is reported as the one item `relation:v_rule_*`, and case folds in ASCII only) or a
measure's generated filter clause verbatim. A gold query with such text counts as
generated evidence, not authored: its `v1`/`v2` checks are counted as generated, its items run after the authored
gold items in V4, and a not proven line names what matched. Write gold SQL from the business definition against the
source tables; a paraphrased copy is not detected, and it is still not independent.

### `[[gold.expect]]`

Literal expected rows of the gold query for a small fixture, in the form of dbt and
SQLMesh unit tests: a third oracle for a gold SQL and a configuration that share one mistake. The `expect` stage runs
the gold SQL and the Cube query on a dedicated fixture database (`SXC_EXPECT_DSN`, see
[xc-expect](../../../commands/xc-expect.md)) and compares both with these rows. No other stage runs them, but every
stage validates them, and an edit, like any edit to `crosscheck.toml`, makes earlier operational results stale for
`report` until they are rerun.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `source` | string | required | `"authored"`: the rows were written from the business specification named by `spec`, the only independent evidence. `"captured"`: the rows were taken from an earlier run; they detect regressions only, never count as independent and are listed in `not_proven`. |
| `rows` | list of tables | required | The expected output rows, keyed by gold columns (the keys of `map`); `rows = []` expects no rows. Every row lists every gold column unless `partial = true`. Values are strings, numbers, booleans, dates or times; TOML has no NULL, so a NULL cell is written `{ null = true }`, which a `zero_if_null` column cannot expect. Write exact decimals as integers or strings (`"2.50"`). Keys must be unique. Rows are compared like V1: by key, in the form of each column's Cube type, order ignored. |
| `spec` | string | `""` | Where in the business specification the rows come from (a document and section). Required for `authored`. |
| `spec_source` | table | none | Since v0.15.0: optional authored-only opaque-byte binding. Required `file` (safe relative regular file, at most 512 characters) and `sha256` (64 lowercase hexadecimal digits); optional `object_id` and `revision` strings (at most 128 characters, no controls). Closed keys; captured cases reject it. Missing/changed/blocked/unavailable evidence stops cases before DB; completion drift demotes affected passes. No operational report or grain authority. See [source bindings](../../../docs/knowledge-sources.md) for paths, privacy and limits. |
| `params` | table | `{}` | The gold query's parameter values for this case: exactly the names of `params`, or the names of an entry of `param_sets`; empty for a gold query without parameters. Values are scalars. |
| `partial` | boolean | `False` | `true` compares only the columns the rows name; every row then names the same columns, every key column among them. |
| `fixture_sha256` | string | `""` | Optional pin: the `fixture_sha256` that `expect:fixture` reported for the fixture the rows were written for (64 lowercase hexadecimal digits over the source tables' names, row counts and contents). On another fixture the case is `not_run` (`fixture_mismatch`). The pin depends on the source tables' names, their rows and the order and types of their columns (and on the database encoding for text outside ASCII), not on the database's default collation or the session's settings: the digest orders the row text by `COLLATE "C"` and fixes `TimeZone`, `DateStyle`, `IntervalStyle`, `extra_float_digits`, `bytea_output` and `lc_monetary` while it reads. Pin only after checking the loaded rows against the specification. The digest is not salted, so the result can confirm guessed fixture rows: keep the fixture synthetic. |

A malformed case is exit 2 naming `gold[<n>] <id> expect[<i>]` (and `rows[<r>]`); messages name keys and
positions, never values.

## Environment variables

| Variable | Used by | Meaning |
|---|---|---|
| `SXC_PG_DSN` | every database stage except `expect`, Cube | Check role DSN (name configurable with `source.dsn_env`). |
| `SXC_PG_OWNER_DSN` | `demo` | Loader role DSN (name configurable with `source.owner_dsn_env`). |
| `PGPASSWORD` | database stages, Cube | Password used when the DSN has none (`~/.pgpass` is not read). |
| `SXC_JAVA` | `doctor`, `reason` | Absolute path of the `java` executable for HermiT, or a command name on `PATH`, when `java` itself is not on `PATH`. |
| `SXC_CUBE_HOME` | `cube-install`, `doctor`, `cube`, `verify`, `expect` | Install directory of the Cube adapter (default: a per-user cache); a relative value is resolved against the current directory. |
| `SXC_CUBE_DEBUG` | `cube`, `verify`, `expect` | `1` writes the full Cube error text to `server.log` for local debugging; the log can then hold row values. |
| `SXC_DEBUG` | `doctor`, `demo`, `build`, `reason`, `cube`, `verify`, `report`, `cube-install`, `counterexample`, `cube-replay`, `tlp`, `shacl-corpus`, `data-rules`, `expect` | `1` prints the full traceback of an unexpected exception for local debugging. The diagnostic stages `shacl-repair`, `grain`, `okf`, `knowledge-evolution`, `boundary-schema`, `semantic-preflight` and `sql-structure`, `counterexample --constraint-audit`, and `expect` when a case declares `spec_source` do not read it: they print a fixed reason code only. |
| `SXC_EXPECT_DSN` | `expect` | DSN of the dedicated fixture database for `[[gold.expect]]` (name configurable with `--dsn-env`); refused when it equals, or names the same host, port and database as, an operational DSN variable (`source.dsn_env`, `source.owner_dsn_env` or `cube.dsn_env`) set in this environment; another name for the same server is not detected, so the fixture must be a dedicated database. |

## `[semantic_preflight]`

Optional since v0.21.0. Both paths are required together, resolved relative to
the config directory; absolute paths, traversal, schemes and unknown options
are rejected. Missing selected files cannot satisfy report. This opts report
into current matching preflight evidence; see [contract report](../../../docs/contract-report.md).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `contract` | string | required | Config-relative business contract JSON file |
| `plan` | string | required | Config-relative structured plan JSON file |

## `[data_rules]`

Optional. Names the typed rule file of the `data-rules` stage. The path follows the `[semantic_preflight]` rules:
relative to the config directory, without absolute paths, traversal, empty segments, `:` or control characters, and
the rule file must not lie inside the output directory. Without this table nothing changes: no other stage reads a
rule file. The rule file itself (TOML, `version = 1`, at most 256 KiB) holds named `[sets]`, `[refs.<name>]` and
1..128 `[[rule]]` tables with optional `[[rule.example]]` rows; it is validated as strictly as this file, and its
messages name positions (`data-rules.toml rule[2] <id> where[1]`, counted from 0) and never constants. The rule
kinds, atoms, authored examples, the semantic contract both evaluations follow, the lookup views and the limits are
described in [docs/data-rules.md](../../../docs/data-rules.md); a synthetic example is in
[examples/data-rules](../../../examples/data-rules/).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `file` | string | required | Config-relative rule file |
| `views` | boolean | `True` | build creates the lookup views `v_rule_<id>` and `v_rules_subjects` in the output schema, and data-rules checks that they return the agreed rows; `false` creates none but does not drop the views an earlier build created |
| `require_examples` | boolean | `True` | A rule without `[[rule.example]]` leaves `rule_example:<id>` `not_run` (`no_example`), so data-rules cannot pass; with `false` such a rule gets only a not-proven line |
| `max_export_rows` | integer | `200000` | 1..2000000: rows the Python evaluation may export, all entities together |
| `max_rule_rows` | integer | `200000` | 1..2000000: output rows one compiled rule may return |

## ASTRA tables (since v0.61.0, opt-in)

All four tables are optional; without them parsing, fingerprints, specification locks and default outputs stay
byte-identical to v0.60.0.

### `[decisions.<id>]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `label` | string | `""` | Short human label. |
| `rationale` | string | `""` | Why the decision exists (never written to `result.json`; only the separate `--decisions-md` log). |
| `options` | table | required | At least one `[decisions.<id>.options.<option>]`; each has optional `label`, optional `excluded` (non-empty string reason only; booleans/numbers refused), and optional `overrides` (closed configuration path to scalar value). |

### `[[prior_insights]]` / `[[findings]]` and `[claims]`

`[claims]` has `sources = [{ id, file, sha256 }]` (local relative UTF-8 source files, at most 256 KiB, links refused).
Each `[[prior_insights]]` / `[[findings]]` entry has `id`, `claim`, and `evidence` (non-empty array); each evidence item
has exactly one of `doi` (bare `10.…/…`), `url` (`https://`) or `artifact` (`gold:<id>`, `cube:model`,
`verify:result` or a local `--artifacts` label), optional `source` (a `[claims].sources` id) and optional
`quote = { exact, prefix?, suffix?, location?, version? }`.

### `[universes.<id>]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `derived_from` | string | `""` | Optional parent universe id (no cycles); at least one universe has no `derived_from`. |
| `decisions` | table | `{}` | Decision id to non-excluded option id; inherited from `derived_from` and every decision must be filled. Option `overrides` paths are closed: `measures.<m>.agg|closure_join`, `hierarchies.<h>.on_cycle|max_depth`, `shapes.<id>.severity`, `verify.seed|sweep_k|mutant_bindings|mutant_max_items|shacl_pairs|existence_witness`. |

### `[census]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `exclude` | list of strings | `[]` | Extra fnmatch patterns for the repository census (`census` diagnostic); fixtures and generated outputs are excluded by default. |

## `[challenge]` (since v0.62.0, opt-in)

| Key | Type | Default | Meaning |
|---|---|---|---|
| `spec` | string | required | Configuration-relative path of the pinned `challenge.toml` (no traversal or links). |
| `sha256` | string | required | 64 lowercase hexadecimal digits of the challenge spec bytes. `verify --challenge` refuses a different file with exit 2. |

`challenge.toml` (`schema_version = 1`) declares `allowed_assumptions` (subset of the report assumption codes), `[[dependencies]]` (`name` from the closed dependency list, optional `version` and `sha256`), and `[[statement.gold]]` (`id`, `key`, `columns = [{name, type, nullable}]`, optional `member_map`). Keys and values other than these are configuration errors.

## `[pairs]` (since v0.62.0, opt-in)

| Key | Type | Default | Meaning |
|---|---|---|---|
| `bind` | boolean | `false` | When true, stages write `<stage>/source.json` (`sxc-source-id/v1`) and downstream `reason`/`cube`/`verify` refuse to start (exit 2) on a missing or mismatched predecessor `source_id`. |

Without `[pairs]` nothing is written or checked.

## Claims history fields (since v0.62.0, opt-in)

`[[prior_insights]]` / `[[findings]]` accept optional `status` (`active` | `withdrawn` | `superseded`, default `active`), `status_reason` and `retraction_url` (both required for `withdrawn`; URL must be `https://`), `superseded_by` (an existing active claim id, no cycles) and `edition` (non-empty label). `[[claims.editions]]` entries take `claim`, `edition` (1..n contiguous per claim), `source` (`[[claims.sources]]` id), optional `supersedes` (an earlier edition), `namespace`, `gap_reason` (required for a withdrawn claim) and `fix_note`. Prose and URLs are hashed only in results.
