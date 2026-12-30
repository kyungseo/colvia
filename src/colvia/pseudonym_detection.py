"""Local, occurrence-based discovery for the original document only."""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import replace
from itertools import accumulate
from ipaddress import ip_interface
from unicodedata import normalize
import re

from ._copydesk.engine.copy_names import (EXTRA_PARTICLES, FOLDED_TITLE_PATTERN, SUFFIX, compound_edge,
                                          comparison, folded, key, takes_title, validate_text, word_pattern)
from ._copydesk.quote_candidates import NON_ID_TAIL as _FIELD_NUMBER_TAIL, PHONE as _DELIMITED_KO_PHONE
from ._copydesk.review_masks import MaskedCopy, value_matches
from .credentials import _REQUIREMENT, _copy_reference, _description, copy_secret_label, copy_secret_spans
from .pseudonym_limits import NAME_CHARACTERS, NAMES_COUNT
from .pseudonym_prose import _fields, key_assignments, prose_values as _names
from .pseudonym_review_indirect import indirect_clues
from .pseudonym_table import table_candidates
from .pseudonym_rules import (COMPACT, IDENTITY_FIELDS, JWT_LABEL, MASKS as _MASKS, NAMES as _NAMES, Value as _Span, _EMPTY,
                              Detection, credential_requirement, is_name, kind_name, may_disclose, rule_name)


def label_for(kind, index, language='ko'):
    """Use document-local ordinals. A marker is never a plain technical term."""
    if type(index) is not int or index < 1 or kind not in _NAMES:
        raise ValueError('invalid-pseudonym-label')
    code = ''
    while index:
        index, letter = divmod(index - 1, 26)
        code = chr(65 + letter) + code
    return f'⟦{kind_name(kind, language)} {code}⟧'


def manual_amounts_and_ratios(text):
    for left, right, kind in indirect_clues(text):
        if kind in ('amount', 'ratio'):
            yield (left, right), kind


# Keep structural punctuation and surrounding words out of the span. Scanning
# label values independently of repetition also finds unlabelled mentions
# *before* a field definition. A role without a value is not a name.
_SEP = r'[ \t]*[:：=][ \t]*'
_IDENTIFIER = re.compile(
    r'(?<!\w)(?P<field>서버(?:명)?|호스트(?:명)?|hostnames?|hosts?|servers?|SID|DB명|데이터베이스명|'
    r'스키마(?:명)?|schema|계정(?:명)?|사용자명|username|login|(?:service |test |database )?accounts?|PEM[ \t]*키)'
    r'(?P<sep>' + _SEP + r'|[ \t]*\([ \t]*|[ \t]+)'
    r"[\x60]?([A-Za-z_][A-Za-z0-9_.-]{0,127}(?:~\d{1,10})?)(?![A-Za-z0-9_.-])", re.I)
_MORE = re.compile(r'[\x60]?[ \t]*(?:[,·~]|및|and)[ \t]*[\x60]?'
                   r'([A-Za-z_][A-Za-z0-9_.-]{0,127}(?:~\d{1,10})?)(?![A-Za-z0-9_.-])', re.I)
_IDENTIFIER_PAIR = re.compile(
    r'(?<!\w)(?:데이터베이스명|DB명|database(?:[ \t]+name)?)[ \t]*/[ \t]*(?:(?:운영|production)[ \t]+)?'
    r'(?:스키마|schema)' + _SEP + r'([a-z_][a-z0-9_-]*)[ \t]*/[ \t]*([a-z_][a-z0-9_-]*)', re.I)
_DB = re.compile(r'(?<!\w)(?:DB|database)[ \t]*\([ \t]*([A-Za-z][A-Za-z0-9_]{1,62})[ \t]*\)', re.I)
_ACCOUNT_ITEM = re.compile(
    r'(?m)^[ \t•◦▪*-]*([a-z][a-z0-9_]{1,63})[ \t]*[:：]'
    r'(?=[^|\r\n]{0,100}?(?:(?:전용|읽기|쓰기)[ \t]*계정|(?:service|database|test) account))', re.I)
_CLOUD_ID = re.compile(r'(?<![a-z0-9_-])(?:vpc|vgw|sg|subnet|igw|nat|eni|rtb|acl)-'
                       r'(?:[a-f0-9]{17}|[a-f0-9]{8})(?![a-z0-9_-])', re.ASCII | re.I)
_CLUSTER = re.compile(r'(?<![a-z0-9_-])[a-z][a-z0-9]{1,32}(?:-[a-z0-9]{2,24}){1,6}-cluster'
                      r'(?![a-z0-9_-])', re.ASCII | re.I)
_DESIGN = re.compile(r'\(([A-Z][\w-]{1,30}(?: [A-Z][\w-]{1,30}){0,3} Design System(?: \d+(?:\.\d+)*)?)\)')
_PATH = re.compile(r'(?:마운트(?:[ \t]+경로)?|mount(?:[ \t]+path)?)[ \t:：=]+(/[A-Za-z0-9_./-]+)', re.I)
_REGISTRY = re.compile(r'\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com(/[A-Za-z0-9_./-]+)', re.I)
_KEY_ID = re.compile(r'(?<!\w)key/([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})(?![a-f0-9])', re.I)
_ARN = re.compile(r'(?<![A-Za-z0-9_-])arn:[a-z0-9-]+:[a-z0-9-]+:[a-z0-9-]*:(\d{12}):', re.I)
_PRIVATE_PATH = re.compile(r'\barn:[a-z0-9-]+:secretsmanager:[a-z0-9-]*:\d{12}:secret:'
                           r'([a-z0-9_+=.@/-]+)(?=[)\s,;]|$)', re.I)
_ARN_RESOURCE = re.compile(
    r'(?<![A-Za-z0-9_-])arn:[a-z0-9-]+:([a-z0-9-]+):[a-z0-9-]*:(?:\d{12})?:'
    r'([a-z0-9_+=.@*/!$:-]+)', re.I)
_UUID_PREFIX = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-$', re.I)
_STAMP = re.compile(r'(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?:[01]\d|2[0-3])[0-5]\d')
# A date or a twelve-digit build identifier is not evidence of an account.
# Require a cloud/service cue or a previously known account (see _repeated).
_RESOURCE_LABEL = re.compile(
    r'(?<![a-z0-9])(?:s3|aws|iam|ecr|ecs|eks|kms|sqs|sns|lambda|cloudtrail|cloudwatch|cloud|'
    r'버킷명?|bucket(?:[ \t]+name)?|cloud[ \t]+account|클라우드[ \t]*계정|'
    r'자원명|리소스명|resource(?:[ \t]+name)?|서버명|host(?:name)?|server)'
    r'[ \t:：=()/_-]+[a-z0-9._/-]*$', re.I)
_RESOURCE_TRAIL = re.compile(r'[-_](?:s3|aws|iam|ecr|ecs|eks|kms|sqs|sns|bucket)(?![a-z0-9])', re.I)
_ACCOUNT_PART = re.compile(r'(?<!\d)\d{12}(?!\d)')
_BANK_PART = r'(?<![A-Za-z0-9_-])[0-9]{2,6}(?:-[0-9]{2,8}){2,4}(?![A-Za-z0-9_-])'
_BANK_DATE = r'(?:19|20)[0-9]{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])(?![0-9])'
_BANK_CONTEXT = re.compile(
    r'(?:계좌(?:[ \t]*번호)?|은행|\bbank(?:[ \t]+(?:and[ \t]+)?account\b|(?=[ \t]*[,：:]|[ \t]+[0-9])))'
    r'[^|\n\r;]{0,60}?((?!' + _BANK_DATE + r')' + _BANK_PART + r')', re.I)
