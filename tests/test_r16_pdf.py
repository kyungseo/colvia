"""Synthetic regressions for PDF sentence boundaries and wrapped addresses."""

from types import SimpleNamespace
import unittest

from colvia._copydesk.pdf_regions import _cell_text, _recover_cells
from colvia.pseudonym_detection import detect


class PdfBoundaryTest(unittest.TestCase):
    def detected(self, text, language='en', kind='pdf'):
        return [(hit.kind, text[hit.start:hit.end], hit.reversible)
                for hit in detect(text, kind=kind, language=language)]

    def test_sentence_boundary_does_not_create_domain(self):
        text = 'The items are ready.\nOverview follows.\nThe list is final.'
        self.assertEqual([], self.detected(text))
        self.assertEqual([], self.detected(text, 'ko'))

    def test_heading_after_organization_does_not_make_an_irreversible_mask(self):
        text = 'Subcontractor (delivery scope): Ivory Finch Co., Ltd.\nSubmission date: January 5, 2027'
        self.assertEqual([('organization', 'Ivory Finch Co., Ltd.', True)], self.detected(text))

    def test_table_lines_preserve_abbreviation_and_separate_title(self):
        body = _cell_text('Assistant\nDept.\nHead')
        self.assertEqual('Assistant Dept. Head', body)
        self.assertEqual([], self.detected(body))

    def test_address_evidence_preserves_wrapped_tokens_and_offsets(self):
        cases = (
            ('More at www.example.\nCom', 'domain', 'www.example.\nCom', True),
            ('Use example.\nCom here', 'domain', 'example.\nCom', True),
            ('WWW.EXAMPLE.\nCOM', 'domain', 'WWW.EXAMPLE.\nCOM', True),
            ('Example.\nReview', 'domain', 'Example.\nReview', True),
            ('Domain: demo.\nExample', 'domain', 'demo.\nExample', True),
            ('A note points to demo.\nEducation here', 'domain', 'demo.\nEducation', True),
            ('Connect to demo.\nCustomSuffix here', 'domain', 'demo.\nCustomSuffix', True),
            ('The record names node-42.\nCustomSuffix here', 'domain', 'node-42.\nCustomSuffix', True),
            ('The record names host42.\nCustomSuffix here', 'domain', 'host42.\nCustomSuffix', True),
            ('Visit demo.\nEducation for details', 'domain', 'demo.\nEducation', True),
            ('Use demo.\nGateway.Test here', 'domain', 'demo.\nGateway.Test', True),
            ('Use https://example.\nCom/records here', 'link', 'https://example.\nCom/records', True),
            ('Use https://demo.\nEducation/records here', 'link', 'https://demo.\nEducation/records', True),
            ('Write to case@\nExample.com', 'email', 'case@\nExample.com', False),
            ('Write to case@example.\nCom', 'email', 'case@example.\nCom', False),
            ('Connect to 192.0.2.\n42', 'ip', '192.0.2.\n42', True),
        )
        for text, kind, span, reversible in cases:
            with self.subTest(text=text):
                self.assertIn((kind, span, reversible), self.detected(text))
                cell = _cell_text(text)
                compact_span = span.replace('\n', '')
                self.assertIn((kind, compact_span, reversible), self.detected(cell))

    def test_all_of_a_wrapped_private_token_is_still_locked(self):
        cases = (
            ('Password: ', 'demo.\nSynthetic', 'secret'),
            ('Password: ', 'fixture phrase.\nContinuation', 'secret'),
            ('Account ID: ', 'demo.\nSynthetic', 'number'),
            ('Write to ', 'case@demo.\nSynthetic', 'email'),
        )
        for prefix, span, kind in cases:
            text = prefix + span
            with self.subTest(text=text):
                self.assertIn((kind, span, False), self.detected(text))
                self.assertIn((kind, span.replace('\n', ''), False), self.detected(_cell_text(text)))

    def test_table_keeps_old_token_boundaries_in_protected_fields(self):
        source = [['Password', 'fixture phrase.\nContinuation'],
                  ['Role', 'Assistant\nDept.\nHead']]
        rows = _recover_cells(SimpleNamespace(extract=lambda: source))
        self.assertEqual((('Password', 'fixture phrase.Continuation'),
                          ('Role', 'Assistant Dept. Head')), rows)

    def test_only_pdf_joins_physical_lines(self):
        self.assertEqual([], self.detected('example.\nCom', kind='txt'))
        self.assertEqual([('domain', 'example.Com', True)], self.detected('example.Com', kind='txt'))
