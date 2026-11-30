"""Necessary field-local constant/value bindings, never semantic verification."""
import re
from decimal import Decimal, localcontext

from .evaluation import digest

CONSTANT = re.compile(r'(?<![A-Za-z0-9_])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![A-Za-z0-9_])')
NUMBER = re.compile(r'(?<![A-Za-z0-9_.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
                    r'(?:\s*(?:毫秒|分钟|小时|秒|天|ms|min|h|s|d))?(?![A-Za-z0-9_.])')
TIME = re.compile(r'^(.*?)(毫秒|分钟|小时|秒|天|ms|min|h|s|d)$')
SECONDS = {'毫秒': Decimal('.001'), 'ms': Decimal('.001'), '秒': Decimal(1), 's': Decimal(1),
           '分钟': Decimal(60), 'min': Decimal(60), '小时': Decimal(3600), 'h': Decimal(3600),
           '天': Decimal(86400), 'd': Decimal(86400)}
ENGLISH_SECONDS = {'millisecond': '.001', 'second': '1', 'minute': '60', 'hour': '3600',
                   'day': '86400', 'calendar day': '86400', 'week': '604800'}
FULL_SECONDS = {**SECONDS, **{unit: Decimal(value) for name, value in ENGLISH_SECONDS.items()
                             for unit in (name, name + 's')}}
FULL_UNITS = r'毫秒|分钟|小时|秒|天|milliseconds?|seconds?|minutes?|hours?|(?:calendar\s+)?days?|weeks?|ms|min|h|s|d'
FULL_NUMBER = re.compile(r'(?<![A-Za-z0-9_.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
                         rf'(?:\s*(?:{FULL_UNITS})(?![A-Za-z0-9_])|(?![A-Za-z0-9_.]))', re.I)
FULL_TIME = re.compile(rf'^(.*?)({FULL_UNITS})$', re.I)
CHINESE_VALUES = dict(zip('零一二三四五六七八九', range(10))) | {'〇': 0, '两': 2}
ENGLISH_SMALL = dict(zip(('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine',
                          'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen',
                          'seventeen', 'eighteen', 'nineteen'), range(20)))
ENGLISH_TENS = dict(zip(('twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'),
                        range(20, 100, 10)))
ENGLISH_VALUE = (rf"(?:{'|'.join(ENGLISH_TENS)})(?:[- \t]+(?:{'|'.join(tuple(ENGLISH_SMALL)[1:10])}))?"
                 rf"|{'|'.join(ENGLISH_SMALL)}")
CHINESE_VALUE = r'[一二三四五六七八九]?十[一二三四五六七八九]?|[零〇一二两三四五六七八九]'
ARABIC_VALUE = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
ENGLISH_DURATION_UNIT = r'milliseconds?|seconds?|minutes?|hours?|(?:calendar[- \t]+)?days?|weeks?'
BYTE_MULTIPLIERS = {'B': 1, '字节': 1, 'kB': 1000,
                    **{prefix + 'B': 1000 ** power for power, prefix in enumerate('KMGTPE', 1)},
                    **{prefix + 'iB': 1024 ** power for power, prefix in enumerate('KMGTPE', 1)}}
HORIZONTAL_SPACE = r'[^\S\r\n]'
RATE_TIME = rf'(?:{ARABIC_VALUE}{HORIZONTAL_SPACE}*)?(?i:{FULL_UNITS}|工作日|自然日|周)(?![A-Za-z0-9_])'
BYTE_AMOUNT = re.compile(
    rf'(?<![A-Za-z0-9_.\\$@#])(?<!\d,)(?P<amount>{ARABIC_VALUE}){HORIZONTAL_SPACE}*'
    r'(?P<unit>[KMGTPE]iB|[kKMGTPE]B|B|字节)(?![A-Za-z0-9_]|[.-][A-Za-z0-9_]'
    rf'|{HORIZONTAL_SPACE}*[/／]{HORIZONTAL_SPACE}*(?:[A-Za-z_]|{RATE_TIME})'
    rf'|{HORIZONTAL_SPACE}+(?i:per){HORIZONTAL_SPACE}+{RATE_TIME}'
    rf'|{HORIZONTAL_SPACE}*每{HORIZONTAL_SPACE}*{RATE_TIME})')
