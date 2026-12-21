---
description: "Compare Ontop SPARQL-to-SQL membership answers with direct SQL keys per entity"
argument-hint: "[--entity NAME] [--properties FILE] [--out DIR] [--quiet]"
---

Run the optional diagnostic `ontop` stage. It asks Ontop (SPARQL-to-SQL, Virtual Knowledge Graph) the membership question for each configured entity and compares its answers with the keys a direct SQL read of the entity's table returns. A disagreement names the rows Ontop and SXC read differently.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" ontop --config crosscheck.toml --properties ontop.properties
```

- `--entity NAME` limits the comparison to one entity (repeatable; default: every single-column-key entity). Multi-column-key entities have no single IRI template and are `not_run` with a reason.
- `--properties FILE` is required: Ontop connects to the database itself, and SXC never hands it the DSN password. Without it every entity is `not_run` (`ontop_properties_missing`). The file is Ontop's own JDBC properties file for the same database the configuration reads.
- Ontop itself is not bundled: set `SXC_ONTOP` to the `ontop` command or put it on PATH. Without it every entity is `not_run` (`ontop_unavailable`).
- `--out DIR` defaults to `.sxc` next to the configuration; `--quiet` prints only the summary.

Ontop's answers and the direct SQL read use different snapshots, so a disagreement on a changing table is reported, never silently dropped. An Ontop error leaves the affected entities `error` with the exit status only. The stage is diagnostic: its `ontop:<entity>` checks are not part of the default `report` verdict. See [the Ontop contract](../docs/ontop.md).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
