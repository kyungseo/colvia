"""Exercise owner-confirmed name suggestions through the protected Work review."""

from contextlib import contextmanager
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_review_session import Review, review_existing_copy
from colvia.pseudonym_review_window import _review_frame


EN = ('Full name: Maya Rowan\nMaya Rowan reviewed.\n'
      'Company: Juniper Lantern LLC\nJuniper Lantern LLC provides materials.\n')
KO = ('성명: 윤가람\n윤가람은 승인했습니다.\n'
      '거래처: (주)해뜰보리\n(주)해뜰보리가 계약합니다.\n')
PREVIEW = 'Pseudonym copy preview'
EDITOR = 'Change names'
SUGGESTIONS = 'Review suggested names'


def select_maya_rowan(frame):
    return [label.startswith('Maya Rowan → ') for label, _, _ in frame['rows']]


class WorkNameSuggestionTests(TestCase):
    def review(self, text, steps, *, language='en', names=None, stored=None, fmt='.md'):
        pending = iter(steps)

        def ask(frame):
            frame = _review_frame(frame)
            heading, action, checked, inspect, *entered = next(pending)
            self.assertEqual(heading, frame['heading'])
            self.assertIn(action, dict(frame['actions']))
            if inspect:
                inspect(frame)
            return {'action': action, 'selected': checked(frame) if callable(checked) else checked,
                    'values': entered[0] if entered else [field[1] for field in frame['inputs']]}

        with patch('colvia.ui_language.language_status', return_value={'language': language}):
            review = Review(text.encode(), fmt, names or {}, stored, ask,
                            scope='notes.md', editable_names=True)
            result = review.finish()
        self.assertEqual([], list(pending))
        return result

    def test_default_preselection_and_only_selected_names_change_after_apply(self):
        for language, source, preview, editor, suggestions, name, alias, company, company_alias, count, line in (
                ('en', EN, PREVIEW, EDITOR, SUGGESTIONS, 'Maya Rowan', 'Person A',
                 'Juniper Lantern LLC', 'Organization A', '2 locations', 'Copy line 1'),
                ('ko', KO, '가명 사본 미리보기', '이름 바꾸기', '이름 추천 확인', '윤가람', '사람 A',
                 '(주)해뜰보리', '기관 A', '2곳', '사본 1줄')):
            with self.subTest(language=language):
                def rows(frame, checked):
                    self.assertEqual(checked, [row[1] for row in frame['rows']])
                    labels = dict(frame['actions'])
                    selected = sum(checked)
                    self.assertEqual(f'선택한 이름 {selected}개 추가' if language == 'ko'
                                     else 'Add 1 selected name' if selected == 1
                                     else f'Add {selected} selected names', labels.get('apply'))
                    if any(checked):
                        self.assertEqual('모두 해제' if language == 'ko' else 'Clear all', labels.get('none'))
                    for index, pair in enumerate((f'{name} → {alias}', f'{company} → {company_alias}')):
                        self.assertIn(pair, frame['rows'][index][0])
                        self.assertIn(count, frame['rows'][index][0])
                    self.assertIn(line, frame['rows'][0][0])

                def initial(frame):
                    self.assertEqual(source, frame['body'])
                    self.assertEqual('이름 바꾸기 · 추천 2개' if language == 'ko'
                                     else 'Change names · 2 suggested', dict(frame['actions'])['names'])

                result = self.review(source, [
                    (preview, 'names', [], initial),
                    (editor, 'suggest-names', [], None),
                    (suggestions, 'none', [True, True], lambda frame: rows(frame, [True, True])),
                    (suggestions, 'apply', [True, False], lambda frame: rows(frame, [False, False])),
                    (editor, 'apply', [], None),
                    (preview, 'accept', [], None),
                ], language=language)
                self.assertEqual({alias: name}, result.names)
                self.assertIn(company, result.preview)
                self.assertNotIn(name, result.preview)
                self.assertEqual(2, result.preview.count(alias))

    def test_both_cancel_levels_keep_original_and_marked_alias(self):
        source = 'Existing: ⟦Person A⟧\n' + EN

        def rows(frame, checked):
            self.assertIn('Maya Rowan → Person B', frame['rows'][0][0])
            self.assertEqual(checked, [row[1] for row in frame['rows']])

        def restored(frame):
            self.assertEqual(source, frame['body'])

        result = self.review(source, [
            (PREVIEW, 'names', [], restored),
            (EDITOR, 'suggest-names', [], None),
            (SUGGESTIONS, 'discard', [True, False], lambda frame: rows(frame, [True, True])),
            (EDITOR, 'suggest-names', [], None),
            (SUGGESTIONS, 'apply', [True, False], lambda frame: rows(frame, [True, False])),
            (EDITOR, 'discard', [], None),
            (PREVIEW, 'accept', [], restored),
        ])
        self.assertEqual({}, result.names)
        self.assertEqual(source, result.preview)

    def test_clear_all_and_add_count_cover_every_page_and_survive_window_cancel(self):
        people = (
            'Amelia Bellwisp', 'Bennet Yarrowden', 'Cora Alderfen', 'Darin Hazelkeep',
            'Elsa Birchwick', 'Fiona Duskmarsh', 'Gavin Oakridge', 'Hugo Stonewake',
            'Iris Mosscairn', 'Jonah Wickharbor', 'Kara Maplefield', 'Lina Fernmere',
            'Milo Grayrush', 'Nora Pinegrove', 'Orin Reedglade', 'Petra Barrowell',
        )
        source = ''.join(f'Full name: {person}\n' for person in people)
        first_default = [True] * 14
        first_partial = [False] + [True] * 13
        first_none = [False] * 14
        first_one = [True] + [False] * 13

        def first_preview(frame):
            self.assertEqual(source, frame['body'])
            self.assertEqual('Change names · 16 suggested', dict(frame['actions'])['names'])

        def draft_count(count):
            def confirm(frame):
                self.assertEqual(f'Name list · {count}', frame['editor']['panels'][0][0])
            return confirm

        def picks(total, visible):
            def confirm(frame):
                self.assertEqual(visible, [row[1] for row in frame['rows']])
                self.assertEqual(total, frame['selectedCount'])
                self.assertEqual('Add 1 selected name' if total == 1 else f'Add {total} selected names',
                                 dict(frame['actions']).get('apply'))
                if total:
                    self.assertEqual('Clear all', dict(frame['actions']).get('none'))
            return confirm

        result = self.review(source, [
            (PREVIEW, 'names', [], first_preview),
            (EDITOR, 'suggest-names', [], draft_count(0)),
            (SUGGESTIONS, 'next', first_partial, picks(16, first_default)),
            (SUGGESTIONS, 'prev', [True, False], picks(15, [True, True])),
            (SUGGESTIONS, 'discard', [], picks(14, first_partial)),
            (EDITOR, 'suggest-names', [], draft_count(0)),
            (SUGGESTIONS, 'next', first_partial, picks(14, first_partial)),
            (SUGGESTIONS, 'none', [True, False], picks(14, [True, False])),
            (SUGGESTIONS, 'prev', [False, False], picks(0, [False, False])),
            (SUGGESTIONS, 'next', first_one, picks(0, first_none)),
            (SUGGESTIONS, 'prev', [False, True], picks(1, [False, False])),
            (SUGGESTIONS, 'apply', first_one, picks(2, first_one)),
            (EDITOR, 'apply', [], draft_count(2)),
            (PREVIEW, 'accept', [], None),
        ])
        self.assertEqual({'Person A': people[0], 'Person P': people[-1]}, result.names)
        self.assertEqual(source.replace(people[0], 'Person A').replace(people[-1], 'Person P'), result.preview)

        # A fresh review can add every default choice straight from page one.
        result = self.review(source, [
            (PREVIEW, 'names', [], first_preview),
            (EDITOR, 'suggest-names', [], draft_count(0)),
            (SUGGESTIONS, 'apply', first_default, picks(16, first_default)),
            (EDITOR, 'apply', [], draft_count(16)),
            (PREVIEW, 'accept', [], None),
        ])
        expected = {f'Person {letter}': person for letter, person in zip('ABCDEFGHIJKLMNOP', people, strict=True)}
        self.assertEqual(expected, result.names)
        self.assertEqual(''.join(f'Full name: {alias}\n' for alias in expected), result.preview)

    def test_removing_from_draft_does_not_reselect_the_name_on_reopen(self):
        def only_removed(frame):
            self.assertEqual([False], [row[1] for row in frame['rows']])
            self.assertEqual(0, frame['selectedCount'])
            self.assertTrue(frame['rows'][0][0].startswith('Maya Rowan → '))

        result = self.review(EN, [
            (PREVIEW, 'names', [], None),
            (EDITOR, 'suggest-names', [], None),
            (SUGGESTIONS, 'apply', [True, True], None),
            (EDITOR, 'remove-2-0', [], None),
            (EDITOR, 'suggest-names', [], None),
            (SUGGESTIONS, 'discard', [False], only_removed),
            (EDITOR, 'apply', [], None),
            (PREVIEW, 'accept', [], None),
        ])
        self.assertEqual({'Organization A': 'Juniper Lantern LLC'}, result.names)
        self.assertEqual(2, result.preview.count('Maya Rowan'))

    def test_saved_partial_overlap_excludes_the_identity_and_preserves_the_mask(self):
        first = EN.index('Maya Rowan')
        stored = encode_review_positions(EN, ((first, first + len('Maya')),))

        def rows(frame):
            self.assertEqual(1, len(frame['rows']))
            self.assertIn('Juniper Lantern LLC → Organization A', frame['rows'][0][0])

        result = self.review(EN, [
            (PREVIEW, 'names', [], None),
            (EDITOR, 'suggest-names', [], None),
            (SUGGESTIONS, 'apply', [True], rows),
            (EDITOR, 'apply', [], None),
            (PREVIEW, 'accept', [], None),
        ], stored=stored)
        self.assertEqual({'Organization A': 'Juniper Lantern LLC'}, result.names)
        self.assertEqual(((first, first + len('Maya')),), result.offsets)
        self.assertIn('Full name: 〔Masked〕 Rowan', result.preview)
        self.assertIn('Maya Rowan reviewed.', result.preview)

    def test_existing_approval_replays_exact_bytes_and_stays_read_only(self):
        names = {'Person A': 'Maya Rowan'}
        initial = render_review(EN.encode(), '.md', names, None, manual_review=True)
        saved = encode_review_positions(initial.document.source, ())
        preview = initial.preview()
        grant = render_review(EN.encode(), '.md', names, saved, manual_review=True,
                              preview_sha256=sha256(preview.encode()).hexdigest())

        @contextmanager
        def window():
            def approve(frame):
                self.assertNotIn('names', dict(frame['actions']))
                self.assertEqual(preview, frame['body'])
                return {'action': 'accept'}
            yield approve

        self.assertEqual(((), preview), review_existing_copy(grant, target='notes.md',
                                                              encoded_positions=saved, window=window))
        self.assertEqual(names, grant.mapping)
        self.assertIn('Juniper Lantern LLC', preview)

    def test_work_name_registration_cannot_expand_beyond_detected_locations(self):
        source = EN + 'Wrapped name: Maya\nRowan\n'

        def blocked(frame):
            self.assertIn('Could not apply “Person A” only at the suggested locations.', frame['hint'])

        result = self.review(source, [
            (PREVIEW, 'names', [], None),
            (EDITOR, 'suggest-names', [], None),
            (SUGGESTIONS, 'apply', select_maya_rowan, None),
            (EDITOR, 'apply', [], None),
            (EDITOR, 'discard', [], blocked),
            (PREVIEW, 'accept', [], None),
        ])
        self.assertEqual({}, result.names)
        self.assertEqual(source, result.preview)



    def test_existing_registered_and_marked_names_are_not_offered(self):
        source = EN + 'Other: ⟦Juniper Lantern LLC⟧\n'
        names = {'Person Q': 'Maya Rowan'}

        def no_offer(frame):
            self.assertNotIn('suggest-names', dict(frame['actions']))

        result = self.review(source, [
            (PREVIEW, 'names', [], None),
            (EDITOR, 'discard', [], no_offer),
            (PREVIEW, 'accept', [], None),
        ], names=names)
        self.assertEqual(names, result.names)
        self.assertIn('⟦Juniper Lantern LLC⟧', result.preview)
        self.assertEqual(2, result.preview.count('Person Q'))


    def test_editing_a_suggested_alias_keeps_its_reviewed_locations(self):
        for extra in ('', 'Wrapped name: Maya\nRowan\n'):
            with self.subTest(extra=extra):
                remaining = [(PREVIEW, 'accept', [], None)]
                if extra:
                    def blocked(frame):
                        self.assertIn('Could not apply “Person Z” only at the suggested locations.', frame['hint'])
                    remaining.insert(0, (EDITOR, 'discard', [], blocked))
                result = self.review(EN + extra, [
                    (PREVIEW, 'names', [], None),
                    (EDITOR, 'suggest-names', [], None),
                    (SUGGESTIONS, 'apply', select_maya_rowan, None),
                    (EDITOR, 'add', [], None, ['Maya Rowan', 'Person Z']),
                    (EDITOR, 'apply', [], None),
                    *remaining,
                ])
                self.assertEqual({} if extra else {'Person Z': 'Maya Rowan'}, result.names)
                self.assertEqual(0 if extra else 2, result.preview.count('Person Z'))
