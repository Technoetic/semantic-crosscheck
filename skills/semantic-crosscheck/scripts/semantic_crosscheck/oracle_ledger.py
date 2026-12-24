"""Oracle execution ledger: per-run records with retry chains and a distinct engine-failure status.

Pattern adapted from axionMultiPhysics (BSD-3-Clause): every solve is recorded, a caller accuracy
gate decides acceptance, retries are kept as a chain, and non-convergence gets its own terminal
status instead of looking like a result. Reimplemented here for external oracles (SemOps, PurRDF,
Morph-KGC, Jena, ...); no code is copied.

Status vocabulary (one per attempt, and one final status per run):

- ``accepted``: the oracle ran and its answer passed the caller's quality gate.
- ``findings``: the oracle ran and produced findings, or its answer failed the quality gate.
- ``refused``: the input was refused before running (fail-closed validation).
- ``not_run``: the oracle could not run (absent, unpinned, unsupported input).
- ``engine_failure``: the engine itself failed (crash, timeout, malformed output). This is kept
  distinct from ``findings`` and ``refused`` so an engine outage is never read as a verdict on
  the input, and a verdict is never read as an outage.

A ledger is a strict version 1 JSON document: ``{"schema": 1, "runs": [...]}`` where each run
records the oracle name, its pinned version, the command argv, and the attempt chain (status,
duration, exit code, gate verdict, reason). The final status is derived, never declared: it is
the last attempt's status, except that an ``accepted`` attempt whose gate verdict is ``fail``
derives ``findings``. Recording is opt-in; nothing here runs an oracle by itself, and a ledger
entry proves only that a run was recorded, not that the oracle's answer was correct.
"""

import json
import math
import time
from pathlib import Path

from .result import EXIT_CONFIG, Result, StageError

SCHEMA = 1
STATUSES = ("accepted", "findings", "refused", "not_run", "engine_failure")
GATE_VERDICTS = ("pass", "fail", "not_applicable")
MAX_RUNS = 10000
MAX_ATTEMPTS = 64
MAX_COMMAND_TOKENS = 128
MAX_TEXT = 512
MAX_LEDGER_BYTES = 16 * 1024 * 1024

_RUN_KEYS = {"oracle", "pinned_version", "command", "attempts"}
_ATTEMPT_KEYS = {"status", "duration_ms", "exit_code", "gate", "reason"}


class LedgerError(ValueError):
    """A ledger document that does not match the strict version 1 shape."""


def _text(value, field):
    if not isinstance(value, str) or not value or len(value) > MAX_TEXT \
            or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in value):
        raise LedgerError(f"{field}: expected a non-empty string of at most {MAX_TEXT} characters")
    return value


def attempt(status, duration_ms, *, exit_code=None, gate="not_applicable", reason=""):
    """One validated attempt record."""
    if status not in STATUSES:
        raise LedgerError(f"status: expected one of {', '.join(STATUSES)}")
    if gate not in GATE_VERDICTS:
        raise LedgerError(f"gate: expected one of {', '.join(GATE_VERDICTS)}")
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)) \
            or not math.isfinite(duration_ms) or duration_ms < 0:
        raise LedgerError("duration_ms: expected a non-negative number")
    if exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)):
        raise LedgerError("exit_code: expected an integer or null")
    if not isinstance(reason, str) or len(reason) > MAX_TEXT \
            or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in reason):
        raise LedgerError(f"reason: expected a string of at most {MAX_TEXT} characters")
    return {"status": status, "duration_ms": duration_ms, "exit_code": exit_code,
            "gate": gate, "reason": reason}


def final_status(attempts):
    """Derived run status: the last attempt, with a failed gate demoting accepted to findings."""
    last = attempts[-1]
    if last["status"] == "accepted" and last["gate"] == "fail":
        return "findings"
    return last["status"]


def run_record(oracle, pinned_version, command, attempts):
    """One validated run record with its derived final status and retry count."""
    record = {"oracle": _text(oracle, "oracle"),
              "pinned_version": _text(pinned_version, "pinned_version"),
              "command": _command(command),
              "attempts": _attempts(attempts)}
    record["final_status"] = final_status(record["attempts"])
    record["retries"] = len(record["attempts"]) - 1
    record["total_duration_ms"] = sum(a["duration_ms"] for a in record["attempts"])
    return record


def _command(command):
    if not isinstance(command, list) or not command or len(command) > MAX_COMMAND_TOKENS:
        raise LedgerError(f"command: expected a list of 1..{MAX_COMMAND_TOKENS} tokens")
    return [_text(token, "command token") for token in command]


def _attempts(attempts):
    if not isinstance(attempts, list) or not attempts or len(attempts) > MAX_ATTEMPTS:
        raise LedgerError(f"attempts: expected a list of 1..{MAX_ATTEMPTS} attempts")
    checked = []
    for item in attempts:
        if not isinstance(item, dict) or set(item) - _ATTEMPT_KEYS or "status" not in item \
                or "duration_ms" not in item:
            raise LedgerError("attempt: expected status and duration_ms, no unknown keys")
        checked.append(attempt(item["status"], item["duration_ms"],
                               exit_code=item.get("exit_code"),
                               gate=item.get("gate", "not_applicable"),
                               reason=item.get("reason", "")))
    return checked


