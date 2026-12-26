"""Local credential rules. Findings contain locations and categories only."""
import json
import re

from .codec import RecordError

# These two patterns retain the exact token families used by the execution gate.
KEY_OR_BEARER = r"sk-[A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer\s+[A-Za-z0-9._-]{12,}"
PROVIDER_TOKEN = r"gh[pousr]_[a-z0-9]{20,}|github_pat_[a-z0-9_]{20,}|AKIA[A-Z0-9]{16}"

_TOKEN = re.compile(r"(?<![a-z0-9])(?:" + KEY_OR_BEARER + "|" + PROVIDER_TOKEN +
                    r"|-----BEGIN PGP PRIVATE KEY BLOCK-----|sk_live_[a-z0-9]{16,})", re.I | re.ASCII)
_URL = re.compile(r"[a-z][a-z0-9+.-]{0,30}://[^/\s:@]+:([^/@\s]+)@", re.I | re.ASCII)
_FIELD = (r"""(?<![\w-])["']?(?:[a-z][a-z0-9]*[_-])*(?:password|passwd|secret|"""
          r"""api[_-]?key|(?:secret|private|access)[_-]key|(?:auth|access|refresh)[_-]?token|token)["']?[ \t]*""")
_ASSIGN = re.compile(_FIELD + r"(?:=(?!=|>)|:)[ \t]*", re.I | re.ASCII)
_VALUE = re.compile(r"""(?:"([^"\n]*)"|'([^'\n]*)'|([^\s,;\]#]+))""")
_CONTINUED = re.compile(r"^[ \t]*[{,]?[ \t]*" + _FIELD + r":[ \t]*\Z", re.I | re.ASCII)
_ENV_READ = re.compile(
    r"(?:process\.env\.[A-Za-z_]\w*|os\.(?:getenv|environ\.get)\(['\"][A-Za-z_]\w*['\"]\)"
    r"|os\.environ\[['\"][A-Za-z_]\w*['\"]\]|\$\{\{[ \t]*(?:secrets|env)\.[A-Za-z_]\w*[ \t]*\}\})"
    r"(?=[ \t]*(?:$|[,;#)}\]]))", re.ASCII)
_CODE_SUFFIXES = ('.py', '.js', '.ts', '.tsx', '.jsx', '.go', '.java', '.cs', '.rs', '.kt')
_IDENT = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
_LOOKUP_KEY = r"""['"][A-Za-z_]\w*['"]"""
_NAME_ARGS = _IDENT + r"(?:[ \t]*,[ \t]*" + _IDENT + r")*"
# Accept plain references, indexed settings, and calls with variable arguments.
# Match the complete expression so a literal fallback still receives scrutiny.
_CODE_EXPRESSION = re.compile(
    rf"(?:{_IDENT}(?:\(\)|\[{_LOOKUP_KEY}\]|\([ \t]*{_NAME_ARGS}[ \t]*\))?"
    rf"|{_IDENT}\.getItem\({_LOOKUP_KEY}\))(?=[ \t]*(?:$|[,;#:)}}\]]))", re.ASCII)
_MAPPING_CHILD = re.compile(r"""^(?:[A-Za-z_][\w.-]*|"[^"]+"|'[^']+'):(?=[ \t]|$)""")

_REFERENCE = re.compile(
    r"(?:\$\{[A-Za-z_]\w*\}|\$(?:env:)?[A-Za-z_]\w*|%[A-Za-z_]\w*%|"
    r"<(?:your-api-key|your-password|redacted)>)\Z", re.ASCII)

REVIEW_HEADER = b'Colvia Git review v4\n'
ASSET_REVIEW_HEADER = b'Colvia Git asset review v1\n'

# Only file signatures are identified. Asset payloads are never rendered as text.
_ASSET_SIGNATURES = {
    'png': ('PNG', (b'\x89PNG\r\n\x1a\n',)),
    'jpg': ('JPEG', (b'\xff\xd8\xff',)),
    'jpeg': ('JPEG', (b'\xff\xd8\xff',)),
    'gif': ('GIF', (b'GIF87a', b'GIF89a')),
    'webp': ('WebP', (b'RIFF',)),
    'ico': ('ICO', (b'\x00\x00\x01\x00',)),
    'woff': ('WOFF', (b'wOFF',)),
    'woff2': ('WOFF2', (b'wOF2',)),
    'ttf': ('TTF', (b'\x00\x01\x00\x00', b'true')),
    'otf': ('OTF', (b'OTTO',)),
}
_BLOCKED_EXTENSIONS = frozenset("""
    pdf zip zipx tar tgz gz gzip bz2 tbz tbz2 xz txz 7z rar zst jar war
    p12 pfx jks keystore db db3 sqlite sqlite3 mdb accdb
    exe dll com msi sys scr elf so dylib wasm
""".split())


def file_extension(path):
    _, dot, suffix = path.rsplit('/', 1)[-1].rpartition('.')
    return suffix.lower() if dot else ''


