"""Self-contained two-language checks for the seven local copy readers."""

from collections import Counter
import csv
from io import StringIO
import unittest
from xml.sax.saxutils import escape

from colvia._copydesk.engine.copy_ooxml import A, BASE, R, RT
from colvia.platforms.pdf_owner_text import available as pdf_available
from colvia.pseudonym_document import Document
from test_office_shape_notices import _office, _relationships
from test_pdf_table_recovery import _stream
from test_pseudonym_document_structure import cell, row, table, word
from test_pseudonym_table import workbook


# All values are made up. The email uses a reserved domain, and the
# phone numbers are a reserved example and an all-zero subscriber.
_EXAMPLES = {
    'en': (
        ('Field', 'Value'),
        ('Company', 'Juniper Kite Studio Ltd.'),
        ('Project manager', 'Mira Fern'),
        ('Phone', '202-555-0116'),
        ('Email', 'reader@lantern.invalid'),
        ('Passport number', 'Z00000000'),
        ('Milestone', 'The paper model is due on Tuesday.'),
    ),
    'ko': (
        ('항목', '내용'),
        ('업체명', '구름빛모형연구소'),
        ('성명', '고마루'),
        ('전화번호', '010-0000-0000'),
        ('이메일', 'reader@lantern.invalid'),
        ('여권번호', 'Z00000001'),
        ('일정', '화요일까지 종이 모형을 만듭니다.'),
    ),
}
_EXPECTED_KINDS = ('organization', 'person', 'phone', 'email', 'number')


def _plain(rows):
    return '\n'.join(f'{label}: {value}' for label, value in rows[1:]).encode()


def _markdown(rows):
    lines = [f'| {label} | {value} |' for label, value in rows]
    lines.insert(1, '| --- | --- |')
    return '\n'.join(lines).encode()


def _csv(rows):
    out = StringIO(newline='')
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


def _word(rows):
    return word(table(*(row(*(cell(escape(value)) for value in pair)) for pair in rows)))


def _slide(rows):
    namespace = BASE + 'presentationml/2006/main'
    matrix = ''.join('<a:tr>' + ''.join(
        f'<a:tc><a:txBody><a:p><a:r><a:t>{escape(value)}</a:t></a:r></a:p></a:txBody></a:tc>'
        for value in pair) + '</a:tr>' for pair in rows)
    return _office(
        'ppt/presentation.xml',
        f'<p:presentation xmlns:p="{namespace}" xmlns:r="{R[1:-1]}">'
        '<p:sldIdLst><p:sldId r:id="s"/></p:sldIdLst>'
        '<p:sldSz cx="9144000" cy="6858000"/></p:presentation>',
        (
            ('ppt/_rels/presentation.xml.rels', _relationships(('s', RT+'slide', 'slides/slide1.xml'))),
            ('ppt/slides/slide1.xml',
             f'<p:sld xmlns:p="{namespace}" xmlns:a="{A[1:-1]}"><p:cSld><p:spTree>'
             '<p:graphicFrame><p:xfrm><a:off x="0" y="0"/>'
             '<a:ext cx="8200000" cy="6000000"/></p:xfrm>'
             f'<a:graphic><a:graphicData><a:tbl>{matrix}</a:tbl></a:graphicData></a:graphic>'
             '</p:graphicFrame></p:spTree></p:cSld></p:sld>'),
        ),
    )


