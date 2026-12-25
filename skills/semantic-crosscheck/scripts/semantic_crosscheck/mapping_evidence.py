"""Standalone, offline alignment observation and coverage diagnostic.

The manifest declares expected source/version/relation slots before reporting
observations. Scoped identifiers are compared literally; alias matches never
create identity, provenance groups are caller-declared, and a resolved hit can
contain several mapped targets. This is a descriptive contract, not a resolver,
ontology reasoner, conformance check, or independent guarantee of correctness.
Only bounded counts, closed-enum labels and stable input-order-independent
ordinals are emitted.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
import json
import os
from pathlib import Path
import stat

from .result import (EXIT_CONFIG, Result, StageError, _is_darwin_system_root_alias,
                     _is_reparse_or_symlink)

SCHEMA = 1
STAGE = "mapping_evidence"
SKOS = "http://www.w3.org/2004/02/skos/core#"
OWL = "http://www.w3.org/2002/07/owl#"
RELATIONS = (frozenset(SKOS + suffix for suffix in
                       ("exactMatch", "closeMatch", "broadMatch", "narrowMatch", "relatedMatch"))
             | frozenset(OWL + suffix for suffix in ("sameAs", "equivalentClass", "equivalentProperty")))
STATES = ("hit", "no_hit", "ambiguous", "not_run", "engine_failure", "missing")
EVALUATED = frozenset(("hit", "no_hit"))
MAX_SPEC_BYTES = 4 * 1024 * 1024
MAX_CASES = 512
MAX_EXPECTED = 4096
MAX_SLOTS = 32
MAX_CANDIDATES = 64
MAX_TEXT = 512
_SLOT = {"source", "version", "relation"}
_ENTITY = {"namespace", "version", "id"}


class MappingEvidenceError(ValueError):
    """Invalid bounded mapping observation manifest; never embeds input values."""


def _require(condition):
    if not condition:
        raise MappingEvidenceError("invalid mapping evidence manifest")


def _object(value, required, optional=frozenset()):
    _require(isinstance(value, dict) and required <= value.keys()
             and value.keys() <= required | optional)
    return value


def _text(value):
    _require(isinstance(value, str) and 0 < len(value) <= MAX_TEXT
             and value == value.strip()
             and not any(ord(ch) < 32 or 127 <= ord(ch) <= 159
                         or 0xD800 <= ord(ch) <= 0xDFFF for ch in value))
    return value


def _array(value, maximum, minimum=0):
    _require(isinstance(value, list) and minimum <= len(value) <= maximum)
    return value


def _relation(value):
    _require(isinstance(value, str) and value in RELATIONS)
    return value


def _entity(value):
    _object(value, _ENTITY)
    return tuple(_text(value[k]) for k in ("namespace", "version", "id"))


def _slot(value):
    return (_text(value["source"]), _text(value["version"]), _relation(value["relation"]))


def _reference(value):
    _object(value, {"relation", "status", "targets"})
    relation = _relation(value["relation"])
    status = value["status"]
    _require(isinstance(status, str) and status in EVALUATED)
    targets = [_entity(target) for target in _array(value["targets"], MAX_CANDIDATES)]
    _require(len(targets) == len(set(targets)))
    _require(bool(targets) == (status == "hit"))
    return relation, (status, frozenset(targets))


def _candidate(value):
    _object(value, _ENTITY | {"match"}, {"alias"})
    entity = tuple(_text(value[k]) for k in ("namespace", "version", "id"))
    match = value["match"]
    _require(isinstance(match, str) and match in ("identifier", "alias", "other"))
    _require(("alias" in value) == (match == "alias"))
    return entity, match, _text(value["alias"]) if match == "alias" else None


def _observation(value):
    _object(value, _SLOT | {"status", "provenance", "candidates"})
    slot = _slot(value)
    status = value["status"]
    _require(isinstance(status, str) and status in STATES[:-1])
    provenance = value["provenance"]
    if status in ("not_run", "engine_failure"):
        _require(provenance is None)
    else:
        _object(provenance, {"source", "version"})
        provenance = (_text(provenance["source"]), _text(provenance["version"]))
    # Repeated identical evidence must not increase counts. Distinct evidence
    # for the same scoped candidate is retained, but not a second target.
    evidence = frozenset(_candidate(c) for c in _array(value["candidates"], MAX_CANDIDATES))
    targets = frozenset(c[0] for c in evidence)
    if status == "hit":
        _require(bool(targets))
    elif status == "ambiguous":
        _require(len(targets) >= 2)
    else:
        _require(not targets)
    return slot, {"status": status, "provenance": provenance, "targets": targets,
                  "evidence": evidence}


def _unique_pairs(items):
    result = {}
    for key, value in items:
        _require(key not in result)
        result[key] = value
    return result


def validate_manifest(document):
    """Strict parsed JSON shape; no normalization of scoped identifiers."""
    _object(document, {"schema", "cases"})
    _require(type(document["schema"]) is int and document["schema"] == SCHEMA)
    cases = {}
    total = 0
    for value in _array(document["cases"], MAX_CASES, 1):
        _object(value, {"id", "subject", "expected", "observations"}, {"references"})
        case_id = _text(value["id"])
        _require(case_id not in cases)
        subject = _entity(value["subject"])
        expected = []
        for slot in _array(value["expected"], MAX_SLOTS, 1):
            expected.append(_slot(_object(slot, _SLOT)))
        _require(len(expected) == len(set(expected)))
        total += len(expected)
        _require(total <= MAX_EXPECTED)
        references = _unique_pairs(_reference(ref) for ref in
                                   _array(value.get("references", []), len(RELATIONS)))
        _require(references.keys() <= {slot[2] for slot in expected})
        observations = _unique_pairs(_observation(obs) for obs in
                                     _array(value["observations"], MAX_SLOTS))
        _require(observations.keys() <= set(expected))
        cases[case_id] = (subject, sorted(expected), references, observations)
    return cases


def _fraction(numerator, denominator):
    return numerator / denominator if denominator else None


def _coverage(rows):
    counts = Counter(obs["status"] if obs else "missing" for obs, _ in rows)
    evaluated = sum(counts[s] for s in EVALUATED)
    comparable = matches = 0
    evidence_counts = Counter()
    for obs, reference in rows:
        if not obs:
            continue
        evidence_counts.update(record[1] for record in obs["evidence"])
        evidence_counts["unique_candidates"] += len(obs["targets"])
        if obs["status"] in EVALUATED and reference is not None:
            comparable += 1
            matches += (obs["status"], obs["targets"]) == reference
    return {
        "expected": len(rows), "attempted": evaluated + counts["ambiguous"] + counts["engine_failure"],
        "evaluated": evaluated, "unresolved": len(rows) - evaluated,
        "evaluation_coverage": _fraction(evaluated, len(rows)),
        "counts": {state: counts[state] for state in STATES},
        "candidate_evidence": {key: evidence_counts[key] for key in
                               ("identifier", "alias", "other", "unique_candidates")},
        "reference_comparable": comparable, "reference_matches": matches,
        "reference_mismatches": comparable - matches,
        "reference_agreement": _fraction(matches, comparable),
    }


def _pairs(observations):
    counters = {name: Counter() for name in ("shared_source", "distinct_declared_source")}
    for left, right in combinations(observations, 2):
        a, b = left["provenance"], right["provenance"]
        bucket = counters["shared_source" if a[0] == b[0] else "distinct_declared_source"]
        equal = (left["status"], left["targets"]) == (right["status"], right["targets"])
        bucket["comparable"] += 1
        bucket["agreements" if equal else "disagreements"] += 1
        bucket["same_snapshot"] += a == b
        bucket["both_no_hit_agreements"] += equal and left["status"] == "no_hit"
    return {
        name: {**{key: count[key] for key in ("comparable", "agreements", "disagreements",
                                             "same_snapshot", "both_no_hit_agreements")},
               "observed_agreement": _fraction(count["agreements"], count["comparable"])}
        for name, count in counters.items()
    }


def summarize(document):
    """Deterministic count-only coverage and observed agreement.

    Group ordinals index lexicographically sorted, distinct declared slots.
    Case ordinals index sorted caller case ids. Neither is a hashed identifier or
    a substitute for the source manifest. The input strings remain in memory.
    """
    cases = validate_manifest(document)
    grouped = defaultdict(list)
    relations = []
    directed = defaultdict(set)
    for case_index, (_, (subject, expected, references, observations)) in enumerate(sorted(cases.items()), 1):
        by_relation = defaultdict(list)
        for slot in expected:
            observation = observations.get(slot)
            grouped[slot].append((observation, references.get(slot[2])))
            by_relation[slot[2]].append(observation)
            if observation and observation["status"] == "hit":
                for target in observation["targets"]:
                    directed[(subject, target)].add(slot[2])
        for relation, entries in sorted(by_relation.items()):
            measured = [entry for entry in entries if entry and entry["status"] in EVALUATED]
            relations.append({
                "case_index": case_index, "relation": relation,
                "expected": len(entries), "evaluated": len(measured),
                "unresolved": len(entries) - len(measured),
                "ambiguous": sum(entry is not None and entry["status"] == "ambiguous"
                                 for entry in entries),
                "pairwise": _pairs(measured),
            })
    versions = defaultdict(set)
    for source, version, _ in grouped:
        versions[source].add(version)
    source_indexes = {source: index for index, source in enumerate(sorted(versions), 1)}
    version_indexes = {source: {version: index for index, version in enumerate(sorted(items), 1)}
                       for source, items in versions.items()}
    groups = []
    all_rows = []
    for index, (slot, rows) in enumerate(sorted(grouped.items()), 1):
        all_rows.extend(rows)
        source, version, relation = slot
        groups.append({"group_index": index, "source_index": source_indexes[source],
                       "version_index": version_indexes[source][version],
                       "relation": relation, **_coverage(rows)})
    # SKOS S46: exactMatch is disjoint with broadMatch and relatedMatch;
    # narrowMatch is the inverse of broadMatch while exactMatch is symmetric.
    # Only explicit, identical directed scoped endpoint pairs are compared.
    # No inferred inverse, transitive edge or arbitrary relation is manufactured.
    disjoint = {SKOS + suffix for suffix in ("broadMatch", "narrowMatch", "relatedMatch")}
    conflicts = sum(SKOS + "exactMatch" in predicates and bool(predicates & disjoint)
                    for predicates in directed.values())
    return {"schema": SCHEMA, "cases": len(cases), "groups": groups,
            "case_relations": relations, "totals": _coverage(all_rows),
            "skos_directional_conflicts": conflicts}


def _no_duplicate_keys(pairs):
    return _unique_pairs(pairs)


def _reject_constant(_value):
    raise MappingEvidenceError("invalid JSON constant")


def _inspect(path, *, directory=False, missing=False):
    """Reject links and nonregular targets before reading or output cleanup."""
    path = Path(path).absolute()
    if ".." in path.parts:
        raise ValueError("unsafe parent path")
    for item in (*reversed(path.parents), path):
        try:
            meta = item.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise
        is_dir = item != path or directory
        if _is_reparse_or_symlink(meta):
            if not is_dir or not _is_darwin_system_root_alias(item):
                raise ValueError("linked path")
        elif is_dir:
            if not stat.S_ISDIR(meta.st_mode):
                raise ValueError("directory required")
        elif not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError("unlinked regular file required")


def _read(path):
    # Nonblocking regular-file check avoids hanging on a FIFO and bounds input.
    _inspect(path)
    fd = os.open(os.fspath(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise OSError("manifest is not an unlinked regular file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(MAX_SPEC_BYTES + 1)
    finally:
        os.close(fd)
    _require(0 < len(raw) <= MAX_SPEC_BYTES)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys,
                      parse_constant=_reject_constant)


def prepare_run(args, out):
    """Read-only protection before cleanup, directory creation and result writes.
    Observed guards are not locks against hostile concurrent filesystem changes.
    """
    spec = getattr(args, "spec", None)
    if not spec:
        raise StageError("mapping-evidence requires --spec FILE", EXIT_CONFIG)
    try:
        inputs = [spec, getattr(args, "config", None), *getattr(args, "_mapping_evidence_inputs", ())]
        targets = []
        if out is not None:
            directory = Path(out) / STAGE
            _inspect(Path(out), directory=True, missing=True)
            _inspect(directory, directory=True, missing=True)
            targets = [Path(out), directory, Path(out) / ".gitignore",
                       directory / "result.json", directory / "result.json.part"]
            for target in targets[2:]:
                _inspect(target, missing=True)
        for value in inputs:
            if value is None:
                continue
            source = Path(value)
            _inspect(source, missing=True)
            for target in targets:
                if source.resolve() == target.resolve() or (source.exists() and target.exists()
                                                             and source.samefile(target)):
                    raise ValueError("output alias")
    except (OSError, ValueError, TypeError, RuntimeError):
        raise StageError("mapping-evidence: invalid or protected inputs", EXIT_CONFIG) from None


def run(cfg, args, out):
    """Return a Result without editing the source, querying a service or changing core grades."""
    res = Result(STAGE)
    res._suppress_paths = True
    prepare_run(args, out)
    try:
        report = summarize(_read(Path(args.spec)))
    except OSError:
        raise StageError("mapping-evidence input unavailable", EXIT_CONFIG) from None
    except (ValueError, OverflowError, RecursionError):
        res.add("mapping_evidence:schema", "fail", reason="invalid_manifest")
        return res
    res.add("mapping_evidence:schema", "pass", **report["totals"], cases=report["cases"])
    for group in report["groups"]:
        status = ("fail" if group["reference_mismatches"] else
                  "not_run" if group["unresolved"] else "pass")
        res.add(f'mapping_evidence:coverage:{group["group_index"]:04d}', status, **group)
    for index, item in enumerate(report["case_relations"], 1):
        distinct = item["pairwise"]["distinct_declared_source"]
        shared = item["pairwise"]["shared_source"]
        status = ("fail" if distinct["disagreements"] or shared["disagreements"] else
                  "not_run" if item["unresolved"] or not distinct["comparable"] else "pass")
        res.add(f"mapping_evidence:agreement:{index:04d}", status, **item)
    conflicts = report["skos_directional_conflicts"]
    res.add("mapping_evidence:skos_direction", "fail" if conflicts else "pass",
            same_directed_scoped_endpoint_conflicts=conflicts)
    res.not_proven.extend([
        "observed agreement compares declared scoped target sets, not identity or mapping correctness",
        "a distinct declared source is not proof of independent provenance; a no-hit is not proof of absence",
        "coverage uses explicitly expected slots only and makes no dataset-level accuracy claim",
    ])
    return res
