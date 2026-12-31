"""Find local review candidates by field, title or name in Korean and English prose."""

import re

from ._copydesk.engine.copy_names import PARTICLES, particle_fits
from .credentials import KEY_OR_BEARER, PROVIDER_TOKEN, _COPY_QUOTED, _REQUIREMENT, _copy_reference
from .pseudonym_rules import (JWT_SECRET, KEY_NOTE, KEY_PREFIX, Value, _DATE, _SERIAL, credential_requirement,
                              field_kind, field_values, is_name)


# Limit a label to a few words before a separator, then use the same
# full-label lookup as the table reader. Do not cross a row or table cell.
_FIELD = re.compile(r'(?<!\w)([\w-]{1,32}(?: [\w-]{1,24}){0,3})'
                    r'(?:[ \t]*\((?:번호|ID|Number)\))?(?:[ \t]*[:：=][ \t]*| {2,}| *\t[ \t]*)'
                    r'(?=[^ \t,;|\r\n])')
_END_VALUE = re.compile(r'[^,;|\r\n]{1,150}')
_COMPANY = r'(?:(?:㈜|\(주\)|주식회사)[ \t]*)?[가-힣]{2,40}'
_LATIN = re.compile(r"[A-Z][A-Za-z0-9&.‐‑'’-]{0,36}(?:[ \t]+[A-Z][A-Za-z0-9&.‐‑'’-]{0,36}){0,4}")
_PEOPLE = r"[A-Z][A-Za-z'’‐‑-]{1,30}(?:[ \t]+[A-Z][A-Za-z'’‐‑-]{1,30}){1,3}"


# Keep particles, titles and greetings outside the original offsets.
_END = r'(?:' + '|'.join((*PARTICLES, '께', '께는', '께서도', '에게도')) + r')(?!\w)'
_ROLE = (r'(?:팀장|부장|과장|대리|차장|실장|이사|사장|주임|선임|매니저|'
         r'사서|교수|주무관|선생|엔지니어|연구원|전무|상무|수석부장|본부장)')
_TITLE = re.compile(r'(?<!\w)([가-힣]{3,4})[ \t]+' + _ROLE + r'(?:님)?' + _END)
_CONTACT = re.compile(r'([가-힣]{2,4}?)(?:[ \t]+' + _ROLE + r')?(?:님)?')
# Try a person and role alone first, so the name in a short greeting
# cannot be taken as the affiliation and the role mistaken for the name.
_AFFILIATION = r'(?:(' + _COMPANY + r'?)(?:의|[ \t]+소속)?[ \t]+)??([가-힣]{2,4})'
_LETTER = re.compile(
    r'^[ \t]*' + _AFFILIATION + r'(?:[ \t]+' + _ROLE + r')?[ \t]*'
    r'(?:님께|귀하|드림|올림|배상)[.。]?[ \t]*\r?$', re.M)
_GREETING = re.compile(
    r'^[ \t]*(?:(?:안녕하세요|안녕하십니까)[.,! ?\t]+)?('
    + _COMPANY + r')(?:의|[ \t]+소속)[ \t]+([가-힣]{2,4})입니다(?!\w)', re.M)
_ORGANIZATION = re.compile(
    r'(?<!\w)([가-힣]{3,32}(?:재단|협회|진흥원|연구소|연구원|위원회))' + _END)
_SYSTEM = re.compile(
    r'(?<!\w)([가-힣]{5,32}(?:시스템|대장|포털|플랫폼|정보망))' + _END)


_SUBJECT = re.compile(
    r'(?<!\w)(' + _PEOPLE + r')(?=[ \t]+(?i:(?:is|are|will|has|have)[ \t]+(?:be[ \t]+)?'
    r'(?:submitting|submit|submitted|providing|provide|presenting|present|bidding|bid)\b))')
