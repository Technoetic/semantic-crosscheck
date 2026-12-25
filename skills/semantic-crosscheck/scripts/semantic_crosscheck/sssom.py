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
import os
import tempfile
from pathlib import Path

from .result import EXIT_CONFIG, Result, StageError

SCHEMA_PIN = "sssom-schema 1.1.0a6"
REQUIRED_COLUMNS = ("subject_id", "predicate_id", "object_id", "mapping_justification")
OPTIONAL_COLUMNS = ("subject_label", "object_label", "author_id", "mapping_date",
                    "subject_source", "object_source", "confidence", "comment")
COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS
# Strong identity predicates by CURIE local name (skos exactMatch; owl equivalentClass,
# equivalentProperty and sameAs): lexical evidence alone cannot carry any of them.
STRONG_PREDICATE_LOCALS = {"exactMatch", "equivalentClass", "equivalentProperty", "sameAs"}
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


def parse_mappings(text):
    """Parse strict SSSOM TSV text into row dicts (known columns only)."""
    if text.startswith("\ufeff"):
        raise MappingError("mappings: a byte order mark is not SSSOM TSV")
    # SSSOM metadata blocks are YAML comments; this audit takes the table only.
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    if not lines:
        raise MappingError("mappings: expected a header row")
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter="\t", quoting=csv.QUOTE_NONE)
    rows = list(reader)
    header = rows[0]
    if len(set(header)) != len(header) or set(header) - set(COLUMNS) \
            or not set(REQUIRED_COLUMNS) <= set(header):
        raise MappingError("header: expected the required SSSOM columns and no unknown columns")
    if len(rows) - 1 > MAX_ROWS:
        raise MappingError(f"mappings: expected at most {MAX_ROWS} rows")
    parsed = []
    for cells in rows[1:]:
        if len(cells) != len(header):
            raise MappingError("row: cell count does not match the header")
        raw = dict(zip(header, cells))
        row = {column: _text(raw.get(column, ""), column,
                             required=column in REQUIRED_COLUMNS) for column in COLUMNS}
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
    seen = {}
    duplicates = 0
    overclaims = 0
    unknown_justifications = 0
    strong = 0
    justified = 0
    for row in rows:
        key = (row["subject_id"], row["predicate_id"], row["object_id"])
        if key in seen:
            duplicates += 1
        seen[key] = row
        if row["mapping_justification"] in JUSTIFICATIONS:
            justified += 1
        else:
            unknown_justifications += 1
        if row["predicate_id"].rsplit(":", 1)[-1].rsplit("/", 1)[-1].rsplit("#", 1)[-1] \
                in STRONG_PREDICATE_LOCALS:
            strong += 1
            if row["mapping_justification"] in LEXICAL_JUSTIFICATIONS:
                overclaims += 1
    return {
        "rows": len(rows),
        "strong_predicates": strong,
        "justified": justified,
        "unknown_justifications": unknown_justifications,
        "lexical_overclaims": overclaims,
        "duplicate_rows": duplicates,
        "with_author": sum(1 for r in rows if r["author_id"]),
        "with_sources": sum(1 for r in rows if r["subject_source"] and r["object_source"]),
    }


def export_tsv(rows):
    """Normalized exchange form: fixed column order, rows sorted by mapping key."""
    ordered = sorted(rows, key=lambda r: (r["subject_id"], r["predicate_id"], r["object_id"],
                                          r["mapping_justification"]))
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter="\t", quoting=csv.QUOTE_NONE, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in ordered:
        writer.writerow([row[column] for column in COLUMNS])
    return buffer.getvalue()


def prepare_run(args, out):
    mappings = getattr(args, "mappings", None)
    if not mappings:
        raise StageError("sssom requires --mappings FILE", EXIT_CONFIG)
    source = Path(mappings)
    protected = [source]
    if out is not None:
        protected.append(Path(out) / "sssom" / "result.json")
    export = getattr(args, "export", None)
    if export:
        target = Path(export)
        for other in protected:
            if target.resolve() == other.resolve() or (target.exists() and other.exists()
                                                         and target.samefile(other)):
                raise StageError("sssom: --export conflicts with the input or a managed output",
                                 EXIT_CONFIG)


def run(cfg, args, out):
    """Audit SSSOM mapping provenance; optionally write the normalized export."""
    res = Result("sssom")
    path = Path(args.mappings)
    try:
        raw = path.read_bytes()
    except OSError:
        raise StageError(f"--mappings {path.name}: no such file (check the path; nothing was run)",
                         EXIT_CONFIG) from None
    if len(raw) > MAX_MAPPINGS_BYTES:
        res.add("sssom:schema", "fail", "", reason="mappings_too_large", bytes=len(raw))
        return res
    try:
        rows = parse_mappings(raw.decode("utf-8"))
    except (UnicodeDecodeError, MappingError) as exc:
        res.add("sssom:schema", "fail", "", reason=type(exc).__name__)
        return res
    found = audit(rows)
    res.add("sssom:schema", "pass", "", rows=found["rows"], schema_pin=SCHEMA_PIN)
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
    export = getattr(args, "export", None)
    if export:
        text = export_tsv(rows)
        target = Path(export)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".sxc-sssom-",
                                             delete=False) as handle:
                tmp = Path(handle.name)
                handle.write(text.encode("utf-8"))
            os.replace(tmp, target)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        res.add("sssom:export", "pass", "", rows=found["rows"])
    res.not_proven.append("SSSOM provenance records why a mapping is believed, "
                          "not that the mapping is correct; mapped terms are never dereferenced")
    return res
