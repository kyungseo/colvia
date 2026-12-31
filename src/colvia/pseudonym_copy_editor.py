"""One local copy editor. The native clients never receive the source index."""
from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import accumulate
import re

from .codec import RecordError, require
from .pseudonym_detection import kind_name, rule_name
from .pseudonym_document import CROSS_LINE, INVALID, TOO_LARGE, indices, trim_selection, units
from .pseudonym_limits import NAME_CHARACTERS
from .pseudonym_name_lookup import lookup, next_name
from .pseudonym_review_checks import ReviewChecks, _LEGAL_FORM
from ._copydesk.engine.copy_names import PARTICLES


_LABELS = {
    'options': ('이 부분 바꾸기…', 'Change this…'),
    'inspect': ('원래 값 보기', 'View original value'),
    'alias': ('가명으로 바꾸기', 'Use alias'),
    'mask': ('가리기(복원 안 됨)', 'Mask permanently'),
    'keep': ('사본에 원문 남기기', 'Keep original in copy'),
    'undo': ('실행 취소', 'Undo'),
    'redo': ('다시 실행', 'Redo'),
    'approve': ('이 기기에 사본 만들기', 'Create local copy'),
    'nextOpen': ('다음 확인할 곳', 'Next to check'),
    'returnSearch': ('검색 전 위치로', 'Back to reading'),
    'nextCheck': ('다음 재검토 항목', 'Next item to recheck'),
    'back': ('돌아가기', 'Back'),
    'next': ('다음 표시', 'Next highlight'),
    'previous': ('이전 표시', 'Previous highlight'),
    'names': ('이름·주소 찾기', 'Find names or text'),
    'lookUp': ('이름 찾기', 'Find matches'),
    'nextName': ('다음 이름', 'Next name'),
    'pickName': ('남은 위치로 이동', 'Go to visible match'),
    'clearNames': ('검색 결과 지우기', 'Clear results'),
    'search': ('사본에서 찾기', 'Find in copy'),
    'searchOriginal': ('원본에서 찾기', 'Find in original'),
    'keepPolicy': ('이 문구만 원문 남기기', 'Show this phrase here'),
    'applyAll': ('목록 전체에 적용', 'Apply to listed matches'),
    'skip': ('선택한 줄 빼기·다시 넣기', 'Skip or include selected rows'),
    'reset': ('제외한 곳 다시 넣기', 'Include skipped matches'),
    'earlier': ('이전 위치', 'Previous matches'),
    'later': ('다음 위치', 'More matches'),
    'discard': ('수정한 내용 버리고 닫기', 'Discard edits and close'),
    'revealOnce': ('여기만 원문 남기기', 'Show original here'),
    'cancel': ('닫기', 'Close'),
}

_EXPLICIT_ORIGINALS = ('excepted', 'kept', 'disclosed')


def _place(doc, row, column, sections):
    ko = doc.language == 'ko'
    label = f'{row}행' if ko else f'Line {row}'
    index = bisect_right(sections, row)
    if index:
        first = sections[index-1]
        kind, number = doc.sections[first]
        if kind == 'table' and column:
            n = row - first + 1
            return (f'표 {number} · {n}행 {column}열' if ko
                    else f'Table {number} · row {n}, column {column}')
        if kind == 'word-paragraph':
            paragraph = f'문단 {number}' if ko else f'Paragraph {number}'
            return paragraph if row == number else f'{paragraph} · {label}'
    return label


def _places(doc, pairs):
    """Map ordered source ranges to the displayed text in one pass."""
    span = shift = cursor = 0
    row = column = 1
    sections = sorted(doc.sections)
    for left, right in pairs:
        while span < len(doc.spans) and doc.spans[span][2].end <= left:
            _, j, edit = doc.spans[span]
            shift = j - edit.end
            span += 1
        if span < len(doc.spans) and doc.spans[span][2].start < right:
            i, j, edit = doc.spans[span]
            require((edit.start, edit.end) == (left, right), INVALID)
        else:
            i, j = left + shift, right + shift
        newlines = doc.original.count('\n', cursor, left)
        if newlines:
            row += newlines
            cursor = doc.original.rindex('\n', cursor, left) + 1
            column = 1
        if sections:
            # Word rows start with a delimiter. Escaped pipes are cell text.
            prefix = doc.original[cursor:left]
            if cursor == 0 or doc.original[cursor-1] == '\n':
                column = 0 if not prefix.startswith('|') else 1
            if column:
                column += len(re.findall(r'(?<!\\)(?:\\\\)*\|', prefix))
            if (cursor == 0 or doc.original[cursor-1] == '\n') and prefix.startswith('|'):
                column -= 1
        cursor = left
        yield i, j, _place(doc, row, column, sections)


def _context(text, i, j, value):
    before = text[max(0, i-25):i].split('\n')[-1]
    after = text[j:j+25].split('\n')[0]
    return f'{before}▸{value}◂{after}'


def _snippets(doc, checks):
    # Replacing each scalar with one of the same UTF-16 width also keeps
    # headings and nearby snippets from repeating flagged visible values.
    def hide(text):
        return ''.join(c if c == '\n' else '🔒' if ord(c) > 65535 else '•' for c in text)

    if checks.hide_excerpts:
        return hide(doc.text)
    # Mask in source coordinates first. A partial edit may leave adjacent
    # material visible on either side of the replacement in the main body.
    protected = []
    cursor = 0
    pairs = checks.private_spans | doc.kept | checks.excluded
    pairs.update((e.start, e.end) for e in doc.edits if e.kind == 'disclosed')
    for i, j in sorted(pairs):
        if j > cursor:
            protected.extend((doc.original[cursor:i], hide(doc.original[max(cursor,i):j])))
            cursor = j
    source = ''.join([*protected, doc.original[cursor:]])
    parts = []
    cursor = 0
    for edit in doc.edits:
        if edit.kind != 'disclosed':
            parts.extend((source[cursor:edit.start], edit.replacement))
            cursor = edit.end
    return ''.join([*parts, source[cursor:]])


_ROLE = re.compile(
    r'(?:발주|수요기관|참여기관|참여사|협력사|관계사|계열사|컨소시엄|제안사|유사 실적|수행 사례|수행 실적|'
    r'\b(?:contracting authority|buyers?|subcontractors?|bidders?|consortium|affiliates?|'
    r'partners?|past performance|prior engagements?|reference clients?)\b)', re.I)


def _role_links(text, ko):
    """Point to nearby context without copying names or selecting an edit target."""
    if not _ROLE.search(text):
        return []
    links = []
    offset = 0
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        hit = _ROLE.search(line)
        if hit:
            start = offset + units(line[:hit.start()])
            # Quote only the matched role keyword, never an unreviewed sentence.
            cue = hit.group()
            caption = (f'{number}행 “{cue}” · 주변의 기관명 확인' if ko else
                       f'Line {number} “{cue}” · Check nearby names')
            links.append([start, start, caption])
            if len(links) == 500:
                break
        offset += units(line)
    return links


def _clue_label(clue, value, ko):
    # A structural hint helps distinguish similar rows without echoing an
    # undetected credential or a manually protected value in a second view.
    if clue == 'sensitive':
        return '인증 정보 의심' if ko else 'Possible secret'
    if clue == 'repeat':
        return '같은 표현' if ko else 'Repeated text'
    if clue == 'possible-name':
        return '이름 후보' if ko else 'Possible name'
    if clue == 'possible-date':
        return '이름 옆 날짜' if ko else 'Date next to a name'
    if clue == 'building':
        return '주소 뒤 건물명' if ko else 'Building after address'
    if clue == 'context':
        # Two clues in one payment line often have the same location. Give
        # them distinct descriptions without repeating either name.
        suffix = value.casefold()
        if suffix.endswith(('은행', ' bank')):
            return '은행 이름' if ko else 'Bank name'
        if suffix.endswith(('지점', '금융센터', '영업부', ' branch', ' financial center', ' financial centre')):
            return '지점 이름' if ko else 'Branch name'
        return '기관·이름 후보' if ko else 'Possible organization or name'
    if re.fullmatch(r'[+\d() .-]+', value):
        return '번호' if ko else 'Number'
    if '/' in value or '\\' in value:
        return '경로·주소' if ko else 'Path or address'
    return '식별자' if ko else 'Identifier'


