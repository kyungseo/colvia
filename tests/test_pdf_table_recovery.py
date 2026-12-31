"""Exercise PDF table recovery with a small PDF generated entirely in this test."""
from importlib.util import find_spec
import unittest

from colvia._copydesk.engine.copy_names import PreviewError, validate_text
from colvia._copydesk.pdf_regions import read_regions
from colvia.platforms.pdf_owner_text import _report, available, extract
from colvia.pseudonym_detection import detect


def _stream(value):
    return b'<< /Length %d >>\nstream\n' % len(value) + value + b'\nendstream'


def _pdf(content):
    # The same font maps an unreadable glyph, a discretionary hyphen,
    # and controls that should read as spaces in the current path.
    cmap = b"""begincmap
1 begincodespacerange
<00> <FF>
endcodespacerange
4 beginbfchar
<51> <FFFD>
<58> <00AD>
<59> <200E>
<5A> <0001>
endbfchar
endcmap"""
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
        (b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 280 320] /Contents 4 0 R'
         b' /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>'),
        _stream(content),
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 7 0 R >>',
        _stream(cmap),
    ]
    raw = bytearray(b'%PDF-1.4\n')
    offsets = []
    for position, obj in enumerate(objects, 1):
        offsets.append(len(raw))
        raw += b'%d 0 obj\n' % position + obj + b'\nendobj\n'
    xref = len(raw)
    raw += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    for offset in offsets:
        raw += b'%010d 00000 n \n' % offset
    raw += b'trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, xref)
    return bytes(raw)


_BODY = br'''BT /F1 11 Tf 20 292 Td (Introduction \(cid:12\)) Tj ET
BT /F2 11 Tf 20 174 Td (FirstZline) Tj ET
BT /F2 11 Tf 20 159 Td (NextYline) Tj ET
'''

_READABLE_TABLE = b'''20 200 236 60 re S
20 224 m 256 224 l S
120 200 m 120 224 l S
BT /F1 10 Tf 25 244 Td (Wrapped) Tj ET
BT /F1 10 Tf 25 231 Td (heading) Tj ET
BT /F1 10 Tf 25 208 Td (Left) Tj ET
BT /F1 10 Tf 124 208 Td (Right) Tj ET
'''

_UNREADABLE_TABLE = b'''20 50 236 90 re S
20 95 m 256 95 l S
120 50 m 120 140 l S
BT /F1 10 Tf 25 110 Td (Table content) Tj ET
BT /F2 10 Tf 124 110 Td (Q) Tj ET
'''


