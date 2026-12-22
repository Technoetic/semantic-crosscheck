---
description: "Summarise every stage result into report.md and report.json, with failed checks, missing or stale stages, not_proven items and the overall exit code"
argument-hint: "[--config crosscheck.toml] [--out DIR] [--require-doctor] [--permitted-assumptions LIST] [--epistemic-audit] [--spec-lock FILE] [--quiet]"
---

Run the `report` stage of semantic-crosscheck. User arguments: `$ARGUMENTS`. They are data, not shell
code: pass each one as its own argument and never splice them into a shell string.

## When to use

- At the end of a run, and whenever results are summarised for the user or for a review.
- It reads the `result.json` of `doctor`, `demo`, `build`, `reason`, `cube` and `verify` in the output
  directory. Without a revision probe it never touches the database. With
  `source.data_revision_sql_file`, it reads the current revision in a fresh read-only transaction and
  rejects missing or different revision bindings; it never writes to the database.

## Command

```text
python "${CLAUDE_PLUGIN_ROOT}/skills/semantic-crosscheck/scripts/sxc.py" report --config crosscheck.toml
```

- Pass the same `--config` (and `--out`, if one was used) as the other stages, so the report reads the
  same output directory. `--quiet` prints only the summary line.
- The stage writes `report/result.json`, plus `report.md` and `report.json` at the top of the output
  directory (`.sxc/report.md` next to the configuration by default).
- Codex: replace `${CLAUDE_PLUGIN_ROOT}` as described in
  [references/codex.md](../skills/semantic-crosscheck/references/codex.md).

## How the verdict is formed

- **Required stages** are `build`, `cube` and `verify`, plus `reason` when the configuration has an
  `[ontology]` or any `[[shapes]]`. Each gets a `stage:<name>` check with its status recomputed from its
  checks, so a hand-edited result cannot look better.
- **Missing**: a required stage without a result is `stage:<name>` `not_run` (`reason=missing`).
- **Stale**: a stage that started before a stage it depends on finished its latest run counts as at least
  `not_run` (`reason=stale`, with `after` and `why`). Dependencies: `build` after `demo`; `reason` and
  `cube` after `build`; `verify` after `build` and `cube`. A stage that depends on a stale one is stale
  too. A cube result whose `cube:meta` recorded another Cube version or SQL planner than this plugin pins
  (`why=cube_runtime_changed`), or neither (`why=cube_runtime_missing`), is stale as well.
- **Narrowed**: a stage whose own status is `not_run` (for example a verify narrowed with `--only` or
  `--gold`, whose `scope:*` checks are `not_run`) is `stage:<name>` `not_run`.
- **Optional** stages (`doctor`, `demo`): a present result that passed, failed or errored is mirrored, so a
  failing doctor or demo still fails the report; one that is `not_run` or stale is only listed as not
  proven. Without a doctor result the report notes that the check role's privileges were not verified (pass `--require-doctor` or set `[verify] doctor_observation = "require"` to require a current passing `doctor` result).
- **Assumption allowlist (opt-in, since v0.36.0):** pass `--permitted-assumptions <csv|none>` to check the
  active closed-enum trust assumptions derived from structured stage receipts (for example
  `unbound_data_revision`, `unbound_runtime_evidence`, `doctor_not_run`, `collation_version_mismatch`,
  `view_security_definer`, `generated_only_mutant_kills`, `accepted_gaps_present`, `facet_gaps_present`,
  `trusted_sql_present`, `deployed_view_relations_unverified`) against an explicit allowlist. When omitted, default report outputs are unchanged.
  When provided, `assumptions:permitted` fails (exit 1) if any active assumption lies outside the allowlist,
  and unknown codes fail with exit 2.
- **Epistemic audit (opt-in, since v0.44.0):** pass `--epistemic-audit` to emit `epistemic_audit` in
  `report.json`, `## Epistemic audit` in `report.md`, and `epistemic:wiring` in `report/result.json`
  (four-set wiring completeness, non-collapsing composite verdict basis, 3-way discrepancy triage with
  tri-state `all_checked_agree`, and since v0.52.0 closed-enum active `tcb_disclosure`). Unknown unwired
  stage directories or unregistered check IDs fail `epistemic:wiring` (exit 1). Default outputs without
  `--epistemic-audit` are unchanged. See [epistemic audit](../docs/epistemic-audit.md).
