"""Finite-domain integrity witnesses do not prove SQL query equivalence."""
import copy
import importlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pgfixture  # noqa: F401 - package path setup
from semantic_crosscheck import constraints
from semantic_crosscheck.result import StageError

try:
    witness = importlib.import_module('semantic_crosscheck.witness')
except ModuleNotFoundError:
    witness = None

HAS_Z3 = importlib.util.find_spec('z3') is not None


class _WitnessCase(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(witness, 'The bounded integrity witness generator must exist')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)

    def spec(self, tables=None):
        document = {'version': 1, 'tables': tables or {
            'part': {'columns': [{'name': 'part_id', 'type': 'text', 'values': [None, 'A', 'B']}],
                     'rows': [1, 1]}}}
        source = self.directory / 'spec.json'
        source.write_text(json.dumps(document), encoding='utf-8')
        return witness.load(source)

    def profile(self, spec, document):
        source = self.directory / 'profile.json'
        source.write_text(json.dumps(document), encoding='utf-8')
        return constraints.load(source, spec.schema)


class WitnessContractTest(_WitnessCase):
    def test_spec_hashes_bind_exact_declaration_and_typed_schema(self):
        spec = self.spec({'stock': {'columns': [
            {'name': 'qty', 'type': 'numeric(6,3)', 'values': ['0.0005', '0.00050', None]},
            {'name': 'day', 'type': 'date', 'values': ['2026-10-21']}], 'rows': [0, 2]}})
        self.assertEqual(spec.schema['stock'], (('qty', 'numeric(6,3)'), ('day', 'date')))
        witness.validate_fixture(spec, {'stock': [['.001', '2026-10-21']]})
        binding = witness.binding(spec, None)
        self.assertEqual(binding['mode'], 'constraint_witness')
        self.assertEqual(binding['spec_sha256'], spec.sha256)
        self.assertEqual(len(binding['schema_sha256']), 64)
        self.assertIsNone(binding['profile_sha256'])
        self.assertTrue(spec.unchanged())
        spec.source.write_bytes(spec.source.read_bytes() + b'\n')
        self.assertFalse(spec.unchanged())

    def test_replay_domain_validation_uses_stored_numeric_values_and_row_bounds(self):
        spec = self.spec({'stock': {'columns': [
            {'name': 'qty', 'type': 'numeric(6,3)', 'values': ['0.0005']}], 'rows': [1, 2]}})
        witness.validate_fixture(spec, {'stock': [['.00149']]})
        for fixture in ({'stock': []}, {'stock': [['.002']]}, {'stock': [['.001']] * 3},
                        {'stock': [[True]]}, {'other': [['.001']]}):
            with self.subTest(fixture=fixture), self.assertRaises(constraints.ConstraintViolation):
                witness.validate_fixture(spec, fixture)

    def test_profile_integrity_is_also_required_by_replay_validation(self):
        spec = self.spec()
        profile = self.profile(spec, {'version': 1, 'tables': {'part': {'primary_key': ['part_id']}}})
        with self.assertRaises(constraints.ConstraintViolation):
            witness.validate_fixture(spec, {'part': [[None]]}, profile)
        witness.validate_fixture(spec, {'part': [['A']]}, profile)
        self.assertEqual(witness.binding(spec, profile)['profile_sha256'], profile.sha256)

    def test_invalid_schema_domains_and_bounds_are_configuration_errors(self):
        base = {'version': 1, 'tables': {'part': {'columns': [
            {'name': 'part_id', 'type': 'text', 'values': ['A']}], 'rows': [1, 1]}}}
        invalid = [dict(base, version=True), dict(base, sql='SELECT 1'), dict(base, tables={})]
        mutations = [
            ('rows', [-1, 1]), ('rows', [2, 1]), ('rows', [0, 5]), ('rows', [False, 1]),
            ('rows', 1), ('columns', []),
            ('columns', [{'name': 'part_id', 'type': 'integer', 'values': [True]}]),
            ('columns', [{'name': 'part_id', 'type': 'text', 'values': []}]),
            ('columns', [{'name': 'part_id', 'type': 'text', 'values': list('123456789')}]),
            ('columns', [{'name': 'part_id', 'type': 'numeric(0,0)', 'values': ['0']}]),
            ('columns', [{'name': 'part_id', 'type': 'numeric(2,3)', 'values': ['0']}]),
            ('columns', [{'name': 'part_id', 'type': 'numeric(39,0)', 'values': ['0']}]),
            ('columns', [{'name': 'part_id', 'type': 'numeric(2,1)', 'values': ['9.99']}]),
            ('columns', [{'name': 'part_id', 'type': 'text; SELECT 1', 'values': ['A']}]),
            ('columns', [{'name': 'part_id;', 'type': 'text', 'values': ['A']}]),
            ('columns', [{'name': 'part_id', 'type': 'date', 'values': ['2026-02-30']}]),
            ('columns', [{'name': 'part_id', 'type': 'text', 'values': ['A'], 'sql': '1'}]),
            ('columns', [{'name': 'part_id', 'type': 'text', 'values': ['A']}] * 2),
        ]
        for field, value in mutations:
            document = copy.deepcopy(base)
            document['tables']['part'][field] = value
            invalid.append(document)
        invalid.append({'version': 1, 'tables': {'part;': base['tables']['part']}})
        invalid.append({'version': 1, 'tables': {'sxc_candidate': base['tables']['part']}})
        invalid.append({'version': 1, 'tables': {f'part_{n}': base['tables']['part'] for n in range(5)}})
        wide = {'columns': [{'name': f'c_{n}', 'type': 'text', 'values': ['A']} for n in range(8)],
                'rows': [4, 4]}
        invalid.append({'version': 1, 'tables': {f'part_{n}': wide for n in range(3)}})
        source = self.directory / 'invalid.json'
        for document in invalid:
            with self.subTest(document=document):
                source.write_text(json.dumps(document), encoding='utf-8')
                with self.assertRaises(StageError):
                    witness.load(source)

    def test_strict_json_duplicate_keys_nonfinite_and_file_limits(self):
        source = self.directory / 'invalid.json'
        for raw in ('{"version":1,"version":1,"tables":{}}',
                    '{"version":1,"tables":{"part":{"columns":NaN,"rows":[0,1]}}}',
                    ' ' * (256 * 1024 + 1)):
            with self.subTest(raw_length=len(raw)):
                source.write_text(raw, encoding='utf-8')
                with self.assertRaises(StageError):
                    witness.load(source)

    def test_missing_optional_solver_is_explicit_and_has_no_fixtures(self):
        spec = self.spec()
        with patch('semantic_crosscheck.witness.importlib.import_module', side_effect=ModuleNotFoundError):
            generated = witness.generate(spec, None, 2, 1000)
        self.assertEqual(generated.fixtures, ())
        self.assertEqual(generated.reason, 'solver_unavailable')
        self.assertEqual(generated.solver_checks, 0)

    def test_changed_declarations_never_emit_a_stale_fixture(self):
        spec = self.spec()
        spec.source.write_bytes(spec.source.read_bytes() + b'\n')
        self.assertEqual(witness.generate(spec, None, 2, 1000).reason, 'spec_changed')
        spec = self.spec()
        profile = self.profile(spec, {'version': 1, 'tables': {}})
        profile.source.write_bytes(profile.source.read_bytes() + b'\n')
        self.assertEqual(witness.generate(spec, profile, 2, 1000).reason, 'profile_changed')

    def test_generation_limits_are_checked_even_without_optional_solver(self):
        spec = self.spec()
        for maximum, timeout in ((0, 1000), (1001, 1000), (True, 1000), (2, 0), (2, True)):
            with self.subTest(maximum=maximum, timeout=timeout), self.assertRaises(StageError):
                witness.generate(spec, None, maximum, timeout)
        with self.assertRaises(StageError):
            witness.generate(spec, None, 2, 1000, row_symmetry_breaking=1)


