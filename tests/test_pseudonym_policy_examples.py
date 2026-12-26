"""Check actual local copies and the agent and result boundaries with synthetic inputs."""
import unittest

from colvia import credentials
from test_pseudonym_person_fields import prepared


class PolicyExampleTests(unittest.TestCase):
    def check_value(self, source, *values, kind='.txt'):
        expected = source
        for value in values:
            expected = expected.replace(value, '〔가림〕')
        d = prepared(source, kind)
        self.assertEqual(d.candidate, expected)
        self.assertEqual(prepared(expected, kind).candidate, expected)
        self.assertTrue(d.safe_for_agent(expected))
        self.assertTrue(d.safe_for_result(expected))
        self.assertEqual(d.restore(expected), expected.encode())
        for value in values:
            self.assertFalse(d.safe_for_agent(value))
            self.assertFalse(d.safe_for_result(value))
            self.assertFalse(d.safe_for_result(expected + '\n' + value))
        blank = prepared('검토')
        self.assertFalse(blank.safe_for_agent(source))
        self.assertFalse(blank.safe_for_result(source))

    def test_minimum_counts_are_not_values(self):
        for source in (
            'Password: letters, digits and symbols, 10+ characters',
            'Password: 10+ characters', 'Password: must include 10+ digits.',
            '비밀번호(초기): 영문·숫자 9자리 이상', '비밀번호 10 글자 이상',
            'password 12 characters', '비밀번호 3 회 실패 시 잠금',
            '| Item | Requirement |\n|---|---|\n| Password | Letters and digits, 10+ characters |',
        ):
            with self.subTest(source=source):
                d = prepared(source, '.md')
                self.assertEqual(d.candidate, source)
                self.assertTrue(d.safe_for_result(source))
        for source in ('Password: 10+', 'password=10+ characters', 'Password: "10+"',
                       'Password: letters and symbols, 10+ characters7'):
            with self.subTest(source=source):
                self.assertNotIn('10+', prepared(source).candidate)

    def test_spaced_policy_quantities_keep_unit_boundaries(self):
        for text in ('비밀번호 90 일마다 변경', '비밀번호 90 일간 유지', '비밀번호 2 회까지 허용',
                     'Password 10 or more characters', 'PASSWORD 10 OR FEWER DIGITS.'):
            with self.subTest(text=text):
                driver = prepared(text)
                self.assertEqual(driver.candidate, text)
                self.assertTrue(driver.safe_for_agent(text))
                self.assertTrue(driver.safe_for_result(text))
                self.assertEqual(driver.restore(text), text.encode())
        for text in ('Password 10 or more secrets', 'password 10 or more characters9',
                     'Password 10 or more\ncharacters', 'Password=10 or more characters',
                     '비밀번호=10 일마다 변경', '비밀번호 10 일마다X', '비밀번호 10'):
            with self.subTest(text=text):
                self.assertNotIn('10', prepared(text).candidate)

    def test_parenthetical_examples_keep_policy_and_hide_every_value(self):
        for source in (
            '비밀번호: 영문·숫자 9자리 이상 (예: Qa7!synth)',
            '비밀번호: 영문·숫자 9자리 이상 (예: "Qa7!synth").',
            '비밀번호는 10자 이상(예: Qa7!synth).',
            '비밀번호 (예: Qa7!synth)', '비밀번호: (예: Qa7!synth)',
            '비밀번호 4자리 (예: Qa7!synth)', '비밀번호 9자리 이상(예: Qa7!synth)',
            'password=(예: Qa7!synth)', '비밀번호 영문·숫자 9자리 이상 (예: Qa7!synth)',
            'Password: 12 characters (example: Qa7!synth)',
            'Password: letters and numbers, 10+ characters (e.g. Qa7!synth)',
            '| 번호 | 항목 | 내용 |\n|---|---|---|\n| SEC-01 | 비밀번호 | 영문·숫자 9자리 이상 (예: Qa7!synth) |',
        ):
            with self.subTest(source=source):
                self.check_value(source, 'Qa7!synth', kind='.md')
        self.check_value('비밀번호: 영문·숫자 9자리 이상 (예: Qa7!synth, 3214)', 'Qa7!synth', '3214')
        self.check_value('비밀번호: 12자 이상 (예: 〔Masked〕, 3214)', '3214')
        self.check_value('항목,요구사항\r\n비밀번호,영문·숫자 9자리 이상 (예: 3214)\r\n',
                         '3214', kind='.csv')

    def test_label_qualifiers_and_short_passwords(self):
        for source in (
            '비밀번호(초기): 4321', '비밀번호(초기)4321', '비밀 번호 ( 임시 ) 4321',
            '비밀번호（기본）: 4321', '비번 [관리자] 4321', 'Password (temporary): 4321',
            '"비밀번호(초기)": "4321"', '비밀번호 (초기 값) : 4321', '비밀번호(변경 전): 4321',
            '비밀번호 4321입니다.', 'Password 4321.', 'PW 4321',
            '비밀번호(초기): 4321\n토큰: 〔가림〕',
            '| 환경 | 비밀번호(초기) |\n|---|---|\n| 연습 | 4321 |',
        ):
            with self.subTest(source=source):
                self.check_value(source, '4321')
        self.check_value('구분,계정,비밀번호(초기)\n연습,Demo,4321\n', '4321', kind='.csv')
        self.check_value('**비밀번호(초기)**: Qa7!synth', 'Qa7!synth', kind='.md')
        self.check_value('비밀번호: 12자 이상 (Qa7!synth)', 'Qa7!synth')
        self.check_value('비밀번호 7', '7')
        self.check_value('비밀번호 00123', '00123')
        self.check_value('API 키(임시): 4321', '4321')
        source = '토큰 4321'
        d = prepared(source)
        self.assertEqual(d.candidate, source)
        self.assertEqual([source[h.start:h.end] for h in d.suggestions], ['4321'])

    def test_account_columns_and_assignments_do_not_get_policy_exemptions(self):
        value = '영문 9자리 이상 (예: Qa7!synth)'
        data = '계정,비밀번호(초기)\nDemo,' + value + '\n'
        self.assertEqual(prepared(data, '.csv').candidate, data.replace(value, '〔가림〕'))
        source = '비밀번호=' + value
        d = prepared(source)
        self.assertNotIn('Qa7!synth', d.candidate)
        self.assertFalse(d.safe_for_result('Qa7!synth'))
        self.assertFalse(prepared('안내').safe_for_result(source))

    def test_examples_are_scoped_to_credentials_and_git_is_unchanged(self):
        source = '항목 이름 (예: 테스트) 또는 전화 안내'
        self.assertEqual(prepared(source).candidate, source)
        for label in ('비밀번호(초기): 4321', 'Password (temporary): 4321', 'password 4321'):
            self.assertIsNone(credentials.category(label))
        self.assertEqual(credentials.category('Password: 10+ characters'), 'credential-assignment')
