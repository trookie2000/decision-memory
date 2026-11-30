"""Index original lines without mixing stages or evaluation annotations."""

import hashlib
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

MAX_FILE_BYTES = 2_000_000
# Exact file names of the published sample format. They are recognized first and keep
# archived source IDs and fingerprints unchanged; other names are recognized by keywords.
STAGES = {
    'analysis': ('需求确认记录.md', '需求分析.md'),
    'design': ('技术设计确认记录.md', '技术方案.md'),
}
# Legacy battle / manifest node order.
NODE_ORDER = ('analysis', 'design')
# Known R&D stages in workflow order. Files whose stage cannot be recognized stay supplementary.
STAGE_ORDER = ('analysis', 'design', 'coding', 'testing')
NODE_LABELS = {'analysis': '需求分析', 'design': '技术设计', 'coding': '编码', 'testing': '测试'}
# Specific phrases decide first; a generic word is used only when no specific phrase matches.
# Matching more than one stage at the same strength is ambiguous and never guessed.
STAGE_PHRASES = {
    'analysis': ('需求分析', '需求确认', '需求评审', '需求阶段'),
    'design': ('技术设计', '技术方案', '设计方案', '架构设计', '概要设计', '详细设计', '系统设计', '设计阶段',
               'design', 'architecture'),
    'coding': ('编码', '开发确认', '开发记录', '开发说明', '开发阶段', '代码实现', '实现说明', '实现记录',
               'coding', 'implementation'),
    'testing': ('测试方案', '测试计划', '测试用例', '测试报告', '测试确认', '测试记录', '测试阶段',
                'testing', 'test plan', 'test case'),
}
# File-name-only phrases: a requirement document is the earliest stage, so later stages still override it.
STAGE_FILE_PHRASES = {'analysis': ('需求说明', '需求文档', '产品需求', 'prd')}
# Generic words are trusted in file names only; a title such as "计数实现口径" must not create a stage.
STAGE_WORDS = {'design': ('设计', '架构'), 'coding': ('开发',), 'testing': ('测试',)}
STAGE_MARKER = re.compile(r'[（(]([^（）()]{1,16})阶段[)）]')
DISCOVERY_POLICY = 'stage-recognition-v1'
REQUIREMENT = 'requirement'
BATTLE_STAGES = ('analysis', 'design', REQUIREMENT)
ROLE = re.compile(r'^\s*\*\*(AGENT|用户|assistant|user)\s*[:：]?\*\*', re.I)
ROLE_NAMES = {'agent': 'agent', 'assistant': 'agent', '用户': 'user', 'user': 'user'}
PLAIN_ROLE = re.compile(r'^[ \u3000]{0,3}(用户|助手|agent|assistant|user)[ \u3000]*[:：]', re.I | re.ASCII)
PLAIN_ROLES = {**ROLE_NAMES, '助手': 'agent'}
MARKDOWN_SPEAKERS = 'markdown-turns-v2'
EARLY_PLAIN_SPEAKERS = 'markdown-and-plain-turns-v3'
SPEAKER_POLICY = 'markdown-and-plain-turns-v4'
NAMED_HEAD = re.compile(r'^\s*\*\*([^*]{1,48})\*\*(.*)$')
TURN_TIME = re.compile(r'^\d{1,2}:\d{2}\s*[·・]\s*')
SPEAKER_NAME = re.compile(r'([\w][\w .·-]{0,30})([（(][\w .·/-]{1,24}[）)])?')
FENCE = re.compile(r'^\s*(`{3,}|~{3,})(.*)$')
ASSISTANT_NAMES = {'ai', 'ai 助手', '助手', '智能助手', '智能体', '机器人', '模型'}
DOCUMENT_TYPES = ('dialogue', 'artifact', 'supplement')


@dataclass(frozen=True)
class Source:
    source_id: str
    file: str
    line: int
    message: int | None
    text: str
    role: str | None = None
    node: int | None = None
    document_type: str = 'dialogue'


