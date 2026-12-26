"""SSSOM mapping export and audit: alignment provenance as a TSV contract.

SSSOM (https://mapping-commons.github.io/sssom/; the repository LICENSE
text is BSD-3-Clause while the sssom-schema package metadata declares MIT --
both are recorded, neither is bundled; pinned reference sssom-schema 1.1.0a6,
a pre-release) records an ontology alignment as rows that
name not only subject, predicate and object but also *why* the mapping is
believed: ``mapping_justification`` (a semapv term such as
``semapv:LexicalMatching`` or ``semapv:ManualMappingCuration``), the author,
the date, and the source versions on both sides. That provenance is what this
stage audits, with the standard library only:

- a strong identity predicate (skos exactMatch, owl equivalentClass,
  equivalentProperty or sameAs) justified only by lexical
  matching is an overclaim: shared labels do not prove identity;
- a row without a justification, an unknown justification term, a duplicate
  (subject, predicate, object) row, or a confidence outside [0, 1] is a
  finding;
- ``--export FILE`` writes the audited rows back as a normalized, sorted TSV
  (the exchange form), never overwriting the input.

An audit pass proves the mapping set carries its provenance consistently. It
does not prove any mapping is correct: a manually curated exactMatch can
still be wrong, and this stage never dereferences the mapped terms.
"""

import csv
import io
import math
import re
import os
import stat
import tempfile
from pathlib import Path

from .mapping_evidence import _inspect
from .result import EXIT_CONFIG, Result, StageError

SCHEMA_PIN = "sssom-schema 1.1.0a6"
REQUIRED_COLUMNS = ("subject_id", "predicate_id", "object_id", "mapping_justification")
OPTIONAL_COLUMNS = ("subject_label", "object_label", "author_id", "mapping_date",
                    "subject_source", "object_source", "confidence", "comment",
                    "subject_source_version", "object_source_version", "predicate_modifier",
                    "record_id", "mapping_provider", "mapping_tool", "mapping_tool_version")
COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS
PREFIXES = {
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "semapv": "https://w3id.org/semapv/vocab/",
    "sssom": "https://w3id.org/sssom/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
}
STRONG_PREDICATES = {PREFIXES["skos"] + "exactMatch"} | {
    PREFIXES["owl"] + name for name in ("equivalentClass", "equivalentProperty", "sameAs")
}
LEXICAL_JUSTIFICATIONS = {"semapv:LexicalMatching",
                          "semapv:LexicalSimilarityThresholdMatching"}
JUSTIFICATIONS = LEXICAL_JUSTIFICATIONS | {
    "semapv:MappingReview", "semapv:ManualMappingCuration", "semapv:LogicalReasoning",
    "semapv:CompositeMatching", "semapv:UnspecifiedMatching",
    "semapv:SemanticSimilarityThresholdMatching", "semapv:MappingChaining",
    "semapv:MappingInversion", "semapv:StructuralMatching",
    "semapv:InstanceBasedMatching", "semapv:BackgroundKnowledgeBasedMatching",
    "semapv:MachineLearningBasedMatching", "semapv:EmbeddingBasedMatching",
    "semapv:TransformerBasedMatching", "semapv:GraphRepresentationLearningBasedMatching",
    "semapv:LLMBasedMatching", "semapv:AgentBasedMatching", "semapv:BoundedPathMatching",
}
MAX_ROWS = 100000
MAX_TEXT = 512
MAX_MAPPINGS_BYTES = 16 * 1024 * 1024


class MappingError(ValueError):
    """A mapping document that does not match the strict SSSOM TSV shape."""


def _text(value, field, *, required=True):
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > MAX_TEXT \
            or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in value):
        raise MappingError(f"{field}: expected a string of at most {MAX_TEXT} characters")
    if required and not value:
        raise MappingError(f"{field}: expected a non-empty value")
    return value


_ID = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
_IRI = re.compile(r"https?://[^/\s?#<>\\]+[^\s<>\\]*")
_METADATA_SCALARS = {"mapping_set_id", "license", "mapping_provider", "comment",
                     "mapping_set_title", "mapping_set_description", "mapping_set_version",
                     "sssom_version"}
_METADATA_LISTS = {"creator_id"}


class MappingRows(list):
    """Parsed rows plus their original supported exchange metadata."""

    def __init__(self, metadata, prefixes):
        super().__init__()
        self.metadata = tuple(metadata)
        self.prefixes = dict(prefixes)