_BANK_NUMBER = re.compile(_BANK_PART)
# A value directly after the account cue can carry code or quote markup.
_GROUPED_ACCOUNT = re.compile(
    r'(?<![\w./@-])account(?:[ \t]+(?:number|no\.?))?(?:' + _SEP + r'|[ \t]+)'
    r"(?P<mark>`{1,3}|[\x22\x27“‘])?(?P<number>" + _BANK_PART + r')', re.I)
_ACCOUNT_DATE = re.compile(_BANK_DATE + r'|[0-9]{2}-[0-9]{2}-(?:19|20)[0-9]{2}(?![0-9])')
_NORTH_AMERICAN_PHONE = re.compile(r'[2-9][0-9]{2}-[2-9][0-9]{2}-[0-9]{4}')
_ACCOUNT_SUFFIX = re.compile(r'`|[.,]\w|[ \t]+\(?(?:extension|ext\.?|x|내선)[ \t]*[0-9]', re.I)
_TECHNICAL_ACCOUNT = re.compile(
    r'\b(?:(?:admin(?:istrative)?|api|aws|azure|cloud|database|db|gcp|login|service|test|user)[ \t]+'
    r'|(?:username|user[ \t]+name|login|account[ \t]+id)[ \t]*[:：=][ \t]*)$', re.I)
_BANK_ACCOUNT_LABEL = re.compile(r'\bbank[ \t]+$', re.I)
_BANK_INSTITUTION = re.compile(r"[A-Z][A-Za-z'’.-]{1,30}(?:[ \t]+[A-Z][A-Za-z'’.-]{1,30}){0,4}"
                               r'[ \t]+Bank\b')
_RRN_FIELD = re.compile(
    r'(?<![\w.-])(?:RRN|주민번호)[ \t]*[:：=][ \t]*[\x60"\x27]?([0-9]{6}[1-8][0-9]{6})(?![\w-])', re.I)
_PERSONAL = re.compile(r'(?<![0-9-])\d{6}-[1-8]\d{6}(?![0-9-])')
# A field and a plausible value must agree before a bare ID becomes private.
_ID_SEPARATOR = r'(?:[ \t]*[:：=(（|][ \t]*|[ \t]+(?:is[ \t]+)?)'
_ID_END = r'(?![A-Za-z0-9_/-]|\.[A-Za-z0-9_])'
_LABELED_IDS = tuple(
    re.compile(rf"""(?<![\w.-])(?:{label}){_ID_SEPARATOR}["'“‘`]?({value}){_ID_END}""", re.I)
    for label, value in IDENTITY_FIELDS.values()
)
# Use the complete, case-sensitive shape rather than a service name or
# a key prefix from documentation. No credential is sent for validation.
_PROVIDER_TOKEN = re.compile(
    r'(?<![A-Za-z0-9_-])(?:AIza[A-Za-z0-9_-]{35}|'
    r'xox[bp]-(?:[0-9]{10,15}-){1,3}[A-Za-z0-9]{16,64})(?![A-Za-z0-9_-])')
_WRAPPED_KEY = re.compile(r'(?<!\w)(?:인증키|API[ \t]*키|접근[ \t]*토큰|API[ \t]*key|access token)'
                          r'[ \t]*\(([a-z0-9_+/=.~!#%&*…-]{3,256})\)', re.I)
_CREDENTIAL_LABEL = re.compile(
    r'(?<![\w-])(?P<mark>\*{1,3}|_{1,3})?(?:'
    r'(?:api|auth(?:entication)?|access|login|client|service|database|db|app(?:lication)?|production)'
    r'[ \t_-]+(?:credentials?|secrets?|passwords?|(?:api[ \t_-]+)?keys?|tokens?)|'
    r'(?:signing|private|secret|encryption)[ \t_-]+keys?|password|passphrase|'
    r'비밀[ \t]*번호|비번|패스[ \t]*워드|암호|인증[ \t]*(?:정보|값|키|토큰)|자격[ \t]*증명|'
    r'(?:클라이언트|서비스)[ \t]*(?:시크릿|암호|비밀[ \t]*(?:키|값))|'
    r'(?:서명|개인|비밀|접근|액세스|암호화)[ \t]*키|(?:비밀|비밀번호)[ \t]*값|'
    r'(?:접근|액세스|세션|갱신|리프레시)[ \t]*토큰|api[ \t_-]*(?:키|토큰|시크릿|인증[ \t]*정보))'
    r'(?:(?P=mark))?[ \t]*(?P<separator>[:：=(（])(?:(?P=mark))?[ \t]*', re.I)
_CREDENTIAL_VALUE = re.compile(r'''(?P<quote>["'“‘`])?(?P<value>[A-Za-z0-9_+@~!#$=.:/%&*?^\\-]{12,256})(?![\\w_+@~!#$=.:/%&*?^\\-])''')
_CREDENTIAL_PAREN = re.compile(r'[ \t]*[)）]')
_CREDENTIAL_FORMAT = re.compile(r"(?:\*{1,3}|_{1,3})?[ \t]*[`\"'“‘]?")
_CREDENTIAL_CLOSERS = {'"': '"', "'": "'", '“': '”', '‘': '’', '`': '`'}
_ADDRESS = re.compile(
    r'(?<!\w)(?:[가-힣]{2,10}(?:시|도)[ \t]+)?(?:[가-힣]{1,10}(?:시|구|군|읍|면|동)[ \t]+){1,3}'
    r'[가-힣0-9·.]{1,24}(?:로|길|동)[ \t]*[0-9]{1,6}(?:-[0-9]{1,6})?'
    r'(?:번길[ \t]*[0-9]{1,6}(?:-[0-9]{1,6})?)?(?![0-9]|[ \t]*(?:초|회|시간|분|일|명|건|개))'
    r'(?:,?[ \t]+(?:[\w.-]{1,24}[ \t]+){0,2}[0-9]{1,4}(?:층|호)'
    r'(?:[ \t]+[가-힣A-Za-z0-9-]{1,16}(?:실|창구|동)(?=(?:로|으로|에|에서)?(?!\w)))?)?')
_FACILITY = re.compile(r'(?<!\w)[가-힣0-9]{2,24}(?:단지|지구|센터|단지로)[ \t]+내[ \t]+[\w-]{1,28}(?:IDC|센터)(?!\w)', re.I)
_POSTAL = re.compile(r'(?:\(우\)|우편번호|postal code|zip code)[ \t:：]*(\d{5})(?!\d)', re.I)
_BUILDING = re.compile(r'(?<!\w)(?:[가-힣]{2,8}[ \t]+)?[가-힣A-Za-z]{2,16}(?:타워|빌딩)'
                       r'(?:[ \t]+\d{1,2})?(?:[ \t]+(?:공유)?오피스)?(?:[ \t]+\d{1,3}층)?'
                       r'(?:[ \t]+\d{1,4}호)?(?!\w)')
_IDC = re.compile(r'(?<!\w)(?:(?:[가-힣0-9]{2,24}단지|[가-힣]{2,6} [가-힣]+구 [가-힣0-9]+로 소재)[ \t]+)?'
                  r'[A-Za-z0-9]{1,12}-IDC(?:[ \t]+\d{1,3}층 [A-Za-z0-9-]{1,12} 랙)?(?!\w)')