@dataclass
class Sample:
    sample_id: str
    stage: str
    fingerprint: str
    catalog: dict[str, Source]
    file_hashes: dict[str, str]
    input_bytes: int = 0
    node_stages: dict[int, str] = field(default_factory=dict, kw_only=True)

    def documents(self, sources=None) -> list[dict]:
        """Describe provenance without assigning supplementary files a place in time."""
        documents = {}
        for source in self.catalog.values() if sources is None else sources:
            documents.setdefault(source.file, {
                'file': source.file, 'document_type': source.document_type,
                'node': source.node,
                'stage': self.node_stages.get(source.node) if source.node is not None else None,
            })
        return list(documents.values())

    def prompt_text(self, artifact_only: bool = False) -> str:
        # role tells the model who said a line: user confirmation vs. agent proposal vs. final artifact.
        selected = [source for source in self.catalog.values()
                    if not artifact_only or source.source_id.startswith('A')]
        if self.stage == REQUIREMENT:
            nodes = {}
            for source in selected:
                if source.node is None:
                    continue
                node = nodes.setdefault(source.node, {'node': source.node, 'stage': self.node_stages[source.node]})
                node[source.source_id[:1]] = source.file
            sources = [{'source_id': source.source_id, 'node': source.node, 'role': source.role,
                        'document_type': source.document_type,
                        'message': source.message, 'text': source.text} for source in selected]
            return json.dumps({'stage': REQUIREMENT, 'nodes': [nodes[key] for key in sorted(nodes)],
                               'documents': self.documents(selected),
                               'sources': sources}, ensure_ascii=False)
        files = {prefix: source.file for source in self.catalog.values() for prefix in source.source_id[:1]}
        sources = [{'source_id': source.source_id, 'role': source.role,
                    'document_type': source.document_type, 'message': source.message,
                    'text': source.text} for source in selected]
        return json.dumps({'stage': self.stage, 'files': {'D': files.get('D'), 'A': files.get('A')},
                           'sources': sources}, ensure_ascii=False)


def make_sample(dialogue: str, artifact: str, stage: str, sample_id: str = 'sample',
                dialogue_name: str = 'dialogue.md', artifact_name: str = 'artifact.md') -> Sample:
    if stage not in STAGE_ORDER:
        raise ValueError('stage 必须为 ' + '、'.join(STAGE_ORDER) + ' 之一')
    return index_materials(dialogue, artifact, stage, sample_id, dialogue_name, artifact_name)


def index_materials(dialogue: str, artifact: str, stage: str, sample_id: str,
                    dialogue_name: str, artifact_name: str) -> Sample:
    """Index a supplied pair; requirement node labels need not be stage CLI labels."""
    if not dialogue.strip() or not artifact.strip():
        raise ValueError('对话与最终产物均不能为空')
    if any(len(text.encode('utf-8')) > MAX_FILE_BYTES for text in (dialogue, artifact)):
        raise ValueError('单份材料超过 2 MB 输入上限')
    catalog = {}
    index_pair(catalog, dialogue_name, dialogue, artifact_name, artifact)
    fingerprint = hashlib.sha256(json.dumps(
        [stage, dialogue_name, dialogue, artifact_name, artifact], ensure_ascii=False
    ).encode()).hexdigest()
    file_hashes = {dialogue_name: hashlib.sha256(dialogue.encode('utf-8')).hexdigest(),
                  artifact_name: hashlib.sha256(artifact.encode('utf-8')).hexdigest()}
    return Sample(sample_id, stage, fingerprint, catalog, file_hashes,
                  len(dialogue.encode('utf-8')) + len(artifact.encode('utf-8')))


def index_pair(catalog, dialogue_name, dialogue, artifact_name, artifact, node=None):
    """Number every non-empty line; dialogue lines inherit the speaker of their message."""
    index_document(catalog, 'D', dialogue_name, dialogue, node, default_role=None, document_type='dialogue')
    index_document(catalog, 'A', artifact_name, artifact, node, document_type='artifact')


