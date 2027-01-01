"""Local, read-only name and date clues for the owner review."""

from collections import defaultdict
from datetime import date
import re
from typing import Literal

from ._copydesk.engine.copy_names import WIDTH, WORD, comparison, compound_edge, joined_name_spans, key, word_pattern
from .pseudonym_detection import _MD_FENCE, _markdown_fields
from .pseudonym_rules import _DATE, is_name

ClueKind = Literal['possible-name', 'possible-date']
Clue = tuple[int, int, ClueKind]


_SPACE = r'[ \t]'
_CONTACT_ITEM = re.compile(r'[^,;，；]{1,180}')
_KNAME = r'[가-힣]{2,4}?'
_LATIN = r"[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]{1,23}(?:['‐‑-][A-ZÀ-ÖØ-Þ]?[a-zà-öø-ÿ]{1,23}){0,2}"
_LATIN_FULL = rf"{_LATIN}(?:[ \t]{{1,8}}(?:[A-Z]\.[ \t]{{1,8}})?{_LATIN}){{1,2}}"
_PERSON = rf'(?:{_KNAME}|{_LATIN_FULL}|{_LATIN})'
_KTITLE = (r'(?:수석부장|대표이사|프로젝트[ \t]+관리자|PM|PL|팀장|부장|과장|대리|차장|실장|'
           r'부사장|사장|이사|주임|선임|매니저|교수|주무관|선생|엔지니어|연구원|전무|상무|본부장|'
           r'책임자|담당자?|대표자?|박사|원장)')
_ETITLE = r'(?:Mr\.?|Mrs\.?|Ms\.?|Dr\.?|Prof\.?|Professor|Director|Manager|Lead|Coordinator)'
_TITLE = rf'(?:{_KTITLE}|{_ETITLE})'
_SUFFIX = rf'(?:{_SPACE}{{1,8}}(?:{_TITLE})(?:님)?|{_SPACE}{{0,4}}(?:님|씨)(?![가-힣]))'
_PERSON_ITEM = re.compile(
    rf'(?:(?:{_TITLE}){_SPACE}{{1,8}})?(?P<name>{_PERSON}|{_LATIN},{_SPACE}+{_LATIN})'
    rf'(?:{_SUFFIX}|{_SPACE}*\({_TITLE}(?:님)?\))?'
)
_K_FULL = re.compile(r'[가-힣]{3,4}')
_K_SHORT = re.compile(_KNAME)
_LATIN_SINGLE = re.compile(_LATIN)
_ROLE_LABEL = re.compile(
    r'참석자(?:[ \t]+명단)?|참여자(?:[ \t]+명단)?|배석자|attendees?|participants?|'
    r'발주(?:사|처|기관)|공급사|수행사|법무법인|고용주|사용자[ \t]+회사|employer|law[ \t]+firm|'
    r'임대인|임차인|환자[ \t]*명|환자[ \t]+이름|보호자|추천인|피추천인|'
    r'직원[ \t]*명|신청인|수취인|성명|이름|담당자|대표자|'
    r'patient(?:[ \t]+name)?|guardian|employee(?:[ \t]+name)?|referr(?:er|al[ \t]+contact)|'
    r'recommender|tenant|landlord|(?:contact|full)[ \t]+name', re.I
)
_ROLES = re.compile(
    rf'(?<![\w.@/-])(?P<role>{_ROLE_LABEL.pattern})'
    r'(?!\w)(?:[ \t]{0,8}(?P<delimiter>[:=|])[ \t]{0,8}(?:\*\*[ \t]{0,4})?|'
    r'[ \t]{0,8}(?=\()|(?<=[가-힣])[ \t]{1,8})', re.I
)
_LIST_ROLES = frozenset(('참석자', '참석자 명단', '참여자', '참여자 명단', '배석자',
                         'attendee', 'attendees', 'participant', 'participants'))
_ORG_ROLES = frozenset(('발주사', '발주처', '발주기관', '공급사', '수행사', '법무법인',
                        '고용주', '사용자 회사', 'employer', 'law firm'))