_COORDINATOR = re.compile(
    r'(?<!\w)(' + _PEOPLE + r')(?=[ \t]+(?i:(?:(?:will|shall|can)[ \t]+'
    r'(?:coordinate|manage|lead|oversee|handle|review|serve as)\b|'
    r'is[ \t]+(?:our[ \t]+|the[ \t]+)?(?:project[ \t]+)?(?:manager|lead|contact)\b)))')
_LEGAL = re.compile(
    r'(?<!\w)(?:(?:(?:㈜|\(주\)|주식회사)[ \t]*)[가-힣A-Za-z0-9&]{2,40}'
    r'|[가-힣A-Za-z0-9&]{2,40}(?:㈜|\(주\)|주식회사))')
_LEGAL_EN = re.compile(
    r"(?<!\w)[A-Z][A-Za-z&'’-]{1,32}(?:[ \t]+[A-Z][A-Za-z&'’-]{0,32}){0,4}"
    r"(?:,?[ \t]+(?:Co\.?,?[ \t]+)?(?:Ltd\.?|Inc\.?|LLC|Corp\.?))(?![A-Za-z])")
_HOLDER = re.compile(r'(?<!\w)(?:발주기관|발주사|발주처|제안사|주사업자|수요기관|협력사|고객사)인'
                     r'[ \t]+([A-Za-z가-힣][A-Za-z0-9가-힣&-]{1,40})(?=[ \t]*(?:\(|[,.;]|\r?$))', re.M)
_PEER = re.compile(r'(?<!\w)(?:계열사|관계사|협력사)(?:인|로는)?'
                   r'(?:(?<=인)[ \t]+|(?<=로는)[ \t]+|[ \t]*[:：=(][ \t]*)')
_MEMBER = re.compile(r'((?:(?:㈜|\(주\)|주식회사)[ \t]*)?[\w&.-]{2,64})([ \t]*[,·][ \t]*|[ \t]+및[ \t]+)?')


_NUMBERED_TITLE = re.compile(r'(?m)^[ \t]*\d{1,3}[.)][ \t]+([가-힣A-Za-z0-9&]{4,40})(?=[ \t])')
_LEGAL_FORM = re.compile(r'^(?:\(주\)|㈜|주식회사)[ \t]*|(?:\(주\)|㈜|주식회사)$')
_EXPLICIT_NAME = re.compile(
    r'(?<!\w)([가-힣]{2,14})(?:은|는|이|가)[ \t]+([\w&.-]{2,64}?)'
    r'(?=(?:입니다|이다|이며|이고)(?!\w)|(?:으로|로)[ \t]+(?:명명|선정|표기|지정|정|한|합|하|했))')
_PARENS = re.compile(r'(?<!\w)([\w-]{2,24})[ \t]*\([ \t]*([\w-]{2,64})[ \t]*\)')
# Roles followed by an explicit name, not by a generic instruction or title.
_LEAD = r'(?<!\w)(?:총괄(?:[ \t]*(?:담당자?|책임자))?|PM|PL)'
_ASSIGNED_ROLE = re.compile(
    r'(?:(?<!\w)(?:대표이사|사업책임자|대표자?|작성자|실무자|담당자?|성명|이름)|' + _LEAD + r')'
    r'[ \t]+([가-힣]{3,4})(?=[ \t]*(?:[,.·/()|\r\n]|$))', re.I)
_LEAD_NAME = re.compile(
    _LEAD + r'(?:[ \t]*[:：=][ \t]*|[ \t]+)([가-힣]{2,4})'
    r'(?=[ \t]+(?:(?:책임|선임)?연구원|박사|교수|수석|위원|전무|상무|대표)(?:님)?(?:과|와|이|가|은|는|에게)?(?!\w))', re.I)
_TITLE_ALONE = re.compile(
    r'(?<!\w)([가-힣]{3,4})(?=[ \t]+(?:팀장|부장|과장|대리|차장|실장|이사|사장|주임|선임|'
    r'수석부장|전무|상무)(?:님)?(?!\w))')
