"""Check policy examples and neighboring credentials through both copy and result review."""
import unittest

from colvia import credentials
from test_pseudonym_person_fields import prepared


class PolicyShapeTests(unittest.TestCase):
    def preserved(self, text, kind='.md'):
        driver = prepared(text, kind)
        self.assertEqual(driver.candidate, text)
        self.assertTrue(driver.suggestions)
        self.assertTrue(driver.safe_for_agent(text))
        self.assertTrue(prepared('report').safe_for_result(text))
        self.assertEqual(driver.restore(text), text.encode())

    def concealed(self, text, value, kind='.md'):
        driver = prepared(text, kind)
        result = driver.candidate
        self.assertNotIn(value, result)
        self.assertFalse(driver.safe_for_result(value))
        self.assertEqual(prepared(result, kind).candidate, result)
        self.assertEqual(driver.restore(result), result.encode())
        independent = prepared('report')
        self.assertFalse(independent.safe_for_agent(text))
        self.assertFalse(independent.safe_for_result(text))
        self.assertTrue(independent.safe_for_result(result))

    def test_security_requirements_in_sentences_and_tables(self):
        for clause in ('비밀번호: 영문, 숫자, 특수문자를 조합하여 10자리 이상',
                       '비밀번호: SHA-256 이상의 일방향 암호화',
                       '비밀번호: bcrypt(cost 12)로 저장', '비밀번호: 5번 틀리면 잠깁니다.',
                       '비밀번호: 10자 이상 (영문, 숫자, 특수기호 포함)',
                       '비밀번호 : 최소 10자 (영문 대소문자 2종류 포함)',
                       '암호: AES-256-GCM', '암호: ARIA-256, SEED-128 지원',
                       '토큰: OAuth2.0 액세스 토큰(유효 1시간)',
                       '인증 토큰: JWT(RS256), 만료 30분',
                       '토큰은 1,000개당 0.5원으로 계산한다.'):
            with self.subTest(clause=clause):
                self.preserved(clause)
        rows = ['번호,항목,내용', 'SEC-01,비밀번호,5회 실패 시 잠금',
                'SEC-02,접근 토큰,유효기간 1시간', 'SEC-03,비밀번호,SHA-256 이상',
                'SEC-04,API 키,90일마다 교체', 'SEC-05,비밀번호,영문·숫자·특수문자 포함 10자리 이상']
        md = ['| ' + row.replace(',', ' | ') + ' |' for row in rows]
        self.preserved('\n'.join([md[0], '|---|---|---|', *md[1:]]))
        self.preserved('\r\n'.join(rows), '.csv')

    def test_composition_rules_and_encryption_instructions(self):
        for text in (
            '비밀번호: 영문/숫자/특수문자 조합 9자리 이상',
            '비밀번호는 SHA-256으로 암호화하여 저장한다.',
            '비밀번호: 영문, 숫자, 특수문자 중 2가지 이상 조합',
            '암호: AES256',
            '비밀번호는 AES256으로 암호화하여 저장한다.',
        ):
            with self.subTest(text=text):
                self.preserved(text)

    def test_requirement_cells_are_not_account_credentials(self):
        korean = '| 번호 | 항목 | 내용 |\n|---|---|---|\n| SEC-01 | 비밀번호 | '
        english = '| Item | Requirement |\n|---|---|\n'
        for row in (
            korean + '일방향 암호화하여 저장 |',
            korean + '8~16자리, 영문·숫자 혼용 |',
            english + '| Password | Must be changed every 90 days |',
            english + '| Password | 12-character minimum |',
            english + '| Token | 15-minute lifetime |',
        ):
            with self.subTest(row=row):
                self.preserved(row)
        for literal in ('AES256', '15-minute', '12-character'):
            with self.subTest(literal=literal):
                self.concealed(f'PW="{literal}"', literal)
                self.concealed(f'| User | Password |\n|---|---|\n| demo | {literal} |', literal)

    def test_initial_value_inside_composition_guidance(self):
        literal = 'Qa7!synth'
        source = f'비밀번호: 영문/숫자 혼합, 최초 접속 시 {literal} 입력'
        driver = prepared(source, '.md')
        expected = source.replace(literal, '〔가림〕')
        self.assertEqual(driver.candidate, expected)
        self.assertEqual(prepared(expected, '.md').candidate, expected)
        self.assertTrue(driver.safe_for_agent(expected))
        self.assertTrue(driver.safe_for_result(expected))
        self.assertEqual(driver.restore(expected), expected.encode())
        self.assertFalse(driver.safe_for_agent(literal))
        self.assertFalse(driver.safe_for_result(literal))
        self.assertFalse(driver.safe_for_result(expected + '\n' + literal))
        independent = prepared('report')
        self.assertFalse(independent.safe_for_agent(source))
        self.assertFalse(independent.safe_for_result(source))
        self.assertTrue(independent.safe_for_result(expected))
        for text in (
            '| 번호 | 항목 | 내용 |\n|---|---|---|\n'
            f'| SEC-01 | 비밀번호 | 8~16자리, 영문·숫자 혼용 (초기값: {literal}) |',
            '| Item | Requirement |\n|---|---|\n'
            f'| Password | Must be changed every 90 days. Initial: {literal} |',
        ):
            with self.subTest(text=text):
                self.concealed(text, literal)

    def test_prose_does_not_hide_the_boundaries_of_embedded_values(self):
        literal = 'Qa7!synth'
        for text in (
            f'비밀번호: 최초 접속 시 {literal}를 입력',
            f'비밀번호: 9자 이상 최초 접속 시 {literal} 입력',
            f'비밀번호: 영문/숫자 혼합, 최초 접속 시 "{literal}" 입력',
            f'비밀번호: 영문/숫자 혼합, 최초 접속 시 {literal} 입력. 토큰: SynTok19!',
        ):
            with self.subTest(text=text):
                self.concealed(text, literal)
                if 'SynTok19!' in text:
                    self.concealed(text, 'SynTok19!')
        self.concealed('| Item | Value |\n|---|---|\n| Password | secret phrase |', 'secret phrase')

    def test_policy_units_and_standards_in_context(self):
        for text in (
            '비밀번호: 최근 3개의 비밀번호는 다시 쓸 수 없다.',
            'API 키: 시스템별로 1개씩 발급',
            'API 키: 발주기관이 착수 후 2주 이내 제공',
            '토큰: 월 1억 토큰 이내',
            '토큰: 입력 128K, 출력 8K',
            'Token: JWT (RS256), 15-minute lifetime',
            '| 항목 | 내용 |\n|---|---|\n| 토큰 | 입력 128K, 출력 8K |',
        ):
            with self.subTest(text=text):
                self.preserved(text)

    def test_usage_counts_and_credentials_in_a_token_column(self):
        for table in ('토큰,사용량\n입력,1억 2천만\n출력,800만',
                      '모델,토큰,단가\n소형,128K,300원\n대형,1M,900원',
                      '항목,토큰,비고\n월 사용량,5000만,추정'):
            with self.subTest(table=table):
                self.preserved(table, '.csv')
                lines = ['| ' + row.replace(',', ' | ') + ' |' for row in table.splitlines()]
                lines.insert(1, '|---' * (lines[0].count('|') - 1) + '|')
                self.preserved('\n'.join(lines))
        self.preserved('토큰: 128K')
        self.preserved('토큰 | 128K')
        self.concealed('계정,토큰,사용량\nsample,128K,10', '128K', '.csv')
        self.concealed('모델,토큰,단가\n소형,128Kabc,300원', '128Kabc', '.csv')

    def test_mixed_passwords_still_require_masking(self):
        for value in ('여름!AB12', '비공개!ab', '여름AES-256-GCM', '여름JWT(HS256)', '가상봄42', '123456'):
            with self.subTest(value=value):
                self.concealed(f'비밀번호: {value}', value)
                self.concealed(f'| 계정 | 비밀번호 |\n|---|---|\n| demo | {value} |', value)
                self.concealed(f'아이디,비밀번호\ndemo,{value}', value, '.csv')
        for value in ('AES-256-GCM', 'SHA-256', '128K'):
            with self.subTest(value=value):
                self.concealed(f'암호="{value}"', value)
                self.concealed(f'암호: "{value}"', value)
                self.concealed(f'암호={value}', value)
                self.concealed(f'User,Password\ndemo,{value}', value, '.csv')

    def test_new_and_unseparated_labels_in_prose_and_tables(self):
        value = 'Policy7!test'
        for label in ('비밀번호', '패스워드', 'PW', '인증키', '서비스키'):
            with self.subTest(label=label):
                self.concealed(f'{label}: {value}', value)
                self.concealed(f'{label} {value}', value)
                self.concealed(f'{label}는 {value}입니다.', value)
                self.concealed(f'구분,계정,{label}\n운영,demo,{value}', value, '.csv')
        for text in (f'pw={value}', f'ID/PW: demo / {value}',
                     f'초기 비밀번호는 사번+생년월일이며 예시는 {value}입니다.',
                     f'| 비밀번호 | 9자 이상 |\n|---|---|\n| 초기 비밀번호 | {value} |',
                     f'DB 접속: jdbc:oracle:thin:demo/{value}@db.example:1521/test'):
            with self.subTest(text=text):
                self.concealed(text, value)
        self.assertIsNone(credentials.category(f'pw={value}'))
        self.assertEqual(prepared('토큰 $TOKEN42').candidate, '토큰 $TOKEN42')
        self.assertEqual(prepared(f'PW ={value}').candidate, 'PW =〔가림〕')

    def test_multiple_values_in_one_sentence_are_independently_blocked(self):
        for text in ('비밀번호: 확인 필요, 토큰: Test7!key 예시는 Test8!key',
                     '비밀번호: 9자 이상, 초기값 Test7!key',
                     'Password: 12 characters minimum. Current: Test7!key',
                     'The admin password is Test7!key.'):
            with self.subTest(text=text):
                self.concealed(text, 'Test7!key')
                if 'Test8!key' in text:
                    self.concealed(text, 'Test8!key')
        self.concealed('| 비밀번호 | 5회 실패 시 잠금 초기값은 여름 |', '여름')

    def test_stripped_quotes_and_embedded_defaults_are_still_blocked(self):
        literal = '봄!Test42'
        for template in (
            'API Key: must be rotated after 90 days (default: {})',
            'API key: expires after 1 year, default value: {}',
            'Password: must be changed every 90 days. Initial: {}',
            'Password: minimum 12 characters (default: "{}")',
            '비밀번호는 최소 10자리 이상이다. 임시값은 {}입니다.',
            '비밀번호: 5번 실패 시 잠금 (임시: {})',
            '비밀번호: 5번 실패 시 잠금 ({})',
            '비밀번호: 5회 실패 시 잠금, 초기값 "{}".',
            '비밀번호 : 최소 10자 (영문 대소문자 2종류 포함) 기본값: {}',
            'PW "{}"', '비밀번호 “{}”',
            '| 계정 | 비밀번호 |\n|---|---|\n| demo | "{}" |',
            "| 계정 | PW |\n|---|---|\n| demo | '{}' |",
        ):
            with self.subTest(template=template):
                self.concealed(template.format(literal), literal)

    def test_a_policy_does_not_exempt_a_following_literal(self):
        for value in ('여름!AB12', 'Policy7!test', '123456', '가상1234'):
            with self.subTest(value=value):
                self.concealed(f'비밀번호: 5회 실패 시 잠금 {value}', value)
                self.concealed(f'비밀번호: 영문, 숫자 조합 12자리 이상, 초기값은 {value}입니다.', value)
                self.concealed(f'| 비밀번호 | 5회 실패 시 잠금 {value} |', value)
                self.concealed(f'비밀번호: 5회 실패 시 잠금 (기본값: {value})', value)