UNQUALIFIED_LIMIT_NAMES = ('上限', '阈值', '限额', '门槛', 'limit', 'threshold')
BYTE_LIMIT = re.compile(
    r'(?:^|[，,。；;、！!？?\n])[ \t]*(?:精确[ \t]*)?'
    r'(?P<name>[\u3400-\u9fff]{0,24}(?:上限|阈值|限额|门槛)|(?:[a-z][a-z0-9_-]*[ \t]+){0,3}(?:limit|threshold))'
    r'[ \t]*(?:(?P<plus>加|[+＋]|plus)|为|是|[:=：]|is)[ \t]*$', re.I)
WRITTEN_DURATION = re.compile(
    r'(?<![\d零〇一二两三四五六七八九十百千万亿])'
    rf'(?P<chinese>{CHINESE_VALUE})'
    r'[ \t]*(?:个[ \t]*)?(?P<chinese_unit>毫秒|分钟|小时|自然日|秒|天|周)'
    rf'|(?<![A-Za-z0-9_.-])(?P<english>{ENGLISH_VALUE})[- \t]+'
    rf'(?P<english_unit>{ENGLISH_DURATION_UNIT})(?![A-Za-z0-9_])', re.I)
LONG_ENGLISH_VALUE = re.compile(r'\b(?:hundred|thousand|million|billion|trillion)(?:[- \t]+and)?[- \t]+$', re.I)
ELAPSED_UNITS = rf'(?:elapsed|continuous)[- \t]+(?:{ENGLISH_DURATION_UNIT})'
CHINESE_ELAPSED_UNITS = r'自然日|(?:连续[ \t]*)?(?:毫秒|分钟|小时|秒|天|周)'


def _compile_qualified(english_value, english_unit, chinese_unit, chinese_value=CHINESE_VALUE):
    return re.compile(
        r'(?<![A-Za-z0-9_.\-])'
        rf'(?P<english>{ARABIC_VALUE}|{english_value})[- \t]+'
        rf'(?P<english_unit>{english_unit})(?![A-Za-z0-9_])'
        r'|(?<![\d.零〇一二两三四五六七八九十百千万亿])'
        rf'(?P<chinese>{ARABIC_VALUE}|{chinese_value})[ \t]*(?:个[ \t]*)?'
        rf'(?P<chinese_unit>{chinese_unit})', re.I)


V5_QUALIFIED_DURATION = _compile_qualified(
    ENGLISH_VALUE, rf'(?:business|working)[- \t]+days?|workdays?|{ELAPSED_UNITS}', '工作日|' + CHINESE_ELAPSED_UNITS)
QUALIFIED_ENGLISH_UNITS = rf'(?:business|working)[- \t]+(?:days?|hours?)|workdays?|{ELAPSED_UNITS}'
QUALIFIED_CHINESE_UNITS = '工作日|工作小时|' + CHINESE_ELAPSED_UNITS
V6_QUALIFIED_DURATION = _compile_qualified(ENGLISH_VALUE + '|a|an', QUALIFIED_ENGLISH_UNITS, QUALIFIED_CHINESE_UNITS)
FRACTIONAL_ENGLISH_VALUE = rf'(?:{ENGLISH_VALUE})[- \t]+and[- \t]+a[- \t]+half|half[- \t]+an?|{ENGLISH_VALUE}|a|an'
FRACTIONAL_CHINESE_VALUE = rf'(?:{CHINESE_VALUE})[ \t]*个[ \t]*半|{CHINESE_VALUE}|半'
V7_QUALIFIED_DURATION = _compile_qualified(FRACTIONAL_ENGLISH_VALUE, QUALIFIED_ENGLISH_UNITS,
                                          QUALIFIED_CHINESE_UNITS, FRACTIONAL_CHINESE_VALUE)
QUALIFIED_DURATION = _compile_qualified(
    FRACTIONAL_ENGLISH_VALUE, QUALIFIED_ENGLISH_UNITS + r'|milliseconds?|seconds?|minutes?|hours?',
    QUALIFIED_CHINESE_UNITS, FRACTIONAL_CHINESE_VALUE)
