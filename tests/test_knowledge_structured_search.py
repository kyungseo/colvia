"""Local search corroborates document subjects and quotes explicit choices."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from colvia.knowledge import Lookup
from colvia.knowledge_decisions import document_claims
from colvia.knowledge_match import Search


class StructuredSearchTests(TestCase):
    def test_title_filename_and_body_can_corroborate_the_same_subject(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            distractor = root / "notes.md"
            distractor.write_text("# Operations notes\nCache freshness is tracked in monthly reports.\n")
            decision = root / "freshness-policy.md"
            decision.write_text("# Cache policy\nStatus: Accepted\n\n## Decision\n"
                                "Set cache freshness to 12 hours.\n\n## Rationale\n"
                                "Nightly deliveries can otherwise be delayed.\n")
            catalog = root / "catalog.json"
            catalog.write_text(json.dumps({"version":1, "documents":[
                {"id":"a", "path":str(distractor)}, {"id":"z", "path":str(decision)}]}))
            lookup = Lookup(project="p", instance="i", authority=None, workspace=None,source_catalog=catalog)
            result = lookup.snapshot().lookup("Why did we choose this cache freshness policy?",decision_view=True)
            self.assertEqual("z",result["results"][0]["id"])
            claim = result["decision_view"]["claims"][0]
            self.assertEqual(("z","recorded",5),(claim["document"],claim["role"],claim["source"]["line"]))
            source = claim["source"]["id"]
            self.assertEqual("Set cache freshness to 12 hours.",lookup.snapshot(source=source).open(source)["excerpt"])

    def test_general_partial_title_does_not_overtake_more_body_hits(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            entries = {
                "a": "# Retention Policy\n\nRetention policy covers routine reports.\n",
                "z": "# System Notes\n\nRetention for encrypted export receipts is 30 days.\n",
            }
            documents = []
            for key,content in entries.items():
                path = root / f"{key}.md"
                path.write_text(content)
                documents.append({"id":key,"path":str(path)})
            catalog = root / "catalog.json"
            catalog.write_text(json.dumps({"version":1,"documents":documents}))
            lookup = Lookup(project="p",instance="i",authority=None,workspace=None,source_catalog=catalog)
            result = lookup.snapshot().lookup("Why did we choose the retention policy for encrypted export receipts?")
            self.assertEqual(["z","a"],[hit["id"] for hit in result["results"]])
            self.assertEqual([1,2],[hit["rows"][0]["match_count"] for hit in result["results"]])

    def test_multi_clause_question_keeps_the_existing_lexical_terms(self):
        question = ("What did we decide for overnight retention, archive exports, restore receipts, "
                    "audit samples, incident tracking, training access and maintenance staffing?")
        before = Search(question)
        local = Search(question,natural=True)
        self.assertGreaterEqual(len(before.terms),10)
        self.assertFalse(local.question)
        self.assertEqual(before.terms,local.terms)
        self.assertEqual(before.forms,local.forms)
        self.assertEqual(before.decision_goal,local.decision_goal)

    def test_korean_heading_with_a_subheading_quotes_operative_prose(self):
        source = ("# 전표 보관\n\n상태: 승인\n\n## 결정\n\n### 고객 전표\n"
                  "전표 보관 기간을 30일로 제한한다.\n\n## 근거\n"
                  "전표 보관에 필요한 용량을 예측할 수 있다.\n")
        rows = document_claims(source,Search("전표 보관 기간을 왜 정했지?",natural=True),choose=None)
        by_role = {row["role"]:row for row in rows}
        self.assertEqual(8,by_role["recorded"]["line"])
        self.assertEqual(11,by_role["reason"]["line"])

    def test_decision_table_quotes_distinct_cells_on_the_same_line(self):
        table = ("# Delivery schedule\n\n"
                 "| Topic | Decision | Reason | Status |\n"
                 "| --- | --- | --- | --- |\n"
                 "| Delivery schedule | Twice a week | Fewer missed handoffs | Accepted |\n"
                 "| Delivery schedule | Once a day | Draft proposal | Draft |\n")
        lines = table.splitlines()
        rows = document_claims(table,Search("Why did we pick the delivery schedule?",natural=True),choose=None)
        self.assertEqual({"recorded":"Twice a week","reason":"Fewer missed handoffs"},
                         {row["role"]:lines[row["line"]-1][row["start"]:row["end"]] for row in rows})

    def test_draft_late_status_rejected_examples_and_code_remain_nonfinal(self):
        for text in ("# Policy\nStatus: Draft\n\n## Decision\nSet cache freshness to 12 hours.\n",
                     "# Policy\n\n## Decision\nSet cache freshness to 12 hours.\n"+"\n"*10+"Status: Withdrawn\n",
                     "# Policy\n\n## Decision\nCache freshness is not approved.\n",
                     "# Policy\n\n## Decision\nWe didn't decide that cache freshness is 12 hours.\n",
                     "# Policy\n\n## Decision\nCache freshness isn’t set to 12 hours.\n",
                     "# Policy\n\n## Decision\n<pre class=example>\nSet cache freshness to 12 hours.\n</pre>\n",
                     "# Policy\n\n## Decision\n\n```text\nSet cache freshness to 12 hours.\n```\n"):
            rows = document_claims(text,Search("Did we decide on cache freshness?",natural=True),choose=None)
            self.assertFalse({"current","recorded"} & {row["role"] for row in rows},text)
