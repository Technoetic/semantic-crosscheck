"""Ontop as a SPARQL-to-SQL gold oracle (v0.48.0, real CLI since v0.53.0).

Why: SXC compares a PostgreSQL closure, SHACL shapes, an OWL ontology and a
Cube model against gold SQL, but it has no independent SPARQL implementation.
Ontop (https://github.com/ontop/ontop, Apache-2.0) is the reference Virtual
Knowledge Graph system: it translates a SPARQL query over a virtual RDF graph
into SQL over the same relational tables, without copying the data into RDF.
Running the same membership question through Ontop and through SXC's own
direct SQL read gives a second, independently implemented answer to compare
against.

Ontop is Java and is NOT bundled: it is an optional external oracle, invoked
as a subprocess, exactly like HermiT. The adapter:

  - generates the mapping Ontop needs from the configuration
    (``build_obda_mapping``): one mapping per single-column-key entity (rows
    as instances of their RDF class) and one per hierarchy (parent/child
    edges as triples on the OWL edge property). The mapping is Ontop's
    native ``.obda`` format as the real 5.5.0 parser accepts it: prefix
    declarations without angle brackets and no comment lines anywhere (the
    parser rejects ``#`` lines); multi-column-key entities are reported by
    ``skipped_entities`` instead of being commented into the file.
    ``ontop mapping to-r2rml --force`` converts it to the R2RML standard
    when a standard mapping is wanted;
  - generates the membership SPARQL for one entity (``sparql_membership``);
  - runs ``ontop query`` with the mapping, a minimal ontology file, the
    SPARQL file and a CSV output file (``run_query``). The real CLI exits 0
    even when it fails with a stack trace, so the adapter fails closed on a
    missing output file or an exception on stderr, never on the exit code
    alone;
  - maps Ontop's answer IRIs back to key strings (``answer_keys``) and
    compares them with SXC's own answer (``compare_answers``).

The IRI template is ``<iri><entity>/{key}``: Ontop percent-encodes the key
value into the IRI, so ``answer_keys`` percent-decodes the suffix and the
comparison is over key text (text keys exact, other types by their lexical
form). This deliberately differs from naming.rdf_node's JSON-array IRIs,
which no IRI template can produce.

Availability is fail-closed: no Ontop executable means ``not_run``, a failed
or unparsable run means ``error``; Ontop never changes a verdict on its own,
its comparison is a report item the caller adds.
"""

import csv
import io
import os
import re
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

from . import ident, naming, procutil

ONTOP_ENV = "SXC_ONTOP"
TIMEOUT_S = 300


class OntopUnavailable(Exception):
    """No Ontop executable is configured."""


def executable(env=None) -> str | None:
    """The ``ontop`` command: ``SXC_ONTOP`` (an absolute path or a command
    name) when set, else ``ontop`` on PATH. Lookups never search the current
    directory."""
    env = os.environ if env is None else env
    configured = env.get(ONTOP_ENV)
    if configured:
        return configured if os.path.isabs(configured) and os.path.isfile(configured) else procutil.which(configured)
    return procutil.which("ontop")


def skipped_entities(cfg) -> list[str]:
    """Entities the mapping cannot address: multi-column keys have no single
    IRI template variable. The stage reports them not_run; the .obda format
    has no comment syntax to record them in the mapping itself."""
    return [entity.name for entity in cfg.entities.values() if len(entity.key) != 1]


def build_obda_mapping(cfg) -> str:
    """The Ontop native mapping (.obda) for a configuration.

    One mapping per single-column-key entity: the row's key becomes the
    subject IRI ``<iri><entity>/{key}`` and the row is typed with its RDF
    class. One mapping per hierarchy: the edge table's parent/child rows
    become triples on the OWL edge property. Column names are quoted with
    the project's own identifier quoting, so the source SQL is the same SQL
    SXC would run.
    """
    iri = cfg.ontology.iri or naming.DEFAULT_IRI
    lines = ["[PrefixDeclaration]", f"ex:\t{iri}", "", "[MappingDeclaration] @collection [[ "]
    for entity in cfg.entities.values():
        if len(entity.key) != 1:
            continue
        key = entity.key[0]
        cols = ", ".join(ident.quote(c) for c in entity.key)
        lines.append("mappingId\t" + f"entity-{entity.name}")
        lines.append("source\t" + f"SELECT {cols} FROM {ident.qualified(entity.table)}")
        lines.append("target\t" + f"ex:{ident.check(entity.name)}/{{{key}}} a ex:{ident.check(entity.name)} .")
        lines.append("")
    for h in cfg.hierarchies.values():
        edge = cfg.entities[h.edge]
        lines.append("mappingId\t" + f"edge-{h.name}")
        lines.append("source\t" + f"SELECT {ident.quote(h.parent)}, {ident.quote(h.child)} FROM "
                                   f"{ident.qualified(edge.table)}")
        lines.append("target\t" + f"ex:{ident.check(h.node)}/{{{h.parent}}} "
                                   f"ex:{ident.check(naming.owl_edge_property(h.name))} "
                                   f"ex:{ident.check(h.node)}/{{{h.child}}} .")
        lines.append("")
    lines.append("]]")
    return "\n".join(lines) + "\n"


def sparql_membership(cfg, entity: str) -> str:
    """The SPARQL question "which rows are members of this entity's class":
    every subject typed with the entity's RDF class. Its answers are the
    ``<iri><entity>/{key}`` IRIs, which answer_keys maps back to key text."""
    cls = naming.rdf_entity_class(cfg, entity)
    return f"SELECT ?x WHERE {{ ?x a <{cls}> . }}"


