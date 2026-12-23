---
description: "Run offline falsification, AST assert hygiene, SQL anti-cheat, seam checks, SHACL preflight, revisit diff, SQL refutation, DDL equivalence and epistemic contracts"
argument-hint: "[--falsify] [--stratified-falsify] [--forbid-optimize] [--sql-anti-cheat [--allowlist FILE] [--allowlist-sha256 HEX]] [--seam-check] [--shacl-preflight] [--revisit-before FILE --revisit-after FILE [--fail-on-regression] [--fail-on-coverage-loss]] [--control-balance FILE] [--representation-audit FILE] [--query-provenance FILE] [--refutation-audit FILE] [--ddl-equivalence FILE] [--epistemic-contracts FILE] [--config crosscheck.toml] [--out DIR] [--quiet]"
---

Run the optional diagnostic `self-audit` stage. User arguments: `$ARGUMENTS`. Pass each argument separately; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --falsify
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --stratified-falsify
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --config crosscheck.toml --sql-anti-cheat
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --config crosscheck.toml --seam-check --out .sxc
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --config crosscheck.toml --shacl-preflight
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --revisit-before before.json --revisit-after after.json --fail-on-regression
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --control-balance controls.json --representation-audit vectors.json --query-provenance query_prov.json --out .sxc --quiet
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --refutation-audit refutation.json --ddl-equivalence ddl.json --epistemic-contracts contracts.json --out .sxc --quiet
```

- `--falsify` (default when no mode flag is given) runs an offline negative-control suite in an ephemeral temporary directory without mutating repository or user files (`self_audit:falsify`), confirming that duplicate JSON keys, non-finite literals, forged stage statuses, stale timestamps, missing required stages, specification drift, forbidden SQL tokens, dropped seams, truncated gate receipts and invalid 2-valued rewrites are rejected. It also runs an AST scan of the runtime Python package verifying zero bare `assert` statements (`self_audit:ast_no_assert`).
- `--stratified-falsify` (since 0.63.0) runs a 4x3 stratified error-class (`general`, `logic`, `numeric`, `provenance`) x severity (`critical`, `major`, `minor`) negative-control matrix paired with clean positive controls measuring clean-input false-positive rate (`self_audit:stratified_falsify`).
- `--forbid-optimize` (or environment variable `SXC_FORBID_OPTIMIZE=1`) refuses execution under `python -O` (`__debug__` false) with an explicit failing `self_audit:optimize_guard` check.
- `--sql-anti-cheat` requires `--config`: strips SQL comments (`--`, nested `/* */`) and quoted/dollar-quoted literals while preserving line numbers, then flags forbidden DDL/DML/volatile/session-mutating tokens and non-allowlisted restricted tokens (`self_audit:sql_anti_cheat`). Pass `--allowlist FILE` (`<target_id>:<TOKEN>` lines) and optional `--allowlist-sha256 HEX` to pin explicit restricted-token exceptions.
- `--seam-check` checks symbol-for-symbol continuity, causal timestamp order and input fingerprint parity across `build`, `reason`, `cube` and `verify` results under `--out` (`self_audit:seam_assembly`).
- `--shacl-preflight` (since 0.55.0; extended 0.63.0) requires `--config`: analyzes configured `[[shapes]]` offline for single/cross-shape unsatisfiable `Decimal` numeric bounds, contradictory `pair_form` strict inequality cycles, redundant/subsumed bounds, duplicates, and OWL x SHACL OWA-vs-CWA interaction hazards (`self_audit:shacl_preflight`).
- `--revisit-before FILE --revisit-after FILE` (since 0.55.0) classifies check-level changes between two stage `result.json` or `report.json` files into `revealed`, `appeared`, `vanished`, `changed` and `unchanged` (`self_audit:revisit_diff`); pass `--fail-on-regression` to fail the check when any previously passing check regressed (`appeared > 0`).
- `--fail-on-coverage-loss` requires a before/after pair. It fails when a required stage loses current evidence, including a stale result after an upstream rerun. Optional exclusions do not trip it. Supply two full reports. If coverage cannot be established, the gate returns `not_run` unless a requested failure is already known.
- `--control-balance FILE` (since 0.60.0) audits a covariate-matched control sample JSON contract (`self_audit:control_balance`: seed, shortfall, candidate pool depth, standardized/absolute covariate balance; counts and rounded statistics only).
- `--representation-audit FILE` (since 0.60.0) audits numeric representation vectors JSON (`self_audit:representation_provenance`) for uninitialized near-zero norms (`<= 1e-12`), unloaded weights, constant vectors, collapsed cross-row spread, and dimension mismatches.
- `--query-provenance FILE` (since 0.60.0) audits query provenance JSON (`self_audit:query_provenance`) for explicit `truncated: false`, cross-side table `build_id` alignment, `execution_oracle`/`recomputed` vs `static_declaration`/`heuristic` basis tiers, and reported-vs-artifact count bindings.
- `--refutation-audit FILE` (since 0.63.0) audits SQL equivalence refutation saturation (SQLWitness), non-empty logical branch coverage (ParSEval) and ordered-bag/set-operator regimes (SQLution) (`self_audit:sql_refutation`).
- `--ddl-equivalence FILE` (since 0.63.0) compares a DDL evolution statement sequence against a fresh canonical `CREATE TABLE` statement (DDLCheck), detecting column, type, nullability, default, order, constraint and dropped-slot `attnum` drift (`self_audit:ddl_equivalence`).
- `--epistemic-contracts FILE` (since 0.63.0) audits a v1 bundle of offline BioQ/AstroQ epistemic contracts (`two_stage_merge`, `hierarchy_rollup`, `split_half`, `applicability_3vl`, `reference_calibration`, `build_flip_manifest`, `extended_layers` with `policy_locked`) (`self_audit:epistemic_contracts`).
- `coverage_mode` distinguishes `effective`, `partial` and `raw_only`. Missing `counted_as` is unknown. Explicit null indicates exclusion. The `coverage_lost`, `coverage_restored` and `excluded` counters can overlap raw changes. Counts are complete, with up to 20 structural examples per group. Invalid statuses and mixed report/check inputs produce an error.
- `--out DIR` defaults to `./.sxc` (or `.sxc` next to `--config`); `--quiet` prints only the summary.

The stage is diagnostic: its checks are not part of the default `report` verdict. See [trust gates](../docs/trust-gates.md).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
