# Changelog

## [0.66.0] - 2026-12-26

- **SSSOM exchange (P0, experimental):** preserve the supported mapping-set metadata, source versions and negative assertions, resolve declared namespaces before assessing strong predicates, and distinguish identical records from different evidence and competing positive/negative assertions. Refuse unsupported metadata and suppress new exports when the audit fails. The legacy table-only subset still reports unresolved prefixes.
- **Mapping evidence and selection coverage (P1/P2, experimental):** a new standalone `mapping-evidence --spec FILE` diagnostic compares scoped identifiers, candidates, declared provenance and authored reference assertions. Report evaluated and unresolved slots by source/version/relation separately from observed agreement. Shared declared sources are not independent, and unobserved slots are not proof of absence. SKOS-specific guard uses resolved relation IRIs and directed concepts. No automatic reconciliation or field accuracy claim.
- Preserve default V1–V5 report gates, PostgreSQL 17 and Cube 1.8.47; no live provider calls or new runtime dependencies. Add repository-owned release preparation and verified publication instructions.
- [Release notes and verification](docs/releases/v0.66.0.md)

## [0.65.0] - 2026-12-25

- SHACL 1.2 Profiling/Inference Rules declaration audit, ODCS v3.2.0 delta, SSSOM provenance audit, and the Cube 1.8.47 pin (zero new runtime dependencies, no network calls, default `build`/`report` outputs byte-identical to `v0.64.0`):
  - **SHACL 1.2 declaration audit (`shacl12_profile.py`, `shacl12-profile` diagnostic stage, experimental)**: strict version 1 JSON declaration of profile imports, defined/used shapes, inference-rule `sh:sourceRule` provenance and node-expression coverage in the oracle-ledger status vocabulary (`shacl12_profile:schema`, `shacl12_profile:imports`, `shacl12_profile:shapes`, `shacl12_profile:inference_provenance`, `shacl12_profile:node_expression_coverage`). Working Draft discipline only (W3C Document License 2023; no specification text vendored), never a SHACL 1.2 conformance claim.
  - **ODCS v3.2.0 delta (`odcs.py`)**: the export carries a contract-level `context` block (instructions/constraints; no fabricated `verifiedStatements`), and `odcs:v320_delta` audits the delta fields (semanticType enumeration, synonyms shape, vector dimensions/distanceMetric), counting any `verifiedStatements` as claims, never as verification evidence.
  - **SSSOM provenance audit (`sssom.py`, `sssom` diagnostic stage, experimental)**: stdlib TSV audit of mapping justification vocabulary (semapv, sssom-schema 1.1.0a6 reference pin), lexical-only strong-predicate overclaims and duplicate rows (`sssom:schema`, `sssom:justification`, `sssom:duplicates`), with a normalized sorted TSV `--export`.
  - **Cube pin 1.8.41 to 1.8.47**: takes the 1.8.46 dev-token scope fix and the 1.8.47 JWK `use`/`alg` fix. macOS Intel (`darwin-x64`) no longer has a pinned Cube native module (Cube dropped x86_64-apple-darwin native builds in 1.8.42; cubestored Intel already went in 1.8.40); pure-Python stages still run there and `cube-install` is an environment error.
- Reference sources recorded in `docs/references.md`; new tests `tests/test_v0650_shacl12_sssom.py`; command docs `commands/xc-shacl12-profile.md` and `commands/xc-sssom.md`; rebuild the deterministic Antigravity package.
- [Release notes and verification](docs/releases/v0.65.0.md)

## [0.64.0] - 2026-12-24

- Absorb two verification-discipline patterns from `bsafdi/axionMultiPhysics` (BSD-3-Clause; pattern reimplementation only, no code copied; zero new runtime dependencies, no network calls, Cube stays pinned at `1.8.41`, default `build`/`report` outputs byte-identical to `v0.63.0`):
  - **Oracle execution ledger (`oracle_ledger.py`, `oracle-ledger` diagnostic stage)**: strict version 1 JSON ledger recording each external oracle run (oracle name, pinned version, command argv, attempt chain with status, duration, exit code, quality-gate verdict and reason). The final status is derived, never declared: `accepted` / `findings` / `refused` / `not_run` / `engine_failure`, with a failed gate demoting `accepted` to `findings` and `engine_failure` kept distinct from findings and refusal so an engine outage is never read as a verdict. `sxc.py oracle-ledger --ledger FILE` audits a recorded ledger (`oracle_ledger:schema`, `oracle_ledger:verdict`, `oracle_ledger:engine_failures`); `timed_attempt` records one call, turning an exception into an `engine_failure` attempt carrying only the exception type name.
  - **Stage maturity labels (`stage_maturity.py`, `doctor --maturity`)**: every CLI stage carries one registry label (`stable` core pipeline, `beta` optional diagnostic, `experimental` recent opt-in contract) with the level definitions recorded; the registry is machine-checked against the CLI stage table so a new stage cannot ship unlabeled, and `doctor --maturity` reports `maturity:stable` / `maturity:beta` / `maturity:experimental` with stage names.
- Reference source recorded in `docs/references.md`; new tests `tests/test_v0640_oracle_ledger_maturity.py`; command doc `commands/xc-oracle-ledger.md`; rebuild the deterministic Antigravity package.
- [Release notes and verification](docs/releases/v0.64.0.md)

## [0.63.0] - 2026-12-22

- Add three pure-stdlib offline verification tracks (zero new runtime dependencies, no network calls, Cube stays pinned at `1.8.41`, default `build`/`report` outputs byte-identical to `v0.62.0`):
  - **Track 1 — SQL refutation, identifiability & stratified self-audit (`sql_refutation.py`, `epistemic_audit.py`, `self_audit.py`)**:
    - `sql_refutation.py` (`self-audit --refutation-audit FILE`, `self_audit:sql_refutation`): SQLWitness (`arXiv:2610.22442`) boundary literal candidate-pool extraction and Good-Turing/Rule-of-Three saturation stopping, ParSEval (`doi:10.14778/3749646.3749727`) non-empty logical branch-coverage accounting, and SQLution (`arXiv:2611.28516`) three-case `ORDER BY` + set-operator/outer-join equivalence classification.
    - `epistemic_audit.py`: LensAudit (`arXiv:2612.04426`) zero-residual identifiability audit (`identifiability_audit`, `fit_pass_but_underdetermined`) attached inside `report --epistemic-audit`, plus `detectability_floor_check` (`arXiv:2609.00095`) and `open_set_failure_classify` (`arXiv:2607.08044`/`2607.07272`, adding `out_of_taxonomy` + conformal abstention while keeping `FAILURE_AXES` unchanged).
    - `self_audit.py` (`self-audit --stratified-falsify`, `self_audit:stratified_falsify`): 4×3 stratified error-class × severity negative-control matrix paired with clean-input false-positive rate (`clean_fpr`, informed by `arXiv:2611.17052`), keeping `run_falsification_suite()` at its 8 controls.
  - **Track 2 — Apache Ossie (OSI), SHACL 1.2 2026-12 WD, OWL×SHACL hazards, Why-Not provenance & DDLCheck (`ossie.py`, `shacl12_corpus.py`, `shacl_preflight.py`, `provenance_fixtures.py`, `ddl_equivalence.py`)**:
    - `ossie` diagnostic stage (`sxc.py ossie --config FILE --export FILE [--require-full-coverage]`, `ossie:export`, `ossie:coverage`): deterministic Apache Ossie / OSI `0.1.1` YAML export with independent readback audit and explicit `loss_disclosure` (never exporting filter values or trusted SQL); registered in `epistemic_audit.KNOWN_OPTIONAL_DISK_STAGES` and `commands/xc-ossie.md`.
    - `shacl12_corpus.py`: 2026-12 W3C Working Draft tracking (`shacl12-profiling` WD 2026-12-15, `sparql12-rl` WD 2026-12-14), offline `check_srl_stratification`, and optional `shacl-corpus --shacl12 --include-eyeleng` (`SXC_EYELENG`, `not_run` when absent), keeping existing cases and the pinned suite digest unchanged.
    - `shacl_preflight.analyze_ontology_shacl_hazards` (Oudshoorn et al., AIJ 2026, `arXiv:2507.12286`): offline OWA-vs-CWA interaction hazard audit wired into `self_audit:shacl_preflight`.
    - `provenance_fixtures.why_not_missing_row` (KR 2026 `doi:10.24963/kr.2026/19`, `arXiv:2609.06301`): metadata-only why-not witness across base presence, SQL 3VL equality filters, joins and stratified negation.
    - `ddl_equivalence.py` (`self-audit --ddl-equivalence FILE`, `self_audit:ddl_equivalence`, DDLCheck PVLDB 2025): offline DDL evolution vs fresh `CREATE TABLE` comparison distinguishing logical equivalence from dropped-column `attnum` drift.
  - **Track 3 — Unabsorbed BioQ & AstroQ offline epistemic contracts (`disagreement.py`, `stage_self_audit.py`)**:
    - `self-audit --epistemic-contracts FILE` (`self_audit:epistemic_contracts`): unified v1 contract bundle evaluator covering `two_stage_engine_merge_audit` (BioQ `/semantic_search`), `hierarchy_rollup_audit` (BioQ `/biome` DAG anti-subtraction), `split_half_replication_audit` (BioQ `/immune_cell`), `applicability_3vl_audit` (BioQ `/topology`, `/gwas_ancestry`, `/tox/predict`, `/domain`, `/hmmscan`), `reference_calibration_audit` (AstroQ `/isochrone` `solar_check`), `build_flip_manifest_audit` (AstroQ `/catalog`, `/smallbodies/viz`, `/new`), and 7-state `EXTENDED_LAYER_STATUSES` / `layer_employment_extended` adding `policy_locked` (AstroQ `/microlensing/lightcurve`) without altering `LAYER_STATUSES`.
- Reference sources recorded in `docs/references.md`; new tests `tests/test_v0630_sql_refutation_and_audit.py`, `tests/test_v0630_ossie_shacl12_owl.py`, `tests/test_v0630_bioq_astroq_contracts.py`; command doc `commands/xc-ossie.md`; rebuild the deterministic Antigravity package (33 skills).
- [Release notes and verification](docs/releases/v0.63.0.md)

## [0.62.0] - 2026-12-22

- Absorb five offline verification-contract patterns (zero new runtime dependency, no network call, Cube stays pinned at `1.8.41`, default `build`/`report` outputs byte-identical to `v0.61.0`):
  - **openai-bsd Meta-Audit (`report_audit.py`, `tools/report_mutation_check.py`)**: `sxc.py report-audit --config FILE --out DIR` treats `report.json`/`report.md`, `census/census.json` and `impact/blast_radius.json` as an untrusted view, independently re-derives T1 names/flags/kinds, T2 dependency edges/trusted_sql/assumptions/census buckets (`ext-project` blocking), T3 source text/config_ref targets/ranges/completeness and T4 root/used marks/numbers/staleness from trusted stage results, and reports closed finding enums only (`meta_audit:T1_names`, `meta_audit:T2_dependencies`, `meta_audit:T3_source`, `meta_audit:T4_numbers`). `tools/report_mutation_check.py` plants 19 single-field view mutations and reports `19 of 19 mutations detected` with minimality; malformed, duplicate-key, non-finite or symlinked view inputs are refused with exit 2.
  - **openai-bsd untrusted export contract (`challenge_contract.py`, `signature.py`)**: opt-in `[challenge]` pins a `challenge.toml` by SHA-256; `challenge build|verify|manifest` writes the config-derived expected statement/dependency manifest and verifies `challenge:sources`, `challenge:statement`, `challenge:assumptions`, `challenge:dependencies`, `challenge:manifest`; `guardrail commit --challenge FILE` binds the challenge hash; `verify --challenge FILE` refuses a hash mismatch with exit 2 and adds `challenge:sources`, `challenge:statement`; `report --challenge-check FILE` attaches the five-check summary. `signature --config FILE --catalog SNAPSHOT.json --out DIR [--gold ID] [--write-lock FILE]` compares fully elaborated gold vs Cube signatures with closed `diff_kind` (`implicit_cast`, `alias`, `default`, `type`, `nullability`, `key`, `column_order`); a missing snapshot is `not_run` + `not_proven` (`catalog_snapshot_missing`).
  - **openai/math `history.md` provenance (`astra_spec.py`, `knowledge_evolution.py`)**: `[[prior_insights]]`/`[[findings]]` accept `status` (`active|withdrawn|superseded`), `status_reason`, `retraction_url`, `superseded_by` and `edition`; `[[claims.editions]]` keeps contiguous editions and preserved previous sources. `claims:status`, `claims:revisions` (`previous_edition_missing`, `namespace_mismatch` + `needs_confirmation`) and `claims:withdrawn_ref` appear only when extended; prose and URLs are hashed only. `knowledge-evolution --history` replays `withdraw_spec` and `supersede_spec` (the original five checkpoints stay unchanged).
  - **meta-models/muse-inference pair binding (`pair_binding.py`, `config.py`, `stage_reason.py`, `stage_cube.py`, `stage_verify.py`)**: opt-in `[pairs] bind = true` writes `<stage>/source.json` (`sxc-source-id/v1`) beside build/reason/cube/verify artifacts, refuses downstream starts with exit 2 on a missing or mismatched predecessor `source_id` (`pair_source_missing`/`mismatch`, truncated hashes only), adds `sxc.py pairs` (`pair:source_binding`, `pair:artifact_digest`, `pair:legacy`) and `report --pair-check`.
- Reference sources recorded in `docs/references.md`; new tests `tests/test_v0620_meta_audit.py`, `tests/test_v0620_challenge_contract.py`, `tests/test_v0620_history_provenance.py`, `tests/test_v0620_pair_binding.py`; docs `docs/report-meta-audit.md`, `docs/challenge-contract.md`, `docs/pair-source-binding.md`; rebuild the deterministic Antigravity package.
- [Release notes and verification](docs/releases/v0.62.0.md)

## [0.61.0] - 2026-12-21

- Absorb four offline verification contracts (zero new runtime dependency, no network call, Cube stays pinned at `1.8.41`, default `build`/`report` outputs byte-identical to `v0.60.0`):
  - **ASTRA (`astra-spec` 0.1.0)**: opt-in `[decisions.<id>]` with `excluded = "<reason>"` and `decision = "<id>.<option>"` selections (`decisions` diagnostic, `--decisions-md`), `[[prior_insights]]`/`[[findings]]` with DOI/URL/artifact evidence, `quote.exact` byte matching in pinned local `[[claims.sources]]` files and claims lock artifact hashes (`claims` diagnostic, `--write-lock`/`--lock`), and `[universes.<id>]` delta definitions with `derived_from` inheritance and closed option `overrides` (`universes` diagnostic, `--universe ID` on stages, `inputs.universe` digests, `universes:stale`). `contracts.build_lock` adds `astra.decisions`/`astra.claims`/`astra.universes` tokens only when those tables exist.
  - **FlashProve (2026-12-17)**: `error-report --spec FILE` reports `L-inf` worst-case error beside a self-drift baseline (`error_report:worst_case`, `error_report:self_drift`, `error_report:verdict`); threshold/tolerance passes carry `tolerance_basis`/`tolerance_kind`/`tolerance_value`/`close_variant_possible`; `report --epistemic-audit` adds `approximation` and `numeric_error_basis`, with `close_variant_pass` and `error_exceeds_self_drift` in `needs_confirmation`; `guardrail commit|receipt` and `report --guardrail-check FILE` verify commit ↔ receipt ↔ results (`guardrail:commit`, `guardrail:receipt`); `reason --subset-acceptance` with `--jena` checks `reason:subset:jena:<group>` (fast accepted ⊆ reference accepted; reference-only acceptance disclosed).
  - **SpannerCG (`cloudspannerecosystem/spannercg` and 2026-12-18 blog)**: `census --root DIR` scans with closed exclusion buckets (fixtures and generated outputs excluded by default; `--include-fixtures`, `[census] exclude`), reports `census:name_collision` and `census:reference_scope` without path strings; `impact --config-new NEW.toml` and `report --blast-radius OLD.toml` produce the blast-radius block (`impact:config`).
  - **Physics First Exam (`arXiv:2612.17605`)**: `constant-sensitivity --cases N` emits the altered-constant plan and classifies gold SQL (`alter:<kind>:<target>`, `constant_sensitivity:plan`), `mutation_fixtures.ALTERED_CONSTANT_KINDS`/`generate_altered` provide straddling synthetic fixtures without changing the nine V4 operators; `report --failure-attribution` adds the four-axis `failure_attribution` block.
- Reference sources recorded in `docs/references.md`; new tests `tests/test_v0610_astra_contracts.py`, `tests/test_v0610_flashprove_error.py`, `tests/test_v0610_census_impact.py`, `tests/test_v0610_pfe_constants.py`; rebuild the deterministic Antigravity package.
- [Release notes and verification](docs/releases/v0.61.0.md)

## [0.60.0] - 2026-12-20

- Extend `pgvector-defaults` (`pgvector_defaults.py`, offline diagnostic, zero database connections):
  - Expand the lexical SQL distance-filter scan (`--sql`) from operator forms to pgvector distance functions (`l2_distance`, `inner_product`, `cosine_distance`, `l1_distance`, `hamming_distance`, `jaccard_distance`) and non-materialized CTE distance aliases (`WITH ... AS (...)` / `AS NOT MATERIALIZED (...)`), while keeping `AS MATERIALIZED` CTEs exempt as recommended upstream.
  - Add `--recall FILE` (`--min-mean-recall`, `--min-tail-recall`) for captured exact-vs-ANN recall@k and optional vector boundary fixtures (`pgvector:tail_recall`, `pgvector:boundary_invariants`): independently recomputes per-query `recall@k` (`mean`, `min`, `p10`, `recall_std`, `tail_gap`, `zero_hit_rate`, `low_selectivity_under_recall`, `tail_masked_by_mean`), fails closed on truncated results, duplicate result IDs, dimension mismatches, or non-finite vectors, and flags zero-norm cosine, near-zero-norm (`<= 1e-12`), constant vectors, and `halfvec` finite-range overflows (`|x| > 65504`). Conceptually informed by RCheck (`arXiv:2608.25185`), VDBMS fault/testing analyses (`arXiv:2506.02617`, `arXiv:2502.20812`), MeTMaP (`arXiv:2402.14480`), VDBFuzz, `Rivestack/pgvector-bench`, and representation provenance auditing (`arXiv:2601.11415`).
- Harden comparison truncation, build provenance and opt-in epistemic auditing (`compare.py`, `epistemic_audit.py`):
  - Add optional fail-closed truncation (`gold_truncated`, `cube_truncated`, `GoldRowLimitError` via `gold_rows(..., max_rows=N)`) and per-table build ID alignment (`gold_table_builds`, `cube_table_builds`, counts-only) to `compare.compare_rows`, leaving default wire keys unchanged when omitted.
  - Register `morph_kgc`, `odcs`, and `pgvector_defaults` in `epistemic_audit.KNOWN_OPTIONAL_DISK_STAGES` so on-disk diagnostic outputs no longer trigger false `FAIL:wiring`, and flag passing checks carrying `truncated`, `build_mismatch`, or degenerate-input markers under `needs_confirmation` so `all_checked_agree` never becomes `True`.