_PHONE = re.compile(
    r'(?<![\w-])(?:0(?:2|[1-9]\d))[.]\d{3,4}[.]\d{4}(?![\d-])|'
    r'(?<![0-9-])(?:0(?:2|1[016789]|[3-6][0-9]|70))\d{7,8}(?![0-9-])')
_ACCOUNT_NO = re.compile(
    r'(?<!\w)(?:account[ \t]*(?:id|number)|계정(?:[ \t]*(?:번호|ID))?|UID|GID)'
    r'(?:' + _SEP + r'|[ \t]+)([0-9]{1,20}(?:-[0-9]{1,12}){0,4})(?![0-9-]|[ \t]*(?:개|명|건|회|종|대|자리))', re.I)
_ACCOUNT_ID = re.compile(
    r'(?<!\w)(?:계정[ \t]*ID|account[ \t_-]*id)' + _SEP +
    r"""["']?([a-z0-9_][a-z0-9_.@+-]*)(?![\w@+-])""", re.I)
_CODE_LABEL = (
    r'(?:인증[ \t]*(?:코드|번호)|일회용[ \t]*(?:인증[ \t]*)?(?:코드|번호)|'
    r'verification[ \t]+code|one[- ]time[ \t]+code|otp)')
_CODE_VALUE = (r"""["']?(?![0-9]+[ \t]*(?:자리|분|초|시간|일|회|자|"""
               r'digits?\b|characters?\b|minutes?\b|seconds?\b))')
_AUTH_CODE = re.compile(
    r'(?<!\w)' + _CODE_LABEL + _SEP + _CODE_VALUE +
    r"""([A-Z0-9_+/=~!#$%&*-]+(?:\.[A-Z0-9_+/=~!#$%&*-]+)*)(?!\w)""", re.I)
# Restrict attached cues and endings to decimal values. The matched interval
# contains only the digits, never a particle or an adjacent label.
_NUMBER_CUES = '|'.join(rf'(?<=(?<![\w.\-‐‑]){key(cue)})' for cue in
                        ('인증번호', '인증코드', '코드', '번호', '일회용번호', '일회용코드',
                         '일회용인증번호', '일회용인증코드', 'code', 'otp', 'pin', 'verificationcode'))
_CODE_ENDINGS = '|'.join(map(key, (
    '인데 이라고 라고 라는 이면 이라서 인가 인가요 인지 이야 야 임 이에요 예요 인데요 일까요 이네요').split()))
_NUMBER_END = rf'(?=(?:(?:{key("번")})?(?:{SUFFIX}|{_CODE_ENDINGS})?|st|nd|rd|th)(?![\w\u0300-\u036f]))'
_AUTH_DECIMAL = re.compile(normalize('NFD',
    r'(?<!\w)' + _CODE_LABEL + r'(?:' + _SEP + r'|(?:은|는)[ \t]*|[ \t]+is[ \t]+)' +
    _CODE_VALUE + r'([0-9]+)(?![.,:/-]\w)') + _NUMBER_END)
_EMAIL_FIELD = re.compile(
    r'(?<!\w)(?:이메일|전자우편|메일|연락처|회신처|e-?mail|contact)[ \t]*=(?=[^=\s])', re.I)
_JWT_CONTEXT = re.compile(r'(?<!\w)(?:' + JWT_LABEL + r'|Bearer)[ \t:：=()\x60"“\x27-]*$', re.I)
_SCHEME = r'(?:https?|s?ftp|git|ssh|s3|gs)://'
_LINK = re.compile(r'(?:(?<![A-Za-z0-9_])|(?<=\\n))' + _SCHEME
                   + r'(?:(?![,;]' + _SCHEME + r')[^\s<>\\\x27"\x60()\[\]{}|↵⏎⟦⟧])+', re.I)
_DOMAIN = re.compile(
    r'(?<![A-Za-z0-9_.@-])(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){1,12}'
    r'(?:[a-z]{2,63}|xn--[0-9a-z-]{2,59})(?![a-z0-9_-]|\.[a-z0-9])', re.ASCII | re.I)
# Bare, numbered node names in operational notes. Two lexical components
# distinguish them from requirement IDs and standards such as SEC-01 or UTF-8.
_NODE = re.compile(
    r'(?<![A-Za-z0-9_.-])([a-z][a-z0-9]{1,20}(?:-[a-z][a-z0-9]{1,20}){1,5}-[0-9]{1,5})'
    r'(?![a-zA-Z0-9_.-])', re.ASCII | re.I)
_FILE_TYPES = frozenset('txt doc docx ppt pptx pdf csv xls xlsx exe sh cmd py zip html md json js ts css xml png jpg'.split())
_IP = re.compile(
    r'(?<![A-Za-z0-9_.])(?:(?:[0-9]{1,3}\.){3}[0-9]{1,3}|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4})'
    r'(?:/[0-9]{1,3})?(?![A-Za-z0-9_]|\.[0-9])')
_MARKER = re.compile(r'⟦(?:' + '|'.join(re.escape(v) for pair in _NAMES.values() for v in pair)
                     + r') [A-Z]{1,10}(?:·[0-9a-f]{12})?⟧')
_INSTANCE = re.compile(r'(?:[a-z]{2,6}\.)?[a-z]{1,4}\d{1,2}[a-z]{0,3}\.(?:micro|nano|small|medium|large|\d*xlarge)')
_VERSION = re.compile(r'(?:\bversion|버전|\bv|\b\d{1,2}[acg](?:[ \t]+R\d+)?)[ \t:=(]*$', re.I)
_ORDINAL = re.compile(r'[ \t]*(?:#{1,6}[ \t]+)?')


def _resource(start, value, kind):
    """Keep the exact number out of the reversible parts of a cloud address."""
    if kind == 'secret':
        yield _Span(start, start + len(value), kind, rule='credential')
        return
    first = 0
    for part in _ACCOUNT_PART.finditer(value):
        if _UUID_PREFIX.search(value, max(0, part.start()-24), part.start()):
            continue
        # Only split a visible technical address, without changing delimiters.
        if part.start() > first:
            yield _Span(start + first, start + part.start(), kind, rule='technical')
        yield _Span(start + part.start(), start + part.end(), 'number', rule='nested')
        first = part.end()
    if first < len(value):
        yield _Span(start + first, start + len(value), kind, rule='technical')


def _cloud_resources(text):
    for match in _ARN_RESOURCE.finditer(text):
        service, resource = match[1].lower(), match[2].rstrip('.')
        # Retain the resource type and delimiter without exposing the name.
        head = re.match(r'[a-z][a-z-]{0,35}[:/]', resource, re.I) if service != 's3' else None
        offset = head.end() if head else 0
        if offset < len(resource):
            kind = 'secret' if service == 'secretsmanager' else 'name'
            yield from _resource(match.start(2) + offset, resource[offset:], kind)
    for part in _ACCOUNT_PART.finditer(text):
        left = text[max(0, part.start()-110):part.start()]
        if _UUID_PREFIX.search(left) or _STAMP.fullmatch(part[0]):
            continue
        if _RESOURCE_LABEL.search(left) or _RESOURCE_TRAIL.match(text, part.end()):
            yield _Span(*part.span(), 'number', rule='nested')


