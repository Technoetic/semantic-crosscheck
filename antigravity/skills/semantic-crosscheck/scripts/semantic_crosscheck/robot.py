"""ROBOT as a cross-configuration diff, profile and SPARQL-rule oracle (v0.50.0).

Why: the reason stage compares layers built from one configuration file, so
a shared error can go undetected (limitation (a)); the
ontology profile is detected syntactically (owl_profile) but never checked
against an independent implementation (limitation (e)); and the SPARQL
rules in the pipeline are SXC's own. ROBOT (ROBOT is an OBO Tool,
https://github.com/ontodev/robot, BSD 3-Clause) is the reference CLI for
OWL ontology development: ``robot diff`` compares two ontologies at the OWL
level, ``robot validate-profile`` checks OWL 2 EL/QL/RL/DL conformance, and
``robot verify`` runs SPARQL rules against an ontology. Since v0.54.0 the
adapter also wraps ``robot extract`` (SLME module extraction around seed
terms) and ``robot report`` (the OBO QC query suite), so the generated
ontology can be checked for module self-containment and for the label,
definition and metadata violations ROBOT's report names. This adapter
calls ROBOT as an external oracle, exactly like the Ontop adapter
(ontop.py): ROBOT is Java and is NOT bundled.

Adapter contract (ROBOT 1.9.x, https://robot.obolibrary.org):

  - the executable is ``SXC_ROBOT`` (an absolute path or a command name) or
    ``robot`` on PATH; lookups never search the current directory;
  - ``robot diff --left <a.owl> --right <b.owl> --output <diff.txt>
    --format plain`` writes the plain report: sections of the form
    ``N axioms in left ontology but not in right ontology:`` followed by
    ``- <axiom>`` lines in OWL Functional syntax, and ``N axioms in right
    ontology but not in left ontology:`` followed by ``+ <axiom>`` lines
    (verified against the example at
    https://robot.obolibrary.org/examples/release-diff.txt). Equal inputs
    produce "Ontologies are identical". The exit code is only trusted for
    errors: ROBOT exits 0 when the diff is written, whether or not axioms
    differ, so agreement is read from the report, never from the code;
  - ``robot validate-profile --profile <EL|QL|RL|DL> --input <ont.owl>
    --output <violations.txt>`` exits 0 when the ontology conforms to the
    profile and non-zero otherwise; the violations file then lists the
    offending axioms, one per line;
  - ``robot verify --input <ont.owl> --queries <dir-or-file>
    --output-dir <dir>`` exits 0 when every SPARQL rule passes. The
    per-query result files in the output directory are recorded by name
    only; their contents are not interpreted here, so a failing run names
    the queries it ran, not the axioms that failed them;
  - ``robot extract --method <BOT|TOP|STAR> --input <ont.owl>
    --term <iri>... --output <module.owl>`` writes the SLME module around
    the seed terms and exits 0. The module is evidence by existence and
    size only here; whether it still entails what the full ontology does
    is not interpreted. MIREOT is not wrapped: it needs lower/upper term
    pairs the generated ontology does not declare;
  - ``robot report --input <ont.owl> --output <report.tsv>
    --fail-on <ERROR|WARN|INFO|none>`` runs the OBO QC queries, writes a
    TSV (Level, Rule Name, Subject, Property, Value) and exits 1 when a
    violation at or above the fail-on level exists. The TSV is parsed for
    level and rule counts; subjects are ontology IRIs, never row values.

Availability is fail-closed: no ROBOT executable means ``not_run``, a
nonzero exit where 0 is required (or an unparsable report) means
``error``; ROBOT never changes a verdict on its own, its comparison is a
report item the caller adds.
"""

import os
import re
import subprocess
import tempfile
from pathlib import Path

from . import procutil

