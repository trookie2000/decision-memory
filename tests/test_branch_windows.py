import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from decision_memory.branch_windows import branch_window_hints
from decision_memory.client import Config, ModelClient
from decision_memory.grounded import extract_grounded
from decision_memory.sources import make_sample
from decision_memory.storage import read_json, save_result, validate_saved
from http_fixture import completion, model_server


def draft(text, *sources):
    return {'items': [{'conclusion': {'text': text, 'evidence': [
        {'source_id': f'A{i:05}', 'quote': source} for i, source in enumerate(sources, 1)]},
        'reason': {'text': '未说明', 'evidence': []}, 'boundary': {'text': '未说明', 'evidence': []}}]}


class BranchWindowTests(unittest.TestCase):
    def test_duration_on_one_branch_cannot_locate_the_same_value_for_a_neighbor(self):
        claim = '共享面板读取最近一小时记录，门岗小屏读取最近一小时单笔记录。'
        source = '按入口核对：共享面板读取最近 60 分钟记录；门岗小屏读取单笔记录。'
        hint, = branch_window_hints(draft(claim, source))
        self.assertEqual(hint['item_index'], 1)
        self.assertEqual(hint['field'], 'conclusion')
        self.assertEqual(hint['duration_key'], 'time-seconds:3600')
        branch = hint['claim']
        self.assertEqual(claim[branch['start']:branch['end']], '门岗小屏读取最近一小时单笔记录')
        self.assertEqual(branch['subjects'], ['门岗小屏'])
        own, neighbor = hint['cited_scope'][0]['matching_branch'], hint['cited_scope'][0]['neighbor_branch']
        self.assertEqual(source[own['start']:own['end']], '门岗小屏读取单笔记录')
        self.assertEqual(own['duration_keys'], [])
        self.assertEqual(source[neighbor['start']:neighbor['end']], '共享面板读取最近 60 分钟记录')

    def test_same_value_with_another_action_does_not_suppress_the_cue(self):
        c = 'Public kiosk reads the last 45 minutes.'
        r = 'Staff console reads the last 45 minutes; public kiosk reads one visitor record.'
        self.assertEqual(len(branch_window_hints(draft(c, r, 'Public kiosk stores logs for 45 minutes.'))), 1)
        self.assertEqual(branch_window_hints(draft(c, r, 'Public kiosk reads the last 45 minutes.')), [])

    def test_explicit_common_duration_prevents_a_spurious_scope_cue(self):
        c = '门岗小屏读取最近 45 分钟。'
        r = '共享面板读取最近 45 分钟；门岗小屏读取单笔记录。'
        for shared in ('共享面板与门岗小屏均读取最近 45 分钟。', '共享面板、门岗小屏均可读取最近 45 分钟。'):
            with self.subTest(shared=shared):
                self.assertEqual(branch_window_hints(draft(c, r, shared)), [])
        self.assertEqual(branch_window_hints(draft('Public kiosk reads the last 45 minutes.',
            'Staff console reads the last 45 minutes; public kiosk reads one visitor record.',
            'Both the Staff console and the Public kiosk can read the last 45 minutes.')), [])

    def test_another_action_for_the_same_subject_does_not_supply_its_window(self):
        claim = '门岗小屏读取最近 45 分钟。'
        source = '共享面板读取最近 45 分钟；门岗小屏读取单笔记录并将其缓存 45 分钟。'
        hint, = branch_window_hints(draft(claim, source))
        self.assertEqual(hint['cited_scope'][0]['matching_branch']['duration_keys'], [])

    def test_a_combined_claim_checks_the_subject_missing_direct_support(self):
        claim = '共享面板和门岗小屏均读取最近 45 分钟。'
        source = '共享面板读取最近 45 分钟；门岗小屏读取单笔记录。'
        hint, = branch_window_hints(draft(claim, source))
        self.assertEqual(hint['claim']['subjects'], ['共享面板', '门岗小屏'])
        self.assertEqual(hint['cited_scope'][0]['subjects_to_check'], ['门岗小屏'])

    def test_an_inclusion_rule_can_be_missing_its_own_duration(self):
        claim = '到馆待上架分支只收录最近 36 小时内签收的待上架周转箱。'
        source = '跨馆运输分支回看最近 36 小时内的接驳扫码事件；到馆待上架分支只收录目的馆已签收、仍未上架的周转箱。'
        hint, = branch_window_hints(draft(claim, source))
        self.assertEqual(hint['claim']['subjects'], ['到馆待上架分支'])
        self.assertEqual(hint['cited_scope'][0]['neighbor_branch']['subjects'], ['跨馆运输分支'])

    def test_elapsed_and_business_hours_remain_distinct(self):
        c = 'Public kiosk retains history for four hours.'
        r = 'Staff console retains history for 4 elapsed hours; public kiosk retains history for 4 business hours.'
        hint, = branch_window_hints(draft(c, r))
        self.assertEqual(hint['cited_scope'][0]['matching_branch']['duration_keys'], ['business-hours:4'])
        self.assertEqual(hint['duration_key'], 'time-seconds:14400')

    def test_unrelated_sentences_and_question_only_sources_do_not_raise_a_cue(self):
        c = '门岗小屏读取最近 45 分钟。'
        for source in ('共享面板读取最近 45 分钟。门岗小屏读取单笔记录。',
                       '共享面板读取最近 45 分钟；门岗小屏读取单笔记录？',
                       '共享面板读取最近 45 分钟；门岗小屏读取单笔记录，对吗？',
                       '共享面板读取最近 46 分钟；门岗小屏读取单笔记录。'):
            with self.subTest(source=source):
                self.assertEqual(branch_window_hints(draft(c, source)), [])

    def test_only_the_affirmed_group_can_provide_evidence(self):
        c = '门岗小屏读取最近 45 分钟。'
        parallel = '门岗小屏读取访客记录。共享面板读取最近 45 分钟；门岗小屏读取单笔记录。'
        question = '共享面板和门岗小屏均读取最近 45 分钟，对吗？'
        hint, = branch_window_hints(draft(c, parallel, question))
        self.assertEqual([witness['source_id'] for witness in hint['cited_scope']], ['A00001'])

    def test_stage_cli_sends_the_cue_in_review_and_keeps_both_spans_in_audit(self):
        source = '运维面板读取最近 60 分钟记录；接待终端读取单笔通行记录。'
        sample = make_sample('用户：按表中的适用入口发布。', source, 'design')
        questionable = '运维面板读取最近 60 分钟记录，接待终端读取最近 60 分钟的单笔通行记录。'
        initial = draft(questionable, source)
        initial['items'][0]['conclusion']['evidence'] = ['A00001']
        initial['open_questions'] = []
        final = {'items': [{**initial['items'][0], 'conclusion': {'text': source, 'evidence': ['A00001']}}],
                 'open_questions': [], 'review_notes': [], 'field_checks': [
                     {'item_index': 1, 'field': field, 'status': status, 'notes': '对照原文。'}
                     for field, status in (('conclusion', 'supported'), ('reason', 'unstated'), ('boundary', 'unstated'))]}
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            with model_server([(200, completion(initial)), (200, completion(final))]) as (url, requests):
                client = ModelClient(Config(endpoint=url, model='fixture', api_key_env='', retries=0))
                answer = extract_grounded(sample, client, folder / 'audit')
            self.assertEqual(len(requests), 2)
            self.assertNotIn('branch_window_review', requests[0]['messages'][1]['content'])
            self.assertIn('branch_window_review', requests[1]['messages'][1]['content'])
            audit = read_json(folder / 'audit/branch-window-review.json')
            self.assertTrue(audit['sent_to_review'])
            self.assertEqual(len(audit['draft']), 1)
            self.assertEqual(audit['reviewed'], [])
            save_result(folder / 'result.json', answer, sample=sample)
            validate_saved(read_json(folder / 'result.json'), sample)
