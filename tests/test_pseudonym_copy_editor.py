"""Synthetic copy editor journeys. No native application or clipboard access."""
from copy import deepcopy
import json
import subprocess
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.platforms.darwin_copy_review import MAC
from colvia.platforms.windows_copy_review import WINDOWS
from colvia.pseudonym_chat import prepare_question, review
from colvia.pseudonym_chat_window import response
from colvia.pseudonym_copy_editor import find, navigation
from colvia.pseudonym_document import CROSS_LINE, Document, INVALID, indices, units
from test_pseudonym_document_structure import cell, paragraph, row, table, word


def select(doc, value):
    i = doc.text.index(value)
    return [units(doc.text[:i]), units(doc.text[:i+len(value)])]


def selection(doc):
    return doc.text[slice(*indices(doc.text, *doc.focus))]


class LocalEditorTests(unittest.TestCase):
    def exercise(self, doc, plan):
        expected = iter(plan)
        frames = []

        def send(page):
            mode, action, *args = next(expected)
            self.assertEqual(mode, page['mode'])
            frames.append(page)
            answer = dict(action=action, start=page['focus'][0], end=page['focus'][1], all=False, text='')
            if args:
                answer.update(args[0](page) if callable(args[0]) else args[0])
            return response(page, answer)

        with patch('colvia.ui_language.ui_language', return_value=doc.language):
            approved = review(doc, send)
        self.assertIsNone(next(expected, None))
        return approved, frames

    def test_batch_excludes_two_of_thirty_and_undo_redo_after_cancel(self):
        for language in ('ko', 'en'):
            body = '\n'.join(f'🌱 {n} · Shared · {n}' for n in range(1, 31))
            doc = Document(body, language)
            doc.focus = select(doc, 'Shared')
            original_focus = doc.focus[:]

            def exclude(page):
                a = units(page['text'][:page['text'].index('🌱 12 ·')])
                b = units(page['text'][:page['text'].index(' · 13\n')])
                return dict(start=a, end=b)

            approved, pages = self.exercise(doc, [
                ('review', 'alias', {'all': True}), ('batch', 'skip', exclude), ('batch', 'cancel'),
                ('review', 'alias', {'all': True}), ('batch', 'skip', exclude), ('batch', 'applyAll'),
                ('review', 'undo'), ('review', 'redo'), ('review', 'inspect'), ('original', 'cancel'),
                ('review', 'cancel'), ('discard', 'back'), ('review', 'approve'),
            ])
            self.assertTrue(approved)
            self.assertEqual(original_focus, pages[3]['focus'])
            self.assertEqual(body, pages[7]['text'])
            self.assertEqual(pages[6]['text'], pages[8]['text'])
            self.assertEqual(pages[8]['focus'], pages[-1]['focus'])
            self.assertEqual([12, 13], [n for n, row in enumerate(doc.text.splitlines(), 1) if 'Shared' in row])
            self.assertEqual(28, len(doc.edits))
            self.assertEqual(2, doc.batch_ranges(*doc.focus)[1])
            self.assertEqual(2, sum(mark[2] == 'excepted' for mark in pages[-1]['marks']))
            self.assertNotIn('kept', [m[2] for m in pages[-1]['marks']])
            self.assertEqual(1, len(doc.mapping))
            self.assertNotIn('▸', doc.text)

    def test_name_suggests_other_matches_before_changing_only_selected_position(self):
        for lang in ('ko', 'en'):
            body = '\n'.join(f'🌱 {n} · Shared · {n}' for n in range(1, 8))
            d = Document(body, lang)
            i = units(body[:body.rindex('Shared')])
            d.focus = [i, i+6]
            approved, pages = self.exercise(d, [
                ('review', 'alias'), ('batch', 'back'),
                ('review', 'alias'), ('batch', 'applyOne'),
                ('review', 'undo'), ('review', 'redo'), ('review', 'approve'),
            ])
            self.assertTrue(approved)
            self.assertNotIn('exclude', dict(pages[0]['actions']))
            self.assertEqual(body, pages[2]['text'])
            self.assertEqual(pages[0]['focus'], pages[2]['focus'])
            self.assertEqual(7, pages[1]['text'].count('▸Shared◂'))
            self.assertIn('6곳' if lang=='ko' else '6 matching', pages[4]['status'])
            self.assertEqual(body, pages[5]['text'])
            self.assertEqual(6, d.text.count('Shared'))
            self.assertEqual(1, d.text.splitlines()[-1].count(selection(d)))
            self.assertEqual('Shared', d.mapping[selection(d)])

    def test_excluding_every_row_allows_reinclusion_reset_or_cancellation(self):
        d = Document('Shared Shared', 'en')
        d.focus = select(d, 'Shared')
        _, pages = self.exercise(d, [
            ('review', 'alias'), ('batch', 'skip', lambda f: dict(start=0, end=units(f['text']))),
            ('batch', 'reset'), ('batch', 'cancel'), ('review', 'approve'),
        ])
        self.assertEqual({'skip','reset','back','cancel'}, set(dict(pages[2]['actions'])))
        self.assertIn('applyAll', dict(pages[3]['actions']))
        self.assertFalse(d.dirty)
        self.assertEqual(d.original, d.text)

    def test_original_selection_can_be_excluded_and_remaining_count_ignores_aliases(self):
        d = Document('Shared Shared Shared Shared', 'en')
        d.change('keep', 0, 6, False)
        d.change('mask', 7, 13, False)
        d.focus = [units(d.text[:d.text.rindex('Shared')]), units(d.text)]
        approved, pages = self.exercise(d, [
            ('review', 'alias'), ('batch', 'skip', lambda f: dict(start=units(f['text'])-1, end=units(f['text']))),
            ('batch', 'applyAll'), ('review', 'approve'),
        ])
        self.assertTrue(approved)
        self.assertNotIn('applyOne', dict(pages[2]['actions']))
        self.assertIn('2 matching', pages[3]['status'])
        self.assertEqual(1, d.text.count(d.mask))
        self.assertEqual(1, len(d.mapping))
        self.assertEqual(2, d.text.count('Shared'))
        self.assertEqual('Shared', selection(d))

    def test_name_inspection_opens_only_the_selected_reversible_name(self):
        source = ('Client: Spring Group\nSpring Group\nEmail: sample@example.invalid\n'
                  'password: Sample#9876')
        for lang in ('ko', 'en'):
            d = Document(source, lang)
            _, groups = navigation(d)
            self.assertNotIn('Spring Group', str(groups))
            d.focus = groups[0][1][1][:2]
            select_mark = lambda index: dict(start=d.marks[index][0], end=d.marks[index][1])
            approved, pages = self.exercise(d, [
                ('review', 'inspect'), ('original', 'back'),
                ('review', 'inspect', select_mark(2)), ('review', 'inspect', select_mark(3)),
                ('review', 'approve'),
            ])
            self.assertTrue(approved)
            self.assertEqual('Spring Group', pages[1]['text'])
            self.assertIn('기관 A' if lang == 'ko' else 'Organization A', pages[1]['title'])
            self.assertEqual(pages[0]['focus'], pages[2]['focus'])
            self.assertEqual(1, sum('Spring Group' in str(f) for f in pages))
            self.assertNotIn('sample@example.invalid', str(pages))
            self.assertNotIn('Sample#9876', str(pages))

    def test_next_visible_continues_after_fixed_candidate_without_returning_to_first(self):
        source = '🌱 Xr87\nBank details: Sample Bank, Valley Branch\nDemo$Only'
        for lang in ('ko', 'en'):
            doc = Document(source, lang)
            _, pages = self.exercise(doc, [
                ('review', 'nextOpen'), ('review', 'nextOpen'),
                ('review', 'options'), ('choices', 'mask'),
                ('review', 'nextOpen'), ('review', 'nextOpen'), ('review', 'nextOpen'),
                ('review', 'approve'),
            ])
            self.assertEqual(
                ['Demo$Only', 'Sample Bank', doc.mask, 'Valley Branch', 'Xr87', 'Demo$Only'],
                [pages[i]['text'][slice(*indices(pages[i]['text'], *pages[i]['focus']))]
                 for i in (1, 2, 4, 5, 6, 7)],
            )
            self.assertNotIn('Sample Bank', doc.text)

    def test_visible_duplicate_of_protected_date_can_only_be_masked(self):
        for lang, label in (('ko', '생년월일'), ('en', 'Birth date')):
            date = '1991-03-04'
            doc = Document(f'{label}: {date}\n{date}', lang, allow_disclosure=True)
            doc.focus = select(doc, date)
            before = doc.text
            for action in ('alias', 'keep', 'disclose'):
                with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                    doc.change(action, *doc.focus, False)
            self.assertEqual(before, doc.text)
            _, pages = self.exercise(doc, [
                ('review', 'alias'), ('review', 'options'), ('choices', 'mask'), ('batch', 'applyAll'),
                ('review', 'options'), ('review', 'inspect'), ('review', 'approve'),
            ])
            self.assertIn('사본에 보입니다' if lang == 'ko' else 'visible in the copy', pages[1]['status'])
            self.assertEqual({'mask', 'cancel'}, set(dict(pages[2]['actions'])))
            self.assertEqual(date, pages[3]['text'])
            self.assertNotIn(date, doc.text)
            self.assertEqual({}, doc.mapping)
            self.assertEqual(1, len(doc.history))

    def test_only_outer_whitespace_is_trimmed_and_multiple_lines_do_not_open_choices(self):
        for lang in ('ko', 'en'):
            doc = Document('🌱\n   Amber  Bay \n   Leaf\n', lang)
            doc.focus = select(doc, '\n   Amber  Bay \n')
            _, pages = self.exercise(doc, [
                ('review', 'options'), ('choices', 'aliasOne'), ('review', 'inspect'), ('original', 'back'),
                ('review', 'undo'),
                ('review', 'options', lambda p: dict(zip(('start', 'end'), select(doc, 'Amber  Bay \n   Leaf')))),
                ('review', 'approve'),
            ])
            self.assertIn('   ⟦', pages[2]['text'])
            self.assertIn('⟧ \n   Leaf', pages[2]['text'])
            self.assertEqual('Amber  Bay', pages[3]['text'])
            self.assertEqual(doc.original, doc.text)
            self.assertIn('한 줄' if lang == 'ko' else 'one line', pages[-1]['status'])
            with self.assertRaisesRegex(RecordError, CROSS_LINE):
                doc.change('mask', *doc.focus, False)

    def test_replacing_locations_and_quick_alias_share_exact_match_notice(self):
        for lang, needle in (('ko', '가림'), ('en', 'Masked')):
            notices = []
            for route in (('quickAlias',), ('alias', 'applyAll')):
                doc = Document(f'Other\n{needle}\n{needle}', lang)
                doc.change('mask', *select(doc, 'Other'), False)
                last = doc.text.rindex(needle)
                doc.focus = [units(doc.text[:last]), units(doc.text)]
                steps = [('review', 'options'), ('choices', route[0])]
                if len(route) == 2:
                    steps.append(('batch', route[1]))
                _, pages = self.exercise(doc, [*steps, ('review', 'approve')])
                self.assertIn('원문 0곳' if lang == 'ko' else 'Original text 0', pages[-1]['status'])
                self.assertIn('표시 포함 1곳' if lang == 'ko' else 'With alias or mask 1', pages[-1]['status'])
                self.assertIn('nextMatch', dict(pages[-1]['actions']))
                notices.append(pages[-1]['status'])
            self.assertEqual(*notices)

    def test_manually_masked_unlocked_name_can_become_one_alias(self):
        for lang in ('ko', 'en'):
            doc = Document('Leaf\nLeaf', lang)
            doc.change('mask', *select(doc, 'Leaf'), True)
            _, pages = self.exercise(doc, [
                ('review', 'options'), ('choices', 'aliasOne'), ('review', 'approve'),
            ])
            self.assertIn('aliasOne', dict(pages[1]['actions']))
            self.assertNotIn('alias', dict(pages[1]['actions']))
            self.assertNotIn('quickAlias', dict(pages[1]['actions']))
            self.assertEqual(1, doc.text.count(doc.mask))
            self.assertEqual(['Leaf'], list(doc.mapping.values()))

    def test_masked_contact_inspection_is_read_only_and_honors_existing_protection(self):
        for lang in ('ko', 'en'):
            value = 'sample@example.invalid'
            doc = Document(f'Email: {value}\nBirth date: 1991-03-04\nPassword: Sample#9876',
                           lang, allow_disclosure=True)
            doc.focus = select(doc, doc.mask)
            before = (doc.text, doc.edits, doc.history[:], doc.mapping.copy(), doc.exceptions)
            blocked = [dict(start=a, end=b) for a, b, kind in doc.marks if kind == 'mask'][1:]
            _, pages = self.exercise(doc, [
                ('review', 'options'), ('choices', 'inspect'), ('original', 'back'),
                *(('review', 'inspect', coordinates) for coordinates in blocked),
                ('review', 'approve'),
            ])
            self.assertEqual(value, pages[2]['text'])
            self.assertEqual({'back', 'cancel'}, set(dict(pages[2]['actions'])))
            self.assertEqual(before, (doc.text, doc.edits, doc.history, doc.mapping, doc.exceptions))
            self.assertNotIn(value, str([p for p in pages if p['mode'] != 'original']))
            self.assertNotIn('1991-03-04', str(pages))
            self.assertNotIn('Sample#9876', str(pages))
            for source, allowed in ((f'Email: {value}', False), (f'Email: {value}\nPassword: {value}', True)):
                blocked_doc = Document(source, lang, allow_disclosure=allowed)
                blocked_doc.focus = select(blocked_doc, blocked_doc.mask)
                _, blocked_pages = self.exercise(blocked_doc, [
                    ('review', 'inspect'), ('review', 'approve'),
                ])
                self.assertNotIn(value, str(blocked_pages))

    def test_batch_context_does_not_repeat_a_visible_contact(self):
        d = Document('Email: hidden@example.invalid · Shared\nShared', 'en', allow_disclosure=True)
        d.change('disclose', *select(d, d.mask), False)
        d.focus = select(d, 'Shared')
        approved, pages = self.exercise(d, [
            ('review', 'alias'), ('batch', 'applyAll'), ('review', 'approve'),
        ])
        self.assertTrue(approved)
        self.assertIn('hidden@example.invalid', d.text)
        self.assertNotIn('hidden@example.invalid', str(pages[1]))
        self.assertNotIn('Shared', d.text)

    def test_policy_confirmation_is_separate_from_contact_disclosure(self):
        for lang in ('ko','en'):
            d = Document('비밀번호 | 사용자지정\n비밀번호 | 사용자지정', lang, allow_disclosure=True)
            d.focus = select(d, d.mask)
            self.assertFalse(d.can_disclose(*d.focus))
            for action, every in (('keep', True), ('disclose', False), ('alias', False)):
                with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                    d.change(action, *d.focus, every)
            approved, pages = self.exercise(d, [
                ('review','keep', {'all': True}), ('review', 'alias'),
                ('review','keep'), ('policy','cancel'), ('review','keep'), ('policy','keepPolicy'),
                ('review','approve'),
            ])
            self.assertTrue(approved)
            self.assertNotIn('사용자지정', pages[4]['text'])
            self.assertEqual(1, d.text.count('사용자지정'))
            self.assertEqual(1, d.text.count(d.mask))
            self.assertFalse(d.mapping)
            with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                d.change('alias', *select(d, '비밀번호 | 사용자지정'), False)
            d.undo()
            self.assertNotIn('사용자지정', d.text)

    def test_history_describes_only_the_operation_and_returns_to_the_edited_location(self):
        for language in ('ko', 'en'):
            d = Document('🌿 Cedar · Elm · Cedar', language)
            d.focus = select(d, 'Cedar')
            original = d.focus[:]
            _, pages = self.exercise(d, [
                ('review', 'alias', {'all': True}), ('batch', 'applyAll'),
                ('review', 'search', dict(text='Elm')), ('review', 'undo'),
                ('review', 'search', dict(text='Elm')), ('review', 'redo'), ('review', 'approve')])
            self.assertEqual(original, pages[4]['focus'])
            self.assertEqual(pages[2]['focus'], pages[6]['focus'])
            for index, verb in ((4, '취소했습니다.' if language == 'ko' else 'Undid'),
                                (6, '다시 실행' if language == 'ko' else 'Redid')):
                self.assertTrue(pages[index]['locate'])
                status = pages[index]['status']
                self.assertIn(verb, status)
                self.assertIn('2곳' if language == 'ko' else '2 locations', status)
                self.assertIn('가명' if language == 'ko' else 'alias', status)
                self.assertNotIn('Cedar', status)
                self.assertNotIn(d.code, status)

    def test_history_excludes_already_masked_occurrences_from_count_and_focus(self):
        doc = Document('Cedar · Cedar · Cedar', 'en')
        doc.change('mask', 0, 5, False)
        doc.change('mask', *doc.focus, True)
        self.assertEqual(('mask', 2), doc.undo())
        self.assertEqual('Cedar', selection(doc))
        self.assertEqual(select(doc, 'Cedar'), doc.focus)
        self.assertEqual(('mask', 2), doc.redo())
        self.assertEqual(doc.mask, selection(doc))
        self.assertGreater(doc.focus[0], units(doc.mask))

    def test_history_returns_to_the_clicked_mark_instead_of_the_search_anchor(self):
        doc = Document('Cedar · Elm', 'en')
        doc.change('alias', 0, 5, False)
        marker = doc.focus[:]
        doc.change('keep', 1, 1, False)
        _, frames = self.exercise(doc, [('review', 'search', dict(text='Elm')),
                                        ('review', 'undo'), ('review', 'approve')])
        self.assertEqual(marker, frames[-1]['focus'])
        self.assertTrue(frames[-1]['locate'])

    def test_history_targets_applied_range_even_when_original_pick_was_skipped(self):
        d = Document('Cedar and Cedar', 'en')
        d.change('mask', 0, 5, True, excluded={(0, 5)})
        _, frames = self.exercise(d, [('review', 'undo'), ('review', 'redo'), ('review', 'approve')])
        self.assertEqual([10, 15], frames[1]['focus'])
        self.assertIn('1 location', frames[1]['status'])
        self.assertIn('mask', frames[2]['status'])
        self.assertEqual(d.mask, selection(d))

    def test_manual_undo_redo_from_same_location_and_reapproval(self):
        doc = Document('🌊 North Park and another North Park', 'en')
        doc.change('alias', *select(doc, 'North Park'), True)
        first = deepcopy(doc)
        doc.change('keep', *doc.focus, False)
        doc.undo()
        self.assertTrue(doc.future)
        doc.renew_code()
        self.assertFalse(doc.dirty)
        self.assertNotEqual(first.code, doc.code)
        self.assertNotIn(first.code, doc.text)
        doc.redo()
        self.assertTrue(doc.dirty)
        self.assertEqual('North Park', selection(doc))
        self.assertNotIn(first.code, doc.text)
        doc.undo()
        self.assertFalse(doc.dirty)
        self.assertIn(doc.code, selection(doc))
        self.assertIn(first.code, first.text)
        doc.change('mask', *doc.focus, False)
        self.assertFalse(doc.future)
        closed, _ = self.exercise(doc, [('review', 'cancel'), ('discard', 'discard')])
        self.assertFalse(closed)

    def test_excluding_a_substring_of_a_kept_phrase_has_no_overlapping_ranges(self):
        d = Document('a b c a b c a', 'en')
        d.change('keep', 0, 3, True)
        d.change('alias', 0, 1, True, excluded=((0, 1),))
        marks, _ = navigation(d)
        self.assertEqual([(0, 1), (6, 9)], [(a,b) for a,b,_ in marks[:2]])
        for a, b, _ in marks:
            indices(d.text, a, b)

    def test_group_count_includes_candidates_and_individual_exceptions(self):
        d = Document('Client: Spring Group\nSpring Group', 'en')
        _, groups = navigation(d)
        self.assertEqual(1, len(groups))
        self.assertEqual(2, len(groups[0][1]))
        d.change('keep', *groups[0][1][0][:2], False)
        _, groups = navigation(d)
        self.assertEqual(1, len(groups))
        self.assertIn('Kept 1', groups[0][0])
        self.assertIn(' · Kept · ', groups[0][1][0][2])
        self.assertNotIn('Skipped in batch', groups[0][1][0][2])

    def test_original_search_visits_different_ranges_starting_at_the_same_mark(self):
        for lang, name in (('ko', '하늘'), ('en', 'Sky')):
            for action in ('mask', 'alias'):
                with self.subTest(language=lang, action=action):
                    doc = Document('🍃 ' + name * 3 + ' / ' + name, lang)
                    doc.change(action, *select(doc, name * 2 + name[0]), False)
                    mark = doc.edits[0].replacement
                    copy = doc.text
                    doc.focus = [0, 0]
                    # Two hits inside the mark collapse into one. The third
                    # shares its left edge but also includes visible letters.
                    for n, expected in ((1, mark), (2, mark + name[1:]), (3, name), (1, mark)):
                        self.assertEqual((n, 3), find(doc, name, *doc.focus, True))
                        self.assertEqual(expected, selection(doc))
                    self.assertEqual(copy, doc.text)

    def test_search_in_projections_wraps_without_exposing_original(self):
        for language in ('ko', 'en'):
            d = Document('🌊\nEmail: hidden@example.invalid\nEmail: hidden@example.invalid', language)
            self.assertEqual((0, 0), find(d, 'hidden', 0, 0, False))
            for n in (1, 2, 1):
                self.assertEqual((n, 2), find(d, 'hidden', *d.focus, True))
                self.assertEqual(d.mask, selection(d))
            self.assertEqual((2, 2), find(d, d.mask, *d.focus, False))
            approved, pages = self.exercise(d, [
                ('review', 'searchOriginal', {'text': 'hidden'}), ('review', 'inspect'),
                ('review', 'search', {'text': 'not-present'}),
                ('review', 'search', {'text': ''}), ('review', 'cancel'),
            ])
            self.assertFalse(approved)
            self.assertTrue(pages[2]['status'])
            self.assertEqual(pages[1]['focus'], pages[2]['focus'])
            self.assertTrue(pages[-1]['status'])
            for page in pages:
                if page['mode'] == 'review':
                    self.assertNotIn('hidden', json.dumps(page, ensure_ascii=False))

    def test_labeled_group_and_word_cell_navigation_match_the_actual_text(self):
        payload = word(paragraph('# Review') + paragraph('Client: Spring Group') +
                       table(row(cell('Name'), cell('Email')), row(cell('🌊|'), cell('one@example.invalid')),
                             row(cell(''), cell('one@example.invalid'))))
        for language, position in [('ko', '표 1 · 3행 2열'), ('en', 'Table 1 · row 3, column 2')]:
            d = Document.extract(payload, '.docx', language)
            marks, groups = navigation(d)
            self.assertEqual(marks, d.marks)
            summary = json.dumps(groups, ensure_ascii=False)
            self.assertNotIn('one@example.invalid', summary)
            self.assertNotIn('Spring Group', summary)
            self.assertIn(position, summary)
            self.assertIn('▸', summary)
            self.assertIn('◂', summary)
            self.assertIn('기관' if language == 'ko' else 'Organization', groups[0][0])
            places, = [g[1] for g in groups if len(g[1]) == 2]
            for start, end, _ in places:
                self.assertEqual(d.mask, d.text[slice(*indices(d.text, start, end))])

    def test_disclosure_requires_two_explicit_actions_in_ordinary_chat_only(self):
        for field, value in (
                ('전화', '010-3145-6288'), ('Email', 'sample@example.invalid'),
                ('주소', '서울시 푸른구 강빛로 28'), ('Date of birth', '1991-03-04')):
            with self.subTest(field=field):
                line = f'{field}: {value}'
                d = Document(line + '\n' + line, 'ko', allow_disclosure=True)
                d.focus = select(d, d.mask)
                for action, every in (('keep', True), ('disclose', True), ('alias', False)):
                    with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                        d.change(action, *d.focus, every)
                approved, pages = self.exercise(d, [
                    ('review', 'keep'), ('reveal', 'cancel'), ('review', 'keep'),
                    ('reveal', 'revealOnce'), ('review', 'approve'),
                ])
                self.assertTrue(approved)
                self.assertNotIn(value, pages[2]['text'])
                self.assertNotIn(value, str(pages[-1]['groups']))
                self.assertEqual(1, d.text.count(value))
                self.assertEqual(1, d.text.count(d.mask))
                self.assertFalse(d.mapping)
                self.assertEqual(2, len(d.masked_ranges()))
                self.assertNotIn(value, prepare_question(value, {}, 'ko', hidden=d.masked_values()))
                with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                    d.change('alias', *d.focus, False)
                d.undo()
                self.assertNotIn(value, d.text)
                d.redo()
                d.change('mask', *d.focus, False)
                self.assertNotIn(value, d.text)
                restricted = Document(line, 'ko')
                with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                    restricted.change('disclose', *select(restricted, restricted.mask), False)

    def test_locked_value_cannot_become_part_of_a_manual_name(self):
        d = Document('password: AlphaOnly703\nextraAlphaOnly703word', 'en', allow_disclosure=True)
        before = d.text, d.edits, d.mapping
        for action in ('keep', 'disclose', 'alias'):
            with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
                d.change(action, *select(d, d.mask), False)
        with self.assertRaisesRegex(RecordError, 'copy-permanent-mask'):
            d.change('alias', *select(d, 'extraAlphaOnly703word'), False)
        self.assertEqual(before, (d.text, d.edits, d.mapping))
        self.assertFalse(d.history)
        self.assertFalse(d.dirty)

    def test_preserve_compound_names_and_skip_an_unchanged_occurrence(self):
        d = Document("Jean, Jean-Paul, Jean‑Paul, Jean’s, Jean에게, Jeanne, Jean", 'en')
        d.change('exclude', 0, 4, False)
        pos = d.text.rindex('Jean')
        d.change('alias', pos, pos + 4, True)
        alias, = d.mapping
        self.assertEqual(f'Jean, Jean-Paul, Jean‑Paul, {alias}’s, {alias}에게, Jeanne, {alias}', d.text)
        pos = d.text.index('Jean-Paul')
        with self.assertRaisesRegex(RecordError, INVALID):
            d.batch_ranges(pos, pos+4)


