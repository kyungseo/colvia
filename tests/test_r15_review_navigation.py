"""Native-neutral position and revision journeys for synthetic bilingual text."""
import unittest

from colvia.pseudonym_document import Document, indices
from test_pseudonym_copy_editor import LocalEditorTests as _Editor, select
from colvia.pseudonym_residuals import numbered_fields

exercise = _Editor().exercise
del _Editor


class RemainingReviewTests(unittest.TestCase):
    def test_context_after_names_before_identifiers_wraps_without_edits(self):
        for lang, text, expected in (
            ('en', '🌱 Budget: USD 3,000,000\nOwnership share: 21%\nCEO: Alice Miller\nAddress: River Road, Seoul 06134',
             ['Alice Miller', 'USD 3,000,000', '21%', '06134']),
            ('ko', '🌱 예산: 3,000,000원\n지분율 21%', ['3,000,000원', '21%']),
        ):
            with self.subTest(lang=lang):
                doc = Document(text, lang)
                initial = doc.text
                _, pages = exercise(doc, [('review', 'nextOpen')] * (len(expected) + 1) + [('review', 'approve')])
                self.assertEqual([page['text'][slice(*indices(page['text'], *page['focus']))]
                                  for page in pages[1:]], [*expected, expected[0]])
                self.assertEqual(doc.text, initial)

    def test_visible_order_reports_group_position_and_wrap_in_both_languages(self):
        for lang in ('en', 'ko'):
            doc = Document('🌱 Xr87\nBudget: USD 3,000,000\nShare: 21%\nCEO: Alice Miller\nDemo$Only', lang)
            _, pages = exercise(doc, [('review', 'nextOpen')] * 6 + [('review', 'approve')])
            stops = [p['text'][slice(*indices(p['text'], *p['focus']))] for p in pages[1:]]
            self.assertEqual(stops, ['Demo$Only', 'Alice Miller', 'USD 3,000,000', '21%', 'Xr87', 'Demo$Only'])
            for page, n in zip(pages[1:], [1,2,3,4,5,1]):
                self.assertIn(f'전체 {n}/5' if lang == 'ko' else f'Overall {n} of 5', page['status'])
                self.assertNotIn(stops[n-1], page['status'])
            self.assertIn('다음 묶음' if lang == 'ko' else 'Next group', pages[3]['status'])
            self.assertIn('2/2' if lang == 'ko' else '2 of 2', pages[4]['status'])
            self.assertIn('처음' if lang == 'ko' else 'Back to the start', pages[6]['status'])
            self.assertFalse(doc.dirty)

    def test_financial_highlights_are_visible_not_edits_and_follow_undo(self):
        for lang in ('ko', 'en'):
            doc = Document('🌱 Budget: USD 3,000,000, share 21%', lang)
            before = doc.text
            selected = select(doc, 'USD 3,000,000')
            _, pages = exercise(doc, [('review', 'alias', dict(start=selected[0], end=selected[1])),
                                      ('review', 'undo'), ('review', 'approve')])
            def financial(frame):
                return [(kind, frame['text'][slice(*indices(frame['text'], a, b))])
                        for a, b, kind in frame['marks'] if kind in ('amount', 'ratio')]
            expected = [('amount', 'USD 3,000,000'), ('ratio', '21%')]
            self.assertEqual(financial(pages[0]), expected)
            self.assertEqual(financial(pages[1]), expected[1:])
            self.assertEqual(financial(pages[2]), expected)
            self.assertEqual(doc.text, before)
            self.assertFalse(doc.dirty)

    def test_after_one_more_and_redo_navigates_changed_locations(self):
        for lang in ('en', 'ko'):
            doc = Document('🌱 Acacia\nAcacia\nAcacia', lang)
            doc.focus = select(doc, 'Acacia')
            _, pages = exercise(doc, [
                ('review', 'options'), ('choices', 'aliasOne'),
                ('review', 'options'), ('choices', 'quickAlias'),
                ('review', 'undo'), ('review', 'redo'), ('review', 'nextMatch'),
                ('review', 'nextMatch'), ('review', 'approve')])
            self.assertEqual(pages[2]['text'].count('Acacia'), 2)
            self.assertEqual(pages[5]['text'], pages[2]['text'])
            self.assertEqual(pages[6]['text'], pages[4]['text'])
            self.assertNotIn('Acacia', doc.text)
            self.assertNotEqual(pages[-2]['focus'], pages[-1]['focus'])

    def test_postal_cue_not_an_arbitrary_five_digit_field(self):
        text = 'Server, listener port 15210\nOffice, Seoul 06134\nCertificate ID: AA-12345'
        self.assertEqual([(text[i:j], kind) for i, j, kind in numbered_fields(text)],
                         [('06134', 'postal'), ('AA-12345', 'certificate')])

    def test_confirmation_has_counts_and_restriction_without_editor_prompts(self):
        from colvia.pseudonym_review_checks import ReviewChecks
        for lang, label, warning, prompt in (('en', 'RRN', 'This document restricts', 'Find names or text'),
                                              ('ko', '주민번호', '외부 공유 제한', '이름·주소 찾기')):
            text = f'Do not distribute\n{label}: 0000001234567\nBudget: USD 7,000'
            doc = Document(text, lang)
            self.assertNotIn('0000001234567', doc.text)
            self.assertNotIn('0000001234567', doc.mapping.values())
            self.assertTrue(any(not e.reversible and text[e.start:e.end] == '0000001234567'
                                for e in doc.edits))
            checks = ReviewChecks(doc)
            note = checks.sharing_summary()
            self.assertTrue(note.startswith(warning))
            self.assertNotIn(prompt, note)
            self.assertIn('금액' if lang == 'ko' else 'amounts', note)
            self.assertNotIn('7,000', note)
