"""Bounded source retrieval and necessary literal bindings, never semantic certification."""
import math
import re
from collections import Counter
from functools import partial

from .evaluation import digest
from .evidence_ids import reference_catalog
from .grounded_atoms import BYTE_MULTIPLIERS

SYMBOLS = re.compile(
    r'(?<![A-Za-z0-9_])(?:@[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+'
    r'|/?[A-Za-z_][A-Za-z0-9_-]*(?:/(?:[A-Za-z0-9_.-]+|\{[A-Za-z_][A-Za-z0-9_]*\}))+'
    r'|[A-Za-z_][A-Za-z0-9_]*(?:(?:\.|::|#)[A-Za-z_][A-Za-z0-9_]*)+'
    r'|(?:[A-Z][a-z0-9]+|[a-z][a-z0-9]*)(?:[A-Z][A-Za-z0-9]*)+'
    r'|[A-Z]{2,}[a-z][A-Za-z0-9]*)(?![A-Za-z0-9_])')
# Older saved snapshots were checked before support for URI template segments.
LEGACY_SYMBOLS = re.compile(SYMBOLS.pattern.replace(
    r'(?:/(?:[A-Za-z0-9_.-]+|\{[A-Za-z_][A-Za-z0-9_]*\}))+', r'(?:/[A-Za-z0-9_.-]+)+'))
GENERIC = frozenset(('HTTP', 'HTTPS', 'JSON', 'API', 'CLI', 'SDK', 'UI', 'ID', 'SQL', 'HTML', 'CSS', 'JS', 'TS'))
CHINESE = re.compile(r'[\u3400-\u9fff]+')
LITERAL_POLICY = {'policy': 'source-symbols-v1', 'symbols': SYMBOLS.pattern, 'generic': sorted(GENERIC),
                  'matching': 'complete-identifier-or-qualified-path-v1'}

_IDENTIFIER = r'[A-Za-z_][A-Za-z0-9_]*'
_MEMBER = rf'(?:\.|::|#){_IDENTIFIER}'
_PLACEHOLDER = rf'(?:<{_IDENTIFIER}>|\{{{_IDENTIFIER}\}})'
# A slash or placeholder delimiter ends each run. Keep malformed suffixes from retrying shorter runs.
_PATH_PART = rf'(?:[A-Za-z0-9_.-]*+{_PLACEHOLDER}[A-Za-z0-9_.-]*+|[A-Za-z0-9_.-]++)'
_PATH_ROOT = rf'(?:[A-Za-z_][A-Za-z0-9_.-]*+|{_PLACEHOLDER}[A-Za-z0-9_.-]*+|\.\.?)'
_PATH_REST = rf'{_PATH_PART}(?:/{_PATH_PART})*/?'
_PATH_END = r'(?![A-Za-z0-9_$@/{}<*-]|\.++[A-Za-z0-9_$@/{}<*-])'
_ELLIPSIS_PREFIXES = ('.../', '…/')
_ELLIPSIS_PREFIX = '(?:' + '|'.join(map(re.escape, _ELLIPSIS_PREFIXES)) + ')'
# A relative one-segment directory needs a delimiter after its trailing slash.
_STAGE_PATH = (rf'(?:{_ELLIPSIS_PREFIX}{_PATH_REST}|@[A-Za-z0-9_-]+/{_PATH_REST}|/{_PATH_ROOT}/(?:{_PATH_REST})?'
               rf'|{_PATH_ROOT}/(?:{_PATH_REST}|(?!\w)))')
_STAGE_CODE_START = r'(?<![A-Za-z0-9_$@/#.\\-])(?<!::)(?<!\$\{)'
_STAGE_CODE_END = r'(?![A-Za-z0-9_$@/\\-]|(?:\.|::|#)[A-Za-z0-9_$])'
_BARE_SYMBOL = r'(?:(?:[A-Z][a-z0-9]+|[a-z][a-z0-9]*)[A-Z][A-Za-z0-9]*|[A-Z]{2,}[a-z][A-Za-z0-9]*)'
_HORIZONTAL_SPACE = r'[^\S\r\n]'
_HTTP_ROUTE = re.compile(
    r'(?<![A-Za-z0-9_$@/#.\\-])(?:GET|HEAD|POST|PUT|DELETE|CONNECT|OPTIONS|TRACE|PATCH)'
    rf'{_HORIZONTAL_SPACE}+`?(?P<path>/{_PATH_ROOT}(?:/(?:{_PATH_REST})?)?){_PATH_END}')
