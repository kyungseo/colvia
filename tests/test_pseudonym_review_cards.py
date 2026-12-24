"""Regression for owner-local review cards and applied mask rows."""

import unittest

from unittest.mock import patch

from colvia.pseudonym_review_cards import card_pages, display_cards, source_sections, title
from colvia.pseudonym_review_session import Review, encode_review_positions


class ReviewCardsTests(unittest.TestCase):
    def test_display_metadata_never_changes_copy(self):
        original = "contact = confidential\n\n" + "requirements and terms " * 50
        start = original.index("confidential")
        end = start + len("confidential")
        boundary = original.index("requirements")
        approved = original[:start] + '〔가림〕' + original[end:]
        pages = tuple(card_pages(approved, ((0, 'slide', 1), (boundary, 'slide', 2)),
                                 ((start, end),), budget=80))
        cards = tuple(card for page in pages for card in page)
        self.assertEqual(''.join(body for _, body in cards), approved)
        self.assertEqual(len({label for label, _ in cards}), len(cards))
        self.assertGreater(len(pages), 3)

    def test_slide_header_is_hidden_only_in_the_window(self):
        generated = '슬라이드 1\n'
        authored = '슬라이드 1\nSource requirement.\n'
        preview = generated + authored
        sections = ((0, 'slide', 1),)
        for language, caption in (('ko', '슬라이드 1'), ('en', 'Slide 1')):
            with self.subTest(language=language), patch(
                    'colvia.ui_language.language_status', return_value={'language': language}):
                cards = next(card_pages(preview, sections, (), budget=100))
                self.assertEqual(cards, ((caption, preview),))
                self.assertEqual(display_cards(cards, sections), ((caption, authored),))
                self.assertEqual(''.join(body for _, body in cards), preview)
                self.assertEqual(display_cards(((caption, '〔가림〕\n' + authored),), sections),
                                 ((caption, '〔가림〕\n' + authored),))
                non_slide = ((title('paragraph', 1), authored),)
                self.assertEqual(display_cards(non_slide, ((0, 'paragraph', 1),)), non_slide)

    def test_csv_lone_carriage_return_offsets(self):
        content = (('Field,Note\r' + 'item,ordinary\r' * 42).encode())
        review = Review(content, '.csv', {}, None, None, scope='result.md', editable_names=True)
        starts = source_sections(review.driver)
        self.assertEqual([row for _, _, row in starts], [1, 21, 41])
        preview, _, parts = review._preview()
        self.assertEqual(preview, ''.join(parts))

    def test_applied_mask_remains_listed_after_reopening(self):
        content = b'Private: internal.example\nPublic: internal.example\n'
        review = Review(content, '.txt', {}, None, None, scope='result.md', editable_names=True)
        span = review._find_phrase('internal.example')[0]
        stored = encode_review_positions(review.driver.document.source, (span,))
        frames = []

        def dismiss(frame):
            frames.append(frame)
            return {'action': 'discard', 'values': [], 'selected': []}

        resumed = Review(content, '.txt', {}, stored, dismiss, scope='result.md', editable_names=True)
        self.assertEqual(resumed.find(), 'back')
        panels = frames[0]['editor']['panels']
        self.assertIn('Private: internal.example', panels[1][1][0][0])
        self.assertNotIn('Public: internal.example', panels[1][1][0][0])
        self.assertEqual(resumed.positions, {span})
        self.assertEqual(resumed.driver.preview(resumed.positions).count('internal.example'), 1)
