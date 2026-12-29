"""Pointers for local review of text that still has no edit.

The caller blanks resolved ranges with spaces of the same length. Each result
points into that original text, never a normalized copy or a UI string. These
clues are not a basis for editing, clearing a mask or approving the copy.
"""
from collections.abc import Iterator
from heapq import merge
import re

from ._copydesk.engine.copy_names import WIDTH
from .pseudonym_rules import field_kind


# Keep assignments separate from the broad shape scan. A value next to a
# sensitive label can be a short word with no digits or symbols at all.
_FIELD_NAME = re.compile(
    r'(?<!\w)(?:(?P<sensitive>(?:api|client|signing|access|private)[ _-]?(?:key|secret|token)|'
    r'api[ _-]?(?:key|키)[ _-]?(?:prefix|접두사|프리픽스)|api[ ]?키|'
    r'jwt(?:[ _-]?(?:secret|시크릿|token|토큰|invalid|failure|failed|실패))?|'
    r'password|passwd|secret|key|token|bearer|signature|otp|인증[ ]?(?:키|코드|번호)|접근[ ]?(?:키|토큰)|'
    r'비밀[ ]?(?:값|키|번호)|암호|시크릿|토큰|계좌[ ]?번호|카드[ ]?번호)|'
    r'(?P<identifier>account(?:[ _-]?(?:id|number|name))?|user[ _-]?(?:name|id)|login|uid|gid|'
    r'계정(?:[ ]?(?:명|번호|id))?|사용자[ ]?(?:명|id)|사번|아이디|등록[ ]?번호)|'
    r'(?P<context>발주(?:기관명?|처|사)|제안사|수행사|기관명|회사명|소속|담당자|'
    r'client|supplier|vendor|company|organi[sz]ation|contact))', re.I)
_FIELD = re.compile(_FIELD_NAME.pattern +
    r'(?:["\x27\x60”]?[ \t]{0,3}[:=|][ \t]{0,3}|(?<=bearer)[ \t]{1,3})'
    r'["\x27\x60“]?(?P<value>[^\s|,;"\x27\x60“”<>()\[\]{}]+)', re.I)
_EMPTY = frozenset((
    'id', 'item', 'name', 'value', 'type', 'status', 'description', 'role', 'policy',
    'password', 'secret', 'token', 'username', 'account', 'required', 'optional', 'unknown',
    'department', 'email', 'phone', 'team', 'permission', 'host', 'assigned',
    'none', 'null', 'true', 'false', 'example', 'tbd', 'n/a', '이름', '성명', '번호', '항목',
    '내용', '값', '비고', '용도', '유형', '구분', '종류', '정책', '설명', '예시', '상태', '일시',
    '미정', '미지정', '미기재', '미확정', '해당없음', '없음', '필수', '선택', '담당자', '연락처',
    '팀', '담당', '검토중', '기관명', '회사명', '비밀번호', '아이디', '계정', '사용자', '부서', '사용자명', '계정명',
))
# Technical clues never extend across whitespace.
_ATOM = re.compile(
    r'(?:[a-zA-Z][a-zA-Z0-9+.-]{0,12}:[/\\]|[~.]?[/\\])[\w./\\?&=:@+%$#!~-]+'
    r'|[a-zA-Z0-9_.+@$#!%*~?/\\-]{4,}(?:={1,2}(?!\w))?')