def opaque_review_path(path):
    ext = file_extension(path)
    return ext in _BLOCKED_EXTENSIONS or ext in _ASSET_SIGNATURES


def asset_review_prefix(assets):
    if not assets:
        return REVIEW_HEADER
    return ASSET_REVIEW_HEADER + json.dumps(assets, sort_keys=True, ensure_ascii=True).encode('ascii') + b'\n'


LINE_LIMIT = 256 * 1024


class GitContentRefusal(RecordError):
    def __init__(self, category, where, line):
        codes = {'uninspectable': 'git-content-uninspectable', 'protected-path': 'git-protected-path',
                 'protected-copy': 'git-protected-copy'}
        super().__init__(codes.get(category, 'git-credential-blocked'))
        self.finding = dict(category=category, location=where, line=line)


def protected_git_path(path):
    """Match complete components in Colvia's canonical repository-relative path."""
    *parents, filename = path.lower().split('/')
    return (filename in ('.env', '.env.local', '.env.production', '.netrc', '_netrc')
            or filename.endswith(('.tfstate', '.tfstate.backup'))
            or re.search(r'\.tfstate\.[0-9]+\.backup\Z', filename) is not None
            or file_extension(path) in ('p12', 'pfx', 'jks', 'keystore')
            or 'secrets' in parents)


_NPM_AUTH = {'_auth', '_authtoken', '_password', 'password', 'key'}
_NPM_ENV = re.compile(r"\$\{[A-Za-z_][A-Za-z_0-9]*\??\}")


def _npm_uncomment(text):
    # In an unquoted INI value a backslash escapes the next delimiter.
    escaped = False
    for index, char in enumerate(text):
        if not escaped and char in ';#':
            return text[:index].rstrip()
        escaped = char == '\\' and not escaped
    return text


def npm_auth_value(line):
    """Return the raw value for each auth assignment, including duplicates."""
    # npm's INI reader treats a BOM like whitespace when trimming a key.
    line = line.replace('\ufeff', ' ').strip()
    if not line or line.startswith(('#', ';', '[')):
        return None
    key, separator, value = line.partition('=')
    key = key.strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
        key = key[1:-1] if key[0] == "'" else key
        if key.startswith('"'):
            try:
                key = json.loads(key)
            except ValueError:
                pass
    else:
        key = _npm_uncomment(key)
    name = key.rsplit(':', 1)[-1].removesuffix('[]').lower()
    if name not in _NPM_AUTH:
        return None
    if not separator:
        return 'true'  # An INI setting without an equals sign has an implicit value.
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    # Escaped delimiters are literal data. Leave them in the value to fail closed.
    value = _npm_uncomment(value)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def category(line, where=''):
    for match in _TOKEN.finditer(line):
        if match[0].casefold().rstrip('.') != 'bearer authentication' or line[:match.start()].rstrip().endswith(':'):
            return 'key-or-token'
    for match in _URL.finditer(line):
        if not _REFERENCE.fullmatch(match[1]):
            return 'url-credential'
    if where.rsplit('/', 1)[-1].lower() == '.npmrc':
        value = npm_auth_value(line)
        if value is not None:
            if value and not _NPM_ENV.fullmatch(value):
                return 'npm-auth-literal'
            # Keep the ordinary assignment check for other values in the line,
            # including configuration examples written in a trailing comment.
            line = line.partition('=')[2]
    for field in _ASSIGN.finditer(line):
        match = _VALUE.match(line, field.end())
        if match is None:
            continue
        value = next(group for group in match.groups() if group is not None)
        quoted = match[3] is None
        if quoted and value.startswith('${{') and _ENV_READ.fullmatch(value):
            continue
        if not quoted:
            if _ENV_READ.match(line, match.start(3)):
                continue
            if where.lower().endswith(_CODE_SUFFIXES) and _CODE_EXPRESSION.match(line, field.end()):
                continue
            if value.rstrip('}') in ('null', 'true', 'false') or value.startswith(('{"', "{'")) or value in ('{', '['):
                # Nested fields and recognized tokens still receive their own checks.
                continue
        if value and not _REFERENCE.fullmatch(value):
            return 'credential-assignment'
    return None


def screen_candidate(changes, body, message, identity, operation):
    inspect_chunks([operation.encode()], 'operation')
    inspect_chunks([message.encode()], 'commit-message')
    for field, value in identity.items():
        inspect_chunks([value.encode()], 'author-' + field)
    assets = {}
    for number, path in enumerate(sorted(changes), 1):
        inspect_chunks([path.encode()], 'path-' + str(number))
        if changes[path] is not None:
            if protected_git_path(path):
                raise GitContentRefusal('protected-path', path, None)
            ext = file_extension(path)
            if ext in _BLOCKED_EXTENSIONS:
                raise GitContentRefusal('uninspectable', path, None)
            if ext in _ASSET_SIGNATURES:
                name, signatures = _ASSET_SIGNATURES[ext]
                header = bytearray()
                for chunk in body(path):
                    # Exhaust the stream so the retained body digest is verified.
                    if len(header) < 12:
                        header.extend(chunk[:12 - len(header)])
                if not header.startswith(signatures) or (ext == 'webp' and header[8:12] != b'WEBP'):
                    raise GitContentRefusal('uninspectable', path, None)
                assets[path] = name
            else:
                inspect_chunks(body(path), path)
    return assets