- Add three pure-stdlib offline verification contracts to `disagreement.py` and expose them via `self-audit` (`--control-balance FILE`, `--representation-audit FILE`, `--query-provenance FILE`; `self_audit:control_balance`, `self_audit:representation_provenance`, `self_audit:query_provenance`):
  - `representation_provenance_audit` (Sánchez Andreu `arXiv:2601.11415`): catches uninitialized `<= 1e-12` norm vectors, unloaded weights, constant vectors, and collapsed cross-row feature spread.
  - `control_balance_audit` (AstroQ `POST /api/v1/controls/sample` contract): verifies seed presence, control shortfall, candidate pool depth, and standardized/absolute covariate balance (summary or independently recomputed raw series).
  - `query_provenance_audit` (AstroQ `POST /api/v1/query`, Fang Zhou `arXiv:2611.05251`, BioQ `/ot_stage_basis`): enforces explicit `truncated: bool`, cross-side table build parity, `execution_oracle`/`recomputed` vs `static_declaration`/`heuristic` basis-tier separation, and reported-vs-artifact numeric count bindings.
- Rebuild the deterministic Antigravity package. Zero new runtime dependencies; Cube stays pinned at `1.8.41`; default `build` and `report` outputs remain byte-identical to `compat_v0_21_1`.
- [Release notes and verification](docs/releases/v0.60.0.md)

## [0.59.0] - 2026-12-19

- Run the SHACL 1.2 suite's approved EvalNodeExpr (276) and Infer (42) entries through the PurRDF 5.1.1 oracle (`shacl12_suite:purrdf:<case>`; MIT OR Apache-2.0 OR MulanPSL-2.0, Python 3.13+, pinned in `requirements/reason.txt` behind a marker, `not_run` without it). Measured 2026-12-19 on the pinned suite: EvalNodeExpr 264 supported / 9 unsupported / 3 engine errors, Infer 41 / 1. EvalOrder stays `not_run`. The CI integration job moves to Python 3.13. The Data Shapes WG charter runs to 2027-06-30, correcting the v0.58.0 note.
- Move the Morph-KGC pin to 2.11.0 and add two RML 1.2 synthetic cases (reifying map over a non-asserted base, directional language-tagged literal). RML-Core/IO/FNML are Final Community Group Reports, not W3C Recommendations. Move the datacontract-cli pin to 1.3.0 (breaking changes are outside the `lint` path). Cube stays at 1.8.41: 1.8.45 drops the darwin-x64 native fallback asset.
- Add the `pgvector-defaults` diagnostic: pgvector 1.0.0 default-change detection (`hnsw.iterative_scan` off→strict_order, `ivfflat.probes` 1→-1) from a captured `pg_settings` fixture plus a lexical WHERE distance-filter scan of `--sql` files. No database connection; changed defaults warn unless `--fail-on-warning`.
- [Release notes and verification](docs/releases/v0.59.0.md)

## [0.58.0] - 2026-12-19

- Move the w3c/data-shapes pin to `4198021` (2026-12-19), ahead of the Data Shapes WG charter expiry 2026-12-31. The SHACL 1.0 core content is unchanged, so its digest did not move.
- Extend `shacl-corpus --shacl12-suite` from the approved Core lane to every lane the suite's top manifest includes (`core`, `sparql`, `node-expr`, `inference-rules`, `ui`; 609 entries): `sht:Validate` entries run against the SemOps engine, `sht:Failure` expectations run as expected engine failures, and `sht:EvalNodeExpr`/`sht:Infer`/`sht:EvalOrder` entries are enumerated as `not_run` with their entry type as the reason. Core check ids are unchanged. Measured with `shacl` 0.35.0: core 137 supported / 24 unsupported / 1 error, sparql 71 / 16 / 10, node-expr 6 / 2, inference-rules 0 / 6. SHACL 1.2 is still a Working Draft; this is draft tracking, not conformance.
- [Release notes and verification](docs/releases/v0.58.0.md)

## [0.57.0] - 2026-12-18

- Preserve distinct ODCS measure bindings and numeric checks on shared columns and keys. Audit the exported schema against the source declarations and expose partial or unsupported declarations. Remove the undeclared default latency SLA.
- Report lost or restored verification coverage separately from raw regressions. Add `self-audit --fail-on-coverage-loss`.
- Count duplicate key relationships in V1 and V2, compare only unique pairs and keep diagnostics invariant under row permutations.
- Add `morph-kgc --rdf-isomorphic` for strict N-Triples and RDFC-1.0 graph equality, with a fourth case that uses a shared blank node.
- [Release notes and verification](docs/releases/v0.57.0.md)

## [0.56.0] - 2026-12-17

- Add the Morph-KGC RML materialization oracle (`morph_kgc.py`, `morph-kgc` diagnostic): three fixed synthetic RML cases (CSV hierarchy, JSON typed literal, CSV join) materialized through an external Morph-KGC 2.10.0 (Apache-2.0, `SXC_MORPH_KGC_PYTHON`; `not_run` when absent) and compared as normalized N-Triples sets against independently authored expectations. The upstream RML test-case corpus (`kg-construct/rml-core`) is CC-BY-SA-4.0, so no corpus files are vendored. Morph-KGC conflicts with the reason requirements and is never a declared dependency.
- Add the ODCS export diagnostic (`odcs.py`, `odcs --config FILE --export FILE`): deterministic Open Data Contract Standard v3.2.0 YAML export of entities, measures (`semanticType: measure` with synonyms) and numeric shape bounds (generated SQL quality checks; trusted SQL text, row values and credentials are never exported), linted by the external datacontract-cli 1.2.12 (MIT, `SXC_DATACONTRACT` or PATH; `not_run` when absent).
- Move the Cube adapter pin from 1.8.3 to 1.8.41: the signed/SBOM attestation line (since 1.8.36) while all five native fallback assets still ship (darwin-x64 disappears in 1.8.42), and without the unmaintained `decompress` dependency (CVE-2026-53486). Native asset sizes and SHA-256 values were measured from the downloaded v1.8.41 release assets; operator image-attestation verification is documented in THIRD_PARTY.md.
- Move reason pins: SemOps `shacl` 0.34.2 to 0.35.0 and pySHACL 0.40.1 to 0.40.2.
- Rebuild the deterministic Antigravity package (31 skills). Zero new runtime dependencies; default `build` and `report` outputs remain byte-identical to `compat_v0_21_1`.
- [Release notes and verification](docs/releases/v0.56.0.md)

## [0.55.0] - 2026-12-16

- Add four pure-stdlib SQL verification oracles and guards (zero GPL/external code copied, zero new runtime dependencies):
  - **ValScope value-semantics oracle** (`valscope.py`, `tlp --oracle valscope`, `valscope:consistency`/`valscope:engine`/`valscope:execution` + `tlp_reduction.py` replay/shrink): evaluates exact numeric/NULL-preserving algebraic rewrites (`+0`, `*1`, `COALESCE`, `CASE` NULL guard) and 3VL-exact value-indicator predicate lifting over one materialized relation (conceptually informed by USENIX OSDI 2026 Best Paper *ValScope*).
  - **EPSC prepared-statement plan-cache differential check** (`plan_compare.py --prepared-cache`, `plan_compare.prepared_cache`): compares protocol-level prepared execution under `SET LOCAL plan_cache_mode = force_generic_plan` vs `force_custom_plan` inside one `REPEATABLE READ READ ONLY` transaction (conceptually informed by ACM SIGMOD 2026 *EPSC*).
  - **Radar metadata-stripped raw-table differential check** (`plan_compare.py --raw-metadata`, `plan_compare.raw_metadata`): compares the indexed/analyzed synthetic table against an unindexed, un-analyzed raw temporary table copy (conceptually informed by PVLDB 2024 *Radar*). Default `plan-compare` behavior is unchanged when neither flag is passed.
  - **Logos tie-sensitive ORDER BY/LIMIT nondeterminism guard** (`population_scope.tie_sensitive_order_scope`): flags Top-K queries whose `ORDER BY` omits a declared unique/primary key tie-breaker or has observed boundary ties (conceptually informed by `arXiv:2608.15709`).
- Extend PostgreSQL 17/18 catalog and cross-stage drift diagnostics:
  - Version-gated PostgreSQL 18+ (`>= 180000`) temporal `WITHOUT OVERLAPS`/`PERIOD` constraint inspection (`pg_constraint.conperiod`, returning `0` on PG 17) in `doctor.py` (`temporal_constraints`, `child_temporal_constraints`, and `catalog_warnings`).
  - Read-only cross-stage snapshot watermark helpers (`runtime_provenance.capture_snapshot_watermark`, `compare_snapshot_watermarks`) using `pg_current_snapshot()` digests and `pg_stat_all_tables` cumulative tuple mutation counters without writing or echoing raw xids/table names.
- Upgrade SHACL and OWL verification (stdlib-only core):
  - **Offline SHACL static satisfiability, subsumption and update-impact preflight** (`shacl_preflight.py`, `self-audit --shacl-preflight`, `self_audit:shacl_preflight`): checks configured `[[shapes]]` offline for single/cross-shape unsatisfiable `Decimal` bounds, redundant/subsumed bounds, exact duplicates, and contradictory `pair_form` strict inequality cycles, plus `affected_shapes_for_update()` for incremental re-validation scoping (conceptually informed by `SHACL2FOL` `arXiv:2406.08018` and *SHACL Validation under Graph Updates* `arXiv:2508.00137`).
  - **ROBOT SLME entailment-preservation cross-check** (`robot.extract_and_verify`, `robot.seed_entailment_diff`, `robot --extract-method ... --verify-extract`, `robot:extract_entailments`): closes the v0.54.0 extract limitation by classifying both the full ontology and extracted module and checking zero lost seed-signature entailments and zero spurious axioms (conceptually informed by `Evee` and SLME conservativity).
  - **Optional `rudof` fifth SHACL oracle** (`rudof_shacl.py`, `shacl-corpus --shacl12 --include-rudof`): external Rust CLI adapter (`SXC_RUDOF` or `rudof` on PATH, `not_run` when absent) providing an independently maintained second Rust SHACL oracle alongside SemOps without changing the default 4-engine `--shacl12` matrix.
- Absorb five offline epistemic and triage contracts informed by BioQ and AstroQ (pure stdlib, zero live network calls, default `report` unchanged):
  - `epistemic_audit.verdict_transferability` (asymmetric `information_value`: `high` on falsification/mismatch vs `snapshot_specific` on finite-snapshot pass; `comparable_to_external_benchmarks = False`) and `evidence_basis_breakdown` (`own_basis` vs `via_basis` and `generated_only_share` with majority warning), attached only under opt-in `report --epistemic-audit`.
  - `disagreement.validate_stratum_labels` (refuses unknown stratum/enum labels instead of allowing vacuous 0-row passes), `disagreement.clustered_null_guard` (forces `confident = False` / `null_model_misspecified` when i.i.d. assumptions meet shared clusters or lag-1 autocorrelation), and `disagreement.revisit_diff` (generational revisit diff separating newly `revealed` checks from `appeared` regressions, `vanished` resolutions, and `changed` statuses), exposed offline via `self-audit --revisit-before FILE --revisit-after FILE [--fail-on-regression]` (`self_audit:revisit_diff`).
- Rebuild the deterministic Antigravity package. Zero new runtime dependencies; default `build` and `report` outputs remain byte-identical to `compat_v0_21_1`.
- [Release notes and verification](docs/releases/v0.55.0.md)

## [0.54.0] - 2026-12-15

- Add the SemOps Rust SHACL engine as a third SHACL oracle (`semops_shacl.py`, optional `shacl==0.34.2` in `requirements/reason.txt`, MIT OR Apache-2.0), lazily imported with `not_run` when absent. It is the SHACL 1.2 positive control: measured 2026-12-15, `supported` on the draft corpus's `target_where`, `derived_values` and `explicit_shape_target` cases and `unsupported` on `sparql_rule`, where pySHACL, Jena and shacl-engine are unsupported on all four. Documented divergences: Warning-only reports are non-conforming, `sh:resultPath` is filled on node-level constraints, and both decimal bounds are reported on the fixed corpus.
- Add the official SHACL 1.2 test suite lane (`shacl-corpus --shacl12-suite`, `shacl12_corpus.load_shacl12_suite`/`run_suite`): approved Core cases of `shacl12-test-suite/tests/core` in the same digest-pinned w3c/data-shapes checkout as `--w3c-suite` (pin moved to `6c5ff04`; SHACL 1.0 core content unchanged), read in place under the W3C Software and Document License, manifests parsed with pyoxigraph (RDF 1.2 reifier syntax), SemOps recorded per case as `shacl12_suite:semops:<case>`. Measured on the pinned suite: 137 supported, 24 unsupported, 1 engine error of 162 approved cases; 11 proposed entries are `not_run`.
- Extend ROBOT with `robot extract` and `robot report` (`robot:extract` with `--extract-method BOT|TOP|STAR`, `robot:report` with `--report-fail-on ERROR|WARN|INFO|none`); `validate-profile` was already wired as `robot:profile`. Extract evidence is module existence and size; report records OBO QC level and rule counts.
- Move Apache Jena to 6.3.0 in CI (SHA-512 verified) and refuse shapes graphs mentioning SPARQL `SERVICE` before Jena validation (`sparql_service_blocked`): Jena executes SPARQL targets/constraints and the 6.3.0 CLI still performs the SERVICE HTTP call behind CVE-2026-86155 (measured 2026-12-15; no CLI switch disables it).
- Rebuild the deterministic Antigravity package. Default `build` and `report` outputs remain byte-identical to `compat_v0_21_1`.
- [Release notes and verification](docs/releases/v0.54.0.md)

## [0.53.0] - 2026-12-14

- Complete real-tool CI for the three v0.48.0 external oracles that were previously stub-validated only. The integration job now provisions ELK 0.6.0, Ontop 5.5.0 with the PostgreSQL JDBC driver 42.7.15, and the shacl-engine adapter, each pinned and SHA-256-verified like ROBOT and Jena, and the real-tool tests fail instead of skipping there.
- ELK: replace the invented wrapper contract with the real ELK 0.6.0 CLI. `elk.functional_text` exports the generated ontology (TBox and ABox) in OWL functional syntax, `elk.classify_text` runs `java -jar elk.jar -i ... -c -q -o taxonomy.ofn`, and `elk.parse_taxonomy` closes the direct-parent taxonomy and reports unsatisfiable classes and inconsistency. `reason --elk` now fails `owl:elk` when ELK reports the ontology inconsistent.
- Ontop: fix the adapter against real Ontop 5.5.0 — no comment lines in the generated `.obda` (the real parser rejects them), prefix declarations without angle brackets, fail-closed query handling (`ontop query` exits 0 even on failure, so the `-o` output file and stderr are checked), and key-text comparison of the IRI-template answers instead of the unproducible JSON-array IRIs. The integration test answers membership SPARQL over a live PostgreSQL JDBC connection against the demo database.
- shacl-engine: ship a real Node runner (`adapters/shacl-engine/runner.mjs`, shacl-engine 1.1.6 with pinned RDF/JS packages, `npm ci --ignore-scripts`) since the library has no CLI; the adapter resolves `SXC_SHACL_ENGINE`, `SXC_SHACL_ENGINE_HOME`, or the shipped adapter when installed. Document and work around the engine's conforms quirk (Warning-only reports are non-conforming there).
- Add the SHACL 1.2 Working Draft corpus (`shacl-corpus --shacl12`, `shacl12_corpus.py`): draft cases for `sh:targetWhere`, derived properties (`sh:values` + `shnex:pathValues`), inference rules (`sh:rule`/`sh:SPARQLRule`) and explicit `sh:shape` targets with hand-written draft expectations, recording per-engine (pySHACL, Jena, shacl-engine) support as `supported`/`unsupported`/`error`/`not_run`. All three engines are currently unsupported on all four cases; this is draft tracking, not implementation.
- Add the embedded Oxigraph SPARQL oracle (`oxigraph_oracle.py`, optional `pyoxigraph==0.5.14` in `requirements/reason.txt`): independent SPARQL evaluation and RDFC-1.0 graph canonicalization digests. `contracts` snapshot/check record `contracts:graph_digest` over the lock declaration graph; the lock v1 format is unchanged and byte-identical with or without pyoxigraph.
- Rebuild the deterministic Antigravity package including the shacl-engine adapter. Default `build` and `report` outputs remain byte-identical to `compat_v0_21_1`.
- [Release notes and verification](docs/releases/v0.53.0.md)

## [0.52.0] - 2026-12-13

- Add pure-stdlib specification-lock and statement-drift checking (`contracts.py`, `stage_contracts.py`, stage `contracts`, command `/xc-contracts`, plus opt-in `report --spec-lock FILE`) pinning comment-stripped, whitespace-normalized gold SQL digests and `crosscheck.toml` declarations with SHA-256 self-integrity and controlled `--move` relocation.
- Add offline self-audit trust gates (`self_audit.py`, `stage_self_audit.py`, stage `self-audit`, command `/xc-self-audit`): `--falsify` negative-control tamper-rejection suite across eight adversarial tampers plus runtime AST zero-assert scan (`self_audit:ast_no_assert`), opt-in `--forbid-optimize` guard under `python -O`, comment/string-aware lexical SQL anti-cheat scanning with SHA-256-pinned allowlists (`sql_anti_cheat.py`), and cross-stage seam continuity and expected gate receipt verification (`seam_assembly.py`).
- Extend `report --epistemic-audit` with closed-enum active TCB disclosure (`tcb_disclosure`) and register `contracts`, `self_audit`, `robot` and `rdfunit` in `KNOWN_OPTIONAL_DISK_STAGES`.
- Extend standalone `tlp` with 3-valued-logic-verified Equivalent Expression Transformation (`eet.py`, `--oracle eet`, `eet:consistency`/`eet:engine`/`eet:execution`) including replay and `--shrink` reduction support (OSDI 2024 paper principle only; zero GPL code).
- Rebuild the deterministic Antigravity CLI package (`antigravity/`) for `v0.52.0` (28 `/xc-*` command skills, 29 total skills). Zero new runtime dependencies; default `build` and `report` outputs remain byte-identical to `compat_v0_21_1`.
- [Release notes and verification](docs/releases/v0.52.0.md)

## [0.51.0] - 2026-12-12

- Match canonical SQL keys to RDF individuals for Astrea, retain defined-class targets with numeric IDs and validate inverse paths against the generated shape. Mixed descendants use the existential class constraint.
- Read both ROBOT input graphs in one read-only repeatable-read transaction. Reject truncated or unknown diff reports. The integration run checks identical, one-sided and two-sided changes with ROBOT 1.9.11.
- Check current release links and the generated Antigravity command inventory. Verify the source ZIP, checksums and CI evidence together before publication.
- Declare Owlready2's Python alias annotation on export. Exercise the generated ontology with the real OWL 2 DL profile and SPARQL rule commands.
- [Release notes and verification](docs/releases/v0.51.0.md)