def _dialogue_turns(lines, *, policy):
    """Recognize explicit turns and repeated speaker labels outside code examples."""
    plain_roles = policy != MARKDOWN_SPEAKERS
    hardened = policy == SPEAKER_POLICY
    candidates, names, excluded = {}, Counter(), set()
    active_fence = None
    last_quoted_line = None
    for number, line in lines:
        if hardened and line[:4].expandtabs(4).startswith('    '):
            excluded.add(number)
            continue
        if fence := FENCE.match(line):
            excluded.add(number)
            marker, trail = fence.groups()
            if active_fence is None:
                active_fence = marker
            elif marker.startswith(active_fence) and not trail.strip():
                active_fence = None
            continue
        if active_fence is not None or line.startswith(('    ', '\t')):
            excluded.add(number)
            continue
        quote = line.lstrip()
        if plain_roles and (quote.startswith('>') or (hardened and last_quoted_line == number - 1)):
            excluded.add(number)
            last_quoted_line = number if quote.lstrip('> ').strip() else None
            continue
        if plain_roles and (role := PLAIN_ROLE.match(line)):
            name = role[1].lower()
            if not hardened:
                names[name] += 1
            candidates[number] = (PLAIN_ROLES[name], True)
            continue
        if role := ROLE.match(line):
            name = role[1].lower()
            names[name] += 1
            candidates[number] = (ROLE_NAMES[name], True)
            continue
        if not (heading := NAMED_HEAD.match(line)):
            continue
        label, tail = heading.groups()
        if tail and not (tail[0].isspace() or tail[0] in '：:'):
            continue
        label = label.strip()
        colon = label.endswith(('：', ':')) or tail.lstrip().startswith(('：', ':'))
        label = label.rstrip('：:').strip()
        timed = TURN_TIME.match(label)
        if not (speaker := SPEAKER_NAME.fullmatch(TURN_TIME.sub('', label, count=1))):
            continue
        name, qualifier = speaker.groups()
        name = name.strip().lower()
        role = ROLE_NAMES.get(name, 'agent' if name in ASSISTANT_NAMES else 'participant')
        names[name] += 1
        explicit = timed or qualifier or name in ROLE_NAMES or (colon and role == 'agent')
        candidates[number] = (role, explicit)
    recurring = len(names) > 1 and any(count > 1 for count in names.values())
    return {number: role for number, (role, explicit) in candidates.items() if explicit or recurring}, excluded


def model_speakers(sample, *, policy=SPEAKER_POLICY):
    """Provide richer dialogue roles for reasoning while preserving archived citation metadata."""
    metadata = {key: (source.role, source.message) for key, source in sample.catalog.items()}
    dialogues = {}
    for key, source in sample.catalog.items():
        if source.document_type == 'dialogue':
            dialogues.setdefault((source.file, source.node), []).append((key, source))
    for rows in dialogues.values():
        rows.sort(key=lambda pair: pair[1].line)
        turns, excluded = _dialogue_turns(((source.line, source.text) for _, source in rows), policy=policy)
        number, role = 0, None
        for key, source in rows:
            if source.line in turns:
                number += 1
                role = turns[source.line]
            if source.line in excluded:
                metadata[key] = (None, None)
            elif number:
                metadata[key] = (role, number)
            elif source.message is not None or turns:
                metadata[key] = (None, None)
    return metadata


