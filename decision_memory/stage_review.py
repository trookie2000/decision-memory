"""Source sections and checked disposition records for a single-stage review."""

import json
import re
from collections import Counter, defaultdict

from .sources import FENCE


STRATEGY = 'stage-review'
HEADLINE = re.compile(r'^ {0,3}#{1,6}\s+\S')
POLICY = {'version': 'stage-section-review-v2', 'sections_per_document': 12, 'lines_per_block': 32,
          'heading_pattern': HEADLINE.pattern, 'fence_pattern': FENCE.pattern,
          'citation_basis': 'model-declared-published', 'semantic_certification': False}
DISPOSITIONS = ('covered', 'context', 'superseded', 'unresolved')
NUMBERED_STEP = re.compile(r'^ {0,3}\d+[.)]\s+\S')
FLOW_NODE = r'[A-Za-z_][\w-]*'
FLOW_EDGE = re.compile(r'^\s*(?P<left>' + FLOW_NODE + r')(?:\[[^]]*\]|\{[^}]*\}|\([^)]*\))*\s*-->\s*'
                       r'(?:\|(?P<branch>[^|]{1,80})\|\s*)?(?P<right>' + FLOW_NODE + r')')
FLOW_HEADER = re.compile(r'^\s*(?:flowchart|graph)\s+(?:TD|TB|BT|RL|LR)\b')
WORKFLOW_HINT_POLICY = {'version': 'source-workflow-hints-v1', 'list_groups': 6, 'list_steps': 12,
                        'flow_edges': 24, 'list_pattern': NUMBERED_STEP.pattern, 'edge_pattern': FLOW_EDGE.pattern,
                        'header_pattern': FLOW_HEADER.pattern}


def workflow_hints(sample):
    """Collect declared procedures and flow edges without inferring missing links."""
    artifacts = defaultdict(list)
    for source in sample.catalog.values():
        if source.document_type == 'artifact':
            artifacts[source.node, source.file].append(source)
    lists, edges = [], []
    for sources in artifacts.values():
        steps = []
        fence = language = graph = ''
        for source in sources:
            marker = FENCE.match(source.text)
            if not fence and not marker and NUMBERED_STEP.match(source.text):
                steps.append(source.source_id)
                continue
            if len(steps) >= 2:
                lists.append(steps[:WORKFLOW_HINT_POLICY['list_steps']])
            steps = []
            if marker:
                if not fence:
                    fence, language = marker[1], marker[2].strip().lower()
                elif marker[1].startswith(fence) and not marker[2].strip():
                    fence = language = graph = ''
                continue
            if language == 'mermaid':
                if FLOW_HEADER.match(source.text):
                    graph = source.source_id
                elif graph and (edge := FLOW_EDGE.match(source.text)):
                    edges.append({'graph': graph, 'source_id': source.source_id, 'from': edge['left'],
                                  'to': edge['right'], 'branch': edge['branch'] or ''})
        if len(steps) >= 2:
            lists.append(steps[:WORKFLOW_HINT_POLICY['list_steps']])
    return {'ordered_lists': lists[:WORKFLOW_HINT_POLICY['list_groups']],
            'flow_edges': edges[:WORKFLOW_HINT_POLICY['flow_edges']]}

INSTRUCTIONS = '''
本阶段增加 stage_review_sections。每组是同一材料中从 first 到 last 的原文区间，包含中间所有原文编号。
先按区间核对原文，再对照初稿。对每个有效机制辨认实际对象、入口或动作、触发与例外、结果和已知理由。
用最后有效决定及当前产物判定适用范围。部分修订时保留同一对象其余生效条件，分开同名动作的不同入口和环境。
将有效且可复用的条件写入条目正文，并在该字段引用实际对应的原文。跨段或表格多行共同定义同一机制时逐项选证。
对用来验收的原文，分别核对正常对照、拒绝或异常、适用入口、环境以及可检查的响应或持久化结果。
按实际触发时机区分前置拒绝和执行后的处理。保留可复用的验收方法，把当次标识、测试统计和提交范围留作背景。
测试名和实测结果仅证明已验证的前提与路径。通用保证需要明确规则或当前实现的依据，保留条件语气和剩余未知。
对草稿每条先问是否支撑本阶段交付，并检查其他条目是否已覆盖相同机制和范围。合并重复，移除一次性记录及相邻议题。
只为下一阶段确实需要的实现细节保留名称，使用其来源中的完整限定名称。条件、原因和结论各自选择足以举证的编号。
除原复核字段外，增加 section_checks 数组。每组恰有一项，例如
{"section":"S001","status":"covered","item_indexes":[1],"notes":"哪些已生效的机制与限定条件得到处理"}。
covered 指向引用了本组原文的最终条目序号。多组可指向同一条目。混合区间说明哪些是背景或未决。
其余状态为 context（过程、重复或相邻议题）、superseded（历史方案）和 unresolved（尚未定案），序号数组为空。
判定依据使用 notes 说明，不能把正文漏掉的有效条件只写进检查说明。先完成本组核查，再核对最终序号与引文。
'''