ROBOT_ENV = "SXC_ROBOT"
TIMEOUT_S = 300
PROFILES = ("EL", "QL", "RL", "DL")
EXTRACT_METHODS = ("BOT", "TOP", "STAR")
REPORT_LEVELS = ("ERROR", "WARN", "INFO", "none")
_MAX_AXIOMS = 10
REASONERS = ("hermit", "elk")
_IRI_RE = re.compile(r"<([^<>\s]+)>")
_ENTAILMENT_PREFIXES = ("SubClassOf(", "EquivalentClasses(", "DisjointClasses(")
_TAUTOLOGY_IRIS = frozenset({
    "http://www.w3.org/2002/07/owl#Thing",
    "http://www.w3.org/2002/07/owl#Nothing",
})


def executable(env=None) -> str | None:
    """The ``robot`` command: ``SXC_ROBOT`` (an absolute path or a command
    name) when set, else ``robot`` on PATH. Lookups never search the current
    directory."""
    env = os.environ if env is None else env
    configured = env.get(ROBOT_ENV)
    if configured:
        return configured if os.path.isabs(configured) and os.path.isfile(configured) else procutil.which(configured)
    return procutil.which("robot")


def parse_diff(text: str) -> dict:
    """Read both counted sections of a ROBOT plain report or its equality marker.

    ROBOT's BasicDiffRenderer emits the left and right headers even for a
    one-sided difference. A missing section, extra text or wrong count is
    insufficient evidence for a comparison. Never include input in errors.
    """
    result = {"left_only": [], "right_only": []}
    if text.strip() == "Ontologies are identical":
        return result
    lines = (line.strip() for line in text.splitlines() if line.strip())
    for side, other, sign in (("left", "right", "- "), ("right", "left", "+ ")):
        header = re.fullmatch(
            rf"([0-9]{{1,10}}) axioms? in {side} ontology but not in {other} ontology:",
            next(lines, ""),
        )
        if not header:
            raise ValueError("invalid_diff_report")
        for _ in range(int(header[1])):
            line = next(lines, "")
            if not line.startswith(sign):
                raise ValueError("invalid_diff_report")
            result[side + "_only"].append(line[2:].strip())
    if next(lines, None) is not None:
        raise ValueError("invalid_diff_report")
    return result


def _run(command, timeout: int, runner) -> subprocess.CompletedProcess:
    try:
        return runner(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise TimeoutError(f"ROBOT timed out after {timeout}s") from e
    except UnicodeError as e:
        raise RuntimeError("invalid_output_encoding") from e
    except OSError as e:
        raise RuntimeError(type(e).__name__) from e


def diff(left: str, right: str, exe=None, *, timeout: int = TIMEOUT_S,
         runner=subprocess.run) -> dict:
    """Compare two ontology files with ``robot diff``.

    {"status": "pass" | "not_run" | "error", "left_only": [...],
    "right_only": [...], "changed": bool, "reason": str, "command": [...]}.
    ``pass`` means ROBOT ran and its report parsed; agreement is
    ``changed`` False. The report goes to a private temporary file
    (removed afterwards); stdout is used only if no file was created.
    """
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "left_only": [], "right_only": [], "changed": False,
                "reason": "no ROBOT executable: set SXC_ROBOT or put robot on PATH", "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_robot_diff_") as tmp:
        report_path = Path(tmp) / "diff.txt"
        command = [exe, "diff", "--left", str(left), "--right", str(right),
                   "--output", str(report_path), "--format", "plain"]
        try:
            completed = _run(command, timeout, runner)
        except (TimeoutError, RuntimeError) as e:
            return {"status": "not_run" if isinstance(e, TimeoutError) else "error",
                    "left_only": [], "right_only": [], "changed": False, "reason": str(e), "command": command}
        if completed.returncode != 0:
            return {"status": "error", "left_only": [], "right_only": [], "changed": False,
                    "reason": f"ROBOT exited with status {completed.returncode}", "command": command}
        try:
            text = report_path.read_text(encoding="utf-8") if report_path.exists() else (completed.stdout or "")
            parsed = parse_diff(text)
        except (OSError, ValueError):
            return {"status": "error", "left_only": [], "right_only": [], "changed": False,
                    "reason": "invalid_diff_report", "command": command}
    return {"status": "pass", "left_only": parsed["left_only"], "right_only": parsed["right_only"],
            "changed": bool(parsed["left_only"] or parsed["right_only"]), "reason": "", "command": command}


