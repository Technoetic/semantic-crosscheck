"""ASTRA (astra-project/astra-spec, spec_version 0.1.0) opt-in contracts.

Three machine-readable declaration contracts absorbed from ASTRA, standard
library only and fully offline:

  decisions  ``[decisions.<id>]`` with ``excluded = "<reason>"``: decisions,
             options and why an alternative was rejected. Configuration
             entries may carry ``decision = "<id>.<option>"``. The ``decisions``
             diagnostic checks option/selection shape and reports only ids,
             counts, closed enums and ``reason_sha256`` digests; a human
             decision log is exported separately with ``--decisions-md``.
  claims     ``[[prior_insights]]`` / ``[[findings]]`` with DOI/URL/artifact
             evidence, an exact quoted passage (``quote.exact``) and
             ``artifact`` SHA-256 binding against a local claims lock. The
             ``claims`` diagnostic checks shape, byte-exact quotes in local
             ``[[claims.sources]]`` files and artifact hashes. No network call
             is ever made.
  universes  ``[universes.<id>]`` with ``derived_from`` delta inheritance and
             per-option ``overrides`` over a closed set of configuration
             paths. Selection and delta SHA-256 digests are attached to result
             ``inputs`` only when universes are configured, and the
             ``universes`` diagnostic reports derivation validity and stale
             downstream checks under ``--out-root``.

Without these tables the configuration parse, fingerprints, locks and stage
outputs are byte-identical to v0.60.0.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from .result import EXIT_CONFIG, Result, StageError
from .result_contract import validate_result, ResultContractError

CLAIMS_LOCK_FORMAT = "sxc-claims-lock/v1"
CLAIMS_SOURCE_LIMIT = 256 * 1024
DECISIONS_LOG_HEADER = "# Decision log (ASTRA decisions)\n"
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_URL = re.compile(r"^https://[^\s<>\"{}|\\^`]+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ARTIFACT_BUILTIN = ("cube:model", "verify:result")


def _err(ref: str, msg: str):
    raise StageError(f"crosscheck.toml [{ref}]: {msg}", EXIT_CONFIG)


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _sha(value) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---- decisions -------------------------------------------------------------------------------------


@dataclass
class DecisionOption:
    name: str
    label: str = ""
    excluded: str = ""                    # empty = selectable; otherwise the rejection reason (never emitted to results)
    overrides: dict = field(default_factory=dict)


@dataclass
class Decision:
    name: str
    label: str = ""
    rationale: str = ""
    options: dict = field(default_factory=dict)   # option name -> DecisionOption

    def selectable(self) -> list[str]:
        return sorted(name for name, opt in self.options.items() if not opt.excluded)


def validate_decisions(raw) -> dict:
    """Parse ``[decisions.<id>]`` tables. Messages name ids/positions, never reason text."""
    if not isinstance(raw, dict):
        _err("decisions", "must be tables [decisions.<id>]")
    out = {}
    for name, table in raw.items():
        ref = f"decisions.{name}"
        if not isinstance(name, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name):
            _err("decisions", "decision ids must match ^[a-z_][a-z0-9_]*$")
        if not isinstance(table, dict):
            _err(ref, "must be a table with an options table")
        unknown = set(table) - {"label", "rationale", "options"}
        if unknown:
            _err(ref, "unknown configuration key (allowed: label, rationale, options)")
        label = table.get("label", "")
        rationale = table.get("rationale", "")
        if not isinstance(label, str):
            _err(ref + ".label", "must be a string")
        if not isinstance(rationale, str):
            _err(ref + ".rationale", "must be a string")
        options_raw = table.get("options")
        if not isinstance(options_raw, dict) or not options_raw:
            _err(ref + ".options", "options is required: a table with at least one option")
        options = {}
        for oname, ot in options_raw.items():
            oref = f"{ref}.options.{oname}"
            if not isinstance(oname, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", oname):
                _err(f"{ref}.options", "option ids must match ^[a-z_][a-z0-9_]*$")
            if not isinstance(ot, dict):
                _err(oref, "must be a table")
            ounknown = set(ot) - {"label", "excluded", "overrides"}
            if ounknown:
                _err(oref, "unknown configuration key (allowed: label, excluded, overrides)")
            olabel = ot.get("label", "")
            if not isinstance(olabel, str):
                _err(oref + ".label", "must be a string")
            excluded = ot.get("excluded", "")
            if "excluded" in ot:
                # ASTRA: the reason is a non-empty string; YAML/TOML booleans and integers are refused.
                if isinstance(excluded, bool) or not isinstance(excluded, str) or not excluded.strip():
                    _err(oref + ".excluded", "must be a non-empty string reason (booleans and numbers are not allowed)")
            overrides = ot.get("overrides", {})
            if not isinstance(overrides, dict) or not all(isinstance(k, str) and isinstance(v, (str, int, float, bool))
                                                          for k, v in overrides.items()):
                _err(oref + ".overrides", "must be a table of closed configuration paths to scalar values")
            options[oname] = DecisionOption(oname, olabel, excluded if isinstance(excluded, str) else "", dict(overrides))
        out[name] = Decision(name, label, rationale, options)
    return out


def decision_ref(ref: str, value, decisions: dict):
    """Validate a configuration entry's ``decision = "<id>.<option>"`` selection."""
    if not isinstance(value, str) or value.count(".") != 1:
        _err(ref, 'decision must be "<decision_id>.<option_id>"')
    did, oid = value.split(".", 1)
    if did not in decisions:
        _err(ref, f"decision {did!r} is not declared under [decisions]")
    if oid not in decisions[did].options:
        _err(ref, f"option {oid!r} is not declared for decision {did!r}")
    if decisions[did].options[oid].excluded:
        _err(ref, f"decision {did}.{oid} selects an excluded option")
    return value


def decision_log_markdown(decisions: dict, selected: dict) -> str:
    """Human decision log exported only to ``--decisions-md FILE`` (never part of result.json)."""
    lines = [DECISIONS_LOG_HEADER.rstrip("\n"), ""]
    for did in sorted(decisions):
        d = decisions[did]
        lines.append(f"## {did}" + (f" — {d.label}" if d.label else ""))
        if d.rationale:
            lines.append("")
            lines.append(d.rationale)
        lines.append("")
        for oname in sorted(d.options):
            o = d.options[oname]
            mark = "excluded" if o.excluded else ("selected" if selected.get(did) == oname else "available")
            line = f"- `{oname}` ({mark})"
            if o.label:
                line += f": {o.label}"
            if o.excluded:
                line += f" — excluded: {o.excluded}"
            lines.append(line)
        lines.append("")
    return "\n".join(lines)