def index_document(catalog, prefix, name, text, node=None, default_role='material', document_type=None,
                   group=None):
    """Index one file. Artifact lines are 'artifact'; context lines inherit their message's speaker.

    A context file without any speaker marker (e.g. a data-definition note) is supplementary
    material: its lines get default_role ('material' for requirement inputs).
    group, when given, only namespaces source IDs (e.g. a second artifact of one stage);
    it never assigns chronology.
    """
    document_type = document_type or ('artifact' if prefix == 'A' else 'dialogue')
    if document_type not in DOCUMENT_TYPES:
        raise ValueError('未知材料类型：' + str(document_type))
    lines = text.removeprefix('\ufeff').splitlines()
    has_speakers = prefix == 'D' and any(ROLE.match(line) for line in lines)
    message, role = 0, ('artifact' if document_type == 'artifact' else
                        ('material' if document_type == 'supplement' else
                         (None if has_speakers else default_role)))
    label = group if group is not None else node
    tag = prefix if label is None else f'{prefix}{label}-'
    for number, line in enumerate(lines, 1):
        if has_speakers and (match := ROLE.match(line)):
            message += 1
            role = ROLE_NAMES[match[1].lower()]
        if line.strip():
            source_id = f'{tag}{number:05d}'
            if source_id in catalog:
                raise ValueError(f'同一节点下存在多份{"上下文" if prefix == "D" else "产物"}文件：{name}')
            # The numeric part of source_id identifies a source group, NOT chronology.
            # Keep it stable for archived references; only known stages receive a node.
            catalog[source_id] = Source(source_id, name, number, message or None, line, role,
                                        None if document_type == 'supplement' else node, document_type)


def make_requirement_sample(sample_id: str, nodes: list[tuple[str, str, str, str, str]]) -> Sample:
    """One sample for a whole requirement: nodes = [(stage, dialogue_name, dialogue, artifact_name, artifact)]."""
    if not nodes:
        raise ValueError('需求至少需要一个节点')
    documents = []
    for number, (stage, dialogue_name, dialogue, artifact_name, artifact) in enumerate(nodes, 1):
        if not dialogue.strip() or not artifact.strip():
            raise ValueError(f'节点 {number} 的对话与产物均不能为空')
        documents += [{'kind': 'D', 'node': number, 'label': NODE_LABELS.get(stage, stage), 'name': dialogue_name, 'text': dialogue},
                      {'kind': 'A', 'node': number, 'label': NODE_LABELS.get(stage, stage), 'name': artifact_name, 'text': artifact}]
    return requirement_from_documents(sample_id, documents)


def requirement_from_documents(sample_id: str, documents: list[dict]) -> Sample:
    """Build a requirement sample from ordered documents.

    Each document has kind D/A (its folder), a stable source-group number, label, name,
    text, and optional document_type. Supplementary files have no chronological node,
    including files in 产物/. Their source IDs still use their stable group number.
    """
    if not documents:
        raise ValueError('需求至少需要一份材料')
    catalog, node_stages, file_hashes = {}, {}, {}
    for document in documents:
        text = document['text']
        if len(text.encode('utf-8')) > MAX_FILE_BYTES:
            raise ValueError('单份材料超过 2 MB 输入上限')
        document_type = document.get('document_type') or (
            'supplement' if document['label'].startswith('补充材料：') else
            ('artifact' if document['kind'] == 'A' else 'dialogue'))
        index_document(catalog, document['kind'], document['name'], text, document['node'],
                       document_type=document_type, group=document.get('group'))
        if document_type != 'supplement':
            node_stages.setdefault(document['node'], document['label'])
        file_hashes[document['name']] = hashlib.sha256(text.encode('utf-8')).hexdigest()
    if not catalog:
        raise ValueError('需求材料均为空')
    fingerprint = hashlib.sha256(json.dumps(
        [REQUIREMENT, [[d['kind'], d['node'], d['label'], d['name'], d['text']] for d in documents]],
        ensure_ascii=False).encode()).hexdigest()
    return Sample(sample_id, REQUIREMENT, fingerprint, catalog, file_hashes,
                  sum(len(document['text'].encode('utf-8')) for document in documents),
                  node_stages=node_stages)


def read_text(path: Path) -> str:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f'文件超过 2 MB 上限 {path.name}')
    return path.read_bytes().decode('utf-8')


