"""Identify result references against one approved pseudonym mapping."""

from collections import Counter
from dataclasses import dataclass
import re
from unicodedata import category, normalize

from ._copydesk.answer_names import LABEL
from ._copydesk.engine.copy_names import KINDS, WIDTH, particle_fits

_KIND = {kind.casefold(): kind for kind in KINDS}
_SPELLINGS = dict.fromkeys((*KINDS, *(normalize('NFD',kind) for kind in KINDS)))
_HSPACE = r'[^\S\r\n\v\f\x85\u2028\u2029]'
_BREAK = r'\r\n|[\r\n\u2028\u2029]'
_MARKUP = r'(?:\*{1,3}|_{1,3}|`{1,3}|~~)'
_REFERENCE = re.compile(
    rf"(?P<kind>(?i:{'|'.join(map(re.escape,_SPELLINGS))}))"
    rf"(?P<closing>{_MARKUP})?(?P<gap>{_HSPACE}*(?:(?:{_BREAK}){_HSPACE}*)?)"
    rf"(?P<opening>{_MARKUP})?(?P<code>[A-Za-zＡ-Ｚａ-ｚ]+)"
    r"(?:(?P<dash>[-‐‑‒–−－])(?P<number>[0-9０-９]+))?"
)
_LINE_BREAK = re.compile(_BREAK)
_HANGUL = re.compile(r'[\u1100-\u11ff\u3130-\u318f가-힣]')


@dataclass(frozen=True)
class Reference:
    start: int
    end: int
    label: str
    resolved: bool
    needs_owner_review: bool = False

    @property
    def span(self):
        return self.start, self.end


def _attached(text, match):
    start, end = match.span()
    before = text[start-1] if start else ''
    if before == '_':
        start_of_marker = start
        while start_of_marker and text[start_of_marker-1] == '_':
            start_of_marker -= 1
        before = text[start_of_marker-1] if start_of_marker else ''
    if before and (before.isalnum() or before in '-_'):
        return True
    if end == len(text):
        return False
    tail = text[end]
    if tail in '-_.‐‑‒–−－':
        following = text[end+1:end+2]
        if tail == '_' and following == '_' and text[start-1:start] == '_':
            return False
        # Keep separators before Korean roles or descriptions. Other
        # continuations may be an identifier with a different identity.
        if tail in '-_‐‑' and _HANGUL.fullmatch(following):
            return False
        return bool(following and (following.isalnum() or following in '_-'))
    return (tail.isalnum() and not _HANGUL.fullmatch(tail)) or category(tail).startswith('M')


def _legacy_references(text, labels, first, last):
    """Yield registered references and locations that cannot be resolved.

    An uppercase word after an unrelated kind can be ordinary terminology.
    Within a registered kind it is ambiguous, as are unfamiliar single-letter
    or numbered identifiers. An exact registered identifier always takes
    precedence over its prefixes, including when a numbered variant follows.
    """
    kinds = {label.split(' ',1)[0] for label in labels}
    for match in _REFERENCE.finditer(text, first, last):
        raw_kind, closing, gap, opening, raw_code, dash, raw_number = match.groups()
        kind = _KIND.get(normalize('NFC',raw_kind).casefold())
        if kind is None:
            continue
        code = raw_code.translate(WIDTH)
        number = raw_number.translate(WIDTH) if raw_number else None
        label = kind + ' ' + code.upper() + ('-' + number if number else '')
        registered = label in labels
        if not registered and not (gap and code.isupper() and (len(code)==1 or number or kind in kinds)):
            continue
        attached = _attached(text,match)
        standard = (bool(gap) and raw_kind == kind and raw_code == code.upper() and
                    (not number or (dash == '-' and raw_number == number)) and
                    not (closing or opening or _LINE_BREAK.search(gap)))
        start,end = match.span()
        resolved = registered and standard and not attached
        legacy = LABEL.match(text,start) if resolved else None
        needs_review = resolved and (len(code)>1 or legacy is None or legacy.end()!=end)
        yield Reference(start,end,label,resolved,needs_review)


