"""Synthetic coverage of the PDF boundary before a confirmed table header."""

import unittest

from colvia.pseudonym_document import Document
from colvia.pseudonym_table import table_candidates


class PdfVerifiedHeaderTest(unittest.TestCase):
    def table(self, title='Name'):
        return title + ' | Department | Phone\nIvory Finch | Design | +1 202-555-0145'

    def hits(self, lead, ending, language):
        doc = Document(lead + '\n' + ending, language, kind='pdf')
        return doc, [(hit.kind, doc.original[hit.start:hit.end], hit.reversible)
                     for hit in doc.detections.values()]

    def test_sentence_before_verified_header_keeps_the_title_and_last_word(self):
        for language in ('en', 'ko'):
            for header in ('Name', 'name', 'NAME'):
                with self.subTest(language=language, header=header):
                    text = 'Please submit the draft by Tuesday.'
                    table = self.table(header)
                    doc, hits = self.hits(text, table, language)
                    offset = len(text) + 1
                    self.assertTrue(table_candidates(doc.original, 'pdf').is_header(offset, offset+len(header)))
                    self.assertIn(text + '\n' + header + ' | Department | Phone', doc.text)
                    self.assertNotIn(('domain', 'Tuesday.\n' + header, True), hits)

    def test_known_suffix_keeps_an_addr_when_no_table_header_is_verified(self):
        for language in ('en', 'ko'):
            with self.subTest(language=language):
                lead, continuation = 'The value is demo.', 'Name in the directory.'
                doc, hits = self.hits(lead, continuation, language)
                offset = len(lead) + 1
                self.assertFalse(table_candidates(doc.original, 'pdf').is_header(offset, offset+4))
                self.assertIn(('domain', 'demo.\nName', True), hits)

    def test_explicit_address_evidence_wins_even_at_a_verified_header(self):
        cases = (
            ('Visit demo.', 'domain', 'demo.\nName', True),
            ('The address is demo123.', 'domain', 'demo123.\nName', True),
            ('Visit https://demo.', 'link', 'https://demo.\nName', True),
            ('Write to case@demo.', 'email', 'case@demo.\nName', False),
            ('Password: demo.', 'secret', 'demo.\nName', False),
            ('Account ID: demo.', 'number', 'demo.\nName', False),
        )
        for language in ('en', 'ko'):
            for lead, kind, original, reversible in cases:
                with self.subTest(language=language, kind=kind):
                    doc, hits = self.hits(lead, self.table(), language)
                    offset = len(lead) + 1
                    self.assertTrue(table_candidates(doc.original, 'pdf').is_header(offset, offset+4))
                    self.assertIn((kind, original, reversible), hits)