def validate_profile(ontology: str, profile: str, exe=None, *, timeout: int = TIMEOUT_S,
                     runner=subprocess.run) -> dict:
    """Check an ontology against one OWL 2 profile with
    ``robot validate-profile``.

    {"status": "pass" | "not_run" | "error", "conforms": bool,
    "violations": [...], "reason": str, "command": [...]}. ``pass`` means
    ROBOT ran; ``conforms`` is the answer (exit 0). The violations file
    is read only when ROBOT reports non-conformance; a missing file then
    leaves the violation list empty instead of failing the parse.
    """
    if profile not in PROFILES:
        raise ValueError(f"profile must be one of {', '.join(PROFILES)} (got {profile!r})")
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "conforms": False, "violations": [],
                "reason": "no ROBOT executable: set SXC_ROBOT or put robot on PATH", "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_robot_profile_") as tmp:
        violations_path = Path(tmp) / "violations.txt"
        command = [exe, "validate-profile", "--profile", profile, "--input", str(ontology),
                   "--output", str(violations_path)]
        try:
            completed = _run(command, timeout, runner)
        except (TimeoutError, RuntimeError) as e:
            return {"status": "not_run" if isinstance(e, TimeoutError) else "error",
                    "conforms": False, "violations": [], "reason": str(e), "command": command}
        if completed.returncode == 0:
            return {"status": "pass", "conforms": True, "violations": [], "reason": "", "command": command}
        violations = []
        if violations_path.is_file():
            violations = [line.strip() for line in violations_path.read_text(encoding="utf-8").splitlines()
                          if line.strip()]
        return {"status": "pass", "conforms": False, "violations": violations,
                "reason": f"ROBOT exited with status {completed.returncode}", "command": command}


def verify(ontology: str, queries: str, exe=None, *, timeout: int = TIMEOUT_S,
           runner=subprocess.run) -> dict:
    """Run SPARQL rules against an ontology with ``robot verify``.

    {"status": "pass" | "not_run" | "error", "passed": bool,
    "result_files": [...], "reason": str, "command": [...]}. ``pass``
    means ROBOT ran; ``passed`` is the answer (exit 0). A non-zero exit
    with result files means rules failed (``passed`` False, still
    ``pass``: the run answered); a non-zero exit with no result files
    means ROBOT itself errored. The result files in the output
    directory are listed by name only: their per-query contents are
    not interpreted, so a failing run reports the exit status, not
    which axiom a rule rejected.
    """
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "passed": False, "result_files": [],
                "reason": "no ROBOT executable: set SXC_ROBOT or put robot on PATH", "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_robot_verify_") as tmp:
        out_dir = Path(tmp) / "results"
        out_dir.mkdir()
        command = [exe, "verify", "--input", str(ontology), "--queries", str(queries),
                   "--output-dir", str(out_dir)]
        try:
            completed = _run(command, timeout, runner)
        except (TimeoutError, RuntimeError) as e:
            return {"status": "not_run" if isinstance(e, TimeoutError) else "error",
                    "passed": False, "result_files": [], "reason": str(e), "command": command}
        files = sorted(p.name for p in out_dir.iterdir() if p.is_file()) if out_dir.is_dir() else []
        if completed.returncode != 0 and not files:
            return {"status": "error", "passed": False, "result_files": files,
                    "reason": f"ROBOT exited with status {completed.returncode} without writing results",
                    "command": command}
        return {"status": "pass", "passed": completed.returncode == 0, "result_files": files,
                "reason": "" if completed.returncode == 0
                else f"ROBOT exited with status {completed.returncode}", "command": command}