_LETTER = re.compile(r'[a-zA-Z]')
_DIGIT = re.compile(r'\d')
_PATH = re.compile(r'^(?:[a-zA-Z][a-zA-Z0-9+.-]{0,12}:)?(?:[~.]|\.\.)?[/\\]|\w[/\\][\w.]')
_STANDARD = re.compile(
    r'(?:(?:utf|iso|iec|rfc|sha|aes|rsa|hmac|md|ipv?|http[s]?|tls|ssl|ssh|oauth|saml|'
    r'html|xml|base|x|arm|amd|win|jdk|java|python)[-_./]?v?\d+(?:[._-]\d+)*|'
    r'(?:tcp|udp|http[s]?)[/_-]\d{1,5}|\d{1,5}/(?:tcp|udp)|'
    r'(?:sec|req|nfr|fr|sfr|per|ser|ter|qur|cor|pmr|psr|ecr|inr|dar|cve)[-_]\d+(?:-\d+)?|'
    r'#[a-f0-9]{6}(?:[a-f0-9]{2})?|(?:utc|gmt)[+-]\d{2,4}|'
    r'v?\d+(?:\.\d+){1,2}|v\d+|(?:19|20)\d{2}-(?:19|20)\d{2}|'
    r'(?:19|20)\d{2}[-./]?(?:0[1-9]|1[0-2])[-./]?(?:0[1-9]|[12]\d|3[01])|'
    r'\d+(?:\.\d+)?(?:ms|[kmgt]?i?b(?:ps)?|[kmgt]?hz|[kmgt]?bps|px|dpi|rpm|tps|rps)|'
    r'ci/cd|tcp/ip|i/o|iso/iec|and/or|n/a|read/write|input/output|client/server|server/client|'
    r'ui/ux|ux/ui|api/sdk|sdk/api|http/https|https/http|'
    r'role[_-](?:name|id|admin|user|anonymous|viewer|editor)|'
    r'(?:table|column|schema|db|database)[_-]name|information_schema|pg_catalog|'
    r'(?:20|21)/ftp|22/ssh|25/smtp|53/dns|80/http|110/pop3|123/ntp|143/imap|'
    r'389/ldap|443/https|465/smtp|587/smtp|636/ldaps|993/imaps|995/pop3s|'
    r'(?:api|jwt|access|refresh|secret|private|public|foreign|primary|client)[_-](?:key|secret|token|id)|'
    r'(?:user|account)[_-](?:name|id)|(?:api|access|secret)[_-]key[_-]prefix)', re.I)
_UNIT = re.compile(
    r'[ \t]{0,3}(?:건|명|개|회|원|만원|억원|시간|분|초|일|개월|년|자|자리|행|줄|쪽|바이트|'
    r'(?:records?|items?|tickets?|requests?|users?|times?|hours?|seconds?|bytes?|digits?|characters?|'
    r'krw|usd|[kmgt]?i?b(?:ps)?|[kmgt]?hz)\b)', re.I)
_QUANTITY = re.compile(r'(?<!\w)(?:금액|단가|예산|합계|건수|수량|amount|count|usd|krw)'
                       r'[ \t]{0,3}[:=]?[ \t]{0,3}$', re.I)
_NUMERIC = re.compile(r'\+?\d+(?:[-.]\d+)*')
_FILE_SECRET = re.compile(r'\.(?:pem|pfx|p12|key|kdbx|env)$', re.I)
_SECRET_CHARS = re.compile(r'[!@#$%*?=]')
_COMPOUND = re.compile(r'[a-zA-Z][a-zA-Z0-9]*_[a-zA-Z0-9_]*[a-zA-Z0-9]')
_SECRET_WORD = re.compile(r'(?:^|[-_./])(?:secret|token|password|passwd|apikey|credential)s?(?:[-_./]|$)', re.I)
_PRIORITY = {'context': 0, 'identifier': 1, 'sensitive': 2}


# Review technical formats that can survive a *partial* edit, including an
# already-hidden tenant between a resource prefix and its object path.
_TECHNICAL = re.compile(
    r'(?<![a-f0-9:])(?:[a-f0-9]{2}:){5}[a-f0-9]{2}(?![a-f0-9:])'
    r'|(?<!\w)arn:[a-z][a-z0-9-]*:[a-z][a-z0-9-]*:[a-z0-9-]*:[a-z0-9-]*'
    r'|(?<![\w-])[a-z][a-z0-9]{1,62}-(?:prd|prod|uat|qa|stg|test|dev|stage|internal|priv|corp)-[a-z][a-z0-9-]{1,62}(?![\w-])'
    r'|(?<!\w)(?!(?:11211|27017)/tcp\b)[1-9][0-9]{4}/(?:tcp|udp)\b'
    r'|(?<!\w)[^\W\d_]{2,48}-[a-z]{1,10}-[0-9]{2,16}\b', re.I)


def _technical(text):
    for match in _TECHNICAL.finditer(text):
        yield match.start(), match.end(), 'identifier'


