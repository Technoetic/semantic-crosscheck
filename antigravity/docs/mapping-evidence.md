# Mapping evidence and coverage (experimental)

This optional offline diagnostic is informed by astronomical cross-catalogue
matching and selection-function studies, not by importing astronomical data
or algorithms. It checks explicit observations and authored expectations.
It does not query a provider, perform ontology alignment, or establish that
an assertion is true.

```json
{
  "schema": 1,
  "cases": [
    {
      "id": "case1",
      "subject": {"namespace": "source", "version": "v1", "id": "A"},
      "expected": [
        {"source":"resolver-a","version":"2026-01","relation":"http://www.w3.org/2004/02/skos/core#exactMatch"}
      ],
      "references": [
        {
          "relation":"http://www.w3.org/2004/02/skos/core#exactMatch",
          "status":"hit",
          "targets":[{"namespace":"target","version":"v2","id":"B"}]
        }
      ],
      "observations": [
        {
          "source":"resolver-a","version":"2026-01","relation":"http://www.w3.org/2004/02/skos/core#exactMatch",
          "status":"hit",
          "provenance":{"source":"catalog-origin","version":"snapshot1"},
          "candidates":[{"namespace":"target","version":"v2","id":"B","match":"alias","alias":"matched label"}]
        }
      ]
    }
  ]
}
```

`namespace`, `version` and `id` jointly identify a scoped entity.
Use `hit` for a resolved target set (not necessarily one-to-one),
`ambiguous` for unresolved candidates, and `no_hit`, `not_run` or
`engine_failure` for empty candidate lists; omission means a missing expected
observation, not a no-hit. A candidate can record `identifier`, `alias` or
`other` match evidence. The alias string is not proof of identity.
Expectations are the declared denominator, not an inferred population.
Coverage and observed agreement have different denominators: a high
agreement among the evaluated cases cannot establish high completeness.
Distinct declared origins are not proof of independent data generation;
different snapshots of one origin are still shared-source evidence. The
Supported relation IRIs are the five SKOS mapping predicates and OWL
`sameAs`, `equivalentClass`, `equivalentProperty`; no inferred equality or
inverse is manufactured. SKOS-specific guards use exact predicate IRIs and preserve direction. A shared-only
comparison is not a pass of independent-source agreement.

Run from the repository root:

```bash
python skills/semantic-crosscheck/scripts/sxc.py mapping-evidence --spec evidence.json --out .sxc
```

The bundled synthetic manifest can be run with
`--spec examples/mapping-evidence/synthetic.json` in place of the example path.

Check IDs:

- `mapping_evidence:schema`: total declared, attempted, evaluated and
  unresolved slots; success means valid manifest, not correct mapping.
- `mapping_evidence:coverage:NNNN`: each lexically ordered
  source/version/relation group, with evaluated/expected and, when a reference
  is declared and comparable, matches/comparable (null if none). Explicit
  reference mismatch fails; incomplete evaluated coverage is not_run.
- `mapping_evidence:agreement:NNNN`: each ordered case/relation, separate
  shared-origin and distinct-declared-origin pair counts with no-hit/no-hit
  counts. Disagreement fails; unresolved observations or no comparable
  distinct-declared-origin pair are not_run.
- `mapping_evidence:skos_direction`: explicit same-directed scoped endpoint
  conflicts between exactMatch and broadMatch/narrowMatch/relatedMatch;
  no derived inverse or automatic repair.

A maximum of 512 cases, 4096 expected slots, 32 slots per case, 64 candidates
per observation and a 4 MiB input file are supported. Group and case IDs in
results are ordinals relative to the sorted manifest, not identifiers.

Read the result counts separately from the default pipeline. The diagnostic
does not auto-merge, adjudicate competing assertions, or estimate field
accuracy, whole-population coverage, or statistical confidence. Only synthetic
fixtures are included. No API credentials, database access, or new runtime
dependencies.
