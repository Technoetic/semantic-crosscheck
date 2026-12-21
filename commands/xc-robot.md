---
description: "Compare the ontologies two configuration files generate with ROBOT diff, profile check and SPARQL rules"
argument-hint: "[--other-config FILE] [--profile auto|EL|QL|RL|DL] [--verify-queries FILE|DIR] [--extract-method BOT|TOP|STAR] [--verify-extract] [--report-fail-on ERROR|WARN|INFO|none] [--out DIR] [--quiet]"
---

Run the optional diagnostic `robot` stage. ROBOT (ROBOT is an OBO Tool, BSD 3-Clause) compares the ontologies from two configurations and checks the first ontology's profile and optional SPARQL rules. Errors shared by both configurations can remain undetected.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" robot --config crosscheck.toml --other-config crosscheck-alt.toml
```

- `robot:diff` compares the two generated ontologies axiom for axiom (`robot diff --format plain`). A disagreement names the axioms only one side has (at most the first 10 in the detail); identical files do not prove the configurations right, only that they agree.
- `robot:profile` checks the generated ontology against its detected OWL 2 profile (`robot validate-profile`). `--profile EL|QL|RL|DL` overrides the detected profile; the default `auto` uses `owl_profile.detect_profile` (EL, RL or DL).
- `robot:verify` runs every SPARQL rule in `--verify-queries` (a file or a directory) against the generated ontology (`robot verify`). The result files are recorded by name only; their per-query contents are not interpreted.
- `robot:extract` (since 0.54.0, `--extract-method BOT|TOP|STAR`) extracts an SLME module around the generated ontology's classes and defined classes (`robot extract`); pass means a non-empty module was written. Add `--verify-extract` (since 0.55.0) to classify both the full ontology and extracted module and verify zero lost seed-signature entailments and zero spurious axioms (`robot:extract_entailments`).
- `robot:report` (since 0.54.0, `--report-fail-on ERROR|WARN|INFO|none`) runs the OBO QC queries (`robot report`) and records level and rule counts; a violation at or above the threshold fails. Generated ontologies often lack labels and metadata, so `missing_label` ERRORs are expected, not an SXC verdict.
- `--other-config FILE` is required and must name a file. Either configuration without an `[ontology]` section leaves `robot:diff` `not_run`.
- Set `SXC_ROBOT` to the external `robot` command or put it on PATH. Without it every check is `not_run` (`robot_unavailable`). An empty, incomplete or unrecognized diff report yields `error` (`invalid_diff_report`) even if the command exits successfully.
- `--out DIR` defaults to `.sxc` next to the configuration; `--quiet` prints only the summary.

Both graphs use one read-only `REPEATABLE READ` transaction on the first configuration's database. The transaction ends before serialization and ROBOT execution. This diagnostic stays outside the default `report` verdict. See [the ROBOT contract](../docs/robot.md).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