def review_sections(sample):
    documents = defaultdict(list)
    for source in sample.catalog.values():
        if source.document_type in ('dialogue', 'artifact'):
            documents[source.file, source.document_type].append(source)

    sections = []
    for (_, kind), sources in documents.items():
        blocks, first, fence = [], 0, ''
        for index, source in enumerate(sources):
            if index > first and (index - first >= POLICY['lines_per_block']
                                  or (not fence and HEADLINE.match(source.text))):
                blocks.append((sources[first].source_id, sources[index - 1].source_id))
                first = index
            if marker := FENCE.match(source.text):
                if not fence:
                    fence = marker[1]
                elif marker[1].startswith(fence) and not marker[2].strip():
                    fence = ''
        blocks.append((sources[first].source_id, sources[-1].source_id))
        limit = POLICY['sections_per_document']
        step = (len(blocks) + limit - 1) // limit
        for index in range(0, len(blocks), step):
            last_index = min(index + step, len(blocks)) - 1
            sections.append({'section': f'S{len(sections) + 1:03d}', 'document_type': kind,
                             'first': blocks[index][0], 'last': blocks[last_index][1]})
    return sections


def section_packet(sections):
    return '\nstage_review_sections ' + json.dumps(sections, ensure_ascii=False)


def review_audit(checks, sections, sample, result):
    """Bind self-reported dispositions to real sections and published item indexes."""
    from .grounded import encode_result

    positions = {sid: index for index, sid in enumerate(sample.catalog)}
    section_by_id = {row['section']: row for row in sections}
    publication = result.get('publication_review')
    original_indexes = publication['published_item_indexes'] if publication else range(1, len(result['items']) + 1)
    if result.get('grounding_proof', {}).get('status') == 'needs_review':
        original_indexes = ()
    published = {}
    declared = encode_result(result, declared_only=True)['items']
    for index, (original, item) in enumerate(zip(original_indexes, declared), 1):
        cited = {positions[sid] for field in ('conclusion', 'reason', 'boundary') for sid in item[field]['evidence']}
        published[original] = index, cited

    rows = checks if isinstance(checks, list) else []
    occurrences = Counter(row['section'] for row in rows if isinstance(row, dict)
                          and isinstance(row.get('section'), str))
    accepted = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'section', 'status', 'item_indexes', 'notes'}:
            continue
        key, status, indexes, notes = (row[name] for name in ('section', 'status', 'item_indexes', 'notes'))
        if (not isinstance(key, str) or key not in section_by_id or occurrences[key] != 1
                or status not in DISPOSITIONS or not isinstance(notes, str) or not notes.strip()
                or not isinstance(indexes, list) or any(type(index) is not int for index in indexes)
                or len(set(indexes)) != len(indexes) or bool(indexes) != (status == 'covered')):
            continue
        section = section_by_id[key]
        first, last = positions[section['first']], positions[section['last']]
        if any(index not in published or not any(first <= n <= last for n in published[index][1])
               for index in indexes):
            continue
        accepted[key] = {**row, 'published_item_indexes': [published[index][0] for index in indexes]}

    unchecked = [key for key in section_by_id if key not in accepted]
    invalid = len(rows) - len(accepted)
    return {'policy': POLICY['version'], 'input_fingerprint': sample.fingerprint,
            'status': 'complete' if isinstance(checks, list) and not unchecked and not invalid else 'incomplete',
            'semantic_certification': False, 'sections': sections,
            'reported_checks': checks,
            'checks': [accepted[key] for key in section_by_id if key in accepted],
            'unchecked_sections': unchecked, 'invalid_checks': invalid}
