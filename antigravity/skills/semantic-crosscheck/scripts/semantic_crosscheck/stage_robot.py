"""robot diagnostic stage: cross-configuration diff, profile and SPARQL rules (v0.50.0).

Why: reason compares layers built from one configuration file, so an
error in that definition can go unnoticed (limitation (a)); the
ontology profile is detected syntactically but never checked against an
independent implementation (limitation (e)). This stage asks ROBOT
(robot.py) to compare two ontologies and validate the first:

  robot:diff      the ontologies of --config and --other-config agree
                  axiom for axiom (``robot diff``); a disagreement names
                  the axioms only one side has. A mistake shared by both
                  configurations can still go undetected.
  robot:profile   the generated ontology conforms to its detected OWL 2
                  profile (``robot validate-profile``; --profile overrides
                  the detected EL/RL/DL)
  robot:verify    every SPARQL rule in --verify-queries passes against
                  the generated ontology (``robot verify``; only when the
                  option is given)
  robot:extract   an SLME module around the generated ontology's classes
                  extracts cleanly (``robot extract``; only with
                  --extract-method BOT|TOP|STAR)
  robot:report    the OBO QC report has no violation at or above
                  --report-fail-on (``robot report``; only when the
                  option is given)

The stage is diagnostic: its checks are not part of the default report
verdict. Without a ROBOT executable every check is ``not_run``
(``robot_unavailable``); a ROBOT error leaves the affected check
``error`` with a sanitized reason. Both graphs are loaded from one
read-only snapshot so concurrent changes cannot skew the comparison.
"""

import tempfile
from pathlib import Path

from . import config, db, owl, owl_profile, robot
from .result import EXIT_CONFIG, Result, StageError

MAX_LISTED = 10


def prepare_run(args, out):
    """CLI preflight: --other-config must name a file, --profile must be
    auto or an OWL 2 profile, and --verify-queries must name a file or
    directory when given. It reads no database and mutates nothing."""
    other = getattr(args, "other_config", None)
    if not other or not Path(other).is_file():
        raise StageError("robot: --other-config FILE is required and must name a file", EXIT_CONFIG)
    profile = getattr(args, "profile", "auto") or "auto"
    if profile != "auto" and profile not in robot.PROFILES:
        raise StageError(f"robot: --profile must be auto or one of {', '.join(robot.PROFILES)}", EXIT_CONFIG)
    queries = getattr(args, "verify_queries", None)
    if queries and not Path(queries).exists():
        raise StageError("robot: --verify-queries must name a file or directory", EXIT_CONFIG)
    method = getattr(args, "extract_method", None)
    if method and method not in robot.EXTRACT_METHODS:
        raise StageError(f"robot: --extract-method must be one of {', '.join(robot.EXTRACT_METHODS)}",
                         EXIT_CONFIG)
    verify_extract = bool(getattr(args, "verify_extract", False))
    if verify_extract and not method:
        raise StageError("robot: --verify-extract requires --extract-method", EXIT_CONFIG)
    fail_on = getattr(args, "report_fail_on", None)
    if fail_on and fail_on not in robot.REPORT_LEVELS:
        raise StageError(f"robot: --report-fail-on must be one of {', '.join(robot.REPORT_LEVELS)}",
                         EXIT_CONFIG)


def _optional_ids(args):
    """Check IDs the given options add beyond robot:diff and robot:profile."""
    ids = []
    if getattr(args, "verify_queries", None):
        ids.append("robot:verify")
    if getattr(args, "extract_method", None):
        ids.append("robot:extract")
        if getattr(args, "verify_extract", False):
            ids.append("robot:extract_entailments")
    if getattr(args, "report_fail_on", None):
        ids.append("robot:report")
    return ids