def inspect_chunks(chunks, where):
    """Stream bounded UTF-8 lines; keep split UTF-8 and split tokens together."""
    pending = bytearray()
    number = 1
    continued = False

    def inspect_line(raw):
        nonlocal continued
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            raise GitContentRefusal('uninspectable', where, number) from None
        if any((ord(c) < 32 or 127 <= ord(c) <= 159) and c not in '\r\t' for c in text):
            raise GitContentRefusal('uninspectable', where, number)
        if number == 1 and text.lstrip('\ufeff').startswith(('%PDF-', '-----BEGIN PGP MESSAGE-----')):
            raise GitContentRefusal('uninspectable', where, number)
        # A quoted JSON scalar may follow the field on the next line.
        text = text.rstrip('\r')
        if '\r' in text and where.rsplit('/', 1)[-1].lower() == '.npmrc':
            raise GitContentRefusal('uninspectable', where, number)
        child = text.lstrip()
        if continued and child and not child.startswith('#') and not _MAPPING_CHILD.match(child):
            found = category('password: ' + child, where)
            if found:
                raise GitContentRefusal(found, where, number)
        if child and not child.startswith('#'):
            continued = bool(_CONTINUED.search(text))
        found = category(text, where)
        if found:
            raise GitContentRefusal(found, where, number)

    for chunk in chunks:
        parts = chunk.split(b'\n')
        for i, part in enumerate(parts):
            if i:
                inspect_line(pending)
                pending.clear()
                number += 1
            if len(pending) + len(part) > LINE_LIMIT:
                raise GitContentRefusal('uninspectable', where, number)
            pending.extend(part)
    inspect_line(pending)


# The copy reviewer needs every value and its boundaries. Keep these additions
# separate from Git's first-finding policy and its file-specific exclusions.
# The word boundary belongs outside optional Markdown emphasis. A closing
# marker may precede the colon or follow it. Plain assignments keep stars
# in the value (for example an already masked password).
_COPY_LEFT = r'(?<![\w-])'
_EMPHASIS = r'(?:\*{1,3}|_{1,3})'
# Only absorb known label qualifiers. A parenthesized password can itself
# be the value and must never disappear into a generic suffix match.
_QUALIFIER = (r'[ \t]*(?:(?:초기|임시|기본|현재|신규)(?:[ \t]*값)?|변경[ \t]*[전후]|관리자|로그인|접속|'
              r'initial|temporary|default|current|new|admin|login)[ \t]*')
_COPY_FIELD = re.compile(
    _COPY_LEFT + r'(?P<opening>'+_EMPHASIS+r')?(?:' + _FIELD.removeprefix(_COPY_LEFT)
    + r"""|["']?(?:비밀[ \t]*(?:번호|키)|암호|비번|패스[ \t]*워드|"""
    r"""pw(?![a-z0-9_])|(?:인증|서비스)[ \t]*키|"""
    r"""(?:(?:접근|액세스|인증|갱신|리프레시|세션)[ \t]*)?토큰|API[ \t]*"""
    + _EMPHASIS + r"""?(?:키|key|토큰|token)|(?:private|secret|access)[ \t]+key|"""
    r"""(?:auth|access|refresh|session)[ \t]+token)["']?[ \t]*)"""
    + rf"""(?:(?:\({_QUALIFIER}\)|\[{_QUALIFIER}\]|（{_QUALIFIER}）)(?:["'](?=[ \t]*[:：=]))?[ \t]*)?"""
    + r'(?:'+_EMPHASIS+r'[ \t]*)?', re.I | re.ASCII)
_COPY_ASSIGN = re.compile(
    _COPY_FIELD.pattern + r'(?:(?:[은는][ \t]*)?(?:=(?!=|>)|[:：])(?P=opening)?[ \t]*|'
    r'(?P<phrase>[은는][ \t]+|(?<=[ \t])is[ \t]+))', re.I | re.ASCII)
_COPY_QUOTED = re.compile(r'''"((?:\\.|[^"\\]++)*)"|'((?:\\.|[^'\\]++)*)'|“([^”]*)”|‘([^’]*)’''', re.S)
# Keep punctuation in unquoted values, except structural delimiters.
_COPY_WORD = re.compile(r"""(?:[^\s,;|&"'\]}]++|&(?![\w.-]+=)|[\]}](?=[\w!@#$%+-]))+""")
_COPY_MARKER = r"〔(?:가림|Masked)〕"
_COPY_PLACEHOLDER = re.compile(
    _COPY_MARKER + r"[.!?。]?|\*{3,}|\.{3}|…|<redacted>|\[redacted\]|null|true|false", re.I)
