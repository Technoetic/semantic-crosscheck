"""Ontop as a SPARQL-to-SQL gold oracle (v0.48.0).

Why: SXC compares a PostgreSQL closure, SHACL shapes, an OWL ontology and a
Cube model against gold SQL, but it has no independent SPARQL implementation.
Ontop (https://github.com/ontop/ontop, Apache-2.0) is the reference Virtual
Knowledge Graph system: it translates a SPARQL query over a virtual RDF graph
into SQL over the same relational tables, without copying the data into RDF.
Running the same membership question through Ontop and through SXC's own
gold SQL gives a second, independently implemented answer to compare against.

Ontop is Java and is NOT bundled: it is an optional external oracle, invoked
as a subprocess, exactly like HermiT. The adapter:

  - generates the mapping Ontop needs from the configuration
    (``build_obda_mapping``): one mapping per entity (rows as instances of
    their RDF class) and one per hierarchy (parent/child edges as triples on
    the OWL edge property). The mapping is Ontop's native ``.obda`` format;
    ``ontop mapping to-r2rml`` converts it to the R2RML standard when a
    standard mapping is wanted;
  - generates the membership SPARQL for one entity (``sparql_membership``);
  - runs ``ontop query`` (https://ontop-vkg.org/guide/cli) with the mapping,
    a minimal ontology file and the SPARQL file, and reads the result rows
    (``run_query``);
  - compares Ontop's answer with SXC's own answer (``compare_answers``) and
    normalises SQL text for the reformulated-query comparison
    (``normalise_sql``).

Availability is fail-closed: no Ontop executable means ``not_run``, a nonzero
exit or unparsable output means ``error``; Ontop never changes a verdict on
its own, its comparison is a report item the caller adds.
"""

import os
import re
import subprocess
import tempfile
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


def build_obda_mapping(cfg) -> str:
    """The Ontop native mapping (.obda) for a configuration.

    One mapping per entity: the row's key becomes the subject IRI (the same
    IRI naming.rdf_node builds, so Ontop's answers map back to SXC keys) and
    the row is typed with its RDF class. One mapping per hierarchy: the edge
    table's parent/child rows become triples on the OWL edge property. Column
    names are quoted with the project's own identifier quoting, so the source
    SQL is the same SQL SXC would run. Only single-column keys are mapped:
    a multi-column key cannot be addressed by one IRI template variable, and
    the mapping says so instead of generating a wrong one.
    """
    iri = cfg.ontology.iri or naming.DEFAULT_IRI
    lines = ["[PrefixDeclaration]", f"ex: <{iri}>", "", "[MappingDeclaration] @collection [[ "]
    for entity in cfg.entities.values():
        if len(entity.key) != 1:
            lines.append(f"# entity {entity.name}: skipped, multi-column key {entity.key!r} has no single IRI template")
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
    return "\n".join(lines)


def sparql_membership(cfg, entity: str) -> str:
    """The SPARQL question "which rows are members of this entity's class":
    every subject typed with the entity's RDF class. Its answers are the row
    IRIs, which naming.rdf_key maps back to SXC keys."""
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
    """One value per line of ``ontop query`` stdout (the membership query
    selects a single variable). A header line equal to the variable name is
    dropped; blank lines are dropped."""
    rows = [line.strip() for line in text.splitlines() if line.strip()]
    return [r for r in rows if r != "?x" and r.lower() != "x"]


def run_query(sparql: str, mapping_text: str, ontology: str, exe=None, *,
              properties: str | None = None, timeout: int = TIMEOUT_S,
              runner=subprocess.run) -> dict:
    """Run one SPARQL query through Ontop and return its answers.

    {"status": "pass" | "not_run" | "error", "rows": [str, ...], "reason": str,
    "command": [str, ...] | None}. The mapping, a minimal ontology and the
    SPARQL go to private temporary files (removed afterwards); the command
    is the documented ``ontop query`` shape (ontology ``-t``, mapping ``-m``,
    query ``-q``, and the JDBC properties file ``-p`` when one is given) and
    is recorded in full so a failed run can be reproduced by hand. ``pass``
    means Ontop ran and its output parsed; agreement with SXC is decided by
    compare_answers, not here.
    """
    exe = executable() if exe is None else exe
    if not exe:
        return {"status": "not_run", "rows": [], "reason": "no Ontop executable: set SXC_ONTOP or put ontop on PATH",
                "command": None}
    with tempfile.TemporaryDirectory(prefix="sxc_ontop_") as tmp:
        mapping_path, ontology_path, query_path = (Path(tmp) / "mapping.obda", Path(tmp) / "ontology.owl",
                                                  Path(tmp) / "query.rq")
        mapping_path.write_text(mapping_text, encoding="utf-8")
        ontology_path.write_text(ontology, encoding="utf-8")
        query_path.write_text(sparql, encoding="utf-8")
        command = [exe, "query", "-t", str(ontology_path), "-m", str(mapping_path), "-q", str(query_path)]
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
    return {"status": "pass", "rows": _parse_csv(completed.stdout or ""), "reason": "", "command": command}


def compare_answers(ontop_rows, sxc_keys) -> dict:
    """Agreement between Ontop's answer rows (IRI strings) and SXC's keys.

    {"agree": bool, "ontop_only": [...], "sxc_only": [...]}. Both sides are
    compared as plain strings: the caller maps SXC keys to IRIs with
    naming.rdf_node before calling, so a disagreement names the exact rows.
    """
    ontop, sxc = set(ontop_rows), set(sxc_keys)
    return {"agree": ontop == sxc, "ontop_only": sorted(ontop - sxc), "sxc_only": sorted(sxc - ontop)}