def _compact_tokens(text):
    for match in COMPACT.finditer(text):
        explicit = _JWT_CONTEXT.search(text[max(0, match.start()-100):match.start()])
        if not explicit and not (match[1].startswith('eyJ') and len(match[1]) >= 6 and len(match[2]) >= 2):
            continue
        if match[0].lower() == 'header.payload.signature':
            continue
        yield _Span(*match.span(), 'secret', rule='token')


def _technical(text):
    yield from _cloud_resources(text)
    yield from _compact_tokens(text)
    for match in _LINK.finditer(text):
        link = match[0].rstrip('.,;!?。')
        link = re.sub(r'(?<=[A-Za-z0-9/])(?:입니다|에서|으로|에게|[을를은는이가의도와과로])$', '', link)
        if '@' in link or '?' in link or '#' in link:
            kind = 'secret'
        elif link.lower().startswith(('s3://', 'gs://')):
            kind = 'bucket'
        elif link.endswith('.git') or link.lower().startswith('git://'):
            kind = 'repository'
        else:
            kind = 'link'
        yield from _resource(match.start(), link, kind)
    yield from _named_identifiers(text)
    for match in _NODE.finditer(text):
        i, j = match.span(1)
        if ((i and text[i-1:i] == text[j:j+1] == '\x60')
                or re.search(r'(?:노드|서버|호스트|node|server|host)[ \t:=]+$', text[max(0,i-30):i], re.I)):
            yield _Span(i, j, 'host', rule='technical')
    for match in _DOMAIN.finditer(text):
        value = match[0].lower()
        suffix = value.rsplit('.', 1)[1]
        if suffix in _FILE_TYPES or _INSTANCE.fullmatch(value) or value == 'header.payload.signature':
            continue
        if suffix == 'pem':
            kind = 'key-file'
        elif suffix in ('local', 'internal', 'lan', 'corp'):
            kind = 'host'
        else:
            kind = 'domain'
        yield from _resource(match.start(), match[0], kind)
    for match in _IP.finditer(text):
        try:
            ip_interface(match[0])
        except ValueError:
            continue
        if '.' in match[0] and '/' not in match[0]:
            prefix = text[max(0,match.start()-40):match.start()].split('\n')[-1]
            if _VERSION.search(prefix) and not re.match(r':\d', text[match.end():match.end()+2]):
                continue
            if (_ORDINAL.fullmatch(prefix) and all(len(x) == 1 for x in match[0].split('.'))
                    and re.match(r'[ \t]+(?:[가-힣]+[ \t]+[가-힣]|[A-Z][a-z]+[ \t]+[A-Za-z])',
                                 text[match.end():match.end()+40])
                    and not re.match(r'[ \t]+(?:IP|주소|서버|접속|연결|허용|차단|포트)', text[match.end():match.end()+12])):
                continue
        yield _Span(*match.span(), 'network' if '/' in match[0] else 'ip', rule='technical')
    for kind, pattern in (('network', _CLOUD_ID), ('system', _CLUSTER), ('system', _DESIGN),
                          ('name', _KEY_ID), ('repository', _REGISTRY), ('link', _PATH)):
        for match in pattern.finditer(text):
            yield _Span(*match.span(1 if match.lastindex else 0), kind, rule='technical')


def _named_identifiers(text):
    for pair in _IDENTIFIER_PAIR.finditer(text):
        yield _Span(*pair.span(1), 'database', rule='field')
        yield _Span(*pair.span(2), 'schema', rule='field')
    for match in _DB.finditer(text):
        if match[1].isupper() and match[1] not in ('DB', 'SQL', 'DDL'):
            yield _Span(*match.span(1), 'database', rule='field')
    for match in _ACCOUNT_ITEM.finditer(text):
        if re.search(r'[_\d]', match[1]):
            yield _Span(*match.span(1), 'account', rule='field')
    for match in _IDENTIFIER.finditer(text):
        field = match['field'].lower()
        if field in ('sid', 'db명', '데이터베이스명'):
            kind = 'database'
        elif field.startswith(('스키마', 'schema')):
            kind = 'schema'
        elif field.startswith(('계정', '사용자', 'username', 'service', 'login', 'account', 'test', 'database')):
            kind = 'account'
        elif field.startswith('pem'):
            kind = 'key-file'
        else:
            kind = 'host'
        value = match[3].rstrip('.')
        first = match.start(3)
        explicit = bool(match['sep'].strip())
        while value:
            shaped = bool(re.search(r'[-_.0-9]', value))
            if (value.casefold() in _EMPTY or value.upper() in ('DDL', 'DML', 'SQL', 'CRUD', 'UID', 'GID')
                    or kind == 'host' and not shaped or not explicit and not shaped
                    and (kind not in ('database', 'schema') or not value.isupper())):
                break
            end = first + len(value)
            if kind == 'account':
                following = text[end:end+30]
                # A descriptive parenthesis or a sentence after "Accounts:"
                # is not evidence that a common word is a reusable login.
                wrapped = '(' in match['sep']
                if wrapped and re.match(r'[ \t]+[가-힣]', following):
                    break
                if (not shaped and (wrapped or field.endswith(('account', 'accounts')))
                        and re.match(r'[ \t]+\w', following)):
                    # Preserve the previous bank-name mask and independent
                    # branch clue when an explicit Bank account field names a bank.
                    bank_name = (field == 'account' and match['sep'].strip() in (':', '：')
                                 and _BANK_ACCOUNT_LABEL.search(text[max(0, match.start()-16):match.start()])
                                 and _BANK_INSTITUTION.match(text, first))
                    if not bank_name:
                        break
            yield _Span(first, end, kind, rule='field')
            more = _MORE.match(text, end)
            if kind not in ('account', 'host') or not more or not re.search(r'[-_.0-9]', more[1]):
                break
            value, first = more[1].rstrip('.'), more.start(1)


# Requirements must match a complete statement with a true topic marker.
# A quoted or assigned phrase stays private, even if it contains policy words.
_HASH_POLICY = re.compile(
    r'(?:비밀번호|패스워드|암호|토큰|인증키)(?:은|는)[ \t]+'
    r'(?:(?:복호화가?[ \t]+불가능한|안전한)[ \t]+)?'
    r'(?:(?:argon2(?:id|d|i)?|bcrypt|scrypt|sha-?(?:256|512))[ \t]+)?'
    r'(?:단방향[ \t]+)?해시(?:를|로|하여)?[ \t]+(?:적용|저장|처리)(?:한다|합니다|해야[ \t]+한다)?'
    r'(?=[ \t]*(?:[.。]|\||\r?$))|'
    r'\b(?:passwords?|tokens?)[ \t]+(?:is|are|must be|shall be)[ \t]+hashed'
    r'(?:[ \t]+(?:with|using)[ \t]+(?:argon2(?:id|d|i)?|bcrypt|scrypt|sha-?(?:256|512)))?'
    r'(?=[ \t]*(?:[.。]|\||\r?$))', re.M | re.I)
_AUTH_METHOD = re.compile(r'(?:Google|Microsoft)[ \t]+Authenticator(?:를|을)?'
                          r'(?=[ \t]+(?:지원|사용|적용|is supported|is required))', re.I)
_NEXT_SENTENCE = re.compile(
    r'[.。!?][ \t]+(?=(?:[가-힣][^|\r\n]{2,160}(?:다|요|음)[.。]|'
    r'(?:The|This|That|We|It|Please|You|Do) [A-Za-z][^|\r\n]{2,160}[.?!]))')


