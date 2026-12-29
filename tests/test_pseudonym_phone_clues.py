"""Synthetic contact hints. All offsets refer to the supplied local text."""

import unittest

from colvia.pseudonym_residuals import residuals


class PhoneClues(unittest.TestCase):
    def test_exact_range_in_both_languages(self):
        for prefix, number, suffix in (
            ('', '+44 20 7946 0958', ''),
            ('Contact: ', '+44 20 7946 0958', '.'),
            ('Call us at ', '+1 (202) 555-0124', ', please.'),
            ('Phone: ', '(202) 555-0124 ext. 17', ''),
            ('Mobile number = ', '+1-202-555-0124', ''),
            ('Tel. ', '(+44) 20 7946 0958', ''),
            ('📞 | 전화번호 | ', '０２ ００００ ００００', ' |'),
            ('전화: ', '+82 (0)2 0000 0000 (내선 17)', ''),
            ('연락처: ', '010 0000 0000', ''),
            ('휴대폰: ', '010-0000-0000', ''),
            ('문의\n', '+44\xa020\xa07946\xa00958', '\r\n'),
            ('팩스: ', '0000 0000', ''),
            ('Fax: ', '+999 0000 0000 0000', ''),
        ):
            with self.subTest(number=number):
                text = prefix + number + suffix
                self.assertEqual([(len(prefix), len(prefix + number), 'identifier')], list(residuals(text)))

    def test_never_join_unrelated_digits_or_cross_a_break(self):
        for text in (
            'Telephone: 000 0000', '전화: +999 0000 0000 00000',
            'Phone: 2026 12 27', 'Tel: 2026-12-27', '연락처: 27 12 2026', 'Tel: 12 27 2026',
            '예산: +1 000 000 000', '+1 000 000 000', 'USD +44 20 7946 0958',
            '전화: 0000 0000 원', 'Phone: 0000 0000 USD', 'Tel: 0000 0000 records',
            'Ports: 80 443 8080', '포트: 443 8443 80', 'Version: 12 34 56 78',
            'Policy: 0000 0000', '최소 12자리, 90일마다 변경', 'ID: +44 20 7946 0958',
            'Address: 44 20 7946 0958', '010 0000 0000', '예약 번호: 0000 0000',
            'Tel: +44 20       0958', 'Tel: +44 20\r\n7946 0958',
            '전화: 010 0000\t0000', 'Phone: 0000 | 0000', 'Tel: 0000 0000.12',
            'Tel: +44 20 7946 0958 443', 'Phone: 0000 0000/24', 'Tel: 0000 0000,000',
        ):
            with self.subTest(text=text):
                self.assertEqual([], list(residuals(text)))

    def test_regional_numbers_and_extensions_in_prose_not_bare_versions(self):
        for prefix, value in (('Reach us at ', '404.555.0100'),
                              ('Contact: ', '206-555-0126 ext. 42'),
                              ('대표 번호는 ', '(303) 555-0122 내선 52'),
                              ('Call ', '(202) 555 0120'),
                              ('| ', '(212) 555-0195 x18')):
            text = prefix + value + '.'
            self.assertEqual([(len(prefix), len(prefix)+len(value), 'identifier')], list(residuals(text)))
        for text in ('Release 404.555.0100', 'v404.555.0123', 'host 192.168.123.10',
                     'on 404.555.0100.7', 'on 404.555.0100 USD'):
            self.assertFalse(any(text[a:b] == '404.555.0100' for a,b,_ in residuals(text)))

    def test_other_hints_keep_their_own_spans_and_priority(self):
        text = ('Client: Garden of Waves Phone: +44 20 7946 0958; '
                'API Key: Demo; 연락처: 02 0000 0000 | 192.0.2.42\n'
                '발주처: 파랑 돌길, 전화: +1 (202) 555-0124\n'
                'API Key: +44 20 7946 0958')
        self.assertEqual([
            ('Garden of Waves', 'context'), ('+44 20 7946 0958', 'identifier'),
            ('Demo', 'sensitive'), ('02 0000 0000', 'identifier'), ('192.0.2.42', 'identifier'),
            ('파랑 돌길', 'context'), ('+1 (202) 555-0124', 'identifier'), ('+44', 'sensitive'),
        ], [(text[a:b], k) for a, b, k in residuals(text)])


if __name__ == '__main__':
    unittest.main()