def _brief(doc, checks, pair, kind, visible):
    """A local reading cue only, never a stored label or a lookup token."""
    if (checks.hide_excerpts or kind not in ('context', 'possible-name', 'identifier', 'amount', 'ratio')
            or not 2 <= len(visible) <= 64 or not visible.isprintable()
            or visible != doc.original[slice(*pair)] or doc.is_protected_range(*pair)):
        return ''
    # Never repeat arbitrary identifiers, credential-shaped strings or paths
    # in the list. Common slash-separated acronyms can be read at a glance.
    if kind == 'identifier':
        if not re.fullmatch(r'[A-Z]{2,6}/[A-Za-z]{2,8}', visible):
            return ''
        cue = visible
    elif kind in ('amount', 'ratio'):
        if not re.fullmatch(r'[0-9., %₩$€£금원억만천백조A-Za-z]+', visible):
            return ''
        cue = visible[:min(8, len(visible)-1)] + '…'
    else:
        if not all(c.isalpha() or c in " .-’'" for c in visible):
            return ''
        cue = visible[:min(10, len(visible)-1)].rstrip() + '…'
    return f' “{cue}”'


class _GroupIds:
    """Match surviving source occurrences inside one review. Never send a name or a digest."""

    def __init__(self):
        self._last = {}
        self._serial = 0

    def match(self, groups):
        # Neither output offsets nor rendered captions survive edits. Only reuse
        # a number for an unambiguous continuation, not after a split or merge.
        previous = [{self._last[k] for k in members if k in self._last} for members in groups]
        uses = Counter(n for candidates in previous for n in candidates)
        current, numbers = {}, []
        for members, candidates in zip(groups, previous):
            if len(candidates) == 1 and uses[next(iter(candidates))] == 1:
                number = next(iter(candidates))
            else:
                self._serial += 1
                number = self._serial
            numbers.append(number)
            current.update((k, number) for k in members)
        self._last = current
        return numbers


