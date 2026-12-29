"""Sentence-level local quotations and deterministic decision evidence."""
from html import unescape
from itertools import permutations
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

from colvia.knowledge import Lookup, PAGE_SIZE
from colvia.knowledge_continue import selected_quote
from colvia.knowledge_decisions import decision_panel, document_claims
from colvia.knowledge_match import Search
import test_knowledge_continue as continuation


CONCLUSION = "결제 재시도는 최초 요청을 빼고 최대 2회로 정했다."
REASON = "늦게 도착한 승인 응답 때문에 이중 청구가 생길 수 있어 횟수를 제한했다."
BOTH = CONCLUSION+" "+REASON
WHY = "결제 재시도는 왜 두 번으로 정했지?"
RULE = ("# 누락 방지 v0.7.1\n결정 D-07 | 이전 회의의 제안을 대체함\n\n"
        + BOTH + "\n같은 주문에는 식별자를 재사용한다. 재시도 간격은 아직 미정이다.\n")


class CitationTests(unittest.TestCase):
    def setUp(self):
        self.data = continuation.ContinueTests()
        self.data.setUp()
        self.addCleanup(self.data.doCleanups)
        self.data.doc.write_text(RULE)
        self.key = self.data.source("최초 요청")
        self.client,_ = self.data.open()

    def preview(self, span=None, context=False, *, key=None, replaces=None):
        item = {"id":key or self.key,"span":span} if span is not None else key or self.key
        payload = dict(ids=[item],surroundings=context)
        if replaces:
            payload["replaces"] = replaces
        status,_,body = self.client.request("POST","/continue/preview",payload)
        self.assertEqual(status,200)
        return json.loads(body)

    def test_conclusion_reason_whole_and_adjacent_on_one_line(self):
        for span,context,expected in ((None,False,CONCLUSION),([30,71],False,REASON),
                                      ([0,71],False,BOTH),([0,29],True,BOTH),([30,71],True,BOTH)):
            preview = self.preview(span,context)
            item, = preview["items"]
            self.assertEqual([[1,0,29],[2,30,71]],item["sentences"])
            self.assertEqual((expected,[4,4],span or [0,29],span if context else None,"v0.7.1"),
                             (item["excerpt"],item["lines"],item["span"],item["highlight"],item["version"]))
            self.assertEqual(preview["used"],len(expected))
            status,_,body = self.client.request("POST","/continue/confirm",{"ticket":preview["ticket"]})
            self.assertEqual(status,200)
            self.assertEqual([item],json.loads(body)["items"])
        self.assertEqual("local-only",self.data.fixture.cli("search","최초 요청","--agent")["status"])

    def test_english_and_mixed_citations_keep_exact_spacing_and_scope(self):
        for decision,reason in (("We decided on two retries.","Late replies could cause duplicate orders."),
                                ("Payment retries는 2회로 결정했다.","중복 청구가 발생할 수 있기 때문이다.")):
            line = decision+"  "+reason
            self.data.doc.write_text("# Notes v0.7.1\n\n"+line+"\nExcluded sentence.\n")
            key = self.data.source(decision)
            first,second,whole = [0,len(decision)],[len(decision)+2,len(line)],[0,len(line)]
            for span,context,want in ((first,False,decision),(second,False,reason),(whole,False,line),
                                      (first,True,line)):
                request = self.preview(span,context,key=key)
                item, = request["items"]
                self.assertEqual((want,span,[3,3],"Sample.md","v0.7.1"),
                                 (item["excerpt"],item["span"],item["lines"],item["source"],item["version"]))
                status,_,data = self.client.request("POST","/continue/confirm",{"ticket":request["ticket"]})
                self.assertEqual(200,status)
                self.assertEqual([item],json.loads(data)["items"])
            self.assertEqual("local-only",self.data.fixture.cli("search",decision,"--agent")["status"])
        ticket = self.preview(first,key=key)["ticket"]
        self.data.approve("--file",str(self.data.doc),"--agent")
        self.assertEqual(409,self.client.request("POST","/continue/confirm",{"ticket":ticket})[0])

    def test_minutes_in_both_languages_link_to_the_same_local_quote(self):
        ko = "결제 재시도는 몇 회로 결정했지?"
        en = "Did the team decide on payment retries?"
        mixed = "Payment retries는 몇 회로 하기로 했지?"
        draft = {ko:"결제 재시도를 5회로 결정함.",en:"The team decided on five payment retries.",
                 mixed:"Payment retries는 5회로 하기로 했다."}
        for question,heading,decision in (
            (ko, "", "결제 재시도는 초안 5회를 2회로 줄이기로 결정했다."),
            (en, "", "The team decided to allow two payment retries."),
            (mixed, "", "Payment retries는 2회로 하기로 함."),
            (ko, "## 결정 사항", "- 결제 재시도는 2회로 제한"),
            (en, "## Decisions", "* Limit payment retries to two."),
            (mixed, "## 합의 사항", "+ Payment retries는 최대 3회."),
            (ko, "", "결정: 결제 재시도는 2회로 제한"),
            (en, "", "Decision: Payment retries are capped at two."),
        ):
            with self.subTest(decision=decision):
                other = draft[question]
                self.data.doc.write_text("# Minutes v0.7.1\n"+heading+"\n"+decision+"\n")
                self.data.second.write_text("# Draft\n\n"+other+"\n")
                status,_,page = self.client.request("GET","/?"+urlencode({"q":question}))
                self.assertEqual(200,status)
                first = page.split('class="decision-role ',1)[1]
                self.assertTrue(first.startswith('decision-recorded"'))
                self.assertIn("<p>"+decision+"</p>",first.split("</li>",1)[0])
                article = page.split('<article id="',1)[1].split("</article>",1)[0]
                self.assertIn("<p>"+decision+"</p>",article)
                self.assertNotIn(other,article)
                path = unescape(re.search('href="(/source[^"]+)#passage"',first)[1])
                status,_,reader = self.client.request("GET",path)
                self.assertEqual(200,status)
                # The reader renders Markdown bullets, the quote keeps the source.
                self.assertIn(decision.lstrip("-*+ "),reader)
                key, = parse_qs(urlsplit(path).query)["id"]
                view = self.preview(key=key)
                item, = view["items"]
                self.assertEqual(("Sample.md","v0.7.1",[3,3],decision),
                                 (item["source"],item["version"],item["lines"],item["excerpt"]))
                self.assertEqual([item],self.client.post("confirm",{"ticket":view["ticket"]})["items"])
                self.assertEqual("local-only",self.data.fixture.cli("search",question,"--agent")["status"])

    def test_reader_keeps_markdown_source_and_occurrence_across_preview_changes(self):
        sentence = "📌 **RetryMarker** follows [the plan](plan.md)."
        body = "  ".join((sentence,sentence,"Other detail."))
        self.data.doc.write_text("# Test\n\n"+body+"\n")
        key = self.data.source("RetryMarker")
        reader = {"id":key,"line":3,"query":"RetryMarker"}
        original = self.preview(key=reader)
        _,start,end = original["items"][0]["sentences"][1]
        self.assertEqual((len(sentence)+2,2*len(sentence)+2),(start,end))
        second = self.preview(key=dict(reader,span=[start,end]),replaces=original["ticket"])
        item, = second["items"]
        self.assertEqual(([start,end],sentence), (item["span"],item["excerpt"]))
        self.assertEqual(409,self.client.request("POST","/continue/confirm",{"ticket":original["ticket"]})[0])
        self.data.doc.write_text("# Changed\n\n"+body+"\n")
        self.assertEqual(409,self.client.request("POST","/continue/confirm",{"ticket":second["ticket"]})[0])

    def test_only_complete_server_sentences_are_eligible(self):
        for span in ([0,True], [30,72], [1,29], [30,66], [5,5], [-1,29], [29,71]):
            payload = {"ids":[{"id":self.key,"span":span}]}
            self.assertEqual(409,self.client.request("POST","/continue/preview",payload)[0])
        self.data.doc.write_text("# Log\n\n"+"Operational detail, "*1000+"RetryMarker.\n")
        preview = self.preview(key=self.data.source("RetryMarker"))
        self.assertTrue(preview["items"][0]["omitted"])
        self.assertEqual(409,self.client.request("POST","/continue/confirm",{"ticket":preview["ticket"]})[0])

    def test_adjacent_across_physical_lines_never_imports_a_whole_paragraph(self):
        raw = "Private detail. Last before.\nRetryMarker.\nFirst after. Unrelated.\n"
        item = selected_quote(raw,None,2,"RetryMarker",True)
        self.assertEqual(item["excerpt"],"Last before.\nRetryMarker.\nFirst after.")
        self.assertEqual([1,3],item["lines"])
        self.assertEqual("RetryMarker.",item["excerpt"][slice(*item["highlight"])])

    def test_unaccepted_work_points_to_review_without_offering_the_submission_body(self):
        from contextlib import closing
        from colvia.knowledge_portal import page
        from colvia.work import WorkService

        fixture = self.data.fixture
        _,store,workspace = fixture.entry.workspace(fixture.root,readonly=False)
        with closing(store):
            service = WorkService(store,workspace)
            plan = service.plan(operation="plan-one",work="demo",title="ReviewMarker",
                                goal="Read the document",scope=["draft.md"],checks=["Visible"])
            service.approve(operation="allow-one",work="demo",receipt=plan["receipt"],statement="Proceed")
            service.start(operation="start-one",work="demo")
            (fixture.root/"draft.md").write_text("UnacceptedBodyMarker.\n")
            service.submit(operation="submit-one",work="demo",summary="Review requested",
                           checks=[dict(name="Visible",status="passed",detail="Checked")])
        result = fixture.cli("search","ReviewMarker")
        from unittest.mock import patch
        for language,next_step,refresh in (("ko","검토판을 열어","다시 확인"),
                                           ("en","Ask to open the revision","Check again")):
            with patch("colvia.ui_language.ui_language",return_value=language):
                html = page(result,"Sample",continuation="test")
                self.assertIn(next_step,html)
                self.assertIn(refresh,html)
                self.assertNotIn("data-continue-hint",html)
                self.assertNotIn("UnacceptedBodyMarker",html)
        self.assertFalse(fixture.cli("search","UnacceptedBodyMarker")["results"])

    def test_accepted_revision_revalidates_the_selected_sentence_instead_of_the_live_file(self):
        from test_knowledge_portable import accept

        fixture = self.data.fixture
        record = accept(fixture,body=RULE,title="Work acceptance")
        (fixture.root/"answer.md").write_text("Live draft.\n")
        results = fixture.cli("search","최초 요청")
        key = next(source["id"] for hit in results["results"] for row in hit["rows"]
                   for source in row["sources"] if source["id"].startswith("work-body-"))
        payload = self.preview([30,71],key=key)
        item, = payload["items"]
        self.assertEqual((1,record["submission"],REASON),(item["revision"],item["submission"],item["excerpt"]))
        status,_,body = self.client.request("POST","/continue/confirm",{"ticket":payload["ticket"]})
        self.assertEqual(status,200)
        self.assertEqual([item],json.loads(body)["items"])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = self.root/"catalog.json"
        self.lookup = Lookup(project="p",instance="i",authority=None,workspace=None,source_catalog=self.catalog)

    def doc(self,key,name,body):
        path = self.root/(name+".md")
        path.write_text(body)
        return dict(id=key,path=str(path))

    def documents(self,docs):
        self.catalog.write_text(json.dumps(dict(version=1,documents=docs)))

    def search(self,question,**options):
        return self.lookup.snapshot().lookup(question,decision_view=True,**options)

    def test_later_draft_filename_dates_and_registration_do_not_decide(self):
        for names in (("01-final","02-old","03-later"),("02","03","01")):
            docs = [
                self.doc("a",names[0],"# 최종 결정\n2099-01-01 | 논의 중, 결정 아님\n\n"
                         "결제 재시도를 최대 5회로 늘리자는 초안이 나왔다. 위험을 검토하기로 했다.\n"),
                self.doc("z",names[1],RULE),
                self.doc("b",names[2],"# 운영 기록\n\n문자 발송 재시도는 최대 5회다. 결제 정책과 구분한다.\n")]
            for order in permutations(docs):
                self.documents(order)
                for question,key in ((WHY,"z"),("결제 재시도는 당초 몇 회?","a"),("당초 몇 회?","a"),
                                     ("문자 발송 재시도는 몇 회?","b"),("재시도 간격은 정했나?","z")):
                    result = self.search(question)
                    self.assertEqual(result["results"][0]["id"],key,question)
                    self.assertEqual(3,result["searched_documents"])
                    if question==WHY:
                        view = result["decision_view"]
                        self.assertFalse(view["replacements"])
                        record, = (item for item in view["claims"] if item["role"]=="recorded")
                        note = record["nearby_replacement"]
                        self.assertEqual((2,RULE.splitlines()[1]),(note["line"],note["excerpt"]))
                        self.assertEqual([("recorded","z")],[(claim["role"],claim["document"])
                                         for claim in view["claims"] if claim["role"] in ("current","recorded")])
                    if "간격" in question:
                        self.assertIn("미정",result["results"][0]["rows"][0]["text"])

    def test_short_queries_keep_proposal_topic_and_open_question_distinct(self):
        drafts = "재시도는 5회라는 초안이 나왔다.\nThe draft proposed five retries."
        other = ("이전 제안을 대체함. Supersedes the earlier proposal.\nReuse the original request ID.\n"
                 "결제 재시도는 2회로 정했다. 문자 재시도는 아직 논의 중이다.\n"
                 "We decided on payment retries.\n재시도 간격은 아직 미정이다.\nThe retry interval is undecided.")
        for ids in ("az","za"):
            self.documents([self.doc(ids[0],"early",drafts+"\nThe retry interval will be reviewed."),
                            self.doc(ids[1],"final",other)])
            for question,role,expected in (
                ("당초 제안은?","proposal",drafts.splitlines()[0]),
                ("What was the original proposal?","proposal",drafts.splitlines()[1]),
                ("간격은?","unsettled",other.splitlines()[4]),
                ("What about the retry interval?","unsettled",other.splitlines()[5]),
                ("결제 재시도를 왜 제한했지?","recorded","결제 재시도는 2회로 정했다."),
                ("Did we agree on payment retries after reviewing the draft?","recorded",other.splitlines()[3]),
            ):
                result = self.search(question)
                entry = result["decision_view"]["claims"][0]
                self.assertEqual((role,expected),(entry["role"],entry["source"]["excerpt"]),question)
                self.assertEqual(expected,result["results"][0]["rows"][0]["text"],question)

    def test_two_records_are_not_one_authoritative_answer(self):
        self.documents([self.doc("a","new",RULE),self.doc("b","old",RULE.replace("2회","3회"))])
        view = self.search(WHY)["decision_view"]
        self.assertEqual(["a","b"],[row["document"] for row in view["claims"] if row["role"]=="recorded"])
        self.assertFalse(view["work"] or view["replacements"])
        html = decision_panel(view,lambda *args,**kwargs:"")
        self.assertTrue("대조하세요" in html or "Compare the sources" in html)

    def test_negation_hypothesis_and_unrelated_sentences_do_not_claim_a_decision(self):
        for raw in ("# 초안\n"+CONCLUSION, "상태: 미정\n"+CONCLUSION,
                    "결제 재시도는 2회로 정하지 않았다.", "결제 재시도는 2회로 정했다. 결정 아님.",
                    "결제 재시도는 논의 중이다. 문자 발송은 5회로 정했다.",
                    "결제 건수를 정했다. 문자 재시도는 5회로 정했다.",
                    "결제 재시도는 2회로 정했다는 가정이다.", "결제 재시도는 안 정했다.",
                    "# 초안\n## 조건\n"+CONCLUSION):
            roles = {claim["role"] for claim in document_claims(raw,Search(WHY))}
            self.assertFalse(roles & {"recorded","current"},raw)
        for raw,expected in (("We decided to limit payment retries to two attempts.","recorded"),
                             ("Draft: We decided to limit payment retries to two attempts.","related")):
            roles = {claim["role"] for claim in document_claims(raw,Search("Why limit payment retries?"))}
            self.assertIn(expected,roles)

    def test_decision_anchor_keeps_reason_without_a_third_sentence(self):
        self.documents([self.doc("a","both",RULE.replace(BOTH,BOTH+" Internal note."))])
        record = self.search(WHY)["decision_view"]["claims"][0]
        self.assertEqual(BOTH,record["source"]["excerpt"])
        self.assertFalse(Search("당초").score("제안한 횟수가 있다.")[0])

    def test_ties_are_resolved_before_page_selection(self):
        keys = [f"id-{n:03}" for n in range(PAGE_SIZE+3)]
        docs = [self.doc(key,str(i),"Same ranking marker.") for i,key in enumerate(keys)]
        for order in (docs,docs[::-1]):
            self.documents(order)
            ids = [entry["id"] for page in (1,2)
                   for entry in self.search("ranking marker",page=page)["results"]]
            self.assertEqual(keys,ids)


    def test_question_target_precedes_partial_word_matches_in_both_views(self):
        for other,interval,decision,open_issue,draft,final_queries,interval_queries,other_query in (
            ("SMS retries","retry interval",
             "We decided to limit payment retries to two.",
             "The retry interval is still undecided.",
             "The draft proposed increasing payment retries to five.",
             ("How many payment retries did we finally agree on?", "How many payment retries did we decide on?"),
             ("Has the retry interval been decided?", "Did we decide on the retry interval?"),
             "How many SMS retries are allowed?"),
            ("SMS retries","Retry interval",
             "Payment retries는 최초 요청을 빼고 최대 2회로 정했다.",
             "Retry interval은 아직 미정이다.",
             "Payment retries를 최대 5회로 늘리자는 초안이 나왔다.",
             ("Payment retries는 몇 회로 확정했어?",),
             ("Retry interval은 정했나?",),"SMS retries는 몇 회?"),
        ):
            for ids in permutations("abc"):
                docs = [
                    self.doc(ids[0],"proposal",draft+"\nThe "+interval+" will be discussed later."),
                    self.doc(ids[1],"decision","# Policy\n"+decision+"\nReuse the request ID. "+open_issue),
                    self.doc(ids[2],"operations",other+" are limited to five."),
                ]
                for order in permutations(docs):
                    self.documents(order)
                    for queries,role,line,excerpt in ((final_queries,"recorded",2,decision),
                                                       (interval_queries,"unsettled",3,open_issue)):
                        for question in queries:
                            result = self.search(question)
                            first = result["results"][0]
                            self.assertEqual((ids[1],excerpt),(first["id"],first["rows"][0]["text"]),question)
                            entry = result["decision_view"]["claims"][0]
                            self.assertEqual((ids[1],role,line,excerpt),
                                             (entry["document"],entry["role"],entry["source"]["line"],
                                              entry["source"]["excerpt"]),question)
                    result = self.search(other_query)
                    self.assertEqual(ids[2],result["results"][0]["id"])
                    self.assertFalse((result["decision_view"] or {}).get("claims"))

    def test_rejection_pending_withdrawal_and_change_are_distinct_from_adoption(self):
        for question,pairs in (
            ("Did we decide on payment retries?",(
                ("rejected","We decided not to allow payment retries."),
                ("unsettled","We have not yet decided on payment retries."),
                ("withdrawn","The decision on payment retries was withdrawn."),
                ("withdrawn","We decided not to allow payment retries, but this decision was withdrawn."),
                ("withdrawn","We decided to allow payment retries. The decision was withdrawn."),
                ("recorded","We decided on payment retries after reviewing the earlier draft."),
                ("changed","We changed payment retries from five to two."),
                ("recorded","After reviewing the draft, we decided to allow payment retries."))),
            ("결제 재시도는 정했나?",(
                ("rejected","결제 재시도를 하지 않기로 확정했다."),
                ("unsettled","결제 재시도는 아직 정하지 않았다."),
                ("withdrawn","결제 재시도 결정을 철회했다."),
                ("withdrawn","결제 재시도를 2회로 결정했다. 이 결정은 철회됐다."),
                ("changed","결제 재시도를 5회에서 2회로 변경했다."),
                ("recorded","초안을 검토한 뒤 결제 재시도를 2회로 결정했다."))),
            ("Payment retries는 정했어?",(
                ("rejected","Payment retries를 하지 않기로 결정했다."),
                ("unsettled","Payment retries는 아직 미정이다."),
                ("withdrawn","Payment retries 결정은 철회됐다."),
                ("recorded","초안을 검토한 뒤 Payment retries를 2회로 정했다."))),
        ):
            for role,sentence in pairs:
                with self.subTest(question=question,sentence=sentence):
                    self.documents([self.doc("record","note",sentence)])
                    view = self.search(question)["decision_view"]
                    result = view["claims"][0]
                    self.assertEqual((role,sentence),(result["role"],result["source"]["excerpt"]))
                    self.assertIn(sentence,decision_panel(view,lambda *args,**kwargs:""))
                    self.assertFalse(view["work"] or view["replacements"])

    def test_explicit_outcomes_under_current_headings_do_not_imply_acceptance(self):
        for query,heading,pairs in (
            ("Did we decide on payment retries?","Current decision",(
                ("rejected","We decided not to allow payment retries."),
                ("withdrawn","The decision on payment retries was withdrawn."),
                ("withdrawn","We decided on payment retries. We withdrew that decision."),
                ("superseded","The decision on payment retries was superseded."))),
            ("결제 재시도는 정했나?","현재 결정",(
                ("rejected","결제 재시도를 하지 않기로 결정했다."),
                ("withdrawn","결제 재시도를 2회로 결정했다. 이 결정은 철회됐다."),
                ("superseded","결제 재시도 결정은 대체되었다."))),
            ("Payment retries는 정했어?","현행 결정",(
                ("rejected","Payment retries를 하지 않기로 합의했다."),
                ("withdrawn","Payment retries 결정은 철회됐다."))),
        ):
            for role,sentence in pairs:
                with self.subTest(heading=heading,sentence=sentence):
                    section = "## "+heading+"\n"+sentence+"\n"
                    self.documents([self.doc("a","policy","# Policy\n"+section)])
                    view = self.search(query)["decision_view"]
                    claim, = view["claims"]
                    self.assertEqual((role,3,sentence),(claim["role"],claim["source"]["line"],claim["source"]["excerpt"]))
                    self.assertFalse(view["work"] or view["replacements"])
                    for ambiguous in ("# Draft\n"+section, "상태: 초안\n"+section,
                                      section+"\n"*8+"Status: Draft",section+"결정 여부는 미정이다."):
                        self.assertFalse({row["role"] for row in document_claims(ambiguous,Search(query))}
                                         - {"related","unsettled"},ambiguous)
                    # A separate, earlier decision is not made current by this heading.
                    older = "Allow payment retries. 결제 재시도를 허용한다. Payment retries를 허용한다.\n"
                    competing = section.replace("\n","\n"+older,1)
                    self.assertFalse({"current","recorded"} & {item["role"] for item in
                                     document_claims(competing,Search(query))})

    def test_draft_and_unrelated_actions_cannot_supply_a_decision(self):
        for question,body in (
            ("Did we decide on payment retries?", "Status: draft\nWe decided not to allow payment retries."),
            ("Did we decide on payment retries?", "We reviewed payment retries, but decided to allow SMS retries."),
            ("Did we decide on payment retries?", "Payment retries may be withdrawn if we agree."),
            ("Did we decide on payment retries?", "We decided to allow SMS retries. Payment retries are separate."),
            ("결제 재시도는 정했나?", "상태: 초안\n결제 재시도를 하지 않기로 확정했다."),
            ("결제 재시도는 정했나?", "결제 재시도를 검토했지만 문자 재시도를 허용하기로 결정했다."),
            ("결제 재시도는 정했나?", "결제 재시도를 철회할 예정이다."),
            ("결제 재시도는 정했나?", "결제 재시도를 검토하고 문자 재시도를 2회로 결정했다."),
        ):
            with self.subTest(body=body):
                rows = document_claims(body,Search(question))
                self.assertFalse({r["role"] for r in rows} & {"recorded","current","withdrawn","changed","rejected"})

    def test_formal_and_abbreviated_minutes_use_the_same_roles(self):
        for question,role,statements in (
            ("결제 재시도는 몇 회로 결정했지?", "recorded", (
                "결제 재시도는 2회로 하기로 했다.", "결제 재시도는 2회로 하기로 함.",
                "결제 재시도는 2회로 결정함.", "결제 재시도는 2회로 결정하였다.",
                "결제 재시도를 초안의 5회에서 2회로 줄이기로 합의하였음.",
                "결제 재시도는 초안보다 줄인 2회로 결정했다.", "결제 재시도는 초안과 달리 3회로 확정함.",
                "결제 재시도는 초안 대비 한 번 줄인 3회로 결정함.",
                "결제 재시도는 2회로 의결되었습니다.", "다음 주부터 결제 재시도를 2회로 제한하기로 결정함.")),
            ("결제 재시도는 정했나?", "unsettled", (
                "결제 재시도 횟수는 아직 확정되지 않았습니다.", "결제 재시도 횟수는 합의하지 못했다.")),
            ("결제 재시도는 몇 회로 제안했지?", "proposal", (
                "결제 재시도는 5회로 제안함.", "결제 재시도를 5회로 제안하였습니다.")),
            ("Payment retries는 정했나?", "recorded", (
                "Payment retries는 2회로 확정하였습니다.", "Payment retries를 2회로 하기로 하였음.")),
            ("How many payment retries did we decide on?", "recorded", (
                "The team decided to reduce payment retries from the draft limit of five to two.",
                "The committee agreed to limit payment retries to two.",
                "The team decided to allow two payment retries, down from five in the draft.")),
            ("Did the team decide on payment retries?", "rejected", (
                "The team decided against payment retries.", "The committee rejected payment retries.")),
            ("결제 재시도는 정했나?", "rejected", (
                "결제 재시도를 허용하지 않기로 함.", "결제 재시도를 거절하였음.",
                "결제 재시도를 허용하지 않기로 결정한다.")),
            ("결제 재시도는 정했나?", "withdrawn", (
                "결제 재시도 결정을 철회함.", "결제 재시도는 2회로 결정함. 이 결정은 철회되었음.")),
        ):
            for line in statements:
                with self.subTest(line=line):
                    self.documents([self.doc("a","minutes","# Minutes\n\n"+line)])
                    first = self.search(question)["decision_view"]["claims"][0]
                    self.assertEqual((role,line,3),(first["role"],first["source"]["excerpt"],first["source"]["line"]))

    def test_decision_items_need_an_outcome_and_the_same_subject(self):
        for question,body,expected in (
            ("재시도", "   ## 합의 사항\n   * 재시도 횟수: 최대 3회", "* 재시도 횟수: 최대 3회"),
            ("결정", "결정: 2회로 제한", "결정: 2회로 제한"),
            ("재시도는 정했나?", "## 2. 결정사항\n1. 재시도는 최대 3회", "재시도는 최대 3회"),
            ("Did we decide on payment retries?", "## Decisions\n- Payment retries: two attempts.",
             "- Payment retries: two attempts."),
        ):
            with self.subTest(body=body):
                row, = document_claims(body,Search(question))
                self.assertEqual("recorded",row["role"])
                self.assertEqual(expected,body.splitlines()[row["line"]-1][row["start"]:row["end"]])
        for question,examples in (
            ("결제 재시도는 정했나?", (
                "## 미결정 사항\n- 결제 재시도는 3회로 정한다.", "## 결정 필요 사항\n- 결정: 결제 재시도 2회",
                "## 합의 사항\n- 결제 재시도", "## 결정 사항\n- 결제 재시도 검토: 최대 3회",
                "## 결정 사항\n- 결제 재시도 후보: 3회", "## 결정 사항\n- [ ] 결제 재시도: 3회",
                "## 결정 사항\n- 결제 재시도는 논의 중이다. 문자 발송은 3회로 제한.",
                "## 결정 사항\n- 결제 재시도는 3회로 제한할 예정임.", "결정: 결제 재시도는 별도로 정한다.")),
            ("Did we decide on payment retries?", (
                "## Decisions needed\n- Decision: Limit payment retries to two.",
                "## Open decisions\n- We decided on two payment retries.",
                "## Decisions\n- Payment retries are not limited to two.",
                "## Decisions\n- Limit payment retries to two if approved.",
                "## Decisions\n- Discuss payment retries in two days.",
                "## Decisions\n- Payment retries: two or three.", "## Decisions\n- Payment retries: maybe two",
                "## Decisions\n- Limit payment retries to two?", "## Decisions\n- “Limit payment retries to two.”",
                "## Decisions\n- Payment retries\n- Limit SMS retries to two.",
                "# Draft\n## Decisions\n- Limit payment retries to two.")),
        ):
            for body in examples:
                with self.subTest(body=body):
                    rows = document_claims(body,Search(question))
                    self.assertFalse({"recorded","current"} & {item["role"] for item in rows})

    def test_list_answer_precedes_a_draft_but_not_a_literal_hit(self):
        question = "결제 재시도는 몇 회로 결정했지?"
        decision = "- 결제 재시도는 2회로 제한"
        body = "# 회의록\n## 초안\n결제 재시도를 5회로 결정함.\n## 결정 사항\n"+decision
        minutes = self.doc("a","minutes",body)
        self.documents([minutes])
        result = self.search(question)
        first = result["results"][0]["rows"][0]
        claim = result["decision_view"]["claims"][0]
        self.assertEqual((decision,"일부 검색어 일치"),(first["text"],first["label"]))
        self.assertEqual(("recorded",5,decision),
                         (claim["role"],claim["source"]["line"],claim["source"]["excerpt"]))
        self.documents([minutes,self.doc("z","questions","# 메모\n"+question)])
        literal = self.search(question)["results"][0]
        self.assertEqual(("z","문장 일치"),(literal["id"],literal["rows"][0]["label"]))
        ordinary = self.search("결제 재시도를 5회로")["results"][0]
        self.assertEqual("결제 재시도를 5회로 결정함.",ordinary["rows"][0]["text"])

    def test_present_tense_can_delegate_the_decision_or_set_a_value(self):
        question = Search("재시도 간격은 정했나?")
        for heading in ("# 회의록","## 현행 결정","## 결정 사항"):
            for detail in ("운영팀이 결정한다.","발주기관과 협의하여 정한다.","별도로 정합니다.","추후 결정할 예정임."):
                with self.subTest(heading=heading,detail=detail):
                    rows = document_claims(heading+"\n- 재시도 간격은 "+detail,question)
                    self.assertFalse({"recorded","current"} & {item["role"] for item in rows})
            for detail in ("15초로 정한다.","최대3분으로 결정합니다.","두 시간으로 확정한다."):
                with self.subTest(heading=heading,detail=detail):
                    row, = document_claims(heading+"\n- 재시도 간격은 "+detail,question)
                    self.assertEqual("current" if heading=="## 현행 결정" else "recorded",row["role"])

    def test_plans_examples_conditions_and_other_topics_stay_out_of_conclusions(self):
        for question,statements in (
            ("결제 재시도는 정했나?", (
                "초안: 결제 재시도는 초안보다 줄인 2회로 결정했다.",
                "초안: 결제 재시도를 2회로 결정함.", "결제 재시도를 2회로 결정함을 가정하였다.",
                "결제 재시도를 검토하기로 함.", "결제 재시도는 추후 결정하기로 하였다.",
                "결제 재시도 횟수는 다음 회의에서 결정한다.", "결제 재시도 횟수는 추후 확정합니다.",
                "결제 재시도 조건이 맞으면 2회로 하기로 함.", "결제 재시도 방침은 승인할 경우 2회로 결정함.",
                "결제 재시도는 2회로 결정할 예정임.", "승인되면 결제 재시도를 2회로 결정함.",
                "“결제 재시도를 2회로 결정했다.”", "“결제 재시도를 2회로 결정함. 다음 회의를 기다린다.”",
                "결제 재시도를 검토한 뒤 문자 재시도를 2회로 확정함.")),
            ("Did we decide on payment retries?", (
                "The draft said the team decided on five payment retries.",
                "Draft: Compared to the draft, the team decided to limit payment retries to three.",
                "The team decided to discuss payment retries next month.",
                "If approved, the team decided to allow payment retries.",
                "The team decided on payment retries provided that the board approved.",
                "“The team decided to allow payment retries.”", "“The team decided on payment retries. End.”",
                "The team decided on SMS retries after discussing payment retries.")),
        ):
            for line in statements:
                for heading in ("# Minutes", "## Current decision"):
                    with self.subTest(line=line,heading=heading):
                        roles = {item["role"] for item in document_claims(heading+"\n"+line,Search(question))}
                        self.assertFalse(roles-{"unsettled","related","plan"})

    def test_a_reference_to_the_old_value_does_not_override_a_draft_label(self):
        for question,line in (
            ("결제 재시도는 몇 회로 결정했지?", "결제 재시도는 초안 5회를 2회로 줄이기로 결정했다."),
            ("Did we decide on payment retries?", "The team decided to reduce payment retries from the draft limit of five to two."),
        ):
            for prefix in ("# 초안", "# Notes\nStatus: draft", "# Decisions\n## Examples"):
                with self.subTest(line=line,prefix=prefix):
                    self.assertFalse({entry["role"] for entry in document_claims(prefix+"\n"+line,Search(question))}
                                     & {"recorded","current"})

    def test_first_proposal_and_first_payment_are_different_subjects(self):
        draft = "The team proposed limiting payment retries to four in the initial draft."
        final = "The team decided to reduce payment retries from the draft limit of four to two."
        docs = [self.doc("z","proposal",draft),self.doc("a","minutes",final)]
        for order in permutations(docs):
            self.documents(order)
            for name in ("initial proposal","first proposal","proposal","first draft"):
                question = f"What was the {name} for payment retries?"
                result = self.search(question)
                hit = result["results"][0]
                claim = result["decision_view"]["claims"][0]
                self.assertEqual(("z",draft),(hit["id"],hit["rows"][0]["text"]))
                self.assertEqual(("proposal",draft),(claim["role"],claim["source"]["excerpt"]))
        query = Search("What was the proposal for first payment retries?")
        self.assertFalse(query.same_subject(draft))
        self.assertTrue(query.same_subject("The team proposed allowing three retries after the first payment."))

    def test_each_conclusion_and_its_own_reason_stay_distinct(self):
        actions = ("We decided to limit payment retries to two.",
                   "We decided not to allow payment retries.")
        other = "We decided to limit SMS retries because of a delay."
        self.documents([self.doc("record","notes",actions[0]+" "+other+"\n"+actions[1])])
        view = self.search("Why did we decide on payment retries?")["decision_view"]
        self.assertEqual(set(actions),{entry["source"]["excerpt"] for entry in view["claims"]})
        html = decision_panel(view,lambda *args,**kwargs:"")
        self.assertTrue("대조하세요" in html or "Compare the sources" in html)
        self.assertNotIn(other,html)

    def test_timing_and_negative_questions_favor_the_requested_record(self):
        docs = [
            self.doc("a","adopted","We decided to allow payment retries."),
            self.doc("b","declined","We decided not to allow payment retries."),
            self.doc("c","withdrawn","The decision on payment retries was withdrawn."),
        ]
        self.documents(docs)
        for question,expected in (("Did we decide not to allow payment retries?","b"),
                                  ("Was the decision on payment retries withdrawn?","c")):
            result = self.search(question)
            self.assertEqual(expected,result["results"][0]["id"])
            self.assertEqual(expected,result["decision_view"]["claims"][0]["document"])
