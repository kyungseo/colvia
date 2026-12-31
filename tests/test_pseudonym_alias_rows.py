"""A registered name is a value in a role row, never a column heading."""
import unittest

from test_pseudonym_person_fields import prepared


def layouts(rows):
    yield '.txt', '\n'.join(' | '.join(row) for row in rows)
    yield '.md', '\n'.join('| ' + ' | '.join(row) + ' |' for row in rows)
    yield '.csv', '\r\n'.join(','.join(f'"{cell}"' for cell in row) for row in rows)


class AliasRowsTests(unittest.TestCase):
    def test_role_value_never_turns_next_row_key_into_a_name(self):
        for kind, data in layouts([('담당자', '홍가람'), ('요금제', '기본')]):
            for alias in ('사람 A', 'Person B', None):
                with self.subTest(kind=kind, alias=alias):
                    driver = prepared(data, kind, {alias:'홍가람'} if alias else {})
                    expected = data.replace('홍가람', alias or '〔가림〕')
                    self.assertEqual(driver.candidate, expected)
                    self.assertTrue(driver.safe_for_agent(expected))
                    self.assertEqual(driver.restore(expected), (data if alias else expected).encode())

    def test_real_header_survives_an_alias_in_a_data_row(self):
        for kind, data in layouts([('담당자', '금액'), ('홍가람', '100'), ('이구름', '200')]):
            with self.subTest(kind=kind):
                driver = prepared(data, kind, {'Person B':'홍가람'})
                expected = data.replace('홍가람', 'Person B').replace('이구름', '〔가림〕')
                self.assertEqual(driver.candidate, expected)
                self.assertTrue(driver.safe_for_result(expected))
                self.assertFalse(driver.safe_for_result(data))

    def test_literal_alias_is_not_a_registered_replacement(self):
        data = '담당자 | 사람 A\n이구름 | 기본'
        self.assertIn('〔가림〕 | 기본', prepared(data).candidate)
        data += '\n이름: 홍가람'
        driver = prepared(data, mapping={'사람 A':'홍가람'})
        self.assertIn('담당자 | 〔가림〕', driver.candidate)
        self.assertIn('이름: 사람 A', driver.candidate)