def _scalar(value):
    # Deliberately no implicit YAML typing, aliases, flow collections or block values.
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in (chr(39), chr(34)):
        value = value[1:-1]
        if any(ch in value for ch in (chr(39), chr(34), chr(92))):
            raise MappingError("metadata: unsupported quoted scalar")
    elif not value or value[0] in (chr(39) + chr(34) + "[{&*!>|#-?") or " #" in value or ": " in value:
        raise MappingError("metadata: expected a plain scalar")
    return _text(value, "metadata")


def _metadata(lines):
    prefixes = dict(PREFIXES)
    key = None
    seen = set()
    items = 0
    block_indent = None
    for line in lines:
        match = re.fullmatch(r"# ?([A-Za-z][A-Za-z0-9_]*):(.*)", line)
        if match:
            if key == "curie_map" or key in _METADATA_LISTS:
                if not items:
                    raise MappingError("metadata: expected block items")
            key, value = match.groups()
            if key in seen:
                raise MappingError("metadata: duplicate key")
            seen.add(key)
            items = 0
            block_indent = None
            if key in _METADATA_SCALARS:
                _scalar(value)
            elif key == "curie_map" or key in _METADATA_LISTS:
                if value.strip():
                    raise MappingError("metadata: expected supported block syntax")
            else:
                raise MappingError("metadata: unsupported mapping-set key")
        elif key == "curie_map":
            match = re.fullmatch(r"#( +)([A-Za-z][A-Za-z0-9_.-]*):(.*)", line)
            if not match:
                raise MappingError("metadata: unsupported CURIE map entry")
            indent, prefix, value = match.groups()
            if items and indent != block_indent:
                raise MappingError("metadata: inconsistent CURIE map indentation")
            block_indent = indent
            namespace = _scalar(value)
            if not _IRI.fullmatch(namespace) or prefix in prefixes:
                raise MappingError("metadata: invalid, duplicate or reserved prefix")
            prefixes[prefix] = namespace
            items += 1
        elif key in _METADATA_LISTS:
            match = re.fullmatch(r"#( +)- +(.*)", line)
            if not match:
                raise MappingError("metadata: unsupported list entry")
            indent, value = match.groups()
            if items and indent != block_indent:
                raise MappingError("metadata: inconsistent list indentation")
            block_indent = indent
            _scalar(value)
            items += 1
        else:
            raise MappingError("metadata: unsupported comment or continuation")
    if (key == "curie_map" or key in _METADATA_LISTS) and not items:
        raise MappingError("metadata: expected block items")
    return prefixes


def _resolve(value, prefixes, *, strict=False):
    if _IRI.fullmatch(value):
        return value
    prefix, sep, local = value.partition(":")
    if not sep or not _ID.fullmatch(prefix) or not local or any(
            c.isspace() or c in ("<", ">", chr(92)) for c in local):
        raise MappingError("identifier: expected an HTTP(S) IRI or CURIE")
    if prefix in prefixes:
        return prefixes[prefix] + local
    if strict:
        raise MappingError("identifier: undeclared CURIE prefix")
    return value


def parse_mappings(text):
    """Parse a bounded SSSOM exchange subset; metadata is retained or refused."""
    if text.startswith("\ufeff"):
        raise MappingError("mappings: a byte order mark is not SSSOM TSV")
    # Do not use splitlines(): Unicode text in a field is not a record delimiter.
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if line]
    metadata = []
    for line in lines:
        if not line.startswith("#"):
            break
        metadata.append(line)
    lines = lines[len(metadata):]
    if not lines or any(line.startswith("#") for line in lines):
        raise MappingError("mappings: expected a TSV table after the metadata")
    if len(metadata) > 1024 or any(len(line) > MAX_TEXT * 2 for line in metadata):
        raise MappingError("metadata: exceeds bounded exchange profile")
    prefixes = _metadata(metadata)
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter="\t", quoting=csv.QUOTE_NONE)
    rows = list(reader)
    header = rows[0]
    if len(set(header)) != len(header) or set(header) - set(COLUMNS) \
            or not set(REQUIRED_COLUMNS) <= set(header):
        raise MappingError("header: expected the required SSSOM columns and no unknown columns")
    if len(rows) - 1 > MAX_ROWS:
        raise MappingError(f"mappings: expected at most {MAX_ROWS} rows")
    parsed = MappingRows(metadata, prefixes)
    for cells in rows[1:]:
        if len(cells) != len(header):
            raise MappingError("row: cell count does not match the header")
        raw = dict(zip(header, cells))
        row = {column: _text(raw.get(column, ""), column,
                             required=column in REQUIRED_COLUMNS) for column in COLUMNS}
        for field in REQUIRED_COLUMNS + ("record_id", "subject_source", "object_source"):
            if row[field]:
                _resolve(row[field], prefixes, strict=bool(metadata))
        if row["predicate_modifier"] not in {"", "Not"}:
            raise MappingError("predicate_modifier: expected empty or Not")
        if row["confidence"]:
            try:
                confidence = float(row["confidence"])
            except ValueError:
                raise MappingError("confidence: expected a number in [0, 1]") from None
            if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
                raise MappingError("confidence: expected a number in [0, 1]")
        parsed.append(row)
    return parsed