_PLACEHOLDER = re.compile(r'(?:기관|사람|시스템|Organization|Person|System) [A-Z]{1,3}$')


_CORPORATE = re.compile(
    r'(?<!\w)(?:법인[ \t]*등록[ \t]*번호(?:는|가)?|(?:corporat(?:e|ion)|company)[ \t]+'
    r'registration[ \t]+(?:number|no\.?))(?:[ \t]*\((?:예시|법인번호|example)\))?[ \t:：=(#-]*'
    r'(\d{6}(?:[ \t]*[-‐‑])?[ \t]*\d{7})(?![\d-])', re.I)
# A human-readable API or production key label can introduce a technical
# specification. Keep uncertain values local to that field.
_KEY_LABEL = (r'(?:api[ \t_-]*)?운영[ \t_-]*키|(?:live|production)[ \t_-]+(?:api[ \t_-]+)?key|'
              r'api[ \t_-]+(?:live|production)[ \t_-]+key|api[ \t]*(?:키|key)')
_KEY_ASSIGNMENT = re.compile(
    r'(?<![\w-])(?P<mark>\*{1,3}|_{1,3})?(?:' + _KEY_LABEL + r')'
    r'(?:(?P=mark))?(?:[ \t]*(?P<separator>[:：=(])(?:(?P=mark))?[ \t]*|'
    r'(?:은|는)[ \t]+|[ \t]+is[ \t]+)', re.I)
_KEY_LITERAL = re.compile(r'[a-zA-Z0-9_+@~!#=./%&*…-]{1,256}(?![\w+@~!#=./%&*…-])')
_KEY_MARKUP = re.compile(
    r'(?P<mark>`{1,3}|\*{1,3}|_{1,3})(?![`*_\s])(?P<value>[^\r\n]+?)(?<!\s)(?P=mark)(?![`*_])')
_KEY_KNOWN = re.compile(r'(?:' + KEY_OR_BEARER + '|' + PROVIDER_TOKEN + r'|sk_live_[a-z0-9]{16,})',
                        re.I | re.ASCII)
_KEY_TRUNCATED = re.compile(r'[a-z0-9_+@~!#=./%&*-]{3,}(?:\.{3}|…|\*{3,})', re.I)
_KEY_OPAQUE = re.compile(r'[a-zA-Z0-9_+@~!#=./%&*-]{16,}')
_KEY_HEX = re.compile(r'[a-fA-F0-9]{32,}')


def _key_is_literal(raw):
    if _KEY_KNOWN.match(raw) or _KEY_TRUNCATED.fullmatch(raw) and any(c.isalnum() for c in raw):
        return True
    if not _KEY_OPAQUE.fullmatch(raw) or len(set(raw)) < 10:
        return False
    return bool(_KEY_HEX.fullmatch(raw) or (
        any(c.islower() for c in raw) and any(c.isdigit() for c in raw)
        and any(c.isupper() or c in '_+@~!#=/%&*' for c in raw)))


def key_assignments(text):
    """Yield a scalar with the offsets at which older field scans can start."""
    for label in _KEY_ASSIGNMENT.finditer(text):
        origin = label.end()
        line = _CELL_VALUE.match(text, origin)
        if line is None:
            continue
        if quoted := _COPY_QUOTED.match(text, origin, line.end()):
            start, end = quoted.span(quoted.lastindex)
        elif marked := _KEY_MARKUP.match(text, origin, line.end()):
            start, end = marked.span('value')
        elif literal := _KEY_LITERAL.match(text, origin):
            start, end = literal.span()
        else:
            continue
        raw = text[start:end]
        if not raw or _REQUIREMENT.fullmatch(raw) or _copy_reference(raw):
            continue
        literal = _key_is_literal(raw)
        if not literal:
            value_text = text[start:line.end()] if start == origin else raw
            words = value_text.split(maxsplit=1)
            # A passphrase can span words. Keep a field-local candidate
            # without suppressing a stronger match from the credential scan.
            if len(words) == 2 and words[0].isalpha():
                if start == origin:
                    end = origin + len(value_text.rstrip())
                yield (), Value(start, end, 'mask', True, 'policy')
                continue
        # A bare word in parentheses can be a heading note.
        if not literal and label['separator'] == '(' and start == origin and raw.isalpha():
            continue
        if not literal and raw.endswith(('.', '。')):
            end -= 1
        if start < end:
            starts = (label.end('separator'), origin, start)
            value = (Value(start, end, 'secret', rule='credential') if literal else
                     Value(start, end, 'mask', True, 'policy'))
            yield starts, value