_FIELD = re.compile(r'[^|;\n\r↵]{1,256}')
_LIST_SEP = re.compile(r'[，,、·]|[ \t]+(?:및|and|&)[ \t]+', re.I)
_SPEAKER = re.compile(
    rf'(?m)^[ \t]{{0,8}}(?:[-*>][ \t]{{1,4}})?'
    rf'(?:(?P<bracket>\[)?(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?(bracket)\])[ \t]{{1,8}})?(?:\*\*)?'
    rf'(?P<name>{_PERSON})(?:\*\*)?{_SPACE}{{0,4}}:(?:\*\*)?[ \t]{{1,8}}(?=[^/\s:])'
)
# Surnames are an extra signal for unlabelled Hangul speakers. Explicit roles
# and contact details do not require a surname from this set.
_K_SURNAMES = frozenset('강 고 곽 권 김 나 남 노 류 문 민 박 배 백 변 서 석 선 성 소 손 송 신 심 안 양 엄 여 오 우 유 윤 이 임 장 전 정 제 조 주 진 차 채 천 최 추 하 한 허 홍 황'.split())
_K_COMPOUND_SURNAMES = frozenset('남궁 독고 사공 서문 선우 제갈 황보'.split())
_K_DATE_HEADING = re.compile(r'(?:일자|일시|시각|날짜|기한)$')
_HEADING_TERMS = frozenset((
    '결론', '회의록', '안건', '소감', '진행자', '참고인', '발표자', '신청서', '인사말', '요약본', '정리',
    '목록', '날짜', '일자', '생년월일', '발급일', '체결일',
    'account', 'action', 'agenda', 'amount', 'application', 'available', 'budget', 'contact', 'current',
    'date', 'department', 'discussion', 'document', 'draft', 'employee', 'end', 'example', 'file',
    'followup', 'general', 'guide', 'history', 'information', 'item', 'location', 'meeting',
    'message', 'minutes', 'name', 'next', 'note', 'notes', 'number', 'overview', 'payment',
    'plan', 'policy', 'previous', 'project', 'record', 'reference', 'release', 'remaining',
    'report', 'result', 'review', 'schedule', 'section', 'security', 'status', 'steps',
    'summary', 'support', 'task', 'team', 'time', 'title', 'total', 'update', 'version',
))
_EMAIL = re.compile(r"[A-Za-z0-9][A-Za-z0-9.!#$%&'*+/=?^_{|}~-]{0,63}"
                    r'@[A-Za-z0-9][A-Za-z0-9.-]{0,190}\.[A-Za-z]{2,24}(?![\w@-])')
_PHONE = re.compile(r'(?:\+[0-9]{1,3}[ -]?)?(?:\([0-9]{2,4}\)[ -]?)?'
                    r'[0-9]{2,5}(?:[ .-][0-9]{2,5}){1,4}')
_DOTTED_ADDRESS = re.compile(r'[0-9]{1,3}(?:\.[0-9]{1,3}){3}')
_PARENS = re.compile(r'\([ \t]{0,8}(?P<inside>(?:[^()\n\r]|\([0-9]{1,4}\)){1,180})\)')
_DATE_LABEL = re.compile(r'(?:생년월일|생년|출생일|DOB|Date of Birth|Born)[ \t:]{1,8}', re.I)
_DATE_SUFFIX = re.compile(r'[ \t]{0,8}(?:생|출생)$')
_CONTACT_PERSON = re.compile(
    rf'(?<![\w.@/#-])(?P<prefix>{_TITLE}[ \t]{{1,8}})?(?P<name>{_PERSON})'
    rf'(?P<suffix>{_SUFFIX})?(?=[ \t]{{0,8}}\(|[ \t]{{1,8}}{_EMAIL.pattern})'
)
_SHORT_KOREAN = re.compile(
    rf'(?<![\w.@/-])(?P<name>{_KNAME})[ \t]{{0,4}}(?:님|씨)'
    r'(?=(?:께서|께는|께|에게|과|와|은|는|이|가|을|를|의|도|만)?(?!\w))'
)
_SHORT_LATIN = re.compile(
    rf'(?<![\w.@/-]){_ETITLE}[ \t]{{1,8}}(?P<name>{_LATIN})(?![\w.@/-]|[ \t]{{1,8}}{_LATIN})'
)
_SINGLE_HEADINGS = frozenset((
    'today', 'tomorrow', 'yesterday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday',
    'saturday', 'sunday', 'january', 'february', 'march', 'april', 'may', 'june', 'july',
    'august', 'september', 'october', 'november', 'december',
))


