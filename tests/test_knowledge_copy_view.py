"""Check declaration display and the copy boundary with real synthetic Work."""
from html import escape
from unittest import TestCase
from urllib.parse import urlencode

from colvia.knowledge_portal import page
from colvia.knowledge_relations import display_work_references
import test_knowledge_continue as continuation
from test_knowledge_portable import accept, marker


class CopyViewTests(TestCase):
    def test_only_known_acceptance_metadata_is_omitted(self):
        known = f"Colvia Work: synthetic · 수락 2판 <!-- colvia-acceptance: {'a'*64} | result.md -->"
        ordinary = 'Colvia Work: synthetic · 수락 2판 <!-- ordinary comment -->'
        malformed = 'Colvia Work: synthetic · 수락 2판 <!-- colvia-acceptance: abc -->'
        quote = '> ' + known
        fenced = '```md\n' + known + '\n```'
        self.assertEqual('Colvia Work: synthetic · 수락 2판\r\n',display_work_references(known+'\r\n'))
        for example in (ordinary,malformed,quote,fenced):
            self.assertEqual(example,display_work_references(example))

    def test_rendered_decision_row_reader_context_and_copied_context(self):
        case = continuation.ContinueTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        work = accept(case.fixture)
        proof = marker(work,"answer.md")
        case.doc.write_text("# Payment retry decision\n\n## Current decision\n"
                            "We decided to set payment retries to three.\n"+proof+
                            "\nThe next check measures duplicate charges.\n")
        result = case.fixture.cli("search","payment retries")
        hit = next(row for row in result["results"] if row["id"].startswith("file-"))
        self.assertEqual("verified",hit["work_links"][0]["state"])
        self.assertEqual(work["decision"],hit["work_links"][0]["accepted"]["decision"])
        source_id = next(src["id"] for row in hit["rows"] for src in row["sources"] if src.get("line")==4)
        html = page(result,"Synthetic payment review",continuation="test")
        self.assertNotIn(escape(proof), html)
        self.assertNotIn("colvia-acceptance:",html)
        self.assertIn("data-continue-hint",html)
        client,_ = case.open()
        status,_,view = client.request("GET","/source?"+urlencode({"id":source_id,"q":"payment retries"}))
        self.assertEqual(200,status)
        self.assertIn("duplicate charges",view)
        self.assertNotIn("colvia-acceptance:",view)
        prepared = client.post("preview",{"ids":[source_id],"surroundings":True})
        excerpt = prepared["items"][0]["excerpt"]
        self.assertIn("Colvia Work: beta",excerpt)
        self.assertNotIn("colvia-acceptance:",excerpt)
        self.assertNotIn(work["decision"],excerpt)
        self.assertEqual(prepared["items"],client.post("confirm",{"ticket":prepared["ticket"]})["items"])