_ASSIGNED = re.compile(
    r'(?<![a-zA-Z0-9_])(?:(?P<prefix>' + KEY_PREFIX + r')|' + JWT_SECRET + r')'
    r'(?![a-zA-Z0-9_])(?:[ \t]*\(' + KEY_NOTE + r'\))?'
    r'(?:[ \t]+(?:예시|예제|값|설명|example|sample|value|description))?'
    r'(?P<link>[ \t]*[:：=(][ \t]*|(?:은|는|[ \t]+is)[ \t]+|[ \t]+)', re.I)
_NOTE = re.compile(KEY_NOTE + r'\)', re.I)
_CELL_VALUE = re.compile(r'[^|\r\n↵;]{1,400}')
_CLOSING = {'"': '"', "'": "'", '‘': '’', '“': '”', '\x60': '\x60'}
_PREDICATE = re.compile(r'[ \t]+(?:[\w·-]+[ \t]+){0,4}[가-힣]{1,24}(?:다|함|한|하는)(?!\w)')


def _credentials(text):
    for number in _CORPORATE.finditer(text):
        yield Value(*number.span(1), 'number', rule='number')
    for label in _ASSIGNED.finditer(text):
        kind = 'key-prefix' if label['prefix'] else 'jwt-secret'
        tail = _CELL_VALUE.match(text, label.end())
        if not tail:
            continue
        raw = tail[0].strip()
        if (not raw or credential_requirement(kind, raw)
                or label['link'].strip() == '(' and _NOTE.fullmatch(raw)):
            continue
        offset = tail.start()
        if raw[0] in _CLOSING:
            closing = raw.find(_CLOSING[raw[0]], 1)
            if closing > 1:
                offset += 1
                raw = raw[1:closing]
        else:
            literal = re.match(r'[^\s,;()\[\]<>]+', raw)
            if not literal:
                continue
            direct = label['link'].strip() in (':', '：', '=', '(')
            # A topic or a heading without a delimiter is not enough to
            # suppress a sentence about how a key should be managed.
            if not direct and re.fullmatch(
                    r'(?:required|optional|(?:관리|변경|교체|보관)(?:한다|합니다))[.。]', raw, re.I):
                continue
            assigned = (label['link'].strip().lower() in ('is', '은', '는')
                        and (raw == literal[0] or re.match(r'[^ \t]+[ \t]+(?:이다|입니다)', raw)))
            if not direct and not assigned and not re.search(r'[0-9_+/=~#*…]|\.{2,}', literal[0]):
                continue
            if direct and kind == 'jwt-secret' and ' ' in raw:
                raw = re.split(r'[ \t]+\(|\)[ \t]+|,[ \t]+', raw, 1)[0]
            else:
                raw = re.sub(r'(?<=[a-z0-9_…+/-])(?:을|를|으로|로|입니다[.]?|이다[.]?)$', '', literal[0], flags=re.I)
        if raw:
            yield Value(offset, offset + len(raw), 'secret', ' ' in raw, kind)