# Join digit groups only in contact fields or for an isolated international
# number. A pair of blanks may stand for an edit. Never bridge them, a row
# break or a table boundary. Leave ambiguous shapes to the existing scans.
_PHONE = re.compile(
    r'(?:(?<![\w./@-])(?:tel(?:ephone|\.)?|phone|mobile|fax|contact|call(?: (?:us|me))?(?: at)?|'
    r'전화|휴대폰|휴대전화|연락처|팩스)(?: (?:number|no\.?)| ?번호)?'
    r'(?:[ \t]{0,3}[:=|][ \t]{0,3}| )|(?:^|(?<=[\r\n;,]))[ \t]{0,3}(?=\(?\+))'
    r'(?P<value>(?:(?:\+[1-9][0-9]{0,2}|\(\+[1-9][0-9]{0,2}\))(?:[ \xa0-]|(?=\()))?'
    r'(?:\([0-9]{1,4}\)[ \xa0-]?)?[0-9]{1,8}(?:[ \xa0-][0-9]{1,8}){0,5})'
    r'(?![ \xa0,][0-9])(?=[ \t\r\n|,;)"\x27\]]|[.。](?!\w)|\Z)', re.I)
_THOUSANDS = re.compile(r'\+?[0-9]{1,3}(?:[ \xa0][0-9]{3}){2,4}')
_EXTRA_NUMBER = re.compile(r'[0-9]{4}[ \xa0][0-9]{1,3}$')


_EXTENSION = re.compile(r' (?:\((?:내선|ext\.?) ?[0-9]{1,6}\)|(?:내선|x|ext\.?|extension) ?[0-9]{1,6})(?!\w)', re.I)


def _phones(text):
    for match in _PHONE.finditer(text):
        value = match['value']
        start, end = match.span('value')
        digits = ''.join(_DIGIT.findall(value))
        if (not 8 <= len(digits) <= 15 or _UNIT.match(text, end)
                or _THOUSANDS.fullmatch(value) or _EXTRA_NUMBER.search(value)):
            continue
        # Reuse the standard date check for YMD, MDY and DMY.
        if any(_STANDARD.fullmatch(v) for v in
               (digits[:8], digits[4:8] + digits[:4], digits[4:8] + digits[2:4] + digits[:2])):
            continue
        extension = _EXTENSION.match(text, end)
        yield start, extension.end() if extension else end, 'identifier'


# In prose a parenthesized area code or extension is a useful signal.
# A dotted triple by itself might be a version. Require a contact cue.
_REGIONAL = re.compile(
    r'(?<![\w./@+-])(?P<digits>\([2-9][0-9]{2}\)[ \xa0]?[2-9][0-9]{2}[ \xa0-][0-9]{4}'
    r'|[2-9][0-9]{2}(?P<sep>[.-])[2-9][0-9]{2}(?P=sep)[0-9]{4})'
    r'(?=[ \t\r\n|,;)"\x27\]]|[.。](?!\w)|\Z)', re.I)
_CONTACT_CUE = re.compile(r'(?<!\w)(?:tel\.?|phone|mobile|fax|call|contact|reach|on|at|전화|연락처|휴대폰)[:=]? $', re.I)


def _regional_numbers(text):
    for match in _REGIONAL.finditer(text):
        start, end = match.span()
        extension = _EXTENSION.match(text, end)
        if (match['digits'].startswith('(') or extension
                or _CONTACT_CUE.search(text, max(0, start-16), start)):
            if not _UNIT.match(text, end):
                yield start, extension.end() if extension else end, 'identifier'


# The blanked view cannot distinguish an edit from a run of spaces.
# Only single spaces can join words. Require a field boundary instead of
# treating the length limit or the start of ordinary prose as a delimiter.
_NAME_WORD = re.compile(r'[가-힣]{1,32}|[A-Z][A-Za-z]{0,31}|(?P<join>and|of|the|for|in|at|&)')
_VALUE_END = re.compile(r' ?(?:[\r\n\t|,;"\x60“”<>()\[\]{}]|\Z)|  |[.\x27。](?!\w)| (?i:bearer)[ \t]')
_NEXT_FIELD = re.compile(r' ([\w-]{1,32}(?: [\w-]{1,32}){0,3})[ \t]{0,3}[:=]')
_CLAUSE = re.compile(r'[가-힣](?:니다|세요|시오|한다|된다|했다|해야|[을를])\Z')


def _next_field(text, pos):
    label = _NEXT_FIELD.match(text, pos)
    if not label:
        return False
    # A value already masked by the editor leaves only its label.
    key = label[1]
    first, _, last = key.rpartition(' ')
    return bool(_FIELD_NAME.fullmatch(key) or field_kind(key) or
                (_FIELD_NAME.fullmatch(first) and field_kind(last)))


