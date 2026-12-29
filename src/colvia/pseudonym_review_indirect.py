"""Review pointers for indirect clues and explicit limits on distribution."""

from heapq import merge
import re

from ._copydesk.engine.copy_names import WIDTH


_RESTRICTION = re.compile(
    r'(?<!\w)(?:(?:외부|대외|사외)[ \t]{0,3}(?:반출|배포|공유|공개|유출)[ \t]{0,3}(?:을[ \t]{0,3})?'
    r'(?:금지|불가|제한|하지[ \t]+마)|(?:사내|내부)[ \t]{0,3}(?:한정|전용|열람용|용도[ \t]*한정)|'
    r'대외[ \t]{0,3}비|비밀[ \t]{0,3}엄수|기밀[ \t]{0,3}문서|기밀[ \t]{0,3}유지|'
    r'do not[ \t]+(?:distribute|(?:share|disclose)[ \t]+(?:externally|outside\b))|'
    r'external[ \t]+(?:distribution|sharing|disclosure)[ \t]+(?:is[ \t]+)?(?:prohibited|restricted)|'
    r'not for[ \t]+(?:public|external)[ \t]+(?:distribution|disclosure|use)|'
    r'(?:internal|company)[ \t]+use[ \t]+only|confidential[ \t]*[–—:-]?[ \t]*internal\b)(?!\w)'
    r'|^[ \t]*(?:#+[ \t]+|\|[ \t]*|\[[ \t]*)?'
    r'(?:confidential|strictly[ \t]+confidential|기밀|대외비)[ \t]*(?=\]|\||$)',
    re.I | re.M,
)

_EXPLICIT_FIELD = r'[ \t]{0,4}[:=|][ \t]{0,4}'
_FIELD_BREAK = r'(?:' + _EXPLICIT_FIELD + r'|(?:은|는)?[ \t]{1,4})'
_FIELD_START = r'(?:(?m:^[ \t]*(?:[-*][ \t]+)?)|(?<=[|;])[ \t]*|(?<=[ \t]/)[ \t]+)'
_NUMBER = r'(?:[0-9]{1,3}(?:,[0-9]{3}){1,5}|[0-9]{1,15})(?:\.[0-9]{1,3})?'
_MONEY = (r'(?:금[ \t]{1,2}|[$₩€£]|(?:KRW|USD|EUR|GBP)[ \t]{0,2})?' + _NUMBER +
          r'(?:[ \t]{0,2}[조억만천][ \t]{0,2}' + _NUMBER + r'){0,3}'
          r'(?:[ \t]{0,2}(?:[천만억조][ \t]{0,2}원?|원|'
          r'KRW|USD|EUR|GBP|(?:thousand|million|billion)(?:[ \t](?:won|dollars))?))?')
_MONEY_END = r'(?![,.][0-9])(?=$|[^\w]|(?<=[원천만억조])(?:으로|에서|[은는이가을를과와도로]))'
_PERCENTAGE = r'\d{1,3}(?:\.\d{1,4})?[ \t]?%'
# Do not offer just the first number of a date, range or identifier.
_NUMERIC_CONTINUATION = re.compile(r'[ \t]*(?:[./,:_~‐‑–—−-][ \t]*\d|%)')
_SPACE = r'[ \t\u00a0\u202f]'
_CURRENCY_CODE = r'(?:KRW|USD|EUR|GBP|JPY|CNY|RMB|CAD|AUD|CHF|HKD|SGD|INR)'
_CURRENCY_SYMBOL = r'(?:(?:US|CA|AU|HK|SG|NZ|NT|C|A|S)?\$|[₩€£¥₹￥￦])'
_ENGLISH_SCALE = r'(?:thousand|million|billion|trillion|[kmbt])'
_CURRENCY_NUMBER = (r'(?:[0-9]{1,3}(?:[, \u00a0\u202f][0-9]{3}){1,5}|[0-9]{1,15})'
                    r'(?:\.[0-9]{1,3})?')
