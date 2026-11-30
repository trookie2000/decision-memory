import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from decision_memory.client import Config
from decision_memory.grounded import decode_payload, encode_result
from decision_memory.judge_run import execute_run
from decision_memory.requirements import assemble_requirement
from decision_memory.sources import index_materials
from decision_memory.storage import read_json, result_digest, validate_saved

from http_fixture import completion, model_server
from test_grounded import reviewed


def stage(artifact='# 需求分析｜NovaBoard 审批\n\n关闭的项目跳过后续审批。', filename='artifact.md'):
    return index_materials('**用户：**\n关闭的项目跳过后续审批。', artifact, 'analysis', 'APPROVAL',
                           'dialogue.md', filename)


def payload(source='A00003', text='NovaBoard 的已关闭项目跳过后续审批。'):
    missing = {'text': '未说明', 'evidence': []}
    return {'items': [{'conclusion': {'text': text, 'evidence': [source]}, 'reason': missing,
                      'boundary': missing}], 'open_questions': []}


class ArtifactTitleEvidenceTests(unittest.TestCase):
    def test_cited_artifact_can_supply_its_own_root_title_in_normal_run(self):
        sample, raw = stage(), payload()
        with TemporaryDirectory() as temporary:
            out = Path(temporary) / 'answer'
            with model_server([(200, completion(raw)), (200, completion(reviewed(raw)))]) as (endpoint, requests):
                report = execute_run([sample], Config(endpoint=endpoint, model='fixture', api_key_env=''), out,
                                     max_http_attempts=2)
            self.assertEqual(report['status'], 'completed')
            self.assertEqual(len(requests), 2)
            result = read_json(out / 'samples/001/result.json')
            field = result['items'][0]['conclusion']
            self.assertEqual([ref['source_id'] for ref in field['evidence']], ['A00003', 'A00001'])
            self.assertEqual(field['evidence_title']['symbols'], ['NovaBoard'])
            self.assertEqual(field['evidence_title']['anchor_source_id'], 'A00003')
            self.assertEqual(encode_result(result, declared_only=True), raw)
            self.assertIn('程序补充的产物标题', (out / 'samples/001/result.html').read_text())
            validate_saved(result, sample)
            changed = copy.deepcopy(result)
            changed['items'][0]['conclusion']['evidence_title']['symbols'] = ['OtherBoard']
            changed['result_digest'] = result_digest(changed)
            with self.assertRaisesRegex(ValueError, '与原文不一致'):
                validate_saved(changed, sample)

    def test_heading_of_other_document_or_stage_cannot_supply_field_evidence(self):
        with self.assertRaisesRegex(ValueError, 'NovaBoard'):
            decode_payload(payload('D00002'), stage())
        newer = stage('# 审批规则\n\n关闭的项目跳过后续审批。', filename='design.md')
        requirement = assemble_requirement('REQ-APPROVAL', [('N1', 'analysis', stage()), ('N2', 'design', newer)])
        with self.assertRaisesRegex(ValueError, 'NovaBoard'):
            decode_payload(payload('A.N2.00003'), requirement)

    def test_reused_artifact_snapshot_supplies_title_in_the_cited_node(self):
        same_snapshot = stage()
        requirement = assemble_requirement('REQ-APPROVAL', [('N1', 'analysis', same_snapshot),
                                                            ('N2', 'design', same_snapshot)])
        for node in ('N1', 'N2'):
            with self.subTest(node=node):
                original = payload(f'A.{node}.00003')
                result = decode_payload(original, requirement)
                field = result['items'][0]['conclusion']
                self.assertEqual(field['evidence_title']['source_id'], f'A.{node}.00001')
                self.assertEqual(encode_result(result, declared_only=True), original)

    def test_later_sections_and_paths_in_a_title_do_not_supply_a_missing_symbol(self):
        for artifact, claim in (
            ('# 审批\n\n关闭的项目跳过后续审批。\n## NovaBoard 备选方案', 'NovaBoard 的已关闭项目跳过后续审批。'),
            ('# 对象目录 records/v2/\n\n关闭的项目跳过后续审批。', 'records/v2/ 存放已关闭项目。'),
        ):
            with self.subTest(artifact=artifact), self.assertRaisesRegex(ValueError, '字段自身引文'):
                decode_payload(payload(text=claim), stage(artifact))