def summarize_diff(parsed: dict, limit: int = _MAX_AXIOMS) -> dict:
    """Counts and the first axioms of a parsed diff, for a check detail:
    {"left_only": n, "right_only": n, "left_axioms": [...],
    "right_axioms": [...]}. Axiom strings are ontology IRIs and axiom
    text, never row values."""
    return {"left_only": len(parsed["left_only"]), "right_only": len(parsed["right_only"]),
            "left_axioms": parsed["left_only"][:limit], "right_axioms": parsed["right_only"][:limit]}


def extract(ontology: str, method: str, terms, exe=None, *, timeout: int = TIMEOUT_S,
            runner=subprocess.run) -> dict:
    """Extract an SLME module around seed terms with ``robot extract``.

    {"status": "pass" | "not_run" | "error", "method": str, "terms": int,
    "module_bytes": int, "reason": str, "command": [...]}. ``pass`` means
    ROBOT ran and wrote a non-empty module; the module's entailments are
    not interpreted here. A seed term absent from the ontology is ROBOT's
    error, recorded as ``error`` with its exit status.
    """
    if method not in EXTRACT_METHODS:
        raise ValueError(f"method must be one of {', '.join(EXTRACT_METHODS)} (got {method!r})")
    terms = list(terms)
    if not terms:
        raise ValueError("extract needs at least one seed term")
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "method": method, "terms": len(terms), "module_bytes": 0,
                "reason": "no ROBOT executable: set SXC_ROBOT or put robot on PATH", "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_robot_extract_") as tmp:
        module_path = Path(tmp) / "module.owl"
        command = [exe, "extract", "--method", method, "--input", str(ontology)]
        for term in terms:
            command += ["--term", str(term)]
        command += ["--output", str(module_path)]
        try:
            completed = _run(command, timeout, runner)
        except (TimeoutError, RuntimeError) as e:
            return {"status": "not_run" if isinstance(e, TimeoutError) else "error",
                    "method": method, "terms": len(terms), "module_bytes": 0,
                    "reason": str(e), "command": command}
        size = module_path.stat().st_size if module_path.is_file() else 0
        if completed.returncode != 0 or size == 0:
            return {"status": "error", "method": method, "terms": len(terms), "module_bytes": size,
                    "reason": f"ROBOT exited with status {completed.returncode}"
                              + ("" if size else " without writing a module"),
                    "command": command}
        return {"status": "pass", "method": method, "terms": len(terms), "module_bytes": size,
                "reason": "", "command": command}


def _is_trivial_tautology(axiom: str, iris: set[str]) -> bool:
    if axiom.startswith("SubClassOf(") and iris & _TAUTOLOGY_IRIS:
        return True
    return False


def seed_entailment_diff(parsed_diff: dict, seed_terms) -> dict:
    """Classify ROBOT diff axioms over the seed signature (conservativity check).

    Informed by Evee (de-tu-dresden-inf-lat/evee, MIT) and SLME conservativity:
    an extracted module must preserve every non-tautological SubClassOf /
    EquivalentClasses / DisjointClasses entailment whose IRIs lie wholly inside
    `seed_terms`, and must introduce zero non-tautological spurious logical
    entailments in `right_only`.
    """
    seeds = {str(t) for t in seed_terms if isinstance(t, str) and t}
    lost: list[str] = []
    for axiom in parsed_diff.get("left_only", ()):
        if not isinstance(axiom, str) or not axiom.startswith(_ENTAILMENT_PREFIXES):
            continue
        iris = set(_IRI_RE.findall(axiom))
        if iris and iris <= seeds and not _is_trivial_tautology(axiom, iris):
            lost.append(axiom)
    spurious: list[str] = []
    for axiom in parsed_diff.get("right_only", ()):
        if not isinstance(axiom, str) or not axiom.startswith(_ENTAILMENT_PREFIXES):
            continue
        iris = set(_IRI_RE.findall(axiom))
        if not _is_trivial_tautology(axiom, iris):
            spurious.append(axiom)
    preserved = (not lost) and (not spurious)
    return {
        "entailments_preserved": preserved,
        "seed_entailments_lost": len(lost),
        "spurious_entailments": len(spurious),
        "lost_axioms": lost[:_MAX_AXIOMS],
        "spurious_axioms": spurious[:_MAX_AXIOMS],
    }