def _legal_names(text):
    """Keep an attested legal spelling or a clear subject before a predicate."""
    matches = list(_LEGAL.finditer(text))
    spellings = {m[0] for m in matches}
    for match in matches:
        value = match[0]
        prefix = _LEGAL_FORM.match(value)
        if prefix and len(value) >= prefix.end()+3:
            base, particle = value[:-1], value[-1]
            if (particle in ('은', '는', '이', '가', '을', '를', '과', '와')
                    and particle_fits(base, particle)
                    and (_PREDICATE.match(text, match.end())
                         or base in spellings and re.match(r'[ \t]+\w', text[match.end():match.end()+30]))):
                value = base
        yield match.start(), value


def _person(value):
    return is_name(value, 'person') and not re.fullmatch(_ROLE, value)


# Some documents use a single space as the only separator. Do not
# generalize that to other fields or to arbitrary dates in the same line.
_BIRTH_FIELD = re.compile(
    r'(?<!\w)(?:생년월일|출생일|date[ \t]{1,4}of[ \t]{1,4}birth|birth[ \t]?date|dob)'
    r'(?:[ \t]{1,4}for[ \t]{1,4}(?:identity[ \t]{1,4})?verification[ \t]{0,4}[:：=][ \t]{0,4}|[ \t](?![ \t]))',
    re.I,
)


def _fields(text):
    for label in _BIRTH_FIELD.finditer(text):
        if found := _DATE.match(text, label.end()):
            yield from field_values('birth-date', found.start(), found[0], rule='field')
    for match in _FIELD.finditer(text):
        # An optional qualifier may precede a field ("Project Manager").
        words = match[1].split()
        for i in range(len(words)):
            label = ' '.join(words[i:])
            kind = field_kind(label)
            if kind is not None:
                break
        else:
            continue
        tail = _END_VALUE.match(text, match.end())
        if not tail:
            continue
        value = tail[0].rstrip()
        if kind in ('birth-date', 'employee', 'certificate', 'document'):
            token = (_DATE if kind == 'birth-date' else _SERIAL).match(value)
            if token and (kind != 'certificate' or any(c.isdigit() for c in token[0])):
                yield from field_values(kind, tail.start(), token[0].rstrip('.'), rule='field')
            elif kind == 'certificate':
                yield from field_values(kind, tail.start(), value, rule='field')
            continue
        if kind == 'identifier' or (kind == 'secret' and label.endswith('키')):
            if (re.fullmatch(r'[a-zA-Z0-9_.@~!#+=/&%-]{2,160}', value)
                    and (kind == 'identifier' or any(c.isdigit() for c in value))):
                yield from field_values(kind, tail.start(), value, rule='field')
            continue
        if kind == 'product':
            kind = 'system'
        if kind == 'number':
            number = re.match(r'[0-9][0-9 .-]{0,62}[0-9](?![\w-]|[ \t]*(?:개|건|명|회|자리|digits?\b))', value, re.I)
            if number:
                yield from field_values(kind, tail.start(), number[0], rule='field')
            continue
        if kind in ('network', 'database', 'schema', 'account', 'phone', 'ip'):
            yield from field_values(kind, tail.start(), value, rule='field')
            continue
        if kind not in ('organization', 'system', 'person'):
            continue
        value = re.split(r'[ \t]*[()]|[ \t]+\S+(?:부서|본부|팀|파트)(?:[ \t]|$)', value, maxsplit=1)[0].strip().rstrip('.。')
        if _PLACEHOLDER.fullmatch(value):
            continue
        if (label == '예금주' and re.fullmatch('[가-힣]{2,4}', value)
                and not value.endswith(('상점', '공방', '상사', '협회', '법인'))):
            kind = 'person'
        if kind == 'person':
            contact = _CONTACT.fullmatch(value)
            if contact and _person(contact[1]):
                value = contact[1]
            elif not _LATIN.fullmatch(value):
                continue
        elif not (re.fullmatch(_COMPANY, value) or _LATIN.fullmatch(value)
                  or re.fullmatch(r'[A-Za-z]{1,12}[가-힣]{2,24}|[가-힣]{2,24}[A-Za-z]{2,12}', value)):
            continue
        yield from field_values(kind, tail.start(), value, rule='field')


