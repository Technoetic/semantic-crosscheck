#!/usr/bin/env python3
"""semantic-crosscheck command line.

    python sxc.py <stage> [--config crosscheck.toml] [--out DIR] [options]

Stages: doctor, demo, build, reason, cube, verify, report, cube-install, counterexample,
cube-replay, tlp, shacl-corpus, expect, shacl-repair, grain, okf, boundary-schema, semantic-preflight,
sql-structure, knowledge-evolution, data-rules, measure-oracle, plan-compare, ontop, robot, rdfunit,
contracts, self-audit, morph-kgc, odcs, ossie, pgvector-defaults, decisions, claims, universes, census, impact,
error-report, guardrail, constant-sensitivity, report-audit, challenge, signature, pairs, oracle-ledger,
shacl12-profile, sssom, mapping-evidence.
Each stage writes <out>/<stage>/result.json (counts and check ids only, never row values) and exits with
0 pass, 1 a check failed or could not run, 2 configuration or usage error, 3 environment missing.

- --config names the configuration. Given explicitly, it must exist (a typo must not turn a check off); without it,
  ./crosscheck.toml is used, and only doctor and cube-install may run without one.
- The stage's previous result.json is removed before the stage runs, so an interrupted or killed run cannot leave an
  earlier verdict for report to trust. A new output directory gets a .gitignore of `*`: results, generated files and
  logs belong to the local run, not to the user's repository.
- An unexpected exception is reported by type and location only: exception messages (database errors in particular)
  can quote row values. SXC_DEBUG=1 prints the full traceback for local debugging.
"""

import sys

if sys.version_info < (3, 11):   # checked before importing the package, which needs tomllib (Python 3.11)
    sys.stderr.write(f"semantic-crosscheck needs Python 3.11 or newer (this is {sys.version_info[0]}.{sys.version_info[1]}): "
                     "run sxc.py with a newer python\n")
    sys.exit(3)

import argparse  # noqa: E402
import hashlib  # noqa: E402
import importlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import traceback  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

from semantic_crosscheck import VERSION, config, mutation_coverage, provenance  # noqa: E402
from semantic_crosscheck.result import (  # noqa: E402
    EXIT_CONFIG, EXIT_FAIL, Result, StageError, _protected_resolved_set,
    _real_existing_dir, argv_option, discard, discard_own_report,
    discard_own_verdict, inputs_fingerprint,
)

_UNRESOLVED = object()
_STANDALONE_NO_CFG = {
    "counterexample", "cube-replay", "tlp", "shacl-corpus",
    "shacl-repair", "knowledge-evolution", "boundary-schema", "plan-compare", "morph-kgc",
    "pgvector-defaults", "error-report", "oracle-ledger", "shacl12-profile", "sssom", "mapping-evidence",
}

STAGES = {
    "doctor": "doctor",
    "demo": "stage_demo",
    "build": "stage_build",
    "reason": "stage_reason",
    "cube": "stage_cube",
    "verify": "stage_verify",
    "report": "report",
    "cube-install": "cube_install",
    "counterexample": "counterexample",
    "cube-replay": "cube_replay",
    "tlp": "tlp",
    "shacl-corpus": "shacl_corpus",
    "expect": "expect",
    "shacl-repair": "shacl_repair",
    "grain": "grain",
    "okf": "okf",
    "knowledge-evolution": "knowledge_evolution",
    "boundary-schema": "boundary_schema",
    "semantic-preflight": "semantic_preflight",
    "sql-structure": "sql_structure",
    "data-rules": "stage_data_rules",
    "measure-oracle": "measure_oracle",
    "plan-compare": "plan_compare",
    "ontop": "stage_ontop",
    "robot": "stage_robot",
    "rdfunit": "stage_rdfunit",
    "contracts": "stage_contracts",
    "self-audit": "stage_self_audit",
    "morph-kgc": "morph_kgc",
    "odcs": "odcs",
    "ossie": "ossie",
    "pgvector-defaults": "pgvector_defaults",
    "decisions": "astra_spec",
    "claims": "astra_spec",
    "universes": "astra_spec",
    "census": "spanner_cg",
    "impact": "spanner_cg",
    "error-report": "error_report",
    "guardrail": "flashprove",
    "constant-sensitivity": "constant_sensitivity",
    "report-audit": "report_audit",
    "challenge": "challenge_contract",
    "signature": "signature",
    "pairs": "pair_binding",
    "oracle-ledger": "oracle_ledger",
    "shacl12-profile": "shacl12_profile",
    "sssom": "sssom",
    "mapping-evidence": "mapping_evidence",
}
NEEDS_CONFIG = {"demo", "build", "reason", "cube", "verify", "report", "expect", "grain", "semantic-preflight",
                "data-rules", "measure-oracle", "ontop", "robot", "rdfunit", "contracts", "odcs", "ossie",
                "decisions", "claims", "universes", "census", "impact", "guardrail", "constant-sensitivity",
                "report-audit", "challenge", "signature", "pairs"}
DIAGNOSTIC_STAGES = {"shacl-repair", "grain", "okf", "knowledge-evolution", "boundary-schema", "semantic-preflight",
                     "measure-oracle", "plan-compare", "ontop", "robot", "rdfunit", "contracts", "self-audit",
                     "morph-kgc", "odcs", "ossie", "pgvector-defaults", "decisions", "claims", "universes", "census", "impact",
                     "error-report", "guardrail", "constant-sensitivity", "report-audit", "challenge", "signature",
                     "pairs", "oracle-ledger", "shacl12-profile", "sssom", "mapping-evidence"}
DEFAULT_CONFIG = "crosscheck.toml"


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


class _AuditUsageError(Exception):
    """An audit parser error whose untrusted argparse message is never rendered."""


class _AuditParser(argparse.ArgumentParser):
    def error(self, _message):
        raise _AuditUsageError()


