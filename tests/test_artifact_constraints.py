"""Constraint checks use arbitrary fields and fresh data, never benchmark answers."""
import json
import importlib
import tempfile
import time
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.artifact_constraints import ArtifactConstraints
from helpers.action_observation import ActionObservationGuard


class Constraints(unittest.TestCase):
    def source(self, text, page_size=100):
        lines = text.splitlines(keepends=True)
        def runner(name, args):
            offset = int(args.get('offset', 0))
            end = min(offset+page_size, len(lines))
            return json.dumps({'path': args['path'], 'content': ''.join(lines[offset:end]),
                               'next_offset': end if end < len(lines) else None})
        return runner

    def test_arbitrary_record_key_sort(self):
        validator = ArtifactConstraints('Save an array of records sorted by handle.')
        self.assertTrue(validator.validate('[{"handle":"zeta"},{"handle":"alpha"}]'))
        self.assertEqual(validator.validate('[{"handle":"alpha"},{"handle":"zeta"}]'), [])

    def test_nested_string_array_sort_and_named_scope(self):
        validator = ArtifactConstraints('Sort tags alphabetically; preserve chronology.')
        self.assertTrue(validator.validate('{"tags":["z","a"],"chronology":["z","a"]}'))
        self.assertEqual(validator.validate('{"tags":["a","z"],"chronology":["z","a"]}'), [])

    def test_unique_unqualified_array_and_descending(self):
        self.assertTrue(ArtifactConstraints('Save the sorted filenames.').validate('{"files":["z","a"]}'))
        self.assertEqual(ArtifactConstraints('Save the sorted filenames.').validate('{"files":["a","z"]}'), [])
        validator = ArtifactConstraints('Save the records sorted by priority descending.')
        self.assertEqual(validator.validate('[{"priority":8},{"priority":3}]'), [])

    def test_ambiguous_arrays_are_not_guessed(self):
        validator = ArtifactConstraints('Save a sorted array.')
        self.assertEqual(validator.validate('{"first":["z","a"],"second":["z","a"]}'), [])

    def test_decimal_column_sum_on_paginated_unseen_data(self):
        validator = ArtifactConstraints('Save net (sum of charge) as a number.')
        runner = self.source('key,charge\nx,0.1\ny,0.2\nz,-0.05\n', page_size=2)
        self.assertEqual(validator.validate('{"net":0.25}', ['arbitrary.csv'], runner), [])
        errors = validator.validate('{"net":0.3}', ['arbitrary.csv'], runner)
        self.assertIn('0.25', errors[0])

    def test_duplicate_pages_are_valid_when_offsets_advance(self):
        validator = ArtifactConstraints('Save amount (sum of delta).')
        runner = self.source('delta\n2\n2\n2\n2\n', page_size=1)
        self.assertEqual(validator.validate('{"amount":8}', ['duplicates.csv'], runner), [])

    def test_high_precision_decimal_sum(self):
        validator = ArtifactConstraints('Save total (sum of quantity).')
        runner = self.source('quantity\n100000000000000000000000000001\n2\n')
        self.assertEqual(validator.validate('{"total":100000000000000000000000000003}', ['large.csv'], runner), [])

    def test_sum_of_row_products_uses_arbitrary_columns_and_decimals(self):
        validator = ArtifactConstraints('Compute each row as units times cost; save output.json with numeric grand_total.')
        runner = self.source('units,cost\n3,0.10\n2,0.45\n', page_size=2)
        self.assertEqual(validator.validate('{"grand_total":1.2}', ['new-input.csv'], runner), [])
        self.assertTrue(validator.validate('{"grand_total":1.3}', ['new-input.csv'], runner))

    def test_explicit_product_mapping(self):
        validator = ArtifactConstraints('Save net (sum of amount times rate).')
        runner = self.source('amount,rate\n5,3\n-2,4\n')
        self.assertEqual(validator.validate('{"net":7}', ['new.csv'], runner), [])

    def test_failed_missing_and_ambiguous_sources_never_certify_sums(self):
        validator = ArtifactConstraints('Save net (sum of charge).')
        self.assertTrue(validator.validate('{"net":1}', [], None))
        self.assertTrue(validator.validate('{"net":1}', ['source.csv'], lambda *a: 'Error: timed out'))
        self.assertTrue(validator.validate('{"net":1}', ['one.csv', 'two.csv'], self.source('charge\n1\n')))
        def raises(*args):
            raise RuntimeError('reader unavailable')
        self.assertTrue(validator.validate('{"net":1}', ['source.csv'], raises))

    def test_ignored_offset_and_non_finite_values_are_rejected(self):
        validator = ArtifactConstraints('Save result (sum of measured).')
        runner = lambda *a: json.dumps({'path': 'source.csv', 'content': 'measured\n1\n', 'next_offset': 2})
        self.assertTrue(validator.validate('{"result":1}', ['source.csv'], runner))
        self.assertTrue(validator.validate('{"result":1}', ['source.csv'], self.source('measured\nNaN\n')))

    def test_no_contract_is_inferred_from_informational_prose(self):
        validator = ArtifactConstraints('Explain sorting and mathematical sums.')
        self.assertFalse(validator.sort_requested)
        self.assertEqual(validator.sums, [])

    def test_negated_sort_and_sort_filename_are_not_requirements(self):
        for query in ['Do not sort the entries; preserve order.', "Don't sort by handle.",
                      'Read sort.json and preserve the existing order.']:
            self.assertFalse(ArtifactConstraints(query).sort_requested)

    def test_sort_direction_is_scoped_to_the_requested_array(self):
        validator = ArtifactConstraints('Sort tags ascending; keep history in descending order.')
        self.assertEqual(validator.validate('{"tags":["a","z"],"history":["z","a"]}'), [])

    def test_semantic_failure_survives_readback_until_real_repair(self):
        guard = ActionObservationGuard()
        guard.install([{'role': 'user', 'content': 'Save records sorted by handle.'}])
        wrong = '[{"handle":"z"},{"handle":"a"}]'
        call = ('file_management', {'action': 'write', 'path': 'items.json', 'content': wrong})
        feedback = guard.observe([call], ['OK'], lambda *a: wrong)
        self.assertIn('Sort constraint failed', feedback)
        self.assertTrue(guard.pending)
        guard.observe([('file_management', {'action': 'read', 'path': 'items.json'})], [wrong], lambda *a: wrong)
        self.assertTrue(guard.pending)
        correct = '[{"handle":"a"},{"handle":"z"}]'
        call[1]['content'] = correct
        guard.observe([call], ['OK'], lambda *a: correct)
        self.assertFalse(guard.pending)