def _pdf(rows):
    # A standard Korean CID font covers both languages
    # without requiring a font download or a document-writing dependency.
    operators = ['18 194 560 196 re S', '176 194 m 176 390 l S']
    for index, (label, value) in enumerate(rows):
        y = 370 - index * 28
        for x, text in ((25, label), (184, value)):
            glyphs = text.encode('utf-16-be').hex()
            operators.append(f'BT /F 8 Tf {x} {y} Td <{glyphs}> Tj ET')
        if index:
            border = y + 19
            operators.append(f'18 {border} m 578 {border} l S')
    # This pixel outside the table is intentionally absent from the copy.
    operators.append('q 12 0 0 12 25 150 cm /Im Do Q')
    objects = (
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 420] /Contents 4 0 R '
        b'/Resources << /Font << /F 5 0 R >> /XObject << /Im 7 0 R >> >> >>',
        _stream('\n'.join(operators).encode('ascii')),
        b'<< /Type /Font /Subtype /Type0 /BaseFont /HYSMyeongJo-Medium /Encoding /UniKS-UCS2-H '
        b'/DescendantFonts [6 0 R] >>',
        b'<< /Type /Font /Subtype /CIDFontType0 /BaseFont /HYSMyeongJo-Medium /DW 1000 '
        b'/CIDSystemInfo << /Registry (Adobe) /Ordering (Korea1) /Supplement 1 >> /FontDescriptor 8 0 R >>',
        b'<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray '
        b'/BitsPerComponent 8 /Length 1 >>\nstream\n\x80\nendstream',
        b'<< /Type /FontDescriptor /FontName /HYSMyeongJo-Medium /Flags 4 '
        b'/FontBBox [-120 -250 1020 920] /ItalicAngle 0 /Ascent 850 '
        b'/Descent -150 /CapHeight 700 /StemV 80 >>',
    )
    output = bytearray(b'%PDF-1.4\n')
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output += b'%d 0 obj\n%s\nendobj\n' % (index, obj)
    xref = len(output)
    output += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    for offset in offsets:
        output += b'%010d 00000 n \n' % offset
    output += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, xref)
    return bytes(output)


class PseudonymFormatMatrix(unittest.TestCase):
    def assert_copy_cells(self, suffix, make_source):
        for document_language, rows in _EXAMPLES.items():
            source = make_source(rows)
            values = [value for _, value in rows[1:-1]]
            expected_hits = Counter((kind, value, index < 2)
                                    for index, (kind, value) in enumerate(zip(_EXPECTED_KINDS, values, strict=True)))
            visible = [label for label, _ in rows[1:]] + [rows[-1][1]]
            if suffix != '.txt':
                visible.extend(rows[0])
            for ui_language in _EXAMPLES:
                with self.subTest(format=suffix, document_language=document_language, ui_language=ui_language):
                    document = Document.extract(source, suffix, ui_language)
                    for value in values:
                        self.assertEqual(1, document.original.count(value), f'extracted {value!r}')
                        self.assertNotIn(value, document.text)
                    self.assertEqual(expected_hits, Counter(
                        (hit.kind, document.original[hit.start:hit.end], hit.reversible)
                        for hit in document.detections.values()))
                    self.assertCountEqual(values[:2], document.mapping.values())
                    for text in visible:
                        self.assertIn(text, document.original)
                        self.assertEqual(document.original.count(text), document.text.count(text), text)
                    if suffix == '.pdf':
                        self.assertTrue(document.notice)
                        self.assertEqual((1,), document.omitted_pages)
                        notice = '그림 내용 제외' if ui_language == 'ko' else 'image omitted'
                        self.assertIn(notice, document.text)
                        self.assertEqual({1: ('page', 1)}, document.sections)
                    else:
                        self.assertFalse(document.notice)
                        self.assertEqual((), document.omitted_pages)

    def test_txt(self):
        self.assert_copy_cells('.txt', _plain)

    def test_markdown(self):
        self.assert_copy_cells('.md', _markdown)

    def test_csv(self):
        self.assert_copy_cells('.csv', _csv)

    def test_docx(self):
        self.assert_copy_cells('.docx', _word)

    def test_xlsx(self):
        self.assert_copy_cells('.xlsx', workbook)

    def test_pptx(self):
        self.assert_copy_cells('.pptx', _slide)

    @unittest.skipUnless(pdf_available(), 'requires PDF dependencies staged alongside the product')
    def test_pdf(self):
        self.assert_copy_cells('.pdf', _pdf)
