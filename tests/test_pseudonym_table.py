"""Table headings, raw location fidelity and non-restorable values in chat copies."""
from io import BytesIO
import unittest
from zipfile import ZipFile

from colvia._copydesk.engine.copy_ooxml import BASE, R, RT, S
from colvia.pseudonym_detection import detect
from colvia.pseudonym_document import Document
from colvia.pseudonym_table import table_candidates

from test_pseudonym_document_structure import cell, extract, paragraph, row, table, word


def workbook(rows):
    """One worksheet using inline strings, with empty cells left out."""
    result = BytesIO()
    rels = f'<Relationships xmlns="{BASE}package/2006/relationships">'
    namespace = f'xmlns="{S[1:-1]}"'
    with ZipFile(result, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('_rels/.rels', rels + f'<Relationship Id="main" Type="{RT}officeDocument" '
                         'Target="xl/workbook.xml"/></Relationships>')
        archive.writestr('xl/workbook.xml', f'<workbook {namespace} xmlns:r="{R[1:-1]}">'
                         '<sheets><sheet name="List" r:id="list"/></sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', rels + f'<Relationship Id="list" '
                         f'Type="{RT}worksheet" Target="worksheets/list.xml"/></Relationships>')
        body = []
        for index, values in enumerate(rows, 1):
            body.append(f'<row r="{index}">')
            for letter, value in zip('ABCD', values):
                if value:
                    body.append(f'<c r="{letter}{index}" t="inlineStr"><is><t>{value}</t></is></c>')
            body.append('</row>')
        archive.writestr('xl/worksheets/list.xml', f'<worksheet {namespace}><sheetData>' + ''.join(body)
                         + '</sheetData></worksheet>')
    return result.getvalue()


class TableDetection(unittest.TestCase):
    def test_prefix_and_signing_secret_columns_and_pairs_share_locks(self):
        cases = (('API 키 프리픽스', 'demo_a8…', 'secret'), ('API key prefix', 'Example44...', 'secret'),
                 ('JWT 시크릿', '시험전용', 'secret'), ('JWT Secret', 'Demo-Only_77', 'secret'),
                 ('API key prefix (first 8)', 'demo_090', 'secret'), ('JWT 시크릿 (설명)', '시험22', 'secret'),
                 ('JWT 실패 표본', 'fail.demo.invalid', 'secret'), ('JWT (failure)', 'bad.test.zzz', 'secret'),
                 ('법인 등록 번호', '000001-9000000', 'number'),
                 ('Corporate registration number', '0000020000000', 'number'))
        for label, value, kind in cases:
            for text in (f'{label}: {value}', f'| {label} | {value} |',
                         f'| 구분 | {label} |\n|---|---|\n| 1 | {value} |'):
                hit, = self.assertHits(text, [(value, kind)])
                self.assertTrue(hit.locked)
                self.assertFalse(hit.exception_allowed or hit.bulk_allowed)
            source = word(table(row(cell('Item'), cell(label)), row(cell('1'), cell(value))))
            for language in ('ko', 'en'):
                doc = Document.extract(source, '.docx', language)
                hit, = doc.detections.values()
                self.assertEqual((value, kind), (doc.original[hit.start:hit.end], hit.kind))
                self.assertTrue(hit.locked and not hit.exception_allowed)

    def test_secret_policy_wording_and_length_are_not_credentials(self):
        text = ('API 키 프리픽스는 8자리까지 표시한다.\nAPI key prefix: 8 characters\n'
                'JWT 시크릿은 보안 저장소에서 관리한다.\nJWT secret: rotate every 30 days.\n'
                '| Field | Policy |\n| API key prefix | 10 digits |\n| JWT 시크릿 | 매 30일마다 교체 |')
        self.assertHits(text, [])
        self.assertHits('API key prefix is required.\nJWT 시크릿은 변경한다.', [])
        self.assertHits('API key prefix: first 8 characters\nJWT secret is rotated every 30 days.', [])
        self.assertHits('JWT 시크릿(HS256)', [])
        self.assertHits('JWT 시크릿: "매 30일마다 교체"', [('매 30일마다 교체', 'secret')])
        self.assertHits('| JWT | Result |\n| header.payload.signature | syntax |', [])
        for label in ('JWT 시크릿 설명', 'JWT secret value', 'API 키 프리픽스', 'API key prefix'):
            hit, = self.assertHits(label + ': demoOnly11', [('demoOnly11', 'secret')])
            self.assertTrue(hit.locked and not hit.exception_allowed)

    def test_only_explicit_credential_descriptions_get_a_local_review(self):
        for field, policy in (('비밀번호', '사용자지정'), ('인증키', '기관별 발급'),
                              ('Password', 'User-defined'), ('API key', 'Issued per organization'),
                              ('Password', '사용자 지정'), ('인증키', 'Issued by each department')):
            for header in ('', '| 항목 | 설명 |\n| --- | --- |\n'):
                text = header + f'| {field} | {policy} |\n{policy} 메뉴를 확인합니다.'
                hit, = self.assertHits(text, [(policy, 'mask')], 'md')
                self.assertEqual('policy', hit.rule)
                self.assertTrue(hit.uncertain)
                self.assertFalse(hit.locked or hit.exception_allowed or hit.bulk_allowed or hit.reversible)
                self.assertTrue(Document(text, 'ko').text.endswith(policy + ' 메뉴를 확인합니다.'))

    def test_confirmed_name_elsewhere_cannot_change_policy_review_to_bulk(self):
        for label, value in (('비밀번호', '사용자지정'), ('Password', 'User-defined')):
            text = f'Client: {value}\n| {label} | {value} |'
            name, policy = self.assertHits(text, [(value, 'organization'), (value, 'mask')], 'md')
            self.assertTrue(name.reversible)
            self.assertEqual('policy', policy.rule)
            self.assertFalse(policy.bulk_allowed)

    def test_password_context_or_quoted_value_cannot_become_policy(self):
        for field, value in (('비밀번호', '사용자지정'), ('인증키', '기관별 발급'),
                             ('Password', 'User-defined'), ('API key', 'Issued per organization')):
            for text in (f'{field}: {value}', f'| {field} | "{value}" |',
                         f'| {field} | \x60{value}\x60 |', f'| {field} | {value}7 |',
                         f'| 계정 ID | {field} |\n| dev_31 | {value} |',
                         f'| Field | Example |\n| ---- | ---- |\n| {field} | {value} |',
                         f'| {field} | {value} |\n{field}: {value}'):
                with self.subTest(text=text):
                    hits = detect(text)
                    self.assertTrue(hits)
                    self.assertTrue(all(h.locked and not h.exception_allowed for h in hits))
                    self.assertNotIn(value, Document(text, 'ko').text)
        for value in ('하늘', '진달래', '겨울풍경', 'Ray', 'Flower'):
            text = f'| 비밀번호 | {value} |\n{value} 사용'
            hits = self.assertHits(text, [(value, 'secret')] * 2, 'md')
            self.assertTrue(all(h.locked and not h.exception_allowed for h in hits))

    def test_column_evidence_is_independent_of_language_order_and_unfamiliar_headers(self):
        heads = (('성명', '생년월일', '사번', '자격증 (번호)'),
                 ('Full Name', 'Date of Birth', 'Employee ID', 'Certificate (ID)'),
                 ('성명', 'Birth date', 'Staff number', '자격번호'))
        for headings in heads:
            for person in ('반가람', 'Robin Hart'):
                row = (person, '2001.09.13', 'T02', 'Level B (AZ-055)')
                for step in (1, -1):
                    header = '| ' + ' | '.join(('구간', *headings[::step], '산정비율')) + ' |'
                    data = '| ' + ' | '.join(('여름', *row[::step], '47%')) + ' |'
                    text = '\n'.join((header, data, header, data))
                    expected = [(person, 'person'), ('2001.09.13', 'number'),
                                ('T02', 'number'), ('AZ-055', 'number')][::step]*2
                    with self.subTest(header=header, data=data):
                        hits = self.assertHits(text, expected)
                        self.assertEqual([h.replacement for h in hits[:4]], [h.replacement for h in hits[4:]])
                        self.assertEqual([True, False, False, False][::step]*2, [h.reversible for h in hits])
                        self.assertEqual([False, True, False, False][::step]*2, [h.exception_allowed for h in hits])
                        self.assertEqual(8, len(table_candidates(text).headers))

    def test_word_table_sparse_cells_unknown_heading_and_merges(self):
        for name in ('성명', 'Full Name'):
            source = word(table(row(cell('담당분기'), cell(name)), row(cell('1'), cell('')),
                                row(cell('2'), cell('별하림', '<w:vMerge w:val="restart"/>')),
                                row(cell('3'), cell('', '<w:vMerge/>'))))
            for language, marker in (('ko', '〔위와 병합〕'), ('en', '[Merged above]')):
                doc = Document.extract(source, '.docx', language)
                self.assertIn(marker, doc.original)
                self.assertEqual(['별하림'], list(doc.mapping.values()))
                self.assertEqual(doc.original.replace('별하림', next(iter(doc.mapping))), doc.text)

    def test_generic_name_depends_on_the_rest_of_the_heading(self):
        for heading, raw, expected in (('Role', 'Robin Hart', 'person'),
                                       ('IP', 'node_004', 'host'), ('Application', 'Daily Plan', 'system'),
                                       ('Product', 'Daily Plan', 'system')):
            text = f'| Name | {heading} |\n| {raw} |  |\n'
            self.assertHits(text, [(raw, expected)])
        self.assertHits('| 이름 | 역할 | 서버 |\n| 한소망 | 담당 | test_99 |',
                        [('한소망', 'person'), ('test_99', 'host')])

    def test_typed_personnel_values_have_the_same_policy_in_a_field_and_a_column(self):
        for name, value, target in [('생년월일', '1998년 3월 5일', '1998년 3월 5일'),
                                    ('Birth Date', '12/25/2001', '12/25/2001'),
                                    ('사번', 'HR-2504', 'HR-2504'),
                                    ('Employee ID', 'HR-2504', 'HR-2504'),
                                    ('자격증 (번호)', '기술사 (CD-880)', 'CD-880'),
                                    ('Certificate (ID)', 'Level B (CD-880)', 'CD-880')]:
            field, column = [self.assertHits(text, [(target, 'number')])[0] for text in
                             (name + ': ' + value, f'| 단계 | {name} |\n| 1 | {value} |')]
            self.assertTrue(field.locked and column.locked)
            self.assertEqual(field.exception_allowed, column.exception_allowed)
            self.assertEqual(field.rule, column.rule)

    def assertHits(self, text, expected, kind='txt'):
        hits = detect(text, kind=kind)
        self.assertEqual([(text[h.start:h.end], h.kind) for h in hits], expected)
        self.assertTrue(all(a.end <= b.start for a, b in zip(hits, hits[1:])))
        return hits

    def test_field_value_forms_must_not_turn_the_first_record_into_column_names(self):
        rows = ('| 계정 ID | tester_013 |', '| 고객사 | 시험작업실 |',
                '| 담당자 | 윤지원 |', '| User ID | demo_024 |')
        expected = [('tester_013', 'secret'), ('시험작업실', 'organization'),
                    ('윤지원', 'person'), ('demo_024', 'secret')]
        for order in (1, -1):
            hits = self.assertHits('\n'.join(rows[::order]), expected[::order])
            self.assertEqual([True, False, False, True], [hit.locked for hit in hits])
        self.assertHits('| 담당자 | 시스템 |\n| 수행사 | 홈페이지 |', [])

    def test_review_absolute_offsets_across_formats(self):
        text = ('📁 앞\r\n| 기관명 | 계열사 | 책임자 | 내부 시스템 |\r\n| :- | -: | -- | --- |\r\n'
                '| 시범출판사 | 모의전산 | 강예림 | 달력도우미 |\r\n| 시범출판사 |  | 이수인 | 월간예약 |\r\n'
                '비밀번호: 최소 9자, 분기마다 변경\r\n')
        expected = [('시범출판사', 'organization'), ('모의전산', 'organization'), ('강예림', 'person'),
                    ('달력도우미', 'system'), ('시범출판사', 'organization'), ('이수인', 'person'),
                    ('월간예약', 'system')]
        for layout in ('txt', 'md', 'docx'):
            with self.subTest(layout=layout):
                hits = self.assertHits(text, expected, layout)
                self.assertEqual(hits[0].start, text.index('시범출판사'))
                self.assertEqual(hits[4].start, text.rindex('시범출판사'))
                self.assertEqual(hits[0].replacement, hits[4].replacement)
                self.assertTrue(all(h.reversible for h in hits))

    def test_infrastructure_banking_and_password_values(self):
        text = ('| 도메인 | 운영 서버 | IP 주소 | 연락처 |\n'
                '| x.example.invalid | app_11 | 192.0.2.40 | 02-000-0040 |\n\n'
                '| 계좌번호 | 연동 비밀번호 |\n|---|---|\n'
                '| 111-234-567890 | SyntheticExample |\n')
        hits = self.assertHits(text, [('x.example.invalid', 'domain'), ('app_11', 'host'),
                                      ('192.0.2.40', 'ip'), ('02-000-0040', 'phone'),
                                      ('111-234-567890', 'number'), ('SyntheticExample', 'secret')])
        self.assertTrue(all(h.locked for h in hits[3:]))

    def test_identifiers_codes_and_numeric_fields_are_locked(self):
        text = ('| 계정 ID | UID | 인증 코드 | 일회용 코드 | OTP |\n| --- | --- | --- | --- | --- |\n'
                '| sample_runner_24 | 1048 | TYPE24 | 981362 | 254301 |\n')
        hits = self.assertHits(text, [('sample_runner_24', 'secret'), ('1048', 'number'),
                                      ('TYPE24', 'secret'), ('981362', 'secret'), ('254301', 'secret')])
        self.assertTrue(all(h.locked for h in hits))
        self.assertEqual(tuple(hits), detect(text, kind='txt', protected=((hits[0].start, hits[-1].end),)))

    def test_never_promote_data_to_another_header(self):
        text = ('| 비밀번호 | 연동 비밀번호 |\n| --- | --- |\n| 계열사 | 비밀번호 |\n| 이름 | 계정 ID |\n')
        hits = self.assertHits(text, [(x, 'secret') for x in ('계열사', '비밀번호', '이름', '계정 ID')])
        grid = table_candidates(text)
        self.assertTrue(grid.is_header(2, 6))
        self.assertFalse(grid.is_header(2, 8))
        self.assertEqual(2, len(grid.headers))
        self.assertTrue(all(h.locked and not grid.is_header(h.start, h.end) for h in hits))

    def test_a_header_cannot_exempt_an_existing_private_value(self):
        text = '| 기관명 | reader@example.invalid |\n|---|---|\n| 테스트문화 | - |\n'
        hits = self.assertHits(text, [('reader@example.invalid', 'email'), ('테스트문화', 'organization')])
        self.assertFalse(table_candidates(text).is_header(hits[0].start, hits[0].end))
        self.assertTrue(hits[0].locked)

    def test_escaped_separators_and_short_rows_do_not_shift_columns(self):
        text = ('연동 비밀번호 | 식별명 | 비고\n---|---|---\nshort_5 | x\n'
                'full_4 | y | z\n\n|  | 기관명 | 계정 ID |\n| xy\\|z | 구름예술 | qa_02 |\n')
        self.assertHits(text, [('short_5', 'secret'), ('full_4', 'secret'),
                               ('구름예술', 'organization'), ('qa_02', 'secret')])

    def test_read_word_and_csv_through_the_chat_editor(self):
        source = word(table(row(cell('기관명'), cell('연동 비밀번호')),
                            row(cell(''), cell('qa_39')), row(cell('모래학습'), cell('Daisy')))
                      + paragraph('비밀번호: 최소 9자, 분기마다 변경'))
        doc = Document.extract(source, '.docx', 'ko')
        self.assertEqual(['모래학습'], list(doc.mapping.values()))
        self.assertEqual([True, False, True], [e.locked for e in doc.edits])
        self.assertIn('|  | 〔가림〕 |', doc.text)
        self.assertTrue(doc.text.endswith('비밀번호: 최소 9자, 분기마다 변경\n'))
        text = '"기관명","계열사","계정 ID"\n"Sample, Inc",합성농장,role_31\n'
        doc = Document.extract(text.encode(), '.csv', 'ko')
        self.assertEqual(['Sample, Inc', '합성농장'], list(doc.mapping.values()))
        self.assertTrue(doc.text.endswith(',〔가림〕\n'))
        self.assertIn('"\n"⟦', doc.text)

    def test_only_distinct_body_tables_reset_the_heading(self):
        first = table(row(cell('기관명'), cell('담당자')), row(cell('합성문화'), cell('진모아')))
        second = table(row(cell('계좌번호'), cell('연동 비밀번호')), row(cell('777-884-1022'), cell('Test26')))
        for between, count in (('', 2), (paragraph(''), 3)):
            with self.subTest(between=between):
                source = word(paragraph('제목') + first + between + second + paragraph('끝'))
                text, counts = extract(source)
                self.assertIn('| 합성문화 | 진모아 |\n\n| 계좌번호 | 연동 비밀번호 |', text)
                self.assertEqual(counts.section_lines, {1: ('word-paragraph', 1), 2: ('table', 1),
                                                        5: ('table', 2), 7: ('word-paragraph', count)})
                doc = Document.extract(source, '.docx', 'ko')
                self.assertEqual(doc.original, text)
                self.assertEqual(['합성문화', '진모아'], list(doc.mapping.values()))
                self.assertIn('| 〔가림〕 | 〔가림〕 |\n끝', doc.text)

    def test_only_explicit_policy_rows_protect_length_requirements(self):
        text = ('| 항목 | 비밀번호 |\n|---|---|\n| 변경 정책 | 영문 12자 이상 |\n'
                '| 연동 | 샘플암호1 |\n| 길이 | 영문 12자 예제A14 |\n')
        grid = table_candidates(text)
        start = text.index('영문')
        end = start + len('영문 12자 이상')
        self.assertEqual(grid.column_artifact(start, end), 'requirement')
        self.assertIsNone(grid.column_artifact(start, end - 1))
        hits = self.assertHits(text, [('샘플암호1', 'secret'), ('영문 12자 예제A14', 'secret')])
        self.assertTrue(all(h.locked for h in hits))
        for header, first in (('계정 ID', '기준'), ('항목', 'user_14'), ('사용자', '요구사항')):
            with self.subTest(header=header, first=first):
                sample = f'| {header} | 비밀번호 |\n|---|---|\n| {first} | 영문 12자 이상 |\n'
                self.assertFalse(table_candidates(sample).requirements)
                self.assertTrue(any(h.locked and sample[h.start:h.end] == '영문 12자 이상'
                                    for h in detect(sample)))
        extra = '| 항목 | 비밀번호 | 계정 ID |\n|---|---|---|\n| 정책 | 영문 12자 | editor_08 |'
        self.assertFalse(table_candidates(extra).requirements)
        self.assertTrue(all(h.locked for h in detect(extra)))

    def test_sheet_name_is_not_a_password_only_on_a_real_sheet(self):
        data = workbook([('기관명', '비밀번호'), ('', 'OnlySample'), ('파도종합', 'QAsample')])
        for language in ('ko', 'en'):
            with self.subTest(language=language):
                doc = Document.extract(data, '.xlsx', language)
                self.assertEqual(['파도종합'], list(doc.mapping.values()))
                self.assertEqual([True, False, True], [e.locked for e in doc.edits])
                span = doc.original.index('파도종합')
                for kind in ('txt', 'csv', 'xlsx'):
                    grid = table_candidates(doc.original, kind)
                    self.assertEqual(grid.column_artifact(span, span + 4),
                                     'xlsx-coordinate' if kind == 'xlsx' else None)
                    self.assertIsNone(grid.column_artifact(span, span + 3))
                for suffix in ('.txt', '.csv'):
                    pasted = Document.extract(doc.original.encode(), suffix, language)
                    self.assertFalse(pasted.mapping)
                for invalid in ('List,A3,Other\n', 'List,A1,Other\n', 'broken\n'):
                    self.assertFalse(table_candidates(doc.original + invalid, 'xlsx').sheet_names)

    def test_independent_locks_win_in_other_columns(self):
        data = workbook([('기관명', '비밀번호'), ('reader@example.invalid', 'Sample2'),
                         ('잠긴단어', '잠긴단어'), ('qa_token_22', 'Sample3')])
        doc = Document.extract(data, '.xlsx', 'ko')
        self.assertFalse(doc.mapping)
        self.assertEqual(6, len(doc.edits))
        self.assertTrue(all(h.locked for h in doc.edits))