def _plausible(value):
    return is_name(value, 'organization') and not any(
        word.casefold().strip('.,') in _HEADING_TERMS for word in value.split()
    )


def _person(value, *, allow_single=False):
    if _K_SHORT.fullmatch(value):
        return is_name(value, 'person') and _plausible(value)
    return _plausible(value) and (allow_single or not _LATIN_SINGLE.fullmatch(value))


def _date_span(value):
    label = _DATE_LABEL.match(value)
    begin = label.end() if label else 0
    end = _DATE_SUFFIX.sub('', value).rstrip()
    token = end[begin:]
    if not _DATE.fullmatch(token):
        return None
    groups = re.findall(r'[0-9]+', token)
    if len(groups) == 1 and len(groups[0]) == 8:
        digits = groups[0]
        groups = [digits[:4], digits[4:6], digits[6:]]
    if len(groups) != 3:
        return None
    first, second, third = map(int, groups)
    choices = ((first, second, third),) if len(groups[0]) == 4 else (
        (third, first, second), (third, second, first))
    for choice in choices:
        try:
            date(*choice)
        except ValueError:
            continue
        return begin, len(end)
    return None


def _item(value, offset):
    stripped = value.strip(' \t*')
    if match := _PERSON_ITEM.fullmatch(stripped):
        if _person(match['name']):
            start, end = match.span('name')
            base = offset + len(value) - len(value.lstrip(' \t*'))
            yield base + start, base + end, 'possible-name'


def _roles(text):
    for hit in _ROLES.finditer(text):
        role = ' '.join(hit['role'].casefold().split())
        offset = hit.end()
        if wrapped := _PARENS.match(text, offset):
            raw = wrapped['inside']
            value = raw.strip()
            if role in _ORG_ROLES and value.casefold() not in ('기관', '회사', 'organization', 'company'):
                if is_name(value, 'organization') and len(value) <= 80:
                    start = wrapped.start('inside') + len(raw) - len(raw.lstrip())
                    yield start, start + len(value), 'possible-name'
                continue
            if role not in _ORG_ROLES:
                yield from _item(wrapped['inside'], wrapped.start('inside'))
                continue
            marker = re.match(r'[ \t]{0,8}[:=][ \t]{0,8}', text[wrapped.end():wrapped.end()+17])
            if not marker:
                continue
            offset = wrapped.end() + marker.end()
        field = _FIELD.match(text, offset)
        if not field:
            continue
        # A fragment cut by the work bound is not a complete name.
        if field.end() < len(text) and _FIELD.match(text, field.end()):
            continue
        if role in _ORG_ROLES:
            if not hit['delimiter'] and not wrapped:
                continue
            value = re.split(r'[,(;]', field[0], maxsplit=1)[0].strip(' \t*')
            if 2 <= len(value) <= 80 and is_name(value, 'organization') and _plausible(value):
                start = offset + len(field[0]) - len(field[0].lstrip(' \t*'))
                yield start, start + len(value), 'possible-name'
        elif role in _LIST_ROLES:
            begin = 0
            for separator in _LIST_SEP.finditer(field[0]):
                yield from _item(field[0][begin:separator.start()], offset + begin)
                begin = separator.end()
            yield from _item(field[0][begin:], offset + begin)
        else:
            value = re.split(r'[;(]', field[0], maxsplit=1)[0]
            # A comma can be part of Last, First or introduce another field.
            matches = tuple(_item(value, offset))
            yield from matches if matches else _item(value.split(',', 1)[0], offset)


def _contact_parts(parens):
    for item in _CONTACT_ITEM.finditer(parens['inside']):
        raw = item[0]
        value = raw.strip()
        if len(value) > 2 and value[0] == value[-1] == '\x60':
            value = value[1:-1].strip()
        if not value:
            continue
        if birthday := _date_span(value):
            start = parens.start('inside') + item.start() + raw.index(value)
            yield start + birthday[0], start + birthday[1]
        elif (_EMAIL.fullmatch(value) or not _DATE.fullmatch(value) and _PHONE.fullmatch(value)
              and not _DOTTED_ADDRESS.fullmatch(value)
              and 8 <= sum(c.isdigit() for c in value) <= 15):
            yield None


