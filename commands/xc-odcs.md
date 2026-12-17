---
description: "Export crosscheck.toml as an ODCS v3.2.0 data contract and lint it"
argument-hint: "--config FILE --export FILE [--out DIR] [--quiet]"
---

Run the optional `odcs` diagnostic (since 0.56.0). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" odcs --config crosscheck.toml --export datacontract.yaml --out .sxc --quiet
```

The stage exports the configured entities, measures and numeric shape bounds
as a deterministic Open Data Contract Standard (ODCS) v3.2.0 YAML document
(metadata only: no row values, no credentials, no trusted SQL text) and
records `odcs:export` with the export SHA-256. When datacontract-cli 1.2.12
is available (`SXC_DATACONTRACT` or `datacontract` on PATH) it also lints the
export (`odcs:datacontract_lint`); without it the lint check is `not_run`,
never a pass. `--export` must not overwrite the config. Output is
`<out>/odcs/result.json` with counts and digests only.

The export is a derived view; `crosscheck.toml` stays authoritative. Lint
validates the export document only, not the data behind it. Required report
gates stay unchanged.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
