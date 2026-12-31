"""Indirect review cues leave copy bytes and approval behavior unchanged."""
import unittest

from colvia.pseudonym_document import Document, units
from colvia.pseudonym_review_checks import (
    ReviewChecks,
    external_distribution_warning,
    has_distribution_restriction,
    indirect_clue_label,
    indirect_clues_guidance,
)
from colvia.pseudonym_residuals import residuals


class IndirectReview(unittest.TestCase):
    def clues(self, text, language, expected):
        doc = Document(text, language)
        copy, edits, mapping = doc.text, doc.edits, doc.mapping
        checks = ReviewChecks(doc)
        self.assertEqual(expected, [(doc.original[i:j], kind) for i, j, kind in checks.indirect])
        self.assertEqual((copy, edits, mapping), (doc.text, doc.edits, doc.mapping))
        previous = 0
        for i, j, kind in checks.indirect:
            self.assertGreaterEqual(i, previous)
            self.assertIn((i, j), checks.private_spans)
            self.assertNotIn(doc.original[i:j], checks.summary() + checks.caution())
            self.assertNotEqual('', indirect_clue_label(kind, language))
            previous = j
        self.assertNotIn(' 0', checks.summary())
        return doc, checks

    def test_document_types_in_korean(self):
        text = ('🗒️ 인사 회의록\n연봉은 약 64,000,000원으로 합의\n'
                '임직원 수: 175명\n회사 규모: 중견기업\n매출액은 128억 원과 별도 자본금: 18억원\n'
                '계약 금액: 2.5억 원\n과거 사업: 고요한 설치 이전\n'
                '내부 권한 그룹: 분기 검토팀\nDB 테이블명: `demo_ledger.quarter_ended`\n'
                '입찰가: 760,000,000원')
        _, checks = self.clues(text, 'ko', [
            ('64,000,000원', 'amount'), ('175명', 'scale'), ('중견기업', 'scale'),
            ('128억 원', 'scale'), ('18억원', 'scale'), ('2.5억 원', 'amount'),
            ('고요한 설치 이전', 'history'), ('분기 검토팀', 'role'),
            ('demo_ledger.quarter_ended', 'database'), ('760,000,000원', 'amount'),
        ])
        self.assertFalse(checks.pending)
        self.assertFalse(checks.restricted)
        self.assertIn('가리지 않은 금액·사업·시스템 정보 10곳', checks.summary())
        for word in ('금액', '규모', '실적', '직책', '데이터베이스'):
            self.assertIn(word, indirect_clues_guidance('ko'))

    def test_english_meeting_notes_check_specific_values(self):
        text = ('Finance and staffing review\nAnnual salary: USD 92,400\nHeadcount is stable\n'
                'Employee count: around 286 employees\nAnnual revenue $22 million\n'
                'Paid-in capital: $1,200,000\nContract value: $350,000\n'
                'Prior engagement: Field Audit Migration\nInternal role: Long Horizon Reviewer\n'
                'ROLE_DEMO_HORIZON\nDatabase table: `sample_meeting.action_items`\n'
                'API key: sample-44-secret\n')
        _, checks = self.clues(text, 'en', [
            ('USD 92,400', 'amount'), ('286 employees', 'scale'),
            ('$22 million', 'scale'), ('$1,200,000', 'scale'), ('$350,000', 'amount'),
            ('Field Audit Migration', 'history'), ('Long Horizon Reviewer', 'role'),
            ('ROLE_DEMO_HORIZON', 'role'), ('sample_meeting.action_items', 'database'),
        ])
        self.assertNotIn('sample-44-secret', checks.summary() + checks.caution())
        self.assertIn('Visible amounts, business and system details 9', checks.summary())

    def test_labelled_finances_tables_and_columns(self):
        text = ('제안 금액: 금 338,000,000원 (부가가치세 포함 / 추정예산 대비 96.57%)\n'
                '자본금 / 2025년 매출액: 45억 원 / 412억 원 (임직원 168명)\n'
                '기간 및 금액: 2025.03 ~ 2025.09 / 4억 8,000만 원\n'
                '이관 대상 테이블(TB_DEMO_NOTICE, TB_DEMO_DISCLOSURE, TB_DEMO_RELEASE)\n'
                '테이블(TB_DEMO_INQUIRY) 내 수집 항목(demo_person_name, demo_phone_number, demo_email_address)')
        self.clues(text, 'ko', [
            ('금 338,000,000원', 'amount'), ('96.57%', 'ratio'), ('45억 원', 'scale'), ('412억 원', 'scale'),
            ('168명', 'scale'), ('4억 8,000만 원', 'amount'), ('TB_DEMO_NOTICE', 'database'),
            ('TB_DEMO_DISCLOSURE', 'database'), ('TB_DEMO_RELEASE', 'database'),
            ('TB_DEMO_INQUIRY', 'database'), ('demo_person_name', 'database'),
            ('demo_phone_number', 'database'), ('demo_email_address', 'database'),
        ])

    def test_estimated_budget_is_a_review_hint_and_a_manual_amount(self):
        for language, label in [('ko', '금액'), ('en', 'Amount')]:
            value = 'KRW 280,000,000'
            text = (f'- Estimated budget: {value} including VAT\n'
                    '| Estimated budget | USD 40,000 |\n'
                    'Estimated budget: 25%\n'
                    'Estimated budget: 2026-09-01\n'
                    'Estimated budget: 2,000–4,000\n'
                    'Estimated budget window: 30 days\n'
                    'Estimated budget 2027 overview\n')
            doc, _ = self.clues(text, language, [(value, 'amount'), ('USD 40,000', 'amount'), ('25%', 'ratio')])
            self.assertEqual(text, doc.text)
            start = text.index(value)
            focus = doc._focus(start, start + len(value))
            doc.change('alias', *focus, False)
            tag, = doc.mapping
            self.assertTrue(tag.startswith(f'⟦{label} '))
            self.assertEqual(value, doc.mapping[tag])
            changed = doc.text
            doc.undo()
            self.assertEqual(text, doc.text)
            doc.redo()
            self.assertEqual(changed, doc.text)

    def test_common_technical_terms_and_numbers_stay_unflagged(self):
        text = ('UI/UX SDK/API server/client ISO/IEC 27001, 80/HTTP 443/HTTPS 22/SSH, '
                '27017/TCP 11211/TCP 8443/TCP tcp/5432, role_name ROLE_USER ROLE_ADMIN table_name\n'
                '직급: 책임 / 부서: 운영팀\n'
                'Schema name: information_schema\nDB 이름: name\n'
                '6명은 회의에 참석했고 이슈 28개를 정리했다.\n'
                'Team notes: 2024년 7월과 2025년 5월.\n'
                '5 employees attended this session. Template: update role and budget details.')
        _, checks = self.clues(text, 'en', [])
        self.assertEqual('No additional locations flagged.', checks.summary())
        self.assertEqual([], list(residuals(text)))
        text = 'UI/UX ./UI/UX /직급/직책 https://demo.invalid/UI/UX 51234/tcp API_KEY=UI/UX'
        self.assertEqual([('./UI/UX', 'identifier'), ('/직급/직책', 'identifier'),
                          ('https://demo.invalid/UI/UX', 'identifier'), ('51234/tcp', 'identifier'),
                          ('UI/UX', 'sensitive')],
                         [(text[i:j], kind) for i, j, kind in residuals(text)])

    def test_flags_distribution_independently_of_visible_edits(self):
        phrases = [
            ('대외비', 'ko'), ('팀 회의록\n외부 반출 금지\n첨부를 참조하세요.', 'ko'),
            ('지정 회람용. 사내 전용 문서입니다.', 'ko'), ('[CONFIDENTIAL]', 'en'),
            ('Review minutes\nDo not share externally.', 'en'),
            ('External distribution is prohibited.', 'en'),
        ]
        for phrase, language in phrases:
            with self.subTest(phrase=phrase):
                self.assertTrue(has_distribution_restriction(phrase))
                doc, check = self.clues(phrase, language, [])
                self.assertTrue(check.restricted)
                self.assertIn('외부 공유 제한' if language == 'ko' else 'restricts external sharing',
                              check.caution())
                self.assertIn('외부 AI' if language == 'ko' else 'external AI',
                              external_distribution_warning(language))
                first = phrase.splitlines()[0]
                doc.change('mask', 0, units(first), False)
                self.assertTrue(ReviewChecks(doc).restricted)
        self.assertFalse(has_distribution_restriction('Please keep the work internal until the next check.'))
        self.assertFalse(has_distribution_restriction('팀에서는 직급과 공개 일정을 검토했다.'))

    def test_edit_and_undo_keep_one_check_per_location(self):
        text = '🔍 DB name: archive_team.report_rows\nTrial OTP: demo-unique-value'
        doc, checks = self.clues(text, 'en', [('archive_team.report_rows', 'database')])
        baseline = doc.text
        self.assertFalse(any(doc.original[i:j] == 'archive_team.report_rows' for i, j in checks.pending))
        i = doc.text.index('archive_team')
        j = i + len('archive_team.report_rows')
        doc.change('mask', units(doc.text[:i]), units(doc.text[:j]), False)
        self.assertNotIn('archive_team.report_rows', doc.text)
        self.assertEqual((), ReviewChecks(doc).indirect)
        doc.undo()
        self.assertEqual(baseline, doc.text)
        after_undo = ReviewChecks(doc)
        first, last, _ = checks.indirect[0]
        self.assertNotIn((first, last), after_undo.pending)
        self.assertEqual(checks.pending, after_undo.pending)
        self.assertEqual(checks.indirect, after_undo.indirect)
        self.assertEqual(checks.summary(), after_undo.summary())
        doc.redo()
        self.assertEqual((), ReviewChecks(doc).indirect)


if __name__ == '__main__':
    unittest.main()
