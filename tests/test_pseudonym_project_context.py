"""Context can point to a visible value. It cannot decide who it denotes."""
import unittest
from unittest.mock import patch

from colvia.pseudonym_chat import review
from colvia.pseudonym_chat_window import response
from colvia.pseudonym_copy_editor import _snippets, navigation
from colvia.pseudonym_document import Document, indices, units
from colvia.pseudonym_residuals import residuals
from colvia.pseudonym_review_checks import ReviewChecks


CASES = (
    ('주거래은행 및 계좌(정산): 단풍은행 북산금융센터 000-000-000000\n'
     '2. 늘봄그룹 포털 전환\n  ◦\t발주처:\n'
     '디자인 총괄(들꽃공방): 예시 (Mobile: 000-0000-0000)',
     ('단풍은행', '북산금융센터', '늘봄그룹', '들꽃공방')),
    ('Bank details: Sample Bank, Valley Branch\n'
     '3. River Group integration\n  - Buyer:\n'
     'Design lead (Meadow Studio): Example (Phone: 000-000-0000)',
     ('Sample Bank', 'Valley Branch', 'River Group', 'Meadow Studio')),
)


def context(text):
    return [text[i:j] for i, j, kind in residuals(text) if kind == 'context']


class ProjectContext(unittest.TestCase):
    def test_explicit_context_required_for_project_titles_and_contact_parentheses(self):
        for text, expected in (
            ('1. 갈대숲재단 기록물 이관\r\n • 발주처:', '갈대숲재단'),
            ('## 2) Lake View Holdings migration\nCustomer:', 'Lake View Holdings'),
            ('3. Ｃｅｄａｒ Ｇｒｏｕｐ rollout\n- Ｂｕｙｅｒ：', 'Ｃｅｄａｒ Ｇｒｏｕｐ'),
            ('담당자(바람나루):  (전화번호:      )', '바람나루'),
            ('Service manager (Harbor Labs):  (E-mail:      )', 'Harbor Labs'),
            ('Emergency contact (Stone):   Mobile:      ', 'Stone'),
        ):
            with self.subTest(text=text):
                self.assertEqual([expected], context(text))

    def test_distinguish_two_visible_clues_in_one_line_without_repeating_the_values(self):
        for lang, bank, branch in (('ko', '은행 이름', '지점 이름'), ('en', 'Bank name', 'Branch name')):
            for text, values in CASES:
                doc = Document(text, lang)
                _, groups = navigation(doc)
                self.assertTrue(groups[0][0].startswith(bank))
                self.assertTrue(groups[1][0].startswith(branch))
                for value in values:
                    self.assertNotIn(value, str(groups))
                for number, value in enumerate(values):
                    left, right, _ = groups[number][1][0]
                    self.assertEqual(value, doc.text[slice(*indices(doc.text, left, right))])
            doc = Document('Ref ABC-1234 DEF-5678', lang)
            _, groups = navigation(doc)
            self.assertGreaterEqual(len(groups), 2)
            self.assertNotEqual(groups[0][0], groups[1][0])

    def test_undo_restores_the_same_label_and_order_for_each_clue(self):
        for lang in ('ko', 'en'):
            for text, values in CASES:
                for index, value in enumerate(values):
                    with self.subTest(lang=lang, index=index, value=value):
                        doc = Document(text, lang)
                        before = ReviewChecks(doc)
                        _, groups = navigation(doc, before)
                        left, right, _ = groups[index][1][0]
                        doc.change('alias', left, right, False)
                        self.assertNotIn(value, doc.text)
                        doc.undo()
                        after = ReviewChecks(doc)
                        self.assertEqual(before.pending, after.pending)
                        self.assertEqual(groups, navigation(doc, after)[1])
                        doc.redo()
                        self.assertNotIn(value, doc.text)
                        self.assertEqual(len(values) - 1, len(ReviewChecks(doc).pending))

    def test_repeated_component_never_shortens_a_path_or_reappears_in_the_sidebar(self):
        for lang in ('ko', 'en'):
            for each in (True, False):
                doc = Document('team56\nfield/team56\nstage/team56 🏝️', lang)
                raw = doc.original
                before = ReviewChecks(doc)
                navigation_before = navigation(doc, before)
                ranges, _ = doc.batch_ranges(0, 6)
                self.assertEqual(3, len(ranges))
                doc.change('alias', 0, 6, each, excluded=(ranges[1],) if each else ())
                checks = ReviewChecks(doc)
                self.assertEqual(['field/', 'stage/'] if each else ['field/team56', 'stage/team56'],
                                 [raw[i:j] for i, j in sorted(checks.pending)])
                self.assertEqual(int(each), checks.counts['excepted'])
                self.assertIn('field/', doc.text)
                self.assertIn('stage/', doc.text)
                snippets = _snippets(doc, checks)
                self.assertEqual(units(doc.text), units(snippets))
                for secret in ('field/', 'stage/', 'team56'):
                    self.assertNotIn(secret, snippets)
                    self.assertNotIn(secret, str(navigation(doc, checks)[1]))
                doc.undo()
                self.assertEqual(before.pending, ReviewChecks(doc).pending)
                self.assertEqual(navigation_before, navigation(doc))
                doc.redo()
                self.assertEqual(snippets, _snippets(doc, ReviewChecks(doc)))

    def test_partial_technical_edits_leave_every_visible_piece_reviewable(self):
        for original, word, pieces in (
            ('arn:dev:srv:west:id', 'west', ('arn:dev:srv:', ':id')),
            ('02:AB:CD:EF:12:34', '12', ('02:AB:CD:EF:', ':34')),
            ('stage／team56', 'team56', ('stage／',)),
            ('stage＼team56', 'team56', ('stage＼',)),
            ('ａｒｎ：dev：srv：west：id', 'west', ('ａｒｎ：dev：srv：', '：id')),
            ('arN:aX:abce12:west:x', 'west', ('arN:aX:', 'abce12', ':x')),
        ):
            for lang in ('ko', 'en'):
                for action in ('alias', 'mask', 'keep', 'exclude'):
                    with self.subTest(original=original, action=action, lang=lang):
                        text = '🍁 ' + original + '\n15:30:01  3:2'
                        doc = Document(text, lang)
                        first = ReviewChecks(doc).pending
                        self.assertEqual({(2, 2+len(original)): 'identifier'}, first)
                        a = text.index(word)
                        stop = a + len(word)
                        doc.change(action, *doc._focus(a, stop), False)
                        checks = ReviewChecks(doc)
                        ranges = sorted(checks.pending)
                        self.assertEqual(pieces, tuple(text[i:j] for i, j in ranges))
                        self.assertTrue(all(j <= a or i >= stop for i, j in ranges))
                        marks, groups = navigation(doc, checks)
                        spans = [(i,j) for i,j,k in marks if k == 'pending']
                        self.assertEqual(pieces, tuple(doc.text[slice(*indices(doc.text, i, j))]
                                                       for i, j in sorted(spans)))
                        self.assertNotIn(original, str(groups))
                        self.assertNotIn(pieces[0], _snippets(doc, checks))
                        doc.undo()
                        self.assertEqual(first, ReviewChecks(doc).pending)
                        doc.redo()
                        self.assertEqual(checks.pending, ReviewChecks(doc).pending)

    def test_undo_restores_original_checks_but_keeps_excerpts_private(self):
        for lang in ('ko', 'en'):
            for action in ('alias', 'mask'):
                doc = Document('Leaf\n'*13 + 'field/team56', lang)
                before = ReviewChecks(doc)
                doc.change(action, 0, 4, False)
                active = ReviewChecks(doc)
                self.assertEqual(12, active.counts['repeat'])
                doc.undo()
                checks = ReviewChecks(doc)
                self.assertEqual(before.pending, checks.pending)
                self.assertEqual(before.summary(), checks.summary())
                self.assertEqual(before.sharing_summary(), checks.sharing_summary())
                self.assertEqual(before.caution(), checks.caution())
                self.assertEqual(navigation(doc, before)[0], navigation(doc, checks)[0])
                self.assertNotIn('Leaf', _snippets(doc, checks))
                doc.redo()
                self.assertEqual(active.pending, ReviewChecks(doc).pending)

    def test_three_undos_restore_the_preview_without_stale_highlights(self):
        for language in ('ko', 'en'):
            doc = Document('Garden path\nMaple tree\nGarden path\nRain garden\nfield/team56', language)
            before = ReviewChecks(doc)
            for term in ('Garden path', 'Maple tree', 'Rain garden'):
                start = units(doc.text[:doc.text.index(term)])
                doc.change('mask', start, start + units(term), False)
            for _ in range(3):
                self.assertIsNotNone(doc.undo())
            self.assertEqual(doc.original, doc.text)
            self.assertEqual(before.pending, ReviewChecks(doc).pending)
            self.assertEqual(before.summary(), ReviewChecks(doc).summary())
            self.assertIsNone(doc.undo())

    def test_partial_undo_retains_only_active_repetitions_and_initial_clues(self):
        for lang in ('ko', 'en'):
            doc = Document('Leaf\nLeaf\nCloud\nCloud\nfield/team56', lang)
            before = ReviewChecks(doc).pending
            doc.change('mask', 0, 4, False)
            first = ReviewChecks(doc).pending
            start = units(doc.text[:doc.text.index('Cloud')])
            doc.change('alias', start, start + 5, False)
            doc.undo()
            self.assertEqual(first, ReviewChecks(doc).pending)
            doc.undo()
            self.assertEqual(before, ReviewChecks(doc).pending)

    def test_too_many_clues_hide_excerpts(self):
        for lang in ('ko', 'en'):
            with patch('colvia.pseudonym_review_checks.MAX_MARKS', 1):
                doc = Document('1. team56\nfield/team56 🪴', lang)
                checks = ReviewChecks(doc)
                self.assertTrue(checks.more)
                snippets = _snippets(doc, checks)
                self.assertNotIn('field', snippets)
                self.assertEqual(units(doc.text), units(snippets))
                self.assertEqual(1, snippets.count('\n'))

    def test_avoid_generic_headings_roles_and_adjacent_rows(self):
        for text in (
            '2. 사용자그룹 재구성\n발주처:', '1. Working Group review\nClient:',
            '3. Meadow Group project\n\nBuyer:', '1. River Group| Costs\nClient:',
            'Operations Lead (Project Manager):    Phone:', '담당(기술지원):    연락처:',
            '디자인 총괄(가상공방):    |연락처:', '담당자(가상공방):    \n이메일:',
            '담당자(부서):', 'Lead (North     Field):  Tel:', '3. Meadow Group project',
            'Bank:                  |  Missing Branch', 'Branch: release', '작업그룹 (이관): 적용',
            '은행: 거래은행', 'Bank: a route from the bank to the branch',
        ):
            with self.subTest(text=text):
                self.assertEqual([], context(text))

    def test_bank_and_office_are_independent_with_no_join_across_missing_words(self):
        for text, expected in (
            ('은행: 산들은행 하늘지점', ['산들은행', '하늘지점']),
            ('은행명: 산들은행 지점명: 북녘영업부', ['산들은행', '북녘영업부']),
            ('Bank: Maple Lake Bank, Old Hill Branch', ['Maple Lake Bank', 'Old Hill Branch']),
            ('Bank account:        Bank, East Branch', ['East Branch']),
            ('Bank: Maple Bank   Old Hill Branch', ['Maple Bank']),
            ('은행명: 산들은행 | 하늘지점', ['산들은행']),
            ('은행: 산들은행\n하늘지점', ['산들은행']),
        ):
            with self.subTest(text=text):
                self.assertEqual(expected, context(text))
        doc = Document('Bank account: Cedar Lake Bank Hill Branch 000-000-000000', 'en')
        self.assertNotIn('Cedar', doc.text)
        self.assertEqual(['Lake Bank', 'Hill Branch'],
                         [doc.original[i:j] for i, j in ReviewChecks(doc).pending])

    def test_existing_visible_review_visits_each_exact_range_without_echo_or_mutation(self):
        for lang in ('ko', 'en'):
            for text, expected in CASES:
                with self.subTest(lang=lang, text=text):
                    doc = Document('🌱\n' + text, lang)
                    before = doc.text, doc.edits, dict(doc.mapping)
                    visited = []
                    steps = iter(['nextOpen'] * len(expected) + ['cancel'])

                    def send(page):
                        for value in expected:
                            self.assertIn(value, page['text'])
                            self.assertNotIn(value, str(page['groups']))
                        start, end = page['focus']
                        if start < end:
                            visited.append(page['text'][slice(*indices(page['text'], start, end))])
                        action = next(steps)
                        return response(page, dict(action=action, start=start, end=end, all=False, text=''))

                    with patch('colvia.ui_language.ui_language', return_value=lang):
                        self.assertFalse(review(doc, send))
                    self.assertEqual(expected, tuple(visited))
                    self.assertEqual(before, (doc.text, doc.edits, doc.mapping))
                    self.assertFalse(doc.dirty)

    def test_explicit_exception_is_retained_and_undo_restores_the_clue(self):
        for text, expected in CASES:
            doc = Document(text, 'en')
            checks = ReviewChecks(doc)
            pending = dict(checks.pending)
            ordered = [doc.original[i:j] for i, j in pending]
            self.assertEqual(list(expected), ordered)
            first, second = tuple(pending)[:2]
            doc.change('keep', *first, False)
            updated = ReviewChecks(doc)
            self.assertNotIn(first, updated.pending)
            self.assertIn(second, updated.pending)
            for value in expected:
                self.assertNotIn(value, str(navigation(doc, updated)[1]))
            doc.undo()
            self.assertEqual(pending, ReviewChecks(doc).pending)

    def test_a_shared_prefix_never_creates_a_link_or_a_replacement(self):
        doc = Document('2. Orchard Group data migration\nClient: Orchard Gardens\n'
                       'Lead (Orchard Studio): Test   Phone: 000-000-0000', 'en')
        before = dict(doc.mapping)
        checks = ReviewChecks(doc)
        self.assertEqual(['Orchard Group', 'Orchard Studio'],
                         [doc.original[i:j] for i, j in checks.pending])
        self.assertEqual(before, doc.mapping)
        for value in ('Orchard Group', 'Orchard Studio'):
            self.assertNotIn(value, doc.mapping.values())
            self.assertIn(value, doc.text)

    def test_hiding_bank_or_branch_does_not_clear_the_other(self):
        for text, expected in CASES:
            for action, first in (('alias', 0), ('mask', 1)):
                doc = Document(text, 'en')
                before = doc.text
                marks, _ = navigation(doc, ReviewChecks(doc))
                selected = [(i, j) for i, j, kind in marks if kind == 'pending'][first]
                doc.change(action, *selected, False)
                remaining = [doc.original[i:j] for i, j in ReviewChecks(doc).pending]
                self.assertEqual([v for v in expected if v != expected[first]], remaining)
                self.assertNotIn(expected[first], doc.text)
                doc.undo()
                self.assertEqual(before, doc.text)
                self.assertEqual(len(expected), len(ReviewChecks(doc).pending))
                doc.redo()
                self.assertNotIn(expected[first], doc.text)
