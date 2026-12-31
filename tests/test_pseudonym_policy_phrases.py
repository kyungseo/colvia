"""Only complete policy phrases qualify for an optional local mask."""
import unittest

from colvia import credentials
from test_pseudonym_person_fields import prepared


class PolicyPhraseTests(unittest.TestCase):
    def test_phrase_is_reviewable_in_copy_and_valid_in_result(self):
        blank = prepared('검토 기준')
        table = '| 항목 | 요구사항 |\n|---|---|\n| 비밀번호 | 영문·숫자 포함 12자 이상 |'
        for kind, source, phrase in (
            ('.txt', '토큰은 24시간 후 만료됩니다.', '24시간 후 만료됩니다.'),
            ('.txt', 'Password: 12 characters with symbols', '12 characters with symbols'),
            ('.md', table, '영문·숫자 포함 12자 이상'),
            ('.csv', '항목,요구사항\r\n비밀번호,영문·숫자 포함 12자 이상\r\n', '영문·숫자 포함 12자 이상'),
        ):
            with self.subTest(source=source):
                d = prepared(source, kind)
                self.assertEqual(d.candidate, source)
                hit, = d.suggestions
                self.assertEqual(d.document.source[hit.start:hit.end], phrase)
                self.assertEqual(d.preview([(hit.start, hit.end)]), source.replace(phrase, '〔가림〕'))
                self.assertTrue(blank.safe_for_agent(source))
                self.assertTrue(blank.safe_for_result(source))

    def test_mixed_literals_stay_out_of_copy_and_result(self):
        blank = prepared('검토 기준')
        for text in (
            'Password: TestSynth42! 12 characters with symbols',
            'Password: 12 characters with symbols TestSynth42!',
            'Password: 12 characters with symbols; token=TestSynth42!',
            '토큰은 TestSynth42!이며 24시간 후 만료됩니다.',
            '토큰은 24시간 후 만료됩니다. TestSynth42!',
            '비밀번호: 영문·숫자 포함 12자 이상 TestSynth42!',
            '| 항목 | 요구사항 |\n|---|---|\n| 비밀번호 | 영문·숫자 포함 12자 이상 TestSynth42! |',
        ):
            with self.subTest(text=text):
                d = prepared(text, '.md' if text.startswith('|') else '.txt')
                self.assertNotIn('TestSynth42!', d.candidate)
                self.assertFalse(blank.safe_for_agent(text))
                self.assertFalse(blank.safe_for_result(text))

    def test_number_code_quoted_and_incomplete_values_remain_literals(self):
        blank = prepared('검토 기준')
        for text in ('Password: 12', 'Password: 12 characters with symbols42',
                     'Password: "12 characters with symbols"', 'password=12 characters with symbols',
                     'DB_PASSWORD: 12 characters with symbols', '토큰은 24시간후만료됩니다42'):
            with self.subTest(text=text):
                self.assertIn('〔가림〕', prepared(text).candidate)
                self.assertFalse(blank.safe_for_result(text))
        self.assertEqual(credentials.category('Password: 12 characters with symbols'), 'credential-assignment')

    def test_policy_followed_by_a_separate_value_masks_only_that_value(self):
        independent = prepared('검토 기준')
        for value in ('TestSynth42!', 'Sample7*x', '12'):
            for source in (f'Password: 12 characters with symbols ({value})',
                           f'Password: 12 characters with symbols {value}',
                           f'Password: 12 characters with symbols; value: {value}',
                           f'토큰은 24시간 후 만료됩니다. 값은 {value}입니다.',
                           f'토큰은 24시간 후 만료됩니다. 값은 {value}입니다. 이후 다시 로그인하세요.',
                           f'접근 토큰은 1시간 후 만료되어야 합니다. 이후 다시 로그인하세요. 값은 {value}입니다.'):
                with self.subTest(source=source):
                    driver = prepared(source)
                    index = source.rindex(value)
                    expected = source[:index] + '〔가림〕' + source[index + len(value):]
                    self.assertEqual(driver.candidate, expected)
                    self.assertEqual(prepared(expected).candidate, expected)
                    self.assertFalse(independent.safe_for_agent(source))
                    self.assertFalse(independent.safe_for_result(source))
                    self.assertTrue(independent.safe_for_result(expected))

    def test_explanations_after_parenthesized_values_keep_the_mask_boundary(self):
        blank = prepared('검토 기준')
        for rule, note in (('Password: 12 characters with symbols', '. Other restrictions apply.'),
                           ('접근 토큰은 1시간 후 만료되어야 합니다.', ' 설명입니다.')):
            for value in ('TestSynth42!', 'TestSynth4*x', '123456'):
                with self.subTest(rule=rule, value=value):
                    raw = f'{rule} ({value}){note}'
                    expected = raw.replace(value, '〔가림〕')
                    self.assertFalse(blank.safe_for_result(raw))
                    self.assertEqual(prepared(raw).candidate, expected)
                    self.assertTrue(blank.safe_for_result(expected))
                    self.assertEqual(prepared(expected).candidate, expected)
                    extra = f'{expected} 값은 {value}입니다.'
                    self.assertFalse(blank.safe_for_result(extra))
                    self.assertNotIn(value, prepared(extra).candidate)

    def test_complete_expiration_and_symbol_clauses_are_suggestions(self):
        independent = prepared('검토 기준')
        for source, kind in (
            ('토큰은 24시간 후 만료됩니다. 이후 다시 로그인하세요.', '.txt'),
            ('접근 토큰은 1시간 후 만료되어야 합니다.', '.txt'),
            ('접근 토큰은 1시간 후 만료되어야 합니다. 이후 다시 로그인하세요.', '.txt'),
            ('토큰은 24시간 후 만료됩니다. 계속하려면 새로 로그인하십시오.', '.txt'),
            ('Password: 12 characters with symbols 이후 다시 로그인하세요.', '.txt'),
            ('Password: 12 characters with symbols (권장)', '.txt'),
            ('| 항목 | 요구사항 |\n|---|---|\n| 비밀번호 | 12자 이상, 특수문자 포함 |', '.md'),
        ):
            with self.subTest(source=source):
                driver = prepared(source, kind)
                self.assertEqual(driver.candidate, source)
                self.assertEqual(len(driver.suggestions), 1)
                self.assertTrue(independent.safe_for_agent(source))
                self.assertTrue(independent.safe_for_result(source))

    def test_literal_star_inside_a_mixed_value_is_not_a_placeholder(self):
        independent = prepared('검토 기준')
        for source, kind in (('비밀번호,Sample7*x\n메모,비고\n', '.csv'),
                             ('Password: **** Sample7*x', '.txt')):
            with self.subTest(source=source):
                self.assertEqual(prepared(source, kind).candidate, source.replace('Sample7*x', '〔가림〕'))
                self.assertFalse(independent.safe_for_result(source))
        self.assertEqual(prepared('Password: ***').candidate, 'Password: ***')

    def test_extra_words_and_numbers_do_not_clear_a_literal(self):
        blank = prepared('검토 기준')
        for secret, suffix in (('TestSynth42!', '(TestSynth42!) extra'),
                               ('TestSynth42!', '임시값 TestSynth42!입니다.'),
                               ('TestSynth42!', '실제 값은 TestSynth42!입니다.'),
                               ('TestSynth42!', '이후 값은 TestSynth42!입니다.'),
                               ('TestSynth42!', '이후\u00a0TestSynth42!'),
                               ('TestSynth42!', '\u00a0TestSynth42!'),
                               ('2026-01-05', '2026-01-05'),
                               ('123456', '이후 123456 입력하세요.')):
            with self.subTest(suffix=suffix):
                text = '토큰은 24시간 후 만료됩니다. ' + suffix
                self.assertNotIn(secret, prepared(text).candidate)
                self.assertFalse(blank.safe_for_result(text))