def zip_members(archive):
    """Index regular members, recovering UTF-8 names from exporters that omit the UTF-8 flag."""
    members = {}
    for member in archive.infolist():
        name = member.filename
        if not member.flag_bits & 0x800:
            try:
                name = name.encode('cp437').decode('utf-8')
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
        if member.is_dir() or name.startswith('__MACOSX/'):
            continue
        if name in members:
            raise ValueError('ZIP 包含重复路径')
        members[name] = member
    return members


def load_sample(dialogue: Path, artifact: Path, stage: str) -> Sample:
    return make_sample(read_text(dialogue), read_text(artifact), stage,
                       dialogue.parent.name + '-' + stage, str(dialogue), str(artifact))


def _phrase_in(text, phrase):
    if phrase.isascii():
        return re.search(r'(?<![a-z])' + re.escape(phrase) + r'(?![a-z])', text) is not None
    return phrase in text


def _stage_of_segment(text, generic=True):
    """Return (stage, ambiguous) for one short label; never guess between two stages."""
    text = text.lower()
    named = {stage: (*STAGE_PHRASES[stage], *STAGE_FILE_PHRASES.get(stage, ())) for stage in STAGE_ORDER}
    for table in ((named, STAGE_WORDS) if generic else (STAGE_PHRASES,)):
        hits = [stage for stage in STAGE_ORDER if any(_phrase_in(text, p) for p in table.get(stage, ()))]
        if len(hits) == 1:
            return hits[0], False
        if hits:
            return None, True
    return None, False


def stage_of_label(label, generic=True):
    """Recognize a stage from a file stem or title.

    An explicit "（X阶段）" marker wins. Otherwise segments split by title separators are read
    in order, so "测试方案：验证技术方案" is a test document, not an ambiguous one.
    """
    if marker := STAGE_MARKER.search(label):
        stage, ambiguous = _stage_of_segment(marker[1] + '阶段')
        if stage or ambiguous:
            return stage, ambiguous
    ambiguous = False
    for segment in re.split(r'[：:｜|/—\-]+|\s[-–]\s', label):
        if not segment.strip():
            continue
        stage, unclear = _stage_of_segment(segment, generic)
        if stage:
            return stage, False
        ambiguous = ambiguous or unclear
    return None, ambiguous


def document_title(text):
    for line in text.removeprefix('\ufeff').splitlines()[:20]:
        if line.strip().startswith('#'):
            return line.strip().lstrip('#').strip()
    return ''


def has_dialogue_turns(text):
    lines = list(enumerate(text.removeprefix('\ufeff').splitlines(), 1))
    if any(ROLE.match(line) for _, line in lines):
        return True
    turns, _ = _dialogue_turns(lines, policy=SPEAKER_POLICY)
    return any(role in ('user', 'agent') for role in turns.values())


