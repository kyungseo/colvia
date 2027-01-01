"""A local text projection. All edits address the immutable extracted source."""
from bisect import bisect_left
from dataclasses import dataclass, replace
from heapq import merge
import re
from secrets import token_hex

from ._copydesk.engine.copy_names import EXTRA_PARTICLES, PARTICLES, SUFFIX, TITLE_END, WIDTH, compound_edge, takes_title, key, validate_text
from ._copydesk.engine.copy_names import WORD as _WORD
from .codec import RecordError, require
from .platforms.pptx_pseudonym_driver import PptxDriver
from .pseudonym_detection import contains_private, detect, label_for, private_pattern
from .pseudonym_limits import COPY_LIMIT, NAME_CHARACTERS, NAMES_COUNT
from .pseudonym_residuals import numbered_fields, residuals
from .pseudonym_review_indirect import indirect_clues
from .pseudonym_rules import kind_name

INVALID = 'copy-selection-unavailable'
CROSS_LINE = 'copy-selection-crosses-line'
TOO_LARGE = 'copy-document-too-large'
MAX_MARKS = 16384
_HEADING = re.compile(r'(?m)^(?:#{1,6}\s+|\d{1,3}[.)][ \t]+|\[)[^\n]{1,160}$')
_NUMBERED_LINE = re.compile(r'(?m)^[ \t]*(\d{1,3})[.)][ \t]+[^\n]+')

# A bulk edit applies to the same original spelling only. Use the detector's
# particles in both common Hangul forms without folding the entire document
# on every selection (different spellings must restore to their own bytes).
_EXTRA = '|'.join((*EXTRA_PARTICLES, *map(key, EXTRA_PARTICLES)))
_END = (r'(?=(?:' + '|'.join((*PARTICLES, SUFFIX)) +
        r'|(?<=[^\W\d_]|[\u0300-\u036f])(?:' + _EXTRA + r'))?(?!' + _WORD + r'))')

_FINANCIAL = ('amount', 'ratio')
_REVIEW_ALIASES = ('number-alias', 'certificate-alias')
_REVIEW_NUMBER = re.compile(r'(?=[+\d() .-]*\d)[+\d() .-]+')
_NUMERIC = r'[+−-]?(?:[0-9]{1,3}(?:[, \u00a0\u202f][0-9]{3})+|[0-9]+)(?:\.[0-9]+)?'
_NUMBER_BODY = re.compile(_NUMERIC)
_AMOUNT_BODY = re.compile(rf'{_NUMERIC}(?:[ \t]*[조억만천백십]{{1,3}}[ \t]*{_NUMERIC})*')


# Dashes, apostrophes and spaces may join letters within a name. Other
# expressions can still be edited via the normal location review.
_NAME_LETTER = r'[^\W\d_][\u0300-\u036f]*'
_QUICK_NAME = re.compile(rf"{_NAME_LETTER}(?:[ '\-‐‑’]?{_NAME_LETTER})*")
_JOINED = re.compile(r'(?<=\w[.@+‐‑-])|(?=[.@+‐‑-]\w)')


def _whole_matches(text, value):
    # A lookahead keeps intersecting spellings visible to the caller.
    end = _END
    if takes_title(value):
        end = '(?:' + end + '|(?=' + TITLE_END.pattern + '))'
    pattern = re.compile(r'(?<!' + _WORD + ')(?=' + re.escape(value) + end + ')')
    for match in pattern.finditer(text):
        i = match.start()
        j = i + len(value)
        if not compound_edge(text, i, j):
            yield i, j


def _number_kinds(text, *, field_only=False):
    """Index whole amounts and ratios, plus an exact single numeric body."""
    kinds, complete = {}, []
    for left, right, kind in indirect_clues(text, field_finance_only=field_only, aliases=not field_only):
        if kind not in _FINANCIAL:
            continue
        kinds[left, right] = kind
        complete.append((left, right))
        value = text[left:right].translate(WIDTH)
        # Internal scale markers connect coefficients; a trailing currency
        # or scale marker stays outside the numeric selection.
        body = _AMOUNT_BODY if kind == 'amount' else _NUMBER_BODY
        number = body.search(value)
        if number and not _NUMBER_BODY.search(value, number.end()):
            kinds[left + number.start(), left + number.end()] = kind
    return kinds, complete