def extract_and_verify(
    ontology: str,
    method: str,
    terms,
    *,
    reasoner: str = "hermit",
    exe=None,
    timeout: int = TIMEOUT_S,
    runner=subprocess.run,
) -> dict:
    """Extract an SLME module and verify seed-signature entailment preservation (v0.55.0).

    Closes the v0.54.0 limitation where ``robot:extract`` checked only module
    existence and byte size: classifies both the full ontology and the extracted
    module with ``robot reason --reasoner <reasoner>`` and compares inferred
    seed-signature axioms via ``robot diff``.
    """
    if method not in EXTRACT_METHODS:
        raise ValueError(f"method must be one of {', '.join(EXTRACT_METHODS)} (got {method!r})")
    if reasoner not in REASONERS:
        raise ValueError(f"reasoner must be one of {', '.join(REASONERS)} (got {reasoner!r})")
    terms = list(terms)
    if not terms:
        raise ValueError("extract needs at least one seed term")
    exe = executable() if exe is None else exe
    if not exe:
        return {
            "status": "not_run",
            "method": method,
            "reasoner": reasoner,
            "terms": len(terms),
            "module_bytes": 0,
            "entailments_preserved": False,
            "seed_entailments_lost": 0,
            "spurious_entailments": 0,
            "lost_axioms": [],
            "spurious_axioms": [],
            "reason": "no ROBOT executable: set SXC_ROBOT or put robot on PATH",
            "command": None,
        }
    with tempfile.TemporaryDirectory(prefix="sxc_robot_extract_verify_") as tmp:
        root = Path(tmp)
        module_path = root / "module.owl"
        full_inf = root / "full_inferred.owl"
        mod_inf = root / "module_inferred.owl"
        extract_cmd = [exe, "extract", "--method", method, "--input", str(ontology)]
        for term in terms:
            extract_cmd += ["--term", str(term)]
        extract_cmd += ["--output", str(module_path)]
        try:
            ext_done = _run(extract_cmd, timeout, runner)
        except (TimeoutError, RuntimeError) as e:
            return {
                "status": "not_run" if isinstance(e, TimeoutError) else "error",
                "method": method,
                "reasoner": reasoner,
                "terms": len(terms),
                "module_bytes": 0,
                "entailments_preserved": False,
                "seed_entailments_lost": 0,
                "spurious_entailments": 0,
                "lost_axioms": [],
                "spurious_axioms": [],
                "reason": str(e),
                "command": extract_cmd,
            }
        size = module_path.stat().st_size if module_path.is_file() else 0
        if ext_done.returncode != 0 or size == 0:
            return {
                "status": "error",
                "method": method,
                "reasoner": reasoner,
                "terms": len(terms),
                "module_bytes": size,
                "entailments_preserved": False,
                "seed_entailments_lost": 0,
                "spurious_entailments": 0,
                "lost_axioms": [],
                "spurious_axioms": [],
                "reason": f"ROBOT extract exited with status {ext_done.returncode}"
                          + ("" if size else " without writing a module"),
                "command": extract_cmd,
            }
        for label, src, dst in (("full", str(ontology), full_inf), ("module", str(module_path), mod_inf)):
            reason_cmd = [
                exe, "reason", "--reasoner", reasoner,
                "--axiom-generators", "SubClass EquivalentClass",
                "--exclude-tautologies", "structural",
                "--equivalent-classes-allowed", "all",
                "--input", src, "--output", str(dst),
            ]
            try:
                r_done = _run(reason_cmd, timeout, runner)
            except (TimeoutError, RuntimeError) as e:
                return {
                    "status": "not_run" if isinstance(e, TimeoutError) else "error",
                    "method": method,
                    "reasoner": reasoner,
                    "terms": len(terms),
                    "module_bytes": size,
                    "entailments_preserved": False,
                    "seed_entailments_lost": 0,
                    "spurious_entailments": 0,
                    "lost_axioms": [],
                    "spurious_axioms": [],
                    "reason": str(e),
                    "command": reason_cmd,
                }
            if r_done.returncode != 0 or not dst.is_file():
                return {
                    "status": "error",
                    "method": method,
                    "reasoner": reasoner,
                    "terms": len(terms),
                    "module_bytes": size,
                    "entailments_preserved": False,
                    "seed_entailments_lost": 0,
                    "spurious_entailments": 0,
                    "lost_axioms": [],
                    "spurious_axioms": [],
                    "reason": f"ROBOT reason ({label}) exited with status {r_done.returncode}",
                    "command": reason_cmd,
                }
        diff_res = diff(str(full_inf), str(mod_inf), exe=exe, timeout=timeout, runner=runner)
        if diff_res["status"] != "pass":
            return {
                "status": diff_res["status"],
                "method": method,
                "reasoner": reasoner,
                "terms": len(terms),
                "module_bytes": size,
                "entailments_preserved": False,
                "seed_entailments_lost": 0,
                "spurious_entailments": 0,
                "lost_axioms": [],
                "spurious_axioms": [],
                "reason": diff_res["reason"],
                "command": diff_res["command"],
            }
        summary = seed_entailment_diff(diff_res, terms)
        return {
            "status": "pass",
            "method": method,
            "reasoner": reasoner,
            "terms": len(terms),
            "module_bytes": size,
            **summary,
            "reason": "",
            "command": extract_cmd,
        }