def joined_label_spans(text, labels):
    """Locate exact registered spellings, including joins, and readable legacy variants."""
    labels = set(labels)
    for ref in _legacy_references(text, labels, 0, len(text)):
        if ref.resolved or (ref.label in labels and text[ref.start:ref.end] == ref.label):
            yield ref.span


def _context(text, start, end):
    # Preserve both sides, including punctuation, emphasis and filename suffixes.
    left, right = start, end
    while left and not text[left-1].isspace():
        left -= 1
    while right < len(text) and not text[right].isspace():
        right += 1
    return text[left:start], text[start:end], text[end:right]


_FILE_JOIN = re.compile(r'[-_＿‐‑‒–−－]\S*[.．][A-Za-z0-9]')


def _approved_joins(text, labels, found, approved_text, *, replay_legacy):
    """Only an exact join in this approved Work can be sent to local review."""
    remaining = None
    for ref in found:
        start, end = ref.span
        # A Korean role can follow a separator. A filename must still match
        # the approved copy, even if its first word looks like such a role.
        if ref.resolved and not replay_legacy and _FILE_JOIN.match(text, end):
            ref = Reference(start, end, ref.label, False)
        if (not ref.resolved and ref.label in labels and text[start:end] == ref.label
                and not (start and text[start-1].isalnum())
                and not (end < len(text) and (text[end].isalnum() or category(text[end]).startswith('M')))):
            if remaining is None:
                remaining = Counter(_context(approved_text, a, b)
                                    for a, b in joined_label_spans(approved_text, labels))
            key = _context(text, start, end)
            if remaining[key]:
                remaining[key] -= 1
                ref = Reference(start, end, ref.label, True, True)
        yield ref


def _markers(text):
    """Read whole markers. A nested or unfinished marker is never a lookup key."""
    depth = 0
    for edge in re.finditer('[⟦⟧]', text):
        if edge[0] == '⟦':
            if not depth:
                start = edge.start()
            depth += 1
        elif depth:
            depth -= 1
            if not depth:
                yield start, edge.end()
    if depth:
        yield start, len(text)


_COPY_CODE = re.compile(r'[ \t]*·[ \t]*(?:[0-9a-fA-F]{12}|[A-Za-z0-9…-]{1,32}⟧)')


def _without_copy_codes(text, refs):
    """A chat copy code must not make its inner name a Work lookup key."""
    coded = ((a, b) for a, b in _markers(text) if text.find('·', a, b) != -1)
    marker = next(coded, None)
    for ref in refs:
        while marker and marker[1] <= ref.start:
            marker = next(coded, None)
        if (marker and marker[0] <= ref.start) or _COPY_CODE.match(text, ref.end):
            ref = Reference(ref.start, ref.end, ref.label, False)
        yield ref


def reply_markers(text):
    """A copied alias cannot contain a newline. Limit damage to its own line.

    This scanner is only for local replies. An orphaned code or bracket is
    also a warning, never a substitute for an exact lookup key.
    """
    from .pseudonym_rules import NAMES

    names = {name for pair in NAMES.values() for name in pair}
    orphan = re.compile(r'(?<![\w])(?:' + '|'.join(map(re.escape,sorted(names))) +
                        r') [A-Z]{1,2}(?:·[A-Za-z0-9…-]{1,32}⟧?|⟧)|⟧')
    offset = 0
    for line in text.splitlines(keepends=True):
        left = 0
        plain = line.rstrip('\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029')
        for a,b in _markers(plain):
            for m in orphan.finditer(plain,left,a):
                yield offset+m.start(), offset+m.end()
            yield offset+a, offset+b
            left = b
        for m in orphan.finditer(plain,left):
            yield offset+m.start(), offset+m.end()
        offset += len(line)


