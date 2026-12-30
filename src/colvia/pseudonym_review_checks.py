"""Session-only review clues. No new approvals, edits or persisted values."""

from bisect import bisect_right
from collections import Counter, defaultdict
from heapq import merge
from itertools import islice
import re

from ._copydesk.engine.copy_names import PARTICLES, TITLE_END, WIDTH, compound_edge, takes_title
from .pseudonym_document import MAX_MARKS, _WORD, _END
from .pseudonym_limits import NAME_CHARACTERS
from .pseudonym_residuals import numbered_fields, residuals
from .pseudonym_review_indirect import has_distribution_restriction, indirect_clues


_START = re.compile(r'(?<!' + _WORD + r')(?=\S)')
_STOP = re.compile(_END)


def _matches(text, values):
    # Index by prefix and length, not one document scan per unique name.
    # Positions and spelling must agree with the original, even after Undo.
    sizes = defaultdict(set)
    for v in values:
        if 0 < len(v) <= NAME_CHARACTERS and '\n' not in v:
            sizes[v[:4]].add(len(v))
    if not sizes:
        return
    ordered = {p: sorted(ls, reverse=True) for p, ls in sizes.items()}
    short = sorted({len(p) for p in sizes}, reverse=True)
    for hit in _START.finditer(text):
        i = hit.start()
        for n in short:
            if len(text)-i < n:
                continue
            for length in ordered.get(text[i:i+n], ()):
                j = i+length
                if (j <= len(text) and text[i:j] in values
                        and (_STOP.match(text, j) or (takes_title(text[i:j]) and TITLE_END.match(text, j)))
                        and not compound_edge(text, i, j)):
                    yield i, j
                    break


# Compare spellings in this session only. Keep exact labels and restored
# strings distinct, including legal suffixes that may identify different firms.
_K_LEGAL = r'(?:주식회사|\(주\)|㈜)'
_LEGAL_PREFIX = rf'{_K_LEGAL}[ \t]*'
_LEGAL_SUFFIX = (
    rf'(?:[ \t]*{_K_LEGAL}|(?:,?[ \t]+)'
    r'(?i:Co\.?,?[ \t]+Ltd|Inc(?:orporated)?|Ltd|Limited|Corp(?:oration)?|LLC|PLC)\.?)')
_LEGAL_FORM = re.compile(rf'^{_LEGAL_PREFIX}|{_LEGAL_SUFFIX}$')
_LEGAL_PRESENT = re.compile(rf'{_LEGAL_PREFIX}|{_LEGAL_SUFFIX}')


def _legal_counterparts(doc):
    """Compare exact organization cores. This is only a visible-location hint."""
    from .pseudonym_name_clues import _english_name_view, _plausible, _EMAIL
    original = doc.original.translate(WIDTH)
    if not doc.edits or not _LEGAL_PRESENT.search(original):
        return
    forms = defaultdict(set)
    for edit in doc.edits:
        if edit.kind == 'disclosed':
            continue
        value = original[edit.start:edit.end]
        core = _LEGAL_FORM.sub('', value)
        if _plausible(core):
            forms[core].add(core != value)
    stems = sorted((base for base, types in forms.items() if len(types) == 1), key=len, reverse=True)
    if not stems:
        return
    terms = '|'.join(map(re.escape, stems))
    pattern = re.compile(
        rf'(?<![\w@/#.])(?P<prefix>{_LEGAL_PREFIX})?(?P<core>{terms})(?P<suffix>{_LEGAL_SUFFIX})?{_END}')
    view = _english_name_view(original, doc.kind)
    view = _EMAIL.sub(lambda hit: ' ' * len(hit[0]), view)
    for hit in pattern.finditer(view):
        i, j = hit.span()
        suffix = (hit['suffix'] or '').lstrip(', \t')
        if suffix and suffix[0].islower():
            continue
        formal = bool(hit['prefix'] or suffix)
        if not compound_edge(view, i, j) and formal not in forms[hit['core']]:
            yield i, j, 'possible-name'


def _parallel_names(doc):
    """Suggest a comparison only for adjacent organization names in parentheses."""
    names = defaultdict(set)
    for left, right in zip(doc.edits, doc.edits[1:]):
        if not (left.reversible and right.reversible):
            continue
        if right.start - left.end > 4 or doc.original[left.end:right.start].strip() not in ('(', '（'):
            continue
        if doc.original[right.end:right.end+1] not in (')', '）'):
            continue
        if any(getattr(doc.detections.get((e.start, e.end)), 'kind', None) != 'organization'
               for e in (left, right)):
            continue
        first, second = (doc.original[e.start:e.end] for e in (left, right))
        if (re.search('[가-힣]', first) and second.isascii() and _LEGAL_FORM.search(second)):
            names[second].add(_LEGAL_FORM.sub('', first))
    return {name: next(iter(bases)) for name, bases in names.items() if len(bases) == 1}


