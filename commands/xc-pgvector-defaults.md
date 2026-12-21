---
description: "Detect pgvector 1.0.0 default changes, scan SQL distance filters, and audit captured tail-recall and boundary fixtures"
argument-hint: "--show FILE [--sql FILE] [--recall FILE] [--min-mean-recall FLOAT] [--min-tail-recall FLOAT] [--fail-on-warning] [--out DIR] [--quiet]"
---

Run the optional `pgvector-defaults` diagnostic (since 0.59.0; extended in 0.60.0). Pass user
arguments `$ARGUMENTS` as separate argv elements; never interpolate them
into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" pgvector-defaults --show fixture.json --out .sxc --quiet
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" pgvector-defaults --show fixture.json --sql queries.sql --recall recall.json --min-mean-recall 0.9 --min-tail-recall 0.5 --fail-on-warning --out .sxc --quiet
```

pgvector 1.0.0 changed `hnsw.iterative_scan` (`off` → `strict_order`)
and `ivfflat.probes` (`1` → `-1`, meaning `sqrt(lists)`) defaults. The
stage reads a captured fixture (`--show`, version 1 JSON with
`pg_settings` rows and `extversion`; capture SQL in
[docs/pgvector-defaults.md](../docs/pgvector-defaults.md)) and classifies
each setting as pre-1.0 default, 1.0.0 default, pinned or custom.
`--sql FILE` (repeatable) adds a lexical scan for WHERE-clause distance
filters (operator forms, pgvector distance functions such as `l2_distance`,
and outer filters on non-materialized CTE aliases; `AS MATERIALIZED` CTEs
stay exempt). `--recall FILE` audits a captured exact-vs-ANN recall@k
fixture (`pgvector:tail_recall`, thresholds `--min-mean-recall` and
`--min-tail-recall`) and, when vector metadata is present, checks vector
boundary invariants (`pgvector:boundary_invariants`: zero-norm cosine,
near-zero norm, constant vectors, `halfvec` overflow, dimension mismatch,
non-finite coordinates). Changed defaults and recall/boundary warnings
fail only under `--fail-on-warning`, while truncated recall results,
duplicate IDs, dimension mismatches and non-finite vectors fail closed
unconditionally. Missing or unknown fixture values (or all-vacuous recall
fixtures) are `not_run`. `--config` is rejected and no database is contacted.
Output is `<out>/pgvector_defaults/result.json` with counts, classifications,
rounded statistics and line numbers only. Required report gates stay unchanged.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