V6_RELATIVE_DAY = re.compile(
    r'(?P<chinese_direction>(?<![剩余])下|上)(?:[一1]个?|个)(?P<chinese_day>工作日|自然日)'
    r'|\b(?P<english_direction>next|following|previous|prior)[- \t]+'
    r'(?P<english_day>(?:business|working|calendar)[- \t]+day|workday)\b', re.I)
V7_RELATIVE_DAY = re.compile(
    r'(?P<chinese_direction>(?:(?<![剩余])下|上)(?:[一1]个?|个)|次一?|同(?:一个?|个))'
    r'(?P<chinese_day>工作日|自然日)'
    r'|\b(?P<english_direction>next|following|previous|prior|same)[- \t]+'
    r'(?P<english_day>(?:business|working|calendar)[- \t]+day|workday)\b', re.I)
V8_RELATIVE_DAY = re.compile(
    r'(?P<chinese_direction>(?:(?<![剩余])下|上)(?:[一1]个?|个)|次一?|同(?:一个?|个)|另一个?)'
    r'(?P<chinese_day>工作日|(?:本地)?自然日)'
    r'|(?P<plain_chinese_direction>另[一1]|同[一1]|前[一1]|后[一1]|次)[日天]'
    r'|\b(?P<english_direction>next|following|previous|prior|same)[- \t]+'
    r'(?P<english_day>(?:business|working|(?:local[- \t]+)?calendar)[- \t]+day|workday|day)\b'
    r'|(?<=\b(?:on|to) )(?:another|a[- \t]+different)[- \t]+day\b', re.I)
RELATIVE_DAY = re.compile(
    r'(?P<chinese_direction>(?:(?<![剩余])下|上)(?:[一1]个?|个)|次一?|同(?:一个?|个)|另一个?)'
    r'(?P<chinese_day>工作日|(?:本地)?自然日)'
    r'|(?P<plain_chinese_direction>另[一1]|同[一1]|(?<!提)前[一1]|后[一1]|(?<![每本这此各逐零一二两三四五六七八九十0-9])次)[日天]'
    r'|\b(?P<english_direction>next|following|previous|prior|same)[- \t]+'
    r'(?P<english_day>(?:business|working|(?:local[- \t]+)?calendar)[- \t]+day|workday|day)\b'
    r'|\b(?P<different_date>(?:another|a[- \t]+different)[- \t]+day)\b', re.I)
DIFFERENT_DATE_PREFIX = re.compile(r'\b(?:on|to|choose|pick|select)[ \t]+$|'
                                   r'\b(?:reschedule|schedule|move|shift)[^.;!?\r\n]{0,60}\bfor[ \t]+$', re.I)
TEMPORAL_KEYS = ('time-seconds:', 'business-days:', 'business-hours:', 'relative-business-day:', 'relative-calendar-day:')
BYTE_KEY = 'byte-size:'
BYTE_INCREMENT_KEY = 'byte-increment:'
V5_QUANTITY_PREFIX = re.compile(r'(?:[+−-]|[\d零〇一二两三四五六七八九十][ \t]*[/／点．][ \t]*|'
                                r'\bpoint[- \t]+)$', re.I)
QUANTITY_PREFIX = re.compile(r'(?:[+−-]|[\d零〇一二两三四五六七八九十百千万]\s*[/／⁄∕点．]\s*|'
                             r'[零〇一二两三四五六七八九十百千万]分之\s*|\bpoint[- \t]+)$', re.I)
SHARED_DURATION_RANGE = re.compile(
    rf'(?<![A-Za-z\d_.,+−–—~～/／-])(?P<lower>{ARABIC_VALUE})'
    r'(?:[ \t]*(?:至|到|[-–—~～])[ \t]*|[ \t]+to[ \t]+)(?=\d)', re.I)
RANGE_QUANTITY_PREFIX = re.compile(r'[第+−][ \t]*$')
UNQUANTIFIED_ARTICLE = re.compile(r'\b(?:on|during)\s+$', re.I)
WRITTEN_SECONDS = {**FULL_SECONDS, '自然日': Decimal(86400), '周': Decimal(604800)}
ENGLISH_VALUES = ENGLISH_SMALL | ENGLISH_TENS | {'a': 1, 'an': 1}
LEGACY_ATOM_POLICY = {'policy': 'grounded-atoms-v1', 'constant': CONSTANT.pattern, 'number': NUMBER.pattern,
                      'numbers': 'exact-decimal-with-commas; explicit-time-equivalence; no-fuzzy-rounding',
                      'bare_minimum': 10, 'seconds': {k: str(v) for k, v in SECONDS.items()},
                      'semantic_certification': False}