def audit(rows):
    """Provenance findings over parsed rows; counts and row keys only."""
    seen = set()
    polarities = {}
    prefixes = getattr(rows, "prefixes", PREFIXES)
    unresolved = set()
    assertions = set()
    strict = bool(getattr(rows, "metadata", ()))
    duplicates = 0
    known = {_resolve(item, PREFIXES) for item in JUSTIFICATIONS}
    lexical = {_resolve(item, PREFIXES) for item in LEXICAL_JUSTIFICATIONS}
    overclaims = 0
    unknown_justifications = 0
    strong = 0
    justified = 0
    for row in rows:
        def canonical(field):
            raw = row.get(field, "")
            if not raw:
                return ""
            expanded = _resolve(raw, prefixes, strict=strict)
            if not _IRI.fullmatch(expanded):
                unresolved.add(raw.split(":", 1)[0])
            return expanded

        key = tuple(canonical(field) for field in ("subject_id", "predicate_id", "object_id",
                                                     "subject_source", "object_source"))
        key += tuple(row.get(field, "") for field in ("subject_source_version",
                                                      "object_source_version"))
        negative = row.get("predicate_modifier") == "Not"
        justification = canonical("mapping_justification")
        polarities.setdefault(key, set()).add(negative)
        assertions.add((key, negative))
        record = (key, negative, justification, canonical("record_id")) + tuple(
            row.get(column, "") for column in COLUMNS if column not in REQUIRED_COLUMNS
            and column not in {"subject_source", "object_source", "subject_source_version",
                               "object_source_version", "predicate_modifier", "record_id"})
        if record in seen:
            duplicates += 1
        seen.add(record)
        if justification in known:
            justified += 1
        else:
            unknown_justifications += 1
        if not negative and key[1] in STRONG_PREDICATES:
            strong += 1
            if justification in lexical:
                overclaims += 1
    return {
        "rows": len(rows),
        "strong_predicates": strong,
        "justified": justified,
        "unknown_justifications": unknown_justifications,
        "lexical_overclaims": overclaims,
        "duplicate_rows": duplicates,
        "separate_evidence_rows": len(seen) - len(assertions),
        "opposed_polarity_groups": sum(len(values) > 1 for values in polarities.values()),
        "unresolved_prefix_count": len(unresolved),
        "with_author": sum(1 for r in rows if r["author_id"]),
        "with_sources": sum(1 for r in rows if r["subject_source"] and r["object_source"]),
    }


def export_tsv(rows):
    """Normalized exchange form: fixed column order, rows sorted by mapping key."""
    ordered = sorted(rows, key=lambda r: tuple(r.get(column, "") for column in COLUMNS))
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter="\t", quoting=csv.QUOTE_NONE, lineterminator="\n")
    for line in getattr(rows, "metadata", ()):
        buffer.write(line + "\n")
    columns = tuple(c for c in COLUMNS if c in REQUIRED_COLUMNS or any(r.get(c) for r in rows))
    writer.writerow(columns)
    for row in ordered:
        writer.writerow([row.get(column, "") for column in columns])
    return buffer.getvalue()


