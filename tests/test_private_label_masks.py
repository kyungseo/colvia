"""Exact masks for synthetic, labeled IDs and provider tokens."""
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.pseudonym_detection import definite_copy_values
from colvia.pseudonym_document import Document
from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_review_session import review_new_copy

from test_pseudonym_approved_copy import confirm
from test_pseudonym_table import workbook


GOOGLE = 'AIza' + '0' * 33 + '_-'
SLACK_BOT = 'xoxb-' + '0' * 12 + '-' + 'Zz0' * 6
SLACK_USER = 'xoxp-' + ('0' * 11 + '-') * 3 + 'Qq9' * 8

CASES = (
    ('ko', '여권 번호（“{}”）', 'Z000Q0000', 'number'),
    ('en', '**Passport No.:** `{}`.', 'ZZ00000000', 'number'),
    ('ko', '운전 면허증 번호：{}', '99-99-000000-99', 'number'),
    ('en', "Driver’s licence number: '{}'.", 'Q000000000', 'number'),
    ('ko', '사회 보장 번호: {}', '000 00 4321', 'number'),
    ('en', 'Social Security Number: {}.', '000004321', 'number'),
    ('en', '| SSN | {} |', '000-00-3141', 'number'),
    ('ko', '구글 키 {}를 별도로 관리.', GOOGLE, 'secret'),
    ('en', 'Slack bot: __{}__', SLACK_BOT, 'secret'),
    ('en', 'Slack user ({})', SLACK_USER, 'secret'),
)