_CURRENCY = (
    r'(?:[+−-]?(?:' + _CURRENCY_SYMBOL + '|' + _CURRENCY_CODE + ')' + _SPACE + r'*' +
    _CURRENCY_NUMBER + r'(?:' + _SPACE + r'*' + _ENGLISH_SCALE + r'\b)?'
    r'|[+−-]?' + _CURRENCY_NUMBER + r'(?:' + _SPACE + r'*' + _ENGLISH_SCALE + r'\b)?' +
    _SPACE + r'*(?:' + _CURRENCY_CODE + r'|(?:US[ \t]+)?dollars?|euros?|pounds?[ \t]+sterling|won|yen|yuan)'
    r'|(?:금[ \t]+)?[+−-]?' + _CURRENCY_NUMBER +
    r'(?:[ \t]*[조억만천백십]{1,3}[ \t]*' + _CURRENCY_NUMBER + r'){0,4}'
    r'(?:[ \t]*[조억만천백십]{1,3})?[ \t]*원)'
)
_AMOUNT_START = r'(?<![\w%$₩€£¥₹￥￦+−-])(?<![0-9][.,:/_])'
_AMOUNT_END = (
    r'(?![%$₩€£¥₹￥￦]|[,.][0-9])'
    r'(?=$|[^\w]|(?:입니다|입니까|으로|에서는|에서|보다|까지|부터|[은는이가을를과와도로의에만]))'
)
_CURRENCY_AMOUNT = re.compile(_CURRENCY, re.I)
_PROSE_AMOUNT = re.compile(_AMOUNT_START + _CURRENCY + _AMOUNT_END, re.I)
_PROSE_RATIO = re.compile(
    _AMOUNT_START + r'[+−-]?[0-9]{1,3}(?:\.[0-9]{1,4})?(?:[ \t]?%|[ \t]+(?:percent|per cent|퍼센트))'
    + _AMOUNT_END, re.I,
)
_BEFORE_RANGE = re.compile(r'[0-9%원][ \t]*[~‐‑–—−-][ \t]*$')
_AFTER_RANGE = re.compile(
    r'[ \t]*[~‐‑–—−-][ \t]*(?:' + _CURRENCY_SYMBOL + '|' + _CURRENCY_CODE + r')?[ \t]*[0-9]', re.I
)

_DATE_PAIR = (r'(?:19|20)[0-9]{2}[.\-/](?:0?[1-9]|1[0-2])(?:[.\-/][0-9]{1,2})?'
              r'[ \t]{0,2}[~–—-][ \t]{0,2}(?:19|20)[0-9]{2}[.\-/](?:0?[1-9]|1[0-2])'
              r'(?:[.\-/][0-9]{1,2})?[ \t]{0,3}/[ \t]{0,3}')
_FINANCIAL = re.compile(
    r'(?<!\w)(?:(?:(?:입찰|제안|낙찰|계약|사업|기초|추정)[ \t]?(?:금액|가격|예산)|'
    r'(?:입찰|낙찰|계약)가|기간[ \t]?및[ \t]?금액|bid(?:ding)?[ \t]+(?:amount|price|value|budget)|'
    r'contract[ \t]+(?:amount|price|value)|project[ \t]+budget|award(?:ed)?[ \t]+(?:amount|price|value)|'
    r'거래[ \t]?(?:대금|금액)|구매[ \t]?금액|연봉|기본[ \t]?급(?:여)?|annual[ \t]+salary|base[ \t]+(?:pay|salary)|'
    r'(?P<company>매출(?:액|규모)?|자본금|(?:annual[ \t]+)?(?:revenue|turnover)|'
    r'(?:paid[- ]in|registered|share)[ \t]+capital))' + _FIELD_BREAK +
    r'|' + _FIELD_START + r'(?:금액|amount|estimated[ \t]+budget)' + _EXPLICIT_FIELD + r')'
    r'(?:(?:약|대략|about|approximately|around)[ \t]{1,2})?(?:' + _DATE_PAIR + r')?'
    r'(?:(?P<percentage>' + _PERCENTAGE + r')(?![A-Za-z0-9_])|(?P<value>' + _MONEY + r')' + _MONEY_END + r')',
    re.I,
)
_ADDITIONAL_FINANCIAL = re.compile(
    _FIELD_START + r'(?:예산|사업[ \t]?비|budget|total[ \t]+cost)' + _EXPLICIT_FIELD +
    r'(?:(?:약|대략|about|approximately|around)[ \t]{1,2})?'
    r'(?:(?P<percentage>' + _PERCENTAGE + r')(?![A-Za-z0-9_])|(?P<value>' + _MONEY + r')' + _MONEY_END +
    r'(?![ \t]*(?:(?:days?|weeks?|months?|years?|hours?|minutes?|seconds?|people|employees)\b|[명개건일분초])))',
    re.I,
)
_RATIO = re.compile(
    r'(?<!\w)(?:(?:(?:(?:추정|사업|제안)[ \t]*)?예산[ \t]*대비|지분율|낙찰률|'
    r'(?:bid|price)[ \t]+as[ \t]+(?:a[ \t]+)?percentage[ \t]+of[ \t]+(?:the[ \t]+)?budget|'
    r'(?:ownership|equity)[ \t]+(?:share|stake))' + _FIELD_BREAK +
    r'|' + _FIELD_START + r'(?:비율|ratio)' + _EXPLICIT_FIELD + r')'
    r'(?P<value>' + _PERCENTAGE + r')(?![A-Za-z0-9_])|'
    r'(?<![\w.,])(?P<budget>' + _PERCENTAGE + r')[ \t]+of[ \t]+'
    r'(?:(?:the|our|estimated|total|project)[ \t]+){0,3}budget\b',
    re.I,
)
_FINANCIAL_PAIR = re.compile(
    r'(?<!\w)(?:자본금[ \t]{0,3}/[ \t]{0,3}(?:(?:19|20)[0-9]{2}년[ \t]{1,2})?매출(?:액|규모)?|'
    r'(?:paid[- ]in|registered|share)[ \t]+capital[ \t]{0,3}/[ \t]{0,3}'
    r'(?:(?:19|20)[0-9]{2}[ \t]{1,2})?(?:annual[ \t]+)?(?:revenue|turnover))'
    r'[ \t]{0,3}[:=][ \t]{0,3}(?P<capital>' + _MONEY + r')'
    r'[ \t]{0,3}/[ \t]{0,3}(?P<revenue>' + _MONEY + r')' + _MONEY_END,
    re.I,
)
_SCALE = re.compile(
    r'(?<!\w)(?:직원(?:[ \t]?수|[ \t]?규모)?|임직원(?:[ \t]?수)?|재직자[ \t]?수|'
    r'상시[ \t]?근로자(?:[ \t]?수)?|'
    r'headcount|(?:number of|total)[ \t]+employees|employee[ \t]+count|'
    r'company[ \t]+size|기업[ \t]?규모|회사[ \t]?규모)' + _FIELD_BREAK +
    r'(?:(?:약|대략|about|approximately|around)[ \t]{1,2})?'
    r'(?P<value>' + _NUMBER + r'(?:[ \t]{0,2}(?:명|인|employees|staff|people))?|'
    r'중소기업|중견기업|대기업|소기업|microenterprise|sme|small business|'
    r'midsize business|large enterprise)(?=$|[^\w]|(?<=[명인])[은이가을를])',
    re.I,
)

