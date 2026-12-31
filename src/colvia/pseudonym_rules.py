"""Shared bilingual evidence and handling policy for local review."""
from dataclasses import dataclass
from ipaddress import ip_interface
import re

from .credentials import _REQUIREMENT, _description


NAMES = {
    'name': ('이름', 'Name'), 'organization': ('기관', 'Organization'), 'person': ('사람', 'Person'),
    'system': ('시스템', 'System'), 'domain': ('도메인', 'Domain'),
    'host': ('호스트', 'Host'), 'ip': ('IP', 'IP'), 'network': ('대역', 'Network'),
    'bucket': ('버킷', 'Bucket'), 'repository': ('저장소', 'Repository'),
    'link': ('링크', 'Link'), 'database': ('DB 식별자', 'Database'),
    'schema': ('스키마', 'Schema'), 'key-file': ('키 파일', 'Key file'),
    'account': ('계정', 'Account'), 'document': ('문서번호', 'Document ID'),
    'amount': ('금액', 'Amount'), 'ratio': ('비율', 'Ratio'),
    'number-alias': ('번호', 'Number'), 'certificate-alias': ('자격증 번호', 'Certificate number'),
}
MASKS = {
    'number': ('번호', 'Number'), 'email': ('이메일', 'Email'),
    'phone': ('전화', 'Phone'), 'address': ('주소', 'Address'),
    'secret': ('비밀값', 'Secret'), 'mask': ('가림', 'Masked'),
}


def kind_name(kind, language='ko'):
    return (NAMES.get(kind) or MASKS[kind])[language != 'ko']


_RULES = {
    'pattern': ('값 형식', 'Value pattern'),
    'manual': ('직접 선택', 'Manual selection'),
    'field': ('항목명', 'Field label'),
    'column': ('표의 열 제목', 'Column heading'),
    'birth-date': ('생년월일 항목', 'Date of birth field'),
    'credential': ('인증 정보', 'Credential'),
    'key-prefix': ('인증키 앞부분', 'Key prefix'),
    'jwt-secret': ('JWT 시크릿', 'JWT secret'),
    'token': ('토큰 형식', 'Token format'),
    'policy': ('지정·발급 방식', 'Assignment or issuance policy'),
    'number': ('식별 번호', 'Identification number'),
    'identity-number': ('개인 식별 번호', 'Personal identification number'),
    'role': ('역할과 직함', 'Role or title'),
    'affiliation': ('소속과 법인 표기', 'Affiliation or legal name'),
    'prose': ('문장의 이름 표현', 'Name in context'),
    'technical': ('기술 식별자 형식', 'Technical identifier'),
    'nested': ('민감한 값이 겹쳐 함께 가림', 'Overlapping private values masked together'),
    'repeated': ('같은 값의 반복', 'Repeated value'),
    'conflict': ('겹치는 값', 'Overlapping values'),
    'limit': ('가명 한도 초과', 'Alias limit'),
}


def rule_name(rule, language='ko'):
    return _RULES.get(rule, _RULES['pattern'])[language != 'ko']


@dataclass(frozen=True)
class Detection:
    # Half-open Python string offsets, never offsets into the displayed copy.
    start: int
    end: int
    kind: str
    replacement: str
    reversible: bool
    uncertain: bool
    rule: str = 'pattern'

    @property
    def exception_allowed(self):
        """A single local chat disclosure may be offered by the owner UI."""
        return self.locked and may_disclose(self.kind, self.rule)

    @property
    def bulk_allowed(self):
        return not self.locked and self.rule != 'policy'

    @property
    def locked(self):
        return not self.reversible and self.kind != 'mask'


def may_disclose(kind, rule):
    return kind in ('phone', 'email', 'address') or (kind == 'number' and rule == 'birth-date')


@dataclass(frozen=True, slots=True)
class Value:
    start: int
    end: int
    kind: str
    uncertain: bool = False
    rule: str = 'pattern'

    @property
    def global_evidence(self):
        # A suggestion in prose only changes that occurrence. Explicit role
        # assignments, verified columns and identifiers may establish repeats.
        return (self.kind in ('organization', 'person', 'system', 'host', 'account', 'database', 'schema')
                and not self.uncertain and self.rule in ('field', 'column', 'affiliation', 'role', 'technical'))


