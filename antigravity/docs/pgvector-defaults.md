# pgvector 1.0.0 default-change, tail-recall and boundary diagnostics (`pgvector-defaults`, since 0.59.0; extended 0.60.0)

pgvector 1.0.0 (2026-12-08, PostgreSQL License) changed two defaults
that silently change query results on upgrade:

| Setting | Pre-1.0 default | 1.0.0 default | Restore pre-1.0 behavior |
|---|---|---|---|
| `hnsw.iterative_scan` | `off` | `strict_order` | `ALTER DATABASE dbname SET hnsw.iterative_scan = off` |
| `ivfflat.probes` | `1` | `-1` (= `sqrt(lists)`) | `ALTER DATABASE dbname SET ivfflat.probes = 1` |

pgvector 1.0.0 also dropped PostgreSQL 13/14 support (15+ required).
The upstream upgrade notes warn that iterative HNSW scans by default
can regress queries with a distance filter, e.g.
`WHERE embedding <-> '[1,2,3]' < 5 ORDER BY embedding <-> '[1,2,3]' LIMIT 5`,
and recommend moving the distance filter outside a materialized CTE or
pinning `hnsw.iterative_scan = off` explicitly.

## What the stage does

`pgvector-defaults` is an opt-in diagnostic outside the report gates.
It never connects to a database.

```console
python skills/semantic-crosscheck/scripts/sxc.py pgvector-defaults \
  --show fixture.json --sql queries.sql --recall recall.json
```

- `--show FILE` (required): a captured fixture, version 1:
  `{"version": 1, "extversion": "1.0.0", "settings": {"hnsw.iterative_scan":
  {"setting": "strict_order", "boot_val": "strict_order", "source": "default"},
  "ivfflat.probes": {"setting": "-1", "boot_val": "-1", "source": "default"}}}`.
  A bare SHOW value cannot tell a 1.0.0 default from an administrator's
  explicit pin, so the fixture carries `pg_settings.source` too.
  Capture SQL (run in a session that has touched the vector type once,
  so the GUCs exist):

  ```sql
  SELECT json_build_object(
    'version', 1,
    'extversion', (SELECT extversion FROM pg_extension WHERE extname = 'vector'),
    'settings', (SELECT json_object_agg(name, json_build_object(
        'setting', setting, 'boot_val', boot_val, 'source', source))
      FROM pg_settings
      WHERE name IN ('hnsw.iterative_scan', 'ivfflat.probes')));
  ```

- `--sql FILE` (repeatable): SQL files scanned lexically for
  WHERE-clause distance filters covering:
  1. operator forms (`<-> <#> <=> <+> <~> <%>`) combined with a comparison,
  2. pgvector distance functions (`l2_distance`, `inner_product`,
     `cosine_distance`, `l1_distance`, `hamming_distance`, `jaccard_distance`),
  3. outer WHERE filters on distance aliases from non-materialized CTEs
     (`WITH ... AS (...)` or `AS NOT MATERIALIZED (...)`).
  ORDER BY-only distance operators/functions and the recommended
  `AS MATERIALIZED` CTE alias form (`distance < 5` outside) do not match.
  Counts and line numbers only; SQL text is never reported.
- `--recall FILE` (since 0.60.0): a captured strict JSON fixture (version 1)
  comparing exact top-k IDs (`exact_ids`) against ANN top-k IDs (`ann_ids`)
  per query, with optional `truncated`, `filter_selectivity`, `metric`,
  `vector_type`, `dimension`, and `query_vector` fields:
  - `pgvector:tail_recall` independently computes per-query `recall@k`
    (`mean_recall`, `min_recall`, `p10_recall`, `recall_std`, `tail_gap`,
    `zero_hit_rate`, `low_selectivity_under_recall`, and `tail_masked_by_mean`).
    Empty `exact_ids` entries are separated as `vacuous_queries` rather than
    inflating recall to `1.0`. Truncated query results or duplicate ranking IDs
    fail closed unconditionally.
  - `pgvector:boundary_invariants` (emitted when queries carry vector/metric/type/dimension
    metadata) detects zero-norm cosine vectors, near-zero-norm (`<= 1e-12`)
    vectors, constant vectors, and `halfvec` overflows (`|x| > 65504`), and
    fails closed on dimension mismatches or non-finite coordinates.
- `--min-mean-recall FLOAT` (default `0.9`) and `--min-tail-recall FLOAT`
  (default `0.5`): thresholds in `[0, 1]` for `pgvector:tail_recall`.
- `--fail-on-warning`: fail instead of only reporting a changed default,
  a distance-filter match, or a recall/boundary warning.

Checks: `pgvector:hnsw_iterative_scan`, `pgvector:ivfflat_probes`, and optionally
`pgvector:distance_filter`, `pgvector:tail_recall`, and `pgvector:boundary_invariants`.
A missing or unknown fixture value (or an all-vacuous recall fixture) is `not_run`,
never a pass. `--config` is rejected.

## Limits

Fixture-based detection only: no database is contacted, and captured settings
or recall samples describe the database at capture time, not now. The SQL scan
is lexical; views, stored functions, and dynamic SQL are outside the scan. Pin
both settings explicitly before or after the upgrade so the choice is recorded,
then re-capture to confirm.
