# Parameter pair coverage

A handwritten `param_sets` list tells V2 what to run. An optional `gold.pair_domain` describes the legal input space independently. Verification enumerates feasible full assignments and projects them onto each pair of parameters. A pair is feasible only if at least one allowed full assignment contains it.

For example, append this to the final gold query (`q05_firm_window`) in a copy of `demo/crosscheck.toml` alongside its `gold/` directory:

```toml
[gold.pair_domain]
exclude = [
  { date_from = "2026-04-01", date_to = "2026-03-31" },
  { date_from = "2026-07-01", date_to = "2026-03-31" },
  { date_from = "2026-07-01", date_to = "2026-06-30" },
  { date_from = "2030-01-01", date_to = "2026-03-31" },
  { date_from = "2030-01-01", date_to = "2026-06-30" },
  { date_from = "2030-01-01", date_to = "2026-12-31" }
]
[gold.pair_domain.values]
date_from = ["1990-01-01", "2026-01-01", "2026-04-01", "2026-07-01", "2030-01-01"]
date_to = ["2026-03-31", "2026-06-30", "2026-12-31", "2030-12-31", "2100-12-31"]
```

This example has 25 potential date pairs. The six windows with a start after their end are excluded. Of the 19 feasible pairs, six are scheduled by the demo. Each exclusion forbids full assignments that match **all** the fields in that clause. The verifier never executes generated combinations.

After the normal build and Cube stages, run:

```sh
python skills/semantic-crosscheck/scripts/sxc.py verify --config crosscheck.toml --out .sxc --only v2 --gold q05_firm_window
```

Open `verify/result.json` in the output directory and read `evidence.parameter_pair_coverage.q05_firm_window`. The optional evidence describes the V2 calls in this run. V1 and mutant replays do not add observations. This diagnostic does not change V2's verdict.

| Field | Meaning |
| --- | --- |
| `feasible_bindings` | Distinct full assignments allowed by the declared values and exclusions. |
| `bindings` | Counts of configured entries with each outcome. `not_run` includes checks left out by scope or a prerequisite. Repeated scheduled entries count separately here. |
| `pairs.feasible` | Distinct feasible value pairs summed across parameter axes. Each pair is counted once per axis pair. |
| `nonempty_match`, `empty_match`, `mismatch`, `error` in `pairs` | Distinct pairs with at least one such V2 outcome. A pair may appear in more than one bucket when the other parameters or repeated runs differ. A successful nonempty match requires a matching positive row count on both sides. |
| `pairs.empty_only` | All attempted V2 comparisons containing this pair returned matching empty results. |
| `pairs.scheduled_unattempted` | At least one configured entry contains the pair and none ran. |
| `pairs.never_scheduled` | The pair is feasible but absent from every configured entry. |
| `by_axes` | The same counts for each axis pair. Axis positions start at zero in the declaration order of `values`. No parameter names, values or rows are included in these counts. |

A missing or aborted verify result supplies no coverage evidence. A nonempty match records agreement for the binding V2 supplied. SQL or Cube can ignore a parameter or return the same answer for several values. Check sensitivity to each parameter separately when that matters.

## Selected triples

When a rule depends on three parameters together, name those axes under `gold.pair_domain.triples`. In this example the query accepts two starting dates, two ending dates and two parts. Place the following fragment in that gold query's declaration.

```toml
param_sets = [
  { date_from = "2026-01-01", date_to = "2026-03-31", part = "P1" },
  { date_from = "2026-01-01", date_to = "2026-06-30", part = "P2" },
  { date_from = "2026-02-01", date_to = "2026-03-31", part = "P2" },
  { date_from = "2026-02-01", date_to = "2026-06-30", part = "P1" },
]
[gold.pair_domain]
triples = [["date_from", "date_to", "part"]]
[gold.pair_domain.values]
date_from = ["2026-01-01", "2026-02-01"]
date_to = ["2026-03-31", "2026-06-30"]
part = ["P1", "P2"]
```

