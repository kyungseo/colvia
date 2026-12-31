"""Synthetic Korean prose with particles attached to titles and names."""

import unittest

from colvia.pseudonym_prose import prose_spans, prose_values


def names(text):
    return [(text[start:end], kind) for start, end, kind in sorted(prose_spans(text))]


class KoreanProse(unittest.TestCase):
    def test_legal_names_retain_final_syllables_without_a_clause(self):
        values = ['(주)예시나무가', '㈜따뜻한봄이', '주식회사 새싹은', '예시나무가(주)']
        self.assertEqual(names('\n'.join(values)), [(v, 'organization') for v in values])

    def test_corporate_identifiers_need_a_number_and_a_registration_label(self):
        for label in ('법인등록번호', '법인 등록 번호는', 'Corporation registration no.',
                      'Company registration number'):
            text = f'{label} 000000 - 9900000'
            number, = prose_values(text)
            self.assertEqual('number', number.kind)
            self.assertEqual('000000 - 9900000', text[number.start:number.end])
        text = '법인등록번호는 13자리입니다.\nCompany registration number is required.'
        self.assertFalse(list(prose_values(text)))

    def test_english_fields_and_native_prose_share_kinds(self):
        for text in ('Client: Blue Lake Works\nProject Manager: Robin Hart',
                     '고객사: Blue Lake Works\n작성자: Robin Hart',
                     'Blue Lake Works is submitting this proposal. Robin Hart will coordinate the work.'):
            self.assertEqual(names(text), [('Blue Lake Works', 'organization'), ('Robin Hart', 'person')])
        for text in ('The Contractor will provide support.', 'Project Manager will review changes.',
                     'The Project Manager will lead the project.', 'Our Bidding Team will submit a proposal.',
                     'Project Manager: Not Assigned', 'Passwords must be at least 12 characters.'):
            self.assertEqual(names(text), [])

    def test_explicit_scopes_keep_particles_and_legal_forms(self):
        text = ('발주기관은 달토끼시범회입니다.\n제안사: 연못IT (대표이사 임가람)\n'
                '협력사: XYZ구름\n내부 프로젝트명은 산들길로 정한다.\n'
                '총괄 임다정 박사와 논의한다.\nPM 윤봄빛 선임연구원')
        self.assertEqual(names(text), [('달토끼시범회', 'organization'), ('연못IT', 'organization'),
                                       ('임가람', 'person'), ('XYZ구름', 'organization'),
                                       ('산들길', 'system'), ('임다정', 'person'), ('윤봄빛', 'person')])

    def test_generic_actions_are_not_assignments_or_people(self):
        text = ('계열사 통합 업무를 지원한다. 통합 관리가 필요하다.\n'
                '고객사 문의를 접수한다. 담당자 이력서\n'
                '자료 공유 및 점검 결과를 보관한다.\n제안사 정보는 변경될 수 있다.\n'
                '기관: 검토 필요\n실무자: 미배정\n업무 시스템: ERP\n')
        self.assertEqual(names(text), [])

    def test_title_with_particle_and_honorific(self):
        text = '🌱 차겨울 과장님께 전해 주세요. 주보라 대리의 확인 후 최라임 팀장님과 논의합니다.'
        self.assertEqual(names(text), [('차겨울', 'person'), ('주보라', 'person'), ('최라임', 'person')])

    def test_compounds_repeated_with_different_particles(self):
        text = ('흰구름공예재단의 안내를 들었다. 달구름배차시스템에서 변경한다.\n'
                '흰구름공예재단에 보고하고 들풀빛상품대장을 확인한다.')
        self.assertEqual(names(text), [('흰구름공예재단', 'organization'), ('달구름배차시스템', 'system'),
                                       ('흰구름공예재단', 'organization'), ('들풀빛상품대장', 'system')])

    def test_fields_with_and_without_crlf(self):
        text = '기관=하늘빛연구소, 시스템：별모음\r\n운영자 = 박늘이'
        self.assertEqual(names(text), [('하늘빛연구소', 'organization'),
                                       ('별모음', 'system'), ('박늘이', 'person')])

    def test_instructions_technical_labels_and_roles(self):
        for text in ('기관: 미지정\n운영자=담당자\n시스템: 없음',
                     '기관: 자료 제출 필요\n시스템=ERP\n운영자=2명',
                     '시스템 API 호출은 02시부터 15분마다 한 번씩 수행한다.',
                     '개인정보처리시스템에서 접근권한관리대장을 출력한다.',
                     '공공데이터포털에서 개인별접속기록대장을 확인한다.',
                     '기관: 검토중\n시스템: 운영체제\n운영자: 정보',
                     '시스템=웹서버\n시스템=통합인증\n시스템=인증서',
                     '건물증축공사를 의뢰한다.',
                     '운영팀 팀장은 운영자에게 전달한다. 관리자 대리의 승인이 필요하다.',
                     '등록 시각은 09:30이고 비밀번호는 16자 이상이다.',
                     '기관=가상연구소A\n시스템=빛누리_1\n운영자: 한새벽@example.invalid',
                     '표준운영위원회자료와 샘플수집시스템에서만 확인한다.'):
            with self.subTest(text=text):
                self.assertEqual(names(text), [])

    def test_salutation_introduction_and_signature(self):
        text = ('은종이교육원 박사월 선생님께\r\n안녕하십니까, 볕담출판사의 차다솜입니다.\r\n'
                '박사월 선생님의 의견을 기다립니다.\r\n볕담출판사 차다솜 올림')
        self.assertEqual(names(text), [('은종이교육원', 'organization'), ('박사월', 'person'),
                                       ('볕담출판사', 'organization'), ('차다솜', 'person'),
                                       ('박사월', 'person'), ('볕담출판사', 'organization'),
                                       ('차다솜', 'person')])

    def test_aligned_values_and_legal_name(self):
        text = ('- 운영사  (주)솔라임\n영문 명칭\tPaper Cloud\n약칭  PPC\n'
                '대상 시스템  호수나무\n당직\t강솔비 엔지니어\n계좌번호  0000\n'
                '예금주  종이배상사\n예금주: 임하루')
        self.assertEqual(names(text), [('(주)솔라임', 'organization'), ('Paper Cloud', 'organization'),
                                       ('PPC', 'organization'), ('호수나무', 'system'),
                                       ('강솔비', 'person'), ('종이배상사', 'organization'),
                                       ('임하루', 'person')])

    def test_no_identity_in_role_or_policy(self):
        for text in ('조직의 담당자님께', '안녕하세요. 시스템 관리자입니다.',
                     '예금주가 다르면 지급 보류', '당직  20시부터 교대', '당직  08:00',
                     '대상 서비스  API', '시스템  변경 요청', '신청인 귀하', '운영팀 담당자 드림',
                     '보관함에서 결과를 연다.', '약칭  미정', '이름  연락처',
                     '안녕하세요. 전달 사항입니다.', '감사 문구 드림',
                     '운영사  Not Assigned', '시스템  SQL'):
            with self.subTest(text=text):
                self.assertEqual(names(text), [])

    def test_short_salutations_do_not_invent_an_affiliation(self):
        text = ('김샛별 연구원님께\n공기나무학회 소속 박아람입니다.\n'
                '당직  구도란 주임님\n구도란 드림')
        self.assertEqual(names(text), [('김샛별', 'person'), ('공기나무학회', 'organization'),
                                       ('박아람', 'person'), ('구도란', 'person'),
                                       ('구도란', 'person')])