_COPY_BREAK = re.compile(r'(?:\r\n?|\n)[ \t]*')
_COPY_BEARER = re.compile(
    r'(?<![a-z0-9])(Authorization[ \t]*:[ \t]*)?Bearer\s+(?:'+_COPY_MARKER+r')?([a-z0-9._~+/=-]+)',
    re.I | re.ASCII)
# Use complete words and cells. A matching prefix can still be part of a password.
_POLICY_WORD = re.compile(r'\d+(?:[-~]\d+)?(?:자|자리|일|개월|글자|문자|회)(?:마다)?')
_AMOUNT = r'[0-9]{1,6}(?:[-~][0-9]{1,6})?'
_REQUIREMENT = re.compile(
    r'(?:필수|선택|미정|해당 없음|사용 안 함|별도 제공|암호화 저장|'
    r'required|optional|disabled|enabled|expired|pending|not set|'
    r'(?:영문·숫자 포함 )?'
    rf'(?:최소 |최대 )?{_AMOUNT}[ \t]*(?:자|자리|글자|문자)(?:[ \t]*(?:이상|이하))?'
    rf'(?:,[ \t]*(?:특수문자 포함|(?:분기별|정기|매월|매년|{_AMOUNT}일마다)[ \t]*변경))?|'
    rf'{_AMOUNT}[ \t]*(?:초|분|시간|일|개월)(?:[ \t]+(?:이?후|뒤)[ \t]+'
    r'(?:만료됩니다|만료되어야 합니다)|'
    r'[ \t]*(?:이?후|뒤|미사용 시|동안 사용하지 않으면)[ \t]*만료(?:된다|되어야 한다)?)?|'
    rf'(?:(?:at least|at most|minimum|maximum) )?{_AMOUNT}\+?[ \t]+(?:characters?|digits?)'
    r'(?: minimum| maximum| with symbols|, (?:changed|rotated) (?:monthly|quarterly|annually))?|'
    rf'(?:expires after )?{_AMOUNT}[ \t]+(?:seconds?|minutes?|hours?|days?|months?)'
    r'(?: after (?:login|inactivity))?)[.。]?(?=[ \t\r\n,;\u00a0]|\Z|\([ \t]*(?:예|example|e\.g\.))',
    re.I | re.ASCII)
_POLICY_NOTE = re.compile(
    r'(?:\((?:권장|필수|선택|recommended|optional|required)\)|'
    r'\([가-힣]+(?:[,·][ \t]*[가-힣]+){1,6}[ \t]+[가-힣]+\)|'
    r'(?:(?!(?:실제)?값은[ \t])[가-힣]+[ \t]+)+[가-힣]+(?:세요|십시오|합니다|됩니다|습니다|입니다)[.。])'
    r'(?=[ \t\r\n]|\Z)', re.I)
# A parenthesized value already has a known boundary. Preserve a following
# prose sentence without treating a second value as part of the note.
_AFTER_GROUP = re.compile(
    r'(?:[A-Z][a-z]+(?:[ \t]+[a-z]+)+|[가-힣]+(?:세요|십시오|합니다|됩니다|습니다|입니다))[.。]'
    r'(?=[ \t\r\n]|\Z)')
_POLICY_DETAIL = re.compile(
    r'(?P<label>(?:(?:실제[ \t]*)?값은[ \t]+|value[ \t]+is[ \t]+|'
    r'(?:초기|기본)값[ \t]+|(?:값|value|current)[ \t]*[:：=][ \t]*))?'
    r'(?:\((?P<group>[^()\r\n]+)\)[.。]?|(?P<word>[^ \t\r\n]+))(?=[ \t\r\n]|\Z)', re.I)
_SPACE = re.compile(r'[ \t]*')
_COPY_COMMENT = re.compile(r'[^\r\n]*')
_SECOND_WORD = re.compile(r'(?=.*[a-zA-Z])(?=.*\d)[a-zA-Z0-9.!@#$%_*+-]{6,}')
_REST = re.compile(r'[^\r\n|,;]*')
_COPY_END = re.compile(r'[ \t]*(?:$|[\r\n,;|&#}\]]|(?:입니다|입니다만|이다)[.。]?(?=\s|$))')
_COPULA = re.compile(r'(?:입니다|이다|이고|이며)[.。]?$')
_NEXT_FIELD = re.compile(r'''["']?[\w.-]+["']?[ \t]*[:=：]''')


# Review complete technical specifications and quantities. A single
# Korean word or an alphanumeric prefix does not identify a policy.
_DESCRIPTION = re.compile(r'[^|\r\n]{1,512}(?=[|\r\n]|\Z)')
_STANDARD = re.compile(
    r'(?<![\w-])(?:SHA-?(?:1|224|256|384|512)|(?:AES|ARIA|SEED)-?(?:128|192|256)(?:-GCM|-CBC)?|'
    r'bcrypt\(cost [0-9]{1,2}\)|OAuth2\.0|JWT[ \t]*\((?:RS|HS|ES)(?:256|384|512)\))'
    r'(?:으로|로|을|를|은|는)?(?=[ \t,。.)]|\Z)', re.I)
