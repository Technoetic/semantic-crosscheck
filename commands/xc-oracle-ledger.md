---
description: "Audit a recorded oracle execution ledger with retry chains and gate verdicts"
argument-hint: "--ledger FILE [--out DIR] [--quiet]"
---

Run the optional `oracle-ledger` diagnostic (since 0.64.0). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" oracle-ledger --ledger ledger.json --out .sxc --quiet
```

The stage audits a strict version 1 JSON ledger of external oracle runs. Each
run records the oracle name, its pinned version, the command argv, and the
attempt chain (status, duration, exit code, quality-gate verdict, reason).
The final status is derived, never declared: `accepted`, `findings`,
`refused`, `not_run`, or `engine_failure`. A failed quality gate demotes an
`accepted` attempt to `findings`, and `engine_failure` is reported by its own
check (`oracle_ledger:engine_failures`) so an engine outage is never read as
a verdict on the input. `--config` is rejected; no database connection is
made. Output is `<out>/oracle_ledger/result.json` with counts only.

A ledger entry proves a run was recorded with its gate verdict, not that the
oracle answer was correct. `doctor --maturity` reports the diagnostic stage
maturity registry (`stable` / `beta` / `experimental`).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