# Whole labels. Spacing in a Korean label and the separators in an English
# field name do not affect its meaning. Do not compare suffixes of prose.
_FIELDS = {
    'organization': ('기관 기관명 회사 회사명 기업명 업체 업체명 발주기관 발주처 발주사 주관기관 주관사 수요기관 '
                     '고객사 고객명 계열사 계열사명 관계사 협력사 공급사 거래처 발주회사 제출기관 제출사 제안사 수행사 '
                     '발주부서 주사업자 공동수급체 운영사 소속 소속기관 영문명 영문명칭 약칭 예금주 '
                     'organization organisation company vendor client customer supplier affiliate subsidiary '
                     'owner bidder proposer submittedby organizationname companyname legalname englishname abbreviation'),
    'person': ('이름 성명 대표자 대표이사 작성자 담당자 담당자명 책임자 사업책임자 실무자 운영자 당직 당직자 '
               '수신인 발신인 총괄담당자 총괄책임자 사업관리자 프로젝트관리자 프로젝트책임자 '
               'name person manager fullname contactperson projectmanager projectlead author pm pl'),
    'system': ('시스템 시스템명 내부시스템 내부시스템명 사내시스템 사내시스템명 그룹웨어 서비스명 '
               '사내망 내부망 사내포털 대상서비스 대상시스템 프로젝트명칭 프로젝트명 프로젝트코드 과제명 '
               'system systemname internalsystem internalsystemname groupware application projectname projectcode'),
    'birth-date': '생년월일 출생일 생일 dateofbirth birthdate birthday dob',
    'employee': '사번 직원번호 임직원번호 사원번호 employeeid employeenumber staffid staffnumber',
    'certificate': ('자격번호 자격증번호 보유자격증 자격증 면허번호 certificate certificateid certificatenumber '
                    'certification certificationid certificationnumber licensenumber'),
    'document': '문서번호 문서식별자 제안서번호 계약번호 documentnumber documentid documentno proposalnumber proposalid contractnumber contractid',
    'number': ('계좌 계좌번호 은행계좌 은행계좌번호 입금계좌 정산계좌 계정번호 uid gid 주민등록번호 법인등록번호 사업자등록번호 '
               'accountno accountnumber bankaccount bankaccountnumber residentregistrationnumber businessregistrationnumber '
               'corporateregistrationnumber corporateregistrationno corporationregistrationnumber corporationregistrationno '
               'companyregistrationnumber companyregistrationno'),
    'identifier': '계정id 계정아이디 사용자id 사용자아이디 아이디 로그인id accountid userid loginid',
    'secret': ('비밀번호 비번 암호 패스워드 비밀키 비밀값 인증키 접근키 액세스키 api키 api토큰 액세스토큰 '
               '접근토큰 인증토큰 인증코드 인증번호 일회용코드 일회용비밀번호 일회용인증코드 '
               'password passwd pw secret apikey apitoken accesstoken accesskey otp '
               'verificationcode authenticationcode onetimecode onetimepassword'),
    'host': '서버 호스트 서버명 호스트명 서버주소 호스트주소 server hostname host serveraddress',
    'domain': '도메인 도메인명 domain domainname',
    'network': '네트워크명 서브넷명 서브넷논리명 서브넷id subnet subnetid subnetname networkname vpcid',
    'database': '데이터베이스명 DB명 sid databasename',
    'schema': '스키마 스키마명 schema schemaname',
    'account': '계정명 사용자명 username serviceaccount login',
    'ip': 'ip ip주소 ipaddress cidr대역 cidr',
    'phone': '전화 전화번호 연락처 휴대폰 휴대전화 휴대전화번호 tel telephone phone phonenumber mobile contact',
    'email': '이메일 이메일주소 전자메일 email emailaddress',
    'product': '제품 제품명 product productname',
    'other': ('항목 구분 번호 순번 내용 값 설명 요구사항 정책 기준 기한 비고 역할 상태 업무 부서 인원수 직급 경력 투입률 '
              'field item notes description policy value role status stage department grade experience allocation'),
}
PRIVATE_FIELDS = frozenset(('secret', 'identifier', 'key-prefix', 'jwt-secret', 'token'))
KEY_PREFIX = (r'(?:(?:API|인증|접근|access)[ \t_-]*)?(?:키|토큰|key|token)[ \t_-]*'
              r'(?:앞부분|접두사|프리픽스|prefix)')