def run(cfg, args, out) -> Result:
    """One robot:diff check, one robot:profile check, and one check per
    option given (--verify-queries, --extract-method, --report-fail-on)."""
    res = Result("robot")
    other_cfg = config.load(getattr(args, "other_config"))
    if not cfg.ontology.hierarchy:
        res.add("robot:diff", "not_run", "ontology", reason="no_ontology")
        res.not_proven.append("robot: the configuration has no [ontology] section; nothing was compared")
        return res
    if not other_cfg.ontology.hierarchy:
        res.add("robot:diff", "not_run", "ontology", reason="other_config_no_ontology")
        res.not_proven.append("robot: --other-config has no [ontology] section; nothing was compared")
        return res
    exe = robot.executable()
    if not exe:
        for cid in ("robot:diff", "robot:profile", *_optional_ids(args)):
            res.add(cid, "not_run", "ontology", reason="robot_unavailable")
        res.not_proven.append("robot did not run (no ROBOT executable: set SXC_ROBOT or put robot on PATH)")
        return res
    try:
        conn = db.connect(cfg.source.dsn_env)
    except Exception as e:  # noqa: BLE001 - a database error leaves every check errored, with the SQLSTATE only
        from . import shapes
        code = shapes.sqlstate(e)
        if not code:
            raise e
        for cid in ("robot:diff", "robot:profile", *_optional_ids(args)):
            res.add(cid, "error", "ontology", sqlstate=code)
        return res
    try:
        with tempfile.TemporaryDirectory(prefix="sxc_robot_") as tmp:
            tmp = Path(tmp)
            try:
                # Hold a single snapshot only for the reads. Serialization and
                # external processes must not keep the transaction open.
                timeout = min(cfg.source.statement_timeout_ms, other_cfg.source.statement_timeout_ms)
                with db.read_only(conn, timeout, isolation="repeatable read"):
                    left_graph = owl.load_graph(conn, cfg)
                    right_graph = owl.load_graph(conn, other_cfg)
                left = owl.save_ontology(cfg, left_graph, tmp / "left.owl")
                right = owl.save_ontology(other_cfg, right_graph, tmp / "right.owl")
            except Exception as e:  # noqa: BLE001 - a database error leaves the diff errored, with its SQLSTATE
                from . import shapes
                code = shapes.sqlstate(e)
                if not code:
                    raise e
                res.add("robot:diff", "error", "ontology", sqlstate=code)
                res.add("robot:profile", "not_run", "ontology", reason="ontology_not_saved")
                return res
            got = robot.diff(str(left), str(right), exe=exe)
            if got["status"] != "pass":
                res.add("robot:diff", got["status"], "ontology", reason="robot_error",
                        exception=got["reason"])
            else:
                summary = robot.summarize_diff(got)
                res.add("robot:diff", "fail" if got["changed"] else "pass", "ontology", **summary)
            profile = getattr(args, "profile", "auto") or "auto"
            if profile == "auto":
                profile = owl_profile.detect_profile(cfg)["profile"]
            checked = robot.validate_profile(str(left), profile, exe=exe)
            if checked["status"] != "pass":
                res.add("robot:profile", checked["status"], "ontology", profile=profile,
                        reason="robot_error", exception=checked["reason"])
            else:
                res.add("robot:profile", "pass" if checked["conforms"] else "fail", "ontology",
                        profile=profile, violations=len(checked["violations"]),
                        violation_axioms=checked["violations"][:MAX_LISTED])
            queries = getattr(args, "verify_queries", None)
            if queries:
                verified = robot.verify(str(left), queries, exe=exe)
                if verified["status"] != "pass":
                    res.add("robot:verify", verified["status"], "ontology",
                            reason="robot_error", exception=verified["reason"])
                else:
                    res.add("robot:verify", "pass" if verified["passed"] else "fail", "ontology",
                            result_files=len(verified["result_files"]),
                            result_file_names=verified["result_files"][:MAX_LISTED])
            method = getattr(args, "extract_method", None)
            verify_extract = bool(getattr(args, "verify_extract", False))
            if method:
                from . import naming
                base = cfg.ontology.iri or naming.DEFAULT_IRI
                terms = [base + name for name in cfg.ontology.classes.values()]
                terms += [base + d.name for d in cfg.ontology.defined]
                if not terms:
                    res.add("robot:extract", "not_run", "ontology", reason="no_seed_terms")
                    if verify_extract:
                        res.add("robot:extract_entailments", "not_run", "ontology", reason="no_seed_terms")
                elif verify_extract:
                    reasoner = "elk" if profile == "EL" else "hermit"
                    verified_ext = robot.extract_and_verify(
                        str(left), method, terms, reasoner=reasoner, exe=exe)
                    if verified_ext["status"] != "pass":
                        res.add("robot:extract", verified_ext["status"], "ontology", method=method,
                                reason="robot_error", exception=verified_ext["reason"])
                        res.add("robot:extract_entailments", verified_ext["status"], "ontology",
                                method=method, reasoner=reasoner,
                                reason="robot_error", exception=verified_ext["reason"])
                    else:
                        res.add("robot:extract", "pass", "ontology", method=method,
                                terms=verified_ext["terms"], module_bytes=verified_ext["module_bytes"])
                        res.add("robot:extract_entailments",
                                "pass" if verified_ext["entailments_preserved"] else "fail",
                                "ontology", method=method, reasoner=reasoner,
                                terms=verified_ext["terms"],
                                seed_entailments_lost=verified_ext["seed_entailments_lost"],
                                spurious_entailments=verified_ext["spurious_entailments"],
                                lost_axioms=verified_ext["lost_axioms"],
                                spurious_axioms=verified_ext["spurious_axioms"])
                else:
                    extracted = robot.extract(str(left), method, terms, exe=exe)
                    if extracted["status"] != "pass":
                        res.add("robot:extract", extracted["status"], "ontology", method=method,
                                reason="robot_error", exception=extracted["reason"])
                    else:
                        res.add("robot:extract", "pass", "ontology", method=method,
                                terms=extracted["terms"], module_bytes=extracted["module_bytes"])
            fail_on = getattr(args, "report_fail_on", None)
            if fail_on:
                reported = robot.report(str(left), fail_on, exe=exe)
                if reported["status"] != "pass":
                    res.add("robot:report", reported["status"], "ontology", fail_on=fail_on,
                            reason="robot_error", exception=reported["reason"])
                else:
                    res.add("robot:report", "pass" if reported["passed"] else "fail", "ontology",
                            fail_on=fail_on, violations=reported["violations"],
                            levels=reported["levels"],
                            rules=dict(sorted(reported["rules"].items())[:MAX_LISTED]))
    finally:
        conn.close()
    res.not_proven.append("robot:diff compares the generated ontologies (TBox and individual typing) of two "
                          "configuration files over the same database; identical files do not prove the "
                          "configurations right, only that they agree")
    return res
