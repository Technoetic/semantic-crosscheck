---
description: "Audit SSSOM mapping provenance and optionally export normalized TSV"
argument-hint: "--mappings FILE [--export FILE] [--out DIR] [--quiet]"
---

Run the optional `sssom` diagnostic (since 0.65.0, experimental). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" sssom --mappings mappings.tsv --export normalized.tsv --out .sxc --quiet
```

The stage audits an SSSOM TSV mapping set with the standard library only: required columns
(`subject_id`, `predicate_id`, `object_id`, `mapping_justification`), known semapv justification
terms, duplicate mapping rows, and provenance overclaims — a strong predicate
(skos exactMatch, owl equivalentClass, equivalentProperty or sameAs) justified only
by lexical matching is a finding (`sssom:justification`, `sssom:duplicates`). `--export` writes
the normalized, sorted TSV exchange form and never overwrites the input. `--config` is rejected;
no database connection is made. Output is `<out>/sssom/result.json` with counts only.

SSSOM provenance records why a mapping is believed, not that the mapping is correct; mapped terms
are never dereferenced.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
