---
description: "Run the Morph-KGC RML materialization oracle on fixed synthetic cases"
argument-hint: "[--out DIR] [--quiet]"
---

Run the optional `morph-kgc` diagnostic (since 0.56.0). Pass user arguments
`$ARGUMENTS` as separate argv elements; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" morph-kgc --out .sxc --quiet
```

The stage materializes three fixed synthetic RML cases (CSV hierarchy, JSON
typed literal, CSV join) through an external Morph-KGC 2.10.0 installation
and compares the normalized N-Triples set with independently authored
expectations. Set `SXC_MORPH_KGC_PYTHON` to a Python that has
`morph-kgc==2.10.0` installed (it conflicts with the reason requirements, so
use a separate environment); without it every case is `not_run`, never a
pass. `--config` is rejected. Output is `<out>/morph_kgc/result.json` with
counts only.

The upstream RML test-case corpus (`kg-construct/rml-core`) is CC-BY-SA-4.0,
so no corpus files are vendored; the cases are synthetic. PASS checks the
materialization oracle wiring only, not a production mapping. Required
report gates stay unchanged.

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