KEY_NOTE = (r'(?:예시|설명|접두사|앞부분|description|sample|example|prefix|(?:rs|es|hs)\d{3}|'
            r'(?:앞[ \t]*)?\d{1,3}[ \t]*(?:자|자리|글자)|first[ \t]+\d{1,3}(?:[ \t]+characters?)?)')
JWT_SECRET = (r'jwt[ \t_-]*(?:시크릿(?:[ \t]*키)?|(?:서명|비밀)[ \t]*키|'
              r'secret(?:[ \t_-]*key)?|signing[ \t_-]*key)')
# Recognize only the notation, never try to validate a credential. Even
# intentionally invalid signatures and negative test cases remain private.
JWT_LABEL = (r'JWT(?:[ \t()/_-]*(?:token|토큰|검증|인증|access|test|invalid|failed|failure|실패용?|'
             r'오류|만료|테스트|예시|예제|표본|sample|example|샘플|값)){0,5}\)?')
COMPACT = re.compile(r'(?<![A-Za-z0-9_.-])([a-zA-Z0-9_-]+=*)\.([A-Za-z0-9_-]+=*)\.'
                     r'([A-Za-z0-9_-]+=*)(?![A-Za-z0-9_-]|\.[a-zA-Z0-9_-])')
_TECH_FIELDS = {kind: re.compile(label, re.I) for kind, label in
                (('key-prefix', KEY_PREFIX), ('jwt-secret', JWT_SECRET), ('token', JWT_LABEL))}
_PREFIX_LENGTH = re.compile(r'(?:앞[ \t]*|first[ \t]+)?\d{1,3}[ \t]*'
                            r'(?:자|자리|글자|바이트|characters?|digits?|bytes?)'
                            r'(?:까지만|까지|만)?(?:[ \t]+(?:표시|노출)(?:한다|합니다)?)?[.。]?', re.I)
_ROTATION = re.compile(r'(?:rotate(?:d)? every \d{1,3} (?:hours|days|months)|'
                       r'(?:매[ \t]*)?\d{1,3}(?:시간|일|개월)(?:마다|[ \t]*주기(?:로)?)[ \t]*'
                       r'(?:변경|교체)(?:한다|합니다)?)[.。]?', re.I)


def credential_requirement(field, raw):
    return bool((field == 'key-prefix' and _PREFIX_LENGTH.fullmatch(raw))
                or (field == 'jwt-secret' and _ROTATION.fullmatch(raw)))


IDENTITY_FIELDS = {
    'passport': (
        r'여권[ \t]*번호|passport(?:[ \t]+(?:number|no\.?|id)|[ \t]*#)?',
        r'[A-Z][0-9]{3}[A-Z][0-9]{4}|[A-Z]{1,2}[0-9]{6,9}|[0-9]{9}'),
    'driver-license': (
        r'운전[ \t]*면허(?:증)?[ \t]*번호|'
        r'(?:driver(?:[’\x27]?s)?|driving)[ \t]+licen[cs]e'
        r'(?:[ \t]+(?:number|no\.?|id)|[ \t]*#)?',
        r'[0-9]{2}-[0-9]{2}-[0-9]{6}-[0-9]{2}|[A-Z]{1,2}[0-9]{6,12}|[0-9]{7,12}'),
    'ssn': (
        r'사회[ \t]*보장[ \t]*번호|'
        r'(?:social[ \t]+security|ssn)(?:[ \t]+(?:number|no\.?)|[ \t]*#)?',
        r'[0-9]{3}-[0-9]{2}-[0-9]{4}|[0-9]{3}[ \t]+[0-9]{2}[ \t]+[0-9]{4}|[0-9]{9}'),
}
_IDENTITY_TITLES = {kind: re.compile(label, re.I) for kind, (label, _) in IDENTITY_FIELDS.items()}
_IDENTITY_VALUES = {kind: re.compile(value, re.I) for kind, (_, value) in IDENTITY_FIELDS.items()}