## [0.50.0] - 2026-12-11

- Add five opt-in external-oracle diagnostics that close the v0.47.0 survey limitations (a), (b), (d) and (e), all stdlib-only at runtime with no new runtime dependency and no default stage/report output change:
  - ROBOT adapter (`robot.py`, stage `robot`, command `/xc-robot`): `robot diff` compares the ontologies two configuration files generate over the same database, so a shared configuration error shows up as a difference instead of a silent pass (limitation (a)); `robot validate-profile` checks the detected OWL 2 profile (EL/QL/RL/DL) against an independent implementation; `robot verify` runs SPARQL rules as a second oracle. ROBOT is not bundled (`SXC_ROBOT` or `robot` on PATH); without it every check is `not_run`.
  - Astrea-style shape generation (`astrea.py`, `reason --astrea`): derives SHACL shapes from the ontology — `no_children` to `sh:maxCount 0`, defined kinds to `sh:minCount 1` with `sh:class`/`sh:inversePath` as applicable — and compares pySHACL's reading of them with the SQL definitions (`shacl:astrea:<id>`). The mapping idea only is borrowed; the Astrea-KG dataset is CC BY-NC-SA 4.0 and is not used, and no Astrea code is included (limitation (d)).
  - Apache Jena SHACL as a second engine (`reason --jena`): validates each SHACL value group with Jena's SHACL engine and compares its report with pySHACL's as (focus, path, component, severity) tuples (`shacl:jena:<group>`). Jena is not bundled (`--jena-home` or `SXC_JENA_HOME`); without it every group is `not_run` (limitation (d), single-engine problem).
  - owlrl RL oracle (`owlrl.py`, `reason --owlrl`): on an OWL 2 RL ontology — detected by the extended `owl_profile` (RL exactly when there is no defined class; `no_children` complement is RL-valid) — closes the data graph plus TBox with owlrl and compares the inferred node-class typings with the asserted subclass typings (`owl:owlrl`). Verified live in a /tmp venv with real owlrl 7.6.2 (limitation (e)).
  - RDFUnit-style minimum-count tests (`rdfunit.py`, stage `rdfunit`, command `/xc-rdfunit`): one schema-derived SPARQL `ASK` test per entity ("this class must have at least N rows", default N = 1), executed as SQL, so an empty layer fails explicitly instead of passing vacuously (limitation (b)). The DQTP idea only is borrowed; RDFUnit itself is not invoked (its upstream maintenance is sparse).
- Rebuild the deterministic Antigravity CLI package (`antigravity/`) for `v0.50.0` (commands 24 to 26, skills 25 to 27) and add unit tests in `tests/test_v0500_upgrades.py` (46 tests; owlrl closure tests run live when owlrl is installed, otherwise skipped). No stage reads the new records by default: verdicts, stage outputs, and default `report` bytes remain byte-identical to `compat_v0_21_1`. See the [ROBOT contract](docs/robot.md), [Astrea shape generation](docs/astrea.md), [owlrl RL oracle](docs/owlrl.md), [RDFUnit minimum-count tests](docs/rdfunit.md), [SHACL engines](docs/shacl-engines.md) and [release notes](docs/releases/v0.50.0.md).
- v0.48.0 still has no GitHub release (the release list jumps from v0.47.0 to v0.49.0); this release does not create one. The release tooling, security policy and CI are unchanged; run `python tools/leak_scan.py --worktree --history` with the private deny-list before publication (see `.githooks`, `docs/design.md`, `docs/setup-roles.sql`).

## [0.49.0] - 2026-12-11

- Add seven pure-stdlib, generator-independent diagnostics across `disagreement.py` and `population_scope.py` (zero new runtime dependencies, zero default stage/report output changes, zero raw-value/ID leakage):
  - `disagreement.three_cornered_hat_correlated()`: extends the weighted three-cornered hat with shared-cohort collapsing (non-shrinking conservative cohort sigma so duplicate upstream cohorts cannot masquerade as independent witnesses, informed by BioQ `/overlay`), uncertainty-origin comparability guard rejecting mixed `self_estimate` and `measured` sigmas (informed by BioQ `/structure`), and pure-stdlib Cholesky GLS correlated-tension z-scores accounting for positive-definite off-diagonal covariance (informed by Raveri & Hu arXiv:1806.04649, Lemos et al. arXiv:1910.07820, and DES Y6 arXiv:2610.03447).
  - `disagreement.mondrian_conformal_check()`: distribution-free finite-sample split/Mondrian conformal coverage check per stratum (`k = ceil((n + 1)(1 - alpha))`) flagging underpowered strata (`n < min_per_stratum` or `k > n`) rather than reporting vacuous coverage (informed by Mendes et al. arXiv:2602.19363 and Giertych et al. arXiv:2412.10544).
  - `disagreement.claim_readiness()`: separates `claim_allowed` (strong cross-layer claim readiness) from `descriptive_claim_allowed` (summary of observed counts only) with closed-enum `blocking_reasons` and `warnings` (informed by BioQ `/cooccur` `discovery_readiness`).
  - `disagreement.null_control_summary()`: exact +1-smoothed permutation null p-value `(1 + exceedances) / (1 + permutations)` with underpowered-budget detection when `1 / (1 + N) > alpha` (informed by BioQ `/cell_neighbour`).
  - `disagreement.supersession_audit()`: audits identifier supersession maps for cycles, self-loops, maximum acyclic hops, and unmapped terminals (`live_or_never_issued` ambiguity) without echoing any identifier (informed by BioQ `/pubchem_preferred`).
  - `disagreement.serving_freshness_audit()`: audits build-vs-serving generation parity (`serving_current`), staleness, and pre-flip positive-control `guard_checks` (`flip_safe`) without echoing generation strings or guard names (informed by AstroQ `/freshness`).
  - `population_scope.ordered_window_scope()`: distinguishes truncated `ordered_window` (`LIMIT`/cursor-ordered slices) from `full` populations and `uniform_sample`s, flagging `extrema_valid: False` and `population_inference_valid: False` on truncated ordered windows (informed by BioQ `/variant`).
- Differentiation from prior BioQ/AstroQ citations: v0.45.0 borrowed BioQ's `/whereis` layer vocabulary and v0.47.0 borrowed AstroQ's `/object/anomalies` & `/known` triage shape; v0.49.0 draws strictly on distinct contracts (`/overlay`, `/structure`, `/cooccur`, `/cell_neighbour`, `/pubchem_preferred`, `/variant`, and `/freshness`) plus five new peer-reviewed/preprint statistical metrology papers. Zero third-party code, data, or runtime network calls are added.
- Rebuild the deterministic Antigravity CLI package (`antigravity/`) for `v0.49.0` and add comprehensive unit tests in `tests/test_v0490_disagreement_and_scope.py`.
- No stage reads the new records by default: verdicts, stage outputs, and default `report` bytes remain byte-identical to `compat_v0_21_1`. See the [disagreement triage guide](docs/disagreement-triage.md) and [release notes](docs/releases/v0.49.0.md).

## [0.48.0] - 2026-12-10

- Add five external-oracle diagnostics (Ontop, pySHACL gold, ELK, OOPS!, shacl-engine) and a Trav-SHACL-inspired SHACL ordering, all opt-in and never changing a verdict when the oracle is missing or disagrees:
  - Ontop adapter (`ontop.py`, stage `ontop`, command `/xc-ontop`): builds an `.obda` mapping and a minimal Turtle ontology from the configuration, asks Ontop for SPARQL membership answers per entity, and compares them with direct SQL keys (`ontop:<entity>`). Ontop is not bundled (`SXC_ONTOP` or `ontop` on PATH); a JDBC properties file is required because SXC never hands Ontop the DSN password. Missing engine or properties leaves every entity `not_run`; multi-column-key entities are `not_run`.
  - pySHACL gold (`pyshacl_gold.py`, `reason --shacl-gold`): validates each SHACL value group a second time with OWL-RL inference (`inference="owlrl"`) in a second read-only snapshot and reports `shacl:gold:<id>`; a gold disagreement never changes the `shacl:<id>` verdict. Without pySHACL every gold check is `not_run`.
  - ELK routing (`owl_profile.py`, `elk.py`, `reason --elk`): detects the OWL profile (EL only when no complement and no inverse property is used; otherwise DL) and, for EL ontologies, classifies the generated ontology with an ELK wrapper (`SXC_ELK_JAR` or `elk` on PATH, `classify <ontology.owl>` printing `subclass <sub> <super>` lines) and reports `owl:elk`. HermiT is not replaced; a DL ontology leaves only a `not_proven` line.
  - OOPS! scan (`oops.py`, `reason --oops`): uploads the generated ontology to the OOPS! REST API (`https://oops.linkeddata.es/rest`, `SXC_OOPS_ENDPOINT` override) and reports one `oops:<code>` check per pitfall (Critical fails, otherwise pass) plus `oops:scan`. Unreachable service leaves `oops:scan` `not_run` and changes nothing else. Licence unverified at release time; see [docs/oops.md](docs/oops.md).
  - Trav-SHACL ordering (`shacl_order.py`, idea only — GPL-3.0 code is never copied or integrated): `shacl_check` now validates value groups cheapest-first by exported rows; results are keyed by shape id, so the order never changes an answer. shacl-engine adapter (`shacl_engine.py`, MIT): `SXC_SHACL_ENGINE` or `shacl-engine` on PATH, `validate --shapes <shapes.ttl> --data <data.ttl>` printing JSON `{"conforms", "results"}`, with `compare_with_pyshacl()` for a pySHACL comparison.
  - New tests `tests/test_v0480_external_oracles.py` (51 tests, all passing locally) and docs [docs/ontop.md](docs/ontop.md), [docs/elk.md](docs/elk.md), [docs/oops.md](docs/oops.md), [docs/shacl-engines.md](docs/shacl-engines.md). Licence notices: Ontop, ELK and pySHACL are Apache-2.0; shacl-engine is MIT; Trav-SHACL is GPL-3.0 and is used as an idea only. No registry entry is added here; registry updates follow the push.
- No stage reads the new records by default: verdicts, stage outputs and default report bytes are unchanged unless the new flags are passed. See the [release notes](docs/releases/v0.48.0.md).

## [0.47.0] - 2026-12-09

- Add `disagreement_triage()` to `disagreement.py`: a diagnostic that classifies a list of disagreements in three stages — `unexplained`, `needs_confirmation`, `explained_or_accepted` — and reports the declared explanation checks beside the items they explain, so a suppressed disagreement or a check that never ran cannot read as agreement.
  - A check declares `status` `explains` (alias `accepts`), `no_item`, `skipped` or `failed`. Only `explains` moves an item; `skipped` and `failed` prove nothing and make the reading `partial`.
  - `all_checks_agree` is `None` unless every declared check answered (the `/known` `null` rule); with no check it is `no_check`. `checks` counts declared, answered, explains, no_item, skipped and failed, and `caveats` names each open question. Checks are counted, never echoed; only caller item labels appear in `item_counts`.
- Differentiation from the already-cited sources: v0.45.0 borrowed BioQ's layer vocabulary, v0.46.0 the weighted three-cornered hat. This release takes the *items* side from AstroQ (`/api/v1/object/anomalies`: `items` + `needs_confirmation` + a `checked` trace that names each explanation, including the ones that could not run; `/api/v1/known`: `null` when an upstream failed). Only the vocabulary and reporting shape are reused; no AstroQ code, data or answer is bundled.
- No stage reads the new record: verdicts, stage outputs and default report bytes are unchanged. See the [disagreement triage guide](docs/disagreement-triage.md) and [release notes](docs/releases/v0.47.0.md).

## [0.46.0] - 2026-12-08

- Add `three_cornered_hat_weighted()` to `disagreement.py`: the same one-against-the-rest reading, but each source's declared uncertainty is read instead of one shared relative tolerance.
  - The reference for each source is the inverse-variance mean of the others; the residual is divided by `sqrt(sigma_i^2 + sigma_ref^2)`, so `rel_tol` is in sigma (default `3.0`). The caller declares the scale (`absolute` in the value's unit, or `relative` as a fraction of the source's own value); it is never guessed.
  - A source with a large error is no longer condemned for a gap its own error explains, and the same gap with a small error is: `{"a": 10, "b": 10, "c": 13}` is `unresolved` with `c` at sigma 1.2 and `unambiguous` with `c` at sigma 0.1.
  - A missing, non-positive, non-finite or non-numeric uncertainty makes the reading `undetermined` (`reason: uncertainty_missing_or_invalid`) instead of dropping that source. The record adds `uncertainty_scale` and `max_z_excluded` (the largest z-score excluded, rounded) and still carries no values or sigmas.
- Differentiation from the already-cited paper: v0.45.0 borrowed the comparison step of the three-cornered hat (Survey of Surveys, arXiv 2110.09316). This release takes the other half from Survey of Surveys Data Release 3 (arXiv 2611.07936), which builds a reference scale from the best-overlapping sources and models each source-to-reference correction *with its uncertainty*. Only the method is reused; no code, data or results are copied.
- No stage reads the new record: verdicts, stage outputs and default report bytes are unchanged. See the [disagreement triage guide](docs/disagreement-triage.md) and [release notes](docs/releases/v0.46.0.md).


## [0.45.0] - 2026-12-07

- Add pure-stdlib, generator-free `disagreement.py` for a diagnostic to say *why* two layers disagree:
  - Six layer statuses (`LAYER_STATUSES`) including `not_applicable` for a layer that cannot address the check; `layer_employment()`, `absence_is_proven()` (true only when every applicable layer answered `miss` and none failed to look, `None` when undecidable) and `not_applicable_caveats()` with closed labels.
  - `three_cornered_hat()` isolates a source by its residual against the mean of the others, and only when the others agree among themselves (`unambiguous` / `mutual` / `unresolved`); `error_separation()` labels a two-source disagreement `mutual` alone and `unambiguous` when a third source agrees with exactly one side. Values are consumed; only counts and closed labels are returned.
- Copy the module into the Antigravity CLI package and add it to the CI `ty` static type check, alongside `population_scope.py`.
- No stage reads the new records: verdicts, stage outputs and default report bytes are unchanged. See the [disagreement triage guide](docs/disagreement-triage.md) and [release notes](docs/releases/v0.45.0.md).

## [0.44.0] - 2026-12-06

- Add opt-in `sxc.py report --epistemic-audit` (`epistemic_audit.py`) emitting `epistemic_audit` in `report.json`, `## Epistemic audit` in `report.md`, and `epistemic:wiring` in `report/result.json` while keeping default `report` outputs byte-identical to `compat_v0_21_1`:
  - Four-set wiring completeness (`expected_stages`, `registered_stages`, non-symlink/non-reparse `observed_on_disk`, `included_in_verdict`), disclosing known standalone diagnostics (`unwired_known_optional`) and failing closed (`epistemic:wiring` `fail`, exit 1) on unknown unwired stage directories (`unwired_unknown`, sanitized) or unregistered check IDs (`unclassified_check_ids`).
  - Closed-enum composite verdict basis (`VERDICT_BASES`: `PASS:authored+recomputed`, `PASS:vacuous_authored`, `PASS:generated_only`, `PASS:structural_only`, `FAIL:*`, `NOT_RUN:*`, `ERROR:runtime`) with explicit `has_independent_evidence`.
  - Three-way discrepancy triage (`unexplained_mismatch`, `needs_confirmation`, `explained_or_accepted`) with tri-state `all_checked_agree` (`true` / `false` / `null`) so partial failures, missing/stale stages, or unconfirmed passes become `null` (undetermined) rather than false agreement.
- Add pure-stdlib, generator-free `population_scope.py` attaching count-and-enum `source_disagreement` to `grain:c<case>:contract` and `population_scope` to `grain:c<case>:evidence` (preserving `statement_budget = 5`) and `measure_oracle` (preserving generator independence).
- Rebuild the deterministic Antigravity CLI plugin package (`antigravity/`) for `v0.44.0` and add `epistemic_audit.py` and `population_scope.py` to CI `ty` static type checks.
- See the [epistemic audit guide](docs/epistemic-audit.md) and [release notes, references and verification evidence](docs/releases/v0.44.0.md).

## [0.43.0] - 2026-12-05

- Add opt-in caller-enforced CLI override flags to `sxc.py verify` (`--require-gold-observation` and `--check-deployed`), failing closed with exit 2 when `--check-deployed` is requested without `[verify.gold_lineage]`, recording active overrides under `evidence.caller_overrides`, and adding dedicated operator guidance when `gold_lineage:deployed_relations` is `not_run`.
- Add `deployed_view_relations_unverified` to `report.ASSUMPTION_CODES` so `sxc.py report --permitted-assumptions` surfaces offline-only or unpassing deployed-view lineage checks without altering default report outputs.
- Add official Antigravity CLI (`agy`) third-host plugin support: deterministic stdlib generator `tools/build_antigravity_package.py` (`build`/`check`), generated `antigravity/` package (native `plugin.json`, shared `semantic-crosscheck` skill with optional sections split into `references/optional-stages.md`, all 23 `xc-*` command skills, engine scripts, Cube adapter, requirements, demo/examples, and linked docs), `docs/antigravity.md`, CI drift check in `hygiene`, and `ty` coverage in `static`.
- See the [release notes, references and verification evidence](docs/releases/v0.43.0.md).

## [0.42.0] - 2026-12-04

- Reject invalid UTC offset minutes before normalizing time columns for SQL/Cube comparisons.
- Report executed three-way coverage for explicitly selected parameter axes within a gold query's existing schedule and exclusions.
- Optionally compare declared view dependencies with the deployed PostgreSQL catalog before assigning gold evidence.
- Add an executable temporal BOM fixture with literal expectations for overlap, exclusive ends, a zero total and an absent group.
- See the [verification cases, references and release evidence](docs/releases/v0.42.0.md).

## [0.41.0] - 2026-12-04

- Apply the full view-lineage traversal budget to every gold SQL query. Classifying an intermediate view first can no longer change the evidence class of a later query.
- Add an executable date-window example with independently authored expected rows for a changing total and a flat total. It exercises the existing `expect` common-mode result when gold SQL and Cube omit the same bound.
- See the [reproduction, scope and research references](docs/releases/v0.41.0.md).

## [0.40.0] - 2026-12-03

- Add opt-in gold SQL view-dependency tracing and report incomplete lineage.
- Extend the measure oracle with fact contribution counts and per-entity as-of stock verification.
- Report executed two-way coverage for gold queries with declared parameter domains.
- See [examples, usage, references and limits](docs/releases/v0.40.0.md).

## [0.39.0] - 2026-12-02

- Harden PostgreSQL DSN and TLS handling fail-closed across `db.py` and `cube_run.py` (informed by PostgreSQL 17 `libpq-connect` / `libpq-envars`):
  - Normalize DSN query parameter keys case-insensitively (`SSLMODE`, `SSLCERT`, etc.), refuse duplicate `sslmode` or `sslrootcert` parameters, refuse unsupported libpq transport/session security parameters (`channel_binding`, `sslnegotiation`, `target_session_attrs`, `sslminprotocolversion`, `sslmaxprotocolversion`, `gssencmode`, `require_auth`) and corresponding `PG*` environment variables (`UNSUPPORTED_PG_ENV`), and honor `PGSSLMODE` and `PGSSLROOTCERT` consistently across Python and Cube stages.
  - Refuse explicit `sslmode=allow` / `sslmode=prefer` (and any unknown mode) in `cube_run.ssl_env()` with `EXIT_ENV` rather than silently downgrading Cube to plaintext; extend `tools/check_doc_parity.py` to enforce `SECURITY.md` parity for `db.UNSUPPORTED_LIBPQ_SECURITY`.