def _affiliates(text):
    for field in _PEER.finditer(text):
        offset = field.end()
        while match := _MEMBER.match(text, offset):
            value = match[1]
            if not match[2] and not field[0].rstrip().endswith((':', '：', '=')):
                value = re.sub(r'(?:과의|와의|과|와|의|에|은|는|를|을)$', '', value)
                if (field[0].rstrip().endswith('인') and len(value) >= 3
                        and '가' <= value[-2] <= '힣'
                        and value[-1] == ('이' if (ord(value[-2]) - ord('가')) % 28 else '가')
                        and re.match(r'[ \t]+\w', text[match.end(1):match.end(1)+40])):
                    value = value[:-1]
            if is_name(value, 'organization'):
                yield Value(match.start(1), match.start(1)+len(value), 'organization', rule='affiliation')
            if not match[2]:
                break
            offset = match.end()


def prose_values(text):
    """A weak sentence clue applies locally. A named field can teach repeats."""
    yield from _credentials(text)
    recipients = set()
    for hit in _fields(text):
        if hit.kind == 'person':
            recipients.add((hit.start, hit.end))
        yield hit
    for pattern in (_LETTER, _GREETING):
        for match in pattern.finditer(text):
            if not _person(match[2]):
                continue
            if (match[1] and len(match[1]) >= 3 and is_name(match[1], 'organization')
                    and not match[1].endswith(('팀', '부서', '실', '본부'))):
                yield Value(*match.span(1), 'organization', True, 'prose')
            recipients.add(match.span(2))
            yield Value(*match.span(2), 'person', True, 'prose')
    for match in _TITLE.finditer(text):
        if match.span(1) not in recipients and _person(match[1]):
            yield Value(*match.span(1), 'person', True, 'role')
    for kind, pattern in (('organization', _ORGANIZATION), ('system', _SYSTEM),
                          ('organization', _SUBJECT), ('person', _COORDINATOR)):
        for match in pattern.finditer(text):
            if is_name(match[1], kind) and not match[1].startswith(('The ', 'Each ', 'Our ')):
                yield Value(*match.span(1), kind, True, 'prose')
    stems = set()
    for start, value in _legal_names(text):
        stems.add(_LEGAL_FORM.sub('', value))
        yield Value(start, start + len(value), 'organization', rule='affiliation')
    for match in _LEGAL_EN.finditer(text):
        yield Value(*match.span(), 'organization', rule='affiliation')
    # A title can omit a legal suffix. Keep this a separate, local candidate
    # instead of connecting the two spellings or their translations.
    if stems:
        for match in _NUMBERED_TITLE.finditer(text):
            if match[1] in stems:
                yield Value(*match.span(1), 'organization', True, 'affiliation')
    for match in _EXPLICIT_NAME.finditer(text):
        kind = field_kind(match[1])
        if kind in ('organization', 'system') and is_name(match[2], kind):
            yield Value(*match.span(2), kind, rule='field')
    for match in _PARENS.finditer(text):
        if field_kind(match[1]) == 'system' and is_name(match[2], 'system'):
            yield Value(*match.span(2), 'system', rule='field')
    for pattern in (_ASSIGNED_ROLE, _LEAD_NAME, _TITLE_ALONE):
        for match in pattern.finditer(text):
            if _person(match[1]) and match.span(1) not in recipients:
                yield Value(*match.span(1), 'person', pattern is _TITLE_ALONE, 'role')
    for match in _HOLDER.finditer(text):
        if is_name(match[1], 'organization'):
            yield Value(*match.span(1), 'organization', rule='affiliation')
    yield from _affiliates(text)


def prose_spans(text):
    """Compatibility view of original, half-open offsets for name consumers."""
    seen = set()
    for hit in prose_values(text):
        if hit.kind not in ('person', 'organization', 'system'):
            continue
        span = (hit.start, hit.end, hit.kind)
        if span not in seen:
            seen.add(span)
            yield span
