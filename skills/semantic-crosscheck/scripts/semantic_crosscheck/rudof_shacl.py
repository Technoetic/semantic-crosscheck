"""rudof Rust SHACL engine as an optional fifth SHACL oracle (v0.55.0).

Why: v0.54.0 added the SemOps Rust ``shacl`` wheel as a positive control for
SHACL 1.2 Working Draft tracking, leaving a single-maintainer dependency on the
Rust SHACL side. ``rudof`` (https://github.com/rudof-project/rudof, Apache-2.0
OR MIT, WESO Research Group) is an independently maintained Rust CLI validator
supporting SHACL and ShEx.

Adapter contract (external CLI, never bundled):
  - executable is ``SXC_RUDOF`` (an absolute path or a command name) or
    ``rudof`` on PATH; lookups never search the current directory;
  - ``rudof shacl-validate --shapes <shapes.ttl> --result-format json
    <data.ttl>`` validates the data graph against the shapes graph and prints a
    strict JSON validation report;
  - availability is fail-closed: no ``rudof`` executable means ``not_run``
    (``rudof_unavailable``); timeout means ``not_run``; nonzero exit without a
    parseable report, oversized output or malformed report means ``error``;
  - comparison normalizes to sorted ``(focus, path, component, severity)``
    tuples, matching pySHACL, Apache Jena, shacl-engine and SemOps.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import constraints, procutil, runtime_provenance

RUDOF_ENV = "SXC_RUDOF"
TIMEOUT_S = 60
MAX_RESULTS = 100_000
MAX_OUTPUT_BYTES = 16 * 1024 * 1024

_SH = "http://www.w3.org/ns/shacl#"
_SEVERITY_MAP = {
    "violation": _SH + "Violation",
    "sh:violation": _SH + "Violation",
    "warning": _SH + "Warning",
    "sh:warning": _SH + "Warning",
    "info": _SH + "Info",
    "sh:info": _SH + "Info",
}


def executable(env=None) -> str | None:
    """The ``rudof`` command: ``SXC_RUDOF`` when set, else ``rudof`` on PATH."""
    env = os.environ if env is None else env
    configured = env.get(RUDOF_ENV)
    if configured:
        return configured if os.path.isabs(configured) and os.path.isfile(configured) else procutil.which(configured)
    return procutil.which("rudof")


def available(env=None) -> bool:
    """Whether an external ``rudof`` executable is available."""
    return executable(env) is not None


def _strip_term(value: Any) -> str:
    if isinstance(value, dict):
        extracted: str | None = None
        for key in ("iri", "value", "id", "@id"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                extracted = candidate
                break
        if extracted is None:
            raise ValueError("invalid_rudof_term")
        value = extracted
    elif not isinstance(value, str):
        raise ValueError("invalid_rudof_term")
    text = value.strip()
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1].strip()
    elif len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    if not text:
        raise ValueError("empty_rudof_term")
    return text


def _normalize_sh_iri(value: Any) -> str:
    text = _strip_term(value)
    low = text.lower()
    if low in _SEVERITY_MAP:
        return _SEVERITY_MAP[low]
    if text.startswith("sh:"):
        return _SH + text[3:]
    return text


def _normalize_path(value: Any) -> str | None:
    if value is None:
        return None
    return _strip_term(value)


def parse_json_report(text: str) -> tuple[bool, list[tuple[str, str | None, str, str]]]:
    """Parse a strict rudof JSON SHACL validation report into `(conforms, sorted_tuples)`."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty_rudof_report")
    if len(text.encode("utf-8")) > MAX_OUTPUT_BYTES:
        raise ValueError("rudof_report_too_large")
    doc = constraints.decode_json(text)
    if not isinstance(doc, dict):
        raise ValueError("invalid_rudof_report")
    raw_conforms = doc.get("conforms")
    if type(raw_conforms) is not bool:
        raise ValueError("missing_conforms_flag")
    raw_results = doc.get("results")
    if raw_results is None:
        raw_results = []
    if not isinstance(raw_results, list):
        raise ValueError("invalid_rudof_results")
    if len(raw_results) > MAX_RESULTS:
        raise ValueError("result_limit_exceeded")

    tuples: list[tuple[str, str | None, str, str]] = []
    for item in raw_results:
        if not isinstance(item, dict):
            raise ValueError("invalid_rudof_result_item")
        focus_raw = item.get("focus_node") if "focus_node" in item else item.get("focusNode")
        comp_raw = (
            item.get("source_constraint_component")
            if "source_constraint_component" in item
            else item.get("sourceConstraintComponent", item.get("component"))
        )
        sev_raw = (
            item.get("severity")
            if "severity" in item
            else item.get("result_severity", item.get("resultSeverity"))
        )
        path_raw = item.get("result_path") if "result_path" in item else item.get("resultPath", item.get("path"))
        if focus_raw is None or comp_raw is None or sev_raw is None:
            raise ValueError("incomplete_rudof_result_item")
        tuples.append((
            _strip_term(focus_raw),
            _normalize_path(path_raw),
            _normalize_sh_iri(comp_raw),
            _normalize_sh_iri(sev_raw),
        ))
    tuples.sort(key=lambda t: (t[0], t[1] or "", t[2], t[3]))
    return raw_conforms, tuples