def navigation(doc, checks=None, *, urgent=None, members=None):
    """Return counts and local context, with no hidden value or lookup key."""
    ko = doc.language == 'ko'
    checks = checks or ReviewChecks(doc)
    categories = {
        'pending': '확인할 곳 · 원문 보임' if ko else 'Visible · check before sharing',
        'excepted': '일괄 처리에서 뺀 원문' if ko else 'Skipped in batch, still visible',
        'conflict': '같은 이름인지 확인(선택)' if ko else 'Check possible name matches',
        'alias': '가명' if ko else 'Alias',
        'uncertain': '자동으로 바꾼 것이 맞는지 확인할 곳' if ko else 'Check automatic changes',
        'mask': '가림' if ko else 'Masked',
        'kept': '원문으로 남긴 곳' if ko else 'Kept',
        'disclosed': '원문 공개' if ko else 'Visible',
    }
    edits = {(e.start, e.end): e for e in doc.edits}
    pairs = sorted(edits.keys() | doc.kept | doc.exceptions | checks.pending.keys())
    first_place = {}
    groups = defaultdict(list)
    origins = defaultdict(list)
    aliases = {raw: label.split('·', 1)[0].removeprefix('⟦') for label, raw in doc.mapping.items()}
    counts = defaultdict(Counter)
    types = {}
    # Keep the reference of a technical clue across edits. Renumbering
    # the visible rows can move a saved caption to a different occurrence.
    references = {pair: n for n, pair in enumerate(
        ((a, b) for a, b, kind in doc._initial_clues if kind == 'identifier'), 1)}
    technical_refs = {}
    marks = [m for m in doc.marks if m[2] == 'heading']
    outline = []
    snippets = _snippets(doc, checks)
    raw = snippets.encode('utf-16-le')
    for a, b, _ in marks:
        title = raw[2*a:2*b].decode('utf-16-le')
        outline.append([a, b, title[:90]])
    offset = previous = 0
    for pair, (i, j, place) in zip(pairs, _places(doc, pairs)):
        edit = edits.get(pair)
        d = doc.detections.get(pair)
        clue = checks.repeated_names.get(pair) or checks.pending.get(pair)
        kind = ('pending' if clue else 'conflict' if pair in checks.conflicts else
                edit.kind if edit else 'excepted' if pair in checks.excluded else 'kept')
        raw_value = doc.original[slice(*pair)]
        category = d.kind if d else ('name' if raw_value in aliases else 'mask')
        label = aliases.get(raw_value) or kind_name(category, doc.language)
        if kind in ('kept', 'excepted') and not edit and not d:
            # Preserve an existing name group. A visible numeric row can
            # share a spelling with a different type of edited value.
            category = doc._manual_kind(*pair)
            if category != 'name':
                label = kind_name(category, doc.language)
            elif raw_value not in aliases:
                label = '원문' if ko else 'Original'
        elif edit and edit.reversible:
            label = edit.replacement.split('·', 1)[0].removeprefix('⟦')
        visible = doc.text[i:j]
        value = snippets[i:j]
        if clue:
            category = clue
            label = _clue_label(clue, raw_value, ko)
            if pair in checks.number_labels:
                category = checks.number_labels[pair]
                label = {'postal': ('우편번호', 'Postal code'),
                         'certificate': ('자격증 번호', 'Certificate number')}[category][not ko]
            if raw_value not in aliases and pair not in checks.repeated_names:
                label += _brief(doc, checks, pair, clue, visible)
            reason = {
                'sensitive': ('비밀번호나 키인지 확인', 'Check for a password or key'),
                'context': ('실제 이름이 남았는지 확인', 'Check for an exposed name'),
                'possible-name': ('사람이나 기관의 이름인지 확인', 'Check whether this identifies a person or organization'),
                'possible-date': ('생년월일인지 확인', 'Check whether this is a date of birth'),
                'building': ('건물명으로 위치를 알 수 있는지 확인', 'Check if this reveals a location'),
                'repeat': ('앞서 바꾼 표현과 같은지 확인', 'Compare with your earlier edit'),
                'identifier': ('번호나 기술 표기, 주소로 대상을 알아볼 수 있는지 확인',
                               'Check whether a number, technical term or address identifies someone'),
            }.get(clue, ('공개해도 되는 표현인지 확인', 'Check whether this can be shared'))[not ko]
            if clue == 'repeat' and doc.is_protected_range(*pair):
                reason = '원문이 보입니다. 가리기를 선택하세요.' if ko else 'Still visible. Choose Mask.'
        elif kind == 'conflict':
            reason = ('원래 이름을 비교해 보세요. 가명은 따로 유지됩니다.' if ko else
                      'Compare original names. Aliases stay separate.')
        elif d:
            reason = rule_name(d.rule, doc.language)
            if not edit or edit.reversible != d.reversible or kind == 'disclosed' or (
                    d.uncertain and kind != 'uncertain'):
                reason += ' · 직접 수정' if ko else ' · Edited'
        else:
            reason = '직접 선택' if ko else 'Manual'
        if kind in ('alias', 'mask', 'uncertain') and not d:
            label += ' · 직접 수정' if ko else ' · Manual edit'
        if d and d.rule == 'policy':
            reason += ' · 한 곳만 변경 가능' if ko else ' · One occurrence only'
        if edit and edit.locked and kind != 'disclosed':
            if doc.can_disclose_range(*pair):
                reason += ' · 한 곳만 변경 가능' if ko else ' · One occurrence only'
            else:
                reason += (' · 잠금 · 원문으로 남길 수 없음' if ko else
                           ' · Locked · cannot show the original')
        first = offset + units(doc.text[previous:i])
        last = first + units(visible)
        offset, previous = last, j
        if clue == 'identifier' and pair in references:
            technical_refs[first, last] = references[pair]
        marks.append([first, last, kind])
        if urgent is not None and clue in ('sensitive', 'context', 'possible-name'):
            urgent[first, last] = 0 if clue == 'sensitive' else 1
        # Group by exact original spelling only within this Python process.
        # A masked value is represented in the client by its category and ordinal.
        key = label, raw_value
        first_place.setdefault(key, place)
        types.setdefault(key, category)
        counts[key][kind] += 1
        context = '' if clue else _context(snippets, i, j, value[:40] or doc.mask)
        if members is not None:
            origins[key].append(('pending' if clue else 'marked', *pair))
        groups[key].append([first, last, f'{place} · {categories[kind]} · {reason}   {context}'])
    def priority(key):
        kinds = counts[key]
        if types[key] == 'sensitive':
            return -1
        if types[key] in ('context', 'possible-name'):
            return 0
        if 'excepted' in kinds or types[key] == 'repeat':
            return 1
        if 'conflict' in kinds or 'disclosed' in kinds:
            return 2
        if 'pending' in kinds:
            return 3
        if 'uncertain' in kinds:
            return 4
        return {'organization': 5, 'person': 6, 'name': 7}.get(types[key], 8)
    # Related legal forms are navigation hints, never a merged restoration key.
    related = defaultdict(list)
    for key, kinds in counts.items():
        if 'conflict' in kinds and key[1] in aliases:
            base = checks.parallel.get(key[1]) or _LEGAL_FORM.sub('', key[1])
            if len(base) >= 2:
                related[base].append(key)
    neighbors = {key: family for family in related.values() if len(family) > 1 for key in family}
    entries = []
    shown = set()
    ordinal = defaultdict(int)
    # Group labels can collide even with a location, e.g. two IDs in one cell.
    pending_labels = Counter((k[0], first_place[k]) for k in groups if 'pending' in counts[k])
    # Keep short lists directly accessible. Group long runs of technical
    # clues without hiding any sighting, changing priority or losing order.
    compact = sum(kind == 'identifier' for kind in types.values()) > 6
    technical = []
    for key in sorted(groups, key=priority):
        label, raw_value = key
        if compact and types[key] == 'identifier' and set(counts[key]) == {'pending'}:
            technical.extend([a, b, f'{label} · {caption}'] for a, b, caption in groups[key])
            continue
        if key in neighbors:
            if key in shown:
                continue
            family = neighbors[key]
            shown.update(family)
            names = ' · '.join(k[0] for k in family[:3])
            if len(family) > 3:
                names += ' …'
            title = f'같은 이름인지 확인(선택) · {names}' if ko else f'Check possible name matches · {names}'
            rows = [[a, b, f'{k[0]} · {caption}'] for k in family for a, b, caption in groups[k]]
            if members is not None:
                members.append([('family', *origin) for k in family for origin in origins[k]])
            entries.append([title, sorted(rows)])
            continue
        kinds = counts[key]
        places = groups[key]
        if 'pending' in kinds:
            at = label, first_place[key]
            if pending_labels[at] > 1:
                ordinal[at] += 1
                label += f' {ordinal[at]}'
            label += f' · {first_place[key]}'
            if types[key] in ('context', 'possible-name', 'sensitive'):
                label += ' · 먼저 확인' if ko else ' · Check first'
        elif raw_value not in aliases or set(kinds) <= {'kept', 'excepted'}:
            ordinal[label] += 1
            label += f' {ordinal[label]}'
        count = f'{len(places)}곳' if ko else str(len(places))
        detail = categories[next(iter(kinds))] if len(kinds) == 1 else ', '.join(
            f'{categories[k]} {n}' for k, n in kinds.items())
        if members is not None:
            members.append(origins[key])
        entries.append([f'{label} · {count} · {detail}', places])
    if technical:
        title = '기술 표기·번호·주소 일부 확인 · 원문 보임' if ko else 'Check technical terms, numbers and address details · Visible'
        rows = []
        for n, (a, b, caption) in enumerate(sorted(technical), 1):
            # A newly visible fragment has no original reference.
            ref = technical_refs.get((a, b), f'+{n}')
            rows.append([a, b, f'#{ref} · {caption}'])
        if members is not None:
            members.insert(sum(priority(key) < 3 for key in groups), ['technical'])
        entries.insert(sum(priority(key) < 3 for key in groups), [f'{title} · {len(rows)}', rows])
    cues = []
    if checks.indirect:
        # Keep contextual suggestions outside the edit/undo counts. A link
        # selects just the visible range, accounting for preceding replacements.
        from .pseudonym_review_checks import indirect_clue_label
        previous = offset = 0
        # Contextual highlights mark visible text. An existing mark stays
        # the only review stop when the two ranges overlap.
        occupied = sorted((a, b) for a, b, name in marks if name != 'heading')
        ends = list(accumulate((end for _, end in occupied), max))
        sites = ((a, b) for a, b, _ in checks.indirect)
        for (a, b, kind), (i, j, place) in zip(checks.indirect, _places(doc, sites)):
            offset += units(doc.text[previous:i])
            previous = i
            end = offset + units(doc.text[i:j])
            pos = bisect_right(ends, offset)
            if pos < len(occupied) and occupied[pos][0] < end:
                continue
            if urgent is not None:
                urgent[offset, end] = 2
            marks.append([offset, end, kind if kind in ('amount', 'ratio') else 'business'])
            cue = _brief(doc, checks, (a, b), kind, doc.text[i:j]) if doc.text[i:j] not in aliases else ''
            label = indirect_clue_label(kind, doc.language)
            cues.append([offset, end, f'{place} · {label}{cue}'])
        marks.sort(key=lambda row: row[0])
        title = '가리지 않은 금액·사업·시스템 정보' if ko else 'Visible amounts, business and system details'
        urgent_count = sum(kind in ('sensitive', 'context', 'possible-name') for kind in types.values())
        if cues:
            if members is not None:
                members.insert(urgent_count, ['indirect'])
            entries.insert(urgent_count, [f'{title} · {len(cues)}' + ('+' if checks.indirect_more else ''), cues])
    nearby = _role_links(snippets, ko)
    if nearby:
        title = '관련 기관명 확인(선택)' if ko else 'Check related organizations (optional)'
        if len(nearby) == 500:
            title += ' · 처음' if ko else ' · First'
        urgent_count = sum(kind in ('sensitive', 'context', 'possible-name') for kind in types.values())
        index = max(3, urgent_count) + bool(cues)
        if members is not None:
            members.insert(index, ['related'])
        entries.insert(index, [f'{title} · {len(nearby)}', nearby])
    if outline:
        if members is not None:
            members.append(['outline'])
        entries.append([('목차' if ko else 'Outline') + f' · {len(outline)}', outline])
    return marks, entries


def find(doc, query, start, end, original):
    """Return the current match and total for the selected projection."""
    return _find_details(doc, query, start, end, original)[:2]


def _matches(doc, query, original):
    if original:
        for match in re.finditer(re.escape(query), doc.original):
            yield match.start(), match.end(), False
        return
    labels = (p for p in doc.spans if p[2].kind != 'disclosed')
    label = next(labels, None)
    cursor = 0
    while (i := doc.text.find(query, cursor)) >= 0:
        j = cursor = i + len(query)
        while label and label[1] <= i:
            label = next(labels, None)
        marked = label is not None and label[0] < j
        # A hit ending in visible text may use the first letters of a
        # separate original match. Resume at the last label's right edge.
        while label and label[0] < j:
            cursor = min(label[1], j)
            if cursor == j:
                break
            label = next(labels, None)
        yield i, j, marked


