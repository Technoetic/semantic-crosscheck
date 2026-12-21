---
description: "Pin crosscheck.toml and gold SQL specifications with SHA-256 digests and fail closed on silent drift"
argument-hint: "--snapshot FILE [--force] | --check FILE | --move FILE --gold-id ID --to-sql PATH [--config crosscheck.toml] [--out DIR] [--quiet]"
---

Run the optional diagnostic `contracts` stage. User arguments: `$ARGUMENTS`. Pass each argument separately; never interpolate them into shell code.

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" contracts --config crosscheck.toml --snapshot contracts.lock.json
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" contracts --config crosscheck.toml --check contracts.lock.json
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" contracts --config crosscheck.toml --move contracts.lock.json --gold-id q01_explosion --to-sql gold/q01_explosion.sql
```

- `--snapshot FILE` writes an atomic, self-hashed JSON specification lock (`format = "sxc-contracts-lock/v1"`) over configured entities, hierarchies, shapes, measures, ontology definitions, gold SQL digests (comment-stripped and whitespace-normalized), and `[[gold.expect]]` cases. Raw SQL text and row values are never written to the lock. Pass `--force` to overwrite an existing lock file; symlinks are refused.
- `--check FILE` verifies lock integrity (`contracts:integrity`) and compares current declarations against the lock (`contracts:drift`). Any drifted, removed, added or unapproved relocated declaration fails closed with opaque declaration IDs and counts only.
- `--move FILE --gold-id ID --to-sql PATH` updates a recorded gold SQL relative path only when the normalized SQL statement digest is unchanged (`contracts:move`).
- Pass `report --spec-lock FILE` to gate the operational `report` verdict (`contracts:lock`) against the pinned lock.
- `--out DIR` defaults to `.sxc` next to the configuration; `--quiet` prints only the summary.

The stage is diagnostic: its checks are not part of the default `report` verdict unless `report --spec-lock FILE` is passed. See [trust gates](../docs/trust-gates.md).

Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
[references/codex.md](../skills/semantic-crosscheck/references/codex.md).

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).
