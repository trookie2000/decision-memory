"""Locate durations that a field may have copied from a neighboring branch."""

import re
from dataclasses import dataclass
from itertools import islice

from .grounded_atoms import atoms

_DURATION_KEYS = ('time-seconds:', 'business-days:', 'business-hours:')
_BREAK = re.compile(r'[。！？!?\r\n；;，]|,(?!\d)|\.(?=\s|$)')
_PARALLEL = frozenset('；;，,')
_PREFIX = re.compile(r'^[ \t]*(?:(?:->|→|[-*+]|\d+[.)])[ \t]+)?')
_CAPTION = re.compile(r'：|:[ \t]+')
_SUBJECT = re.compile(r'^(?:(?:both|the)[ \t]+)?(?P<name>[^:：()（）=<>]{1,40}?)'
                      r'(?:[ \t]*(?:均|都|分别|一律|只|仅|直接|统一|可以|可))*'
                      r'(?:[ \t]+(?:both|each|can|may|must))*[ \t]*$', re.I)
_JOIN = re.compile(r'\s*(?:/|、|和|与|以及|&|\band\b)\s*', re.I)
_ARTICLE = re.compile(r'^(?:the|both) ')
_ACTION = re.compile(
    r'(?P<read>读取|查询|查阅|检索|回看|浏览|取(?=单|本|当前|最近|\d)|'
    r'\b(?:reads?|retrieves?|fetch(?:es)?|loads?|looks? up)\b)'
    r'|(?P<include>收录|纳入|计入|\b(?:includes?|admits?)\b)'
    r'|(?P<display>展示|显示|\b(?:shows?|displays?|lists?)\b)'
    r'|(?P<aggregate>汇总|统计|累计|计算|\b(?:aggregates?|counts?|totals?)\b)'
    r'|(?P<retain>保留|保存|缓存|\b(?:retains?|stores?|keeps?|caches?)\b)'
    r'|(?P<response>答复|确认收到|响应|\b(?:acknowledg(?:e|es)|responds?|replies?)\b)', re.I)
_ACTION_LINK = re.compile(r'(?:并且?|同时|随后|再|以及|或)(?:(?:将|把)[其它])?[ \t]*$'
                          r'|\b(?:and|then|while|or|but)[ \t]+$', re.I)
_UNSETTLED = re.compile(r'尚未决定|尚未确认|待定|待确认|未定|拟议|候选|'
                        r'\b(?:proposed|tentative|unconfirmed|undecided|might|maybe|not yet decided)\b', re.I)
BRANCH_WINDOW_POLICY = {'version': 'same-row-branch-window-v2', 'claim_limit': 12, 'sources_per_claim': 2,
                        'max_clause_chars': 240, 'action': _ACTION.pattern, 'break': _BREAK.pattern,
                        'subjects': _SUBJECT.pattern, 'join': _JOIN.pattern, 'article': _ARTICLE.pattern,
                        'action_link': _ACTION_LINK.pattern,
                        'duration_keys': _DURATION_KEYS, 'semantic_certification': False}
_FIELDS = ('conclusion', 'reason', 'boundary')


@dataclass(frozen=True)
class _Branch:
    start: int
    end: int
    text: str
    subjects: frozenset[str]
    action: str
    durations: tuple[str, ...]
    group: int
    unsettled: bool

    def span(self):
        return {'start': self.start, 'end': self.end, 'text': self.text, 'subjects': sorted(self.subjects),
                'action': self.action, 'duration_keys': list(self.durations)}


def _read_branch(text, start, end, group):
    if end - start > BRANCH_WINDOW_POLICY['max_clause_chars']:
        return None
    raw = text[start:end]
    captions = list(_CAPTION.finditer(raw))
    if captions:
        start += captions[-1].end()
    start += _PREFIX.match(text[start:end]).end()
    raw = text[start:end].rstrip()
    actions = _ACTION.finditer(raw)
    match = next(actions, None)
    label = _SUBJECT.fullmatch(raw[:match.start()]) if match else None
    if not label or _UNSETTLED.search(label['name']):
        return None
    name = label['name'].strip()
    subjects = frozenset(_ARTICLE.sub('', ' '.join(part.casefold().split()))
                         for part in _JOIN.split(name) if part.strip())
    if not subjects:
        return None
    time_scope_end = next((action.start() for action in actions if action.lastgroup != match.lastgroup
                           and _ACTION_LINK.search(raw, match.end(), action.start())), len(raw))
    values = {key for atom in atoms(raw[match.end():time_scope_end])
              for key in atom['keys'] if key.startswith(_DURATION_KEYS)}
    return _Branch(start, start + len(raw), raw, subjects, match.lastgroup, tuple(sorted(values)), group,
                   bool(_UNSETTLED.search(raw)))


def _branches(text):
    start, group, pieces, pending = 0, 0, [], []
    for marker in _BREAK.finditer(text):
        if branch := _read_branch(text, start, marker.start(), group):
            pending.append(branch)
        start = marker.end()
        if marker[0] not in _PARALLEL:
            if marker[0] not in ('?', '？'):
                pieces.extend(pending)
            pending.clear()
            group += 1
    if branch := _read_branch(text, start, len(text), group):
        pending.append(branch)
    return pieces + pending


def _matching_witnesses(action, sources, targets, duration):
    for sid, row in sources:
        for local in row:
            matching = targets & local.subjects
            if local.action != action or not matching:
                continue
            neighbor = next((branch for branch in row if branch.group == local.group and not branch.unsettled
                             and branch.subjects.isdisjoint(local.subjects) and duration in branch.durations), None)
            if neighbor is not None:
                yield {'source_id': sid, 'subjects_to_check': sorted(matching),
                       'matching_branch': local.span(), 'neighbor_branch': neighbor.span()}


def _scope_cues(field):
    claims = [row for row in _branches(field['text']) if len(row.durations) == 1 and not row.unsettled]
    if not claims:
        return
    sources = [(ref['source_id'], _branches(ref['quote'])) for ref in field['evidence']]
    for claim in claims:
        duration, = claim.durations
        direct = {subject for _, row in sources for branch in row if branch.action == claim.action
                  and duration in branch.durations and not branch.unsettled for subject in branch.subjects}
        targets = claim.subjects - direct
        if not targets:
            continue
        witnesses = list(islice(_matching_witnesses(claim.action, sources, targets, duration),
                                BRANCH_WINDOW_POLICY['sources_per_claim']))
        if witnesses:
            yield {'claim': claim.span(), 'duration_key': duration, 'cited_scope': witnesses}


def branch_window_hints(result):
    """Return branch-local review cues and exact original spans without editing items."""
    hints = []
    for index, item in enumerate(result['items'], 1):
        for field in _FIELDS:
            for cue in _scope_cues(item[field]):
                hints.append({'item_index': index, 'field': field, **cue})
                if len(hints) == BRANCH_WINDOW_POLICY['claim_limit']:
                    return hints
    return hints