def _conflicts(doc, parallel):
    # Different spellings may be distinct companies. Never merge them here.
    names = set(doc.mapping.values())
    possible = set()
    spellings = {}
    for name in names:
        base = parallel.get(name) or _LEGAL_FORM.sub('', name)
        if len(base) >= 2 and any(ch.isalpha() for ch in base):
            prior = spellings.setdefault(base, name)
            if prior != name:
                possible.update((prior, name))
        for part in PARTICLES:
            if name.endswith(part) and name[:-len(part)] in names:
                possible.update((name, name[:-len(part)]))
    return {(e.start, e.end) for e in doc.edits
            if e.reversible and doc.original[e.start:e.end] in possible}


_BUILDING = re.compile(
    r'[ \t]{0,3}[,，(（][ \t]{0,3}('
    r'[\w&.-]{2,34}(?:타워|빌딩|센터|사옥|연구소)|'
    r'(?:[A-Z][A-Za-z0-9&.-]{1,26}[ \t]){1,4}(?:Tower|Building|Center|Centre))'
    r'(?=$|[\s,.)）])')


def _address_tails(doc):
    # A building name can still identify the owner of a masked address.
    for (i, j), detection in doc.detections.items():
        if detection.kind == 'address' and (m := _BUILDING.match(doc.original, j)):
            yield *m.span(1), 'building'


def _blank(text, pairs):
    cursor = 0
    for i, j in sorted(pairs):
        yield text[cursor:i]
        yield ' ' * (j-i)
        cursor = j
    yield text[cursor:]


def _remaining_clues(initial, original, visible, anchors):
    """Keep unhandled technical clues and readable parts of split paths."""
    existing = iter(anchors)
    other = next(existing, None)
    for left, right, kind in initial:
        source = original[left:right]
        if kind not in ('identifier', 'sensitive'):
            continue
        if source == visible[left:right]:
            while other and other[1] <= left:
                other = next(existing, None)
            if not other or other[0] >= right:
                yield left, right, kind
            continue
        # Only consider a previously detected path or compound resource
        # identifier. Width folding preserves positions. A time or ratio
        # containing a colon is not enough to make a new review clue.
        shape = source if source.isascii() else source.translate(WIDTH)
        if '/' not in shape and '\\' not in shape and shape.count(':') < 4:
            continue
        # Decisions appear as spaces. A fresh clue may cover just the
        # middle of the remainder. Subtract only its span, never the row.
        for part in re.finditer(r'\S+', visible[left:right]):
            a, b = left + part.start(), left + part.end()
            while other and other[0] < b:
                if a < other[0] and any(c.isalnum() for c in original[a:other[0]]):
                    yield a, other[0], kind
                a = max(a, other[1])
                if a >= b:
                    break
                other = next(existing, None)
            if a < b and any(c.isalnum() for c in original[a:b]):
                yield a, b, kind


_INDIRECT_LABELS = {
    'amount': ('문맥상 확인할 금액', 'Amount to check in context'),
    'ratio': ('문맥상 확인할 비율', 'Percentage to check in context'),
    'scale': ('회사 규모·재무 정보', 'Company size or financial information'),
    'history': ('과거 사업·실적', 'Past projects or references'),
    'role': ('내부 직책·권한', 'Internal role or permissions'),
    'database': ('내부 데이터베이스 이름', 'Internal database name'),
}


def indirect_clue_label(kind, language):
    return _INDIRECT_LABELS[kind][language != 'ko']


def indirect_clues_guidance(language):
    if language == 'ko':
        return ('금액, 회사의 규모·매출·자본금, 과거 사업 실적, 내부 직책이나 데이터베이스 이름을 '
                '조합하면 사람이나 조직을 알아볼 수 있습니다. 문맥을 보고 공유에 필요 없는 단서는 가려 주세요.')
    return ('Amounts, company size or finances, past projects, internal roles and database names '
            'can identify people or organizations in combination. Check the context and hide details '
            'that don’t need to be shared.')


def external_distribution_warning(language):
    if language == 'ko':
        return '기밀 문서와 외부 공유가 제한된 문서의 사본은 외부에 배포하거나 외부 AI에 입력하지 마세요.'
    return ('Do not distribute copies of confidential or restricted documents externally '
            'or paste them into external AI tools.')


