# Colvia modification: imports relocated to the embedded package namespace.
"""Bounded, local suggestions over the visible text of a quote."""
from dataclasses import dataclass
import re

from .engine.copy_names import PreviewError, comparison, key, particle_fits, SUFFIX

# These rules suggest spans, never edits. Use field labels or a quote title
# to find names; then look for the same spelling elsewhere in this document.
COMPANY = r"(?:[㈜가-힣A-Za-z0-9][가-힣A-Za-z0-9㈜&.’' -]{0,64}?)"
PERSON = r"(?:[가-힣]{2,4}|[A-Z][A-Za-z’'-]+(?: [A-Z][A-Za-z’'-]+){1,2})"
KO_TITLES = {'대표이사', '대표', '이사', '본부장', '부장', '차장', '과장', '대리', '실장', '팀장', '사원'}
TITLE_AFTER_NAME = r'(?:[ \t]+(?:' + '|'.join(sorted(KO_TITLES, key=len, reverse=True)) + r')(?:님)?|[ \t]+님)?'
# Use the same role grammar for inline fields and column headings.
BASE_PERSON_FIELD = r'담당자(?:명)?|승인자|통보[ \t]*대상|Contact|Approver|Notify(?:[ \t]+only)?'
PERSON_FIELD = re.compile(
    r'(?:' + BASE_PERSON_FIELD + r'|'
    r'Project[ \t]+(?:manager|lead)|프로젝트[ \t]*(?:담당자(?:명)?|관리자|책임자)|책임자)', re.I)
PERSON_END = r'(?:[|,;\n(]|\[(?:각주|Footnote) \d+\]|[.。!?！？](?=[ \t]*(?:\||$))|$)'
NON_NAMES = {'미정', '미지정', '미배정', '미확정', '없음', 'not assigned', 'pending review',
             'not applicable', 'to be determined', 'due date', 'start date', 'end date'}
PREVIOUS_PERSON = re.compile(
    r'(?<!\w)(?:' + BASE_PERSON_FIELD + r')[ \t]*[:：|][ \t]*(' + PERSON + r')(?=' +
    TITLE_AFTER_NAME + r'[ \t]*(?:[|,;\n(]|\[(?:각주|Footnote) \d+\]|$))', re.M | re.I)
SEEDS = (
    ('vendor', re.compile(r'(?:^|(?<=\|))[ \t]*(?:업체명|공급업체|Vendor|Supplier)[ \t]*[:：|][ \t]*('+COMPANY+r')[ \t]*(?=\||$)',re.I|re.M)),
    ('vendor', re.compile(r'^('+COMPANY+r')[ \t]+(?:견적서|[Qq]uotation|[Qq]uote)[ \t]*$',re.M)),
    ('person', re.compile(r'(?<!\w)' + PERSON_FIELD.pattern + r'[ \t]*[:：|][ \t]*(' + PERSON +
                          r')(?=' + TITLE_AFTER_NAME + r'[ \t]*' + PERSON_END + r')', re.M | re.I)),
)
EMAIL = re.compile(r"(?<![\w.+-])[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+",re.I|re.ASCII)
PHONE = re.compile(r"(?<![\d-])(?:\+82[ -]?(?:0?[1-9]\d?)|0(?:2|[1-9]\d))[ -]\d{3,4}[ -]\d{4}(?![\d-])")
# A numeric identifier is meaningful only in the field where it appears.
# Table cells extracted from Word are separated by " | ".
FIELD = re.compile(
    r"(?<!\w)(?:(?P<business>사업자[ \t]*등록[ \t]*번호|사업자[ \t]*번호|"
    r"business[ \t]+(?:registration|reg\.)(?:[ \t]+(?:number|no\.?|id))?|BRN)"
    r"|(?P<account>(?:(?:입금|송금|은행)[ \t]*)?계좌(?:[ \t]*번호)?|"
    r"(?:bank[ \t]+)?account(?:[ \t]+(?:number|no\.?|\#))?|a/c[ \t]+no\.?)"
    r"|(?P<other>견적(?:서)?[ \t]*(?:참조[ \t]*번호|번호|일자|금액)|금액|합계|날짜|발행일|"
    r"(?:quote|quotation|estimate)(?:[ \t]+(?:ref(?:erence|\.)?(?:[ \t]+(?:number|no\.?|id))?|number|no\.?|id|date))?|"
    r"(?:issue[ \t]+)?date|amount|total)(?:[ \t]*\([ \t]*(?:원|달러|KRW|USD|EUR|[$₩€£])[ \t]*\))?)"
    r"(?:은|는)?(?:[ \t]*(?:[:：=|\#])[ \t]*|[ \t]+)", re.I)
DIGITS = re.compile(r"[0-9]+(?:[- \u00a0\u202f][0-9]+)*")
# Trim a separate duration from the numeric run only when its unit follows.
DURATION_UNIT = re.compile(r"[ \t]*(?:(?:business[ \t]+)?days?|weeks?|months?)\b|[ \t]*(?:영업일|일|주|개월)(?![가-힣])", re.I)
LAST_GROUP = re.compile(r"[ \u00a0\u202f]+[0-9]+$")
BUSINESS_NUMBER = re.compile(r"(?:[0-9]{10}|[0-9]{3}([- ])[0-9]{2}\1[0-9]{5})")
DATE_SHAPE = re.compile(r"(?:(?:19|20)[0-9]{2}[- ]?(?:0[1-9]|1[0-2])[- ]?(?:0[1-9]|[12][0-9]|3[01])|[0-9]{1,2}[- ][0-9]{1,2}[- ][0-9]{4})")
OTHER_PREFIX = re.compile(r"(?:[A-Za-z]{1,12}[-/]|[₩$€£]|(?:KRW|USD)[ \t]+)?", re.I)
NON_ID_TAIL = re.compile(r"(?!(?:입니다|입니다만)(?!\w))[-/@\w]|[ \t]+[-/][ \t]*[0-9]|[.,][0-9]|[ \t]*(?:원|달러|KRW\b|USD\b|[$₩€£])", re.I)