def _find_details(doc, query, start, end, original):
    """Classify each copy match without changing its literal search bounds."""
    require(0 < len(query) <= NAME_CHARACTERS and query.strip()
            and not any(c in query for c in '\r\n\0'), INVALID)
    left, right = indices(doc.text, start, end)
    first = following = previous = None
    count = span = shift = marked = hits = 0
    for i, j, includes_label in _matches(doc, query, original):
        hits += 1
        if original:
            while span < len(doc.spans) and doc.spans[span][2].end <= i:
                _, b, edit = doc.spans[span]
                shift = b - edit.end
                span += 1
            a, b = i + shift, j + shift
            pos = span
            while pos < len(doc.spans) and doc.spans[pos][2].start < j:
                x, y, edit = doc.spans[pos]
                a = min(a, x)
                b = y + max(0, j - edit.end)
                pos += 1
            i, j = a, b
        if previous == (i, j):
            continue
        marked += includes_label
        count += 1
        previous = i, j
        if first is None:
            first = count, i, j, includes_label
        # Two source matches can start at the same alias. The second
        # may extend into visible text and needs its own search stop.
        extends_mark = original and i == left and j > right
        if following is None and (i > left or i == left == right or extends_mark):
            following = count, i, j, includes_label
    if first is None:
        return 0, 0, 0, False, 0
    number, i, j, includes_label = following or first
    doc.focus = [units(doc.text[:i]), units(doc.text[:j])]
    return number, count, marked, includes_label, hits


def _compare_names(doc, checks, selected):
    """Look up reversible spellings only after an explicit local inspection."""
    if selected not in checks.conflicts:
        return []
    name = doc.original[slice(*selected)]
    base = checks.parallel.get(name) or _LEGAL_FORM.sub('', name)
    found = {}
    for edit in doc.edits:
        pair = edit.start, edit.end
        if pair == selected or pair not in checks.conflicts or edit.locked or not edit.reversible:
            continue
        value = doc.original[slice(*pair)]
        if value == name or value in found:
            continue
        if ((len(base) >= 2 and (checks.parallel.get(value) or _LEGAL_FORM.sub('', value)) == base)
                or (value.startswith(name) and value[len(name):] in PARTICLES)
                or (name.startswith(value) and name[len(value):] in PARTICLES)):
            candidate = doc.name_at(*doc._focus(*pair))
            if candidate is not None:
                found[value] = candidate
            if len(found) == 6:
                break
    return list(found.values())


def _numeric_group(doc, checks, selected):
    """Offer one type of visible numeric clue, using only local source ranges."""
    money = next((kind for a, b, kind in checks.indirect if (a, b) == selected), None)
    if money in ('amount', 'ratio'):
        pairs = tuple((a, b) for a, b, kind in checks.indirect if kind == money)
        label = kind_name(money, doc.language)
    elif checks.pending.get(selected) == 'identifier':
        number_type = doc._manual_kind(*selected)
        if number_type not in ('number-alias', 'certificate-alias'):
            return None
        pairs = tuple(sorted(pair for pair, clue in checks.pending.items()
                             if clue == 'identifier' and doc._manual_kind(*pair) == number_type))
        label = kind_name(number_type, doc.language)
    else:
        return None
    ranges = doc.group_ranges(pairs)
    if len(ranges) > 1 and selected in ranges:
        return label, ranges, len(pairs) - len(ranges)
    return None


def _keep_label(ko, changed):
    if changed:
        return '원래 글로 되돌리기' if ko else 'Restore original text'
    return '사본에 그대로 두기' if ko else 'Leave as is in the copy'


def _choices(doc, display, start, end, checks):
    """Keep original values and the candidate ranges inside this editing session."""
    ko = doc.language == 'ko'
    left, right = selected = doc.selection(start, end)
    current = next((e for e in doc.edits if (e.start, e.end) == selected), None)
    hit = doc.detections.get(selected)
    labels = {}
    quick = ()
    protected = doc.is_protected_range(*selected)
    if current and current.reversible:
        if selected in checks.conflicts:
            labels['inspect'] = '원래 이름 함께 비교…' if ko else 'Compare original names…'
        else:
            labels['inspect'] = '원래 값 보기' if ko else 'View original value'
    elif current and doc.contact_at(start, end) is not None:
        labels['inspect'] = '가린 연락처 확인…' if ko else 'View masked contact…'
    active = doc.original[left:right] in doc.mapping.values()
    if (not current or current.reversible) and not protected and not (hit and hit.rule == 'policy'):
        quick = doc.quick_alias_ranges(start, end)
        if quick:
            n = len(quick)
            rest = doc.outside_batch(left, right, quick)
            if active:
                labels['quickAlias'] = (f'남은 {n}곳도 같은 가명으로' if ko else
                                        f'Use the same alias for {n} more ' + ('match' if n == 1 else 'matches'))
            elif not rest:
                labels['quickAlias'] = f'{n}곳 모두 가명으로' if ko else f'Alias all {n} matches'
    single = '가명으로 바꾸기' if ko else 'Use an alias'
    if not current and not protected and not (hit and hit.rule == 'policy'):
        labels['aliasOne'] = single
        try:
            multiple = len(doc.batch_ranges(start, end, visible_only=True)[0]) > 1
        except RecordError as err:
            if err.code not in (INVALID, TOO_LARGE):
                raise
            multiple = False
        if (not hit or hit.bulk_allowed) and multiple:
            labels['aliasOne'] = '여기만 가명으로' if ko else 'Alias just this one'
            labels['alias'] = '가명으로 바꿀 위치 선택…' if ko else 'Choose where to use an alias…'
    elif current and current.kind == 'mask' and hit is None and not protected:
        labels['aliasOne'] = single
    if current and current.kind == 'disclosed':
        labels['mask'] = '이 값 전체 가리기(복원 불가)…' if ko else 'Mask whole value (cannot restore)…'
    elif not current or current.reversible:
        labels['mask'] = '가리기(답변에서 복원 불가)' if ko else 'Mask (cannot restore in replies)'
        if protected or current or hit and not hit.bulk_allowed or doc.original.count(doc.original[left:right]) > 1:
            labels['mask'] += '…'
    if current and current.kind != 'disclosed' and (not protected or doc.can_disclose_range(*selected)):
        labels['keep'] = _keep_label(ko, True) + '…'
    elif not current and not protected and selected not in doc.kept:
        labels['keep'] = _keep_label(ko, False) + '…'
    group = _numeric_group(doc, checks, selected) if not current and not protected else None
    if group:
        title, ranges, _ = group
        labels['quickAlias'] = (f'{title} {len(ranges)}곳 중 선택…' if ko else
                                f'{title} locations ({len(ranges)})…')
    if not labels:
        return 'locked', ()
    # Only echo a visible numeric cue, never a hidden value or arbitrary selection.
    if not current and not protected and any(
            (a, b) == selected and kind in ('amount', 'ratio') for a, b, kind in checks.indirect):
        value = doc.original[left:right]
        if len(value) <= 36 and re.fullmatch(r'[0-9., %₩$€£금원억만천백조A-Za-z]+', value):
            labels = {key: f'{value} · {label}' for key, label in labels.items()}
    decision = display('choices', '', '', '', *labels, captions=labels | {'cancel': '돌아가기' if ko else 'Back'})
    if group and decision['action'] == 'quickAlias':
        return 'numericGroup', group
    return decision['action'], quick


def _visible_positions(marks, urgent, *, review_visible=False):
    positions = []
    for a, b, kind in marks:
        pair = a, b
        if review_visible and kind in _EXPLICIT_ORIGINALS:
            urgent[pair] = 4
            positions.append(pair)
        elif kind in ('pending', 'excepted', 'amount', 'ratio', 'business'):
            positions.append(pair)
    return list(dict.fromkeys(positions))


