"""Visible originals and bulk edit targets are different sets."""

import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.pseudonym_copy_editor import find
from colvia.pseudonym_document import Document, MAX_MARKS, TOO_LARGE
from colvia.pseudonym_limits import COPY_LIMIT


class VisibleOriginals(unittest.TestCase):
    def test_zero_exact_matches_does_not_hide_different_case_in_longer_names(self):
        from colvia.pseudonym_copy_editor import _replacement_notice
        for language in ('ko', 'en'):
            doc = Document('LEAF / LeafHouse / leafy / LEAF', language)
            changed = doc.change('alias', 0, 4, True)
            count, notice = _replacement_notice(doc, 'alias', (0, 4), changed)
            self.assertEqual(count, 0)
            self.assertIn('2곳이 남습니다' if language == 'ko' else '2 matches remain', notice)
            self.assertIn('LeafHouse / leafy', doc.text)
            self.assertNotIn('LeafHouse', notice)

    def test_find_includes_substrings_but_edits_still_require_boundaries(self):
        text = '📅 ' + ' | '.join(['2027'] * 8) + ' · 2027년 Y2027 20270'
        for lang in ('ko', 'en'):
            doc = Document.extract(text.encode(), '.txt', lang)
            for index in (1, 2, 3):
                self.assertEqual((index, 11), find(doc, '2027', *doc.focus, False))
            selected = doc.selection(*doc.focus)
            self.assertEqual((16, 20), selected)
            ranges, skipped = doc.batch_ranges(*doc.focus)
            self.assertEqual((8, 0), (len(ranges), skipped))
            self.assertEqual(selected, ranges[2])
            self.assertEqual(11, doc.remaining(*selected))
            self.assertEqual(3, doc.outside_batch(*selected, ranges))
            proposed = (pair for i, pair in enumerate(ranges) if i != 1)
            self.assertEqual(4, doc.outside_batch(*selected, proposed))
            self.assertEqual([17, 21], doc.focus)
            self.assertFalse(doc.dirty)
            doc.change('mask', *doc.focus, True, excluded=(ranges[1],))
            self.assertEqual(7, len(doc.edits))
            self.assertEqual({ranges[1]}, doc.exceptions)
            self.assertTrue(doc.text.endswith('2027년 Y2027 20270'))
            self.assertEqual(4, doc.remaining(*selected))
            self.assertEqual(4, find(doc, '2027', *doc.focus, False)[1])
            self.assertEqual(11, find(doc, '2027', *doc.focus, True)[1])
            doc.undo()
            self.assertEqual(11, doc.remaining(*selected))
            doc.redo()
            self.assertEqual(4, doc.remaining(*selected))

    def test_generated_alias_codes_and_mask_labels_are_not_visible_originals(self):
        with patch('colvia.pseudonym_document.token_hex', return_value='2027a0b0c0d0'):
            doc = Document('2027 2027', 'en')
        doc.change('alias', 0, 4, True)
        self.assertEqual(2, doc.text.count('2027'))
        self.assertEqual(0, doc.remaining(0, 4))
        doc.change('keep', *doc.focus, False)
        self.assertEqual(1, doc.remaining(0, 4))
        self.assertEqual(1, doc.outside_batch(0, 4, ((5, 9),)))
        for lang, word in (('ko', '가림'), ('en', 'Masked')):
            doc = Document(word + ' ' + word, lang)
            doc.change('mask', 0, len(word), False)
            self.assertEqual(2, doc.text.count(word))
            self.assertEqual(1, doc.remaining(0, len(word)))

    def test_disclosed_value_is_contiguous_with_its_plain_context(self):
        text = 'Contact: sample@example.invalid'
        doc = Document(text, 'en', allow_disclosure=True)
        (start, end, edit), = doc.spans
        source = edit.start, edit.end
        self.assertEqual(0, doc.remaining(*source))
        doc.change('disclose', start, end, False)
        self.assertEqual(1, doc.remaining(*source))
        self.assertEqual(1, doc.remaining(0, edit.start + 1))
        self.assertEqual(0, doc.outside_batch(*source, (source,)))
        self.assertEqual((text[edit.start:],), doc.masked_values())
        doc.undo()
        self.assertEqual(0, doc.remaining(*source))

    def test_find_restarts_after_each_marker_and_never_joins_across_it(self):
        doc = Document('aaaaa', 'en')
        self.assertEqual(2, doc.remaining(0, 2))
        doc.change('mask', 0, 1, False)
        self.assertEqual(2, doc.remaining(0, 2))
        self.assertEqual(2, find(doc, 'aa', 0, 0, False)[1])
        self.assertEqual(0, doc.outside_batch(0, 2, ((2, 4),)))
        doc = Document('a a a a a', 'en')
        ranges, skipped = doc.batch_ranges(2, 5)
        self.assertEqual((((2, 5), (6, 9)), 2), (ranges, skipped))
        self.assertEqual(0, doc.outside_batch(2, 5, ranges))
        doc.change('mask', 2, 5, True)
        self.assertEqual(0, doc.remaining(2, 5))

    def test_literal_count_can_exceed_edit_limit_without_lifting_it(self):
        count = (COPY_LIMIT - 32) // 2
        with patch('colvia.pseudonym_document.detect', return_value=()):
            doc = Document('📌' + 'x ' * count, 'en')
        self.assertEqual((1, 2), doc.selection(2, 3))
        self.assertEqual(count, doc.remaining(1, 2))
        ranges = ((1 + i * 2, 2 + i * 2) for i in range(MAX_MARKS))
        self.assertEqual(count - MAX_MARKS, doc.outside_batch(1, 2, ranges))
        with self.assertRaisesRegex(RecordError, TOO_LARGE):
            doc.batch_ranges(2, 3)
        doc.change('mask', 2, 3, False)
        self.assertEqual(count - 1, doc.remaining(1, 2))
