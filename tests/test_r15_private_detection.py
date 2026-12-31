"""Synthetic R15 review regressions through text, Word and Work approval."""
from collections import Counter
from hashlib import sha256
import unittest
from unittest.mock import patch

from colvia.pseudonym_detection import detect
from colvia.codec import RecordError
from colvia.pseudonym_document import Document
from colvia.pseudonym_intake import encode_review_positions, render_review, review_positions
from colvia.pseudonym_name_clues import english_name_clues
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_review_session import Review, review_new_copy
from colvia.pseudonym_work_recommendations import suggested_names

import test_pseudonym_approved_copy as work_fixture
from test_pseudonym_document_structure import paragraph, word


KO_LABELS = (
    '비밀번호', '비밀 번호', '비번', '패스워드', '패스 워드', '암호', '인증정보', '인증 값', '인증 키',
    '인증 토큰', '자격 증명', '클라이언트 시크릿', '클라이언트 비밀 키', '서비스 시크릿', '서명 키', '접근 키',
    '암호화 키', 'API 인증 정보',
)
EN_LABELS = (
    'Password', 'Passphrase', 'API credential', 'API credentials', 'API key', 'API token',
    'authentication credential', 'access credential', 'login credential', 'client secret',
    'service credential', 'database password', 'DB password', 'application secret', 'production API key',
    'signing key', 'private key', 'encryption key',
)
ACCOUNT = '000-910042-88104'
OTHER_ACCOUNT = '000-482-991042'
SECRET = 'FixtureOnly_9271!'


