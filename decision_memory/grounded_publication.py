"""Keep independently checked entries from a rejected complete review reply."""

import re
from collections import defaultdict

from .evaluation import digest
from .validation import unwrap_response

PUBLICATION_POLICY = {'version': 'independent-reviewed-items-v1', 'retain': 'whole-validated-item-and-question',
                      'unsupported': 'hold-by-statement; unbound-marker-holds-items',
                      'repair_unavailable': 'reuse-prior-complete-review-on-unsent-or-known-invalid-response',
                      'overflow': 'hold-in-source-order', 'rewrite': False}


def _expanded_bytes(fields):
    return sum(len(ref['quote'].encode('utf-8')) for field in fields for ref in field['evidence'])


def recover_review(payload, sample, policy, issue):
    from .grounded import FIELDS, MAX_EXPANDED_BYTES, MAX_ITEMS, MAX_QUESTIONS, review_payload

    response = unwrap_response(payload)
    if not isinstance(response, dict) or not isinstance(response.get('items'), list):
        return None
    items = response['items']
    questions = response.get('open_questions')
    if not isinstance(questions, list):
        questions = []
    checks = defaultdict(list)
    unresolved, unbound_unsupported = set(), False
    declared = response.get('field_checks')
    if isinstance(declared, list):
        for row in declared:
            if not isinstance(row, dict):
                continue
            index = row.get('item_index')
            if type(index) is int:
                checks[index].append(row)
            if row.get('status') == 'unsupported':
                if isinstance(index, str) and re.fullmatch('[0-9]{1,8}', index):
                    index = int(index)
                if type(index) is int and 1 <= index <= len(items):
                    unresolved.add(index)
                else:
                    unbound_unsupported = True

    compact = {'items': [], 'open_questions': [], 'review_notes': [], 'field_checks': []}
    retained_items, retained_questions, held_items, held_questions = [], [], [], []
    seen_items, remaining = set(), MAX_EXPANDED_BYTES
    for index, item in enumerate(items[:MAX_ITEMS], 1):
        rows = [{**row, 'item_index': 1} for row in checks[index]]
        try:
            if unbound_unsupported or index in unresolved:
                raise ValueError('模型标记了未获支持的字段，保留待复核')
            single = review_payload({**compact, 'items': [item], 'open_questions': [], 'field_checks': rows},
                                    sample, policy=policy)
            if single['grounding_proof']['status'] == 'needs_review':
                raise ValueError('模型在该条目标记了未获支持的字段')
            fields = [single['items'][0][name] for name in FIELDS]
            identity = tuple(field['text'] for field in fields)
            if identity in seen_items:
                raise ValueError('已发布一条完全相同的知识')
            size = _expanded_bytes(fields)
            if size > remaining:
                raise ValueError('剩余引文空间不足，原始条目保留在审计记录')
        except ValueError as error:
            held_items.append({'index': index, 'reason': str(error)[:400]})
            continue
        remaining -= size
        seen_items.add(identity)
        retained_items.append(index)
        compact['items'].append(item)
        compact['field_checks'].extend({**row, 'item_index': len(retained_items)} for row in rows)
    for index, question in enumerate(questions[:MAX_QUESTIONS], 1):
        try:
            single = review_payload({**compact, 'items': [], 'open_questions': [question], 'field_checks': []},
                                    sample, policy=policy)
            size = _expanded_bytes(single['open_questions'])
            if size > remaining:
                raise ValueError('剩余引文空间不足，原始问题保留在审计记录')
        except ValueError as error:
            held_questions.append({'index': index, 'reason': str(error)[:400]})
            continue
        remaining -= size
        retained_questions.append(index)
        compact['open_questions'].append(question)

    result = review_payload(compact, sample, policy=policy)
    result['publication_review'] = {
        'policy': PUBLICATION_POLICY['version'], 'response_digest': digest(payload),
        'validation_issue': str(issue)[:600] or '复核回复存在待核验内容',
        'original_items': len(items), 'original_questions': len(questions),
        'published_item_indexes': retained_items, 'published_question_indexes': retained_questions,
        'items_to_review': held_items, 'questions_to_review': held_questions,
    }
    return result


def validate_publication(result):
    from .grounded import MAX_ITEMS, MAX_QUESTIONS

    record = result['publication_review']
    if (not isinstance(record, dict)
            or set(record) != {'policy', 'response_digest', 'validation_issue', 'original_items', 'original_questions',
                               'published_item_indexes', 'published_question_indexes', 'items_to_review',
                               'questions_to_review'}
            or record['policy'] != PUBLICATION_POLICY['version']
            or not isinstance(record['response_digest'], str) or not re.fullmatch('[a-f0-9]{64}', record['response_digest'])
            or not isinstance(record['validation_issue'], str) or not 1 <= len(record['validation_issue']) <= 600):
        raise ValueError('逐条出卷的审计记录无效')
    for plural, singular, value, limit in (('items', 'item', 'items', MAX_ITEMS),
                                          ('questions', 'question', 'open_questions', MAX_QUESTIONS)):
        total, retained, held = (record['original_' + plural], record[f'published_{singular}_indexes'],
                                 record[plural + '_to_review'])
        if (type(total) is not int or total < 0 or not isinstance(retained, list) or not isinstance(held, list)
                or len(retained) != len(result[value]) or len(retained) + len(held) != min(total, limit)
                or any(type(index) is not int for index in retained)
                or any(not isinstance(row, dict) or set(row) != {'index', 'reason'}
                       or type(row['index']) is not int or not isinstance(row['reason'], str)
                       or not 1 <= len(row['reason']) <= 400 for row in held)):
            raise ValueError('逐条出卷的条目数量或复核信息无效')
        withheld = [row['index'] for row in held]
        if (retained != sorted(retained) or withheld != sorted(withheld)
                or sorted(retained + withheld) != list(range(1, min(total, limit) + 1))):
            raise ValueError('逐条出卷的条目序号不一致')
