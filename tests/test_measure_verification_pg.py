"""Full-stack cases use the shipped SQL, measure specs and the normal CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pgfixture
from semantic_crosscheck import config, cube_run, db
from test_measure_verification import EXAMPLE


ENABLED = bool(pgfixture.available() and shutil.which('node') and cube_run.installed(cube_run.cube_home()))


@unittest.skipUnless(ENABLED or os.getenv('SXC_TEST_FULLSTACK') == '1', 'requires disposable PostgreSQL and Cube')
class MeasureVerificationPgTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not ENABLED:
            raise RuntimeError('Full-stack measure verification requires PostgreSQL and the installed Cube adapter')
        cls.fx = pgfixture.PgFixture('sxc_t_measure_verification_' + str(os.getpid())).setup()
        cls.addClassCleanup(cls.fx.teardown)
        conn = db.connect('SXC_PG_OWNER_DSN')
        try:
            with db.write_tx(conn):
                conn.run((EXAMPLE / 'fixture.sql').read_text(encoding='utf8'))
        finally:
            conn.close()

    def test_cancelled_fanout_and_per_entity_stock(self):
        with tempfile.TemporaryDirectory() as out:
            args = ['--config', str(EXAMPLE / 'crosscheck.toml'), '--out', out, '--quiet']
            cmd = [sys.executable, str(pgfixture.SCRIPTS / 'sxc.py')]
            built = subprocess.run([*cmd, 'cube', *args], capture_output=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            # The production receipt deliberately omits amounts and identities. Confirm the
            # exact synthetic controls directly against Cube as well as checking the verdicts.
            with cube_run.serve(config.load(EXAMPLE / 'crosscheck.toml'), Path(out) / 'cube') as client:
                for name, expected in [('multiplied_sum', 0), ('stock_latest', 10),
                                       ('stock_history', 15), ('stock_last_day', 7)]:
                    member = 'm_' + name + '.value'
                    rows = client.load({'measures': [member]})
                    self.assertEqual([int(row[member]) for row in rows], [expected])
                for name, expected in [('once_count', 1), ('multiplied_count', 2)]:
                    value, key = 'm_' + name + '.value', 'm_' + name + '.key'
                    rows = client.load({'measures': [value], 'dimensions': [key]})
                    self.assertEqual(sorted((int(row[key]), int(row[value])) for row in rows),
                                     [(1, expected), (2, expected)])
            for name, member, status, diagnostics in (
                    ('cancelled-total', None, 'pass', {'contribution_counts_compared': False}),
                    ('fact-counts', None, 'fail', {'contribution_counts_compared': True, 'mismatched_groups': 2}),
                    ('fact-counts', 'm_once_count', 'pass', {'contribution_counts_compared': True, 'source_groups': 2}),
                    ('stock', None, 'pass', {'qualifying_rows': 2, 'entities_without_prior': 1}),
                    ('stock', 'm_stock_history', 'fail', {'reason': 'value_mismatch'}),
                    ('stock', 'm_stock_last_day', 'fail', {'reason': 'value_mismatch'})):
                with self.subTest(name=name, member=member):
                    spec = json.loads((EXAMPLE / (name + '.json')).read_text(encoding='utf8'))
                    if member:
                        for field, members in spec['cube_query'].items():
                            spec['cube_query'][field] = [member + '.' + m.split('.')[1] for m in members]
                    path = Path(out) / 'input.json'
                    path.write_text(json.dumps(spec), encoding='utf8')
                    proc = subprocess.run([*cmd, 'measure-oracle', *args, '--spec', str(path)], capture_output=True, timeout=300)
                    receipt = json.loads((Path(out) / 'measure_oracle' / 'result.json').read_text(encoding='utf8'))
                    self.assertEqual(receipt['status'], status, receipt)
                    self.assertEqual(proc.returncode, int(status == 'fail'))
                    detail = receipt['checks'][0]['detail']
                    self.assertEqual({k: detail[k] for k in diagnostics}, diagnostics)
                    self.assertNotIn('2026-01-02', json.dumps(receipt))
