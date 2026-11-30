import copy
import unittest
from dataclasses import replace

from decision_memory.context_sources import TURN_EVIDENCE_POLICY, add_linked_turn, without_linked_turn
from decision_memory.requirements import assemble_requirement
from decision_memory.sources import index_materials, model_speakers


DECLARATION = '两项信息都在 `archive_widget.payload` 中。'
DIALOGUE = '**AGENT：**\n第一项保留列表供编辑器使用。\n第二项保留查询链接。\n' + DECLARATION


def sample(dialogue=DIALOGUE):
    return index_materials(dialogue, '# 定稿\n保留列表与查询链接。', 'design', 'REQ-ARCHIVE',
                           '技术设计确认记录.md', '技术方案.md')


def item(anchors=('D00002', 'D00003'), siblings=('D00004',), identifier='archive_widget.payload'):
    return {'conclusion': {'text': f'旧版在 `{identifier}` 中保留列表和查询链接。', 'evidence': list(anchors)},
            'reason': {'text': '两项信息在同一配置中存储。', 'evidence': list(siblings)},
            'boundary': {'text': '未说明', 'evidence': []}}


def augment(raw, material, *, max_refs=16, speakers=None):
    field = raw['conclusion']
    ids = list(field['evidence'])
    record = add_linked_turn(field, ids, raw, material, speakers or model_speakers(material), max_refs)
    return ids, record


class LinkedTurnEvidenceTests(unittest.TestCase):
    def test_unique_sibling_declaration_in_the_same_turn_supplies_the_missing_identifier(self):
        raw = item()
        before = copy.deepcopy(raw)
        ids, record = augment(raw, sample())
        self.assertEqual(ids, ['D00002', 'D00003', 'D00004'])
        self.assertEqual(record, {'policy': TURN_EVIDENCE_POLICY['policy'], 'source_id': 'D00004',
                                  'anchor_source_id': 'D00003', 'symbols': ['archive_widget.payload']})
        self.assertEqual(raw, before)
        field = {'text': raw['conclusion']['text'], 'evidence': [{'source_id': sid} for sid in ids],
                 'evidence_linked_turn': record}
        self.assertEqual(without_linked_turn(field), {'text': raw['conclusion']['text'], 'evidence': field['evidence'][:-1]})
        for update in ({'anchor_source_id': 'D00004'}, {'source_id': 'D00002'}, {'symbols': ['MiB']},
                       {'symbols': ['archive_widget.payload', 'archive_widget.payload']}, {'policy': 'unknown'}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                without_linked_turn({**field, 'evidence_linked_turn': {**record, **update}})

    def test_different_turn_or_file_cannot_supply_the_identifier(self):
        another_turn = sample(DIALOGUE.replace(DECLARATION, '**AGENT：**\n' + DECLARATION))
        raw = item(siblings=('D00005',))
        self.assertEqual(augment(raw, another_turn), (['D00002', 'D00003'], None))
        material = sample()
        speakers = model_speakers(material)
        material.catalog['D00004'] = replace(material.catalog['D00004'], file='later.md')
        self.assertEqual(augment(item(), material, speakers=speakers), (['D00002', 'D00003'], None))

    def test_code_blocks_and_distant_lines_do_not_establish_a_nearby_dialogue_link(self):
        fenced = sample(DIALOGUE.replace(DECLARATION, '```sql\n' + DECLARATION + '\n```'))
        self.assertEqual(augment(item(siblings=('D00005',)), fenced), (['D00002', 'D00003'], None))
        distant = sample(DIALOGUE.replace(DECLARATION, '\n' * 4 + DECLARATION))
        self.assertEqual(augment(item(siblings=('D00008',)), distant), (['D00002', 'D00003'], None))

    def test_different_stage_with_the_same_filename_and_turn_cannot_supply_the_identifier(self):
        stage = sample()
        requirement = assemble_requirement('REQ-X', [('N1', 'analysis', stage), ('N2', 'design', stage)])
        anchors = ('D.N1.00002', 'D.N1.00003')
        speakers = {key: (source.role, source.message) for key, source in requirement.catalog.items()}
        self.assertEqual(augment(item(anchors, ('D.N2.00004',)), requirement, speakers=speakers), (list(anchors), None))

    def test_only_exact_qualified_identifiers_and_declared_sibling_quotes_are_eligible(self):
        for name in ('MiB', 'NovaBoard', '/api/v3/metrics', '$archive_widget.payload'):
            with self.subTest(name=name):
                material = sample(DIALOGUE.replace('archive_widget.payload', name))
                self.assertEqual(augment(item(identifier=name), material), (['D00002', 'D00003'], None))
        self.assertEqual(augment(item(siblings=()), sample()), (['D00002', 'D00003'], None))
        suffix = sample(DIALOGUE.replace('archive_widget.payload', 'archive_widget.payload_alias'))
        self.assertEqual(augment(item(), suffix), (['D00002', 'D00003'], None))

    def test_multiple_candidate_lines_and_reference_limit_leave_the_existing_sources_unchanged(self):
        ambiguous = sample(DIALOGUE + '\n仍按 `archive_widget.payload` 保存。')
        self.assertEqual(augment(item(siblings=('D00004', 'D00005')), ambiguous), (['D00002', 'D00003'], None))
        self.assertEqual(augment(item(), sample(), max_refs=2), (['D00002', 'D00003'], None))
        self.assertEqual(augment(item(anchors=('D00003', 'D00004')), sample()), (['D00003', 'D00004'], None))
