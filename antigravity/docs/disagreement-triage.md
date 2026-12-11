# Not-applicable layers and three-way disagreement separation (v0.45.0–v0.49.0)

Two rules that say *why* two layers disagree, not just *that* they do. Both
live in `semantic_crosscheck/disagreement.py`, a pure-stdlib module that
imports no generator, so a diagnostic can use them without weakening its
independence boundary.

The vocabulary follows BioQ's `/whereis` contract, where a layer that cannot
address a question is neither a hit nor a miss. The arithmetic follows the
three-cornered-hat method used in astronomy to calibrate instruments against
each other when no instrument is the reference (Survey of Surveys, arXiv
[2110.09316](https://arxiv.org/abs/2110.09316); the same idea underlies
arXiv [1309.7129](https://arxiv.org/abs/1309.7129)).

## 1. Six layer statuses, and which of them count

| Status | Means |
|---|---|
| `hit` | The layer answered and carries the thing asked about. |
| `miss` | The layer was searched and does not carry it. |
| `not_applicable` | The layer cannot address this kind of check at all, and mounting or retrying will not change that. |
| `unavailable` | The layer could not be read (not loaded, off, not mounted). |
| `timeout` | The layer was asked and did not answer in time. |
| `error` | The layer answered with an error. |

Only `hit` and `miss` are **applicable**. Absence is proven only when every
applicable layer answered `miss` and no layer failed to look:

```python
from semantic_crosscheck import disagreement

employment = disagreement.layer_employment({"layers": {"a": "miss", "b": "not_applicable", "c": "timeout"}})
employment["applicable"]              # 1 — b cannot address it, c never looked
disagreement.absence_is_proven(employment)      # False
disagreement.not_applicable_caveats(employment) # ['layers_cannot_address_check', 'layers_timed_out']
```

`absence_is_proven` returns `None` when it cannot be decided (no layer, or only
inapplicable ones). A single `hit` makes it `False`: the thing is there, so it
is not absent. Labels are counted; caller-chosen layer names never appear in
the record.

## 2. Three-cornered hat: which source is off

With three or more sources carrying the same quantity, each source's residual
against the mean of the others separates a source that carries its own bias
from sources that merely disagree with one another. `three_cornered_hat`
returns counts and one of four labels:

| `error_kind` | Means |
|---|---|
| `unambiguous` | Exactly one source is separated while the others agree among themselves. |
| `mutual` | Some source is separated, but the split is not one-against-the-rest. |
| `unresolved` | No source is separated, or there are too few sources. |
| `source_isolated` / `reference_isolated` | Reserved for a caller that names the two sides itself (`error_separation`). |

```python
disagreement.three_cornered_hat({"a": 20.0, "b": 10.03, "c": 9.97})["error_kind"]  # 'unambiguous'
disagreement.three_cornered_hat({"a": 10.0, "b": 10.1, "c": 9.9})["error_kind"]    # 'mutual'
```

With only two sources the method cannot decide, and says so:
`error_separation(1.0, 2.0)` returns `mutual` with `third_used: false`. Give
it a third value and it reports `unambiguous` when the third source agrees with
exactly one side.

Values are consumed, never returned. A record carries `sources`,
`residuals_compared`, `isolated_sources`, `error_kind` and `reason` — never a
label, amount, key or SQL text.

## 3. Uncertainty-weighted reading: is the gap larger than the errors

`three_cornered_hat` compares sources with one relative tolerance for all of
them, so a source with a large error is condemned for a gap its own error
already explains. `three_cornered_hat_weighted` reads each source's declared
uncertainty and judges the gap in sigma:

```python
disagreement.three_cornered_hat_weighted(
    {"a": 10.0, "b": 10.0, "c": 13.0}, {"a": 0.1, "b": 0.1, "c": 1.2}
)["error_kind"]                                                                   # 'unresolved'
disagreement.three_cornered_hat_weighted(
    {"a": 10.0, "b": 10.0, "c": 13.0}, {"a": 0.1, "b": 0.1, "c": 0.1}
)["error_kind"]                                                                   # 'unambiguous'
```

The reference for each source is the inverse-variance mean of the others, and
the residual is divided by `sqrt(sigma_i^2 + sigma_ref^2)`, so `rel_tol` is
**in sigma** (default `3.0`), not a fraction. The caller declares the scale
(`scale="absolute"` in the value's unit, or `"relative"` as a fraction of the
source's own value); it is never guessed from the numbers. A missing,
non-positive, non-finite or non-numeric uncertainty makes the whole reading
`undetermined` (`reason: "uncertainty_missing_or_invalid"`) rather than
silently dropping that source.

## 4. A list of disagreements: what survived an explanation (v0.47.0)

`disagreement_triage` classifies a list of disagreements the caller already
found and reports the explanation checks beside them. It takes the split from
AstroQ's `/object/anomalies`, which answers with `items`,
`needs_confirmation` and a `checked` trace of what each explanation looked at,
and the `explanations` reading from `/known`, where a failed upstream makes
the answer `null` (undetermined), never `false` (agreement).

| Item class | Means |
|---|---|
| `unexplained` | An `unambiguous` reading survived every explanation check. |
| `needs_confirmation` | The method could not settle it (`mutual`, `unresolved`, `undetermined`, or a class this module cannot read). |
| `explained_or_accepted` | A check ran (`explains`) and accounted for it. The item stays listed. |

Each check declares, by `status`, whether it ran: `explains` (alias
`accepts`), `no_item`, `skipped` or `failed`. Only `explains` moves an item;
`skipped` and `failed` prove nothing.

```python
triage = disagreement.disagreement_triage(
    {"items": ["unexplained", "unexplained"],
     "checks": [{"status": "explains"}, {"status": "skipped"}]}
)
triage["unexplained"]        # 1 — one item explained, one left
triage["explanations"]       # 'partial' — a check did not run
triage["all_checks_agree"]   # None — undetermined, not agreement
```

With every check answered, `all_checks_agree` is a boolean:
`complete` plus no surviving `unexplained` item reads `True`, one surviving
item reads `False`. With no declared check the reading is `no_check` and
`all_checks_agree` is `None`.

The upstream example that motivated the split: a light-curve ambiguity is
reported alongside the survey reach, blend and saturation checks that were
computed for it — including the cases where the check could not be performed
("fewer than 2 periods", "no DR4 + DR3 pair"). "Checked and suppressed" and
"not checked" are different answers, and the caller is told which is which.

## 5. Correlated & shared-cohort three-cornered hat (v0.49.0)

`three_cornered_hat_weighted` assumes every source is independent and that all
declared sigmas share a comparable origin. In practice, two layers can share an
upstream snapshot or cohort, carry correlated errors (Raveri & Hu, arXiv
[1806.04649](https://arxiv.org/abs/1806.04649); Lemos et al., arXiv
[1910.07820](https://arxiv.org/abs/1910.07820); DES Y6, arXiv
[2610.03447](https://arxiv.org/abs/2610.03447)), or mix model self-estimates
with measured uncertainties (BioQ `/overlay` and `/structure`).

`three_cornered_hat_correlated` adds three explicit guards while keeping zero
external dependencies:

- **Uncertainty-origin guard (`uncertainty_origins`)**: every source declares
  `"measured"`, `"self_estimate"`, or `"model_derived"`. Mixing
  `"self_estimate"` and `"measured"` fails closed with
  `error_kind: "undetermined"`, `reason: "incompatible_uncertainty_origins"`.
- **Shared-cohort collapsing (`cohorts`)**: sources sharing a cohort tag are
  collapsed into one effective source using a conservative non-shrinking sigma
  so duplicate witnesses cannot artificially shrink reference variance. If fewer
  than `min_sources` independent cohorts remain, the result is `unresolved`
  (`reason: "too_few_independent_cohorts"`).
- **Correlated GLS tension (`correlations`)**: accepts a symmetric,
  strictly positive-definite correlation matrix (validated by pure-stdlib
  Cholesky) and computes the exact GLS residual variance
  `Var(y_i - mu_peers) = sigma_i^2 - 2 w^T Sigma_{P,i} + 1 / (1^T Sigma_PP^-1 1)`.
  When correlations are zero it reduces identically to
  `three_cornered_hat_weighted`.

## 6. Distribution-free Mondrian conformal check (v0.49.0)

`mondrian_conformal_check` checks whether test residuals respect the finite-sample
conformal quantile `k = ceil((n + 1)(1 - alpha))` within each stratum without
assuming Gaussianity (Mendes et al., arXiv
[2602.19363](https://arxiv.org/abs/2602.19363); Giertych et al., arXiv
[2412.10544](https://arxiv.org/abs/2412.10544)). Strata with fewer than
`min_per_stratum` points or where `k > n` are flagged `underpowered` rather than
reporting vacuous coverage. Stratum keys, raw residuals, and quantile values are
never returned.

## 7. Readiness, permutation null, supersession cycles, serving freshness, and ordered windows (v0.49.0)

- **`disagreement.claim_readiness(spec)`** (BioQ `/cooccur`): separates
  `claim_allowed` (strong cross-layer claim) from `descriptive_claim_allowed`
  (summary of observed counts only) with closed `blocking_reasons` and `warnings`.
- **`disagreement.null_control_summary(observed_rate, null_rates)`** (BioQ
  `/cell_neighbour`): exact +1-smoothed permutation p-value
  `(1 + exceedances) / (1 + permutations)` with underpowered-budget detection
  when `1 / (1 + N) > alpha`.
- **`disagreement.supersession_audit(redirects)`** (BioQ `/pubchem_preferred`):
  detects mutual-redirect cycles, self-loops, max acyclic hops, and unmapped
  targets (`unmapped_targets_live_or_never_issued`) without echoing any ID.
- **`disagreement.serving_freshness_audit(spec)`** (AstroQ `/freshness`):
  compares build vs serving generation without echoing either string
  (`serving_current`), checks snapshot staleness, and counts pre-flip
  positive-control `guard_checks` (`flip_safe`).
- **`population_scope.ordered_window_scope(spec)`** (BioQ `/variant`): separates
  `ordered_window` (`LIMIT`/cursor-ordered slices) from `full` populations and
  `uniform_sample`s, setting `extrema_valid: False` and
  `population_inference_valid: False` when an ordered window is truncated.

## 8. What this does not prove

- `unambiguous` says which source stands apart from the others; it does not
  say that source is wrong. Three sources can agree and all be wrong the same
  way (a shared upstream).
- The relative tolerance is a caller choice (`rel_tol`, default 1 %). It is not
  calibrated against a reference instrument.
- The weighted reading's sigma is the caller's claim about each source, not a
  measured error. Two sources that agree but both carry an underestimated
  sigma still read as disagreeing (`unambiguous`), which is why an isolated
  source is a question to investigate, not a verdict.
- A `not_applicable` layer is a claim the caller makes about the layer, not
  something this module can verify.
- `disagreement_triage` classifies items the caller supplies and trusts the
  caller's check statuses. It does not run a check, so an `explains` that the
  caller declared without running is indistinguishable from one that ran.
- No stage reads these records to change a verdict; they are metadata for a
  reader, like the existing `population_scope` and `source_disagreement`
  records.