V2_ATOM_POLICY = {**LEGACY_ATOM_POLICY, 'policy': 'grounded-atoms-v2',
                  'numbers': 'exact-decimal-with-commas; time-needs-equal-normalized-unit; no-fuzzy-rounding'}
V3_ATOM_POLICY = {**V2_ATOM_POLICY, 'policy': 'grounded-atoms-v3', 'number': FULL_NUMBER.pattern,
                  'full_english_units': True, 'seconds': {key: str(value) for key, value in FULL_SECONDS.items()}}
V4_ATOM_POLICY = {**V3_ATOM_POLICY, 'policy': 'grounded-atoms-v4', 'written_duration': WRITTEN_DURATION.pattern,
                  'written_seconds': {key: str(value) for key, value in WRITTEN_SECONDS.items()}}
V5_ATOM_POLICY = {**V4_ATOM_POLICY, 'policy': 'grounded-atoms-v5',
                  'qualified_duration': V5_QUALIFIED_DURATION.pattern, 'quantity_prefix': V5_QUANTITY_PREFIX.pattern}
V6_ATOM_POLICY = {**V5_ATOM_POLICY, 'policy': 'grounded-atoms-v6',
                  'qualified_duration': V6_QUALIFIED_DURATION.pattern, 'relative_day': V6_RELATIVE_DAY.pattern}
V7_ATOM_POLICY = {**V6_ATOM_POLICY, 'policy': 'grounded-atoms-v7', 'qualified_duration': V7_QUALIFIED_DURATION.pattern,
                  'relative_day': V7_RELATIVE_DAY.pattern, 'quantity_prefix': QUANTITY_PREFIX.pattern,
                  'unquantified_article': UNQUANTIFIED_ARTICLE.pattern}
V8_ATOM_POLICY = {**V7_ATOM_POLICY, 'policy': 'grounded-atoms-v8', 'relative_day': V8_RELATIVE_DAY.pattern}
V9_ATOM_POLICY = {**V8_ATOM_POLICY, 'policy': 'grounded-atoms-v9', 'relative_day': RELATIVE_DAY.pattern,
                  'different_date_prefix': DIFFERENT_DATE_PREFIX.pattern}
V10_ATOM_POLICY = {**V9_ATOM_POLICY, 'policy': 'grounded-atoms-v10', 'qualified_duration': QUALIFIED_DURATION.pattern}
# Avoid reading the last character of “班次” plus the first character of “日志” as a date.
V11_ATOM_POLICY = {**V10_ATOM_POLICY, 'policy': 'grounded-atoms-v11',
                   'relative_day': RELATIVE_DAY.pattern.replace('[日天]', '(?:日(?!志)|天)')}
V12_ATOM_POLICY = {**V11_ATOM_POLICY, 'policy': 'grounded-atoms-v12',
                   'shared_duration_range': SHARED_DURATION_RANGE.pattern,
                   'range_quantity_prefix': RANGE_QUANTITY_PREFIX.pattern}
# “一个周转箱” and “三个周期” quantify objects or cycles, so 周 is not a unit here.
V13_WEEK_UNIT = r'周(?![转期刊报末边年])'
V13_ATOM_POLICY = {**V12_ATOM_POLICY, 'policy': 'grounded-atoms-v13',
                   'written_duration': WRITTEN_DURATION.pattern.replace('|周)', '|' + V13_WEEK_UNIT + ')'),
                   'qualified_duration': QUALIFIED_DURATION.pattern.replace('|周)', '|' + V13_WEEK_UNIT + ')')}
# “周期间” contains the duration unit followed by “期间”.
WEEK_UNIT = r'周(?!期(?!间)|[转刊报末边年])'
V14_ATOM_POLICY = {**V13_ATOM_POLICY, 'policy': 'grounded-atoms-v14',
                   'written_duration': V13_ATOM_POLICY['written_duration'].replace(V13_WEEK_UNIT, WEEK_UNIT),
                   'qualified_duration': V13_ATOM_POLICY['qualified_duration'].replace(V13_WEEK_UNIT, WEEK_UNIT)}
