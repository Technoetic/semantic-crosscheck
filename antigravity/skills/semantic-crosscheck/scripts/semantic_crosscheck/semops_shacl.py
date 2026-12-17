"""SemOps Rust SHACL engine as a third SHACL oracle (v0.54.0).

Why: SXC's SHACL answers came from pySHACL (Python) and Apache Jena (Java),
plus the shacl-engine Node runner. None of them implements the SHACL 1.2
Working Draft features the draft corpus records, so every draft case read
``unsupported`` with no positive control proving the hand-written draft
expectations are attainable. The SemOps engine (PyPI ``shacl`` 0.35.0,
MIT OR Apache-2.0, a Rust validator with a Python wheel) already implements
``sh:targetWhere``, derived values through ``sh:values``/``shnex:pathValues``
and explicit ``sh:shape`` targets, which makes it that positive control and
a third independent opinion on SHACL 1.0 shapes.

The engine is an optional dependency (requirements/reason.txt), imported
lazily: without it every entry point reports ``not_run`` and nothing else
changes. The runtime stays standard-library-only unless the reason
requirements are installed.

Measured divergences (0.34.2, recorded so nobody mistakes this oracle for a
gate): it reports ``conforms=false`` for Warning-only reports unless
``allow_warnings`` is set (the same quirk shacl-engine has), it fills
``sh:resultPath`` on node-level constraints where pySHACL and Jena leave it
absent, and on the fixed corpus it reports both bounds of a decimal range
where the expected report names one. Comparison therefore uses
(focus, path, component, severity) tuples and treats the conforms flag as
recorded detail, exactly like the draft corpus does for shacl-engine.
"""

import os
import tempfile
from pathlib import Path

# Bounded like the other oracles: a report larger than this is an error,
# not an unbounded in-memory list.
MAX_RESULTS = 100_000


def available() -> bool:
    """Whether the SemOps ``shacl`` wheel can be imported here."""
    try:
        import shacl  # noqa: F401
    except ImportError:
        return False
    return True


def _focus(text: str) -> str:
    """A focus node as the comparison tuple wants it: IRIs without angle
    brackets, literals without their Turtle quoting."""
    if text.startswith("<") and text.endswith(">"):
        return text[1:-1]
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1]
    return text


def _path(text) -> str | None:
    """A result path: an IRI without brackets, a complex path in the
    engine's own rendering, or None when the result has no path."""
    if text is None:
        return None
    text = str(text)
    if text.startswith("<") and text.endswith(">"):
        return text[1:-1]
    return text


def validate_files(data_path, shapes_path) -> dict:
    """Validate two Turtle files with the SemOps engine, in-process.

    {"status": "pass" | "not_run" | "error", "conforms": bool | None,
    "tuples": [(focus, path, component, severity), ...] sorted,
    "reason": str}. ``pass`` means the engine ran and answered; agreement
    with an expectation is the caller's comparison. An engine rejection
    (unparsable graph, unknown node kind, a rule it cannot run) is
    ``error`` with the exception type only.
    """
    try:
        import shacl
    except ImportError:
        return {"status": "not_run", "conforms": None, "tuples": [],
                "reason": "shacl (SemOps) is not installed (requirements/reason.txt)"}
    try:
        report = shacl.validate(str(data_path), str(shapes_path))
        results = report.results
        if len(results) > MAX_RESULTS:
            return {"status": "error", "conforms": None, "tuples": [],
                    "reason": "result_limit_exceeded"}
        tuples = sorted(
            ((_focus(str(item.focus_node)), _path(item.path),
              item.component_iri, item.severity_iri) for item in results),
            key=lambda t: (t[0], t[1] or "", t[2], t[3]))
        return {"status": "pass", "conforms": bool(report.conforms),
                "tuples": tuples, "reason": ""}
    except Exception as problem:  # noqa: BLE001 - an engine failure is a recorded outcome
        return {"status": "error", "conforms": None, "tuples": [],
                "reason": type(problem).__name__}


def validate(data_ttl: str, shapes_ttl: str) -> dict:
    """validate_files over two Turtle documents held in memory. The wheel
    takes file paths, so the documents go through a private temporary
    directory that is removed afterwards."""
    if not available():
        return {"status": "not_run", "conforms": None, "tuples": [],
                "reason": "shacl (SemOps) is not installed (requirements/reason.txt)"}
    with tempfile.TemporaryDirectory(prefix="sxc-semops-") as temporary:
        root = Path(temporary)
        data, shapes = root / "data.ttl", root / "shapes.ttl"
        data.write_text(data_ttl, encoding="utf-8")
        shapes.write_text(shapes_ttl, encoding="utf-8")
        return validate_files(data, shapes)


def version() -> str | None:
    """The installed wheel version, or None when it is absent. Recorded in
    check details so a support matrix names the engine it measured."""
    try:
        import shacl
    except ImportError:
        return None
    return getattr(shacl, "__version__", None) or os.environ.get("SXC_SEMOPS_VERSION")
