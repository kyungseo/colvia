"""Keep review locations when nearby text is edited."""

import unittest

from colvia.pseudonym_document import Document, units
from colvia.pseudonym_review_checks import ReviewChecks


def _change(doc, action, text, *, last=False):
    first = doc.text.rindex(text) if last else doc.text.index(text)
    doc.change(action, units(doc.text[:first]), units(doc.text[:first + len(text)]), False)


def _marked(doc, text, *, last=False):
    first = doc.original.rindex(text) if last else doc.original.index(text)
    return first, first + len(text)


class RemainingReviewClues(unittest.TestCase):
    def test_postal_and_certificate_checks_follow_the_visible_values(self):
        for locale, shipping, specialist in (
            ('en', 'Shipping', 'Specialist'), ('ko', '발송지', '정보관리기술사'),
        ):
            with self.subTest(locale=locale):
                doc = Document(f'🔎 {shipping}: 10 Example Road, Sampleton 01234\n'
                               f'{shipping}: 25 Fictional Road, Paperford 01234\n'
                               f'{specialist} (12345)\n', locale)
                first = _marked(doc, '01234')
                second = _marked(doc, '01234', last=True)
                certificate = _marked(doc, '12345')
                labels = {first: 'postal', second: 'postal', certificate: 'certificate'}

                def assert_locations(expected, *, kept=0, excluded=0):
                    checks = ReviewChecks(doc)
                    self.assertEqual({pair: 'identifier' for pair in expected}, checks.pending)
                    self.assertEqual({pair: labels[pair] for pair in expected}, checks.number_labels)
                    self.assertEqual(len(expected), checks.counts['identifier'])
                    self.assertEqual(sum(pair in expected for pair in (first, second)), checks.counts['postal'])
                    self.assertEqual(int(certificate in expected), checks.counts['certificate'])
                    self.assertEqual((kept, excluded), (checks.counts['kept'], checks.counts['excepted']))
                    return checks

                all_locations = {first, second, certificate}
                assert_locations(all_locations)
                for text in ('Sampleton', 'Paperford', specialist):
                    _change(doc, 'alias', text)
                    assert_locations(all_locations)
                    self.assertIn('01234', doc.text)
                    self.assertIn('12345', doc.text)
                sharing = ReviewChecks(doc).sharing_summary()
                self.assertIn('우편번호 2곳' if locale == 'ko' else 'Postal codes 2', sharing)
                self.assertIn('자격증 번호 1곳' if locale == 'ko' else 'Certificate numbers 1', sharing)

                _change(doc, 'keep', '01234')
                assert_locations({second, certificate}, kept=1)
                self.assertEqual(2, doc.text.count('01234'))
                _change(doc, 'exclude', '12345')
                assert_locations({second}, kept=1, excluded=1)
                self.assertIn('12345', doc.text)
                _change(doc, 'mask', '01234', last=True)
                assert_locations(set(), kept=1, excluded=1)
                self.assertEqual(1, doc.text.count('01234'))
                doc.undo()
                assert_locations({second}, kept=1, excluded=1)
                doc.undo()
                assert_locations({second, certificate}, kept=1)
                doc.undo()
                assert_locations(all_locations)
                doc.redo()
                assert_locations({second, certificate}, kept=1)
                doc.redo()
                assert_locations({second}, kept=1, excluded=1)
                doc.redo()
                assert_locations(set(), kept=1, excluded=1)

    def test_first_review_after_context_edit_retains_the_sensitive_location(self):
        for locale, text, label, value in (
            ('en', '🔎 internal key: fictionalword', 'key', 'fictionalword'),
            ('ko', '🔎 시험 비밀값: 합성자료', '비밀값', '합성자료'),
        ):
            with self.subTest(locale=locale):
                doc = Document(text, locale)
                source_location = _marked(doc, value)
                _change(doc, 'mask', label)
                checks = ReviewChecks(doc)
                self.assertEqual({source_location: 'sensitive'}, checks.pending)
                self.assertEqual(1, checks.counts['sensitive'])
                _change(doc, 'keep', value)
                self.assertIn(value, doc.text)
                self.assertEqual({}, ReviewChecks(doc).pending)
                doc.undo()
                self.assertEqual({source_location: 'sensitive'}, ReviewChecks(doc).pending)
                doc.redo()
                self.assertEqual({}, ReviewChecks(doc).pending)

    def test_sharing_and_review_mentions_unlisted_details_even_at_zero(self):
        for locale, text, terms, search in (
            ('en', 'Plain text.', ('addresses', 'building names', 'system names'), 'Find names or text'),
            ('ko', '일반 문장입니다.', ('주소', '건물명', '시스템 이름'), '이름·주소 찾기'),
        ):
            with self.subTest(locale=locale):
                checks = ReviewChecks(Document(text, locale))
                self.assertEqual({}, checks.pending)
                self.assertEqual('', checks.summary(sharing=True))
                for message in (checks.caution(), checks.sharing_summary()):
                    for term in terms:
                        self.assertIn(term, message)
                self.assertIn(search, checks.caution())
