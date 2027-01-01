"""Review remaining originals before sharing a draft, without an export."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import pseudonym_chat as chat
from colvia import pseudonym_copy_editor as editor
from colvia.pseudonym_chat_window import WINDOW, WindowInterrupted, response
from colvia.pseudonym_document import Document, indices
from colvia.pseudonym_review_checks import ReviewChecks
from test_pseudonym_copy_editor import select


def reply(page, action):
    start, end = page['focus']
    return response(page, dict(action=action, start=start, end=end, all=False, text=''))


def focused(page):
    return page['text'][slice(*indices(page['text'], *page['focus']))]


def disclose_contact(doc):
    doc.change('disclose', *select(doc, doc.mask), False)


class RemainingOriginals(unittest.TestCase):
    def test_all_approved_routes_offer_review_for_a_keep_or_disclosure_alone(self):
        for language in ('ko', 'en'):
            for kind, value in (('kept', 'Orchard sprig'), ('disclosed', 'desk@example.invalid')):
                for route in (None, 'copy', 'reviewSave'):
                    with self.subTest(language=language, kind=kind, route=route):
                        if kind == 'kept':
                            doc = Document('🔎 ' + value, language)
                            doc.change('keep', *select(doc, value), False)
                        else:
                            doc = Document(f'🔎 Contact: {value}', language, allow_disclosure=True)
                            disclose_contact(doc)
                        doc.renew_code()
                        checks = ReviewChecks(doc)
                        self.assertFalse(checks.pending or checks.indirect or checks.excluded)
                        self.assertEqual(1, checks.counts['kept'])
                        approved = SimpleNamespace(source=Path('synthetic.txt'), source_current=True,
                                                   text=doc.text, code=doc.code, commitment='test-copy',
                                                   mapping=doc.mapping)
                        store = Mock(spec=['load', 'approve'])
                        store.load.return_value = approved
                        route_mode = 'clipboard' if route == 'copy' else 'confirmSave'
                        steps = ([('approved', route), (route_mode, 'reviewVisible')] if route else
                                 [('approved', 'reviewVisible')])
                        steps.extend((('review', 'cancel'), ('approved', 'cancel')))
                        pending = iter(steps)

                        def send(page):
                            mode, action = next(pending)
                            self.assertEqual(mode, page['mode'])
                            if mode == 'review':
                                self.assertTrue(page['locate'])
                                self.assertEqual(value, focused(page))
                                self.assertNotIn(value, str(page['groups']))
                                status = ('직접 남긴 원문 1/1 · 전체 1/1' if language == 'ko' else
                                          'Originals left visible 1 of 1 · Overall 1 of 1')
                                self.assertEqual(status, page['status'])
                            return reply(page, action)

                        with patch('colvia.ui_language.ui_language', return_value=language), \
                                patch.object(chat, '_write') as write, patch.object(chat.exports, 'save') as save:
                            result = chat.use(approved, store, send, draft=doc)
                        self.assertIsNone(next(pending, None))
                        self.assertEqual({'status': 'approved', 'copy_id': 'test-copy'}, result)
                        store.approve.assert_not_called()
                        write.assert_not_called()
                        save.assert_not_called()

    def test_next_open_visits_manual_originals_last_in_the_special_session(self):
        source = ('🔎 Orchard sprig\nTender brief\nContact: desk@example.invalid\n'
                  'Production key: fixture9note\nLog fixture9note.\n'
                  'Participants: Tessa Valegrove\nInternal role: Long Horizon Reviewer\n'
                  'Database table: `sample_meeting.action_items`\n'
                  'Contract value: $125,000\nRatio: 47%\nService endpoint alpha-team-41')
        first = ('fixture9note', 'Tessa Valegrove', 'Long Horizon Reviewer',
                 'sample_meeting.action_items', '$125,000', '47%')
        for language in ('ko', 'en'):
            for special in (False, True):
                with self.subTest(language=language, special=special):
                    doc = Document(source, language, allow_disclosure=True)
                    doc.change('keep', *select(doc, 'Orchard sprig'), False)
                    doc.change('exclude', *select(doc, 'Tender brief'), False)
                    disclose_contact(doc)
                    doc.renew_code()
                    doc.focus = [0, 0]
                    if special:
                        expected = (*first, 'alpha-team-41', 'Orchard sprig',
                                    'Tender brief', 'desk@example.invalid')
                    else:
                        expected = (*first, 'Tender brief', 'alpha-team-41')
                    pages = []

                    def send(page):
                        self.assertEqual('review', page['mode'])
                        pages.append((focused(page), page['status']))
                        count = len(expected) + (1 if special else 2)
                        return reply(page, 'cancel' if len(pages) == count else 'nextOpen')

                    with patch('colvia.ui_language.ui_language', return_value=language):
                        self.assertFalse(editor.review(doc, send, chat.frame, revising=True, review_visible=special))
                    visits = pages if special else pages[1:]
                    self.assertEqual((*expected, first[0]), tuple(value for value, _ in visits))
                    total = len(expected)
                    for ordinal, (_, status) in enumerate(visits[:-1], 1):
                        overall = f'전체 {ordinal}/{total}' if language == 'ko' else f'Overall {ordinal} of {total}'
                        self.assertTrue(status.endswith(overall), status)
                    manual = '직접 남긴 원문' if language == 'ko' else 'Originals left visible'
                    manual_visits = [status for _, status in visits if manual in status]
                    self.assertEqual(3 if special else 0, len(manual_visits))
                    for ordinal, status in enumerate(manual_visits, 1):
                        within = f'{ordinal}/3' if language == 'ko' else f'{ordinal} of 3'
                        self.assertIn(f'{manual} {within}', status)
                    wrap = '처음으로 돌아왔습니다.' if language == 'ko' else 'Back to the start.'
                    self.assertTrue(visits[-1][1].startswith(wrap))
                    self.assertFalse(doc.dirty)

    def test_edit_undo_and_redo_refresh_the_originals_in_the_same_review(self):
        doc = Document('Orchard sprig', 'en')
        doc.change('keep', *select(doc, 'Orchard sprig'), False)
        doc.renew_code()
        steps = iter((('mask', True), ('undo', False), ('nextOpen', True),
                      ('redo', True), ('approve', False)))

        def send(page):
            self.assertEqual('review', page['mode'])
            action, visible = next(steps)
            self.assertEqual(visible, 'nextOpen' in dict(page['actions']))
            self.assertEqual(visible, 'Orchard sprig' in page['text'])
            if action == 'redo':
                self.assertIn('Originals left visible 1 of 1 · Overall 1 of 1', page['status'])
            return reply(page, action)

        self.assertTrue(editor.review(doc, send, chat.frame, revising=True, review_visible=True))
        self.assertIsNone(next(steps, None))

    def test_resume_keeps_the_special_cycle_without_replaying_the_selection(self):
        doc = Document('Orchard sprig', 'en')
        doc.change('keep', *select(doc, 'Orchard sprig'), False)
        doc.renew_code()
        steps = iter((('review', None), ('recover', 'resume'),
                      ('review', 'nextOpen'), ('review', 'cancel')))

        def send(page):
            mode, action = next(steps)
            self.assertEqual(mode, page['mode'])
            if action is None:
                self.assertEqual('Orchard sprig', focused(page))
                raise WindowInterrupted(WINDOW)
            if action == 'nextOpen':
                self.assertEqual('', focused(page))
            if action == 'cancel':
                self.assertEqual('Orchard sprig', focused(page))
                self.assertIn('Originals left visible 1 of 1 · Overall 1 of 1', page['status'])
            return reply(page, action)

        self.assertFalse(editor.review(doc, send, chat.frame, revising=True, review_visible=True))
        self.assertIsNone(next(steps, None))

    def test_business_marks_preserve_finance_and_do_not_duplicate_stronger_checks(self):
        source = ('🔎 Production key: fixture9note\nInternal role: fixture9note reviewer\n'
                  'Employee count: around 286 employees\nDatabase table: `sample_meeting.action_items`\n'
                  'Contract value: $125,000\nRatio: 47%\nHidden sprig\nSkipped sprig')
        for language, label in (('ko', '일괄 처리에서 뺀 원문'), ('en', 'Skipped in batch, still visible')):
            with self.subTest(language=language):
                doc = Document(source, language)
                doc.change('alias', *select(doc, 'Hidden sprig'), False)
                doc.change('exclude', *select(doc, 'Skipped sprig'), False)
                checks = ReviewChecks(doc)
                self.assertIn('fixture9note reviewer', [source[a:b] for a, b, _ in checks.indirect])
                marks, groups = editor.navigation(doc, checks)
                visible = {doc.text[slice(*indices(doc.text, a, b))]: kind for a, b, kind in marks}
                self.assertEqual('pending', visible['fixture9note'])
                self.assertNotIn('fixture9note reviewer', visible)
                self.assertEqual('business', visible['286 employees'])
                self.assertEqual('business', visible['sample_meeting.action_items'])
                self.assertEqual('amount', visible['$125,000'])
                self.assertEqual('ratio', visible['47%'])
                self.assertEqual('excepted', visible['Skipped sprig'])
                self.assertIn(label, checks.summary())
                alias, = doc.mapping
                self.assertEqual('alias', visible[alias])
                alias_group, = [group for group in groups if group[0].startswith(alias.rsplit('·', 1)[0][1:])]
                self.assertNotIn(label, str(alias_group))
                self.assertNotIn('Excluded', str(alias_group))
                self.assertNotIn('일괄 제외', str(alias_group))
                self.assertNotIn('Hidden sprig', str(groups))
                self.assertNotIn('fixture9note', str(groups))