def _next_open(doc, positions, urgent, start, end, anchor):
    def rank(pair):
        return urgent.get(pair, 3)

    def key(pair):
        return rank(pair), *doc.source_anchor(*pair)

    positions.sort(key=lambda pair: (rank(pair), *pair))
    pair = start, end
    if pair in positions:
        anchor = key(pair)
    if anchor is not None:
        index = bisect_right(positions, anchor, key=key)
    elif not urgent:
        index = bisect_right(positions, start - int(start == end), key=lambda pair: pair[0])
    else:
        index = 0
    # The ordinal counts currently visible locations, not completed reviews.
    ko = doc.language == 'ko'
    wrapped = index == len(positions)
    index %= len(positions)
    pair = positions[index]
    doc.focus = list(pair)
    bucket = rank(pair)
    labels = (('비밀값', 'Secrets'), ('이름·기관', 'Names and organizations'),
              ('금액·업무 정보', 'Amounts and business details'),
              ('기술 표기·그 밖의 원문', 'Technical terms and other text'),
              ('직접 남긴 원문', 'Originals left visible'))
    group = labels[bucket][not ko]
    number = 1 + sum(rank(item) == bucket for item in positions[:index])
    total = sum(rank(item) == bucket for item in positions)
    if wrapped:
        prefix = '처음으로 돌아왔습니다. ' if ko else 'Back to the start. '
    elif anchor is not None and anchor[0] != bucket:
        prefix = '다음 묶음 · ' if ko else 'Next group · '
    else:
        prefix = ''
    progress = f'{group} {number}/{total} · 전체 {index+1}/{len(positions)}' if ko else (
        f'{group} {number} of {total} · Overall {index+1} of {len(positions)}')
    return key(pair), prefix + progress


def _replacement_notice(doc, action, selected, changed):
    ko = doc.language == 'ko'
    n = len(changed)
    count = doc.remaining(*selected)
    if action == 'alias':
        applied = f'{n}곳을 가명으로 바꿨습니다.' if ko else f'Updated {n} with an alias.'
    else:
        applied = f'{n}곳을 가렸습니다.' if ko else f'Masked {n} locations.'
    if count:
        if ko:
            return count, f'{applied} 같은 표현 {count}곳이 원문으로 남았습니다.'
        matching = ('1 matching occurrence remains visible.' if count == 1 else
                    f'{count} matching occurrences remain visible.')
        return count, f'{applied} {matching}'
    marked = sum(includes_label for _, _, includes_label in _matches(doc, doc.original[slice(*selected)], False))
    suffix = '표기가 같은 원문 0곳.' if ko else 'Exact matches · Original text 0.'
    if marked:
        suffix += (f' 가명·가림 표시 포함 {marked}곳.' if ko else f' With alias or mask {marked}.')
    value = doc.original[slice(*selected)]
    if value.lower() != value.upper():
        # Count only original, visible runs. Never treat an alias as a hit,
        # match across a mask, or expand the user's edit to a variant.
        folded = value.casefold()
        variants = sum(doc.original[i:j].casefold().count(folded) for i, j in doc.visible_runs(()))
        if variants:
            suffix += (f' 대소문자를 구분하지 않으면 {variants}곳이 남습니다.' if ko else
                       f' Ignoring case, {variants} ' + ('match remains.' if variants == 1 else 'matches remain.'))
    suffix += (' 정식 이름과 약칭, 다른 표기도 확인하세요.' if ko else
               ' Check full names, abbreviations and other spellings.')
    return count, f'{applied} {suffix}'


def _history_notice(change, undo, ko):
    action, count = change
    labels = {
        'alias': ('가명 적용', 'aliasing'),
        'mask': ('가리기', 'masking'),
        'keep': ('원문 남기기', 'keeping the original'),
        'disclose': ('원문 표시', 'showing the original'),
        'exclude': ('일괄 변경 제외', 'excluding from bulk changes'),
    }
    if ko:
        verb = '취소했습니다' if undo else '다시 실행했습니다'
        return f'{labels[action][0]} {count}곳을 {verb}.'
    verb = 'Undid' if undo else 'Redid'
    unit = 'location' if count == 1 else 'locations'
    return f'{verb} {labels[action][1]} in {count} {unit}.'


def _next_match(doc, recent, start, end):
    """Visit literal matches in the source runs, never in generated replacements."""
    selected, changed, remaining = recent
    left, right = indices(doc.text, start, end)
    if remaining:
        expression = re.compile(re.escape(doc.original[slice(*selected)]))
        def matches():
            offset = 0
            spans = iter(doc.spans)
            current = next(spans, None)
            for i, j in doc.visible_runs():
                while current and current[2].end <= i:
                    offset = current[1] - current[2].end
                    current = next(spans, None)
                for m in expression.finditer(doc.original, i, j):
                    yield m.start() + offset, m.end() + offset
        positions = matches()
    else:
        positions = ((i, j) for i, j, _ in _places(doc, changed))
    first = None
    for i, j in positions:
        if first is None:
            first = i, j
        if i > left or i == left == right:
            first = i, j
            break
    require(first is not None, INVALID)
    doc.focus = [units(doc.text[:p]) for p in first]


def _search_notice(ko, original, at, count, marked, on_mark, hits):
    if original and hits > count:
        return (f'원본에서 {hits}곳 찾음 · 사본 위치 {at}/{count} · 같은 범위는 한 번만 선택합니다.' if ko else
                f'Original · {hits} matches · Copy location {at} of {count} · Each range is selected once.')
    if marked:
        if ko:
            current = '표시 포함' if on_mark else '원문'
            return (f'사본에서 {count}곳 찾음 · {at}번째({current}) · 원문 {count-marked}곳'
                    f' · 가명·가림 표시 포함 {marked}곳')
        current = 'with mark' if on_mark else 'original text'
        return (f'Copy · Match {at} of {count} ({current}) · Original text {count-marked}'
                f' · With alias or mask {marked}')
    if ko:
        scope = '원본' if original else '사본'
        return (f'{scope}에서 {count}곳 찾음 · {at}번째' if count else
                f'{scope}에서 일치하는 표현을 찾지 못했습니다.')
    scope = 'Original' if original else 'Copy'
    return f'{scope} · Match {at} of {count}' if count else f'{scope} · No matching text.'


