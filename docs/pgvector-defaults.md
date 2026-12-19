# pgvector 1.0.0 default-change detection (`pgvector-defaults`, since 0.59.0)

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
  --show fixture.json --sql queries.sql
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
  WHERE-clause distance filters (a distance operator `<-> <#> <=> <+>
  <~> <%>` combined with a comparison). ORDER BY-only distance
  operators and the recommended materialized-CTE alias form
  (`distance < 5` outside) do not match. Counts and line numbers only;
  SQL text is never reported.
- `--fail-on-warning`: fail instead of only reporting.

Checks: `pgvector:hnsw_iterative_scan`, `pgvector:ivfflat_probes`
(classification `matches_pre_1_0_default` / `matches_1_0_default` /
`pinned` / `custom` in the detail) and, with `--sql`,
`pgvector:distance_filter`. A changed default is a recorded fact, not a
failure: the check passes with a `not_proven` warning line unless
`--fail-on-warning` is given. A missing or unknown fixture value is
`not_run`, never a pass. `--config` is rejected.

## Limits

Fixture-based detection only: no database is contacted, and a captured
fixture proves the settings at capture time, not now. The
distance-filter scan is lexical and operator-form only; function-form
distances (`l2_distance(...) < 5`), views, functions and dynamic SQL
are not scanned. Pin both settings explicitly before or after the
upgrade so the choice is recorded, then re-capture to confirm.