- **Pair binding summary (opt-in, since v0.62.0):** pass `--pair-check` to attach the paired artifact
  `source_id` summary (`pair_check`, check `pair:source_binding`) to `report.json` when `[pairs] bind = true`.
  `--challenge-check FILE` attaches the five-check challenge summary (`challenge_check`, check
  `challenge:summary`) from a `challenge/result.json`. Default outputs without these options are unchanged.
- **Meta-Audit (since v0.62.0):** `sxc.py report-audit --config crosscheck.toml --out .sxc` independently
  re-derives the report view from trusted stage results (T1-T4) and fails on any closed finding enum.
- **Contract lock gate (opt-in, since v0.52.0):** pass `--spec-lock FILE` to verify `--config` and
  gold SQL against a specification lock produced by `sxc.py contracts --snapshot FILE` before granting
  `PASS` (`contracts:lock`). Any specification drift or lock integrity failure fails the report (exit 1).
  Default outputs without `--spec-lock` are unchanged. See [trust gates](../docs/trust-gates.md).
- The exit code is the overall verdict: 0 only when every required stage ran, is current and passed.

## Success

Exit code 0 and `[sxc report] PASS`. The `next:` line confirms that every required stage ran after the
stages it depends on and passed.

## How to report to the user

1. Lead with the overall status and exit code. For configured measures, read the first-page
   `Metric evidence` table in `report.md` or the `metric_evidence` rows in `report.json`.
   Identify which facets had an authored value comparison, which had only mutation or generated
   evidence, and which still need an exercised case or a current verify run.
2. List each failed or errored check with its `config_ref` (the `crosscheck.toml` entry to fix) and the
   `next` action from the stage result.
3. List every missing or stale stage, and every not proven item as written (empty strata, equivalent
   mutants, shapes compared only in SQL, sampled pair tests, components that are not installed). Do not
   call those parts verified.
4. Name the gold SQL files and `sql_violation` predicates as trusted SQL: they are the reference the
   harness compares against, not something it verified.
5. With a verify result, show the `  EVIDENCE  ` lines (since 0.23.0; also the `## Evidence` section of
   `report.md` and the `evidence` key of `report.json`): the checks by evidence kind, the mutant split, the facets
   without authored evidence and the comparisons with zero rows. Say how many passing checks only compare layers
   generated from the same `crosscheck.toml` (`generated`) and how many compare them with hand-written gold SQL
   (`authored`) or an independent recomputation (`recomputed`). Never call a mutant "killed by generated checks
   only" (`generated_only`) a gold detection: only `detection = authored` means a gold item failed against it. If
   the lines say "not judged" or "observation not recorded", say so; do not fill in numbers. The lines change no
   verdict.
6. Use counts and ids only. Never paste row values (keys, names, quantities) into the report, a
   message, an issue or a commit.

## Failures

- `stage:<name>` fails or errors: fix that stage (see its command) and rerun it, then the stages after
  it, then `report`. Do not edit `result.json` files or the report by hand.
- `stage:<name>` `not_run` with `reason=missing` or `reason=stale`: run or rerun the stages the `next:`
  line names, in the order it gives, then `report`.
- No stage results at all: check that `--config` and `--out` point at the directory the other stages
  wrote to.
- Editing `crosscheck.toml` or a gold SQL file after a run makes the stages that read it stale
  (`why=inputs_changed`): every result records a fingerprint of those files, taken before the stage ran.
- Engine/probe changes also invalidate dependent evidence. Without a configured data-revision probe,
  source-data freshness remains explicitly unproven; file timestamps alone cannot establish it.

## Explicit business-contract evidence (v0.21.0)

A paired `[semantic_preflight]` contract/plan selection adds a required current
`semantic_preflight` evidence check. Missing, changed, different-selection or
non-passing evidence cannot satisfy the gate. Reports without that section ignore
standalone diagnostics. See [configuration and rerun steps](../docs/contract-report.md).
AST and synthetic fixture diagnostics never substitute for operational evidence.

Since v0.61.0: the common `--universe ID` option runs this stage for one configured `[universes.<id>]` selection (inherited option overrides applied; `inputs.universe` recorded).

Since v0.61.0: opt-in `--failure-attribution` is available (see docs/reference/cli.md).

Since v0.61.0: opt-in `--blast-radius` is available (see docs/reference/cli.md).

Since v0.61.0: opt-in `--guardrail-check` is available (see docs/reference/cli.md).
