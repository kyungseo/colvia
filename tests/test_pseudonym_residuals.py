"""Local review hints have no authority to edit or approve text."""
import unittest

from colvia.pseudonym_residuals import residuals


class ResidualHints(unittest.TestCase):
    def ranges(self, text):
        hits = list(residuals(text))
        end = 0
        for i, j, kind in hits:
            self.assertTrue(end <= i < j <= len(text))
            self.assertFalse(any(c.isspace() for c in text[i:j]))
            self.assertIn(kind, ('sensitive', 'identifier', 'context'))
            end = j
        return [(text[i:j], kind) for i, j, kind in hits]

    def test_order_and_character_offsets_survive_blanked_ranges(self):
        prefix = '🔍 발주기관:            👩🏽\n'
        text = prefix + 'ＡＢ－３４은 Xr87이며,\t  Xr87\n검토: Xr87'
        self.assertEqual([(len(prefix), len(prefix)+5, 'identifier'),
                          *((i, i+4, 'identifier') for i in
                            (text.index('Xr87'), text.index('Xr87\n'), text.rindex('Xr87')))],
                         list(residuals(text)))
        self.assertEqual([], self.ranges('Token:          process\n계정:        후속 확인\n또는\n      '))

    def test_rows_do_not_become_headings_or_capture_across_empty_cells(self):
        text = ('| 계정 | 비밀번호 | 담당자 |\n| API 키 | 설명 | 연락처 |\n'
                '| API 키 | 가상두루 |  \u2192 \u2192 |\n| Account | trial | |\n'
                '| user_id |         | first |\n| 업체 | 이름 | 부서 |')
        self.assertEqual([('가상두루', 'sensitive'), ('trial', 'identifier')], self.ranges(text))

    def test_credential_value_beats_overlapping_number_path_and_mixed_form(self):
        for text, raw in (('JWT 시크릿: 가상문구', '가상문구'), ('API_KEY=demo88_b', 'demo88_b'),
                          ('Authorization: Bearer sampleValue', 'sampleValue'),
                          ('"client_secret": "sampleOnly"', 'sampleOnly'),
                          ('JWT failed: abc.def.invalid', 'abc.def.invalid'),
                          ('Demo$Only', 'Demo$Only'),
                          ('계좌번호: 0000012345', '0000012345'), ('OTP: 0000', '0000'),
                          ('Token: path/unlisted', 'path/unlisted'),
                          ('Xx4!_a@b', 'Xx4!_a@b'), ('eyJdemo.bad.stub', 'eyJdemo.bad.stub'),
                          ('/keys/synthetic.pem', '/keys/synthetic.pem'),
                          ('https://docs.invalid/view?demo=0', 'https://docs.invalid/view?demo=0')):
            with self.subTest(text=text):
                self.assertEqual([(raw, 'sensitive')], self.ranges(text))

    def test_plain_and_labelled_identifiers_and_context(self):
        text = ('서비스 web-39 git_workflow 940001\n아이디: sampleonly\n'
                '000-88-99999.\n사번: 42\nCompany: Sampleworks\n제안사: 가상조직')
        self.assertEqual([('999000', 'identifier')], self.ranges('normal,999000,trial'))
        self.assertEqual([(v, 'identifier') for v in (
            'web-39', 'git_workflow', '940001', 'sampleonly', '000-88-99999', '42')]
            + [('Sampleworks', 'context'), ('가상조직', 'context')], self.ranges(text))

    def test_paths_keep_delimiters_inside_the_value_only(self):
        paths = ('/var/demo/run', 'team/config.yml', '../test.py', '~/private',
                 r'D:\예시\문서.txt', r'\\server\share\reports', 's3://bucket/prefix',
                 'https://first.invalid/path', 'https://second.invalid/path')
        for glue in (' ', '\n', '↵', '|', ', '):
            self.assertEqual([(v, 'identifier') for v in paths], self.ranges(glue.join(paths)))

    def test_ordinary_counts_standards_and_labels_are_not_identifiers(self):
        examples = (
            'HTTP/2 443/TCP TCP/443 53/udp UDP/53 8443 IPv4 IPv6 TCP/IP CI/CD X.509 TLSv1.3',
            'UTF-8 RFC3339 ISO-27001 ISO/IEC 27001 AES-256 SHA256 Base64 HTML5 OAuth2 SAML2.0',
            'SEC-01 REQ-123 SFR-004 24/7 2025-02-01 20250201 v2.0.0 0.7.1 UTC+0900',
            '1,000,000원 200000원 270000건 170000 bytes 1000000 records 00000 100000MB 160Mbps',
            '단가: 430000 USD 7290000 999999 tickets 2023-2025 +12345 name______ JWT_SECRET',
            'password: required | Account | Name | Status | API key | Description |',
            '비밀번호: 미정\n아이디: 없음\n기관명: 미지정\n회사명:          확인 필요',
            'Use a key, API_KEY, access-token, user_id, or client_secret. Do not reuse passwords.',
        )
        for example in examples:
            with self.subTest(example=example):
                self.assertEqual([], self.ranges(example))

    def test_many_identifiers_have_no_implicit_cutoff_or_deduplication(self):
        text = 'demo45 ____\n'*4097
        hits = list(residuals(text))
        self.assertEqual(4097, len(hits))
        self.assertEqual((len(text)-12, len(text)-6, 'identifier'), hits[-1])
        self.assertEqual([], list(residuals('')))


if __name__ == '__main__':
    unittest.main()
