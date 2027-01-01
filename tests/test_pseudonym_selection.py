"""Edit the local projection by original occurrence, with no native input."""

import unittest
from unittest.mock import patch
from unicodedata import normalize

from colvia import pseudonym_document as review
from colvia.codec import RecordError
from colvia.pseudonym_document import Document, INVALID, TOO_LARGE, indices, units
from colvia.pseudonym_result_names import restore_names


def native(text, start, end):
    return units(text[:start]), units(text[:end])


def first(doc, value):
    start = doc.text.index(value)
    return native(doc.text, start, start + len(value))


def selected(doc):
    return doc.text[slice(*indices(doc.text, *doc.focus))]


def restore(doc):
    raw, _, notes = restore_names(doc.text, doc.mapping, input_size=len(doc.text.encode()),
                                  max_bytes=review.COPY_LIMIT, correct_particles=False,
                                  allow_unknown=True)
    if notes:
        raise AssertionError('Unexpected missing token')
    return raw.decode()


class LocalSelections(unittest.TestCase):
    def test_exact_repetitions_and_particle_boundaries(self):
        text = '새봄 새봄은 새봄과의 새봄으로 새봄날 한새봄 새봄님\nHR Chrome HR도 hr HR_1 HRM'
        doc = Document(text, 'ko')
        doc.change('alias', *first(doc, '새봄'), True)
        spring = selected(doc)
        doc.change('alias', *first(doc, 'HR'), True)
        short = selected(doc)
        self.assertEqual(f'{spring} {spring}은 {spring}과의 {spring}으로 새봄날 한새봄 {spring}님\n'
                         f'{short} Chrome {short}도 hr {short}_1 HRM', doc.text)
        self.assertEqual({spring: '새봄', short: 'HR'}, doc.mapping)
        self.assertEqual(text, restore(doc))

    def test_distinct_spellings_remain_individually_reversible(self):
        nfd = normalize('NFD', '어울림')
        line = normalize('NFD', '어울림은 어울림에 어울림터')
        text = line + ' 어울림 어울림과'
        doc = Document(text, 'ko')
        doc.change('alias', *first(doc, nfd), True)
        a = selected(doc)
        self.assertEqual(2, doc.text.count(a))
        self.assertTrue(doc.text.endswith('어울림 어울림과'))
        doc.change('alias', *first(doc, '어울림'), True)
        b = selected(doc)
        self.assertNotEqual(a, b)
        self.assertEqual({a: nfd, b: '어울림'}, doc.mapping)
        self.assertEqual(text, restore(doc))

    def test_surrogate_error_is_a_recoverable_selection_error(self):
        doc = Document('🌊바다', 'ko')
        before = (doc.text, doc.mapping, doc.focus, doc.edits)
        for a,b in ((0,1), (1,2), (1,1), (-1,1), (3,2), (False,2), (2,8)):
            with self.subTest(a=a,b=b), self.assertRaisesRegex(RecordError, INVALID):
                doc.change('mask', a, b, False)
        self.assertEqual(before, (doc.text, doc.mapping, doc.focus, doc.edits))
        self.assertFalse(doc.history)
        self.assertEqual((0,1), indices(doc.text, 0, 2))
        doc.change('alias', 0, 2, False)
        self.assertEqual('🌊바다', restore(doc))

    def test_selected_occurrence_wins_an_overlap(self):
        doc = Document('a a a a a', 'en')
        self.assertEqual((((2,5), (6,9)), 2), doc.batch_ranges(2,5))
        doc.change('alias', 2, 5, True)
        label = selected(doc)
        self.assertEqual(f'a {label} {label}', doc.text)
        self.assertEqual((2,5), doc.selection(*doc.focus))
        doc.undo()
        self.assertEqual('a a a a a', doc.text)
        self.assertEqual([2,5], doc.focus)

    def test_marker_click_and_plain_selection_use_original_offsets(self):
        text = '💧 앞쪽과 앞쪽 🌈 뒤쪽은 뒤쪽 뒤쪽입니다.\n문의: box@example.invalid'
        doc = Document(text, 'ko')
        doc.change('alias', *first(doc, '앞쪽'), True)
        last = text.rindex('뒤쪽')
        interval = (last, last+2)
        start = doc.text.rindex('뒤쪽')
        position = native(doc.text,start,start+2)
        self.assertEqual(interval, doc.selection(*position))
        doc.change('alias', *position, True)
        label = selected(doc)
        self.assertEqual('뒤쪽', doc.mapping[label])
        self.assertEqual(interval, doc.selection(*doc.focus))
        point = doc.focus[0]+1
        self.assertEqual(interval, doc.selection(point, point))
        doc.change('keep', point, point, False)
        self.assertEqual('뒤쪽', selected(doc))
        self.assertEqual(interval, doc.selection(*doc.focus))
        self.assertEqual(2, doc.text.count(label))
        doc.undo()
        self.assertEqual([point, point], doc.focus)
        self.assertEqual(interval, doc.selection(*doc.focus))
        self.assertEqual(3, doc.text.count(label))
        doc.undo()
        self.assertEqual(list(position), doc.focus)
        self.assertEqual('뒤쪽', selected(doc))
        self.assertEqual(text, doc.original)

    def test_batch_allow_one_keep_one_mask_and_undo(self):
        text = '\n'.join(f'문단 {index}. 비밀새는 회의실에서 대기한다.' for index in range(30))
        doc = Document(text, 'ko')
        ranges, skipped = doc.batch_ranges(*first(doc, '비밀새'))
        self.assertEqual((30,0), (len(ranges), skipped))
        doc.change('alias', *first(doc, '비밀새'), True)
        label = selected(doc)
        for index, action in ((25, 'keep'), (4, 'mask')):
            start, end, _ = doc.spans[index]
            doc.change(action, *native(doc.text,start,end), False)
        self.assertEqual([25], [i for i,s in enumerate(doc.text.splitlines()) if '비밀새' in s])
        self.assertEqual([4], [i for i,s in enumerate(doc.text.splitlines()) if doc.mask in s])
        self.assertEqual(28, doc.text.count(label))
        self.assertEqual('비밀새', doc.original[slice(*doc.selection(*doc.focus))])
        before = (doc.text, doc.mapping, doc.edits, doc.focus, len(doc.history))
        expected = tuple(span for i, span in enumerate(ranges) if i not in (4,25))
        apply_at = first(doc, label)
        self.assertEqual((expected, 2), doc.batch_ranges(*apply_at))
        self.assertEqual(before, (doc.text, doc.mapping, doc.edits, doc.focus, len(doc.history)))
        doc.change('alias', *apply_at, True)
        self.assertEqual(before[0], doc.text)
        self.assertEqual(before[-1], len(doc.history))
        doc.change('mask', *apply_at, True)
        self.assertEqual(29, doc.text.count(doc.mask))
        self.assertEqual(1, doc.text.count('비밀새'))
        self.assertEqual((expected,2), doc.batch_ranges(*doc.focus))
        doc.change('alias', *doc.focus, True)
        self.assertEqual(before[0], doc.text)
        doc.undo()
        self.assertEqual((expected,2), doc.batch_ranges(*doc.focus))
        doc.undo()
        self.assertEqual(before[0], doc.text)
        self.assertEqual((expected,2), doc.batch_ranges(*doc.focus))
        doc.undo()
        self.assertEqual(29, doc.text.count(label))
        self.assertEqual((ranges[:25]+ranges[26:], 1), doc.batch_ranges(*first(doc,label)))
        doc.undo()
        self.assertEqual(30, doc.text.count(label))
        doc.undo()
        self.assertEqual((text, {}), (doc.text, doc.mapping))

    def test_direct_selection_can_change_an_exception_or_rejoin_the_batch(self):
        text = '🌈 바람 바람은 바람이 바람으로'
        doc = Document(text, 'ko')
        ranges, skipped = doc.batch_ranges(*first(doc,'바람'))
        self.assertEqual((4,0), (len(ranges), skipped))
        doc.change('alias', *first(doc,'바람'), True)
        alias = selected(doc)
        start, end, _ = doc.spans[2]
        doc.change('keep', *native(doc.text,start,end), False)
        kept = doc.text
        self.assertEqual((ranges[:2]+ranges[3:],1), doc.batch_ranges(*first(doc,alias)))
        # Changing this occurrence alone keeps it separate from other edits.
        doc.change('mask', *first(doc,'바람'), False)
        self.assertEqual((3,1), (doc.text.count(alias),doc.text.count(doc.mask)))
        doc.change('keep', *first(doc,alias), True)
        self.assertEqual((3,1), (doc.text.count('바람'),doc.text.count(doc.mask)))
        doc.undo()
        doc.undo()
        self.assertEqual(kept, doc.text)
        self.assertEqual((ranges,0), doc.batch_ranges(*first(doc,'바람')))
        doc.change('alias', *first(doc,'바람'), True)
        self.assertEqual(4, doc.text.count(alias))
        self.assertEqual((ranges,0), doc.batch_ranges(*first(doc,alias)))
        self.assertEqual(ranges[2], doc.selection(*doc.focus))
        doc.undo()
        self.assertEqual(kept, doc.text)
        self.assertEqual((ranges[:2]+ranges[3:],1), doc.batch_ranges(*first(doc,alias)))
        self.assertEqual(ranges[2], doc.selection(*doc.focus))
        self.assertEqual(text, doc.original)

    def test_keep_on_plain_text_is_undoable_and_survives_other_bulk_edits(self):
        doc = Document('바람 바람 바람', 'ko')
        doc.change('keep', 0, 2, False)
        self.assertEqual(doc.original, doc.text)
        self.assertEqual((((3,5),(6,8)),1), doc.batch_ranges(3,5))
        doc.change('alias', 3, 5, True)
        self.assertEqual('바람 ', doc.text[:3])
        doc.undo()
        self.assertEqual((((3,5),(6,8)),1), doc.batch_ranges(3,5))
        doc.undo()
        self.assertEqual((((0,2),(3,5),(6,8)),0), doc.batch_ranges(3,5))

    def test_overlapping_other_expressions_count_as_skipped(self):
        text = '새봄 산맥\n새봄\n새봄 산맥\n새봄'
        doc = Document(text,'ko')
        doc.change('alias', *first(doc,'새봄 산맥'), False)
        label = selected(doc)
        doc.change('keep', *first(doc,'새봄 산맥'), False)
        begin = doc.text.rindex('새봄')
        choice = native(doc.text,begin,begin+2)
        self.assertEqual((((6,8),(15,17)),2), doc.batch_ranges(*choice))
        doc.change('mask', *choice, True)
        self.assertEqual(f'{label}\n{doc.mask}\n새봄 산맥\n{doc.mask}', doc.text)
        self.assertEqual((15,17), doc.selection(*doc.focus))
        self.assertEqual(text, doc.original)
        doc.undo()
        self.assertEqual((((6,8),(15,17)),2), doc.batch_ranges(*doc.focus))

    def test_label_is_not_reallocated_to_another_value_after_keep_or_undo(self):
        doc = Document('아침 점심 저녁', 'ko')
        doc.change('alias', *first(doc, '아침'), False)
        first_label = selected(doc)
        doc.change('keep', *doc.focus, False)
        self.assertEqual({}, doc.mapping)
        doc.change('alias', *first(doc, '점심'), False)
        second = selected(doc)
        doc.undo()
        doc.change('alias', *first(doc, '저녁'), False)
        third = selected(doc)
        self.assertEqual(3, len({first_label, second, third}))
        self.assertEqual({third:'저녁'}, doc.mapping)
        doc.change('alias', *first(doc, '아침'), False)
        self.assertEqual(first_label, selected(doc))
        self.assertEqual({first_label:'아침', third:'저녁'}, doc.mapping)
        self.assertEqual(doc.original, restore(doc))

    def test_automatic_identity_returns_after_manual_exception(self):
        doc = Document('발주처: 봄시범원', 'ko')
        label, = doc.mapping
        doc.change('keep', *first(doc,label), False)
        self.assertFalse(doc.mapping)
        doc.change('alias', *first(doc,'봄시범원'), False)
        self.assertEqual({label:'봄시범원'}, doc.mapping)

    def test_locked_duplicate_aborts_full_batch_without_partial_change(self):
        doc = Document('3027486\nUID: 3027486', 'ko')
        previous = (doc.text, doc.edits)
        plan = doc.batch_ranges(*first(doc,'3027486'))
        for action in ('keep', 'alias'):
            with self.subTest(action=action), self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                doc.change(action, *first(doc, '3027486'), True)
            self.assertEqual(previous, (doc.text, doc.edits))
            self.assertEqual(plan, doc.batch_ranges(*first(doc,'3027486')))
            self.assertFalse(doc.history)
        doc.change('mask', *first(doc, '3027486'), True)
        self.assertEqual([False, True], [s.locked for s in doc.edits])
        self.assertEqual({}, doc.mapping)

    def test_long_bulk_edit_reuses_analysis_and_allocates_one_label(self):
        text = '📘 검토서\n' + '내부표식은 목차를 따른다.\n' * 2048
        with patch.object(review, 'detect', wraps=review.detect) as detect, \
                patch.object(review, 'label_for', wraps=review.label_for) as allocate:
            doc = Document(text, 'ko')
            spans, skipped = doc.batch_ranges(*first(doc,'내부표식'))
            self.assertEqual((2048,0), (len(spans), skipped))
            doc.change('alias', *first(doc, '내부표식'), True)
            self.assertEqual(2048, len(doc.edits))
            for _ in range(3):
                doc.change('keep', *doc.focus, False)
                doc.change('alias', *doc.focus, False)
            doc.undo()
            self.assertEqual(1, detect.call_count)
            self.assertEqual(1, allocate.call_count)
        self.assertEqual(text, restore(doc))

    def test_size_failure_does_not_leave_partial_changes(self):
        doc = Document('작업표시 작업표시 작업표시', 'ko')
        with patch.object(review, 'MAX_MARKS', 2):
            with self.assertRaisesRegex(RecordError, TOO_LARGE):
                doc.batch_ranges(*first(doc,'작업표시'))
            with self.assertRaisesRegex(RecordError, TOO_LARGE):
                doc.change('alias', *first(doc,'작업표시'), True)
        self.assertEqual(doc.original, doc.text)
        self.assertFalse(doc.mapping)
        self.assertFalse(doc.history)
