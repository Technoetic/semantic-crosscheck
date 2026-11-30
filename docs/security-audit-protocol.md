# Structured Adversarial Security Audit Protocol

This protocol defines the evidence contract for security and pre-release reviews of `semantic-crosscheck`. It adapts the adversarial security-audit discipline from [`shirudo-dev/shirudo`](https://github.com/shirudo-dev/shirudo) (`.agents/skills/security-audit/`, `BSD-2-Clause`, commit `dbdb125e`) to PostgreSQL, Cube, OWL/HermiT, SHACL, and Z3 verification stages—with zero new runtime dependencies and no external code copied.

## 1. Five-Element Finding Contract

Every reported security or correctness finding **must** state all five concrete elements before it can be escalated:

1. **`adversary_and_input`**: Who holds the capability and what exact untrusted input or sequence triggers the path (for example, a malformed DSN in an environment variable, a hostile Cube HTTP response body, or a symlink placed at `server.log`).
2. **`guard`**: Which deterministic check, parser, SQL identifier validator, or environment filter is supposed to prevent the issue (exact module and function).
3. **`trust_boundary`**: Which boundary from [`SECURITY.md`](../SECURITY.md) is crossed (source-table read-only integrity, row-value confidentiality, credential isolation, Cube child allowlist, or fail-closed verdict).
4. **`broken_goal`**: Which stated security or integrity invariant fails.
5. **`observed_result`**: The concrete failure observed via code inspection or a synthetic fixture reproduction (never real production rows, DSNs, or speculative chains).

### Explicit Not-Findings

Do **not** report any of the following as vulnerabilities:

- Documented limits already disclosed in [`SECURITY.md`](../SECURITY.md#out-of-scope-and-known-limits) (for example, trusted `crosscheck.toml`/gold SQL, `SXC_CUBE_DEBUG=1`/`SXC_DEBUG=1` local logs, or PostgreSQL server-side logs).
- Local adversaries who already control the host machine or database superuser role.
- Speculative chains without a verified reachable code path or synthetic witness.

## 2. Mandatory Self-Refutation ("Refute it")

Before reporting any candidate finding, attempt to refute it:

- Verify upstream identifier regexes (`ident.py`), `READ ONLY` transactions, `INHERITED_ENV_ALLOWLIST`, `O_NOFOLLOW`/`lstat` guards, and strict JSON decoders.
- Record `refutation_attempted: true` and a concise `refutation_summary` explaining why the finding survived refutation (or discard it if refuted).

## 3. Global Sibling-Path Variant Hunting

Once a defect class is confirmed in one stage or helper, hunt all sibling paths (`variant_hunt_paths`) across:

- All operational and diagnostic stages (`doctor`, `build`, `reason`, `cube`, `verify`, `report`, `data-rules`, `grain`, `counterexample`, `tlp`, `shacl-corpus`, `shacl-repair`, `semantic-preflight`, `boundary-schema`, `okf`, `knowledge-evolution`, `sql-structure`).
- All file writers (`result.py`, `cube_run.py`, `mutation_coverage.py`, `tools/build_release_zip.py`).
- All database/HTTP/subprocess boundaries (`db.py`, `cube_client.py`, `cube_run.py`, `cube_install.py`, `procutil.py`).

## 4. Bidirectional Claims ↔ Code Verification

Enforced mechanically by `tests/test_docs_cli.py`, `tests/test_docs_catalogue.py`, `tests/test_docs_security_parity.py`, and `tools/check_doc_parity.py`:

- **CLI options (`sxc.parser()` ↔ `README.md`, `docs/reference/cli.md`, `commands/*.md`, `SKILL.md`, `docs/*.md`)**: forward (every stage option is documented) AND reverse (every `--flag` in fenced `sxc.py` doc invocations exists in `sxc.parser()`).
- **`SECURITY.md` threat model ↔ code & security tests**: every cited repository file exists on disk; documented `sslmode` values, refused SSL parameters, Cube child `INHERITED_ENV_ALLOWLIST`, `CUBEJS_TESSERACT_SQL_PLANNER`, `DEFAULT_LIMIT`, and `EXIT_ENV` (`exit 3`) match live code constants (while `tests/test_docs_catalogue.py` verifies exit codes `0`/`1`/`2`/`3` against `docs/design.md`); and core security modules have security regression tests.

## 5. Three-State Coverage Matrix

Partition every audited surface into three pairwise-disjoint buckets:

| State | Meaning |
| --- | --- |
| `read_clean` | Inspected directly and no unrefuted findings remain. |
| `not_read` | Not inspected in this pass; never treat as clean. |
| `out_of_scope` | Explicitly excluded with documented rationale. |

## 6. Machine-Checkable Audit Report Validation (`semantic-crosscheck/security-audit-report/v1`)

Validate repository doc-vs-code parity and an optional adversarial audit report JSON fail-closed:

```bash
python tools/check_doc_parity.py --repo . --json
python tools/check_doc_parity.py --repo . --audit-report audit-report.json --json
```
