---
description: "Audit SSSOM mapping provenance and optionally export normalized TSV"
argument-hint: "--mappings FILE [--export FILE] [--out DIR] [--quiet]"
---

Run the optional `sssom` diagnostic (since 0.65.0, experimental). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" sssom --mappings mappings.tsv --export normalized.tsv --out .sxc --quiet
```

The stage audits mapping justification, lexical-only positive identity
overclaims, exact repeated records and distinct evidence. From v0.66.0,
it preserves supported mapping-set metadata and source versions, checks
resolved predicate namespaces rather than the local spelling, and retains
`predicate_modifier=Not` as negative evidence, never auto-resolving competing
claims. The legacy table-only path does not prove unknown CURIEs resolve.
A failed audit does not write a new export; unsupported metadata is refused
rather than silently discarded. The limited supported subset is not full
SSSOM conformance. `--config` is rejected; no DB connection is made.
Output is `<out>/sssom/result.json` with counts only.

SSSOM provenance records why a mapping is believed, not that the mapping is correct;
mapped terms are never dereferenced.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
