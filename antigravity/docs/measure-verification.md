# Fact multiplicity and stock at a cutoff date

`measure-oracle` accepts two version-3 contracts. Each queries Cube once and compares the complete answer with an independent calculation over bounded PostgreSQL inputs. The existing version-1 and version-2 specs continue to work.

## Count contributions per fact

Two facts worth +10 and −10 have two related lines each. Both the sum of the original facts and the sum of the four joined rows equal zero. The [scalar spec](../examples/measure-verification/cancelled-total.json) therefore passes and records `contribution_counts_compared: false`. The [companion spec](../examples/measure-verification/fact-counts.json) expects one contribution per eligible fact and compares the two keys and their counts with an independently named Cube count measure grouped by fact key. The multiplied view returns two per key. The receipt reports two mismatched groups, omitting the identifiers, counts per key and original amounts.

Use `related_exists` as in [the version-2 contract](measure-oracle-joins.md), with `group_by` and `column` both equal to its `fact_key` and `aggregation: "count"`. The separately authored query names a public count measure and its public fact dimension in the same Cube. This probe tests multiplicity in **that count query**. To use it as evidence for a scalar measure, establish independently that both measures read the same relation, grain and filters, including the treatment of null amounts. Where the model exposes only a scalar or the grouped comparison contains no common key, leave per-fact counts unverified. The research background is [Amsterdamer, Deutch and Tannen, *Provenance for Aggregate Queries*](https://arxiv.org/abs/1101.1110).

## Sum the most recent observation of each item

The [stock spec](../examples/measure-verification/stock.json) gives a `latest_by` object with `key`, `day` and an inclusive ISO `as_of` date. For each observed key the oracle retains the latest observation on or before the date and sums its quantity once. For January 2, item A's January 2 quantity of 7 and item B's January 1 quantity of 3 contribute **10**. Summing all observations through January 2 yields 15; keeping only the global last day yields 7. The test compares all three Cube measures. Item C, first observed January 3, contributes nothing on January 2.

This contract accepts one integer or deterministic text/varchar entity key, a PostgreSQL `date`, an integer or exact numeric amount, `sum` and an empty `where`. The Cube query is authored separately. In the example its source view has its own explicit cutoff. Changing the raw spec cutoff alone does not update Cube.

- A null entity key or undated observation makes the answer incomplete. A tie at an entity's selected date, even with equal amounts, is `not_run/ambiguous_latest_stock`. A tie on an older date superseded by a unique latest observation has no effect.
- A null amount in the selected observation is `not_run/missing_latest_stock_value`. An entity first seen after the cutoff is included in the `entities_without_prior` count. An empty selection produces a null sum and a no-data coverage note. The visible history cannot establish completeness for wholly absent entities.
- The existing row cap, 10,000-key cap, read-only transaction, exact numeric limit, snapshot caveat and content-free receipt apply. The grouping policy is informed by [MetricFlow's semi-additive integration fixtures](https://github.com/dbt-labs/metricflow/blob/4dd212bdeac462b70c968410666d0f3ffc815ce8/tests_metricflow/integration/test_cases/itest_semi_additive_measure.yaml).

## Run the synthetic examples

Load [fixture.sql](../examples/measure-verification/fixture.sql) as the owner of the disposable `sxc_demo` schema. With the [usual DB roles and installed Cube adapter](measure-oracle.md), run from the repository root:

```sh
python skills/semantic-crosscheck/scripts/sxc.py cube --config examples/measure-verification/crosscheck.toml --out .sxc-probe
python skills/semantic-crosscheck/scripts/sxc.py measure-oracle --config examples/measure-verification/crosscheck.toml --spec examples/measure-verification/cancelled-total.json --out .sxc-probe
python skills/semantic-crosscheck/scripts/sxc.py measure-oracle --config examples/measure-verification/crosscheck.toml --spec examples/measure-verification/fact-counts.json --out .sxc-probe
python skills/semantic-crosscheck/scripts/sxc.py measure-oracle --config examples/measure-verification/crosscheck.toml --spec examples/measure-verification/stock.json --out .sxc-probe
```

The three comparison exit codes are 0, 1 and 0. Each call replaces its own receipt. The [full-stack regression](https://github.com/Technoetic/semantic-crosscheck/blob/v0.45.0/tests/test_measure_verification_pg.py) also runs the once-per-fact positive control and both incorrect stock aggregations through the normal CLI.
