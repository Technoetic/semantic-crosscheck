"""shacl-engine (rdf-ext) as a third SHACL engine (v0.48.0, real runner since v0.53.0).

Why: pySHACL is the SHACL oracle SXC already uses and Apache Jena is the
second engine, but two engines can still share a mistake with the code under
test. shacl-engine (https://github.com/rdf-ext/shacl-engine, MIT) is an
independent JavaScript implementation whose authors benchmark it 15-26x
faster than pySHACL, so it serves two purposes at once: another opinion on
the same shapes and data, and a speed comparison for the SHACL part of the
reason stage.

The real package is a library without a CLI, so SXC ships a thin Node runner
(``adapters/shacl-engine/runner.mjs``, dependencies pinned in its
package.json/package-lock.json, installed with ``npm ci --ignore-scripts``)
and the adapter speaks to it:

  - the runner is ``SXC_SHACL_ENGINE`` (an absolute path to a runner script
    or a command name), else ``$SXC_SHACL_ENGINE_HOME/runner.mjs``, else the
    shipped adapter's runner when its ``node_modules`` are installed;
  - it is invoked as ``node runner.mjs validate --shapes <shapes.ttl>
    --data <data.ttl>`` and prints one JSON report:
    ``{"conforms": bool, "results": [{"focusNode": iri, "sourceShape": iri,
    "severity": iri, "component": iri, "path": iri|null,
    "value": lexical|null, "valueDatatype": iri|null}]}``;
  - anything else (missing runner or Node, nonzero exit, timeout,
    unparsable output) is ``not_run``/``error``: it never changes a verdict.

One engine quirk is recorded, not papered over: shacl-engine 1.1.6 computes
``conforms`` as "no results at all", so a Warning-only report is
non-conforming there while SHACL (and pySHACL/Jena) keep ``conforms`` true.
Callers comparing engines should compare result tuples and severities, not
the conforms flag alone.

``compare_with_pyshacl`` turns both engines' focus keys into the same
per-shape agreement a reader can act on (the same shape as
pyshacl_gold.compare_runs). The comparison needs no engine at all: given
two {shape id: keys} maps it reports agreement, so the harness is testable
without Node.js or either engine installed.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from . import procutil

ENGINE_ENV = "SXC_SHACL_ENGINE"
ENGINE_HOME_ENV = "SXC_SHACL_ENGINE_HOME"
NODE_ENV = "SXC_NODE"
TIMEOUT_S = 120

_ADAPTER_RUNNER = Path(__file__).resolve().parents[2] / "adapters" / "shacl-engine" / "runner.mjs"
_RESULT_FIELDS = ("focusNode", "sourceShape", "severity", "component", "path", "value", "valueDatatype")


def executable(env=None) -> str | None:
    """The shacl-engine runner: ``SXC_SHACL_ENGINE`` when set (an absolute
    file, or a command name looked up on PATH), else
    ``$SXC_SHACL_ENGINE_HOME/runner.mjs``, else the shipped adapter runner
    when its dependencies are installed next to it. Lookups never search
    the current directory."""
    env = os.environ if env is None else env
    configured = env.get(ENGINE_ENV)
    if configured:
        return configured if os.path.isabs(configured) and os.path.isfile(configured) else procutil.which(configured)
    home = env.get(ENGINE_HOME_ENV)
    if home:
        runner = Path(home) / "runner.mjs"
        return str(runner) if runner.is_file() else None
    if _ADAPTER_RUNNER.is_file() and (_ADAPTER_RUNNER.parent / "node_modules").is_dir():
        return str(_ADAPTER_RUNNER)
    return None


def _command(exe: str, shapes: Path, data: Path, env=None) -> list[str] | None:
    """The argv for one validation, or None when the runner is a script but
    no Node.js can be found to run it."""
    args = ["validate", "--shapes", str(shapes), "--data", str(data)]
    if exe.endswith((".mjs", ".js")):
        env = os.environ if env is None else env
        node = env.get(NODE_ENV)
        if not (node and os.path.isfile(node)):
            node = procutil.which("node")
        return [node, exe, *args] if node else None
    return [exe, *args]


def parse_report(text: str) -> dict:
    """The JSON validation report of the runner: {"conforms": bool,
    "results": [{"focusNode": str, "sourceShape": str, ...}]}. A report
    that is not a JSON object, or whose ``results`` is not a list of
    objects with string focus nodes and source shapes (and string-or-null
    severity/component/path/value fields when present), raises ValueError."""
    try:
        report = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError("not JSON") from e
    if not isinstance(report, dict) or not isinstance(report.get("conforms"), bool):
        raise ValueError("missing conforms")
    results = report.get("results")
    if not isinstance(results, list):
        raise ValueError("missing results")
    for item in results:
        if not isinstance(item, dict):
            raise ValueError("malformed result")
        for field in _RESULT_FIELDS:
            value = item.get(field)
            if field in ("focusNode", "sourceShape"):
                if not isinstance(value, str):
                    raise ValueError("malformed result")
            elif value is not None and not isinstance(value, str):
                raise ValueError("malformed result")
    return report


def focus_keys_by_shape(report: dict, shape_iris: dict) -> dict[str, set]:
    """{shape id: {focus node IRI, ...}} from a parsed report.
    ``shape_iris`` maps shape ids to their property-shape IRIs (the same
    IRIs shacl_check.focus_keys reads from sh:sourceShape). Results whose
    source shape is not one of the mapped IRIs are ignored."""
    by_source = {iri: sid for sid, iri in shape_iris.items()}
    keys = {sid: set() for sid in shape_iris}
    for item in report["results"]:
        sid = by_source.get(item["sourceShape"])
        if sid is not None:
            keys[sid].add(item["focusNode"])
    return keys


def validate(data_ttl: str, shapes_ttl: str, exe=None, *, timeout: int = TIMEOUT_S,
             runner=subprocess.run) -> dict:
    """Run shacl-engine on one data graph and shapes graph.

    {"status": "pass" | "not_run" | "error", "report": dict | None,
    "reason": str, "command": [str, ...] | None}. The graphs go to private
    temporary files (removed afterwards). ``pass`` means the engine ran and
    its report parsed; whether the data conforms is in
    ``report["conforms"]`` and is decided by the caller, not here.
    """
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "report": None,
                "reason": "no shacl-engine runner: install adapters/shacl-engine (npm ci) "
                          "or set SXC_SHACL_ENGINE / SXC_SHACL_ENGINE_HOME",
                "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_shacl_engine_") as tmp:
        data, shapes = Path(tmp) / "data.ttl", Path(tmp) / "shapes.ttl"
        data.write_text(data_ttl, encoding="utf-8")
        shapes.write_text(shapes_ttl, encoding="utf-8")
        command = _command(exe, shapes, data)
        if command is None:
            return {"status": "not_run", "report": None,
                    "reason": "no Node.js executable: set SXC_NODE or put node on PATH",
                    "command": None}
        try:
            completed = runner(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"status": "not_run", "report": None, "reason": f"shacl-engine timed out after {timeout}s",
                    "command": command}
        except OSError as e:
            return {"status": "error", "report": None, "reason": type(e).__name__, "command": command}
    if completed.returncode != 0:
        stderr = (completed.stderr or "").strip().splitlines()
        detail = stderr[0][:200] if stderr else f"exit status {completed.returncode}"
        return {"status": "error", "report": None, "reason": detail, "command": command}
    try:
        report = parse_report(completed.stdout or "")
    except ValueError as e:
        return {"status": "error", "report": None, "reason": f"unparsable report: {e}", "command": command}
    return {"status": "pass", "report": report, "reason": "", "command": command}


def compare_with_pyshacl(engine_keys: dict, pyshacl_keys: dict) -> dict[str, dict]:
    """Per shape, the agreement between shacl-engine's focus keys and
    pySHACL's: {"agree": bool, "engine_keys": set, "pyshacl_keys": set,
    "engine_only": [...], "pyshacl_only": [...] }. Shapes present on only
    one side are reported with the missing side as None and ``agree`` False,
    so a missing answer is never read as agreement."""
    out = {}
    for sid in sorted(set(engine_keys) | set(pyshacl_keys)):
        e, p = engine_keys.get(sid), pyshacl_keys.get(sid)
        if e is None or p is None:
            out[sid] = {"agree": False, "engine_keys": e, "pyshacl_keys": p,
                        "engine_only": [], "pyshacl_only": []}
        else:
            out[sid] = {"agree": e == p, "engine_keys": e, "pyshacl_keys": p,
                        "engine_only": sorted(e - p), "pyshacl_only": sorted(p - e)}
    return out
