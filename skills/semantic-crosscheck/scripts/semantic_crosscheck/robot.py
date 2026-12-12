"""ROBOT as a cross-configuration diff, profile and SPARQL-rule oracle (v0.50.0).

Why: the reason stage compares layers built from one configuration file, so
a shared error can go undetected (limitation (a)); the
ontology profile is detected syntactically (owl_profile) but never checked
against an independent implementation (limitation (e)); and the SPARQL
rules in the pipeline are SXC's own. ROBOT (ROBOT is an OBO Tool,
https://github.com/ontodev/robot, BSD 3-Clause) is the reference CLI for
OWL ontology development: ``robot diff`` compares two ontologies at the OWL
level, ``robot validate-profile`` checks OWL 2 EL/QL/RL/DL conformance, and
``robot verify`` runs SPARQL rules against an ontology. This adapter calls
ROBOT as an external oracle, exactly like the Ontop adapter (ontop.py):
ROBOT is Java and is NOT bundled.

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
    the queries it ran, not the axioms that failed them.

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
_MAX_AXIOMS = 10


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