- Extend zero-extra-round-trip PostgreSQL 17/18 catalog hygiene guards in `doctor.py`, `grain.py`, and `report.py`:
  - Detect disabled or replica-only internal FK constraint triggers (`pg_trigger.tgconstraint <> 0 AND tgenabled IN ('D', 'R')`) on parent relations and child partitions even when `pg_constraint.convalidated` remains `true`.
  - Traverse materialized view (`relkind = 'm'`) dependency chains in `vdeps` to surface unpopulated materialized-view dependencies (`view_dep_unpopulated_mvs`) and `SECURITY DEFINER` functions (`pg_proc.prosecdef = true`, `view_security_definer_functions`) called inside views/materialized views.
  - Detect nondeterministic ICU column collations (`pg_collation.collisdeterministic = false`, `nondeterministic_collation_columns`) and version-gate PostgreSQL 18 (`>= 180000`) `NOT ENFORCED` constraints (`conenforced = false`) and `VIRTUAL` generated columns (`attgenerated = 'v'`).
- Expand TLP and Z3 finite-domain integrity witness expressiveness in `tlp.py`, `constraints.py`, `witness.py`, `counterexample.py`, and `constraint_audit.py`:
  - Block PostgreSQL 17/18 volatile functions (`random_normal`, `setseed`, `currval`, `lastval`, `txid_current`, `pg_current_xact_id`, `uuidv4`, `uuidv7`) in both unquoted and double-quoted invocations, and support exact numeric algebraic `MIN` and `MAX` TLP aggregates (`MIN`/`MAX` outer partition combiners).
  - Support `boolean` synthetic columns (with strict Python/Z3/CTE/simplification handling), PostgreSQL 15–18 `UNIQUE NULLS NOT DISTINCT` (`{"columns": [...], "nulls_not_distinct": true}`), and two-column relational `CHECK` rules (`{"table": ..., "column": ..., "op": ..., "other_column": ...}`) with SQL three-valued `UNKNOWN` semantics and constraint-audit delta tracking.
- Add an FK-aware reverse-dependency-closure DDMIN prelude (`dependency_chunk_deletion` in `reduction.OPERATIONS`, informed by *AutoDiDact*, `arXiv:2611.20969`) to `reduction.shrink()` with strict exact-closure `replay_trace()` validation, cutting steps and invalid FK trials on foreign-key-coupled witnesses while preserving `deletion_1_minimal` guarantees and existing single-seed `dependency_group_deletion` / FK-free `chunk_deletion` contracts.
- Zero new runtime dependencies; `compat_v0_21_1` goldens and Cube `1.8.3` lockfile unchanged. Engine fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.39.0.md).

## [0.38.0] - 2026-11-30

- Add pure-stdlib crash-safe append-only log durability (`last_line_end`, `trim_partial_trailing_line`, `append_line_durable`) in `result.py` and wire it into `cube_run.serve()` for `server.log`, rejecting embedded `\n`/`\r`/`\0`, symlinks, reparse points, and hardlinks, truncating crash-truncated trailing partial lines before append, fsyncing, and rolling back via `ftruncate` on write/`fsync` errors (informed by `shirudo-dev/shirudo` `util/io.c`, BSD-2-Clause).
- Add the structured adversarial security audit protocol (`docs/security-audit-protocol.md`, referenced from `SECURITY.md`) specifying the five-element finding contract, explicit Not-Findings rules, mandatory self-refutation, global sibling-path variant hunting, bidirectional claims-vs-code checks, and pairwise-disjoint three-state coverage matrix (`read_clean` / `not_read` / `out_of_scope`).
- Add `tools/check_doc_parity.py` (wired into CI `hygiene` and `ty` in `static`) enforcing reverse Doc → Code CLI flag parity across fenced `sxc.py` blocks, bidirectional `SECURITY.md` file-path & security-constant parity (`db.SSLMODES`, `db.UNSUPPORTED_SSL`, `cube_run.INHERITED_ENV_ALLOWLIST`, `SQL_PLANNER_VAR`, `DEFAULT_LIMIT`, `EXIT_ENV`), and fail-closed validation of `semantic-crosscheck/security-audit-report/v1` audit reports, alongside regression tests in `tests/test_docs_security_parity.py`.
- Zero new runtime dependencies; `compat_v0_21_1` goldens and Cube `1.8.3` lockfile unchanged. Engine fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.38.0.md).

## [0.37.0] - 2026-11-28

- Extend zero-extra-round-trip PostgreSQL 17 catalog guards in `doctor.py` and `grain.py` (preserving `statement_budget = 5` in `grain`):
  - Detect invalid/unready indexes (`pg_index`: `NOT indisvalid OR NOT indisready`) on parent relations and recursive `pg_inherits` child partitions (`invalid_indexes`, `child_invalid_indexes`), plus generated columns (`pg_attribute.attgenerated <> ''`, `generated_columns`), disclosing them in `not_proven` without leaking identifiers in `grain`.
  - Traverse source view dependencies (`relkind = 'v'`) via recursive `pg_rewrite` → `pg_depend` CTE inside `doctor._privileges_sql()` to surface `VOLATILE` functions (`pg_proc.provolatile = 'v'`, `view_volatile_functions`) and underlying RLS, `UNLOGGED`, and foreign tables (`view_dep_rls_tables`, `view_dep_unlogged_tables`, `view_dep_foreign_tables`) even when `security_invoker = true`.
- Add crash-consistent `os.fsync(stream.fileno())` before closing `.result-*.part` and best-effort POSIX parent-directory `fsync` (`_fsync_dir`) after atomic `os.replace()` in `result.py` (informed by Pillai et al. OSDI 2014 / ALICE, aligning all three plugins).
- Add a bounded DDMIN binary-chunk deletion prelude (`chunk_deletion` in `reduction.OPERATIONS`, following Zeller & Hildebrandt IEEE TSE 2002 / DDMIN-LOC `arXiv:2601.04689`) to `reduction.shrink()` for FK-free tables (`len(rows) >= 4`), cutting predicate calls on larger witnesses while preserving shared budgets, `deletion_1_minimal` guarantees, and strict `replay_trace` / `tlp_reduction` verification.
- Add pure-stdlib diagnostic-only Holm-Bonferroni FWER multiplicity adjustment (`holm_bonferroni_adjust`, `multiplicity_diagnostics`, Holm 1979) across simultaneously evaluated paired endpoints in `tools/paired_release.py` and `docs/paired-release.md` (zero impact on existing `groups`, `pairs`, claims, or exit codes).
- Verified with expanded unit tests and live PostgreSQL 17 integration tests (`tests/test_rls_catalog_pg.py`, `tests/test_result_contract.py`, `tests/test_structured_reduction.py`, `tests/test_paired_release.py`). Engine fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.37.0.md).

## [0.36.0] - 2026-11-27

- Add exact fixture-directory tree membership auditing (`tree_membership_passed`, `extra_files`, `extra_directories`, `unexpected_entries`) to `tools/paired_release.py` (`--fixtures-dir` / `--check-fixture-leakage`) and `tools/run_paired_example.py`, closing the unlisted-fixture cherry-picking blind spot without following symlinks or exposing local paths (relative names only, pure stdlib).
- Add pure-stdlib closed-enum trust assumption derivation (`ASSUMPTION_CODES`, `active_assumptions`) and opt-in `sxc.py report --permitted-assumptions <csv|none>` allowlist checking (`assumptions:permitted`, `assumption_policy`, `## Assumption policy`) in `report.py` and `sxc.py` (zero extra DB queries, 100% byte-identical `compat_v0_21_1` default report output when omitted).
- Eliminate remaining raw `assert` statements from production modules (`coverage_matrix.py`, `tools/paired_release.py`, `tools/render_readme_animation.py`) and `.github/workflows/tests.yml`, enforce zero production `assert` nodes via AST unit test (`tests/test_portability_and_asserts.py`), and add `tools/portability_check.py` (wired into all 8 unit CI cells under `python -O -B`) verifying relocated-CWD execution, read-only source SHA-256 immutability, and negative tamper-rejection checks under `-O`.
- Selectively adapts three stdlib-only verification patterns informed by `openai/math` (commit `3344da59`, Apache-2.0; zero Lean/Mathlib/C++/LLM dependencies or copied source). Engine fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.36.0.md).

## [0.35.0] - 2026-11-25

- Extend PostgreSQL 17 catalog guards in `doctor.py`, `grain.py`, and `runtime_provenance.py` (zero extra per-entity round trips in `doctor`, preserving `statement_budget = 5` in `grain`, zero extra round trips in `runtime_provenance`):
  - Inspect view security options (`view_security_invoker`, `view_security_barrier` parsed in SQL from `pg_class.reloptions` without echoing raw option strings) and disclose default view-owner execution (`relkind = 'v'`, `view_security_invoker = false`) in `doctor`.
  - Extend recursive `pg_inherits` child-partition inspection (`LEFT JOIN LATERAL`, zero extra round trips in `doctor` and preserving `statement_budget = 5` in `grain`) to detect foreign child partitions (`child_foreign_partitions`, failing closed in `grain` as `unsupported_relation`), `UNLOGGED` tables/child partitions (`relpersistence = 'u'`, `child_unlogged_partitions`), and child-local `NOT VALID` `CHECK`/`FOREIGN KEY` constraints (`child_unvalidated_constraints`, `coninhcount = 0 AND NOT convalidated`).
  - Detect PostgreSQL database and column collation version drift (`pg_database.datcollversion` vs `pg_database_collation_actual_version`, `pg_collation.collversion` vs `pg_collation_actual_version`) in `doctor` and `runtime_provenance` (`collation_version_mismatch` + `not_proven` disclosure even when start/end digests stay identical).
- Add lexicographic row-order symmetry breaking (`row_symmetry_breaking=True` default, optional `False` compatibility switch) to Z3 finite-domain witness enumeration in `witness.py` (following Dančo, Janota, Codish & Araújo, AAAI 2025), eliminating `k!` bag-isomorphic SQL row permutations (for example `24 -> 1` canonical fixtures on 4-row primary-key tables) while preserving complete SQL multiset coverage.
- Add pure-stdlib Dynamic Mutant Subsumption Graph (DMSG) analysis (`compute_subsumption`, following Kurtz et al., ESEC/FSE 2016) under `subsumption` in `verify/mutation-matrix.json` when `verify.mutant_observation = "all"`, reporting dynamic equivalence classes, transitive-reduced Hasse edges, minimal dominator classes (`authored` vs `generated_only`), and redundant killed mutant counts without extra Cube executions or changes to authoritative V4 verdicts.
- Verified with expanded unit tests and live PostgreSQL 17 integration tests (`tests/test_rls_catalog_pg.py`, `tests/test_runtime_provenance.py`, `tests/test_constraint_witness.py`, `tests/test_mutation_matrix.py`). Engine fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.35.0.md).

## [0.34.0] - 2026-11-24

- Fix PostgreSQL 17 `pg_index` `unique_nulls_not_distinct` catalog precision in `doctor.py` and `grain.py` by filtering `indisunique AND indisvalid AND indisready AND indpred IS NULL AND indexprs IS NULL AND indnullsnotdistinct`, eliminating false positives from invalid, partial (`WHERE ...`), and expression (`lower(...)`) unique indexes.
- Add zero-extra-round-trip PostgreSQL 17 catalog guards to `doctor.py` (within its single `_privileges_sql()` query per entity) and `grain.py` (preserving its 5-statement budget):
  - Fail closed on unpopulated materialized views (`relkind = 'm'`, `relispopulated = false`) with an actionable `REFRESH MATERIALIZED VIEW` hint in `doctor`.
  - Disclose unvalidated `CHECK`/`FOREIGN KEY` constraints (`pg_constraint.convalidated = false`), foreign-table `REPEATABLE READ` snapshot limits (`relkind = 'f'`), ordinary/partitioned table rewrite rules (`relhasrules = true`, never false-firing on views/MVs), and recursive `pg_inherits` child-partition RLS asymmetry (`child_partition_row_security = true` while parent `relrowsecurity = false`) in `doctor.py` and `grain.py`.
- Add opt-in stdlib-only structural fixture leakage audit (`--fixtures-dir <DIR>`, `--check-fixture-leakage`) to `tools/paired_release.py` and `docs/paired-release.md`: verifies fixture paths (fail-closed against symlinks/reparse points, unsafe `case_id` traversal, size limits, strict JSON errors, and `fixture_sha256` mismatches) and detects both cosmetic (`canonical_json_sha256`) and row-order-independent domain-string α-renamed (`alpha_structural_sha256`) cross-split (`development`↔`heldout`) and within-split duplicate fixtures (0 collisions on `examples/paired-release/cases`, zero new runtime dependencies, 100% default backward compatibility).
- Verified with expanded unit tests and live PostgreSQL 17 integration tests (`tests/test_rls_catalog_pg.py`, `tests/test_paired_release.py`). Engine fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.34.0.md).

## [0.33.0] - 2026-11-23

- Add pre-registered core sealing (`frozen_core_sha256`, `--seal-plan`), optional `claim_limit`, append-only `amendments[]` chronology validation (`pre_measurement` vs `post_hoc`), mandatory side-by-side `original_groups` / `amended_groups` disclosure (`amendment_audit`), and `--strict-original` enforcement to `tools/paired_release.py` (stdlib only, full v0.30–v0.32 compatibility).
- Add opt-in treatment-arm `added_check` activation and control-arm zero-leakage silent no-op auditing (`--check-activation`, dedicated exit code `70`, `activation_audit`) to `tools/paired_release.py`, plus deterministic `--with-activation` replay support in `tools/run_paired_example.py`.
- Add strict JSON parsing (duplicate keys, `NaN`/`Infinity`, and 256 KiB bound rejected), canonical `manifest_sha256` self-verification (fail-closed `manifest_digest_mismatch` with `unsealed_legacy` compatibility for v0.32.0 and earlier installs), and structured `near_misses` drift diagnostics (`cube_run.diagnose_install`) for Cube `installed.json` across `cube_run.py`, `cube_install.py`, and `doctor.py`.
- Add read-only, zero-path host/platform/CI verification coverage matrix (`coverage_matrix.py`, `doctor --coverage`, default output and exit code unchanged) distinguishing declared platform support and Cube native pins from live CI unit/integration verification scope.
- Selectively adapts three stdlib-only patterns informed by `ai3inc/foldboost` (`v0.3.0`, Apache-2.0; zero copied code, zero new runtime dependencies). Engine fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.33.0.md).

## [0.32.0] - 2026-11-22

- Add PostgreSQL 17 row-level security (`relrowsecurity`, `relforcerowsecurity`, `rolbypassrls`) and `UNIQUE NULLS NOT DISTINCT` (`pg_index.indnullsnotdistinct`) catalog inspection to `doctor.py` and `grain.py` (zero extra SQL round trips, zero new runtime dependencies): `doctor` records catalog flags on `privileges:select:<entity>` and discloses active RLS visibility-skew risk in `not_proven`; `grain` fails closed (`not_run`, `reason=row_level_security`) when RLS filters the check role without `BYPASSRLS`. Verified with live PostgreSQL 17 integration tests (`tests/test_rls_catalog_pg.py`).
- Add standard-library anytime-valid Safe Testing e-values (`safe_e_value`, `safe_e_log`, `safe_anytime_p`, `min_discordant_for_e_005 = 7`, `underpowered_for_e_005`) using exact Jeffreys Beta(1/2, 1/2) mixture martingales (`math.lgamma`) to `tools/paired_release.py` and `docs/paired-release.md`.
- Add OLAP summarizability classification (`additive_flow`, `semi_additive_stock`, `distributive_extremum`, `atemporal_additive`, `non_additive_or_custom`) and opt-in `--reject-semi-additive` enforcement to `business_contracts.py` / `semantic-preflight`, plus `summarizability_failures` mapping in `grain.py`.
- Add deterministic `function_boundary` scenario (`counterexample.py`, `sxc.py`, `tlp`, `examples/counterexamples/function_boundary-{reference,candidate}.sql`) exercising SQL built-in function boundary arguments (empty/whitespace/quoted/Unicode text, `INT32_MIN`/`INT32_MAX`, signed zero, 18-digit max precision, extreme dates and `NULL`s) while preserving existing scenarios byte-identically.
- Engine/config fingerprints change; rerun operational stages after upgrading. See [release scope and verification](docs/releases/v0.32.0.md).

## [0.31.1] - 2026-11-21

- Add `tools/build_release_zip.py` (standard-library `git archive --format=tar` + `SOURCE_DATE_EPOCH` UTC deterministic ZIP builder, `create_system = 3`, sorted POSIX entries, deflate `-9`) and unit tests (`tests/test_build_release_zip.py`) so release archives reproduce identically across time zones (`TZ=KST-9`, `TZ=UTC0`, `TZ=EST5`).
- Add `tools/check_unicode.py` (standard-library guard against Trojan Source bidirectional overrides/isolates/marks and dangerous `Default_Ignorable` invisible smuggling code points, reporting location and code point only without echoing line text) enforced by `tests/test_check_unicode.py` and the CI hygiene job.
- Document PostgreSQL 17's built-in deterministic `C.UTF-8` collation (`provider = builtin, locale = 'C.UTF-8'`) in `docs/data-rules.md`, `skills/semantic-crosscheck/references/pitfalls.md` and `docs/setup-roles.sql`, and add PostgreSQL 17 integration test `tests/test_collation_builtin_pg.py` verifying code-point order parity with Python `sorted()` and Unicode `upper('é') = 'É'`.
- Expand CI-only workflow, supply-chain, SBOM and code hygiene checks in `.github/workflows/tests.yml` (keeping all 11 required job names and zero new runtime dependencies): SHA-256 verified `rhysd/actionlint` `v1.7.12`, `zizmor==1.32.0`, `pip-audit==2.10.1`, CycloneDX SBOM checks (`cyclonedx-bom==9.0.0` for `requirements/*.txt` and built-in `npm sbom` for the Cube adapter), `complexipy==9.0.0`, `vulture==2.16`, `deptry==0.25.1`, and `ty==0.0.107` expanded from 13 to 41 clean core and tool modules.
- See [release scope and verification](docs/releases/v0.31.1.md).

## [0.31.0] - 2026-11-21

