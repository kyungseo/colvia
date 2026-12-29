"""Owner-local recommendations leave protected replay and legacy checks intact."""

from contextlib import contextmanager
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from colvia.pseudonym_detection import detect
from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_limits import NAMES_COUNT
from colvia.pseudonym_review_session import Review, review_existing_copy
from test_pseudonym_document_structure import cell, paragraph, row, table, word
from test_pseudonym_table import workbook


SAMPLE = ('# Synthetic settings\nContact: owner@example.invalid\n'
          'First endpoint: 203.0.113.44\nSecond endpoint: 198.51.100.23\n'
          'Private domain: api.example.internal\nResource: vpc-0123abcd\n'
          'Oracle Database 19c 19.0.0.0\n')


class WorkRecommendationTests(TestCase):
    def setUp(self):
        locale = patch('colvia.ui_language.language_status', return_value={'language': 'en'})
        locale.start()
        self.addCleanup(locale.stop)

    def review(self, source=SAMPLE.encode(), fmt='.md', ask=None, names=None, stored=None):
        return Review(source, fmt, names or {}, stored, ask, scope='notes.md', editable_names=True)

    def journey(self, steps):
        pending = iter(steps)

        def interact(frame):
            heading, action, selected, assertion = next(pending)
            self.assertEqual(frame['heading'], heading)
            self.assertIn(action, dict(frame['actions']))
            if assertion is not None:
                assertion(frame)
            return {'action': action, 'selected': selected}

        return interact

    def test_select_type_select_all_exclude_one_and_undo(self):
        preview, groups, locations = ('Pseudonym copy preview', 'Suggested mask types',
                                       'Review suggested mask locations')

        def original(frame):
            self.assertIn('Unreviewed mask suggestions: 4 · Locations kept as original: 0', frame['below'])
            self.assertIn('Contact: 〔Masked〕', frame['body'])
            self.assertIn('203.0.113.44', frame['body'])
            self.assertIn('19.0.0.0', frame['body'])

        def types(frame):
            self.assertIn('IP · 2 locations', [row[0] for row in frame['rows']])

        def ordered_locations(frame):
            self.assertEqual([row[1] for row in frame['rows']], [True, True])
            self.assertIn('Section 1 · Copy line 3, column 17', frame['rows'][0][0])
            self.assertIn('⟦198.51.100.23⟧', frame['rows'][1][0])

        def applied(frame):
            self.assertIn('Unreviewed mask suggestions: 2 · Locations kept as original: 1', frame['below'])
            self.assertNotIn('203.0.113.44', frame['body'])
            self.assertIn('198.51.100.23', frame['body'])

        response = self.journey([
            (preview, 'suggestions', [], original),
            (groups, 'apply', [True, False, False], types),
            (locations, 'all', [False, False], None),
            (locations, 'apply', [True, False], ordered_locations),
            (preview, 'undo', [], applied),
            (preview, 'suggestions', [], original),
            (groups, 'all-types', [False, False, False], None),
            (locations, 'all', [False]*4, None),
            (locations, 'discard', [], None),
            (preview, 'accept', [], original),
        ])
        approved = self.review(ask=response).finish()
        self.assertEqual(approved.offsets, ())
        self.assertEqual(approved.preview, SAMPLE.replace('owner@example.invalid', '〔Masked〕'))

    def test_bulk_choices_survive_pages_and_individual_exclusions(self):
        source = ''.join(f'Endpoint: 203.0.113.{n}\n' for n in range(1, 17)).encode()
        preview, locations = 'Pseudonym copy preview', 'Review suggested mask locations'

        def counts(frame):
            self.assertIn('Unreviewed mask suggestions: 0 · Locations kept as original: 1', frame['below'])
            self.assertIn('Endpoint: 203.0.113.16\n', frame['body'])

        reply = self.journey([
            (preview, 'suggestions', [], None),
            (locations, 'all', [False]*14, None),
            (locations, 'next', [True]*14, None),
            (locations, 'apply', [True, False], None),
            (preview, 'accept', [], counts),
        ])
        approved = self.review(source, '.txt', ask=reply).finish()
        self.assertEqual(len(approved.offsets), 15)
        self.assertEqual(approved.preview.count('〔Masked〕'), 15)

    def test_applying_partial_page_does_not_mark_unvisited_locations_as_kept(self):
        source = ''.join(f'Endpoint: 203.0.113.{n}\n' for n in range(1, 17)).encode()
        preview, locations = 'Pseudonym copy preview', 'Review suggested mask locations'

        def counts(frame):
            self.assertIn('Unreviewed mask suggestions: 2 · Locations kept as original: 13', frame['below'])

        reply = self.journey([
            (preview, 'suggestions', [], None),
            (locations, 'apply', [True] + [False]*13, None),
            (preview, 'accept', [], counts),
        ])
        approved = self.review(source, '.txt', ask=reply).finish()
        self.assertEqual(approved.preview.count('〔Masked〕'), 1)

    def test_bulk_ip_type_extends_past_the_chat_alias_limit(self):
        source = ''.join(f'Endpoint: {prefix}.{index}\n' for prefix in ('203.0.113','198.51.100')
                         for index in range(1,136))
        initial = detect(source, language='en', kind='txt')
        classified = detect(source, language='en', kind='txt', limit_aliases=False)
        self.assertEqual(initial[:NAMES_COUNT], classified[:NAMES_COUNT])
        self.assertEqual({item.kind for item in initial[NAMES_COUNT:]}, {'mask'})
        self.assertEqual({item.kind for item in classified}, {'ip'})

        preview, locations = 'Pseudonym copy preview', 'Review suggested mask locations'
        reply = self.journey([
            (preview, 'suggestions', [], None),
            (locations, 'all', [False]*14, None),
            (locations, 'apply', [True]*14, None),
            (preview, 'accept', [], None),
        ])
        approved = self.review(source.encode(), '.txt', ask=reply).finish()
        self.assertEqual(len(approved.offsets), 270)
        self.assertEqual(approved.preview, 'Endpoint: 〔Masked〕\n'*270)

    def test_kept_only_changes_are_undoable(self):
        source = b'Endpoint: 203.0.113.44\n'
        preview, locations = 'Pseudonym copy preview', 'Review suggested mask locations'

        def counts(kept):
            def check(frame):
                self.assertIn(f'Locations kept as original: {kept}', frame['below'])
                self.assertEqual(frame['body'].encode(), source)
            return check

        reply = self.journey([
            (preview, 'suggestions', [], counts(0)),
            (locations, 'none', [False], None),
            (locations, 'apply', [False], None),
            (preview, 'undo', [], counts(1)),
            (preview, 'accept', [], counts(0)),
        ])
        self.assertFalse(self.review(source, '.txt', ask=reply).finish().offsets)

    def test_saved_offsets_and_existing_review_replay_without_automatic_new_masks(self):
        originals = {'Vendor A': 'Birch Store'}
        source = b'Company: Birch Store\nEndpoint: 203.0.113.44\nReference: Keep original.\n'
        first = self.review(source, '.txt', names=originals)
        old_body = first.driver.document.source
        manual = old_body.index('Keep original')
        saved = ((manual, manual + len('Keep original')),)
        old_preview = first.driver.preview(saved)
        stored = encode_review_positions(old_body, saved)
        driver = render_review(source, '.txt', originals, stored, manual_review=True,
                               preview_sha256=sha256(old_preview.encode()).hexdigest())

        @contextmanager
        def window():
            def approve(frame):
                self.assertIn('Suggested masks (1)', dict(frame['actions']).values())
                self.assertIn('Company: Vendor A', frame['body'])
                self.assertNotIn('Birch Store', frame['body'])
                return {'action': 'accept'}
            yield approve

        self.assertEqual(review_existing_copy(driver, target='notes.md', encoded_positions=stored,
                                             window=window), (saved, old_preview))
        self.assertEqual(driver.preview(saved), old_preview)

    def test_coordinates_in_quoted_csv_word_table_and_workbook(self):
        csv = 'Group,Detail\r\nDemo,"🙂 ""quoted"" api.example.internal"\r\n'.encode()
        docx = word(paragraph('Endpoint inventory') + table(
            row(cell('Server'), cell('Contact')),
            row(cell('203.0.113.44'), cell('owner@example.invalid'))))
        for fmt, source, value, address in (
                ('.csv', csv, 'api.example.internal', 'CSV row 2, column 2'),
                ('.docx', docx, '203.0.113.44', 'Table 1 · Copy line 3, column 3'),
                ('.xlsx', workbook([('Type', 'Endpoint'), ('Backup', '203.0.113.44')]),
                 '203.0.113.44', 'List · B2')):
            with self.subTest(fmt=fmt):
                review = self.review(source, fmt)
                items, locations = review._recommendation_catalogue()
                hit, = items
                match = review._recommendation_location(hit, locations)
                self.assertEqual(match.location, address)
                self.assertEqual(review.driver.document.source[hit.start:hit.end], value)
                expected = review.driver.preview().replace(value, '〔Masked〕')
                self.assertEqual(review.driver.preview([hit.span]), expected)
