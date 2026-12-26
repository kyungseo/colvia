"""Identify result references against one approved pseudonym mapping."""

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


def references(text, labels):
    """Yield registered references and locations that cannot be resolved.

    An uppercase word after an unrelated kind can be ordinary terminology.
    Within a registered kind it is ambiguous, as are unfamiliar single-letter
    or numbered identifiers. An exact registered identifier always takes
    precedence over its prefixes, including when a numbered variant follows.
    """
    labels = set(labels)
    kinds = {label.split(' ',1)[0] for label in labels}
    for match in _REFERENCE.finditer(text):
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


def restore_names(text, mapping, *, input_size, max_bytes, correct_particles=True):
    """Restore verified spans without allocating a result beyond the byte limit."""
    matches = tuple(references(text,mapping))
    unresolved = tuple(ref for ref in matches if not ref.resolved)
    if unresolved:
        raise UnresolvedReferences(unresolved)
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
        end = ref.end
        if end in changes:
            old, new = changes[end]
            parts.append(new)
            end += len(old)
    parts.append(text[end:])
    return ''.join(parts).encode('utf-8'), result_size, tuple(ref for ref in matches if ref.needs_owner_review)