def classify_requirement(requirement, entries, wanted=lambda stage: True):
    """Assign each file a stage and document type, recording the basis of every decision.

    Exact published names first, then file-name keywords, then the document title.
    A context file counts as dialogue only when it has speaker turns. Anything that
    cannot be placed is kept as a supplement with unknown chronology, never guessed.
    Files already placed by name in an unwanted stage are not opened.
    """
    legacy = {}
    for stage, (dialogue_name, artifact_name) in STAGES.items():
        legacy[('上下文', dialogue_name)] = stage
        legacy[('产物', artifact_name)] = stage
    files, groups, supplements = [], {}, []
    for entry in entries:
        record = {'file': entry['name'], 'folder': entry['folder'], 'stage': None,
                  'document_type': 'supplement', 'basis': 'unrecognized'}
        files.append(record)
        text = None
        stage = legacy.get((entry['folder'], entry['file']))
        if stage:
            record['basis'] = 'exact-filename'
        else:
            stage, ambiguous = stage_of_label(PurePosixPath(entry['file']).stem)
            record['basis'] = 'filename-keyword' if stage else 'ambiguous-filename' if ambiguous else 'unrecognized'
            if stage is None:
                text = entry['read']()
                stage, title_ambiguous = stage_of_label(document_title(text), generic=False)
                if stage:
                    record['basis'] = 'title-keyword'
                elif title_ambiguous and record['basis'] == 'unrecognized':
                    record['basis'] = 'ambiguous-title'
        if stage is not None and not wanted(stage):
            kind = 'dialogue' if entry['folder'] == '上下文' else 'artifact'
            record.update(stage=stage, document_type=kind, read=False)
            groups.setdefault(stage, {'dialogues': [], 'artifacts': []})
            continue
        if text is None:
            text = entry['read']()
        if not text.strip():
            record.update(stage=None, document_type=None, basis='empty')
            continue
        if (stage and entry['folder'] == '上下文' and record['basis'] != 'exact-filename'
                and not has_dialogue_turns(text)):
            stage, record['basis'] = None, 'context-without-speaker-turns'
        loaded = {**entry, 'text': text}
        if stage is None:
            supplements.append(loaded)
            continue
        kind = 'dialogue' if entry['folder'] == '上下文' else 'artifact'
        record.update(stage=stage, document_type=kind)
        groups.setdefault(stage, {'dialogues': [], 'artifacts': []})[kind + 's'].append(loaded)
    stages = [{'stage': stage, 'label': NODE_LABELS[stage], **groups[stage]} for stage in STAGE_ORDER
              if stage in groups and (groups[stage]['dialogues'] or groups[stage]['artifacts'] or not wanted(stage))]
    return {'requirement': requirement, 'files': files, 'stages': stages, 'supplements': supplements}


def discover_inputs(path: Path, selected=lambda requirement: True, wanted=lambda stage: True) -> list[dict]:
    """Classify every Markdown file of each selected requirement. Read errors stay per requirement."""
    grouped = {}
    for entry in list_requirement_files(path, selected):
        grouped.setdefault(entry['requirement'], []).append(entry)
    results = []
    for requirement, entries in sorted(grouped.items()):
        try:
            result = classify_requirement(requirement, entries, wanted)
            if not any(group['dialogues'] or group['artifacts'] for group in result['stages']) and not any(
                    not wanted(group['stage']) for group in result['stages']):
                result['error'] = '未识别出任何阶段的对话或产物；材料未被猜测归属'
        except (ValueError, UnicodeDecodeError, OSError, zipfile.BadZipFile) as error:
            result = {'requirement': requirement, 'stages': [], 'supplements': [],
                      'files': [{'file': entry['name'], 'folder': entry['folder']} for entry in entries],
                      'error': str(error)}
        results.append(result)
    return results


def discovery_summary(inputs) -> dict:
    """JSON-safe description of how each input file was recognized; contains no file text."""
    return {'policy': DISCOVERY_POLICY, 'requirements': [
        {'requirement': item['requirement'], 'stages': [group['stage'] for group in item['stages']],
         'files': item['files'], **({'error': item['error']} if item.get('error') else {})}
        for item in inputs]}


