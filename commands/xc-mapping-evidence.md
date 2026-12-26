---
description: "Audit scoped mapping identity evidence and declared evaluation coverage"
argument-hint: "--spec FILE [--out DIR] [--quiet]"
---

Run the optional `mapping-evidence` diagnostic (since 0.66.0, experimental).
Pass user arguments `$ARGUMENTS` as separate argv elements; never interpolate
them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" mapping-evidence --spec evidence.json --out .sxc --quiet
```

The input is an explicit version 1 JSON specification. Each case declares
a namespace/version-scoped subject, expected source/version/relation slots,
optional authored reference assertions, and observed candidates with declared
provenance. The stage distinguishes hit, ambiguous, no-hit, not run,
engine failure and missing expected observations. A hit may contain several
targets; an ambiguous list does not imply identity. Separate aliases and
scoped IDs, shared origins and distinct declared origins, expected coverage
and observed agreement. No external resolver, database connection, automated
mapping or truth claim. `--config` is rejected; output is
`<out>/mapping_evidence/result.json` with counts and opaque IDs only.

Read [Mapping evidence](../docs/mapping-evidence.md) for the input contract and
interpretation. The default `report` verdict does not include this stage.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
