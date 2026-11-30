"""Recovery control flow uses frozen fictional files and no real credentials."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from decision_memory import acceptance_recovery as m
from decision_memory.client import ModelError, ModelOutputError
from decision_memory.response_protocol import validate_normalization
from decision_memory.storage import write_json


def empty_judgment():
    return {'judgments': [], 'open_question_judgments': [], 'reference_judgments': [
        {'reference_id': 'G1', 'coverage': 'absent', 'supported_by': [], 'notes': '没有对应输出。'}]}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / 'output'
        self.config = m.Config(endpoint='http://localhost:1', model='fictional', api_key_env='', retries=0,
                               json_mode=True).public()

    def fixture(self, reuse=False):
        files, cases = {}, []
        for index, sid in enumerate(('D1', 'D2', 'H1', 'H2')):
            req = {'schema_version': 1, 'requirement_id': sid, 'nodes': [{'id': 'N', 'stage': 'analysis',
                   'dialogue': '**用户：** 仅接收组织内预约。', 'artifact': '仅接收组织内预约。'}]}
            gold = [{'id': 'G1', 'kind': 'decision', 'text': '仅接收组织内预约。',
                     'evidence': [{'node_id': 'N', 'source': 'artifact', 'quote': '仅接收组织内预约。'}]}]
            case = {'sample_id': sid, 'cohort': 'development' if index < 2 else 'holdout'}
            raw = sid + '.raw.md'; (self.root / raw).write_text('fictional author ' + sid)
            case['author_raw'] = raw; files[raw] = m.file_digest(self.root / raw)
            review = {'sample_id': sid, 'status': 'passed', 'author_sha256': files[raw]}
            for key, value in [('requirement', req), ('gold', gold), ('review', review)]:
                name = sid + '.' + key + '.json'; write_json(self.root / name, value)
                case[key] = name; files[name] = m.file_digest(self.root / name)
            if reuse and index < 2:
                name = sid + '.prediction.json'
                write_json(self.root / name, {'sample_id': sid, 'items': [], 'open_questions': [],
                                             'requested_config': self.config, 'mode': 'grounded'})
                case.update(prediction=name, prediction_origin='frozen_existing' if index == 0 else 'offline_wrapper_replay')
                files[name] = m.file_digest(self.root / name)
            cases.append(case)
        ledger = {'calls': [{'status': 'completed', 'provider_execution': 'response_received',
                             'metrics': {'prompt_tokens': 1, 'completion_tokens': 1}} for _ in range(6)]}
        write_json(self.root / 'prior.json', ledger); files['prior.json'] = m.file_digest(self.root / 'prior.json')
        plan = {'kind': 'frozen-acceptance-recovery-v1', 'implementation': m.implementation(),
                'judge_prompt_hash': m.digest(m.JUDGE), 'files': files, 'cases': cases,
                'config': self.config, 'judge_config': self.config,
                'prior_ledgers': ['prior.json'], 'prior_usage': {'calls': 6, 'prompt_tokens': 6, 'completion_tokens': 6},
                'limits': {'max_calls': 10, 'max_seconds': 60, 'max_prompt_tokens': 399994,
                           'max_completion_tokens': 79994}}
        plan['plan_digest'] = m.digest(plan)
        write_json(self.root / 'plan.json', plan)
        return plan

    def test_freeze_tampering_and_cumulative_budget_are_rejected(self):
        plan = self.fixture(); m.check_plan(self.root / 'plan.json')
        (self.root / plan['cases'][0]['gold']).write_text('[]')
        with self.assertRaisesRegex(ValueError, '冻结文件已改变'): m.check_plan(self.root / 'plan.json')

    def test_prior_unknown_and_budget_increase_are_rejected(self):
        plan = self.fixture()
        plan['limits']['max_calls'] = 11
        plan.pop('plan_digest'); plan['plan_digest'] = m.digest(plan)
        write_json(self.root / 'plan.json', plan, overwrite=True)
        with self.assertRaisesRegex(ValueError, '剩余额度'): m.check_plan(self.root / 'plan.json')
        plan['limits']['max_calls'] = 10
        ledger = json.loads((self.root / 'prior.json').read_text()); ledger['calls'][0]['status'] = 'unknown'
        write_json(self.root / 'prior.json', ledger, overwrite=True)
        plan['files']['prior.json'] = m.file_digest(self.root / 'prior.json')
        plan.pop('plan_digest'); plan['plan_digest'] = m.digest(plan)
        write_json(self.root / 'plan.json', plan, overwrite=True)
        with self.assertRaisesRegex(ValueError, '执行未知'): m.check_plan(self.root / 'plan.json')

    def test_judge_wrapper_retains_original_and_uses_one_response(self):
        self.fixture(); raw = {'response': empty_judgment()}; seen = []
        class Client:
            def complete(self, *args, **kwargs): seen.append(args); return copy.deepcopy(raw)
        case = {'sample_id': 'D1', 'items': [], 'open_questions': []}
        sample = m.requirement_sample(json.loads((self.root / 'D1.requirement.json').read_text()), 'D1')
        refs = json.loads((self.root / 'D1.gold.json').read_text())
        _, score = m.judge_case(Client(), case, refs, sample, self.output)
        self.assertTrue(score['complete']); self.assertEqual(len(seen), 1)
        original = json.loads((self.output / 'judge-1.original.json').read_text())
        plain = json.loads((self.output / 'judge-1.normalized.json').read_text())
        record = json.loads((self.output / 'judge-1.normalization.json').read_text())
        self.assertEqual(original, raw)
        validate_normalization(original, plain, record, m.JUDGMENT_KEYS)

    def test_judge_structure_repair_cannot_upgrade_existing_verdict(self):
        self.fixture(); calls = []
        bad = empty_judgment()
        bad['judgments'] = [{'item_id': 'K001', 'correct': False, 'citation_support': False,
                             'matches': ['G1'], 'notes': '不支持。'}]
        repaired = copy.deepcopy(bad); repaired['judgments'][0].update(correct=True, citation_support=True)
        replies = [bad, repaired]
        class Client:
            def complete(self, *args, **kwargs): calls.append(args); return replies.pop(0)
        sample = m.requirement_sample(json.loads((self.root / 'D1.requirement.json').read_text()), 'D1')
        with self.assertRaisesRegex(ValueError, '不能改变'):
            m.judge_case(Client(), {'sample_id': 'D1', 'items': [{'id': 'K001'}], 'open_questions': []},
                         json.loads((self.root / 'D1.gold.json').read_text()), sample, self.output)
        self.assertEqual(len(calls), 2)

    def test_invalid_json_is_not_reissued_by_judge(self):
        self.fixture(); calls = []
        class Client:
            def complete(self, *args, **kwargs):
                calls.append(args); raise ModelOutputError('fictional invalid JSON')
        sample = m.requirement_sample(json.loads((self.root / 'D1.requirement.json').read_text()), 'D1')
        with self.assertRaises(ModelOutputError):
            m.judge_case(Client(), {'sample_id': 'D1', 'items': [], 'open_questions': []},
                         json.loads((self.root / 'D1.gold.json').read_text()), sample, self.output)
        self.assertEqual(len(calls), 1)

    def execute(self, failure=None):
        plan = self.fixture(reuse=True); order = []
        class Client:
            def __init__(self, config, budget, task): self.config, self.budget, self.task = config, budget, task
            def complete(self, *args, **kwargs):
                order.append(self.task)
                self.budget.calls.append({'task': self.task, 'status': 'completed',
                    'metrics': {'prompt_tokens': 1, 'completion_tokens': 1, 'usage_complete': True}})
                return empty_judgment() if 'judge' in self.task else {}
        def extract(sample, client, folder):
            client.complete('fixture', 'fixture')
            if sample.sample_id == 'H1' and failure:
                if failure == 'unknown': client.budget.calls[-1]['status'] = 'unknown'
                raise ModelError('transport interrupted') if failure == 'unknown' else ValueError('known protocol failure')
            return {'sample_id': sample.sample_id, 'items': [], 'open_questions': []}
        with patch.object(m, 'check_plan', return_value=plan), patch.object(m, 'DeadlineClient', Client),\
             patch.object(m, 'extract_grounded', side_effect=extract), patch.object(m, 'validate_saved'),\
             patch.object(m, 'save_result', side_effect=lambda p, v, **kw: write_json(p, v)),\
             patch.object(m, 'render_result_html', return_value='<html>fictional</html>'):
            state = m.run(self.root / 'plan.json', self.output)
            with self.assertRaises(FileExistsError): m.run(self.root / 'plan.json', self.output)
        return state, order

    def test_reuse_skips_two_extractions_and_freezes_all_predictions_before_judging(self):
        state, order = self.execute()
        self.assertEqual(state['status'], 'complete')
        self.assertEqual(order[:2], ['H1-extract', 'H2-extract'])
        self.assertTrue(all('judge' in task for task in order[2:])); self.assertEqual(len(order), 6)
        self.assertEqual((self.root / 'D1.prediction.json').read_bytes(), (self.output / 'D1/prediction.json').read_bytes())
        frozen = json.loads((self.output / 'predictions-frozen.json').read_text())
        self.assertTrue(all(row['status'] == 'prediction_frozen' for row in frozen['cases']))

    def test_known_case_failure_does_not_block_other_cases_or_available_scores(self):
        state, order = self.execute('known')
        self.assertEqual(state['status'], 'incomplete')
        by_id = {r['sample_id']: r for r in state['cases']}
        self.assertEqual(by_id['H1']['status'], 'failed'); self.assertEqual(by_id['H2']['status'], 'scored')
        self.assertEqual(by_id['D1']['status'], 'scored')
        self.assertFalse(state['cohorts']['holdout']['complete'])
        self.assertIsNone(state['cohorts']['holdout']['item_precision'])

    def test_unknown_stops_all_new_requests_including_judging(self):
        state, order = self.execute('unknown')
        self.assertEqual(state['status'], 'unknown')
        self.assertEqual(order, ['H1-extract'])
        self.assertEqual(state['cases'][-1]['status'], 'not_started')


if __name__ == '__main__': unittest.main()