class SemanticApiIntegration(unittest.TestCase):
    def test_wrong_order_and_premature_completion_are_repaired_in_both_modes(self):
        T = importlib.import_module('test_action_observation')
        for streaming in (False, True):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root/'source.json').write_text('[{"handle":"z"},{"handle":"a"}]')
                sandbox = T.E.FileSandbox(root, time.monotonic()+10)
                wrong = '[{"handle":"z"},{"handle":"a"}]'
                right = '[{"handle":"a"},{"handle":"z"}]'
                replies = [T.block(action='read', path='source.json'),
                           T.block(action='write', path='output.json', content=wrong), 'All done!',
                           T.block(action='write', path='output.json', content=right), 'Saved the sorted results.']
                reply = T.ApiObservationIntegration().run_turn(replies, sandbox.execute, streaming,
                    query='Read source.json. Save output.json as records sorted by handle.')
                self.assertEqual(json.loads((root/'output.json').read_text()), json.loads(right))
                self.assertEqual(reply, 'Saved the sorted results.')

    def test_csv_sum_is_recomputed_and_repaired_in_both_modes(self):
        T = importlib.import_module('test_action_observation')
        for streaming in (False, True):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root/'ledger.csv').write_text('units\n3\n5\n4\n')
                sandbox = T.E.FileSandbox(root, time.monotonic()+10)
                replies = [T.block(action='read', path='ledger.csv'),
                           T.block(action='write', path='output.json', content='{"net":7}'),
                           T.block(action='write', path='output.json', content='{"net":12}'), 'Saved the verified total.']
                reply = T.ApiObservationIntegration().run_turn(replies, sandbox.execute, streaming,
                    query='Read ledger.csv. Save output.json with net (sum of units).')
                self.assertEqual(json.loads((root/'output.json').read_text()), {'net': 12})
                self.assertEqual(reply, 'Saved the verified total.')


if __name__ == '__main__':
    unittest.main()
