"""Synthetic regression cases for read-only name and date clues."""

import unittest

from colvia.pseudonym_document import Document, units
from colvia.pseudonym_limits import COPY_LIMIT
from colvia.pseudonym_name_clues import base_name_clues, name_clues
from colvia.pseudonym_review_checks import ReviewChecks


def candidates(doc):
    before = doc.original, doc.text, doc.edits, dict(doc.mapping)
    clues = name_clues(doc)
    assert before == (doc.original, doc.text, doc.edits, doc.mapping)
    assert clues == tuple(sorted(set(clues)))
    return [(doc.original[a:b], kind) for a, b, kind in clues]


class NameClueTests(unittest.TestCase):
    def test_contact_keeps_title_suffix_date_label_and_address_outside_spans(self):
        doc = Document(
            '🗂 담당자 천가람 (garam@example.invalid)\n'
            '팀장 박해솔 (1987년 9월 3일생)\n'
            'Dr. Avery Bell (DOB: 1979-04-16)\n'
            '이하늬님 (010-2345-6789)\n'
            'Manager Riley Dale riley@example.invalid\n'
            '교수 박산호（１９９１０２２８）\n',
            'ko')
        self.assertEqual(candidates(doc), [
            ('천가람', 'possible-name'),
            ('박해솔', 'possible-name'),
            ('1987년 9월 3일', 'possible-date'),
            ('Avery Bell', 'possible-name'),
            ('1979-04-16', 'possible-date'),
            ('이하늬', 'possible-name'),
            ('Riley Dale', 'possible-name'),
            ('박산호', 'possible-name'),
            ('１９９１０２２８', 'possible-date'),
        ])
        first, last, _ = name_clues(doc)[0]
        self.assertEqual(doc.original.index('천'), first)
        self.assertEqual(first + 3, last)
        self.assertEqual(first + 1, units(doc.original[:first]))

    def test_multiple_contact_values_one_line_and_backticks(self):
        doc = Document(
            '고객: 나소운(\x601992-03-02\x60, \x60010-3456-7890\x60), '
            '장윤결(\x602000-02-29\x60, \x60010-3222-1111\x60)\n'
            '대표이사: 유소담 (\x601999-12-30\x60, \x60010-3456-1212\x60)\n',
            'ko')
        self.assertEqual(candidates(doc), [
            ('나소운', 'possible-name'), ('1992-03-02', 'possible-date'),
            ('장윤결', 'possible-name'), ('2000-02-29', 'possible-date'),
            ('유소담', 'possible-name'), ('1999-12-30', 'possible-date'),
        ])

    def test_roles_complete_names_parentheses_and_attendees(self):
        doc = Document(
            '참석자: 서하린 팀장, 천이가님, Arthur Bloom\n'
            '임대인: 유산호\n'
            '임차인 정가윤\n'
            '환자명: 박미루\n'
            '보호자: 강찬유\n'
            '추천인: 유라빈\n'
            'Employee: Trent, Maya\n'
            '발주사 (          달밤 재단  )\n'
            '발주사 (기관): 고운 쪽빛 협회\n'
            '법무법인: 너른솔\n'
            'Employer: Silver Grove LLC\n'
            'Attendees: Taylor Dunn, Harper White\n',
            'ko')
        self.assertEqual([name for name, _ in candidates(doc)], [
            '서하린', '천이가', 'Arthur Bloom', '유산호', '정가윤', '박미루', '강찬유', '유라빈',
            'Trent, Maya', '달밤 재단', '고운 쪽빛 협회', '너른솔', 'Silver Grove LLC',
            'Taylor Dunn', 'Harper White',
        ])

    def test_speakers_and_short_spellings_need_context(self):
        doc = Document(
            '문별이 / Avery Bell.\n'
            '별이도 하루가 바쁩니다.\n'
            '문별이님 안녕하세요.\n'
            '별이씨가 인사합니다.\n'
            '가별이님과 합류합니다.\n'
            '서단우: 오늘 일정입니다.\n'
            '선우다솔: 서류가 도착했습니다.\n'
            '**Avery Bell**: We can start.\n'
            'Avery: Shall we begin?\n'
            'Dr. Avery will call.\n'
            'Avery will arrive.\n'
            'Dr. Avery Bell will arrive.\n',
            'ko')
        static = base_name_clues(doc.original)
        self.assertEqual(static, name_clues(doc, static=static))
        for value in ('문별이', 'Avery Bell'):
            first = doc.text.index(value)
            doc.change('alias', units(doc.text[:first]), units(doc.text[:first+len(value)]), False)
        self.assertEqual([name for name, _ in candidates(doc)],
                         ['별이', '서단우', '선우다솔', 'Avery Bell', 'Avery', 'Avery'])
        self.assertEqual(name_clues(doc), name_clues(doc, static=static))

    def test_rejects_common_headings_invalid_calendar_and_technical_tokens(self):
        doc = Document(
            'Meeting Agenda: Mix the inputs.\n'
            'Next Steps: Talk to them.\n'
            '진행자: 아래 참고.\n'
            '박람일시: 2027년 1월 3일.\n'
            '장비(198.51.100.12) 상태를 확인합니다.\n'
            '발주사 (기관)\n'
            'Employee: Not assigned\n'
            '임대인: 미기재\n'
            'Dana West (2024-13-45)\n'
            'Charlotte Lane (2023-02-29)\n'
            '1980-07-31 (See the file)\n'
            'https://demo.invalid/Arthur-Bloom (2000-05-04)\n'
            'This is a release 0.7.1 (2026-12-28).\n',
            'en')
        self.assertEqual([], candidates(doc))

    def test_markdown_role_fields_lookup_exact_original_values(self):
        examples = (
            ('ko', '참석자', ('김가은', '박서준')),
            ('ko', '임대인', ('박서준',)),
            ('ko', '환자명', ('김가은',)),
            ('ko', '보호자', ('박서준',)),
            ('en', 'Attendees', ('Alex Quinn', 'Erin Moss')),
            ('en', 'Tenant', ('Erin Moss',)),
            ('en', 'Employer', ('Mayfield Works',)),
        )
        for language, role, names in examples:
            values = ', '.join(names)
            for layout in ('**{}:** {}', '**{}**: {}', '| **{}** | {} |', '{}: {}'):
                with self.subTest(role=role, layout=layout):
                    source = '🗂\n' + layout.format(role, values) + '\n'
                    doc = Document.extract(source.encode(), '.md', language)
                    positions = ((source.index(name), name) for name in names)
                    expected = tuple((start, start + len(name), 'possible-name') for start, name in positions)
                    before = doc.original, doc.text, doc.edits, dict(doc.mapping)
                    checks = ReviewChecks(doc)
                    self.assertEqual(expected, name_clues(doc))
                    self.assertEqual(expected, base_name_clues(source, kind='md'))
                    self.assertEqual({(i, j): kind for i, j, kind in expected}, checks.pending)
                    self.assertEqual(source, doc.original)
                    self.assertEqual(before, (doc.original, doc.text, doc.edits, doc.mapping))

    def test_markdown_projection_avoids_fences_and_plain_text(self):
        source = ('```text\n**Attendees**: Alex Quinn, Erin Moss\n```\n'
                  '~~~text\n**Tenant**: Drew West\n~~~\n'
                  '**Attendees**: Avery Bell\n')
        doc = Document.extract(source.encode(), '.md', 'en')
        self.assertEqual([('Avery Bell', 'possible-name')], candidates(doc))
        self.assertEqual([], candidates(Document.extract(source.encode(), '.txt', 'en')))

    def test_markdown_clues_preserve_locks_and_do_not_join_markup(self):
        source = ('**Tenant**: **Avery Bell**\n'
                  '**Employer**: Mayfield **Works**\n'
                  'Password: Never Show This\n'
                  'Read /internal/projects/Avery-Bell.txt\n')
        doc = Document.extract(source.encode(), '.md', 'en')
        checks = ReviewChecks(doc)
        start = source.index('Never Show This')
        secret = start, start + len('Never Show This')
        self.assertTrue(doc.detections[secret].locked)
        self.assertNotIn('Never Show This', doc.text)
        self.assertEqual([('Avery Bell', 'possible-name')], candidates(doc))
        self.assertIn(('/internal/projects/Avery-Bell.txt', 'identifier'),
                      [(source[i:j], kind) for (i, j), kind in checks.pending.items()])
        self.assertNotIn(secret, checks.pending)

    def test_registered_spelling_does_not_promote_markdown_label_to_speaker(self):
        source = 'Riley Tenant\n**Tenant**: Erin Moss\n'
        doc = Document.extract(source.encode(), '.md', 'en')
        doc.change('alias', 0, len('Riley Tenant'), False)
        self.assertEqual([('Erin Moss', 'possible-name')], candidates(doc))

    def test_match_at_the_end_of_a_large_document(self):
        suffix = '\nManager Riley Dale riley@example.invalid'
        doc = Document('x' * (COPY_LIMIT - len(suffix)) + suffix, 'en')
        self.assertEqual([('Riley Dale', 'possible-name')], candidates(doc))


if __name__ == '__main__':
    unittest.main()
