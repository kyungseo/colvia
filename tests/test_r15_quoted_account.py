"""Synthetic cases for quoted account numbers and paired database fields."""
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from colvia.pseudonym_detection import definite_copy_values
from colvia.pseudonym_document import Document
from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_review_session import review_new_copy
from test_pseudonym_approved_copy import confirm


NUMBER = '000-1234-5678-90'
ANOTHER = '000-910042-88104'


class GroupedAccountTests(TestCase):
    def test_chat_locks_the_value_and_repeats_in_both_locales(self):
        fields = ('account {}', 'account: `{}`', 'account no. ``{}``', 'Account number: "{}"',
                  "account number '{}'", 'account number “{}”', 'account number ‘{}’')
        for ui_language in ('ko', 'en'):
            for value in (NUMBER, ANOTHER):
                for field in fields:
                    source = f'The refund used {field.format(value)}.\nReference: {value}.'
                    with self.subTest(ui_language=ui_language, field=field, value=value):
                        doc = Document(source, ui_language, kind='md', allow_disclosure=True)
                        self.assertEqual(doc.text, source.replace(value, doc.mask))
                        found = [((start, end), hit) for (start, end), hit in doc.detections.items()
                                 if source[start:end] == value]
                        self.assertEqual(len(found), 2)
                        for (start, end), hit in found:
                            self.assertEqual(hit.kind, 'number')
                            self.assertTrue(hit.locked)
                            self.assertFalse(hit.reversible)
                            self.assertFalse(doc.can_disclose_range(start, end))
                        self.assertEqual(doc.mapping, {})

    def test_ambiguous_shapes_and_contexts_do_not_enter_the_new_work_default(self):
        values = ('`000-1234-5678-90`', 'identifier `000-1234-5678-90`',
                  'service account `000-1234-5678-90`', 'AWS account 000-1234-5678-90',
                  'database account “000-1234-5678-90”', 'account `000-12-56`',
                  'account `2026-12-28-01`', 'account 28-12-2026', 'account 900101-1000000',
                  'account "202-555-0124"', 'account 010-0000-0000',
                  'account `000-1234-5678-90', 'account “000-1234-5678-90"',
                  'account 000-1234-5678-90-01-99', 'account 000-1234-5678-90.csv',
                  'account `000-1234-5678-90`/24', 'account 000-1234-5678-90a',
                  'account 000-1234-5678-90 ext. 17', 'account 000-1234-5678-90 KRW',
                  'username: account `000-1234-5678-90`')
        for source in values:
            with self.subTest(source=source):
                self.assertFalse(tuple(definite_copy_values(source)))

    def test_new_work_seals_the_mask_and_old_approval_replays_without_it(self):
        source = (f'The refund used account `{NUMBER}`.\nReference: {NUMBER}.\n'
                  f'Returned to account number “{ANOTHER}”.\nReference: {ANOTHER}.').encode()
        for reused in (False, True):
            with self.subTest(reused=reused), patch('colvia.ui_language.ui_language', return_value='en'):
                grant = review_new_copy('demo', 'result.md', source, '.md', {}, None, window=confirm, reused=reused)
                self.assertEqual(NUMBER in grant.preview, reused)
                self.assertEqual(ANOTHER in grant.preview, reused)
                if not reused:
                    self.assertEqual(grant.preview.count('〔Masked〕'), 4)
                stored = encode_review_positions(grant.document, grant.offsets)
                prior_sha = sha256(grant.preview.encode()).hexdigest()
                replay = render_review(source, '.md', {}, stored, manual_review=True, preview_sha256=prior_sha,
                                       owner_confirm=lambda _: (grant.offsets, grant.preview))
                projection = replay.prepare()
                self.assertEqual(sha256(projection.encode()).hexdigest(), prior_sha)
                self.assertEqual(replay.safe_for_result(NUMBER), reused)
                self.assertEqual(replay.safe_for_result(ANOTHER), reused)


class DatabaseSchemaPairTests(TestCase):
    def test_database_and_production_schema_keep_their_categories(self):
        for label in ('Database / production schema', '데이터베이스명 / 운영 스키마'):
            for ui_language in ('ko', 'en'):
                source = f'{label}: demo_core / demo_app'
                with self.subTest(label=label, ui_language=ui_language):
                    doc = Document(source, ui_language, kind='md')
                    self.assertEqual([(source[h.start:h.end], h.kind, h.reversible)
                                      for h in doc.detections.values()],
                                     [('demo_core', 'database', True), ('demo_app', 'schema', True)])
        source = 'Database / staging schema: demo_core / demo_app'
        doc = Document(source, 'en', kind='md')
        self.assertNotIn('database', {h.kind for h in doc.detections.values()})