def validate_ledger(document):
    """Validate a parsed ledger document; returns the list of run records with derived fields."""
    if not isinstance(document, dict) or set(document) != {"schema", "runs"}:
        raise LedgerError("ledger: expected exactly the keys schema and runs")
    if document["schema"] != SCHEMA:
        raise LedgerError(f"schema: expected {SCHEMA}")
    runs = document["runs"]
    if not isinstance(runs, list) or len(runs) > MAX_RUNS:
        raise LedgerError(f"runs: expected a list of at most {MAX_RUNS} runs")
    records = []
    for run in runs:
        if not isinstance(run, dict) or set(run) != _RUN_KEYS:
            raise LedgerError("run: expected exactly oracle, pinned_version, command and attempts")
        records.append(run_record(run["oracle"], run["pinned_version"], run["command"], run["attempts"]))
    return records


def summarize(records):
    """Counts by final status, retry totals, and the oracles that ended in engine failure."""
    counts = {status: 0 for status in STATUSES}
    for record in records:
        counts[record["final_status"]] += 1
    return {"runs": len(records), "counts": counts,
            "retries": sum(r["retries"] for r in records),
            "total_duration_ms": sum(r["total_duration_ms"] for r in records),
            "engine_failure_oracles": sorted({r["oracle"] for r in records
                                              if r["final_status"] == "engine_failure"})}


def timed_attempt(fn, *, gate="not_applicable"):
    """Run ``fn`` once and return ``(value, attempt)``; an exception becomes engine_failure.

    The exception is not re-raised: the caller decides whether to retry, and the attempt record
    carries only the exception type name, never its message (messages can quote input values).
    """
    started = time.monotonic()
    try:
        value = fn()
    except Exception as exc:  # noqa: BLE001 - recorded as engine_failure by design
        return None, attempt("engine_failure", round((time.monotonic() - started) * 1000, 3),
                             gate=gate, reason=type(exc).__name__)
    return value, attempt("accepted", round((time.monotonic() - started) * 1000, 3), gate=gate)


def _no_duplicates(pairs):
    document = {}
    for key, value in pairs:
        if key in document:
            raise LedgerError(f"duplicate key: {key}")
        document[key] = value
    return document


def prepare_run(args, out):
    ledger = getattr(args, "ledger", None)
    if not ledger:
        raise StageError("oracle-ledger requires --ledger FILE", EXIT_CONFIG)
    source = Path(ledger)
    if out is not None:
        target = Path(out) / "oracle_ledger" / "result.json"
        if source.resolve() == target.resolve() or (source.exists() and target.exists()
                                                     and source.samefile(target)):
            raise StageError("diagnostic output aliases an input", EXIT_CONFIG)


def run(cfg, args, out):
    """Audit a recorded ledger: schema, per-status verdict, and engine failures kept distinct."""
    res = Result("oracle_ledger")
    path = Path(args.ledger)
    try:
        raw = path.read_bytes()
    except OSError:
        raise StageError(f"--ledger {path.name}: no such file (check the path; nothing was run)",
                         EXIT_CONFIG) from None
    if len(raw) > MAX_LEDGER_BYTES:
        res.add("oracle_ledger:schema", "fail", "", reason="ledger_too_large", bytes=len(raw))
        return res
    try:
        records = validate_ledger(json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates))
    except (UnicodeDecodeError, json.JSONDecodeError, LedgerError) as exc:
        res.add("oracle_ledger:schema", "fail", "", reason=type(exc).__name__)
        return res
    summary = summarize(records)
    counts = summary["counts"]
    res.add("oracle_ledger:schema", "pass", "", runs=summary["runs"], retries=summary["retries"],
            total_duration_ms=summary["total_duration_ms"])
    blocking = counts["findings"] + counts["refused"]
    if blocking:
        res.add("oracle_ledger:verdict", "fail", "", findings=counts["findings"],
                refused=counts["refused"], accepted=counts["accepted"], not_run=counts["not_run"])
    elif counts["not_run"] or not counts["accepted"]:
        res.add("oracle_ledger:verdict", "not_run", "", accepted=counts["accepted"],
                not_run=counts["not_run"], reason="no_accepted_run" if not counts["accepted"] else "oracle_not_run")
    else:
        res.add("oracle_ledger:verdict", "pass", "", accepted=counts["accepted"])
    if counts["engine_failure"]:
        res.add("oracle_ledger:engine_failures", "fail", "", engine_failure=counts["engine_failure"],
                oracles=",".join(summary["engine_failure_oracles"]))
    else:
        res.add("oracle_ledger:engine_failures", "pass", "", engine_failure=0)
    res.not_proven.append("a ledger entry proves a run was recorded with its gate verdict, "
                          "not that the oracle answer was correct")
    return res