_TITLES = {word.casefold(): category for category, words in _FIELDS.items() for word in words.split()}
_PREFIX = re.compile(r'(?:업무|내부|외부|사내|대표|관리자|연동|연계|초기|임시|운영|정산|개발|접속|서비스)[ \t]*|'
                     r'(?:primary|internal|external|temporary|integration|admin|service|login)[ \t]+')
_QUALIFIER = re.compile(r'[ \t]*\((?:자격[ \t]*)?(?:번호|예시|id|number|example|no\.?)\)$', re.I)
_TECH_NOTE = re.compile(r'[ \t]*\(' + KEY_NOTE + r'\)$', re.I)
_EMPTY = frozenset(('미정', '미지정', '미배정', '미기재', '없음', '해당 없음', 'n/a', 'tbd', 'none',
                    '〔셀 없음〕', '〔왼쪽과 병합〕', '〔위와 병합〕', '[no cell]', '[merged left]',
                    '[merged above]', '〔가림〕', '〔masked〕', '***', '…', 'not assigned', 'to be determined',
                    'not applicable', 'unknown', 'null', '미확정', '미상', '미선정', '공란'))
_TERMS = frozenset(('관리자 사용자 미사용 기본 전체 검토 검토중 예정 지정 필요 정보 확인 정보시스템 운영체제 '
                    '인증서 통합인증 웹서버 홈페이지 신청인 신청자 본인 공통 기타 대상 변경 요청 제출 안내 '
                    '서비스 명단 문구 사항 공지 자료 새소식 질문 인사 회신 담당 승인 연락망 서명란 검토필요 '
                    'ERP CMS CRM SSO API UI BI DB DNS HTML HTTPS HTTP TLS SSH XML JSON SQL DDL DML CRUD').lower().split())
_FORM = re.compile(r'(?:신청|제안|요청|안내|보고|견적|계획|계약|확인|이력)(?:서|서류|서식)')
_UNIT = ('팀', '실', '부서', '본부', '센터', '파트', '담당', '관리')
_GENERIC = ('개인정보', '데이터베이스', '공공데이터', '정보보호', '정보보안',
            '접근권한', '접근통제', '출입통제', '개인별', '사용자별')
_DATE = re.compile(r'(?:(?:19|20)\d\d(?:[./-]\d{1,2}[./-]\d{1,2}|\d{4}|년[ \t]*\d{1,2}월[ \t]*\d{1,2}일)'
                   r'|\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d\d)(?!\d)')
_SERIAL = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_./-]{1,79}')
_CERTIFICATE_NUMBER = re.compile(r'\([ \t]*([A-Za-z0-9][A-Za-z0-9_./-]{2,79})[ \t]*\)')
_USER = re.compile(r"[가-힣]{2,5}|[A-Za-z][A-Za-z.'’‐‑-]*(?:[ \t]+[A-Za-z][A-Za-z.'’‐‑-]*){0,4}")
_TECH_VALUE = re.compile(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,252}')


# Only an entire, unquoted description in a two-cell field/value row can
# be reviewed as policy. A credential assignment or column never opts in.
_PASSWORD = re.compile(r'비밀[ \t]*번호|패스워드|password', re.I)
_KEY = re.compile(r'인증[ \t]*키|API[ \t]*키|(?:api|authentication)[ \t]+key', re.I)
_CHOICE = re.compile(r'사용자[ \t]*(?:직접[ \t]+)?(?:지정|설정)|'
                     r'user[- ](?:defined|specified|selected)|set by (?:the )?user', re.I)
_ISSUE = re.compile(r'(?:기관|부서|조직)별[ \t]+발급|'
                    r'issued (?:per|by each) (?:organi[sz]ation|agency|department)', re.I)


def policy_description(field, value):
    return bool((_PASSWORD.fullmatch(field) and _CHOICE.fullmatch(value))
                or (_KEY.fullmatch(field) and _ISSUE.fullmatch(value)))


