"""Finite independent denominators and count-only observations from V2."""
import itertools
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

import test_verify_evidence as verify_fixture
from semantic_crosscheck import config, parameter_pairs
from semantic_crosscheck.result import StageError


def audit(spec, rows):
    return parameter_pairs.PairAudit(SimpleNamespace(pair_domain=spec, param_sets=rows))


class PairDomainTests(unittest.TestCase):
    def test_exhaustive_tiny_domain_and_all_outcomes(self):
        names = ("private_region", "private_case", "private_flag")
        domains = (("secret-0", "secret-1"), (0, 1), (True, False))
        rows = [dict(zip(names, t)) for t in itertools.product(*domains) if t[:2] != ("secret-1", 1)]
        def edges(row):
            return {(i, j, row[names[i]], row[names[j]]) for i, j in itertools.combinations(range(3), 2)}
        universe = set.union(*(edges(row) for row in rows))
        self.assertEqual(len(universe), 11)
        schedule = [rows[i] for i in (0, 2, 1, 5, 4)]
        tracker = audit({"values": dict(zip(names, map(list, domains))),
                         "exclude": [{names[0]: "secret-1", names[1]: 1}]}, schedule)
        results = [{"pass": True, "empty": False, "gold_rows": 2, "cube_rows": 2},
                   {"pass": True, "empty": True, "gold_rows": 0, "cube_rows": 0},
                   {"pass": False, "empty": False, "gold_rows": 1, "cube_rows": 0},
                   {"pass": False, "error": "RuntimeError", "gold_rows": 1}]
        for i, result in enumerate(results):
            tracker.observe(i, schedule[i], result)
        receipt = tracker.summary()
        self.assertEqual(receipt["feasible_bindings"], len(rows))
        seen = [edges(row) for row in schedule]
        self.assertEqual(receipt["pairs"], {
            "feasible": len(universe), "nonempty_match": 3, "empty_match": 3, "mismatch": 3,
            "error": 3, "empty_only": len(seen[1] - seen[0] - seen[2] - seen[3]),
            "scheduled_unattempted": len(seen[4] - set.union(*seen[:4])),
            "never_scheduled": len(universe - set.union(*seen))})
        self.assertEqual(receipt["bindings"], dict.fromkeys((*parameter_pairs.OUTCOMES, "not_run"), 1))
        self.assertNotIn("private", json.dumps(receipt))
        self.assertNotIn("secret", json.dumps(receipt))

    def test_same_projected_pair_can_have_multiple_observations(self):
        rows = [{"a": True, "b": "x"}] * 2
        tracker = audit({"values": {"a": [True, 1], "b": ["x"]}}, rows)
        tracker.observe(0, rows[0], {"pass": True, "empty": True, "gold_rows": 0, "cube_rows": 0})
        tracker.observe(1, rows[1], {"pass": True, "empty": False, "gold_rows": 2, "cube_rows": 2})
        pairs = tracker.summary()["pairs"]
        self.assertEqual((pairs["feasible"], pairs["empty_match"], pairs["nonempty_match"],
                          pairs["empty_only"], pairs["never_scheduled"]), (2, 1, 1, 0, 1))

    def test_selected_triples_project_only_feasible_full_bindings(self):
        axes = ["hidden_a", "hidden_b", "hidden_c", "hidden_d"]
        names = dict.fromkeys(axes, [False, True])
        # No triple starting (True, True) extends to an allowed full binding.
        # The first triple has two extensions, one observed empty, one mismatched.
        spec = {"values": names,
                "exclude": [{axes[0]: True, axes[1]: True, axes[3]: flag} for flag in (False, True)]
                           + [{axes[0]: False, axes[1]: False, axes[2]: True, axes[3]: False}],
                "triples": [axes[2::-1], [axes[0], axes[1], axes[3]]]}
        rows = [dict(zip(axes, bits)) for bits in [(False, False, False, False), (False, False, False, True),
                                                   (False, False, True, True), (True, False, True, False)]]
        tracker = audit(spec, rows)
        for index, result in enumerate([{"pass": True, "empty": True, "gold_rows": 0, "cube_rows": 0},
                                        {"pass": False}, {"error": "fixture"}]):
            tracker.observe(index, rows[index], result)
        receipt = tracker.summary()
        first, second = receipt["by_triple_axes"]
        self.assertEqual(first, {"axes": [0, 1, 2], "feasible": 6, "attempted": 2,
                                 "nonempty_match": 0, "empty_match": 1, "mismatch": 1, "error": 1,
                                 "empty_only": 0, "scheduled_unattempted": 1, "never_scheduled": 3})
        self.assertEqual(second["axes"], [0, 1, 3])
        self.assertEqual(second["empty_only"], 1)
        self.assertEqual(receipt["triples"], {k: first[k] + second[k] for k in first if k != "axes"})
        self.assertNotIn("hidden", json.dumps(receipt))

    def test_triple_declarations_reject_unknown_repeated_and_malformed_axes(self):
        values = dict.fromkeys("abc", [0, 1])
        for selection in [None, "abc", [["a", "b"]], [["a", "a", "b"]], [["a", "b", {}]],
                          [["a", "b", "private-name"]], [["a", "b", "c"], ["c", "b", "a"]]]:
            with self.subTest(selection=selection), self.assertRaises(StageError) as err:
                audit({"values": values, "triples": selection}, [dict.fromkeys("abc", 0)])
            self.assertNotIn("private-name", str(err.exception))
        legacy = audit({"values": values}, [dict.fromkeys("abc", 0)]).summary()
        self.assertNotIn("triples", legacy)
        self.assertNotIn("by_triple_axes", legacy)
        self.assertEqual(legacy, audit({"values": values, "triples": []}, [dict.fromkeys("abc", 0)]).summary())

    def test_rejects_unbound_impossible_or_unbounded_domains_without_disclosing_values(self):
        vals = {"a": ["secret"], "b": [1, 2]}
        row = {"a": "secret", "b": 1}
        for spec, rows in [
            ({"values": vals}, []), ({"values": vals}, [{"a": "secret"}]),
            ({"values": vals}, [{**row, "b": "secret-unknown"}]),
            ({"values": vals, "exclude": [{"b": 1}]}, [row]),
            ({"values": vals, "exclude": [{"c": 3}]}, [row]),
            ({"values": vals, "exclude": [{}]}, [row]),
            ({"values": {"a": ["secret", "secret"], "b": [0]}}, [row]),
            ({"values": {k: list(range(32)) for k in "abc"}}, [row]),
            ({"values": vals, "extra": []}, [row]),
        ]:
            with self.assertRaises(StageError) as err:
                audit(spec, rows)
            self.assertNotIn("secret", str(err.exception))


