"""Multi-value edits reuse the review protocol and one history entry."""

import os
import unittest

from colvia.codec import RecordError
from colvia.pseudonym_chat import restored
from colvia.pseudonym_copy_editor import find
from colvia.pseudonym_document import Document, units

import test_pseudonym_chat as chat_tests
import test_pseudonym_copy_editor as editor


SOURCE = ('Contract value: $72,400\nProject budget: $65,900\nAmount: $72,400\n'
          'Annual salary: $38,200\nRatio: 47%\nEquity stake: 28%')
MENU = (('review', 'options'), ('choices', 'quickAlias'))


def choose_sidebar(page, label):
    row = next(spot for title, spots in page['groups'] for spot in spots if label in spot[2])
    return dict(start=row[0], end=row[1])


def exclude_line(number):
    def select(page):
        target = next(row for row in page['text'].splitlines() if f' {number}.  ' in row)
        start = page['text'].index(target)
        return dict(start=units(page['text'][:start]), end=units(page['text'][:start + len(target)]))
    return select


class NumericGroups(unittest.TestCase):
    def run_review(self, doc, *steps):
        return editor.LocalEditorTests().exercise(doc, [*steps, ('review', 'approve')])[1]

    def test_sidebar_amounts_get_distinct_aliases_and_leave_unselected_rows(self):
        for lang, kind in (('ko', '금액'), ('en', 'Amount')):
            with self.subTest(lang=lang):
                doc = Document(SOURCE, lang)
                pages = self.run_review(doc,
                    ('review', 'options', lambda page: choose_sidebar(page, kind)),
                    ('choices', 'quickAlias'),
                    ('batch', 'skip', exclude_line(4)),
                    ('batch', 'applyAll'),
                    ('review', 'undo'), ('review', 'redo'))
                self.assertIn(kind, dict(pages[1]['actions'])['quickAlias'])
                self.assertIn('4', pages[2]['title'])
                self.assertNotIn('keep', dict(pages[2]['actions']))
                self.assertEqual({f'⟦{kind} A·{doc.code}⟧': '$72,400',
                                  f'⟦{kind} B·{doc.code}⟧': '$65,900'}, doc.mapping)
                self.assertEqual(doc.text.count(f'⟦{kind} A·{doc.code}⟧'), 2)
                self.assertIn('Annual salary: $38,200', doc.text)
                self.assertIn('Ratio: 47%', doc.text)
                self.assertEqual(SOURCE, pages[5]['text'])
                self.assertEqual(doc.text, pages[4]['text'])
                self.assertEqual(SOURCE, restored(doc.text, doc.mapping, lang)[0])
                self.assertEqual(1, len(doc.history))
                self.assertEqual(('alias', 3), doc.undo())
                self.assertEqual(SOURCE, doc.text)

    def test_skipped_row_is_never_labelled_as_masked_or_aliased(self):
        for lang, visible, kind in [('en', 'Skipped in batch, still visible', 'Amount'), ('ko', '일괄 처리에서 뺀 원문', '금액')]:
            for action in ('applyAll', 'applyOne'):
                for number in (3, 4):
                    with self.subTest(lang=lang, action=action, number=number):
                        doc = Document(SOURCE, lang)
                        doc.focus = editor.select(doc, '$72,400')
                        pages = self.run_review(doc, *MENU, ('batch', 'skip', exclude_line(number)),
                                                ('batch', action), ('review', 'undo'), ('review', 'redo'))
                        for page in (pages[4], pages[6]):
                            titles = [s for s, _ in page['groups'] if visible in s]
                            self.assertEqual(len(titles), 1)
                            self.assertTrue(titles[0].startswith(kind + ' 1 · '), titles)
                            self.assertNotIn('Masked', titles[0])
                            self.assertNotIn('가림', titles[0])
                        self.assertFalse(any(visible in s for s, _ in pages[5]['groups']))

    def test_ratio_group_masks_without_capturing_amounts(self):
        doc = Document(SOURCE, 'en')
        doc.focus = editor.select(doc, '47%')
        pages = self.run_review(doc, *MENU, ('batch', 'applyOne'))
        self.assertIn('Ratio', pages[2]['title'])
        self.assertEqual('Mask permanently (2)', dict(pages[2]['actions'])['applyOne'])
        self.assertIn('$72,400', doc.text)
        self.assertNotIn('47%', doc.text)
        self.assertNotIn('28%', doc.text)
        self.assertEqual({}, doc.mapping)
        self.assertEqual(doc.text, restored(doc.text, doc.mapping, 'en')[0])
        self.assertEqual(('mask', 2), doc.undo())
        self.assertEqual(SOURCE, doc.text)

    def test_number_group_only_includes_visible_number_positions(self):
        source = ('V: 31700371\nV: 42500883\nV: 60001707\n'
                  'Q: x-y-61\nPassport No.: P94827263\nOrdinary count: 27')
        doc = Document(source, 'en')
        doc.focus = editor.select(doc, '31700371')
        doc.change('keep', *editor.select(doc, '42500883'), False)
        doc.focus = editor.select(doc, '31700371')
        pages = self.run_review(doc, *MENU, ('batch', 'applyAll'))
        self.assertIn('Number', pages[2]['title'])
        self.assertNotIn('P94827263', pages[2]['text'])
        self.assertEqual({f'⟦Number A·{doc.code}⟧': '31700371',
                          f'⟦Number B·{doc.code}⟧': '60001707'}, doc.mapping)
        self.assertIn('42500883', doc.text)
        self.assertIn('x-y-61', doc.text)
        self.assertNotIn('P94827263', doc.text)
        self.assertIn('27', doc.text)
        self.assertEqual(('alias', 2), doc.undo())
        self.assertEqual(('keep', 1), doc.undo())

    def test_certificate_group_and_single_use_a_distinct_scoped_type(self):
        original = ('PMP (QA-584021) and CISSP (QP-392890)\nV: 31700371\nV: 42500883\n'
                    'Certificate number: ZX-9345724\nPostal code: 78231')
        for lang, kind in (('ko', '자격증 번호'), ('en', 'Certificate number')):
            with self.subTest(lang=lang):
                doc = Document(original, lang)
                doc.focus = editor.select(doc, 'QA-584021')
                pages = self.run_review(doc, *MENU, ('batch', 'applyAll'))
                self.assertIn(kind, pages[2]['title'])
                self.assertNotIn('ZX-9345724', pages[2]['text'])
                first, second = (f'⟦{kind} {letter}·{doc.code}⟧' for letter in 'AB')
                self.assertEqual({first: 'QA-584021', second: 'QP-392890'}, doc.mapping)
                self.assertIn('31700371', doc.text)
                self.assertIn('42500883', doc.text)
                self.assertNotIn('ZX-9345724', doc.text)
                self.assertEqual(('alias', 2), doc.undo())
                doc.change('alias', *editor.select(doc, 'QA-584021'), False)
                self.assertEqual({first: 'QA-584021'}, doc.mapping)
                self.assertEqual('QA-584021', restored(first, doc.mapping, lang)[0])
                wrong_code = ('0' if doc.code[0] != '0' else '1') + doc.code[1:]
                wrong = first.replace(doc.code, wrong_code)
                missing = first[:-1]
                text, _, unknown, _ = restored(wrong + '\n' + missing, doc.mapping, lang)
                self.assertEqual(wrong + '\n' + missing, text)
                self.assertEqual(2, unknown)
                locked = next((a, b) for (a, b), hit in doc.detections.items()
                              if hit.locked and original[a:b] == 'ZX-9345724')
                with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                    doc.change('alias', *doc._focus(*locked), False)

    def test_single_number_batch_reuses_its_kind_without_joining_certificate(self):
        original = 'V: 31700371\nV: 31700371\nPMP (31700371)'
        doc = Document(original, 'en')
        target = editor.select(doc, '31700371')
        planned, skipped = doc.batch_ranges(*target, visible_only=True)
        self.assertEqual((2, 1), (len(planned), skipped))
        doc.change('alias', *target, True)
        number = f'⟦Number A·{doc.code}⟧'
        certificate = f'⟦Certificate number A·{doc.code}⟧'
        self.assertEqual({number: '31700371'}, doc.mapping)
        doc.change('alias', *editor.select(doc, '31700371'), False)
        self.assertEqual({number: '31700371', certificate: '31700371'}, doc.mapping)
        self.assertEqual(original, restored(doc.text, doc.mapping, 'en')[0])

    def test_group_requires_all_pages_to_be_shown_and_remembers_exclusions(self):
        doc = Document('\n'.join(f'Amount: ${n:,}' for n in range(31_000, 31_042)), 'en')
        doc.focus = editor.select(doc, '$31,000')
        pages = self.run_review(doc, *MENU, ('batch', 'skip', exclude_line(1)),
                                ('batch', 'later'), ('batch', 'applyAll'))
        for page in pages[2:4]:
            self.assertNotIn('applyAll', dict(page['actions']))
            self.assertNotIn('applyOne', dict(page['actions']))
            self.assertIn('1–40 / 42', page['hint'])
        self.assertIn('41–42 / 42', pages[4]['hint'])
        self.assertEqual(41, len(doc.mapping))
        self.assertIn('$31,000', doc.text)
        self.assertEqual(('alias', 41), doc.undo())

    def test_cancel_and_all_excluded_preserve_history_and_fringe_edits(self):
        doc = Document(SOURCE, 'en')
        doc.change('mask', *editor.select(doc, '65,900'), False)
        doc.focus = editor.select(doc, '$72,400')
        state = doc.text, dict(doc.mapping), doc.edits, tuple(doc.history), doc.exceptions
        pages = self.run_review(doc, *MENU, ('batch', 'skip',
                                lambda f: dict(start=0, end=units(f['text']))), ('batch', 'back'))
        self.assertNotIn('applyAll', dict(pages[3]['actions']))
        self.assertNotIn('applyOne', dict(pages[3]['actions']))
        self.assertEqual(state, (doc.text, doc.mapping, doc.edits, tuple(doc.history), doc.exceptions))

    def test_compound_won_selection_requires_all_coefficients(self):
        source = '계약 금액: 6억 7,310만 원\n비용은 5억 8,621만원입니다.'
        for picked, kind in (('6억 7,310만 원', '금액'), ('6억 7,310', '금액'),
                              ('7,310', '이름'), ('6', '이름'), ('6억 7,310만', '이름'),
                              ('5억 8,621', '금액')):
            with self.subTest(picked=picked):
                doc = Document(source, 'ko')
                self.assertGreater(find(doc, picked, 0, 0, False)[0], 0)
                doc.change('alias', *doc.focus, False)
                self.assertEqual({f'⟦{kind} A·{doc.code}⟧': picked}, doc.mapping)
                self.assertEqual(source, restored(doc.text, doc.mapping, 'ko')[0])

    def test_group_rejects_a_stale_overlapping_plan_atomically(self):
        doc = Document(SOURCE, 'en')
        ranges = tuple((left, left + len(raw))
                       for raw in ('$72,400', '$65,900') if (left := SOURCE.index(raw)) >= 0)
        doc.change('mask', *editor.select(doc, '65,900'), False)
        snapshot = doc.text, doc.edits, tuple(doc.history)
        with self.assertRaisesRegex(RecordError, 'copy-selection-unavailable'):
            doc.change_group('alias', ranges)
        self.assertEqual(snapshot, (doc.text, doc.edits, tuple(doc.history)))


@unittest.skipUnless(os.name == 'posix', 'Isolated project')
class SavedNumericGroups(unittest.TestCase):
    def test_typed_numbers_restore_after_reopening_the_approved_copy(self):
        case = chat_tests.LocalTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        source = b'PMP (QA-584021), CISSP (QP-392890)\nV: 31700371\nV: 42500883\n'
        case.path.write_bytes(source)
        doc = Document.extract(source, '.txt', 'en')
        for raw in ('QA-584021', '31700371'):
            doc.focus = editor.select(doc, raw)
            editor.LocalEditorTests().exercise(doc, [*MENU, ('batch', 'applyAll'), ('review', 'approve')])
        saved = case.store.approve(case.path, source, doc)
        reopened = case.store.load(saved.commitment)
        self.assertEqual(doc.mapping, reopened.mapping)
        self.assertEqual(2, sum(label.startswith('⟦Number ') for label in reopened.mapping))
        self.assertEqual(2, sum(label.startswith('⟦Certificate number ') for label in reopened.mapping))
        self.assertEqual(source, restored(reopened.text, reopened.mapping, 'en')[0].encode())
