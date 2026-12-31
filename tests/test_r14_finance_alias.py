"""Repeated financial values in explicit single-location edits."""

import os
import unittest
from dataclasses import replace

from colvia.codec import RecordError
from colvia.pseudonym_chat import restored
from colvia.pseudonym_chat_store import APPROVED
from colvia.pseudonym_document import Document
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_review_indirect import indirect_clues

import test_pseudonym_chat as chat_tests
from test_r13_typed_alias import select


class RepeatedFinancialAliases(unittest.TestCase):
    def test_single_edits_reuse_the_active_alias_in_both_orders(self):
        cases = (
            ('ko', '계약 금액: 350,000,000원', '총 350,000,000원을 지급한다.', '350,000,000원', '금액'),
            ('ko', '지분율: 42％', '총 42％를 배정한다.', '42％', '비율'),
            ('en', 'Contract value: $350,000', 'We will pay $350,000 in full.', '$350,000', 'Amount'),
            ('en', 'Equity stake: 42%', 'The agreement transfers 42%.', '42%', 'Ratio'),
        )
        for lang, field, prose, value, category in cases:
            for first, second in ((field, prose), (prose, field)):
                with self.subTest(lang=lang, first=first, value=value):
                    original = f'🔎 {first}\n{second}\n'
                    # The financial field must retain its original field start.
                    original = original.replace('🔎 ', '🔎\n', 1)
                    doc = Document(original, lang)
                    doc.change('alias', *select(doc, value), False)
                    alias, = doc.mapping
                    self.assertEqual(alias, f'⟦{category} A·{doc.code}⟧')
                    once = doc.text, doc.edits, dict(doc.mapping)
                    changed = doc.change('alias', *select(doc, value), False)
                    self.assertEqual(len(changed), 1)
                    self.assertEqual(doc.mapping, {alias: value})
                    self.assertEqual(doc.text.count(alias), 2)
                    self.assertEqual(restored(doc.text, doc.mapping, lang)[0], original)
                    twice = doc.text, doc.edits, dict(doc.mapping)
                    self.assertEqual(doc.undo(), ('alias', 1))
                    self.assertEqual((doc.text, doc.edits, doc.mapping), once)
                    self.assertEqual(doc.redo(), ('alias', 1))
                    self.assertEqual((doc.text, doc.edits, doc.mapping), twice)

    def test_undo_reuses_the_same_typed_allocation_from_prose(self):
        doc = Document('Equity stake: 42%\nThe agreement transfers 42%.\n', 'en')
        typed = f'⟦Ratio A·{doc.code}⟧'
        doc.change('alias', *select(doc, '42%'), False)
        self.assertEqual(doc.mapping, {typed: '42%'})
        self.assertEqual(doc.undo(), ('alias', 1))
        doc.change('alias', *select(doc, '42%', after='transfers '), False)
        self.assertEqual(doc.mapping, {typed: '42%'})
        doc.change('alias', *select(doc, '42%'), False)
        self.assertEqual(doc.mapping, {typed: '42%'})
        self.assertEqual(doc.text.count(typed), 2)

    def test_batch_does_not_expand_to_prose_excluded_or_masked_locations(self):
        doc = Document('Contract value: $350,000\nProject budget: $350,000\n'
                       'Annual salary: $350,000\nAmount: $350,000\n'
                       'We will pay $350,000 in full.\n', 'en')
        doc.change('exclude', *select(doc, '$350,000', after='Project budget:'), False)
        doc.change('mask', *select(doc, '$350,000', after='Annual salary:'), False)
        start, end = select(doc, '$350,000', after='Contract value:')
        ranges, skipped = doc.batch_ranges(start, end, visible_only=True)
        self.assertEqual((len(ranges), skipped), (2, 3))
        self.assertEqual(doc.change('alias', start, end, True), ranges)
        label, = doc.mapping
        self.assertEqual(doc.text.count(label), 2)
        self.assertIn('Project budget: $350,000', doc.text)
        self.assertIn('Annual salary: 〔Masked〕', doc.text)
        self.assertIn('We will pay $350,000 in full.', doc.text)
        self.assertEqual(doc.remaining(*ranges[0]), 2)

    def test_new_field_and_prose_cues_do_not_join_financial_bulk_edits(self):
        original = ('Budget: USD 600\nTotal cost: USD 600\nThey paid USD 600.\n'
                    'Amount: USD 600\nProject budget: USD 600')
        for marker in ('Budget:', 'They paid', 'Amount:'):
            with self.subTest(marker=marker):
                doc = Document(original, 'en')
                start, end = select(doc, 'USD 600', after=marker)
                self.assertEqual((), doc.quick_alias_ranges(start, end))
                ranges, skipped = doc.batch_ranges(start, end, visible_only=True)
                expected = ('Amount:', 'Project budget:')
                if marker != 'Amount:':
                    expected = (marker, *expected)
                self.assertEqual(expected, tuple(original[:i].splitlines()[-1].strip() for i, _ in ranges))
                self.assertEqual(5 - len(expected), skipped)
                doc.change('alias', start, end, True)
                alias, = doc.mapping
                self.assertTrue(alias.startswith('⟦Amount '))
                self.assertEqual(len(expected), doc.text.count(alias))
                self.assertIn('Total cost: USD 600', doc.text)

    def test_thirty_seven_currency_amounts_in_bilingual_fields_and_prose(self):
        korean = (
            ('예산: 500,010', '500,010'),
            ('| 사업비 | 295,000 |', '295,000'),
            ('제안 금액: 금 2,410,000원', '금 2,410,000원'),
            ('운영 비용으로 120,000원을 지불합니다.', '120,000원'),
            ('합의 금액은 2.5억 원입니다.', '2.5억 원'),
            ('부대 비용 4억 8,000만 원을 확인합니다.', '4억 8,000만 원'),
            ('최대 1억 2천만 원으로 합니다.', '1억 2천만 원'),
            ('수당으로 500만 원을 지불합니다.', '500만 원'),
            ('약 30억원을 예비비에 넣습니다.', '30억원'),
            ('총액 14만원에서 조정합니다.', '14만원'),
            ('결제: ₩70,200', '₩70,200'),
            ('청구 ￦700을 검산합니다.', '￦700'),
            ('세금 포함 KRW 909,000을 지급합니다.', 'KRW 909,000'),
            ('실지급액은 600,004 KRW입니다.', '600,004 KRW'),
            ('출장비는 ＫＲＷ １２,０００입니다.', 'ＫＲＷ １２,０００'),
            ('이미 지불한 8천 원을 빼 주세요.', '8천 원'),
            ('잔액 120만 원까지 지출합니다.', '120만 원'),
            ('실비 62,100원도 포함됩니다.', '62,100원'),
        )
        english = (
            ('Budget: 460,000', '460,000'),
            ('- Total cost: 33,770', '33,770'),
            ('| Estimated budget | USD 21,000 |', 'USD 21,000'),
            ('Pay $63,000 upfront.', '$63,000'),
            ('Deposit: USD 92,400', 'USD 92,400'),
            ('The invoice lists 84,500 USD.', '84,500 USD'),
            ('Expect to pay EUR 14,000.', 'EUR 14,000'),
            ('Reimburse €2,190.72 to the team.', '€2,190.72'),
            ('Set aside £7,483 for audit costs.', '£7,483'),
            ('They spent GBP 1,845.25 overseas.', 'GBP 1,845.25'),
            ('The fee is 80,000 yen.', '80,000 yen'),
            ('The other total is ¥24,230.', '¥24,230'),
            ('Budget includes 7.5 million won.', '7.5 million won'),
            ('The total comes to EUR 1.2m.', 'EUR 1.2m'),
            ('The extra fee is 8 million euros.', '8 million euros'),
            ('The cap is 12 004 INR.', '12 004 INR'),
            ('We paid US$9,230 plus tax.', 'US$9,230'),
            ('Refund AUD 91,850 next month.', 'AUD 91,850'),
            ('The supplier quoted 20,590 CAD.', '20,590 CAD'),
        )
        self.assertEqual(37, len(korean) + len(english))
        for language, cases, label in (('ko', korean, '금액'), ('en', english, 'Amount')):
            doc = Document('\n'.join(row for row, _ in cases), language)
            expected = [(value, 'amount') for _, value in cases]
            self.assertEqual(expected, [(doc.original[i:j], kind) for i, j, kind in ReviewChecks(doc).indirect])
            self.assertEqual(doc.text, doc.original)
            for _, value in cases:
                doc.change('alias', *select(doc, value), False)
                tag = next(tag for tag, raw in doc.mapping.items() if raw == value)
                self.assertTrue(tag.startswith(f'⟦{label} '))
            self.assertEqual(len(cases), len(doc.mapping))
            self.assertEqual(restored(doc.text, doc.mapping, language)[0], doc.original)

    def test_explicit_money_shape_can_be_typed_without_lowering_sensitive_priority(self):
        text = 'The total comes to $1.2m.'
        doc = Document(text, 'en')
        start = text.index('$')
        self.assertEqual([(start, start + 5, 'amount')], list(indirect_clues(text)))
        self.assertEqual({(start, start + 5): 'sensitive'}, ReviewChecks(doc).pending)
        doc.change('alias', *select(doc, '$1.2m'), False)
        alias, = doc.mapping
        self.assertTrue(alias.startswith('⟦Amount '))

    def test_review_type_does_not_depend_on_language_or_share_a_line_with_amount(self):
        text = '비용은 58,400원이며 20％는 예비비입니다. The fee is €75 at 19 percent.'
        expected = [('58,400원', 'amount'), ('20％', 'ratio'), ('€75', 'amount'), ('19 percent', 'ratio')]
        for language, amount, ratio in (('ko', '금액', '비율'), ('en', 'Amount', 'Ratio')):
            with self.subTest(language=language):
                doc = Document(text, language)
                self.assertEqual(expected, [(text[i:j], kind) for i, j, kind in ReviewChecks(doc).indirect])
                for value, kind in expected:
                    doc.change('alias', *select(doc, value), False)
                    tag = next(tag for tag, raw in doc.mapping.items() if raw == value)
                    self.assertTrue(tag.startswith(f"⟦{amount if kind == 'amount' else ratio} "))

    def test_dates_ranges_identifiers_and_non_financial_units_are_not_candidates(self):
        text = ('Date: 2027-09-01\nTotal cost: 30 days\n예산: 90일\n'
                '계좌번호: 001-213-6400\nBudget: 400–850\n'
                'Limits are $550 - $900 and 42% - 50%.\nAmount: $55–$90\n'
                'Build 1_056, 42%%, 38%more, 1,82%, path: /1.2.3, 2027-09-03 원')
        self.assertEqual((), tuple(indirect_clues(text)))
        text = 'Service uptime: 99.9%\n정상 처리 비율: 82%\nSLA ratio: 22%'
        self.assertEqual(['99.9%', '82%', '22%'], [text[i:j] for i, j, _ in indirect_clues(text)])
        self.assertEqual((), tuple(indirect_clues(text, field_finance_only=True)))

    def test_company_finance_remains_scale_review_but_amount_alias(self):
        text = 'Annual revenue: $22 million\nThe current forecast is $22 million.'
        self.assertEqual(['scale', 'amount'], [kind for _, _, kind in indirect_clues(text)])
        for marker in ('revenue:', 'forecast'):
            doc = Document(text, 'en')
            doc.change('alias', *select(doc, '$22 million', after=marker), False)
            alias, = doc.mapping
            self.assertTrue(alias.startswith('⟦Amount '))

    def test_equal_substrings_of_other_numbers_do_not_reuse_the_alias(self):
        for tail in ('142%', '-42%', '42%-45%', '42%%', '1,42%', '42%more'):
            for typed_first in (True, False):
                with self.subTest(tail=tail, typed_first=typed_first):
                    doc = Document(f'Equity stake: 42%\nOther value: {tail}', 'en')
                    first, second = ('Equity stake:', 'Other value:') if typed_first else ('Other value:', 'Equity stake:')
                    doc.change('alias', *select(doc, '42%', after=first), False)
                    snapshot = doc.text, doc.edits, dict(doc.mapping), tuple(doc.history), doc.exceptions
                    with self.assertRaisesRegex(RecordError, 'copy-selection-unavailable'):
                        doc.change('alias', *select(doc, '42%', after=second), False)
                    self.assertEqual((doc.text, doc.edits, doc.mapping, tuple(doc.history), doc.exceptions), snapshot)

    def test_same_label_cannot_claim_different_spelling_and_names_stay_distinct(self):
        doc = Document('Contract value: $20,000\nAmount: USD 20,000\n'
                       'First: Alex Shore\nSecond: Alex Shore Jr.\n', 'en')
        for value in ('$20,000', 'USD 20,000', 'Alex Shore', 'Alex Shore Jr.'):
            doc.change('alias', *select(doc, value), False)
        self.assertEqual(set(doc.mapping.values()), {'$20,000', 'USD 20,000', 'Alex Shore', 'Alex Shore Jr.'})
        snapshot = doc.text, dict(doc.mapping)
        first, second, *others = doc.edits
        with self.assertRaisesRegex(RecordError, 'copy-selection-unavailable'):
            doc._render((first, replace(second, replacement=first.replacement), *others))
        self.assertEqual((doc.text, doc.mapping), snapshot)