- Add standard-library small-sample paired statistics (`exact_mcnemar_p`, `midp_mcnemar_p`, Newcombe Method 10 paired Wilson 95% `diff_ci_95`, minimum discordant-pair thresholds `5`/`6` and `underpowered_for_*` flags) to `tools/paired_release.py` and experimental-hygiene guidance to `docs/paired-release.md`.
- Remove UTF-8 BOM bytes from three test files (`tests/test_contract_evidence.py`, `tests/test_gold_metadata.py`, `tests/test_shacl_corpus.py`) and add `tools/check_bom.py` enforced by unit tests and CI hygiene.
- Add CI-only `static quality checks` job (`ruff==0.17.6`, `ty==0.0.107` on curated core/tool modules, `sqruff==0.44.0` on `demo/gold/*.sql` via `.sqruff`) and expand unit CI to include Apple Silicon `macos-15` alongside `macos-15-intel` (11 CI jobs total, zero new runtime dependencies).
- Align GitHub repository governance (`main` branch protection, `refs/tags/v*` immutable tag ruleset, Dependabot security updates).
- See [release scope and verification](docs/releases/v0.31.0.md).

## [0.30.0] - 2026-11-19

- Compare a baseline with one added check on identical fixtures and case-attempt budgets. Report newly detected errors, new false positives, lost detections, corrected false positives and inconclusive cases by prior exposure.
- Replay a synthetic inventory example, verify byte-identical receipts, and recalculate the registered release-note counts from individual observations.
- See [release scope and verification](docs/releases/v0.30.0.md).

## [0.29.0] - 2026-11-18

- Show configured measure facets and their evidence in the opening Markdown table and JSON report. Preserve missing, stale and empty evidence as distinct reasons. Existing exit criteria still apply.
- Compare one grouped measure over a UTC date range against independently aggregated raw rows. Detect missing, duplicate and unexpected groups.
- Check whether joined rows multiply a fact quantity. A pair of synthetic Cube views demonstrates a matching total and deliberate overcount.
- See [release scope and verification](docs/releases/v0.29.0.md).

## [0.28.0] - 2026-11-17

- Fix V3 additive arithmetic with bounded exact Decimal summation independent of ambient precision, rounding and traps. Oversized or nonfinite inputs never certify equality.
- Add optional `measure-oracle`: independently authored bounded raw-row SUM/COUNT evaluation versus one Cube measure, with typed filters, freshness checks and count-only results. See [contract](docs/measure-oracle.md).
- Add optional `plan-compare`: declarative synthetic PostgreSQL fixtures compared under EXPLAIN-confirmed different scan plans in one stable read-only snapshot. See [contract](docs/plan-compare.md).
- Both diagnostics stay outside default report authority; no new runtime dependency, automatic reducer or generic SQL equivalence claim. Engine fingerprints change; rerun operational stages after upgrading.
- See [release scope and evidence](docs/releases/v0.28.0.md).

## [0.27.0] - 2026-11-16

Release notes: [docs/releases/v0.27.0.md](docs/releases/v0.27.0.md).

A documented `timestamp`/`timestamptz` pitfall with a PostgreSQL test of its plan dependence, an in-range refresh of
the Cube adapter lockfile that clears six npm advisories without moving the Cube pin, the upstream end-of-support
dates of the minimum runtimes, and a README that moves its reference sections into `docs/reference/`. No engine
behaviour changes.

### Added

- `skills/semantic-crosscheck/references/pitfalls.md`: "Do not compare a `timestamp` column with a `timestamptz`
  value." Across a daylight-saving change the conversion to the session `TimeZone` does not keep the column's order,
  so an index scan and a sequential scan of the same gold query can count different rows. The harness does not set
  `TimeZone` for the gold SQL, so the pitfall asks for the same type on both sides.
  `tests/test_pitfalls_dates_pg.py` builds the quoted example on the integration server (73 rows,
  `America/New_York`: 36 by a sequential scan, 30 by an index scan, 73 under UTC), checks which rows the index scan
  misses, and holds the same-type forms to one answer under both plan settings in both zones.
- README requirements table: a column with the upstream end of support of each minimum version (Python 3.11,
  PostgreSQL 17, Java 11 as Eclipse Temurin 11, Node.js 22) and the page each date was read from, checked on
  2026-11-16. Node.js 22 ends first (2027-04-30); raising the Node.js minimum goes with moving the Cube pin.
- `docs/reference/cli.md` (stages, options, exit codes, optional diagnostics, the business-definition preflight),
  `docs/reference/results.md` (reading results, evidence kinds, a failing run) and `docs/reference/check-ids.md`
  (the check ids): the README's reference sections. Each document starts with a title and a two-sentence
  introduction; the moved text is otherwise unchanged apart from heading levels, relative links, anchors and
  section separator lines.

### Changed

- README: the reference sections moved to `docs/reference/` (1,054 to 770 lines). Each explicit anchor of the
  moved or replaced sections (`#stages`, `#reading-results`, `#evidence-kinds`, `#reading-a-failure`,
  `#check-catalogue`, `#recent-changes`, `#optional-diagnostic-contracts`) and the anchor of the preflight heading
  (`#offline-business-definition-preflight`) keep a short stub that links on, so outside links to them still land.
  The English "Recent changes" prose is replaced by links to this changelog and the release notes.
- `skills/semantic-crosscheck/adapters/cube/package-lock.json`: `npm update body-parser qs joi follow-redirects
  @azure/identity @azure/msal-node fast-xml-parser --package-lock-only --ignore-scripts`, within the declared ranges:
  12 packages changed and 2 added (`is-in-ssh`, `powershell-utils`, both MIT). `npm audit --package-lock-only`
  reports 5 unique advisories instead of 11. The `@cubejs-backend/*` packages stay at 1.8.3; `package.json`, the
  native module pins and the Node.js minimum are unchanged. `tests/test_cube_unit.py` holds the six refreshed
  packages outside the advised ranges and the Cube packages at the pin.
- Tests that read the moved README sections read `docs/reference/`; the document contract tests
  (`tests/test_docs_cli.py`, `tests/test_docs_catalogue.py`, `tests/test_packaging.py`) include the reference
  documents, and `tests/test_docs_readme.py` holds the stubs and every link between the README and those documents.

### Security

- The five remaining npm advisories are three for basic-ftp and one each for elliptic and graphql-scalars. Updating
  every package within its declared range leaves the same five, so clearing them needs a change this release does
  not make (a newer Cube pin or package overrides). The adapter listens on 127.0.0.1 only. `THIRD_PARTY.md` records
  the refresh.

### Upgrading

- The adapter's `package-lock.json` changed, so an adapter installed by v0.26.0 reads as stale until
  `sxc.py cube-install` runs again. The engine fingerprint covers the lockfile and the package version, so `build`,
  `reason`, `cube` and `verify` results written by v0.26.0 are stale (`inputs_changed`); rerun the operational
  stages. Configurations and the Python dependency pins need no edits.