_MEASURE = re.compile(
    r'(?<![\w-])[0-9]{1,4}(?:,[0-9]{3})*(?:\.[0-9]{1,3})?(?:[-~][0-9]{1,4})?'
    r'(?:자리|자|회|번|개월|년|주|일|시간|분|초|원|건|개|종류|종|가지)(?:마다|당|으로|에|간|의|씩)?(?=[ \t,.)。]|\Z)')
_SCALED = re.compile(r'[0-9]{1,5}(?:\.[0-9]{1,3})?(?:[KMB]|만|억)', re.I)
_JDBC = re.compile(r'\bjdbc:oracle:thin:[^/\s:@]+/([^@\s]+)@', re.I | re.ASCII)
# Only remove well-delimited examples from the prose scan. Keep their
# original offsets so the payload is forbidden even without its label.
_GROUPED_EXAMPLE = re.compile(
    r'\([ \t]*(?:(?:예(?:시)?|example)[ \t]*[:：=]|e\.g\.[,:]?)[ \t]*+'
    r'(?P<literal>[^()\r\n|]{1,512})\)[.。]?', re.I)
_SAMPLE_WORD = re.compile(_COPY_QUOTED.pattern + r'|[^ \t,;]+')
_EXAMPLE = re.compile(
    r'(?<!\w)(?:(?:default|initial|current|temporary)(?:[ \t]+value)?(?:[ \t]*[:=][ \t]*|[ \t]+is[ \t]+)|'
    r'(?:초기|기본|임시)[ \t]*[:：=][ \t]*|'
    r'(?:예(?:시)?|example|초깃값|(?:초기|기본|실제|현재|임시)[ \t]*값)'
    r'''(?:[ \t]*[:：=][ \t]*|[은는][ \t]+|[ \t]+(?=["'“‘])))''', re.I)
_ID_PAIR = re.compile(r'[^/\s]+[ \t]*/[ \t]*')
_MIXED = re.compile(r'(?=.*[A-Za-z])(?=.*[0-9]).{6,}|[0-9]{6,}|[가-힣]+[0-9]{2,}')
_DETAIL_WORD = re.compile(r'\S+')


def _description(value):
    """Recognise a whole policy, never exempt a field on its heading alone."""
    if len(value) > 512:
        return False
    words, standards = _STANDARD.subn('', value)
    words, units = _MEASURE.subn('', words)
    if not (standards or units):
        return False
    # Limit prose to words and separators. Trailing literals, quoted values,
    # more digits and glued suffixes must still go through the normal checks.
    return bool((standards or (' ' in value and re.search('[가-힣]', words)))
                and re.fullmatch(r'[가-힣 \t,·().。]*', words))


_PROSE_WORD = re.compile(_COPY_QUOTED.pattern + "|" + _STANDARD.pattern + r"""|[^\s,;()"'“”‘’]+""", re.I)
_QUANTITY = re.compile(r'[0-9]{1,4}-(?:second|minute|hour|day|month|year|character|digit)s?', re.I)
_PROSE_PART = re.compile(r'[a-zA-Z가-힣]+(?:[/·+-][a-zA-Z가-힣]+)*|[0-9]{1,4}')
_MINIMUM = re.compile(r'[0-9]{1,4}\+(?=[ \t]+(?:characters?|digits?)(?:[ \t,;.)]|\Z))', re.I)
_PASSWORD_LABEL = re.compile(r'비밀[ \t]*번호|비번|암호|패스[ \t]*워드|passwd|password|pw', re.I)
_SHORT_NUMBER = re.compile(r'[0-9]{1,5}(?=(?:입니다|이다|이며|이고)?[.,;。]?(?:[ \t\r\n|]|\Z))')
_COUNT_UNIT = re.compile(
    r'[ \t]+(?:(?:자리|자|회|번|글자|개월|일|시간|분|초|개|건)'
    r'(?:마다|간|만|에|당|씩|으로|로|부터|까지|이상|이하)?'
    r'|(?:or[ \t]+(?:more|fewer|less)[ \t]+)?(?:characters?|digits?|days?|hours?|times?))'
    r'(?=[ \t.,;。]|\Z)', re.I)
_PARTICLE = re.compile(r'(?:으로|로|을|를|은|는)$')


def _sample_spans(sample):
    """Conceal even a second example and forbid each bare value in results."""
    for word in _SAMPLE_WORD.finditer(sample.string, *sample.span('literal')):
        first, last = word.span(word.lastindex or 0)
        if not _copy_reference(sample.string[first:last]):
            yield first, last


