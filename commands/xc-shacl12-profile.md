---
description: "Audit a SHACL 1.2 Profiling/Inference Rules declaration (experimental)"
argument-hint: "--declaration FILE [--out DIR] [--quiet]"
---

Run the optional `shacl12-profile` diagnostic (since 0.65.0, experimental). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" shacl12-profile --declaration declaration.json --out .sxc --quiet
```

The stage audits a strict version 1 JSON declaration of a shapes graph packaging: profiles and
their imports, the shapes each profile defines and uses, inference rules with their
`sh:sourceRule` provenance and produced-triple counts, and node-expression evaluation coverage
in the oracle-ledger status vocabulary (`accepted` / `findings` / `refused` / `not_run` /
`engine_failure`). Unknown imports, import cycles, shapes used but defined nowhere, shapes
defined by two profiles, and rules that produced triples without a source rule are findings
(`shacl12_profile:imports`, `shacl12_profile:shapes`, `shacl12_profile:inference_provenance`,
`shacl12_profile:node_expression_coverage`). `--config` is rejected; no database connection is
made. Output is `<out>/shacl12_profile/result.json` with counts only.

SHACL 1.2 Profiling and Inference Rules are W3C Working Drafts. A consistent declaration is not
SHACL 1.2 conformance, and provenance does not prove an inferred triple is true.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
