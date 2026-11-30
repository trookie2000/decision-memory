import unittest

from decision_memory.sources import make_sample


class StageReviewTests(unittest.TestCase):
    def test_workflow_hints_preserve_actual_list_and_flow_dependencies(self):
        from decision_memory.stage_review import workflow_hints

        sample = make_sample('用户：按最终流程执行。', '\n'.join([
            '1. 先核对请求。',
            '2. 通过后写入。',
            '```text',
            '1. 示例文本',
            '2. 不是真正流程',
            '```',
            '```mermaid',
            'flowchart TD',
            'A["请求"] --> B{"通过"}',
            'B -->|是| C["写入"]',
            'B -->|否| D["拒绝"]',
            '```',
        ]), 'design')
        result = workflow_hints(sample)
        self.assertEqual(result['ordered_lists'], [['A00001', 'A00002']])
        self.assertEqual(result['flow_edges'], [
            {'graph': 'A00008', 'source_id': 'A00009', 'from': 'A', 'to': 'B', 'branch': ''},
            {'graph': 'A00008', 'source_id': 'A00010', 'from': 'B', 'to': 'C', 'branch': '是'},
            {'graph': 'A00008', 'source_id': 'A00011', 'from': 'B', 'to': 'D', 'branch': '否'},
        ])

    def test_sections_keep_table_rows_and_different_occurrences(self):
        from decision_memory.stage_review import review_sections

        sample = make_sample('User: Keep both branches.\nAgent: Accepted.',
                             '## Result\n| Route | Evidence |\n| One | Retry |\n'
                             '## Result\n| Two | Stop |', 'design')
        sections = review_sections(sample)
        self.assertEqual([(row['first'], row['last']) for row in sections],
                         [('D00001', 'D00002'), ('A00001', 'A00003'), ('A00004', 'A00005')])
        self.assertEqual(len({row['section'] for row in sections}), 3)

    def test_unheaded_material_is_bounded_and_fully_represented(self):
        from decision_memory.stage_review import review_sections

        sample = make_sample('\n'.join(f'Action {n}' for n in range(1, 601)),
                             'Final recorded plan.', 'analysis')
        dialogue = [row for row in review_sections(sample) if row['document_type'] == 'dialogue']
        self.assertLessEqual(len(dialogue), 12)
        self.assertEqual(dialogue[0]['first'], 'D00001')
        self.assertEqual(dialogue[-1]['last'], 'D00600')
        self.assertTrue(all(int(first['last'][1:]) + 1 == int(second['first'][1:])
                            for first, second in zip(dialogue, dialogue[1:])))

    def test_fenced_headings_stay_in_their_real_section(self):
        from decision_memory.stage_review import review_sections

        sample = make_sample('User: Keep both branches.',
                             '# Plan\n```sh\n# command comment\necho example\n```\nActual rule.', 'design')
        artifact = [row for row in review_sections(sample) if row['document_type'] == 'artifact']
        self.assertEqual([(row['first'], row['last']) for row in artifact], [('A00001', 'A00006')])

    def test_audit_claim_must_point_to_a_published_item_citing_that_section(self):
        from decision_memory.stage_review import review_audit, review_sections

        sample = make_sample('User: Keep the counterpart.', '# Approved\nFinal rule.', 'design')
        sections = review_sections(sample)
        field = {'text': 'Final rule.', 'evidence': [{'source_id': 'A00002'}]}
        other = {'text': '未说明', 'evidence': []}
        result = {'items': [{'conclusion': field, 'reason': other, 'boundary': other}], 'open_questions': [],
                  'publication_review': {'published_item_indexes': [2]}}
        artifact = sections[1]['section']
        rows = [{'section': sections[0]['section'], 'status': 'covered',
                 'item_indexes': [2], 'notes': 'Source check.'},
                {'section': artifact, 'status': 'covered',
                 'item_indexes': [2], 'notes': 'Surviving original index.'}]
        audit = review_audit(rows, sections, sample, result)
        self.assertEqual(audit['status'], 'incomplete')
        self.assertEqual(audit['checks'], [{**rows[1], 'published_item_indexes': [1]}])
        self.assertEqual(audit['unchecked_sections'], [sections[0]['section']])
        self.assertFalse(audit['semantic_certification'])

    def test_supplemental_citations_do_not_count_as_model_selected_coverage(self):
        from decision_memory.citation_retrieval import RETRIEVAL_POLICY
        from decision_memory.stage_review import review_audit, review_sections

        sample = make_sample('User: Keep the counterpart.',
                             '## Choice\n共同边界保持最新。\n## Example\n共同边界属于举例。', 'design')
        sections = review_sections(sample)
        example = sections[-1]['section']
        conclusion = {'text': sample.catalog['A00002'].text,
                      'evidence': [{'source_id': sid, 'quote': sample.catalog[sid].text} for sid in ('A00002', 'A00004')],
                      'evidence_retrieval': {'policy': RETRIEVAL_POLICY['policy'], 'declared_source_ids': ['A00002'],
                                             'added_source_ids': ['A00004'],
                                             'matches': [{'source_id': 'A00004', 'anchors': ['共同边', '同边界']}]}}
        other = {'text': '未说明', 'evidence': []}
        result = {'items': [{'conclusion': conclusion, 'reason': other, 'boundary': other}], 'open_questions': []}
        claim = {'section': example, 'status': 'covered', 'item_indexes': [1], 'notes': 'Example was selected.'}
        audit = review_audit([claim], sections, sample, result)
        self.assertIn(example, audit['unchecked_sections'])
        self.assertEqual(audit['checks'], [])

    def test_strict_mode_draft_does_not_claim_publication(self):
        from decision_memory.stage_review import review_audit, review_sections

        sample = make_sample('User: Keep the branch.', 'Approved rule.', 'design')
        sections = review_sections(sample)
        field = {'text': 'Approved rule.', 'evidence': [{'source_id': 'A00001'}]}
        other = {'text': '未说明', 'evidence': []}
        result = {'items': [{'conclusion': field, 'reason': other, 'boundary': other}], 'open_questions': [],
                  'grounding_proof': {'status': 'needs_review'}}
        claim = {'section': sections[-1]['section'], 'status': 'covered', 'item_indexes': [1], 'notes': 'Draft only.'}
        audit = review_audit([claim], sections, sample, result)
        self.assertEqual(audit['checks'], [])

    def test_malformed_section_records_are_diagnostic(self):
        from decision_memory.stage_review import review_audit, review_sections

        sample = make_sample('User: Keep the counterpart.', 'Final rule.', 'analysis')
        sections = review_sections(sample)
        section = sections[0]['section']
        duplicate = {'section': section, 'status': 'context', 'item_indexes': [], 'notes': 'Background.'}
        audit = review_audit([duplicate, duplicate, {'section': []}], sections, sample,
                             {'items': [], 'open_questions': []})
        self.assertEqual(audit['status'], 'incomplete')
        self.assertEqual(audit['unchecked_sections'], [r['section'] for r in sections])
        self.assertFalse(audit['checks'])
