"""Fixed date-window decisions use the production row comparator and authored judge."""
import unittest

import pgfixture
from semantic_crosscheck import compare, config, expect, parameter_pairs


EXAMPLE = pgfixture.ROOT / "examples" / "parameter-window"


class ParameterWindowTest(unittest.TestCase):
    def test_an_ignored_end_date_can_pass_every_pair_comparison(self):
        path = EXAMPLE / "crosscheck.toml"
        self.assertTrue(path.is_file(), "missing runnable parameter-window example")
        gold, = config.load(path).gold
        self.assertEqual([case.params for case in gold.expect], gold.param_sets)
        self.assertEqual([case.rows[0]["firm_qty"] for case in gold.expect], [5, 12, 5, 5])
        self.assertTrue(all(case.source == "authored" and not case.partial for case in gold.expect))
        types = {"part_id": "string", "firm_qty": "number"}
        for totals, expected_verdicts in [
            ([5, 12, 5, 5], ["pass"] * 4),
            ([12, 12, 5, 5], ["common_mode", "pass", "pass", "pass"]),
        ]:
            audit = parameter_pairs.PairAudit(gold)
            verdicts = []
            for i, (case, total) in enumerate(zip(gold.expect, totals, strict=True)):
                rows = [{"part_id": case.params["part"], "firm_qty": total}]
                audit.observe(i, case.params, compare.compare_rows(gold, rows, rows, types))
                status, detail = expect.judge(gold, case, rows, rows, types)
                self.assertTrue(detail["gold_equals_cube"])
                verdicts.append(detail.get("reason", status))
            self.assertEqual(audit.summary()["pairs"]["nonempty_match"], 4)
            self.assertEqual(verdicts, expected_verdicts)