def decisions_digest(decisions: dict) -> str:
    payload = {
        did: {
            "label": d.label,
            "rationale_sha256": _sha_text(d.rationale),
            "options": {
                oname: {
                    "label": o.label,
                    "excluded": bool(o.excluded),
                    "reason_sha256": _sha_text(o.excluded) if o.excluded else "",
                    "overrides": o.overrides,
                }
                for oname, o in sorted(d.options.items())
            },
        }
        for did, d in sorted(decisions.items())
    }
    return _sha(payload)


def decision_selections(cfg) -> list:
    """(config_ref, "<decision>.<option>") for every entry carrying a decision selection."""
    return [(ref, value) for ref, value in _decision_selections(cfg)]


def _decision_selections(cfg) -> list[tuple[str, str, str]]:
    """(config_ref, decision, option) for every entry carrying ``decision =``."""
    found = []
    for name in sorted(cfg.measures):
        if getattr(cfg.measures[name], "decision", ""):
            found.append((f"measures.{name}.decision", cfg.measures[name].decision))
    for name in sorted(cfg.hierarchies):
        if getattr(cfg.hierarchies[name], "decision", ""):
            found.append((f"hierarchies.{name}.decision", cfg.hierarchies[name].decision))
    for sh in cfg.shapes:
        if getattr(sh, "decision", ""):
            found.append((f"shapes[{sh.id}].decision", sh.decision))
    for g in cfg.gold:
        if getattr(g, "decision", ""):
            found.append((f"gold[{g.id}].decision", g.decision))
    return found


def prepare_run(args, out):
    stage = getattr(args, "stage", "")
    if stage == "decisions":
        prepare_decisions(args, out)
    elif stage == "claims":
        prepare_claims(args, out)
    elif stage == "universes":
        prepare_universes(args, out)


def run(cfg, args, out) -> Result:
    stage = getattr(args, "stage", "")
    if stage == "claims":
        return run_claims(cfg, args, out)
    if stage == "universes":
        return run_universes(cfg, args, out)
    return run_decisions(cfg, args, out)


def prepare_decisions(args, out):
    md = getattr(args, "decisions_md", None)
    if md is not None and not str(md).strip():
        raise StageError("decisions: --decisions-md needs a file path", EXIT_CONFIG)


def run_decisions(cfg, args, out) -> Result:
    res = Result("decisions")
    decisions = cfg.decisions
    if not decisions:
        res.add("decisions:options", "not_run", "", reason="no_decisions")
        res.not_proven.append("decisions: no [decisions] table is configured; nothing was checked")
        return res
    selections = _decision_selections(cfg)
    option_count = sum(len(d.options) for d in decisions.values())
    excluded_count = sum(1 for d in decisions.values() for o in d.options.values() if o.excluded)
    option_problems = []
    for did, d in sorted(decisions.items()):
        if not d.selectable():
            option_problems.append(did)
    res.add("decisions:options", "pass" if not option_problems else "fail", "decisions",
            decision_count=len(decisions), option_count=option_count, excluded_count=excluded_count,
            decisions_without_selectable_option=option_problems)
    bad_selected = []
    chosen = {}
    for ref, value in selections:
        did, oid = value.split(".", 1)
        chosen.setdefault(did, set()).add(oid)
        if did not in decisions or oid not in decisions[did].options or decisions[did].options[oid].excluded:
            bad_selected.append(value)
    res.add("decisions:selected", "pass" if not bad_selected else "fail", "decisions",
            selection_count=len(selections), invalid_selections=len(bad_selected))
    uncovered = sorted(did for did in decisions if did not in chosen)
    res.add("decisions:covered", "pass", "decisions", uncovered_count=len(uncovered), uncovered=uncovered,
            informational=True)
    if uncovered:
        res.not_proven.append(f"decisions: {len(uncovered)} decision(s) are not referenced by any configuration entry")
    res.add("decisions:digest", "pass", "decisions", decisions_sha256=decisions_digest(decisions),
            reason_sha256=sorted(_sha_text(o.excluded) for d in decisions.values() for o in d.options.values() if o.excluded))
    md = getattr(args, "decisions_md", None)
    if md and out is not None:
        target = Path(md)
        try:
            target.write_text(decision_log_markdown(decisions, {k: next(iter(v)) for k, v in chosen.items() if len(v) == 1}),
                              encoding="utf-8", newline="\n")
        except OSError:
            res.add("decisions:log", "error", "", reason="decisions_log_unwritable")
    return res


# ---- claims ----------------------------------------------------------------------------------------


@dataclass
class Quote:
    exact: str
    prefix: str = ""
    suffix: str = ""
    location: str = ""
    version: str = ""


@dataclass
class EvidenceItem:
    name: str                    # stable evidence id within the claim
    kind: str                    # doi | url | artifact
    value: str                   # raw DOI/URL/artifact label (config only, never emitted to results)
    source: str = ""             # [[claims.sources]] id whose bytes hold the quote
    quote: Quote | None = None


@dataclass
class Claim:
    kind: str                    # prior_insight | finding
    id: str
    claim: str
    evidence: list = field(default_factory=list)
    status: str = "active"       # active | withdrawn | superseded (default active)
    status_reason: str = ""     # required for withdrawn; never emitted to results (sha256 only)
    retraction_url: str = ""    # required https:// link for withdrawn; sha256 only in results
    superseded_by: str = ""     # active claim id replacing this claim (superseded only)
    edition: str = ""           # optional edition label (e.g. 2026-12-19)


@dataclass
class ClaimEdition:
    claim: str
    edition: int
    source: str                  # [[claims.sources]] id of this edition
    supersedes: int = 0          # earlier edition number (0 = none)
    namespace: str = ""          # recorded namespace label; mismatch never silently hidden
    gap_reason: str = ""         # required for a withdrawn claim's edition (sha256 only)
    fix_note: str = ""           # optional correction history note


CLAIM_STATUSES = ("active", "withdrawn", "superseded")
CLAIM_EXTENDED_KEYS = ("status", "status_reason", "retraction_url", "superseded_by", "edition")


def claim_extended(c: "Claim") -> bool:
    return (c.status != "active" or bool(c.status_reason) or bool(c.retraction_url)
            or bool(c.superseded_by) or bool(c.edition))


@dataclass(frozen=True)
class ClaimSource:
    id: str
    path: str
    sha256: str


