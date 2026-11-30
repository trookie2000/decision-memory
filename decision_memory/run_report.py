"""Offline answer pages and run diagnostics."""
import html
import json

from .report_theme import STYLES
from .sources import NODE_LABELS


STATUS_LABELS = {
    'completed': ('作答完成', 'good'), 'completed_with_review': ('作答完成', 'good'),
    'success': ('已作答', 'good'), 'published_with_review': ('已作答', 'good'),
    'running': ('运行中', 'wait'), 'not_started': ('等待运行', 'idle'),
    'partial': ('部分完成', 'wait'), 'unknown': ('执行状态待确认', 'wait'),
    'needs_review': ('无可核验结论', 'wait'), 'not_completed': ('未完成', 'wait'),
    'failed': ('运行失败', 'error'), 'budget_exhausted': ('达到运行预算', 'wait'),
    'interrupted': ('运行中断', 'error'),
}
PUBLISHED_STATUSES = ('success', 'published_with_review')
ROLE_LABELS = {'user': '用户', 'agent': '助手', 'participant': '参与者', 'artifact': '阶段产物'}


def esc(value):
    return html.escape(str(value), quote=True)


def sample_title(sample):
    """Use the title of the actual stage artifact as a display label."""
    for source in sample.catalog.values():
        if source.document_type == 'artifact' and source.text.startswith('# '):
            if title := source.text[2:].strip():
                return title
    return ''


def page(title, body, *, links=(), brand_target='#top'):
    navigation = ''.join(f'<a href="{esc(href)}">{esc(label)}</a>' for href, label in links)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            f'<title>{esc(title)} · Decision Memory</title><style>{STYLES}</style></head><body>'
            '<header class="masthead"><div class="masthead-inner">'
            f'<a class="brand" href="{esc(brand_target)}">Decision Memory</a>'
            f'<nav aria-label="页面导航">{navigation}</nav></div></header>'
            f'<main class="shell" id="top">{body}</main></body></html>')


def _stage_name(stage):
    return '完整需求' if stage == 'requirement' else NODE_LABELS.get(stage, stage or '阶段')


def _status(value):
    label, tone = STATUS_LABELS.get(value, (value, 'idle'))
    return f'<span class="status status-{tone}">{esc(label)}</span>'


def _citations(field, catalog, anchors):
    citations = []
    for ref in field['evidence']:
        source_id = ref['source_id']
        labels = []
        if role := catalog[source_id].role:
            labels.append(ROLE_LABELS.get(role, role))
        if source_id in field.get('evidence_context', {}).get('added_source_ids', []):
            labels.append('程序补充的流程标题')
        if source_id in field.get('evidence_retrieval', {}).get('added_source_ids', []):
            labels.append('程序检索补充引文')
        if source_id == field.get('evidence_reference', {}).get('source_id'):
            labels.append('程序补充的规范引用')
        if source_id == field.get('evidence_title', {}).get('source_id'):
            labels.append('程序补充的产物标题')
        if source_id == field.get('evidence_linked_turn', {}).get('source_id'):
            labels.append('程序补充的同轮原文')
        location = ' · '.join([str(ref['file']), f'第 {ref["line"]} 行', *labels])
        anchor = anchors.pop(source_id, None)
        quote_id = f' id="{anchor}"' if anchor else ''
        citations.append('<details class="citation"><summary>'
                         f'<span class="source-id">{esc(source_id)}</span> · 第 {esc(ref["line"])} 行</summary>'
                         f'<div class="quote"><p class="quote-location">{esc(location)}</p>'
                         f'<blockquote{quote_id}>{esc(ref["quote"])}</blockquote></div></details>')
    return '<div class="citations">' + ''.join(citations) + '</div>' if citations else ''


def _entry(item, index, catalog, anchors):
    conclusion = item['conclusion']
    sources = _citations(conclusion, catalog, anchors)
    fields = []
    for name, label in (('reason', '理由'), ('boundary', '适用边界')):
        field = item[name]
        if name == 'boundary' and field['text'] == '未说明':
            continue
        style = ' class="unstated"' if field['text'] == '未说明' else ''
        citations = _citations(field, catalog, anchors)
        fields.append(f'<div><h3>{label}</h3><p{style}>{esc(field["text"])}</p>{citations}</div>')
    return (f'<article class="entry" id="item-{index}"><p class="item-id"><code>{esc(item["id"])}</code> · 结论</p>'
            f'<h2>{esc(conclusion["text"])}</h2>{sources}'
            f'<div class="field-grid">{"".join(fields)}</div></article>')


