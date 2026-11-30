"""Explicit structural context supplied from artifacts and the cited dialogue turn.

Additional references preserve the model's original evidence and are labelled as program supplied.
"""
import re

from .field_grounding import LITERAL_POLICY_V2, stage_symbol_present, stage_symbols

FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})([^`~]*)$')
ARROW = re.compile(r'^\s+(?:->|→|=>|-->)')
CONTEXT_POLICY = {'policy': 'flow-header-v1', 'source_role': 'artifact',
                  'fences': ['', 'text', 'plaintext'], 'header': 'first-unindented-line',
                  'body': 'all-indented-with-at-least-one-arrow', 'fence_pattern': FENCE.pattern,
                  'arrow_pattern': ARROW.pattern, 'semantic_certification': False}
CHECKLIST_ITEM = re.compile(r'^(?P<marker> {0,3}[-+*])[ \t]+\[[ xX]\][ \t]+(?P<text>\S.*)$')
NORMATIVE_LINK_V1 = re.compile(
    r'^(?:已|请)?(?:按(?:照)?|依照|参照|遵循|遵照|per)[ \t]*'
    r'\[(?P<label>[A-Za-z0-9][A-Za-z0-9_-]*(?:\.md)?)\]'
    r'\((?:(?:\.{1,2}|[A-Za-z0-9_-]+)/)*(?P<name>[A-Za-z0-9][A-Za-z0-9_-]*)\.md(?:#[\w.-]+)?\)'
    r'(?:[ \t]*§[ \t]*\d+(?:\.\d+)*)?[ \t]*(?:逐项)?(?:核对|检查|核查|review|check)[。.]?[ \t]*$', re.I)
NORMATIVE_LINK = re.compile(
    r'^(?:已|请)?(?:按(?:照)?|依照|参照|遵循|遵照|per)[ \t]*'
    r'\[(?P<label>[^\W_][\w-]*(?:\.md)?)\]'
    r'\((?:(?:\.{1,2}|[\w-]+)/)*(?P<name>[^\W_][\w-]*)\.md(?:#[\w.-]+)?\)'
    r'(?:[ \t]*§[ \t]*\d+(?:\.\d+)*)?[ \t]*(?:逐项)?'
    r'(?:(?:核对|检查|核查)(?:[ \t]*[\u3400-\u9fff]{1,16})?|review|check)[。.]?[ \t]*$', re.I)
REFERENCE_V1_POLICY = {'policy': 'adjacent-checklist-reference-v1', 'source_role': 'artifact',
                       'markdown_item': CHECKLIST_ITEM.pattern, 'normative_link': NORMATIVE_LINK_V1.pattern,
                       'one_adjacent_sibling': True, 'maximum_additions': 1, 'semantic_certification': False}
REFERENCE_POLICY = {**REFERENCE_V1_POLICY, 'policy': 'adjacent-checklist-reference-v2',
                    'normative_link': NORMATIVE_LINK.pattern, 'native_name_requires_delimiter': True}
ROOT_HEADING = re.compile(r'^ {0,3}#[ \t]+\S')
TITLE_NAME = re.compile(r'[A-Z][A-Za-z0-9]{2,}')
ARTIFACT_TITLE_POLICY = {'policy': 'same-artifact-root-title-v1', 'title_line': 1, 'heading': ROOT_HEADING.pattern,
                         'name': TITLE_NAME.pattern, 'identity': 'source-node-and-path',
                         'maximum_additions': 1, 'semantic_certification': False}
QUALIFIED_TURN_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:(?:\.|::|#)[A-Za-z_][A-Za-z0-9_]*)+')
TURN_ROLES = frozenset(('user', 'agent', 'participant'))
TURN_EVIDENCE_POLICY = {'policy': 'same-turn-identifier-v1', 'source_type': 'dialogue', 'roles': sorted(TURN_ROLES),
                        'identity': 'source-node-path-role-and-message', 'name': QUALIFIED_TURN_NAME.pattern,
                        'requires_sibling_declaration': True, 'maximum_line_distance': 4, 'maximum_additions': 1,
                        'anchor': 'nearest-model-declared-source', 'semantic_certification': False}
TURN_FIELDS = ('conclusion', 'reason', 'boundary')


def _document_identity(source_id, source):
    namespace = source_id.rsplit('.', 1)[0] if '.' in source_id else source.node
    return namespace, source.file


def flow_context(sample):
    groups, mapping = {}, {}
    for key, source in sample.catalog.items():
        if source.role == 'artifact':
            groups.setdefault(_document_identity(key, source), []).append((key, source))
    for (_, filename), rows in groups.items():
        opening, fence, block, eligible = None, None, [], False
        for key, source in sorted(rows, key=lambda row: row[1].line):
            match = FENCE.fullmatch(source.text)
            if opening is None:
                if match:
                    opening, fence, block = source.line, match[1], []
                    eligible = match[2].strip() in CONTEXT_POLICY['fences']
                continue
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                if eligible and len(block) >= 2:
                    header_id, header = block[0]
                    body = block[1:]
                    if (header.text == header.text.lstrip() and not ARROW.match(' ' + header.text)
                            and all(row.text != row.text.lstrip() for _, row in body)
                            and any(ARROW.match(row.text) for _, row in body)):
                        for body_id, _ in body:
                            mapping[body_id] = {'file': filename, 'opening_line': opening,
                                                'closing_line': source.line, 'header_source_id': header_id}
                opening, fence, block = None, None, []
            else:
                block.append((key, source))
    return mapping


def add_flow_headers(declared, mapping, max_refs):
    expanded, blocks = list(declared), {}
    for key in declared:
        if key not in mapping:
            continue
        context = mapping[key]
        header = context['header_source_id']
        if header in declared:
            continue
        if header not in blocks:
            blocks[header] = {**context, 'anchor_source_ids': []}
            expanded.append(header)
        blocks[header]['anchor_source_ids'].append(key)
    if len(expanded) > max_refs:
        raise ValueError('加入流程标题后来源超过16个，不得截断结构上下文')
    record = None
    if blocks:
        record = {'policy': CONTEXT_POLICY['policy'], 'declared_source_ids': list(declared),
                  'added_source_ids': expanded[len(declared):], 'blocks': list(blocks.values())}
    return expanded, record


def declared_source_ids(field):
    """Validate the record before reconstructing the model's original selection."""
    actual = [ref['source_id'] for ref in field['evidence']]
    context = field.get('evidence_context')
    if context is None:
        return actual
    if (not isinstance(context, dict)
            or set(context) != {'policy', 'declared_source_ids', 'added_source_ids', 'blocks'}
            or context['policy'] != CONTEXT_POLICY['policy']):
        raise ValueError('流程标题上下文记录无效')
    declared, added = context['declared_source_ids'], context['added_source_ids']
    if (not isinstance(declared, list) or not isinstance(added, list) or not added
            or any(not isinstance(key, str) for key in declared + added)
            or declared + added != actual or len(set(actual)) != len(actual)
            or not isinstance(context['blocks'], list) or len(context['blocks']) != len(added)):
        raise ValueError('流程标题上下文与字段引文不一致')
    for header, block in zip(added, context['blocks']):
        if (not isinstance(block, dict)
                or set(block) != {'file', 'opening_line', 'closing_line', 'header_source_id', 'anchor_source_ids'}
                or block['header_source_id'] != header or not isinstance(block['file'], str)
                or type(block['opening_line']) is not int or type(block['closing_line']) is not int
                or not block['opening_line'] < block['closing_line']
                or not isinstance(block['anchor_source_ids'], list) or not block['anchor_source_ids']
                or any(key not in declared for key in block['anchor_source_ids'])):
            raise ValueError('流程标题结构记录无效')
    return declared


def checklist_references(sample, *, policy=REFERENCE_POLICY):
    groups, mapping = {}, {}
    for key, source in sample.catalog.items():
        if source.document_type == 'artifact' and source.file.lower().endswith('.md'):
            groups.setdefault((source.node, source.file), []).append((key, source))
    for rows in groups.values():
        previous, fence, comment = None, None, False
        for key, source in sorted(rows, key=lambda row: row[1].line):
            if marker := FENCE.fullmatch(source.text):
                if fence is not None:
                    if marker[1].startswith(fence) and not marker[2].strip():
                        fence = None
                elif not comment:
                    fence = marker[1]
                previous = None
                continue
            if fence is not None or comment or '<!--' in source.text:
                if fence is None:
                    comment = '-->' not in source.text
                previous = None
                continue
            item = CHECKLIST_ITEM.fullmatch(source.text)
            link = re.fullmatch(policy['normative_link'], item['text'], re.I) if item else None
            if link and link['label'].removesuffix('.md') == link['name']:
                previous = (source.line, item['marker'], key, link['name'])
                continue
            if (previous and item and source.line == previous[0] + 1 and item['marker'] == previous[1]
                    and '](' not in item['text']):
                mapping[key] = {'source_id': previous[2], 'anchor_source_id': key, 'name': previous[3]}
            previous = None
    return mapping


def add_checklist_reference(value, ids, mapping, max_refs, *, policy=REFERENCE_POLICY):
    if len(ids) >= max_refs:
        return None
    candidates = []
    for anchor in value['evidence']:
        if anchor not in mapping:
            continue
        record = mapping[anchor]
        name = re.escape(record['name'])
        if not name.isascii() and policy.get('native_name_requires_delimiter'):
            exact = rf'(?:《{name}(?:\.md)?》|“{name}(?:\.md)?”|`{name}(?:\.md)?`|{name}\.md(?![\w.-]))'
        else:
            exact = rf'(?<![A-Za-z0-9_.-]){name}(?:\.md)?(?![A-Za-z0-9_-]|\.[A-Za-z0-9_])'
        if record['source_id'] not in ids and re.search(exact, value['text']):
            candidates.append(record)
    if len(candidates) != 1:
        return None
    record, = candidates
    ids.append(record['source_id'])
    return {'policy': policy['policy'], **record}


def without_checklist_reference(field):
    record = field.get('evidence_reference')
    if record is None:
        return field
    ids = [ref['source_id'] for ref in field['evidence']]
    if (not isinstance(record, dict) or set(record) != {'policy', 'source_id', 'anchor_source_id', 'name'}
            or record['policy'] not in (REFERENCE_POLICY['policy'], REFERENCE_V1_POLICY['policy'])
            or not isinstance(record['name'], str)
            or not ids or record['source_id'] != ids[-1] or record['anchor_source_id'] not in ids[:-1]):
        raise ValueError('规范引用记录与字段引文不一致')
    return {key: value for key, value in field.items() if key != 'evidence_reference'} | {'evidence': field['evidence'][:-1]}


def artifact_titles(sample):
    titles = {}
    for key, source in sample.catalog.items():
        if (source.document_type == 'artifact' and source.line == ARTIFACT_TITLE_POLICY['title_line']
                and ROOT_HEADING.match(source.text)):
            names = {symbol for symbol in stage_symbols(source.text) if TITLE_NAME.fullmatch(symbol)}
            if names:
                titles[_document_identity(key, source)] = (key, names)
    return titles


def add_artifact_title(value, ids, sample, titles, max_refs):
    if len(ids) >= max_refs:
        return None
    names = {symbol for symbol in stage_symbols(value['text']) if TITLE_NAME.fullmatch(symbol)}
    missing = {name for name in names if not any(stage_symbol_present(name, sample.catalog[key].text) for key in ids)}
    if not missing:
        return None
    candidates = {}
    for anchor in value['evidence']:
        source = sample.catalog[anchor]
        if source.document_type != 'artifact' or source.line <= ARTIFACT_TITLE_POLICY['title_line']:
            continue
        title = titles.get(_document_identity(anchor, source))
        if title and title[0] not in ids and (matched := title[1] & missing):
            candidates.setdefault(title[0], (anchor, sorted(matched)))
    if len(candidates) != 1:
        return None
    (key, (anchor, matched)), = candidates.items()
    ids.append(key)
    return {'policy': ARTIFACT_TITLE_POLICY['policy'], 'source_id': key, 'anchor_source_id': anchor, 'symbols': matched}


def without_artifact_title(field):
    record = field.get('evidence_title')
    if record is None:
        return field
    ids = [ref['source_id'] for ref in field['evidence']]
    if (not isinstance(record, dict) or set(record) != {'policy', 'source_id', 'anchor_source_id', 'symbols'}
            or record['policy'] != ARTIFACT_TITLE_POLICY['policy']
            or not isinstance(record['symbols'], list) or not record['symbols']
            or any(not isinstance(name, str) or not TITLE_NAME.fullmatch(name) for name in record['symbols'])
            or not ids or record['source_id'] != ids[-1] or record['anchor_source_id'] not in ids[:-1]):
        raise ValueError('产物标题补证记录与字段引文不一致')
    return {key: value for key, value in field.items() if key != 'evidence_title'} | {'evidence': field['evidence'][:-1]}


def _turn_identity(source_id, source, speakers):
    role, message = speakers.get(source_id, (None, None))
    if source.document_type != 'dialogue' or role not in TURN_ROLES or message is None:
        return None
    return (*_document_identity(source_id, source), source.node, role, message)


def add_linked_turn(value, ids, item, sample, speakers, max_refs, *, literal_policy=LITERAL_POLICY_V2):
    """Copy one exact declaration from a nearby, already-cited line in the same dialogue turn."""
    if len(ids) >= max_refs:
        return None
    catalog = sample.catalog
    anchors = [(key, turn) for key in value['evidence'] if (turn := _turn_identity(key, catalog[key], speakers))]
    if not anchors:
        return None
    missing = {name for name in stage_symbols(value['text'], policy=literal_policy) if QUALIFIED_TURN_NAME.fullmatch(name)
               and not any(stage_symbol_present(name, catalog[key].text) for key in ids)}
    if not missing:
        return None
    siblings = {key for field in TURN_FIELDS for key in item[field]['evidence']} - set(ids)
    candidates = []
    for key in sorted(siblings):
        source = catalog[key]
        turn = _turn_identity(key, source, speakers)
        linked = [(distance, anchor) for anchor, anchor_turn in anchors if anchor_turn == turn
                  and 0 < (distance := abs(catalog[anchor].line - source.line)) <= TURN_EVIDENCE_POLICY['maximum_line_distance']]
        if linked and (matched := missing.intersection(stage_symbols(source.text, policy=literal_policy))):
            _, anchor = min(linked, key=lambda pair: pair[0])
            candidates.append((key, anchor, sorted(matched)))
    if len(candidates) != 1:
        return None
    (key, anchor, matched), = candidates
    ids.append(key)
    return {'policy': TURN_EVIDENCE_POLICY['policy'], 'source_id': key, 'anchor_source_id': anchor, 'symbols': matched}


def without_linked_turn(field):
    record = field.get('evidence_linked_turn')
    if record is None:
        return field
    ids = [ref['source_id'] for ref in field['evidence']]
    if (not isinstance(record, dict) or set(record) != {'policy', 'source_id', 'anchor_source_id', 'symbols'}
            or record['policy'] != TURN_EVIDENCE_POLICY['policy']
            or not isinstance(record['symbols'], list) or not record['symbols']
            or any(not isinstance(name, str) or not QUALIFIED_TURN_NAME.fullmatch(name) for name in record['symbols'])
            or sorted(set(record['symbols'])) != record['symbols']
            or not ids or record['source_id'] != ids[-1] or record['source_id'] in ids[:-1]
            or record['anchor_source_id'] not in ids[:-1]):
        raise ValueError('同轮对话补证记录与字段引文不一致')
    return {key: value for key, value in field.items() if key != 'evidence_linked_turn'} | {'evidence': field['evidence'][:-1]}