def units(text):
    return len(text.encode('utf-16-le')) // 2


def indices(text, start, end):
    """Both native selection APIs count UTF-16 units. Reject a split surrogate."""
    try:
        raw = text.encode('utf-16-le')
        require(type(start) is type(end) is int and 0 <= start <= end <= len(raw) // 2, INVALID)
        left = len(raw[:2*start].decode('utf-16-le'))
        return left, left + len(raw[2*start:2*end].decode('utf-16-le'))
    except UnicodeError:
        raise RecordError(INVALID) from None


def _selection_bounds(text, start, end):
    left, right = indices(text, start, end)
    if left == right:
        return left, right
    value = text[left:right]
    trimmed = value.strip()
    require(bool(trimmed), INVALID)
    require(len(trimmed.splitlines()) == 1, CROSS_LINE)
    left += len(value) - len(value.lstrip())
    return left, left + len(trimmed)


def trim_selection(text, start, end):
    left, right = _selection_bounds(text, start, end)
    start = units(text[:left])
    return start, start + units(text[left:right])


def lines(text):
    validate_text(text)
    return text.replace('\r\n', '\n').replace('\r', '\n')


def _list_starts(text):
    """Recognize runs across blank lines, including items too long to be headings."""
    starts = set()
    previous = None
    for item in _NUMBERED_LINE.finditer(text):
        if (previous and int(item[1]) == int(previous[1]) + 1
                and not text[previous.end():item.start()].strip()):
            starts.update((previous.start(), item.start()))
        previous = item
    return starts


def marks_for(text, positions):
    """Encode disjoint highlights and headings in one pass over the text."""
    items = _list_starts(text)
    marks = [(m.start(), m.end(), 'heading') for m in _HEADING.finditer(text) if m.start() not in items]
    marks.extend(positions)
    offsets = {}
    offset = previous = 0
    for point in sorted({p for start, end, _ in marks for p in (start, end)}):
        offset += units(text[previous:point])
        offsets[point] = offset
        previous = point
    return [[offsets[i], offsets[j], kind] for i, j, kind in marks]


@dataclass(frozen=True, slots=True)
class Edit:
    start: int
    end: int
    replacement: str
    kind: str
    reversible: bool
    locked: bool = False


class Document:
    def __init__(self, text, language, *, notice=False, kind='txt', sections=None, allow_disclosure=False, footer=''):
        self.language = language
        self.kind = kind
        # Distinguish the same ordinal in replies to different copies.
        self.code = token_hex(6)
        while self.code in text:
            self.code = token_hex(6)
        # A reader-generated footer is not a spreadsheet row. Keep its
        # provenance separate; never strip a user-supplied last line.
        content = lines(text)
        self.original = content + lines(footer)
        require(self.original.strip() and len(self.original.encode()) <= COPY_LIMIT, TOO_LARGE)
        self.notice = notice
        self.omitted_pages = ()
        self.mask = '〔가림〕' if language == 'ko' else '〔Masked〕'
        self.history = []
        self.future = []
        self.sections = sections or {}
        self.allow_disclosure = allow_disclosure is True
        self._kept = frozenset()
        # Single-occurrence choices belong to the original coordinates. A
        # kept occurrence has no visible marker, but is still an exception.
        self._exceptions = frozenset()
        self.focus = [0, 0]
        # Keep offsets for excerpt privacy even after undo, never for marking.
        self.reviewed = set()
        # Source offsets only, for protecting the same context after partial edits.
        self._initial_clues = None
        self.detections = {(d.start, d.end): d
                           for d in detect(content, language=language, kind=kind, chat_names=True)}
        self._private = private_pattern((self.original[d.start:d.end]
                                         for d in self.detections.values() if d.locked), chat_names=True)
        self._policies = tuple(pair for pair, d in self.detections.items() if d.rule == 'policy')
        self.edits = tuple(Edit(d.start, d.end, self._scoped(d.replacement) if d.reversible else d.replacement,
                                'uncertain' if d.uncertain else 'alias' if d.reversible else 'mask',
                                d.reversible, d.locked)
                           for d in self.detections.values())
        self._render(self.edits)
        # Remember allocations within this editor, even after Keep or Undo.
        # Only currently visible aliases belong to the approved mapping.
        self._assigned = {(raw, 'name'): label for label, raw in self.mapping.items()}
        self._next_manual = {}
        self._manual_numbers = None
        self._financial_spans = ()
        self._field_numbers = None
        self._review_numbers = None
        self._quick_context = None
        self._baseline = self.edits, self._exceptions, self._kept

    @classmethod
    def extract(cls, source, suffix, language, *, allow_disclosure=False):
        reader = PptxDriver(source, {}, lambda: None, source_type=suffix, language=language)
        text, kind, notice, sections, pages, footer = reader.chat_source()
        # Only the workbook reader can establish genuine sheet and cell
        # addresses. Pasted text that resembles its output has no such proof.
        doc = cls(text, language, notice=notice, sections=sections, footer=footer, allow_disclosure=allow_disclosure,
                  kind=suffix[1:] if suffix in ('.xlsx', '.pdf') else kind)
        doc.omitted_pages = pages
        if suffix == '.pptx':
            doc.slide_omissions = frozenset(k for k, _, _ in reader.office_notices if k != 'comments')
        return doc

    def renew_code(self):
        """Rebind this draft, including undo and redo, before another approval."""
        old = self.code
        code = token_hex(6)
        while code == old or code in self.original:
            code = token_hex(6)

        def renew(label):
            return label.removesuffix('·' + old + '⟧') + '·' + code + '⟧'

        def edits(items):
            return tuple(replace(e, replacement=renew(e.replacement)) if e.reversible else e
                         for e in items)

        for stack in (self.history, self.future):
            stack[:] = [(edits(items), *rest) for items, *rest in stack]
        self.code = code
        self._assigned = {value: renew(label) for value, label in self._assigned.items()}
        self._render(edits(self.edits))
        self._baseline = self.edits, self._exceptions, self._kept

    @property
    def dirty(self):
        return self._baseline != (self.edits, self._exceptions, self._kept)

    def masked_ranges(self):
        # A disclosed contact is still private in subsequent questions.
        return [[e.start, e.end] for e in self.edits if not e.reversible]

    def masked_values(self):
        return tuple(dict.fromkeys(self.original[i:j] for i, j in self.masked_ranges()))

    def _render(self, edits):
        require(len(edits) <= MAX_MARKS, TOO_LARGE)
        first = displayed = 0
        parts, spans, mapping = [], [], {}
        labels = {}
        ratio = f'⟦{kind_name("ratio", self.language)}'
        typed_aliases = {f'⟦{kind_name(kind, self.language)}' for kind in ('amount', *_REVIEW_ALIASES)}
        for edit in edits:
            require(first <= edit.start < edit.end <= len(self.original), INVALID)
            value = self.original[edit.start:edit.end]
            if edit.reversible:
                # The detector validates its own names. A manually selected
                # expression elsewhere can still contain a protected literal.
                hit = self.detections.get((edit.start, edit.end))
                if hit is None or not hit.reversible:
                    # Keeping one description does not make it eligible
                    # for restoration inside a larger manual name.
                    index = bisect_left(self._policies, (edit.end,))
                    require(not index or self._policies[index-1][1] <= edit.start, 'copy-permanent-mask')
                    require(not contains_private(value, self._private), 'copy-permanent-mask')
                require(mapping.setdefault(edit.replacement, value) == value, INVALID)
                # Amounts keep their type when a selected value includes units.
                # A ratio's numeric body can also have a different meaning in another field.
                prefix = edit.replacement.rsplit(' ', 1)[0]
                typed = prefix in typed_aliases or prefix == ratio and _AMOUNT_BODY.fullmatch(value.translate(WIDTH))
                namespace = prefix if typed else ''
                require(labels.setdefault((value, namespace), edit.replacement) == edit.replacement, INVALID)
            elif edit.kind == 'disclosed':
                require(edit.locked and self.can_disclose_range(edit.start, edit.end)
                        and edit.replacement == value, INVALID)
            else:
                require(edit.replacement == self.mask, INVALID)
            parts.extend((self.original[first:edit.start], edit.replacement))
            begin = displayed + edit.start - first
            displayed = begin + len(edit.replacement)
            spans.append((begin, displayed, edit))
            first = edit.end
        parts.append(self.original[first:])
        text = ''.join(parts)
        require(len(mapping) <= NAMES_COUNT and len(text.encode()) <= COPY_LIMIT, TOO_LARGE)
        self._quick_offer = None
        self._name_locations = None
        self.text, self.mapping, self.spans, self.edits = text, mapping, spans, edits
        self.marks = marks_for(text, [(i, j, edit.kind) for i,j,edit in spans])

    def selection(self, start, end):
        """A click inside a marker selects the complete original occurrence."""
        left, right = _selection_bounds(self.text, start, end)
        shift = 0
        for i, j, edit in self.spans:
            if left >= j:
                shift = edit.end - j
            elif left >= i and right <= j:
                return edit.start, edit.end
            else:
                require(right <= i, INVALID)
                break
        require(0 < right-left <= NAME_CHARACTERS, INVALID)
        return left + shift, right + shift

    def source_anchor(self, start, end):
        """Map display coordinates to source coordinates for navigation, without edit limits."""
        left, right = indices(self.text, start, end)

        def source_point(point, upper):
            shift = 0
            for i, j, edit in self.spans:
                if point <= i:
                    break
                if point < j:
                    return edit.end if upper else edit.start
                shift = edit.end - j
            return point + shift

        return source_point(left, False), source_point(right, True)

    def _snapshot(self):
        return self.edits, self._exceptions, self._kept

    def _restore(self, source, other):
        if not source:
            return None
        edits, exceptions, kept, change = source.pop()
        other.append((*self._snapshot(), change))
        self._render(edits)
        self._exceptions, self._kept = exceptions, kept
        # A search made after an edit must not become the redo target.
        action, count, position, cursor = change
        self.focus = ([cursor, cursor] if source is self.history and cursor is not None
                      else self._focus(*position))
        return action, count

    def undo(self):
        return self._restore(self.history, self.future)

    def redo(self):
        return self._restore(self.future, self.history)

    def can_disclose_range(self, left, right):
        found = self.detections.get((left, right))
        return self.allow_disclosure and found is not None and found.locked and found.exception_allowed

    def is_protected_range(self, left, right):
        hit = self.detections.get((left, right))
        return bool(hit and hit.locked) or contains_private(self.original[left:right], self._private)

    def contact_at(self, start, end):
        """Inspect only a contact the current review already permits showing."""
        left, right = self.selection(start, end)
        if not self.can_disclose_range(left, right):
            return None
        hit = self.detections[left, right]
        if hit.kind not in ('phone', 'email', 'address'):
            return None
        if any((e.start, e.end) == (left, right) and e.kind == 'mask' and e.locked for e in self.edits):
            return self.original[left:right]
        return None

    def name_at(self, start, end):
        """Only a current reversible alias can open a local name inspection."""
        left, right = self.selection(start, end)
        for edit in self.edits:
            if (edit.start, edit.end) == (left, right):
                if edit.reversible and not edit.locked:
                    value = self.mapping[edit.replacement]
                    require(not contains_private(value, self._private), 'copy-permanent-mask')
                    return edit.replacement[1:].split('·', 1)[0], value
                break
        return None

    def can_disclose(self, start, end):
        return self.can_disclose_range(*self.selection(start, end))

    @property
    def exceptions(self):
        return self._exceptions

    @property
    def kept(self):
        return self._kept

    def _scoped(self, label):
        return label[:-1] + '·' + self.code + '⟧'

    def _manual_kind(self, left, right):
        if not any(character.isdecimal() for character in self.original[left:right]):
            return 'name'
        if self._manual_numbers is None:
            self._manual_numbers, self._financial_spans = _number_kinds(self.original)
        pair = left, right
        if kind := self._manual_numbers.get(pair):
            return kind
        if self._review_numbers is None:
            classified = {(a, b): kind for a, b, kind in numbered_fields(self.original)}
            self._review_numbers = {}
            for i, j, clue in residuals(self.original):
                if clue != 'identifier':
                    continue
                number_type = classified.get((i, j))
                if number_type == 'certificate':
                    self._review_numbers[i, j] = 'certificate-alias'
                elif number_type is None and _REVIEW_NUMBER.fullmatch(self.original[i:j].translate(WIDTH)):
                    self._review_numbers[i, j] = 'number-alias'
        return self._review_numbers.get(pair, 'name')

    def _proposed_label(self, value, kind='name', *, claimed=None, number=None):
        if number is None:
            number = self._next_manual.get(kind, 1)
        if claimed is None:
            claimed = self._assigned.values()
        if (value, kind) in self._assigned:
            return self._assigned[value, kind], number
        # The copy code is absent from the source. Each manual kind has
        # its own ordinals, including any reserved after Keep or Undo.
        label = self._scoped(label_for(kind, number, self.language))
        while label in claimed:
            number += 1
            label = self._scoped(label_for(kind, number, self.language))
        return label, number

    def batch_ranges(self, start, end, *, visible_only=False):
        """Return eligible source spans and the number skipped, without editing."""
        target = self.selection(start, end)
        # Explicitly reassigning an existing mark uses the original batch
        # semantics. A newly selected name can affect only visible matches.
        alias_kind = self._manual_kind(*target) if visible_only else None
        if visible_only and any((e.start, e.end) == target for e in self.edits):
            visible_only = False
        return self._batch(*target, visible_only=visible_only, alias_kind=alias_kind)

    def group_ranges(self, pairs):
        """Keep only disjoint, untouched original ranges from the local review."""
        blocked = sorted({(e.start, e.end) for e in self.edits} | self._exceptions | self._kept)
        occupied = iter(blocked)
        other = next(occupied, None)
        eligible = []
        for left, right in pairs:
            while other and other[1] <= left:
                other = next(occupied, None)
            if (not 0 <= left < right <= len(self.original) or right - left > NAME_CHARACTERS
                    or eligible and eligible[-1][1] > left or other and other[0] < right):
                continue
            hit = self.detections.get((left, right))
            if ('\n' in self.original[left:right] or hit and not hit.bulk_allowed
                    or self.is_protected_range(left, right)):
                continue
            eligible.append((left, right))
        return tuple(eligible)

    def change_group(self, action, ranges, *, excluded=()):
        """Apply selected numeric review rows as one reversible editor action."""
        require(action in ('alias', 'mask') and 0 < len(ranges) <= MAX_MARKS, INVALID)
        skipped = frozenset(excluded)
        require(skipped < set(ranges) and ranges == self.group_ranges(ranges), INVALID)
        included = tuple(pair for pair in ranges if pair not in skipped)
        additions, proposed = [], {}
        if action == 'alias':
            claimed = set(self._assigned.values())
            next_manual = self._next_manual.copy()
        for left, right in included:
            label = self.mask
            if action == 'alias':
                value = self.original[left:right]
                kind = self._manual_kind(left, right)
                key = value, kind
                if key not in proposed:
                    label, number = self._proposed_label(value, kind, claimed=claimed,
                                                           number=next_manual.get(kind, 1))
                    proposed[key] = label, number
                    claimed.add(label)
                    next_manual[kind] = number + 1
                label = proposed[key][0]
            additions.append(Edit(left, right, label, action, action == 'alias'))
        edits = tuple(merge(self.edits, additions, key=lambda edit: edit.start))
        exceptions = self._exceptions | skipped
        require(len(exceptions) <= MAX_MARKS, TOO_LARGE)
        allocations = ((value, kind, label, number) for (value, kind), (label, number) in proposed.items())
        self._commit_edit(action, included[0], self._snapshot(), edits, exceptions, self._kept, included,
                          allocations=allocations)
        # Undo can make every included value visible again.
        for pair in included:
            if len(self.reviewed) >= MAX_MARKS:
                break
            self.reviewed.add(pair)
        return included

    def _occurrences(self, left, right, occupied):
        value = self.original[left:right]
        require('\n' not in value and len(value) <= NAME_CHARACTERS, INVALID)
        require(not compound_edge(self.original, left, right), INVALID)
        candidates = {(left, right)}
        # Consider earlier choices, including explicit exceptions.
        for a, b in occupied:
            if self.original[a:b] == value:
                candidates.add((a, b))
        for pair in _whole_matches(self.original, value):
            candidates.add(pair)
            require(len(candidates) <= MAX_MARKS, TOO_LARGE)
        require(len(candidates) <= MAX_MARKS, TOO_LARGE)

        return sorted(candidates)

    def remaining(self, left, right):
        """Count visible source literals, independently of bulk edit eligibility."""
        return self.outside_batch(left, right, ())

    def outside_batch(self, left, right, ranges):
        """Exclude the proposed ranges, in source order, from the visible text."""
        require(type(left) is type(right) is int and 0 <= left < right <= len(self.original)
                and right - left <= NAME_CHARACTERS, INVALID)
        value = self.original[left:right]
        require('\n' not in value, INVALID)
        # Search each unchanged run separately, including disclosed contacts.
        # Never count generated marker text or join across a replacement.
        # str.count uses non-overlapping literal matches, just like Find.
        return sum(self.original.count(value, i, j) for i, j in self.visible_runs(ranges))

    def visible_runs(self, ranges=()):
        """Unmodified source intervals, excluding any proposed replacements."""
        hidden = ((e.start, e.end) for e in self.edits if e.kind != 'disclosed')
        start = 0
        for i, j in merge(hidden, ranges):
            if start < i:
                yield start, i
            start = max(start, j)
        if start < len(self.original):
            yield start, len(self.original)

    def quick_alias_ranges(self, start, end):
        """Offer untouched whole names, reusing an established alias if present."""
        if type(start) is not int or type(end) is not int or start >= end:
            self._quick_offer = None
            return ()
        if (self._quick_offer is not None and self._quick_offer[:2] == (start, end)
                and self._quick_offer[3] is self.original):
            return self._quick_offer[2]
        self._quick_offer = None
        try:
            left, right = self.selection(start, end)
        except RecordError:
            return ()
        ranges = self._quick_targets(left, right)
        if ranges:
            self._quick_offer = start, end, ranges, self.original
        return ranges

    def _quick_label(self, value):
        return next((label for label, raw in self.mapping.items() if raw == value), None)

    def _quick_targets(self, left, right):
        if right-left > NAME_CHARACTERS:
            return ()
        value = self.original[left:right]
        if (not _QUICK_NAME.fullmatch(value) or not value[0].isalpha()
                or contains_private(value, self._private)):
            return ()
        label = self._quick_label(value)
        if label is None and len(self.mapping) >= NAMES_COUNT:
            return ()
        # An automatic match, a Keep, a disclosure, and an overlapping
        # manual edit are all outside this shortcut.
        anchors = {(e.start, e.end) for e in self.edits
                   if e.reversible and not e.locked and label == e.replacement
                   and (e.start, e.end) in self._exceptions}
        if label is not None and not anchors:
            return ()
        if label is not None and self._quick_context is None:
            self._quick_context = tuple((i, j) for i, j, kind in indirect_clues(self.original)
                                        if kind in ('role', 'database'))
        context = iter(self._quick_context if label is not None else ())
        cue = next(context, None)
        edits = ((e.start, e.end) for e in self.edits)
        blocked = merge(self.detections, edits, sorted(self._kept | self._exceptions))
        other = next(blocked, None)
        ranges = []
        established = set()
        size = len(value)
        for count, (i, j) in enumerate(_whole_matches(self.original, value), 1):
            if count > MAX_MARKS:
                return ()
            if _JOINED.match(self.original, i) or _JOINED.match(self.original, j):
                continue
            # Neither side of an overlap wins without a location review.
            if (self.original.find(value, max(0, i-size+1), j-1) >= 0
                    or self.original.find(value, i+1, j+size-1) >= 0):
                continue
            while cue and cue[1] <= i:
                cue = next(context, None)
            if cue and cue[0] < j:
                continue
            if (i, j) in anchors:
                established.add((i, j))
            while other and other[1] <= i:
                other = next(blocked, None)
            if other and other[0] < j:
                continue
            ranges.append((i, j))
            if len(self.edits) + len(ranges) > MAX_MARKS:
                return ()
        if label is None:
            if len(ranges) < 2 or (left, right) not in ranges:
                return ()
            label, _ = self._proposed_label(value)
        elif not established or not ranges or ((left, right) not in ranges and (left, right) not in established):
            return ()
        growth = len(label.encode()) - len(value.encode())
        if growth > 0 and len(self.text.encode()) + growth * len(ranges) > COPY_LIMIT:
            return ()
        return tuple(ranges)

    def apply_quick_alias(self, start, end, ranges):
        """Consume the exact local offer once. Never accept a supplied subset."""
        offer = self._quick_offer
        self._quick_offer = None
        require(type(start) is type(end) is int and offer is not None
                and offer[:2] == (start, end) and ranges is offer[2] and offer[3] is self.original, INVALID)
        left, right = self.selection(start, end)
        require(self._quick_targets(left, right) == ranges, INVALID)
        value = self.original[left:right]
        label = self._quick_label(value)
        allocation = ()
        if label is None:
            label, number = self._proposed_label(value)
            allocation = (value, 'name', label, number),
        before = self._snapshot()
        edits = self._changed('alias', ranges, label, True)
        self._commit_edit('alias', (left, right), before, edits, self._exceptions, self._kept, ranges,
                          allocations=allocation)

    def _batch(self, left, right, *, visible_only=False, alias_kind=None):
        target = left, right
        occupied = {(e.start, e.end) for e in self.edits} | self._exceptions | self._kept
        candidates = self._occurrences(left, right, occupied)
        remaining = iter(sorted(occupied))
        other = next(remaining, None)
        ranges = []
        value = self.original[left:right]
        numeric_name = alias_kind == 'name' and any(c.isdecimal() for c in value)
        if alias_kind in _FINANCIAL:
            if self._field_numbers is None:
                self._field_numbers, _ = _number_kinds(self.original, field_only=True)
            # Literal word boundaries miss numeric bodies adjacent to currency
            # suffixes. Only recognized financial spans supply those matches.
            candidates = sorted(set(candidates) | {
                (i, j) for i, j in self._manual_numbers
                if j - i == len(value) and self.original.startswith(value, i)
            })
            require(len(candidates) <= MAX_MARKS, TOO_LARGE)
        for i, j in candidates:
            while other and other[1] <= i:
                other = next(remaining, None)
            if (i, j) != target:
                if alias_kind in _FINANCIAL:
                    if (self._field_numbers.get((i, j)) != alias_kind
                            or self._manual_numbers.get((i, j)) != alias_kind):
                        continue
                elif alias_kind in _REVIEW_ALIASES:
                    if self._review_numbers.get((i, j)) != alias_kind:
                        continue
                elif numeric_name:
                    index = bisect_left(self._financial_spans, (j,))
                    if ((i, j) in self._review_numbers or index and self._financial_spans[index - 1][1] > i):
                        continue
                hit = self.detections.get((i, j))
                if hit is not None and hit.rule == 'policy':
                    continue
                if visible_only and (i, j) in occupied:
                    # A location picker for an unmarked name must never
                    # convert a previous mask into a reversible alias.
                    continue
                if ((i, j) in self._exceptions or (i < right and left < j)
                        or compound_edge(self.original, i, j)):
                    continue
                if other and other[0] < j and other != (i, j):
                    continue
                if ranges and ranges[-1][1] > i:
                    continue
            ranges.append((i, j))
        return tuple(ranges), len(candidates) - len(ranges)

    def _focus(self, left, right):
        # Recompute against the rendered copy after earlier occurrences have
        # changed size. Never highlight a different occurrence after an edit.
        shift = 0
        for start, end, edit in self.spans:
            if edit.end <= left:
                shift = end - edit.end
            else:
                if (edit.start, edit.end) == (left, right):
                    return [units(self.text[:start]), units(self.text[:end])]
                break
        return [units(self.text[:left + shift]), units(self.text[:right + shift])]

    def change(self, action, start, end, every, *, excluded=()):
        require(action in ('keep', 'mask', 'alias', 'disclose', 'exclude') and type(every) is bool, INVALID)
        left, right = self.selection(start, end)
        value = self.original[left:right]
        require('\n' not in value and len(value) <= NAME_CHARACTERS, INVALID)
        if action == 'disclose':
            require(not every and self.can_disclose_range(left, right), 'copy-permanent-mask')
        if action in ('keep', 'alias'):
            require(not self.is_protected_range(left, right), 'copy-permanent-mask')
        allocation, label = (), self.mask
        if action == 'alias':
            kind = self._manual_kind(left, right)
            label, number = self._proposed_label(value, kind)
            allocation = (value, kind, label, number),
        ranges = self.batch_ranges(start, end, visible_only=action == 'alias')[0] if every else ((left, right),)
        skipped = frozenset(excluded)
        require(not skipped or (every and skipped < set(ranges)), INVALID)
        ranges = tuple(pair for pair in ranges if pair not in skipped)
        # Only a direct selection may supersede an exception. Keep the
        # original positions intact when the owner omits rows in a batch.
        if every and action == 'keep':
            # Unchecked originals were never selected. Preserve prior exceptions
            # there and do not register a new batch exclusion for these rows.
            exceptions = self._exceptions
            if (left, right) in ranges:
                exceptions = frozenset((a, b) for a, b in exceptions if b <= left or a >= right)
        else:
            exceptions = frozenset((a, b) for a, b in self._exceptions if b <= left or a >= right)
            exceptions |= skipped if every else {(left, right)}
        require(len(exceptions) <= MAX_MARKS, TOO_LARGE)
        before = self._snapshot()
        if action == 'exclude':
            require(not every, INVALID)
            edits = self.edits
            kept = frozenset((a, b) for a, b in self._kept
                             if (a, b) == (left, right) or b <= left or a >= right)
        else:
            kept = self._kept.difference(ranges)
            if action == 'keep':
                kept |= frozenset(ranges)
            # A new expression can cover a previous plain Keep choice.
            # Drop only those overwritten by this explicit selection.
            if action != 'keep' or (left, right) in ranges:
                kept = frozenset(pair for pair in kept if pair == (left, right)
                                 or pair[1] <= left or pair[0] >= right)
            require(len(kept) <= MAX_MARKS, TOO_LARGE)
            edits = self._changed(action, ranges, label, every)
        self._commit_edit(action, (left, right), before, edits, exceptions, kept, ranges,
                          allocations=allocation, cursor=start if start == end else None)
        return ranges

    def _commit_edit(self, action, selected, before, edits, exceptions, kept, ranges, *,
                     allocations=(), cursor=None):
        left, right = selected
        self._render(edits)
        if edits != before[0] or exceptions != self._exceptions or kept != self._kept:
            for value, kind, label, number in allocations:
                if (value, kind) not in self._assigned:
                    self._assigned[value, kind] = label
                    self._next_manual[kind] = number + 1
            if action in ('alias', 'mask') and len(self.reviewed) < MAX_MARKS:
                self.reviewed.add((left, right))
            # A bulk operation can include marks that already look exactly
            # the same. Count and visit changes, not the full candidate list.
            affected = ranges
            if len(ranges) > 1:
                changed = {(e.start, e.end) for e in set(before[0]).symmetric_difference(edits)}
                changed.update(kept ^ self._kept)
                if not changed:
                    changed.update(exceptions ^ self._exceptions)
                affected = [pair for pair in ranges if pair in changed] or [selected]
            position = selected if selected in affected else affected[0]
            self.history.append((*before, (action, len(affected), position,
                                           cursor if position == selected else None)))
            self._exceptions = exceptions
            self._kept = kept
            self.future.clear()
            del self.history[:-20]
        self.focus = self._focus(left, right)

    def _changed(self, action, ranges, label, every):
        edits = []
        occupied = iter(self.edits)
        e = next(occupied, None)
        for i, j in ranges:
            while e and e.end <= i:
                edits.append(e)
                e = next(occupied, None)
            hit = self.detections.get((i, j))
            locked = hit is not None and hit.locked
            if e and e.start < j:
                require((e.start, e.end) == (i, j), INVALID)
                locked = locked or e.locked
                e = next(occupied, None)
            if hit is not None and hit.rule == 'policy':
                require(not every and action in ('mask', 'keep'), 'copy-permanent-mask')
            if action not in ('mask', 'disclose'):
                require(not locked and (not every or hit is None or hit.bulk_allowed), 'copy-permanent-mask')
            if action == 'disclose':
                edits.append(Edit(i, j, self.original[i:j], 'disclosed', False, True))
            elif action != 'keep':
                edits.append(Edit(i, j, label, 'alias' if action == 'alias' else 'mask',
                                  action == 'alias', locked))
        if e:
            edits.append(e)
        edits.extend(occupied)
        return tuple(edits)