def _contacts(text):
    for hit in _CONTACT_PERSON.finditer(text):
        start, end = hit.span('name')
        title = hit['prefix'] or hit['suffix']
        if not _person(hit['name'], allow_single=bool(title)):
            continue
        tail = hit.end()
        space = re.match(r'[ \t]{0,8}', text[tail:tail+8])
        tail += space.end()
        if parens := _PARENS.match(text, tail):
            parts = tuple(_contact_parts(parens))
            if not parts:
                continue
            for birthday in parts:
                if birthday is not None:
                    yield *birthday, 'possible-date'
        else:
            # A separator between a byline and a contact is common in notes.
            if text[tail:tail+1] in ('·', '—'):
                tail += 1
                tail += re.match(r'[ \t]{0,8}', text[tail:tail+8]).end()
            if not _EMAIL.match(text, tail):
                continue
        yield start, end, 'possible-name'


def _shortenings(values):
    korean, latin = set(), set()
    for value in values:
        if _K_FULL.fullmatch(value) and _person(value):
            if len(value) == 4 and value[:2] in _K_COMPOUND_SURNAMES:
                korean.add(value[2:])
            elif value[0] in _K_SURNAMES:
                korean.add(value[1:])
        elif _person(value) and re.fullmatch(_LATIN_FULL, value):
            latin.update(word for word in value.split() if _LATIN_SINGLE.fullmatch(word)
                         and len(word) >= 3 and word.casefold() not in _HEADING_TERMS)
    return korean, latin


def _speaker_names(text, only=None, *, markdown=False):
    for hit in _SPEAKER.finditer(text):
        value = hit['name']
        # A wrapped role can resemble a speaker in the raw Markdown.
        if (only is not None and value not in only or _ROLES.match(text, hit.start('name'))
                or markdown and _ROLE_LABEL.fullmatch(value)):
            continue
        if _person(value, allow_single=True):
            yield hit


# These cues suggest a spelling for review; neither registers a name.
_EN_WORD = r"(?:[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]{1,23}|[A-ZÀ-ÖØ-Þ](?=['-]))(?:['‐‑-][A-ZÀ-ÖØ-Þ]?[a-zà-öø-ÿ]{1,23}){0,2}"
_EN_ORG_ENDINGS = frozenset((
    'agency', 'association', 'bank', 'bureau', 'center', 'centre', 'circuit', 'club', 'collective',
    'company', 'cooperative', 'corporation', 'council', 'foundation', 'fund', 'group', 'guild',
    'holdings', 'inc', 'institute', 'laboratory', 'library', 'limited', 'llc', 'llp', 'ltd',
    'network', 'partners', 'plc', 'press', 'school', 'screens', 'services', 'society', 'studio',
    'systems', 'trust', 'union', 'university', 'works',
))
_EN_ORG_WORD = rf"(?:{_EN_WORD}|INC|LLC|LLP|LTD|PLC)"
_EN_PART = re.compile(_EN_ORG_WORD)
_EN_CAPS_PART = re.compile(r'[A-Z]{2,12}')
_EN_CAPS_PHRASE = re.compile(
    r"(?<![\w.@/#'‐‑-])[A-Z]{2,12}(?:[ \t]{1,8}[A-Z]{2,12})+(?![\w@/#'‐‑-])")
_EN_ROLE_FIELD = re.compile(
    rf'(?<![\w.@/#-])(?i:CEO|CFO|COO|CTO|CIO|chief[ \t]+executive(?:[ \t]+officer)?|'
    rf'chief[ \t]+(?:financial|operating|technology|information)[ \t]+officer|'
    rf'(?:managing|executive)[ \t]+director|(?:program|project)[ \t]+manager)'
    rf'(?:[ \t]*(?:\*\*)?[ \t]*:[ \t]*(?:\*\*)?[ \t]*|[ \t]+(?i:is)[ \t]+)'
    rf'(?P<name>{_LATIN_FULL})'
    rf'(?:\*\*)?(?=[ \t]*(?:[,;|()\r\n]|\.(?!\w)|$))')