def _prose_literals(value, *, token):
    """Split only short explanations. Keep quotes and individual values mandatory."""
    if len(value) > 512 or value.startswith(('"', "'", '“', '‘')):
        return None
    hits = []
    if '(' in value:
        for sample in _GROUPED_EXAMPLE.finditer(value):
            hits.extend(_sample_spans(sample))
        value = _GROUPED_EXAMPLE.sub(lambda m: ' ' * len(m[0]), value)
        if not value.strip():
            return hits
    if re.search(r'[=:：\r\n]', value) or not re.search(r'\S[ \t]+\S', value):
        return None
    for m in _PROSE_WORD.finditer(value):
        if m.lastindex:
            if not _copy_reference(m[m.lastindex]):
                hits.append(m.span(m.lastindex))
            continue
        word = _COPULA.sub('', m[0]).rstrip('.。')
        if (not word or _copy_reference(word) or _STANDARD.fullmatch(word)
                or _MEASURE.fullmatch(word) or _QUANTITY.fullmatch(word) or _MINIMUM.match(value, m.start())
                or (token and _SCALED.fullmatch(word))):
            continue
        if _MIXED.fullmatch(word):
            # The attached particle may be part of a password. Cover both
            # spellings so a result cannot quote the bare literal.
            stem = _PARTICLE.sub('', word)
            if stem != word and _MIXED.fullmatch(stem):
                hits.append((m.start(), m.start()+len(stem)))
        elif word.isdecimal() and not m.start():
            return None
        elif _PROSE_PART.fullmatch(word) or not any(c.isalnum() for c in word):
            continue
        hits.append((m.start(), m.start()+len(word)))
    return hits


def _examples(value):
    """Check explicit embedded examples, even inside parenthesized notes."""
    for field in _EXAMPLE.finditer(value):
        if field.start() and (sample := _GROUPED_EXAMPLE.match(value, field.start()-1)):
            yield from _sample_spans(sample)
            continue
        if quoted := _COPY_QUOTED.match(value, field.end()):
            first, last = quoted.span(quoted.lastindex)
        elif word := _COPY_WORD.match(value, field.end()):
            first = word.start()
            raw = word[0]
            if field.start() and value[field.start()-1] == '(':
                raw = raw.removesuffix(')')
            last = first + len(_COPULA.sub('', raw))
        else:
            continue
        if not _copy_reference(value[first:last]):
            yield first, last


def copy_secret_label(value):
    label = value.strip().rstrip('*_').rstrip(':：=')
    return _COPY_FIELD.fullmatch(re.sub(r'^(?:초기|임시|관리자)[ \t]+', '', label)) is not None


def _copy_reference(value):
    return (not value or _REFERENCE.fullmatch(value) or _COPY_PLACEHOLDER.fullmatch(value)
            or _ENV_READ.fullmatch(value))


def _policy_tail(text, start):
    """Separate instructions from appended literals up to the next field."""
    cursor = start
    unknown = False
    hits = []
    while cursor < len(text) and text[cursor] not in '\r\n':
        if _COPY_ASSIGN.match(text, cursor):
            break
        if not unknown and (note := _POLICY_NOTE.match(text, cursor)):
            cursor = _SPACE.match(text, note.end()).end()
            continue
        if sample := _GROUPED_EXAMPLE.match(text, cursor):
            hits.extend(_sample_spans(sample))
            cursor = _SPACE.match(text, sample.end()).end()
            continue
        detail = _POLICY_DETAIL.match(text, cursor)
        if not detail:
            return None
        first, last = detail.span('group' if detail['group'] else 'word')
        value = text[first:last]
        if detail['word'] and (ending := _COPULA.search(value)):
            last = first + ending.start()
            value = text[first:last]
        if detail['group'] and _MEASURE.search(value) and _description(value) and not _EXAMPLE.search(value):
            # Quantities in an explanatory list can be a second constraint.
            cursor = _SPACE.match(text, detail.end()).end()
            continue
        if not re.fullmatch(_COPY_MARKER + r'[.。]?|\*{3,}', value):
            if value and (detail['label'] or detail['group'] or any(c.isdigit() for c in value)):
                hits.append((first, last))
            else:
                unknown = True
        cursor = _SPACE.match(text, detail.end()).end()
        if detail['group'] and (note := _AFTER_GROUP.match(text, cursor)):
            cursor = _SPACE.match(text, note.end()).end()
    # An unrecognised sentence cannot qualify a policy. Keep a mixed literal
    # covered even when the surrounding words have no reliable boundary.
    if unknown:
        return [(start, cursor), *hits] if hits else None
    return hits


