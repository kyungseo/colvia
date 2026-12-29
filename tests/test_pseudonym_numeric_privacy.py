"""Masked numeric fields stay private in the source, follow-ups and local warnings."""

from unicodedata import normalize
import unittest

from colvia.pseudonym_chat import prepare_question, restored
from colvia.pseudonym_detection import contains_private, detect
from colvia.pseudonym_document import Document, units


class NumericPrivacy(unittest.TestCase):
    def assert_private(self, field, text, digits, language):
        original = Document.extract(field.encode(), '.txt', language, allow_disclosure=True)
        hidden, mask = original.masked_values(), original.mask
        self.assertTrue(hidden)
        self.assertTrue(contains_private(text, hidden))
        self.assertEqual(text.replace(digits, mask), prepare_question(text, {}, language, hidden=hidden))
        left = units(text[:text.index(digits)])
        self.assertEqual((text, [[left, left + units(digits), 'warning']], 0, 1),
                         restored(text, {}, language, hidden=hidden))
        for source in (field + '\n' + text, text + '\n' + field):
            copy = Document.extract(source.encode(), '.txt', language, allow_disclosure=True)
            self.assertEqual(source.replace(field, original.text).replace(digits, mask), copy.text)
            self.assertTrue(all(h.locked and not h.exception_allowed for h in detect(source)))

    def test_shared_boundaries(self):
        for language in ('ko', 'en'):
            for phrase in ('482913인데', '482913번', '482913이라고', '코드482913', '482913을',
                           '482913인가요?', '482913번입니다', 'The code is 482913.', 'code482913',
                           'OTP482913', 'PIN482913', '482913th', 'prefix482913suffix'):
                with self.subTest(language=language, phrase=phrase):
                    self.assert_private('인증번호: 482913', phrase, '482913', language)
            self.assert_private('OTP: 0075', '✅ ＣＯＤＥ００７５', '００７５', language)
            self.assert_private('인증 번호: ４８２９１３', normalize('NFD', '✅ 코드482913번'), '482913', language)
            self.assert_private('verification code: 482913', normalize('NFD', '４８２９１３이라고'), '４８２９１３', language)

    def test_short_codes_and_uids_are_not_new_document_seeds(self):
        for language in ('ko', 'en'):
            for field, number in (('OTP: ', '47'), ('UID: ', '1000')):
                source = f'{number}\n{field}{number}\n{number}'
                doc = Document.extract(source.encode(), '.txt', language)
                self.assertEqual(f'{number}\n{field}{doc.mask}\n{number}', doc.text)
                text = number + '인데'
                hidden = doc.masked_values()
                self.assertEqual(doc.mask + '인데', prepare_question(text, {}, language, hidden=hidden))
                self.assertEqual((text, [[0, len(number), 'warning']], 0, 1),
                                 restored(text, {}, language, hidden=hidden))

    def test_labelled_decimal_keeps_original_offsets_and_endings(self):
        for language in ('ko', 'en'):
            for source in ('인증번호: 482913인데', '인증번호는 482913번', '일회용 코드=482913이라고',
                           '인증 번호: 482913을', 'ＯＴＰ＝４８２９１３', 'Verification code is 482913.',
                           normalize('NFD', '✅ 인증번호：４８２９１３번입니다')):
                with self.subTest(source=source, language=language):
                    digits = '482913' if '482913' in source else '４８２９１３'
                    doc = Document.extract(source.encode(), '.txt', language, allow_disclosure=True)
                    self.assertEqual((digits,), doc.masked_values())
                    self.assertEqual(source.replace(digits, doc.mask), doc.text)
                    self.assertEqual(doc.text, prepare_question(source, {}, language))
                    self.assertEqual(1, restored(source, {}, language)[-1])

    def test_ordinary_numbers_and_non_numeric_boundaries(self):
        prose = ('1000건 1000원 1000명 1000회 1000개 1000번째 10000 １１０００건 1.1000.4 '
                 '1000:31 12,1000 1000/12 12/1000 web-1000 web-code1000 v1000 zipcode1000')
        requirements = ('인증번호: 6자리 숫자\nOTP: 6 digits\n인증번호는 1회\n일회용 번호: 10분 후 만료\n'
                        '인증 번호: 6시간\n인증 코드: 30초\nOTP: 8 characters')
        for language in ('ko', 'en'):
            for field in ('UID: 1000', 'OTP: 1000', '비밀번호: 1000'):
                with self.subTest(field=field, language=language):
                    doc = Document.extract((field + '\n' + prose).encode(), '.txt', language)
                    self.assertEqual((field[:-4] + doc.mask + '\n' + prose), doc.text)
                    hidden = doc.masked_values()
                    self.assertFalse(contains_private(prose, hidden))
                    self.assertEqual(prose, prepare_question(prose, {}, language, hidden=hidden))
                    self.assertEqual((prose, [], 0, 0), restored(prose, {}, language, hidden=hidden))
            self.assertEqual(requirements, prepare_question(requirements, {}, language))
        self.assertFalse(contains_private('ID인데 코드ID codeID ID번', ['ID']))
        self.assertTrue(contains_private('ID는', ['ID']))
        self.assertTrue(contains_private('prefixDemo7suffix', ['Demo7']))
        self.assertFalse(contains_private('1000 1000번', ['10000']))