_EN_PHRASE = re.compile(rf"(?<![\w.@/#'‐‑-]){_EN_ORG_WORD}(?:[ \t]{{1,8}}{_EN_ORG_WORD})+(?![\w@/#'‐‑-])")
_EN_TITLE = re.compile(rf',[ \t]{{1,8}}(?P<title>{_EN_WORD}(?:[ \t]{{1,8}}(?:{_EN_WORD}|of|for|and|the)){{0,6}})\b')
_EN_ROLES = frozenset((
    'accountant', 'administrator', 'adviser', 'advisor', 'analyst', 'architect', 'assistant',
    'attorney', 'auditor', 'chair', 'chief', 'clerk', 'consultant', 'controller', 'coordinator',
    'counsel', 'custodian', 'designer', 'director', 'editor', 'engineer', 'executive', 'head',
    'inspector', 'lead', 'librarian', 'manager', 'officer', 'operator', 'owner', 'partner',
    'planner', 'president', 'registrar', 'representative', 'specialist', 'steward', 'supervisor',
    'technician', 'treasurer', 'writer',
))
_EN_LEADING = frozenset(('ask', 'by', 'call', 'consult', 'contact', 'dear', 'email', 'for', 'from',
                         'invite', 'meet', 'notify', 'please', 'reach', 'see', 'send', 'the', 'to', 'with'))
_EN_ROLE_MAIL = frozenset(('accounts', 'billing', 'contact', 'desk', 'hello', 'help', 'info',
                           'mail', 'noreply', 'payments', 'sales', 'service', 'support', 'team'))
_EN_MAIL_HOSTS = frozenset(('example', 'fastmail', 'gmail', 'googlemail', 'hotmail', 'icloud', 'live',
                            'msn', 'outlook', 'proton', 'protonmail', 'yahoo', 'ymail', 'zoho'))
_EN_MARKUP = re.compile(
    r'`+[^`\r\n]+`+|(?<=\]\()[^\r\n)]{1,2048}|(?:https?|sftp)://[^\s<>]+',
    re.I
)


def _english_name_view(text, kind):
    # Never seed candidates from a code sample or match through markup.
    if kind == 'md':
        lines = []
        fence = ''
        for line in text.splitlines(keepends=True):
            marker = _MD_FENCE.match(line)
            if fence or marker:
                lines.append(re.sub(r'[^\r\n]', ' ', line))
                if not fence:
                    fence = marker[1]
                elif marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                    fence = ''
            else:
                lines.append(line)
        text = ''.join(lines)
    return _EN_MARKUP.sub(lambda hit: ' ' * len(hit[0]), text)


def _english_mail_keys(text):
    people, organizations = set(), set()
    for hit in _EMAIL.finditer(text):
        local, domain = hit[0].casefold().rsplit('@', 1)
        parts = tuple(re.split('[._-]', local.split('+', 1)[0]))
        if 2 <= len(parts) <= 3 and all(part.isalpha() and part not in _EN_ROLE_MAIL for part in parts):
            people.add(parts)
        # Use the site's label rather than arbitrary mail or routing subdomains.
        labels = domain.split('.')
        if len(labels) >= 3 and (labels[-2] == 'example' or len(labels[-1]) == len(labels[-2]) == 2):
            host = labels[-3]
        else:
            host = labels[-2]
        host = host.replace('-', '')
        if len(host) >= 5 and host.isalpha() and host not in _EN_MAIL_HOSTS:
            organizations.add(host)
    return people, organizations


