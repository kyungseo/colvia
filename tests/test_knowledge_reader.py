from unittest import TestCase
from colvia.knowledge_reader import document_view, navigation
from colvia.knowledge_portal import source_page


class VerifiedDocumentViewTests(TestCase):
    def test_formats_and_line_anchor(self):
        body = "# Library\n\nFirst match. Other text.\n\n| Heading | Value |\n|---|---|\n| key | item |\n\n- entry\n\n~~~txt\nliteral source\n~~~\n"
        html = document_view(body,{3:"First match."},3)
        for tag in ("<h2>Library</h2>","<table>",'<th scope="col">Value</th>',"<li>entry</li>",
                    "<pre><code>literal source</code></pre>"):
            self.assertIn(tag,html)
        self.assertIn('<mark id="passage" tabindex="-1">First match.</mark> Other text.',html)
        self.assertIn('data-match-step="1"',navigation({3:"First match."}))

    def test_document_markup_is_inert_and_error_does_not_show_any_body(self):
        html = document_view('<script>alert(2)</script>\n<img src="https://example.invalid/a">\n',{},None)
        self.assertIn("&lt;script&gt;",html)
        self.assertIn("&lt;img src=",html)
        self.assertNotIn("<script>",html)
        self.assertNotIn("<img",html)
        changed = source_page({"status":"knowledge-passage-changed","title":"Document","document":"WITHHELD"},"query")
        self.assertNotIn("WITHHELD",changed)
