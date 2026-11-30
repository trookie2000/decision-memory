import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from decision_memory.client import Config
from decision_memory.judge_run import execute_run
from decision_memory.official_eval import load_predictions
from decision_memory.sources import make_sample
from decision_memory.storage import read_json, result_digest, validate_saved
from http_fixture import completion, model_server
from test_grounded import reviewed


class ItemEligibilityRunTests(unittest.TestCase):
    def test_provenance_pass_requires_explicit_missing_original_evidence(self):
        from decision_memory.stage_completion import _provenance

        sample = make_sample('User: 原截图未随材料导出。', '错误由历史日志定位。', 'analysis')
        empty = {'text': '未说明', 'evidence': []}
        baseline = {'items': [{'kind': 'constraint',
                               'conclusion': {'text': '错误由历史日志定位。', 'evidence': ['A00001']},
                               'reason': empty, 'boundary': empty}], 'open_questions': []}
        source = {key: row.text for key, row in sample.catalog.items()}
        reply = {'proofs': [{'item': 'B001', 'field': 'boundary', 'text': '原截图未随材料导出。',
                             'evidence': ['A00001'], 'cause': '限制现场证据'}], 'discard': []}
        answer, audit = _provenance(sample, baseline, source, reply, None)
        self.assertFalse(audit['applied'])
        reply['proofs'][0]['evidence'] = ['D00001']
        answer, audit = _provenance(sample, baseline, source, reply, None)
        self.assertEqual(answer['items'][0]['boundary']['text'], '原截图未随材料导出。')
        self.assertEqual(len(audit['applied']), 1)

    def test_single_run_publishes_completed_stage_and_replays_it(self):
        from decision_memory.grounded import decode_payload
        from decision_memory.item_eligibility import build_input

        sample = make_sample('User: Only in staging.', 'Replay checks run in staging.', 'design')
        empty = {'text': '未说明', 'evidence': []}
        draft = {'items': [{'conclusion': {'text': 'Replay checks run in staging.', 'evidence': ['A00001']},
                            'reason': empty, 'boundary': empty}], 'open_questions': []}
        request = build_input(sample, decode_payload(draft, sample))
        decision = {'request_id': request['request_id'], 'decisions': [
            {'id': 'B001', 'decision': 'keep', 'reason': 'constraint', 'witnesses': ['A00001'],
             'related': None, 'notes': 'Current scope.'}]}
        proof = {'proofs': [{'item': 'B001', 'field': 'boundary', 'text': 'Only in staging.',
                             'evidence': ['D00001'], 'cause': 'Explicit limitation.'}]}
        replies = (draft, reviewed(draft), decision, proof, {'restored': [], 'proofs': []})
        with TemporaryDirectory() as tmp, model_server([(200, completion(reply)) for reply in replies]) \
                as (endpoint, calls):
            config = Config(endpoint, 'mock', api_key_env='', grounded_strategy='stage-completion')
            root = Path(tmp) / 'run'
            execute_run([sample], config, root)
            saved = read_json(root / 'samples/001/result.json')
            self.assertEqual(saved['items'][0]['boundary']['text'], 'Only in staging.')
            self.assertEqual(len(calls), 5)
            self.assertEqual(load_predictions(root), [saved])
            validate_saved(saved, sample)
            saved['stage_completion']['passes'][0]['plan']['edits'] = []
            saved['result_digest'] = result_digest(saved)
            with self.assertRaises(ValueError):
                validate_saved(saved, sample)

    def test_stage_review_requests_complete_rules_with_own_evidence(self):
        sample = make_sample('User: Keep the replay rule confined to staging.',
                             'Replay checks only run in staging.', 'design')
        empty = {'text': '未说明', 'evidence': []}
        draft = {'items': [{'conclusion': {'text': 'Replay checks run in staging.', 'evidence': ['A00001']},
                            'reason': empty, 'boundary': empty}], 'open_questions': []}
        replies = (draft, reviewed(draft), {'request_id': 'stale', 'decisions': []})
        with TemporaryDirectory() as tmp, model_server([(200, completion(reply)) for reply in replies]) \
                as (endpoint, calls):
            config = Config(endpoint, 'mock', api_key_env='', grounded_strategy='item-eligibility')
            execute_run([sample], config, Path(tmp) / 'run')
        self.assertEqual(len(calls), 3)
        self.assertIn('只读这一条是否足以正确执行或验收', calls[1]['messages'][0]['content'])
        self.assertIn('本字段应引用同时覆盖条件与动作的原文', calls[1]['messages'][0]['content'])
        self.assertIn('先选至多12个必要引文', calls[1]['messages'][0]['content'])
        self.assertIn('把精度限制写进定义计量的条目', calls[1]['messages'][0]['content'])

    def test_all_held_initial_items_cannot_look_like_an_empty_draft(self):
        sample = make_sample('User: Confirm delivery.', 'Closing requires delivery.', 'design')
        empty = {'text': '未说明', 'evidence': []}
        draft = {'items': [{'conclusion': {'text': 'Closing requires delivery.', 'evidence': ['A00001']},
                            'reason': empty, 'boundary': empty}], 'open_questions': []}
        review = reviewed(draft)
        review['field_checks'][0]['status'] = 'unsupported'
        with TemporaryDirectory() as tmp, model_server([(200, completion(reply)) for reply in (draft, review)]) \
                as (endpoint, calls):
            root = Path(tmp) / 'run'
            config = Config(endpoint, 'mock', api_key_env='', grounded_strategy='item-eligibility')
            execute_run([sample], config, root)
            self.assertEqual(len(calls), 2)
            saved = read_json(root / 'samples/001/result.json')
            self.assertEqual(len(saved['publication_review']['items_to_review']), 1)
            self.assertEqual(saved['item_eligibility']['status'], 'empty')
            del saved['publication_review']
            saved['result_digest'] = result_digest(saved)
            with self.assertRaises(ValueError):
                validate_saved(saved, sample)

    def test_dialogue_context_follows_effective_speaker_boundaries(self):
        from decision_memory.grounded import decode_payload
        from decision_memory.item_eligibility import build_input

        sample = make_sample('**AGENT：**\n先按旧规则。\n用户：采用新规则。\n下一行也是我的要求。',
                             '# 方案\n采用新规则。', 'design')
        empty = {'text': '未说明', 'evidence': []}
        draft = {'items': [{'conclusion': {'text': '采用新规则。', 'evidence': ['D00003']},
                            'reason': empty, 'boundary': empty}], 'open_questions': []}
        request = build_input(sample, decode_payload(draft, sample))
        self.assertEqual(request['sources']['D00003']['role'], 'user')
        self.assertEqual(request['items']['B001']['context'], ['D00004'])
        self.assertNotIn('D00002', request['sources'])

    def test_invalid_eligibility_preserves_baseline_and_marks_review(self):
        sample = make_sample('User: Confirm release on delivery.', 'The release requires delivery.', 'design')
        empty = {'text': '未说明', 'evidence': []}
        draft = {'items': [{'conclusion': {'text': 'The release requires delivery.', 'evidence': ['A00001']},
                            'reason': empty, 'boundary': empty}], 'open_questions': []}
        replies = (draft, reviewed(draft), {'request_id': 'stale', 'decisions': []})
        with TemporaryDirectory() as tmp, model_server([(200, completion(reply)) for reply in replies]) as (endpoint, calls):
            root = Path(tmp) / 'run'
            config = Config(endpoint, 'mock', api_key_env='', grounded_strategy='item-eligibility')
            report = execute_run([sample], config, root)
            self.assertEqual(len(calls), 3)
            self.assertEqual(report['records'][0]['status'], 'published_with_review')
            saved = read_json(root / 'samples/001/result.json')
            self.assertEqual(saved['item_eligibility']['status'], 'fallback')
            self.assertEqual(saved['items'][0]['conclusion']['text'], 'The release requires delivery.')
            self.assertEqual(saved['review_notes'], reviewed(draft)['review_notes'])
            self.assertEqual(saved['grounding_proof']['field_checks'], reviewed(draft)['field_checks'])
            validate_saved(saved, sample)
            self.assertEqual(load_predictions(root), [saved])

    def test_budget_caps_requests_and_keeps_original_reviewed_answer(self):
        sample = make_sample('User: Require delivery.', 'The release requires delivery.', 'design')
        empty = {'text': '未说明', 'evidence': []}
        draft = {'items': [{'conclusion': {'text': 'The release requires delivery.', 'evidence': ['A00001']},
                            'reason': empty, 'boundary': empty}], 'open_questions': []}
        with TemporaryDirectory() as tmp, model_server([(200, completion(reply)) for reply in (draft, reviewed(draft))]) \
                as (endpoint, calls):
            root = Path(tmp) / 'run'
            config = Config(endpoint, 'mock', api_key_env='', grounded_strategy='item-eligibility')
            report = execute_run([sample], config, root, max_http_attempts=2)
            self.assertEqual(len(calls), 2)
            self.assertEqual(report['status'], 'budget_exhausted')
            saved = read_json(root / 'samples/001/result.json')
            self.assertTrue(saved['item_eligibility']['budget_exhausted'])
            validate_saved(saved, sample)

    def test_scoped_drop_replays_with_read_only_fields(self):
        from decision_memory.grounded import decode_payload
        from decision_memory.item_eligibility import ELIGIBILITY_PROMPT, build_input

        sample = make_sample('User: Clear pending receipts before closing.',
                             'Pending receipts block closing.\nOne screenshot was taken today.', 'design')
        empty = {'text': '未说明', 'evidence': []}
        items = [{'conclusion': {'text': text, 'evidence': [ref]}, 'reason': empty, 'boundary': empty}
                 for text, ref in [('Pending receipts block closing.', 'A00001'),
                                   ('One screenshot was taken today.', 'A00002')]]
        draft = {'items': items, 'open_questions': []}
        request = build_input(sample, decode_payload(draft, sample))
        decision = {'request_id': request['request_id'], 'decisions': [
            {'id': 'B001', 'decision': 'keep', 'reason': 'constraint', 'witnesses': ['A00001'],
             'notes': 'The condition governs any closing action.'},
            {'id': 'B002', 'decision': 'drop', 'reason': 'one_off', 'witnesses': ['A00002'],
             'notes': 'Only this occurrence is recorded.'}]}

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'run'
            with model_server([(200, completion(reply)) for reply in (draft, reviewed(draft), decision)]) as (endpoint, calls):
                config = Config(endpoint, 'mock', api_key_env='', grounded_strategy='item-eligibility')
                execute_run([sample], config, root)
            self.assertEqual(len(calls), 3)
            messages = calls[2]['messages']
            self.assertEqual(messages[0]['content'], ELIGIBILITY_PROMPT)
            self.assertEqual(json.loads(messages[1]['content']), request)
            path = root / 'samples/001/result.json'
            saved = read_json(path)
            self.assertEqual([item['conclusion']['text'] for item in saved['items']], ['Pending receipts block closing.'])
            self.assertEqual(saved['review_notes'], reviewed(draft)['review_notes'])
            self.assertEqual(saved['grounding_proof']['field_checks'], reviewed(draft)['field_checks'][:3])
            validate_saved(saved, sample)
            self.assertEqual(saved['item_eligibility']['status'], 'completed')
            broken = {**saved, 'baseline_publication_review': None}
            broken['result_digest'] = result_digest(broken)
            with self.assertRaises(ValueError):
                validate_saved(broken, sample)
            saved['item_eligibility']['decisions'][1]['witnesses'] = ['A00001']
            saved['result_digest'] = result_digest(saved)
            with self.assertRaises(ValueError):
                validate_saved(saved, sample)


if __name__ == '__main__':
    unittest.main()