def _batch(doc, display, action, start, end, checks, *, confirm=False, group=None):
    ranges, skipped = group[1:] if group else doc.batch_ranges(start, end, visible_only=action == 'alias')
    require(bool(ranges), INVALID)
    # A single ordinary mask can be undone. Keep the extra decision when the
    # requested selection would grow to cover an entire existing marker.
    exact_mask = (action == 'mask' and len(ranges) == 1 and not skipped
                  and not any((e.start, e.end) == ranges[0] for e in doc.edits)
                  and doc._focus(*ranges[0]) == [start, end])
    if len(ranges) == 1 and (not confirm or exact_mask):
        return False, ()
    selected = ranges.index(doc.selection(start, end))
    text = _snippets(doc, checks)
    positions = list(_places(doc, ranges))
    size = 40
    visited = set()
    first = selected // size * size if action == 'keep' else 0
    excluded = set(range(len(ranges))) - {selected} if action == 'keep' else set()
    ko = doc.language == 'ko'
    label = _LABELS[action][not ko]
    # Only show an eligible exact target in the explicit, local Keep dialog.
    # Never put its original spelling in a heading, menu, or unrelated row.
    original = None
    if action == 'keep':
        left, right = ranges[selected]
        changed = any((e.start, e.end) == (left, right) for e in doc.edits)
        label = _keep_label(ko, changed)
        require(not doc.is_protected_range(left, right), 'copy-permanent-mask')
        if doc.allow_disclosure:
            original = doc.original[left:right]
    while True:
        visited.add(first)
        snippets, rows, marks = [], [], []
        offset = 0
        for index, (i, j, place) in enumerate(positions[first:first+size], first):
            # Font fallback may render both ballot boxes as the same square.
            check = (('[제외]' if ko else '[Skip]') if index in excluded
                     else ('[적용]' if ko else '[Include]'))
            if action == 'keep':
                check = (('[현재 상태 유지]' if ko else '[Keep as is]') if index in excluded
                         else ('[원문 표시]' if ko else '[Show original]'))
                if index not in excluded:
                    marks.append([offset, offset + units(check), 'disclosed'])
            elif index in excluded:
                marks.append([offset, offset + units(check), 'excepted'])
            flag = (' · 처음 선택' if ko else ' · Your selection') if index == selected else ''
            # All eligible rows match the selected source spelling. Only
            # selected rows may preview that spelling inside this local dialog.
            target = original if original is not None and index not in excluded else text[i:j]
            snippet = f'{check} {index+1}.  {place}{flag}   ·   ' + _context(text, i, j, target)
            snippets.append(snippet)
            rows.append((offset, offset + units(snippet), index))
            offset = rows[-1][1] + 2
        total = len(ranges) - len(excluded)
        kept = skipped + len(excluded)
        page = f'{first+1}–{min(first+size,len(ranges))} / {len(ranges)}'
        title = (f'{label}  ·  적용 위치 {total}곳' if ko else
                 f'{label}  ·  {total} ' + ('match' if total == 1 else 'matches'))
        if group:
            title = (f'{group[0]} · 적용 위치 {total}곳' if ko else
                     f'{group[0]} · {total} selected ' + ('location' if total == 1 else 'locations'))
        elif action in ('alias', 'mask'):
            included = (pair for index, pair in enumerate(ranges) if index not in excluded)
            left, right = ranges[selected]
            count = doc.outside_batch(left, right, included)
            if count:
                title += (f'  ·  적용 후 같은 글자 {count}곳 남음' if ko else
                          f'  ·  Still visible after applying: {count}')
        hint = ('그대로 둘 줄을 고른 뒤 ‘선택한 줄 빼기·다시 넣기’를 누르세요. [제외]로 바뀐 줄은 그대로 둡니다.' if ko else
                'Select a row, then choose Skip or include selected rows. Rows marked [Skip] stay unchanged.')
        if action == 'keep':
            hint = ('원문을 보일 곳만 고르세요. 선택한 줄은 [원문 표시]와 [현재 상태 유지] 사이에서 바뀝니다.' if ko else
                    'Select rows to switch between [Show original] and [Keep as is].')
            hint += (' 그대로 남긴 원문은 사본을 받는 사람도 볼 수 있습니다.' if ko else
                     ' Anyone who receives the copy will see this text.')
        if action == 'mask' or group:
            hint += (' 답변을 복원해도 가린 글은 돌아오지 않습니다.' if ko else
                     ' Restoring a reply will not bring masked text back.')
        unseen = group and len(visited) * size < len(ranges)
        if unseen:
            hint += (' 적용하기 전에 다음 위치에서 모든 줄을 확인하세요.' if ko else
                     ' Review every page of locations before applying.')
        if action == 'keep' and kept:
            if excluded:
                hint += (f' 선택하지 않은 {len(excluded)}곳은 바뀌지 않습니다.' if ko else
                         f' Unselected locations stay unchanged ({len(excluded)}).')
            if skipped:
                hint += (f' 따로 처리했거나 다른 표시와 겹치는 등 목록에서 빠진 {skipped}곳은 그대로 둡니다.' if ko else
                         f' {skipped} other ' + ('match stays' if skipped == 1 else 'matches stay') +
                         ' as is. These can include separate edits or overlapping text.')
        elif kept:
            hint += (f' 이미 처리했거나 제외한 곳, 다른 표시와 겹치는 곳 등 {kept}곳은 그대로 둡니다.' if ko else
                     f' {kept} edited, excluded or overlapping matches stay unchanged.')
        hint += f'  {page}'
        actions = (['earlier'] if first else []) + (['later'] if first+size < len(ranges) else [])
        if rows:
            actions.append('skip')
        if excluded:
            actions.append('reset')
        secondary = (total and not unseen if group else
                     action != 'keep' and selected not in excluded and total > 1)
        if secondary:
            actions.append('applyOne')
        actions.append('back')
        if total and not unseen:
            actions.append('applyAll')
        verb = {'keep': ('원문 남기기', 'Show original'), 'alias': ('가명으로 바꾸기', 'Use alias'),
                'mask': ('가리기', 'Mask')}[action][not ko]
        caption = f'{total}곳 {verb}' if ko else f'{verb} ({total})'
        if action == 'keep':
            caption = f'{total}곳에 원문 남기기' if ko else f'Show original ({total})'
        single = f'처음 고른 곳만 {verb}' if ko else f'{verb} only here'
        if group:
            single = f'{total}곳 가리기(복원 불가)' if ko else f'Mask permanently ({total})'
        answer = display('batch', title, hint, '\n\n'.join(snippets), *actions, marks=marks, apply_label=caption,
                         captions={'applyOne': single, **({
                             'reset': '모든 위치 선택' if ko else 'Select all locations',
                             'skip': '선택한 줄 원문 표시·취소' if ko else 'Show or hide originals',
                         } if action == 'keep' else {})})
        choice = answer['action']
        if group and choice in ('applyOne', 'applyAll') and choice in actions:
            return ('alias' if choice == 'applyAll' else 'mask'), tuple(ranges[index] for index in sorted(excluded))
        if choice == 'applyOne' and 'applyOne' in actions:
            return False, ()
        if choice == 'applyAll' and 'applyAll' in actions:
            if action == 'keep' and total > 1:
                elsewhere = total - sum(index not in excluded for _, _, index in rows)
                confirm = display('confirmKeep',
                        f'총 {total}곳을 원문으로 표시할까요?' if ko else f'Show original text at {total} locations?',
                        (f'다른 페이지의 {elsewhere}곳도 포함됩니다.' if ko else
                         f'Includes {elsewhere} locations on other pages.') if elsewhere else
                        ('사본을 보내면 상대방도 원문을 볼 수 있습니다.' if ko else
                         'Anyone receiving the copy can read these values.'),
                        (('사본에 그대로 보일 글' if ko else 'Text that will be visible in your copy') +
                         '\n\n' + original) if original is not None else
                        ('선택한 위치에 원문이 그대로 보입니다.' if ko else
                         'The original text will be visible at the selected locations.'),
                        'back', 'applyAll', apply_label=caption)
                if confirm['action'] != 'applyAll':
                    continue
            if len(ranges) == 1:
                return False, ()
            return True, tuple(ranges[index] for index in sorted(excluded))
        if choice == 'reset' and 'reset' in actions:
            excluded.clear()
        elif choice == 'skip':
            a, b = answer['start'], answer['end']
            indices('\n\n'.join(snippets), a, b)
            require(a < b, INVALID)
            selection = {row for left, right, row in rows if a < right and b > left}
            excluded.symmetric_difference_update(selection)
        elif choice in ('earlier', 'later') and choice in actions:
            first += size if choice == 'later' else -size
        else:
            return None


def review(doc, send, frame, *, revising=False, review_visible=False):
    """Only an unexpected loss of this UI can offer recovery, never a user close."""
    from .pseudonym_chat_window import WindowInterrupted
    # Keep only match coordinates for this review. A missed query, selection
    # or an outstanding edit command must never be replayed on recovery.
    search = [getattr(doc, '_name_search', ((), -1)) if revising else ((), -1)]
    try:
        return _review(doc, send, frame, revising, review_visible, search=search)
    except WindowInterrupted:
        ko = doc.language == 'ko'
        choice = frame('recover',
                       '검토 창이 갑자기 닫혔습니다.' if ko else 'The review window closed unexpectedly.',
                       '마지막으로 반영한 수정까지 이어서 볼 수 있습니다.' if ko else
                       'You can resume from the last change applied.',
                       '창을 닫으면 확정하지 않은 편집은 사라집니다.' if ko else
                       'Closing now discards unapproved edits.')
        if revising:
            choice['text'] = ('수정한 내용을 버리면 앞서 만든 사본으로 돌아갑니다.' if ko else
                              'Discarding your edits takes you back to the saved copy.')
        choice['actions'] = [['resume', '검토 이어가기' if ko else 'Resume review'],
                             ['cancel', _discard_label(ko, revising)]]
        if send(choice)['action'] != 'resume':
            return False
        doc.focus = [doc.focus[0]] * 2
        return _review(doc, send, frame, revising, review_visible, search=search, resumed=True)


def _preview_hint(doc, checks):
    ko = doc.language == 'ko'
    if doc.dirty or doc.history or doc.future:
        intro = ('사본에 보이는 글을 확인하세요.' if ko else 'Check the text in the copy.')
    elif doc.edits:
        intro = ('찾은 이름과 민감한 정보를 자동으로 바꾸거나 가렸습니다.' if ko else
                 'Colvia replaced or masked the sensitive text it found.')
    else:
        intro = '자동으로 가린 내용이 없어요.' if ko else 'Colvia didn’t hide anything automatically.'
    sharing = ('사본은 이 기기에만 저장하며 AI에 보내지 않습니다.' if ko else
               'The copy stays on this device. Nothing is sent to AI.')
    return intro + '\n' + checks.summary() + '\n' + checks.caution() + ' ' + sharing