def english_name_clues(original, *, kind='txt', chat_names=False):
    """Yield exact text spans and use the cue only to choose an alias category."""
    if kind not in ('txt', 'md'):
        return
    source = original.translate(WIDTH)
    if ',' not in source and '@' not in source and not _EN_ROLE_FIELD.search(source):
        return
    text = _english_name_view(source, kind)
    people, domains = _english_mail_keys(text)
    organizations = {domain for domain in domains if len(domain) >= 6}
    names = {}
    for field in _EN_ROLE_FIELD.finditer(text):
        start, end = field.span('name')
        value = text[start:end]
        words = value.casefold().split()
        if (value == source[start:end] and _person(value) and words[0] not in _EN_LEADING
                and not all(word in _EN_ROLES or word == 'acting' for word in words)):
            names.setdefault(key(value), set()).add('person')
    if domains:
        for phrase in _EN_CAPS_PHRASE.finditer(text):
            words = tuple(_EN_CAPS_PART.finditer(text, *phrase.span()))
            for index, word in enumerate(words):
                for last in words[index+1:index+6]:
                    value = text[word.start():last.end()]
                    if (''.join(value.lower().split()) in domains and _plausible(value)
                            and value == source[word.start():last.end()]):
                        names.setdefault(key(value), set()).add('organization')
    for phrase in _EN_PHRASE.finditer(text):
        words = tuple(_EN_PART.finditer(text, *phrase.span()))
        values = tuple(word[0].casefold() for word in words)
        title = _EN_TITLE.match(text, phrase.end())
        title_head = re.split(r'[ \t]+(?:of|for)[ \t]+', title['title'], maxsplit=1)[0] if title else ''
        titled = bool(title_head and title_head.split()[-1].casefold() in _EN_ROLES)
        for index, word in enumerate(words):
            if values[index] in _EN_LEADING:
                continue
            tail = values[index:index + 6]
            if len(values) - index <= 6 and organizations:
                full = ''.join(tail).replace('-', '')
                company = full in organizations or (
                    tail[-1] in _EN_ORG_ENDINGS and any(''.join(tail[:n]).replace('-', '') in organizations
                                                       for n in range(1, len(tail))))
            else:
                company = False
            for size in range(2, min(6, len(tail)) + 1):
                last = index + size == len(values)
                person = (tail[:size] in people or
                          (titled and last and size <= 3 and all(term in _EN_LEADING for term in values[:index])))
                organization = last and company
                if not person and not organization:
                    continue
                end = words[index + size - 1].end()
                value = text[word.start():end]
                if value != source[word.start():end] or not _plausible(value):
                    continue
                kinds = names.setdefault(key(value), set())
                if person:
                    kinds.add('person')
                if organization:
                    kinds.add('organization')
    if not names:
        return
    view, offsets = comparison(text)
    from ._copydesk.engine.copy_names import EXTRA_PARTICLES
    pattern = word_pattern(names, extra_particles=EXTRA_PARTICLES if chat_names else ())
    for hit in pattern.finditer(view):
        kinds = names[hit[0]]
        if hit.start() not in offsets or hit.end() not in offsets or len(kinds) != 1:
            continue
        start, end = offsets[hit.start()], offsets[hit.end()]
        raw = source[start:end]
        if raw == text[start:end] and '\n' not in raw and '\r' not in raw:
            yield start, end, next(iter(kinds))


def _ordered(text, found):
    return tuple(sorted((first, last, kind) for first, last, kind in set(found)
                        if not compound_edge(text, first, last)))


def full_name_spelling(value):
    """Use the same spelling constraints for speakers and manually registered names."""
    korean = (_K_FULL.fullmatch(value) and not _K_DATE_HEADING.search(value)
              and (len(value) == 3 and value[0] in _K_SURNAMES
                   or len(value) == 4 and value[:2] in _K_COMPOUND_SURNAMES))
    return bool(korean or re.fullmatch(_LATIN_FULL, value))


def base_name_clues(original: str, *, kind='txt') -> tuple[Clue, ...]:
    """Find clues whose locations do not depend on editing decisions."""
    # Width folding preserves Python positions. Candidate windows are
    # bounded without truncating the scan of the Document's allowed input.
    text = original.translate(WIDTH)
    markdown = kind == 'md'
    view = _markdown_fields(original) if markdown else original
    fields = text if view == original else view.translate(WIDTH)
    # Skip any value that would join text across a Markdown delimiter.
    found = {(i, j, clue_kind) for i, j, clue_kind in _roles(fields)
             if fields is text or text[i:j] == fields[i:j]}
    found.update(_contacts(text))
    found.update((i, j, 'possible-name') for i, j, _ in english_name_clues(original, kind=kind, chat_names=True))
    for hit in _speaker_names(text, markdown=markdown):
        if full_name_spelling(hit['name']):
            found.add((*hit.span('name'), 'possible-name'))
    return _ordered(text, found)