# Consume complete byte amounts before checking for a path that shares their slash.
_BYTE_VALUE = r'[+-]?[0-9]+(?:\.[0-9]+)?'
_BYTE_AMOUNT = rf'{_BYTE_VALUE}{_HORIZONTAL_SPACE}*(?:[kKMGTPE]i?B|B)(?![A-Za-z0-9_])'
_QUANTITY_SLASH = rf'{_HORIZONTAL_SPACE}*/{_HORIZONTAL_SPACE}*'
_BYTE_QUANTITY = (rf'(?<![A-Za-z0-9_./$@-])(?:{_BYTE_AMOUNT}(?:{_QUANTITY_SLASH}{_BYTE_AMOUNT})?'
                  rf'|{_BYTE_VALUE}{_QUANTITY_SLASH}{_BYTE_AMOUNT})')
_PRODUCT_LABELS = ('MySQL', 'mysql')
_PRODUCT_NAME = '(?:' + '|'.join(_PRODUCT_LABELS) + ')'
_STAGE_PRODUCT = (r'(?<![A-Za-z0-9_$@/#.<{\\-])(?<![A-Za-z0-9_:]:)' + _PRODUCT_NAME
                  + r'(?![A-Za-z0-9_$@/#>}\[(\\-]|\.[A-Za-z0-9_]|:[A-Za-z0-9_:/])')
_STAGE_TOKENS = re.compile(
    rf'(?P<quantity>{_BYTE_QUANTITY})'
    rf'|(?P<path>(?<![A-Za-z0-9_$@/.-])(?<!/[<{{]){_STAGE_PATH}{_PATH_END})'
    rf'|{_STAGE_CODE_START}(?:\${_IDENTIFIER}(?:{_MEMBER})*|{_IDENTIFIER}(?:{_MEMBER})+){_STAGE_CODE_END}'
    rf'|{_STAGE_PRODUCT}|{_STAGE_CODE_START}(?!{_PRODUCT_NAME}(?![A-Za-z0-9_])){_BARE_SYMBOL}{_STAGE_CODE_END}')
LITERAL_POLICY_V2 = {'policy': 'source-symbols-v2', 'symbols': _STAGE_TOKENS.pattern, 'generic': sorted(GENERIC),
                     'generic_paths': 'exclude-generic-relative-components-with-optional-slash',
                     'matching': 'whole-stage-token-v2', 'product_aliases': list(_PRODUCT_LABELS),
                     'absolute_path_suffixes': list(_ELLIPSIS_PREFIXES), 'http_route_last_segment': _HTTP_ROUTE.pattern}
LITERAL_POLICY_V3 = {**LITERAL_POLICY_V2, 'policy': 'source-symbols-v3',
                     'prose_byte_units': sorted(BYTE_MULTIPLIERS), 'byte_unit_call_suffix': '('}


def symbols(text, *, pattern=SYMBOLS):
    return sorted({match.group() for match in pattern.finditer(text)
                   if not all(part in GENERIC for part in match.group().split('/'))})


def stage_symbols(text, *, policy=LITERAL_POLICY_V2):
    found = set()
    prose_units = policy.get('prose_byte_units', ())
    for match in _STAGE_TOKENS.finditer(text):
        if match.lastgroup == 'quantity':
            continue
        token = match.group().rstrip('.') if match.lastgroup == 'path' else match.group()
        if token in prose_units and not text.startswith(policy['byte_unit_call_suffix'], match.end()):
            continue
        if not all(part in GENERIC for part in token.removesuffix('/').split('/')):
            found.add(token)
    return sorted(found)


def _present(symbol, quote):
    # Do not bind fooBar to fooBarLegacy, or a package/file to a longer path.
    # A sentence-final period is punctuation; .member/.extension is a continuation.
    left = r'[A-Za-z0-9_$@/.-]' if '/' in symbol else r'[A-Za-z0-9_$]'
    right = r'[A-Za-z0-9_$@/-]|\.[A-Za-z0-9_]' if '/' in symbol else r'[A-Za-z0-9_$]'
    if '.' in symbol or '::' in symbol or '#' in symbol:
        right = '(?:' + right + r')|(?:\.|::|#)[A-Za-z_]'
    return re.search(r'(?<!' + left + ')' + re.escape(symbol) + r'(?!(?:' + right + '))', quote) is not None


def stage_symbol_present(symbol, quote, *, policy=LITERAL_POLICY_V2):
    tokens = stage_symbols(quote, policy=policy)
    if symbol in _PRODUCT_LABELS:
        return any(token in _PRODUCT_LABELS for token in tokens)
    if symbol.startswith(_ELLIPSIS_PREFIXES):
        suffix = symbol[symbol.index('/'):]
        return any(token.startswith('/') and token.endswith(suffix) for token in tokens)
    if symbol in tokens:
        return True
    return re.fullmatch(_BARE_SYMBOL, symbol) is not None and any(
        match['path'].rstrip('.').endswith('/' + symbol) for match in _HTTP_ROUTE.finditer(quote))


