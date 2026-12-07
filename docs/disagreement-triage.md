# Not-applicable layers and three-way disagreement separation (v0.45.0)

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

## 3. What this does not prove

- `unambiguous` says which source stands apart from the others; it does not
  say that source is wrong. Three sources can agree and all be wrong the same
  way (a shared upstream).
- The relative tolerance is a caller choice (`rel_tol`, default 1 %). It is not
  calibrated against a reference instrument.
- A `not_applicable` layer is a claim the caller makes about the layer, not
  something this module can verify.
- No stage reads these records to change a verdict; they are metadata for a
  reader, like the existing `population_scope` and `source_disagreement`
  records.