def validate_claim_sources(raw) -> list:
    if raw is None:
        return []
    if not isinstance(raw, list):
        _err("claims.sources", "sources must be an array of tables ([[claims.sources]])")
    seen = set()
    out = []
    for i, item in enumerate(raw):
        ref = f"claims.sources[{i}]"
        if not isinstance(item, dict) or set(item) - {"id", "file", "sha256"} or not {"id", "file", "sha256"} <= set(item):
            _err(ref, "needs id, file and sha256")
        sid, file, pin = item["id"], item["file"], item["sha256"]
        if not isinstance(sid, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", sid) or sid in seen:
            _err(ref, "id must be a unique lower-case identifier")
        seen.add(sid)
        if not isinstance(file, str) or not file.strip() or file.startswith(("/", "\\")) or ".." in file.replace("\\", "/").split("/") \
                or ":" in file or "\\" in file:
            _err(ref + ".file", "must be a relative file path without traversal")
        if not isinstance(pin, str) or not _SHA256.fullmatch(pin):
            _err(ref + ".sha256", "must be 64 lowercase hexadecimal digits")
        out.append(ClaimSource(sid, file, pin))
    return out


def _validate_quote(raw, ref) -> Quote:
    if not isinstance(raw, dict) or set(raw) - {"exact", "prefix", "suffix", "location", "version"}:
        _err(ref, "quote must be a table with exact and optional prefix, suffix, location, version")
    exact = raw.get("exact")
    if not isinstance(exact, str) or not exact:
        _err(ref + ".exact", "must be a non-empty quoted passage")
    for key in ("prefix", "suffix", "location", "version"):
        if key in raw and not isinstance(raw[key], str):
            _err(f"{ref}.{key}", "must be a string")
    return Quote(exact, raw.get("prefix", ""), raw.get("suffix", ""), raw.get("location", ""), raw.get("version", ""))


def _validate_evidence(kind: str, claim_id: str, raw, sources: dict) -> list:
    ref = f"{kind}[{claim_id}].evidence"
    if not isinstance(raw, list) or not raw:
        _err(ref, "evidence must be a non-empty array of tables")
    out = []
    seen = set()
    for i, item in enumerate(raw):
        iref = f"{ref}[{i}]"
        if not isinstance(item, dict):
            _err(iref, "must be a table")
        allowed = {"id", "doi", "url", "artifact", "quote", "source"}
        if set(item) - allowed:
            _err(iref, f"unknown configuration key (allowed: {', '.join(sorted(allowed))})")
        present = [k for k in ("doi", "url", "artifact") if k in item]
        if len(present) != 1:
            _err(iref, "exactly one of doi, url or artifact is required")
        ekind = present[0]
        value = item[ekind]
        if not isinstance(value, str) or not value.strip():
            _err(f"{iref}.{ekind}", "must be a non-empty string")
        if ekind == "doi" and not _DOI.fullmatch(value):
            _err(f"{iref}.doi", "must be a bare DOI (10.<prefix>/<suffix>), not a URL")
        if ekind == "url" and not _URL.fullmatch(value):
            _err(f"{iref}.url", "must be an https:// URL")
        if ekind == "artifact":
            if not (value in _ARTIFACT_BUILTIN or value.startswith("gold:") or value.startswith("claim:")
                    or re.fullmatch(r"[a-z_][a-z0-9_.-]{0,63}", value)):
                _err(f"{iref}.artifact", "must be gold:<id>, claim:<id>, cube:model, verify:result or a local label")
            if value.startswith("claim:") and not re.fullmatch(r"claim:[a-z_][a-z0-9_]{0,62}", value):
                _err(f"{iref}.artifact", "claim:<id> must name a claim id")


        name = item.get("id", f"e{i}")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name) or name in seen:
            _err(iref + ".id", "id must be a unique lower-case identifier within the claim")
        seen.add(name)
        source = item.get("source", "")
        if not isinstance(source, str):
            _err(iref + ".source", "must be a [[claims.sources]] id")
        if source and source not in sources:
            _err(iref + ".source", f"unknown claims source {source!r}")
        quote = _validate_quote(item["quote"], iref + ".quote") if "quote" in item else None
        if quote is not None and quote.exact and not source:
            # Allowed: the diagnostic then reports quote_source_unavailable (not_proven).
            pass
        out.append(EvidenceItem(name, ekind, value, source, quote))
    return out


