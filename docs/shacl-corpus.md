# Independent SHACL corpus

`shacl-corpus` runs a fixed synthetic, nonrecursive corpus through actual pySHACL
and Apache Jena SHACL. Each engine must match independently written expected
constraint reports. Agreement between the engines alone is insufficient.

```console
python skills/semantic-crosscheck/scripts/sxc.py shacl-corpus --jena-home /opt/apache-jena --timeout-ms 30000
```

Install the Python packages in `requirements/reason.txt`. Set `SXC_JENA_HOME` or
pass `--jena-home` for an extracted Apache Jena distribution. Java is selected
with `SXC_JAVA` or an absolute PATH entry. Choose a Java version supported by the
selected Jena release; Apache Jena 6.3.0 requires Java 21 or later. This optional
command needs no operational config, database, Cube or HermiT.

The stage returns `Result('shacl_corpus')`, with one `pyshacl:<case>` and one
`jena:<case>` check for every case. The CLI writes `shacl_corpus/result.json`.
All sixteen checks must pass. Missing Python packages, Java or the Jena
distribution produce environment exit 3; invalid config/options produce exit 2.
A runtime error, timeout, malformed report, missing report or mismatch cannot
pass. The stage's `not_proven` explicitly limits the conclusion to this corpus;
it does not change operational V1–V5 or global report coverage.

