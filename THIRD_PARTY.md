# Third-party software

semantic-crosscheck vendors no third-party code. Its dependencies are installed by the user:

- Python packages from PyPI through `requirements/core.txt`, `requirements/reason.txt`, and the optional
  `requirements/witness.txt` and `requirements/sql-structure.txt` (direct
  dependencies pinned to exact versions; their own dependencies are resolved by pip);
- the Cube adapter's npm packages, installed by `sxc.py cube-install` into a per-user directory with
  `npm ci --ignore-scripts` from the committed `package-lock.json`;
- the Cube native module, downloaded by `cube-install` from the Cube GitHub release and accepted only
  when its size and SHA-256 match `native-sha256.json`;
- optional Apache Jena SHACL, supplied as a separately installed distribution for `shacl-corpus`;
- the shacl-engine adapter's npm packages, installed with `npm ci --ignore-scripts` from the committed
  `package-lock.json` in `skills/semantic-crosscheck/adapters/shacl-engine/`;
- optional ELK, Ontop (with the PostgreSQL JDBC driver for Ontop) and `rudof` (`rudof-project/rudof`,
  Apache-2.0 OR MIT) distributions, supplied separately and never bundled; CI downloads the pinned ELK and
  Ontop archives and verifies their SHA-256 before use;
- optional Morph-KGC (`morph-kgc` 2.11.0, Apache-2.0) in a separate Python environment for `morph-kgc`,
  and optional datacontract-cli (1.3.0, MIT) for `odcs` lint; neither is a declared dependency and
  neither is bundled;
- optional PurRDF (`purrdf` 5.1.1, MIT OR Apache-2.0 OR MulanPSL-2.0, Python 3.13+ only) through
  `requirements/reason.txt` behind a `python_version >= "3.13"` marker, as the SHACL 1.2
  EvalNodeExpr/Infer oracle for `shacl-corpus --shacl12-suite` (since 0.59.0);
- pgvector (PostgreSQL License) is not installed or bundled: `pgvector-defaults` (since 0.59.0)
  only reads a captured settings fixture and scans SQL text for its 1.0.0 default changes;
- the optional W3C SHACL test suite for `shacl-corpus --w3c-suite` (since 0.9.0), read at test time
  from a separately downloaded w3c/data-shapes checkout (below) and never copied into this repository;
- the runtimes (Java for HermiT, Node.js for Cube, the PostgreSQL server).