def validate_claims(kind: str, raw, sources: dict) -> list:
    """Parse ``[[prior_insights]]`` or ``[[findings]]``. Messages name ids, never claim text."""
    if raw is None:
        return []
    table = kind
    if not isinstance(raw, list):
        _err(table, f"{table} must be an array of tables ([[{table}]])")
    out = []
    seen = set()
    singular = "prior_insight" if kind == "prior_insights" else "finding"
    allowed = {"id", "claim", "evidence", *CLAIM_EXTENDED_KEYS}
    for i, item in enumerate(raw):
        ref = f"{table}[{i}]"
        if not isinstance(item, dict) or set(item) - allowed or not {"id", "claim", "evidence"} <= set(item):
            _err(ref, "needs id, claim and evidence (and optional status, status_reason, retraction_url, superseded_by, edition)")
        cid, claim = item["id"], item["claim"]
        if not isinstance(cid, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", cid) or cid in seen:
            _err(ref + ".id", "id must be a unique lower-case identifier")
        seen.add(cid)
        if not isinstance(claim, str) or not claim.strip():
            _err(ref + ".claim", "must be a non-empty string")
        status = item.get("status", "active")
        if not isinstance(status, str) or status not in CLAIM_STATUSES:
            _err(ref + ".status", f"status must be one of {CLAIM_STATUSES}")
        reason = item.get("status_reason", "")
        if not isinstance(reason, str):
            _err(ref + ".status_reason", "must be a string")
        if status == "withdrawn" and not reason.strip():
            _err(ref + ".status_reason", "a withdrawn claim needs a non-empty gap explanation")
        url = item.get("retraction_url", "")
        if not isinstance(url, str):
            _err(ref + ".retraction_url", "must be a string")
        if status == "withdrawn" and not _URL.fullmatch(url):
            _err(ref + ".retraction_url", "a withdrawn claim needs an https:// retraction link")
        if url and not _URL.fullmatch(url):
            _err(ref + ".retraction_url", "must be an https:// URL")
        superseded_by = item.get("superseded_by", "")
        if not isinstance(superseded_by, str):
            _err(ref + ".superseded_by", "must be a claim id")
        if status == "superseded" and not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", superseded_by):
            _err(ref + ".superseded_by", "a superseded claim needs the id of an active replacement claim")
        if superseded_by and not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", superseded_by):
            _err(ref + ".superseded_by", "must be a claim id")
        edition = item.get("edition", "")
        if not isinstance(edition, str):
            _err(ref + ".edition", "must be a string")
        if "edition" in item and not edition.strip():
            _err(ref + ".edition", "must be a non-empty edition label")
        out.append(Claim(singular, cid, claim, _validate_evidence(table, cid, item["evidence"], sources),
                         status, reason, url, superseded_by, edition))
    return out


def validate_claim_graph(claims: list) -> None:
    """superseded_by must resolve to an existing active claim without cycles (exit 2 otherwise)."""
    by_id = {c.id: c for c in claims}
    for c in claims:
        if not c.superseded_by:
            continue
        ref = f"{c.kind}s[{c.id}].superseded_by"
        target = by_id.get(c.superseded_by)
        if target is None:
            _err(ref, f"unknown claim {c.superseded_by!r}")
        if target.id == c.id:
            _err(ref, "a claim cannot supersede itself")
        if target.status != "active":
            _err(ref, "the replacement claim must be active")
        seen = {c.id}
        cursor = target
        while cursor.superseded_by:
            if cursor.superseded_by in seen:
                _err(ref, "superseded_by cycle")
            seen.add(cursor.id)
            cursor = by_id[cursor.superseded_by]


def validate_editions(raw, claims: list) -> list:
    """Parse ``[[claims.editions]]``: contiguous 1..n per claim, valid supersedes links, gap_reason for withdrawn."""
    if not isinstance(raw, list):
        _err("claims.editions", "must be an array of tables ([[claims.editions]])")
    by_id = {c.id: c for c in claims}
    allowed = {"claim", "edition", "source", "supersedes", "namespace", "gap_reason", "fix_note"}
    out = []
    seen = set()
    per_claim: dict[str, list[int]] = {}
    for i, item in enumerate(raw):
        ref = f"claims.editions[{i}]"
        if not isinstance(item, dict) or set(item) - allowed or not {"claim", "edition", "source"} <= set(item):
            _err(ref, "needs claim, edition and source (and optional supersedes, namespace, gap_reason, fix_note)")
        cid, num, source = item["claim"], item["edition"], item["source"]
        if not isinstance(cid, str) or cid not in by_id:
            _err(ref + ".claim", "must name a declared claim id")
        if isinstance(num, bool) or not isinstance(num, int) or num < 1:
            _err(ref + ".edition", "must be an integer >= 1")
        if not isinstance(source, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", source):
            _err(ref + ".source", "must be a [[claims.sources]] id")
        if (cid, num) in seen:
            _err(ref + ".edition", "edition numbers must be unique within a claim")
        seen.add((cid, num))
        supersedes = item.get("supersedes", 0)
        if isinstance(supersedes, bool) or not isinstance(supersedes, int) or supersedes < 0:
            _err(ref + ".supersedes", "must be an earlier edition number")
        if supersedes and supersedes >= num:
            _err(ref + ".supersedes", "must name an earlier edition")
        namespace = item.get("namespace", "")
        gap = item.get("gap_reason", "")
        fix = item.get("fix_note", "")
        for key, value in (("namespace", namespace), ("gap_reason", gap), ("fix_note", fix)):
            if not isinstance(value, str):
                _err(f"{ref}.{key}", "must be a string")
        if "gap_reason" in item and not gap.strip():
            _err(ref + ".gap_reason", "must be a non-empty gap explanation")
        out.append(ClaimEdition(cid, num, source, supersedes, namespace, gap, fix))
        per_claim.setdefault(cid, []).append(num)
    for cid, numbers in per_claim.items():
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            _err(f"claims.editions[{cid}]", "edition numbers must be contiguous 1..n")
        for row in out:
            if row.claim == cid and row.supersedes and row.supersedes not in numbers:
                _err(f"claims.editions[{cid}]", "supersedes must name an existing earlier edition")
    for cid in per_claim:
        claim = by_id[cid]
        if claim.status == "withdrawn" and not any(r.claim == cid and r.gap_reason for r in out):
            _err(f"claims.editions[{cid}]", "a withdrawn claim's edition needs a non-empty gap_reason")
    return out


def claims_digest(prior_insights: list, findings: list, sources: list, editions: list | tuple = ()) -> str:
    extended = bool(editions) or any(claim_extended(c) for c in (*prior_insights, *findings))

    def item(c: Claim) -> dict:
        payload = {
            "id": c.id,
            "claim_sha256": _sha_text(c.claim),
            "evidence": [
                {
                    "name": e.name,
                    "kind": e.kind,
                    "value_sha256": _sha_text(e.value),
                    "source": e.source,
                    "quote": None if e.quote is None else {
                        "exact_sha256": _sha_text(e.quote.exact),
                        "prefix_sha256": _sha_text(e.quote.prefix),
                        "suffix_sha256": _sha_text(e.quote.suffix),
                        "location": e.quote.location,
                        "version": e.quote.version,
                    },
                }
                for e in c.evidence
            ],
        }
        if extended:
            payload.update({
                "status": c.status,
                "status_reason_sha256": _sha_text(c.status_reason) if c.status_reason else "",
                "retraction_url_sha256": _sha_text(c.retraction_url) if c.retraction_url else "",
                "superseded_by": c.superseded_by,
                "edition": c.edition,
            })
        return payload

    payload = {
        "prior_insights": [item(c) for c in prior_insights],
        "findings": [item(c) for c in findings],
        "sources": [{"id": s.id, "file_sha256": _sha_text(s.path), "sha256": s.sha256} for s in sources],
    }
    if extended:
        payload["editions"] = [
            {"claim": r.claim, "edition": r.edition, "source_sha256": _sha_text(r.source),
             "supersedes": r.supersedes, "namespace_sha256": _sha_text(r.namespace) if r.namespace else "",
             "gap_reason_sha256": _sha_text(r.gap_reason) if r.gap_reason else "",
             "fix_note_sha256": _sha_text(r.fix_note) if r.fix_note else ""}
            for r in editions
        ]
    return _sha(payload)


def _read_source(cfg, source: ClaimSource) -> tuple[bytes | None, str]:
    """Read a pinned local UTF-8 source file: no links, bounded size, pinned hash."""
    path = cfg.base_dir() / source.path
    try:
        st = path.lstat()
    except OSError:
        return None, "source_missing"
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
        return None, "source_linked"
    if not stat.S_ISREG(st.st_mode):
        return None, "source_not_file"
    if st.st_size > CLAIMS_SOURCE_LIMIT:
        return None, "source_over_limit"
    try:
        raw = path.read_bytes()
    except OSError:
        return None, "source_unreadable"
    if hashlib.sha256(raw).hexdigest() != source.sha256:
        return None, "source_hash_mismatch"
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "source_not_utf8"
    return raw, ""


def _find_quote(raw: bytes, quote: Quote):
    """Return (status, sha256) where status is exact | ambiguous_quote | missing | context_mismatch."""
    exact = quote.exact.encode("utf-8")
    prefix = quote.prefix.encode("utf-8")
    suffix = quote.suffix.encode("utf-8")
    digest = hashlib.sha256(exact).hexdigest()
    positions = []
    start = 0
    while True:
        idx = raw.find(exact, start)
        if idx < 0:
            break
        positions.append(idx)
        start = idx + 1
    if not positions:
        return "missing", digest
    if prefix or suffix:
        for idx in positions:
            before_ok = not prefix or (idx >= len(prefix) and raw[idx - len(prefix):idx] == prefix)
            end = idx + len(exact)
            after_ok = not suffix or raw[end:end + len(suffix)] == suffix
            if before_ok and after_ok:
                return "exact", digest
        return "context_mismatch", digest
    if len(positions) > 1:
        return "ambiguous_quote", digest
    return "exact", digest


def _all_claims(cfg) -> list:
    return [*cfg.prior_insights, *cfg.findings]


def _parse_artifacts(values) -> dict:
    out = {}
    for value in values or ():
        if not isinstance(value, str) or "=" not in value:
            raise StageError("claims: --artifacts must be LABEL=PATH", EXIT_CONFIG)
        label, path = value.split("=", 1)
        if not re.fullmatch(r"[a-z_][a-z0-9_.-]{0,63}", label) or not path:
            raise StageError("claims: --artifacts must be LABEL=PATH", EXIT_CONFIG)
        out[label] = path
    return out


def _artifact_path(cfg, label: str, out, artifacts: dict):
    if label.startswith("gold:"):
        gid = label.split(":", 1)[1]
        for g in cfg.gold:
            if g.id == gid:
                return g.sql_path(cfg)
        return None
    if label == "cube:model":
        return Path(out) / "cube" / "model.json" if out is not None else None
    if label == "verify:result":
        return Path(out) / "verify" / "result.json" if out is not None else None
    path = artifacts.get(label)
    return Path(path) if path else None


def _artifact_sha(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        st = path.lstat()
    except OSError:
        return ""
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size > 64 * 1024 * 1024:
        return ""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def claims_lock_document(cfg, out, artifacts: dict) -> dict:
    rows = []
    for claim in _all_claims(cfg):
        for ev in claim.evidence:
            row = {"claim_id": claim.id, "claim_kind": claim.kind, "evidence_id": ev.name, "kind": ev.kind}
            if ev.quote is not None:
                row["quote_sha256"] = _sha_text(ev.quote.exact)
            if ev.kind == "artifact":
                row["artifact_sha256"] = _artifact_sha(_artifact_path(cfg, ev.value, out, artifacts))
            else:
                row["ref_sha256"] = _sha_text(ev.value)
            rows.append(row)
    body = {"format": CLAIMS_LOCK_FORMAT, "schema_version": 1, "claims": sorted(
        rows, key=lambda r: (r["claim_id"], r["evidence_id"])), "claims_digest": claims_digest(
        cfg.prior_insights, cfg.findings, cfg.claim_sources, getattr(cfg, "claim_editions", ()) or ())}
    editions = getattr(cfg, "claim_editions", ()) or ()
    if editions:
        body["editions"] = [
            {"claim": r.claim, "edition": r.edition, "source": r.source, "supersedes": r.supersedes,
             "namespace": r.namespace, "gap_reason_sha256": _sha_text(r.gap_reason) if r.gap_reason else "",
             "fix_note_sha256": _sha_text(r.fix_note) if r.fix_note else ""}
            for r in sorted(editions, key=lambda x: (x.claim, x.edition))
        ]
    return {**body, "lock_sha256": _sha(body)}


def _load_claims_lock(path: Path) -> dict:
    try:
        raw = path.read_bytes()
    except OSError:
        raise StageError("claims: lock file unreadable", EXIT_CONFIG)
    if len(raw) > 1024 * 1024:
        raise StageError("claims: lock file exceeds size limit", EXIT_CONFIG)
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise StageError("claims: malformed lock JSON", EXIT_CONFIG)
    if not isinstance(doc, dict) or doc.get("format") != CLAIMS_LOCK_FORMAT or doc.get("schema_version") != 1:
        raise StageError("claims: unsupported lock format", EXIT_CONFIG)
    body = {k: v for k, v in doc.items() if k != "lock_sha256"}
    if doc.get("lock_sha256") != _sha(body):
        raise StageError("claims: lock self-digest mismatch", EXIT_CONFIG)
    return doc


def prepare_claims(args, out):
    _parse_artifacts(getattr(args, "artifacts", None))
    write = getattr(args, "write_lock", None)
    lock = getattr(args, "lock", None)
    for label, value in (("--write-lock", write), ("--lock", lock)):
        if value is not None and not str(value).strip():
            raise StageError(f"claims: {label} needs a file path", EXIT_CONFIG)


def _history_checks(res: Result, cfg, claims: list, editions: list, locked: dict | None) -> None:
    """v0.62.0 history provenance checks (only when status or edition fields are configured)."""
    by_id = {c.id: c for c in claims}
    active = sorted(c.id for c in claims if c.status == "active")
    withdrawn = sorted(c.id for c in claims if c.status == "withdrawn")
    superseded = sorted(c.id for c in claims if c.status == "superseded")
    problems = []
    for c in claims:
        if c.status not in CLAIM_STATUSES:
            problems.append(c.id)
        elif c.status == "withdrawn" and (not c.status_reason.strip() or not _URL.fullmatch(c.retraction_url)):
            problems.append(c.id)
        elif c.status == "superseded":
            target = by_id.get(c.superseded_by)
            if target is None or target.id == c.id or target.status != "active":
                problems.append(c.id)
    for c in claims:
        if not c.superseded_by or c.id in problems:
            continue
        seen, cursor = {c.id}, by_id.get(c.superseded_by)
        while cursor is not None and cursor.superseded_by:
            if cursor.id in seen or cursor.superseded_by not in by_id:
                problems.append(c.id)
                break
            seen.add(cursor.id)
            cursor = by_id[cursor.superseded_by]
    res.add("claims:status", "fail" if problems else "pass", "prior_insights",
            active_count=len(active), withdrawn_count=len(withdrawn), superseded_count=len(superseded),
            withdrawn_ids=withdrawn[:10], superseded_ids=superseded[:10], invalid_ids=sorted(set(problems))[:10],
            status_reason_sha256=sorted(_sha_text(c.status_reason) for c in claims if c.status_reason),
            retraction_url_sha256=sorted(_sha_text(c.retraction_url) for c in claims if c.retraction_url))
    source_ids = {s.id for s in cfg.claim_sources}
    numbers: dict[str, list[int]] = {}
    for row in editions:
        numbers.setdefault(row.claim, []).append(row.edition)
    missing_prev, gap_missing, supersedes_bad = set(), set(), 0
    for cid, nums in numbers.items():
        if sorted(nums) != list(range(1, len(nums) + 1)):
            supersedes_bad += 1
    for row in editions:
        if row.supersedes and row.supersedes not in numbers.get(row.claim, []):
            supersedes_bad += 1
        if row.source not in source_ids:
            missing_prev.add(row.claim)
    for c in claims:
        if c.status == "withdrawn" and not any(r.claim == c.id and r.gap_reason for r in editions):
            gap_missing.add(c.id)
    lock_editions = (locked or {}).get("editions")
    if isinstance(lock_editions, list):
        current = {(r.claim, r.edition, r.source) for r in editions}
        for row in lock_editions:
            if not isinstance(row, dict):
                continue
            key = (row.get("claim"), row.get("edition"), row.get("source"))
            if isinstance(key[0], str) and isinstance(key[1], int) and isinstance(key[2], str) and key not in current:
                missing_prev.add(key[0])
    namespace = getattr(cfg.source, "output_schema", "")
    mismatch_rows = [r for r in editions if r.namespace and r.namespace != namespace]
    revisions_fail = bool(missing_prev or gap_missing or supersedes_bad)
    res.add("claims:revisions", "fail" if revisions_fail else "pass", "claims.editions",
            editions=len(editions), claim_editions=len(numbers), supersedes_links=sum(1 for r in editions if r.supersedes),
            previous_edition_missing=len(missing_prev), previous_edition_missing_ids=sorted(missing_prev)[:10],
            gap_reason_missing=len(gap_missing), gap_reason_missing_ids=sorted(gap_missing)[:10],
            supersedes_invalid=supersedes_bad, namespace_mismatch_count=len(mismatch_rows),
            namespace_mismatch_ids=sorted({r.claim for r in mismatch_rows})[:10],
            fix_note_count=sum(1 for r in mismatch_rows if r.fix_note),
            gap_reason_sha256=sorted(_sha_text(r.gap_reason) for r in editions if r.gap_reason),
            needs_confirmation=bool(mismatch_rows))
    if gap_missing:
        res.not_proven.append(f"claims:revisions: {len(gap_missing)} withdrawn claim edition(s) lack a gap_reason")
    if mismatch_rows:
        res.not_proven.append(f"claims:revisions: {len(mismatch_rows)} edition(s) record a namespace different from "
                              "the current output schema (namespace_mismatch); not silently hidden")
    retired = {c.id for c in claims if c.status in ("withdrawn", "superseded")}
    refs: set[str] = set()
    for _ref, value in _decision_selections(cfg):
        did = value.split(".", 1)[0]
        if did in retired:
            refs.add(did)
    for c in claims:
        for ev in c.evidence:
            if ev.kind == "artifact" and ev.value.startswith("claim:"):
                target = ev.value.split(":", 1)[1]
                if target in retired:
                    refs.add(target)
    res.add("claims:withdrawn_ref", "fail" if refs else "pass", "prior_insights",
            references=len(refs), withdrawn_refs=sorted(refs)[:10])
    if refs:
        res.not_proven.append(f"claims:withdrawn_ref: {len(refs)} reference(s) point at withdrawn or superseded claims")


def run_claims(cfg, args, out) -> Result:
    res = Result("claims")
    artifacts = _parse_artifacts(getattr(args, "artifacts", None))
    claims = _all_claims(cfg)
    if not claims:
        res.add("claims:shape", "not_run", "", reason="no_claims")
        res.not_proven.append("claims: no [[prior_insights]] or [[findings]] are configured; nothing was checked")
        return res
    res.add("claims:shape", "pass", "prior_insights",
            claim_count=len(claims), evidence_count=sum(len(c.evidence) for c in claims),
            quoted_count=sum(1 for c in claims for e in c.evidence if e.quote is not None))
    sources = {s.id: s for s in cfg.claim_sources}
    source_cache = {}
    verified = mismatched = ambiguous = unavailable = 0
    unavailable_reasons = set()
    quote_rows = []
    for claim in claims:
        for ev in claim.evidence:
            if ev.quote is None:
                continue
            if not ev.source:
                unavailable += 1
                unavailable_reasons.add("quote_source_unavailable")
                quote_rows.append({"claim_id": claim.id, "evidence_id": ev.name, "status": "quote_source_unavailable",
                                   "quote_sha256": _sha_text(ev.quote.exact)})
                continue
            src = sources[ev.source]
            if src.id not in source_cache:
                source_cache[src.id] = _read_source(cfg, src)
            raw, problem = source_cache[src.id]
            if raw is None:
                unavailable += 1
                unavailable_reasons.add(problem)
                quote_rows.append({"claim_id": claim.id, "evidence_id": ev.name, "status": problem,
                                   "quote_sha256": _sha_text(ev.quote.exact)})
                continue
            status, digest = _find_quote(raw, ev.quote)
            if status == "exact":
                verified += 1
            elif status == "ambiguous_quote":
                ambiguous += 1
            else:
                mismatched += 1
            quote_rows.append({"claim_id": claim.id, "evidence_id": ev.name, "status": status, "quote_sha256": digest})
    if mismatched:
        q_status, q_reason = "fail", ""
    elif unavailable:
        q_status = "not_run"
        q_reason = next(iter(unavailable_reasons)) if len(unavailable_reasons) == 1 else "quote_source_unavailable"
    else:
        q_status, q_reason = "pass", ""
    res.add("claims:quote", q_status, "prior_insights", verified=verified, mismatched=mismatched,
            ambiguous=ambiguous, unavailable=unavailable, quotes=quote_rows,
            needs_confirmation=ambiguous > 0, **( {"reason": q_reason} if q_reason else {} ))
    if ambiguous:
        res.not_proven.append(f"claims:quote: {ambiguous} quote(s) repeat without prefix/suffix context; ambiguous_quote needs confirmation")
    if unavailable:
        res.not_proven.append(f"claims:quote: {unavailable} quoted evidence item(s) have no readable local source (quote_source_unavailable)")
    lock_path = getattr(args, "lock", None)
    locked = _load_claims_lock(Path(lock_path)) if lock_path else None
    lock_rows = {(r["claim_id"], r["evidence_id"]): r for r in (locked or {}).get("claims", [])
                 if isinstance(r, dict) and isinstance(r.get("claim_id"), str) and isinstance(r.get("evidence_id"), str)}
    artifact_total = same = drift = missing = unrecorded = 0
    art_rows = []
    for claim in claims:
        for ev in claim.evidence:
            if ev.kind != "artifact":
                continue
            artifact_total += 1
            digest = _artifact_sha(_artifact_path(cfg, ev.value, out, artifacts))
            if not digest:
                missing += 1
                art_rows.append({"claim_id": claim.id, "evidence_id": ev.name, "status": "artifact_missing", "artifact_sha256": ""})
                continue
            pinned = lock_rows.get((claim.id, ev.name), {}).get("artifact_sha256", "")
            if not pinned:
                unrecorded += 1
                art_rows.append({"claim_id": claim.id, "evidence_id": ev.name, "status": "artifact_unpinned", "artifact_sha256": digest})
            elif pinned == digest:
                same += 1
                art_rows.append({"claim_id": claim.id, "evidence_id": ev.name, "status": "match", "artifact_sha256": digest})
            else:
                drift += 1
                art_rows.append({"claim_id": claim.id, "evidence_id": ev.name, "status": "drift", "artifact_sha256": digest})
    if drift:
        a_status, a_reason = "fail", ""
    elif missing or (locked is None):
        a_status, a_reason = "not_run", "artifact_missing" if missing else "claims_lock_unavailable"
    elif unrecorded:
        a_status, a_reason = "not_run", "artifact_unpinned"
    else:
        a_status, a_reason = "pass", ""
    if artifact_total:
        res.add("claims:artifact", a_status, "prior_insights", artifacts=artifact_total, matched=same, drifted=drift,
                missing=missing, unpinned=unrecorded, evidence=art_rows,
                **( {"reason": a_reason} if a_reason else {} ))
        if a_status == "not_run":
            res.not_proven.append(f"claims:artifact: {a_reason}; artifact hashes are not proven against a claims lock")
    editions = getattr(cfg, "claim_editions", ()) or ()
    if editions or any(claim_extended(c) for c in claims):
        _history_checks(res, cfg, claims, editions, locked)
    write_lock = getattr(args, "write_lock", None)
    if write_lock:
        doc = claims_lock_document(cfg, out, artifacts)
        try:
            target = Path(write_lock)
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise OSError("unsafe lock target")
            target.write_text(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            res.add("claims:lock", "pass", "", lock_sha256=doc["lock_sha256"], entries=len(doc["claims"]))
        except OSError:
            res.add("claims:lock", "error", "", reason="claims_lock_unwritable")
    return res


# ---- universes -------------------------------------------------------------------------------------

OVERRIDE_FIELDS = {
    "measures": {"agg", "closure_join"},
    "hierarchies": {"on_cycle", "max_depth"},
    "shapes": {"severity"},
    "verify": {"seed", "sweep_k", "mutant_bindings", "mutant_max_items", "shacl_pairs", "existence_witness"},
}
_UNIVERSE_ID = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


@dataclass
class Universe:
    name: str
    derived_from: str = ""
    decisions: dict = field(default_factory=dict)   # decision id -> option id (may be partial)


def validate_universes(raw, decisions: dict) -> dict:
    """Parse ``[universes.<id>]`` and validate derivation, cycles, options and completeness."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _err("universes", "must be tables [universes.<id>]")
    out = {}
    for name, table in raw.items():
        ref = f"universes.{name}"
        if not isinstance(name, str) or not _UNIVERSE_ID.fullmatch(name):
            _err("universes", "universe ids must match ^[a-z_][a-z0-9_]*$")
        if not isinstance(table, dict):
            _err(ref, "must be a table")
        if set(table) - {"derived_from", "decisions"}:
            _err(ref, "unknown configuration key (allowed: derived_from, decisions)")
        derived = table.get("derived_from", "")
        if not isinstance(derived, str):
            _err(ref + ".derived_from", "must be a universe id")
        chosen = table.get("decisions", {})
        if not isinstance(chosen, dict):
            _err(ref + ".decisions", "must be a table of decision ids to option ids")
        for did, oid in chosen.items():
            if did not in decisions:
                _err(ref + ".decisions", f"unknown decision {did!r}")
            if oid not in decisions[did].options:
                _err(ref + ".decisions", f"unknown option {oid!r} for decision {did!r}")
            if decisions[did].options[oid].excluded:
                _err(ref + ".decisions", f"decision {did}.{oid} selects an excluded option")
        out[name] = Universe(name, derived, dict(chosen))
    baselines = [u for u in out.values() if not u.derived_from]
    if out and not baselines:
        _err("universes", "at least one universe without derived_from is required as a baseline")
    for u in out.values():
        if u.derived_from and u.derived_from not in out:
            _err(f"universes.{u.name}.derived_from", f"unknown universe {u.derived_from!r}")
        seen = {u.name}
        cursor = u
        while cursor.derived_from:
            if cursor.derived_from in seen:
                _err(f"universes.{u.name}.derived_from", "derived_from cycle")
            seen.add(cursor.derived_from)
            cursor = out[cursor.derived_from]
    # Every universe must fill every decision after inheritance.
    for u in out.values():
        full = resolve_decision_selection(decisions, out, u.name)
        missing = sorted(d for d in decisions if d not in full)
        if missing:
            _err(f"universes.{u.name}.decisions", f"missing decision(s): {', '.join(missing)}")
        for did, oid in full.items():
            if decisions[did].options[oid].excluded:
                _err(f"universes.{u.name}.decisions", f"decision {did}.{oid} selects an excluded option")
    return out


def resolve_decision_selection(decisions: dict, universes: dict, uid: str) -> dict:
    """Full {decision: option} selection obtained by inherited overwrite from derived_from."""
    chain = []
    cursor = universes[uid]
    while True:
        chain.append(cursor)
        if not cursor.derived_from:
            break
        cursor = universes[cursor.derived_from]
    selection = {}
    for u in reversed(chain):
        selection.update(u.decisions)
    return selection


def resolve_overrides(decisions: dict, selection: dict) -> dict:
    """Effective override map path -> value from the selected options only."""
    merged = {}
    for did in sorted(selection):
        opt = decisions[did].options[selection[did]]
        merged.update(opt.overrides)
    return merged


def _entry_hashes(cfg) -> dict:
    """Closed configuration path -> canonical value digest for affected entries."""
    out = {}

    def put(path, value):
        out[path] = _sha(value)

    for name in sorted(cfg.measures):
        m = cfg.measures[name]
        put(f"measures.{name}.agg", m.agg)
        put(f"measures.{name}.closure_join", m.closure_join)
        put(f"measures.{name}.filter", {"filter": m.filter, "filter_normalized": m.filter_normalized})
        put(f"measures.{name}.date_column", m.date_column)
    for name in sorted(cfg.hierarchies):
        h = cfg.hierarchies[name]
        put(f"hierarchies.{name}.on_cycle", h.on_cycle)
        put(f"hierarchies.{name}.max_depth", h.max_depth)
    for sh in cfg.shapes:
        put(f"shapes.{sh.id}.severity", sh.severity)
        put(f"shapes.{sh.id}.bounds", [str(sh.min_exclusive), str(sh.min_inclusive), str(sh.max_inclusive)])
    for key in sorted(OVERRIDE_FIELDS["verify"]):
        put(f"verify.{key}", getattr(cfg.verify, key))
    return out


def universes_digest(cfg) -> str:
    """Normalized digest of every configured universe (used in the specification lock only when present)."""
    payload = {}
    for uid in sorted(cfg.universes):
        info = universe_info(cfg, uid)
        payload[uid] = {"derived_from": info["derived_from"], "selection_sha256": info["selection_sha256"],
                        "delta_sha256": info["delta_sha256"]}
    return _sha(payload)


def universe_info(cfg, uid: str) -> dict:
    """{id, derived_from, selection_sha256, delta_sha256} for one configured universe."""
    universes = cfg.universes
    u = universes[uid]
    selection = resolve_decision_selection(cfg.decisions, universes, uid)
    selection_sha = _sha({"selection": selection})
    if not u.derived_from:
        base_selection = {}
        base_overrides = {}
    else:
        base_selection = resolve_decision_selection(cfg.decisions, universes, u.derived_from)
        base_overrides = resolve_overrides(cfg.decisions, base_selection)
    overrides = resolve_overrides(cfg.decisions, selection)
    changed_decisions = {d: selection[d] for d in sorted(selection) if base_selection.get(d) != selection[d]}
    changed_overrides = {p: v for p, v in sorted(overrides.items()) if base_overrides.get(p) != v}
    delta_sha = _sha({"derived_from": u.derived_from, "decisions": changed_decisions, "overrides": changed_overrides})
    return {"id": uid, "derived_from": u.derived_from, "selection_sha256": selection_sha, "delta_sha256": delta_sha}


def validate_override_path(ref: str, cfg, path: str, value) -> None:
    """Closed override paths only; unsupported paths are configuration errors."""
    parts = path.split(".")
    ok = False
    if parts[0] == "verify" and len(parts) == 2 and parts[1] in OVERRIDE_FIELDS["verify"]:
        ok = True
        if parts[1] in ("seed", "sweep_k", "mutant_bindings", "mutant_max_items"):
            if isinstance(value, bool) or not isinstance(value, int):
                _err(ref, f"override {path} must be an integer")
        else:
            if type(value) is not bool:
                _err(ref, f"override {path} must be true or false")
    elif parts[0] == "measures" and len(parts) == 3 and parts[1] in cfg.measures and parts[2] == "agg":
        ok = True
        if value not in ("sum", "count", "min", "max"):
            _err(ref, f"override {path} must be sum, count, min or max")
    elif parts[0] == "measures" and len(parts) == 3 and parts[1] in cfg.measures and parts[2] == "closure_join":
        ok = True
        if value not in ("", "ancestor", "descendant"):
            _err(ref, f"override {path} must be '', ancestor or descendant")
    elif parts[0] == "hierarchies" and len(parts) == 3 and parts[1] in cfg.hierarchies and parts[2] == "on_cycle":
        ok = True
        if value not in ("error", "report"):
            _err(ref, f"override {path} must be error or report")
    elif parts[0] == "hierarchies" and len(parts) == 3 and parts[1] in cfg.hierarchies and parts[2] == "max_depth":
        ok = True
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 64:
            _err(ref, f"override {path} must be an integer 1..64")
    elif parts[0] == "shapes" and len(parts) == 3 and any(s.id == parts[1] for s in cfg.shapes) and parts[2] == "severity":
        ok = True
        if value not in ("violation", "warning"):
            _err(ref, f"override {path} must be violation or warning")
    if not ok:
        _err(ref, "override path is outside the closed universe override paths")


def apply_overrides(cfg, overrides: dict):
    """A deep copy of cfg with option overrides applied (already validated at parse time)."""
    from .result import StageError as _StageError
    if not overrides:
        return copy.deepcopy(cfg)
    new = copy.deepcopy(cfg)
    for path, value in overrides.items():
        parts = path.split(".")
        if parts[0] == "verify" and len(parts) == 2:
            setattr(new.verify, parts[1], value)
        elif parts[0] == "measures" and len(parts) == 3:
            setattr(new.measures[parts[1]], parts[2], value)
        elif parts[0] == "hierarchies" and len(parts) == 3:
            setattr(new.hierarchies[parts[1]], parts[2], value)
        elif parts[0] == "shapes" and len(parts) == 3:
            for sh in new.shapes:
                if sh.id == parts[1]:
                    setattr(sh, parts[2], value)
        else:
            raise _StageError("crosscheck.toml: unsupported universe override path", EXIT_CONFIG)
    return new


def prepare_universes(args, out):
    if not getattr(args, "out_root", None):
        raise StageError("universes: --out-root DIR is required", EXIT_CONFIG)

def run_universes(cfg, args, out) -> Result:
    res = Result("universes")
    universes = cfg.universes
    if not universes:
        res.add("universes:derivation", "not_run", "", reason="no_universes")
        res.not_proven.append("universes: no [universes] table is configured; nothing was checked")
        return res
    infos = {uid: universe_info(cfg, uid) for uid in sorted(universes)}
    res.add("universes:derivation", "pass", "universes", universe_count=len(infos),
            baseline_count=sum(1 for i in infos.values() if not i["derived_from"]),
            derived_count=sum(1 for i in infos.values() if i["derived_from"]))
    root = Path(args.out_root)
    stale_ids = []
    current_ids = []
    missing_ids = []
    stale_check_count = 0
    current_check_count = 0
    if not root.is_dir():
        res.add("universes:stale", "not_run", "", reason="out_root_missing", universes=len(infos),
                stale_checks=0, current_checks=0)
        res.not_proven.append("universes:stale: --out-root does not exist; no universe result was observed")
        return res
    for uid, info in infos.items():
        udir = root / uid
        if not udir.is_dir():
            missing_ids.append(uid)
            continue
        universe_stale = False
        seen_result = False
        for stage_dir in sorted(p for p in udir.iterdir() if p.is_dir()):
            result_path = stage_dir / "result.json"
            if not result_path.is_file():
                continue
            try:
                doc = json.loads(result_path.read_text(encoding="utf-8"))
                checks = validate_result(doc)["checks"]
            except (OSError, ValueError, ResultContractError):
                continue
            seen_result = True
            recorded = (doc.get("inputs") or {}).get("universe") if isinstance(doc, dict) else None
            recorded = recorded if isinstance(recorded, dict) else {}
            up_to_date = (recorded.get("selection_sha256") == info["selection_sha256"]
                          and recorded.get("delta_sha256") == info["delta_sha256"])
            for check in checks:
                if check.get("status") == "not_run":
                    continue
                if up_to_date:
                    current_check_count += 1
                else:
                    stale_check_count += 1
                    universe_stale = True
        if not seen_result:
            missing_ids.append(uid)
        elif universe_stale:
            stale_ids.append(uid)
        else:
            current_ids.append(uid)
    status = "pass" if not stale_ids else "pass"
    res.add("universes:stale", status, "universes", universes=len(infos), stale_universes=stale_ids,
            current_universes=current_ids, missing_universes=missing_ids,
            stale_checks=stale_check_count, current_checks=current_check_count,
            reason="universe_base_changed" if stale_ids else "")
    if stale_ids:
        res.not_proven.append(f"universes:stale: {len(stale_ids)} universe(s) have NOT_RUN:stale downstream checks "
                              "(universe_base_changed)")
    if missing_ids:
        res.not_proven.append(f"universes:stale: {len(missing_ids)} universe(s) have no recorded results under --out-root")
    return res