def build_stage_sample(requirement, stage, dialogues, artifacts, supplements=()) -> Sample:
    """One stage's own dialogue and artifacts plus requirement-level supplements.

    The published one-dialogue/one-artifact case is built exactly as before, so archived
    IDs, fingerprints and request bodies stay identical. Extra files get namespaced IDs.
    """
    sample_id = f'{requirement}-{stage}'
    if len(dialogues) == 1 and len(artifacts) == 1 and not supplements:
        return index_materials(dialogues[0]['text'], artifacts[0]['text'], stage, sample_id,
                               dialogues[0]['name'], artifacts[0]['name'])
    if not dialogues and not artifacts:
        raise ValueError('阶段缺少对话和产物：' + sample_id)
    catalog, file_hashes, parts, group = {}, {}, [], 1
    ordered = ([('D', entry, 'dialogue', index == 0) for index, entry in enumerate(dialogues)] +
               [('A', entry, 'artifact', index == 0) for index, entry in enumerate(artifacts)] +
               [('D' if entry['folder'] == '上下文' else 'A', entry, 'supplement', False) for entry in supplements])
    for prefix, entry, document_type, primary in ordered:
        text = entry['text']
        if len(text.encode('utf-8')) > MAX_FILE_BYTES:
            raise ValueError('单份材料超过 2 MB 输入上限')
        if entry['name'] in file_hashes:
            raise ValueError('同一文件重复出现：' + entry['name'])
        if not primary:
            group += 1
        index_document(catalog, prefix, entry['name'], text,
                       default_role=None if document_type == 'dialogue' else 'material',
                       document_type=document_type, group=None if primary else group)
        file_hashes[entry['name']] = hashlib.sha256(text.encode('utf-8')).hexdigest()
        parts.append([prefix, document_type, entry['name'], text])
    fingerprint = hashlib.sha256(json.dumps(['stage-documents-v1', stage, parts], ensure_ascii=False)
                                 .encode()).hexdigest()
    return Sample(sample_id, stage, fingerprint, catalog, file_hashes,
                  sum(len(part[3].encode('utf-8')) for part in parts))


def _stage_selector(sample_id, requirement_id):
    def selected(requirement):
        if requirement_id is not None and requirement != requirement_id:
            return False
        return sample_id is None or any(sample_id == f'{requirement}-{stage}' for stage in STAGE_ORDER)
    return selected


def discover_samples(path: Path, sample_id: str | None = None, *, requirement_id: str | None = None) -> list[Sample]:
    """One sample per recognized stage; never reads annotations or other stages' files."""
    samples, errors = [], []
    wanted = (lambda stage: True) if sample_id is None else (
        lambda stage: any(sample_id.endswith('-' + name) and name == stage for name in STAGE_ORDER))
    for item in discover_inputs(path, _stage_selector(sample_id, requirement_id), wanted):
        if item.get('error'):
            errors.append(f"{item['requirement']}：{item['error']}")
            continue
        for group in item['stages']:
            if (sample_id is not None and f"{item['requirement']}-{group['stage']}" != sample_id) or not (
                    group['dialogues'] or group['artifacts']):
                continue
            samples.append(build_stage_sample(item['requirement'], group['stage'], group['dialogues'],
                                              group['artifacts'], item['supplements']))
    if not samples:
        raise ValueError('未找到可识别的阶段样本' + ('：' + '；'.join(errors) if errors else ''))
    if len({item.sample_id for item in samples}) != len(samples):
        raise ValueError('样本编号重复，请使用不同需求目录名')
    return sorted(samples, key=lambda sample: sample.sample_id)


def discover_requirements(path: Path, sample_id: str | None = None) -> list[Sample]:
    """One sample per requirement directory, reading every Markdown file under 上下文/ and 产物/.

    The folder structure is fixed but the files are not. Recognized stages become ordered
    nodes (需求分析 → 技术设计 → 编码 → 测试); everything else is a supplement with no
    inferred chronology.
    """
    samples, errors = [], []
    for item in discover_inputs(path, lambda requirement: sample_id is None or requirement == sample_id):
        if item.get('error'):
            errors.append(f"{item['requirement']}：{item['error']}")
            continue
        stages, documents = item['stages'], []
        extra = len(stages) + len(item['supplements'])
        for number, group in enumerate(stages, 1):
            for kind, entries in (('D', group['dialogues']), ('A', group['artifacts'])):
                for index, entry in enumerate(entries):
                    if index:
                        extra += 1
                    documents.append({'kind': kind, 'node': number, 'label': group['label'],
                                      'document_type': 'dialogue' if kind == 'D' else 'artifact',
                                      'group': extra if index else None,
                                      'name': entry['name'], 'text': entry['text']})
        for number, entry in enumerate(item['supplements'], len(stages) + 1):
            documents.append({'kind': 'D' if entry['folder'] == '上下文' else 'A', 'node': number,
                              'label': f'补充材料：{PurePosixPath(entry["file"]).stem}',
                              'document_type': 'supplement', 'name': entry['name'], 'text': entry['text']})
        samples.append(requirement_from_documents(item['requirement'], documents))
    if not samples:
        raise ValueError('未找到可识别的需求样本' + ('：' + '；'.join(errors) if errors else ''))
    return samples