def prepare_run(args, out):
    mappings = getattr(args, "mappings", None)
    if not mappings:
        raise StageError("sssom requires --mappings FILE", EXIT_CONFIG)
    source = Path(mappings)
    sources = [source, *(Path(value) for value in getattr(args, "_sssom_inputs", ()))]
    managed = [] if out is None else [Path(out) / ".gitignore", *(
        Path(out) / "sssom" / name for name in ("result.json", "result.json.part")
    )]

    def aliases(left, right):
        return left.resolve() == right.resolve() or (
            left.exists() and right.exists() and left.samefile(right)
        )

    try:
        for item in sources:
            _inspect(item, missing=True)
        if out is not None:
            _inspect(Path(out), directory=True, missing=True)
            _inspect(Path(out) / "sssom", directory=True, missing=True)
            for item in managed:
                _inspect(item, missing=True)
        if any(aliases(item, other) for item in sources for other in managed):
            raise StageError("sssom: --mappings conflicts with a managed output", EXIT_CONFIG)
        export = getattr(args, "export", None)
        if export:
            _inspect(Path(export), missing=True)
        if export and any(aliases(Path(export), other) for other in [*sources, *managed]):
            raise StageError("sssom: --export conflicts with the input or a managed output",
                             EXIT_CONFIG)
    except (OSError, RuntimeError, ValueError) as exc:
        if isinstance(exc, StageError):
            raise
        raise StageError("sssom: cannot resolve input/output paths", EXIT_CONFIG) from None


def run(cfg, args, out):
    """Audit SSSOM mapping provenance; optionally write the normalized export."""
    res = Result("sssom")
    path = Path(args.mappings)
    try:
        prepare_run(args, out)
        fd = os.open(os.fspath(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
                     | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        try:
            meta = os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise OSError("input must be an unlinked regular file")
            with os.fdopen(fd, "rb", closefd=False) as handle:
                raw = handle.read(MAX_MAPPINGS_BYTES + 1)
        finally:
            os.close(fd)
    except OSError:
        raise StageError("--mappings: cannot read input (check the path; nothing was run)",
                         EXIT_CONFIG) from None
    if len(raw) > MAX_MAPPINGS_BYTES:
        res.add("sssom:schema", "fail", "", reason="mappings_too_large", bytes=len(raw))
        return res
    try:
        rows = parse_mappings(raw.decode("utf-8"))
    except (UnicodeDecodeError, MappingError) as exc:
        res.add("sssom:schema", "fail", "", reason=type(exc).__name__,
                detail=str(exc) if isinstance(exc, MappingError) else "invalid UTF-8")
        return res
    found = audit(rows)
    res.add("sssom:schema", "pass", "", rows=found["rows"], schema_pin=SCHEMA_PIN,
            exchange_profile="metadata_subset" if rows.metadata else "legacy_table_subset",
            unresolved_prefix_count=found["unresolved_prefix_count"])
    if found["lexical_overclaims"] or found["unknown_justifications"]:
        res.add("sssom:justification", "fail", "",
                lexical_overclaims=found["lexical_overclaims"],
                unknown_justifications=found["unknown_justifications"],
                strong_predicates=found["strong_predicates"])
    elif not found["rows"]:
        res.add("sssom:justification", "not_run", "", reason="no_mappings")
    else:
        res.add("sssom:justification", "pass", "", justified=found["justified"],
                strong_predicates=found["strong_predicates"],
                with_author=found["with_author"], with_sources=found["with_sources"])
    if found["duplicate_rows"]:
        res.add("sssom:duplicates", "fail", "", duplicate_rows=found["duplicate_rows"])
    else:
        res.add("sssom:duplicates", "pass", "", rows=found["rows"])
    res.add("sssom:assertions", "pass", "", separate_evidence_rows=found["separate_evidence_rows"],
            opposed_polarity_groups=found["opposed_polarity_groups"],
            polarity_policy="preserve_without_reconciliation")
    export = getattr(args, "export", None)
    if export and (found["duplicate_rows"] or found["lexical_overclaims"] or found["unknown_justifications"]):
        res.add("sssom:export", "not_run", "", reason="audit_failed")
    elif export and not rows:
        res.add("sssom:export", "not_run", "", reason="no_mappings")
    elif export:
        text = export_tsv(rows)
        target = Path(export)
        tmp = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".sxc-sssom-",
                                             delete=False) as handle:
                tmp = Path(handle.name)
                handle.write(text.encode("utf-8"))
            os.replace(tmp, target)
        except OSError:
            raise StageError("sssom: cannot write export", EXIT_CONFIG) from None
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        res.add("sssom:export", "pass", "", rows=found["rows"])
    res.not_proven.append("SSSOM provenance records why a mapping is believed, "
                          "not that the mapping is correct; mapped terms are never dereferenced")
    if found["unresolved_prefix_count"]:
        res.not_proven.append("Undeclared CURIE prefixes in legacy table-only mode stay opaque; "
                              "the namespace identity of these terms was not proven")
    if found["opposed_polarity_groups"]:
        res.not_proven.append("Opposed polarity is reported for the same directed source-version "
                              "scope; neither assertion was selected or adjudicated")
    return res
