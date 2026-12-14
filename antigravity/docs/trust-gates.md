# Trust gates, specification locks and EET expression checks (v0.52.0)

Version 0.52.0 adds five pure-stdlib, opt-in verification gates that harden the
harness itself against silent specification weakening, unverified tool output,
non-deterministic or mutating SQL constructs, and expression-level SQL logic
discrepancies. Zero runtime dependencies are added, zero third-party code is
copied or bundled, and default operational `build` and `report` outputs remain
byte-identical to `compat_v0_21_1`.

## 1. Specification lock and drift guard (`contracts` and `report --spec-lock`)

When a coding agent edits `crosscheck.toml` or gold SQL to make a failing run
green, runtime fingerprints alone only mark earlier receipts stale; they do not
catch quiet weakening of an approved specification.

- `sxc.py contracts --config crosscheck.toml --snapshot contracts.lock.json`
  writes an atomic, self-hashed JSON lock (`format = "sxc-contracts-lock/v1"`).
  Each gold SQL file and shape `sql_violation` predicate is stripped of SQL
  comments and whitespace-normalized before hashing to SHA-256. No raw SQL
  text, row values or local paths are written into the lock.
- `sxc.py contracts --config crosscheck.toml --check contracts.lock.json`
  recomputes all declarations and checks lock integrity (`contracts:integrity`)
  and symbol-for-symbol drift (`contracts:drift`).
- `sxc.py contracts --config crosscheck.toml --move contracts.lock.json --gold-id <id> --to-sql <relpath>`
  relocates a locked gold SQL path only when its normalized statement digest is
  unchanged (`contracts:move`).
- `sxc.py report --config crosscheck.toml --spec-lock contracts.lock.json`
  gates the operational `report` verdict with `contracts:lock`.
- Since v0.53.0, snapshot and check also record `contracts:graph_digest`:
  the RDFC-1.0 canonical SHA-256 of the lock's declaration graph
  (declarations and gold paths as Turtle, digests and paths only, no SQL
  text or row values), computed by the embedded Oxigraph oracle
  (`pyoxigraph`, `requirements/reason.txt`). The lock v1 format is
  unchanged and byte-identical with or without pyoxigraph; without it the
  check is `not_run` (`pyoxigraph_unavailable`) and never fails the stage.

## 2. Offline negative-control falsification and AST assert hygiene (`self-audit --falsify`)

- `sxc.py self-audit --falsify` executes an offline negative-control suite
  inside a temporary directory (no mutation of tracked files, no DB required),
  confirming that `result_contract`, `report`, `contracts`, `sql_anti_cheat`,
  `seam_assembly` and `eet` reject eight concrete adversarial tampers
  (`self_audit:falsify`).
- It also parses every runtime module in `semantic_crosscheck/` with `ast` to
  verify zero bare `assert` statements (`self_audit:ast_no_assert`).
- Passing `--forbid-optimize` (or setting `SXC_FORBID_OPTIMIZE=1`) adds an
  explicit `self_audit:optimize_guard` check that fails closed under `python -O`.

## 3. Comment/string-aware SQL anti-cheat scanner (`self-audit --sql-anti-cheat`)

- Strips `--` line comments, nested `/* */` block comments, single/double
  quoted tokens and PostgreSQL `$tag$...$tag$` literals while preserving line
  numbers.
- Flags `FORBIDDEN` tokens (DDL/DML, session mutations such as `SET LOCAL` or
  `SET param = ...`, `DO` blocks, `TABLESAMPLE`, volatile functions such as
  `RANDOM()`, `CLOCK_TIMESTAMP()`, `GEN_RANDOM_UUID()`, `NEXTVAL()`) with no
  allowlist bypass. Standard PostgreSQL recursive CTE `CYCLE col SET is_cycle USING path`
  syntax is preserved without false positives.
- Flags `RESTRICTED` tokens (`LIMIT`, `OFFSET`, `FETCH`, `NOW()`,
  `CURRENT_TIMESTAMP`, `CURRENT_DATE`, `DISTINCT ON`, `FOR UPDATE`, `FOR SHARE`)
  unless explicitly pinned in `--allowlist FILE` (`<target_id>:<TOKEN>` lines)
  with optional `--allowlist-sha256 HEX`.

## 4. Cross-stage seam assembly continuity and expected receipt lines (`self-audit --seam-check`)

- Checks symbol-for-symbol continuity across `build`, `reason`, `cube` and
  `verify` results under `--out`: every configured shape/hierarchy/gold symbol
  emitted upstream must appear downstream with zero silent drops, zero
  undeclared symbols, monotonic causal timestamps and matching input
  fingerprints (`self_audit:seam_assembly`).
- `seam_assembly.verify_expected_gate_lines()` verifies external gate logs
  against pinned expected summary lines so empty, truncated or error-bearing
  receipts cannot pass.

## 5. Active TCB disclosure (`report --epistemic-audit`)

- When `--epistemic-audit` is passed to `report`, `epistemic_audit` now
  includes a closed-enum `tcb_disclosure` block naming the active Trusted
  Computing Base components observed in the run (such as `postgresql`,
  `cube_core`, `pyshacl`, `owlready2_hermit`, `authored_gold_sql`,
  `independent_python_closure_oracle`, `runtime_evidence_bound`,
  `contract_lock_verified`). Default `report` outputs without
  `--epistemic-audit` are unchanged.

## 6. Three-valued-logic-safe EET oracle (`tlp --oracle eet`)

- Extends standalone `sxc.py tlp` with `--oracle eet`, evaluating the original
  predicate alongside a 3-valued-logic-verified Equivalent Expression
  Transformation (`eet.py`) over one materialized synthetic relation and
  comparing exact row bags and exact numeric aggregates (`eet:engine`,
  `eet:consistency`, `eet:execution`), with full replay and `--shrink`
  reduction support.
- Conceptually informed by Jiang and Su (USENIX OSDI 2024); zero code from any
  external GPL repository is used.

## Limits and not_proven

- A passing contract lock, self-audit, anti-cheat scan, seam check or EET run
  never establishes business-rule correctness, general SQL equivalence or
  absence of untested defect classes.
- Lexical SQL anti-cheat is a conservative token gate, not a full PostgreSQL
  parser or SQL sandbox.
