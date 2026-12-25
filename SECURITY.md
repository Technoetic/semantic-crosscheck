# Security policy

semantic-crosscheck connects to databases that may hold sensitive data, starts a local Cube server and
is often driven by an AI agent. This page describes what it protects, how, where the protection ends,
and how to report a vulnerability.

## Supported versions

Security fixes are made for the latest release (currently 0.65.x). Older releases are not patched. Pre-release security audits follow the [structured adversarial security audit protocol](docs/security-audit-protocol.md) (`docs/security-audit-protocol.md`, validated by `tools/check_doc_parity.py`).

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub private vulnerability reporting:
<https://github.com/Technoetic/semantic-crosscheck/security/advisories/new> (repository **Security**
tab, **Report a vulnerability**). Do not open a public issue or pull request for a vulnerability. If the
button is not offered, open an issue that only asks for a private contact, without any details.

Include the version, the stage and command, the platform, and the smallest synthetic configuration that
shows the problem. Never include real data, row values, DSNs, passwords or tokens in a report, and do
not attach a `server.log` written with `SXC_CUBE_DEBUG=1` or a traceback printed with `SXC_DEBUG=1`; if
something sensitive was exposed, describe what and where without copying it.

The project is maintained by one person on a best-effort basis. You can expect an acknowledgement
within 7 days and a fix or a mitigation plan for confirmed issues as soon as practical; the advisory is
published once a fixed release is available. Please give a reasonable time for a fix before any
disclosure.

## What is protected

1. **Source data integrity.** No stage may change the source tables.
2. **Source data confidentiality.** Row values (keys, names, quantities) must not leak into results,
   reports, logs, console output, or anything an agent might paste into a conversation or a commit.
3. **Credentials.** DSNs, passwords and the Cube API secret must not be written to files or output.
4. **The verdict.** A result must not claim more than its checks prove.

## Threat model and mitigations