def _bank_numbers(text):
    numbers = set()
    for match in _BANK_CONTEXT.finditer(text):
        value = match[1]
        if len(value.replace('-', '')) >= 8:
            numbers.add(value)
    for match in _GROUPED_ACCOUNT.finditer(text):
        value, marker = match['number'], match['mark']
        if (not 8 <= len(value.replace('-', '')) <= 18
                or _ACCOUNT_DATE.match(value) or _DELIMITED_KO_PHONE.fullmatch(value)
                or _NORTH_AMERICAN_PHONE.fullmatch(value)
                or _TECHNICAL_ACCOUNT.search(text, max(0, match.start()-24), match.start())):
            continue
        end = match.end()
        if marker:
            closer = _CREDENTIAL_CLOSERS.get(marker, marker)
            if not text.startswith(closer, end):
                continue
            end += len(closer)
        if not _FIELD_NUMBER_TAIL.match(text, end) and not _ACCOUNT_SUFFIX.match(text, end):
            numbers.add(value)
    if numbers:
        for match in _BANK_NUMBER.finditer(text):
            if match[0] in numbers:
                yield _Span(*match.span(), 'number', rule='field')


# A key prefix may be all the identifying material a document contains.
# Require a specific label, a separator or a quoted value, and the same
# mixed-character scalar checks as for other explicit credentials.
_WORK_KEY_LABEL = re.compile(
    r'(?<![\w-])(?P<mark>\*{1,3}|_{1,3})?(?:'
    r'(?:api[ \t_-]*)?(?:운영|테스트|개발|시험)[ \t]*키(?:[ \t]*(?:프리픽스|접두사))?|'
    r'(?:api[ \t_-]*)?키[ \t]*(?:프리픽스|접두사)|'
    r'(?:(?:test|production|live|api|access)[ \t_-]+)?key[ \t_-]+prefix|'
    r'(?:test|live)[ \t_-]+key)'
    r'(?:(?P=mark))?[ \t]*(?P<separator>[:：=(（]|(?=[\x60"\x27“‘]))(?:(?P=mark))?[ \t]*', re.I)


def _labeled_credentials(text, pattern=_CREDENTIAL_LABEL):
    # Broaden the copy's labels only for a complete, mixed-character scalar.
    # Common notes and example URLs stay outside this irreversible rule.
    for label in pattern.finditer(text):
        match = _CREDENTIAL_VALUE.match(text, label.end())
        if not match:
            continue
        start, end = match.span('value')
        quote = _CREDENTIAL_CLOSERS.get(match['quote'])
        if quote:
            if text[end:end+1] != quote:
                continue
            tail = end + 1
        else:
            tail = end
        if label['separator'] in ('(', '（'):
            closer = ')' if label['separator'] == '(' else '）'
            closing = _CREDENTIAL_PAREN.match(text, tail)
            if closing is None or closing[0][-1] != closer:
                continue
        value = text[start:end]
        if not quote and label['separator'] not in ('(', '（'):
            value = value.rstrip('.')
        if (len(value) >= 12 and '://' not in value and not _copy_reference(value)
                and not _description(value) and not _REQUIREMENT.fullmatch(value)
                and re.search('[A-Za-z]', value) and re.search('[0-9]', value)
                and re.search('[^A-Za-z0-9]', value)):
            yield _Span(start, start + len(value), 'secret', rule='credential')


def _private_identifiers_and_tokens(text):
    view = _markdown_fields(text)
    for pattern in _LABELED_IDS:
        for match in pattern.finditer(view):
            start, end = match.span(1)
            if text[start:end] == match[1]:
                yield _Span(start, end, 'number', rule='identity-number')
    for match in _PROVIDER_TOKEN.finditer(view):
        start, end = match.span()
        if text[start:end] == match[0]:
            yield _Span(start, end, 'secret', rule='token')


def _candidates(text, language, layout, tables):
    for hit in MaskedCopy(text, layout, language).matches():
        kind = {'vendor': 'organization', 'account': 'number', 'business': 'number'}.get(hit.kind, hit.kind)
        if text[hit.start:hit.end].casefold() not in _EMPTY:
            start = hit.start
            # '=' may be part of an address. Only split explicit assignments
            # and leave embedded '=' in the mailbox itself within the mask.
            if kind == 'email':
                at = text.find('@', start, hit.end)
                # The email parser can include either the label (ASCII)
                # or just its delimiter. Never consume a preceding field.
                left = max(0, start - 32) if text[start] == '=' else start
                for field in _EMAIL_FIELD.finditer(text, left, at):
                    if field.start() <= start < field.end() < at:
                        start = field.end()
                        break
            if kind == 'email' and layout == 'md':
                # Markdown code and emphasis delimiters may also be valid
                # email characters. Keep only matched pairs outside the mask.
                for mark in ('```', '``', '`', '***', '**', '*', '__', '_', '~~'):
                    if (text.startswith(mark, start) and text.startswith(mark, hit.end)
                            and start + len(mark) < text.find('@', start, hit.end)):
                        start += len(mark)
                        break
            if kind in ('organization', 'person'):
                if not is_name(text[start:hit.end], kind) or compound_edge(text, start, hit.end):
                    continue
            yield _Span(start, hit.end, kind, rule='field' if kind in _NAMES else 'pattern')
    for phone in _PHONE.finditer(text):
        yield _Span(*phone.span(), 'phone')
    policies = [m.span() for m in _HASH_POLICY.finditer(text)]
    resources = {m.start(1): m.end(1) for m in _PRIVATE_PATH.finditer(text)}
    for start, end in resources.items():
        yield _Span(start, end, 'secret', rule='credential')
    keys = tuple(key_assignments(text))
    # A legacy scan may start before the Markdown emphasis closer.
    key_starts = {start for starts, _ in keys for start in starts}
    for _, hit in keys:
        yield hit
    credentials = tuple(_labeled_credentials(text))
    for hit in value_matches(text, layout, copy_secret_label, copy_secret_spans):
        if hit.start in key_starts:
            continue
        # The workbook reader lists every column in one value field.
        # Only a proven cell boundary can correct a propagated column label.
        # This never exempts a direct contact, identity or secret pattern.
        if tables.column_artifact(hit.start, hit.end):
            continue
        uncertain = hit.kind == 'possible-secret'
        value = text[hit.start:hit.end]
        if layout == 'md' and credentials:
            index = bisect_left(credentials, hit.start, key=lambda item: item.start)
            if index < len(credentials):
                exact = credentials[index]
                if (hit.start < exact.start and exact.end <= hit.end
                        and _CREDENTIAL_FORMAT.fullmatch(text[hit.start:exact.start])
                        and text[exact.end:hit.end] in ('', '`', '"', "'", '”', '’')):
                    continue
        if (uncertain and credential_requirement('jwt-secret', value)
                and re.search(r'\bJWT[ _-]+(?:secret|token)[ \t]*(?:[:：=]|is)[ \t]*$',
                              text[max(0, hit.start-32):hit.start], re.I)):
            continue
        if uncertain and (_REQUIREMENT.fullmatch(value) or _description(value)):
            continue
        i = bisect_right(policies, hit.start, key=lambda pair: pair[0]) - 1
        end = hit.end
        if i >= 0 and end <= policies[i][1] + int(value.endswith(('.', '。'))):
            continue
        if (uncertain and hit.start in resources and resources[hit.start] < end
                and text[resources[hit.start]] == ')'):
            end = resources[hit.start]
        # In prose only, keep a new sentence out of an uncertain assignment.
        # Never trim a quoted value or a field that can contain a passphrase.
        if uncertain and re.search(r'[:：=][ \t]*$', text[max(0,hit.start-10):hit.start]):
            boundary = _NEXT_SENTENCE.search(text, hit.start, end)
            if boundary:
                end = boundary.start()+1
        yield _Span(hit.start, end, 'secret', uncertain, 'credential')
    yield from _bank_numbers(text)
    yield from credentials
    for kind, pattern in (('number', _ACCOUNT_NO), ('number', _ACCOUNT_ID), ('number', _ARN),
                          ('secret', _WRAPPED_KEY),
                          ('secret', _AUTH_CODE), ('address', _POSTAL)):
        for match in pattern.finditer(text):
            if pattern is _AUTH_CODE and _AUTH_METHOD.match(text, match.start(1)):
                continue
            if pattern is _WRAPPED_KEY and match.start(1) in key_starts:
                continue
            yield _Span(*match.span(1), kind, rule='credential' if kind == 'secret' else 'field')
    # Width and composition can differ across the field label, value and
    # ending. Only build the offset map when a numeric field is present.
    if re.search(r'\d', text) and _AUTH_DECIMAL.search(folded(text)):
        view, offsets = comparison(text)
        for match in _AUTH_DECIMAL.finditer(view):
            start, end = offsets[match.start(1)], offsets[match.end(1)]
            if not re.search(r'[\r\n]', text[offsets[match.start()]:start]):
                yield _Span(start, end, 'secret', rule='credential')
    for match in _RRN_FIELD.finditer(text):
        yield _Span(*match.span(1), 'number', rule='number')
    for match in _PERSONAL.finditer(text):
        yield _Span(*match.span(), 'number', rule='number')
    for pattern in (_ADDRESS, _FACILITY, _BUILDING, _IDC):
        for match in pattern.finditer(text):
            yield _Span(*match.span(), 'address')
    yield from _technical(text)
    yield from (hit for hit in _names(text)
                if hit.kind != 'secret' or hit.rule != 'credential' or hit.start not in key_starts)