@unittest.skipUnless(HAS_Z3, 'optional z3-solver is not installed')
class WitnessSolverTest(_WitnessCase):
    def test_models_are_distinct_deterministic_and_never_claim_query_proof(self):
        spec = self.spec()
        first = witness.generate(spec, None, 10, 5000)
        second = witness.generate(spec, None, 10, 5000)
        self.assertEqual(first.fixtures, ({'part': [[None]]}, {'part': [['A']]}, {'part': [['B']]}))
        self.assertEqual(first.fixtures, second.fixtures)
        self.assertEqual(first.reason, 'space_exhausted')
        limited = witness.generate(spec, None, 2, 5000)
        self.assertEqual(limited.fixtures, first.fixtures[:2])
        self.assertEqual(limited.reason, 'example_limit')

    def test_row_count_range_has_one_empty_fixture_and_no_inactive_cell_duplicates(self):
        spec = self.spec({'part': {'columns': [
            {'name': 'part_id', 'type': 'text', 'values': ['A', 'B']}], 'rows': [0, 1]}})
        generated = witness.generate(spec, None, 10, 5000)
        self.assertEqual(generated.fixtures, ({'part': []}, {'part': [['A']]}, {'part': [['B']]}))
        self.assertEqual(generated.reason, 'space_exhausted')

    def test_impossible_primary_key_is_bounded_unsat_and_null_unique_is_allowed(self):
        spec = self.spec({'part': {'columns': [
            {'name': 'part_id', 'type': 'text', 'values': [None, 'A']}], 'rows': [2, 2]}})
        profile = self.profile(spec, {'version': 1, 'tables': {'part': {'primary_key': ['part_id']}}})
        generated = witness.generate(spec, profile, 10, 5000)
        self.assertEqual((generated.fixtures, generated.reason), ((), 'unsatisfiable'))
        profile = self.profile(spec, {'version': 1, 'tables': {'part': {'unique': [['part_id']]}}})
        canonical = witness.generate(spec, profile, 10, 5000)
        self.assertEqual(canonical.fixtures, ({'part': [[None], [None]]}, {'part': [[None], ['A']]}))
        ordered = witness.generate(spec, profile, 10, 5000, row_symmetry_breaking=False)
        self.assertEqual(ordered.fixtures, ({'part': [[None], [None]]}, {'part': [[None], ['A']]},
                                            {'part': [['A'], [None]]}))

    def test_row_symmetry_breaking_eliminates_bag_permutations_and_preserves_multiset_completeness(self):
        # 4-row primary key over 4 distinct values: 4! = 24 bag-isomorphic row orders collapse to 1 canonical fixture.
        spec_pk = self.spec({'part': {'columns': [
            {'name': 'part_id', 'type': 'integer', 'values': [1, 2, 3, 4]}], 'rows': [4, 4]}})
        profile_pk = self.profile(spec_pk, {'version': 1, 'tables': {'part': {'primary_key': ['part_id']}}})
        broken = witness.generate(spec_pk, profile_pk, 64, 5000, row_symmetry_breaking=True)
        unbroken = witness.generate(spec_pk, profile_pk, 64, 5000, row_symmetry_breaking=False)
        self.assertEqual(broken.reason, 'space_exhausted')
        self.assertEqual(unbroken.reason, 'space_exhausted')
        self.assertEqual(broken.fixtures, ({'part': [[1], [2], [3], [4]]},))
        self.assertEqual(len(unbroken.fixtures), 24)
        self.assertLess(broken.solver_checks, unbroken.solver_checks)

        # Multi-column table allowing duplicate rows: canonical bags equal exact set of sorted multisets.
        spec_bag = self.spec({'stock': {'columns': [
            {'name': 'a', 'type': 'integer', 'values': [0, 1]},
            {'name': 'b', 'type': 'text', 'values': [None, 'X']}], 'rows': [0, 2]}})
        sym_bag = witness.generate(spec_bag, None, 64, 5000, row_symmetry_breaking=True)
        raw_bag = witness.generate(spec_bag, None, 64, 5000, row_symmetry_breaking=False)
        self.assertEqual(sym_bag.reason, 'space_exhausted')
        self.assertEqual(raw_bag.reason, 'space_exhausted')
        self.assertLess(len(sym_bag.fixtures), len(raw_bag.fixtures))

        def canonical_bag(fixture):
            rows = fixture['stock']
            return tuple(sorted(
                (r[0], -1 if r[1] is None else 0) for r in rows
            ))

        self.assertEqual({canonical_bag(f) for f in sym_bag.fixtures}, {canonical_bag(f) for f in raw_bag.fixtures})
        self.assertEqual(len(sym_bag.fixtures), len({canonical_bag(f) for f in sym_bag.fixtures}))
        with self.assertRaises(StageError):
            witness.generate(spec_bag, None, 4, 1000, row_symmetry_breaking=1)

    def test_numeric_cast_dedup_and_sql_check_unknown(self):
        spec = self.spec({'stock': {'columns': [
            {'name': 'qty', 'type': 'numeric(6,3)', 'values': ['0.00049', '0.0005', '0.00050', None]}],
            'rows': [1, 1]}})
        profile = self.profile(spec, {'version': 1, 'tables': {}, 'checks': [
            {'table': 'stock', 'column': 'qty', 'op': 'gt', 'value': '0.0001'}]})
        generated = witness.generate(spec, profile, 10, 5000)
        self.assertEqual(generated.fixtures, ({'stock': [['0.001']]}, {'stock': [[None]]}))
        profile = self.profile(spec, {'version': 1, 'tables': {'stock': {'not_null': ['qty']}}, 'checks': [
            {'table': 'stock', 'column': 'qty', 'op': 'gt', 'value': '0.0001'}]})
        self.assertEqual(witness.generate(spec, profile, 10, 5000).fixtures, ({'stock': [['0.001']]},))

    def test_foreign_keys_link_domain_values_instead_of_unrelated_domain_indices(self):
        spec = self.spec({
            'part': {'columns': [{'name': 'part_id', 'type': 'text', 'values': ['A', 'B']}], 'rows': [1, 1]},
            'stock': {'columns': [{'name': 'part_id', 'type': 'text', 'values': ['B']}], 'rows': [1, 1]}})
        profile = self.profile(spec, {'version': 1, 'tables': {'part': {'primary_key': ['part_id']}},
                                     'foreign_keys': [{'table': 'stock', 'columns': ['part_id'],
                                                       'references': {'table': 'part', 'columns': ['part_id']}}]})
        self.assertEqual(witness.generate(spec, profile, 10, 5000).fixtures,
                         ({'part': [['B']], 'stock': [['B']]},))

    def test_composite_foreign_key_match_simple_and_no_parent_orphans(self):
        tables = {
            'part': {'columns': [{'name': 'part_id', 'type': 'text', 'values': ['A']},
                                 {'name': 'unit', 'type': 'text', 'values': ['ea']}], 'rows': [0, 0]},
            'stock': {'columns': [{'name': 'part_id', 'type': 'text', 'values': ['A']},
                                  {'name': 'unit', 'type': 'text', 'values': [None, 'ea']}], 'rows': [1, 1]}}
        spec = self.spec(tables)
        profile = self.profile(spec, {'version': 1, 'tables': {'part': {'unique': [['part_id', 'unit']]}},
                                     'foreign_keys': [{'table': 'stock', 'columns': ['part_id', 'unit'],
                                                       'references': {'table': 'part', 'columns': ['part_id', 'unit']}}]})
        self.assertEqual(witness.generate(spec, profile, 10, 5000).fixtures,
                         ({'part': [], 'stock': [['A', None]]},))

    def test_all_check_operators_and_dates_share_existing_cast_rules(self):
        for operation, literal, wanted in [
            ('eq', 2, [2]), ('ne', 2, [1, 3]), ('lt', 2, [1]), ('le', 2, [1, 2]),
            ('gt', 2, [3]), ('ge', 2, [2, 3]), ('in', [1, 3], [1, 3])]:
            with self.subTest(operation=operation):
                spec = self.spec({'part': {'columns': [
                    {'name': 'part_id', 'type': 'integer', 'values': [1, 2, 3]}], 'rows': [1, 1]}})
                profile = self.profile(spec, {'version': 1, 'tables': {}, 'checks': [
                    {'table': 'part', 'column': 'part_id', 'op': operation, 'value': literal}]})
                self.assertEqual(witness.generate(spec, profile, 10, 5000).fixtures,
                                 tuple({'part': [[value]]} for value in wanted))
        spec = self.spec({'sales_order': {'columns': [
            {'name': 'day', 'type': 'date', 'values': ['2026-10-20', '2026-10-21']}], 'rows': [1, 1]}})
        profile = self.profile(spec, {'version': 1, 'tables': {}, 'checks': [
            {'table': 'sales_order', 'column': 'day', 'op': 'ge', 'value': '2026-10-21'}]})
        self.assertEqual(witness.generate(spec, profile, 10, 5000).fixtures,
                         ({'sales_order': [['2026-10-21']]},))

    def test_model_integrity_is_revalidated_before_emission(self):
        spec = self.spec()
        with patch.object(witness, 'validate_fixture', side_effect=constraints.ConstraintViolation('invalid')):
            generated = witness.generate(spec, None, 2, 5000)
        self.assertEqual((generated.fixtures, generated.reason), ((), 'model_validation_failed'))

    def test_elapsed_budget_is_explicit_and_emits_no_unchecked_model(self):
        spec = self.spec()
        with patch('semantic_crosscheck.witness.time.perf_counter', side_effect=[0, 100, 100, 100]):
            generated = witness.generate(spec, None, 2, 1)
        self.assertEqual((generated.fixtures, generated.reason), ((), 'solver_timeout'))

    def test_solver_unknown_never_leaks_an_unchecked_model_or_a_success_reason(self):
        spec = self.spec()
        z3 = importlib.import_module('z3')
        with patch.object(z3.Solver, 'check', return_value=z3.unknown), \
             patch.object(z3.Solver, 'reason_unknown', return_value='incomplete'):
            generated = witness.generate(spec, None, 2, 5000)
        self.assertEqual((generated.fixtures, generated.reason), ((), 'solver_unknown'))
        self.assertEqual(generated.solver_checks, 1)

    def test_profile_change_while_generating_discards_all_models(self):
        spec = self.spec()
        profile = self.profile(spec, {'version': 1, 'tables': {}})
        original_validate = witness.validate_fixture

        def validate_and_change(*args):
            original_validate(*args)
            profile.source.write_bytes(profile.source.read_bytes() + b'\n')

        with patch.object(witness, 'validate_fixture', side_effect=validate_and_change):
            generated = witness.generate(spec, profile, 2, 5000)
        self.assertEqual((generated.fixtures, generated.reason), ((), 'profile_changed'))

    def test_constraint_compilation_stops_at_the_same_wall_clock_budget(self):
        spec = self.spec({'part': {'columns': [
            {'name': 'part_id', 'type': 'integer', 'values': list(range(8))}], 'rows': [4, 4]}})
        profile = self.profile(spec, {'version': 1, 'tables': {}, 'checks': [
            {'table': 'part', 'column': 'part_id', 'op': 'ge', 'value': 0}] * 128})
        elapsed = [0]
        original_matches = witness._matches

        def timed_comparison(*args):
            elapsed[0] += .01
            return original_matches(*args)

        with patch('semantic_crosscheck.witness.time.perf_counter', side_effect=lambda: elapsed[0]), \
             patch.object(witness, '_matches', side_effect=timed_comparison):
            generated = witness.generate(spec, profile, 2, 50)
        self.assertEqual((generated.fixtures, generated.reason), ((), 'solver_timeout'))
        self.assertLessEqual(elapsed[0], .081, 'compilation continued after a completed rule exhausted its budget')

    def test_boolean_columns_unique_nulls_not_distinct_and_two_column_checks(self):
        # 1. Boolean columns + boolean literal & 2-column equality CHECKs.
        bool_spec = self.spec({'flags': {'columns': [
            {'name': 'active', 'type': 'boolean', 'values': [None, False, True]},
            {'name': 'verified', 'type': 'boolean', 'values': [False, True]}], 'rows': [1, 1]}})
        witness.validate_fixture(bool_spec, {'flags': [[True, False]]})
        with self.assertRaises(constraints.ConstraintViolation):
            witness.validate_fixture(bool_spec, {'flags': [[1, False]]})
        bool_profile = self.profile(bool_spec, {
            'version': 1, 'tables': {'flags': {'not_null': ['active']}},
            'checks': [
                {'table': 'flags', 'column': 'active', 'op': 'eq', 'other_column': 'verified'},
                {'table': 'flags', 'column': 'active', 'op': 'eq', 'value': True},
            ],
        })
        bool_gen = witness.generate(bool_spec, bool_profile, 10, 5000)
        self.assertEqual(bool_gen.fixtures, ({'flags': [[True, True]]},))
        self.assertEqual(bool_gen.reason, 'space_exhausted')

        # Ordered boolean CHECKs and incompatible 2-column CHECK types are refused at load time.
        for bad_check in (
            {'table': 'flags', 'column': 'active', 'op': 'lt', 'value': True},
            {'table': 'flags', 'column': 'active', 'op': 'le', 'other_column': 'verified'},
            {'table': 'flags', 'column': 'active', 'op': 'in', 'other_column': 'verified'},
            {'table': 'flags', 'column': 'active', 'op': 'eq', 'value': True, 'other_column': 'verified'},
        ):
            with self.subTest(bad_check=bad_check), self.assertRaises(StageError):
                self.profile(bool_spec, {'version': 1, 'tables': {}, 'checks': [bad_check]})

        # 2. UNIQUE NULLS NOT DISTINCT forbids duplicate NULLs (single & composite) while allowing distinct partial NULLs.
        nnd_spec = self.spec({'t': {'columns': [
            {'name': 'k', 'type': 'text', 'values': [None, 'A']}], 'rows': [2, 2]}})
        nnd_profile = self.profile(nnd_spec, {'version': 1, 'tables': {
            't': {'unique': [{'columns': ['k'], 'nulls_not_distinct': True}]}}})
        nnd_gen = witness.generate(nnd_spec, nnd_profile, 10, 5000)
        # Only ([None], ['A']) survives; ([None], [None]) is excluded by NULLS NOT DISTINCT.
        self.assertEqual(nnd_gen.fixtures, ({'t': [[None], ['A']]},))
        with self.assertRaises(constraints.ConstraintViolation):
            witness.validate_fixture(nnd_spec, {'t': [[None], [None]]}, nnd_profile)

        # Composite UNIQUE NULLS NOT DISTINCT: (1, None) & (2, None) allowed; (1, None) & (1, None) forbidden.
        comp_spec = self.spec({'t': {'columns': [
            {'name': 'a', 'type': 'integer', 'values': [1, 2]},
            {'name': 'b', 'type': 'text', 'values': [None]}], 'rows': [2, 2]}})
        comp_nnd = self.profile(comp_spec, {'version': 1, 'tables': {
            't': {'unique': [{'columns': ['a', 'b'], 'nulls_not_distinct': True}]}}})
        comp_gen = witness.generate(comp_spec, comp_nnd, 10, 5000)
        self.assertEqual(comp_gen.fixtures, ({'t': [[1, None], [2, None]]},))
        with self.assertRaises(constraints.ConstraintViolation):
            witness.validate_fixture(comp_spec, {'t': [[1, None], [1, None]]}, comp_nnd)

        # Non-boolean nulls_not_distinct flag fails closed.
        with self.assertRaises(StageError):
            self.profile(nnd_spec, {'version': 1, 'tables': {'t': {'unique': [{'columns': ['k'], 'nulls_not_distinct': 1}]}}})

        # 3. Two-column relational CHECK (start_date <= end_date) with SQL 3-valued NULL handling.
        date_spec = self.spec({'window': {'columns': [
            {'name': 'start_date', 'type': 'date', 'values': [None, '2026-01-01', '2026-01-10']},
            {'name': 'end_date', 'type': 'date', 'values': ['2026-01-01', '2026-01-05']}], 'rows': [1, 1]}})
        date_profile = self.profile(date_spec, {'version': 1, 'tables': {}, 'checks': [
            {'table': 'window', 'column': 'start_date', 'op': 'le', 'other_column': 'end_date'}]})
        date_gen = witness.generate(date_spec, date_profile, 20, 5000)
        self.assertEqual(date_gen.reason, 'space_exhausted')
        # Invalid rows (2026-01-10 > 2026-01-01 or 2026-01-05) are excluded; NULL start_date passes (SQL UNKNOWN).
        self.assertEqual(date_gen.fixtures, (
            {'window': [[None, '2026-01-01']]},
            {'window': [[None, '2026-01-05']]},
            {'window': [['2026-01-01', '2026-01-01']]},
            {'window': [['2026-01-01', '2026-01-05']]},
        ))
        with self.assertRaises(constraints.ConstraintViolation):
            witness.validate_fixture(date_spec, {'window': [['2026-01-10', '2026-01-05']]}, date_profile)

        # Cross-precision numeric 2-column CHECK (qty_open <= qty_total) works; mismatched types fail.
        num_spec = self.spec({'ord': {'columns': [
            {'name': 'qty_open', 'type': 'numeric(10,2)', 'values': ['1.00', '5.00']},
            {'name': 'qty_total', 'type': 'numeric(12,3)', 'values': ['3.000']},
            {'name': 'code', 'type': 'text', 'values': ['A']}], 'rows': [1, 1]}})
        num_profile = self.profile(num_spec, {'version': 1, 'tables': {}, 'checks': [
            {'table': 'ord', 'column': 'qty_open', 'op': 'le', 'other_column': 'qty_total'}]})
        self.assertEqual(witness.generate(num_spec, num_profile, 10, 5000).fixtures,
                         ({'ord': [['1.00', '3.000', 'A']]},))
        with self.assertRaises(StageError):
            self.profile(num_spec, {'version': 1, 'tables': {}, 'checks': [
                {'table': 'ord', 'column': 'qty_open', 'op': 'le', 'other_column': 'code'}]})


if __name__ == '__main__':
    unittest.main()