TYPES = {'vendor':('업체','Vendor'), 'person':('사람','Person'), 'email':('이메일','Email'), 'phone':('전화','Phone'),
         'business':('사업자등록번호','Business registration number'), 'account':('계좌번호','Bank account number')}

@dataclass(frozen=True)
class Hit:
    start: int
    end: int
    kind: str

def numbered_fields(text):
    """Return labelled number spans, including exclusions for the phone matcher."""
    hits=[]
    labelled=[]
    for field in FIELD.finditer(text):
        kind=field.lastgroup
        start=field.end()
        if kind=='other':
            start=OTHER_PREFIX.match(text,start).end()
        number=DIGITS.match(text,start)
        if not number:
            continue
        end=number.end()
        if kind=='account' and DURATION_UNIT.match(text,end):
            duration=LAST_GROUP.search(number.group())
            if duration:
                end=start+duration.start()
        labelled.append((start,end))
        if kind=='other' or NON_ID_TAIL.match(text,end):
            continue
        raw=text[start:end].replace('\u00a0',' ').replace('\u202f',' ')
        if kind=='business' and not BUSINESS_NUMBER.fullmatch(raw):
            continue
        if kind=='account':
            digits=raw.replace('-','').replace(' ','')
            if not 8<=len(digits)<=18 or DATE_SHAPE.fullmatch(raw):
                continue
        hits.append(Hit(start,end,kind))
    return hits,labelled

def collect_names(text, seeds):
    person = False
    for kind,pattern in SEEDS:
        for match in pattern.finditer(text):
            # A department remains part of the approval condition.
            if match[1].casefold() in {'업체명', '승인자', '담당자', '통보 대상', '금액', '납기',
                                        'supplier', 'vendor', 'approver', 'contact', 'notify only', 'amount', 'delivery'}:
                continue
            if kind == 'person' and match[1] in KO_TITLES:
                continue
            if kind == 'person' and (PERSON_FIELD.fullmatch(match[1]) or
                                     match[1].casefold() in NON_NAMES):
                # Do not drop a mask that older versions already applied.
                if not PREVIOUS_PERSON.match(text, match.start()):
                    continue
            if kind == 'person' and re.search(
                r'(?:팀|부서|위원회|본부|담당자|책임자|센터장|부서장|팀장)$|'
                r'\b(?:team|department|committee|manager|director|officer|head|purchasing|procurement)\b',
                match[1], re.I
            ):
                continue
            spelling=key(match[1])
            seeds.setdefault(spelling,set()).add(kind)
            person |= kind == 'person'
    return person


def name_matcher(seeds):
    if not seeds:
        return None
    word=r"[\w\u0300-\u036f]"
    forms='|'.join(map(re.escape,sorted(seeds,key=len,reverse=True)))
    return re.compile(r'(?<!'+word+r')(?:'+forms+r')(?=(?P<particle>'+SUFFIX+r')?(?!'+word+r'))')


def candidates(text, names=None):
    hits,labelled=numbered_fields(text)
    for m in EMAIL.finditer(text):
        hits.append(Hit(m.start(),m.end(),'email'))
    # A phone-shaped value under a quote number or bank field keeps that field's meaning.
    index=0
    for m in PHONE.finditer(text):
        while index<len(labelled) and labelled[index][1]<=m.start():
            index+=1
        if index==len(labelled) or labelled[index][0]>=m.end():
            hits.append(Hit(m.start(),m.end(),'phone'))
    if names is None:
        seeds = {}
        collect_names(text, seeds)
        matcher = name_matcher(seeds)
    else:
        seeds, matcher = names
    if matcher:
        view,boundaries=comparison(text)
        for match in matcher.finditer(view):
            if match.start() not in boundaries or match.end() not in boundaries:
                continue
            left,right=match.span()
            if 'a'<=match[0][0]<='z':
                if left>=2 and view[left-1] in "-'" and view[left-2].isalpha():
                    continue
                if right+1<len(view) and view[right] in "-'" and view[right+1].isalpha() and not re.match(r"'s(?!\w)",view[right:]):
                    continue
            kinds=seeds[match[0]]
            # A second role cannot cancel an existing mask for the same spelling.
            if particle_fits(match[0],match['particle']):
                kind = 'person' if 'person' in kinds else next(iter(kinds))
                hits.append(Hit(boundaries[match.start()],boundaries[match.end()],kind))
    # A vendor spelled in an email belongs to the whole email candidate.
    ordered=sorted(hits,key=lambda h:(h.start,-h.end))
    result=[]
    for hit in ordered:
        if not result or hit.start>=result[-1].end:
            result.append(hit)
    return result

def context(text, hit):
    left=max(text.rfind('\n',0,hit.start)+1,hit.start-55)
    end=text.find('\n',hit.end)
    right=min(end if end>=0 else len(text),hit.end+55)
    return text[left:hit.start]+'⟦'+text[hit.start:hit.end]+'⟧'+text[hit.end:right]

def render(text, edits):
    parts=[]
    last=0
    for hit,replacement in edits:
        if hit.start<last or not (hit.start<hit.end<=len(text)):
            raise ValueError('Invalid selection')
        parts.extend((text[last:hit.start],replacement))
        last=hit.end
    return ''.join([*parts,text[last:]])