def parser(*, audit_errors=False) -> argparse.ArgumentParser:
    parser_type = _AuditParser if audit_errors else argparse.ArgumentParser
    p = parser_type(prog="sxc.py", description="Cross-check a PostgreSQL 17 closure, SHACL rules, OWL reasoning and a Cube semantic layer.")
    p.add_argument("--version", action="version", version=f"semantic-crosscheck {VERSION}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=None, help="path to crosscheck.toml; it must exist when given (default: "
                                                        "./crosscheck.toml, optional for doctor and cube-install; "
                                                        "standalone synthetic stages reject --config)")
    common.add_argument("--out", default=None, help="output directory (default: .sxc next to the config)")
    common.add_argument("--quiet", action="store_true", help="print only the summary line")
    common.add_argument("--universe", default=None, metavar="ID",
                        help="run this stage for one configured [universes.<id>] selection (ASTRA delta universe: "
                             "applies inherited option overrides and records inputs.universe)")
    sub = p.add_subparsers(dest="stage", required=True, metavar="stage")

    s = sub.add_parser("doctor", parents=[common], help="check Python, PostgreSQL 17, role privileges and optional components")
    s.add_argument("--require", type=_csv, default=["core"], help="components that must be ready: core,reason,cube (default: core)")
    s.add_argument("--maturity", action="store_true",
                   help="also report the diagnostic stage maturity registry (stable/beta/experimental)")
    s.add_argument("--coverage", action="store_true",
                   help="include read-only platform/CI verification coverage matrix and Cube install near-miss diagnostics")

    s = sub.add_parser("demo", parents=[common], help="load the synthetic demo data with the loader role")
    s.add_argument("--variant", choices=["clean", "dirty"], default="clean")
    s.add_argument("--seed", type=int, default=20261013)
    s.add_argument("--scale", type=int, default=1)

    s = sub.add_parser("build", parents=[common], help="shape violation views and hierarchy closures in the output schema")
    s.add_argument("--hierarchy", default="", help="build only this hierarchy")

    s = sub.add_parser("reason", parents=[common], help="SHACL (pySHACL) and OWL (HermiT) cross-checks against SQL")
    s.add_argument("--only", type=_csv, default=["shacl", "owl"], help="shacl,owl (default: both)")
    s.add_argument("--shacl-gold", action="store_true",
                   help="also validate each SHACL value group a second time with OWL-RL inference and compare the "
                        "two runs shape by shape (shacl:gold:<shape>); a disagreement never changes a shacl verdict")
    s.add_argument("--elk", action="store_true",
                   help="also classify an OWL 2 EL ontology with ELK and report its inferred subsumptions (owl:elk); "
                        "a DL ontology leaves only a not_proven line, and ELK never changes a HermiT verdict")
    s.add_argument("--oops", action="store_true",
                   help="also scan the generated ontology with the OOPS! service (oops:<code>); the ontology is "
                        "uploaded, and a scan that cannot run leaves oops:scan not_run")
    s.add_argument("--astrea", action="store_true",
                   help="also validate the Astrea-derived shapes (astrea.py) with pySHACL and compare them with the "
                        "SQL definitions (shacl:astrea:<id>); a disagreement never changes a shacl verdict")
    s.add_argument("--jena", action="store_true",
                   help="also validate each SHACL value group with Apache Jena and compare its report with "
                        "pySHACL's (shacl:jena:<group>); Jena unavailable leaves the group not_run")
    s.add_argument("--jena-home", default=None,
                   help="Apache Jena distribution directory (default: SXC_JENA_HOME); its lib/ must contain a "
                        "jena-shacl-*.jar")
    s.add_argument("--subset-acceptance", action="store_true",
                   help="with --jena: also check that pySHACL's accepted set is a subset of Jena's accepted set "
                        "(reason:subset:jena:<group>); reference-only acceptance is disclosed, not a failure")
    s.add_argument("--owlrl", action="store_true",
                   help="also close an OWL 2 RL ontology with owlrl and compare its inferred node-class typings "
                        "with the asserted subclass typings (owl:owlrl); a DL or EL ontology leaves only a "
                        "not_proven line, and owlrl never changes a HermiT verdict")
    s.add_argument("--synthetic-witnesses", action="store_true", help="also exercise configured OWL definitions on small synthetic graphs; "
                                                                         "does not remove real-data coverage limitations")
    s.add_argument("--explain-inconsistency", action="store_true", help="after an OWL inconsistency, run bounded same-HermiT axiom localization")
    s.add_argument("--explain-max-axioms", type=int, default=128, help="maximum diagnostic axiom groups (default: 128)")
    s.add_argument("--explain-max-checks", type=int, default=64, help="maximum explanation subset checks (default: 64)")
    s.add_argument("--explain-timeout-ms", type=int, default=10000, help="total explanation process deadline in milliseconds (default: 10000)")
    s.add_argument("--explain-max-explanations", type=int, default=1,
                   help="maximum verified generated-group explanations; 1 disables enumeration (default: 1)")
    s.add_argument("--explain-max-search-nodes", type=int, default=256,
                   help="maximum admitted alternative-explanation search nodes (default: 256)")

    s = sub.add_parser("robot", parents=[common], help="ROBOT cross-configuration diff, OWL 2 profile check and SPARQL rules (diagnostic)")
    s.add_argument("--other-config", default=None, required=True,
                   help="second configuration file whose generated ontology is compared with --config's (required)")
    s.add_argument("--profile", default="auto", choices=["auto", "EL", "QL", "RL", "DL"],
                   help="OWL 2 profile for robot:profile (default: auto, the detected profile)")
    s.add_argument("--verify-queries", default=None,
                   help="SPARQL rule file or directory for robot:verify (optional)")
    s.add_argument("--extract-method", default=None, choices=["BOT", "TOP", "STAR"],
                   help="SLME module extraction around the ontology classes for robot:extract (optional)")
    s.add_argument("--verify-extract", action="store_true",
                   help="with --extract-method: cross-check seed-signature entailment preservation against the full ontology (robot:extract_entailments)")
    s.add_argument("--report-fail-on", default=None, choices=["ERROR", "WARN", "INFO", "none"],
                   help="OBO QC report threshold for robot:report (optional)")

    s = sub.add_parser("rdfunit", parents=[common], help="schema-derived minimum-count tests (diagnostic)")
    s.add_argument("--minimum", type=int, default=1,
                   help="minimum rows each entity must have (default: 1)")

    s = sub.add_parser("contracts", parents=[common], allow_abbrev=False,
                       help="specification-lock snapshot, drift check and controlled gold-path move (diagnostic)")
    s.add_argument("--snapshot", default=None, metavar="FILE",
                   help="write an atomic SHA-256 specification lock of --config and gold SQL to FILE")
    s.add_argument("--check", default=None, metavar="FILE",
                   help="compare --config and gold SQL against pinned specification lock FILE")
    s.add_argument("--move", default=None, metavar="FILE",
                   help="relocate a locked gold SQL path in FILE only when its normalized statement digest is unchanged")
    s.add_argument("--gold-id", default=None, metavar="ID",
                   help="gold query id to relocate (required with --move)")
    s.add_argument("--to-sql", default=None, metavar="PATH",
                   help="new config-relative SQL path for --gold-id (required with --move)")
    s.add_argument("--force", action="store_true",
                   help="allow --snapshot to overwrite an existing lock file")

    s = sub.add_parser("self-audit", parents=[common], allow_abbrev=False,
                       help="offline negative-control falsification, AST assert check, SQL anti-cheat and seam check (diagnostic)")
    s.add_argument("--falsify", action="store_true",
                   help="run the offline negative-control tamper-rejection suite and AST zero-assert check")
    s.add_argument("--forbid-optimize", action="store_true",
                   help="refuse execution when Python runs with -O (__debug__ is False)")
    s.add_argument("--sql-anti-cheat", action="store_true",
                   help="scan configured gold SQL files and shape sql_violation predicates for forbidden/restricted tokens")
    s.add_argument("--allowlist", default=None, metavar="FILE",
                   help="allowlist file (<target_id>:<TOKEN> lines) for restricted SQL tokens (--sql-anti-cheat)")
    s.add_argument("--allowlist-sha256", default="", metavar="HEX",
                   help="expected SHA-256 digest pinning --allowlist (--sql-anti-cheat)")
    s.add_argument("--seam-check", action="store_true",
                   help="verify symbol-for-symbol seam continuity across build, reason, cube and verify results in --out")
    s.add_argument("--shacl-preflight", action="store_true",
                   help="check configured [[shapes]] offline for unsatisfiable numeric bounds, pair cycles and subsumption")
    s.add_argument("--revisit-before", default=None, metavar="FILE",
                   help="earlier stage result.json or report.json for generational revisit diff (with --revisit-after)")
    s.add_argument("--revisit-after", default=None, metavar="FILE",
                   help="later stage result.json or report.json for generational revisit diff (with --revisit-before)")
    s.add_argument("--fail-on-regression", action="store_true",
                   help="fail self_audit:revisit_diff when any previously passing check regressed to fail or error")

    s.add_argument("--fail-on-coverage-loss", action="store_true",
                   help="fail on loss of current required-stage evidence in two reports (not_run if unavailable)")
    s.add_argument("--control-balance", default=None, metavar="FILE",
                   help="audit a covariate-matched control sample JSON contract (seed, shortfall, SMD balance)")
    s.add_argument("--representation-audit", default=None, metavar="FILE",
                   help="audit numeric representation vectors JSON for uninitialized or degenerate outputs")
    s.add_argument("--query-provenance", default=None, metavar="FILE",
                   help="audit query truncation, table build provenance, basis tier and reported-vs-artifact count bindings")
    s.add_argument("--stratified-falsify", action="store_true",
                   help="run the 4x3 stratified error-class x severity negative-control matrix with clean-input FPR")
    s.add_argument("--refutation-audit", default=None, metavar="FILE",
                   help="audit SQL equivalence refutation saturation, non-empty branch coverage and ordered-bag regime JSON")
    s.add_argument("--ddl-equivalence", default=None, metavar="FILE",
                   help="compare a DDL evolution statement sequence against fresh CREATE TABLE JSON (DDLCheck)")
    s.add_argument("--epistemic-contracts", default=None, metavar="FILE",
                   help="audit v1 BioQ/AstroQ offline epistemic contract bundle JSON (two-stage merge, rollup, split-half, 3VL, calibration, flip manifest, policy_locked)")

    sub.add_parser("cube", parents=[common], help="generate the Cube model, start Cube and check its metadata")

    s = sub.add_parser("verify", parents=[common], help="V1 strict compare, V2 strata sweep, V3 query shapes, V4 mutation tests")
    s.add_argument("--only", type=_csv, default=["v1", "v2", "v3", "v4"], help="subset of v1,v2,v3,v4 (default: all)")
    s.add_argument("--gold", action="append", default=[], help="limit to this gold query id (repeatable)")
    s.add_argument("--require-gold-observation", action="store_true",
                   help="caller-enforced override: force verify.gold_observation = 'require' regardless of crosscheck.toml")
    s.add_argument("--check-deployed", action="store_true",
                   help="caller-enforced override: force verify.gold_lineage.check_deployed = true regardless of crosscheck.toml; fails with config error if [verify.gold_lineage] is absent")
    s.add_argument("--challenge", default=None, metavar="FILE",
                   help="opt-in challenge.toml FILE: its sha256 must match [challenge] sha256 before verify starts, and "
                        "verify adds challenge:sources and challenge:statement checks")

    s = sub.add_parser("report", parents=[common], help="summarise every stage result into report.md and report.json")
    s.add_argument("--require-doctor", action="store_true",
                   help="require a current passing doctor result recorded for this configuration")
    s.add_argument("--permitted-assumptions", default=None, metavar="LIST",
                   help="opt-in closed allowlist of permitted report assumption codes (comma-separated, or 'none')")
    s.add_argument("--epistemic-audit", action="store_true",
                   help="opt-in self-auditing wiring completeness, composite verdict basis, and 3-way discrepancy triage")
    s.add_argument("--spec-lock", default=None, metavar="FILE",
                   help="opt-in specification lock FILE checked against --config before granting PASS")
    s.add_argument("--failure-attribution", action="store_true",
                   help="opt-in failure attribution block separating parse/execution errors, procedure omissions, "
                        "substantive disagreements and undetermined outcomes")
    s.add_argument("--blast-radius", default=None, metavar="OLD_TOML",
                   help="opt-in blast-radius report: diff OLD_TOML against --config and list affected stages, "
                        "check ids and gold ids (impact:config)")
    s.add_argument("--guardrail-check", default=None, metavar="FILE",
                   help="opt-in guardrail receipt FILE: verify the commit, receipt and current stage results agree "
                        "(guardrail:receipt)")
    s.add_argument("--pair-check", action="store_true",
                   help="opt-in: attach the paired artifact source_id summary (pair:source_binding) to report.json")
    s.add_argument("--challenge-check", default=None, metavar="FILE",
                   help="opt-in challenge result.json FILE: attach its challenge:statement/assumptions/dependencies/"
                        "manifest/sources summary (challenge:summary) to report.json")

    s = sub.add_parser("cube-install", parents=[common], help="install the pinned Cube adapter (npm ci --ignore-scripts + SHA-256-pinned native module)")
    s.add_argument("--home", default="", help="install directory (default: per-user cache, or SXC_CUBE_HOME); the other "
                                              "stages then need SXC_CUBE_HOME set to it")
    s.add_argument("--native-file", default="", help="use this already downloaded native tarball (still SHA-256 verified)")
    s.add_argument("--force", action="store_true", help="reinstall even when already installed")

    s = sub.add_parser("counterexample", parents=[common], help="compare two trusted SQL files on generated synthetic fixtures and shrink a mismatch, "
                                                                "or check one closure SQL against BOM metamorphic relations")
    s.add_argument("--reference-sql", default=None, help="reference SELECT file using the synthetic CTE tables (required without --metamorphic-sql)")
    s.add_argument("--candidate-sql", default=None, help="candidate SELECT file using the same synthetic CTE tables (required without --metamorphic-sql)")
    from semantic_crosscheck import mutate
    s.add_argument("--mutation-operator", choices=mutate.OPERATORS, default=None,
                   help="generate deterministic fixtures targeting this mutation operator; supply original and mutant SELECT files")
    s.add_argument("--gold-sql", default=None, metavar="FILE",
                   help="with --mutation-operator: independently authored gold SELECT, checked against original and mutant on the same fixture")
    s.add_argument("--metamorphic-sql", default=None, metavar="FILE", help="instead of two files: one closure SELECT (ancestor, descendant, qty) "
                                                                         "checked against four BOM metamorphic relations; no gold needed")
    s.add_argument("--scenario", choices=["nulls", "duplicate_join", "bom_diamond", "date_boundary", "function_boundary", "bom_exhaustive"], default=None,
                   help="default: nulls, or bom_diamond with --metamorphic-sql, which supports only bom_diamond and "
                        "bom_exhaustive (every connected acyclic BOM up to 4 parts and 5 lines, judged by the exact oracle)")
    s.add_argument("--seed", type=int, default=7, help="deterministic synthetic generator seed")
    s.add_argument("--max-examples", type=int, default=None, help="bounded search examples (default: 64); bom_exhaustive always "
                                                                    "runs every case and refuses a smaller value")
    s.add_argument("--max-shrink-steps", type=int, default=256, help="bounded row-deletion attempts (default: 256)")
    s.add_argument("--shrink-strategy", choices=["rows", "structured"], default="rows",
                   help="rows (default), or constraint-preserving group deletion and value simplification")
    s.add_argument("--witness-schema", default=None, metavar="FILE",
                   help="version 1 typed finite-domain schema; replaces --scenario in two-query search")
    s.add_argument("--solver-timeout-ms", type=int, default=3000,
                   help="total finite-domain solver budget in milliseconds (default: 3000)")
    s.add_argument("--dsn-env", default="SXC_PG_DSN", help="NAME of the environment variable holding the read-only test PostgreSQL DSN")
    s.add_argument("--statement-timeout-ms", type=int, default=10000, help="per-query time limit (default: 10000)")
    s.add_argument("--replay", default=None, help="replay a previously generated fixture with matching SQL hashes")
    s.add_argument("--constraints", default=None, metavar="FILE", help="optional version 1 integrity profile for the fixed synthetic schema; replay requires the exact same file bytes")
    s.add_argument("--constraint-audit", default=None, metavar="FILE",
                   help="opt-in v1 provenance/relaxation manifest; requires constraints and witness schema, rows shrink only; two searches each receive the configured budgets")

    s = sub.add_parser("cube-replay", parents=[common], help="replay a named synthetic mutation through actual Cube models and independent gold SQL")
    s.add_argument("--mutation-operator", choices=mutate.OPERATORS, required=True)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--dsn-env", default="SXC_CUBE_REPLAY_DSN", help="environment variable naming a dedicated throw-away database; never the operational DSN")
    s.add_argument("--allow-scratch-schema", action="store_true", help="explicitly permit creating and cleaning up this invocation's private synthetic schema")
    s.add_argument("--statement-timeout-ms", type=int, default=10000)
    s.add_argument("--replay", default=None, metavar="FILE", help="replay a generated synthetic Cube fixture with matching input bindings")

    s = sub.add_parser("tlp", parents=[common], help="check bounded synthetic TLP partition, NoREC predicate-count, EET expression-equivalence or ValScope value-semantics consistency")
    s.add_argument("--oracle", choices=("tlp", "norec", "eet", "valscope"), default="tlp", help="partition consistency (default), bounded NoREC count(*) predicate consistency, 3VL-safe EET expression equivalence, or ValScope value-semantics consistency")
    s.add_argument("--spec", required=True, metavar="FILE", help="strict version 1 trusted SQL and aggregate specification")
    s.add_argument("--dsn-env", default="SXC_TLP_DSN", help="environment variable holding a dedicated read-only synthetic test connection")
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--max-examples", type=int, default=64)
    s.add_argument("--statement-timeout-ms", type=int, default=10000)
    s.add_argument("--replay", default=None, metavar="FILE", help="replay a generated synthetic fixture bound to the exact spec bytes")
    s.add_argument("--shrink", action="store_true", help="opt into bounded reduction of a confirmed TLP/NoREC/EET/ValScope discrepancy")
    s.add_argument("--max-shrink-steps", type=int, default=200, help="maximum opt-in reduction attempts (default: 200)")

    s = sub.add_parser("boundary-schema", parents=[common], allow_abbrev=False,
                       help="derive exact offline scalar boundary hints as a finite witness schema")
    s.add_argument("--spec", required=True, metavar="FILE", help="strict version 1 scalar column/comparison declaration")

    s = sub.add_parser("semantic-preflight", parents=[common], allow_abbrev=False,
                       help="check authored business definitions and a structured plan offline")
    s.add_argument("--contract", required=True, metavar="FILE", help="strict version 1 business contract")
    s.add_argument("--plan", required=True, metavar="FILE", help="strict version 1 structured plan")
    s.add_argument("--reject-semi-additive", action="store_true",
                   help="fail contracts declaring period_kind=as_of with sum or count aggregation")

    s = sub.add_parser("sql-structure", allow_abbrev=False,
                       help="compare PostgreSQL 17 AST syntax with authored expectations offline")
    s.add_argument("--sql", required=True, metavar="FILE", help="explicit bounded SQL input")
    s.add_argument("--expect", required=True, metavar="FILE", help="strict version 1 structural expectations")
    s.add_argument("--out", metavar="DIR", help="output directory (default: .sxc next to SQL input)")
    s.add_argument("--quiet", action="store_true", help="print only the summary line")

    s = sub.add_parser("measure-oracle", parents=[common], allow_abbrev=False,
                       help="independently recompute one bounded raw-row SUM/COUNT and compare Cube (optional diagnostic)")
    s.add_argument("--spec", required=True, metavar="FILE", help="version 1 or 2 independent raw rule and Cube query")

    s = sub.add_parser("plan-compare", parents=[common], allow_abbrev=False,
                       help="compare full synthetic row bags under two observed PostgreSQL plans (optional diagnostic)")
    s.add_argument("--spec", required=True, metavar="FILE", help="strict version 1 bounded declarative synthetic fixture")
    s.add_argument("--dsn-env", default="SXC_TEST_ADMIN_DSN", help="environment variable naming a dedicated synthetic PostgreSQL connection")
    s.add_argument("--statement-timeout-ms", type=int, default=1000, help="per-statement time limit (default: 1000)")
    s.add_argument("--prepared-cache", action="store_true",
                   help="also compare force_generic_plan vs force_custom_plan over prepared execution (EPSC)")
    s.add_argument("--raw-metadata", action="store_true",
                   help="also compare the indexed/analyzed table against a metadata-stripped raw copy (Radar)")

    s = sub.add_parser("ontop", parents=[common], allow_abbrev=False,
                       help="compare Ontop SPARQL-to-SQL membership answers with direct SQL keys (optional diagnostic)")
    s.add_argument("--entity", action="append", default=[], metavar="NAME",
                   help="limit to this entity (repeatable; default: every single-column-key entity)")
    s.add_argument("--properties", default="", metavar="FILE",
                   help="Ontop JDBC properties file (required: SXC never hands Ontop the DSN password)")

    s = sub.add_parser("shacl-corpus", parents=[common], help="compare pySHACL and Apache Jena against independently expected nonrecursive synthetic reports")
    s.add_argument("--jena-home", default="", help="Apache Jena distribution directory (default: SXC_JENA_HOME)")
    s.add_argument("--timeout-ms", type=int, default=30000, help="per-engine-process deadline in milliseconds")
    s.add_argument("--w3c-suite", nargs="?", const="", default=None, metavar="DIR",
                   help="instead of the fixed corpus, run the W3C data-shapes core cases inside the sxc profile against "
                        "their expected reports; DIR is a w3c/data-shapes checkout (without DIR: SXC_W3C_SHACL_SUITE)")
    s.add_argument("--allow-unpinned-suite", action="store_true",
                   help="with --w3c-suite or --shacl12_suite: run a suite whose content digest differs "
                        "from the pinned commit")
    s.add_argument("--shacl12", action="store_true",
                   help="instead of the fixed corpus, record per-engine (pySHACL, Jena, shacl-engine, SemOps) support "
                        "for SHACL 1.2 Working Draft features against hand-written draft expectations")
    s.add_argument("--include-rudof", action="store_true",
                   help="with --shacl12: also record the external rudof Rust CLI validator (SXC_RUDOF or PATH; not_run when absent)")
    s.add_argument("--include-eyeleng", action="store_true",
                   help="with --shacl12: also record the external eyeleng SRL runner (SXC_EYELENG or PATH; not_run when absent)")
    s.add_argument("--shacl12-suite", nargs="?", const="", default=None, metavar="DIR",
                   help="instead of the fixed corpus, record the SemOps engine per approved Core case of the "
                        "official SHACL 1.2 test suite against its expected reports; DIR is a w3c/data-shapes "
                        "checkout (without DIR: SXC_W3C_SHACL_SUITE)")

    s = sub.add_parser("shacl-repair", parents=[common], allow_abbrev=False,
                       help="validate authored synthetic before/after SHACL repair and retention fixtures")
    s.add_argument("--spec", required=True, metavar="FILE", help="strict version 1 local synthetic repair manifest")
    s.add_argument("--timeout-ms", type=int, default=30000, help="total local validation process deadline (default: 30000)")

    s = sub.add_parser("grain", parents=[common], allow_abbrev=False,
                       help="check independent authored grain contracts and bounded read-only key assumptions")
    s.add_argument("--spec", required=True, metavar="FILE", help="strict version 1 intended-grain and key-provenance contract")
    s.add_argument("--max-rows", type=int, default=100000, help="maximum source or node rows per contract (default: 100000)")

    s = sub.add_parser("okf", parents=[common], allow_abbrev=False,
                       help="export selected metadata-only OKF contracts or preview a local bundle")
    mode = s.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", metavar="DIR", help="new metadata bundle directory (never overwritten)")
    mode.add_argument("--import-preview", metavar="DIR", help="preview only; never apply imported definitions")
    s.add_argument("--select", action="append", default=[], metavar="GOLD_ID", help="explicit selected Gold ID (repeatable, export only)")

    kv = sub.add_parser("knowledge-evolution", parents=[common], allow_abbrev=False,
                        help="replay fixed offline synthetic source-contract checkpoints; no engines")
    kv.add_argument("--history", action="store_true",
                    help="replay the v0.62.0 withdraw_spec and supersede_spec history provenance checkpoints")

    s = sub.add_parser("expect", parents=[common], help="run the gold queries and Cube on a dedicated fixture database and compare "
                                                       "both with the literal expected rows of [[gold.expect]]")
    s.add_argument("--dsn-env", default="SXC_EXPECT_DSN", help="NAME of the environment variable holding the DSN of the dedicated "
                                                               "fixture database (never an operational one)")
    s.add_argument("--allow-fixture-database", action="store_true", help="explicitly permit building the configured views and "
                                                                          "closure tables in that database's output schema, "
                                                                          "and holding SHARE locks on the fixture's source and "
                                                                          "closure tables while the cases run (writers wait)")

    s = sub.add_parser("data-rules", parents=[common],
                       help="evaluate the [data_rules] rule file twice on one read-only snapshot (compiled PostgreSQL "
                            "and independent Python) and certify the lookup views build created")
    s.add_argument("--rule", action="append", default=[], metavar="ID", help="check only this rule id (repeatable); "
                                                                            "a narrowed run never passes")
    s = sub.add_parser("morph-kgc", parents=[common], allow_abbrev=False,
                   help="Morph-KGC RML materialization oracle on fixed synthetic cases (diagnostic; "
                        "SXC_MORPH_KGC_PYTHON, not_run when absent)")
    s.add_argument("--rdf-isomorphic", action="store_true",
                   help="also check a blank-node case and use RDFC-1.0 graph equality (requires pyoxigraph)")
    s = sub.add_parser("odcs", parents=[common], allow_abbrev=False,
                       help="export crosscheck.toml as an ODCS v3.2.0 data contract and lint it with "
                            "datacontract-cli when available (diagnostic)")
    s.add_argument("--export", required=True, metavar="FILE",
                   help="write the ODCS YAML export to FILE (never the config itself)")
    s.add_argument("--require-full-coverage", action="store_true",
                   help="also fail ODCS coverage on partial or unsupported measure and shape declarations")
    s = sub.add_parser("ossie", parents=[common], allow_abbrev=False,
                       help="export crosscheck.toml as an Apache Ossie (OSI v0.1.1) semantic model with "
                            "independent readback and explicit loss disclosure (diagnostic)")
    s.add_argument("--export", required=True, metavar="FILE",
                   help="write the Apache Ossie (OSI) YAML export to FILE (never the config itself)")
    s.add_argument("--require-full-coverage", action="store_true",
                   help="also fail Ossie coverage when partial measures or omitted shapes/hierarchies/OWL/gold exist")
    s = sub.add_parser("pgvector-defaults", parents=[common], allow_abbrev=False,
                       help="detect pgvector 1.0.0 default changes (hnsw.iterative_scan, "
                            "ivfflat.probes), scan SQL for distance filters, and audit "
                            "captured recall/boundary fixtures (diagnostic; no database connection)")
    s.add_argument("--show", required=True, metavar="FILE",
                   help="captured fixture JSON (pg_settings rows + extversion; "
                        "see docs/pgvector-defaults.md for the capture SQL)")
    s.add_argument("--sql", action="append", default=[], metavar="FILE",
                   help="SQL file to scan for WHERE-clause distance filters (repeatable)")
    s.add_argument("--recall", default=None, metavar="FILE",
                   help="captured exact-vs-ANN recall@k and optional vector boundary fixture JSON (version 1)")
    s.add_argument("--min-mean-recall", type=float, default=0.9, metavar="FLOAT",
                   help="minimum acceptable mean recall@k for --recall (default: 0.9)")
    s.add_argument("--min-tail-recall", type=float, default=0.5, metavar="FLOAT",
                   help="minimum acceptable p10 tail recall@k for --recall (default: 0.5)")
    s.add_argument("--fail-on-warning", action="store_true",
                   help="fail instead of only reporting a changed default, a "
                        "distance-filter pattern, or a recall/boundary warning")

    s = sub.add_parser("decisions", parents=[common], allow_abbrev=False,
                       help="validate ASTRA [decisions.<id>] and excluded options; optional human decision log (diagnostic)")
    s.add_argument("--decisions-md", default=None, metavar="FILE",
                   help="write the human-readable decision log (rationale and excluded reasons) to FILE separately "
                        "from result.json")

    s = sub.add_parser("claims", parents=[common], allow_abbrev=False,
                       help="validate ASTRA prior_insights/findings quotes and artifact hashes (diagnostic, offline)")
    s.add_argument("--artifacts", action="append", default=[], metavar="LABEL=PATH",
                   help="local artifact file for a claim artifact label (repeatable)")
    s.add_argument("--lock", default=None, metavar="FILE",
                   help="claims lock FILE with pinned artifact_sha256 values")
    s.add_argument("--write-lock", default=None, metavar="FILE",
                   help="write a claims lock with the current artifact hashes to FILE")

    s = sub.add_parser("universes", parents=[common], allow_abbrev=False,
                       help="validate ASTRA [universes] derivation and report stale universe checks (diagnostic)")
    s.add_argument("--out-root", required=True, metavar="DIR",
                   help="directory holding one result output directory per universe id")

    s = sub.add_parser("census", parents=[common], allow_abbrev=False,
                       help="SpannerCG-style repository census: scan boundary buckets, name collisions and reference scope")
    s.add_argument("--root", required=True, metavar="DIR", help="repository root to scan")
    s.add_argument("--include-fixtures", action="store_true",
                   help="include tests/examples/fixture files in the main scan")

    s = sub.add_parser("impact", parents=[common], allow_abbrev=False,
                       help="blast-radius report: diff --config against --config-new and map changed entries to checks")
    s.add_argument("--config-new", required=True, metavar="FILE", help="newer crosscheck.toml to diff against --config")

    s = sub.add_parser("error-report", parents=[common], allow_abbrev=False,
                       help="offline FlashProve numeric error report: L-inf worst-case error vs self-drift baseline")
    s.add_argument("--spec", required=True, metavar="FILE",
                   help="strict version 1 JSON with expected/actual pairs and an optional self_drift series")

    s = sub.add_parser("guardrail", parents=[common], allow_abbrev=False,
                       help="FlashProve safeguard guardrail receipts: pre-commit rules or bind executed checks")
    s.add_argument("action", choices=["commit", "receipt"],
                   help="commit: pre-commit the guardrail hashes; receipt: bind executed checks to a commit")
    s.add_argument("--receipt", default=None, metavar="FILE",
                   help="commit: FILE to write the commitment; receipt: FILE to write the receipt "
                        "(default: <out>/guardrail/receipt.json)")
    s.add_argument("--commit", default=None, metavar="FILE", help="receipt: commit FILE written by guardrail commit")
    s.add_argument("--only", default=None, metavar="LIST", help="commit scope: comma-separated verify --only stages")
    s.add_argument("--gold", action="append", default=None, metavar="ID", help="commit scope: gold id (repeatable)")
    s.add_argument("--operators", default=None, metavar="LIST", help="commit scope: comma-separated mutation operators")
    s.add_argument("--challenge", default=None, metavar="FILE",
                   help="commit: bind the sha256 of challenge FILE into the commitment")

    s = sub.add_parser("constant-sensitivity", parents=[common], allow_abbrev=False,
                       help="PFE altered-constant case plan: extract config constants and classify gold SQL sensitivity")
    s.add_argument("--cases", type=int, default=4, metavar="N",
                   help="deterministic straddling cases per constant, 1..64 (default: 4)")

    sub.add_parser("report-audit", parents=[common], allow_abbrev=False,
                   help="openai-bsd Meta-Audit: re-derive report.json/report.md from trusted stage results (T1-T4)")

    s = sub.add_parser("challenge", parents=[common], allow_abbrev=False,
                       help="openai-bsd independent challenge contract: build expected statement or verify artifacts")
    s.add_argument("action", nargs="?", choices=["build", "verify", "manifest"], default="verify",
                   help="build: write challenge.json and manifest; verify (default): check artifacts; manifest: re-snapshot")
    s.add_argument("--catalog", default=None, metavar="SNAPSHOT.json",
                   help="optional observed catalog snapshot for gold elaborated signature comparison")

    s = sub.add_parser("signature", parents=[common], allow_abbrev=False,
                       help="fully elaborated statement signature comparison (gold vs Cube) with closed diff_kind")
    s.add_argument("--catalog", default=None, metavar="SNAPSHOT.json",
                   help="observed catalog snapshot JSON (schema_version 1); missing leaves signature:elaborated not_run")
    s.add_argument("--gold", default=None, metavar="ID", help="limit to one gold query id")
    s.add_argument("--write-lock", default=None, metavar="FILE",
                   help="write the sxc-signature-lock/v1 signature digests to FILE")

    sub.add_parser("pairs", parents=[common], allow_abbrev=False,
                   help="check paired artifact source_id binding and artifact digests on disk (diagnostic)")

    s = sub.add_parser("oracle-ledger", parents=[common], allow_abbrev=False,
                       help="audit a recorded oracle execution ledger: retry chains, gate verdicts, "
                            "engine failures kept distinct from findings (diagnostic)")
    s.add_argument("--ledger", required=True, metavar="FILE",
                   help="strict version 1 JSON ledger with per-run oracle records")

    s = sub.add_parser("shacl12-profile", parents=[common], allow_abbrev=False,
                       help="audit a SHACL 1.2 Profiling/Inference Rules declaration: profile "
                            "imports, defined/used shapes, inference provenance, node-expression "
                            "coverage (experimental; Working Draft discipline, not conformance)")
    s.add_argument("--declaration", required=True, metavar="FILE",
                   help="strict version 1 JSON declaration (profiles, inference_rules, "
                        "node_expressions)")

    s = sub.add_parser("sssom", parents=[common], allow_abbrev=False,
                       help="audit SSSOM mapping provenance (justification, overclaims, duplicates) "
                            "and optionally write the normalized TSV export (diagnostic)")
    s.add_argument("--mappings", required=True, metavar="FILE",
                   help="SSSOM TSV mapping set to audit")
    s.add_argument("--export", default=None, metavar="FILE",
                   help="write the normalized, sorted SSSOM TSV export to FILE (never the input)")
    s = sub.add_parser("mapping-evidence", parents=[common], allow_abbrev=False,
                       help="audit scoped mapping identity, provenance and declared evaluation coverage (experimental)")
    s.add_argument("--spec", required=True, metavar="FILE",
                   help="strict version 1 JSON with cases, expected slots and observations")
    return p


def config_path(stage: str, given: str | None) -> Path | None:
    """The configuration to load: an explicit --config must exist; otherwise ./crosscheck.toml, which only doctor
    and cube-install may run without."""
    if stage == "counterexample":
        if given is not None:
            raise StageError("counterexample uses synthetic fixtures, not --config; pass the trusted SQL instead "
                             "(--reference-sql and --candidate-sql, or --metamorphic-sql)", EXIT_CONFIG)
        return None
    if stage in {"cube-replay", "tlp", "shacl-corpus", "shacl-repair", "knowledge-evolution", "boundary-schema", "plan-compare", "morph-kgc", "pgvector-defaults", "error-report", "oracle-ledger", "shacl12-profile", "sssom", "mapping-evidence"}:
        if given is not None:
            raise StageError(f"{stage} uses standalone synthetic inputs, not --config", EXIT_CONFIG)
        return None
    if given is not None:
        p = Path(given)
        if not p.is_file():
            raise StageError(f"--config {p.name}: no such file (check the path; nothing was run)", EXIT_CONFIG)
        return p
    p = Path(DEFAULT_CONFIG)
    if p.is_file():
        return p
    if stage in NEEDS_CONFIG:
        raise StageError(f"no {DEFAULT_CONFIG} in the current directory: pass --config PATH", EXIT_CONFIG)
    return None


def ensure_out(out: Path) -> None:
    """Create the output directory; a new one gets a .gitignore of `*` (a debug server.log can quote row values)."""
    if not out.exists():
        out.mkdir(parents=True)
        (out / ".gitignore").write_text("*\n", encoding="utf-8", newline="\n")


def _write(res: Result, out: Path | None) -> Path | None:
    if out is None:
        return None
    ensure_out(out)
    return res.write(out)


def _brief(detail: dict) -> str:
    items = [f"{k}={v}" for k, v in detail.items() if not isinstance(v, (dict, list))]
    return " ".join(items)[:300]


def _summary(res: Result, path, quiet: bool) -> str:
    standalone = (res.stage in {"cube_replay", "tlp", "shacl_corpus", "shacl_repair", "grain", "okf", "morph_kgc", "odcs",
                                "ossie", "pgvector_defaults", "knowledge_evolution", "boundary_schema", "contracts", "self_audit",
                                "decisions", "claims", "universes", "census", "impact", "error_report", "guardrail",
                                "constant_sensitivity", "report_audit", "challenge", "signature", "pairs", "oracle_ledger",
                                "shacl12_profile", "sssom", "mapping_evidence"}
                  or 'constraint_audit' in res.inputs or 'spec_sources' in res.inputs
                  or getattr(res, '_suppress_paths', False))
    if standalone:
        path = None
    counts = {s: 0 for s in ("pass", "fail", "error", "not_run")}
    for c in res.checks:
        counts[c.status] += 1
    lines = [f"[sxc {res.stage}] {res.status.upper()}  checks: " + ", ".join(f"{n} {s}" for s, n in counts.items())
             + (f"  -> {path}" if path else "")]
    if not quiet:
        for c in res.checks:
            if c.status != "pass":
                lines.append(f"  {c.status.upper():7} {c.id}" + (f"  [{c.config_ref}]" if c.config_ref else "")
                             + (f"  {_brief(c.detail)}" if c.detail else ""))
        for n in res.not_proven:
            lines.append(f"  NOT PROVEN  {n}")
        for n in getattr(res, "_evidence_lines", ()):
            lines.append(f"  EVIDENCE  {n}")
        coverage = getattr(res, "coverage", None)
        if isinstance(coverage, dict):
            from semantic_crosscheck import coverage_matrix
            lines.append(coverage_matrix.format_coverage_summary(coverage))
        if res.next_safe_action:
            lines.append(f"  next: {res.next_safe_action}")
    text = "\n".join(lines)
    return text if standalone else expand(text)


PLUGIN_ROOT = Path(__file__).resolve().parents[3]


def expand(text: str) -> str:
    """Console-only expansion of the path tokens that results use instead of local paths: <python> is the running
    interpreter and <plugin> the plugin root, so a printed hint can be pasted while result.json stays path-free."""
    python = f'"{sys.executable}"' if sys.executable else "python"
    return text.replace("<python>", python).replace("<plugin>", str(PLUGIN_ROOT))


def _db_error_code(e: BaseException) -> str:
    """SQLSTATE of a pg8000 error without its message (messages can quote row values)."""
    arg = e.args[0] if e.args else None
    return arg.get("C", "") if isinstance(arg, dict) else ""


def _crash_note(e: BaseException) -> None:
    if os.environ.get("SXC_DEBUG") == "1":
        traceback.print_exception(e)
        return
    frames = traceback.extract_tb(e.__traceback__)
    where = f" in {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else ""
    print(f"[sxc] unexpected {type(e).__name__}{where}; set SXC_DEBUG=1 to print the traceback (its messages can "
          "quote row values: keep it local)", file=sys.stderr)


def discard_report_files(out: Path | None) -> None:
    """report.md and report.json of an earlier report: a report run that fails (even before the configuration is
    found) must not leave an earlier verdict behind."""
    if out is not None:
        for name in ("report.md", "report.json"):
            (out / name).unlink(missing_ok=True)


def _report_safe_out(out, cfg):
    if out is None:
        return None
    try:
        from semantic_crosscheck import contract_evidence
        contract_evidence.preflight(cfg, out)
        return out
    except Exception:
        return None


def _report_write(res, out, cfg):
    """Carry selected-input capture through the final CLI Result publication."""
    if out is None:
        return None
    from semantic_crosscheck import contract_evidence
    safe = _report_safe_out(out, cfg)
    evidence = getattr(res, '_contract_evidence', None)
    outputs = list(getattr(res, '_contract_report_outputs', ()))
    try:
        if safe is None:
            raise ValueError()
        if evidence is not None and evidence.refresh().invalidated:
            raise ValueError()
        target = _write(res, safe)
        if evidence is not None:
            published = contract_evidence.capture_outputs((target,))[0]
            expected = json.dumps(res.to_dict(), ensure_ascii=False, indent=1).encode('utf-8')
            if published.raw != expected:
                raise ValueError()
            outputs.append(published)
            if evidence.refresh().invalidated:
                raise ValueError()
        return target
    except Exception:
        # Current selection drift may turn an output into an input. Recheck
        # before removing only this run's unchanged artifacts.
        if _report_safe_out(out, cfg) is not None:
            contract_evidence.remove_unchanged(outputs)
        res._suppress_paths = True
        res.add('report_publication', 'error', 'semantic_preflight', reason='protected_or_changed_output')
        res.next_safe_action = 'Review the selected files locally, rerun semantic-preflight, then rerun report.'
        return None


def _audit_cli_inputs(argv, cli):
    """Identify accepted audit spellings and cleanup paths without typed parsing.

    Resolve exact options and unambiguous argparse abbreviations using the same
    command option catalog. No argument error text or input values are rendered.
    """
    if not argv or argv[0] != 'counterexample':
        return None
    command = next(action for action in cli._actions if isinstance(action, argparse._SubParsersAction)).choices['counterexample']
    options = command._option_string_actions
    tokens = argv[1:]
    if '--' in tokens:
        tokens = tokens[:tokens.index('--')]

    def resolve(token):
        name = token.split('=', 1)[0]
        if name in options:
            return options[name]
        matches = [action for option, action in options.items() if name.startswith('--') and option.startswith(name)]
        return matches[0] if len(matches) == 1 else None

    actions = [resolve(token) for token in tokens]
    if not any(action is not None and action.dest == 'constraint_audit' for action in actions):
        return None
    fields = ('constraint_audit', 'out', 'constraints', 'witness_schema', 'reference_sql', 'candidate_sql',
              'replay', 'config', 'gold_sql', 'metamorphic_sql')
    values = dict.fromkeys(fields)
    values['quiet'] = False
    for index, (token, action) in enumerate(zip(tokens, actions)):
        if action is None:
            continue
        if action.dest == 'quiet':
            values['quiet'] = True
        if action.dest not in fields:
            continue
        if '=' in token:
            values[action.dest] = token.split('=', 1)[1]
        elif index + 1 < len(tokens):
            value = tokens[index + 1]
            if not value.startswith('-') or value == '-' or command._negative_number_matcher.match(value):
                values[action.dest] = value
    return argparse.Namespace(**values)


def _audit_usage_failure(args, raw_argv=()):
    from semantic_crosscheck import constraint_audit
    out = Path(args.out) if args.out else Path.cwd() / '.sxc'
    try:
        constraint_audit.prepare_run(args, out)
    except StageError:
        discard_own_verdict(out, 'counterexample', protected_paths=raw_argv, config_hint=args.config)
        out = None  # Unsafe aliases or output errors must not overwrite a source.
    res = Result('counterexample', inputs={'constraint_audit': {'mode': 'constraint_audit'}})
    res.add('stage', 'error', '', reason='invalid_constraint_audit_arguments')
    print(_summary(res, _write(res, out), args.quiet), file=sys.stderr)
    return EXIT_CONFIG


def _diagnostic_cli_inputs(argv):
    """Keep parser failures count-only; do not render untrusted option values."""
    if not argv:
        return None
    offset = 0
    if argv[0] not in DIAGNOSTIC_STAGES:
        # Also sanitize a boundary command preceded by invalid global options.
        # The first recognized stage keeps other commands' dispatch unchanged.
        found = next(((index, value) for index, value in enumerate(argv) if value in STAGES), None)
        if found is None or found[1] not in {'boundary-schema', 'mapping-evidence', 'sssom'}:
            return None
        offset = found[0]
    args = argparse.Namespace(stage=argv[offset], spec=None, config=None, out=None, quiet=False,
                              revisit_before=None, revisit_after=None, control_balance=None,
                              representation_audit=None, query_provenance=None,
                              refutation_audit=None, ddl_equivalence=None, epistemic_contracts=None,
                              export=None, mappings=None, allowlist=None, show=None, recall=None, sql=[],
                              _boundary_inputs=[], _mapping_evidence_inputs=[], _sssom_inputs=[],
                              _mapping_options=[])
    fields = {"--spec": "spec", "--config": "config", "--out": "out",
              "--revisit-before": "revisit_before", "--revisit-after": "revisit_after",
              "--control-balance": "control_balance", "--representation-audit": "representation_audit",
              "--query-provenance": "query_provenance", "--refutation-audit": "refutation_audit",
              "--ddl-equivalence": "ddl_equivalence", "--epistemic-contracts": "epistemic_contracts",
              "--export": "export", "--mappings": "mappings", "--allowlist": "allowlist",
              "--show": "show", "--recall": "recall"}
    tokens = argv[offset + 1:]
    if "--" in tokens:
        tokens = tokens[:tokens.index("--")]
    for index, token in enumerate(tokens):
        option, sep, value = token.partition("=")
        if option == "--quiet":
            args.quiet = True
        if args.stage in ("mapping-evidence", "sssom") and option in ("--spec", "--mappings", "--config", "--export", "--out", "--universe"):
            args._mapping_options.append(option)
        if option == "--sql":
            if sep:
                args.sql.append(value)
            elif index + 1 < len(tokens) and not tokens[index + 1].startswith("--"):
                args.sql.append(tokens[index + 1])
            continue
        if option in fields:
            if sep:
                setattr(args, fields[option], value)
                if args.stage == 'boundary-schema' and option in ('--spec', '--config'):
                    args._boundary_inputs.append(value)
                if args.stage == 'mapping-evidence' and option in ('--spec', '--config'):
                    args._mapping_evidence_inputs.append(value)
                if args.stage == 'sssom' and option in ('--mappings', '--config'):
                    args._sssom_inputs.append(value)
            elif index + 1 < len(tokens) and not tokens[index + 1].startswith("--"):
                setattr(args, fields[option], tokens[index + 1])
                if args.stage == 'boundary-schema' and option in ('--spec', '--config'):
                    args._boundary_inputs.append(tokens[index + 1])
                if args.stage == 'mapping-evidence' and option in ('--spec', '--config'):
                    args._mapping_evidence_inputs.append(tokens[index + 1])
                if args.stage == 'sssom' and option in ('--mappings', '--config'):
                    args._sssom_inputs.append(tokens[index + 1])
    return args


def _diagnostic_output(args):
    if args.out:
        return Path(args.out)
    if args.stage in ("grain", "contracts", "self-audit", "odcs", "ossie", "decisions", "claims", "universes", "census",
                      "impact", "guardrail", "constant-sensitivity", "report-audit", "challenge", "signature",
                      "pairs"):
        return (Path(args.config).parent if args.config else Path.cwd()) / ".sxc"
    return Path.cwd() / ".sxc"


def _diagnostic_prepare(args, out):
    # Reject unusable output containers before any failure path can try writing.
    stage_dir = Path(out) / args.stage.replace("-", "_")
    for directory in (Path(out), stage_dir):
        if directory.exists() and not directory.is_dir():
            raise StageError("diagnostic output unavailable", EXIT_CONFIG)
    outputs = [stage_dir / name for name in ("result.json", "result.json.part")]
    for value in (getattr(args, 'spec', None), args.config):
        if not value:
            continue
        source = Path(value)
        for target in outputs:
            if source.resolve() == target.resolve() or (source.exists() and target.exists() and source.samefile(target)):
                raise StageError("diagnostic output aliases an input", EXIT_CONFIG)
    mod = importlib.import_module(f"semantic_crosscheck.{STAGES[args.stage]}")
    mod.prepare_run(args, out)
    if args.stage != "grain":
        return None, None
    # Load once before any cleanup, and reuse these exact parsed inputs below.
    # Otherwise a gold/revision input named result.json could be removed first.
    cfg_path = config_path(args.stage, args.config)
    before = hashlib.sha256(cfg_path.read_bytes()).hexdigest()
    cfg = config.load(cfg_path)
    sources = [Path(cfg.path), *[g.sql_path(cfg) for g in cfg.gold]]
    if cfg.source.data_revision_sql_file:
        sources.append(cfg.base_dir() / cfg.source.data_revision_sql_file)
    outputs = [Path(out) / "grain" / name for name in ("result.json", "result.json.part")]
    for source in sources:
        for target in outputs:
            if mod._alias(source, target):
                raise StageError("diagnostic output aliases an input", EXIT_CONFIG)
    if hashlib.sha256(cfg_path.read_bytes()).hexdigest() != before:
        raise StageError("diagnostic input changed", EXIT_CONFIG)
    return cfg, before


def _diagnostic_write(res, out, args=None):
    try:
        if res.stage in {'boundary_schema', 'mapping_evidence', 'sssom'} and out is not None:
            mod = importlib.import_module(f'semantic_crosscheck.{res.stage}')
            mod.prepare_run(args, out)
            ensure_out(out)
            mod.prepare_run(args, out)
        if out is not None:
            # Never follow a stale temporary hardlink/symlink when writing.
            (Path(out) / res.stage / "result.json.part").unlink(missing_ok=True)
        return _write(res, out)
    except Exception:
        res.add("diagnostic:output", "error", "", reason="output_unavailable")
        return None


def _diagnostic_usage_failure(args, raw_argv=()):
    stage_name = args.stage.replace("-", "_")
    candidate = _diagnostic_output(args)
    if args.stage in {'boundary-schema', 'mapping-evidence', 'sssom'}:
        # Unsupported argv may conceal an input path. Remove only an unlinked,
        # non-aliased own v1 receipt; perform no new writes.
        discard_own_verdict(candidate, stage_name, protected_paths=raw_argv, config_hint=args.config)
        res = Result(stage_name)
        res.add('stage', 'error', reason='invalid_diagnostic_arguments')
        print(_summary(res, None, args.quiet), file=sys.stderr)
        return EXIT_CONFIG
    out = None
    try:
        _diagnostic_prepare(args, candidate)
        out = candidate
        discard(out, stage_name)
    except Exception:
        # An unverified alias must never delete or overwrite an input; clean only a verified own receipt.
        discard_own_verdict(candidate, stage_name, protected_paths=raw_argv, config_hint=args.config)
        out = None
    res = Result(args.stage.replace("-", "_"))
    res.add("stage", "error", "", reason="invalid_diagnostic_arguments")
    try:
        path = _diagnostic_write(res, out)
    except (OSError, ValueError):
        path = None
    print(_summary(res, path, args.quiet), file=sys.stderr)
    return EXIT_CONFIG


def _expect_prepare(args, out):
    """Parse verified bytes and protect inputs before any output mutation."""
    from semantic_crosscheck import knowledge_sources
    path = config_path('expect', args.config)
    candidate = out if out is not None else path.resolve().parent / '.sxc'
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    cfg = config.load(path)
    knowledge_sources.preflight(cfg, candidate)
    if hashlib.sha256(path.read_bytes()).hexdigest() != before:
        raise StageError('expect: configuration_changed', EXIT_CONFIG)
    return cfg, before, candidate, path


def _expect_verified(cfg, configuration_sha):
    """A stale parsed configuration cannot authorize cleanup or publication."""
    if cfg is None or configuration_sha is None:
        return False
    try:
        return hashlib.sha256(Path(cfg.path).read_bytes()).hexdigest() == configuration_sha
    except (OSError, ValueError):
        return False


def _expect_legacy(cfg, configuration_sha):
    return (_expect_verified(cfg, configuration_sha)
            and not any(getattr(c, 'spec_source', None) is not None for g in cfg.gold for c in g.expect))


def _expect_write(res, out, cfg, configuration_sha):
    """A changed alias must not turn an error-result write into input loss."""
    if out is None:
        return None
    try:
        from semantic_crosscheck import knowledge_sources
        if not _expect_verified(cfg, configuration_sha):
            raise StageError('expect: configuration_changed', EXIT_CONFIG)
        knowledge_sources.preflight(cfg, out)
        ensure_out(out)
        if not _expect_verified(cfg, configuration_sha):
            raise StageError('expect: configuration_changed', EXIT_CONFIG)
        return res.write(out)
    except Exception:
        res._suppress_paths = True
        res.add('stage', 'error', '', reason='protected_output_unavailable')
        return None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    first_stage = next((token for token in argv if token in STAGES), None)
    if first_stage in {'measure-oracle', 'plan-compare'}:
        from semantic_crosscheck import bounded_diagnostics
        return bounded_diagnostics.cli(argv, _summary, ensure_out)
    if argv and (argv[0] == 'sql-structure' or
                 (argv[0].startswith('-') and 'sql-structure' in argv)):
        from semantic_crosscheck import sql_structure
        return sql_structure.cli(argv, parser, _summary)
    if argv and (argv[0] == 'semantic-preflight' or
                 (argv[0].startswith('-') and 'semantic-preflight' in argv)):
        from semantic_crosscheck import semantic_preflight
        return semantic_preflight.cli(argv, parser, _summary)
    if argv and argv[0] == 'okf':
        from semantic_crosscheck import okf
        return okf.cli(argv, parser, _summary)
    cli = parser()
    audit_inputs = _audit_cli_inputs(argv, cli)
    diagnostic_inputs = _diagnostic_cli_inputs(argv)
    try:
        args = (parser(audit_errors=True) if audit_inputs is not None or diagnostic_inputs is not None else cli).parse_args(argv)
    except _AuditUsageError:
        return (_diagnostic_usage_failure(diagnostic_inputs, argv) if diagnostic_inputs is not None
                else _audit_usage_failure(audit_inputs, argv))
    except SystemExit as exc:
        if exc.code:
            known = next((tok for tok in argv if tok in STAGES), None)
            if known:
                sub_act = next((a for a in cli._actions if isinstance(a, argparse._SubParsersAction)), None)
                sub = sub_act.choices.get(known) if sub_act else None
                opt_strings = tuple(sub._option_string_actions) if (sub is not None and sub.allow_abbrev) else ()
                cfg_opt = argv_option(argv, ("--config",), option_strings=opt_strings, unresolved=_UNRESOLVED)
                out_opt = argv_option(argv, ("--out",), option_strings=opt_strings, unresolved=_UNRESOLVED)
                cfg_hint = cfg_opt if isinstance(cfg_opt, str) else None
                if out_opt is _UNRESOLVED:
                    cand = None
                elif isinstance(out_opt, str):
                    cand = Path(out_opt)
                elif known in _STANDALONE_NO_CFG:
                    cand = Path.cwd() / ".sxc"
                elif cfg_opt is _UNRESOLVED:
                    cand = None
                elif isinstance(cfg_opt, str):
                    cand = Path(cfg_opt).parent / ".sxc"
                else:
                    cand = Path.cwd() / ".sxc"
                if known == "report":
                    discard_own_report(cand, protected_paths=argv, config_hint=cfg_hint)
                else:
                    discard_own_verdict(cand, known.replace("-", "_"), protected_paths=argv, config_hint=cfg_hint)
        raise
    stage = args.stage
    if stage == 'boundary-schema':
        args._boundary_inputs = diagnostic_inputs._boundary_inputs
    elif stage in {'mapping-evidence', 'sssom'}:
        options = diagnostic_inputs._mapping_options
        if len(options) != len(set(options)) or '--config' in options or '--universe' in options:
            return _diagnostic_usage_failure(diagnostic_inputs, argv)
        args._mapping_evidence_inputs = diagnostic_inputs._mapping_evidence_inputs
        args._sssom_inputs = diagnostic_inputs._sssom_inputs
    diagnostic_mode = stage in DIAGNOSTIC_STAGES
    audit_mode = stage == "counterexample" and args.constraint_audit is not None
    if stage == "counterexample" and args.scenario is None and args.mutation_operator is None and args.witness_schema is None and args.constraint_audit is None:
        # Operator-directed fixtures have their own generator and reject legacy scenarios.
        args.scenario = "bom_diamond" if args.metamorphic_sql is not None else "nulls"
    if stage == "counterexample" and args.max_examples is None and not (
            args.metamorphic_sql is not None and args.scenario == "bom_exhaustive"):
        args.max_examples = 64   # the exhaustive scenario has no sample size: its case count is fixed
    result_name = stage.replace("-", "_")
    cfg = None
    diagnostic_cfg = diagnostic_cfg_sha = None
    expect_cfg = expect_cfg_sha = None
    expect_legacy_error = False
    report_cfg = report_cfg_sha = None
    out = Path(args.out) if args.out else None
    cand_out = out if out is not None else (
        (Path(args.config).parent if (args.config and stage not in _STANDALONE_NO_CFG) else Path.cwd()) / ".sxc"
    )
    try:
        if stage == "verify":
            # Verify's output is known even when configuration discovery fails.
            try:
                if out is not None or _real_existing_dir(cand_out):
                    mutation_coverage.discard_matrix(cand_out, args.config or DEFAULT_CONFIG)
            except StageError:
                discard_own_verdict(cand_out, result_name, protected_paths=argv, config_hint=args.config or DEFAULT_CONFIG)
                out = None  # An unsafe diagnostic alias must not redirect an error-result write.
                raise
        if stage == 'expect':
            try:
                cfg_file = config_path('expect', args.config)
            except StageError:
                discard_own_verdict(cand_out, result_name, protected_paths=argv, config_hint=args.config or DEFAULT_CONFIG)
                expect_legacy_error = True
                raise
            legacy_candidate = False
            try:
                if not cfg_file.is_symlink() and not getattr(cfg_file, 'is_junction', lambda: False)():
                    raw_expect = cfg_file.read_bytes()
                    if len(raw_expect) <= 1024 * 1024 and b'spec_source' not in raw_expect:
                        legacy_candidate = True
            except OSError:
                pass
            try:
                expect_cfg, expect_cfg_sha, out, cfg_file = _expect_prepare(args, out)
            except StageError:
                discard_own_verdict(cand_out, result_name, protected_paths=argv, config_hint=cfg_file)
                if legacy_candidate:
                    expect_legacy_error = True
                    out = None
                    raise
                out = None
                raise StageError('expect: invalid_or_protected_inputs', EXIT_CONFIG) from None
            except Exception:
                discard_own_verdict(cand_out, result_name, protected_paths=argv, config_hint=cfg_file)
                out = None
                raise StageError('expect: invalid_or_protected_inputs', EXIT_CONFIG) from None
        if diagnostic_mode:
            out = _diagnostic_output(args)
            try:
                diagnostic_cfg, diagnostic_cfg_sha = _diagnostic_prepare(args, out)
            except Exception:
                discard_own_verdict(out, result_name, protected_paths=argv, config_hint=args.config)
                out = None
                raise StageError("invalid diagnostic inputs", EXIT_CONFIG) from None
        if audit_mode:
            from semantic_crosscheck import constraint_audit
            out = out if out is not None else Path.cwd() / ".sxc"
            try:
                args._constraint_audit_replay_raw = constraint_audit.prepare_run(args, out)
            except StageError:
                discard_own_verdict(out, result_name, protected_paths=argv, config_hint=args.config)
                out = None  # Writing an error result must not overwrite the aliased source.
                raise
        if stage in {"cube-replay", "tlp", "shacl-corpus"}:
            # These stages have a fixed standalone output location even when
            # operational configuration is rejected before module dispatch.
            out = out if out is not None else Path.cwd() / ".sxc"
            ensure_out(out)
            discard(out, result_name)
        if stage != 'expect':
            cfg_file = config_path(stage, args.config)
        if out is None:
            out = (cfg_file.resolve().parent if cfg_file else Path.cwd()) / ".sxc"
        if stage == 'report':
            # A selected input may itself be named report.json/result.json.
            # Verify all declared input/output aliases before ensure/cleanup.
            try:
                from semantic_crosscheck import contract_evidence
                protected_inputs = [cfg_file]
                if getattr(args, "spec_lock", None):
                    protected_inputs.append(Path(args.spec_lock))
                contract_evidence.protect_paths(tuple(protected_inputs), out)
                report_raw = cfg_file.read_bytes()
                report_cfg_sha = hashlib.sha256(report_raw).hexdigest()
                contract_evidence.preflight_configuration(report_raw, cfg_file, out)
            except Exception:
                discard_own_report(out, protected_paths=argv, config_hint=cfg_file)
                out = None
                raise StageError('report: invalid_or_protected_inputs', EXIT_CONFIG) from None
            # Legacy parse/validation errors still clear old PASS summaries.
            # Explicit selections were protected above before that can happen.
            report_cfg = config.loads(report_raw, cfg_file)
            try:
                contract_evidence.preflight(report_cfg, out)
                if hashlib.sha256(cfg_file.read_bytes()).hexdigest() != report_cfg_sha:
                    raise StageError('report: configuration_changed', EXIT_CONFIG)
            except Exception:
                discard_own_report(out, protected_paths=argv, config_hint=cfg_file)
                out = None
                raise StageError('report: invalid_or_protected_inputs', EXIT_CONFIG) from None
        if stage == 'expect' and not _expect_verified(expect_cfg, expect_cfg_sha):
            raise StageError('expect: configuration_changed', EXIT_CONFIG)
        ensure_out(out)
        if stage == 'expect' and not _expect_verified(expect_cfg, expect_cfg_sha):
            raise StageError('expect: configuration_changed', EXIT_CONFIG)
        if stage == "verify":
            # Clear before parsing TOML/fingerprinting, as well as in stage_verify.run.
            try:
                mutation_coverage.discard_matrix(out, cfg_file)
            except StageError:
                out = None
                raise
        discard(out, result_name)
        if stage == "report":
            discard_report_files(out)
        inputs = {}
        if cfg_file is not None:
            before = hashlib.sha256(cfg_file.read_bytes()).hexdigest()
            if stage == 'expect':
                if before != expect_cfg_sha:
                    raise StageError('expect: configuration_changed', EXIT_CONFIG)
                cfg = expect_cfg
            elif stage == 'report':
                if before != report_cfg_sha:
                    out = None
                    raise StageError('report: configuration_changed', EXIT_CONFIG)
                cfg = report_cfg
            elif diagnostic_mode and stage == "grain":
                if before != diagnostic_cfg_sha:
                    raise StageError("diagnostic input changed", EXIT_CONFIG)
                cfg = diagnostic_cfg
            else:
                cfg = config.load(cfg_file)
            # The fingerprint is taken before the stage runs: an edit during the run then leaves the result recorded
            # with the old inputs, so report sees it as stale instead of certifying files the stage never read.
            if stage == "verify" and cfg.verify.gold_lineage is not None:
                from semantic_crosscheck import gold_lineage
                args._lineage_snapshot = gold_lineage.capture(cfg)
                inputs = inputs_fingerprint(cfg, lineage_snapshot=args._lineage_snapshot)
            else:
                inputs = inputs_fingerprint(cfg)
            if inputs.get("config_sha256") != before:
                raise StageError(f"{cfg_file.name} changed while the stage was starting; rerun it", EXIT_CONFIG)
            universe_id = getattr(args, "universe", None)
            if universe_id:
                cfg, universe_info = config.with_universe(cfg, universe_id)
                inputs["universe"] = universe_info
        revision_start = provenance.begin(None if diagnostic_mode else cfg, result_name)
        mod = importlib.import_module(f"semantic_crosscheck.{STAGES[stage]}")
        if stage == "grain":
            args._diagnostic_configuration_sha = diagnostic_cfg_sha
        res = mod.run(cfg, args, out)
        if stage == 'expect' and any(getattr(c, 'spec_source', None) is not None for g in cfg.gold for c in g.expect):
            if hashlib.sha256(Path(cfg.path).read_bytes()).hexdigest() != expect_cfg_sha:
                raise StageError('expect: configuration_changed', EXIT_CONFIG)
        if stage == "grain":
            if (hashlib.sha256(Path(cfg.path).read_bytes()).hexdigest() != diagnostic_cfg_sha
                    or res.inputs.get("grain_config_sha256") != diagnostic_cfg_sha):
                raise StageError("diagnostic input changed", EXIT_CONFIG)
        if stage not in {"cube-replay", "tlp", "shacl-corpus"} and not audit_mode and not diagnostic_mode:
            sources = res.inputs.get('spec_sources') if stage == 'expect' else None
            rules_sha = res.inputs.get('data_rules_sha256') if stage == 'data-rules' else None
            res.inputs = inputs
            if sources is not None:
                res.inputs['spec_sources'] = sources
            if rules_sha is not None:
                res.inputs['data_rules_sha256'] = rules_sha
        if stage == "grain":
            res.inputs["configuration"] = inputs
        if stage == "knowledge-evolution":
            res.inputs = {'knowledge_evolution': res.inputs['knowledge_evolution']}
        if stage in ("morph-kgc", "odcs", "ossie", "pgvector-defaults"):
            key = stage.replace("-", "_")
            res.inputs = {key: res.inputs[key]}
        res = provenance.finish(None if diagnostic_mode else cfg, res, revision_start)
    except StageError as e:
        if stage == "report":
            if out is None:
                discard_own_report(cand_out, protected_paths=argv, config_hint=args.config or DEFAULT_CONFIG)
            elif cfg is None and report_cfg is None:
                from semantic_crosscheck import contract_evidence
                try:
                    contract_evidence.protect_paths((Path(args.config),) if args.config else (), out)
                    protected_argv, _ = _protected_resolved_set(argv, args.config)
                    file_targets = (
                        out / ".gitignore", out / "report.json", out / "report.md",
                        out / "report" / "result.json", out / "report" / "result.json.part",
                    )
                    if any(t.resolve() in protected_argv or t.absolute() in protected_argv for t in file_targets):
                        out = None
                except Exception:
                    out = None
                if out is None:
                    discard_own_report(cand_out, protected_paths=argv, config_hint=args.config or DEFAULT_CONFIG)
                else:
                    discard_report_files(out)
            else:
                out = _report_safe_out(out, cfg or report_cfg)
                discard_report_files(out)
        elif out is None:
            discard_own_verdict(cand_out, result_name, protected_paths=argv, config_hint=args.config or DEFAULT_CONFIG)
        res = Result(result_name)
        if audit_mode:
            res.inputs = {"constraint_audit": {"mode": "constraint_audit"}}
            res.add("stage", "error", "", reason="invalid_constraint_audit_inputs")
        elif diagnostic_mode:
            res.add("stage", "error", "", reason="diagnostic_environment_missing" if e.exit_code == 3 else "invalid_diagnostic_inputs")
        elif stage == 'expect' and not expect_legacy_error and not _expect_legacy(expect_cfg, expect_cfg_sha):
            res._suppress_paths = True
            res.add('stage', 'error', '', reason='expect_environment_unavailable' if e.exit_code == 3 else 'invalid_expect_inputs')
        else:
            res.add("stage", "error", "", message=str(e))
        res.next_safe_action = "fix the configuration or environment named in the message, then rerun this stage"
        path = (_report_write(res, out, cfg or report_cfg) if stage == 'report' else
                (_write(res, out) if expect_legacy_error and expect_cfg is None else _expect_write(res, out, expect_cfg, expect_cfg_sha)) if stage == 'expect' else
                _diagnostic_write(res, out, args) if diagnostic_mode else _write(res, out))
        print(_summary(res, path, args.quiet), file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        if stage == "report":
            out = _report_safe_out(out, cfg or report_cfg)
            discard_report_files(out)
        res = Result(result_name)
        if audit_mode:
            res.inputs = {"constraint_audit": {"mode": "constraint_audit"}}
        res.add("stage", "error", "", reason="interrupted")
        if stage == 'expect' and not _expect_legacy(expect_cfg, expect_cfg_sha):
            res._suppress_paths = True
        res.next_safe_action = "the run was interrupted before it finished: rerun this stage"
        path = (_report_write(res, out, cfg or report_cfg) if stage == 'report' else
                _expect_write(res, out, expect_cfg, expect_cfg_sha) if stage == 'expect' else
                _diagnostic_write(res, out, args) if diagnostic_mode else _write(res, out))
        print(_summary(res, path, args.quiet), file=sys.stderr)
        return EXIT_FAIL
    except Exception as e:  # noqa: BLE001 - unexpected failure: keep only the type and SQLSTATE in the result file
        if stage == "report":
            out = _report_safe_out(out, cfg or report_cfg)
            discard_report_files(out)
        res = Result(result_name)
        if audit_mode:
            res.inputs = {"constraint_audit": {"mode": "constraint_audit"}}
            res.add("stage", "error", "", reason="constraint_audit_error")
        elif diagnostic_mode:
            res.add("stage", "error", "", reason="diagnostic_error")
        elif stage == 'expect' and not _expect_legacy(expect_cfg, expect_cfg_sha):
            res._suppress_paths = True
            res.add('stage', 'error', '', reason='expect_error')
        else:
            res.add("stage", "error", "", exception=type(e).__name__, sqlstate=_db_error_code(e))
            _crash_note(e)
        path = (_report_write(res, out, cfg or report_cfg) if stage == 'report' else
                _expect_write(res, out, expect_cfg, expect_cfg_sha) if stage == 'expect' else
                _diagnostic_write(res, out, args) if diagnostic_mode else _write(res, out))
        print(_summary(res, path, args.quiet), file=sys.stderr)
        return EXIT_FAIL
    path = (_report_write(res, out, cfg) if stage == 'report' else
            _expect_write(res, out, expect_cfg, expect_cfg_sha) if stage == 'expect' else
            _diagnostic_write(res, out, args) if diagnostic_mode else res.write(out))
    if stage in ("build", "reason", "cube", "verify") and cfg is not None and path is not None:
        from semantic_crosscheck import pair_binding
        pair_binding.write_source(cfg, out, stage, res.inputs if isinstance(res.inputs, dict) else inputs)
    print(_summary(res, path, args.quiet))
    return res.exit_code()


if __name__ == "__main__":
    sys.exit(main())
