"""Number shapes offer a local review choice without weakening existing masks."""
import unittest
from unittest.mock import patch

from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from test_pseudonym_person_fields import prepared


class NumberSuggestionTests(unittest.TestCase):
    def test_shapes_are_suggestions_only(self):
        for value in ('010101-3000000', '0101013000000', '4242-4242-4242-4242',
                      '4242 4242 4242 4242', '4242424242424242', '3000 000000 00000',
                      '+1 (202) 555-0100', '+44 20 7946 0001', '+442079460001',
                      '+1-202-555-0100', '+1.202.555.0100'):
            with self.subTest(value=value):
                source = '합성 문서의 예시 번호는 ' + value + '입니다.'
                d = prepared(source)
                self.assertEqual(d.candidate, source)
                self.assertFalse(d.hits)
                hit, = d.suggestions
                self.assertEqual(source[hit.start:hit.end], value)
                self.assertEqual(d.preview([(hit.start, hit.end)]), source.replace(value, '〔가림〕'))
                self.assertTrue(d.safe_for_result(source))
                self.assertEqual(d.restore(source), source.encode())

    def test_selected_values_cannot_be_quoted_again(self):
        number, other = '010101-3000000', '+1 (202) 555-0100'
        source = '예시 ' + number + ' 및 ' + other
        def select_first(driver):
            hit, remaining = driver.suggestions
            self.assertEqual(source[hit.start:hit.end], number)
            self.assertEqual(source[remaining.start:remaining.end], other)
            offsets = [(hit.start, hit.end)]
            return offsets, driver.preview(offsets)
        d = PptxDriver(source.encode(), {}, lambda: None, source_type='.txt',
                       manual_review=True, owner_confirm=select_first)
        d.prepare()
        self.assertEqual(d.candidate, source.replace(number, '〔가림〕'))
        self.assertFalse(d.safe_for_agent(number))
        self.assertFalse(d.safe_for_result(number))
        self.assertFalse(d.safe_for_result(source))
        self.assertTrue(d.safe_for_result(other))
        self.assertEqual(d.restore(d.candidate), d.candidate.encode())
        self.assertEqual(d.source, source.encode())

    def test_escaped_table_coordinates_are_independent_of_language(self):
        number = '+1 (202) 555-0100'
        for kind, source in (
            ('.csv', '이름,메모\r\nDemo,"인용 ""문구"", ' + number + '"\r\n'),
            ('.md', '| 구분 | 번호 |\n|---|---|\n| 연습 | ' + number + ' |'),
            ('.txt', '가상 계정\n연락처 ' + number),
        ):
            for language in ('ko', 'en'):
                with self.subTest(kind=kind, language=language), patch(
                        'colvia.ui_language.language_status', return_value={'language': language}):
                    driver = prepared(source, kind)
                    hit, = driver.suggestions
                    self.assertEqual((hit.start, hit.end), (source.index(number), source.index(number) + len(number)))
                    selected = driver.preview([(hit.start, hit.end)])
                    self.assertIn(selected, [source.replace(number, mark) for mark in ('〔가림〕', '〔Masked〕')])

    def test_numbers_already_masked_are_not_offered_again(self):
        for source, value in (
            ('전화 +82 10-1234-5678', '+82 10-1234-5678'),
            ('계좌번호: 4242424242424242', '4242424242424242'),
            ('비밀번호: 4242-4242-4242-4242', '4242-4242-4242-4242'),
            ('비밀번호: 010101-3000000', '010101-3000000'),
        ):
            with self.subTest(source=source):
                d = prepared(source)
                self.assertNotIn(value, d.candidate)
                self.assertFalse(d.suggestions)
                self.assertFalse(d.safe_for_result(value))

    def test_ordinary_quantities_and_unrelated_fragments_are_ignored(self):
        for source in ('만료일 2026-11-10', '127.0.0.1', '샘플 999999-3000000',
                       '금액 120000000000000원', '비율 2.0123456789012345',
                       '범위 +1234567', '범위 +1234567890123456', 'reference-4242424242424242',
                       'build_0101013000000v2', '버전 123456789012345678901234'):
            with self.subTest(source=source):
                d = prepared(source)
                self.assertEqual(d.candidate, source)
                self.assertFalse(d.suggestions)
