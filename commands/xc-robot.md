---
description: "Compare the ontologies two configuration files generate with ROBOT diff, profile check and SPARQL rules"
argument-hint: "[--other-config FILE] [--profile auto|EL|QL|RL|DL] [--verify-queries FILE|DIR] [--out DIR] [--quiet]"
---

Run the optional diagnostic `robot` stage. It asks ROBOT (ROBOT is an OBO Tool, BSD 3-Clause) three questions about the ontology the configuration generates, and the same questions about a second configuration's ontology, so an error the two configurations share shows up as a difference instead of a silent pass.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" robot --config crosscheck.toml --other-config crosscheck-alt.toml
```

- `robot:diff` compares the two generated ontologies axiom for axiom (`robot diff --format plain`). A disagreement names the axioms only one side has (at most the first 10 in the detail); identical files do not prove the configurations right, only that they agree.
- `robot:profile` checks the generated ontology against its detected OWL 2 profile (`robot validate-profile`). `--profile EL|QL|RL|DL` overrides the detected profile; the default `auto` uses `owl_profile.detect_profile` (EL, RL or DL).
- `robot:verify` runs every SPARQL rule in `--verify-queries` (a file or a directory) against the generated ontology (`robot verify`). The result files are recorded by name only; their per-query contents are not interpreted.
- `--other-config FILE` is required and must name a file. Either configuration without an `[ontology]` section leaves `robot:diff` `not_run`.
- ROBOT itself is not bundled: set `SXC_ROBOT` to the `robot` command or put it on PATH. Without it every check is `not_run` (`robot_unavailable`). A ROBOT error leaves the affected check `error` with the exit status only.
- `--out DIR` defaults to `.sxc` next to the configuration; `--quiet` prints only the summary.

Both ontologies are saved from the same read-only database snapshot, so a disagreement on a changing table is reported, never silently dropped. The stage is diagnostic: its checks are not part of the default `report` verdict. See [the ROBOT contract](../docs/robot.md).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).
