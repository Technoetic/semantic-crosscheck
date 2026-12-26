"""Offline synthetic controls for the declared mapping and coverage contract."""
import copy
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import pgfixture  # import path for the canonical CLI
import sxc
from semantic_crosscheck import mapping_evidence as evidence
from semantic_crosscheck.result import StageError, load_result

EXAMPLE = pgfixture.ROOT / "examples" / "mapping-evidence" / "synthetic.json"
EXACT = evidence.SKOS + "exactMatch"
BROAD = evidence.SKOS + "broadMatch"
NARROW = evidence.SKOS + "narrowMatch"


def document():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def case_with_three_sources():
    return copy.deepcopy(document()["cases"][0])


def one_case(case):
    return {"schema": 1, "cases": [case]}


def slot(source, relation=EXACT):
    return {"source": source, "version": "synthetic-build-1", "relation": relation}


def run_cli(spec, out, *args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = sxc.main(["mapping-evidence", "--spec", str(spec), "--out", str(out), *args])
    return code, stdout.getvalue() + stderr.getvalue()


class MappingEvidenceTest(unittest.TestCase):
    def test_explicit_denominator_distinguishes_shared_and_declared_distinct_origins(self):
        report = evidence.summarize(document())
        self.assertEqual(report["totals"]["expected"], 7)
        self.assertEqual(report["totals"]["evaluated"], 7)
        self.assertEqual(report["totals"]["unresolved"], 0)
        self.assertEqual(report["totals"]["reference_matches"], 7)
        self.assertEqual(report["totals"]["reference_agreement"], 1.0)
        identity = next(row for row in report["case_relations"] if row["expected"] == 3)
        shared = identity["pairwise"]["shared_source"]
        distinct = identity["pairwise"]["distinct_declared_source"]
        self.assertEqual((shared["comparable"], shared["agreements"], shared["same_snapshot"]), (1, 1, 1))
        self.assertEqual((distinct["comparable"], distinct["agreements"]), (2, 2))
        negative = next(row for row in report["case_relations"] if row["case_index"] == 2)
        self.assertEqual(negative["pairwise"]["distinct_declared_source"]["both_no_hit_agreements"], 1)
        self.assertEqual(report["totals"]["candidate_evidence"]["alias"], 3)
        # Multi-target broadMatch is an explicitly evaluated target set, not ambiguity.
        self.assertEqual(report["totals"]["counts"]["ambiguous"], 0)

    def test_case_slot_reference_candidate_order_does_not_change_result(self):
        original = document()
        permuted = copy.deepcopy(original)
        permuted["cases"].reverse()
        for case in permuted["cases"]:
            for key in ("expected", "observations", "references"):
                case[key].reverse()
            for observation in case["observations"]:
                observation["candidates"].reverse()
            for reference in case["references"]:
                reference["targets"].reverse()
        self.assertEqual(evidence.summarize(original), evidence.summarize(permuted))

    def test_scoped_identity_and_alias_dont_merge_different_namespaces_or_versions(self):
        original = case_with_three_sources()
        for field in ("namespace", "version"):
            case = copy.deepcopy(original)
            case["observations"][1]["candidates"][0][field] += "-other"
            report = evidence.summarize(one_case(case))
            self.assertEqual(report["totals"]["reference_mismatches"], 1)
            distinct = report["case_relations"][0]["pairwise"]["distinct_declared_source"]
            self.assertEqual(distinct["disagreements"], 2)
            self.assertEqual(distinct["agreements"], 0)
        case = copy.deepcopy(original)
        records = case["observations"][0]["candidates"]
        records.append(copy.deepcopy(records[0]))  # exact duplicate evidence does not inflate count
        records.append({**records[0], "alias": "different recorded alias"})
        report = evidence.summarize(one_case(case))
        self.assertEqual(report["totals"]["candidate_evidence"]["unique_candidates"], 3)
        self.assertEqual(report["totals"]["candidate_evidence"]["alias"], 2)
        self.assertEqual(report["case_relations"][0]["pairwise"]["shared_source"]["agreements"], 1)

    def test_ambiguity_missing_not_run_engine_failure_and_no_hit_are_not_interchangeable(self):
        case = case_with_three_sources()
        a, b, c = case["observations"]
        a["status"] = "ambiguous"
        a["candidates"].append({**a["candidates"][0], "id": "alternate-target"})
        b.update(status="no_hit", candidates=[])
        c.update(status="not_run", provenance=None, candidates=[])
        case["expected"].extend([slot("resolver-d"), slot("resolver-e")])
        case["observations"].append({**slot("resolver-d"), "status": "engine_failure",
                                     "provenance": None, "candidates": []})
        report = evidence.summarize(one_case(case))
        totals = report["totals"]
        self.assertEqual((totals["expected"], totals["attempted"], totals["evaluated"],
                          totals["unresolved"]), (5, 3, 1, 4))
        self.assertEqual(totals["evaluation_coverage"], 0.2)
        self.assertEqual(totals["counts"], {"hit": 0, "no_hit": 1, "ambiguous": 1,
                                            "not_run": 1, "engine_failure": 1, "missing": 1})
        self.assertEqual(totals["reference_mismatches"], 1)
        self.assertEqual(totals["reference_comparable"], 1)
        self.assertEqual(totals["reference_agreement"], 0.0)
        self.assertIsNone(report["case_relations"][0]["pairwise"]["distinct_declared_source"]["observed_agreement"])
        case["references"] = []
        self.assertIsNone(evidence.summarize(one_case(case))["totals"]["reference_agreement"])

    def test_same_origin_different_snapshot_remains_shared(self):
        case = case_with_three_sources()
        case["observations"][2]["provenance"]["version"] = "another-snapshot"
        pairwise = evidence.summarize(one_case(case))["case_relations"][0]["pairwise"]
        self.assertEqual(pairwise["shared_source"]["comparable"], 1)
        self.assertEqual(pairwise["shared_source"]["same_snapshot"], 0)

    def test_skos_disjoint_mapping_guard_keeps_direction_version_and_relation(self):
        case = case_with_three_sources()
        observation = copy.deepcopy(case["observations"][0])
        observation["relation"] = BROAD
        case["expected"].append(slot(observation["source"], BROAD))
        case["observations"].append(observation)
        self.assertEqual(evidence.summarize(one_case(case))["skos_directional_conflicts"], 1)
        observation["candidates"][0]["version"] = "another-version"
        self.assertEqual(evidence.summarize(one_case(case))["skos_directional_conflicts"], 0)
        # Reversed directed endpoints are not silently rewritten.
        reversed_case = case_with_three_sources()
        reversed_case["id"] = "other-case"
        reversed_case["subject"] = {k: case["observations"][0]["candidates"][0][k]
                                    for k in ("namespace", "version", "id")}
        reversed_case["expected"] = [slot("resolver-a", NARROW)]
        reversed_case["references"] = []
        reversed_case["observations"] = [{**observation, "relation": NARROW,
                                          "candidates": [{**case["subject"], "match": "identifier"}]}]
        base = case_with_three_sources()
        report = evidence.summarize({"schema": 1, "cases": [base, reversed_case]})
        self.assertEqual(report["skos_directional_conflicts"], 0)

    def test_owl_relations_are_separate_and_alias_only_matches_never_establish_identity(self):
        case = case_with_three_sources()
        a, b, _ = case["observations"]
        b["candidates"][0].update(namespace="unrelated-namespace", match="alias",
                                    alias=a["candidates"][0]["alias"])
        # The same alias string is not a canonical mapping match.
        report = evidence.summarize(one_case(case))
        self.assertEqual(report["totals"]["reference_mismatches"], 1)
        self.assertEqual(report["case_relations"][0]["pairwise"]["distinct_declared_source"]
                         ["disagreements"], 2)
        # Different OWL/SKOS full IRIs remain separate directed relations,
        # with no inference or violation of SKOS S46 from an OWL assertion.
        case = case_with_three_sources()
        case["references"] = []
        case["expected"] = []
        case["observations"] = []
        for relation in (BROAD, evidence.OWL + "sameAs", evidence.OWL + "equivalentClass",
                         evidence.OWL + "equivalentProperty"):
            case["expected"].append(slot("resolver-a", relation))
            observation = copy.deepcopy(a)
            observation["relation"] = relation
            case["observations"].append(observation)
        report = evidence.summarize(one_case(case))
        self.assertEqual(len(report["groups"]), 4)
        self.assertEqual(len(report["case_relations"]), 4)
        self.assertEqual(report["skos_directional_conflicts"], 0)
        for row in report["case_relations"]:
            self.assertIsNone(row["pairwise"]["distinct_declared_source"]["observed_agreement"])
        invalid = copy.deepcopy(case)
        invalid["expected"][0]["relation"] = "http://unrelated.invalid/sameAs"
        with self.assertRaises(evidence.MappingEvidenceError):
            evidence.summarize(one_case(invalid))

    def test_strict_manifest_rejects_duplicate_unknown_or_unscoped_values(self):
        changes = [
            lambda d: d.update(schema=True),
            lambda d: d["cases"].append(copy.deepcopy(d["cases"][0])),
            lambda d: d["cases"][0]["expected"].append(copy.deepcopy(d["cases"][0]["expected"][0])),
            lambda d: d["cases"][0]["observations"].append(copy.deepcopy(d["cases"][0]["observations"][0])),
            lambda d: d["cases"][0]["observations"][0].update(source="undeclared-source"),
            lambda d: d["cases"][0]["observations"][0]["candidates"][0].pop("version"),
            lambda d: d["cases"][0]["observations"][0]["candidates"][0].pop("alias"),
            lambda d: d["cases"][0]["observations"][0].update(provenance=None),
            lambda d: d["cases"][0]["expected"][0].update(relation="fake:exactMatch"),
            lambda d: d["cases"][0]["observations"][0].update(status="not_run", provenance=None),
            lambda d: d["cases"][0]["observations"][0].update(status="ambiguous"),
            lambda d: d["cases"][0]["references"][0].update(status="no_hit"),
        ]
        for mutate in changes:
            candidate = document()
            mutate(candidate)
            with self.assertRaises(evidence.MappingEvidenceError):
                evidence.summarize(candidate)

    def test_cli_writes_only_count_based_results_no_raw_names_or_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "private-canary-filename.json"
            text = EXAMPLE.read_text(encoding="utf-8")
            source.write_text(text.replace("synthetic-target", "private-canary-namespace"), encoding="utf-8")
            out = root / "private-canary-out"
            code, text = run_cli(source, out)
            self.assertEqual(code, 0, text)
            receipt = load_result(out, "mapping_evidence")
            self.assertEqual(receipt["status"], "pass")
            combined = json.dumps(receipt) + text
            for value in ("private-canary", "example-id", "target-A", "resolver-a", "origin-one", "synthetic label"):
                self.assertNotIn(value, combined)
            self.assertIn("mapping_evidence:coverage:0001", combined)
            self.assertIn("mapping_evidence:skos_direction", combined)

    def test_cli_shared_only_incomplete_is_not_run_and_disagreement_is_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "manifest.json"
            case = case_with_three_sources()
            case["observations"] = [case["observations"][0], case["observations"][2]]
            path.write_text(json.dumps(one_case(case)), encoding="utf-8")
            out = root / "out"
            code, _ = run_cli(path, out)
            self.assertEqual(code, 1)
            result = load_result(out, "mapping_evidence")
            self.assertEqual(result["status"], "not_run")
            case = case_with_three_sources()
            case["observations"][1]["candidates"][0]["id"] = "different-target"
            path.write_text(json.dumps(one_case(case)), encoding="utf-8")
            code, _ = run_cli(path, out)
            self.assertEqual(code, 1)
            self.assertEqual(load_result(out, "mapping_evidence")["status"], "fail")

    def test_invalid_json_fails_closed_sanitized(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "private-canary-file.json"
            out = root / "out"
            for raw in (b'{"schema":1,"schema":1,"cases":[]}',
                        b'{"schema":1,"cases":[{"private-canary":"bad"}]}',
                        b'{"schema":NaN,"cases":[]}', b'\xff',
                        b"[" * 1100 + b"]" * 1100, b" " * (evidence.MAX_SPEC_BYTES + 1)):
                source.write_bytes(raw)
                code, text = run_cli(source, out)
                self.assertEqual(code, 1)
                result = load_result(out, "mapping_evidence")
                self.assertEqual(result["status"], "fail")
                self.assertNotIn("private-canary", json.dumps(result) + text)

    def test_output_alias_and_link_guard_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            out = root / "out"
            directory = out / "mapping_evidence"
            directory.mkdir(parents=True)
            input_text = EXAMPLE.read_text(encoding="utf-8")
            for name in ("result.json", "result.json.part"):
                target = directory / name
                target.write_text(input_text, encoding="utf-8")
                code, _ = run_cli(target, out)
                self.assertEqual(code, 2)
                self.assertEqual(target.read_text(encoding="utf-8"), input_text)
                target.unlink()
            source = root / "manifest.json"
            source.write_text(input_text, encoding="utf-8")
            target = directory / "result.json.part"
            try:
                os.link(source, target)
            except OSError:
                return  # platform may not support hardlink creation
            code, _ = run_cli(source, out)
            self.assertEqual(code, 2)
            self.assertEqual(source.read_text(encoding="utf-8"), input_text)
            self.assertEqual(target.read_text(encoding="utf-8"), input_text)
            target.unlink()
            linked = root / "linked-out"
            try:
                linked.symlink_to(out, target_is_directory=True)
            except OSError:
                return  # Windows may forbid symbolic links for the runner user
            code, _ = run_cli(source, linked)
            self.assertEqual(code, 2)
            self.assertFalse((directory / "result.json").exists())


if __name__ == "__main__":
    unittest.main()
