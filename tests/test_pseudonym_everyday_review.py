"""Check ordinary documents without relying on a procurement template."""
import unittest
from types import SimpleNamespace

from colvia.pseudonym_copy_editor import navigation, _preview_hint
from colvia.pseudonym_document import Document, indices
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_chat import _review_details

SAMPLES = {
    "minutes": ("주간 회의록\n회의 일시 2027년 3월 8일\n담당자: 이가람\n문의: river@example.invalid\n다음 주에 시안을 검토합니다.",
                "Team minutes\nMeeting date March 8, 2027\nOwner: Sam River\nContact: river@example.invalid\nReview the draft next week."),
    "resume": ("이력서\n성명: 한가람\n메일: river@example.invalid\n지원 직무: 디자이너\n연봉: 5,400만 원",
               "Resume\nName: River Grey\nEmail: river@example.invalid\nSkills: typography\nAnnual salary: USD 54,000"),
    "agreement": ("용역 계약서\n외부 반출 금지\n계약 금액: 5,500,000원\n담당자: 이가람\nriver@example.invalid\n기간 6개월",
                  "Service agreement\nDo not distribute\nContract value: $5,500\nManager: Sam River\nriver@example.invalid\nTerm 6 months"),
    "support": ("고객 문의\n알림을 받지 못했습니다.\n답변 주소: river@example.invalid\n모바일 알림 설정을 알려 주세요.",
                "Support request\nNo notifications.\nReply to river@example.invalid\nWhere are the mobile settings?"),
    "technical": ("운영 안내\n연락처 river@example.invalid\n담당 권한: ROLE_REPORT_EDITOR\nDB 테이블: TX_DAILY\nHTTPS 443\nUI/UX 안내",
                  "Operations guide\nContact river@example.invalid\nAccess role: ROLE_REPORT_EDITOR\nDB table: TX_DAILY\nHTTPS 443\nUI/UX guide"),
    "memo": ("독서 노트\n다음 주에 3장과 4장을 읽어요.\n책 모임은 5명입니다.\n30분 동안 이야기합니다.",
             "Reading notes\nRead chapters 3 and 4 next week.\nFive people attend.\nDiscuss for 30 minutes.")
}


