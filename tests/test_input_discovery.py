"""The folder layout is fixed, the files are not: stages are recognized, never guessed."""
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

from decision_memory.cli import main
from decision_memory.client import Config
from decision_memory.input_contract import describe_input
from decision_memory.judge_run import describe_run_inputs, execute_run, load_run_samples
from decision_memory.sources import discover_inputs, discover_samples, make_sample, stage_of_label
from decision_memory.storage import read_json, validate_saved
from http_fixture import completion, model_server
from test_grounded import field, reviewed

ANALYSIS = ('**用户：**\n阈值改成 5 件，可配置。', '# 需求分析\n阈值少于 5 件，可配置。')
DESIGN = ('**用户：**\n详情页读缓存，不同步查库存。', '# 技术方案\n读取库存缓存。')


def archive(path, files):
    with zipfile.ZipFile(path, 'w') as bundle:
        for name, text in files.items():
            bundle.writestr(name, text)
        bundle.writestr('评测标注/DO_NOT_READ.md', 'EVAL_LABEL_SENTINEL')


def standard(name='R1'):
    return {f'{name}/上下文/需求确认记录.md': ANALYSIS[0], f'{name}/产物/需求分析.md': ANALYSIS[1],
            f'{name}/上下文/技术设计确认记录.md': DESIGN[0], f'{name}/产物/技术方案.md': DESIGN[1]}


class InputDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / 'samples.zip'

    def kinds(self, sample):
        return {source.file.rsplit('/', 1)[-1]: (source.document_type, source.role)
                for source in reversed(list(sample.catalog.values()))}

    def test_published_format_keeps_archived_identity(self):
        archive(self.path, standard())
        analysis, design = load_run_samples(dataset=self.path, scope='stage')
        direct = make_sample(*ANALYSIS, 'analysis', 'R1-analysis', 'R1/上下文/需求确认记录.md', 'R1/产物/需求分析.md')
        self.assertEqual((analysis.fingerprint, list(analysis.catalog)), (direct.fingerprint, list(direct.catalog)))
        self.assertEqual(design.stage, 'design')

    def test_labels_are_recognized_without_guessing(self):
        expected = {'需求分析': 'analysis', '技术设计': 'design', '技术方案': 'design', '测试方案': 'testing',
                    '测试方案：验证技术方案': 'testing', '编码确认记录': 'coding', '需求 2 对话上下文（技术设计阶段）': 'design',
                    '需求分析报告｜拍卖热度表达': 'analysis', 'test-plan': None, 'coding': 'coding',
                    '数据口径说明': None, '终稿': None, '需求说明书': 'analysis', 'PRD': 'analysis',
                    '产品需求文档': 'analysis', 'PRD技术方案': None}
        for label, stage in expected.items():
            self.assertEqual(stage_of_label(label)[0], stage, label)
        self.assertEqual(stage_of_label('需求分析与技术设计'), (None, True))
        self.assertEqual(stage_of_label('计数实现口径与开发约定', generic=False), (None, False))
        self.assertEqual(stage_of_label('产品需求说明', generic=False), (None, False))

    def test_later_stage_is_a_real_stage_in_both_scopes(self):
        archive(self.path, {**standard(), 'R1/上下文/测试确认记录.md': '**用户：**\n压测按 2000 QPS，别按 500。',
                            'R1/产物/测试方案.md': '# 测试方案\n压测目标 2000 QPS。'})
        stages = load_run_samples(dataset=self.path, scope='stage')
        self.assertEqual([sample.stage for sample in stages], ['analysis', 'design', 'testing'])
        testing = stages[-1]
        self.assertEqual(testing.catalog['D00002'].role, 'user')
        self.assertNotIn('读缓存', testing.prompt_text())
        [whole] = load_run_samples(dataset=self.path, scope='requirement')
        self.assertEqual([node['stage'] for node in whole.nodes], ['analysis', 'design', 'testing'])
        user = next(key for key, source in whole.catalog.items() if '2000 QPS，别按' in source.text)
        self.assertEqual((whole.catalog[user].role, whole.catalog[user].document_type, whole.node_order(user)),
                         ('user', 'dialogue', 2))

    def test_renamed_artifact_pairs_with_its_stage_dialogue(self):
        files = standard()
        files['R1/产物/技术设计.md'] = files.pop('R1/产物/技术方案.md')
        archive(self.path, files)
        design = load_run_samples(dataset=self.path, scope='stage')[1]
        self.assertEqual(self.kinds(design), {'技术设计确认记录.md': ('dialogue', 'user'), '技术设计.md': ('artifact', 'artifact')})

    def test_supplement_reaches_every_stage_without_a_place_in_time(self):
        archive(self.path, {**standard(), 'R1/产物/数据口径说明.md': '# 数据口径说明\n浏览次数按商详 PV 计，不去重。'})
        for sample in load_run_samples(dataset=self.path, scope='stage'):
            self.assertEqual(self.kinds(sample)['数据口径说明.md'], ('supplement', 'material'))
            contract = describe_input(sample)
            note = next(key for key, source in sample.catalog.items() if source.document_type == 'supplement')
            self.assertEqual(contract['source_nodes'][note], {'node_id': None, 'node_order': None})
            self.assertEqual(contract['source_nodes']['D00002'], {'node_id': sample.stage, 'node_order': 0})
        [whole] = load_run_samples(dataset=self.path, scope='requirement')
        note = next(key for key, source in whole.catalog.items() if 'PV' in source.text)
        self.assertIsNone(whole.node_order(note))

    def test_title_places_an_unnamed_file_and_unknown_stays_supplement(self):
        files = standard()
        files['R1/产物/终稿.md'] = files.pop('R1/产物/技术方案.md').replace('# 技术方案', '# 库存提示技术方案')
        files['R1/产物/附件.md'] = '# 计数实现口径\n按请求计数。'
        files['R1/上下文/讨论.md'] = '# 口径讨论\n**用户：**\n先按 PV。'
        files['R1/上下文/合并稿.md'] = '# 需求分析与技术设计\n**用户：**\n一起看。'
        files['R1/产物/空.md'] = '  \n'
        archive(self.path, files)
        [found] = discover_inputs(self.path)
        basis = {record['file'].rsplit('/', 1)[-1]: (record['stage'], record['document_type'], record['basis'])
                 for record in found['files']}
        self.assertEqual(basis['终稿.md'], ('design', 'artifact', 'title-keyword'))
        self.assertEqual(basis['附件.md'], (None, 'supplement', 'unrecognized'))
        self.assertEqual(basis['讨论.md'], (None, 'supplement', 'unrecognized'))
        self.assertEqual(basis['合并稿.md'], (None, 'supplement', 'ambiguous-title'))
        self.assertEqual(basis['空.md'], (None, None, 'empty'))
        self.assertEqual(basis['技术设计确认记录.md'], ('design', 'dialogue', 'exact-filename'))

    def test_context_file_without_speakers_is_not_promoted_to_stage_dialogue(self):
        archive(self.path, {**standard(), 'R1/上下文/测试说明.md': '# 测试说明\n压测 2000 QPS。'})
        self.assertEqual([sample.stage for sample in load_run_samples(dataset=self.path, scope='stage')],
                         ['analysis', 'design'])
        [found] = discover_inputs(self.path)
        self.assertEqual(next(r['basis'] for r in found['files'] if r['file'].endswith('测试说明.md')),
                         'context-without-speaker-turns')

    def test_artifact_only_stage_and_extra_artifact_have_distinct_sources(self):
        archive(self.path, {**standard(), 'R1/产物/架构设计.md': '# 架构设计\n缓存失败时不展示提示。',
                            'R1/产物/测试方案.md': '# 测试方案\n压测目标 2000 QPS。'})
        stages = {sample.stage: sample for sample in load_run_samples(dataset=self.path, scope='stage')}
        self.assertEqual({source.document_type for source in stages['testing'].catalog.values()}, {'artifact'})
        design = stages['design']
        self.assertEqual(len({source.file for source in design.catalog.values()}), 3)
        self.assertEqual(len(design.catalog), 6)
        [whole] = load_run_samples(dataset=self.path, scope='requirement')
        self.assertEqual(sum('缓存失败' in source.text for source in whole.catalog.values()), 1)

    def test_one_unrecognizable_requirement_does_not_block_the_others(self):
        archive(self.path, {**standard(), 'R2/产物/终稿.md': '没有标题，也看不出阶段'})
        for scope, count in (('stage', 2), ('requirement', 1)):
            self.assertEqual(len(load_run_samples(dataset=self.path, scope=scope)), count)
        summary = describe_run_inputs(dataset=self.path, scope='stage')
        self.assertEqual(summary['skipped_requirements'], ['R2'])
        self.assertNotIn('EVAL_LABEL_SENTINEL', json.dumps(summary, ensure_ascii=False))
        self.assertNotIn('没有标题', json.dumps(summary, ensure_ascii=False))

    def test_selected_stage_never_opens_files_named_for_other_stages(self):
        archive(self.path, {**standard(), 'R1/产物/测试方案.md': '# 测试方案\n压测。', 'R1/产物/数据口径说明.md': '# 口径\nPV。'})
        opened = []
        original = zipfile.ZipFile.read

        def read(bundle, name, *args):
            opened.append(name)
            return original(bundle, name, *args)
        zipfile.ZipFile.read = read
        self.addCleanup(setattr, zipfile.ZipFile, 'read', original)
        [sample] = discover_samples(self.path, sample_id='R1-analysis')
        self.assertEqual(sorted(opened), ['R1/上下文/需求确认记录.md', 'R1/产物/数据口径说明.md', 'R1/产物/需求分析.md'])
        self.assertEqual(sample.stage, 'analysis')

    def test_run_and_validate_with_supplement_and_report_lists_recognition(self):
        archive(self.path, {'R1/上下文/测试确认记录.md': '**用户：**\n压测按 2000 QPS，别按 500。',
                            'R1/产物/测试方案.md': '# 测试方案\n压测目标 2000 QPS。',
                            'R1/产物/数据口径说明.md': '# 数据口径说明\n浏览次数按商详 PV 计，不去重。',
                            'R2/产物/终稿.md': '看不出阶段'})
        [sample] = load_run_samples(dataset=self.path, scope='stage')
        note = next(key for key, source in sample.catalog.items() if 'PV' in source.text)
        answer = {'items': [
            {'kind': 'constraint', 'conclusion': field('压测目标为 2000 QPS，不按 500。', ['D00002', 'A00002']),
             'reason': field(), 'boundary': field()},
            {'kind': 'metric', 'conclusion': field('浏览次数按商详 PV 计，不去重。', [note]),
             'reason': field(), 'boundary': field()}], 'open_questions': []}
        output = Path(self.temporary.name) / 'out'
        config = Path(self.temporary.name) / 'config.toml'
        with model_server([(200, completion(answer)), (200, completion(reviewed(answer)))]) as (url, requests):
            config.write_text(f'[model]\nendpoint = "{url}"\nmodel = "fixture"\napi_key_env = ""\n')
            stream = io.StringIO()
            with redirect_stdout(stream):
                code = main(['run', '--dataset', str(self.path), '--scope', 'stage', '--config', str(config),
                             '--output', str(output)])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(stream.getvalue())['skipped_requirements'], ['R2'])
        report = read_json(output / 'report.json')
        self.assertEqual((report['status'], report['succeeded']), ('completed', 1))
        saved = read_json(output / 'samples/001/result.json')
        self.assertEqual(validate_saved(saved, sample), saved)
        self.assertEqual(saved['items'][1]['conclusion']['evidence'][0]['source_id'], note)
        packet = json.loads(requests[0]['messages'][1]['content'])
        row = next(row for row in packet['sources'] if row[0] == note)
        self.assertEqual((row[1], row[2], row[-1]), (None, None, 'supplement'))
        markdown = (output / 'report.md').read_text()
        for text in ('输入文件识别', '补充材料（时间未知）', '未运行的需求', 'R2：未识别出任何阶段'):
            self.assertIn(text, markdown)
        self.assertIn('输入文件识别', (output / 'report.html').read_text())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['validate', '--dataset', str(self.path),
                                   '--result', str(output / 'samples/001/result.json')]), 0)

    def run_one(self, sample_id, answer):
        output = Path(self.temporary.name) / ('out-' + sample_id)
        config = Path(self.temporary.name) / 'config.toml'
        with model_server([(200, completion(answer)), (200, completion(reviewed(answer)))]) as (url, requests):
            config.write_text(f'[model]\nendpoint = "{url}"\nmodel = "fixture"\napi_key_env = ""\n')
            with redirect_stdout(io.StringIO()):
                code = main(['run', '--dataset', str(self.path), '--scope', 'stage', '--sample-id', sample_id,
                             '--config', str(config), '--output', str(output)])
        self.assertEqual((code, len(requests)), (0, 2))
        result = output / 'samples/001/result.json'
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['validate', '--dataset', str(self.path), '--result', str(result)]), 0)
        return read_json(result), (output / 'samples/001/result.html').read_text(), requests

    def test_second_artifact_of_a_stage_can_be_cited_and_replayed(self):
        archive(self.path, {**standard(), 'R1/产物/架构设计.md': '# 架构设计\n缓存读取失败时不展示提示，TTL 为 30 秒。'})
        [design] = load_run_samples(dataset=self.path, scope='stage', sample_id='R1-design')
        extra = next(key for key, source in design.catalog.items() if 'TTL' in source.text)
        self.assertNotIn(extra, ('A00002', 'D00002'))
        answer = {'items': [
            {'kind': 'decision', 'conclusion': field('详情页读缓存，不同步查库存。', ['D00002', 'A00002']),
             'reason': field(), 'boundary': field()},
            {'kind': 'fallback', 'conclusion': field('缓存读取失败时不展示提示，TTL 为 30 秒。', [extra]),
             'reason': field(), 'boundary': field()}], 'open_questions': []}
        saved, html, _ = self.run_one('R1-design', answer)
        cited = saved['items'][1]['conclusion']['evidence'][0]
        self.assertEqual((cited['source_id'], cited['file'], cited['line']), (extra, 'R1/产物/架构设计.md', 2))
        self.assertIn('TTL 为 30 秒', html)

    def test_artifact_only_stage_runs_and_validates(self):
        archive(self.path, {**standard(), 'R1/产物/测试方案.md': '# 测试方案\n压测目标 2000 QPS。'})
        answer = {'items': [{'kind': 'constraint', 'conclusion': field('压测目标为 2000 QPS。', ['A00002']),
                             'reason': field(), 'boundary': field()}], 'open_questions': []}
        saved, html, requests = self.run_one('R1-testing', answer)
        self.assertEqual(saved['stage'], 'testing')
        self.assertIn('2000 QPS', html)
        packet = json.loads(requests[0]['messages'][1]['content'])
        self.assertEqual({row[-1] for row in packet['sources']}, {'artifact'})
        self.assertNotIn('读缓存', requests[0]['messages'][1]['content'])


if __name__ == '__main__':
    unittest.main()