class NativeReviewContractTests(unittest.TestCase):
    def test_windows_review_palette_and_private_restoration_choices(self):
        self.assertRegex(WINDOWS, r'(?m)^alias\s*=\s*\[Drawing.Color\]::FromArgb\(178,215,255\)$')
        self.assertRegex(WINDOWS, r'(?m)^uncertain\s*=\s*\[Drawing.Color\]::FromArgb\(255,211,153\)$')
        self.assertRegex(WINDOWS, r"(?m)^restoreCandidate\s*=\s*'restoreHere skipHere cancel'$")
        self.assertIn("'original','restored','restoreCandidate','reveal','policy'", WINDOWS)
        self.assertRegex(WINDOWS, r"restored\s*=\s*'unknown save back checkShort cancel'")
        self.assertNotIn("'exclude'", WINDOWS)
        self.assertNotIn("'exclude'", MAC)

    def test_windows_command_budget_and_no_implicit_clipboard_or_activation(self):
        from colvia.windows_window_transport import windows_window_transport
        for language in ('ko', 'en'):
            base = ['C:\\' + 'w'*230 + '\\powershell.exe', '-NoProfile', '-NonInteractive', '-STA',
                    '-EncodedCommand', 'unused']
            source = f"$colviaLanguage = '{language}'\n" + WINDOWS
            cmd = windows_window_transport(base, source, 'copy-window-unavailable')
            self.assertNotIn(WINDOWS, cmd[-1])
            self.assertLess(1 + units(subprocess.list2cmdline(cmd)), 32767)
        self.assertRegex(WINDOWS, r'(?m)^\$form\.ShowInTaskbar\s*=\s*\$true$')
        self.assertNotRegex(WINDOWS, r'(?m)^\$form\.TopMost\s*=\s*\$true$')
        self.assertNotIn("if ($response.action -eq 'cancel') { break }", WINDOWS)
        self.assertNotIn("if (reply.action==='cancel') break", MAC)
        self.assertIn('app.setActivationPolicy(0)', MAC)
        self.assertEqual(1, MAC.count('app.activateIgnoringOtherApps('))
        self.assertNotIn('app.runModalForWindow(', MAC)
        self.assertIn('win.collectionBehavior=0', MAC)
        self.assertIn('!shown', MAC)
        self.assertNotIn('Get-Clipboard', WINDOWS)
        self.assertNotIn('Set-Clipboard', WINDOWS)