@unittest.skipUnless(find_spec('pdfplumber'), 'requires the PDF extraction runtime')
class PdfTableRecoveryTest(unittest.TestCase):
    def test_wrapped_and_merged_cells_and_body_order(self):
        raw = _pdf(_BODY + _READABLE_TABLE)
        regions, _ = read_regions(raw)
        self.assertEqual([('text', 'Introduction (cid:12)'), ('table', 'Wrapped heading · '),
                          ('text', 'First line'), ('text', 'Next line')],
                         [(region.kind, region.text) for region in regions])
        self.assertEqual((('Wrapped heading', ''), ('Left', 'Right')), regions[1].rows)
        self.assertEqual([], _report(raw)['notes'])

        old, _ = read_regions(raw, legacy=True)
        self.assertEqual([(1, 'unreadable', (0, 0, 280, 320))],
                         [(region.page, region.kind, region.bounds) for region in old])
        self.assertIsNotNone(old[0].read_issue)

    def test_wrapped_contact_and_discretionary_hyphen_in_cells(self):
        raw = _pdf(b'''20 200 236 74 re S
20 247 m 256 247 l S
120 200 m 120 274 l S
BT /F1 10 Tf 25 258 Td (Detail) Tj ET
BT /F1 10 Tf 124 258 Td (Description) Tj ET
BT /F1 10 Tf 25 234 Td (010-) Tj ET
BT /F1 10 Tf 25 221 Td (0000-) Tj ET
BT /F1 10 Tf 25 208 Td (0000) Tj ET
BT /F2 10 Tf 124 234 Td (interX) Tj ET
BT /F2 10 Tf 124 221 Td (national proXject) Tj ET
BT /F1 10 Tf 124 208 Td (team) Tj ET
''')
        regions, _ = read_regions(raw)
        sample = '-'.join(('010', '0000', '0000'))
        self.assertEqual((('Detail', 'Description'), (sample, 'inter-national pro-ject team')),
                         regions[0].rows)
        for language in ('ko', 'en'):
            with self.subTest(language=language):
                body = _report(raw, english=language == 'en')['text']
                hits = detect(body, kind='pdf', language=language)
                self.assertEqual([('phone', sample)],
                                 [(hit.kind, body[hit.start:hit.end]) for hit in hits])
                self.assertFalse(hits[0].reversible)

    def test_discretionary_hyphen_in_body_preserves_legacy_glyph(self):
        raw = _pdf(b'''BT /F2 11 Tf 20 292 Td (010X0000X) Tj ET
BT /F1 11 Tf 20 277 Td (0000) Tj ET
''')
        body = _report(raw)['text']
        self.assertIn('010-0000-\n0000', body)
        self.assertEqual([('phone', '010-0000-\n0000')],
                         [(hit.kind, body[hit.start:hit.end]) for hit in detect(body, kind='pdf')])
        old, _ = read_regions(raw, legacy=True)
        self.assertEqual(['010\u00ad0000\u00ad', '0000'], [region.text for region in old])

    def test_unreadable_table_does_not_remove_neighbours(self):
        raw = _pdf(_BODY + _READABLE_TABLE + _UNREADABLE_TABLE)
        regions, _ = read_regions(raw)
        omitted = regions[-1]
        self.assertEqual(('unreadable', (20, 180, 256, 270)), (omitted.kind, omitted.bounds))
        self.assertIsNotNone(omitted.read_issue)

        report = _report(raw)
        self.assertEqual({'text': '## 원본 1쪽\nIntroduction (cid:12)\nWrapped heading | \n'
                                  'Left | Right\nFirst line\nNext line\n',
                          'notes': [[6, 1, '〔원본 1쪽 확인 · 읽지 못한 표 제외〕']],
                          'sections': [1]}, report)
        self.assertNotIn('Table content', report['text'])

        old, _ = read_regions(raw, legacy=True)
        self.assertEqual(['unreadable'], [region.kind for region in old])
        self.assertIsNone(old[0].read_issue)

    def test_uncovered_slot_is_not_a_merged_cell(self):
        incomplete_table = b'''20 50 100 90 re S
120 95 136 45 re S
20 95 m 120 95 l S
BT /F1 10 Tf 25 110 Td (Uncertain left) Tj ET
BT /F1 10 Tf 130 110 Td (Uncertain right) Tj ET
'''
        report = _report(_pdf(_BODY + incomplete_table))
        self.assertEqual([[4, 1, '〔원본 1쪽 확인 · 읽지 못한 표 제외〕']], report['notes'])
        self.assertNotIn('Uncertain', report['text'])
        self.assertTrue(report['text'].endswith('First line\nNext line\n'))

    def test_owner_worker_transports_omission_and_legacy_location(self):
        if not available():
            self.skipTest('requires PDF dependencies staged alongside the product')
        raw = _pdf(_BODY + _READABLE_TABLE + _UNREADABLE_TABLE)
        text, notes, sections = extract(raw, lambda: None, with_sections=True)
        self.assertIn('Left | Right', text)
        self.assertEqual({6: (1, '〔원본 1쪽 확인 · 읽지 못한 표 제외〕')}, notes)
        self.assertEqual({1: ('page', 1)}, sections)

        from colvia.platforms.pdf_owner_text import PdfResourceLimit
        with self.assertRaises(PdfResourceLimit) as raised:
            extract(raw, lambda: None, with_sections=True, legacy=True)
        self.assertEqual('pdf-no-text', str(raised.exception))

    def test_controls_become_spaces_and_paragraph_lines_stay_separate(self):
        raw = _pdf(_BODY)
        report = _report(raw)
        self.assertTrue(report['text'].endswith('First line\nNext line\n'))
        validate_text(report['text'])

        old, _ = read_regions(raw, legacy=True)
        self.assertEqual(['First\x01line', 'Next\u200eline'], [r.text for r in old[-2:]])
        with self.assertRaises(PreviewError):
            validate_text(old[-1].text)

    def test_unmapped_prose_keeps_original_page_omission(self):
        raw = _pdf(_BODY + b'BT /F2 11 Tf 20 80 Td (Q) Tj ET\n')
        regions, _ = read_regions(raw)
        self.assertEqual(['unreadable'], [region.kind for region in regions])
        self.assertEqual((0, 0, 280, 320), regions[0].bounds)
        self.assertIsNone(regions[0].read_issue)