def _copy_value(text, start, *, unclosed, phrase=False, document_label=False, token=False, line=None):
    """Yield a decoded scalar span and whether its boundary needs local review."""
    if (sample := _GROUPED_EXAMPLE.match(text, start)) and _COPY_END.match(text, sample.end()):
        for first, last in _sample_spans(sample):
            yield first, last, False
        return
    if document_label and (rule := _REQUIREMENT.match(text, start)):
        following = _SPACE.match(text, rule.end()).end()
        if following < len(text) and text[following] in ',;':
            following = _SPACE.match(text, following+1).end()
        if (literals := _policy_tail(text, following)) is not None:
            yield *rule.span(), True
            for first, last in literals:
                yield first, last, False
            return
    if line:
        # A following assignment has its own label and scalar boundaries.
        following = _COPY_ASSIGN.search(line[0])
        value = line[0][:following.start() if following else None].rstrip()
        if _description(value) or (token and _SCALED.fullmatch(value)):
            yield start, start + len(value), True
            return
        if (hits := _prose_literals(value, token=token)) is not None:
            yield start, start + len(value), True
            for first, last in hits:
                yield start + first, start + last, False
            return
        # Do not lose a trailing literal when the first word was a
        # requirement. Re-scan the entire suffix, including a prior mask.
        for word in _DETAIL_WORD.finditer(value):
            literal = _COPULA.sub('', word[0])
            if _STANDARD.match(literal) or not (_MIXED.fullmatch(literal) or literal.startswith(('〔', '***', '(〔', '(***'))):
                continue
            prefix = value[:word.start()].rstrip()
            if _description(prefix):
                literals = _policy_tail(text, start + word.start())
                if literals is not None:
                    yield start, start + len(prefix), True
                    for first, last in literals:
                        yield first, last, False
                    return
            break
    continued = False
    while line := _COPY_BREAK.match(text, start):
        continued = True
        start = line.end()
        if text.startswith('#', start):
            start = _COPY_COMMENT.match(text, start).end()
    # A missing curly closer rules out another match of that kind in the
    # same suffix. Straight quotes can be escaped and need their own scan.
    mark = text[start:start+1]
    quoted = None
    if start < unclosed.get(mark, len(text)):
        quoted = _COPY_QUOTED.match(text, start)
        if not quoted and mark in ('“', '‘'):
            unclosed[mark] = start
    if quoted:
        first, end = quoted.span(quoted.lastindex)
        if not _copy_reference(text[first:end]):
            yield first, end, False
        # A visible marker in quotes cannot exempt a literal appended to it.
        if _COPY_END.match(text, quoted.end()) or text[quoted.end():quoted.end()+1].isspace():
            return
        start = quoted.end()
    elif text.startswith(('"', "'", '“', '‘'), start):
        end = _REST.match(text, start).end()
        yield start, end, True
        return
    if _ENV_READ.match(text, start):
        return
    word = _COPY_WORD.match(text, start)
    if word is None or word[0] in ('{', '['):
        return
    end = word.end()
    if word[0].startswith('${') and text[end:end+1] == '}':
        end += 1
    if text[start:end+1].casefold() == '[redacted]':
        end += 1
    # Adjacent punctuation can be part of an unquoted password. Stop at
    # an actual field boundary and keep ordinary words available for review.
    while end < len(text) and text[end] in ",;|'\"":
        if _NEXT_FIELD.match(text, end+1) or _COPY_ASSIGN.match(text, end+1):
            break
        tail = _COPY_WORD.match(text, end+1)
        if not tail:
            break
        if text[end] in ',;' and tail[0].isalpha():
            yield *tail.span(), True
            break
        end = tail.end()
    value = text[start:end]
    ending = _COPULA.search(value)
    if ending:
        end = start + ending.start()
        value = text[start:end]
    following = _SPACE.match(text, end).end()
    # The marker consumes exactly one value. A separate token-like word
    # might be ordinary context. Offer alphanumeric words for review, but
    # conceal a mix of letters, numbers and symbols even after a marker.
    if not ending and following > end and not _COPY_ASSIGN.match(text, following):
        extra = _COPY_WORD.match(text, following)
        if extra and _SECOND_WORD.fullmatch(extra[0]):
            yield *extra.span(), extra[0].isalnum()
    if _copy_reference(value):
        return
    if continued and (value.endswith(':') or _COPY_ASSIGN.match(text, start)):
        return
    if value.casefold() == 'bearer' and (
            _COPY_BEARER.match(text, start) or text.startswith(('〔가림〕', '〔Masked〕'), following)):
        return
    rest = not (_COPY_END.match(text, end) or _COPY_ASSIGN.match(text, following))
    # A sentence introduced by a topic particle can describe a policy.
    # Propose the phrase instead of irreversibly hiding its first word.
    ambiguous = (not ending and (phrase or continued or rest)
                 and (value.rstrip('.!?。').isalpha() or (document_label and _POLICY_WORD.fullmatch(value))))
    if ambiguous:
        tail = _REST.match(text, end, end+256)
        end += len(tail[0].rstrip())
    if phrase and value.endswith('.') and _MIXED.fullmatch(value[:-1]):
        # Keep the sentence stop outside the literal in "password is ….".
        end -= 1
    yield start, end, bool(ambiguous)