class PrivateCopyDetectionTests(unittest.TestCase):
    def test_thirty_six_labeled_credentials_mask_exactly_and_cannot_restore(self):
        for language, labels, marker in (('ko', KO_LABELS, '〔가림〕'), ('en', EN_LABELS, '〔Masked〕')):
            for i, label in enumerate(labels):
                value = f'FixtureOnly_{i:03}!'
                for template in ('{}({})', '{}: {}', '**{}:** `{}`'):
                    source = template.format(label, value)
                    with self.subTest(language=language, label=label, source=source):
                        copy = Document(source, language, kind='md', allow_disclosure=True)
                        self.assertEqual(copy.text, template.format(label, marker))
                        self.assertEqual(copy.masked_values(), (value,))
                        self.assertEqual(copy.mapping, {})
                        self.assertTrue(copy.is_protected_range(source.index(value), source.index(value)+len(value)))
                        self.assertFalse(copy.can_disclose_range(source.index(value), source.index(value)+len(value)))

    def test_bank_matches_repeat_and_preserves_date_release_and_account_prose(self):
        source = (
            f'Bank and account (bid guarantee and settlement): Fir Bark Bank, Joint, {ACCOUNT}\n'
            f'은행: 본점, {OTHER_ACCOUNT}\n'
            f'Reference {ACCOUNT}\n'
            'Bank release 2026-12-28-01.\n'
            'Bank account: version 2026-12-28-01.\n'
            'Bid price. Database account (read only). test accounts (two per role).\n'
            'Accounts: Run the production OS. AWS Seoul Region account (AWS account guidance).\n'
            'Account (Fir Bark Bank).'
        )
        copy = Document(source, 'en', kind='txt', allow_disclosure=True)
        self.assertEqual(copy.text, source.replace(ACCOUNT, copy.mask).replace(OTHER_ACCOUNT, copy.mask))
        self.assertEqual(Counter(copy.masked_values()), Counter((ACCOUNT, OTHER_ACCOUNT)))
        logins = 'Account (svc_web, UID 1005). Accounts (admin, editor and viewer).'
        findings = detect(logins, kind='txt')
        self.assertEqual([(logins[h.start:h.end], h.kind) for h in findings],
                         [('svc_web', 'account'), ('1005', 'number'), ('admin', 'account')])

    def test_credentials_keep_policy_and_web_addresses_as_such(self):
        sources = ('API credential (recommended for service agents)', '인증정보: 12자 이상으로 설정',
                   'API keys: https://help.example.invalid/rotate-v2', 'API credential: <redacted>',
                   'API credential: token must be rotated monthly', '자격 증명: 연동 시 필요')
        for source in sources:
            with self.subTest(source=source):
                self.assertFalse(any(hit.kind == 'secret' and not hit.uncertain for hit in detect(source, kind='txt')))

    def test_english_short_roles_accented_names_and_company_clues_in_both_reviews(self):
        cases = (
            ('.txt', 'Alice Miller, Manager', {'Alice Miller': 'person'}),
            ('.txt', 'Contact: Dana Reed, Program Manager', {'Dana Reed': 'person'}),
            ('.txt', 'Chief executive: Zoë Tanner', {'Zoë Tanner': 'person'}),
            ('.txt', 'The company whose chief executive is Rowan Hill signed.', {}),
            ('.txt', 'The company whose chief executive is Rowan Hill.', {'Rowan Hill': 'person'}),
            ('.txt', 'Our chief executive is Acting Director.', {}),
            ('.md', '**CEO:** Alice Miller\nAlice Miller is attending.', {'Alice Miller': 'person'}),
            ('.txt', 'FOX IT wrote to billing@foxit.invalid. FOX IT signed.', {'FOX IT': 'organization'}),
            ('.md', 'REST API, Manager\nCEO: The Board\nCEO: Acting Director', {}),
            ('.txt', 'REST API and ACME IT rely on info@acme.invalid. North Wold Bookshelf.', {}),
        )
        for suffix, source, expected in cases:
            with self.subTest(source=source), patch('colvia.ui_language.language_status', return_value={'language': 'en'}):
                kind = suffix[1:]
                clues = tuple(english_name_clues(source, kind=kind))
                self.assertEqual({source[a:b]: category for a, b, category in clues}, expected)
                chat = Document.extract(source.encode(), suffix, 'en')
                checks = ReviewChecks(chat)
                review = Review(source.encode(), suffix, {}, None, lambda _: {'action': 'accept'},
                                scope='result.md', editable_names=True)
                _, _, names, _ = review._recommendation_data()
                choices = tuple(suggested_names({}, names, (), ()))
                for start, end, _ in clues:
                    self.assertTrue(any(left <= start and end <= right for left, right in chat.detections)
                                    or checks.pending.get((start, end)) == 'possible-name')
                if source not in ('Contact: Dana Reed, Program Manager',):
                    self.assertEqual({choice.original for choice in choices}, set(expected))
                self.assertIsNotNone(review.finish())

    def test_new_work_defaults_are_approved_replayed_and_never_added_to_old_copies(self):
        lines = ('River Shop', 'Reader: owner@example.invalid', f'Fir Bark Bank, Joint, {ACCOUNT}',
                 f'API credential ({SECRET})', f'Quoted again: {SECRET}', 'API credential (recommended)')
        for suffix in ('.txt', '.docx'):
            for prior in (False, True):
                with self.subTest(suffix=suffix, prior=prior):
                    fixture = work_fixture.ApprovedWorkCopyTests()
                    fixture.setUp()
                    self.addCleanup(fixture.doCleanups)
                    fixture.source = fixture.source.with_suffix(suffix)
                    content = (word(''.join(paragraph(line) for line in lines)) if suffix == '.docx'
                               else '\n'.join(lines).encode())
                    fixture.source.write_bytes(content)

                    def approve(*args):
                        return review_new_copy(*args, window=work_fixture.confirm, reused=prior)

                    fixture.make(callback=approve)
                    approved = (fixture.root / 'approved.txt').read_bytes()
                    stored = (fixture.root / 'mask-positions-v1').read_bytes()
                    self.assertEqual(fixture.grant['preview_sha256'], sha256(approved).hexdigest())
                    for sensitive in (ACCOUNT, SECRET):
                        self.assertEqual(sensitive.encode() in approved, prior)
                    self.assertIn(b'API credential (recommended)', approved)
                    result = fixture.begin()
                    self.assertEqual(result['markdown'].encode(), approved)
                    self.assertEqual((fixture.root / 'mask-positions-v1').read_bytes(), stored)

    def test_work_registered_secret_fragment_is_masked_and_cannot_be_restored(self):
        fragment = SECRET[:-1]
        alias = 'Person A'
        source = f'API credential ({SECRET})\nOther occurrence: {fragment}'.encode()
        names = {alias: fragment}
        with patch('colvia.ui_language.ui_language', return_value='ko'):
            result = review_new_copy('demo', 'result.md', source, '.txt', names, None,
                                     window=work_fixture.confirm)
            self.assertEqual(result.preview, 'API credential (〔가림〕)\nOther occurrence: 〔가림〕')
            stored = encode_review_positions(result.document, result.offsets)
            replay = render_review(source, '.txt', names, stored, manual_review=True,
                                   owner_confirm=lambda _: (result.offsets, result.preview))
        self.assertEqual(replay.prepare(), result.preview)
        self.assertFalse(replay.safe_for_result(alias))
        with self.assertRaises(RecordError):
            replay.restore(alias)

    def test_work_key_prefix_and_operational_key_with_quoted_value(self):
        for line in ('테스트 키 프리픽스: {v}...', 'API 운영키(`{v}...`)',
                     'test-key prefix `{v}...`', 'Production key prefix: {v}...',
                     '키 접두사：{v}...', '운영키（{v}）'):
            source = line.format(v=SECRET).encode()
            with self.subTest(label=line):
                fresh = review_new_copy('demo', 'result.md', source, '.md', {}, None,
                                        window=work_fixture.confirm)
                self.assertNotIn(SECRET, fresh.preview)
                self.assertTrue(fresh.offsets)
                previous = review_new_copy('demo', 'result.md', source, '.md', {}, None,
                                           window=work_fixture.confirm, reused=True)
                self.assertEqual(previous.offsets, ())
                saved = encode_review_positions(previous.document, previous.offsets)
                old = review_new_copy('demo', 'result.md', source, '.md', {}, saved,
                                      window=work_fixture.confirm)
                self.assertEqual(previous.preview, old.preview)
                self.assertEqual(old.offsets, ())
                stored = encode_review_positions(fresh.document, fresh.offsets)
                replay = review_new_copy('demo', 'result.md', source, '.md', {}, stored,
                                         window=work_fixture.confirm)
                self.assertEqual(fresh.preview, replay.preview)
        for text in ('test key (required)', 'test key prefix: 2026-12-29',
                     '운영키(매년 교체)', 'test key: https://example.invalid/key1234',
                     'key prefix: Segment-1', 'test-key prefix `unfinished_12345'):
            with self.subTest(prose=text):
                from colvia.pseudonym_detection import definite_copy_values
                self.assertFalse(list(definite_copy_values(text)))

    def test_work_draft_and_reuse_without_positions_are_not_reseeded(self):
        source = f'API credential ({SECRET})'.encode()
        legacy = render_review(source, '.txt', {}, None, manual_review=True)
        stored = encode_review_positions(legacy.document.source, ())
        for positions, reused in ((stored, False), (None, True)):
            with self.subTest(reused=reused):
                result = review_new_copy('demo', 'result.md', source, '.txt', {}, positions,
                                         window=work_fixture.confirm, reused=reused)
                self.assertIn(SECRET, result.preview)
                self.assertEqual(result.offsets, ())
                if positions is not None:
                    self.assertEqual(review_positions(positions, result.document), ())
