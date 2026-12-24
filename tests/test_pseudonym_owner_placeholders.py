"""Local masking prompts keep example text out of the approved input."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.presentation import failure
from colvia.pseudonym_owner_selection import _manual_search
from colvia.pseudonym_review_session import screen
from colvia.pseudonym_review_window import WINDOW_ERROR, local_window


class PseudonymOwnerPlaceholders(unittest.TestCase):
    def test_search_example_is_empty_until_entered(self):
        driver = Mock()
        decide = Mock(return_value=[1, ''])
        _manual_search(driver, set(), decide)
        driver.find.assert_not_called()
        review = decide.call_args.args[0]['review']
        self.assertEqual(review['input'], '')
        self.assertEqual(review['placeholder'], '예: internal.example')

    def test_location_example_is_separate_from_existing_selection(self):
        driver = Mock()
        driver.find.return_value = [SimpleNamespace(start=0, end=1, location='1쪽', passage='A')]
        decide = Mock(side_effect=[[1, 'A'], 1, [0, ''], 0])
        selected = {(0, 1)}
        _manual_search(driver, selected, decide)
        review = decide.call_args_list[2].args[0]['review']
        self.assertEqual(review['input'], '1')
        self.assertEqual(review['placeholder'], '예: 1')
        self.assertEqual(selected, {(0, 1)})


class PseudonymReviewWindowTests(unittest.TestCase):
    def test_unexpected_eof_is_a_window_failure(self):
        command = [sys.executable, "-c", "import sys; sys.stdin.readline(); sys.exit(1)"]
        frame = screen("가명 사본", "검토할 합성 사본")
        with patch("colvia.pseudonym_review_window._launch", return_value=(command, None)):
            with local_window() as decide:
                with self.assertRaisesRegex(RecordError, WINDOW_ERROR):
                    decide(frame)
        self.assertIn("검토 창의 응답을 받지 못했습니다", failure(WINDOW_ERROR))

    def test_explicit_close_remains_a_cancel(self):
        child = (
            "import json, sys; sys.stdin.readline(); "
            "print(json.dumps(dict(action='cancel', values=[], selected=[])))"
        )
        command = [sys.executable, "-c", child]
        frame = screen("가명 사본", "검토할 합성 사본")
        with patch("colvia.pseudonym_review_window._launch", return_value=(command, None)):
            with local_window() as decide:
                self.assertEqual(decide(frame), {"action": "cancel", "values": [], "selected": []})