# The PDF reader reports physical lines. A field name may end a line,
# and a URL or host can wrap at punctuation. This view is for discovery
# only. Neither the local original nor text outside a match is rewritten.
_WRAP = re.compile(r'(?:(?P<inside>(?<=[A-Za-z0-9][./@_+-])\n)(?![a-zA-Z]{2,5}://)(?=[A-Za-z0-9_])'
                   r'|(?<=[:：=])\n(?=[\w"“]))')


_PDF_TITLE_WORD = re.compile(r'([A-Z][a-z]{2,})(?![A-Za-z0-9_-])')
_PDF_DOMAIN_TAIL = re.compile(r'(?:[./][A-Za-z0-9_~%-]|:\d|[?#]\S)')
_PDF_DOMAIN_CUE = re.compile(
    r'(?:\b(?:domain(?:[ \t]+name)?|host(?:name)?|server|website|url|address|endpoint|visit|at|'
    r'use|open|connect[ \t]+to|download[ \t]+from|send[ \t]+to)'
    r'|도메인(?:명)?|호스트(?:명)?|서버(?:명)?|사이트|주소)[ \t:：=]+["\x27\x60<(]*[ \t]*$', re.I)
# Familiar suffixes are supporting evidence, as are explicit address cues.
# This is a local ambiguity heuristic, not a registry or DNS lookup.
_PDF_DOMAIN_ENDINGS = frozenset(
    'app arpa biz cloud com corp dev edu education example gov info int internal invalid lan live '
    'local localhost mil name net online org pro review reviews site tech test xyz'.split())
_PDF_PROSE_ABBREVIATIONS = frozenset('co corp dept inc jr ltd mr mrs ms prof sr st'.split())


def _pdf_prose_breaks(text, wraps, tables=None):
    for wrap in wraps:
        if not wrap['inside'] or text[wrap.start()-1] != '.':
            continue
        title = _PDF_TITLE_WORD.match(text, wrap.end())
        # The verified table starts a new row. Its first label is not
        # a suffix just because the same word also exists in DNS.
        header = tables is not None and tables.is_header(wrap.end(), wrap.end()+1)
        if not header and (not title or title[1].lower() in _PDF_DOMAIN_ENDINGS):
            continue
        # A dot alone after a prose phrase is weak evidence. Explicit host
        # fields, standalone tokens and additional address syntax still win.
        line = text[max(0, wrap.start()-320):wrap.start()].rsplit('\n', 1)[-1]
        words = line.rsplit(None, 1)
        prefix, token = words if len(words) == 2 else ('', words[0])
        label = token[:-1]
        if ((prefix or label.lower() in _PDF_PROSE_ABBREVIATIONS)
                and not any(ch in label for ch in '.@/-_')
                and not (any(ch.isascii() and ch.isalpha() for ch in label)
                         and any(ch.isascii() and ch.isdigit() for ch in label))
                and not _PDF_DOMAIN_CUE.search(prefix + ' ')
                and not (title and _PDF_DOMAIN_TAIL.match(text, title.end()))):
            yield wrap.start()


def _pdf_candidates(text, language, wraps):
    if not wraps:
        return
    parts, removed, starts = [], [], set()
    left = 0
    for wrap in wraps:
        parts.append(text[left:wrap.start()])
        if wrap['inside']:
            removed.append(wrap.start() - len(removed))
        else:
            parts.append(' ')
            starts.add(wrap.end() - len(removed))
        left = wrap.end()
    view = ''.join([*parts, text[left:]])
    tables = table_candidates(view)
    for hit in _candidates(view, language, 'txt', tables):
        before = bisect_right(removed, hit.start)
        after = bisect_left(removed, hit.end)
        if before == after and hit.start not in starts and not (
                hit.start - 1 in starts and view[hit.start-1] in '"“'):
            continue
        if hit.kind in ('organization','person','system','name') and before != after:
            continue
        yield _Span(hit.start + before, hit.end + after, hit.kind, hit.uncertain, hit.rule)


def _pdf_review_candidates(text, language, wraps, prose, base=()):
    hits = _pdf_candidates(text, language, wraps)
    if not prose:
        yield from hits
        return
    hits = tuple(hits)
    # Keep the complete pre-existing scan for private values. In particular
    # a password or account may contain a dot followed by a title-case word.
    guarded = sorted((hit for hit in (*base, *hits) if hit.kind in _MASKS), key=lambda hit: hit.start)
    ends = tuple(accumulate((hit.end for hit in guarded), max))
    for hit in hits:
        if hit.kind == 'domain':
            boundary = bisect_right(prose, hit.start)
            if boundary < len(prose) and prose[boundary] < hit.end:
                protection = bisect_left(guarded, hit.end, key=lambda item: item.start)
                if not protection or ends[protection-1] <= hit.start:
                    continue
        yield hit


def pdf_line_wraps(text, *, preserve=False):
    wraps = tuple(_WRAP.finditer(text))
    prose = () if preserve else tuple(_pdf_prose_breaks(text, wraps))
    if not prose:
        return wraps
    # Before flattening a table cell, retain any break the former scan
    # needed to recognize a complete credential, account or other value.
    needed = set()
    for hit in _pdf_review_candidates(text, 'en', wraps, prose):
        left = bisect_right(prose, hit.start)
        right = bisect_left(prose, hit.end)
        needed.update(prose[left:right])
    skipped = set(prose) - needed
    return tuple(wrap for wrap in wraps if wrap.start() not in skipped)


