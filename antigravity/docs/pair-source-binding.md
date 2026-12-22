# Paired artifact `source_id` binding (`[pairs]`, v0.62.0)

With `[pairs] bind = true`, stages write `<stage>/source.json` beside their artifact:

    {"format": "sxc-source-id/v1", "stage": "build", "source_id": "<sha256>",
     "artifact": "build/shapes.ttl", "artifact_sha256": "<sha256>"}

`source_id` is the canonical SHA-256 of the configuration input fingerprint (config, gold SQL,
engine, revision query). Paired stages `reason`, `cube` and `verify` compare their predecessors'
recorded `source_id` before starting and exit 2 on a difference (`pair_source_missing`,
`source_id mismatch` with pair name and truncated hashes only).

`sxc.py pairs --config FILE --out DIR` checks on disk without running a stage:

- `pair:source_binding`: every present pair (`build->reason`, `build->cube`, `cube->verify`,
  `gold->verify`, `challenge->verify`) has the same `source_id`.
- `pair:artifact_digest`: each `source.json` `artifact_sha256` matches the artifact bytes.
- `pair:legacy`: artifacts without `source.json` are `not_run` + `not_proven`
  (`source_id_absent`), never silently trusted.

`report --pair-check` attaches the compact summary (`pair_check`, check `pair:source_binding`) to
`report.json`. Without `[pairs]` nothing is written, checked or changed.