def references(text, labels, *, local_reply=False):
    """Resolve a marked name only by its exact delimited spelling."""
    labels = set(labels)
    legacy = {name for name in labels if not name.startswith('⟦')}
    scan_legacy = legacy or (not labels and not local_reply)
    cursor = 0
    for start, end in (reply_markers(text) if local_reply else _markers(text)):
        if scan_legacy and cursor < start:
            yield from _legacy_references(text, legacy, cursor, start)
        label = text[start:end]
        whole = label.startswith('⟦') and label.endswith('⟧') and '⟦' not in label[1:]
        yield Reference(start, end, label, whole and label in labels)
        cursor = end
    if scan_legacy and cursor < len(text):
        yield from _legacy_references(text, legacy, cursor, len(text))


class UnresolvedReferences(ValueError):
    def __init__(self, matches):
        super().__init__('unresolved-pseudonym-references')
        self.matches = matches


_ALTERNATE = {'은':'는', '는':'은', '이':'가', '가':'이', '을':'를', '를':'을',
              '과':'와', '와':'과', '로':'으로', '으로':'로'}
_PARTICLE = re.compile(r'(?:으로|[은는이가을를과와로])(?=\s|\Z)')


def _particle_changes(text, matches, mapping):
    # Correct only complete particles directly attached to an exact alias.
    # Skip code and uncertain spelling, punctuation or pronunciation.
    edits = {}
    end = 0
    fence = None
    for ref in matches:
        while end <= ref.start:
            line = end
            end = text.find('\n', line) + 1 or len(text) + 1
            unit = text[line:end]
            marker = re.match(r' {0,3}(`{3,}|~{3,})', unit)
            plain = fence is None and not marker and '`' not in unit and not unit.startswith(('    ', '\t'))
            if marker:
                if fence is None:
                    fence = marker[1]
                elif marker[1].startswith(fence) and not unit[marker.end():].strip():
                    fence = None
        if not plain or ref.needs_owner_review or text[ref.start:ref.end] != ref.label:
            continue
        suffix = _PARTICLE.match(text, ref.end)
        if suffix and not particle_fits(mapping[ref.label], suffix[0]):
            edits[ref.end] = (suffix[0], _ALTERNATE[suffix[0]])
    return edits


def restore_names(text, mapping, *, input_size, max_bytes, correct_particles=True, allow_unknown=False,
                  substitutions=None, approved_text=None, replay_legacy=False):
    """Restore verified spans without allocating a result beyond the byte limit."""
    # Preserve earlier approved copies' handling of literal brackets.
    if not allow_unknown and not any(label.startswith('⟦') for label in mapping):
        legacy = _legacy_references(text, set(mapping), 0, len(text))
        if approved_text is not None:
            legacy = _approved_joins(text, mapping, legacy, approved_text, replay_legacy=replay_legacy)
        found = tuple(legacy if replay_legacy else _without_copy_codes(text, legacy))
    else:
        found = tuple(references(text, mapping, local_reply=allow_unknown))
    unresolved = tuple(ref for ref in found if not ref.resolved)
    if unresolved and not allow_unknown:
        raise UnresolvedReferences(unresolved)
    matches = tuple(ref for ref in found if ref.resolved)
    notes = tuple(ref for ref in found if not ref.resolved or ref.needs_owner_review)
    result_size = input_size + sum(len(mapping[ref.label].encode('utf-8')) -
                                  len(text[ref.start:ref.end].encode('utf-8')) for ref in matches)
    changes = _particle_changes(text, matches, mapping) if correct_particles else {}
    result_size += sum(len(new.encode('utf-8')) - len(old.encode('utf-8')) for old, new in changes.values())
    if result_size > max_bytes:
        return None, result_size, ()
    parts = []
    end = 0
    for ref in matches:
        parts.extend((text[end:ref.start],mapping[ref.label]))
        if substitutions is not None:
            substitutions.append((ref.start, ref.end, mapping[ref.label]))
        end = ref.end
        if end in changes:
            old, new = changes[end]
            parts.append(new)
            if substitutions is not None:
                substitutions.append((end, end + len(old), new))
            end += len(old)
    parts.append(text[end:])
    return ''.join(parts).encode('utf-8'), result_size, notes