The independent arithmetic oracle and synthetic witnesses are original implementations using the
existing dependencies and Python standard library. Their design references include
[Provenance Semirings](https://repository.upenn.edu/handle/20.500.14332/8764),
[Polygon](https://arxiv.org/abs/2504.06542) and
[RDFGraphGen](https://arxiv.org/abs/2407.17941). No source from these projects is copied or bundled;
NetworkX, Polygon, RDFGraphGen and a second OWL reasoner are not new runtime dependencies.

The TLP partition-checking methodology is informed by
[SQLancer](https://github.com/sqlancer/sqlancer), whose project is MIT-licensed. No SQLancer source is
copied or bundled, and SQLancer is not a runtime dependency. The independent SHACL corpus uses
[sheval](https://arxiv.org/abs/2609.05944v2) as an architectural reference only. Its repository's code
licence was not verified; no sheval source is adopted, copied or bundled. The OWL explanation uniqueness
check reimplements the intersection-of-justifications criterion of
[Union and Intersection of all Justifications](https://arxiv.org/abs/2109.11216); no code from that work is used
or bundled.

Licence names below were read from the installed packages' metadata (Python) and from the licence fields
recorded in `skills/semantic-crosscheck/adapters/cube/package-lock.json` (npm), unless noted otherwise.

The offline scalar boundary-schema experiment is an original implementation
informed by [Data Generation for Testing and Grading SQL Queries (XData)](https://arxiv.org/abs/1411.6704).
No XData, SQLGlot, JSON Schema validator or ProvSQL code is copied or installed;
the experiment uses a small fully consuming stdlib grammar, not a general SQL
parser or query-aware constraint solver. Saved-result and live SHACL boundaries
refer to the [SHACL report contract](https://www.w3.org/TR/shacl/#validation-report)
and explicit local version/type/identity rules without a new validator dependency.

The offline business-definition/structured-plan preflight is an original
standard-library implementation conceptually informed by NVIDIA's
[October 21, 2026 Agent Toolkit article](https://blogs.nvidia.com/blog/enterprise-platforms-agent-toolkit/)
and [Auto Ontology at c4495670947eb7b4616f0dd9900e5ced2a48ca1e](https://github.com/NVIDIA/auto-ontology/tree/c4495670947eb7b4616f0dd9900e5ced2a48ca1e),
including its
[query-validation guidance](https://github.com/NVIDIA/auto-ontology/blob/c4495670947eb7b4616f0dd9900e5ced2a48ca1e/skills/nvidia-ontology-query/references/query-validation.md)
and [interactive completeness implementation](https://github.com/NVIDIA/auto-ontology/blob/c4495670947eb7b4616f0dd9900e5ced2a48ca1e/auto_ontology/retrieval/interactive/completeness.py).
These are existing Reference Atlas sources reused for a new semantic-crosscheck
application: explicit metric/Gold/Cube bindings and structured-plan consistency.
Their prior agentic-vault use pinned Auto Ontology at
`2a24f5d34ef6b6e168a7f22d308504d3ab36a198`; the newer packaging/version pin does
not establish a new semantic capability. No NVIDIA code is copied or bundled,
no NVIDIA runtime, GPU or model dependency is added, and no upstream performance
result is reproduced. Authored review and context declarations are not
certification or SQL correctness proofs. See [scope](docs/semantic-preflight.md).

## v0.21.0 references and optional parser

The opt-in contract-to-report evidence boundary is an original implementation
informed by [Data Contract CLI](https://github.com/datacontract/datacontract-cli)
at `09e779dfeaec63ee60edc102e7a3d6970e34e16b` (MIT) and
[Open Data Contract Standard](https://github.com/bitol-io/open-data-contract-standard)
at `448f7b93329ece7827897d7dd51e827a3e279460` (Apache-2.0).
These previously observed sources are reused now that authored contracts exist;
no external contract engine/code is installed or bundled and no full ODCS
import/export compatibility is claimed.

The separately selected SQL structure diagnostic uses
[libpg_query](https://github.com/pganalyze/libpg_query) through the optional
[pglast](https://github.com/lelit/pglast) Python binding, pinned to 7.22
(PostgreSQL17 parser) in `requirements/sql-structure.txt`. pglast is
GPL-3.0-or-later; libpg_query's own code is BSD-3-Clause with PostgreSQL-licensed
server sources and separately licensed bundled components. These are not all
MIT/BSD code. No parser source is vendored; the user separately installs the
optional package. The core/reason requirements and operational stages do not
acquire this dependency. See [parser scope](docs/sql-structure.md).

Original independent synthetic bag/provenance fixtures are informed by
[ProvSQL: A General System for Keeping Track of the Provenance and Probability of Data](https://arxiv.org/abs/2504.12058v3)
and [provenance-lean](https://github.com/PierreSenellart/provenance-lean)
at `92af5cf2a057dfb46aab0a364d4ade5fde9c5699` (MIT).
They exercise literal small expectations and the documented Dedup/Diff
counterexample's assumptions; no upstream proof, benchmark or universal SQL
correctness result is claimed as reproduced. No Lean/Mathlib or ProvSQL extension
is copied, installed or bundled. Existing ProvSQL background references remain
background. See [fixture scope](docs/provenance-fixtures.md).

## Python packages

| Package | Version | Licence | Used for |
|---|---|---|---|
| pg8000 | 1.31.5 | BSD-3-Clause | PostgreSQL connections (core) |
| owlready2 | 0.51 | LGPL-3.0-or-later | OWL ontology and the HermiT reasoner (`reason`) |
| pySHACL | 0.40.2 | Apache-2.0 | SHACL validation (`reason`) |
| rdflib | 7.6.0 | BSD-3-Clause | RDF graphs for SHACL (`reason`) |
| pyoxigraph | 0.5.14 | MIT OR Apache-2.0 | Embedded Oxigraph SPARQL oracle and RDFC-1.0 canonicalization (`contracts` graph digest) |
| shacl | 0.35.0 | MIT OR Apache-2.0 | SemOps Rust SHACL engine, SHACL 1.2 positive-control oracle (`shacl-corpus --shacl12`, `--shacl12-suite`) |
| purrdf | 5.1.1 | MIT OR Apache-2.0 OR MulanPSL-2.0 | PurRDF SHACL 1.2 EvalNodeExpr/Infer oracle (`shacl-corpus --shacl12-suite`, Python 3.13+ only) |
| z3-solver | 4.15.3.0 | MIT | Optional finite-domain integrity-valid synthetic inputs (`--witness-schema`) |
| pglast | 7.22 | GPL-3.0-or-later | Optional offline PostgreSQL 17 SQL AST check (`sql-structure`, imported only by that stage) |

Structured reduction is an original implementation informed by
[Vulcan (2023)](https://doi.org/10.1145/3586049) and [Perses](https://github.com/uw-pluverse/perses).
No Perses GPL-3.0 source is copied or bundled. Typed fixture generation borrows the bounded
constraint-model principle of [Qex](https://www.microsoft.com/en-us/research/publication/qex-symbolic-sql-query-explorer/)
and uses the separately installed [MIT Z3 implementation](https://github.com/Z3Prover/z3).
Qex is a research reference, not a bundled tool. Z3 does not supply PostgreSQL query semantics.

Their dependencies, as resolved by pip in the environment the licences were read from:

| Package | Pulled in by | Licence |
|---|---|---|
| scramp | pg8000 | MIT-0 |
| asn1crypto | scramp | MIT |
| python-dateutil | pg8000 | Dual License: Apache-2.0 and BSD-3-Clause (for different contributions) |
| six | python-dateutil | MIT |
| owlrl | 7.6.2 | W3C-20150513 | OWL 2 RL reasoning (`reason --owlrl`) |
| packaging | pySHACL | Apache-2.0 OR BSD-2-Clause |
| prettytable | pySHACL | BSD-3-Clause |
| wcwidth | prettytable | MIT |
| html5rdf | rdflib (html extra, required by pySHACL) | MIT |
| pyparsing | rdflib | MIT |

On Python 3.11 pySHACL also requires importlib-metadata (and its dependency zipp); their licences were not
read from local metadata.

### Components bundled inside owlready2

| Component | Licence | Use by semantic-crosscheck |
|---|---|---|
| HermiT OWL 2 reasoner (Java) and the libraries it ships with | LGPL-3.0-or-later (HermiT) | Run by the `reason` stage; needs a Java runtime |
| Pellet 2.3.1 reasoner and the Java libraries shipped for it | AGPL-3.0 (dual-licensed by its authors) | Never invoked |

The owlready2 wheel contains the Pellet files even though semantic-crosscheck never runs them. If you
redistribute an environment with these packages installed (a container image, for example), the
licences of everything in it apply to that distribution.

## Cube adapter (npm)

Direct dependencies pinned in `skills/semantic-crosscheck/adapters/cube/package.json`:

| Package | Version | Licence |
|---|---|---|
| @cubejs-backend/server-core | 1.8.47 | Apache-2.0 |
| @cubejs-backend/postgres-driver | 1.8.47 | Apache-2.0 |
| express | 4.22.3 | MIT |

The lockfile pins the complete transitive tree with each package's licence field. For this release the
licence fields are mostly MIT, Apache-2.0, ISC and BSD-2-Clause or BSD-3-Clause, plus BlueOak-1.0.0,
0BSD, Unlicense, Python-2.0, MIT OR CC0-1.0 and CC-BY-4.0 (the caniuse-lite data package). Three packages
(codesandbox-import-utils, codesandbox-import-util-types and rechoir) record no licence field. The Cube
packages (`@cubejs-backend/*`) are Apache-2.0.

`npm ci --ignore-scripts` skips every install script. Four packages in the lockfile declare one:

| Package | Version | Note |
|---|---|---|
| `@cubejs-backend/native` | 1.8.47 | its script would download the native module without an integrity check; `cube-install` fetches and verifies it instead (below) |
| `@cubejs-backend/cubestore` | 1.8.47 | Cube Store is not used: the adapter runs with the in-memory cache and queue driver |
| `es5-ext` | 0.10.64 | a postinstall script (`_postinstall.js`); nothing in the adapter depends on it |
| `fsevents` | 2.3.3 | an optional dependency installed on macOS only |

Several packages in the locked tree declare `engines.node >= 22`, which is why the adapter's
`package.json` and `cube-install` require Node.js 22 or later.

The v0.27.0 lockfile was refreshed within the declared ranges (`npm update` of the advised packages with
`--package-lock-only --ignore-scripts`). `npm audit --package-lock-only` then reports five unique advisories
instead of eleven: three for basic-ftp and one each for elliptic and graphql-scalars. Updating every package
within its declared range leaves the same five, so clearing them needs a change this release does not make (a
newer Cube pin or package overrides). The adapter listens on 127.0.0.1 only. The two packages the refresh
added, is-in-ssh and powershell-utils, are MIT; the Cube packages stayed at 1.8.3 in that refresh.

### Cube native module

| Component | Version | Licence | Source |
|---|---|---|---|
| @cubejs-backend/native (`native/index.node`) | 1.8.47 | Apache-2.0 (package licence field) | `native-<platform>-fallback.tar.gz` assets of the Cube v1.8.47 GitHub release, downloaded at install time and pinned by size and SHA-256 in `native-sha256.json` |

On Linux the pinned modules need glibc 2.34 or later (x64) and 2.30 or later (arm64), the highest
`GLIBC_` symbol versions they reference.

## shacl-engine adapter (npm)

Direct dependencies pinned in `skills/semantic-crosscheck/adapters/shacl-engine/package.json`:

| Package | Version | Licence |
|---|---|---|
| shacl-engine | 1.1.6 | MIT |
| @rdfjs/parser-n3 | 2.1.0 | MIT |
| @rdfjs/data-model | 2.1.1 | MIT |
| @rdfjs/dataset | 2.0.2 | MIT |

The lockfile pins the complete transitive tree (the Comunica SPARQL stack shacl-engine builds on) with
each package's licence field; `npm ci --ignore-scripts` skips every install script. The adapter is a
library, not a CLI: SXC ships its own `runner.mjs` and runs it with Node.js 22 or later.

## Runtimes

| Runtime | Needed for | Licence |
|---|---|---|
| PostgreSQL 17 or later | every database stage | PostgreSQL License |
| A Java runtime, 11 or later (CI uses Eclipse Temurin 21) | HermiT in `reason` | GPL-2.0 with the Classpath Exception (OpenJDK builds) |
| Node.js 22 or later | `cube-install`, `cube`, `verify` | MIT, with bundled third-party components |
| Apache Jena SHACL 6.3.0 (optional external distribution) | `shacl-corpus`; selected distribution uses a Java 21-compatible runtime | Apache-2.0; the binary distribution also carries its own dependency notices |
| ELK 0.6.0 (optional external distribution) | EL profile classification cross-check in `reason` (`SXC_ELK_JAR`) | Apache-2.0 |
| Ontop 5.5.0 (optional external distribution) | OBDA/SPARQL membership cross-check (`ontop`, `SXC_ONTOP`) | Apache-2.0; the CLI distribution also carries its own dependency notices |
| PostgreSQL JDBC driver 42.7.15 (optional, supplied by the user) | Ontop's database connection; placed in Ontop's `jdbc/` directory | BSD-2-Clause |

These licence names for the runtimes come from their publishers, not from local metadata.
Apache Jena's licence was also checked in the verified distribution's `LICENSE`; Jena and its Java
runtime are not bundled with this repository. CI verifies the pinned archive's SHA-512 before extraction.

## Test data

| Data | Version | Licence | Used for |
|---|---|---|---|
| [W3C SHACL test suite](https://github.com/w3c/data-shapes) (`data-shapes-test-suite/tests/core`) | commit `41980211ea54266a7d882ecd82844e99ba3d8bc4` | W3C Software and Document License | Expected reports for `shacl-corpus --w3c-suite` (test time only; since 0.9.0) |
| [W3C SHACL 1.2 test suite](https://github.com/w3c/data-shapes) (`shacl12-test-suite/tests/{core,sparql,node-expr,inference-rules,ui}`) | commit `41980211ea54266a7d882ecd82844e99ba3d8bc4` | W3C Software and Document License | Expected reports for `shacl-corpus --shacl12-suite` (test time only; since 0.54.0, all lanes since 0.58.0) |

The suite is not redistributed: no file of it is in this repository or its release archives. The unit tests use
original synthetic manifests in the suite's Turtle format, and CI downloads the pinned commit's source tarball,
verifies its SHA-256 and extracts only `data-shapes-test-suite/`, `shacl12-test-suite/` and `LICENSE.md`. The licence name comes from the
suite's `LICENSE.md`. Under the licence's 2023 text, copying suite files into a distribution would require the full
licence notice, the existing notices and a note of changes, and such copies would remain under that licence.


## v0.24.0 mutation observation and authored join/aggregate fixtures

The optional all-item mutation observations are an original implementation informed by
[StrykerJS v10.1.1's disableBail option](https://github.com/stryker-mutator/stryker-js/blob/959127763e5bbe2eb65f5341a8161780d6d8a476/packages/api/schema/stryker-core.json#L499-L503)
and [Mutation Testing Elements' separate coveredBy, killedBy and testsCompleted fields](https://github.com/stryker-mutator/mutation-testing-elements/blob/4b5b62cc6bf81f23dd9521447131abeb51f895db/packages/report-schema/src/mutation-testing-report-schema.json#L43-L100).
Both referenced projects are Apache-2.0 licensed; no source, schema or JavaScript engine is copied, bundled or
installed. Execution coverage is not detection, and a bounded partial matrix is not full semantic coverage.

The authored duplicate-join and aggregate corpus is conceptually informed by
[SPES: A Symbolic Approach to Proving Query Equivalence Under Bag Semantics (ICDE 2022), arXiv v2](https://arxiv.org/abs/2004.00481v2)
by Qi Zhou, Joy Arulraj, Shamkant Navathe, William Harris and Jinpeng Wu. The
[public SPES repository](https://github.com/georgia-tech-db/spes/tree/8049f98d8e64a5c2c43d1ed581e7d5b6e0a006e2)
is Apache-2.0 licensed. The fixtures, SQL and bounded Python reference arithmetic are independently authored;
no SPES code, proof engine, Java/Calcite/Z3 stack or paper examples are incorporated. The fixtures do not
establish general PostgreSQL/Cube query equivalence or certify business definitions.

## v0.28.0 exact arithmetic and bounded diagnostics

The exact-sum helper and numerical regressions are original standard-library Python implementations.
The generated/permutation boundary cases extend the property-testing ideas already referenced from
[Hypothesis](https://github.com/HypothesisWorks/hypothesis); Hypothesis is not installed or bundled.

The optional plan diagnostic follows the differential-plan idea in
[Keep It Simple: Testing Databases via Differential Query Plans (2024)](https://doi.org/10.1145/3654991)
and the already referenced [SQLancer project, pinned source](https://github.com/sqlancer/sqlancer/tree/a513c87781ed879e5aae6bc78f8b6c6056bd7a99).
It is independently implemented for a bounded declarative PostgreSQL synthetic subset. No paper examples or
SQLancer/Cloudberry oracle code are copied, installed or claimed as PostgreSQL drop-in support. Identical GUC
settings are not plan evidence; observed physical plan diversity and complete typed bags are required.

The measure oracle's raw-row evaluation is independent of the generators, but not a proof that its authored
specification is the correct business rule. These diagnostics do not extend default report authority.

## v0.30.0 paired evaluation and numerical release claims

Chulmin Pyo's [connectome-cognition-benchmark v1.1.0 software record](https://doi.org/10.5281/zenodo.24361690) inspired the evaluation design.
The preregistration documents [prior exposure](https://github.com/ai3inc/connectome-cognition-benchmark/blob/9c5d863256fdc20c341b94b874e62921e92f22c1/preregistration/PREREG_EXTERNAL_COHORT.md#L8-L22) and the [registered test and subsequent outcome](https://github.com/ai3inc/connectome-cognition-benchmark/blob/9c5d863256fdc20c341b94b874e62921e92f22c1/preregistration/PREREG_EXTERNAL_COHORT.md#L228-L267).
The [numbers index builder](https://github.com/ai3inc/connectome-cognition-benchmark/blob/9c5d863256fdc20c341b94b874e62921e92f22c1/paper/build_numbers.py#L1-L25) records input provenance. The [manuscript claim checker](https://github.com/ai3inc/connectome-cognition-benchmark/blob/9c5d863256fdc20c341b94b874e62921e92f22c1/paper/claims.py#L139-L146) checks claims against values in that index.
We adapted these methods to synthetic inventory totals and added a check of the release note's marked table. The fixtures, checks and release tooling are independently implemented. The upstream project's neuroscience data, metrics and software are outside this distribution.

## v0.31.0 paired-release statistics, CI static checks and repository governance

The offline small-sample statistics in `tools/paired_release.py` are original Python standard-library
implementations (`math.comb`, `statistics.NormalDist`) with zero new runtime dependencies. They follow:

- [Fagerland, Lydersen & Laake (2013), "The McNemar test for binary matched-pairs data: mid-p and asymptotic are better than exact conditional"](https://doi.org/10.1186/1471-2288-13-91) for exact conditional and Mid-P McNemar two-sided p-values;
- [Newcombe (1998), "Improved confidence intervals for the difference between binomial proportions based on paired data"](https://doi.org/10.1002/%28SICI%291097-0258%2819981130%2917:22%3C2635::AID-SIM954%3E3.0.CO;2-C) (Method 10) for paired Wilson-score 95% confidence intervals;
- [Dietterich (1998), "Approximate Statistical Tests for Comparing Supervised Classification Learning Algorithms"](https://doi.org/10.1162/089976698300017197), [Arcuri & Briand (2014), "A Hitchhiker's guide to statistical tests for assessing randomized algorithms in software engineering"](https://doi.org/10.1002/stvr.1486), and [Klees, Ruef, Cooper, Wei & Hicks (CCS 2018), "Evaluating Fuzz Testing"](https://doi.org/10.1145/3243734.3243804) for paired evaluation design and experimental hygiene in `docs/paired-release.md`.

CI-only static quality checks in `.github/workflows/tests.yml` run pinned third-party linters that are
never added to `requirements/*.txt`, never installed by users, and never grant semantic verdict authority:

- [ruff](https://github.com/astral-sh/ruff) `0.17.6` (MIT) for Python syntax and correctness checks;
- [ty](https://github.com/astral-sh/ty) `0.0.107` (MIT) for curated core and tool static type checks;
- [sqruff](https://github.com/quarylabs/sqruff) `0.44.0` (Apache-2.0) for PostgreSQL SQL parsing and semantic anti-pattern checks on `demo/gold/*.sql` (configured in `.sqruff`, advisory style/lint only, not SQL equivalence or verdict authority).

Repository release-tag immutability (`refs/tags/v*`) and branch governance follow [GitHub Docs: About rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets). No third-party source code from any of these tools is copied or bundled.

## v0.31.1 reproducible release archives, Unicode hygiene, PG 17 built-in collation and CI supply-chain checks

The deterministic release archive builder (`tools/build_release_zip.py`) and invisible Unicode smuggling guard (`tools/check_unicode.py`) are original Python standard-library implementations with zero new runtime dependencies. They follow:

- [Reproducible Builds `SOURCE_DATE_EPOCH` specification](https://reproducible-builds.org/specs/source-date-epoch/) for timezone-independent UTC release ZIP timestamps;
- [Boucher & Anderson (USENIX Security 2023), "Trojan Source: Invisible Vulnerabilities"](https://www.usenix.org/conference/usenixsecurity23/presentation/boucher) for bidirectional control character defenses;
- [Unicode Technical Standard #39: Unicode Security Mechanisms](https://www.unicode.org/reports/tr39/) for `Default_Ignorable` and invisible smuggling code-point classification;
- [PostgreSQL 17 Documentation — 23.2. Collation Support](https://www.postgresql.org/docs/17/collation.html) for deterministic `provider = builtin, locale = 'C.UTF-8'` collation guidance in `docs/data-rules.md` and `tests/test_collation_builtin_pg.py`;
- [G. Ann Campbell (IEEE/ACM TechDebt 2018), "Cognitive complexity: an overview and evaluation"](https://doi.org/10.1145/3194164.3194186) for cognitive complexity tracking;
- [ECMA-424: OWASP CycloneDX Software Bill of Materials Standard](https://ecma-international.org/publications-and-standards/standards/ecma-424/) for machine-readable CycloneDX SBOM format checks;
- [npm CLI `npm sbom` documentation](https://docs.npmjs.com/cli/v11/commands/npm-sbom) for built-in Cube adapter CycloneDX SBOM extraction.

CI-only workflow, supply-chain, SBOM and code hygiene checks in `.github/workflows/tests.yml` run pinned third-party tools that are never added to `requirements/*.txt`, never installed by users, and never grant semantic verdict authority:

- [rhysd/actionlint](https://github.com/rhysd/actionlint) `v1.7.12` (MIT, official `linux_amd64` tarball verified by SHA-256) for GitHub Actions workflow syntax and expression linting;
- [zizmorcore/zizmor](https://github.com/zizmorcore/zizmor) `1.32.0` (MIT) for offline GitHub Actions security static analysis;
- [pypa/pip-audit](https://github.com/pypa/pip-audit) `2.10.1` (Apache-2.0) for auditing pinned `requirements/*.txt` against PyPI vulnerability advisories;
- [CycloneDX/cyclonedx-python](https://github.com/CycloneDX/cyclonedx-python) (`cyclonedx-bom==9.0.0`, Apache-2.0) for reproducible CycloneDX JSON SBOM checks on `requirements/*.txt`;
- [rohaquinlop/complexipy](https://github.com/rohaquinlop/complexipy) `9.0.0` (MIT) for cognitive complexity ceilings on `tools/` and top-10 hotspot visibility on package scripts;
- [jendrikseipp/vulture](https://github.com/jendrikseipp/vulture) `2.16` (MIT) for high-confidence (`>= 80%`) dead-code hygiene checks;
- [osprey-oss/deptry](https://github.com/osprey-oss/deptry) `0.25.1` (MIT) for checking Python package imports against `requirements/*.txt`.

No third-party source code from any of these tools is copied or bundled.

## v0.32.0 catalog guards, anytime-valid e-values, summarizability and boundary seeds

All v0.32.0 additions are original Python standard-library and `pg8000` implementations with zero new runtime dependencies. They follow:

- [PostgreSQL 17 Documentation — 5.9. Row Security Policies](https://www.postgresql.org/docs/17/ddl-rowsecurity.html) and [52.26. `pg_index`](https://www.postgresql.org/docs/17/catalog-pg-index.html) for `relrowsecurity`, `relforcerowsecurity`, `rolbypassrls` and `indnullsnotdistinct` inspection in `doctor.py` and fail-closed `row_level_security` handling in `grain.py`;
- [Grünwald, de Heide & Koolen (JRSS-B 2024), "Safe Testing"](https://doi.org/10.1093/jrsssb/qkae011), [Ramdas, Grünwald, Vovk & Shafer (Statistical Science 2023), "Game-Theoretic Statistics and Safe Anytime-Valid Inference"](https://doi.org/10.1214/23-STS894), and [Howard, Ramdas, McAuliffe & Sekhon (Annals of Statistics 2021), "Time-uniform, nonparametric, nonasymptotic confidence sequences"](https://doi.org/10.1214/20-AOS1991) for exact Jeffreys Beta(1/2, 1/2) mixture-martingale e-values in `tools/paired_release.py`;
- [Mazón, Lechtenbörger & Trujillo (Data & Knowledge Engineering 2009), "A survey on summarizability issues in multidimensional modeling"](https://doi.org/10.1016/j.datak.2009.07.010) for summarizability classification in `business_contracts.py` and failure-dimension mapping in `grain.py`;
- [Fu, Liang, Wu, Zhao, Li & Jiang (EuroSys 2025), "Understanding and Detecting SQL Function Bugs: Using Simple Boundary Arguments to Trigger Hundreds of DBMS Bugs"](https://doi.org/10.1145/3689031.3696064) for the deterministic `function_boundary` synthetic fixture family in `counterexample.py` and `tlp.py`.

No external source code, paper artifact or runtime library from these references is copied, installed or bundled.

## v0.33.0 pre-registered amendment disclosure, activation audits, install manifest digests and platform coverage matrix

All v0.33.0 additions are original Python standard-library implementations with zero new runtime dependencies. They selectively adapt three non-redundant patterns informed by [ai3inc/foldboost](https://github.com/ai3inc/foldboost) (`v0.3.0`, commit `ff7ad2208cf52d7692d5d016ba5b788d782256c7`, Apache-2.0):

- pre-registered core sealing (`frozen_core_sha256`), declared `claim_limit`, append-only `amendments[]` chronology checks, and mandatory side-by-side `original_groups`/`amended_groups` disclosure (`--strict-original`) in `tools/paired_release.py`;
- treatment-arm activation and control-arm zero-leakage silent no-op audits (`--check-activation`, exit code `70`) in `tools/paired_release.py` and `tools/run_paired_example.py`;
- strict JSON parsing and canonical `manifest_sha256` self-verification with `unsealed_legacy` backward compatibility and structured `near_misses` drift codes for Cube `installed.json` (`cube_run.py`, `cube_install.py`, `doctor.py`), plus the read-only host/platform/CI verification boundary matrix (`coverage_matrix.py`, `doctor --coverage`).

`ai3inc/foldboost` is an existing Reference Atlas source previously recorded for `agentic-vault` `v0.56.0` and reused here for `semantic-crosscheck`'s paired detector release ledger, Cube adapter installation integrity, and platform verification disclosures. No biomolecular or GPU/CUDA adapters, `.pth` interpreter hooks, Unix-socket resident servers, NumPy dependencies, or external source files from `ai3inc/foldboost` are copied, installed, or bundled.

## v0.34.0 PostgreSQL 17 catalog precision, zero-extra-round-trip relation disclosures and paired fixture leakage audit

All v0.34.0 additions are original Python standard-library and `pg8000` implementations with zero new runtime dependencies. They follow:

- [PostgreSQL 17 Documentation — 52.26. `pg_index`](https://www.postgresql.org/docs/17/catalog-pg-index.html) for narrowing `unique_nulls_not_distinct` inspection in `doctor.py` and `grain.py` to valid, ready, non-partial, non-expression unique indexes (`indisunique AND indisvalid AND indisready AND indpred IS NULL AND indexprs IS NULL AND indnullsnotdistinct`);
- [PostgreSQL 17 Documentation — 52.11. `pg_class`](https://www.postgresql.org/docs/17/catalog-pg-class.html) for zero-extra-round-trip `relkind`, `relispopulated` (fail-closed unpopulated materialized view detection), `relhasrules` (ordinary/partitioned table rewrite-rule disclosure) and foreign-table (`relkind = 'f'`) snapshot-isolation disclosures in `doctor.py`;
- [PostgreSQL 17 Documentation — 52.13. `pg_constraint`](https://www.postgresql.org/docs/17/catalog-pg-constraint.html) for zero-extra-round-trip unvalidated `CHECK` / `FOREIGN KEY` (`NOT VALID`, `convalidated = false`) constraint counting and disclosure in `doctor.py`;
- [PostgreSQL 17 Documentation — 5.12. Table Partitioning](https://www.postgresql.org/docs/17/ddl-partitioning.html) for recursive `pg_inherits` child-partition RLS asymmetry detection (`child_partition_row_security`) in `doctor.py` and `grain.py`.

The opt-in `--fixtures-dir` / `--check-fixture-leakage` structural deduplication audit in `tools/paired_release.py` is an original Python standard-library implementation with zero new dependencies. No external source code or third-party package from these references is copied, installed, or bundled.

## v0.35.0 PostgreSQL 17 view/partition/collation guards, Z3 row symmetry breaking and DMSG dominator subsumption

All v0.35.0 additions are original Python standard-library, `pg8000` and existing optional `z3-solver` implementations with zero new runtime dependencies. They follow:

- [PostgreSQL 17 Documentation — `CREATE VIEW`](https://www.postgresql.org/docs/17/sql-createview.html) and [39.5. Rules and Privileges](https://www.postgresql.org/docs/17/rules-privileges.html) for inspecting `security_invoker` and `security_barrier` view options from `pg_class.reloptions` and disclosing view-owner execution (`view_security_invoker = false`) in `doctor.py`;
- [PostgreSQL 17 Documentation — 51.15. `pg_database`](https://www.postgresql.org/docs/17/catalog-pg-database.html) and [51.12. `pg_collation`](https://www.postgresql.org/docs/17/catalog-pg-collation.html) for detecting database (`datcollversion` vs `pg_database_collation_actual_version`) and column (`collversion` vs `pg_collation_actual_version`) collation version drift in `doctor.py` and `runtime_provenance.py`, alongside recursive `pg_inherits` foreign/unlogged/unvalidated child-partition checks in `doctor.py` and `grain.py`;
- [Dančo, Janota, Codish & Araújo (AAAI 2025), "Complete Symmetry Breaking for Finite Models"](https://arxiv.org/abs/2502.10155) (`doi:10.1609/aaai.v39i11.33217`) for lexicographic row-order symmetry breaking in Z3 finite-domain witness enumeration (`witness.py`);
- [Kurtz, Ammann, Offutt, Delamaro, Kurtz & Gökçe (ESEC/FSE 2016), "Analyzing the Validity of Selective Mutation with Dominator Mutants"](https://doi.org/10.1145/2950290.2950322) for the pure-stdlib Dynamic Mutant Subsumption Graph (DMSG) and dominator-mutant diagnostics (`compute_subsumption`) in `mutation_coverage.py`.

No external source code, solver plugin, paper artifact or runtime library from these references is copied, installed, or bundled.

## v0.36.0 fixture tree membership, assumption allowlist policy and `-O` portability self-audit

All v0.36.0 additions are original Python standard-library implementations with zero new runtime dependencies. They selectively adapt three non-redundant verification patterns informed by [openai/math](https://github.com/openai/math) (commit `3344da59`, `Apache-2.0`):

- exact fixture-directory tree membership auditing (`tree_membership_passed`, `extra_files`, `extra_directories`, `unexpected_entries`, symlink/reparse rejection) in `tools/paired_release.py` and `tools/run_paired_example.py`, adapted from the exact-tree membership checks in `openai/math`'s MUB-6 verification ledger;
- pure-stdlib closed-enum trust-assumption derivation (`ASSUMPTION_CODES`, 17 codes) and opt-in `report --permitted-assumptions <csv|none>` allowlist checking (`assumptions:permitted`) in `skills/semantic-crosscheck/scripts/semantic_crosscheck/report.py` and `sxc.py`, informed by the `permitted_axioms` policy pattern in `openai/math`'s Lean comparator challenges;
- removal of remaining production and CI `assert` statements (enforced via an AST test), paired with the pure-stdlib relocated-CWD, read-only source SHA-256 and `python -O -B` negative tamper-rejection verifier `tools/portability_check.py`, informed by the Einstein 4-manifolds portability check and Mahler reproduction checks in `openai/math`.

`openai/math` is an existing Reference Atlas source previously recorded for `agentic-vault` `v0.59.0` and reused here for `semantic-crosscheck`'s paired-release fixture integrity, opt-in assumption allowlist reporting, and `-O` portability verification. No Lean proofs, mathematical datasets, heavy numeric packages, or external source files from `openai/math` are copied, installed, or bundled.

## v0.37.0 PostgreSQL 17 invalid-index & view-dependency guards, crash-consistent result fsync, DDMIN chunk reduction and Holm-Bonferroni diagnostics

All v0.37.0 additions are original Python standard-library and `pg8000` implementations with zero new runtime dependencies. They follow:

- [PostgreSQL 17 Documentation — 36.7. Function Volatility Categories](https://www.postgresql.org/docs/17/xfunc-volatility.html), [51.39. `pg_proc`](https://www.postgresql.org/docs/17/catalog-pg-proc.html), [51.45. `pg_rewrite`](https://www.postgresql.org/docs/17/catalog-pg-rewrite.html), [51.18. `pg_depend`](https://www.postgresql.org/docs/17/catalog-pg-depend.html), [51.7. `pg_attribute`](https://www.postgresql.org/docs/17/catalog-pg-attribute.html), [51.26. `pg_index`](https://www.postgresql.org/docs/17/catalog-pg-index.html) and [mfvanek/pg-index-health](https://github.com/mfvanek/pg-index-health) (`Apache-2.0`, conceptual PostgreSQL catalog hygiene reference) for zero-extra-round-trip invalid/unready index detection (`NOT indisvalid OR NOT indisready`), generated-column disclosure (`attgenerated <> ''`), and recursive `SELECT` view-dependency traversal (unpinned `VOLATILE` functions, RLS/`UNLOGGED`/foreign base tables and child partitions) in `doctor.py` and `grain.py`;
- [Zeller & Hildebrandt (IEEE TSE 2002), "Simplifying and Isolating Failure-Inducing Input"](https://doi.org/10.1109/32.988498) and [Kapugama (2026), "Extending Delta Debugging Minimization for Spectrum-Based Fault Localization" (DDMIN-LOC)](https://arxiv.org/abs/2601.04689) for the bounded DDMIN binary-chunk deletion prelude (`chunk_deletion`) in `reduction.py`;
- [Pillai et al. (OSDI 2014), "All File Systems Are Not Created Equal: On the Complexity of Crafting Crash-Consistent Applications"](https://www.usenix.org/conference/osdi14/technical-sessions/presentation/pillai) and [ALICE (`madthanu/alice`)](https://github.com/madthanu/alice) (reused Reference Atlas sources previously recorded for `agentic-vault` and `node-pg-defense`) for temp-file `os.fsync()` before atomic `os.replace()` and best-effort POSIX parent-directory `fsync` in `result.py`;
- [Holm (Scand. J. Stat. 1979), "A Simple Sequentially Rejective Multiple Test Procedure"](https://www.jstor.org/stable/4615733) (reused Reference Atlas source previously recorded for `agentic-vault` `v0.58.0`) for diagnostic-only step-down FWER adjustment (`holm_bonferroni_adjust`, `multiplicity_diagnostics`) in `tools/paired_release.py`.

No external source code, Java/JVM library, paper artifact, or runtime dependency from these references is copied, installed, or bundled.

## v0.38.0 crash-safe append-only log recovery, adversarial security audit protocol and reverse doc/security parity gate

All v0.38.0 additions are original Python standard-library implementations with zero new runtime dependencies. They selectively adapt three engineering, crash-durability, and security-audit patterns conceptually informed by [Shirudo (`shirudo-dev/shirudo`)](https://github.com/shirudo-dev/shirudo) (`BSD-2-Clause`, commit `dbdb125edbdf2cc83344669cd50f8c07d723668a`):

- crash-safe append-only log tail truncation (`last_line_end`, `trim_partial_trailing_line`, `append_line_durable`) with `ftruncate` rollback on write/`fsync` failure in `result.py` and `cube_run.py` (informed by `util/io.c`);
- five-element adversarial security audit protocol with mandatory self-refutation, sibling-path variant hunting, and pairwise-disjoint three-state coverage matrix in `docs/security-audit-protocol.md` (informed by `.agents/skills/security-audit/`);
- mechanical reverse Doc → Code CLI parity, `SECURITY.md` constant/path parity, and fail-closed audit report validation in `tools/check_doc_parity.py` (informed by `.github/scripts/check-docs.sh`).

Linux eBPF/LSM kernel components, TPM 2.0 attestation, and the Java regex SQLi demo in `shirudo` are explicitly not adopted. No external source code or runtime dependency from `shirudo` is copied, installed, or bundled.

## v0.52.0 trust-gate and EET references

The opt-in specification-lock drift guard (`contracts.py`, `stage_contracts.py`,
`report --spec-lock`), lexical SQL anti-cheat scanner (`sql_anti_cheat.py`),
cross-stage seam continuity and expected receipt verifier (`seam_assembly.py`),
offline negative-control falsification and AST assert hygiene (`self_audit.py`,
`stage_self_audit.py`), and active TCB disclosure (`epistemic_audit.py`) are
original Python standard-library implementations conceptually informed by
[arXiv:2612.11578](https://arxiv.org/abs/2612.11578) and
[google-research/symmetric-q-stability-lean](https://github.com/google-research/symmetric-q-stability-lean)
(Apache-2.0). Boolean-function mathematics, Lean 4/Mathlib, and C/GMP/FLINT
accelerators are explicitly not adopted; zero external code or data is copied,
installed or bundled.

The opt-in three-valued-logic-safe `tlp --oracle eet` expression-equivalence
oracle (`eet.py`) is an original Python standard-library implementation
conceptually informed by *Detecting Logic Bugs in Database Engines via
Equivalent Expression Transformation* (USENIX OSDI 2024,
[paper](https://www.usenix.org/conference/osdi24/presentation/jiang)). Zero
code from any third-party GPL repository is copied, installed or bundled.

## v0.56.0 Morph-KGC, ODCS and Cube pin

The `morph-kgc` diagnostic runs fixed synthetic RML cases through an external
[Morph-KGC](https://github.com/morph-kgc/morph-kgc) 2.11.0 (Apache-2.0,
since v0.59.0; 2.10.0 before) installation (`SXC_MORPH_KGC_PYTHON`); it is
never declared in `requirements/*.txt`. Since v0.59.0 two cases use the
RML 1.2 vocabulary (reifying map over a non-asserted base, directional
language-tagged literal); RML-Core/IO/FNML are Final Community Group
Reports, not W3C Recommendations. The upstream
RML test-case corpus in `kg-construct/rml-core` is CC-BY-SA-4.0, so no corpus
files are vendored; the cases are synthetic and authored for this repository.

The `odcs` diagnostic exports `crosscheck.toml` as an
[Open Data Contract Standard](https://bitol.io/odcs/) v3.2.0 document
(Apache-2.0) with the standard library only, and optionally lints it with
[datacontract-cli](https://github.com/datacontract/datacontract-cli) 1.3.0
(MIT, since v0.59.0; 1.2.12 before, `SXC_DATACONTRACT` or PATH). Its 1.3.0
breaking changes are in `api`/`test`, not the `lint` path used here. No ODCS or datacontract-cli code is copied
or bundled.

The Cube adapter pin moves from 1.8.3 to 1.8.41: the first line with Sigstore
signed SLSA provenance and SPDX SBOM attestations on the published images
(since 1.8.36), still shipping all five native fallback assets (the
darwin-x64 fallback asset disappears in 1.8.42), and without the unmaintained
`decompress` dependency (CVE-2026-53486; `@cubejs-backend/shared` 1.8.41
depends on `tar` instead). Native asset sizes and SHA-256 values in
`native-sha256.json` were measured from the downloaded v1.8.41 release
assets. Image attestation verification for operators: `cosign verify` /
`cosign verify-attestation` against the Cube image digest, or
`gh attestation verify` where the image is mirrored to GHCR; the adapter
itself installs from npm with `npm ci --ignore-scripts` and the pinned
native module, so image attestations are an operator-side check, not a
runtime dependency.

## v0.59.0 PurRDF oracle and pgvector default detection

[PurRDF](https://github.com/Blackcat-Informatics/purrdf) 5.1.1 (MIT OR
Apache-2.0 OR MulanPSL-2.0 by its license expression; the wheel also
carries CC-BY-4.0, Unicode-3.0 and BSD-3-Clause components) is the
optional SHACL 1.2 EvalNodeExpr/Infer oracle. It requires Python 3.13+,
so `requirements/reason.txt` pins it behind a
`python_version >= "3.13"` marker and it is imported lazily; without it
those entries are `not_run`. Measured 2026-12-19 against the pinned
suite: EvalNodeExpr 264/276 supported, Infer 41/42.

[pgvector](https://github.com/pgvector/pgvector) 1.0.0 (PostgreSQL
License, LICENSE body verified; GitHub SPDX reports NOASSERTION) is
not a dependency: `pgvector-defaults` reads a captured `pg_settings`
fixture and scans SQL text for the 1.0.0 default changes
(`hnsw.iterative_scan`, `ivfflat.probes`) and WHERE-clause distance
filters. No pgvector code is copied, installed or bundled.

Cube stays pinned at 1.8.41 in v0.59.0: 1.8.45 ships only four native
fallback assets (darwin-x64 disappeared in 1.8.42), so bumping would
drop macOS Intel support, a decision left to the operator.

Cube moves to 1.8.47 in v0.65.0, taking the 1.8.46 dev-token scope fix for
`/cubejs-system/v1` routes and the 1.8.47 JWK `use`/`alg` handling fix. The
operator decision deferred since v0.59.0 is now taken explicitly: macOS Intel
(`darwin-x64`) has no pinned Cube native module, because Cube dropped
x86_64-apple-darwin native builds in 1.8.42 (cubestored Intel already went in
1.8.40, so it was absent at the 1.8.41 pin too). Pure-Python stages still run
on macOS Intel; `cube-install` there is an environment error. The four
`native-sha256.json` hashes were measured from the downloaded v1.8.47
fallback assets.