class EverydayReviews(unittest.TestCase):
    def test_language_and_document_type_are_independent(self):
        expected = {'resume': ['amount'], 'agreement': ['amount'],
                    'technical': ['role', 'database']}
        for genre, samples in SAMPLES.items():
            for sample in samples:
                for lang in ('ko', 'en'):
                    with self.subTest(genre=genre, lang=lang, source=sample[:6]):
                        doc = Document.extract(sample.encode(), '.txt', lang)
                        original_state = doc.text, doc.edits, dict(doc.mapping)
                        checks = ReviewChecks(doc)
                        _, groups = navigation(doc, checks)
                        self.assertEqual(expected.get(genre, []), [kind for _, _, kind in checks.indirect])
                        self.assertEqual(genre == 'agreement', checks.restricted)
                        self.assertNotIn('river@example.invalid', doc.text + str(groups))
                        if genre == 'memo':
                            self.assertFalse(checks.pending or doc.edits or groups)
                        elif genre == 'technical':
                            self.assertIn('HTTPS 443', doc.text)
                            self.assertIn('UI/UX', doc.text)
                        elif genre != 'support':
                            self.assertTrue(doc.mapping)
                        for first, end, kind in checks.indirect:
                            self.assertIn(doc.original[first:end], doc.text)
                        self.assertEqual(original_state, (doc.text, doc.edits, doc.mapping))

    def test_review_pointer_selects_exact_amount_after_emoji_and_alias(self):
        for lang in ('ko', 'en'):
            doc = Document('🌍 River\nContract value: $125,000', lang)
            doc.change('alias', 3, 8, False)
            checks = ReviewChecks(doc)
            _, groups = navigation(doc, checks)
            title = '가리지 않은 금액·사업·시스템 정보' if lang == 'ko' else 'Visible amounts, business and system details'
            (a, b, _), = next(rows for name, rows in groups if name.startswith(title))
            i, j = indices(doc.text, a, b)
            self.assertEqual(doc.text[i:j], '$125,000')
            self.assertNotIn('125,000', str(groups))
            doc.change('mask', a, b, False)
            self.assertFalse(ReviewChecks(doc).indirect)
            doc.undo()
            restored = ReviewChecks(doc)
            self.assertEqual(checks.indirect, restored.indirect)
            self.assertEqual(checks.pending, restored.pending)
            self.assertEqual(checks.summary(), restored.summary())
            self.assertEqual(groups, navigation(doc, restored)[1])

    def test_prose_and_labelled_ratios_are_selectable_without_expanding_bulk_edits(self):
        for sample in ('추정예산 대비 91.23% / 지분율 40%', '91.23% of the budget / Equity stake: 40%'):
            doc = Document('🌍 SLA 99.9% · ' + sample + ' · CPU 40%', 'en')
            checks = ReviewChecks(doc)
            values = ['99.9%', '91.23%', '40%', '40%']
            self.assertEqual([(doc.original[a:b], k) for a, b, k in checks.indirect],
                             [(value, 'ratio') for value in values])
            _, groups = navigation(doc, checks)
            rows, = [rows for title, rows in groups if title.startswith('Visible amounts, business and system details')]
            self.assertEqual([doc.text[slice(*indices(doc.text, a, b))] for a, b, _ in rows], values)
            start, end, _ = checks.indirect[2]
            self.assertEqual((((start, end),), 1), doc.batch_ranges(*doc._focus(start, end), visible_only=True))

    def test_grouping_technical_clues_keeps_every_occurrence_selectable(self):
        values = [f'REF-{n}' for n in range(1200, 1231)] + ['REF-1200']
        for lang in ('ko', 'en'):
            doc = Document('🌍 ' + ' '.join(values), lang)
            _, groups = navigation(doc)
            rows, = [rows for title, rows in groups if title.startswith(('기술 표기', 'Check technical terms'))]
            self.assertEqual(values, [doc.text[slice(*indices(doc.text, a, b))] for a, b, _ in rows])
            self.assertEqual(len(values), len({title for _, _, title in rows}))
            self.assertNotIn(values[0], str(groups))

    def test_references_stay_with_the_same_occurrence_after_an_early_edit(self):
        for lang in ('ko', 'en'):
            values = [f'REF-{n}' for n in range(1200, 1232)]
            doc = Document('🌍 ' + ' '.join(values), lang)

            def items():
                rows, = [r for title, r in navigation(doc)[1]
                         if title.startswith(('기술 표기', 'Check technical terms'))]
                return {doc.text[slice(*indices(doc.text, a, b))]: title for a, b, title in rows}

            initial = items()
            doc.change('alias', 3, 11, False)
            self.assertEqual({k: v for k, v in initial.items() if k != values[0]}, items())
            doc.undo()
            self.assertEqual(initial, items())

    def test_document_numbers_are_reversible_but_not_person_names(self):
        for lang, label in [('ko', '문서번호'), ('en', 'Document ID')]:
            doc = Document(label + ': EXP-2027-012', lang)
            token, = doc.mapping
            self.assertTrue(token.startswith('⟦' + label + ' '))
            self.assertEqual(doc.mapping[token], 'EXP-2027-012')

    def test_legal_forms_are_compared_without_losing_exact_spellings(self):
        for language, originals in [('ko', ['(주)온새벽', '주식회사 온새벽']),
                                    ('en', ['North Quay Ltd.', 'North Quay LLC'])]:
            doc = Document('\n'.join(originals), language)
            for name in originals:
                if name in doc.text:
                    i = doc.text.index(name)
                    doc.change('alias', i, i+len(name), False)
            self.assertEqual(set(originals), set(doc.mapping.values()))
            _, groups = navigation(doc)
            labels = [v.split('·')[0][1:] for v in doc.mapping]
            rows, = [rows for title, rows in groups if all(v in title for v in labels)]
            self.assertEqual(set(originals), {doc.mapping[doc.text[slice(*indices(doc.text, i, j))]]
                                              for i, j, _ in rows})
            self.assertTrue(all(v not in str(groups) for v in originals))

    def test_legal_forms_and_adjacent_translation_can_be_compared_without_merging(self):
        names = ['(주)마루시스템즈', '주식회사 마루시스템즈', 'Maru Systems Co., Ltd.', 'North Quay LLC']
        for lang in ('ko', 'en'):
            for inline in (True, False):
                original = '{}\n{} ({})\n{}' if inline else '{}\n{}\n{}\n{}'
                doc = Document(original.format(*names), lang)
                for name in names:
                    if name in doc.text:
                        i = doc.text.index(name)
                        doc.change('alias', i, i + len(name), False)
                snapshot = doc.text, dict(doc.mapping)
                _, groups = navigation(doc)
                rows, = [rows for title, rows in groups if title.startswith(('같은 이름인지 확인', 'Check possible name matches'))]
                self.assertEqual(set(names[:3 if inline else 2]),
                                 {doc.mapping[doc.text[slice(*indices(doc.text, i, j))]]
                                  for i, j, _ in rows})
                self.assertEqual(set(names), set(doc.mapping.values()))
                self.assertEqual(snapshot, (doc.text, doc.mapping))

    def test_restriction_is_not_removed_by_an_edit_or_export_preview(self):
        doc = Document('Do not distribute\nTeam update', 'en')
        doc.change('mask', 0, 17, False)
        checks = ReviewChecks(doc)
        self.assertTrue(checks.restricted)
        self.assertIn('AI', checks.caution())
        self.assertIn(checks.caution(), _preview_hint(doc, checks))
        copy = SimpleNamespace(text=doc.text, code=doc.code)
        self.assertIn(checks.caution(), _review_details(doc, copy)[0])
        self.assertNotIn('Do not distribute', doc.text)

    def test_clues_do_not_publish_locations_or_change_the_copy(self):
        for language, source, value, pay in [
                ('ko', '주소: 서울특별시 종로구 예시로 111, 별가람R&D센터\n기본급 4,500만 원',
                 '별가람R&D센터', '4,500만 원'),
                ('en', 'Base salary: USD 52,000', None, 'USD 52,000')]:
            doc = Document(source, language)
            snapshot = doc.text, doc.edits
            checks = ReviewChecks(doc)
            _, groups = navigation(doc, checks)
            self.assertIn((source.index(pay), len(source), 'amount'), checks.indirect)
            self.assertNotIn(pay, str(groups))
            if value:
                i = source.index(value)
                self.assertEqual('building', checks.pending[i, i + len(value)])
                self.assertNotIn(value, str(groups))
            self.assertEqual(snapshot, (doc.text, doc.edits))

    def test_check_again_when_reopening_a_copy_with_masked_terms(self):
        copy = SimpleNamespace(text='Report', code='sample')
        from unittest.mock import patch
        for language, phrase in [('ko', '원본의 공유 조건'), ('en', 'original sharing terms')]:
            with patch('colvia.pseudonym_chat.ui_language', return_value=language), \
                    patch('colvia.ui_language.ui_language', return_value=language):
                self.assertIn(phrase, _review_details(None, copy)[0])

    def test_chat_timestamp_and_dates_do_not_depend_on_a_template(self):
        for lang in ('ko', 'en'):
            for time, name in [('8:31', '이주하'), ('[21:17:59]', 'Robin Alder')]:
                text = f'{time} {name}: 📨'
                doc = Document(text, lang)
                start = text.index(name)
                self.assertEqual({(start, start + len(name)): 'possible-name'}, ReviewChecks(doc).pending)
                self.assertEqual(text, doc.text)
            for label in ('생년월일', 'Date of birth', 'DOB for identity verification:'):
                doc = Document(f'{label} 1996-02-18 / 2029-02-18', lang)
                self.assertEqual(f'{label} {doc.mask} / 2029-02-18', doc.text)
                self.assertTrue(doc.edits[0].locked)
            for text in ('출생일 확인 일정 2027-01-02', 'Date of birth policy 2027-01-02'):
                self.assertEqual(text, Document(text, lang).text)