[0.27.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.27.0

## [0.26.0] - 2026-11-15

Release notes: [docs/releases/v0.26.0.md](docs/releases/v0.26.0.md).

Verdict hygiene on early exit-code-2 rejections, Cube child-environment allowlisting, bounded PostgreSQL connect and
HermiT subprocess timeouts, opt-in `doctor` gating in `report`, empty-pass disclosure in `expect`, and packaging and
documentation contract alignment. No runtime dependency or pin changes.

### Added

- Opt-in `doctor` gate in `report`: `[verify] doctor_observation = "disclose" | "require"` (default `"disclose"`) and
  `sxc.py report --require-doctor` require `doctor` to be present, current for the configuration and engine digests,
  and passing before `report` exits 0. Default `"disclose"` keeps existing `report` verdicts unchanged.
- `expect` empty-comparison disclosure: a passing `expect:<gold>[<i>]` case where `expected_rows`, `gold_rows` and
  `cube_rows` are all 0 sets `empty: true` in check `detail` and appends a `not_proven` line in `expect/result.json`.

### Fixed

- Early exit-code-2 CLI rejections (`argparse` parse errors, missing `--config`, and pre-execution argument guards in
  `sxc.py`, `sql-structure`, `semantic-preflight` and `okf`) could leave an earlier `PASS` `result.json` (or
  `report.json` / `report.md`) on disk when callers forgot to check `$?`. `discard_own_verdict` and
  `discard_own_report` now remove a prior own receipt when it is a regular single-link file in an existing non-symlink
  directory, resolves to no input or `--config` path, and decodes as an sxc receipt for that stage, while preserving
  all input-alias and concurrent-writer replacement protections.
- `grain` caught `StageError` under its generic `Exception` handler and returned exit code 1 (`unexpected_error`)
  instead of exit code 3 (`EXIT_ENV`) when the PostgreSQL DSN variable was unset or unreachable. `StageError` now
  propagates with its exit code.
- `expect` suppressed all `config.load` messages behind a generic exit-code-2 string even when `[[gold.expect]]`
  declared no `spec_source`. Standard `config.load` diagnostics now surface when `spec_source` is absent, while
  configs naming `spec_source` keep full path/message suppression.

### Security and runtime hardening

- `cube_run.child_env` replaces its substring-based environment denylist with `INHERITED_ENV_ALLOWLIST` (explicit OS
  path, temp, home and locale variables only), preventing unrelated host tokens or proxy variables from reaching the
  Node.js Cube child process (`SECURITY.md` security policy updated).
- `db.connect` passes a bounded 30-second socket timeout (`CONNECT_TIMEOUT_S = 30`) to `pg8000.native.Connection`, and
  `owl.hermit` bounds the HermiT Java subprocess to 60 seconds (`HERMIT_TIMEOUT_S = 60`), turning `TimeoutExpired` into
  `ReasonerError`.
- `closure_oracle`, `sweep` and `shape_q` quote `naming.closure_table(...)` through `ident.qualified(...)`, matching
  the identifier-quoting contract documented in `SECURITY.md`.

### Packaging, documentation and tests

- `.codex-plugin/plugin.json` `interface.longDescription` is condensed below 1,200 characters (enforced in
  `tests/test_packaging.py`).
- `THIRD_PARTY.md` lists the optional `pglast 7.22` (`GPL-3.0-or-later`, `requirements/sql-structure.txt`) dependency
  in the Python packages table, and `tests/test_packaging.py` checks both `requirements/witness.txt` and
  `requirements/sql-structure.txt` pins.
- Z3-dependent unit tests in `tests/test_constraint_audit.py` and `tests/test_search_extensions.py` skip cleanly when
  `z3-solver` is absent unless `SXC_TEST_FULLSTACK=1` is set (`CONTRIBUTING.md` and `README.md` updated).
- `sxc.py`'s module docstring lists all 21 CLI stages (`okf` and `knowledge-evolution` added), all 21 `commands/*.md`
  files include the Codex `${CLAUDE_PLUGIN_ROOT}` substitution note and plugin-rooted `requirements/` and
  `docs/setup-roles.sql` paths, and `README.md` adds a tag-pinned Claude Code clone/install option. CI and
  `tools/leak_scan.py` (with `.githooks`) enforce these contracts.

### Upgrading

- Engine code changed, so the engine fingerprint changed: `build`, `reason`, `cube` and `verify` results written by
  v0.25.0 are stale (`inputs_changed`); rerun the operational stages after upgrading. Existing configurations and
  dependency pins require no edits.

[0.26.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.26.0

## [0.25.0] - 2026-11-14

Release notes: [docs/releases/v0.25.0.md](docs/releases/v0.25.0.md).

Disclosure of empty comparisons and documentation corrections. Statuses, check ids, exit codes, the verify `evidence`
object, its schema and `evidence.RULE_VERSION` do not change, in either `gold_observation` mode.

### Fixed

- Vacuous passes of three generated checks were silent (a known limitation since 0.23.0). A `shacl:<id>` or
  `shacl:pair:<id>` check where neither pySHACL nor the SQL view flagged a key, a `v5:closure:<h>` check without a
  closure pair in OWL or in SQL and a V3 pair test that passed without comparing a key (`shape_q.compared_no_key`;
  with the modes as they are, an unfiltered test whose together answer held no key) now carry `empty: true` in their
  detail and NOT PROVEN lines. The flag is the key V1 uses for a comparison with no row on either side; for a pair
  test it means that no key of the together answer was compared by value, while the alone answers may hold keys
  (`alone_only_keys`). The lines: one per reason run for the SHACL checks, naming again those whose export held no
  row at all (`group_rows` 0, for a pair check `rows_exported` 0, which counts the run's whole pair export); one for
  the closure check; one per verify run for the pair tests. A line names up to ten checks and counts the rest. A
  non-empty pass and a fail are unchanged.

### Changed

- reason and verify print more NOT PROVEN lines when a comparison is empty, so scripts that count them see more: on
  the clean demo reason prints one more (its three shapes flag no key on clean data), and the whole quick start 19
  instead of 18. `report.md` "## Not proven" and the not_proven count of the `stage:<name>` details include them;
  report's console prints no new line of its own.
- A `v5:defined:<name>` check without members on either side also carries `empty: true`; its line is unchanged.

### Documentation

- data-rules: the `text_quantity` pattern subset was documented as keeping the engines' matches and captures equal.
  It makes Python's `re` and PostgreSQL read the syntax the same way and refuses the constructs where they differ,
  but from the leftmost position where a match starts PostgreSQL takes the longest overall match (PostgreSQL 17
  documentation, 9.7.3.5) and Python the first one its backtracking finds, so the whole match and the captures can
  differ inside the subset (`([0-9]+)(?:[0-9]g)?` on `123g`: capture `12` in PostgreSQL, `123` in Python). Corrected
  in the `compile_subset` and `Pattern` docstrings, docs/data-rules.md (a match-choice item, the semantic contract and
  the "Regex engines" limit), the pitfalls reference and the README limits table, with advice (disjoint neighbouring
  items, or an anchored pattern when the whole text is the match) that is not claimed to remove every difference.
  A difference that changes the rule's output (which rows it flags, or their numerator or divisor) stays a failing
  `rule_xcheck:<id>` and a `not_run` rule (`paths_disagree`), never a pass; one that changes no output leaves the
  verdict the same under either reading. PostgreSQL 17 tests pin both cases, with two controls that agree on the
  same row.
- Gold date windows (pitfalls reference): `col BETWEEN CAST(:from AS date) AND CAST(:to AS date)` is right for a
  `date` column, but on a `timestamp without time zone` column that holds times of day it leaves out the rows after
  midnight of the last day. The reference now gives `col::date BETWEEN ...` or the half-open
  `col >= CAST(:from AS date) AND col < CAST(:to AS date) + 1`, which cover the same whole days as the Cube date
  range.
- docs/releases/v0.25.0.md corrects the v0.22.0 release notes' sentence on regex capture assignment.

### Upgrading

- Engine code changed, so the engine fingerprint changed: build, reason, cube and verify results made with v0.24.0
  are stale (`inputs_changed`); rerun the operational stages after upgrading. No configuration needs editing and no
  dependency changes.

### Not solved

- An `expect` case whose sides are all empty is still not disclosed. A shape whose target is empty while another
  entity of its value group has rows is named as flagging no key, not as having no row to check. The `rows_exported`
  of a `shacl:pair:<id>` check counts the run's whole pair export, so a pair check whose own target is empty is named
  as having no row only when every compared pair entity is empty.

[0.25.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.25.0

## [0.24.0] - 2026-11-13

- Add optional `[verify] mutant_observation = "all"`: bounded observations after the first non-pass and a
  diagnostic-only `verify/mutation-matrix.json`; default first-mode stopping and first-detector report authority
  remain. Errors, partial/budget exhaustion and skipped observations are distinct from detected mismatches.
- Add independently authored duplicate-inner-join and grouped/global integer aggregate fixtures, separate
  Python reference arithmetic, PostgreSQL companion tests and distinguishing wrong variants. Existing
  one-column provenance fixtures remain. No new runtime dependency or CLI stage.
- Pin StrykerJS, Mutation Testing Elements and SPES as conceptual references; no upstream engine/code is bundled.
- Engine/config fingerprints change; rerun operational stages after upgrading. See
  [release scope and evidence](docs/releases/v0.24.0.md).

## [0.23.0] - 2026-11-12

Release notes: [docs/releases/v0.23.0.md](docs/releases/v0.23.0.md).

What a pass means. Every check now has an evidence kind, a passing V4 mutant check says what kind of item detected
the mutant, the parts of measures and hierarchies without authored evidence are named, and a gold query that compared
no row is disclosed. By default this is disclosure: check ids, check counts and exit-code rules do not change (apart
from the new exit 2 for an identifier that ends with a line break, under "Changed"), and statuses change only in the
one suite-order case under "Changed".

### Added

- Evidence kinds (`evidence.py`, docs/design.md section 8, "Evidence kinds"): `authored` (one side is a gold SQL file
  a person wrote, with no generated text in it), `recomputed` (recomputed from source rows by code that imports no
  generator; today only `v3:closure_oracle:<h>`), `generated` (both sides generated from `crosscheck.toml`: every
  other `v3:*` check, and also the OWL closure check `v5:closure:<h>`), `structural` (one side), `mutation` (V4) and
  `unclassified` (no rule names the check; never counted as authored or recomputed). A unit test keeps the table in
  docs/design.md equal to the registry.
- verify: a top-level `evidence` key in `verify/result.json` (only verify writes it): per gold query its kind, the
  generated text found in it, the members it compares and those it uses only in filters, its comparisons, those with
  rows, and per compared member the matched rows whose gold value is not NULL, 0 or empty (`value_rows`); on
  full-scope runs every facet of a measure, hierarchy and `ontology.class_column` with its status (`compared`,
  `detected`, `accepted`, `gap`) and reason (`not_in_model`, `no_values`, `no_rows_compared`, `gold_not_run`,
  `generated_text`, `filter_only`, `no_gold_reads`; a set class column that no entity cube of the model holds is the
  one facet `*.<class_column>`, a `not_in_model` gap); the V1/V2 checks that compared no row; the gold queries whose
  every comparison had zero rows; and the mutant split (`operators_selected`, `operators_not_selected`,
  `killed_authored`, `killed_generated_only`, `unattributed`, `accepted`, `survived`, `not_judged`, `equivalent`,
  `not_applicable`, `generated_only`).
- verify: each V4 check with `killed_by` gains `detection` (`authored`, `generated_only`, `unattributed`, `none`),
  `facet` and `gold_comparing`. `verify/mutation-coverage.json` (still `schema_version` 1) gains `detection` on rows
  with `killed_by` and `kind` on every receipt item.
- verify: not_proven lines for gold SQL that names the output schema, names a generated relation (`<h>_closure`,
  `<h>_cycles`, `v_shape_<id>`, `v_rule_<id>`, `v_rules_subjects`; any rule view is the one item `relation:v_rule_*`,
  never the text that matched; case folds in ASCII only) or contains a generated measure filter clause
  verbatim; for a gold query whose every comparison that ran had zero rows on both sides; and for gaps and kills
  accepted by `verify.accepted_gaps`. In the default mode also for an element whose facets have no authored evidence
  (one line per element, with reasons and the gold queries concerned), for a V4 kill that only a check between
  generated layers made, with a remedy for its operator (for `measure_agg_to_max`: a gold query that aggregates the
  measure over more than one key), and for a kill by an item of no known kind; in require mode the
  `gold_evidence:<element>` checks and the failing V4 checks with their next actions take the place of these three.
- report: with a verify result, a `report.json` `evidence` key (with `mutation_reason`: `not_recorded`,
  `not_included`, `v4_not_run`), a `## Evidence` section in `report.md` before `## Not proven`, and
  `  EVIDENCE  ` console lines after the NOT PROVEN lines (not with `--quiet`): checks by kind, the mutant split, the
  facets without authored evidence, zero-row comparisons, gold SQL with generated text, stages not included. A verify
  result without a readable `evidence` object (for example one written by an earlier release) is shown as "observation not
  recorded", and its V1/V2 checks count as unclassified. Readable also means closed values (reasons, operator names,
  plain ids without spaces or line breaks) and a mutant split that follows from the V4 checks of the same result
  (docs/contract-report.md).
- Configuration (`[verify]`, both part of the configuration hash): `gold_observation` (`"disclose"`, the default, or
  `"require"`) and `accepted_gaps` (a list of elements, facet ids or `v4:<operator>:<target>` ids of this
  configuration; anything else is exit 2).
- Opt-in require mode (`gold_observation = "require"`): a V4 kill whose `detection` is `generated_only` or
  `unattributed` and that `accepted_gaps` does not list is `fail` with that `reason` (`killed_by` kept), or `not_run`
  (`suite_incomplete`) when suite items were left out; on full-scope runs one check `gold_evidence:<element>` per
  measure, hierarchy and `ontology.class_column` (pass, `not_run` when every gap is `gold_not_run` or
  `not_in_model`, else fail with the first gap's reason); a passing `v1:<gold>` of a gold query whose every
  comparison had zero rows becomes `not_run` (`no_rows_compared`), while an `error` or `fail` stays; a not_proven
  line names the operators `verify.mutation_operators` leaves out, and every `gold_evidence:<element>` detail lists
  them. Only ever a pass becomes a fail or `not_run`.
- Unit tests (no database) for these rules, among them `v4_pass_is_not_gold_detection` and the helper
  `evidence.v4_violations`, which fail if a V4 pass can again be read as a gold detection, and
  `tests/test_docs_evidence.py`, which holds README, SKILL.md, docs/design.md and the command documents to the
  registry and the line texts.

### Changed

- A passing `v4:<operator>:<target>` no longer reads as "the gold query detects this". It means that a replayed suite
  item failed against the mutant; the suite also holds V3 items, which compare generated layers. Read `detection`:
  only `authored` means a gold item failed. README, SKILL.md, docs/design.md, the command documents and SECURITY.md
  say so.
- V4 suite order: the items of gold queries whose SQL contains generated text now run after the items of authored
  gold queries (a stable sort). Without such a gold query the order, every V4 status and every `killed_by` are as in
  0.22.1. With one, `killed_by` and V4 statuses can change in the default mode too: another item can be the first to
  fail, or an item that errors twice or the `verify.mutant_max_items` budget can be met first. This goes either way:
  `error` or `not_run` can become `pass`, and `pass` can become `error` or `not_run`; the coverage receipts change
  with it.
- The next action of a surviving V4 mutant reads "no replayed suite item detects this kind of error" instead of "no
  gold query observes this kind of error". The `shape_q.measure_total_sql` docstring no longer calls the V3 total SQL
  independent of the Cube model: it uses the same `cube_gen.where_sql`.
- verify prints more NOT PROVEN lines for most configurations, so scripts that count them see more: on the clean demo
  verify prints 8 instead of 4 (the three `measure_agg_to_max` kills by generated checks only and the facet
  `part+m_firm_open` without authored evidence), and the whole quick start 18 instead of 14. report's console prints
  no new NOT PROVEN line of its own, but `report.md` "## Not proven" and the not_proven count of the `stage:verify`
  detail include verify's new lines. Console parsers should ignore lines that start with `  EVIDENCE  `.
- Configuration: an identifier (gold ids, measure and entity names, the class column and the other names checked
  against `^[a-z_][a-z0-9_]{0,62}$`) or a Cube member of `cube_query` or `map` that ends with a line break is now exit 2
  (`invalid identifier: ...`, `bad Cube member ...`); before, the pattern's `$` let it through.

### Upgrading

- Engine code changed, so the engine fingerprint changed: every earlier build, reason, cube and verify result is
  stale (`inputs_changed`). Rerun the whole pipeline after upgrading.
- No configuration needs editing, unless an identifier or Cube member ends with a line break (above); the default
  mode changes no status apart from the suite-order case above. Build,
  reason and cube outputs, check ids and reports without a verify result are unchanged apart from the engine
  fingerprint (the compatibility goldens hold this).
- No new runtime dependency.

### Not solved

- Gold SQL that is wrong in the same way as `crosscheck.toml` still agrees: authored says who wrote a side, not that
  it is right. Paraphrased copies of generated SQL, generated SQL read through a view the user made, and dynamic SQL
  are not detected.
- Attribution names the first detecting item and its kind only (the suite stops there), and it is exact only for the
  replayed bindings. Facets cover measures, hierarchies, the joins of the generated model and the class column, not
  other entity dimensions; facets without an operator can be compared but never detected. Compared with rows that
  hold values is not "a wrong value would be seen".
- Other vacuous passes (`shacl:<id>` with no keys, `v5:closure:<h>` with no pairs, an unfiltered V3 pair test over
  zero keys) are not disclosed. Measures still have no independent recomputation. `expect`, `data-rules` and the
  diagnostics stay outside report.

[0.23.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.23.0

## [0.22.1] - 2026-11-11

Release notes: [docs/releases/v0.22.1.md](docs/releases/v0.22.1.md).

Documentation corrections and unit tests. No stage, check, option, result format, configuration key or dependency
changes; the only product-code change is the version constant.

### Changed

- README: the title, the purpose and the intended users open the file. The release notes that preceded the title
  are in a "Recent changes" section near the end, their text unchanged. SKILL.md starts with the core description;
  its four release notes are in "Optional offline diagnostics", unchanged.
- README: the "결과 읽기" and "검증 한계" anchors sit above their own headings.
- README: the clean demo prints 14 NOT PROVEN lines, not 13; the breakdown now accounts for all of them.
- README: all 21 slash commands are listed, core pipeline first, each linked to its command document; the stage
  table points to the appendix table that holds the other four stages.
- README: one paragraph on what agreement between the generated layers shows, what the independent evidence is
  (hand-written gold SQL, authored expected rows, the independent closure recomputation), and that existing Cube
  models, ontologies and SHACL files are not inputs.
- README: "실패한 실행 읽기" shows a failing build and report, taken from the compatibility goldens, and how to
  read them.
- README: the `git archive` command that makes the release zip from the tag, and under it a dated record of the
  comparison with the published v0.22.0 asset (2026-11-11, git 2.55.0 on Windows, time zone UTC+9:
  byte-identical). The record is about that one asset and does not change when the command's version changes.
- README and references/config.md: `SXC_DEBUG` is documented for the stages that read it. The diagnostic stages,
  `counterexample --constraint-audit` and `expect` with `spec_source` cases print a fixed reason code only.
- CONTRIBUTING and README: unit tests need `requirements/core.txt` and `requirements/witness.txt`; without
  z3-solver some tests fail or error instead of skipping (CONTRIBUTING gives the count at v0.22.0).
- Plugin manifests: the marketplace entry and the Codex short description say "check" instead of "prove"; the
  Codex long description starts with what the tool is and what a pass means.
- commands/xc-grain.md, commands/xc-shacl-repair.md, commands/xc-expect.md and references/codex.md name example
  files from the plugin root, so the examples resolve from a user's project folder; the grain example writes its
  result to `.sxc-grain` in the working directory.

### Added

- Eight docs and packaging tests pin the above: the command list against `commands/`; manifest and command
  descriptions without "prove", "guarantee" or an unnegated "proof" or "proven" (the word "certify", which the
  data-rules help text uses, is not covered); example paths from the plugin root; anchors above their headings;
  the NOT PROVEN counts in the prose; the failing example against the goldens; the version in the archive
  command; and the dated record under it, which must name a release with a dated changelog entry and must not be
  dated before that release.
- Six unit tests pin fail-closed rules: a result or a stage without any check is `not_run` (exit 1); a relative
  `PATH` entry is never searched for node, npm or java; an entity table outside `source.schemas` is a
  configuration error; in verify a gold query without any binding is `not_run` (`no_binding`) and an empty
  stratum passes only with a `not_proven` line. No database is needed.

The version constant is in a file the engine fingerprint hashes, so the fingerprint changes: rerun operational
stages after upgrading. No other engine code changed, so they produce the same checks and verdicts as 0.22.0.

[0.22.1]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.22.1

## [0.22.0] - 2026-11-09

Release notes: [docs/releases/v0.22.0.md](docs/releases/v0.22.0.md).

### Added

- Optional `data-rules` stage and `/xc-data-rules`: typed rules in a separate file (`[data_rules] file`) with six
  kinds (row, duplicate, mode_outlier, same_signature, stored_metric, text_quantity). Every rule is evaluated twice
  on one READ ONLY REPEATABLE READ snapshot, as compiled PostgreSQL SQL with bound parameters and as an independent
  standard-library Python evaluation of the rows exported in the same transaction. `rule:<id>` reports a verdict
  by severity only when `rule_xcheck:<id>` shows equal outputs; a disagreement leaves the rule `not_run`.
- Authored rule examples (`[[rule.example]]`): small typed rows and the expected output written from the business
  rule, evaluated by both engines without touching tables (`rule_example:<id>`, `common_mode` when both agree but
  differ from the authored rows). Required by default (`require_examples = true`).
- Database lookup relations: with `views = true` (default) build creates `v_rule_<id>` (output rows with `ord`) and
  `v_rules_subjects` (one row per subject key with worst severity, rule count and rule ids); data-rules proves they
  return exactly the agreed rows in canonical order (`rule_lookup:<id>`, `rule_subjects:lookup`).
- Gates and budgets that are never a pass: column types and collations, server encoding, node-key uniqueness,
  NaN and infinities, NULL edge quantities, unbounded heights, long text, `max_export_rows`, `max_rule_rows`.
- `docs/data-rules.md` (rule file, semantic contract, lookups, checks and limits), a clean-room synthetic example
  in `examples/data-rules/`, and data-rule pitfalls in the skill references.

### Changed

- build creates the rule views when configured (`rule_view:<id>`, `rule_subjects:view`); configurations without
  `[data_rules]` produce byte-identical build output, results and reports apart from the engine fingerprint. report
  adds one not_proven line when `[data_rules]` is configured and never reads the data-rules result. expect builds its
  fixture without rule views.

Results keep counts, ids and enums only; no file holds row values. Agreement of the two evaluations does not show
that a rule or its constants are right; authored examples pin only the cases they contain. Engine code changed:
rerun operational stages after upgrading.

[0.22.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.22.0

## [0.21.1] - 2026-11-08

Release notes: [docs/releases/v0.21.1.md](docs/releases/v0.21.1.md).

### Fixed

- Compare canonical selected paths in the contract/report portability tests.
  Windows short temporary names and macOS `/private/var` aliases legitimately
  resolve to a different spelling; a permission-denial test must intercept the
  actual canonical file and assert the injection occurred.
- Retain the production input/output/link guards and evidence semantics. This
  supersedes the tagged v0.21.0 candidate, whose Windows/macOS CI was not green;
  no formal v0.21.0 release assets were published.

The opt-in contract report evidence, separate PostgreSQL structural diagnostic
and independent bag fixtures are described below and in this release's notes.

[0.21.1]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.21.1

## [0.21.0] - 2026-11-08

Release notes: [docs/releases/v0.21.0.md](docs/releases/v0.21.0.md).

### Added

- Explicit paired contract/plan selection for current preflight evidence in
  operational report freshness. Non-opted-in reports retain their behavior;
  changed, missing, mismatched or unsuccessful evidence cannot satisfy the gate.
- Optional offline `sql-structure` and `/xc-sql-structure`, backed by pinned
  PostgreSQL17 pglast rather than regex. Strict bounded structural expectations,
  redacted results and an explicitly unsupported-query path; no DB execution.
- Independently authored synthetic bag/DISTINCT/EXCEPT/EXCEPT ALL expected
  fixtures, PostgreSQL companion tests and a pinned formal-provenance
  counterexample illustrating the difference between annotations and returned rows.

Data Contract CLI/ODCS inform the report evidence boundary, not a full-format
adapter. pglast is optional and separately installed; no parser code is vendored.
No Lean/ProvSQL runtime or company database change is included. Definition or
structure agreement does not establish business truth, SQL equivalence,
authenticated approval or a shared cross-engine MVCC snapshot.

[0.21.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.21.0

## [0.20.0] - 2026-11-06

Release notes: [docs/releases/v0.20.0.md](docs/releases/v0.20.0.md).

### Added

- Optional offline `semantic-preflight` and `/xc-preflight`: compare explicit
  business-definition contracts, existing measure/Gold/Cube declarations and
  structured plans before execution. Missing/ambiguous/candidate selections
  require clarification; complete conflicts fail.
- Bounded verified-byte config/contract/plan capture, strict JSON budgets,
  guarded atomic publication, hash/index-only evidence and a synthetic example.
- Captured-byte `config.loads` shares the unchanged configuration validation.

Review, unit/population/denominator/time and period declarations are authored
assertions, not proof of SQL or answer truth. No DB, model, network or SQL-body
read is performed by this diagnostic. Defaults/dependencies/report authority are
unchanged; contract-to-operational-report binding remains deferred. New engine
code still requires rerunning operational stages after upgrade.

[0.20.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.20.0

## [0.19.1] - 2026-11-05

Release notes: [docs/releases/v0.19.1.md](docs/releases/v0.19.1.md).

### Fixed

- Support macOS's exact `/var` and `/tmp` system temporary-root aliases while
  retaining checks against declared input/output links, user-directory links,
  Windows reparse points and input/output aliases. The original v0.19.0 path
  guard rejected the platform's normal temporary directory before generation.
- Add platform-independent regression probes and retain the full Intel macOS
  Python 3.11/3.13 matrix and strict zero-skip actual-engine integration gates.

### Release scope

This is the formal bundle of the evidence-boundary and opt-in diagnostic
features below. The v0.19.0 annotated tag is preserved, but its macOS boundary
path tests failed and no formal release was published. Its results and archive
checks do not count as v0.19.1 verification.

## [0.19.0] - 2026-11-05

Release notes: [docs/releases/v0.19.0.md](docs/releases/v0.19.0.md).

### Fixed

- Validate saved result envelopes, version/type/status/check IDs and duplicate
  IDs; malformed checks are not silently removed. Invalid optional-stage files
  remain errors even if normal freshness checks also mark them stale.
- Check live SHACL report roots, typed conformance, linked results, cardinality
  and usable generated source/focus structure. Preserve warning/info and valid
  other-group projection semantics, with sanitized errors.

### Added

- Standalone offline `boundary-schema --spec FILE` creates an existing witness-v1
  finite schema from one supported exact integer/numeric/date scalar comparison.
- Explicit `tlp --shrink --max-shrink-steps N` connects structured reduction to
  TLP/NoREC failures. Closed source-bound v2 replay rechecks original, accepted
  steps and final evidence, preserving only the declared discrepancy signature.

Default stages, dependency/runtime pins and operational report authority remain
unchanged. Final-source validation and publication evidence are recorded only
after execution; actual-model effects, company DB verification and general SQL
equivalence are not claimed.

## [0.18.1] - 2026-11-04

Release notes: [docs/releases/v0.18.1.md](docs/releases/v0.18.1.md).

### Fixed

- Select the standard `macos-15-intel` unit runner after hosted macOS arm64
  capacity failures left all four Mac jobs on the v0.18.0 main/tag runs
  cancelled without a runner or executed steps. Linux/Windows latest and Python
  3.11/3.13 retain six unit jobs; strict real-engine integration and hygiene
  retain the eight-job workflow. No skip, gating, step or action-pin change.
- Add a regression contract for that matrix and unchanged strict integration.

### Release scope

This is the first formal release bundle of the boundary fixes documented below
for v0.18.0. That tag remains immutable, but no formal v0.18.0 release was
published after the capacity failure. The only new patch behavior is CI runner
selection; package version metadata and release documentation advance to 0.18.1.
Product behavior and Cube, Jena, PostgreSQL and dependency pins are unchanged.
Mac unit coverage targets macOS 15 Intel (x64); arm64 is not claimed tested.
Actual new-source CI and test totals must be recorded after execution.

## [0.18.0] - 2026-11-04

Release notes: [docs/releases/v0.18.0.md](docs/releases/v0.18.0.md).

### Fixed

- Cube load responses are decoded from raw JSON before duplicate keys can be
  overwritten or fractional numbers rounded. The strict checker policy rejects
  duplicate object keys at every depth and nonfinite constants; fractional
  numbers use exact Decimal values. Invalid JSON, encoding and Decimal parse
  failures become sanitized invalid-response errors.
- Before returning decoded Cube JSON, sum potential fixed-point characters of
  raw Decimal numbers across nested values without formatting or rounding.
  Exceeding the additional `max_response_bytes` character budget produces a
  sanitized response error in load, replay and metadata paths. Zero counts as
  one; other lengths include signs and fractional trailing zeros. Admitted
  values and canonical/RDF/hash representations are unchanged; numeric strings
  and global heap/CPU limits remain outside this guard.
- Gold SQL returned metadata is validated before tuple-to-dictionary conversion:
  invalid or duplicate labels, missing mapped columns even on zero-row results,
  and mismatched row widths are rejected. Distinct extra unmapped columns and
  valid empty results remain allowed.
- Normal and replay Cube loads share a monotonic elapsed acceptance budget across
  polls and final success, and bound successful and HTTP-error source bodies at
  16 MiB by default. Late results are rejected when control returns; this does
  not guarantee hard cancellation of DNS, headers or HTTP framing, or cap total
  heap use. See [Cube HTTP bounds](docs/cube-http.md).

### Compatibility

Previously accepted lossy or malformed answers may now be errors; they cannot
establish equality, a confirmed witness or a mutation kill. Repair the response
or SQL metadata rather than treating an error as a mismatch. The CubeClient
constructor requires a finite positive nonboolean numeric timeout and a positive
nonboolean integer `max_response_bytes` override, which also sets the separate
numeric expansion character allowance. Native metadata JSON/Decimal parse
exceptions remain intact; its numeric-budget rejection is `CubeResponseError`.
Dependency and runtime pins, default stages and report authority are unchanged.
Rerun operational stages after
upgrading; installation does not refresh evidence.

## [0.17.0] - 2026-11-03

Release notes: [docs/releases/v0.17.0.md](docs/releases/v0.17.0.md).

### Fixed

- V3 validates every requested dimension and measure in each Cube response row
  before canonicalization, across totals, additive groups, pair chunks, NULL
  groups and V4 replays. Explicit NULL remains valid; a missing member is an
  invalid response, never a passing baseline or a V4 mutation kill.
- The trusted-SQL lexical gate recognizes quoted and schema-qualified known
  volatile calls while preserving supported relation aliases, column lists and
  literals. Context controls include ONLY, adjacent AS, NOT, qualified OPERATOR,
  VALUES and ROWS FROM. No parser dependency or arbitrary SQL sandbox is added.
- Undated filter-drop and normalization-drop witnesses compare the original and
  mutated generated key/value bags with bidirectional EXCEPT ALL. NULL-to-zero,
  missing keys, cancellation and MIN/MAX changes are classified by exposed
  outputs rather than changed source-row counts. Dated witnesses are unchanged;
  this is current-data observability, not general or future-data equivalence.

## [0.16.0] - 2026-11-02

Release notes: [docs/releases/v0.16.0.md](docs/releases/v0.16.0.md).

### Added

- Per-mutant execution coverage with safe item ids, attempts and explicit unexecuted reasons in
  `verify/mutation-coverage.json` and mutant details. Positive `verify.mutant_max_items` (default 10000)
  bounds logical replay items; budget exhaustion is unjudged (`not_run`, `suite_budget`).
- Optional bounded enumeration of alternative subset-minimal OWL generated-group cores through
  `--explain-max-explanations` (default 1, ceiling 32) and `--explain-max-search-nodes` (default 256,
  ceiling 4096). Shared check/time budgets and explicit partial/complete state preserve the original
  failure, first core and uniqueness fields. No dependency or report authority is added.

### Changed

- V4 replays every eligible bounded V3 pair chunk and its NULL group instead of only the first chunk,
  reusing baseline key partitions in memory. Above `pair_key_budget` it still discloses sampling.
  Early kills retain unexecuted items in the receipt; baseline failures cannot establish survivor verdicts.

## [0.15.0] - 2026-11-01

Release notes: [docs/releases/v0.15.0.md](docs/releases/v0.15.0.md).

### Added

- Optional authored `gold.expect.spec_source` binds opaque source bytes with a
  project-relative path and SHA-256 pin. Missing, changed, blocked or unavailable
  sources stop fixture cases before DB access; completion drift demotes passes.
  Public metadata uses states and hashes only. Legacy unbound cases keep their
  behavior; source equality is not semantic approval. See [scope](docs/knowledge-sources.md).
- The diagnostic `okf` exports explicitly selected metadata or previews a local
  bundle using closed profile `sxc-verification-contract-metadata/v1`, OKF 0.2.
  Preview applies nothing; receipts and raw source/SQL/rows/paths are omitted.
  Integrity is not authenticity. See [profile and bounds](docs/okf.md).
- Standalone `knowledge-evolution` replays the bundled T0-T4 synthetic source
  transitions through actual config/source/fingerprint/report APIs. Its fixed
  26 contracts retain missing observations, restore without case promotion, and
  reject stale synthetic receipts on retirement. No DB, engine or model executes,
  and semantic coverage is not measured. See [offline replay](docs/knowledge-evolution.md).

All three additions are opt-in and outside operational report requirements.
Dependency pins and default pipeline stages remain unchanged.

### Fixed

- Result publication uses a unique exclusively created temporary file instead
  of truncating a fixed `.part` path. Source-bound expectation and OKF error
  paths preserve inputs after observed configuration drift; preview retains
  its validated inventory through final publication.
- Windows junction fixtures are registered only on Windows, preserving real
  junction checks there without introducing unavoidable skips in the strict
  Linux integration runner.

## [0.14.0] - 2026-10-31

Release notes: [docs/releases/v0.14.0.md](docs/releases/v0.14.0.md).

### Fixed

- `CubeClient.load` accepts a Cube `/load` answer only in Cube's load envelope, a JSON object whose `data` is a list
  of row objects. Any other HTTP 2xx answer without an `error` member (an empty object, `results` instead of `data`,
  `data` that is an object or a string, a body or row that is not an object, a body that is not JSON) is an `error`,
  never zero rows: a V1 or V3 check carries `cube=invalid_response` and its next action points at the adapter, while
  a V2 stratum check counts such bindings by type under `errors` (`CubeResponseError`) and keeps the general next
  action, as for its other binding errors. Read as no rows, such an answer passed V1 and V2 vacuously against empty
  gold rows, passed a V3 pair test of at most 2,000 keys (the key cap) over no keys whatever the source data held,
  and counted as a V4 kill against non-empty gold rows; the other malformed JSON answers stopped the verify stage
  with an unexpected exception (in V4 they left the mutant unjudged without the retry). A body that is not JSON was
  already an `error`, but named `JSONDecodeError` or `UnicodeDecodeError`, and a V1 or V3 next action pointed at the
  gold SQL instead of the adapter.
- The Cube rows of a gold query in V1, V2 and their V4 replays must hold every mapped member, as `expect` already
  required: a row without one is an `error` (`MissingMember`; `cube=invalid_response` on a V1 check and an `expect`
  case, counted under `errors` on a V2 check), never a NULL or, under `zero_if_null`, a 0 that could pass. A V4 suite
  item that gets either kind of answer is retried once; when the retry gets one too, the mutant is left unjudged
  (`suite_error`) instead of killed.
- V4 `closure_join_swap` no longer calls an observable mutant equivalent. Its witness compared the measure values at
  the two ends of each closure pair (a missing value counting as 0 for `sum`/`count`), but Cube 1.8.3 aggregates a
  measure reached through the closure's `many_to_one` join over the distinct primary keys of the measure cube in each
  group, so equal values on a fork or diamond still change grouped answers; the measure's `key` is also a public
  dimension, and V1 tells NULL from 0 unless `zero_if_null`. Such a mutant was skipped as "equivalent on this data"
  with no check, which could hide a survivor from V4. The witness now counts the pairs whose two ends join different
  measure rows, which for a model generated from `crosscheck.toml` is 0 only when every query answers the same; such
  mutants are served, and one that survives fails V4. A verify that passed 0.13.0 with `v4:closure_join_swap:<m>`
  listed as equivalent can now fail V4 when no gold query observes the change, for example when only the joined
  measure row changes and the gold queries read only values.

### Added

- `reason --explain-inconsistency` reports `uniqueness` (`unique`, `not_unique` or `not_proven`) for a completed subset-minimal explanation. One extra same-HermiT check per retained group removes only that group from the full generated set, within the existing call cap and deadline, using the intersection-of-justifications criterion of "Union and Intersection of all Justifications" (arXiv 2109.11216). `unique` holds only among explanations over the generated axiom groups; caps, deadlines, worker errors or a repeated `ontology.no_children` value or edge leave it `not_proven` and keep the verified minimality.

### Changed

- A repeated value in `ontology.no_children` is now a configuration error. A repeat generated the same axiom twice and would imitate a second explanation.

## [0.13.0] - 2026-10-29

Release notes: [docs/releases/v0.13.0.md](docs/releases/v0.13.0.md).

### Added

- Optional authored synthetic `shacl-repair` fixtures with real before/after pySHACL, retained-target and immutable-fact obligations, independent normalized report bags and separate edit costs.
- Optional `grain` authored operation/key contracts for undated preaggregate-to-node measures with bounded read-only PostgreSQL key/null/orphan/fanout evidence.
- Optional `reason --explain-inconsistency` bounded same-HermiT generated-axiom explanations, verified subset-minimality only on completed checks and preserved original failures. No new dependencies or default pipeline stages.


All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

### Release compatibility

- Register the Windows Job Object containment test only on Windows; Linux integration still requires zero skipped tests. Platform-specific coverage remains in the corresponding CI jobs.

## [0.12.0] - 2026-10-28

Release notes: [docs/releases/v0.12.0.md](docs/releases/v0.12.0.md).

### Added

- Three independently authored, SHA-bound `expect` row cases in `examples/expect-boundaries/`: a parent
  without stock keeps raw NULL, facts excluded by a filter use an explicitly declared zero policy, and
  identical labels in different regions retain composite result keys. The fixture specification gives
  hand-calculated rows and provenance; temporary-copy mutations test wrong authored rows, a shared wrong
  filter and label-only grouping. Evidence covers these synthetic PostgreSQL 17+ / Cube 1.8.3 cases only,
  separate from operational V1-V5, and runtime errors are never accepted as passes.
- Opt-in `counterexample --constraint-audit FILE` with a strict version 1 manifest binding the original
  constraint bytes, caller-claimed provenance for every source declaration and explicit relaxation selectors.
  The same trusted SQL pair is searched in a declared arm and a projected relaxed arm; a relaxed witness
  must violate the full original constraint profile and be confirmed by PostgreSQL's existing typed bag
  comparison. A declared-domain disagreement is `fail`; an outside-domain disagreement is diagnostic
  `not_run`, and bounded no-witness or incomplete outcomes are also `not_run`. No audit outcome is `pass`;
  none proves equivalence, causal necessity, a false constraint or an actual production defect.
- Separate versioned audit replay binds exact SQL, finite specification, original/projected constraints,
  manifest, selected declarations, arm classification and budgets. Reduction and replay support `rows`
  shrinking only, preserving original finite values, types and minimum/maximum row bounds. Both arms get
  their own search/solver/shrink budgets; their bounded prefixes can differ. Counts/IDs/hashes stay in
  results, while local synthetic replay artifacts may contain synthetic rows. See
  [docs/constraint-audit.md](docs/constraint-audit.md) and [examples/constraint-audit/](examples/constraint-audit/).

Existing defaults, dependency pins, ordinary counterexample formats and operational report verdicts are unchanged.

## [0.11.0] - 2026-10-27

Release notes: [docs/releases/v0.11.0.md](docs/releases/v0.11.0.md).

### Added

- Opt-in `verify.shacl_pairs = true` (default `false`): `reason` translates a shape whose `sql_violation` is
  exactly `t.<a> <op> t.<b>` (`>`, `>=`, `<`, `<=`; no comment, cast, parenthesis, constant, `=` or `<>`, and no
  `path`, `class` or bound on the shape) into a SHACL property-pair shape (`a > b` as `sh:lessThanOrEquals`,
  `a >= b` as `sh:lessThan`, `<` and `<=` with the columns swapped) and adds the separate check
  `shacl:pair:<id>`: pass when pySHACL's focus nodes on a separate pair export equal the keys in `v_shape_<id>`.
  The pair shapes are generated at reason time and pass the generated-shape preflight; `build/shapes.ttl`, its
  comparison and every existing check stay unchanged. Both columns must be of the base types `smallint`,
  `integer`, `bigint` or `numeric` (a domain over them is `column_type`) without NaN or infinities and the target
  keys unique, otherwise the check is `not_run` (`column_type`, `non_finite_values`, `duplicate_keys`), because
  pySHACL 0.40.1 orders NaN and mixed datatypes unlike SHACL and PostgreSQL; while a pair check is `not_run`,
  reason and report cannot pass: change the column type or the data, or set `verify.shacl_pairs = false`. The
  pair rows count against `verify.shacl_max_rows` after the shape export. With the option on and a pair-form
  shape configured, `reason` needs rdflib and pySHACL (exit 3) and a `build/shapes.ttl` that matches the
  configuration (exit 2), even when no other shape is compared. A pass shows agreement on one snapshot, not that
  the rule is right. With the option off nothing changes.
- Opt-in `verify.existence_witness` (default `false`): each sampled or chunked V3 pair test gains a separate
  check `v3w:pair_witness:<member>+<member>`. For every asked key that Cube's together answer holds but an alone
  answer leaves out, PostgreSQL is asked whether the measure has a row satisfying its configured `where_sql` (for
  the closure `qty`, whether the closure table still has the key), binding the texts Cube's equals filter receives:
  once in the key-read REPEATABLE READ snapshot and again after the Cube queries. Keys without such rows and with
  an empty (NULL) together value pass (`absent_no_facts`); keys with rows in both reads fail (`absent_with_facts`),
  as do keys without rows but with a non-empty together value (`witness_value_mismatch`); when no key fails, a key
  missing from the together answer, a failed cast, another failed statement (`witness_error`), a change between the
  two reads or a member no configuration measure backs (`not_witnessed`) leaves the check `not_run`
  (`witness_incomplete`), since a failing key takes precedence, and a witnessed pair test that is an `error` after
  its key read leaves it `not_run` (`pair_error`). Details hold counts only: `asked_keys`, `incomplete_keys`,
  `undecided_keys` and `together_absent` count keys, the other labels count absences (one per key and measure an
  alone answer left out). The pair test's own status, detail (the chunked `elapsed_ms` leaves the witness reads
  out), D95 bound and V4 role are unchanged, also when the witness's statements or connection fail; the unfiltered
  path at or below 2,000 keys gets no witness, not even when it errors, and V4 replays do not run it. The witness
  shares the configuration's filters with the measure cubes and reads only the keys an alone answer left out, so a
  pass shows that those keys have no qualifying row under the same filters; keys an alone answer holds are not
  witnessed, and data completeness is not shown. With the option off every output is unchanged.

### Changed

- `shacl-corpus --w3c-suite` profile: `sh:lessThan` and `sh:lessThanOrEquals` with an IRI value on property
  shapes (the parameters `verify.shacl_pairs` generates). On the pinned suite `core/property/lessThan-001`,
  `lessThan-002` and `lessThanOrEquals-001` are now in profile (9 of 98 instead of 6), and pySHACL 0.40.1 and
  Apache Jena 6.2.0 both match their expected reports (observed 2026-10-26). No option controls this change: it
  changes the stage's default result on the pinned suite (six more passing checks); it still cannot pass as a
  whole.

## [0.10.0] - 2026-10-25

Release notes: [docs/releases/v0.10.0.md](docs/releases/v0.10.0.md).

### Fixed

- Sampled V3 pair tests and V4 replay require every requested key in the together and every alone response.
  Confirmed disagreements still fail; otherwise missing answers are `not_run` (`keys_not_answered`). Incomplete
  samples do not claim a D95 bound or describe requested keys as compared. Chunked tests now apply the same
  coverage guard to missing alone rows, including NULL-valued measures.

### Added

- Generated SHACL preflight `shacl:meta:generated` in `reason`, once before source export, using the pinned
  pySHACL shacl-shacl syntax subset without logging invalid-shape reports. Failure blocks SHACL comparisons,
  while independent OWL can proceed. This is not a proof of complete syntax or business-rule correctness.
- Optional `tlp --oracle norec`: bounded, independently evaluated WHERE-count and CASE/SUM-count consistency,
  restricted to `count(*)`, with full-row diagnostic stability checks, strict counts and oracle-bound replay.
  Default TLP and existing TLP artifacts remain compatible. This remains separate from operational V1-V5.

These changes alter the existing engine digest; rerun build, reason, cube, verify and report after upgrading.

## [0.9.0] - 2026-10-24

Release notes: [docs/releases/v0.9.0.md](docs/releases/v0.9.0.md).

### Added

- `verify.pair_key_budget` (default 2000, at least 2000): a V3 pair test with more keys than the
  2,000-key cap and no more than the budget compares every key in the baseline run. The key count and
  every non-NULL key are read in md5 order in one REPEATABLE READ snapshot (one statement; every key is
  held in memory) and compared in consecutive chunks of 2,000 keys through the existing filtered
  queries, plus the NULL key group through a `notSet` filter, which the sample left out. A mismatch in
  any chunk or in the NULL key group fails the test, a query error in any of them makes it an error, and
  keys missing from Cube's together answers make it `not_run` (`keys_not_answered`), never a pass. The
  detail says `mode = "chunked"` with `chunks`, `compared_keys`, `answered_keys`, `total_keys`,
  `null_key_group` and `elapsed_ms`, without sample or d95 fields, and not proven states that each Cube
  query reads its own snapshot, shared with no other query and not with SQL. Above the budget the sample
  and its d95 bound stay and not proven names the budget; a sampled not proven line now also says that
  a sample never compares the NULL key group. V4 still replays the 2,000-key sample (the first chunk).
  The default keeps the previous comparison.
- Literal expected-row oracle for a gold SQL and a configuration that share one mistake: optional
  `[[gold.expect]]` cases on a `[[gold]]` entry (`source` `authored` with a `spec` location, or `captured`;
  `params`, `rows` with `{ null = true }` for NULL, `partial`, an optional `fixture_sha256` pin) and a new `expect`
  stage. It reads the operational configuration but runs build, cube, the gold SQL and Cube only on a dedicated
  fixture database the user loaded (`--dsn-env`, default `SXC_EXPECT_DSN`, with explicit `--allow-fixture-database`)
  and never runs fixture SQL. A fixture DSN is refused when it equals, or names the same host, port and database as,
  an operational DSN variable set in this environment; another name for the same server is not detected, so the
  fixture must be a dedicated database (not proven names the unset ones). `expect:<gold>[<i>]` passes only when both
  sides equal the expected rows; agreeing sides that differ from them fail as `common_mode` (authored) or
  `regression` (captured), a disagreement as `gold_mismatch`, `cube_mismatch` or `both_mismatch`; a case whose
  pinned `fixture_sha256` differs is `not_run` (`fixture_mismatch`). The digest orders the row text by
  `COLLATE "C"` and fixes TimeZone, DateStyle, IntervalStyle, extra_float_digits, bytea_output and lc_monetary,
  so a pin depends on the rows and the column types (and on the database encoding for text outside ASCII), not
  on the database's default collation or session settings. `expect:fixture` compares digests of the fixture
  taken before the build and around the cases while a second session holds SHARE locks on its source and closure
  tables when they can be taken (not, for example, when the role lacks UPDATE, DELETE, TRUNCATE or MAINTAIN, or a
  conflicting lock outlasts `source.statement_timeout_ms`; then `locked: false` and a not proven line says so).
  The build objects stay in the fixture database's output schema (no cleanup; the next run rebuilds them; all
  cases share that database). Captured passes are
  regression evidence only. The result stays out of `report` and operational V1-V5 coverage; editing a case changes
  `crosscheck.toml`, so `report` needs the operational stages rerun. Example: `examples/expect/`.
- `shacl-corpus --w3c-suite [DIR]` (or `SXC_W3C_SHACL_SUITE` with a bare `--w3c-suite`) compares pySHACL and Apache Jena
  with the expected reports of the W3C SHACL core test suite instead of the fixed corpus. Only approved `sht:Validate`
  entries inside the sxc profile run (the components and severities sxc's exporter emits: `sh:class` and the three
  numeric bounds, one Violation or Warning severity, on IRI focus nodes with no path or one IRI path); every other
  entry is `not_run` with a reason id. Check ids are `w3c:<engine>:<case>`. The engines validate the suite's own
  graphs, so this mode does not exercise sxc's exporter and complements the fixed corpus (run both). The suite is
  pinned at w3c/data-shapes `1dfcd9f` by a digest over the files read; an unpinned suite runs no engine unless
  `--allow-unpinned-suite`, which adds a `not_run` `w3c:suite` check, so the W3C mode never passes as a whole. On the
  pinned suite both engines matched all 6 in-profile cases (pySHACL 0.40.1 and Apache Jena 6.2.0, 2026-10-24).
- The integration CI job fetches the pinned suite tarball, verifies its SHA-256 and the content digest, and runs the
  W3C subset; the suite is read at test time under the W3C Software and Document License and never vendored.

## [0.8.0] - 2026-10-23

Release notes: [docs/releases/v0.8.0.md](docs/releases/v0.8.0.md).

### Added

- Optional standalone `cube-replay` runs the existing synthetic mutation templates through actual compiled original/mutant Cube models and independently authored gold SQL. It requires a dedicated test DSN and explicit private-schema write opt-in; it does not promote real-data V4 coverage.
- Optional `tlp` checks bounded nonrecursive trusted SQL through true/false/NULL partitions, exact COUNT/SUM and multiset comparisons, including strict generated-fixture replay and observable input stability checks.
- Optional `shacl-corpus` compares independently specified nonrecursive reports with pySHACL and separately installed Apache Jena. Missing/malformed/partial engines cannot pass; the operational reason stage is unchanged.

## [0.7.0] - 2026-10-21

Release notes: [docs/releases/v0.7.0.md](docs/releases/v0.7.0.md).

### Added

- Opt-in two-query `--shrink-strategy structured`: shared-budget single-row reduction, reverse
  foreign-key dependency group deletion and finite-rank non-key value simplification. Every accepted
  trial preserves the declared integrity domain and actual SQL disagreement. Version 2 fixtures
  bind the original synthetic input and validated transformation trace; legacy row-only replay remains.
- `--witness-schema FILE`: a strict version 1 declaration of typed finite domains and row bounds,
  with optional existing integrity profiles. Optional pinned Z3 generates models within
  `--solver-timeout-ms`; PostgreSQL still compares both queries. Missing solver, bounded UNSAT,
  unknown, timeout or no disagreement is never a correctness or equivalence proof.

### Fixed

- Validate numeric range with exact `Decimal.copy_abs()` so valid 29..38-digit declared
  boundaries are not rejected by a caller's lower-precision Decimal context.
- The Windows descendant cleanup/handle-leak regression triggers cleanup after the real
  child reports readiness; its separate actual deadline test remains unchanged.

## [0.6.0] - 2026-10-20

Release notes: [docs/releases/v0.6.0.md](docs/releases/v0.6.0.md).

### Added

- counterexample: `--metamorphic-sql` gains `--scenario bom_exhaustive`, a bounded-exhaustive enumeration of
  every connected acyclic BOM with 2-4 parts, 1-5 `bom_line` rows, at most 2 rows per (parent, child) pair and
  `qty_per` in {1, 2} (1,743 isomorphism classes x 2 label placements = 3,486 cases). The new check
  `counterexample:metamorphic:oracle` compares every case's answer exactly with the independent closure-oracle
  fold (`closure_oracle.expected_quantities`). It passes only when every admissible case of the enumeration was
  compared (with `--constraints`, inadmissible cases are counted and noted in `not_proven`). No check passes
  partially: at the first failure and in a one-case replay the failed checks are `fail` and the others `not_run`;
  a resource bound in an original answer makes every check `not_run`; one hit only in a relation's own transform,
  transformed answer or comparison makes only that relation `not_run`. `--max-examples` must be omitted or cover
  every case. The scenario is rejected outside `--metamorphic-sql`. A `UNION` closure now fails deterministically
  (case 4), while with seed 7 the seeded `bom_diamond` run sees it in only 6 of its 64 default cases (method after
  Marinov et al., 2003).

### Changed

- The V3 independent closure oracle now verifies `on_cycle = "report"` hierarchies instead of reporting them
  `not_run`: an iterative Tarjan search (charged to the operation budget) removes every logical edge inside a
  strongly connected component, self-loops included, then folds the rest exactly. `dropped_cycle_edges` and
  `cycle_nodes` are recorded for information only, a pass that removed edges is listed in `not_proven`, and a
  cycle left after removal is an `error` (`scc_removal_left_cycle`). The `cycle_not_supported` reason is gone. The
  configuration still accepts only `error` and `report`; called directly, the oracle answers any other `on_cycle`
  value with `not_run` (`unsupported_on_cycle`), whatever the graph.
- reason now compares shapes that combine `class` with bounds against their SQL view through SHACL. The node shape
  has two property shapes: `sh:class` on the column predicate and the bounds on a new value predicate
  `<entity>.<column>/value`, which carries the same column value as a literal. A row flagged by either property
  shape counts for the shape. Only `sql_violation` shapes remain checked only in SQL. `build/shapes.ttl` changes
  for configurations with such shapes, and the engine fingerprint changes: rerun the whole pipeline (`build` first, then
  `reason`, `cube` and `verify`); earlier results are reported stale. These shapes are now exported, so their target and class-entity rows count against
  `verify.shacl_max_rows`, and next to a bound-only shape on the same column (or a class shape naming another
  entity) such a shape opens an extra value group that exports its target rows again. An unchanged configuration
  can therefore exceed the limit, which leaves every `shacl:<id>` check `not_run` (`resource_limit`): check the
  reported row count after upgrading, or raise `verify.shacl_max_rows`.

## [0.5.0] - 2026-10-19

Release notes: [docs/releases/v0.5.0.md](docs/releases/v0.5.0.md).

### Added

- A bounded V3 independent closure oracle reads raw edges and the stored closure in one read-only
  REPEATABLE READ snapshot. Python exact arithmetic checks quantities, logical path counts and depth
  bounds without reusing the generated closure SQL. Unsupported inputs and resource limits are
  explicitly not run; duplicate BOM lines follow the existing summed-edge contract, with path counts
  over logical edges. Error-mode cycles and an exceeded configured maximum depth fail.
- Operator-directed synthetic SQL fixtures through `counterexample --mutation-operator`, supporting
  all nine V4 operator names, optional independent `--gold-sql`, integrity-constrained shrinking and
  hash-bound replay. Gold observation requires original/gold agreement and mutant/gold disagreement. A
  synthetic disagreement does not change a real-data V4 verdict or prove a Cube runtime defect.
- Opt-in `reason --synthetic-witnesses` exercises configured OWL definitions on small, independently
  specified graphs and compares HermiT and the SQL translation with expected memberships. These
  checks preserve real-data vacuity disclosures and OWL's open-world semantics.

## [0.4.0] - 2026-10-18

Release notes: [docs/releases/v0.4.0.md](docs/releases/v0.4.0.md).

### Added

- V3 `additive` tests now cover every sum/count measure (configuration measures and the closure's
  `qty`/`pairs`) grouped by `ontology.class_column` on every cube that Cube joins through
  many_to_one / one_to_one steps only (4 new checks in the demo, 42 -> 46). Each test also compares
  Cube's NULL group with independent SQL over the measure source; a mismatch fails. The SQL follows
  the cube Cube roots the query at: from the measure's cube (the closure ends) an anti-join, rows
  without a dimension row with a class; from the dimension's cube (a node cube's one_to_one join to
  its measure cube) only the matched rows without a class, as Cube drops the measure rows without a
  node row (they fail the sum unless they add up to 0, and are counted as `orphan_rows`). Join
  paths with a one_to_many or unknown step get no test and are listed in not_proven as not
  applicable (aggregation-consistency errors, HILDA 2023, arXiv 2307.00417).
- Sampled V3 pair tests report their 95% detection bound: the detail gains `d95_keys` and `d95_rate`
  (zero-acceptance hypergeometric sampling, computed exactly), and the not_proven line keeps
  "compared 2000 of N keys" and appends the bound and its independence assumption. A V4 mutant that
  survives a suite replaying a sampled pair test carries `sample_blind_possible` and `sampled_items`;
  no status changes.
- `counterexample --metamorphic-sql FILE` checks one trusted closure SQL (columns ancestor,
  descendant, qty) over seeded bom_diamond fixtures against four BOM metamorphic relations without a
  gold query: `mr1_unfold`, `mr2_scale`, `mr3_disjoint`, `mr4_unit_node`. Comparison is exact decimal,
  vacuous relations are `not_run`, and a violation fails with exit 1 and writes a replayable
  `fixture.json` (format `sxc-synthetic-metamorphic`). `--constraints` is supported. The principle
  follows EDC (PACMMOD 3(6), 2025); no code is borrowed.
- `cube:meta` records `cube_version` and `sql_planner` on every outcome, and the selected-Cube
  runtime component carries them when `source.runtime_evidence = true`.

### Changed

- The Cube child always gets `CUBEJS_TESSERACT_SQL_PLANNER=true`; an inherited value, including
  `false` for the legacy planner, is dropped with every other `CUBEJS_*` variable. The Cube pin stays
  at 1.8.3 (GHSA-cfx6-94gc-h774, a legacy-planner SQL injection published 2026-09-21, affected 1.7.x
  and earlier only). `report` treats a cube result that recorded another Cube version or planner
  (`cube_runtime_changed`), or none (`cube_runtime_missing`, e.g. results from 0.3.0), as stale;
  verify follows as a stale dependency. Rerun cube and verify after upgrading.
- reason: shapes on the same column that need different RDF value kinds (a class shape and a bound
  shape, or class shapes naming different entities) are no longer skipped as `shared_path`. Each shape
  goes, in configuration order, to the first value group in which its column carries no other kind of
  value: `main` holds every shape that needs no split, so a configuration without such a column (the
  demo included) exports one graph with the same rows as 0.3.0, and only a colliding shape opens an
  extra group (`extra:1`, `extra:2`, ... in the order they are opened). All groups are exported in the
  same READ ONLY REPEATABLE READ snapshot and validated with the same shapes graph.
  `verify.shacl_max_rows` limits the sum of the rows over all groups (an extra group adds the rows it
  exports again), so a configuration with a shared column near the limit can become `not_run`
  (`resource_limit`) where those shapes were skipped before. If validating one group fails (pySHACL
  returns no results graph or raises any exception), only that group's shapes are `error`
  (`validation_failure`, with a type name only). `shacl:<id>` details gain `value_group` and
  `group_rows`; `shacl_check.export_graph` is replaced by `export_graphs`. `class_and_bounds` remains
  SQL-only.
- The `v3:additive` detail gains `null_group_equal`, `null_group_rows` and `orphan_rows`; a test passes
  only when the groups add up and the NULL groups agree.
- `counterexample`: `--reference-sql` and `--candidate-sql` are enforced by the stage (still exit 2,
  now with a result.json), and the default `--scenario` depends on the mode (nulls, or bom_diamond
  with `--metamorphic-sql`).

### Fixed

- SQL reads that one check combines from several statements share one snapshot: the V3 pair-test key
  count and key sample, and the information_schema reads the cube stage builds the model from, run in
  one READ ONLY REPEATABLE READ transaction (`db.read_only(..., isolation="repeatable read")`).
  Single-statement reads keep READ COMMITTED. Cube sessions and stage boundaries still have no shared
  snapshot and rely on the data_revision contract.

## [0.3.0] - 2026-10-17

Release notes: [docs/releases/v0.3.0.md](docs/releases/v0.3.0.md).

### Added

- Optional `counterexample --constraints FILE` profiles enforce the declared PK, UNIQUE, NOT NULL,
  MATCH SIMPLE FK and allowlisted CHECK domain before SQL and during every row-deletion trial.
  Replay binds the exact profile bytes and mode. Minimality covers admissible single-row deletions
  only; a search with no valid generated cases remains `not_run`.
- Optional `source.runtime_evidence = true` binds the actual PostgreSQL endpoints/settings,
  Node/Java versions, used HermiT JAR and selected Cube installation at stage boundaries and report.
  Missing, failed or changed runtime evidence prevents reuse of prior PASS results. The default is
  off and performs no new runtime probes; enabling it requires the complete pipeline runtime.
- Actual full-stack runtime CI exercises an opted-in clean pipeline and changed, unavailable and
  missing runtime evidence. Platform-specific process cleanup coverage is registered on the
  applicable OS, preserving the integration job's zero-skip requirement.

## [0.2.0] - 2026-10-16

Release notes: [docs/releases/v0.2.0.md](docs/releases/v0.2.0.md).

### Added

- Optional synthetic SQL counterexample generation, bounded row-deletion shrinking and hash-bound
  replay. NULL, join fan-out, BOM diamond and date-boundary scenarios run in read-only PostgreSQL
  transactions. Bounded agreement is not a proof; query errors are never mismatch witnesses.
- Optional data-revision SQL probes bind stage evidence to hashed source revisions. Reports reject
  missing or changed bindings and changed engine/probe inputs. Legacy configurations explicitly
  report unbound data freshness without a database probe. No common cross-session snapshot is claimed.
- Forty-nine tests cover the new counterexample and provenance capabilities, bringing the suite to
  562 tests. The local PostgreSQL baseline completed 539 with 23 optional-engine skips; this is not
  an all-engines CI result. Release-commit public CI evidence is recorded separately.

### Changed

- Evidence fingerprints include the harness/adapter inputs and selected Python runtime/dependency
  metadata. Results without current fingerprints must be regenerated after upgrading. Actual
  PostgreSQL, Java and Node.js runtime versions are not covered by this engine fingerprint.

## [0.1.1] - 2026-10-14

Release notes: [docs/releases/v0.1.1.md](docs/releases/v0.1.1.md).

### Fixed

- A selected SHACL or OWL check exceeding its resource limit now leaves explicit `not_run` checks, so
  neither `reason` nor the full `report` can pass when only one engine was skipped. The next action
  directs the user to review the limits and rerun reasoning.
- Numeric canonicalisation preserves every decimal digit independently of the active Decimal context;
  distinct high-precision values and numeric keys no longer compare equal through rounding.
- Unknown option keys in entities, ontology definitions and gold parameter specifications stop with
  a configuration error instead of silently dropping a rule. User-defined mapping keys remain supported.

### Changed

- Integration CI fetches the full history and fails if any test is skipped or no tests run.
- Release document checks cover every published version, including this patch release.

## [0.1.0] - 2026-10-14

First release. Release notes: [docs/releases/v0.1.0.md](docs/releases/v0.1.0.md).

### Added

- `sxc.py` with the stages `doctor`, `demo`, `build`, `reason`, `cube`, `verify`, `report` and
  `cube-install`, one `result.json` per stage (counts and ids only, fail-closed status, `not_run` never a
  pass, `not_proven`, `next_safe_action`) and exit codes 0 pass, 1 a check failed or did not run,
  2 configuration or usage error, 3 environment missing. An explicit `--config` must exist; results are
  written atomically and the previous result is removed before a stage runs; new output directories get a
  `.gitignore` of `*`; `SXC_DEBUG=1` prints tracebacks for local debugging.
- `crosscheck.toml` version 1 as the single source of truth: entities, hierarchies, shapes, measures,
  ontology, Cube, verification and gold queries, validated before any stage works (unknown keys,
  credential keys in `[source]` and `[cube]`, DSNs in the `*_dsn_env` keys and out-of-range numbers are
  configuration errors).
- `doctor`: Python, pg8000, the check-role DSN, PostgreSQL 17, `privileges:temporary`,
  `privileges:select:<entity>`, `privileges:no_write:<entity>` (write privileges, TRIGGER, table and
  schema ownership, CREATE on the schema), `output_schema`, and the optional reason and Cube components,
  with install hints that work from any directory.
- PostgreSQL 17 hierarchy closure built level by level (exact path counts and summed path-product
  quantities without enumerating paths), cycle examples with the `CYCLE` clause, and
  `MERGE ... WHEN NOT MATCHED BY SOURCE ... RETURNING merge_action()` followed by an equality proof;
  concurrent builds of one output schema wait for each other.
- Data rules as SQL violation views and generated SHACL shapes; `reason` compares pySHACL with SQL per
  shape (shapes without a separate SHACL form are reported as not proven) and checks an OWL ontology
  with HermiT (consistency, transitive closure, defined classes).
- Cube 1.8.3 adapter installed with `npm ci --ignore-scripts` from a committed lockfile and a size- and
  SHA-256-pinned native module (Node.js 22 or later; glibc checked on Linux); generated Cube model with
  metadata and gold-member checks; read-only, time-limited Cube sessions on 127.0.0.1 with a per-run API
  secret, a scrubbed child environment, proxy-free client requests and redacted adapter logs
  (`SXC_CUBE_DEBUG=1` for full local error text).
- `verify`: V1 strict compare and V2 strata sweep in the form of each column's Cube member type, V3 query
  shapes (totals, additivity, measure pairs, sampled above 2,000 keys) and V4 mutation tests with witness
  queries for equivalent mutants, where only a failing suite item kills a mutant; `--only` and `--gold`
  leave `scope:*` checks so a narrowed run never passes.
- `report` with `report.md` and `report.json`: statuses recomputed from the checks, required stages,
  stale and missing stages counted as not run.
- Synthetic parts / BOM / orders / stock demo with `clean` and `dirty` variants that can be reloaded at
  any time, and `expected.json` reference numbers from an independent Python implementation that name the
  check showing each planted defect.
- TLS for the Python stages and the Cube child following the DSN's `sslmode` (`verify-ca` and
  `verify-full` verify the server certificate).
- Claude Code plugin (`/xc-*` commands and a skill), Codex plugin and marketplace manifests.
- `tools/leak_scan.py` (secrets, e-mail addresses outside `tools/leak-allow.txt`, a private deny-list,
  encoded and compressed content, history, path and ref names) and git hooks in `.githooks/` for commits
  and pushes.
- Documentation: README, design document (`docs/design.md`), configuration reference, pitfalls, Codex
  usage, security policy, third-party licences, release notes and a roles template for psql
  (`docs/setup-roles.sql`).
- CI: unit tests on Linux, Windows and macOS with Python 3.11 and 3.13; integration tests against a
  PostgreSQL 17 service with Java 21 and Node.js 22, after `docs/setup-roles.sql` is run with psql,
  followed by the clean and dirty demo end to end through the command line; whitespace check and a leak
  scan of the working tree and the whole history.

[0.9.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.9.0
[0.8.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.8.0
[0.7.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.7.0
[0.6.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.6.0
[0.5.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.5.0
[0.4.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.4.0
[0.3.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.3.0
[0.2.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.2.0
[0.1.1]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.1.1
[0.1.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.1.0

[0.10.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.10.0
[0.12.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.12.0
[0.11.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.11.0

[0.13.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.13.0
[0.15.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.15.0
[0.14.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.14.0
[0.16.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.16.0
[0.17.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.17.0
[0.18.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.18.0
[0.18.1]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.18.1

[0.19.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.19.0

[0.19.1]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.19.1

[0.24.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.24.0

[0.28.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.28.0

[0.29.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.29.0

[0.30.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.30.0

[0.31.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.31.0

[0.31.1]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.31.1

[0.32.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.32.0

[0.33.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.33.0

[0.34.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.34.0

[0.35.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.35.0

[0.36.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.36.0

[0.37.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.37.0

[0.38.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.38.0

[0.51.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.51.0
[0.60.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.60.0
[0.59.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.59.0
[0.58.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.58.0
[0.57.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.57.0
[0.56.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.56.0
[0.55.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.55.0
[0.54.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.54.0
[0.53.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.53.0
[0.52.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.52.0
[0.50.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.50.0
[0.49.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.49.0
[0.48.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.48.0
[0.47.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.47.0
[0.46.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.46.0
[0.45.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.45.0
[0.44.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.44.0
[0.43.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.43.0
[0.42.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.42.0
[0.41.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.41.0
[0.40.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.40.0
[0.39.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.39.0
[0.61.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.61.0
[0.62.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.62.0
[0.63.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.63.0
[0.65.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.65.0
[0.64.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.64.0

[0.66.0]: https://github.com/Technoetic/semantic-crosscheck/releases/tag/v0.66.0
