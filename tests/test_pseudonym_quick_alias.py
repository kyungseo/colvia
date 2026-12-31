"""One local approval can name only untouched occurrences in the same document."""

import unittest
from unicodedata import normalize
from unittest.mock import patch

from colvia import pseudonym_document as review
from colvia.codec import RecordError
from colvia.pseudonym_document import Document, INVALID, units
from colvia.pseudonym_result_names import restore_names
from colvia.pseudonym_review_checks import ReviewChecks


def select(doc, value):
    start = doc.text.index(value)
    return units(doc.text[:start]), units(doc.text[:start+len(value)])


def restore(doc):
    return restore_names(doc.text, doc.mapping, input_size=len(doc.text.encode()),
                         max_bytes=review.COPY_LIMIT, correct_particles=False)[0]


def state(doc):
    return (doc.text, doc.edits, doc.exceptions, doc.kept, tuple(doc.focus), dict(doc.mapping),
            tuple(doc.history), tuple(doc.future), doc.dirty)


class QuickAliasTests(unittest.TestCase):
    def test_exact_untouched_names_round_trip_in_one_step(self):
        for lang in ('ko', 'en'):
            for value, phrase in (
                ('Blue Lake', 'Blue Lake / Blue Lake / Blue Lake'),
                ('윤가람', '윤가람은 윤가람과 윤가람에게'),
                ('Anne-Marie', 'Anne-Marie / Anne-Marie / Anne-Marie'),
                ('O’Neil', 'O’Neil and O’Neil and O’Neil'),
                (normalize('NFD', '여울'), normalize('NFD', '여울 여울을 여울의')),
            ):
                with self.subTest(lang=lang, value=value):
                    doc = Document('🌱 ' + phrase, lang)
                    start = doc.original.rindex(value)
                    doc.focus = [units(doc.original[:start]), units(doc.original[:start+len(value)])]
                    before = state(doc)
                    ranges = doc.quick_alias_ranges(*doc.focus)
                    self.assertEqual(3, len(ranges))
                    self.assertEqual((start, start+len(value)), ranges[-1])
                    self.assertEqual(before, state(doc))
                    self.assertEqual(0, doc.outside_batch(*ranges[-1], ranges))
                    doc.apply_quick_alias(*doc.focus, ranges)
                    after = doc.text, doc.edits, doc.focus[:]
                    self.assertEqual(ranges[-1], doc.selection(*doc.focus))
                    self.assertEqual(0, doc.remaining(*ranges[-1]))
                    self.assertEqual(1, len(doc.mapping))
                    self.assertEqual([value], list(doc.mapping.values()))
                    self.assertEqual(3, ReviewChecks(doc).counts['alias'])
                    self.assertEqual(doc.original.encode(), restore(doc))
                    doc.undo()
                    self.assertEqual(doc.original, doc.text)
                    self.assertEqual(before[4], tuple(doc.focus))
                    self.assertFalse(doc.dirty)
                    self.assertFalse(doc.history)
                    doc.redo()
                    self.assertEqual(after, (doc.text, doc.edits, doc.focus))

    def test_no_exception_or_keep_is_superseded_even_when_selected(self):
        for action in ('exclude', 'keep'):
            doc = Document('Leaf Leaf Leaf', 'en')
            doc.change(action, 0, 4, False)
            previous = doc.exceptions, doc.kept
            self.assertEqual((), doc.quick_alias_ranges(0, 4))
            ranges = doc.quick_alias_ranges(5, 9)
            self.assertEqual(((5, 9), (10, 14)), ranges)
            self.assertEqual(1, doc.outside_batch(5, 9, ranges))
            doc.apply_quick_alias(5, 9, ranges)
            self.assertEqual(previous, (doc.exceptions, doc.kept))
            self.assertTrue(doc.text.startswith('Leaf '))
            self.assertEqual(1, doc.remaining(5, 9))
            doc.undo()
            self.assertEqual(previous, (doc.exceptions, doc.kept))
        doc = Document('Leaf Leaf Leaf', 'en')
        doc.change('keep', 0, 4, True)
        self.assertFalse(doc.exceptions)
        self.assertEqual(3, len(doc.kept))
        self.assertEqual((), doc.quick_alias_ranges(5, 9))

    def test_exclude_overlaps_and_compounds_without_expanding_the_selection(self):
        doc = Document('Leaflet Leaf Leaf Leaf-1000 New-Leaf', 'en')
        self.assertEqual((), doc.quick_alias_ranges(0, 4))
        self.assertEqual((), doc.quick_alias_ranges(18, 22))
        self.assertEqual((), doc.quick_alias_ranges(32, 36))
        ranges = doc.quick_alias_ranges(8, 12)
        self.assertEqual(((8, 12), (13, 17)), ranges)
        self.assertEqual(3, doc.outside_batch(8, 12, ranges))
        doc.apply_quick_alias(8, 12, ranges)
        self.assertEqual(3, doc.remaining(8, 12))
        self.assertEqual(doc.original.encode(), restore(doc))
        doc = Document('a a a a a / a a / a a', 'en')
        self.assertEqual((), doc.quick_alias_ranges(2, 5))
        self.assertEqual(((12, 15), (18, 21)), doc.quick_alias_ranges(12, 15))
        doc = Document('Leaflet Leaflet Leaflet', 'en')
        doc.change('keep', 0, 4, False)
        self.assertEqual((), doc.quick_alias_ranges(0, 7))
        self.assertEqual(((8, 15), (16, 23)), doc.quick_alias_ranges(8, 15))

    def test_manual_masks_do_not_become_new_links(self):
        doc = Document('Leaf Leaf Leaf', 'en')
        doc.change('mask', 0, 4, True, excluded=((10, 14),))
        self.assertEqual((), doc.quick_alias_ranges(*select(doc, 'Leaf')))
        self.assertEqual((), doc.quick_alias_ranges(*select(doc, doc.mask)))
        self.assertFalse(doc.mapping)
        doc.undo()
        doc.change('mask', 0, 4, False)
        choice = select(doc, 'Leaf')
        ranges = doc.quick_alias_ranges(*choice)
        self.assertEqual(((5, 9), (10, 14)), ranges)
        doc.apply_quick_alias(*choice, ranges)
        self.assertEqual((doc.mask + ' Leaf Leaf').encode(), restore(doc))
        self.assertEqual('mask', doc.edits[0].kind)
        doc.undo()
        doc.undo()
    def test_after_one_alias_only_unmodified_occurrences_reuse_the_active_label(self):
        original = '🔎 Leaf / Leaflet / Leaf / Leaf / Leaf / Leaf / New-Leaf / Leaf / leaf'
        for select_marker in (True, False):
            with self.subTest(select_marker=select_marker):
                doc = Document(original, 'en')
                positions = [(m, m + len('Leaf')) for m in (2, 19, 26, 33, 40, 58)]
                self.assertEqual(['Leaf'] * len(positions), [original[a:b] for a, b in positions])
                anchor, excluded, kept, masked, first, last = positions
                doc.change('exclude', *doc._focus(*excluded), False)
                doc.change('keep', *doc._focus(*kept), False)
                doc.change('mask', *doc._focus(*masked), False)
                doc.change('alias', *doc._focus(*anchor), False)
                label, = doc.mapping
                choice = doc._focus(*(anchor if select_marker else first))
                before = state(doc)
                ranges = doc.quick_alias_ranges(*choice)
                self.assertEqual((first, last), ranges)
                self.assertEqual(before, state(doc))
                doc.apply_quick_alias(*choice, ranges)
                self.assertEqual(doc.mapping, {label: 'Leaf'})
                self.assertEqual(doc.text.count(label), 3)
                self.assertEqual(doc.text.count(doc.mask), 1)
                self.assertIn('Leaflet', doc.text)
                self.assertIn('New-Leaf', doc.text)
                self.assertEqual((doc.exceptions, doc.kept), (before[2], before[3]))
                self.assertEqual((), doc.quick_alias_ranges(*doc._focus(*anchor)))
                self.assertEqual(('alias', 2), doc.undo())
                self.assertEqual(before[:4], state(doc)[:4])
                self.assertEqual(('alias', 2), doc.redo())

    def test_single_remaining_and_partial_edit_control(self):
        doc = Document('Leaf Leaf', 'en')
        doc.change('alias', 0, 4, False)
        left = tuple(doc.focus)
        ranges = doc.quick_alias_ranges(*left)
        self.assertEqual(((5, 9),), ranges)
        doc.apply_quick_alias(*left, ranges)
        label, = doc.mapping
        self.assertEqual(f'{label} {label}', doc.text)
        self.assertEqual(('alias', 1), doc.undo())
        self.assertEqual(((5, 9),), doc.quick_alias_ranges(*doc._focus(0, 4)))
        doc = Document('Leaflet Leaf Leaf', 'en')
        doc.change('alias', 0, 4, False)
        self.assertEqual((), doc.quick_alias_ranges(*doc.focus))
        self.assertEqual((), doc.quick_alias_ranges(*select(doc, 'Leaf')))

    def test_explicit_role_homonym_stays_out_of_remaining_aliases(self):
        doc = Document('Leaf / Leaf\nInternal role: Leaf', 'en')
        doc.change('alias', 0, 4, False)
        offer = doc.quick_alias_ranges(*doc.focus)
        self.assertEqual(((7, 11),), offer)
        doc.apply_quick_alias(*doc.focus, offer)
        self.assertTrue(doc.text.endswith('Internal role: Leaf'))

    def test_disclosure_policy_and_private_substrings_are_not_shortcuts(self):
        doc = Document('Contact: Leaf@example.invalid\nLeaf Leaf', 'en', allow_disclosure=True)
        doc.change('disclose', *select(doc, doc.mask), False)
        self.assertEqual((), doc.quick_alias_ranges(9, 13))
        ranges = doc.quick_alias_ranges(30, 34)
        self.assertEqual(((30, 34), (35, 39)), ranges)
        doc.apply_quick_alias(30, 34, ranges)
        self.assertEqual('disclosed', doc.edits[0].kind)
        self.assertEqual(('Leaf@example.invalid',), doc.masked_values())
        self.assertEqual(1, doc.remaining(30, 34))
        doc = Document('OTP: Leaf\nLeaflet Leaflet', 'en')
        self.assertEqual((), doc.quick_alias_ranges(*select(doc, 'Leaflet')))
        with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
            doc.change('alias', *select(doc, 'Leaflet'), True)
        doc = Document('비밀번호 | 사용자지정\n비밀번호 | 사용자지정', 'ko', allow_disclosure=True)
        self.assertEqual((), doc.quick_alias_ranges(*select(doc, doc.mask)))
        doc.change('keep', *select(doc, doc.mask), False)
        self.assertEqual((), doc.quick_alias_ranges(*select(doc, '사용자지정')))

    def test_a_plan_cannot_be_forged_replayed_or_transferred(self):
        doc = Document('Leaf Leaf Leaf', 'en')
        reference = Document(doc.original, 'en').quick_alias_ranges(0, 4)
        for untrusted in ((), None, reference, reference[:2], list(reference), tuple(reversed(reference)),
                          ((False, 4), (5, 9), (10, 14))):
            doc.quick_alias_ranges(0, 4)
            self.reject(doc, 0, 4, untrusted)
        ranges = doc.quick_alias_ranges(0, 4)
        self.reject(doc, 5, 9, ranges)
        ranges = doc.quick_alias_ranges(0, 4)
        doc.change('exclude', 10, 14, False)
        self.reject(doc, 0, 4, ranges)
        pair = doc.quick_alias_ranges(0, 4)
        doc.undo()
        self.reject(doc, 0, 4, pair)
        ranges = doc.quick_alias_ranges(0, 4)
        doc.renew_code()
        self.reject(doc, 0, 4, ranges)
        ranges = doc.quick_alias_ranges(0, 4)
        doc.apply_quick_alias(0, 4, ranges)
        self.reject(doc, 0, 4, ranges)
        doc.undo()
        self.reject(doc, 0, 4, ranges)

    def reject(self, doc, start, end, ranges):
        before = state(doc)
        with self.assertRaisesRegex(RecordError, INVALID):
            doc.apply_quick_alias(start, end, ranges)
        self.assertEqual(before, state(doc))

    def test_invalid_selections_and_size_limits_do_not_break_review(self):
        doc = Document('🌱 Leaf Leaf\n2027 2027', 'en')
        for choice in ((0, 1), (1, 2), (0, 0), (-1, 3), (False, 3), (3, 100),
                       (7, 8), (3, 13), (13, 17), (None, 1)):
            self.assertEqual((), doc.quick_alias_ranges(*choice))
        ranges = doc.quick_alias_ranges(3, 7)
        with patch.object(review, 'MAX_MARKS', 1):
            self.reject(doc, 3, 7, ranges)
            self.assertEqual((), doc.quick_alias_ranges(3, 7))
        with patch.object(review, 'NAMES_COUNT', 0):
            self.assertEqual((), doc.quick_alias_ranges(3, 7))
        with patch.object(review, 'COPY_LIMIT', len(doc.text.encode())):
            self.assertEqual((), doc.quick_alias_ranges(3, 7))
        self.assertEqual(doc.text, doc.original)

    def test_large_preview_reuses_only_the_offer_and_checks_again_before_apply(self):
        text = '🌱 ' + 'Leaf ' * 2048
        with patch.object(review, 'detect', wraps=review.detect) as detect, \
                patch.object(review, '_whole_matches', wraps=review._whole_matches) as scan:
            doc = Document(text, 'en')
            ranges = doc.quick_alias_ranges(3, 7)
            self.assertEqual(2048, len(ranges))
            self.assertIs(ranges, doc.quick_alias_ranges(3, 7))
            self.assertEqual(1, scan.call_count)
            doc.apply_quick_alias(3, 7, ranges)
            self.assertEqual(2, scan.call_count)
            self.assertEqual(1, detect.call_count)
        self.assertEqual(text.encode(), restore(doc))