_NORMALIZED_EXTRAS = tuple(map(key, EXTRA_PARTICLES))
_EXTRA_ENDINGS = frozenset(_NORMALIZED_EXTRAS)
_CHAT_SUFFIX = '|'.join((SUFFIX, *_NORMALIZED_EXTRAS))


def private_pattern(hidden, *, chat_names=False):
    """Compare numeric tokens, short words and longer private values in key() views."""
    if isinstance(hidden, str):
        hidden = (hidden,)
    values = sorted({key(value) for value in hidden if value}, key=lambda s: (-len(s), s))
    whole, short_names, literals, nested, numbers = [], [], [], [], []
    for value in values:
        # Measure composed characters, not the NFD jamo used for comparison.
        token = normalize('NFC', value)
        if token.isdecimal():
            # A UID is not part of a larger number, port, version or host.
            numbers.append(re.escape(value))
            if _ACCOUNT_PART.fullmatch(token):
                # A previously masked cloud account can also occur in the
                # middle of a resource path, with no visible field label.
                literals.append(rf'(?<!\d)(?<!\d[.,:/-]){re.escape(value)}(?!\d|[.,:/-]\d)')
            elif len(token) > 3:
                # Keep protecting a numeric secret embedded between letters
                # of a longer credential, e.g. a code within a key.
                nested.append(re.escape(value))
        elif not token.isalnum() or len(token) > 3:
            literals.append(re.escape(value))
        elif chat_names and token.isalpha():
            short_names.append(re.escape(value))
        else:
            whole.append(re.escape(value))
    if nested:
        literals.append(r'(?<=[a-z])(?:' + '|'.join(nested) + r')(?=[a-z])')
    word = r'[\w\u0300-\u036f]'
    link = r'[-.‐‑]'
    if numbers:
        choices = '|'.join(numbers)
        literals.append(rf'(?=\d)(?:(?<!{word})(?<!{word}{link})|{_NUMBER_CUES})'
                        rf'(?<!\d[,:/])(?:{choices})(?![,:/]\d|{link}{word}){_NUMBER_END}')
    # A manual mask has no alias entry. It still needs the same boundaries
    # as registered spellings in questions, replies and name search drafts.
    titled = [v for v in short_names if takes_title(v)]
    for tokens, suffix in ((whole, SUFFIX), (short_names, _CHAT_SUFFIX), (titled, FOLDED_TITLE_PATTERN)):
        if tokens:
            choices = '|'.join(tokens)
            literals.append(rf'(?<!{word})(?<!{word}{link})(?:{choices})(?!{link}{word})'
                            rf'(?=(?:{suffix})?(?!{word}))')
    return re.compile('|'.join(literals)) if literals else None


def contains_private(value, hidden):
    """Use the same width, case, whitespace and composition rules as aliases."""
    if hidden is None:
        return False
    pattern = hidden if isinstance(hidden, re.Pattern) else private_pattern(hidden)
    return bool(pattern and pattern.search(key(value)))


def _disjoint(spans):
    """Most specific private policy wins, independent of candidate order."""
    last = None
    for hit in sorted(spans, key=lambda h: (h.start, -h.end, h.uncertain)):
        if last is None or hit.start >= last.end:
            if last:
                yield last
            last = hit
            continue
        if last.kind not in _MASKS and hit.kind not in _MASKS:
            if hit.end > last.end:
                last = _Span(last.start, hit.end, 'mask', True, 'conflict')
            continue
        # Never turn a phone-shaped account or password into an exception.
        locks = [h for h in (last, hit) if h.kind in _MASKS and h.kind != 'mask']
        if not locks:
            # A repeated name cannot make an individual policy decision
            # eligible for bulk changes at the same location.
            if 'policy' in (last.rule, hit.rule):
                if (last.start, last.end) == (hit.start, hit.end):
                    last = last if last.rule == 'policy' else hit
                else:
                    last = _Span(last.start, max(last.end, hit.end), 'secret', rule='nested')
            else:
                last = _Span(last.start, max(last.end, hit.end), 'mask', True, 'conflict')
            continue
        lock = next((h for h in locks if not may_disclose(h.kind, h.rule)), locks[0])
        end = max(last.end, hit.end)
        if len(locks) == 1 and (last.start != lock.start or end != lock.end):
            last = _Span(last.start, end, 'secret', rule='nested')
        else:
            last = replace(lock, start=last.start, end=end)
    if last:
        yield last


def _repeated(text, spans, *, chat_names=False):
    seeds, confirmed, account_numbers = {}, set(), set()
    whole_words, numbers = set(), {}
    for span in spans:
        if span.global_evidence:
            value = text[span.start:span.end]
            seeds.setdefault(key(value), span.kind)
            confirmed.add((value, span.kind))
        elif span.rule == 'identity-number':
            token = key(text[span.start:span.end])
            if token.isdecimal():
                numbers.setdefault(token, 'number')
            else:
                seeds.setdefault(token, 'number')
        elif span.kind == 'number' and _ACCOUNT_PART.fullmatch(text[span.start:span.end]):
            account_numbers.add(text[span.start:span.end])
        elif span.kind == 'secret' and not span.uncertain:
            raw = text[span.start:span.end]
            if len(raw) >= 4 or raw.isalpha():
                token = key(raw)
                if token.isdecimal():
                    numbers[token] = 'secret'
                    continue
                seeds[token] = 'secret'
                if len(normalize('NFC', token)) <= 3:
                    whole_words.add(token)
    # A previously identified account number may also occur in a bare
    # resource with no host, scheme or explicit label.
    if account_numbers:
        for part in _ACCOUNT_PART.finditer(text):
            if part[0] in account_numbers:
                yield _Span(*part.span(), 'number', rule='repeated')
    # Only the chat path opts into additional name and private spellings.
    pattern = word_pattern(seeds, extra_particles=EXTRA_PARTICLES if chat_names else ())
    if not pattern and not numbers:
        return
    view, positions = comparison(text)
    if numbers:
        # Keep the seed policy above. Once confirmed, use the same decimal
        # boundaries here as in follow-up questions and local reply warnings.
        for match in private_pattern(numbers).finditer(view):
            yield _Span(positions[match.start()], positions[match.end()], numbers[match[0]], rule='repeated')
    if pattern:
        private_words = private_pattern(whole_words, chat_names=chat_names)
        for match in pattern.finditer(view):
            if match[0] in whole_words and not private_words.match(view, match.start()):
                continue
            if match.start() in positions and match.end() in positions:
                start, end = positions[match.start()], positions[match.end()]
                if not re.search(r'[\r\n\t]', text[start:end]):
                    kind = seeds[match[0]]
                    if (match.lastgroup == 'title' or match['particle'] in _EXTRA_ENDINGS) and kind not in ('person', 'organization'):
                        if kind != 'secret' or not normalize('NFC', match[0]).isalpha():
                            continue
                    uncertain = kind not in ('secret', 'number') and (text[start:end], kind) not in confirmed
                    yield _Span(start, end, kind, uncertain, 'repeated')