ATOM_POLICY = {**V14_ATOM_POLICY, 'policy': 'grounded-atoms-v15',
               'byte_amount': BYTE_AMOUNT.pattern, 'byte_multipliers': BYTE_MULTIPLIERS,
               'byte_limit': BYTE_LIMIT.pattern, 'byte_limit_names': list(UNQUALIFIED_LIMIT_NAMES),
               'byte_increment': 'unique-same-named-field-base; exact-integer-bytes',
               'untyped_matches': 'retain-v14-evidence-extraction',
               'byte_match': 'equal-exact-bytes; slash-pair-needs-an-explicit-unit-on-both-sides'}


class MissingAtomEvidence(ValueError):
    def __init__(self, message, gaps):
        super().__init__(message)
        self.gaps = gaps


def exact_decimal(value):
    text = format(value, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _duration_amount(match, text):
    value = match['chinese'] or match['english']
    if value[0].isdecimal():
        return Decimal(value.replace(',', ''))
    if match['chinese']:
        if value == '半':
            return Decimal('.5')
        whole, _, half = value.partition('个')
        whole = whole.strip()
        if '十' in whole:
            tens, ones = whole.split('十')
            amount = 10 * CHINESE_VALUES[tens or '一'] + CHINESE_VALUES.get(ones, 0)
        else:
            amount = CHINESE_VALUES[whole]
        return amount + Decimal('.5') if half.strip() == '半' else amount
    if LONG_ENGLISH_VALUE.search(text, max(0, match.start() - 64), match.start()):
        return None
    words = value.lower().replace('-', ' ').split()
    if words[0] == 'half':
        return Decimal('.5')
    if words[-3:] == ['and', 'a', 'half']:
        return sum(ENGLISH_VALUES[word] for word in words[:-3]) + Decimal('.5')
    if all(word in ENGLISH_VALUES for word in words):
        return sum(ENGLISH_VALUES[word] for word in words)
    return None


def _time_key(amount, multiplier):
    with localcontext() as context:
        context.prec = max(28, len(Decimal(amount).as_tuple().digits) + 8)
        return 'time-seconds:' + exact_decimal(amount * multiplier)


def _duration_key(amount, unit):
    unit = ' '.join(unit.lower().replace('-', ' ').split())
    if unit in ('工作小时', 'business hour', 'business hours', 'working hour', 'working hours'):
        return 'business-hours:' + exact_decimal(amount)
    if unit == '工作日' or unit.startswith(('business ', 'working ', 'workday')):
        return 'business-days:' + exact_decimal(amount)
    unit = unit.removeprefix('elapsed ').removeprefix('continuous ').removeprefix('连续').strip()
    return _time_key(amount, WRITTEN_SECONDS[unit]) if unit in WRITTEN_SECONDS else None


def _excluded_quantity(text, start, prefix):
    return prefix is not None and (prefix.search(text, max(0, start - 64), start)
                                  or LONG_ENGLISH_VALUE.search(text, max(0, start - 64), start))


def _byte_amounts(text, prefix):
    measurements, limits = [], {}
    previous_end = -1
    for match in BYTE_AMOUNT.finditer(text):
        start, end = match.span()
        limit = BYTE_LIMIT.search(text, max(0, start - 40), start)
        increment = limit and limit['plus']
        if not increment and _excluded_quantity(text, start, prefix):
            continue
        # A slash can separate two capacities, but it also appears in file paths.
        if text[start - 1:start] in ('/', '／') and previous_end != start - 1:
            continue
        amount = Decimal(match['amount'].replace(',', ''))
        multiplier = BYTE_MULTIPLIERS[match['unit']]
        with localcontext() as context:
            context.prec = max(context.prec, len(amount.as_tuple().digits) + len(str(multiplier)))
            size = amount * multiplier
        name = ' '.join(limit['name'].lower().split()) if limit else None
        if limit and not increment:
            limits.setdefault(name, set()).add(size)
        measurements.append((match, size, name if increment else None))
        previous_end = end
    for match, size, relative_to in measurements:
        keys = [BYTE_KEY + exact_decimal(size)]
        if relative_to:
            keys = [BYTE_INCREMENT_KEY + relative_to + ':' + exact_decimal(size)]
            bases = limits.get(relative_to, ())
            ambiguous = relative_to in UNQUALIFIED_LIMIT_NAMES and any(
                name != relative_to and name.endswith(relative_to) for name in limits)
            if len(bases) == 1 and not ambiguous:
                base, = bases
                if base == base.to_integral_value() and size == size.to_integral_value():
                    total = Decimal(int(base) + int(size))
                    keys.append(BYTE_KEY + exact_decimal(total))
        yield match.span(), {'text': match.group(), 'keys': keys}


def _written_durations(text, pattern, *, prefix, relative_positions):
    for match in pattern.finditer(text):
        if match.start() in relative_positions or _excluded_quantity(text, match.start(), prefix):
            continue
        amount = _duration_amount(match, text)
        unit = ' '.join((match['chinese_unit'] or match['english_unit']).lower().replace('-', ' ').split())
        if amount is not None and unit in WRITTEN_SECONDS:
            yield {'text': match.group(), 'keys': ['number:' + str(amount), _time_key(amount, WRITTEN_SECONDS[unit])]}


def _relative_day(match):
    groups = match.groupdict()
    unit = (groups.get('chinese_day') or groups.get('english_day') or 'day').lower()
    calendar = 'calendar' if unit == 'day' or 'calendar' in unit or unit.endswith('自然日') else 'business'
    direction = (groups.get('chinese_direction') or groups.get('english_direction')
                 or groups.get('plain_chinese_direction') or 'another').lower()
    if direction.startswith(('上', '前')) or direction in ('previous', 'prior'):
        relation = 'previous'
    elif direction.startswith('另') or direction == 'another':
        relation = 'another'
    else:
        relation = 'same' if direction.startswith('同') or direction == 'same' else 'next'
    return {'text': match.group(), 'keys': [f'relative-{calendar}-day:{relation}']}


def _qualified_durations(text, pattern, relative_positions, prefix, article):
    for match in pattern.finditer(text):
        start = match.start()
        if start in relative_positions or _excluded_quantity(text, start, prefix):
            continue
        if (article is not None and (match['english'] or '').lower() in ('a', 'an')
                and article.search(text, max(0, start - 64), start)):
            continue
        amount = _duration_amount(match, text)
        if amount is None:
            continue
        if typed := _duration_key(amount, match['chinese_unit'] or match['english_unit']):
            yield start, {'text': match.group(), 'keys': ['number:' + exact_decimal(amount), typed]}


def _shared_duration_bounds(text, patterns, numbers, times, relative_positions, prefix):
    for match in patterns['shared_duration_range'].finditer(text):
        start, end = match.span()
        if (start in relative_positions or _excluded_quantity(text, start, prefix)
                or patterns['range_quantity_prefix'].search(text, max(0, start - 64), start)):
            continue
        # Parse the upper bound after the delimiter so a range hyphen is not a minus sign.
        tail = text[end:]
        if duration := patterns['qualified_duration'].match(tail):
            upper_text = duration.group()
            unit = duration['chinese_unit'] or duration['english_unit']
            upper = _duration_amount(duration, tail)
        else:
            number = numbers.match(tail)
            duration = times.fullmatch(number.group().strip()) if number else None
            if not duration:
                continue
            upper_text, unit = duration.group(), duration[2]
            upper = Decimal(duration[1].strip().replace(',', ''))
        lower_text = match['lower']
        lower = Decimal(lower_text.replace(',', ''))
        for position, amount, raw in ((start, lower, lower_text), (end, upper, upper_text)):
            if amount is not None and (typed := _duration_key(amount, unit)):
                yield position, {'text': raw, 'keys': ['number:' + exact_decimal(amount), typed]}


def atoms(text, *, all_numbers=False, policy=ATOM_POLICY):
    rows = [{'text': match.group(), 'keys': ['constant:' + match.group()]} for match in CONSTANT.finditer(text)]
    seen = {row['text'] for row in rows}
    numbers, times, seconds = (FULL_NUMBER, FULL_TIME, FULL_SECONDS) if policy.get('full_english_units') else (NUMBER, TIME, SECONDS)
    patterns = {key: re.compile(policy[key], re.I)
                for key in ('quantity_prefix', 'qualified_duration', 'written_duration', 'relative_day', 'unquantified_article',
                            'different_date_prefix', 'shared_duration_range', 'range_quantity_prefix')
                if key in policy}
    relative = list(patterns['relative_day'].finditer(text)) if 'relative_day' in patterns else []
    if date_prefix := patterns.get('different_date_prefix'):
        relative = [match for match in relative if not match['different_date']
                    or date_prefix.search(text, max(0, match.start() - 80), match.start())]
    relative_positions = {position for match in relative for position in range(match.start(), match.end())}
    prefix = patterns.get('quantity_prefix')
    capacities = dict(_byte_amounts(text, prefix)) if 'byte_amount' in policy else {}
    capacity_positions = {position for start, end in capacities for position in range(start, end)}
    explicit = (dict(_qualified_durations(text, patterns['qualified_duration'], relative_positions, prefix,
                                         patterns.get('unquantified_article')))
                if 'qualified_duration' in patterns else {})
    bounds = (dict(_shared_duration_bounds(text, patterns, numbers, times, relative_positions, prefix))
              if 'shared_duration_range' in patterns else {})
    for match in numbers.finditer(text):
        if (match.start() in explicit or match.start() in bounds or match.start() in capacity_positions
                or match.start() in relative_positions
                or _excluded_quantity(text, match.start(), prefix)):
            continue
        raw = match.group().strip()
        time = times.fullmatch(raw)
        numeric = Decimal((time[1] if time else raw).strip().replace(',', ''))
        if not all_numbers and numeric < policy['bare_minimum'] and not time:
            continue
        keys = ['number:' + exact_decimal(numeric)]
        if time:
            unit = ' '.join(time[2].lower().split())
            keys.append(_time_key(numeric, seconds[unit]))
        if raw not in seen:
            rows.append({'text': raw, 'keys': keys})
            seen.add(raw)
    durations = (_written_durations(text, patterns['written_duration'], prefix=prefix,
                                    relative_positions=relative_positions)
                 if 'written_duration' in patterns else ())
    for row in [*durations, *explicit.values(), *(_relative_day(match) for match in relative)]:
        if row['text'] not in seen:
            rows.append(row)
            seen.add(row['text'])
    for value in [*bounds.values(), *capacities.values()]:
        if value not in rows:
            rows.append(value)
    return rows


def present(atom, text, *, policy=ATOM_POLICY):
    keys = set(atom['keys'])
    if policy is not LEGACY_ATOM_POLICY:
        typed_values = {key for key in keys if key.startswith(TEMPORAL_KEYS + (BYTE_KEY, BYTE_INCREMENT_KEY))}
        if typed_values:
            keys = typed_values
        elif 'byte_amount' in policy:
            policy = V14_ATOM_POLICY
    available = {key for candidate in atoms(text, all_numbers=True, policy=policy) for key in candidate['keys']}
    return bool(keys & available)


def missing_atoms(field):
    return [atom for atom in atoms(field['text']) if not any(present(atom, ref['quote']) for ref in field['evidence'])]


def validate_atoms(items, *, policy=ATOM_POLICY):
    fields, issues, gaps = [], [], []
    for item in items:
        for name in ('conclusion', 'reason', 'boundary'):
            field = item[name]
            bindings = [{'text': atom['text'], 'keys': atom['keys'],
                         'source_ids': [ref['source_id'] for ref in field['evidence']
                                        if present(atom, ref['quote'], policy=policy)]}
                        for atom in atoms(field['text'], policy=policy)]
            absent = [row for row in bindings if not row['source_ids']]
            if absent:
                issues.append(item['id'] + '.' + name + ': ' + ', '.join(row['text'] for row in absent[:12]))
                gaps.append({'item_id': item['id'], 'field': name, 'value': field, 'atoms': absent})
            fields.append({'item_id': item['id'], 'field': name, 'bindings': bindings})
    if issues:
        raise MissingAtomEvidence('字段自身引文缺少数值或大写常量；引用实际原文，不跨字段借证：'
                                  + '；'.join(issues[:20]), gaps)
    return {'policy': policy['policy'], 'policy_digest': digest(policy), 'fields': fields}