_ORG_ABBREVIATION = re.compile(
    r'\([ \t]{0,4}(?:(?P<explicit>이하|약칭|(?i:hereafter|abbrev\.?))[ \t:]{1,8})?'
    r'(?P<quote>["“\x27])?(?P<short>[A-Z]{2,10}|[가-힣]{2,10}?)'
    r'(?(quote)["”\x27])(?:[ \t]?(?:이)?라[ \t]?(?:한다|함|합니다|칭한다|칭함|칭합니다|부른다))?[ \t]{0,4}\)')
_ORG_WORD = re.compile(r'[A-Za-zÀ-ÖØ-öø-ÿ가-힣][\w&.\x27-]*')
_ORG_CONNECTORS = frozenset(('and', 'for', 'in', 'of', 'the'))
_FORMAL_ORG_ENDINGS = _EN_ORG_ENDINGS | {
    'authority', 'commission', 'committee', 'federation', 'lab', 'labs', 'ministry', 'office',
}
_K_ORG_END = re.compile(
    r'(?:공사|공단|협회|연합회|협의회|위원회|재단|연구소|연구원|진흥원|개발원|지원원|'
    r'센터|학교|병원|은행|회사|파트너스)$')
_GENERIC_ORG_SHORT = frozenset(('당사', '본원', '본사', '기관', '회사', '법인', '발주처'))


def _formal_name(view, opening, short, explicit):
    """Recognize a local name ending immediately before its declaration."""
    start = max(0, opening - 256)
    before = view[start:opening].rstrip(' \t')
    stop = len(before)
    words = []
    for word in reversed(tuple(_ORG_WORD.finditer(before))[-8:]):
        if before[word.end():stop].strip(' \t'):
            break
        stop = word.start()
        first = start + stop
        if first and (view[first-1].isalnum() or view[first-1] in '_@/#.'):
            break
        words.insert(0, word[0].rstrip('.'))
        clause = before[:stop].rstrip(' \t')
        introduced = explicit and (not clause or clause[-1] in '\r\n:;|,=')
        if _K_ORG_END.search(words[-1]) and all(w.isalpha() and not w.isascii() for w in words):
            full = ''.join(words)
            initials = iter(full)
            if short != full and short[0] == full[0] and all(c in initials for c in short):
                return first, start + len(before)
            if introduced and short.isascii() and not _K_ORG_END.fullmatch(full):
                return first, start + len(before)
        elif len(words) >= 2 and words[-1].casefold() in _FORMAL_ORG_ENDINGS:
            if words[0].casefold() in _EN_LEADING or words[0] in _ORG_CONNECTORS:
                continue
            if all(_EN_PART.fullmatch(w) or _EN_CAPS_PART.fullmatch(w) or w in _ORG_CONNECTORS for w in words):
                initials = ''.join(w[0].upper() for w in words if w not in _ORG_CONNECTORS)
                if initials == short or introduced and short.isascii():
                    return first, start + len(before)
    return None


def _organization_forms(doc, text):
    changed = {(edit.start, edit.end) for edit in doc.edits if edit.kind != 'disclosed'}
    if not changed or '(' not in text:
        return
    forms = getattr(doc, '_organization_form_locations', None)
    if forms is None:
        view = _english_name_view(text, doc.kind)
        forms = []
        for match in _ORG_ABBREVIATION.finditer(view):
            short = match['short']
            if short in _GENERIC_ORG_SHORT:
                continue
            full = _formal_name(view, match.start(), short, match['explicit'])
            if full and '(' not in text[slice(*full)]:
                forms.append((full, match.span('short')))
        doc._organization_form_locations = tuple(forms)
    if not forms:
        return

    def spelling(pair):
        return text[slice(*pair)]

    changed_values = {spelling(pair) for pair in changed}
    long_forms = defaultdict(set)
    short_forms = defaultdict(set)
    for full, short in forms:
        long_forms[spelling(short)].add(spelling(full))
        short_forms[spelling(full)].add(spelling(short))

    find = set()
    for full, short in forms:
        name, abbreviation = spelling(full), spelling(short)
        unique = len(long_forms[abbreviation]) == len(short_forms[name]) == 1
        pair = (full in changed, short in changed)
        if pair[0] != pair[1]:
            yield *(short if pair[0] else full), 'possible-name'
        if unique and (name in changed_values) != (abbreviation in changed_values):
            find.add(abbreviation if name in changed_values else name)
    if find:
        view = _english_name_view(text, doc.kind)
        view = _EMAIL.sub(lambda hit: ' ' * len(hit[0]), view)
        # Particle matching uses decomposed Hangul. Keep English initials
        # case-sensitive and return positions in the original text.
        korean = {term for term in find if re.fullmatch(r'[가-힣]+', term)}
        if find - korean:
            for hit in word_pattern(find - korean).finditer(view):
                yield *hit.span(), 'possible-name'
        if korean:
            folded, offsets = comparison(view)
            for hit in word_pattern({key(term) for term in korean}).finditer(folded):
                if hit.start() in offsets and hit.end() in offsets:
                    yield offsets[hit.start()], offsets[hit.end()], 'possible-name'


