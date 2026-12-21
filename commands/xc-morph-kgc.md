---
description: "Run the Morph-KGC RML materialization oracle on fixed synthetic cases"
argument-hint: "[--rdf-isomorphic] [--out DIR] [--quiet]"
---

Run the optional `morph-kgc` diagnostic (since 0.56.0). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" morph-kgc --out .sxc --quiet
```

The stage materializes five fixed synthetic RML cases (CSV hierarchy, JSON
typed literal, CSV join, and since 0.59.0 an RML 1.2 reifying map over a
non-asserted base and a directional language-tagged literal) through an
external Morph-KGC 2.11.0 installation
and compares the normalized N-Triples set with independently authored
expectations. Set `SXC_MORPH_KGC_PYTHON` to a Python that has
`morph-kgc==2.11.0` installed (use a separate environment); without it every case is `not_run`, never a
pass. `--config` is rejected. Output is `<out>/morph_kgc/result.json` with
counts and status flags only.

Use `--rdf-isomorphic` to add a sixth synthetic case with a shared blank
node. The harness checks strict N-Triples syntax, then compares canonical
graphs with RDFC-1.0. Each successful comparison records `lexical_equal`
and `graph_equal` independently. The graph verdict decides the check in
this mode. Literal whitespace and numeric lexical forms remain significant.
Install the pinned pyoxigraph in the harness interpreter. If unavailable,
the requested check is `not_run`, even when the two line sets match.

The upstream RML test-case corpus (`kg-construct/rml-core`) is CC-BY-SA-4.0,
so no corpus files are vendored; the cases are synthetic. PASS checks the
materialization oracle wiring only, not a production mapping. Required
report gates stay unchanged.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
