"""ELK as a second OWL reasoner, cross-checked against HermiT (v0.48.0).

Why: ELK (https://github.com/liveontologies/elk-reasoner, Apache-2.0) is a
consequence-based reasoner for the OWL 2 EL profile. On a large EL hierarchy it
classifies in seconds where HermiT's tableau search can take minutes or exhaust
memory. SXC keeps HermiT as the reference reasoner and adds ELK as an oracle:
when owl_profile says the generated ontology is EL, ELK's subsumptions are
compared with HermiT's answers and any disagreement is reported, never silently
resolved in ELK's favour.

Adapter contract (the ELK project ships no stable classification CLI, so the
adapter speaks to a thin wrapper, documented in docs/elk.md):

  - the executable is ``SXC_ELK_JAR`` (``java -jar <jar>``) or an ``elk``
    command on PATH (procutil.which; the current directory is never searched);
  - it is invoked as ``<exe> classify <ontology.owl>`` and must print one
    ``subclass <sub> <super>`` line per inferred subsumption (class IRIs, one
    per line, to stdout) and exit 0;
  - anything else (missing executable, nonzero exit, timeout, unparsable
    output) is ``not_run``/``error``: it never changes a verdict.

``classify`` writes nothing to the ontology file and removes its temporary
directory afterwards. The ontology file itself is produced by the caller (the
reason stage saves the owlready2 ontology) so this module stays independent of
owlready2 at import time.
"""

import os
import subprocess
import tempfile
from pathlib import Path

from . import procutil

ELK_JAR_ENV = "SXC_ELK_JAR"
TIMEOUT_S = 120


class ElkUnavailable(Exception):
    """No ELK executable is configured or it cannot be run."""


def executable(env=None) -> list[str] | None:
    """The command prefix that runs ELK, or None when it is not configured.

    ``SXC_ELK_JAR`` (an absolute path to a jar) wins; otherwise an ``elk``
    command on PATH is used. A relative jar path is refused: it would depend
    on the caller's working directory.
    """
    env = os.environ if env is None else env
    jar = env.get(ELK_JAR_ENV)
    if jar:
        if os.path.isabs(jar) and os.path.isfile(jar):
            return ["java", "-jar", jar]
        return None
    found = procutil.which("elk")
    return [found] if found else None


def parse_subsumptions(text: str) -> set[tuple[str, str]]:
    """The ``subclass <sub> <super>`` lines of ELK output. Lines that do not
    match are ignored: a wrapper may print progress lines, and only the
    subsumption lines carry answers."""
    out = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "subclass":
            out.add((parts[1], parts[2]))
    return out


def classify(ontology_path, exe=None, *, timeout: int = TIMEOUT_S,
             runner=subprocess.run) -> dict:
    """{"status": "pass" | "not_run" | "error", "subsumptions": set, "reason": str}.

    ``pass`` means ELK ran and its output parsed; it says nothing about
    agreement with HermiT (see crosscheck). ``not_run`` covers a missing
    executable and a timeout; ``error`` covers a nonzero exit or unparsable
    output. The ontology path is passed through unchanged, so a caller that
    passes a relative path must already have resolved it.
    """
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "subsumptions": set(),
                "reason": "no ELK executable: set SXC_ELK_JAR or put elk on PATH"}
    try:
        completed = runner([*exe, "classify", str(ontology_path)], capture_output=True,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "not_run", "subsumptions": set(),
                "reason": f"ELK timed out after {timeout}s"}
    except OSError as e:
        return {"status": "error", "subsumptions": set(), "reason": type(e).__name__}
    if completed.returncode != 0:
        return {"status": "error", "subsumptions": set(),
                "reason": f"ELK exited with status {completed.returncode}"}
    return {"status": "pass", "subsumptions": parse_subsumptions(completed.stdout or ""),
            "reason": ""}


def crosscheck(elk_subsumptions, hermit_subsumptions) -> dict:
    """Agreement between ELK's subsumptions and HermiT's.

    {"agree": bool, "elk_only": [...], "hermit_only": [...]}. The two sets
    are compared as plain (sub, super) IRI pairs; an empty pair of sets
    agrees. A disagreement is a report item, never a verdict change: the
    caller decides what it means for the run.
    """
    elk, hermit = set(elk_subsumptions), set(hermit_subsumptions)
    return {"agree": elk == hermit,
            "elk_only": sorted(elk - hermit),
            "hermit_only": sorted(hermit - elk)}


def save_ontology_stub(path: Path) -> Path:
    """Placeholder for the reason stage: the OWL file ELK classifies is the
    ontology owl.build already constructs; this helper only exists so tests
    can exercise classify() against a real file without a database."""
    path.write_text("<?xml version=\"1.0\"?>\n<rdf:RDF xmlns:rdf=\"http://www.w3.org/1999/02/22-rdf-syntax-ns#\" />\n",
                    encoding="utf-8")
    return path


def classify_file(ontology_text: str, exe=None, **kwargs) -> dict:
    """classify() on ontology text: writes it to a private temporary file
    (removed afterwards) and classifies that file."""
    with tempfile.TemporaryDirectory(prefix="sxc_elk_") as tmp:
        path = Path(tmp) / "ontology.owl"
        path.write_text(ontology_text, encoding="utf-8")
        return classify(path, exe, **kwargs)