def copy_secret_spans(text, *, cell=False):
    """Return local offsets only. Never include a secret in a finding or error."""
    if cell:
        start = len(text) - len(text.lstrip())
        end = len(text.rstrip())
        value = text[start:end]
        if not value or _copy_reference(value):
            return
        token = cell in ('usage', 'token-policy')
        detail = token or cell in ('description', 'policy')
        prose = _prose_literals(value, token=token) if cell in ('policy', 'token-policy') else None
        # A two-cell description need not have a separate policy heading.
        # Do not exempt a whole row merely because it ends with an example.
        if prose is None and detail and len(value) <= 512 and (sample := _GROUPED_EXAMPLE.search(value)):
            prefix = value[:sample.start()].rstrip()
            if (sample.end() == len(value) and not _EXAMPLE.search(prefix)
                    and (_description(prefix) or _REQUIREMENT.fullmatch(prefix))):
                prose = list(_sample_spans(sample))
        if prose is not None:
            for first, last in prose:
                yield start + first, start + last, False
            for first, last in _examples(value):
                yield start + first, start + last, False
        uncertain = bool(prose is not None or _REQUIREMENT.fullmatch(value)
                         or (detail and _description(value) and not _EXAMPLE.search(value))
                         or (token and (_SCALED.fullmatch(value)
                                        or value.casefold() in ('입력', '출력', 'input', 'output')))
                         or (cell == 'uncertain' and not _SECOND_WORD.fullmatch(value)))
        yield start, end, uncertain
        if not uncertain:
            # A result can quote only the payload, without the cell's quotes.
            if quoted := _COPY_QUOTED.fullmatch(value):
                first, last = quoted.span(quoted.lastindex)
                if not _copy_reference(value[first:last]):
                    yield start + first, start + last, False
            if detail and len(value) <= 512:
                # Keep the whole-cell mask. Also block bare result literals
                # when a value followed a requirement in the same cell.
                for first, last in _examples(value):
                    yield start + first, start + last, False
                for word in _DETAIL_WORD.finditer(value):
                    literal = _COPULA.sub('', word[0])
                    if _MIXED.fullmatch(literal) and _description(value[:word.start()].rstrip()):
                        yield start + word.start(), start + word.start() + len(literal), False
            return
        # Still inspect explicit assignments and known token formats even
        # when the surrounding row does not establish a clear boundary.
    for match in _COPY_BEARER.finditer(text):
        value = match[2]
        if not match[1] and value.casefold().rstrip('.') == 'authentication':
            continue
        if any(char.isalnum() for char in value):
            yield *match.span(2), not match[1] and len(value) < 12 and value.isalpha()
    covered = 0
    for match in _TOKEN.finditer(text):
        start, end = match.span()
        if start < covered:
            continue
        if match[0].startswith('-----'):
            closing = match[0].upper().replace('BEGIN', 'END', 1)
            stop = re.compile(re.escape(closing), re.I).search(text, end)
            covered = stop.end() if stop else len(text)
            yield start, covered, stop is None
            continue
        if match[0][:6].casefold() != 'bearer':
            yield start, end, False
    for match in _JDBC.finditer(text):
        if not _copy_reference(match[1]):
            yield *match.span(1), False
    for match in _URL.finditer(text):
        if not _copy_reference(match[1]):
            yield *match.span(1), False
    # Without a separator keep short numbers next to password labels
    # distinct from quantities and ambiguous token counts.
    for field in _COPY_FIELD.finditer(text):
        # Bare labels can introduce a requirement with a trailing sample
        # without being assignments. Do not cross a line or table boundary.
        if sample := _GROUPED_EXAMPLE.search(text, field.end(), field.end()+512):
            before = text[field.end():sample.start()].strip(' \t')
            if (not before or _REQUIREMENT.fullmatch(before) or _description(before)
                    or (before.startswith('=') and not re.search(r'[\r\n|]', before))):
                for first, last in _sample_spans(sample):
                    yield first, last, False
            if not before:
                continue
        if field[0][-1] not in ' \t)]）':
            continue
        if quoted := _COPY_QUOTED.match(text, field.end(), field.end()+512):
            if not _copy_reference(quoted[quoted.lastindex]):
                yield *quoted.span(quoted.lastindex), False
        elif number := _SHORT_NUMBER.match(text, field.end()):
            if not _COUNT_UNIT.match(text, number.end()):
                yield *number.span(), not _PASSWORD_LABEL.search(field[0])
        elif word := _COPY_WORD.match(text, field.end()):
            value = _COPULA.sub('', word[0])
            if (not value.startswith(('=', ':', '：')) and _MIXED.fullmatch(value)
                    and not _description(value) and not _copy_reference(value)):
                yield word.start(), word.start() + len(value), False
    end_of_value = 0
    unclosed = {}
    for field in _COPY_ASSIGN.finditer(text):
        if field.start() >= end_of_value:
            label = field[0].strip('*_')
            document_label = not any(c in label for c in "='\"_-")
            first = field.end()
            if (field.start() >= 3 and text[field.start()-3:field.start()].casefold() == 'id/'
                    and label[:2].casefold() == 'pw' and (user := _ID_PAIR.match(text, first))):
                first = user.end()
            line = _DESCRIPTION.match(text, first) if document_label else None
            if line:
                # A later example does not consume intervening fields.
                for a, b in _examples(line[0]):
                    yield first + a, first + b, False
            for start, end, uncertain in _copy_value(text, first, line=line, phrase=bool(field['phrase']),
                                                     document_label=document_label, unclosed=unclosed,
                                                     token=label.rstrip(' 은는:：').casefold() in ('토큰', 'token')):
                if not uncertain:
                    end_of_value = end
                yield start, end, uncertain