def _discard_label(ko, revising):
    if revising:
        return '수정 버리고 사본으로 돌아가기' if ko else 'Discard edits and return to copy'
    return _LABELS['discard'][not ko]


def _review(doc, send, frame, revising, review_visible=False, *, search, resumed=False):
    ko = doc.language == 'ko'

    def display(mode, title, hint, body, *actions, **fields):
        labels = dict(applyAll=fields.pop('apply_label', None), names=fields.pop('names_label', None))
        if mode == 'names':
            labels['cancel'] = '검토로 돌아가기' if ko else 'Back to review'
        elif mode != 'review':
            labels['cancel'] = '취소' if ko else 'Cancel'
        if mode == 'review' and revising:
            labels['cancel'] = '앞서 만든 사본으로 돌아가기' if ko else 'Back to previous copy'
            labels['approve'] = '이 기기에 새 사본 만들기' if ko else 'Create a new local copy'
        if mode == 'discard':
            labels['back'] = '계속 수정하기' if ko else 'Keep editing'
            labels['discard'] = _discard_label(ko, revising)
        labels.update(fields.pop('captions', {}))
        page = frame(mode, title, hint, body)
        page.update(fields)
        page['actions'] = [[a, labels.get(a) or _LABELS[a][not ko]]
                           for a in (*actions, 'cancel')]
        return send(page)

    notice = ''
    find_original = False
    saved_positions, after = search[0]
    locations = tuple((*row, doc.original[row[1]:row[2]] if row[3] else '') for row in saved_positions)
    recent = None
    open_anchor = None
    reading = None
    locate = revising or resumed
    jump_to_first = review_visible and not resumed
    if resumed:
        notice = ('마지막 수정까지 복구했습니다. 바꿀 글을 다시 선택하세요.' if ko else
                  'Applied changes restored. Select text again to edit it.')
    group_ids = _GroupIds()
    snapshot = doc.edits
    while True:
        if doc.edits is not snapshot:
            # Menu inspection and cancellation preserve the reading position.
            # Offsets are invalid as soon as an edit changes the projection.
            reading = recent = None
            snapshot = doc.edits
        checks = ReviewChecks(doc)
        urgent = {}
        members = []
        marks, groups = navigation(doc, checks, urgent=urgent, members=members)
        visible = _visible_positions(marks, urgent, review_visible=review_visible)
        if jump_to_first:
            jump_to_first = False
            if visible:
                open_anchor, notice = _next_open(doc, visible, urgent, 0, 0, None)
                locate = True
        alias = sum(e.reversible for e in doc.edits)
        hidden = sum(not e.reversible and e.kind != 'disclosed' for e in doc.edits)
        title = (f'가명 사본 미리보기  ·  가명 {alias}곳  ·  가림 {hidden}곳' if ko else
                 f'Preview your copy  ·  Aliases {alias}  ·  Masked {hidden}')
        hint = _preview_hint(doc, checks)
        buttons = ['options', 'alias', 'mask', 'keep', 'inspect', 'search', 'searchOriginal', 'names']
        captions = {}
        if recent:
            buttons.append('nextMatch')
            captions['nextMatch'] = (('남은 위치 보기' if ko else 'Next visible occurrence') if recent[2] else
                                     ('바꾼 위치 보기' if ko else 'Next updated occurrence'))
        if locations:
            buttons.append('nextName')
        if visible:
            buttons.append('nextOpen')
        if checks.counts['uncertain'] or checks.conflicts:
            buttons.append('nextCheck')
        if doc.history:
            buttons.append('undo')
        if doc.future:
            buttons.append('redo')
        if any(m[2] != 'heading' for m in marks):
            buttons.extend(('previous', 'next'))
        # Returning to the reading position must not displace Next name.
        if reading is not None:
            buttons.append('returnSearch')
        answer = display('review', title, hint, doc.text, *buttons, 'approve',
                         marks=marks, groups=groups, groupIds=group_ids.match(members),
                         focus=doc.focus, status=notice, findOriginal=find_original,
                         locate=locate,
                         captions=captions, names_label=('이름 검색 결과' if ko else 'Name results') if locations else None)
        action = answer['action']
        start, end = answer['start'], answer['end']
        notice = ''
        locate = False
        if action == 'returnSearch' and reading is not None:
            doc.focus = [reading, reading]
            locate = True
            reading = None
            notice = ('검색 전 위치로 돌아왔습니다. 바꿀 글을 다시 선택하세요.' if ko else
                      'Back at your previous position. Select text again to edit it.')
            continue
        if action == 'nextMatch' and recent:
            _next_match(doc, recent, start, end)
            continue
        if action in ('names', 'nextName'):
            indices(doc.text, start, end)
            # Never leave a previous edit target selected on cancellation or a miss.
            doc.focus = [start, start]
            if action == 'names':
                locations, after, notice = lookup(doc, display, locations, after)
            else:
                after, notice = next_name(doc, locations, after)
            search[0] = tuple(row[:4] for row in locations), after
            # Merely opening or dismissing a dialog does not move the reader.
            if reading is None and doc.focus[0] != doc.focus[1]:
                reading = start
            continue
        if action in ('cancel', 'approve'):
            indices(doc.text, start, end)
            doc.focus = [start, end]
        if action == 'cancel':
            if not doc.dirty:
                return False
            if revising:
                message = ('앞서 만든 사본은 그대로 남습니다.' if ko else 'Your saved copy stays unchanged.')
            else:
                message = ('사본을 만들지 않고 닫습니다. 원본은 그대로 남습니다.' if ko else
                           'This closes the review without creating a copy. The original stays unchanged.')
            if display('discard', '수정한 내용을 버릴까요?' if ko else 'Discard your edits?',
                       message, '', 'back', 'discard')['action'] == 'discard':
                return False
            continue
        if action == 'approve':
            # Kept only on this in-memory draft, never in the approval record.
            doc._name_search = search[0]
            return True
        if action in ('undo', 'redo'):
            undo = action == 'undo'
            before = doc.edits
            change = doc.undo() if undo else doc.redo()
            if change:
                # A click inside a mark stores an exact caret in document
                # history. Show the entire mark, not a search-return anchor.
                if doc.focus[0] == doc.focus[1]:
                    doc.focus = doc._focus(*doc.selection(*doc.focus))
                notice = _history_notice(change, undo, ko)
                locate = True
                reading = recent = open_anchor = None
                snapshot = doc.edits
                if not undo and change[0] in ('alias', 'mask'):
                    added = set(doc.edits).difference(before)
                    updated = tuple(sorted((e.start, e.end) for e in added))
                    if updated:
                        recent = updated[0], updated, 0
            continue
        if action in ('next', 'previous', 'nextOpen', 'nextCheck'):
            kinds = {'nextOpen': ('pending','excepted'), 'nextCheck': ('uncertain','conflict')}.get(action)
            positions = [(a, b) for a, b, kind in marks if kind != 'heading' and (not kinds or kind in kinds)]
            if action == 'nextOpen':
                positions = visible
            if positions and action == 'nextOpen':
                open_anchor, notice = _next_open(doc, positions, urgent, start, end, open_anchor)
            elif positions:
                if action != 'previous':
                    anchor = start - int(start == end)
                    doc.focus = list(next((item for item in positions if item[0] > anchor), positions[0]))
                else:
                    doc.focus = list(next((item for item in reversed(positions) if item[0] < start), positions[-1]))
            continue
        selected = None
        try:
            indices(doc.text, start, end)
            doc.focus = [start, end]
            if action in ('search', 'searchOriginal'):
                find_original = action == 'searchOriginal'
                if reading is None:
                    reading = start
                doc.focus = [start, start]
                found = _find_details(doc, answer['text'], start, end, find_original)
                notice = _search_notice(ko, find_original, *found)
                continue
            if start == end:
                notice = ('본문에서 바꿀 글을 선택하거나 표시를 클릭하세요.' if ko else
                          'Select text in the copy or click a mark first.')
                continue
            start, end = trim_selection(doc.text, start, end)
            doc.focus = [start, end]
            selected = doc.selection(start, end)
            if (start, end) in visible:
                open_anchor = urgent.get((start, end), 3), *selected
            from_menu = action == 'options'
            if from_menu:
                action, quick = _choices(doc, display, start, end, checks)
                if action == 'cancel':
                    continue
                if action == 'locked':
                    notice = ('이 값은 보호 대상입니다. 사본에 원문을 남기거나 답변에서 복원할 수 없습니다.' if ko else
                              'This value is protected. It cannot be shown in the copy or restored in replies.')
                    continue
                if action == 'numericGroup':
                    plan = _batch(doc, display, 'alias', start, end, checks, group=quick)
                    if plan is None:
                        continue
                    operation, excluded = plan
                    changed = doc.change_group(operation, quick[1], excluded=excluded)
                    if operation == 'alias':
                        notice = (f'{len(changed)}곳을 가명으로 바꿨습니다.' if ko else
                                  f'Applied aliases in {len(changed)} locations.')
                    else:
                        notice = f'{len(changed)}곳을 가렸습니다.' if ko else f'Masked {len(changed)} locations.'
                    reading = recent = open_anchor = None
                    snapshot = doc.edits
                    locate = True
                    continue
                if action in ('quickAlias', 'aliasOne'):
                    if action == 'quickAlias':
                        doc.apply_quick_alias(start, end, quick)
                        changed = quick
                    else:
                        changed = doc.change('alias', start, end, False)
                    count, notice = _replacement_notice(doc, 'alias', selected, changed)
                    reading = None
                    snapshot = doc.edits
                    recent = selected, changed, count
                    continue
            if action == 'inspect':
                item = doc.name_at(start, end)
                contact = doc.contact_at(start, end) if item is None else None
                if contact is not None:
                    display('original', '가린 연락처 확인' if ko else 'View masked contact',
                            '이 창에서만 연락처를 보여 드립니다. 사본에서는 계속 가려져 있습니다.' if ko else
                            'Only this window shows the contact. It stays masked in your copy.',
                            contact, 'back')
                elif item is None:
                    notice = ('가명 또는 확인할 수 있는 연락처 가림 표시를 선택하세요.' if ko else
                              'Select an alias or an eligible masked contact.')
                else:
                    label, name = item
                    others = _compare_names(doc, checks, selected)
                    if others:
                        display('original', '같은 이름인지 확인(선택)' if ko else 'Check possible name matches',
                                '이 창에서만 원래 이름을 보여 드립니다. 가명은 합쳐지지 않습니다.' if ko else
                                'Only this window shows the original names. The aliases stay separate.',
                                '\n'.join(f'{alias}  →  {value}' for alias, value in [item, *others]), 'back')
                    else:
                        display('original', (f'{label} · 원래 이름' if ko else f'{label} · Original name'),
                                '이 창에서만 원래 이름을 보여 드립니다. 사본은 바뀌지 않습니다.' if ko else
                                'Only this window shows the name. Your copy stays unchanged.',
                                name, 'back')
                continue
            require(action in ('alias', 'mask', 'keep'), INVALID)
            hit = doc.detections.get(selected)
            protected = doc.is_protected_range(*selected)
            if hit and hit.rule == 'policy' and (action != 'mask' or answer['all']):
                if action != 'keep' or hit.locked or answer['all']:
                    notice = ('설명 문구는 한 곳씩만 원문으로 남길 수 있습니다.' if ko else
                              'You can keep this description at one occurrence at a time.')
                    continue
                choice = display('policy', '이 문구를 원문으로 남길까요?' if ko else 'Keep this phrase visible?',
                                 '설명 문구인지 확인하세요. 실제 비밀번호나 키라면 돌아가세요.' if ko else
                                 'Check that this is a description. Go back if it is a password or key.',
                                 doc.original[slice(*selected)], 'back', 'keepPolicy')
                if choice['action'] == 'keepPolicy':
                    doc.change('keep', start, end, False)
            elif action == 'keep' and not answer['all'] and doc.can_disclose_range(*selected):
                response = display('reveal', '이곳만 원문을 남길까요?' if ko else 'Keep this occurrence visible?',
                        '사본을 받는 사람도 이 값을 볼 수 있습니다. 추가 질문에서는 다시 가립니다.' if ko else
                        'Anyone who receives the copy can see this value. Colvia masks it in follow-up questions.',
                        doc.original[slice(*selected)], 'back', 'revealOnce')
                if response['action'] == 'revealOnce':
                    doc.change('disclose', start, end, False)
            else:
                if protected and action != 'mask':
                    raise RecordError('copy-permanent-mask')
                if protected or hit and (hit.rule == 'policy' or not hit.bulk_allowed):
                    disclosed = any(e.kind == 'disclosed' and (e.start, e.end) == selected for e in doc.edits)
                    if action == 'mask' and (from_menu or disclosed):
                        # A search may select only part of a visible value.
                        # Show the exact range to be masked, from the copy only.
                        target = doc._focus(*selected)
                        if disclosed:
                            question = '이 값 전체를 가릴까요?' if ko else 'Mask this whole value?'
                            label = '이 값 전체 가리기' if ko else 'Mask whole value'
                        else:
                            question = '여기만 가릴까요?' if ko else 'Mask this occurrence?'
                            label = '여기만 가리기' if ko else 'Mask here'
                        choice = display('batch', question,
                                         '답변을 복원해도 가린 글은 돌아오지 않습니다.' if ko else
                                         'Restoring a reply will not bring this text back.',
                                         doc.text[slice(*indices(doc.text, *target))], 'back', 'applyAll',
                                         apply_label=label)
                        if choice['action'] != 'applyAll':
                            continue
                    every, excluded = False, ()
                else:
                    plan = _batch(doc, display, action, start, end, checks,
                                  confirm=from_menu and action in ('mask', 'keep'))
                    if plan is None:
                        continue
                    every, excluded = plan
                changed = doc.change(action, start, end, every, excluded=excluded)
                if action == 'keep':
                    notice = (f'{len(changed)}곳에 원문을 남겼습니다. 되돌리려면 실행 취소를 누르세요.' if ko else
                              f"Original text shown in {len(changed)} {'place' if len(changed) == 1 else 'places'}. Choose Undo to reverse this.")
                if action in ('alias', 'mask'):
                    count, notice = _replacement_notice(doc, action, selected, changed)
                    reading = None
                    snapshot = doc.edits
                    recent = selected, changed, count
        except RecordError as err:
            if action in ('search', 'searchOriginal'):
                doc.focus = [0, 0]
            if err.code == 'copy-permanent-mask':
                hidden = selected is not None and any(
                    (e.start, e.end) == selected and e.kind == 'mask' for e in doc.edits)
                if hidden:
                    notice = ('이 값은 가려져 있습니다. 보호 대상이라 가명으로 바꾸거나 복원할 수 없습니다.' if ko else
                              'This value is masked. Its protection blocks aliasing and restoration.')
                else:
                    notice = ('이 값은 사본에 보입니다. 보호 대상은 가명으로 바꿀 수 없습니다. 가리기를 선택하세요.' if ko else
                              'This value is visible in the copy. Its protection blocks aliasing. Select Mask to hide it.')
            elif err.code == CROSS_LINE:
                notice = ('한 줄에서 바꿀 글을 선택하세요. 여러 줄은 한 줄씩 바꾸세요.' if ko else
                          'Select text on one line. Edit multiple lines one at a time.')
            elif err.code in (INVALID, TOO_LARGE):
                notice = ('한 표현 또는 표시 하나를 선택하세요. 긴 범위는 나누어 적용하세요.' if ko else
                          'Select one expression or marker. Split a large selection into smaller parts.')
            else:
                raise
