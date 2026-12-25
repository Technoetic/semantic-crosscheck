"""Offline SSSOM exchange regression and optional independent reader comparison."""
from pathlib import Path
import subprocess
import os
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "semantic-crosscheck" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from semantic_crosscheck import sssom

HEADER = "\t".join(sssom.REQUIRED_COLUMNS)
META = """#curie_map:
#  ex: https://example.org/id/
#  alt: https://example.org/id/
#  other: https://other.example/
#mapping_set_id: https://example.org/mapping-set
#license: "https://creativecommons.org/publicdomain/zero/1.0/"
#creator_id:
#  - https://orcid.org/0000-0002-7356-1779
#comment: Synthetic regression sample.
"""
MANUAL = "semapv:ManualMappingCuration"
ROW = "ex:A\tskos:exactMatch\tex:B\t" + MANUAL


class MappingExchangeTest(unittest.TestCase):
    def test_metadata_and_polarity_roundtrip(self):
        text = META + HEADER + "\tsubject_source_version\tpredicate_modifier\n"
        text += ROW + "\tv1\t\n" + ROW + "\tv1\tNot\n" + ROW + "\tv2\tNot\n"
        rows = sssom.parse_mappings(text)
        found = sssom.audit(rows)
        self.assertEqual(found["opposed_polarity_groups"], 1)
        self.assertEqual(found["duplicate_rows"], 0)
        self.assertEqual(found["strong_predicates"], 1)
        exported = sssom.export_tsv(rows)
        self.assertTrue(exported.startswith(META))
        self.assertEqual(sssom.export_tsv(sssom.parse_mappings(exported)), exported)
        self.assertEqual(sum(r["predicate_modifier"] == "Not" for r in rows), 2)

    def test_namespace_aliases_and_exact_evidence(self):
        text = META + HEADER + "\n" + ROW + "\n" + ROW.replace("ex:A", "alt:A") + "\n"
        text += ROW.replace(MANUAL, "semapv:LogicalReasoning") + "\n"
        text += ROW.replace("skos:exactMatch", "other:exactMatch").replace(
            MANUAL, "semapv:LexicalMatching") + "\n"
        found = sssom.audit(sssom.parse_mappings(text))
        self.assertEqual(found["duplicate_rows"], 1)
        self.assertEqual(found["separate_evidence_rows"], 1)
        self.assertEqual(found["lexical_overclaims"], 0)

    def test_full_iri_identity_and_negative_lexical_are_distinct(self):
        full = ROW.replace("skos:exactMatch", "http://www.w3.org/2004/02/skos/core#exactMatch")
        full = full.replace(MANUAL, "https://w3id.org/semapv/vocab/LexicalMatching")
        text = META + HEADER + "\tpredicate_modifier\n" + full + "\t\n" + full + "\tNot\n"
        found = sssom.audit(sssom.parse_mappings(text))
        self.assertEqual(found["lexical_overclaims"], 1)
        self.assertEqual(found["opposed_polarity_groups"], 1)

    def test_versions_do_not_false_conflict(self):
        text = META + HEADER + "\tobject_source_version\tpredicate_modifier\n"
        text += ROW + "\tv1\t\n" + ROW + "\tv2\tNot\n"
        self.assertEqual(sssom.audit(sssom.parse_mappings(text))["opposed_polarity_groups"], 0)

    def test_invalid_metadata_and_modifier_refused(self):
        body = HEADER + "\n" + ROW + "\n"
        for invalid in (
            "#mapping_justification: " + MANUAL + "\n" + META + body,
            "#curie_map: {ex: https://example.org/}\n" + body,
            META + body.replace("ex:A", "undeclared:A"),
            "#curie_map:\n#  skos: https://example.org/\n" + body,
            META + HEADER + "\tpredicate_modifier\n" + ROW + "\tMaybe\n",
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(sssom.MappingError):
                    sssom.parse_mappings(invalid)

    def test_legacy_table_still_audits_opaque_prefixes(self):
        found = sssom.audit(sssom.parse_mappings(HEADER + "\n" + ROW + "\n"))
        self.assertEqual(found["unresolved_prefix_count"], 1)
        self.assertEqual(found["justified"], 1)

    def test_cli_export_fails_closed_without_overwriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "mappings.tsv"
            target = folder / "export.tsv"
            target.write_text("preserve me", encoding="utf-8")
            source.write_text(META + HEADER + "\n" + ROW + "\n" + ROW + "\n", encoding="utf-8")
            run = subprocess.run([sys.executable, str(SCRIPTS / "sxc.py"), "sssom",
                                  "--mappings", str(source), "--export", str(target)],
                                 capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0, run.stdout)
            self.assertIn("audit_failed", run.stdout)
            self.assertEqual(target.read_text(encoding="utf-8"), "preserve me")

    def test_empty_export_and_managed_file_collisions(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            case = folder / "input.tsv"
            target = folder / "export.tsv"
            case.write_text(HEADER + "\n", encoding="utf-8")
            args = SimpleNamespace(mappings=str(case), export=str(target))
            result = sssom.run(None, args, folder)
            self.assertFalse(target.exists())
            self.assertIn("not_run", [c.status for c in result.checks if c.id == "sssom:export"])
            for managed in (folder / ".gitignore", folder / "sssom" / "result.json.part",
                            folder / "sssom" / "result.json"):
                with self.assertRaises(sssom.StageError):
                    sssom.prepare_run(SimpleNamespace(mappings=str(managed), export=None), folder)
                with self.assertRaises(sssom.StageError):
                    sssom.prepare_run(SimpleNamespace(mappings=str(case), export=str(managed)), folder)


    def test_duplicate_cli_inputs_rejected_without_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            first = folder / "sssom" / "result.json"
            first.parent.mkdir()
            first.write_text("keep this input", encoding="utf-8")
            second = folder / "second.tsv"
            second.write_text(HEADER + "\n" + ROW + "\n", encoding="utf-8")
            call = subprocess.run([sys.executable, str(SCRIPTS / "sxc.py"), "sssom",
                                   "--mappings", str(first), "--mappings", str(second),
                                   "--out", str(folder)], capture_output=True, text=True)
            self.assertEqual(call.returncode, 2)
            self.assertEqual(first.read_text(encoding="utf-8"), "keep this input")


    def test_input_and_output_link_guard(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            source = folder / "source.tsv"
            source.write_text(HEADER + "\n" + ROW + "\n", encoding="utf-8")
            destination = folder / "destination.tsv"
            destination.write_text("untouched", encoding="utf-8")
            alias = folder / "alias.tsv"
            try:
                alias.symlink_to(destination)
            except OSError:
                return  # platform may forbid link creation
            run = subprocess.run([sys.executable, str(SCRIPTS / "sxc.py"), "sssom",
                                  "--mappings", str(source), "--export", str(alias),
                                  "--out", str(folder / "out")], capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(destination.read_text(encoding="utf-8"), "untouched")
            if hasattr(os, "mkfifo"):
                fifo = folder / "fifo.tsv"
                os.mkfifo(fifo)
                run = subprocess.run([sys.executable, str(SCRIPTS / "sxc.py"), "sssom",
                                      "--mappings", str(fifo), "--out", str(folder / "out")],
                                     capture_output=True, text=True, timeout=5)
                self.assertEqual(run.returncode, 2)
