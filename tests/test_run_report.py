import unittest

from decision_memory.run_report import render_result_html, render_run_html, render_run_markdown, render_unavailable_stage_html
from decision_memory.sources import make_sample
from decision_memory.storage import render_markdown


class AnswerPresentationTests(unittest.TestCase):
    def test_batch_report_counts_available_answers_and_links_status_pages(self):
        report = {
            'status': 'partial', 'input_scope': 'stage', 'mode': 'grounded',
            'succeeded': 1, 'published': 2, 'review_pending': 1, 'metrics': {},
            'records': [
                {'sample_id': 'R1', 'status': 'success', 'items': 1},
                {'sample_id': 'R2', 'status': 'published_with_review', 'items': 2, 'items_to_review': 3},
                {'sample_id': 'R3', 'status': 'unknown', 'report_available': True},
            ],
        }
        html = render_run_html(report)
        self.assertIn('<h1>作答结果</h1>', html)
        self.assertIn('<dt>已生成答卷</dt><dd>2 / 3</dd>', html)
        self.assertIn('<dt>知识条目</dt><dd>3</dd>', html)
        self.assertNotIn('待复核', html)
        self.assertIn('href="samples/002/result.html">查看答卷', html)
        self.assertIn('href="samples/003/result.html">查看结论状态', html)
        self.assertIn('1 个阶段待复核', render_run_markdown(report))

    def test_empty_answer_states_that_there_are_no_conclusions(self):
        sample = make_sample('**用户：**\n请看产物。', '# 试运行方案', 'analysis')
        result = {
            'sample_id': sample.sample_id, 'stage': 'analysis', 'mode': 'grounded',
            'model': 'fixtures', 'items': [], 'open_questions': [], 'metrics': {},
            'publication_review': {
                'policy': 'fixtures', 'response_digest': 'fixture-digest',
                'original_items': 1, 'original_questions': 1,
                'published_item_indexes': [], 'published_question_indexes': [],
                'validation_issue': '无可采纳依据',
                'items_to_review': [{'index': 1, 'reason': '缺少来源 <line>'}],
                'questions_to_review': [{'index': 1, 'reason': '出处编号无效'}],
            },
        }
        html = render_result_html(result, sample)
        markdown = render_markdown(result)
        self.assertIn('没有可核验的结论', html)
        self.assertNotIn('条目目录', html)
        self.assertNotIn('待复核', html)
        self.assertNotIn('出处编号无效', html)
        self.assertIn('原回复第 1 条知识', markdown)
        self.assertIn('原回复第 1 项待确认事项', markdown)
        self.assertIn('缺少来源 &lt;line&gt;', markdown)
        self.assertNotIn('<line>', markdown)

    def test_unavailable_stage_has_an_escaped_diagnostic_page(self):
        sample = make_sample('**用户：**\n请看产物。', '# 试运行方案', 'analysis')
        html = render_unavailable_stage_html({'status': 'failed', 'error': '收到 <invalid> 响应'}, sample)
        self.assertIn('试运行方案', html)
        self.assertIn('未形成可核验的结论', html)
        self.assertIn('运行失败', html)
        self.assertIn('收到 &lt;invalid&gt; 响应', html)
        self.assertIn('href="../../report.html"', html)
        self.assertNotIn('<invalid>', html)
        waiting = render_unavailable_stage_html({'status': 'not_started'}, sample)
        self.assertIn('等待运行', waiting)
        self.assertIn('未形成可核验的结论', waiting)
        missing = render_unavailable_stage_html({'status': 'needs_review', 'error': '候选待复核'}, sample)
        self.assertIn('未形成可核验的结论', missing)
        self.assertNotIn('待复核', missing)

    def test_batch_report_omits_usage_and_links_only_available_pages(self):
        report = {
            'status': 'partial', 'input_scope': 'stage', 'mode': 'grounded',
            'succeeded': 1, 'failed': 1, 'wall_seconds': 63,
            'metrics': {'calls': 3, 'http_attempts': 3, 'prompt_tokens': None,
                        'known_prompt_tokens': 1234, 'completion_tokens': 321, 'estimated_cost': None},
            'records': [
                {'sample_id': 'R-analysis', 'stage': 'analysis', 'status': 'success', 'items': 5, 'wall_seconds': 40},
                {'sample_id': 'R-design', 'stage': 'design', 'status': 'failed', 'error': '收到 <invalid> 响应'},
            ],
        }
        html = render_run_html(report, sample_titles={'R-analysis': '需求 <评审>', 'R-design': '技术设计'})
        self.assertIn('需求 &lt;评审&gt;', html)
        for label in ('评委运行报告', '模型调用', '模型用量', '估算费用', '总耗时'):
            self.assertNotIn(label, html)
        self.assertIn('href="samples/001/result.html"', html)
        self.assertNotIn('href="samples/002/result.html"', html)
        self.assertIn('收到 &lt;invalid&gt; 响应', html)
        self.assertNotIn('estimated_cost', html)

    def test_answer_shows_fields_and_expandable_quotes_with_no_full_source_index(self):
        dangerous = '在正文保留 <script>alert(1)</script> & 原文。'
        sample = make_sample('**用户：**\n请保留说明。', '# 试运行方案\n' + dangerous + '\n未引用的原文', 'analysis')
        source = sample.catalog['A00002']
        conclusion = {'text': dangerous, 'evidence': [{'source_id': source.source_id, 'file': source.file,
                                                        'line': source.line, 'quote': source.text}],
                      'evidence_linked_turn': {'source_id': source.source_id}}
        item = {'id': 'K001', 'conclusion': conclusion,
                'reason': {'text': '用于本地试运行。', 'evidence': conclusion['evidence']},
                'boundary': {'text': '适用于本地验证。', 'evidence': conclusion['evidence']}}
        result = {'sample_id': sample.sample_id, 'stage': 'analysis', 'mode': 'grounded',
                  'model': 'fixtures', 'items': [item],
                  'open_questions': [{'text': '是否推广到其他环境', 'evidence': []}], 'metrics': {}}
        html = render_result_html(result, sample)
        number = list(sample.catalog).index(source.source_id) + 1
        self.assertIn('试运行方案', html)
        self.assertIn('href="../../report.html"', html)
        self.assertIn('<details class="citation">', html)
        self.assertIn(f'A00002</span> · 第 {source.line} 行', html)
        self.assertEqual(html.count(f'id="source-{number}"'), 1)
        self.assertIn('id="item-1"', html)
        self.assertIn('<h3>理由</h3><p>用于本地试运行。</p>', html)
        self.assertIn('<h3>适用边界</h3><p>适用于本地验证。</p>', html)
        self.assertIn('程序补充的同轮原文', html)
        self.assertIn('程序补充的同轮原文', render_markdown(result))
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt; &amp;', html)
        self.assertNotIn('<script>alert(1)</script>', html)
        for label in ('正式成绩', '待确认事项', '是否推广到其他环境', '原文索引', '未引用的原文', '模型用量'):
            self.assertNotIn(label, html)