def list_requirement_files(path: Path, selected=lambda requirement: True) -> list[dict]:
    """List Markdown files under <需求>/上下文/ and <需求>/产物/; never the annotation directory.

    Each entry carries a lazy reader so unselected requirements are never read.
    """
    archive = None if not path.is_file() else zipfile.ZipFile(path)
    try:
        if archive:
            members = zip_members(archive)
            names = members.keys()

            def reader(name):
                original_name = members[name].filename

                def read():
                    with zipfile.ZipFile(path) as again:
                        if again.getinfo(original_name).file_size > MAX_FILE_BYTES:
                            raise ValueError('ZIP 材料超过 2 MB 上限')
                        return again.read(original_name).decode('utf-8')
                return read
        else:
            if not path.is_dir():
                raise ValueError('样本路径不存在')
            names = [item.relative_to(path).as_posix() for item in path.rglob('*.md')]

            def reader(name):
                def read():
                    target = (path / name).resolve()
                    if not target.is_relative_to(path.resolve()):
                        raise ValueError('样本路径超出输入目录')
                    return read_text(target)
                return read
        entries = []
        for name in sorted(names):
            parts = PurePosixPath(name).parts
            if (not name.endswith('.md') or '评测标注' in parts or '__MACOSX' in parts
                    or parts[-1].startswith('._')):
                continue
            folder_index = next((i for i, part in enumerate(parts) if part in ('上下文', '产物')), None)
            if folder_index is None or folder_index == 0:
                continue
            requirement = parts[folder_index - 1]
            if not selected(requirement):
                continue
            entries.append({'requirement': requirement, 'folder': parts[folder_index],
                            'file': '/'.join(parts[folder_index + 1:]), 'name': name, 'read': reader(name)})
        return entries
    finally:
        if archive:
            archive.close()


def discover_pairs(path: Path, selected=lambda requirement, stage: True) -> list[dict]:
    """Collect (dialogue, artifact) stage pairs; unselected pairs and the annotation directory are never read."""
    archive = None
    try:
        if path.is_file():
            archive = zipfile.ZipFile(path)
            members = zip_members(archive)
            names = members.keys()

            def read(name):
                member = members[name]
                if member.file_size > MAX_FILE_BYTES:
                    raise ValueError('ZIP 材料超过 2 MB 上限')
                return archive.read(member.filename).decode('utf-8')
        else:
            if not path.is_dir():
                raise ValueError('样本路径不存在')
            names = [item.relative_to(path).as_posix() for item in path.rglob('*.md')]

            def read(name):
                target = (path / name).resolve()
                if not target.is_relative_to(path.resolve()):
                    raise ValueError('样本路径超出输入目录')
                return read_text(target)

        pairs = []
        for name in sorted(names):
            parts = PurePosixPath(name).parts
            if len(parts) < 3 or parts[-2] != '上下文' or '评测标注' in parts or '__MACOSX' in parts:
                continue
            for stage, (dialogue_name, artifact_name) in STAGES.items():
                if parts[-1] != dialogue_name:
                    continue
                parent = PurePosixPath(name).parent.parent
                if not selected(parent.name, stage):
                    continue
                artifact = (parent / '产物' / artifact_name).as_posix()
                if artifact not in names:
                    raise ValueError(f'缺少阶段最终产物 {artifact}')
                pairs.append({'requirement': parent.name, 'stage': stage, 'dialogue_name': name,
                              'dialogue': read(name), 'artifact_name': artifact, 'artifact': read(artifact)})
        return pairs
    finally:
        if archive:
            archive.close()
