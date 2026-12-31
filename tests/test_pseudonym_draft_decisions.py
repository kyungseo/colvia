"""Review actions on a local synthetic draft, without a window or export."""
import unittest

from colvia.pseudonym_document import Document, units
from colvia.pseudonym_review_checks import ReviewChecks
import test_pseudonym_copy_editor as editor


def play(doc, *actions):
    ok, pages = editor.LocalEditorTests().exercise(doc, [*actions, ('review', 'approve')])
    assert ok
    return pages


class DraftDecisions(unittest.TestCase):
    def test_keep_starts_on_requested_page_and_does_not_make_implicit_exceptions(self):
        for language in ('ko', 'en'):
            doc = Document('Leaf\n' * 43, language)
            doc.change('alias', 0, 4, True)
            doc.focus = doc._focus(205, 209)
            initial = doc.text
            pages = play(doc, ('review', 'keep'), ('batch', 'applyAll'))
            page = pages[1]
            self.assertIn('41–43 / 43', page['hint'])
            self.assertEqual(page['text'].count('[원문 표시]' if language == 'ko' else '[Show original]'), 1)
            self.assertEqual(doc.kept, {(205, 209)})
            self.assertEqual(doc.exceptions, set())
            self.assertEqual(doc.text.count('Leaf'), 1)
            self.assertEqual(ReviewChecks(doc).counts['excepted'], 0)
            play(doc, ('review', 'undo'))
            self.assertEqual(doc.text, initial)

    def test_unchosen_first_occurrence_and_unrelated_masks_remain_unchanged(self):
        doc = Document('Leaf Leaf Leaf', 'en')
        doc.change('alias', 0, 4, True)
        doc.focus = doc._focus(0, 4)
        def two_rows(page):
            return dict(start=0, end=units(page['text'].split('\n\n')[0])+3)
        play(doc, ('review', 'keep'), ('batch', 'skip', two_rows), ('batch', 'applyAll'))
        self.assertEqual({(5, 9)}, doc.kept)
        self.assertFalse(doc.exceptions)
        self.assertEqual(doc.text.split(' Leaf ')[0], doc.text.split(' Leaf ')[1])

    def test_money_only_in_local_menu_for_exact_visible_span(self):
        for lang, text, value in [('ko', '계약 금액: 2.5억 원', '2.5억 원'),
                                  ('en', 'Bid amount: $450,000', '$450,000'),
                                  ('ko', '지분율: 30%', '30%')]:
            doc = Document(text, lang)
            doc.focus = editor.select(doc, value)
            pages = play(doc, ('review', 'options'), ('choices', 'cancel'))
            self.assertNotIn(value, str(pages[0]['groups']))
            self.assertIn(value, dict(pages[1]['actions'])['mask'])
            self.assertNotIn(value, dict(pages[1]['actions'])['cancel'])
            self.assertEqual(text, doc.text)

    def test_original_spellings_only_shown_on_explicit_inspection(self):
        for lang in ('ko', 'en'):
            spellings = ['(주)마루시스템즈', '주식회사 마루시스템즈', 'North Quay LLC']
            doc = Document('\n'.join(spellings), lang)
            for name in spellings:
                if name in doc.text:
                    i = doc.text.index(name)
                    doc.change('alias', i, i + len(name), False)
            doc.focus = doc._focus(0, len(spellings[0]))
            before = doc.text, dict(doc.mapping)
            pages = play(doc, ('review', 'options'), ('choices', 'inspect'), ('original', 'back'))
            self.assertIn('비교' if lang == 'ko' else 'Compare', dict(pages[1]['actions'])['inspect'])
            for name in spellings[:2]:
                self.assertNotIn(name, str(pages[0]['groups'])+str(pages[1]))
                self.assertIn(name, pages[2]['text'])
            self.assertNotIn(spellings[2], pages[2]['text'])
            self.assertEqual(before, (doc.text, doc.mapping))
