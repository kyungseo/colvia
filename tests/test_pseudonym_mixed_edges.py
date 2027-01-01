"""Attached letters require owner review, never silent replacement or delivery."""
from unicodedata import normalize
from unittest import TestCase
from unittest.mock import patch

from colvia._copydesk.engine.copy_names import joined_name_spans
from colvia.platforms.pptx_pseudonym_driver import JoinedName
from colvia.pseudonym_chat import restored
from colvia.pseudonym_document import Document, units
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_review_session import Review


class MixedNameEdges(TestCase):
    def check_review(self, language, name, occurrence, *, automatic=False):
        label = '사람 A' if language == 'ko' else 'Person A'
        field = '담당자' if language == 'ko' else 'Contact'
        text = f'{field}: {name}\n\n{occurrence}.\n'
        if not automatic:
            doc = Document(text, language, kind='md')
            if name not in doc.mapping.values():
                i = doc.text.index(name)
                doc.change('alias', units(doc.text[:i]), units(doc.text[:i+len(name)]), True)
            self.assertIn(occurrence, doc.text)
            start = text.rindex(name)
            self.assertTrue(any(a <= start and b >= start+len(name)
                                for a, b in ReviewChecks(doc).pending))
            self.assertGreater(restored(occurrence, doc.mapping, language)[3], 0)
        frames = []
        review = Review(text.encode(), '.md', {} if automatic else {label:name}, None,
                        lambda page: frames.append(page) or {'action':'cancel'},
                        scope='minutes.md', editable_names=True)
        d = review.driver
        first = d.document.source.rindex(name)
        span = (first, first+len(name))
        self.assertIn(span, [r.span for r in review._visible_recommendations()])
        with self.assertRaises(JoinedName):
            d.preview()
        self.assertIsNone(review.finish())
        self.assertNotIn('accept', dict(frames[0]['actions']))
        self.assertIn('suggestions', dict(frames[0]['actions']))
        if not automatic:
            self.assertIn('다른 글자' if language == 'ko' else 'letters', frames[0]['hint'])
        masked = d.preview([span])
        self.assertIn(occurrence.replace(name, d.marker), masked)
        self.assertTrue(d.safe_for_agent(masked))
        self.assertFalse(d.safe_for_agent(occurrence))
        self.assertFalse(d.safe_for_result(occurrence))

    def test_korean_name_next_to_english_in_body_or_filename(self):
        for language in ('ko', 'en'):
            for occurrence in ('윤가온PM', 'PM윤가온', 'PM윤가온QA', '회의록_윤가온PM_v2.docx',
                               'minutes_PM윤가온_v2.pdf', 'ＰＭ윤가온', '윤가온ＰＭ'):
                with self.subTest(lang=language, occurrence=occurrence), patch(
                        'colvia.ui_language.ui_language', return_value=language):
                    self.check_review(language, '윤가온', occurrence)

    def test_automatic_mask_also_protects_repeated_names(self):
        for occurrence in ('PM윤가온', '윤가온PM', '회의록_PM윤가온_v2.docx'):
            with self.subTest(occurrence=occurrence):
                self.check_review('ko', '윤가온', occurrence, automatic=True)

    def test_composed_and_decomposed_name_positions(self):
        for form in ('NFC', 'NFD'):
            text = normalize(form, '자료_PM윤가온_윤가온QA.txt')
            self.assertEqual([normalize('NFC', text[a:b]) for a,b in joined_name_spans(text, ['윤가온'])],
                             ['윤가온', '윤가온'])

    def test_no_new_word_split_for_ordinary_prefixes(self):
        self.assertFalse(list(joined_name_spans('첫윤가온 새윤가온 Annex', ['윤가온', 'Ann'])))

    def test_hangul_before_english_and_known_title_before_hangul(self):
        for language in ('en', 'ko'):
            for name, occurrence in (('Jo Hartwell', '담당Jo Hartwell'),
                                     ('윤가온', '대표이사윤가온'),
                                     ('윤가온', '자료_담당윤가온.pdf')):
                with self.subTest(language=language, occurrence=occurrence), patch(
                        'colvia.ui_language.ui_language', return_value=language):
                    self.check_review(language, name, occurrence)
        self.assertFalse(list(joined_name_spans('전대표이사윤가온 위원장윤가온', ['윤가온'])))

    def test_long_name_can_be_masked_instead_of_losing_the_preview(self):
        name = '가람데이터진흥원'
        text = f'{name}.\n\n{name}외 2곳'
        frames = []
        review = Review(text.encode(), '.md', {'기관 A':name}, None,
                        lambda page: frames.append(page) or {'action':'cancel'},
                        scope='minutes.md', editable_names=True)
        d = review.driver
        with self.assertRaises(JoinedName):
            d.preview()
        self.assertIsNone(review.finish())
        self.assertNotIn('accept', dict(frames[0]['actions']))
        i = d.document.source.rindex(name)
        masked = d.preview([(i,i+len(name))])
        self.assertIn(d.marker + '외 2곳', masked)
        self.assertTrue(d.safe_for_agent(masked))
        self.assertFalse(d.safe_for_result(name + '외 2곳'))

    def test_other_scripts_beside_hangul_names(self):
        for language in ('ko', 'en'):
            for occurrence in ('前윤가온 대표', '윤가온外 2명', '윤가온氏', 'ア윤가온',
                               '윤가온ア', '보고_前윤가온_v2.pdf', '윤가온中', '前윤가온氏'):
                with self.subTest(lang=language, term=occurrence), patch(
                        'colvia.ui_language.ui_language', return_value=language):
                    self.check_review(language, '윤가온', occurrence)
        for occurrence in ('前윤가온', '윤가온氏', 'ア윤가온'):
            with self.subTest(term=occurrence):
                self.check_review('ko', '윤가온', occurrence, automatic=True)

    def test_short_name_offsets_and_jamo(self):
        for form in ('NFC', 'NFD'):
            text = normalize(form, '前김철 / 김철氏 / ア김철 / 김철ア')
            self.assertEqual([normalize('NFC', text[a:b]) for a,b in joined_name_spans(text, ['김철'])],
                             ['김철'] * 4)
        for jamo in ('ㄱ', '\u1100', '\ua960', '\ud7b0', '\uffa1'):
            text = f'{jamo}윤가온 윤가온{jamo} 첫윤가온 Annex'
            self.assertFalse(list(joined_name_spans(text, ['윤가온', 'Ann'])))