def ontology_text(cfg) -> str:
    """A minimal Turtle ontology for Ontop: every entity class and every
    hierarchy's edge property, nothing else. Ontop classifies the ontology
    itself (OWL 2 QL), so the file needs only the names the mapping targets;
    the axioms SXC reasons over (disjointness, defined classes) are not
    part of the OBDA ontology and are deliberately left out."""
    iri = cfg.ontology.iri or naming.DEFAULT_IRI
    lines = ["@prefix ex: <" + iri + "> .",
             "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
             "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .", ""]
    for entity in cfg.entities:
        lines.append(f"ex:{ident.check(entity)} a owl:Class .")
    for h in cfg.hierarchies.values():
        lines.append(f"ex:{ident.check(naming.owl_edge_property(h.name))} a owl:ObjectProperty .")
    return "\n".join(lines) + "\n"


def normalise_sql(sql: str) -> str:
    """SQL text for comparison: lower-cased, whitespace collapsed, trailing
    semicolon dropped. This compares the text of two reformulations, never
    their meaning: two different texts can be equivalent, and only the row
    comparison (compare_answers) decides agreement."""
    return re.sub(r"\s+", " ", sql.strip().rstrip(";")).lower()


def compare_sql(ontop_sql: str, sxc_sql: str) -> dict:
    """{"equal": bool, "ontop_sql": str, "sxc_sql": str}: the normalised
    texts of Ontop's reformulated SQL and SXC's gold SQL."""
    return {"equal": normalise_sql(ontop_sql) == normalise_sql(sxc_sql),
            "ontop_sql": normalise_sql(ontop_sql), "sxc_sql": normalise_sql(sxc_sql)}


def _parse_csv(text: str) -> list:
    """The first column of ``ontop query`` CSV output (the membership query
    selects a single variable). The header row naming the variable is
    dropped; blank rows are dropped. Quoted values keep their commas."""
    rows = []
    for row in csv.reader(io.StringIO(text)):
        if not row or not row[0].strip():
            continue
        value = row[0].strip()
        if value in ("?x", "x") and not rows:
            continue
        rows.append(value)
    return rows


def run_query(sparql: str, mapping_text: str, ontology: str, exe=None, *,
              properties: str | None = None, timeout: int = TIMEOUT_S,
              runner=subprocess.run) -> dict:
    """Run one SPARQL query through Ontop and return its answers.

    {"status": "pass" | "not_run" | "error", "rows": [str, ...], "reason": str,
    "command": [str, ...] | None}. The mapping, a minimal ontology and the
    SPARQL go to private temporary files (removed afterwards); the command
    is the documented ``ontop query`` shape (ontology ``-t``, mapping ``-m``,
    query ``-q``, CSV output ``-o``, and the JDBC properties file ``-p``
    when one is given) and is recorded in full so a failed run can be
    reproduced by hand. The real CLI exits 0 on failure, so ``pass``
    requires the output file to exist and stderr to carry no exception;
    agreement with SXC is decided by compare_answers, not here.
    """
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "rows": [], "reason": "no Ontop executable: set SXC_ONTOP or put ontop on PATH",
                "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_ontop_") as tmp:
        mapping_path, ontology_path, query_path, output_path = (
            Path(tmp) / "mapping.obda", Path(tmp) / "ontology.owl",
            Path(tmp) / "query.rq", Path(tmp) / "answers.csv")
        mapping_path.write_text(mapping_text, encoding="utf-8")
        ontology_path.write_text(ontology, encoding="utf-8")
        query_path.write_text(sparql, encoding="utf-8")
        command = [exe, "query", "-t", str(ontology_path), "-m", str(mapping_path),
                   "-q", str(query_path), "-o", str(output_path)]
        if properties:
            command += ["-p", str(properties)]
        try:
            completed = runner(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"status": "not_run", "rows": [], "reason": f"Ontop timed out after {timeout}s", "command": command}
        except OSError as e:
            return {"status": "error", "rows": [], "reason": type(e).__name__, "command": command}
        if completed.returncode != 0:
            return {"status": "error", "rows": [],
                    "reason": f"Ontop exited with status {completed.returncode}", "command": command}
        stderr = completed.stderr or ""
        if "Exception" in stderr or "ERROR" in stderr:
            first = next((line.strip() for line in stderr.splitlines() if line.strip()), "Ontop failed")
            return {"status": "error", "rows": [], "reason": first[:200], "command": command}
        if not output_path.is_file():
            return {"status": "error", "rows": [], "reason": "Ontop wrote no output file", "command": command}
        try:
            text = output_path.read_text(encoding="utf-8")
        except OSError as e:
            return {"status": "error", "rows": [], "reason": type(e).__name__, "command": command}
    return {"status": "pass", "rows": _parse_csv(text), "reason": "", "command": command}


def answer_keys(cfg, entity: str, rows) -> set:
    """Key text of Ontop's answer IRIs for one entity: the percent-decoded
    suffix after ``<iri><entity>/``. An IRI without that prefix is kept
    whole, so it disagrees with every direct key instead of vanishing."""
    prefix = f"{cfg.ontology.iri or naming.DEFAULT_IRI}{ident.check(entity)}/"
    keys = set()
    for row in rows:
        keys.add(urllib.parse.unquote(row[len(prefix):]) if row.startswith(prefix) else row)
    return keys


def compare_answers(ontop_rows, sxc_keys) -> dict:
    """Agreement between Ontop's answer keys and SXC's keys, as key text.

    {"agree": bool, "ontop_only": [...], "sxc_only": [...]}. Both sides are
    compared as plain strings (answer_keys on the Ontop side, canonical key
    text on the SXC side), so a disagreement names the exact rows.
    """
    ontop, sxc = set(ontop_rows), set(sxc_keys)
    return {"agree": ontop == sxc, "ontop_only": sorted(ontop - sxc), "sxc_only": sorted(sxc - ontop)}