def render_result_html(result, sample):
    source_anchors = {key: f'source-{index}' for index, key in enumerate(sample.catalog, 1)}
    items = result['items']
    stage = _stage_name(result.get('stage', sample.stage))
    title = sample_title(sample) or result['sample_id']
    hero = (f'<header class="hero answer-hero"><span class="stage-label">{esc(stage)}答卷</span>'
            f'<h1>{esc(title)}</h1><div class="answer-meta"><strong>{len(items)} 条知识</strong>'
            f'<code class="sample-id">{esc(result["sample_id"])}</code></div></header>')
    directory = []
    entries = []
    for index, item in enumerate(items, 1):
        directory.append(f'<li><a href="#item-{index}"><code>{esc(item["id"])}</code> '
                         f'<span>{esc(item["conclusion"]["text"])}</span></a></li>')
        entries.append(_entry(item, index, sample.catalog, source_anchors))
    body = hero
    if entries:
        body += ('<div class="answer-layout"><details class="directory" open><summary>条目目录</summary><ul>'
                 + ''.join(directory) + '</ul></details><section class="entry-list" aria-label="知识条目">'
                 + ''.join(entries) + '</section></div>')
    else:
        body += '<p class="entry">本阶段没有可核验的结论。</p>'
    return page(title, body, links=(('../../report.html', '← 作答结果'),),
                brand_target='../../report.html')


def render_unavailable_stage_html(row, sample):
    title = sample_title(sample) or sample.sample_id
    stage = _stage_name(row.get('stage', sample.stage))
    diagnostic = f'<p class="row-error">{esc(row["error"])}</p>' if row.get('error') and row['status'] != 'needs_review' else ''
    body = (f'<header class="hero answer-hero"><span class="stage-label">{esc(stage)}</span>'
            f'<h1>{esc(title)}</h1><div class="answer-meta">{_status(row["status"])}'
            f'<code class="sample-id">{esc(sample.sample_id)}</code></div></header>'
            '<section class="entry"><h2>未形成可核验的结论</h2>' + diagnostic + '</section>')
    return page(title, body, links=(('../../report.html', '← 作答结果'),), brand_target='../../report.html')


BASIS = {'exact-filename': '标准文件名', 'filename-keyword': '文件名关键词', 'title-keyword': '文档标题',
         'ambiguous-filename': '文件名同时指向多个阶段，未猜测', 'ambiguous-title': '标题同时指向多个阶段，未猜测',
         'context-without-speaker-turns': '上下文目录但无发言人标记', 'unrecognized': '未识别阶段', 'empty': '空文件，未读入'}
KIND = {'dialogue': '对话', 'artifact': '阶段产物', 'supplement': '补充材料（时间未知）', None: '未读入'}


def discovery_rows(report):
    """Rows of (requirement, file, kind, stage, basis) plus skipped requirements with reasons."""
    discovery = report.get('input_discovery') or {}
    rows, skipped = [], []
    for item in discovery.get('requirements', []):
        if item.get('error'):
            skipped.append((item['requirement'], item['error']))
        for record in item['files']:
            rows.append((item['requirement'], record['file'].rsplit('/', 2)[-2] + '/' + record['file'].rsplit('/', 1)[-1]
                         if '/' in record['file'] else record['file'],
                         KIND.get(record.get('document_type'), '—') if 'document_type' in record else '—',
                         record.get('stage') or '—', BASIS.get(record.get('basis'), '—')))
    return rows, skipped


