"""Copy checks must reflect the current body, including after a round trip."""
from types import SimpleNamespace
import unittest

from colvia.pseudonym_chat import _review_details
from colvia.pseudonym_copy_editor import navigation
from colvia.pseudonym_document import Document
from colvia.pseudonym_review_checks import ReviewChecks
import test_pseudonym_copy_editor as editor


class ReviewPriorities(unittest.TestCase):
    def test_key_in_prose_has_priority_without_becoming_a_new_automatic_edit(self):
        for lang, field in [('ko', '운영 키'), ('en', 'Production key')]:
            for value in ('demo4field5only', 't1e2s3t4range567', 'fixture9note'):
                for text in (f'{field}: {value}\n\nLog {value}.', f'Log {value}.\n\n{field}: {value}'):
                    doc = Document(text, lang, allow_disclosure=True)
                    before = doc.text, doc.edits
                    checks = ReviewChecks(doc)
                    urgent = {}
                    _, groups = navigation(doc, checks, urgent=urgent)
                    self.assertEqual(1, doc.text.count(value))
                    self.assertEqual(1, checks.counts['sensitive'])
                    self.assertEqual([0], list(urgent.values()))
                    self.assertNotIn(value, str(groups))
                    self.assertTrue(checks.summary().startswith('먼저 확인' if lang == 'ko' else 'Check first'))
                    self.assertEqual(before, (doc.text, doc.edits))

    def test_undo_keeps_the_original_category_and_count(self):
        for field, token in [('계약 금액', '35,000,000원'), ('Ownership share', '82%'),
                             ('Equity stake', '50%'), ('코드', 'Leaf')]:
            for lang in ('ko', 'en'):
                doc = Document('🌍 ' + field + ': ' + token, lang)
                initial = ReviewChecks(doc)
                for action in ('mask', 'alias'):
                    doc.change(action, *editor.select(doc, token), False)
                    doc.undo()
                    after = ReviewChecks(doc)
                    self.assertEqual(initial.indirect, after.indirect)
                    self.assertEqual(initial.summary(), after.summary())
                    doc.redo()
                    self.assertNotIn(token, doc.text)
                    doc.undo()

    def test_restriction_comes_first_in_both_export_routes(self):
        for lang, warning in [('ko','외부 공유 제한'), ('en','This document restricts')]:
            doc = Document('Do not distribute\n\nContract value: $125,000', lang)
            doc.change('mask', 0, 17, False)
            summary, _ = _review_details(doc, SimpleNamespace(text=doc.text, code=doc.code))
            self.assertTrue(summary.startswith(warning))
            self.assertNotIn('Do not distribute', summary)

    def test_keep_preview_is_explicit_local_and_cancellable(self):
        for lang in ('ko', 'en'):
            doc = Document('Blueleaf\nBlueleaf', lang, allow_disclosure=True)
            doc.focus = editor.select(doc, 'Blueleaf')
            _, pages = editor.LocalEditorTests().exercise(doc, [
                ('review','alias'), ('batch','applyAll'), ('review','keep'), ('batch','reset'),
                ('batch','applyAll'), ('confirmKeep','back'), ('batch','cancel'), ('review','approve')])
            self.assertIn('Blueleaf', pages[3]['text'])
            self.assertIn('Blueleaf', pages[5]['text'])
            self.assertNotIn('Blueleaf', pages[5]['title'])
            self.assertNotIn('Blueleaf', str(pages[-1]['groups']))
            self.assertEqual(pages[2]['text'], doc.text)

    def test_brief_local_hints_exclude_hidden_names_and_credentials(self):
        text = 'Bank: Example Bank\nProduction key: fixture9note\nLog fixture9note.'
        doc = Document(text, 'en', allow_disclosure=True)
        _, groups = navigation(doc)
        self.assertIn('Example Ba', str(groups))
        self.assertNotIn('fixture9note', str(groups))
        doc.change('mask', *editor.select(doc, 'Example Bank'), False)
        self.assertNotIn('Example Ba', str(navigation(doc)[1]))

    def test_one_alias_or_mask_keeps_other_name_in_first_group(self):
        from test_r13_english_names import MEETING
        for language in ('ko', 'en'):
            for action in ('alias', 'mask'):
                doc = Document.extract(MEETING.encode(), '.md', language, allow_disclosure=True)
                name = 'Tessa Valegrove'
                first = ReviewChecks(doc)
                self.assertEqual(5, first.name_count)
                doc.change(action, *editor.select(doc, name), False)
                checks = ReviewChecks(doc)
                self.assertEqual(4, checks.name_count)
                self.assertEqual(4, len(checks.pending))
                self.assertEqual(1, doc.text.count(name))
                urgent = {}
                _, groups = navigation(doc, checks, urgent=urgent)
                self.assertEqual(4, len(urgent))
                self.assertNotIn('Tessa', str(groups))
                self.assertIn('4곳' if language == 'ko' else 'secrets 4', checks.summary())
                doc.undo()
                self.assertEqual(first.summary(), ReviewChecks(doc).summary())