def _missing(field):
    return [symbol for symbol in symbols(field['text'])
            if not any(_present(symbol, ref['quote']) for ref in field['evidence'])]


def validate_literal_grounding(compiled, *, pattern=SYMBOLS, policy=LITERAL_POLICY):
    if policy in (LITERAL_POLICY_V2, LITERAL_POLICY_V3):
        if pattern != SYMBOLS:
            raise ValueError('新的字面量策略按固定规则识别标识符')
        extract = partial(stage_symbols, policy=policy)
        present = partial(stage_symbol_present, policy=policy)
        policy_data = policy
    elif policy == LITERAL_POLICY:
        extract, present = lambda text: symbols(text, pattern=pattern), _present
        policy_data = {**LITERAL_POLICY, 'symbols': pattern.pattern}
    else:
        raise ValueError('未知字面量策略')
    rows, issues = [], []
    for index, identity in enumerate(compiled['memory_index']):
        key = identity['knowledge_key']
        for name in ('conclusion', 'reason', 'boundary'):
            field = compiled['items'][index][name]
            bindings = [{'symbol': symbol, 'source_ids': sorted({ref['source_id'] for ref in field['evidence']
                                                               if present(symbol, ref['quote'])})}
                        for symbol in extract(field['text'])]
            missing = [row['symbol'] for row in bindings if not row['source_ids']]
            if missing:
                issues.append(key + '.' + name + ': ' + ', '.join(missing[:12]))
            rows.append({'knowledge_key': key, 'field': name, 'symbols': bindings})
    if issues:
        raise ValueError('字段自身引文未包含实现标识符；请引用实际原文，不跨字段借证：' + '；'.join(issues[:20]))
    return {'policy': policy_data['policy'],
            'policy_digest': digest(policy_data),
            'input_digest': digest({key: compiled[key] for key in ('items', 'memory_index')}), 'fields': rows}


def _bigrams(text):
    return {part[index:index + 2] for part in CHINESE.findall(text) for index in range(len(part) - 1)}


def field_evidence_candidates(compiled, sample, limit=6):
    from .requirement_memory import current_order
    if type(limit) is not int or not 1 <= limit <= 12:
        raise ValueError('字段建议上限须为1至12')
    catalog = reference_catalog(sample)
    indexed = [(key, ref, _bigrams(ref['quote'])) for key, ref in catalog.items()]
    frequencies = Counter(word for _, _, words in indexed for word in words)
    result = []
    for index, identity in enumerate(compiled['memory_index']):
        order = current_order(compiled, sample, identity['knowledge_key'])
        for name in ('conclusion', 'reason', 'boundary'):
            field = compiled['items'][index][name]
            if field['text'] == '未说明':
                continue
            missing, words = _missing(field), _bigrams(field['text'])
            current = {(ref['source_id'], ref['quote']) for ref in field['evidence']}
            groups = {(sample.catalog[ref['source_id']].file, sample.catalog[ref['source_id']].message)
                      for ref in field['evidence'] if sample.catalog[ref['source_id']].message is not None}
            ranked = []
            for reference_id, ref, terms in indexed:
                source = sample.catalog[ref['source_id']]
                if not sample.available_at(ref['source_id'], order) or (ref['source_id'], ref['quote']) in current:
                    continue
                hits = sum(_present(symbol, ref['quote']) for symbol in missing)
                overlap = sum(math.log1p(len(indexed) / (1 + frequencies[word])) for word in words & terms)
                same_message = source.message is not None and (source.file, source.message) in groups
                score = 20 * hits + overlap / math.sqrt(max(1, len(terms)))
                if same_message and (hits or overlap):
                    score += 2
                if score > 0:
                    ranked.append((-score, len(ref['quote']), reference_id, ref, source))
            chosen, per_source = [], Counter()
            for _, _, reference_id, ref, source in sorted(ranked, key=lambda row: row[:3]):
                if per_source[ref['source_id']] >= 2:
                    continue
                chosen.append({'reference_id': reference_id, 'source_id': ref['source_id'],
                               'role': source.role, 'text': ref['quote']})
                per_source[ref['source_id']] += 1
                if len(chosen) == limit:
                    break
            result.append({'knowledge_key': identity['knowledge_key'], 'field': name,
                           'current_sources': [ref['source_id'] for ref in field['evidence']],
                           'missing_symbols': missing, 'suggested_sources': chosen})
    return result