class PrivateLabelMaskTests(unittest.TestCase):
    def test_chat_masks_only_the_value_and_offers_no_restore_or_disclosure(self):
        for language, template, value, kind in CASES:
            with self.subTest(language=language, template=template):
                source = template.format(value)
                copy = Document(source, language, kind='md', allow_disclosure=True)
                start = source.index(value)
                end = start + len(value)
                hit = copy.detections[(start, end)]
                self.assertEqual(hit.kind, kind)
                self.assertTrue(hit.locked)
                self.assertFalse(hit.uncertain)
                self.assertFalse(hit.reversible)
                self.assertEqual(copy.text, template.format(copy.mask))
                self.assertEqual(copy.masked_values(), (value,))
                self.assertEqual(copy.mapping, {})
                self.assertFalse(copy.can_disclose_range(start, end))

    def test_new_protected_work_masks_and_replays_but_existing_copies_keep_their_bytes(self):
        for language, template, value, _ in CASES:
            with (self.subTest(language=language, template=template),
                  patch('colvia.ui_language.ui_language', return_value=language)):
                source = template.format(value)
                encoded = source.encode()
                args = ('demo', 'result.md', encoded, '.md', {})
                mask = '〔가림〕' if language == 'ko' else '〔Masked〕'
                fresh = review_new_copy(*args, None, window=confirm)
                start = source.index(value)
                self.assertEqual(fresh.offsets, ((start, start + len(value)),))
                self.assertEqual(fresh.preview, template.format(mask))

                approved = encode_review_positions(fresh.document, fresh.offsets)
                replay = review_new_copy(*args, approved, window=confirm)
                self.assertEqual(replay.offsets, fresh.offsets)
                self.assertEqual(replay.preview.encode(), fresh.preview.encode())

                existing = review_new_copy(*args, None, window=confirm, reused=True)
                self.assertEqual(existing.preview.encode(), encoded)
                self.assertEqual(existing.offsets, ())
                saved_draft = encode_review_positions(existing.document, existing.offsets)
                resumed = review_new_copy(*args, saved_draft, window=confirm)
                self.assertEqual(resumed.preview.encode(), encoded)
                self.assertEqual(resumed.offsets, ())

    def test_personnel_columns_mask_only_matching_ids_in_chat_and_new_work(self):
        rosters = (
            ('ko', ('여권 번호', '운전 면허증 번호', '사회 보장 번호'),
             ('Z000Q0000', '99-99-000000-99', '000 00 4321')),
            ('en', ('Passport No.', 'Driver’s licence number', 'SSN'),
             ('ZZ00000000', 'Q000000000', '000-00-3141')),
        )
        for language, headings, numbers in rosters:
            heading = ('Item', *headings)
            reference = 'ZY00000001'
            malformed = ('2026-12-31', 'A000002.xlsx', '000004321.1')
            rows = (heading, (reference, *numbers), ('2', *malformed))
            csv = '\n'.join(','.join(row) for row in rows).encode()
            marked_headings = tuple('**' + name + '**' for name in heading)
            marked_values = tuple('`' + number + '`' for number in numbers)
            markdown = '\n'.join('| ' + ' | '.join(row) + ' |' for row in
                                 (marked_headings, ('---',) * 4, (reference, *marked_values), rows[2])).encode()
            for suffix, source in (('.csv', csv), ('.xlsx', workbook(rows)), ('.md', markdown)):
                with (self.subTest(language=language, suffix=suffix),
                      patch('colvia.ui_language.ui_language', return_value=language)):
                    chat = Document.extract(source, suffix, language, allow_disclosure=True)
                    expected = chat.original
                    for number in numbers:
                        start = chat.original.index(number)
                        end = start + len(number)
                        hit = chat.detections[(start, end)]
                        self.assertEqual((hit.kind, hit.rule), ('number', 'identity-number'))
                        self.assertTrue(hit.locked)
                        self.assertFalse(hit.reversible or hit.uncertain or hit.bulk_allowed)
                        self.assertFalse(chat.can_disclose_range(start, end))
                        expected = expected.replace(number, chat.mask)
                    self.assertEqual(chat.text, expected)
                    self.assertEqual(chat.masked_values(), numbers)

                    args = ('demo', 'result.md', source, suffix, {})
                    fresh = review_new_copy(*args, None, window=confirm)
                    expected = fresh.document
                    offsets = []
                    for number in numbers:
                        start = fresh.document.index(number)
                        offsets.append((start, start + len(number)))
                        expected = expected.replace(number, chat.mask)
                    self.assertEqual(fresh.offsets, tuple(offsets))
                    self.assertEqual(fresh.preview, expected)
                    for public in (reference, *malformed):
                        self.assertIn(public, fresh.preview)

                    selected = encode_review_positions(fresh.document, fresh.offsets)
                    replay = review_new_copy(*args, selected, window=confirm)
                    self.assertEqual((replay.offsets, replay.preview), (fresh.offsets, fresh.preview))
                    earlier = review_new_copy(*args, None, window=confirm, reused=True)
                    saved = encode_review_positions(earlier.document, earlier.offsets)
                    draft = review_new_copy(*args, saved, window=confirm)
                    self.assertEqual((earlier.offsets, draft.offsets), ((), ()))
                    self.assertEqual(earlier.preview.encode(), draft.preview.encode())
                    for number in numbers:
                        self.assertIn(number, draft.preview)

    def test_masked_registered_value_is_unsafe_in_a_work_result(self):
        value = 'Z000Q0000'
        label = 'Person A'
        source = f'Passport number: {value}\nReference: {value}'.encode()
        names = {label: value}
        result = review_new_copy('demo', 'result.md', source, '.txt', names, None, window=confirm)
        self.assertEqual(len(result.offsets), 2)
        self.assertNotIn(value, result.preview)
        self.assertNotIn(label, result.preview)
        approved = encode_review_positions(result.document, result.offsets)
        replay = render_review(source, '.txt', names, approved, manual_review=True,
                               owner_confirm=lambda _: (result.offsets, result.preview))
        self.assertEqual(replay.prepare(), result.preview)
        self.assertFalse(replay.safe_for_result(label))
        with self.assertRaises(RecordError):
            replay.restore(label)

    def test_confirmed_id_spelling_is_also_masked_elsewhere(self):
        value = 'ZZ00000000'
        source = f'Reference: {value}\nPassport number: {value}'
        copy = Document(source, 'en', kind='txt')
        self.assertEqual(copy.text, source.replace(value, copy.mask))
        result = review_new_copy('demo', 'result.md', source.encode(), '.txt', {}, None, window=confirm)
        self.assertNotIn(value, result.preview)
        self.assertEqual(len(result.offsets), 2)

    def test_ordinary_renderer_keeps_unselected_labels_and_tokens(self):
        samples = '\n'.join(template.format(value) for _, template, value, _ in CASES)
        original = 'Fixture Workshop\n' + samples
        with patch('colvia.ui_language.ui_language', return_value='en'):
            ordinary = render_review(original.encode(), '.md', {'Organization A': 'Fixture Workshop'},
                                     None, manual_review=False)
        self.assertEqual(ordinary.prepare().split('\n', 1)[1], samples)

    def test_reference_numbers_versions_and_token_prefixes_are_not_default_masks(self):
        unchanged = (
            '문서 코드: Z000Q0000',
            'Reference: 000-00-3141',
            '면허번호: 99-99-000000-99',
            'Passport number: 2026-12-31',
            'Passport No.: use the current document',
            'Driver license number: A000002.xlsx',
            'SSN: 000-00-31410',
            'SSN: 000004321.1',
            'SSN: 9 digits',
            '사회보장번호: 제출할 때 입력',
            'Google API key prefix: AIza…',
            'Slack bot prefix: xoxb-',
            'Settings example: xoxb-000000000000-sample',
            'Build identifier: build-' + GOOGLE,
            'Overlong key: ' + GOOGLE + '0',
            'Overlong bot token: ' + SLACK_BOT + '-0',
        )
        for source in unchanged:
            with self.subTest(source=source):
                self.assertFalse(list(definite_copy_values(source)))
                copy = Document(source, 'en', kind='md')
                self.assertFalse(any(hit.locked and not hit.uncertain and hit.rule in ('identity-number', 'token')
                                     for hit in copy.detections.values()))
