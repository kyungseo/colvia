"""Check local document reading at the shared chat and protected review boundary."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia.platforms.pptx_pseudonym_driver import PptxDriver, ReviewLimit
from colvia.pseudonym_chat import session
from colvia.pseudonym_document import Document
from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_review_checks import ReviewChecks
from test_office_shape_notices import _book, _shape, _word, _paragraph


class CopyReading(unittest.TestCase):
    def test_windows_text_matches_utf8_in_chat_and_work(self):
        for kind in ('.csv', '.md', '.txt'):
            source = '항목,설명\r\n색상,초록색\r\n'
            chat = Document.extract(source.encode(), kind, 'ko')
            work = render_review(source.encode(), kind, {}, None, manual_review=True)
            for encoding in ('cp949', 'utf-8-sig', 'utf-16', 'utf-16-be'):
                with self.subTest(kind=kind, encoding=encoding):
                    raw = source.encode(encoding)
                    if encoding == 'utf-16-be':
                        raw = b'\xfe\xff' + raw
                    self.assertEqual(chat.original, Document.extract(raw, kind, 'ko').original)
                    self.assertEqual(work.preview(), render_review(raw, kind, {}, None, manual_review=True).preview())

    def test_ambiguous_western_csv_is_not_silently_read_as_korean(self):
        for suffix in ('.csv', '.txt', '.md'):
            raw = b"Example\x92s"
            for read in (lambda: Document.extract(raw, suffix, 'en'),
                         lambda: render_review(raw, suffix, {}, None, manual_review=True)):
                with self.subTest(suffix=suffix), self.assertRaises(ReviewLimit) as raised:
                    read()
                self.assertEqual('source-unreadable', raised.exception.reason)
            text = '한글 힣'
            self.assertEqual(text, Document.extract(text.encode('cp949'), suffix, 'en').original)

    def test_bad_text_and_malformed_pdf_cannot_approve_or_blame_the_project(self):
        with patch('colvia.ui_language.ui_language', return_value='en'):
            for suffix, raw in (('.csv', b'\xff\xfe\xff'), ('.txt', b'\xef\xbb\xbf\xff'),
                                ('.md', b'a\x00b'), ('.pdf', b'no content')):
                with self.subTest(suffix=suffix):
                    store = SimpleNamespace(select=lambda _: raw)
                    result = session(store, self.fail, select=lambda *a, **kw: [str(Path('example' + suffix))])
                    self.assertEqual(result['status'], 'unavailable')
                    self.assertNotIn('project', result['message'].lower())
                    self.assertNotIn('example', result['message'])
                    if suffix != '.pdf':
                        with self.assertRaises(ReviewLimit) as raised:
                            render_review(raw, suffix, {}, None, manual_review=True)
                        self.assertEqual(raised.exception.reason, 'source-unreadable')

    def test_omission_inside_page_keeps_next_page_location(self):
        report = ('Page one\nintro\n\nPage two\noutro', {2:(1, '[Check original page 1: image omitted]')},
                  {1:('page', 1), 4:('page', 2)})
        with patch('colvia.platforms.pdf_owner_text.available', return_value=True), \
                patch('colvia.platforms.pdf_owner_text.extract', return_value=report):
            doc = Document.extract(b'%PDF-demo', '.pdf', 'en')
            self.assertEqual(doc.sections, {1:('page', 1), 5:('page', 2)})
            self.assertIn('intro\n[Check original page 1: image omitted]\n\nPage two', doc.text)
            for message in (ReviewChecks(doc).caution(), ReviewChecks(doc).sharing_summary()):
                self.assertIn('1', message)
                self.assertIn('omitted', message)

    def test_shape_locations_and_original_work_replay(self):
        drawing = '<w:p><w:r><w:drawing><a:p><a:r><a:t>Local only</a:t></a:r></a:p></w:drawing></w:r></w:p>'
        word = _word(_paragraph('Plan') + drawing)
        sheet = _book('<xdr:oneCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:row>1</xdr:row></xdr:from>'
                      + _shape('Local only') + '</xdr:oneCellAnchor>')
        for suffix, raw, place in (('.docx', word, 'paragraph 2'), ('.xlsx', sheet, 'visible sheet 1 · B2')):
            with self.subTest(suffix=suffix), patch('colvia.ui_language.ui_language', return_value='en'):
                chat = Document.extract(raw, suffix, 'en')
                current = render_review(raw, suffix, {}, None, manual_review=True)
                for text in (chat.text, current.preview()):
                    self.assertIn(place, text)
                    self.assertNotIn('Local only', text)
                prior = PptxDriver(raw, {}, lambda: None, source_type=suffix, language='en', manual_review=True)
                prior._extracted = prior._extract_source(legacy=True)
                prior._render()
                self.assertNotEqual(prior.preview(), current.preview())
                stored = encode_review_positions(prior.document.source, ())
                digest = sha256(prior.preview().encode()).hexdigest()
                reopened = render_review(raw, suffix, {}, stored, manual_review=True, preview_sha256=digest)
                self.assertEqual(reopened.preview(), prior.preview())