def parse_report(text: str) -> dict:
    """Level and rule counts of a ROBOT report TSV. The header must be the
    documented one; a malformed line is insufficient evidence."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or lines[0].split("\t")[:2] != ["Level", "Rule Name"]:
        raise ValueError("invalid_report")
    levels, rules = {}, {}
    for line in lines[1:]:
        fields = line.split("\t")
        if len(fields) < 2 or fields[0] not in ("ERROR", "WARN", "INFO"):
            raise ValueError("invalid_report")
        levels[fields[0]] = levels.get(fields[0], 0) + 1
        rules[fields[1]] = rules.get(fields[1], 0) + 1
    return {"levels": levels, "rules": rules, "violations": sum(levels.values())}


def report(ontology: str, fail_on: str = "ERROR", exe=None, *, timeout: int = TIMEOUT_S,
           runner=subprocess.run) -> dict:
    """Run the OBO QC queries with ``robot report``.

    {"status": "pass" | "not_run" | "error", "passed": bool,
    "levels": {...}, "rules": {...}, "violations": int, "reason": str,
    "command": [...]}. ``pass`` means ROBOT ran and its TSV parsed;
    ``passed`` is the answer (exit 0 under the fail-on level). A non-zero
    exit with a parseable report is still ``pass``: the run answered.
    """
    if fail_on not in REPORT_LEVELS:
        raise ValueError(f"fail_on must be one of {', '.join(REPORT_LEVELS)} (got {fail_on!r})")
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "passed": False, "levels": {}, "rules": {}, "violations": 0,
                "reason": "no ROBOT executable: set SXC_ROBOT or put robot on PATH", "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_robot_report_") as tmp:
        report_path = Path(tmp) / "report.tsv"
        command = [exe, "report", "--input", str(ontology), "--output", str(report_path),
                   "--fail-on", fail_on]
        try:
            completed = _run(command, timeout, runner)
        except (TimeoutError, RuntimeError) as e:
            return {"status": "not_run" if isinstance(e, TimeoutError) else "error",
                    "passed": False, "levels": {}, "rules": {}, "violations": 0,
                    "reason": str(e), "command": command}
        try:
            parsed = parse_report(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"status": "error", "passed": False, "levels": {}, "rules": {}, "violations": 0,
                    "reason": f"ROBOT exited with status {completed.returncode} without a parseable report",
                    "command": command}
        return {"status": "pass", "passed": completed.returncode == 0, **parsed,
                "reason": "" if completed.returncode == 0
                else f"ROBOT exited with status {completed.returncode}",
                "command": command}