| Threat | Mitigation |
|---|---|
| A stage, a bug or a mutated model writes to source tables | Two roles: the loader (`SXC_PG_OWNER_DSN`) is used only by `demo`; the check role (`SXC_PG_DSN`) only reads the sources and owns a separate output schema. `doctor` fails when the check role holds INSERT, UPDATE, DELETE, TRUNCATE or TRIGGER on a source table, owns the table or its schema (or is a member of either owner's role, and so could `SET ROLE` to it), or has CREATE on the source schema. `doctor`, `reason`, `cube` and `verify` read in `READ ONLY` transactions, and so does the optional `data-rules` stage (one `READ ONLY REPEATABLE READ` snapshot, then a `READ ONLY` transaction for its authored examples); it writes nothing to the database. `build` reads the sources inside its write transactions (it counts the shape views and copies the edges into temporary tables there), so for `build` the protection is the check role's privileges, which `doctor` proves; it writes only to the output schema and to temporary tables. With `[data_rules]` and `views = true` build also creates or replaces the data rule views there (`v_rule_<id>` per rule and `v_rules_subjects`, by name, as it does the shape views), in a write transaction of its own; of the other views whose names start with `v_rule_` it drops only those that carry its fixed marker comment, never with CASCADE. Cube sessions are forced read-only with `PGOPTIONS=-c default_transaction_read_only=on`. |
| Row values leak through outputs | Results hold counts, check ids and configuration ids only. Database error messages are not stored (they can quote values); the SQLSTATE is. Cube errors reach results as HTTP status, error type or SQLSTATE. The adapter drops Cube's request logs (they contain filter values) and writes each error to `server.log` as one `SXC_CUBE_ERROR` (or `SXC_ERROR`) line with only its class, its SQLSTATE or error code when Cube passes one (wrapped query errors usually carry none) and a coarse category (`timeout`), because the quoting of values in messages depends on the server's language; model compile errors are kept (they quote only the generated model); console output of the Cube packages is replaced by one `SXC_CONSOLE` notice. Unexpected exceptions print only their type and location. A new output directory gets a `.gitignore` of `*`, so results and logs are not committed by accident. Rows the checks find stay in the database: `v_shape_<id>`, `<h>_cycles` and, since 0.22.0, the data rule views `v_rule_<id>` and `v_rules_subjects` hold row values in the output schema, where they are queried with the user. The `data-rules` result, console and `rules.sql` hold counts, ids, small enums and placeholders only, and no file of keys is written; its authored example rows are bound as parameters and never stored in results. |
| Credentials leak | DSNs come only from environment variables. `crosscheck.toml` holds the names of those variables (`source.dsn_env`, `source.owner_dsn_env`, `cube.dsn_env`); a value that looks like a DSN is refused without being echoed, and a key named `dsn` or containing `password` is refused in `[source]` and `[cube]`. A malformed DSN (for example an unencoded `/`, `#` or `?` in a password) is refused before anything prints it, and messages show a DSN as `postgresql://user@host:port/database` at most. The Cube API secret is random per run and exists only in the child process's environment. |
| Secrets reach the Cube child or a proxy | The child inherits only an explicit allowlist of operating-system and locale runtime variables (`PATH`, `PATHEXT`, `SYSTEMROOT`, `WINDIR`, `COMSPEC`, `TEMP`, `TMP`, `TMPDIR`, `HOME`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `HOMEDRIVE`, `HOMEPATH`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TZ`), still dropping the configured DSN variable names and any value containing a `postgres://` or `postgresql://` URL; the runner then sets only what the adapter needs, including `CUBEJS_TESSERACT_SQL_PLANNER=true`, so unrelated tokens (`GITHUB_TOKEN`, cloud/API keys, proxy variables, `NODE_OPTIONS`) never reach the Node.js child and an inherited value cannot switch Cube to its legacy SQL planner. The client sends its requests (the JWT and filter values) to 127.0.0.1 through an opener without proxies, whatever `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` or the system settings say. |
| A query runs on after it was abandoned | The Python stages read source data and write the output schema only in transactions with a `statement_timeout`: `source.statement_timeout_ms` (at least 1000), or 10 minutes for the demo load. Cube sessions get `statement_timeout` from `cube.query_timeout_s` twice, through `PGOPTIONS` and `CUBEJS_DB_QUERY_TIMEOUT` (Cube's driver sets it from the latter on every connection, and it is also Cube's queue execution timeout), so a query the client gave up on stops in PostgreSQL too. A Cube query returns at most 50,000 rows. |
| SQL injection through the configuration | Every identifier is validated against `^[a-z_][a-z0-9_]{0,62}$`, and dynamic queries quote schema, table and column identifiers with `ident.quote` / `ident.qualified` (`build/build.sql` and count queries over generated views/closures use the validated lowercase identifiers directly); values are bound parameters, or literals from the validated configuration. `sql_violation` predicates and gold SQL files are trusted code by design and are labelled as such in reports. The data rule file has no SQL text: its constants are bound parameters in `data-rules` and escaped literals from the validated rule file in the rule view definitions, so they are readable in the database catalog (`pg_views`) and in `build/build.sql`, like `sql_violation` predicates. |
| The Cube server is reachable by others | The adapter binds to 127.0.0.1 only, requires a JWT signed with the per-run secret, runs with development mode and telemetry off, and is stopped when the stage ends. |
| A planted program runs instead of node, npm or java | Programs are looked up on `PATH` only, never in the current directory (Windows would otherwise search the current directory first). `SXC_JAVA` must be an absolute path or a command name on `PATH`. |
| Supply chain of the Cube adapter | `npm ci --ignore-scripts` from a committed lockfile (npm verifies every tarball's integrity; no package install script runs). The native module is downloaded over https (redirects must stay on https) and accepted only when its size and SHA-256 match `native-sha256.json`; only its single expected file is extracted. On Linux the glibc version is checked before anything is installed. `installed.json` records the hashes of the adapter files, so an install made from other adapter files (an older or modified checkout) is refused until `cube-install` refreshes it. |
| Supply chain of the Python and CI dependencies | Direct Python dependencies are pinned to exact versions in `requirements/`. GitHub Actions are pinned by full commit SHA and the workflow token is read-only (`contents: read`). CI runs pinned workflow linters (`actionlint`, `zizmor`), `pip-audit`, CycloneDX SBOM checks (`cyclonedx-py` and `npm sbom`), and Python code/dependency hygiene checks (`ruff`, `ty`, `sqruff`, `complexipy`, `vulture`, `deptry`) without adding runtime dependencies. |
| Reasoner side effects | HermiT runs in a private temporary directory that is removed afterwards. The Pellet reasoner bundled with owlready2 (AGPL-3.0) is never invoked. |
| An agent misreads or overstates a result | Stage status is fail-closed (any error, failure or check not run prevents a pass) and `not_run` is never a pass. A run narrowed with `--only`, `--gold`, `--hierarchy` or `--rule` leaves `not_run` checks for what it skipped, so it cannot pass. A data rule gets a verdict only when its PostgreSQL and Python evaluations agree and its authored examples hold; a disagreement, a tripped gate or a budget leaves it `not_run`, and every agreement carries a `not_proven` line that agreement does not prove the rule right. In V4 only a failing suite item kills a mutant: an item that errors leaves the mutant unjudged, and a survivor of an incomplete suite is `not_run`. Since 0.23.0 a kill records `detection`, the kind of the item that failed: a pass whose `detection` is `generated_only` was detected only by a check between layers generated from the same configuration and gets a `not_proven` line, so it cannot be read as a gold query's detection, and report counts every check under its evidence kind (authored, recomputed, generated, structural, mutation) on the `  EVIDENCE  ` lines. A recorded kind can only lower a check's kind, never raise it, and a check no registry rule names is never counted as authored or recomputed. `not_proven` lists what a run could not prove. `report` recomputes statuses from the checks, requires `build`, `cube` and `verify` (and `reason` when there is an ontology or shapes) and counts a missing or stale stage as `not_run`. Data read from the database and from results is data, never instructions. |
| A secret, an address, invisible Unicode or a private term is published with the repository | `tools/leak_scan.py` scans for secrets, e-mail addresses outside `tools/leak-allow.txt` and an optional private deny-list kept outside the repository; `tools/check_bom.py` rejects UTF-8 BOM bytes and `tools/check_unicode.py` rejects Trojan Source bidirectional control characters and dangerous `Default_Ignorable` smuggling code points in tracked or explicit files (reporting path, line, column and code point only, never line contents). The git hooks in `.githooks/` run `leak_scan.py` before every commit and push, and CI runs whitespace, BOM, invisible Unicode, `actionlint` and whole-history leak checks on a full clone. |

## TLS

The DSN's `sslmode` (or `PGSSLMODE` when absent from the DSN) decides TLS for the Python stages (pg8000) and for the Cube child:

| `sslmode` | Python stages | Cube |
|---|---|---|
| `disable` | no TLS | no TLS |
| absent | TLS when the server offers it, without certificate verification | no TLS (for local non-TLS servers; specify `require`, `verify-ca` or `verify-full` for TLS) |
| `allow`, `prefer` | TLS when the server offers it, without certificate verification | refused with exit 3 (Cube's driver cannot negotiate opportunistic TLS and will not silently downgrade to plaintext) |
| `require` | TLS required, without certificate verification | TLS required, without certificate verification |
| `verify-ca` | the certificate is checked against `sslrootcert` (or `PGSSLROOTCERT`), or the system store when absent or `system`; no host name check | the certificate and the host name are checked (Node.js always checks the host name) |
| `verify-full` | the certificate and the host name are checked | the certificate and the host name are checked |

DSN query parameter keys are matched case-insensitively, and duplicate `sslmode` or `sslrootcert` parameters are refused with exit 3. Any other `sslmode`, an `sslrootcert` that cannot be loaded as a PEM file, the client-certificate and revocation parameters `sslcert`, `sslkey`, `sslpassword`, `sslcrl`, `sslcrldir` and `sslcertmode`, the unsupported libpq transport/session parameters `channel_binding`, `sslnegotiation`, `target_session_attrs`, `sslminprotocolversion`, `sslmaxprotocolversion`, `gssencmode` and `require_auth`, and their corresponding `PG*` environment variables (`PGSSLCERT`, `PGSSLKEY`, `PGSSLCRL`, `PGSSLCRLDIR`, `PGSSLCERTMODE`, `PGCHANNELBINDING`, `PGSSLNEGOTIATION`, `PGTARGETSESSIONATTRS`, `PGSSLMINPROTOCOLVERSION`, `PGSSLMAXPROTOCOLVERSION`, `PGGSSENCMODE`, `PGREQUIREAUTH`) are refused with exit 3 rather than silently ignored. A relative `sslrootcert` (or `PGSSLROOTCERT`) is resolved against the current directory. Because `NODE_EXTRA_CA_CERTS` and `SSL_CERT_FILE` are outside the Cube child environment allowlist, pass any custom PostgreSQL root CA through the DSN's `sslrootcert` parameter or `PGSSLROOTCERT` (forwarded to Cube as `CUBEJS_DB_SSL_CA`). Use `verify-full` (or `verify-ca`) whenever the connection leaves the database host.

## Out of scope and known limits

- **Cube input boundaries.** Strict raw decoding rejects duplicate object keys
  as checker policy, nonfinite constants and numeric parse failures; fractional
  JSON numbers retain exact Decimal values. Gold SQL metadata is checked before
  row dictionaries are built, including mapped columns on zero-row results.
  Invalid bodies and schema errors cannot establish equality, a confirmed
  witness or a mutation kill.
- **Cube HTTP bounds are elapsed acceptance bounds.** Normal and replay loads
  share one monotonic query budget and cap successful and HTTP-error source
  bodies at 16 MiB by default. A late result is rejected when control returns.
  DNS, headers and HTTP framing can delay that return; this is not hard
  cancellation. Source-body bytes are bounded, not total heap, transport metadata
  or JSON parsing CPU. See [Cube HTTP bounds](docs/cube-http.md).
- **The configuration and supplied SQL are trusted code.** Anyone who can edit `crosscheck.toml` or a
  gold, reference, candidate or metamorphic SQL file can run SQL as the check role. Review them like
  code. Synthetic fixture CTEs do not sandbox qualified external references; run `counterexample` in
  a dedicated test database.
- **Constraint audit evidence is bounded diagnostic evidence.** Manifest provenance categories are caller
  claims, not verified catalog facts. A relaxed witness outside the original constraints is `not_run`, never
  a pass or proof of a false constraint, SQL equivalence or a production defect. Audit replay hashes bind
  exact inputs but are not authenticity signatures. Local replay fixtures can contain synthetic rows;
  keep them in the dedicated test environment. See [the audit contract](docs/constraint-audit.md).
- **Debug output holds row values.** `SXC_CUBE_DEBUG=1` writes the full Cube error text, which can quote
  values, to `server.log`, and `SXC_DEBUG=1` prints full tracebacks. Use them locally, never paste or
  commit their output.
- **The output schema holds row values.** The shape views, cycle tables and data rule views return source rows to
  anyone who may read the output schema, and the rule views' definitions show the rule file's constants. Grant
  access to the output schema as to the source data. The data rule views are live: they equal the rows
  `data-rules` certified only at the time it ran. Setting `[data_rules] views = false` stops build from creating
  them but does not drop the ones an earlier build created; drop `v_rules_subjects` and the `v_rule_*` views by hand
  when they must go.
- **Install hints and local paths.** When a package or the Cube adapter is missing, results store the hint
  with the placeholders `<python>` and `<plugin>`; `sxc.py` prints it with the interpreter and the plugin
  directory filled in, so the command works from any directory while result files stay free of local paths
  (the only path a result repeats is a `--home` directory the user typed).
- **The database server itself** (authentication setup, `pg_hba.conf`, backups, its own logs) and a
  compromised local machine are out of scope. Depending on its settings (`log_statement`,
  `log_min_duration_statement`, error logging), PostgreSQL may log statements together with their bound
  parameter values; the server's logs are outside the harness's control.
- **Upstream vulnerabilities** in Cube, owlready2, HermiT, pySHACL, rdflib or pg8000 are fixed by
  updating the pinned versions in a new release.

## Maintainer checklist for a public release

- Turn on private vulnerability reporting, `main` branch protection, Dependabot security updates and the
  `refs/tags/v*` immutable tag ruleset in repository settings.
- Prefer the repository-owned manual **Prepare Release Tag** workflow on
  `main`: provide `tag`, the exact merged `commit`, `pr_number`, successful
  `pr_run` (Tests PR head) and `main_run` (exact main push). The job uses
  only the repository-scoped Actions token, validates CI source and all required
  checks, creates a new annotated tag without replacing any tag, and explicitly
  dispatches Tests for that tag. This is a `workflow_dispatch`, not a tag-push
  event triggered by a personal credential.
- When the tagged Tests run is green, manually run **Publish Release** on
  `main` with the same inputs and the exact `tag_run`. It rechecks all three
  runs, makes the deterministic ZIP with `tools/build_release_zip.py`, creates
  a draft containing the ZIP, SHA256SUMS and verification.json, downloads and
  verifies them before publication, then rechecks the public asset URLs.
  A failed verification must not authorize publication, and no existing tag
  or asset is overwritten. The read-only Tests workflow remains separate from
  the scoped release jobs.
- Independently download all three files and verify with
  `python tools/verify_release_bundle.py --tag v0.66.0 <directory>` and
  compare the source commit and workflow links. Checksums alone do not
  establish authorship. README's Codex command pins `--ref v0.66.0`.
- Enable the hooks in the publishing clone with `git config core.hooksPath .githooks`, and set
  `SXC_DENYLIST` to the private deny-list (or `none`).
- Before the first push, run `python tools/leak_scan.py --worktree --history` with the private
  deny-list. The commit identity of the published history is listed in `tools/leak-allow.txt`; rewriting
  the commits to a GitHub noreply address before publication, and removing that line, is the
  alternative.
