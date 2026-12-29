"""Reading positions belong to the exact local review page, within one window."""

from unittest import TestCase

from colvia.pseudonym_review_session import screen
from colvia.pseudonym_review_window import _review_frame


class ProtectedNavigationTests(TestCase):
    def position_key(self, frame):
        return _review_frame(frame)['readingKey']

    def test_reading_position_survives_status_and_action_changes(self):
        preview = dict(screen('Preview', 'Review the copy'),
                       cards=(('Section 1', 'Synthetic copy'),), progress='1 of 2')
        refreshed = dict(preview, hint='Applied changes.', status=('local', 'Local only'),
                         readyHint='Confirm the copy', actions=(('accept', 'Send'),))
        self.assertEqual(self.position_key(preview), self.position_key(refreshed))
        self.assertNotIn('readingKey', preview)
        for replacement in ((('Section 1', 'Changed copy'),), (('Section 2', 'Synthetic copy'),)):
            with self.subTest(replacement=replacement):
                self.assertNotEqual(self.position_key(preview),
                                    self.position_key(dict(preview, cards=replacement)))

    def test_masking_does_not_discard_page_offset_or_relax_scroll_gates(self):
        before = dict(screen('Preview', ''), cards=(('Paragraph 2', 'Name'),), changedCards=(False,))
        after = dict(before, cards=(('Paragraph 2', '[masked]'),), changedCards=(True,))
        self.assertEqual(self.position_key(before), self.position_key(after))
        self.assertNotEqual(self.position_key(after), self.position_key(
            dict(after, cards=(('Paragraph 3', '[masked]'),))))
        self.assertNotEqual(self.position_key(dict(before, requireEnd=True)),
                            self.position_key(dict(after, requireEnd=True)))

    def test_list_offset_survives_selection_but_is_not_used_for_a_different_list(self):
        first = screen('Check locations', '', rows=(('A', False, True), ('B', True, True)))
        selected = dict(first, rows=(('A', True, True), ('B', False, True)))
        different = dict(first, rows=tuple(reversed(first['rows'])))
        self.assertEqual(self.position_key(first), self.position_key(selected))
        self.assertNotEqual(self.position_key(first), self.position_key(different))
        self.assertEqual(_review_frame(selected)['rows'], selected['rows'])

    def test_each_editor_retains_its_own_offset_when_a_draft_changes(self):
        names = dict(screen('Change names', '', inputs=(('Label', '', ''),)), editor={'kind': 'names'})
        mask = dict(names, editor={'kind': 'mask'})
        self.assertEqual(self.position_key(names),
                         self.position_key(dict(names, inputs=(('Label', 'Synthetic draft', ''),))))
        self.assertNotEqual(self.position_key(names), self.position_key(mask))

    def test_private_result_does_not_create_a_reading_key(self):
        result = dict(screen('Saved copy', '', 'Synthetic restored content'), privateResult=True)
        self.assertEqual(_review_frame(result), result)

    def test_scroll_required_still_guides_and_retains_the_same_action(self):
        frame = screen('Review locations', '', 'Synthetic locations', require_end=True,
                       actions=(('next', 'Next section'),))
        rendered = _review_frame(frame)
        self.assertTrue(rendered['requireEnd'])
        self.assertTrue(rendered['scrollHint'])
        self.assertEqual(rendered['actions'], frame['actions'])
        self.assertEqual(self.position_key(frame), self.position_key(dict(frame, requireEnd=False)))
