import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from decision_memory.client import Config
from decision_memory.judge_run import execute_run
from decision_memory.sources import make_sample
from decision_memory.storage import read_json, result_digest, validate_saved
from http_fixture import completion, model_server
from test_grounded import reviewed


UNSTATED = {'text': '未说明', 'evidence': []}


def field(text, source):
    return {'text': text, 'evidence': [source]}


def item(text, source):
    return {'conclusion': field(text, source), 'reason': UNSTATED, 'boundary': UNSTATED}


def edit(op, identity, fields=None, *, cause='evidence', related=None):
    return {'op': op, 'id': identity, 'fields': fields or {}, 'cause': cause, 'related': related,
            'witnesses': ['A00001'], 'notes': 'Verify the action scope.'}


class EvidenceReconcileTests(unittest.TestCase):
    def setUp(self):
        self.sample = make_sample('User: Keep the original paint process.',
                                  'Only inspect cleared items before collection.\n'
                                  'The reject bin is checked before transport.\n'
                                  'A failed inspection blocks collection.', 'design')
        self.base = {'items': [item('Inspect cleared items before collection.', 'A00001'),
                               item('A failed inspection blocks collection.', 'A00003')], 'open_questions': []}
        self.sweep = {'items': [item('The reject bin is checked before transport.', 'A00002')], 'open_questions': []}

    def apply(self, edits):
        from decision_memory.evidence_reconcile import project_edits

        return project_edits(self.sample, self.base, self.sweep, {'edits': edits})

    def test_revisions_keep_untouched_fields_and_untouched_items(self):
        revised, audit = self.apply([edit('revise', 'B001', {'boundary': field('Cleared items only.', 'A00001')}),
                                     edit('add', 'S001')])
        self.assertEqual([v['conclusion']['text'] for v in revised['items']],
                         [v['conclusion']['text'] for v in self.base['items'] + self.sweep['items']])
        self.assertEqual(revised['items'][0]['boundary']['text'], 'Cleared items only.')
        self.assertEqual([row['id'] for row in audit['applied']], ['B001', 'S001'])

    def test_invalid_field_or_duplicate_addition_does_not_displace_base(self):
        self.sweep['items'].append(self.base['items'][0])
        revised, audit = self.apply([edit('revise', 'B001', {'boundary': field('Fails in 45 minutes.', 'D00999')}),
                                     edit('add', 'S002')])
        self.assertEqual([v['conclusion']['text'] for v in revised['items']],
                         [v['conclusion']['text'] for v in self.base['items']])
        self.assertEqual([row['id'] for row in audit['skipped']], ['B001', 'S002'])

    def test_duplicate_drop_requires_a_kept_item(self):
        revised, audit = self.apply([edit('drop', 'B001', cause='duplicate', related='S001')])
        self.assertEqual(len(revised['items']), 2)
        self.assertEqual(audit['skipped'][0]['id'], 'B001')

    def test_drop_refuses_unrelated_evidence(self):
        revised, audit = self.apply([edit('drop', 'B002', cause='one_off')])
        self.assertEqual(len(revised['items']), 2)
        self.assertEqual(audit['skipped'][0]['id'], 'B002')

    def test_archived_unstated_punctuation_replays(self):
        self.base['items'][0]['reason'] = {'text': '未说明。', 'evidence': []}
        revised, _ = self.apply([])
        self.assertEqual(revised['items'][0]['reason']['text'], '未说明')
        self.assertEqual(revised['items'][0]['reason']['protocol_normalization']['original_text'], '未说明。')

    def test_malformed_edit_preserves_a_valid_sibling_operation(self):
        revised, audit = self.apply([edit('add', 'S001'), {'id': 'B001', 'op': 'revise'}])
        self.assertEqual(len(revised['items']), 3)
        self.assertEqual(audit['skipped'][0]['id'], 'B001')

    def test_normalized_duplicate_addition_preserves_base(self):
        self.sweep['items'] = [{**self.base['items'][0], 'reason': {'text': '未说明。', 'evidence': []}}]
        revised, audit = self.apply([edit('add', 'S001')])
        self.assertEqual(len(revised['items']), 2)
        self.assertEqual(audit['skipped'][0]['id'], 'S001')

    def test_candidate_questions_are_audited_without_overwriting_existing_questions(self):
        self.sweep['open_questions'] = [field('Is the bin used on holidays?', 'A00002')]
        revised, audit = self.apply([edit('add', 'S001')])
        self.assertEqual(len(revised['items']), 3)
        self.assertEqual(revised['open_questions'], [])
        self.assertEqual(audit['sweep']['open_questions'], self.sweep['open_questions'])

    def test_dropped_baseline_still_needs_valid_original_evidence(self):
        self.base['items'][0]['conclusion']['evidence'].append('A00999')
        with self.assertRaisesRegex(ValueError, '来源编号不存在'):
            self.apply([edit('drop', 'B001', cause='one_off')])

    def test_normal_run_uses_source_only_sweep_and_replays_published_edits(self):
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / 'out'
            plan = {'edits': [edit('add', 'S001')]}
            with model_server([(200, completion(reply)) for reply in (self.base, reviewed(self.base), self.sweep, plan)]) \
                    as (endpoint, requests):
                config = Config(endpoint=endpoint, model='fixture', api_key_env='', grounded_strategy='evidence-reconcile')
                report = execute_run([self.sample], config, output, max_http_attempts=4)
            self.assertEqual(report['status'], 'completed')
            self.assertEqual(len(requests), 4)
            self.assertEqual(json.loads(requests[2]['messages'][1]['content'])['input_scope'], 'stage')
            self.assertNotIn('已发布条目', requests[2]['messages'][1]['content'])
            self.assertIn('已发布条目', requests[3]['messages'][1]['content'])
            result = read_json(output / 'samples/001/result.json')
            self.assertEqual(len(result['items']), 3)
            self.assertEqual(validate_saved(result, self.sample), result)
            result['evidence_reconcile']['retained'] = ['B999']
            result['result_digest'] = result_digest(result)
            with self.assertRaisesRegex(ValueError, '原始操作不一致'):
                validate_saved(result, self.sample)

    def test_unusable_supplement_preserves_baseline_and_reports_pending(self):
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / 'out'
            replies = (self.base, reviewed(self.base), {'unexpected': True})
            with model_server([(200, completion(reply)) for reply in replies]) as (endpoint, requests):
                config = Config(endpoint=endpoint, model='fixture', api_key_env='', grounded_strategy='evidence-reconcile')
                report = execute_run([self.sample], config, output, max_http_attempts=4)
            self.assertEqual(report['status'], 'completed_with_review')
            self.assertEqual(len(requests), 3)
            result = read_json(output / 'samples/001/result.json')
            self.assertEqual(len(result['items']), 2)
            self.assertTrue(result['reconcile_fallback'])
            self.assertEqual(validate_saved(result, self.sample), result)

    def test_supplement_auth_error_stops_batch_after_publishing_baseline(self):
        other = make_sample('User: Keep the second process.', 'Keep the second process.', 'design', 'other')
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / 'out'
            replies = [(200, completion(self.base)), (200, completion(reviewed(self.base))), (401, {'error': 'denied'})]
            with model_server(replies) as (endpoint, requests):
                config = Config(endpoint=endpoint, model='fixture', api_key_env='', grounded_strategy='evidence-reconcile')
                report = execute_run([self.sample, other], config, output, max_http_attempts=8)
            self.assertEqual(report['stop_reason'], 'authentication_or_billing')
            self.assertEqual(len(requests), 3)
            self.assertEqual(report['records'][0]['status'], 'published_with_review')
            self.assertEqual(report['records'][1]['status'], 'not_started')

    def test_reconciliation_preserves_prior_pending_items_in_reporting(self):
        review = reviewed(self.base)
        review['field_checks'][3]['status'] = 'unsupported'
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / 'out'
            replies = (self.base, review, self.sweep, {'edits': []})
            with model_server([(200, completion(reply)) for reply in replies]) as (endpoint, requests):
                config = Config(endpoint=endpoint, model='fixture', api_key_env='', grounded_strategy='evidence-reconcile')
                report = execute_run([self.sample], config, output, max_http_attempts=4)
            self.assertEqual(len(requests), 4)
            self.assertEqual(report['records'][0]['items_to_review'], 1)
            self.assertEqual(report['records'][0]['status'], 'published_with_review')
            result = read_json(output / 'samples/001/result.json')
            self.assertEqual(result['baseline_publication_review']['items_to_review'][0]['index'], 2)
            self.assertEqual(validate_saved(result, self.sample), result)