def render_run_markdown(report):
    lines = ['# 运行记录', '', f'状态：`{report["status"]}`；输入范围：`{report["input_scope"]}`；模式：`{report["mode"]}`。', '',
             '本报告记录执行与用量，不自动评价自己答案的准确率。人工复核 pending，正式成绩未提供。', '']
    if review_count := report.get('review_pending'):
        lines.extend([f'{report["published"]} 个阶段已出卷，其中 {review_count} 个阶段待复核。', ''])
    lines.extend(['| 样本 | 状态 | 条目 | HTTP 次数 | 耗时（秒） |', '| --- | --- | ---: | ---: | ---: |'])
    for row in report['records']:
        label = row['sample_id'].replace('|', '\\|').replace('\n', ' ')
        metrics = row.get('metrics') or {}
        lines.append(f'| {label} | {row["status"]} | {row.get("items", "—")} | {metrics.get("http_attempts", 0)} | {row.get("wall_seconds", "—")} |')
    lines.extend(['', '## 总用量', '', '```json', json.dumps(report['metrics'], ensure_ascii=False, indent=2), '```', '',
                  '用量缺失保持 null；金额仅按提供的单价估算。失败、草稿和未知调用均计入实际用量。', '',
                  'JSON/Markdown/HTML 位于各样本目录。HTML 可点击来源查看本次原文；calls 保留请求正文、响应与回执。', '',
                  'unknown 表示无法确认服务端完成情况：先核对原回执，不自动重发。', ''])
    for row in report['records']:
        if row.get('error'):
            lines.extend([f'## {row["sample_id"]} · {row["status"]}', '', row['error'], ''])
    rows, skipped = discovery_rows(report)
    if skipped:
        lines.extend(['## 未运行的需求', ''] + [f'- {name}：{reason}' for name, reason in skipped] + [''])
    if rows:
        lines.extend(['## 输入文件识别', '', '程序按文件名和标题识别阶段；识别不了的作为补充材料读入，不猜测先后。', '',
                      '| 需求 | 文件 | 类型 | 阶段 | 依据 |', '| --- | --- | --- | --- | --- |'])
        lines.extend('| ' + ' | '.join(str(cell).replace('|', '\\|') for cell in row) + ' |' for row in rows)
        lines.append('')
    return '\n'.join(lines)


def render_run_html(report, *, sample_titles=None):
    records = report['records']
    titles = sample_titles or {}
    rows = []
    for index, row in enumerate(records, 1):
        sample_id, status = row['sample_id'], row['status']
        title = titles.get(sample_id) or sample_id
        identifier = f'<code class="sample-id">{esc(sample_id)}</code>' if title != sample_id else ''
        is_published = status in PUBLISHED_STATUSES
        link = ''
        if is_published or row.get('report_available'):
            label = '查看答卷' if is_published else '查看结论状态'
            link = (f'<a class="stage-link" href="samples/{index:03d}/result.html">'
                    f'{label} <span aria-hidden="true">↗</span></a>')
        error = ''
        if not is_published and status != 'needs_review' and row.get('error'):
            error = f'<p class="row-error">{esc(row["error"])}</p>'
        items = f'<span>{row["items"]} 条</span>' if type(row.get('items')) is int else ''
        rows.append(f'<li class="stage-row"><div><span class="stage-label">{esc(_stage_name(row.get("stage")))}</span>'
                    f'<h3>{esc(title)}</h3>{identifier}</div><div class="row-meta">{_status(status)}{items}</div>'
                    f'{link}{error}</li>')
    published = [row for row in records if row['status'] in PUBLISHED_STATUSES]
    item_count = sum(row.get('items', 0) for row in published)
    body = ('<header class="hero"><div class="hero-head"><h1>作答结果</h1>'
            f'{_status(report["status"])}</div></header>'
            f'<dl class="stats"><div><dt>已生成答卷</dt><dd>{len(published)} / {len(records)}</dd></div>'
            f'<div><dt>知识条目</dt><dd>{item_count}</dd></div></dl>'
            + '<section class="section" id="answers"><header class="section-heading"><h2>阶段答卷</h2></header>'
            + '<ol class="stage-list">' + ''.join(rows) + '</ol></section>')
    discovered, skipped = discovery_rows(report)
    if skipped:
        body += ('<section class="section" id="skipped"><header class="section-heading"><h2>未运行的需求</h2></header><ul>'
                 + ''.join('<li>' + esc(name) + '：' + esc(reason) + '</li>' for name, reason in skipped) + '</ul></section>')
    if discovered:
        body += ('<section class="section" id="inputs"><header class="section-heading"><h2>输入文件识别</h2></header>'
                 '<p>程序按文件名和标题识别阶段；识别不了的作为补充材料读入，不猜测先后。</p>'
                 '<table><thead><tr><th>需求</th><th>文件</th><th>类型</th><th>阶段</th><th>依据</th></tr></thead><tbody>' +
                 ''.join('<tr>' + ''.join('<td>' + esc(cell) + '</td>' for cell in row) + '</tr>' for row in discovered) +
                 '</tbody></table></section>')
    return page('作答结果', body, links=(('#answers', '阶段答卷'),))
