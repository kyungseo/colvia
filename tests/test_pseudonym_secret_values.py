"""Synthetic copy boundaries, review choices and the separate Git screen."""
import csv
from io import StringIO
import unittest
from unittest.mock import patch

from colvia import credentials
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.pseudonym_owner_selection import confirm_masks
from colvia.pseudonym_review_session import Review
from test_pseudonym_person_fields import prepared

MASK = '〔가림〕'


class CopySecretsTests(unittest.TestCase):
    def check_copy(self, source, expected, *, kind='.txt', names=None):
        driver = prepared(source, kind, names)
        self.assertEqual(driver.candidate, expected)
        self.assertEqual(driver.source, source.encode())
        self.assertTrue(driver.safe_for_agent(expected))
        self.assertTrue(driver.safe_for_result(expected))
        self.assertEqual(prepared(expected, kind).candidate, expected)
        return driver

    def test_all_values_including_korean_topic_particles(self):
        source = ('비밀번호: Example42; API 키는 DemoOnly93입니다.\r\n'
                  '비밀번호는 DemoOnly94 이고 토큰은 Sample17입니다.\n'
                  'DB_PASSWORD=DemoOnly32  api_key=Example13, access_token: "demo only 31"\n'
                  '암호：가상값29  비밀 키: "합성 값 30"')
        expected = ('비밀번호: 〔가림〕; API 키는 〔가림〕입니다.\r\n'
                    '비밀번호는 〔가림〕 이고 토큰은 〔가림〕입니다.\n'
                    'DB_PASSWORD=〔가림〕  api_key=〔가림〕, access_token: "〔가림〕"\n'
                    '암호：〔가림〕  비밀 키: "〔가림〕"')
        driver = self.check_copy(source, expected)
        for payload in ('Example42', '비밀번호: new-value', 'token=another-value', source):
            self.assertFalse(driver.safe_for_agent(payload))
            self.assertFalse(driver.safe_for_result(payload))
        self.assertEqual(driver.restore(expected), expected.encode())

    def test_unclosed_curly_quotes_scan_each_suffix_once_per_kind(self):
        source = ('Password: “Example\nPassword: ‘Example\n' * 64)
        with patch.object(credentials, '_COPY_QUOTED', wraps=credentials._COPY_QUOTED) as pattern:
            hits = list(credentials.copy_secret_spans(source))
            self.assertEqual(pattern.match.call_count, 2)
        self.assertEqual([source[a:b] for a, b, _ in hits], ['“Example', '‘Example'] * 64)
        self.assertTrue(all(optional for _, _, optional in hits))
        self.check_copy('Password: “two\nlines”\nToken: ‘Example’',
                        'Password: “〔가림〕”\nToken: ‘〔가림〕’')

    def test_structured_values_and_escaped_quotes(self):
        source = ('{"password":\r\n  "a \\"quoted\\" value", "secret": "test\\nonly"}\n'
                  '비밀번호:\n\n  "first line\nsecond line"\n'
                  'token: 〔가림〕 api-key=DemoType07\n'
                  'password=DemoOnly1&more')
        expected = ('{"password":\r\n  "〔가림〕", "secret": "〔가림〕"}\n'
                    '비밀번호:\n\n  "〔가림〕"\n'
                    'token: 〔가림〕 api-key=〔가림〕\npassword=〔가림〕')
        self.check_copy(source, expected)

    def test_provider_tokens_bearer_urls_and_key_blocks(self):
        for prefix, tail in [('sk-', 'X'*16), ('ghp_', 'a'*20), ('github_pat_', 'x'*22),
                             ('AKIA', 'B'*16), ('sk_live_', 'q'*17)]:
            with self.subTest(prefix=prefix):
                self.check_copy('A '+prefix+tail+' B', 'A '+MASK+' B')
        block = '-----BEGIN '+'PRIVATE KEY-----\nsynthetic demo only\n-----END '+'PRIVATE KEY-----'
        source = ('Authorization: Bearer '+'Z'*16+'+/=\n'
                  'https://demo:abc!xyz@localhost:8080/\n'+block+'\nDone')
        self.check_copy(source, 'Authorization: Bearer 〔가림〕\nhttps://demo:〔가림〕@localhost:8080/\n〔가림〕\nDone')
        self.check_copy('Authorization: Bearer Fake123+/=', 'Authorization: Bearer 〔가림〕')
        self.check_copy('Authorization: Bearer DemoOnly6 and more', 'Authorization: Bearer 〔가림〕 and more')

    def test_markers_are_local_to_their_values(self):
        for placeholder in ('〔가림〕', '〔Masked〕', '$'+'{DEMO_PASS}', '%DEMO_PASS%',
                            '<your-password>', '***', 'process.env.DEMO_PASS', '<redacted>'):
            with self.subTest(placeholder=placeholder):
                text = 'password='+placeholder+'; token=DemoOnly17'
                driver = self.check_copy(text, 'password='+placeholder+'; token='+MASK)
                self.assertEqual(len(driver.hits), 1)
        self.check_copy('password=〔가림〕DemoOnly18', 'password='+MASK)
        self.check_copy('password=$'+'{DEMO_PASS}DemoOnly19', 'password='+MASK)
        self.check_copy('password=a', 'password='+MASK)
        self.check_copy('비밀번호는 〔가림〕.', '비밀번호는 〔가림〕.')
        driver = self.check_copy('token=Bearer ExampleOnly1234', 'token=Bearer '+MASK)
        self.assertFalse(driver.suggestions)
        for first in ('〔가림〕', 'DemoOnly11'):
            driver = self.check_copy('password='+first+' DemoOnly12', 'password=〔가림〕 DemoOnly12')
            self.assertEqual(len(driver.suggestions), 1)
            hit, = driver.suggestions
            self.assertEqual(driver.preview([(hit.start, hit.end)]), 'password=〔가림〕 〔가림〕')
        self.check_copy('password="〔가림〕"DemoOnly12', 'password="〔가림〕"〔가림〕')
        self.check_copy('https://host.invalid/?token=Demo13&x=1', 'https://host.invalid/?token=〔가림〕&x=1')
        self.check_copy('password=abc]Demo14', 'password='+MASK)
        value = 'ghp_' + 'A'*24
        driver = self.check_copy('api_key='+value, 'api_key='+MASK)
        self.assertEqual(len(driver.hits), 1)

    def test_overlap_with_existing_masks_aliases_and_manual_positions(self):
        data = '비밀번호: "DemoOnly10 alice@example.test"\n담당자: 홍가람'
        names = {'사람 A':'홍가람', '제품 B':'DemoOnly10'}
        driver = self.check_copy(data, '비밀번호: "〔가림〕"\n담당자: 사람 A', names=names)
        self.assertEqual(len(driver.mask_ranges(())), 1)
        self.assertEqual(driver.preview([(0, driver.hits[0].end)]), '〔가림〕"\n담당자: 사람 A')
        self.assertEqual(driver.restore(driver.candidate).decode(), '비밀번호: "〔가림〕"\n담당자: 홍가람')
        self.check_copy('https://user:abc!xyz@host.invalid/', 'https://user:〔가림〕/')

    def test_cells_keep_their_original_structural_bytes(self):
        source = ('User,Password,Total\r\n'
                  'test,"one ""two"",\nthree",120\r\n'
                  'example,〔가림〕,300\r\n')
        expected = 'User,Password,Total\r\ntest,"〔가림〕",120\r\nexample,〔가림〕,300\r\n'
        driver = self.check_copy(source, expected, kind='.csv')
        self.assertEqual(list(csv.reader(StringIO(driver.candidate)))[1], ['test', MASK, '120'])
        source = 'key,value\n비밀번호,"one, ""two"""\n요금제,기본\nmemo,"password=""one, two"""\n'
        self.check_copy(source, 'key,value\n비밀번호,"〔가림〕"\n요금제,기본\nmemo,"password=""〔가림〕"""\n',
                        kind='.csv')
        self.check_copy('| Password | Name |\n|---|---|\n| demo11 | keep |',
                        '| Password | Name |\n|---|---|\n| 〔가림〕 | keep |', kind='.md')
        self.check_copy('| Password | Other category |\n|---|---|\n| demo11 | keep |',
                        '| Password | Other category |\n|---|---|\n| 〔가림〕 | keep |', kind='.md')
        self.check_copy('| 비밀번호 | Demo11 |\n| 요금제 | 기본 |',
                        '| 비밀번호 | 〔가림〕 |\n| 요금제 | 기본 |', kind='.md')
        self.check_copy('토큰 | demo-09\n금액 | 2026', '토큰 | 〔가림〕\n금액 | 2026')
        self.check_copy(r'| Memo | API\_KEY=DemoOnly123 |', '| Memo | API\\_KEY=〔가림〕 |', kind='.md')

    def test_first_column_and_emphasized_labels_survive_recheck(self):
        for heading in ('Stage', '대상 시스템', 'Stage 2'):
            header = f'비밀번호,{heading}\r\n'
            self.check_copy(header+'Alpha123X,keep\r\nBeta234Y,keep2\r\n',
                            header+'〔가림〕,keep\r\n〔가림〕,keep2\r\n', kind='.csv')
        self.check_copy('password,Alpha\ntoken,Beta\n요금제,기본\n',
                        'password,〔가림〕\ntoken,〔가림〕\n요금제,기본\n', kind='.csv')
        data = '비밀번호,Alpha123X\n가격,기본\n'
        driver = self.check_copy(data, '비밀번호,〔가림〕\n가격,기본\n', kind='.csv')
        self.assertEqual([data[h.start:h.end] for h in driver.suggestions], ['가격'])
        for label in ('**password**:', '**password:**', '__비밀번호__:', '*토큰*은', '**API key**:'):
            with self.subTest(label=label):
                self.check_copy(label+' Alpha123X', label+' 〔가림〕', kind='.md')
        self.check_copy('**password:** \n  "Alpha123X"', '**password:** \n  "〔가림〕"', kind='.md')
        header = '| **비밀번호** | 분류 |\n|---|---|\n'
        self.check_copy(header+'| Alpha123X | 홍가람 |\n| Beta234Y | Keep |',
                        header+'| 〔가림〕 | 사람 A |\n| 〔가림〕 | Keep |', kind='.md',
                        names={'사람 A':'홍가람', '제품 B':'Alpha123X'})

    def test_internal_separators_and_independent_assignments(self):
        for separator in (',', ';', '|', "'", '"', '!', '#', '&'):
            with self.subTest(separator=separator):
                self.check_copy('password=Alpha123X'+separator+'Beta234Y', 'password=〔가림〕')
        self.check_copy('password=Alpha123X;token=Beta234Y', 'password=〔가림〕;token=〔가림〕')
        self.check_copy('비밀번호는 Alpha123X이며 API key는 Beta234Y입니다.',
                        '비밀번호는 〔가림〕이며 API key는 〔가림〕입니다.')
        driver = self.check_copy('password=Alpha123X;possibly', 'password=〔가림〕;possibly')
        self.assertEqual(len(driver.suggestions), 1)

    def test_recommendations_do_not_irreversibly_mask_ordinary_prose(self):
        data = ('비밀번호는 정기적으로 변경하세요.\n비밀번호는 8자 이상으로 설정하세요.\n'
                'The password is required.\nBearer authentication\n'
                '금액 120,000원, 주문 번호 4242424242424242, version 10.1.2.3')
        driver = self.check_copy(data, data)
        self.assertGreaterEqual(len(driver.suggestions), 2)
        self.assertFalse(driver.hits)
        self.assertTrue(driver.ready())

    def test_reviewer_can_mask_one_suggestion_or_cancel(self):
        source = '비밀번호는 확인 필요\n비밀번호는 정기적으로 변경하세요.\n토큰: DemoOnly33'
        for lang in ('ko', 'en'):
            frames = []
            def ask(frame):
                frames.append(frame)
                if len(frames) == 1:
                    self.assertIn('suggestions', dict(frame['actions']))
                    return dict(action='suggestions')
                if len(frames) == 2:
                    self.assertTrue(frame['selection'])
                    self.assertEqual([row[1] for row in frame['rows']], [False, False])
                    return dict(action='apply', selected=[True, False])
                return dict(action='accept')
            with self.subTest(lang=lang), patch('colvia.ui_language.language_status', return_value=dict(language=lang)):
                approved = Review(source.encode(), '.txt', {}, None, ask, scope='result.md', editable_names=True).finish()
                marker = '〔가림〕' if lang=='ko' else '〔Masked〕'
                self.assertEqual(approved.preview, f'비밀번호는 {marker}\n비밀번호는 정기적으로 변경하세요.\n토큰: {marker}')
                self.assertEqual(len(approved.offsets), 1)
        answers = iter(('suggestions', 'cancel'))
        self.assertIsNone(Review(source.encode(), '.txt', {}, None,
                                 lambda frame:dict(action=next(answers)), scope='result.md', editable_names=True).finish())

    def test_legacy_review_offers_uncertain_positions(self):
        answers = iter((1, [1, '1'], 0, 1))
        driver = PptxDriver('비밀번호는 확인 필요'.encode(), {}, lambda:None, source_type='.txt',
                            owner_confirm=lambda d:confirm_masks(d, decide=lambda frame:next(answers)))
        self.assertEqual(driver.prepare(), '비밀번호는 '+MASK)

    def test_requirements_are_reviewable_without_blocking_results(self):
        for label, text in (
            ('비밀번호', '9자 이상, 분기별 변경'), ('접근 토큰', '1시간 후 만료'),
            ('세션 토큰', '30분 미사용 시 만료'), ('비밀번호', '미정'),
            ('Password', 'At least 12 characters'), ('Access token', '30 minutes'),
            ('Session token', 'Expires after 1 hour'), ('Password', 'Required'),
            ('Password', 'At least 9 characters, changed quarterly'),
        ):
            for kind, source in (
                ('.md', f'| 항목 | 요구사항 |\n|---|---|\n| {label} | {text} |\n'),
                ('.csv', f'Item,Requirement\r\n{label},"{text}"\r\n'),
            ):
                with self.subTest(label=label, text=text, kind=kind):
                    driver = self.check_copy(source, source, kind=kind)
                    hit, = driver.suggestions
                    self.assertEqual(driver.document.source[hit.start:hit.end], text)
                    self.assertEqual(driver.preview([(hit.start, hit.end)]), source.replace(text, MASK))

        data = ('비밀번호는 90일마다 변경해야 한다.\n'
                '세션 토큰은 30분 동안 사용하지 않으면 만료되어야 한다.\n'
                '토큰은 30분 뒤 만료된다.\nPassword: required\nPassword: 12 characters')
        driver = self.check_copy(data, data)
        self.assertEqual(len(driver.suggestions), 5)
        self.assertTrue(prepared('요구사항').safe_for_result(data))

    def test_numbered_policy_rows_keep_the_label_and_mask_only_the_value(self):
        for field, title, password, token, length, expiry in (
            ('항목', '요구사항', '비밀번호', '접근 토큰', '9자 이상, 분기별 변경', '1시간 후 만료'),
            ('Item', 'Requirement', 'Password', 'Access token', '12 characters', '30 minutes'),
        ):
            rows = [('ID', field, title), ('SEC-05', password, length), ('SEC-06', token, expiry),
                    ('SEC-07', token, 'DemoOnly75'), ('SEC-08', 'Status', 'OK')]
            table = ['| '+' | '.join(row)+' |\n' for row in rows]
            md = table[0]+'|---|---|---|\n'+''.join(table[1:])
            data = StringIO()
            csv.writer(data).writerows(rows)
            for kind, source in (('.txt', md), ('.md', md), ('.csv', data.getvalue())):
                with self.subTest(kind=kind, title=title):
                    expected = source.replace('DemoOnly75', MASK)
                    driver = self.check_copy(source, expected, kind=kind)
                    self.assertEqual([source[h.start:h.end] for h in driver.suggestions], [length, expiry])
                    self.assertEqual(driver.restore(expected), expected.encode())
                    self.assertFalse(driver.safe_for_result(source))
            independent = prepared('example')
            self.assertTrue(independent.safe_for_result(md.replace('DemoOnly75', MASK)))
            self.assertFalse(independent.safe_for_result(md))

    def test_table_scope_empty_values_and_real_secret_columns(self):
        first = ('| User | Password | Role |\n|---|---|---|\n'
                 '|alice|DemoOnly72|keep|\n||DemoOnly73|keep|\n')
        second = ('  | ID | Item | Requirement |\n  |---|---|---|\n'
                  '  | 1 | Password | Required |\n  | 2 | Access token | 30 minutes |\n'
                  '  | 3 | Access token | DemoOnly74 |\n')
        for data in (first+'\n'+second, second+'Notes\n'+first):
            expected = data
            for n in (72,73,74):
                expected = expected.replace('DemoOnly'+str(n), MASK)
            self.check_copy(data, expected, kind='.md')
            self.assertFalse(prepared('report').safe_for_result(data))
        self.check_copy('User,Password,Role\nalice,DemoOnly72,keep\n,DemoOnly73,keep\n',
                        'User,Password,Role\nalice,〔가림〕,keep\n,〔가림〕,keep\n', kind='.csv')
        self.check_copy('x,notes,w\nuser,Password,kind\nalice,DemoOnly72,keep\n',
                        'x,notes,w\nuser,Password,kind\nalice,〔가림〕,keep\n', kind='.csv')

    def test_numbered_rows_without_a_separator_keep_both_orientations_safe(self):
        for kind, separator in (('.txt', ' | '), ('.csv', ',')):
            for title in ('Name', 'Category'):
                rows = ('1', 'Password', title), ('2', 'DemoOnly90', 'keep')
                source = ''.join(separator.join(row)+'\n' for row in rows)
                first = title if title == 'Name' else MASK
                expected = separator.join(('1', 'Password', first))+'\n'+separator.join(('2', MASK, 'keep'))+'\n'
                self.check_copy(source, expected, kind=kind)
            rows = (('R-1', 'Password', 'Required'), ('R-2', 'Access token', '1 hour'),
                    ('R-3', 'Password', 'DemoOnly91'), ('R-4', 'Status', 'OK'))
            source = ''.join(separator.join(row)+'\n' for row in rows)
            self.check_copy(source, source.replace('DemoOnly91', MASK), kind=kind)

    def test_policy_like_literals_still_require_masking(self):
        for source, expected in (
            ('password=required', 'password='+MASK),
            ('password=30분 and more', 'password='+MASK+' and more'),
            ('password: 30minutes', 'password: '+MASK),
            ('DB_PASSWORD: required', 'DB_PASSWORD: '+MASK),
            ('"password": "required"', '"password": "'+MASK+'"'),
            ('토큰: "1시간 후 만료"', '토큰: "'+MASK+'"'),
            ('비밀번호는 9자Test77 이며 초기값이다.', '비밀번호는 '+MASK+' 이며 초기값이다.'),
            ('토큰은 30분!Synthetic7', '토큰은 '+MASK),
            ('Password: 123456789', 'Password: '+MASK),
            ('| 비밀번호 | 9자 이상 DemoOnly991! |', '| 비밀번호 | '+MASK+' |'),
            ('| 접근 토큰 | 30분DemoOnly991! |', '| 접근 토큰 | '+MASK+' |'),
        ):
            with self.subTest(source=source):
                driver = self.check_copy(source, expected)
                self.assertFalse(driver.safe_for_result(source))
                self.assertFalse(prepared('보고서').safe_for_result(source))

        header = '| 시스템 | 비밀번호 |\n|---|---|\n'
        driver = self.check_copy(header+'| 운영 | DemoOnly991! |\n| 개발 | 미정 |',
                                 header+'| 운영 | '+MASK+' |\n| 개발 | 미정 |', kind='.md')
        self.assertEqual(len(driver.suggestions), 1)
        self.assertEqual(credentials.category('Password: required'), 'credential-assignment')

    def test_git_rules_are_unchanged(self):
        self.assertIsNone(credentials.category('비밀번호: DemoOnly13'))
        self.assertIsNone(credentials.category('password=$'+'{DEMO_PASS}'))
        self.assertEqual(credentials.category('password=〔가림〕'), 'credential-assignment')
        self.assertEqual(credentials.category('password=DemoOnly13'), 'credential-assignment')