def definite_copy_values(text, *, kind='txt'):
    """Find newly covered private values for a fresh protected Work review."""
    yield from _bank_numbers(text)
    kind = kind.lstrip('.')
    table_ids = ()
    if kind in ('csv', 'xlsx', 'md'):
        view = _markdown_fields(text) if kind == 'md' else text
        table_ids = tuple(hit for hit in table_candidates(view, kind).values
                          if hit.rule == 'identity-number' and text[hit.start:hit.end] == view[hit.start:hit.end])
    private = (*_labeled_credentials(text), *_labeled_credentials(text, _WORK_KEY_LABEL),
               *_private_identifiers_and_tokens(text), *table_ids)
    yield from private
    yield from _repeated(text, private)


# A bounded Markdown discovery view. The original text and character
# positions stay authoritative for spans, rendering and restoration.
_MD_FENCE = re.compile(r'^[ ]{0,3}(`{3,}|~{3,})')
_MD_INLINE = re.compile(
    r'(?<![`\\])(?P<ticks>`++)(?P<code>(?:(?!(?<!`)(?P=ticks)(?!`))[^\r\n])+?)'
    r'(?<!`)(?P=ticks)(?!`)'
    r'|(?<![\w*\\])\*\*(?![*\s])(?P<bold>[^*|\r\n]+?)(?<![\s\\])\*\*(?![\w*])'
    r'|(?<![\w_\\])__(?![_\s])(?P<strong>(?:[^_|\r\n]|_(?!_))+?)(?<![\s_\\])__(?![\w_])'
)


def _blank_markup(match):
    if match['code'] is not None:
        body = match['code']
        # A code assignment/example is literal. Read the field from
        # the surrounding human-readable text.
        if re.search(r'[:：=`]', body):
            return match[0]
        mark = len(match['ticks'])
    else:
        body = match['bold'] or match['strong']
        mark = 2
        if body.startswith('`') and (nested := _MD_INLINE.fullmatch(body)) and nested['code']:
            body = _blank_markup(nested)
    return ' ' * mark + body + ' ' * mark


def _markdown_fields(text):
    if not any(marker in text for marker in ('`', '**', '__')):
        return text
    lines = []
    fence = ''
    for line in text.splitlines(keepends=True):
        marker = _MD_FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = ''
        elif marker:
            fence = marker[1]
        else:
            line = _MD_INLINE.sub(_blank_markup, line)
        lines.append(line)
    return ''.join(lines)


def _markdown_candidates(text, tables, original):
    view = _markdown_fields(text)
    if view == text:
        yield from original
        return
    marked_tables = table_candidates(view, 'md')
    fields = tuple(hit for hit in (*marked_tables.values, *_fields(view))
                   if hit.kind in ('person', 'organization', 'system', 'number', 'name', 'document')
                   and hit.rule in ('field', 'column', 'birth-date', 'number', 'identity-number')
                   and not tables.is_header(hit.start, hit.end)
                   and not marked_tables.is_header(hit.start, hit.end)
                   and text[hit.start:hit.end] == view[hit.start:hit.end])
    exact = {(hit.start, hit.end, hit.kind, hit.rule) for hit in fields}
    for hit in original:
        if hit.kind in _NAMES:
            raw = text[hit.start:hit.end]
            viewed = view[hit.start:hit.end]
            if raw != viewed:
                start = hit.start + len(viewed) - len(viewed.lstrip())
                end = hit.start + len(viewed.rstrip())
                # A previously detected alias may include the paired markup
                # in its raw value. Prefer the same exact underlying alias.
                # Keep original mask evidence and every other legacy hit.
                if (start, end, hit.kind, hit.rule) in exact:
                    continue
        yield hit
    yield from fields


def detect(text, *, language='ko', protected=(), reserved=(), kind='md', limit_aliases=True, chat_names=False):
    """Return one disjoint plan, retaining types for mask-only review when requested."""
    validate_text(text)
    excluded = list(protected)
    if not all(type(left) is type(right) is int and 0 <= left < right <= len(text)
               for left, right in excluded):
        raise ValueError('invalid-protected-span')
    used = {key(label) for label in reserved}
    for marker in _MARKER.finditer(text):
        used.add(key(marker[0]))
        excluded.append(marker.span())
    tables = table_candidates(text, kind)
    fields = tables.values
    layout = 'txt' if kind in ('xlsx', 'pdf') else kind
    ordinary = (h for h in _candidates(text, language, layout, tables)
                if not tables.is_header(h.start, h.end))
    private = tuple(_private_identifiers_and_tokens(text))
    wrapped = ()
    if kind == 'pdf':
        ordinary = tuple(ordinary)
        wraps = tuple(_WRAP.finditer(text))
        prose = tuple(_pdf_prose_breaks(text, wraps, tables))
        wrapped = _pdf_review_candidates(text, language, wraps, prose, (*fields, *ordinary, *private))
    original = (*fields, *ordinary, *wrapped, *private)
    if layout == 'md':
        original = tuple(_markdown_candidates(text, tables, original))
    known = tuple(_disjoint(original))
    # A single spelling cannot be restored in one field and kept private in
    # another. A literal used as a secret takes precedence in the whole copy.
    hidden = private_pattern((text[h.start:h.end] for source in (original, known) for h in source
                              if h.kind in _MASKS and h.kind != 'mask'), chat_names=chat_names)
    # A contact disclosure must not reveal a password, bank number or other
    # restricted value that also occurs in a different field.
    restricted = private_pattern((text[h.start:h.end] for h in original
                                  if h.kind in _MASKS and h.kind != 'mask' and not may_disclose(h.kind, h.rule)),
                                 chat_names=chat_names)
    repeated = (h for h in _repeated(text, known, chat_names=chat_names)
                if not tables.is_header(h.start, h.end))
    hits = _disjoint((*known, *repeated))
    assigned = {}
    counts = Counter()
    detections = []
    skip = iter(sorted(excluded))
    blocked = next(skip, None)
    for hit in hits:
        while blocked and blocked[1] <= hit.start:
            blocked = next(skip, None)
        if blocked and blocked[0] < hit.end:
            # A marker itself is immutable. If a larger credential or contact
            # contains it, hiding the whole value takes precedence. A user
            # selection alone must never exempt a private value from masking.
            if hit.kind not in _MASKS or hit.kind == 'mask':
                continue
            if (blocked[0] <= hit.start and hit.end <= blocked[1]
                    and _MARKER.fullmatch(text, *blocked)):
                continue
        raw = text[hit.start:hit.end]
        kind = hit.kind
        uncertain = hit.uncertain
        if (kind in _NAMES and contains_private(raw, hidden)
                or (may_disclose(kind, hit.rule) or hit.rule == 'policy') and contains_private(raw, restricted)):
            kind, uncertain = 'secret', False
        if kind in _NAMES and raw not in assigned:
            if limit_aliases and (len(assigned) >= NAMES_COUNT or len(raw) > NAME_CHARACTERS):
                kind, uncertain = 'mask', True
            else:
                while True:
                    counts[kind] += 1
                    label = label_for(kind, counts[kind], language)
                    if key(label) not in used:
                        break
                assigned[raw] = label
                used.add(key(label))
        reversible = kind in _NAMES
        replacement = assigned[raw] if reversible else ('〔가림〕' if language == 'ko' else '〔Masked〕')
        detections.append(Detection(hit.start, hit.end, kind, replacement, reversible, uncertain,
                                    hit.rule if kind == hit.kind else 'nested' if kind == 'secret' else 'limit'))
    return tuple(detections)
