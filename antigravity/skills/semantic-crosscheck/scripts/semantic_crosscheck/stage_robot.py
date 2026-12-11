"""robot diagnostic stage: cross-configuration diff, profile and SPARQL rules (v0.50.0).

Why: reason compares layers built from one configuration file, so an
error the two configurations share is invisible (limitation (a)); the
ontology profile is detected syntactically but never checked against an
independent implementation (limitation (e)). This stage asks ROBOT
(robot.py) three questions about the ontology the configuration
generates, and the same questions about a second configuration's
ontology:

  robot:diff      the ontologies of --config and --other-config agree
                  axiom for axiom (``robot diff``); a disagreement names
                  the axioms only one side has, so a shared configuration
                  error shows up as a difference between the two files
                  instead of a silent pass
  robot:profile   the generated ontology conforms to its detected OWL 2
                  profile (``robot validate-profile``; --profile overrides
                  the detected EL/RL/DL)
  robot:verify    every SPARQL rule in --verify-queries passes against
                  the generated ontology (``robot verify``; only when the
                  option is given)

The stage is diagnostic: its checks are not part of the default report
verdict. Without a ROBOT executable every check is ``not_run``
(``robot_unavailable``); a ROBOT error leaves the affected check
``error`` with the exit status only. Both ontologies are saved from the
same read-only database snapshot, so a disagreement on a changing table
is reported, never silently dropped.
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


def _save_ontology(conn, cfg, tmp: Path, name: str):
    """The generated ontology of one configuration, saved to a private
    temporary file. Raises whatever owl.read or owl.save_ontology
    raises; the caller turns database errors into error checks."""
    graph, _pairs, _members = owl.read(conn, cfg, closure_ready=False)
    return owl.save_ontology(cfg, graph, tmp / name)


def run(cfg, args, out) -> Result:
    """One robot:diff check, one robot:profile check, and one
    robot:verify check when --verify-queries is given."""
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
        for cid in ("robot:diff", "robot:profile"):
            res.add(cid, "not_run", "ontology", reason="robot_unavailable")
        if getattr(args, "verify_queries", None):
            res.add("robot:verify", "not_run", "ontology", reason="robot_unavailable")
        res.not_proven.append("robot did not run (no ROBOT executable: set SXC_ROBOT or put robot on PATH)")
        return res
    try:
        conn = db.connect(cfg.source.dsn_env)
    except Exception as e:  # noqa: BLE001 - a database error leaves every check errored, with the SQLSTATE only
        from . import shapes
        code = shapes.sqlstate(e)
        if not code:
            raise e
        for cid in ("robot:diff", "robot:profile"):
            res.add(cid, "error", "ontology", sqlstate=code)
        if getattr(args, "verify_queries", None):
            res.add("robot:verify", "error", "ontology", sqlstate=code)
        return res
    try:
        with tempfile.TemporaryDirectory(prefix="sxc_robot_") as tmp:
            tmp = Path(tmp)
            try:
                left = _save_ontology(conn, cfg, tmp, "left.owl")
                right = _save_ontology(conn, other_cfg, tmp, "right.owl")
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
    finally:
        conn.close()
    res.not_proven.append("robot:diff compares the generated ontologies (TBox and individual typing) of two "
                          "configuration files over the same database; identical files do not prove the "
                          "configurations right, only that they agree")
    return res