def _inside(spans, starts, first, last):
    index = bisect_right(starts, first) - 1
    return index >= 0 and last <= spans[index][1]


class ReviewChecks:
    """Classify each location once, using the visible state before exceptions."""

    def __init__(self, doc):
        self.ko = doc.language == 'ko'
        self.omitted = doc.notice
        pages = doc.omitted_pages
        self.page_notice = ''
        slide_omissions = getattr(doc, 'slide_omissions', ())
        if 'notes' in slide_omissions:
            self.page_notice = ('발표자 노트는 사본에 포함되지 않습니다' if self.ko else
                                'Speaker notes are not included in the copy')
            if len(slide_omissions) > 1:
                self.page_notice += (' · 다른 제외 항목도 원본에서 확인하세요' if self.ko else
                                     ' · Check the original for other omissions')
        elif 'unread_notes' in slide_omissions:
            self.page_notice = ('발표자 노트를 읽지 못했습니다' if self.ko else 'Could not read speaker notes')
        if pages:
            numbers = ', '.join(map(str, pages[:8]))
            if len(pages) > 8:
                numbers += f' 외 {len(pages)-8}쪽' if self.ko else f' and {len(pages)-8} more'
            self.page_notice = (f'일부 내용이 빠졌습니다. 원본에서 확인할 쪽 · {numbers}' if self.ko else
                                f'Some content was omitted. Check original pages · {numbers}')
        edits = {(e.start, e.end): e.kind for e in doc.edits}
        known = edits.keys() | doc.kept | doc.exceptions
        self.excluded = doc.exceptions - edits.keys() - doc.kept
        self.parallel = _parallel_names(doc)
        self.conflicts = _conflicts(doc, self.parallel)
        self.counts = Counter(edits.values())
        self.counts['kept'] = len(doc.kept) + self.counts['disclosed']
        self.counts['excepted'] = len(self.excluded)
        self.counts['conflict'] = len(self.conflicts)
        self.more = False
        self.pending = {}
        visible = ''.join(_blank(doc.original, known))
        # Retain original clue boundaries in excerpts even if an edit splits
        # a path or the reader excludes only a word inside it. Cache offsets,
        # never the contents of the review or another copy of the source.
        initial = known == doc.detections.keys()
        if doc._initial_clues is None:
            source = visible if initial else ''.join(_blank(doc.original, doc.detections))
            doc._initial_clues = tuple(islice(residuals(source), MAX_MARKS + 1))
        clues = doc._initial_clues if initial else residuals(visible)
        self.private_spans = {(i, j) for i, j, _ in doc._initial_clues}
        self.hide_excerpts = len(doc._initial_clues) > MAX_MARKS
        # Store source offsets and a notice flag once per document. An edit
        # can remove a review location, but cannot lift a distribution limit.
        review = getattr(doc, '_indirect_review', None)
        if review is None:
            review = (tuple(islice(indirect_clues(doc.original), MAX_MARKS + 1)),
                      has_distribution_restriction(doc.original))
            doc._indirect_review = review
        indirect, self.restricted = review
        self.indirect_more = len(indirect) > MAX_MARKS
        self.hide_excerpts |= self.indirect_more
        self.private_spans.update((i, j) for i, j, _ in indirect)
        self.indirect = tuple(
            (i, j, kind) for i, j, kind in indirect[:MAX_MARKS]
            if doc.original[i:j] == visible[i:j]
        )
        indirect_starts = tuple(i for i, _, _ in self.indirect)
        anchors = []
        for number, (i, j, kind) in enumerate(clues):
            if number >= MAX_MARKS:
                self.more = True
                break
            self.private_spans.add((i, j))
            if doc.original[i:j] == visible[i:j]:
                anchors.append((i, j))
                self.pending[i,j] = kind

        if not initial and not self.more:
            for i, j, kind in _remaining_clues(doc._initial_clues, doc.original, visible, anchors):
                if len(self.pending) >= MAX_MARKS:
                    self.more = True
                    break
                self.pending[i,j] = kind
            anchors = sorted(self.pending)

        # Only disjoint repetitions may add a location. A repeated component
        # must not shorten a longer resource path.
        known_values = {doc.original[a:b] for a,b in known}
        numbered = {(a, b): kind for a, b, kind in numbered_fields(doc.original)
                    if self.pending.get((a, b)) == 'identifier'}
        # Retain the reason for a match. A value in a key field can also
        # occur as unlabelled prose or inside a longer technical expression.
        key_spans = getattr(doc, '_review_key_spans', None)
        if key_spans is None:
            from .pseudonym_prose import key_assignments
            key_spans = {(v.start, v.end) for _, v in key_assignments(doc.original)}
            doc._review_key_spans = key_spans
        secret_values = {doc.original[a:b] for (a,b), hit in doc.detections.items()
                         if (a,b) in edits and (hit.kind == 'secret' or (a,b) in key_spans)}
        legal = tuple((a, b, kind) for a, b, kind in _legal_counterparts(doc)
                      if doc.original[a:b] == visible[a:b])
        legal_starts = tuple(a for a, _, _ in legal)
        position = previous = 0
        for number, (i,j) in enumerate(_matches(visible, known_values)):
            if number >= MAX_MARKS:
                self.more = True
                break
            if doc.original[i:j] != visible[i:j]:
                continue
            self.private_spans.add((i,j))
            while position < len(anchors) and anchors[position][1] <= i:
                position += 1
            secret = visible[i:j] in secret_values
            if not secret and _inside(legal, legal_starts, i, j):
                # Keep the full visible legal spelling instead of its shorter core.
                continue
            if position < len(anchors) and anchors[position][0] < j:
                anchor = anchors[position]
                if secret:
                    self.pending[anchor] = 'sensitive'
                elif (anchor == (i,j) and self.pending[anchor] != 'sensitive'
                      and anchor not in numbered):
                    self.pending[anchor] = 'repeat'
                continue
            if i < previous:
                continue
            if len(self.pending) >= MAX_MARKS:
                self.more = True
                break
            self.pending[i,j] = 'sensitive' if secret else 'repeat'
            previous = j
        # Count a recognized indirect clue once. Keep specific credential,
        # name and earlier-edit hints in their original groups.
        self.pending = {
            (i, j): kind for (i, j), kind in self.pending.items()
            if kind != 'identifier' or not _inside(self.indirect, indirect_starts, i, j)
        }
        # A typed name can become a direct check after Undo. Keep one
        # navigable location and one count for an exact duplicate.
        self.indirect = tuple(row for row in self.indirect if row[:2] not in self.pending)
        # Repeat describes why the occurrence is still visible. If this
        # exact span was also a name clue, keep its priority after editing
        # a different occurrence. Never upgrade a partial or a secret.
        self.repeated_names = {}
        self._add_context(doc, visible, legal)
        self.name_count = sum(kind in ('context', 'possible-name') for kind in self.pending.values())
        self.name_count += len(self.repeated_names)
        self._protect_excerpts(doc, visible, known_values)
        self.hide_excerpts |= self.more
        self.counts.update(self.pending.values())
        self.number_labels = {pair: kind for pair, kind in numbered.items()
                              if self.pending.get(pair) == 'identifier'}
        self.counts.update(self.number_labels.values())

    def _protect_excerpts(self, doc, visible, known_values):
        """Use past edits only to keep private text out of list excerpts.

        Marks and counts come from the current document, including any
        remaining active edits. Undo must restore the original checklist.
        """
        values = {doc.original[a:b] for a, b in doc.reviewed} - known_values
        for number, (i, j) in enumerate(_matches(visible, values)):
            if number >= MAX_MARKS:
                self.hide_excerpts = True
                break
            if doc.original[i:j] == visible[i:j]:
                self.private_spans.add((i, j))

    def _add_context(self, doc, visible, legal):
        # New suggestions must never displace a stronger check, join two
        # separate edits or repeat a partly hidden value in the sidebar.
        from .pseudonym_name_clues import base_name_clues, name_clues
        # Keep positions only. A new render invalidates any shortened
        # names inferred from the current set of aliases.
        if not hasattr(doc, '_base_names'):
            doc._base_names = base_name_clues(doc.original, kind=doc.kind)
        if doc._name_locations is None:
            doc._name_locations = tuple(merge(name_clues(doc, static=doc._base_names),
                                              sorted(_address_tails(doc)), legal))
        occupied = iter(sorted(self.pending))
        current = next(occupied, None)
        previous = 0
        for i, j, kind in doc._name_locations:
            if len(self.pending) >= MAX_MARKS:
                self.more = True
                return
            if len(self.private_spans) >= 4 * MAX_MARKS:
                self.hide_excerpts = self.more = True
                return
            self.private_spans.add((i, j))
            if i < previous or doc.original[i:j] != visible[i:j]:
                continue
            while current and current[1] <= i:
                current = next(occupied, None)
            if current and current[0] < j:
                if current == (i, j) and self.pending[current] == 'identifier':
                    self.pending[current] = kind
                elif current == (i, j) and self.pending[current] == 'repeat' and kind == 'possible-name':
                    self.repeated_names[current] = kind
                continue
            self.pending[i,j] = kind
            previous = j

    @property
    def has_visible_originals(self):
        return bool(self.pending or self.indirect or self.excluded or self.counts['kept'])

    def summary(self, *, sharing=False):
        # Count what is still visible, never infer which items the reader has seen.
        urgent = self.name_count + self.counts['sensitive']
        technical = self.counts['identifier']
        other = len(self.pending) - urgent - technical
        parts = []
        def add(count, ko, en):
            if count:
                parts.append(f'{ko} {count}곳' if self.ko else f'{en} {count}')
        add(urgent, '이름·비밀값 확인', 'Names and possible secrets')
        lines = []
        if urgent:
            lines.append(('먼저 확인  ·  ' if self.ko else 'Check first  ·  ') + parts.pop())
        add(technical - len(self.number_labels), '기술 표기·번호·주소 일부', 'Technical terms, numbers and address details')
        add(self.counts['postal'], '우편번호', 'Postal codes')
        add(self.counts['certificate'], '자격증 번호', 'Certificate numbers')
        add(other, '그 밖에 확인할 곳', 'Other items to check')
        if self.more:
            parts.append('일부 위치만 표시' if self.ko else 'Partial list')
        if self.indirect:
            add(len(self.indirect), '가리지 않은 금액·사업·시스템 정보', 'Visible amounts, business and system details')
            if self.indirect_more:
                parts[-1] += '+'
        add(self.counts['excepted'], '일괄 처리에서 뺀 원문', 'Skipped in batch, still visible')
        add(self.counts['kept'], '원문으로 남긴 곳', 'Kept')
        if parts:
            lines.append(('사본에 보이는 정보  ·  ' if self.ko else 'Still visible in the copy  ·  ') +
                         '  ·  '.join(parts))
            parts.clear()
        if sharing:
            return '\n'.join(lines)
        add(self.counts['uncertain'], '자동으로 바꾼 것이 맞는지 확인할 곳', 'Check automatic changes')
        add(self.counts['conflict'], '같은 이름인지 확인', 'Compare names')
        if parts:
            lines.append(('필요할 때  ·  ' if self.ko else 'Optional  ·  ') + '  ·  '.join(parts))
        if lines:
            return '\n'.join(lines)
        return '새로 표시할 확인 위치가 없습니다.' if self.ko else 'No additional locations flagged.'

    def _restriction(self):
        return ('외부 공유 제한 문구가 있습니다. 외부 AI에 보내기 전에 공유 허용 여부를 확인하세요.' if self.ko else
                'This document restricts external sharing. Check that you may send it to external AI.')

    def _unlisted_guidance(self):
        return ('목록에 없는 이름, 주소, 건물명, 시스템 이름, 키가 남을 수 있습니다.' if self.ko else
                'Names, addresses, building names, system names and keys may remain even if they are not listed.')

    def sharing_summary(self):
        notes = []
        if self.restricted:
            notes.append(self._restriction())
        if self.omitted or self.indirect_more and not self.indirect:
            notes.append(self.page_notice or ('일부 내용을 확인하지 못했습니다.' if self.ko else 'Some content could not be checked.'))
        summary = self.summary(sharing=True)
        if summary:
            notes.append(summary)
        notes.append(self._unlisted_guidance())
        return '\n'.join(notes)

    def caution(self):
        names = self.name_count
        if self.ko:
            line = self._unlisted_guidance() + ' ‘이름·주소 찾기’로 아는 표현을 확인하세요.'
            if self.counts['sensitive']:
                line = f'인증 정보일 수 있는 {self.counts["sensitive"]}곳부터 확인하세요. ' + line
            elif names:
                line = f'기관·이름 후보 {names}곳부터 확인하세요. ' + line
            if self.more or self.indirect_more:
                line += ' 일부 위치만 표시합니다.'
            if self.omitted:
                line = self.page_notice + '. ' + line if self.page_notice else line + ' 읽지 못한 요소가 있습니다.'
        else:
            line = self._unlisted_guidance() + ' Use Find names or text to check familiar phrases.'
            if self.counts['sensitive']:
                line = f'Check possible secrets ({self.counts["sensitive"]}) first. ' + line
            elif names:
                line = f'Review possible names ({names}) first. ' + line
            if self.more or self.indirect_more:
                line += ' Only some locations are shown.'
            if self.omitted:
                line = self.page_notice + '. ' + line if self.page_notice else line + ' Some elements could not be read.'
        if self.restricted:
            return self._restriction() + '\n' + line
        return line