def _organization_end(text, start, end):
    """Extend a complete, short organization hint. Keep the first clue if ambiguous."""
    pos = start
    for index in range(6):
        word = _NAME_WORD.match(text, pos)
        if not word or word[0].casefold() in _EMPTY or _CLAUSE.search(word[0]):
            break
        if not index and (word['join'] or word.end() != end):
            break
        pos = word.end()
        if _VALUE_END.match(text, pos) or _next_field(text, pos):
            if index and not word['join']:
                return pos
            break
        if text[pos:pos+1] != ' ':
            break
        pos += 1
    return end


def _fields(text):
    for match in _FIELD.finditer(text):
        raw = match['value'].rstrip('.,。:')
        if not raw or not any(c.isalnum() for c in raw) or raw.casefold() in _EMPTY:
            continue
        i = match.start('value')
        if not match['sensitive'] and raw.isdecimal() and _UNIT.match(text, i + len(raw)):
            continue
        if match['sensitive']:
            kind = 'sensitive'
        else:
            kind = 'identifier' if match['identifier'] else 'context'
        end = i + len(raw)
        if kind == 'context' and match['context'].casefold() not in ('contact', '담당자'):
            end = _organization_end(text, i, end)
        yield i, end, kind


# A project title, employer in a contact row or bank office can use a
# different spelling from a legal name elsewhere. Flag the visible text
# only. Do not infer an identity from a shared prefix.
_TITLE_WORDS = r'[A-Z][A-Za-z]{0,30}(?: [A-Z][A-Za-z]{0,30}){0,3}?'
_PROJECT_CLIENT = re.compile(
    r'^[ \t]{0,12}(?:#{1,6} )?(?:[0-9]{1,3}[.)]|[-*•])[ \t]{1,3}'
    r'(?P<name>[가-힣A-Za-z]{2,32}(?:그룹|홀딩스|재단|연구원)|'
    + _TITLE_WORDS + r' (?:Group|Holdings|Foundation|Institute))'
    r'(?= [^|\n\r]{1,240}\r?\n[ \t]{0,12}(?:[-*•◦▪○][ \t]{0,3})?'
    r'(?:발주처|발주기관|발주사|고객사|(?i:client|customer|buyer|contracting authority))[ \t]{0,3}[:=])', re.M)
_CONTACT_ORG = re.compile(
    r'(?<!\w)(?:총괄|담당자?|책임자?|연락처|협력사|'
    r'(?i:lead|manager|contact|coordinator|representative|partner|vendor)) ?'
    r'\((?P<name>[가-힣]{3,32}|' + _TITLE_WORDS + r')\)[ \t]{0,3}[:=]'
    r'(?=[^|\r\n]{0,128}?(?:휴대폰|휴대전화|전화(?:번호)?|연락처|이메일|'
    r'(?i:\b(?:phone|tel\.?|mobile|e-?mail)))[ \t]{0,3}[:=])')
_BANK_NAME = r'(?:[가-힣A-Za-z]{1,32}은행|' + _TITLE_WORDS + r' Bank|Bank)(?!\w)'
_OFFICE = (r'[,/]? (?:(?:지점명?|(?i:branch)):? )?'
           r'([가-힣A-Za-z]{1,32}(?:지점|금융센터|영업부)|'
           + _TITLE_WORDS + r' (?:Branch|Financial Cent(?:er|re)))(?!\w)')
# An account field may already have hidden part or all of the bank name.
# Keep a remaining office independently reviewable. Do not join words
# across a blank, cell boundary or previous edit.
_ACCOUNT_OFFICE = re.compile(
    r'(?<!\w)(?:(?:주거래)?은행명?|(?:입금|정산|은행)?계좌(?:번호)?|'
    r'(?i:bank(?: name| details| account)?|payment account))'
    r'(?: ?\([^()|\r\n]{1,48}\))?[ \t]{0,3}[:=|]'
    r'(?:(?:[ \t]{0,3}| {4,128})(' + _BANK_NAME + r')(?:' + _OFFICE + r')?| {2,128}' + _OFFICE + r')')
_GENERIC = re.compile(
    r'(?:(?:사용자|관리자|작업|권한|업무)그룹|(?:Working|Focus|User|Project) Group|'
    r'Bank|주거래은행|거래은행|담당부서|기술지원|문자발송|[가-힣]*(?:담당자?|책임자|팀장)|'
    r'[A-Z]{1,4}|(?:[A-Za-z]+ ){0,3}(?:Lead|Manager|Support|Team|Contact))')