def field_kind(value):
    if not value or len(value) > 64:
        return None
    label = value.casefold()
    for mark in ('**', '__', '`'):
        if label.startswith(mark) and label.endswith(mark):
            label = label[len(mark):-len(mark)].strip()
            break
    label = _QUALIFIER.sub('', label)

    def lookup(part):
        tech = _TECH_NOTE.sub('', part)
        for kind, pattern in _TECH_FIELDS.items():
            if pattern.fullmatch(tech):
                return kind
        for kind, pattern in _IDENTITY_TITLES.items():
            if pattern.fullmatch(part):
                return kind
        return _TITLES.get(re.sub(r'[ \t_-]', '', part))

    kind = lookup(label)
    if kind is None and (prefix := _PREFIX.match(label)):
        kind = lookup(label[prefix.end():])
    return kind


def is_name(value, kind):
    word = value.casefold()
    if (not word or word in _EMPTY or word in _TERMS or field_kind(value)
            or value.startswith(_GENERIC) or _FORM.fullmatch(value)
            or _REQUIREMENT.fullmatch(value) or _description(value)):
        return False
    if kind == 'person':
        return bool(_USER.fullmatch(value) and not value.endswith(_UNIT))
    return any(c.isalpha() for c in value) and bool(re.fullmatch(r"(?:[\w&.(),㈜·'’ \t‐‑-]|\\\|)+", value))


def field_values(kind, offset, raw, *, rule='column'):
    """Apply the same complete-value checks to a labelled value or a cell."""
    if not raw or raw.casefold() in _EMPTY:
        return
    if kind == 'product':
        kind = 'system'
    if kind == 'token':
        for match in COMPACT.finditer(raw):
            if match[0].casefold() != 'header.payload.signature':
                yield Value(offset + match.start(), offset + match.end(), 'secret', rule='token')
        return
    if kind in PRIVATE_FIELDS:
        if credential_requirement(kind, raw):
            return
        if kind in ('key-prefix', 'jwt-secret'):
            yield Value(offset, offset + len(raw), 'secret', ' ' in raw, kind)
            return
        kind, rule = 'secret', 'credential'
    elif kind in _IDENTITY_VALUES:
        if _IDENTITY_VALUES[kind].fullmatch(raw):
            yield Value(offset, offset + len(raw), 'number', rule='identity-number')
        return
    elif kind == 'number':
        if not re.fullmatch(r'[0-9][0-9 .-]{0,63}', raw):
            return
        rule = 'number'
    elif kind == 'birth-date':
        if _DATE.fullmatch(raw):
            yield Value(offset, offset + len(raw), 'number', rule='birth-date')
        return
    elif kind in ('employee', 'certificate', 'document'):
        if kind == 'certificate':
            for match in _CERTIFICATE_NUMBER.finditer(raw):
                if any(c.isdigit() for c in match[1]):
                    yield Value(offset + match.start(1), offset + match.end(1), 'number', rule='number')
        if not _SERIAL.fullmatch(raw) or not any(c.isdigit() for c in raw):
            return
        if kind != 'document':
            kind = rule = 'number'
    elif kind == 'phone':
        if not re.fullmatch(r'\+?[0-9(][0-9() .-]{5,31}', raw):
            return
    elif kind == 'email':
        if not re.fullmatch(r'[^@\s]+@[^@\s]+', raw):
            return
    elif kind == 'ip':
        try:
            ip_interface(raw)
        except ValueError:
            return
        if '/' in raw:
            kind = 'network'
    elif kind in ('domain', 'host', 'network', 'database', 'schema', 'account'):
        if not _TECH_VALUE.fullmatch(raw) or raw.casefold() in _TERMS:
            return
        if kind == 'domain' and '.' not in raw:
            return
        try:
            ip_interface(raw)
        except ValueError:
            pass
        else:
            kind = 'ip'
    elif kind in ('organization', 'system', 'person'):
        if not is_name(raw, kind):
            return
    else:
        return
    yield Value(offset, offset + len(raw), kind, rule=rule)
