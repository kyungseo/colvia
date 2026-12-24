"""Regressions for visible decisions and truthful summary coverage."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from colvia.knowledge import Lookup
from colvia.knowledge_decisions import decision_panel, document_claims
from colvia.knowledge_match import Search
from colvia.knowledge_ui import _view


class DecisionVisibilityTests(TestCase):
    def test_fourth_claim_and_conflicting_context_stay_openable(self):
        claims = [dict(role="current",title=f"Policy {i}",source={"id":str(i),"line":i,"excerpt":f"LIMIT-{i}"})
                  for i in range(1,5)]
        claims.append(dict(role="related",title="Unapproved alternative",
                           source={"id":"conflict","line":10,"excerpt":"No current decision."}))
        result={"claims":claims,"replacements":[],"work":[],"partial":True}
        for lang,more in (("ko","나머지 2개 보기"),("en","Show 2 more")):
            with self.subTest(lang=lang):
                token=_view.set((None,None,lang))
                try:
                    shown=decision_panel(result,lambda identifier,**kw:"#"+identifier)
                finally:
                    _view.reset(token)
                self.assertTrue(all(f'href="#{i}"' in shown for i in range(1,5)))
                self.assertIn(more,shown)
                self.assertIn("어느 결정이 적용되는지" if lang=="ko" else "see which applies",shown)
                self.assertRegex(shown,r"<details><summary>[^<]+</summary><ul>.*LIMIT-4")
                self.assertLess(shown.index("LIMIT-4"),shown.index('class="decision-related"'))
                self.assertIn('href="#conflict"',shown)
                self.assertIn('href="#knowledge-results"',shown)

    def test_sample_limit_preserves_thirteenth_search_result(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            docs=[]
            for i in range(13):
                path=root/f"procedure-{i:02}.md"
                path.write_text(f"# Procedure {i:02}\n## Current decision\nKeep retries at {i+1}.\n")
                docs.append({"id":f"doc-{i:02}","path":str(path)})
            catalog=root/"catalog.json"
            catalog.write_text(json.dumps({"version":1,"documents":docs}))
            service=Lookup(project="p",instance="i",authority=None,workspace=None,source_catalog=catalog)
            result=service.snapshot().lookup("retries",decision_view=True)
            self.assertEqual(13,len(result["results"]))
            panel=result["decision_view"]
            self.assertTrue(panel["partial"])
            self.assertEqual(12,len(panel["claims"]))
            self.assertEqual("current",panel["claims"][-1]["role"])

    def test_timeout_during_status_read_does_not_assert_a_current_decision(self):
        source="# Retry policy\n## Current decision\nKeep retries at 3.\n" + "\n"*80 + "Status: withdrawn."
        limits=set()
        with patch("colvia.knowledge_decisions.monotonic",return_value=2):
            self.assertEqual([],document_claims(source,Search("retries"),deadline=1,limits=limits))
        self.assertEqual({"budget"},limits)

    def test_summary_marks_lower_ranked_passages_as_partial(self):
        source="# Retry policy\n## Current decision\nKeep retries at 3.\nLimit retries to 3.\n"
        limits=set()
        claims=document_claims(source,Search("retries"),choose=None,limits=limits)
        self.assertEqual(["current"],[row["role"] for row in claims])
        self.assertEqual({"passages"},limits)

    def test_clipped_decision_indicates_more_in_the_source(self):
        source="# Retry policy\n## Current decision\nKeep retries at 3. " + "More details follow. "*25
        limits=set()
        claims=document_claims(source,Search("retries"),choose=None,limits=limits)
        self.assertEqual(["current"],[row["role"] for row in claims])
        self.assertEqual({"passages"},limits)

    def test_short_change_reason_heading_in_korean_or_english(self):
        for query, heading, reason in (
            ("결제 재시도","바꾼 이유","응답 지연이 고객 대기와 중복 청구 위험을 높였습니다."),
            ("payment retries","Why it changed","Earlier attempts increased the risk of double charging."),
        ):
            with self.subTest(heading=heading):
                source=f"# {query}\n## {heading}\n{reason}\n"
                claims=document_claims(source,Search(query),choose=None)
                self.assertEqual(["reason"],[row["role"] for row in claims])
                self.assertEqual(3,claims[0]["line"])
