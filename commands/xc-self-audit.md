---
description: "Run offline falsification, AST assert hygiene, SQL anti-cheat, seam checks, SHACL static preflight and generational revisit diff"
argument-hint: "[--falsify] [--forbid-optimize] [--sql-anti-cheat [--allowlist FILE] [--allowlist-sha256 HEX]] [--seam-check] [--shacl-preflight] [--revisit-before FILE --revisit-after FILE [--fail-on-regression] [--fail-on-coverage-loss]] [--config crosscheck.toml] [--out DIR] [--quiet]"
---

Run the optional diagnostic `self-audit` stage. User arguments: `$ARGUMENTS`. Pass each argument separately; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --falsify
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --config crosscheck.toml --sql-anti-cheat
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --config crosscheck.toml --seam-check --out .sxc
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --config crosscheck.toml --shacl-preflight
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" self-audit --revisit-before before.json --revisit-after after.json --fail-on-regression
```

- `--falsify` (default when no mode flag is given) runs an offline negative-control suite in an ephemeral temporary directory without mutating repository or user files (`self_audit:falsify`), confirming that duplicate JSON keys, non-finite literals, forged stage statuses, stale timestamps, missing required stages, specification drift, forbidden SQL tokens, dropped seams, truncated gate receipts and invalid 2-valued rewrites are rejected. It also runs an AST scan of the runtime Python package verifying zero bare `assert` statements (`self_audit:ast_no_assert`).
- `--forbid-optimize` (or environment variable `SXC_FORBID_OPTIMIZE=1`) refuses execution under `python -O` (`__debug__` false) with an explicit failing `self_audit:optimize_guard` check.
- `--sql-anti-cheat` requires `--config`: strips SQL comments (`--`, nested `/* */`) and quoted/dollar-quoted literals while preserving line numbers, then flags forbidden DDL/DML/volatile/session-mutating tokens and non-allowlisted restricted tokens (`self_audit:sql_anti_cheat`). Pass `--allowlist FILE` (`<target_id>:<TOKEN>` lines) and optional `--allowlist-sha256 HEX` to pin explicit restricted-token exceptions.
- `--seam-check` checks symbol-for-symbol continuity, causal timestamp order and input fingerprint parity across `build`, `reason`, `cube` and `verify` results under `--out` (`self_audit:seam_assembly`).
- `--shacl-preflight` (since 0.55.0) requires `--config`: analyzes configured `[[shapes]]` offline for single/cross-shape unsatisfiable `Decimal` numeric bounds, contradictory `pair_form` strict inequality cycles, redundant/subsumed bounds and duplicates (`self_audit:shacl_preflight`).
- `--revisit-before FILE --revisit-after FILE` (since 0.55.0) classifies check-level changes between two stage `result.json` or `report.json` files into `revealed`, `appeared`, `vanished`, `changed` and `unchanged` (`self_audit:revisit_diff`); pass `--fail-on-regression` to fail the check when any previously passing check regressed (`appeared > 0`).
- `--fail-on-coverage-loss` requires a before/after pair. It fails when a required stage loses current evidence, including a stale result after an upstream rerun. Optional exclusions do not trip it. Supply two full reports. If coverage cannot be established, the gate returns `not_run` unless a requested failure is already known.
- `coverage_mode` distinguishes `effective`, `partial` and `raw_only`. Missing `counted_as` is unknown. Explicit null indicates exclusion. The `coverage_lost`, `coverage_restored` and `excluded` counters can overlap raw changes. Counts are complete, with up to 20 structural examples per group. Invalid statuses and mixed report/check inputs produce an error.
- `--out DIR` defaults to `./.sxc` (or `.sxc` next to `--config`); `--quiet` prints only the summary.

The stage is diagnostic: its checks are not part of the default `report` verdict. See [trust gates](../docs/trust-gates.md).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
