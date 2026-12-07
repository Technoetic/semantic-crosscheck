# Count BOM occurrences at a point in time

Two BOM lines name the same component. Line 1 is valid from January 1 up to January 3, and line 2 from January 2 up to January 4. Each start date is included and each end date is excluded. The question is how many **line occurrences** are active on each day. [Fixture and configuration](../examples/temporal-bom/)

| January 2026 | Active line IDs | Scalar count |
| --- | --- | ---: |
| 1 | 1 | 1 |
| 2 | 1, 2 | 2 |
| 3 | 2 | 1 |
| 4 | none | 0 |

The scalar SQL query always returns one row. On January 4 its value is zero. The grouped query returns one row for each active component, so it returns **no rows** on January 4. Both expectations are written explicitly in the configuration.

## Run the check

With the pinned Cube adapter installed, point `SXC_EXPECT_DSN` at a new disposable PostgreSQL 17+ database. Keep the operational DSN variables unset or pointed at a different database. Run from the repository root.

```sh
psql "$SXC_EXPECT_DSN" -v ON_ERROR_STOP=1 -f examples/temporal-bom/fixture.sql
python skills/semantic-crosscheck/scripts/sxc.py expect --config examples/temporal-bom/crosscheck.toml --out .sxc-temporal --allow-fixture-database
```

In `expect/result.json`, the four `expect:active_lines` cases cover the scalar counts. The two `expect:active_components` cases cover the overlap and the empty group result.

## Regression controls

The PostgreSQL/Cube [integration test](https://github.com/Technoetic/semantic-crosscheck/blob/v0.45.0/tests/test_expect_pg.py) also runs scoped V2 on all four days. It exercises two independent mistakes with the authored expectations held fixed.

- Including the final day of each interval gives scalar counts **1, 2, 2, 1**. SQL and Cube agree, but the authored cases for January 3 and 4 fail with `common_mode`.
- Counting distinct components in SQL and merging overlapping periods for each component in Cube gives **1, 1, 1, 0**. SQL and Cube again agree. The authored overlap case detects the loss of one occurrence.

These tests cover a date-valued, half-open validity contract. For the distinction between per-snapshot facts and interval encodings of bags, see [Dignös et al., *Snapshot Semantics for Temporal Multiset Relations*](https://doi.org/10.14778/3311880.3311882).
