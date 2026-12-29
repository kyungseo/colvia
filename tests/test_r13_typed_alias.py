"""Only a whole, identified amount or ratio receives a typed manual alias."""

import os
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.pseudonym_chat import restored
from colvia.pseudonym_chat_store import APPROVED
from colvia.pseudonym_document import Document, units
from colvia.pseudonym_reply import candidates
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_review_indirect import indirect_clues

import test_pseudonym_chat as chat_tests


def select(doc, value, *, after=''):
    left = doc.text.index(value, doc.text.index(after) + len(after) if after else 0)
    return units(doc.text[:left]), units(doc.text[:left + len(value)])


class TypedAliases(unittest.TestCase):
    def test_bilingual_and_separate_ordinals(self):
        examples = (
            ('ko', '제안 금액: 금 338,000,000원 (추정예산 대비 96.57%)\n계약 금액: 2.5억 원',
             '금 338,000,000원', '96.57%', '2.5억 원', '금액', '비율', '이름'),
            ('en', 'Contract value: $350,000\nEquity stake: 96.57%\nAnnual salary: USD 92,400',
             '$350,000', '96.57%', 'USD 92,400', 'Amount', 'Ratio', 'Name'),
        )
        for language, text, first, percent, second, amount, ratio, name in examples:
            with self.subTest(language=language):
                text = '🔎 Marker\n' + text
                doc = Document(text, language)
                self.assertEqual((doc.text, doc.mapping), (text, {}))
                for label, value in ((f'{name} A', 'Marker'), (f'{amount} A', first),
                                     (f'{ratio} A', percent), (f'{amount} B', second)):
                    a, b = select(doc, value)
                    doc.change('alias', a, b, False)
                    full = f'⟦{label}·{doc.code}⟧'
                    self.assertEqual(doc.mapping[full], value)
                    self.assertIn(full, doc.text)
                    self.assertNotIn(value, doc.text)
                self.assertRegex(doc.code, '^[a-f0-9]{12}$')
                self.assertEqual(restored(doc.text, doc.mapping, language)[0], text)

    def test_named_fields_and_percentage_in_amount_context_share_review_bounds(self):
        examples = (
            ('ko', '금액: 350,000,000원 / 비율: 82%  ',
             (('350,000,000원', 'amount', '금액 A'), ('82%', 'ratio', '비율 A'))),
            ('en', 'Amount: $20,000 / Ratio: 30%',
             (('$20,000', 'amount', 'Amount A'), ('30%', 'ratio', 'Ratio A'))),
            ('ko', '제안 금액은 82%로 합의했습니다.', (('82%', 'ratio', '비율 A'),)),
            ('ko', '| 금액 | 350,000,000원 | 비율 | 82％ |',
             (('350,000,000원', 'amount', '금액 A'), ('82％', 'ratio', '비율 A'))),
        )
        for language, original, fields in examples:
            with self.subTest(original=original):
                doc = Document(original, language)
                checked = tuple((doc.original[i:j], kind) for i, j, kind in ReviewChecks(doc).indirect)
                self.assertEqual(checked, tuple((value, kind) for value, kind, _ in fields))
                for value, _, label in fields:
                    doc.change('alias', *select(doc, value), False)
                    scoped = f'⟦{label}·{doc.code}⟧'
                    self.assertEqual(doc.mapping[scoped], value)
                    self.assertIn(scoped, doc.text)
                self.assertNotIn('%', doc.text)
                self.assertEqual(restored(doc.text, doc.mapping, language)[0], original)

    def test_other_numeric_text_is_outside_the_financial_clues(self):
        for original in (
            'Numbers: 82 123456789012',
            '계좌번호: 123-456-7890',
            'Phone: +82 10-1234-5678',
            '제안 금액: 2025-01-01; 지분율: 42%-45%',
            '금액: 42%sample; 비율: 42%%',
        ):
            with self.subTest(original=original):
                self.assertEqual(tuple(indirect_clues(original)), ())

    def test_equal_numbers_require_same_identified_context_for_bulk(self):
        original = 'Equity stake: 42%\n99.9% uptime\nService SLO: 42%\nOwnership share: 42%\n'
        doc = Document(original, 'en')
        start, end = select(doc, '42%')
        plan, skipped = doc.batch_ranges(start, end, visible_only=True)
        self.assertEqual((len(plan), skipped), (2, 1))
        self.assertEqual(doc.change('alias', start, end, True), plan)
        alias, = doc.mapping
        typed = f'⟦Ratio A·{doc.code}⟧'
        self.assertEqual(alias, typed)
        self.assertEqual(doc.text.count(typed), 2)
        self.assertIn('Service SLO: 42%', doc.text)
        self.assertEqual(doc.undo(), ('alias', 2))
        self.assertEqual(doc.text, original)
        self.assertEqual(doc.redo(), ('alias', 2))
        doc.change('alias', *select(doc, '42%', after='Service SLO:'), False)
        self.assertEqual(doc.mapping, {typed: '42%'})
        self.assertEqual(doc.text.count(typed), 3)
        self.assertEqual(doc.undo(), ('alias', 1))
        self.assertIn('Service SLO: 42%', doc.text)
        self.assertEqual(doc.redo(), ('alias', 1))
        doc.renew_code()
        typed = f'⟦Ratio A·{doc.code}⟧'
        self.assertEqual(doc.mapping, {typed: '42%'})
        self.assertEqual(doc.undo(), ('alias', 1))
        self.assertEqual(doc.redo(), ('alias', 1))
        self.assertEqual(restored(doc.text, doc.mapping, 'en')[0], original)

    def test_unidentified_partial_or_range_values_keep_existing_behavior(self):
        for line, picked in (
            ('접수번호 3401', '3401'),
            ('처리 기한 42시간', '42'),
            ('제안 금액: 338,000,000원', '000,000'),
            ('계약 금액: 2025-01-01', '2025'),
            ('계약 금액: 42%', '4'),
            ('지분율: 42%-45%', '42%'),
        ):
            with self.subTest(line=line):
                doc = Document(line, 'ko')
                doc.change('alias', *select(doc, picked), False)
                self.assertEqual(doc.mapping, {f'⟦이름 A·{doc.code}⟧': picked})

    def test_protected_account_keeps_its_mask_and_never_enters_mapping(self):
        for text, language, mask in (
            ('은행 계좌번호: 123-456-7890\n계약 금액: 1,234원', 'ko', '〔가림〕'),
            ('Bank account: 123-456-7890\nContract value: $1,234', 'en', '〔Masked〕'),
        ):
            with self.subTest(language=language):
                doc = Document(text, language)
                self.assertNotIn('123-456-7890', doc.text)
                original = doc.text
                with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                    doc.change('alias', *select(doc, mask), False)
                self.assertEqual((doc.text, doc.mapping), (original, {}))

    def test_reply_confirmations_keep_12_hex_scope_and_never_guess(self):
        doc = Document('지분율: 42%', 'ko')
        doc.change('alias', *select(doc, '42%'), False)
        label, = doc.mapping
        self.assertRegex(label, r'^⟦비율 A·[0-9a-f]{12}⟧$')
        alternate = '0' if doc.code[-1] != '0' else '1'
        foreign = label[:-2] + alternate + '⟧'
        short = '비율 A'
        text = f'{label} / {short} / {foreign} / {label[:-2]}⟧ / {label[1:-1]}'
        offers = tuple(candidates(text, doc.mapping))
        self.assertEqual([(text[item.start:item.end], item.coded) for item in offers],
                         [(short, False), (label[1:-1], True)])
        self.assertEqual(restored(text, doc.mapping, 'ko', short=offers)[0], text.replace(label, '42%'))


