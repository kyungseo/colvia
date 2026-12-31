"""Regression checks for bounded, location-only Office omission metadata."""

from io import BytesIO
import unittest
from zipfile import ZipFile

from colvia._copydesk.engine.copy_office import VISIBLE_OMISSIONS, extract_bytes
from colvia._copydesk.engine.copy_ooxml import A, BASE, R, REL, RT, S, W
from colvia.pseudonym_document import Document


MC = 'http://schemas.openxmlformats.org/markup-compatibility/2006'
VML = 'urn:schemas-microsoft-com:vml'
XDR = BASE + 'drawingml/2006/spreadsheetDrawing'
COMMENTS_EX = 'http://schemas.microsoft.com/office/word/2012/wordml'
COMMENTS_ID = 'http://schemas.microsoft.com/office/word/2016/wordml/cid'


def _relationships(*links):
    return (f'<Relationships xmlns="{REL[1:-1]}">' + ''.join(
        f'<Relationship Id="{ident}" Type="{kind}" Target="{path}"/>'
        for ident, kind, path in links
    ) + '</Relationships>')


def _office(main, document, parts=()):
    result = BytesIO()
    with ZipFile(result, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('_rels/.rels', _relationships(('main', RT+'officeDocument', main)))
        archive.writestr(main, document)
        for name, content in parts:
            archive.writestr(name, content)
    return result.getvalue()


def _word(body, parts=()):
    return _office('word/document.xml',
                   f'<w:document xmlns:w="{W[1:-1]}" xmlns:a="{A[1:-1]}" '
                   f'xmlns:mc="{MC}" xmlns:v="{VML}"><w:body>{body}</w:body></w:document>', parts)


def _paragraph(text):
    return f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'


def _notes(kind, body):
    return f'<w:{kind}s xmlns:w="{W[1:-1]}">{body}</w:{kind}s>'


def _book(drawing, rows=(('Public cell',),)):
    sheet_data = ''.join(
        f'<row r="{index}">' + ''.join(
            f'<c r="{column}{index}" t="inlineStr"><is><t>{value}</t></is></c>'
            for column, value in zip('AB', row) if value
        ) + '</row>'
        for index, row in enumerate(rows, 1)
    )
    return _office('xl/workbook.xml',
                   f'<workbook xmlns="{S[1:-1]}" xmlns:r="{R[1:-1]}">'
                   '<sheets><sheet name="Local tab" sheetId="1" r:id="s"/></sheets></workbook>', (
        ('xl/_rels/workbook.xml.rels', _relationships(('s', RT+'worksheet', 'worksheets/sheet1.xml'))),
        ('xl/worksheets/sheet1.xml',
         f'<worksheet xmlns="{S[1:-1]}" xmlns:r="{R[1:-1]}">'
         f'<sheetData>{sheet_data}</sheetData>'
         '<drawing r:id="d"/></worksheet>'),
        ('xl/worksheets/_rels/sheet1.xml.rels', _relationships(('d', RT+'drawing', '../drawings/drawing1.xml'))),
        ('xl/drawings/drawing1.xml', f'<xdr:wsDr xmlns:xdr="{XDR}" xmlns:a="{A[1:-1]}">{drawing}</xdr:wsDr>'),
    ))


def _shape(text):
    return f'<xdr:sp><xdr:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></xdr:txBody></xdr:sp>'


class OfficeShapeNotices(unittest.TestCase):
    def test_word_box_records_one_location_from_markup_fallback(self):
        text_box = '<w:pict><v:shape><v:textbox><w:txbxContent>' + _paragraph('Local box text') + (
            '</w:txbxContent></v:textbox></v:shape></w:pict>'
        )
        drawing = ('<mc:AlternateContent><mc:Choice Requires="v">' + text_box
                   + '</mc:Choice><mc:Fallback>' + text_box + '</mc:Fallback></mc:AlternateContent>')
        source = _word(_paragraph('Read first.') + '<w:p><w:r>' + drawing + '</w:r></w:p>' + _paragraph('Read last.'))
        for lang, place in (('ko', '2문단'), ('en', 'paragraph 2')):
            with self.subTest(language=lang):
                body, counts = extract_bytes(source, '.docx', lang, lambda _: 'n')
                self.assertEqual(body, 'Read first.\nRead last.\n')
                self.assertEqual(counts['declined_text_box'], 1)
                self.assertEqual(counts.locations, {'declined_text_box': [place]})
                self.assertNotIn('Local box text', repr(counts.locations))

    def test_word_drawing_text_is_reported_without_changing_the_reading(self):
        for drawing in (
            '<w:drawing><a:p><a:r><a:t>Local drawing text</a:t></a:r></a:p></w:drawing>',
            '<w:pict><v:shape><v:textpath string="Local drawing text"/></v:shape></w:pict>',
        ):
            with self.subTest(drawing=drawing):
                source = _word(_paragraph('Body') + '<w:p><w:r>' + drawing + '</w:r></w:p>')
                current, counts = extract_bytes(source, '.docx', 'en', lambda _: 'n')
                previous, legacy = extract_bytes(source, '.docx', 'en', lambda _: 'n', legacy_omissions=True)
                self.assertEqual(current, previous)
                self.assertNotIn('Local drawing text', current)
                self.assertEqual(counts.locations, {'text_shape': ['paragraph 2']})
                self.assertEqual(legacy.locations, {'objects': ['paragraph 2']})

    def test_word_read_notes_have_no_visible_omission(self):
        source = _word(
            '<w:p><w:r><w:t>Body text</w:t><w:footnoteReference w:id="1"/>'
            '<w:endnoteReference w:id="2"/><w:commentReference w:id="0"/></w:r></w:p>'
            '<w:p><w:r><w:commentReference w:id="0"/></w:r></w:p>',
            (
                ('word/_rels/document.xml.rels', _relationships(
                    ('f', RT+'footnotes', 'footnotes.xml'),
                    ('e', RT+'endnotes', 'endnotes.xml'),
                    ('c', RT+'comments', 'comments.xml'),
                    ('ce', 'http://schemas.microsoft.com/office/2011/relationships/commentsExtended',
                     'commentsExtended.xml'),
                    ('ci', 'http://schemas.microsoft.com/office/2016/09/relationships/commentsIds',
                     'commentsIds.xml'),
                )),
                ('word/footnotes.xml', _notes('footnote',
                    '<w:footnote w:id="1">' + _paragraph('Footnote body') + '</w:footnote>')),
                ('word/endnotes.xml', _notes('endnote',
                    '<w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:endnote>'
                    '<w:endnote w:id="2">' + _paragraph('Endnote body') + '</w:endnote>')),
                ('word/comments.xml', f'<w:comments xmlns:w="{W[1:-1]}"><w:comment w:id="0">'
                 + _paragraph('Comment body') + '</w:comment></w:comments>'),
                ('word/commentsExtended.xml',
                 f'<w:commentsEx xmlns:w="{COMMENTS_EX}"><w:commentEx w:paraId="A1"/></w:commentsEx>'),
                ('word/commentsIds.xml',
                 f'<w:commentsIds xmlns:w="{COMMENTS_ID}"><w:commentId w:paraId="A1"/></w:commentsIds>'),
            ),
        )
        body, counts = extract_bytes(source, '.docx', 'ko', lambda _: 'n')
        before, legacy = extract_bytes(source, '.docx', 'ko', lambda _: 'n', legacy_omissions=True)
        self.assertEqual(body, before)
        self.assertIn('[각주 1] Footnote body', body)
        self.assertIn('[미주 2] Endnote body', body)
        self.assertNotIn('Comment body', body)
        self.assertEqual(counts['comments'], 1)
        self.assertEqual(counts['unread_comments'], 0)
        self.assertEqual(legacy['unread_comments'], 2)
        self.assertTrue(any(legacy[key] for key in VISIBLE_OMISSIONS))
        self.assertFalse(any(counts[key] for key in VISIBLE_OMISSIONS))

    def test_word_ignores_empty_unreferenced_separators_only(self):
        normal = '<w:endnote w:id="2">' + _paragraph('Local unattached note') + '</w:endnote>'
        separator = ('<w:endnote w:type="continuationSeparator" w:id="0">'
                     '<w:p><w:pPr/><w:r><w:continuationSeparator/></w:r></w:p></w:endnote>')
        for contents, expected in ((separator, 0), (separator + normal, 1)):
            with self.subTest(expected=expected):
                source = _word(_paragraph('Body'), (
                    ('word/_rels/document.xml.rels', _relationships(('e', RT+'endnotes', 'endnotes.xml'))),
                    ('word/endnotes.xml', _notes('endnote', contents)),
                ))
                body, counts = extract_bytes(source, '.docx', 'en', lambda _: 'n')
                self.assertEqual(body, 'Body\n')
                self.assertEqual(counts['extra_text'], expected)

    def test_excel_group_coordinates_and_absolute_anchor(self):
        anchored = ('<xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:row>1</xdr:row></xdr:from>'
                    '<xdr:grpSp>' + _shape('Local grouped text') + '</xdr:grpSp></xdr:twoCellAnchor>')
        absolute = '<xdr:absoluteAnchor>' + _shape('Local absolute text') + '</xdr:absoluteAnchor>'
        source = _book(anchored + absolute)
        for lang, title in (('ko', '보이는 시트 1'), ('en', 'visible sheet 1')):
            with self.subTest(language=lang):
                body, counts = extract_bytes(source, '.xlsx', lang, lambda _: 'n')
                self.assertIn('Local tab,A1,Public cell', body)
                self.assertNotIn('Local grouped text', body)
                self.assertNotIn('Local absolute text', body)
                self.assertEqual(counts['text_shape'], 2)
                self.assertEqual(counts.locations, {'text_shape': [f'{title} · B2', title]})

    def test_excel_shape_notice_keeps_automatic_sheet_aliases(self):
        anchor = ('<xdr:oneCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:row>1</xdr:row></xdr:from>'
                  + _shape('Local drawing text') + '</xdr:oneCellAnchor>')
        rows = (('기관명', '비밀번호'), ('', 'UnassignedDemo'), ('가상제작소', 'OperationDemo'))
        for lang, location in (('ko', '보이는 시트 1 · B2'), ('en', 'visible sheet 1 · B2')):
            with self.subTest(language=lang):
                doc = Document.extract(_book(anchor, rows), '.xlsx', lang)
                self.assertTrue(doc.notice)
                self.assertIn(location, doc.text)
                self.assertNotIn('Local drawing text', doc.text)
                self.assertEqual(list(doc.mapping.values()), ['가상제작소'])
                self.assertEqual([edit.locked for edit in doc.edits], [True, False, True])

    def test_excel_whitespace_shape_keeps_legacy_body(self):
        source = _book('<xdr:oneCellAnchor>' + _shape('   ') + '</xdr:oneCellAnchor>')
        body, counts = extract_bytes(source, '.xlsx', 'en', lambda _: 'n')
        before, legacy = extract_bytes(source, '.xlsx', 'en', lambda _: 'n', legacy_omissions=True)
        self.assertEqual(body, before)
        self.assertEqual(counts['text_shape'], 0)
        self.assertEqual(legacy['text_shape'], 1)
