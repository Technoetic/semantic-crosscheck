import json
from datetime import date
from pathlib import Path
import tempfile
import unittest

import pgfixture
from semantic_crosscheck import measure_oracle as oracle, measure_oracle_stock
from semantic_crosscheck.result import StageError


EXAMPLE = pgfixture.ROOT / 'examples' / 'measure-verification'
D1, D2, D3 = (date(2026, 1, n) for n in (1, 2, 3))


class StockTest(unittest.TestCase):
    def answer(self, rows, **types):
        spec = oracle.load_spec(EXAMPLE / 'stock.json')
        def read(conn, table, columns, max_rows, *, time_column):
            self.assertEqual((set(columns), time_column), ({'item', 'qty', 'observed_on'}, 'observed_on'))
            return ({'item': 'text', 'qty': 'integer', 'observed_on': 'date'} | types,
                    [dict(item=k, observed_on=t, qty=v) for k, t, v in rows])
        return measure_oracle_stock.source('sxc_demo.example', spec, None, read)

    def test_latest_includes_cutoff_and_carries_an_earlier_entity_value(self):
        rows = [('A', D1, 5), ('B', D1, 3), ('A', D2, 7), ('C', D3, 100)]
        for values in (rows, list(reversed(rows)), [*rows, ('A', D1, 99)]):
            result = self.answer(values)
            self.assertEqual((result['value'], result['qualifying_rows'], result['entities_without_prior']), (10, 2, 1))
        self.assertIsNone(self.answer([('C', D3, 100)])['value'])

    def test_ambiguous_or_missing_input_never_produces_a_partial_balance(self):
        for rows, reason in [
                ([('A', D2, 7), ('A', D2, 7)], 'ambiguous_latest_stock'),
                ([('A', None, 7)], 'missing_stock_date'),
                ([(None, D2, 7)], 'invalid_stock_identity'),
                ([('A', D2, None), ('B', D1, 3)], 'missing_latest_stock_value')]:
            with self.subTest(reason=reason), self.assertRaises(oracle.NotRun) as exc:
                self.answer(rows)
            self.assertEqual(exc.exception.reason, reason)
        with self.assertRaises(oracle.NotRun):
            self.answer([], observed_on='timestamptz')

    def test_version_three_contract_is_closed(self):
        stock = json.loads((EXAMPLE / 'stock.json').read_text(encoding='utf8'))
        counts = json.loads((EXAMPLE / 'fact-counts.json').read_text(encoding='utf8'))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'spec.json'
            for invalid in [stock | {'schema_version': 1}, stock | {'group_by': 'item'},
                            stock | {'aggregation': 'count'}, stock | {'latest_by': stock['latest_by'] | {'day': 'qty'}},
                            counts | {'schema_version': 2}, counts | {'group_by': 'other'},
                            counts | {'column': 'qty'}, counts | {'aggregation': 'sum'}]:
                path.write_text(json.dumps(invalid), encoding='utf8')
                with self.assertRaises(StageError):
                    oracle.load_spec(path)