@unittest.skipUnless(os.name == 'posix', 'Isolated project')
class SavedTypedAliases(unittest.TestCase):
    def test_prior_generic_and_new_typed_approvals_restore_independently(self):
        case = chat_tests.LocalTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        source = b'Contract value: USD 92,400\n'
        case.path.write_bytes(source)
        with patch.object(Document, '_manual_kind', return_value='name'):
            old = Document.extract(source, '.txt', 'en')
            old.change('alias', *select(old, 'USD 92,400'), False)
            prior = case.store.approve(case.path, source, old)
        old_files = {name: (prior.root / name).read_bytes()
                     for name in (APPROVED, 'names.json', 'grant.json')}
        self.assertEqual(prior.text, f'Contract value: ⟦Name A·{prior.code}⟧\n')
        current = Document.extract(source, '.txt', 'en')
        current.change('alias', *select(current, 'USD 92,400'), False)
        approved = case.store.approve(case.path, source, current)
        self.assertEqual(approved.text, f'Contract value: ⟦Amount A·{approved.code}⟧\n')
        self.assertNotEqual(prior.code, approved.code)
        for copy in (prior, approved):
            reopened = case.store.load(copy.commitment)
            self.assertEqual(reopened, copy)
            self.assertEqual(restored(reopened.text, reopened.mapping, 'en')[0].encode(), source)
        self.assertEqual({name: (prior.root / name).read_bytes() for name in old_files}, old_files)
