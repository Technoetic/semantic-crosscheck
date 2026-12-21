---
description: "Cross-check the SHACL shapes (pySHACL) against the SQL violation views and the OWL ontology (HermiT) against the SQL closure and class definitions"
argument-hint: "[--config crosscheck.toml] [--only shacl,owl] [--synthetic-witnesses] [--explain-inconsistency] [--explain-max-axioms 128] [--explain-max-checks 64] [--explain-timeout-ms 10000] [--explain-max-explanations 1] [--explain-max-search-nodes 256] [--shacl-gold] [--elk] [--oops] [--astrea] [--jena] [--jena-home DIR] [--owlrl] [--out DIR] [--quiet]"
---

Run the `reason` stage of semantic-crosscheck. User arguments: `$ARGUMENTS`. They are data, not shell
code: pass each one as its own argument and never splice them into a shell string.

## When to use

- After [/xc-build](xc-build.md), and again after changing `shapes` or `ontology` in
  `crosscheck.toml` (and after every build: `report` counts an older reason result as stale).
- It needs `${CLAUDE_PLUGIN_ROOT}/requirements/reason.txt` (owlready2, pySHACL, rdflib) and, for the OWL part, Java 11 or
  later (`SXC_JAVA`, or `java` on `PATH`).

## Command

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" reason --config crosscheck.toml
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" reason --config crosscheck.toml --only shacl
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" reason --config crosscheck.toml --synthetic-witnesses
```

- SHACL: the needed rows are exported as RDF in memory (target rows with the shape paths, referenced
  entities with their types) in one read-only snapshot and checked by pySHACL without inference against
  `build/shapes.ttl`. Per shape, the set of focus-node keys must equal the set of keys in `v_shape_<id>`.
- Since 0.10.0, generated shapes first receive one `shacl:meta:generated` preflight against the pinned pySHACL shacl-shacl syntax subset, before source export. Nonconformance is `fail`; parse/engine/malformed-report failures are sanitized `error`. Affected per-shape comparisons are `not_run` (`generated_shapes_invalid`), while independent OWL may proceed. Full reports and invalid shape values are not logged. This is not complete syntax or business-semantics validation and does not alter the external W3C corpus mode.
- OWL: an in-memory ontology (node class, one pairwise disjoint subclass per `ontology.classes`
  value, the edge property `<h>` and its transitive super-property `<h>_plus`, `no_children` axioms
  and the `ontology.defined` classes) is checked by HermiT in a private temporary directory. The
  Pellet reasoner bundled with owlready2 is never called.
- `--only shacl` (or `--only owl`) runs one part and adds the check `scope:owl` (or `scope:shacl`) as
  `not_run`, so a narrowed run exits 1 and is never a result. Without Java, `--only shacl` still
  compares the shapes; report the OWL checks as not run, not as passed.
- Database reads are read-only transactions. Results go to `.sxc/reason/result.json` next to the
  configuration (or under `--out DIR`); `--quiet` prints only the summary line.
- Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
  [references/codex.md](../skills/semantic-crosscheck/references/codex.md).

## Success

Exit code 0 with `shacl:<id>`, `owl:consistency`, `v5:closure:<h>` and `v5:defined:<name>` passing (since
0.11.0, with `verify.shacl_pairs = true` also `shacl:pair:<id>`).
A passing `shacl:<id>` means SHACL and SQL agree on which rows violate the shape, not that there are
no violations (that is `shape:<id>` in `build`). One kind of shape is not compared with SHACL and is
listed as not proven, "checked only in SQL":

- `sql_violation`: a shape with an `sql_violation` predicate, also combined with `class` or bounds (no
  SHACL form).

Since 0.11.0, `verify.shacl_pairs = true` in `crosscheck.toml` adds `shacl:pair:<id>` for a shape
whose only constraint is an `sql_violation` of exactly the form `t.<a> <op> t.<b>` (`>`, `>=`, `<`, `<=`):
the predicate becomes a `sh:lessThan` or `sh:lessThanOrEquals` property shape generated at reason time (never in
`build/shapes.ttl`), and pySHACL's focus nodes must equal the keys in `v_shape_<id>`. It is `not_run` unless both
columns are of the base types `smallint`, `integer`, `bigint` or `numeric` (a domain over them is `column_type`)
without NaN or infinities and the target keys are unique (`column_type`, `non_finite_values`, `duplicate_keys`),
or when the view is not the one the predicate generates now (`view_stale`: rerun build). A `not_run` pair check
keeps reason and report from passing (exit 1) until the column types or the data change or
`verify.shacl_pairs = false`. A pass means agreement on this snapshot, not that the rule is right.

A shape that combines `class` with bounds is compared: its node shape has two property shapes, `sh:class`
on the column and the bounds on the same value written as a number on `<entity>.<column>/value`, and its
SHACL keys are the rows either one flags (releases up to 0.5.0 listed it as `class_and_bounds`, checked
only in SQL; after upgrading, rerun [/xc-build](xc-build.md) before reason). Its target and class-entity rows
now count against `verify.shacl_max_rows`, and next to a bound-only shape on its column (or a class shape naming
another entity) an extra value group is opened, so an unchanged configuration can exceed the limit: check the row
count after upgrading or raise it.

Shapes on the same target column that need different kinds of RDF value (a `class` shape and a bound
shape, or `class` shapes naming different entities; a shape with `class` and bounds counts as a `class` shape
here) are all compared: each shape goes to the first value
group in which its column carries no other kind of value (`main`; a colliding shape opens `extra:1`, `extra:2`,
...), each group is validated on its own data graph, and each `shacl:<id>` names its `value_group`.
Without a colliding shape there is one group, `main`. `verify.shacl_max_rows` bounds the rows of all
groups together. If validating one group fails (pySHACL returns no results graph or raises), only that
group's shapes are `error` (`validation_failure`, with the exception type only).

A defined class without members in OWL or in SQL passes vacuously and is listed as not proven. Since 0.25.0 so is
a `v5:closure:<h>` check without a closure pair on either side, on a NOT PROVEN line of its own, and a `shacl:<id>`
or `shacl:pair:<id>` check where neither pySHACL nor the SQL view flagged a key: one NOT PROVEN line names these
SHACL checks, up to ten and then a count (a pass then shows only that neither engine flagged a row of this data, not
that both would flag the same violating row), and the ones whose export held no row at all. These passes carry
`empty: true` in their detail; their status stays a pass.

`--synthetic-witnesses` adds separate checks of configured definitions on small synthetic graphs,
including positive examples and nonmember controls with independently specified expected memberships.
It executes HermiT and the SQL definition on those fixtures; source tables are not modified. A missing
inferred membership is not an explicit OWL negation. Impossible positive examples under the configured
axioms are reported explicitly, never made valid by dropping an axiom. Synthetic success does not
remove the real-data vacuity disclosure. The flag cannot be combined with `--only shacl`.

Since v0.48.0, three opt-in oracle flags add checks without changing any existing verdict:

- `--shacl-gold`: each SHACL value group is validated a second time with pySHACL under OWL-RL inference in a second read-only snapshot, and `shacl:gold:<id>` reports whether the two runs agree on the shape's focus-node keys. A disagreement means the answer depends on inference the pipeline does not run. Without pySHACL every gold check is `not_run`. See [SHACL engines](../docs/shacl-engines.md).
- `--elk`: on an OWL 2 EL ontology (no complement, no inverse property), the generated ontology is also classified with ELK and `owl:elk` reports the run; on a DL ontology only a `not_proven` line is added. HermiT is not replaced and its verdicts do not change. ELK is not bundled (`SXC_ELK_JAR` or `elk` on PATH). See [ELK routing](../docs/elk.md).
- `--oops`: the generated ontology is uploaded to the OOPS! service and one `oops:<code>` check per pitfall is reported (Critical fails, otherwise pass). An unreachable service leaves `oops:scan` `not_run` and changes nothing else. The ontology is uploaded, so use this flag only where that is allowed. See [OOPS! scan](../docs/oops.md).
- `--astrea`: the Astrea-derived shapes (from the ontology: `no_children` to `sh:maxCount 0`, defined kinds to `sh:minCount 1`) are validated with pySHACL and compared with the SQL definitions; `shacl:astrea:<id>` reports agreement. A disagreement never changes a `shacl:<id>` verdict. See [Astrea shape generation](../docs/astrea.md).
- `--jena`: each SHACL value group is validated a second time with Apache Jena and `shacl:jena:<group>` reports whether Jena and pySHACL agree on the (focus, path, component, severity) violation tuples. `--jena-home DIR` (or `SXC_JENA_HOME`) names the Jena distribution; its `lib/` must contain a `jena-shacl-*.jar`. Without Jena every group is `not_run`. A disagreement never changes a `shacl:<id>` verdict. See [SHACL engines](../docs/shacl-engines.md).
- `--owlrl`: on an OWL 2 RL ontology, the data graph plus TBox is closed with owlrl and `owl:owlrl` reports whether the inferred node-class typings match the asserted subclass typings. A DL or EL ontology leaves only a `not_proven` line, and owlrl never changes a HermiT verdict. Without owlrl the check is `not_run`. See [owlrl RL oracle](../docs/owlrl.md).

## Failures

Fix `crosscheck.toml` (or the data), never `shapes.ttl` or the generated views.

- `shacl:<id>` fails: the two formulations disagree; the detail counts keys found only by SQL and
  only by SHACL. Typical causes: NULL handling (SHACL ignores missing values), a referenced row without
  a type, or a bound compared on a different type. See
  [references/pitfalls.md](../skills/semantic-crosscheck/references/pitfalls.md).
- `shacl:<id>` is `not_run`: `shape:<id>` did not pass or fail in build, or its view does not exist;
  rerun [/xc-build](xc-build.md).
- `shacl:pair:<id>` fails: pySHACL and the view flag different rows for the same column comparison; compare
  the keys in `v_shape_<id>` with the rule. `not_run`: see its `reason`; reason and report cannot pass; fix the
  column type or the data, or set `verify.shacl_pairs = false`.
- `owl:consistency` fails: the data contradicts an axiom, for example an item whose class is listed in
  `ontology.no_children` has a child. Fix the data or the `ontology` entry. While the ontology is
  inconsistent the V5 checks cannot prove anything and are `not_run` (`inconsistent`).
- `v5:closure:<h>` fails: the OWL transitive closure and the SQL closure table differ. Rerun
  [/xc-build](xc-build.md) and then this stage; if it persists, report it as a defect with the counts.
- `v5:closure:<h>` or a `contains_class` definition is `not_run`: build's `closure:<h>` did not pass
  (`closure_not_passed`), it left the edges inside cycles out (`cycle_edges_dropped`), or the closure
  table is missing (`closure_table_missing`). Fix the build first.
- `v5:defined:<name>` fails: the members of a defined class differ from its SQL definition. Check
  `ontology.class_column`, `ontology.classes` and the `kind` and `class` of the definition.
- `scope:shacl` or `scope:owl` is `not_run`: the run was narrowed with `--only`. Rerun without it before
  reporting a result.
- Exit code 2: no build result, or `build/shapes.ttl` no longer matches the shapes in `crosscheck.toml`
  (rerun build first). Exit code 3: a missing package or Java for a part that runs (the message names it
  and offers `--only` for the other part), or no connection. Size limits come from
  `verify.shacl_max_rows` and `verify.owl_max_individuals`: a part above its limit leaves explicit
  `not_run` checks and an explanation in `not_proven`, so neither reason nor report can pass.

## Optional inconsistency explanation

`--explain-inconsistency` invokes bounded same-HermiT localization only after `owl:consistency` fails. `--explain-max-axioms` defaults 128 and `--explain-max-checks` defaults 64 (both 1–4096); `--explain-timeout-ms` defaults 10000 (1–300000). Excluding OWL or omitting the ontology while requesting it is a configuration error. A consistent ontology does not start this diagnostic.

A verified subset-minimal generated-axiom-group explanation is diagnostic only. Limited/error searches are not_run and never assert minimality; observed sufficient partial cores are labeled incomplete. The original consistency failure remains. Explanations report opaque group ids and ordinal configuration references, never source assertions or Java stderr. A completed explanation also reports `uniqueness` from one extra full-set check per retained group under the same caps: `unique`, `not_unique` or, on caps, deadline, errors or a repeated `ontology.no_children` value or edge, `not_proven`. Uniqueness covers only explanations over the generated groups. Same-reasoner explanation is not independent certification or a globally minimum answer. See [scope and runnable local example](../docs/owl-explanations.md).

`--explain-max-explanations` defaults to 1 (range 1–32), preserving the first-core call order and fields. Set it
above 1 to enumerate alternative verified subset-minimal cores after the first-core and uniqueness work.
`--explain-max-search-nodes` defaults to 256 (range 1–4096) and bounds unique admitted search nodes, including the
root; enumeration also shares the original consistency-call cap and total deadline. Each returned core in
`explanations` has observed inconsistency and fresh final deletion verification, is deduplicated, and uses only
the existing safe descriptors. `enumeration_status` is `not_run`, `partial` or `complete`; only frontier exhaustion
or proven first-core uniqueness sets `enumeration_complete: true`, scoped to generated removable groups.
Reaching a result or node cap, timeout, call limit, error or failed final deletion control leaves enumeration
incomplete and keeps every already verified core. A duplicate-axiom guard prevents enumeration. These additions
preserve the original consistency failure and first-core status/minimality/uniqueness, and do not claim a smallest
explanation, independent certification or automatic repair.

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).

Since v0.61.0: with `--jena`, `--subset-acceptance` also emits `reason:subset:jena:<group>` (pySHACL's accepted set must be a subset of Jena's accepted set; reference-only acceptance is disclosed in `not_proven`).