Four successful nonempty comparisons cover all 12 feasible pairs and four of the eight feasible triples. The resulting `triples` counts include `feasible: 8`, `attempted: 4`, `nonempty_match: 4` and `never_scheduled: 4`. A triple is feasible if any full binding survives all exclusions, including exclusions involving other axes. No additional bindings are executed.

Select each group of three distinct declared names once. Reordering the same names in a second entry is an error. `by_triple_axes` lists counts for each selected group using zero-based axis positions in declaration order. `triples` sums those counts across groups. `attempted` counts distinct triples with any V2 outcome, including an error. One triple can have several outcomes across bindings or repeated runs, and still counts once in `attempted`. Other outcome and gap fields follow the pair definitions above. Omitting `triples` or setting it to `[]` preserves the pair-only receipt.

Coverage of an existing test suite can be measured independently for different interaction strengths. The counts above apply that idea to actual V2 observations. [Measuring and specifying combinatorial coverage of test input configurations](https://doi.org/10.1007/s11334-015-0266-2) · [Combinatorial Coverage Measurement, NISTIR 7878](https://doi.org/10.6028/NIST.IR.7878)

## Does moving the end date include the right orders?

The [parameter-window example](../examples/parameter-window/crosscheck.toml) pairs V2 with the existing `expect` stage. Its independently authored rule counts only FIRM units due from January 1 through the selected end date, including both endpoints. Widening the window adds seven units for one part. For the other part the newly included order is a draft, so the total stays at five.

| Part | Expected on Jan 1 → Jan 2 | Both queries ignore the end date | V2 nonempty matches with the mistake | Authored cases with the mistake |
|---|---:|---:|---:|---|
| MOVING | 5 → 12 | 12 → 12 | 2/2 | Jan 1 `fail/common_mode`, Jan 2 `pass` |
| STEADY | 5 → 5 | 5 → 5 | 2/2 | Both pass |

With the correct filters, V2 and all four authored cases pass. With the shared mistake, the V2 receipt still shows all four feasible pairs as `nonempty_match`. The independently authored January 1 row detects the wrong answer for MOVING. The unchanged answer for STEADY is a separate positive check of the business rule.

Load the [five synthetic orders](../examples/parameter-window/fixture.sql) into an empty disposable database. Set `SXC_EXPECT_DSN` to that fixture and keep the operational DSN variables unset or pointed at a separate database. From the repository root run:

```sh
psql "$SXC_EXPECT_DSN" -v ON_ERROR_STOP=1 -f examples/parameter-window/fixture.sql
python skills/semantic-crosscheck/scripts/sxc.py expect --config examples/parameter-window/crosscheck.toml --out .sxc-window --allow-fixture-database
```

Read `expect:firm_window[0]` through `[3]` in `.sxc-window/expect/result.json`. The [integration test](https://github.com/Technoetic/semantic-crosscheck/blob/v0.47.0/tests/test_expect_pg.py) runs V2 and `expect` through the CLI on the same synthetic data, then repeats both after changing the two filters in a temporary copy. These counts describe the four specified bindings. When the relevant source facts change, review the authored expected rows before reusing them.

## Limits

The opt-in accepts up to eight gold domains per configuration, two to eight axes per domain, 1–32 distinct strings (up to 256 characters), integers or booleans per axis, at most 32 exclusions and 1–4096 scheduled entries. The unfiltered product must fit within 4096 full assignments. Each configured entry must bind every axis to an allowed value. Quoted date strings work as ordinary strings. The coverage diagnostic uses exact scalar type and value equality; boolean `true` is distinct from integer `1`.

The two-way interaction criterion is drawn from combinatorial testing. PICT generates candidate schedules, and the verifier measures outcomes from the schedule supplied in TOML. [IPOG paper](https://www.nist.gov/publications/ipog-general-strategy-t-way-software-testing) · [Microsoft PICT](https://github.com/microsoft/pict)
