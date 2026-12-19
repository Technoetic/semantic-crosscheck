---
description: "Detect pgvector 1.0.0 default changes from a captured fixture and scan SQL for distance filters"
argument-hint: "--show FILE [--sql FILE] [--fail-on-warning] [--out DIR] [--quiet]"
---

Run the optional `pgvector-defaults` diagnostic (since 0.59.0). Pass user
arguments `$ARGUMENTS` as separate argv elements; never interpolate them
into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" pgvector-defaults --show fixture.json --out .sxc --quiet
```

pgvector 1.0.0 changed `hnsw.iterative_scan` (`off` → `strict_order`)
and `ivfflat.probes` (`1` → `-1`, meaning `sqrt(lists)`) defaults. The
stage reads a captured fixture (`--show`, version 1 JSON with
`pg_settings` rows and `extversion`; capture SQL in
[docs/pgvector-defaults.md](../docs/pgvector-defaults.md)) and classifies
each setting as pre-1.0 default, 1.0.0 default, pinned or custom.
`--sql FILE` (repeatable) adds a lexical scan for WHERE-clause distance
filters, the shape the upstream upgrade notes warn can regress under
iterative HNSW scans. A changed default is reported, not failed, unless
`--fail-on-warning` is given; a missing or unknown fixture value is
`not_run`. `--config` is rejected and no database is contacted. Output
is `<out>/pgvector_defaults/result.json` with counts, classifications
and line numbers only. Required report gates stay unchanged.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
