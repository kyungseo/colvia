"""The same table must be safe on intake, recheck and independent result review."""
import unittest

from test_pseudonym_person_fields import prepared


MASK = '〔가림〕'


def layouts(rows):
    for kind in ('.csv', '.txt', '.md'):
        yield kind, '\r\n'.join(','.join(row) for row in rows)
        if kind != '.csv':
            yield kind, '\n'.join(' | '.join(row) for row in rows)
            yield kind, '\n'.join('|'+'|'.join(row)+'|' for row in rows)


class PolicyColumns(unittest.TestCase):
    def check_table(self, kind, source, secrets):
        expected = source
        for secret in secrets:
            expected = expected.replace(secret, MASK)
        driver = prepared(source, kind)
        self.assertEqual(driver.candidate, expected)
        self.assertEqual(prepared(expected, kind).candidate, expected)
        self.assertEqual(driver.source, source.encode())
        self.assertTrue(driver.safe_for_agent(expected))
        self.assertEqual(driver.restore(expected), expected.encode())
        # Recheck as a generated Markdown result with no inherited deny list.
        independent = prepared('report')
        self.assertTrue(independent.safe_for_result(expected))
        for secret in secrets:
            literal = secret.replace('""', '"') if kind == '.csv' else secret
            self.assertFalse(driver.safe_for_result(literal))
            leaked = source
            for other in secrets:
                if secret != other:
                    leaked = leaked.replace(other, MASK)
            self.assertFalse(independent.safe_for_result(leaked))
        return driver

    def test_value_column_and_unheaded_rows_preserve_labels(self):
        for heading, key, token in (
            (('이름', '값', '비고'), '비밀번호', 'API 키'),
            (('구분', '내용', '비고'), '비밀번호', 'API 키'),
            (('Name', 'Value', 'Notes'), 'Password', 'API key'),
            ((), '비밀번호', 'API 키'),
        ):
            data = [(key, 'Sample7!x', '운영'), (token, 'Demo9!abc', '운영')]
            for kind, source in layouts(([heading] if heading else []) + data):
                with self.subTest(kind=kind, source=source):
                    self.check_table(kind, source, ('Sample7!x', 'Demo9!abc'))

    def test_two_fields_with_unrelated_rows(self):
        rows = [('비밀번호', 'Sample7!x'), ('메모', '운영용'), ('API 키', 'Demo9!abc')]
        for kind, source in layouts(rows):
            with self.subTest(kind=kind, source=source):
                self.check_table(kind, source, ('Sample7!x', 'Demo9!abc'))

    def test_policy_cells_are_reviewable_without_hiding_actual_values(self):
        rows = [('구분', '내용', '비고'), ('비밀번호', '9자 이상', '운영'),
                ('접근 토큰', '1시간 후 만료', '개발'), ('API 키', 'Demo9!abc', '시범')]
        for kind, source in layouts(rows):
            with self.subTest(kind=kind, source=source):
                driver = self.check_table(kind, source, ('Demo9!abc',))
                self.assertEqual([source[h.start:h.end] for h in driver.suggestions],
                                 ['9자 이상', '1시간 후 만료'])

    def test_a_real_secret_column_stays_protected(self):
        for heading in (('Password', 'Name', 'Notes'), ('Password', 'Stage', 'Notes')):
            rows = [heading, ('alpha', 'team', 'public'), ('1234', 'group', 'public')]
            for kind, source in layouts(rows):
                with self.subTest(kind=kind, source=source):
                    driver = self.check_table(kind, source, ('alpha', '1234'))
                    if heading[1] == 'Stage':
                        self.assertEqual([source[h.start:h.end] for h in driver.suggestions], ['Stage'])

    def test_generic_name_heading_does_not_weaken_a_later_column(self):
        for columns, values, secrets in (
            (('User', 'Password'), ('alice', 'alpha'), ('alpha',)),
            (('Password', 'Stage'), ('Sample7!x', 'beta'), ('Sample7!x',)),
            (('Password', 'User'), ('1234', 'bob'), ('1234',)),
            (('Password', 'Secret'), ('alpha', '1234'), ('alpha', '1234')),
        ):
            rows = [('Name', 'Value', 'Notes'), (*columns, 'Notes'), (*values, 'keep')]
            for kind, source in layouts(rows):
                with self.subTest(kind=kind, source=source):
                    self.check_table(kind, source, secrets)

    def test_quoted_values_and_embedded_csv_preserve_offsets(self):
        data = ('Name,Value,Notes\r\nPassword,"one, ""two""",ops\r\n'
                'Token,Demo9!abc,ops\r\n')
        for kind in ('.txt', '.md', '.csv'):
            source = data if kind == '.csv' else '표\r\n'+data+'End\n'
            with self.subTest(kind=kind):
                driver = self.check_table(kind, source, ('one, ""two""', 'Demo9!abc'))
                if kind != '.csv':
                    self.assertEqual([hit.location for hit in driver.hits], ['사본 3줄', '사본 4줄'])

    def test_adjacent_prose_does_not_swallow_pasted_rows(self):
        table = '이름,값,비고\r\n비밀번호,Sample7!x,운영\r\nAPI 키,Demo9!abc,운영'
        for text in ('본문입니다.', '예시, 안내', '문장, "사본"입니다.', '"열린,따옴표', '깨진",문장'):
            for kind in ('.txt', '.md'):
                with self.subTest(text=text, kind=kind):
                    source = '\r\n'.join((text, table, text))
                    driver = self.check_table(kind, source, ('Sample7!x', 'Demo9!abc'))
                    self.assertEqual([hit.location for hit in driver.hits], ['사본 3줄', '사본 4줄'])

    def test_invalid_line_separates_two_tables_without_losing_either(self):
        source = ('Password,User,Notes\nalpha,test,ops\n안내, "다른 표"입니다.\n'
                  '구분,내용,비고\n비밀번호,Sample7!x,운영\nAPI 키,Demo9!abc,운영')
        for kind in ('.txt', '.md'):
            with self.subTest(kind=kind):
                self.check_table(kind, source, ('alpha', 'Sample7!x', 'Demo9!abc'))

    def test_quotes_around_a_whole_pasted_table_do_not_hide_its_rows(self):
        table = '이름,값,비고\n비밀번호,Sample7!x,운영\nAPI 키,Demo9!abc,운영'
        for kind in ('.txt', '.md'):
            with self.subTest(kind=kind):
                source = '본문,"다음 표\n'+table+'\n끝",안내'
                driver = self.check_table(kind, source, ('Sample7!x', 'Demo9!abc'))
                self.assertEqual([hit.location for hit in driver.hits], ['사본 3줄', '사본 4줄'])
                # Preserve the outer interpretation for a real multiline value.
                source = 'User,Password,Notes\nuser,"one,\ntwo",ops'
                self.check_table(kind, source, ('one,\ntwo',))

    def test_offset_fields_numbered_gaps_and_inline_pairs(self):
        for rows in (
            [('1', '비밀번호', 'Sample7!x'), ('2', '서비스', '데모'), ('3', 'API 키', 'Demo9!abc')],
            [('서비스', '이름', '값'), ('메일', '비밀번호', 'Sample7!x'), ('앱', 'API 키', 'Demo9!abc')],
            [('비밀번호', 'Sample7!x', 'API 키', 'Demo9!abc')],
            [('Name', 'Password', 'API key'), ('app', 'Sample7!x', 'Demo9!abc')],
        ):
            for kind, source in layouts(rows):
                with self.subTest(kind=kind, source=source):
                    self.check_table(kind, source, ('Sample7!x', 'Demo9!abc'))
        self.check_table('.csv', '서비스,이름,값\n메일,비밀번호,"one, ""two"""', ('one, ""two""',))
        for kind in ('.txt', '.md'):
            source = '| 비밀번호 | Sample7!x |\n|---|---|\n| API 키 | Demo9!abc |'
            self.check_table(kind, source, ('Sample7!x', 'Demo9!abc'))

    def test_name_value_policy_keeps_the_next_label(self):
        for rows, secrets in (
            ([('이름', '값', '비고'), ('비밀번호', '9자 이상', '필수'), ('계정 잠금', '5회 실패', '필수')], ()),
            ([('구분', 'Name', 'Value'), ('A', 'Password', '12 characters with symbols'),
              ('B', 'API key', 'Demo9!abc')], ('Demo9!abc',)),
        ):
            for kind, source in layouts(rows):
                with self.subTest(kind=kind, source=source):
                    driver = self.check_table(kind, source, secrets)
                    self.assertEqual([source[h.start:h.end] for h in driver.suggestions],
                                     ['12 characters with symbols' if secrets else '9자 이상'])

    def test_short_vertical_values_and_ordinary_pairs(self):
        for secret in ('alpha', '1234', 'Sample7!x', 'Sample7*x'):
            for kind, source in layouts([('Password', 'Stage'), (secret, 'beta')]):
                with self.subTest(kind=kind, source=source):
                    driver = self.check_table(kind, source, (secret,))
                    self.assertEqual([source[h.start:h.end] for h in driver.suggestions], ['Stage'])
        for kind in ('.txt', '.md'):
            self.check_table(kind, 'Password | alpha\nMemo | ordinary', ('alpha',))
            self.check_table(kind, '비밀번호 | 1234\n설명 | 데모', ('1234',))
            self.check_table(kind, '암호|값\n1234|beta', ('1234',))
            self.check_table(kind, 'Example: password="alpha|beta"', ('alpha|beta',))