# Keep prose values inside their own field, without crossing a table cell,
# another assignment, or the spaces that stand for an edited value.
_SHORT_TEXT = r'[^\W_][\w./()&+\-]{0,59}(?: [\w./()&+\-]{1,30}){0,7}'
_HISTORY = re.compile(
    r'(?<!\w)(?:과거[ \t]?(?:수행[ \t]?)?(?:사업|프로젝트)(?:명|[ \t]?이력)?|'
    r'유사[ \t]?(?:프로젝트|사업)[ \t]?실적|(?:주요[ \t]?)?(?:사업|수행|납품|구축)[ \t]?실적|'
    r'(?:previous|past|prior)[ \t]+(?:projects?|contracts?|deliveries|engagements?)|'
    r'프로젝트[ \t]?이력|project[ \t]+history|reference[ \t]+project|track[ \t]+record)'
    r'[ \t]{0,4}[:=|][ \t]{0,4}(?P<value>' + _SHORT_TEXT + r')',
    re.I,
)
_ROLE = re.compile(
    r'(?<![\w.-])(?P<code>ROLE_[A-Z][A-Z0-9_]{2,62})(?![\w.-])|'
    r'(?<!\w)(?:내부[ \t]?(?:직책|역할|권한[ \t]?그룹)|권한[ \t]?역할|'
    r'internal[ \t]+(?:role|job[ \t]+title|permissions?[ \t]+group)|'
    r'(?:security|access)[ \t]+role)[ \t]{0,4}[:=|][ \t]{0,4}(?P<value>' + _SHORT_TEXT + r')',
    re.I,
)
_DB = re.compile(
    r'(?<!\w)(?:(?:내부[ \t]?)?(?:db|database|데이터베이스|디비)[ \t]?'
    r'(?:이름|명|name|(?:스키마|테이블|컬럼|schema|table|column)(?:[ \t]?(?:이름|명|name))?)|'
    r'(?:내부[ \t]?)?(?:스키마|테이블|컬럼)[ \t]?(?:이름|명)|'
    r'(?:schema|table|column)[ \t]+name)'
    r'[ \t]{0,4}[:=|][ \t]{0,4}(?:[\x60"\x27\[])?'
    r'(?P<value>[^\W_][\w$]{0,62}(?:\.[^\W_][\w$]{0,62}){0,2})(?![\w$]|\.\w)',
    re.I,
)
_TABLE_CODE = r'(?:TB|TBL)_[A-Z][A-Z0-9_]{1,61}(?![\w$])'
_TABLE_VALUE = (_TABLE_CODE + r'(?:,[ \t]{0,3}' + _TABLE_CODE + r'){0,15}')
_TABLE = re.compile(
    r'(?<!\w)(?:테이블|tables?|대장|스냅샷|register|snapshot)[ \t]{0,2}\([ \t]{0,2}(?P<tables>' + _TABLE_VALUE + r')[ \t]{0,2}\)',
    re.I,
)
_COLUMN_CODE = r'[A-Za-z][A-Za-z0-9]{0,31}_[A-Za-z0-9_]{1,30}(?![\w$])'
_COLUMN_LIST = re.compile(
    _TABLE.pattern + r'[ \t]{0,2}(?:내[ \t]{0,2})?'
    r'(?:수집[ \t]?항목|컬럼|columns?|fields?)[ \t]{0,2}\([ \t]{0,2}'
    r'(?P<columns>' + _COLUMN_CODE + r'(?:,[ \t]{0,3}' + _COLUMN_CODE + r'){0,15})[ \t]{0,2}\)',
    re.I,
)
_TABLE_ITEM = re.compile(_TABLE_CODE, re.I)
_COLUMN_ITEM = re.compile(_COLUMN_CODE)
_GENERIC = frozenset((
    'name', 'none', 'unknown', 'n/a', 'value', 'example', 'tbd',
    '이름', '미정', '누락', '없음', '해당없음', '해당 없음', '예시', '검토 중',
    '직급', '직책', '역할', '담당자', 'role', 'role_name', 'role_id',
    'admin', 'user', 'viewer', 'editor', 'table', 'schema', 'column',
    'table_name', 'column_name', 'schema_name', 'db_name', 'database_name',
    'role_admin', 'role_user', 'role_anonymous', 'role_viewer', 'role_editor',
    'postgresql', 'mariadb', 'mysql', 'sql server', 'oracle', 'mongodb', 'sqlite', 'redis',
    'information_schema', 'pg_catalog',
))


