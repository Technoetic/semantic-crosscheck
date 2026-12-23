---
description: "Export crosscheck.toml as an Apache Ossie (OSI v0.1.1) semantic model with loss disclosure"
argument-hint: "--config FILE --export FILE [--require-full-coverage] [--out DIR] [--quiet]"
---

Run the optional `ossie` diagnostic (since 0.63.0). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" ossie --config crosscheck.toml --export model.ossie.yaml --out .sxc --quiet
```

The stage exports the configured entities, relationships and measures as a
deterministic Apache Ossie (incubating) / Open Semantic Interchange (OSI)
`0.1.1` YAML document (metadata only: no row values, filter values, credentials
or trusted SQL text) and records `ossie:export` with the export SHA-256.
`--export` must not overwrite the config or managed stage outputs. Output is
`<out>/ossie/result.json` with counts, structural IDs and digests.

`ossie:coverage` independently reads back the generated YAML before publishing
the file and checks `datasets`, `relationships`, `metrics` and explicit
`loss_disclosure`. Missing or changed bindings fail the stage and leave any
previous export untouched. Filter values, trusted SQL, hierarchy closure
arithmetic, SHACL shapes, OWL defined classes and gold queries are outside the
OSI projection and are explicitly disclosed; pass `--require-full-coverage` to
fail whenever partial or omitted declarations exist.

The export is a derived metadata view; `crosscheck.toml` stays authoritative
and required report gates stay unchanged.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.63.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
