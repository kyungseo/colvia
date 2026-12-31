"""A retained ordinary review is readable even when it belongs to another workspace."""
import unittest
from unittest.mock import patch
from uuid import uuid4

from colvia.codec import RecordError
from colvia.presentation import human
from colvia.work import WorkService
from colvia.workspace import LocalWorkspace
from test_foundation_work import WorkFixture


class HistoricalReviewTests(WorkFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.start()
        (self.root / 'report.md').write_text('retained')
        self.submission = self.submit()
        workspace = LocalWorkspace(self.store, self.root, str(uuid4()), locator_reader=lambda: self.locator)
        self.other = WorkService(self.store, workspace)

    def test_different_workspace_is_read_only_even_with_identical_bytes(self):
        before = self.store.root().ref
        for language, clue in (('ko', '새 Work'), ('en', 'new Work')):
            with self.subTest(language=language), patch('colvia.ui_language.ui_preference', return_value=language):
                for read in (self.other.review, self.other.view):
                    shown = read('report')
                    self.assertEqual('wrong-workspace', shown['current_unavailable'])
                    self.assertIsNone(shown['current_matches'])
                    self.assertNotIn('question', shown)
                    self.assertIn(clue, shown['review_guidance'])
                    self.assertIn(shown['review_guidance'], human(shown))
                self.assertIn('question', self.service.review('report'))
                self.assertEqual('retained', self.other.result_content('report', 'report.md')['after']['text'])
        for action in (self.other.accept, self.other.revise):
            with self.assertRaisesRegex(RecordError, 'wrong-workspace'):
                action(operation='different', work='report', receipt=self.submission['receipt'], statement='test')
        self.assertEqual(before, self.store.root().ref)

    def test_changed_unavailable_and_completed_are_distinct(self):
        path = self.root / 'report.md'
        path.write_text('different')
        changed = self.service.review('report')
        self.assertIs(changed['current_matches'], False)
        self.assertNotIn('review_guidance', changed)
        path.unlink()
        path.mkdir()
        unavailable = self.service.review('report')
        self.assertIsNone(unavailable['current_matches'])
        self.assertNotEqual('wrong-workspace', unavailable['current_unavailable'])
        self.assertNotIn('review_guidance', unavailable)
        path.rmdir()
        path.write_text('retained')
        self.service.accept(operation='accept', work='report', receipt=self.submission['receipt'], statement='yes')
        self.assertNotIn('review_guidance', self.other.view('report'))