The optional `--w3c-suite` mode (since 0.9.0) runs instead of this
fixed corpus in that invocation, with expected reports written by the W3C Data
Shapes working group. It validates the suite's own graphs and does not exercise
sxc's exporter, so it complements the fixed corpus: run both, each with its own
`--out`; see [W3C core subset](#w3c-core-subset). Without the option the fixed
corpus runs exactly as described here, even when `SXC_W3C_SHACL_SUITE` is set.

The optional `--shacl12` mode (since 0.53.0) instead records per-engine
support for SHACL 1.2 Working Draft features; see
[SHACL 1.2 draft corpus](#shacl-12-draft-corpus---shacl12-since-0530).

## Corpus and independent expectations

The corpus uses only synthetic `part`, `bom_line` and `stock` identities.
`bom_line` has the synthetic single-column key `line_no`. Each expected report
tuple is written independently in `shacl_corpus.corpus()`. Expected IRIs and
numeric values are literals; naming helpers, validators and exporters never
calculate expected violations.

| Case | Independently specified behavior | Expected violations |
| --- | --- | ---: |
| `class` | Missing part 9 violates `sh:class`; existing part 1 and NULL conform. | 1 |
| `null_no_triple` | NULL class reference and NULL quantity emit no value triple. Neither constraint is violated. | 0 |
| `min_exclusive` | Quantities 0 and -0.001 violate a strict lower bound of 0; 0.001 and NULL conform. | 2 |
| `decimal_inclusive` | Bounds [1.1, 1.2] include both endpoints; values smaller/larger by an exact decimal amount violate the corresponding bound with Warning severity. | 2 |
| `combined` | Class and maximum 5 constrain separate predicates carrying the same column as an IRI and a literal. Missing/out-of-range 9 produces two constraints on one focus; missing 4 and existing/out-of-range 7 produce one each. Existing 1 and NULL conform. | 4 |
| `collision_main` | Class-part graph: 9 is missing; 1 exists. | 1 |
| `collision_extra_1` | Literal graph on the same column: 9 exceeds maximum 5; 1 conforms. | 1 |
| `collision_extra_2` | Class-stock graph on the same column: 9 exists; 1 is missing. | 1 |

Every fixture uses the current production `shapes.shapes_ttl` and
`shacl_check.build_graph` implementations. Collision fixtures also use the real
`shacl_check.groups`; their expected groups and violations are independently
specified. A changed exporter or shape translation must still satisfy these
fixed expectations.

## Report comparison

Reports are parsed as Turtle and must contain exactly one typed
`sh:ValidationReport`, exactly one typed boolean `sh:conforms`, and consistent
typed `sh:ValidationResult` members. A conforming report with no results is valid;
empty output or an untyped/malformed report is not. Each result must supply
focus, simple IRI path, constraint component, severity and value.

The canonical multiset contains `(focus, path, component, severity, value)`.
Comparison preserves duplicate semantic results and detects a changed or missing
constraint even when both reports contain the same focus nodes. Exact finite
integer/decimal values normalize without floating point or context rounding.
Result blank-node labels, source-shape labels and diagnostic messages are
ignored. The fixed corpus uses IRI focus/value nodes and literal values; blank
data nodes and complex/recursive paths are outside this profile and are refused.

Both validators run in private child processes. A single per-case, per-engine
deadline covers execution and both output pipes; combined stdout/stderr is
capped at 256 KiB. The process runner uses literal argument arrays, a restricted
environment, Windows job objects or a private POSIX process group, and kills
owned descendants on completion/error/timeout. Raw engine output, fixture
values, paths and exceptions are excluded from Result and ordinary CLI output.
Synthetic Turtle files live in temporary directories and are removed afterward.

Jena is invoked directly as Java with `-cp <jena-home>/lib/* shacl.shacl validate
--shapes <file-uri> --data <file-uri>`. No batch file, shell expansion, downloaded
wrapper or production data is executed. File URIs avoid Jena 6.2's rejection of
Windows backslash paths and safely represent spaces.

<a id="w3c-core-subset"></a>
## W3C core subset (`--w3c-suite`, since 0.9.0)

The fixed corpus's expected tuples and sxc's exporter are written by the same
project, so they can share a mistake. This mode takes the expected reports from
the [W3C SHACL test suite](https://w3c.github.io/data-shapes/data-shapes-test-suite/)
instead and checks both engines' conformance on the core cases inside the sxc
profile, using the suite's own shapes and data graphs. sxc's exporter
(`shapes.shapes_ttl()` and `shacl_check.build_graph`) is not exercised in this
mode, so it complements the fixed corpus rather than replacing it: run both, each
with its own `--out`, since both write `shacl_corpus/result.json`. The result's
`not_proven` says so.

```console
python skills/semantic-crosscheck/scripts/sxc.py shacl-corpus --w3c-suite /path/to/w3c-data-shapes --jena-home /opt/apache-jena
```

`DIR` is a checkout or extracted archive of
[w3c/data-shapes](https://github.com/w3c/data-shapes) that contains
`data-shapes-test-suite/tests/core/manifest.ttl`. `--w3c-suite` without `DIR`
reads the directory from `SXC_W3C_SHACL_SUITE`; the variable alone never switches
the mode. Engines, Jena location, timeouts, output caps and process cleanup are
the fixed corpus's. A bare `--w3c-suite` with `SXC_W3C_SHACL_SUITE` unset, or a
missing directory or core manifest, is exit 3. A manifest that is missing, is
not valid Turtle, is not an `mf:Manifest`, has a malformed entry list or
includes a file outside the core Turtle suite is exit 2: its entries could not
be enumerated. A suite that needs more than 1024 files, or a file over 1 MiB, is
exit 2 too, and so is `--allow-unpinned-suite` without `--w3c-suite`.

### Manifests and checks

The stage reads `tests/core/manifest.ttl` and follows `mf:include` recursively
(each file once). Every `mf:entries` member becomes one case with two checks,
`w3c:pyshacl:<case>` and `w3c:jena:<case>`, where `<case>` is the suite-relative
test name such as `core/node/class-001`. Only `sht:Validate` entries with
`mf:status sht:approved` count; the pinned suite marks all 98 core entries so.
Other entry types, `sht:proposed`, `sht:rejected` or a missing status are
`not_run`. Files are parsed against a synthetic base IRI, so no local path
reaches a canonical term, and results carry counts, reason ids and SHACL term
names only. Each in-profile case runs on private temporary copies of the exact
bytes that were digested, keeping the suite's relative layout (a case whose data
and shapes graph are one document still uses one file).

### Profile

The profile follows sxc's exporter: the constraint components and severities
`shapes.shapes_ttl()` emits, which the fixed corpus also uses, on IRI focus nodes:

| Feature | Inside the profile |
| --- | --- |
| Constraints | `sh:class` (IRI), `sh:minExclusive`, `sh:minInclusive`, `sh:maxInclusive` (`xsd:decimal`, `xsd:integer`, `xsd:int` or `xsd:long` value); since 0.11.0 `sh:lessThan` and `sh:lessThanOrEquals` with an IRI value on property shapes only (on a node shape: `unsupported_component`) |
| Severity | at most one `sh:severity`, `sh:Violation` or `sh:Warning` |
| Shapes | node shapes with `sh:property`; property shapes with exactly one IRI `sh:path` and no nested `sh:property` |
| Targets | `sh:targetClass`, `sh:targetNode` with IRI values, implicit class targets (a shape that is an `rdfs:Class`) |
| Expected report | IRI focus nodes; IRI or literal values; terms not relative to the test document |

sxc emits constraints on property shapes reached from a `sh:targetClass` node
shape. The suite reaches the same components on IRI focus nodes through
`sh:targetNode`, implicit class targets and node-level constraints, so those are
inside the profile; node-level results have no `sh:resultPath`. `sh:datatype`,
`sh:maxExclusive`, `sh:minCount` and `sh:maxCount` are outside it because sxc
never emits them. An earlier plan for this mode also listed `sh:datatype`, value
ranges and counts; that list was corrected to follow the exporter, so pinned
core entries that use only those constraints (such as
`core/property/maxExclusive-001`, `core/property/minCount-001` and
`core/targets/targetClass-001`) are `not_run` (`unsupported_component`) rather
than compared. The profile widens only when the exporter emits a constraint:
since 0.11.0, `reason` generates `sh:lessThan` and
`sh:lessThanOrEquals` property shapes for `verify.shacl_pairs`, so those two
parameters are inside the profile on property shapes with an IRI value.
Known gap: the fixed corpus has no property-pair case (adding one would change
its default output), so the always-on corpus test does not compare the engines
on these parameters. The three pinned W3C pair cases below are their only
engine comparison here, and they run only when `SXC_W3C_SHACL_SUITE`,
`SXC_JENA_HOME` and `SXC_JAVA` are set; `reason` itself runs pySHACL only.
SHACL vocabulary is checked across the whole shapes graph: an unused or
ill-formed path node is outside the profile too. A separate data graph is parsed
and may not use `owl:imports`; it is not otherwise profile-checked, since the
engines take shapes only from the shapes graph. A case outside the profile is
`not_run` with one reason, chosen in this order, and the SHACL term names that
caused it in `features`:

| Reason | Meaning |
| --- | --- |
| `suite_not_pinned` | the content digest differs from the pinned suite (below); nothing runs, or with `--allow-unpinned-suite` the `w3c:suite` check carries it |
| `duplicate_entry` | the same entry is listed more than once, by one manifest or several, so which listing describes it is ambiguous |
| `unsupported_entry_type`, `status_not_approved` | not an approved `sht:Validate` entry |
| `missing_graph`, `outside_suite`, `non_turtle` | the data or shapes graph is absent, outside `tests/core/`, remote or not a `.ttl` file |
| `malformed_graph` | the shapes graph, or a separate data graph of an otherwise in-profile case, is not valid Turtle |
| `sparql` | SHACL-SPARQL or SHACL-AF vocabulary (`sh:sparql`, `sh:declare`, `sh:rule`, ...) |
| `complex_path` | a non-IRI `sh:path` (such as a sequence path written as an RDF list) or any path expression (`sh:oneOrMorePath`, `sh:inversePath`, ...) |
| `closed_shape` | `sh:closed` or `sh:ignoredProperties` |
| `unsupported_target` | `sh:targetSubjectsOf`, `sh:targetObjectsOf`, an `owl:Class` shape without `rdfs:Class` |
| `non_iri_focus` | a literal or blank `sh:targetNode`, or a literal focus node in the expected report |
| `unsupported_component` | any other SHACL term on a shape or in the graph, or `owl:imports` in the shapes graph or a separate data graph (feature `owl_imports`), which an engine could follow |
| `unsupported_value` | an allowed key with a value outside the profile (non-numeric bound, `sh:Info` or custom severity, more than one severity, literal `sh:class`, non-IRI `sh:targetClass`, two `sh:path` values, a `sh:property` value without `sh:path`) |
| `blank_node_term`, `relative_iri` | the expected report names a blank node or a document-relative IRI (also as a datatype, component or severity), which cannot be identified across graphs; a network-path reference (`//host/...`) resolves to another host and is not detected |
| `malformed_expected` | the expected report is not exactly one consistent `sh:ValidationReport` |

### Expected reports and comparison

The expected report is the entry's `mf:result`. It uses the same canonical
multiset as the fixed corpus, `(focus, path, component, severity, value)`, with
two differences required by the suite: `sh:resultPath` is absent for node-shape
results and `sh:value` may be absent, and both are compared as present or absent.
`sh:sourceShape` is optional in the suite and is not compared, as are result
node typing and messages. Duplicate results are kept. An engine report must
satisfy the fixed corpus's strict parser rules otherwise; a blank node in it is
an opaque term that no expected term equals, so it fails instead of being
dropped. Numbers compare by exact value, as in the fixed corpus. A pass is
therefore weaker than the suite's full-compliance criterion, an isomorphic
report: `sh:sourceShape`, messages and the datatype or lexical form of numeric
values are not compared, and the result's `not_proven` says so.

### Pin, provenance and licence

The suite is pinned at w3c/data-shapes
`1dfcd9f30cab70ac02b049611eeba451fa1308e7` (committed 2026-10-09). The pin is a
SHA-256 over the sorted suite-relative paths and bytes of every core manifest
and graph file the stage reads, each framed by its length: 121 files,
`27d212e662936162ed5707f57ab927e1a6a33e7e487844c71d2e0b704e53725b`. The digest,
not the commit label, decides whether the suite is pinned. Bytes are not
normalized, so a checkout that rewrites line endings is not the pinned content.
`result.inputs` records `w3c_suite_commit` (the pinned commit when the digest
matches, else empty; no commit label in the checkout is trusted),
`w3c_suite_sha256`, `w3c_suite_files` and `w3c_suite_pinned`. A different digest
makes every case `not_run` (`suite_not_pinned`) and no engine starts.
`--allow-unpinned-suite` runs it anyway, but adds a `w3c:suite` check that is
`not_run` (`suite_not_pinned`), so the stage cannot pass, and a `not_proven` line
that the expected reports are not verified as the W3C suite's and the results
are not comparable with the recorded baseline.

The suite's `LICENSE.md` licenses it under the
[W3C Software and Document License](https://www.w3.org/Consortium/Legal/copyright-software).
semantic-crosscheck reads it at test time and does not redistribute it. No suite
file is copied into this repository: unit tests use original synthetic manifests
in the suite's Turtle format, and CI downloads the pinned tarball. Under the
licence's 2023 text, copying suite files would require the full notice, the
existing notices and a note of changes, and the copies would stay under that
licence rather than MIT.

CI fetches `https://codeload.github.com/w3c/data-shapes/legacy.tar.gz/<commit>`,
checks its SHA-256
(`6213a0a58b9fd812b9659d9c0ceba67448f449fc4ebe22a459f1fe3e778c3646`), extracts
only `data-shapes-test-suite/` and `LICENSE.md` with tarfile's `data` filter,
exports `SXC_W3C_SHACL_SUITE` and checks the content digest before the tests.
GitHub has regenerated archive bytes before; such a change fails the checksum
step, and with it the integration job, closed rather than running an unverified
suite. To re-pin, download the archive, check that `load_w3c_suite` on its
extract still gives the content digest above, and only then replace the archive
checksum in the workflow.

### Observed results

On 2026-10-24, with pySHACL 0.40.1, RDFLib 7.6.0, Apache Jena 6.2.0 and Temurin
Java 21 on the pinned suite, 6 of the 98 core entries were inside the profile and
both engines matched all of their expected reports (12 checks passed, 184
not_run). Since 0.11.0, the property-pair parameters bring three
more entries into the profile; on 2026-10-26, with the same pySHACL, RDFLib,
Jena and Java, 9 of the 98 entries are inside it and both engines match all of
their expected reports (18 checks pass, 178 not_run):

| Case | Expected results | pySHACL | Jena |
| --- | ---: | --- | --- |
| `core/node/class-001` | 2 | pass | pass |
| `core/node/class-003` | 5 | pass | pass |
| `core/property/class-001` | 2 | pass | pass |
| `core/property/lessThan-001` | 3 | pass | pass |
| `core/property/lessThan-002` | 4 | pass | pass |
| `core/property/lessThanOrEquals-001` | 2 | pass | pass |
| `core/property/maxInclusive-001` | 2 | pass | pass |
| `core/property/minExclusive-001` | 2 | pass | pass |
| `core/property/minExclusive-002` | 2 | pass | pass |

`core/property/lessThan-002` compares an integer with a string, which SHACL
counts as incomparable and therefore a violation; both engines report it. The
other 89 entries are `not_run`: `unsupported_component` 50,
`non_iri_focus` 18, `complex_path` 14 (including `core/path/path-oneOrMore-001`
and the unused ill-formed paths of `core/path/path-unused-001`),
`unsupported_target` 4, `closed_shape` 2 and `sparql` 1. No pinned core case
puts `sh:minInclusive` inside the profile (its node-level cases target literal
focus nodes), so that bound remains covered by the fixed corpus only. The stage
status on the pinned suite is therefore `not_run` (exit 1), never `pass`; read
the per-case statuses. An engine that fails an in-profile case is a `fail`
check. The gated integration test pins this exact outcome, the expected result
counts and the reason counts, so a change in either direction fails it; it runs
when `SXC_W3C_SHACL_SUITE` (an extract of the pinned tarball, or a checkout that
keeps its line endings), `SXC_JENA_HOME` and `SXC_JAVA` are set:

```console
python -m unittest discover -s tests -p "test_shacl_w3c.py" -v
```

## SHACL 1.2 draft corpus (`--shacl12`, since 0.53.0)

SHACL 1.2 is a Working Draft family (Core WD 2026-10-14, Node
Expressions, Inference Rules), not a Recommendation. This mode is
preparation, not implementation: a small fixed corpus of draft-feature
cases with hand-written expected reports under the draft semantics, run
through pySHACL, Apache Jena, shacl-engine and (since 0.54.0) the
SemOps Rust engine, recording per engine
whether it already matches the draft expectation (`supported`), runs but
answers differently (`unsupported`), errors, or is unavailable
(`not_run`). An unsupported draft feature is a recorded fact, never a
conformance failure. Each engine is independently optional in this mode;
a missing engine is `not_run`, not a stage error. `--shacl12` cannot
combine with `--w3c-suite` or `--shacl12-suite`.

```console
python skills/semantic-crosscheck/scripts/sxc.py shacl-corpus --shacl12
```

Checks are `shacl12:<engine>:<case>` with `support`, `feature` and
`spec` in the detail. Comparison is over (focus, path, component,
severity) tuples; the conforms flag is recorded but does not decide
support (shacl-engine 1.1.6 reports conforms=false for Warning-only
reports).

| Case | Draft feature | Draft expectation | SHACL 1.0 answer |
|---|---|---|---|
| `target_where` | `sh:targetWhere` (Core 3.1.3.6) | the adult without `ex:votedFor` violates minCount | no target, conforms |
| `derived_values` | `sh:values` + `shnex:pathValues` derived property | only the childless part violates minCount | both parts violate |
| `sparql_rule` | `sh:rule` / `sh:SPARQLRule` inference | inferred `ex:childOf` satisfies minCount, conforms | minCount violation |
| `explicit_shape_target` | `sh:shape` in the data graph (Core 3.1.3.7) | the named node violates minCount | no target, conforms |

As measured in v0.53.0, pySHACL 0.40.1, Apache Jena 6.2.0 and
shacl-engine 1.1.6 are all `unsupported` on all four cases: none of the
three engines implements these draft features yet. Since v0.54.0 the
SemOps engine (`shacl` 0.34.2, `semops_shacl.py`) is the positive
control: measured 2026-12-15 it is `supported` on `target_where`,
`derived_values` and `explicit_shape_target`, which proves the
hand-written expectations are attainable, and `unsupported` on
`sparql_rule` (rules do not run under its default inference, and its
rule runner rejects the draft rule's prefix declaration). Re-check the
matrix when the drafts or an engine release moves; do not build on
draft semantics until they stabilize.

## SHACL 1.2 official suite, all lanes (`--shacl12-suite`, since 0.54.0)

`--shacl12-suite [DIR]` runs the SemOps engine over the official SHACL 1.2
test suite in the same pinned w3c/data-shapes checkout as `--w3c-suite`
(without `DIR`, `SXC_W3C_SHACL_SUITE` supplies it). Since 0.58.0 every
lane the suite's top manifest includes is enumerated — `core`, `sparql`,
`node-expr`, `inference-rules` and `ui` under `shacl12-test-suite/tests/`
(the `sparql-rl` directory is not in that manifest and stays out). The
pin moved to `4198021` (2026-12-19); the Data Shapes WG charter runs to
2027-06-30. SHACL 1.2 is still a Working Draft family, so this is
draft tracking against a moving suite, not conformance. The suite is read
in place under the W3C Software and Document License and never copied
into this repository; a digest over every Turtle file in those lanes
decides "pinned", exactly like the SHACL 1.0 suite, and an unpinned
suite runs nothing unless `--allow-unpinned-suite` is given, in which
case `shacl12_suite:suite` is `not_run` and the stage cannot pass.
Manifests are parsed with pyoxigraph, because suite files use RDF 1.2
reifier syntax rdflib rejects.

Checks are `shacl12_suite:semops:<case>` with `support`
(`supported`/`unsupported`/`error`) in the detail; a case passes when
its outcome was classified. Core case ids keep their pre-0.58.0 form;
other lanes carry their lane as prefix. `sht:Validate` entries run
against SemOps. Since 0.59.0 `sht:EvalNodeExpr` (276) and `sht:Infer`
(42) entries run against the PurRDF oracle (`purrdf` 5.1.1, Python
3.13+; `not_run` without it) as `shacl12_suite:purrdf:<case>`, compared
on expected outputs with numeric literals by value and blank nodes up
to isomorphism; measured 2026-12-19: EvalNodeExpr 264 supported / 9
unsupported / 3 engine errors, Infer 41 supported / 1 unsupported.
`sht:EvalOrder` (4, proposed) has no recorded runner and stays
`not_run` with its entry type as the reason — enumerated, never
silently dropped. A `sht:Failure` expected result runs too: support
means the engine actually failed. Both suite engines are in-process,
while the subprocess engines would make hundreds of cases a
process-per-case matrix; they keep the four-case draft matrix above. A result whose expected path is a blank node
(complex paths) is compared on (focus, component, severity) only, and
the conforms flag is recorded but does not decide support (SemOps
reports conforms=false for Warning-only reports).

```console
python skills/semantic-crosscheck/scripts/sxc.py shacl-corpus --shacl12-suite
```

Measured 2026-12-19 on the pinned suite (`4198021`) with `shacl` 0.35.0,
609 entries in all: core 137 `supported`, 24 `unsupported`, 1 engine
error of 162 approved (11 proposed `not_run`); sparql 71 `supported`
(62 reports and 9 expected failures), 16 `unsupported`, 10 engine
errors of 98 approved (2 proposed and 1 reifier-focus case whose
expected report is not readable as tuples are `not_run`); node-expr
6 `supported`, 2 `unsupported` of 8 approved `sht:Validate` entries;
inference-rules 0 `supported`, 6 `unsupported` of 6 approved
`sht:Validate` entries. This is draft tracking, not SHACL 1.2
conformance.

## Runtime verification

Verified on 2026-10-23 with pySHACL 0.40.1, RDFLib 7.6.0, Apache Jena 6.2.0 and
Eclipse Temurin Java 21.0.12.1+1. The official Jena [release page](https://jena.apache.org/download/)
and [SHACL CLI documentation](https://jena.apache.org/documentation/shacl/)
describe this distribution and command. The shipped `bin/shacl` and
`bat/shacl.bat` both use the public main class `shacl.shacl`; actual
`shacl.shacl version` printed `Apache Jena SHACL version 6.2.0`.

The [Apache Jena binary archive](https://dlcdn.apache.org/jena/binaries/apache-jena-6.2.0.zip)
matched its [official SHA-512 checksum](https://downloads.apache.org/jena/binaries/apache-jena-6.2.0.zip.sha512):

```text
fb97634215b4667124bdbe4f42efc25d4dc4e9046b70bfa702d7a71e1a8aed049ec79a38eb469cf0e13b18724cc024adec3cc35113a24e8fa62aa66091d7431e
```

The optional Windows x64 Temurin JRE archive selected by the official
[Adoptium Java 21 assets API](https://api.adoptium.net/v3/assets/latest/21/hotspot?architecture=x64&image_type=jre&os=windows&vendor=eclipse)
matched the API's SHA-256 checksum:

```text
d35f31e712f0fcf6ac5a093edc90204fbff22f720ba3950bd09d331d5e621636
```

Reproduce the actual engine test with `SXC_JENA_HOME` and `SXC_JAVA` set:

```console
python -m unittest discover -s tests -p "test_shacl_corpus*.py" -v
```

Without both explicit runtime variables, the actual Jena integration test skips;
parser, pySHACL, subprocess bounds, descendant cleanup and failure tests still
run. Unit tests substitute only the external Java command boundary when testing
bad output, retaining actual subprocess execution and strict parsing.