def has_distribution_restriction(text):
    """Return whether the supplied text contains an explicit distribution notice."""
    view = text if text.isascii() else text.translate(WIDTH)
    return _RESTRICTION.search(view) is not None


def _fields(rule, text, kind):
    for match in rule.finditer(text):
        hit_kind = kind
        group = 'code' if kind == 'role' and match['code'] else 'value'
        if kind == 'amount':
            if match['percentage']:
                group, hit_kind = 'percentage', 'ratio'
            elif rule is _FINANCIAL and match['company']:
                hit_kind = 'scale'
            end = match.end(group)
            if _NUMERIC_CONTINUATION.match(text, end) or _AFTER_RANGE.match(text, end):
                continue
        value = match[group].rstrip('.')
        if value and value.casefold() not in _GENERIC:
            start = match.start(group)
            yield start, start + len(value), hit_kind


def _pairs(text):
    for match in _FINANCIAL_PAIR.finditer(text):
        for group in ('capital', 'revenue'):
            first, last = match.span(group)
            yield first, last, 'scale'


def _named_items(rule, group, item, text):
    for match in rule.finditer(text):
        for value in item.finditer(text, *match.span(group)):
            yield value.start(), value.end(), 'database'


def _prose_values(rule, text, kind):
    for match in rule.finditer(text):
        first, last = match.span()
        before = first + int(text[first] in '+−-')
        if (_BEFORE_RANGE.search(text, max(0, before - 20), before)
                or _AFTER_RANGE.match(text, last)):
            continue
        yield first, last, kind


def indirect_clues(text, *, field_finance_only=False, aliases=False):
    """Yield disjoint review ranges, with separate eligibility for bulk aliases."""
    view = text if text.isascii() else text.translate(WIDTH)
    fields = [_fields(rule, view, kind) for rule, kind in (
        (_FINANCIAL, 'amount'), (_SCALE, 'scale'), (_HISTORY, 'history'),
        (_ROLE, 'role'), (_DB, 'database'),
    )]
    tables = _named_items(_TABLE, 'tables', _TABLE_ITEM, view)
    columns = _named_items(_COLUMN_LIST, 'columns', _COLUMN_ITEM, view)
    ratios = ((*m.span(m.lastgroup), 'ratio') for m in _RATIO.finditer(view)
              if not _NUMERIC_CONTINUATION.match(view, m.end(m.lastgroup)))
    streams = [*fields, _pairs(view), tables, columns, ratios]
    if not field_finance_only:
        streams.extend((_fields(_ADDITIONAL_FINANCIAL, view, 'amount'),
                        _prose_values(_PROSE_AMOUNT, view, 'amount'),
                        _prose_values(_PROSE_RATIO, view, 'ratio')))
    end = 0
    for first, last, kind in merge(*streams, key=lambda hit: (hit[0], -hit[1])):
        if first >= end:
            if aliases and kind == 'scale' and _CURRENCY_AMOUNT.fullmatch(view, first, last):
                kind = 'amount'
            yield first, last, kind
            end = last
