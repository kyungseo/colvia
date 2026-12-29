"""Exact financial numeric selections preserve units and reversible source ranges."""

import os
import unittest

from colvia.codec import RecordError
from colvia.pseudonym_chat import prepare_question, restored
from colvia.pseudonym_copy_editor import find
from colvia.pseudonym_document import Document

import test_pseudonym_chat as chat_tests
from test_r13_typed_alias import select


class NumericSelections(unittest.TestCase):
    def test_single_selection_and_literal_find_restore_exact_units(self):
        cases = (
            ('en', 'The deposit is $84,700.25.', '$84,700.25', '84,700.25', 'Amount'),
            ('en', 'Allow 17% for inspection.', '17%', '17', 'Ratio'),
            ('ko', '검사비 62,300원을 지급합니다.', '62,300원', '62,300', '금액'),
            ('ko', '시험 비율은 ２３．５％입니다.', '２３．５％', '２３．５', '비율'),
        )
        for language, row, whole, body, category in cases:
            for from_search in (False, True):
                for picked in (whole, body):
                    with self.subTest(row=row, searched=from_search, picked=picked):
                        source = '🔎\n' + row
                        doc = Document(source, language)
                        coords = select(doc, picked)
                        if from_search:
                            self.assertEqual(find(doc, picked, 0, 0, True), (1, 1))
                            self.assertEqual(doc.focus, list(coords))
                            coords = doc.focus
                        doc.change('alias', *coords, False)
                        label = f'⟦{category} A·{doc.code}⟧'
                        self.assertEqual(doc.mapping, {label: picked})
                        self.assertEqual(doc.text, source.replace(picked, label))
                        self.assertEqual(restored(doc.text, doc.mapping, language)[0], source)

    def test_only_complete_bodies_inherit_financial_kind(self):
        cases = (
            ('The deposit is $89,650.', '650'),
            ('The deposit is $89,650.50.', '89,650'),
            ('Apply 27.5% locally.', '27'),
            ('The record is 27.', '27'),
            ('The charge is 27–35%.', '27'),
            ('잔액은 4억 7,000만 원입니다.', '7,000'),
        )
        for source, picked in cases:
            with self.subTest(source=source, picked=picked):
                doc = Document(source, 'en')
                doc.change('alias', *select(doc, picked), False)
                self.assertEqual(doc.mapping, {f'⟦Name A·{doc.code}⟧': picked})

    def test_bulk_uses_eligible_field_bodies_and_keeps_same_text_elsewhere(self):
        original = ('계약 금액: 63,500원\n사업 금액: 63,500원\n금액: 63,500원\n'
                    '개별 비용은 63,500원입니다.\n참고 숫자: 63,500\n부분: 163,500')
        doc = Document(original, 'ko')
        target = select(doc, '63,500')
        planned, skipped = doc.batch_ranges(*target, visible_only=True)
        self.assertEqual((len(planned), skipped), (3, 2))
        self.assertEqual(doc.change('alias', *target, True, excluded=(planned[1],)),
                         (planned[0], planned[2]))
        alias = f'⟦금액 A·{doc.code}⟧'
        self.assertEqual(doc.mapping, {alias: '63,500'})
        self.assertEqual(doc.text.count(alias + '원'), 2)
        self.assertIn('사업 금액: 63,500원', doc.text)
        self.assertIn('개별 비용은 63,500원입니다.', doc.text)
        self.assertIn('참고 숫자: 63,500', doc.text)
        self.assertIn('부분: 163,500', doc.text)
        changed = doc.text
        self.assertEqual(restored(changed, doc.mapping, 'ko')[0], original)
        self.assertEqual(doc.undo(), ('alias', 2))
        self.assertEqual((doc.text, doc.mapping), (original, {}))
        self.assertEqual(doc.redo(), ('alias', 2))
        self.assertEqual(doc.text, changed)

    def test_numeric_spelling_does_not_join_amount_ratio_and_plain_locations(self):
        source = 'Amount: $17\nRatio: 17%\nCount: 17\nA separate fee is $17.'
        for order in (
            ('Amount:', 'Ratio:', 'Count:', 'separate fee'),
            ('Count:', 'Ratio:', 'Amount:', 'separate fee'),
        ):
            with self.subTest(order=order):
                doc = Document(source, 'en')
                for nearby in order:
                    doc.change('alias', *select(doc, '17', after=nearby), False)
                a, b, c = (f'⟦{kind} A·{doc.code}⟧' for kind in ('Amount', 'Ratio', 'Name'))
                self.assertEqual(doc.mapping, {a: '17', b: '17', c: '17'})
                self.assertEqual(doc.text.count(a), 2)
                self.assertEqual(restored(doc.text, doc.mapping, 'en')[0], source)
                self.assertEqual(prepare_question('About 17.', doc.mapping, 'en'), 'About 〔Masked〕.')
                self.assertEqual(doc.undo(), ('alias', 1))
                self.assertEqual(doc.text.count(a), 1)
                self.assertEqual(doc.redo(), ('alias', 1))
                self.assertEqual(doc.text.count(a), 2)

    def test_bulk_cannot_take_a_partial_financial_match_from_an_ordinary_selection(self):
        source = 'Count: 700\nOther count: 700\nDue now: $41,700.'
        doc = Document(source, 'en')
        ranges, skipped = doc.batch_ranges(*select(doc, '700'), visible_only=True)
        self.assertEqual((len(ranges), skipped), (2, 1))
        doc.change('alias', *select(doc, '700'), True)
        self.assertIn('Due now: $41,700.', doc.text)

    def test_crossing_existing_marker_remains_blocked_after_original_find(self):
        doc = Document('The deposit is $83,100.', 'en')
        doc.change('alias', *select(doc, '83,100'), False)
        state = doc.text, doc.edits, dict(doc.mapping), tuple(doc.history)
        self.assertEqual(find(doc, '$83,100', 0, 0, True), (1, 1))
        with self.assertRaisesRegex(RecordError, 'copy-selection-unavailable'):
            doc.change('alias', *doc.focus, False)
        self.assertEqual((doc.text, doc.edits, doc.mapping, tuple(doc.history)), state)


@unittest.skipUnless(os.name == 'posix', 'Isolated project')
class SavedNumericSelections(unittest.TestCase):
    def test_same_numeric_body_round_trips_through_approved_store(self):
        case = chat_tests.LocalTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        source = b'Deposit: $79\nRatio: 79%\n'
        case.path.write_bytes(source)
        doc = Document.extract(source, '.txt', 'en')
        for nearby in ('Deposit:', 'Ratio:'):
            doc.change('alias', *select(doc, '79', after=nearby), False)
        saved = case.store.approve(case.path, source, doc)
        reopened = case.store.load(saved.commitment)
        self.assertEqual(reopened.mapping, doc.mapping)
        self.assertEqual({label.split()[0] for label in reopened.mapping}, {'⟦Amount', '⟦Ratio'})
        self.assertEqual(restored(reopened.text, reopened.mapping, 'en')[0].encode(), source)