class PairVerifyTests(verify_fixture.VerifyRun):
    def install_domain(self):
        path = self.tmp / "crosscheck.toml"
        guide = Path(__file__).resolve().parents[1] / "docs" / "parameter-pair-coverage.md"
        demo_domain = guide.read_text(encoding="utf-8").split("```toml\n", 1)[1].split("\n```", 1)[0]
        with path.open("a", encoding="utf-8") as f:
            f.write("\n" + demo_domain + "\n")
        self.cfg = config.load(path)

    def test_actual_v2_bindings_and_narrowed_scope(self):
        self.install_domain()
        gid = "q05_firm_window"
        self.rows[gid] = lambda p: [] if p["date_from"] == "2030-01-01" else [{"part_id": 7, "firm_open": 3}]
        result = self.verify(only=["v2"], gold=[gid])
        summary = result.evidence["parameter_pair_coverage"][gid]
        self.assertEqual((summary["pairs"]["feasible"], summary["pairs"]["never_scheduled"]), (19, 13))
        self.assertEqual((summary["bindings"]["nonempty_match"], summary["pairs"]["empty_only"]), (5, 1))
        for only, selected in [(["v1"], [gid]), (["v2"], [self.cfg.gold[0].id])]:
            result = self.verify(only=only, gold=selected)
            pairs = result.evidence["parameter_pair_coverage"][gid]["pairs"]
            self.assertEqual((pairs["scheduled_unattempted"], pairs["never_scheduled"],
                              pairs["nonempty_match"]), (6, 13, 0))

    def test_no_opt_in_preserves_evidence_shape(self):
        self.assertNotIn("parameter_pair_coverage", self.verify(only=["v2"]).evidence)

    def test_verify_distinguishes_complete_pairs_from_half_the_triples(self):
        path = self.tmp / "crosscheck.toml"
        guide = Path(__file__).resolve().parents[1] / "docs" / "parameter-pair-coverage.md"
        declaration = guide.read_text(encoding="utf-8").split("## Selected triples", 1)[1]
        declaration = declaration.split("```toml\n", 1)[1].split("\n```", 1)[0]
        text = path.read_text(encoding="utf-8")
        start = text.index("param_sets = ", text.index('id = "q05_firm_window"'))
        end = text.index("[gold.cube_query]", start)
        path.write_text(text[:start] + declaration + "\n" + text[end:], encoding="utf-8")
        self.cfg = config.load(path)
        gid = "q05_firm_window"
        observed_calls = []
        def reply(params):
            observed_calls.append(dict(params))
            return [{"part_id": 1, "firm_open": 5}]
        self.rows[gid] = reply
        receipt = self.verify(only=["v2"], gold=[gid]).evidence["parameter_pair_coverage"][gid]
        self.assertEqual(observed_calls, self.cfg.gold[-1].param_sets)
        self.assertEqual((receipt["pairs"]["feasible"], receipt["pairs"]["nonempty_match"]), (12, 12))
        self.assertEqual((receipt["triples"]["feasible"], receipt["triples"]["attempted"],
                          receipt["triples"]["nonempty_match"], receipt["triples"]["never_scheduled"]),
                         (8, 4, 4, 4))
        skipped = self.verify(only=["v1"], gold=[gid]).evidence["parameter_pair_coverage"][gid]["triples"]
        self.assertEqual((skipped["attempted"], skipped["scheduled_unattempted"], skipped["never_scheduled"]),
                         (0, 4, 4))