def attached_name_spans(source, originals):
    """Keep source order so occupied fields can be skipped in one pass."""
    originals = tuple(originals)
    yield from sorted(set(_hangul_spans(source, originals)).union(joined_name_spans(source, originals)))


def _hangul_spans(source, originals):
    """Flag a known prefix before Hangul without treating it as a word boundary."""
    if not re.search(r'[가-힣ᄀ-ᄒ]', source):
        return
    from ._copydesk.engine.copy_names import KNOWN_END, TITLE_END, takes_title
    names = {key(name) for name in originals if name and name[-1].isalpha()
             and '\n' not in name and '\r' not in name}
    if not names:
        return
    # Match the longest spelling before testing the next syllable. Otherwise
    # a known full name could also turn its shorter prefix into a new alert.
    terms = '|'.join(map(re.escape, sorted(names, key=len, reverse=True)))
    view, offsets = comparison(source)
    for hit in re.finditer(rf'(?<!{WORD})(?:{terms})', view):
        left, right = hit.span()
        # Known endings already follow the ordinary name and repeat rules.
        if (not _HANGUL_START.match(view, right) or KNOWN_END.match(view, right)
                or (takes_title(hit[0]) and TITLE_END.match(view, right))
                or left not in offsets or right not in offsets or compound_edge(view, left, right)):
            continue
        start, end = offsets[left], offsets[right]
        if '\n' not in source[start:end] and '\r' not in source[start:end]:
            yield start, end


# comparison() decomposes a syllable into a leading consonant and vowel.
_HANGUL_START = re.compile(r'[\u1100-\u1112][\u1161-\u1175]')


def name_clues(doc, *, static: tuple[Clue, ...] | None = None) -> tuple[Clue, ...]:
    """Return unique Python offsets into a Document's original text."""
    if static is None:
        static = base_name_clues(doc.original, kind=doc.kind)
    known = {value.translate(WIDTH) for value in doc.mapping.values()}
    korean, latin = _shortenings(known)
    latin.update(value for value in known if _LATIN_SINGLE.fullmatch(value))
    text = doc.original.translate(WIDTH)
    related = tuple(_organization_forms(doc, text))
    attached = tuple(attached_name_spans(doc.original, doc.mapping.values()))
    if not korean and not latin and not related and not attached:
        return static
    found = set(static)
    found.update(related)
    if latin:
        speaker_names = {value for value in latin if value.casefold() not in _SINGLE_HEADINGS}
        if speaker_names:
            found.update((*hit.span('name'), 'possible-name')
                         for hit in _speaker_names(text, speaker_names, markdown=doc.kind == 'md'))
    for pattern, variants in ((_SHORT_KOREAN, korean), (_SHORT_LATIN, latin)):
        if variants:
            found.update((*hit.span('name'), 'possible-name') for hit in pattern.finditer(text)
                         if hit['name'] in variants and _person(hit['name'], allow_single=True))
    # Compound edges exclude guesses, but an explicit registration still
    # needs a visible review location even when it cannot be auto-edited.
    ordered = set(_ordered(text, found))
    ordered.update((i, j, 'possible-name') for i, j in attached)
    return tuple(sorted(ordered))
