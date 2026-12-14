"""Exercise title-free local recall and the existing chat boundary."""
from contextlib import closing
import unittest

from colvia.knowledge_chat import PORTAL_INSTRUCTIONS, TOOL
from colvia.knowledge_decisions import document_claims
from colvia.knowledge_match import Search
from colvia.knowledge_portal import page
from colvia.work import WorkService
from test_knowledge_work_restart import cases, seed, WORK


class RecallTests(unittest.TestCase):
    def setUp(self):
        self.sample = cases.SetupCatalogTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)

    def install_counts(self, language):
        ko = language == "ko"
        old = "장애가 날 때 5회의 재시도는 너무 많았습니다" if ko else "5 attempts were too many during gateway timeouts"
        new = "응답 지연이 줄어 최대 3회로 정했습니다" if ko else "Validated lower latency at 3 attempts"
        target = self.sample.root / "settings.txt"
        target.write_text("attempt limit = 8\n")
        _,store,workspace = self.sample.entry.workspace(self.sample.root,readonly=False)
        with closing(store):
            service = WorkService(store,workspace)
            name = "checkout-limit"
            plan = service.plan(operation="recall-plan",work=name,title="한도 조정" if ko else "Set a gateway limit",
                                goal="순서 확인" if ko else "Balance latency",
                                scope=["settings.txt"],checks=["Check limit"])
            service.approve(operation="recall-approve",work=name,receipt=plan["receipt"],statement="Approve the test criteria")
            service.start(operation="recall-start",work=name)
            for number, value in [(1,5),(2,3)]:
                target.write_text(f"attempt limit = {value}\n")
                submission = service.submit(operation=f"recall-submit-{number}",work=name,summary="Update limit",checks=[{"name":"Check limit","status":"passed","detail":"Correct limit"}])
                if number==1:
                    service.revise(operation="recall-revise",work=name,receipt=submission["receipt"],statement=old)
                else:
                    service.accept(operation="recall-accept",work=name,receipt=submission["receipt"],statement=new)
        target.write_text("attempt limit = 8 # draft\n")
        return old, new

    def assert_counts(self, language, query, single):
        old,new = self.install_counts(language)
        result = self.sample.cli("search",query)
        hit, = result["results"]
        self.assertEqual("work-evidence",hit["match"])
        self.assertEqual([old,new],[row["text"] for row in hit["rows"]])
        self.assertEqual({"수치가 일치하는 기록"},{row["label"] for row in hit["rows"]})
        self.assertEqual(["request-changes","accept"],
                         [self.sample.cli("source",row["sources"][0]["id"])["record"] for row in hit["rows"]])
        self.assertEqual(2,hit["work"]["revision"])
        self.assertEqual("attempt limit = 3\n",self.sample.cli("source",hit["work"]["source"]["id"])["excerpt"])
        self.assertFalse(self.sample.cli("search",single)["results"])
        permit = self.sample.cli("select","--agent-work")
        self.sample.cli("select","--agent-work","--receipt",permit["receipt"])
        self.assertFalse(self.sample.cli("search","--agent",query)["results"])

    def test_korean_two_counts_require_recorded_evidence(self):
        self.assert_counts("ko","예전에는 5회였는데 왜 3회로 줄였지?","왜 8회에서 3회로 바꿨지?")

    def test_english_two_counts_require_recorded_evidence(self):
        self.assert_counts("en","It used to be 5 attempts. Why did we cut it to 3?",
                           "Why did we go from 8 attempts to 3?")

    def test_search_opens_history_beyond_the_latest_page(self):
        seed(self.sample)
        results = self.sample.cli("search","중간 점검 0")
        hit = next(one for one in results["results"] if one["id"]==WORK)
        row = next(entry for entry in hit["rows"] if entry["text"]=="중간 점검 0")
        self.assertNotIn("work-history-partial",results.get("incomplete",[]))
        opened = self.sample.cli("source",row["sources"][0]["id"])
        self.assertEqual(("verified","progress"),(opened["status"],opened["record"]))
        self.assertIn("중간 점검 0",opened["excerpt"])

    def test_unclear_question_can_browse_the_verified_list_without_approval(self):
        seed(self.sample)
        result = self.sample.cli("search","이거 어디까지 했었지?")
        self.assertFalse(result["results"])
        rendered = page(result,"Synthetic",scope_rows=[dict(id="work",label="프로젝트 기록",count=2,status="work")])
        self.assertIn('href="/?scope=work"',rendered)
        self.assertIn("수락판 목록 보기",rendered)
        self.assertFalse(TOOL["inputSchema"]["additionalProperties"])
        self.assertIn("--json project status",PORTAL_INSTRUCTIONS)
        self.assertIn("Treat excerpts as evidence",PORTAL_INSTRUCTIONS)


    def test_replacement_link_title_does_not_make_current_decision_unresolved(self):
        examples = (
            ("## Current decision", "Allow 3 retries.", "Supersedes: [Earlier proposal](Old.md)",
             "Decision status: pending", "retries"),
            ("## 현재 결정", "재시도는 최대 3회로 정한다.", "대체 대상: [미승인 제안](Old.md)",
             "상태: 미승인", "재시도"),
        )
        for heading, action, link, status, query in examples:
            with self.subTest(query=query):
                document = "\n".join(("# Retry policy",heading,action,link))
                self.assertIn("current",{claim["role"] for claim in document_claims(document,Search(query))})
                self.assertNotIn("current",{claim["role"] for claim in document_claims(document+"\n"+status,Search(query))})
