"""Use only generated slide packages. Never export the contents of presenter notes."""
from hashlib import sha256
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from colvia._copydesk.engine.copy_ooxml import A, P
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.pseudonym_document import Document
from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_review_checks import ReviewChecks
from test_pseudonym_person_fields import table_slide


def deck(body='', extra=False, malformed=False):
    raw = BytesIO(table_slide())
    ns = f'xmlns:p="{P[1:-1]}" xmlns:a="{A[1:-1]}"'

    def field(kind, value):
        return (f'<p:sp><p:nvSpPr><p:nvPr><p:ph type="{kind}"/></p:nvPr></p:nvSpPr>'
                f'<p:txBody><a:p><a:r><a:t>{value}</a:t></a:r></a:p></p:txBody></p:sp>')

    with ZipFile(raw, 'a') as z:
        z.writestr('ppt/notesMasters/notesMaster1.xml', f'<p:notesMaster {ns}/>')
        z.writestr('ppt/printerSettings/printerSettings1.bin', b'print options')
        notes = field('body', body) + field('sldNum', '1') + field('dt', 'Date')
        z.writestr('ppt/notesSlides/notesSlide1.xml', '<' if malformed else
                   f'<p:notes {ns}><p:cSld><p:spTree>{notes}</p:spTree></p:cSld></p:notes>')
        if extra:
            z.writestr('ppt/unknown.xml', '<other/>')
    return raw.getvalue()


class PresentationNotes(TestCase):
    def test_empty_template_and_page_fields_are_not_omissions(self):
        for language in ('ko', 'en'):
            doc = Document.extract(deck('  '), '.pptx', language)
            self.assertFalse(doc.notice)
            self.assertEqual(doc.original, Document.extract(table_slide(), '.pptx', language).original)

    def test_speaker_text_never_enters_copy_and_both_summaries_explain(self):
        for language, label in [('ko', '발표자 노트'), ('en', 'Speaker notes')]:
            for extra in (False, True):
                raw = deck('Hidden rehearsal only', extra)
                doc = Document.extract(raw, '.pptx', language)
                self.assertTrue(doc.notice)
                checks = ReviewChecks(doc)
                for text in (checks.caution(), checks.sharing_summary()):
                    self.assertIn(label, text)
                    self.assertNotIn('Hidden rehearsal', text)
                self.assertNotIn('Hidden rehearsal', doc.original)
                driver = PptxDriver(raw, {}, lambda: None, source_type='.pptx', language=language,
                                    manual_review=True)
                driver._render()
                self.assertIn(('notes', 1, ()), driver.office_notices)
                self.assertNotIn('Hidden rehearsal', driver.preview())
                self.assertEqual('other' in {k for k, _, _ in driver.office_notices}, extra)

    def test_unreadable_notes_do_not_silently_become_blank(self):
        doc = Document.extract(deck(malformed=True), '.pptx', 'en')
        self.assertIn('Could not read speaker notes', ReviewChecks(doc).sharing_summary())

    def test_legacy_omission_text_is_bound_to_prior_approval(self):
        for language in ('ko', 'en'):
            raw = deck('Hidden rehearsal only')
            old = PptxDriver(raw, {}, lambda: None, source_type='.pptx',
                             language=language, manual_review=True)
            old._extracted = old._extract_source(legacy=True)
            old._render()
            stored = encode_review_positions(old.document.source, ())
            with patch('colvia.ui_language.ui_language', return_value='ko' if language == 'en' else 'en'):
                prev = render_review(raw, '.pptx', {}, stored, manual_review=True,
                                     preview_sha256=sha256(old.preview().encode()).hexdigest())
                current = render_review(raw, '.pptx', {}, None, manual_review=True)
            self.assertEqual(prev.preview(), old.preview())
            self.assertIn('other', {k for k, _, _ in prev.office_notices})
            self.assertNotIn('other', {k for k, _, _ in current.office_notices})