def _context_values(text):
    def spans(rule):
        for match in rule.finditer(text):
            for group, value in enumerate(match.groups(), 1):
                if value and value.casefold() not in _EMPTY and not _GENERIC.fullmatch(value):
                    start, end = match.span(group)
                    yield start, end, 'context'

    return merge(*(spans(rule) for rule in (_PROJECT_CLIENT, _CONTACT_ORG, _ACCOUNT_OFFICE)))


def _shapes(text):
    for match in _ATOM.finditer(text):
        raw = match[0].rstrip('.,。')
        if len(raw) < 4 or raw.isalpha() or _STANDARD.fullmatch(raw):
            continue
        i = match.start()
        end = i + len(raw)
        digit = _DIGIT.search(raw)
        if _NUMERIC.fullmatch(raw):
            digits = raw.lstrip('+').replace('-', '').replace('.', '')
            if (len(digits) < 6 or _UNIT.match(text, end) or _QUANTITY.search(text, max(0, i-20), i)
                    or i and text[i-1] in '$₩€'):
                continue
            yield i, end, 'identifier'
            continue
        if not _LETTER.search(raw) and not any(c.isalpha() for c in raw):
            continue
        path = _PATH.search(raw)
        private = (_FILE_SECRET.search(raw) or _SECRET_WORD.search(raw)
                   or raw.startswith('eyJ') and raw.count('.') == 2 or '@' in raw
                   or re.search(r'[a-zA-Z][!$%#*][a-zA-Z]', raw))
        if not digit and not path and not private and not _COMPOUND.fullmatch(raw):
            continue
        # A high-confidence cue is sorted ahead of ordinary identifiers by
        # the editor. Never put text from this interval in a list caption.
        if (private or _SECRET_CHARS.search(raw)
                or digit and len(raw) >= 20 and not path and not raw.islower() and not raw.isupper()):
            yield i, end, 'sensitive'
        else:
            yield i, end, 'identifier'


# Explicit labels and the end of a mailing address give short numbers a
# local meaning. Digits alone (ports, counts, dates) are not evidence.
_POSTAL = re.compile(
    r'(?<!\w)(?:우편[ \t]?번호|\(우\)|zip(?:[ \t]+code)?|postal[ \t]+code|postcode)'
    r'[ \t:：=]{0,5}(?P<label>[0-9]{5})(?![\w-])|'
    r',[ \t]+(?-i:[A-Z][A-Za-z.-]{1,28}(?:[ \t]+[A-Z][A-Za-z.-]{1,28}){0,2})[ \t]+'
    r'(?P<city>[0-9]{5})(?=[.,)\] \t]?(?:$|\n))', re.I | re.M)
_CERT = re.compile(
    r'(?<!\w)(?:자격(?:증)?[ \t]*(?:등록[ \t]*)?번호|certificat(?:ion|e)[ \t]+(?:id|number|no\.?)|'
    r'(?:PMP|CISSP|OCP(?:[ \t]+\d{1,2}[a-z]/\d{1,2}[a-z])?|[가-힣]{2,24}(?:기사|기술사|전문가)|'
    r'(?:engineer(?:,[ \t]+information management)?|technician|specialist|architect pro))(?=[ \t]*\())'
    r'[ \t(:：=#]{1,5}(?P<code>(?=[A-Z0-9-]{0,27}\d)[A-Z0-9][A-Z0-9-]{4,27})(?![\w-])', re.I)


def numbered_fields(text):
    def hits(pattern, kind):
        for match in pattern.finditer(text):
            yield *match.span(match.lastgroup), kind
    return merge(hits(_POSTAL, 'postal'), hits(_CERT, 'certificate'))


def _numbered_fields(text):
    for a, b, _ in numbered_fields(text):
        yield a, b, 'identifier'


def residuals(text: str) -> Iterator[tuple[int, int, str]]:
    """Yield disjoint, half-open character ranges in source order."""
    # Width folding is one-to-one. Case folding and normalization could change
    # the length and would require a second map into the original.
    view = text if text.isascii() else text.translate(WIDTH)
    current = None
    for start, end, kind in merge(_fields(view), _context_values(view), _shapes(view), _technical(view),
                                  _phones(view), _regional_numbers(view), _numbered_fields(view)):
        if current and start < current[1]:
            start, end = current[0], max(end, current[1])
            kind = max(kind, current[2], key=_PRIORITY.get)
        elif current:
            yield current
        current = start, end, kind
    if current:
        yield current
