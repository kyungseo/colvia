"""A scaled amount and the same expression elsewhere can have distinct aliases."""

import os
import unittest

from colvia.pseudonym_chat import prepare_question, restored
from colvia.pseudonym_copy_editor import _numeric_group
from colvia.pseudonym_document import Document
from colvia.pseudonym_review_checks import ReviewChecks

import test_pseudonym_chat as chat_tests
from test_r13_typed_alias import select


CASES = (
    ('ko', '계약 금액: 15억', '매출액: 15억', '예산: 28억', '15억', '28억', '금액', '이름'),
    ('en', 'Contract value: 500 million', 'The plan covers 500 million records.',
     'Budget: 600 million', '500 million', '600 million', 'Amount', 'Name'),
)


class ScaledAmountAliases(unittest.TestCase):
    def test_single_edits_keep_context_in_both_orders(self):
        for lang, field, other, _, value, _, amount, name in CASES:
            for first in (field, other):
                with self.subTest(lang=lang, first=first):
                    second = other if first == field else field
                    original = f'{first}\n{second}\n'
                    doc = Document(original, lang)
                    amount_alias = f'⟦{amount} A·{doc.code}⟧'
                    name_alias = f'⟦{name} A·{doc.code}⟧'
                    first_alias = amount_alias if first == field else name_alias
                    second_alias = name_alias if first == field else amount_alias
                    doc.change('alias', *select(doc, value), False)
                    once = f'{first.replace(value, first_alias)}\n{second}\n'
                    self.assertEqual((doc.text, doc.mapping), (once, {first_alias: value}))
                    doc.change('alias', *select(doc, value), False)
                    twice = f'{first.replace(value, first_alias)}\n{second.replace(value, second_alias)}\n'
                    self.assertEqual((doc.text, doc.mapping), (twice, {amount_alias: value, name_alias: value}))
                    self.assertEqual(restored(doc.text, doc.mapping, lang)[0], original)
                    self.assertEqual(prepare_question(f'{value}?', doc.mapping, lang), f'{doc.mask}?')
                    self.assertEqual(doc.undo(), ('alias', 1))
                    self.assertEqual((doc.text, doc.mapping), (once, {first_alias: value}))
                    self.assertEqual(doc.redo(), ('alias', 1))
                    self.assertEqual((doc.text, doc.mapping), (twice, {amount_alias: value, name_alias: value}))

    def test_amount_batch_and_single_edit_keep_separate_history(self):
        for lang, field, other, extra, value, extra_value, amount, name in CASES:
            for single_first in (False, True):
                with self.subTest(lang=lang, single_first=single_first):
                    original = f'{field}\n{other}\n{extra}\nAmount: $350\n'
                    doc = Document(original, lang)
                    field_start = original.index(value)
                    field_pair = field_start, field_start + len(value)
                    other_start = original.index(value, len(field))
                    other_pair = other_start, other_start + len(value)
                    if single_first:
                        doc.change('alias', *doc._focus(*other_pair), False)
                    before_batch = doc.text, dict(doc.mapping)
                    checks = ReviewChecks(doc)
                    if single_first:
                        self.assertEqual(checks.pending[field_pair], 'repeat')
                    seed_start = original.index(extra_value)
                    seed = seed_start, seed_start + len(extra_value)
                    label, ranges, skipped = _numeric_group(doc, checks, seed)
                    self.assertEqual((label, skipped), (amount, 0))
                    expected = (extra_value, '$350') if single_first else (value, extra_value, '$350')
                    self.assertEqual(tuple(original[a:b] for a, b in ranges), expected)
                    self.assertEqual(doc.change_group('alias', ranges), ranges)
                    after_batch = doc.text, dict(doc.mapping)
                    next_pair = field_pair if single_first else other_pair
                    doc.change('alias', *doc._focus(*next_pair), False)
                    after_single = doc.text, dict(doc.mapping)
                    self.assertEqual({alias.rsplit(' ', 1)[0] for alias, raw in doc.mapping.items() if raw == value},
                                     {f'⟦{amount}', f'⟦{name}'})
                    self.assertEqual(restored(doc.text, doc.mapping, lang)[0], original)
                    self.assertEqual(prepare_question(f'{value}?', doc.mapping, lang), f'{doc.mask}?')
                    self.assertEqual(doc.undo(), ('alias', 1))
                    self.assertEqual((doc.text, doc.mapping), after_batch)
                    self.assertEqual(doc.undo(), ('alias', len(ranges)))
                    self.assertEqual((doc.text, doc.mapping), before_batch)
                    self.assertEqual(doc.redo(), ('alias', len(ranges)))
                    self.assertEqual(doc.redo(), ('alias', 1))
                    self.assertEqual((doc.text, doc.mapping), after_single)


@unittest.skipUnless(os.name == 'posix', 'Isolated project')
class SavedScaledAmountAliases(unittest.TestCase):
    def test_approved_copy_preserves_both_aliases(self):
        for lang, field, other, _, value, _, _, _ in CASES:
            with self.subTest(lang=lang):
                case = chat_tests.LocalTests()
                try:
                    case.setUp()
                    source = f'{field}\n{other}\n'.encode()
                    case.path.write_bytes(source)
                    doc = Document.extract(source, '.txt', lang)
                    for _ in range(2):
                        doc.change('alias', *select(doc, value), False)
                    approved = case.store.approve(case.path, source, doc)
                    reopened = case.store.load(approved.commitment)
                    self.assertEqual(reopened.mapping, doc.mapping)
                    self.assertEqual(len(reopened.mapping), 2)
                    self.assertEqual(restored(reopened.text, reopened.mapping, lang)[0].encode(), source)
                    self.assertEqual(prepare_question(f'{value}?', reopened.mapping, lang), f'{doc.mask}?')
                finally:
                    case.doCleanups()
