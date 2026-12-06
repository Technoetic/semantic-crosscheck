# Epistemic audit and population-scope guards (v0.44.0)

`sxc.py report --epistemic-audit` adds three opt-in, pure-stdlib epistemic audits
to `report.json` (`epistemic_audit`), `report.md` (`## Epistemic audit`), and
`report/result.json` (`epistemic:wiring`). When `--epistemic-audit` is omitted,
default `report` outputs remain byte-compatible with earlier releases.

Two standalone diagnostics (`grain` and `measure-oracle`) additionally attach
count-and-enum population scope and source-separated disagreement metadata to
their existing check details without extra database round trips or generator
imports.

## Command

```text
python skills/semantic-crosscheck/scripts/sxc.py report --config crosscheck.toml --epistemic-audit
```

`--epistemic-audit` may be combined with `--require-doctor` and
`--permitted-assumptions`.

## 1. Wiring completeness (`wiring_completeness`, check `epistemic:wiring`)

Compares four sets across the report output directory without following
symlinks or Windows reparse points:

- `expected_stages`: required stages for this configuration.
- `registered_stages`: stages registered with `report` (`PIPELINE` plus any
  required contract stage).
- `observed_on_disk`: direct child directories of `--out` (excluding `report`)
  holding a plain regular `result.json`. Directory names outside
  `^[a-z0-9][a-z0-9_-]{0,63}$` are sanitized to `<unrecognized_stage_dir>`.
- `included_in_verdict`: stages whose result participated in the verdict.

Derived diagnostics:

- `registered_missing_stages` and `stale_required_stages`: required stages
  missing or stale.
- `unwired_known_optional`: known standalone diagnostics on disk (such as
  `data_rules`, `expect`, `grain`, `measure_oracle`) that deliberately sit
  outside default report authority. Disclosed without failing wiring.
- `unwired_unknown`: unrecognized `<dir>/result.json` directories on disk.
- `unclassified_check_ids`: checks in verdict-included stages that no rule in
  `evidence.RULES` matches (`<stage>/<check_id>`).

`epistemic:wiring` passes when `unwired_unknown` and `unclassified_check_ids`
are both empty (`wiring_ok = true`), and fails otherwise (exiting 1).
`complete` is `true` only when `wiring_ok` is `true` and no required stage is
missing or stale.

## 2. Composite verdict basis (`verdict_basis`)

Assigns a closed-enum basis label (`epistemic_audit.VERDICT_BASES`) so a flat
`PASS` never hides whether independent non-empty evidence actually ran:

| Basis | Meaning |
|---|---|
| `PASS:authored+recomputed` | Passing verdict backed by both non-empty authored gold SQL and independent Python recomputation |
| `PASS:authored_only` | Passing verdict backed by non-empty authored gold SQL only |
| `PASS:recomputed_only` | Passing verdict backed by independent recomputation only |
| `PASS:vacuous_authored` | Passing verdict whose authored gold checks all compared zero rows |
| `PASS:generated_only` | Passing verdict backed only by generated-vs-generated comparisons |
| `PASS:structural_only` | Passing verdict backed only by structural checks |
| `FAIL:authored`, `FAIL:recomputed`, `FAIL:mutation`, `FAIL:generated`, `FAIL:wiring`, `FAIL:structural` | Failing verdict categorized by highest-priority failing layer |
| `NOT_RUN:missing_required`, `NOT_RUN:stale`, `NOT_RUN:incomplete` | Incomplete verdict distinguishing missing, stale, or narrowed checks |
| `ERROR:runtime` | Runtime or contract error in a counted stage or report probe |

`has_independent_evidence` is `true` only when at least one non-empty authored
check or independent recomputed check passed.

## 3. Three-way discrepancy triage (`discrepancy_triage`)

Partitions findings across counted stages and report policy checks into three
buckets:

- `unexplained_mismatch`: confirmed `fail` checks (`all_checked_agree = false`).
- `needs_confirmation`: items that prevent certifying agreement (`error`,
  `not_run`, missing/stale required stages, zero-row authored passes, empty
  comparison passes, `generated_only`/`unattributed` V4 kills, unclassified
  evidence kinds, report probe errors).
- `explained_or_accepted`: disclosed non-failures (`warning` shape violations,
  declared `zero_if_null` coercions, report-mode dropped cycle edges, accepted
  facet gaps).

`all_checked_agree` is explicitly tri-state:

- `false` when `unexplained_mismatch` is non-empty.
- `null` (undetermined) when `unexplained_mismatch` is empty, but
  `needs_confirmation` is non-empty or `wiring_completeness.complete` is `false`.
- `true` only when there are zero mismatches, zero unconfirmed items, and
  complete wiring.

## 4. Population-scope and source-disagreement metadata (`population_scope.py`)

- `grain:c<case>:contract` records `source_disagreement` (`fields_checked`,
  `agrees`, `mismatched_fields`, and separate `expected` / `observed`
  provenance tags).
- `grain:c<case>:evidence` records `population_scope` (`source_filtered`,
  `source_filter_count`, `filtered_out_rows`, `rls_asymmetry`,
  `orphan_groups`, `nodes_without_output`, tri-state `population_comparable`,
  and closed-enum `caveats`), preserving `statement_budget = 5`.
- `measure_oracle` records `population_scope` (`raw_predicate_count`,
  `raw_has_time_window`, `raw_has_related_exists`, `raw_has_latest_by`,
  `cube_filter_count`, `cube_has_time_dimension`, `filtered_out_rows`, and
  closed-enum `population_caveats`) with zero generator imports.

## Limits

- Results contain counts, booleans, closed-enum labels, check IDs, and
  validated stage names only: never row values, SQL text, identifiers,
  credentials, or filesystem paths.
- `all_checked_agree = true` reports that all checked layers completed without
  discrepancies or unconfirmed passes on this snapshot; it does not prove
  business-rule correctness or future snapshot stability.