def validate_files(
    data_path,
    shapes_path,
    *,
    exe: str | None = None,
    timeout: int = TIMEOUT_S,
    runner=subprocess.run,
) -> dict[str, Any]:
    """Validate two Turtle files with the external ``rudof`` CLI.

    Returns ``{"status": "pass" | "not_run" | "error", "conforms": bool | None,
    "tuples": [...], "reason": str}``.
    """
    exe = executable() if exe is None else exe
    if not exe:
        return {
            "status": "not_run",
            "conforms": None,
            "tuples": [],
            "reason": "rudof_unavailable",
        }
    command = [
        exe,
        "shacl-validate",
        "--shapes",
        str(shapes_path),
        "--result-format",
        "json",
        str(data_path),
    ]
    try:
        completed = runner(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env=runtime_provenance._probe_env(),
        )
    except subprocess.TimeoutExpired:
        return {"status": "not_run", "conforms": None, "tuples": [], "reason": "rudof_timeout"}
    except OSError as exc:
        return {"status": "error", "conforms": None, "tuples": [], "reason": type(exc).__name__}

    stdout = completed.stdout or ""
    if len(stdout.encode("utf-8")) > MAX_OUTPUT_BYTES:
        return {"status": "error", "conforms": None, "tuples": [], "reason": "rudof_report_too_large"}
    try:
        conforms, tuples = parse_json_report(stdout)
    except (ValueError, json.JSONDecodeError):
        reason = "invalid_rudof_json" if completed.returncode in (0, 1) else f"rudof_exit_{completed.returncode}"
        return {"status": "error", "conforms": None, "tuples": [], "reason": reason}
    if completed.returncode not in (0, 1):
        return {
            "status": "error",
            "conforms": None,
            "tuples": [],
            "reason": f"rudof_exit_{completed.returncode}",
        }
    return {"status": "pass", "conforms": conforms, "tuples": tuples, "reason": ""}


def validate(
    data_ttl: str,
    shapes_ttl: str,
    *,
    exe: str | None = None,
    timeout: int = TIMEOUT_S,
    runner=subprocess.run,
) -> dict[str, Any]:
    """Validate in-memory Turtle documents via a private temporary directory."""
    exe = executable() if exe is None else exe
    if not exe:
        return {
            "status": "not_run",
            "conforms": None,
            "tuples": [],
            "reason": "rudof_unavailable",
        }
    with tempfile.TemporaryDirectory(prefix="sxc-rudof-") as temporary:
        root = Path(temporary)
        data = root / "data.ttl"
        shapes = root / "shapes.ttl"
        data.write_text(data_ttl, encoding="utf-8")
        shapes.write_text(shapes_ttl, encoding="utf-8")
        return validate_files(data, shapes, exe=exe, timeout=timeout, runner=runner)


def version(exe: str | None = None, *, timeout: int = 15, runner=subprocess.run) -> str | None:
    """Version string reported by ``rudof --version``, or None when absent/unreadable."""
    exe = executable() if exe is None else exe
    if not exe:
        return None
    try:
        completed = runner(
            [exe, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env=runtime_provenance._probe_env(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    text = (completed.stdout or completed.stderr or "").strip()
    return text.splitlines()[0].strip()[:128] if text else None