@unittest.skipUnless(os.name == 'posix', 'Isolated project')
class SavedRepeatedFinancialAliases(unittest.TestCase):
    def test_approved_copy_and_reply_reload_with_one_active_mapping(self):
        case = chat_tests.LocalTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        source = '계약 금액: 350,000,000원\n총 350,000,000원을 지급한다.\n'.encode()
        case.path.write_bytes(source)
        doc = Document.extract(source, '.txt', 'ko')
        for _ in range(2):
            doc.change('alias', *select(doc, '350,000,000원'), False)
        approved = case.store.approve(case.path, source, doc)
        saved_files = {name: (approved.root / name).read_bytes()
                       for name in (APPROVED, 'names.json', 'grant.json')}
        reopened = case.store.load(approved.commitment)
        self.assertEqual(reopened, approved)
        alias, = reopened.mapping
        self.assertEqual(reopened.mapping, {alias: '350,000,000원'})
        self.assertEqual(reopened.text.count(alias), 2)
        self.assertEqual(restored(reopened.text, reopened.mapping, 'ko')[0].encode(), source)
        requested = f'{alias} 및 {alias}'
        reply = restored(requested, reopened.mapping, 'ko')[0]
        self.assertEqual(reply, '350,000,000원 및 350,000,000원')
        self.assertEqual({name: (approved.root / name).read_bytes() for name in saved_files}, saved_files)
