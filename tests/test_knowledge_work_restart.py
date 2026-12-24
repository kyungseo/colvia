"""Exercise Work retrieval with zero linked documents and with old history."""
from contextlib import closing
import json
import unittest

from colvia import progress, work_dependencies, work_history
from colvia.knowledge import managed_lookup
from colvia.knowledge_decisions import document_claims
from colvia.knowledge_match import Search
from colvia.planning import Planning
from colvia.work import WorkService
import test_knowledge_portal_setup_catalog as cases

WORK = "payment-retry"
TITLE = "결제 재시도 개선"
GOAL = "중복청구 예방"
CHECK = "재결제 검증"
DASHBOARD = "결제 결과 대시보드"
CANDIDATE = "환불 자동화"
REASON = "상담시간 단축"
ACCEPT = "지연시간 감소로 수락"
CURRENT_BODY = "MAX_ATTEMPTS = 3\n"


def seed(fixture,*,long=True):
    target=fixture.root/"retry.py"
    target.write_text("MAX_ATTEMPTS = 2\n")
    _, store, workspace=fixture.entry.workspace(fixture.root,readonly=False)
    with closing(store):
        work=WorkService(store,workspace)
        plan=work.plan(operation="retry-plan",work=WORK,title=TITLE,goal=GOAL,
                       scope=["retry.py"],checks=[CHECK])
        work.approve(operation="retry-approve",work=WORK,receipt=plan["receipt"],statement="중복 결제 검증 범위를 승인")
        work.start(operation="retry-start",work=WORK)
        if long:
            for index in range(23):
                head,_=work._head(WORK)
                previous=store.head("progress:"+WORK)
                progress.save(work,WORK,f"progress-{index}",progress.receipt(work,WORK,head,previous),{
                    "done":"재시도 테스트 준비","checked":f"중간 점검 {index}",
                    "remaining":"지연 보고서 대조","next_action":"대조표 확인"})
        for number,data in ((1,"MAX_ATTEMPTS = 5\n"),(2,"MAX_ATTEMPTS = 4\n"),(3,CURRENT_BODY)):
            target.write_text(data)
            submitted=work.submit(operation=f"retry-submit-{number}",work=WORK,
                                  summary="최대 세 번 재시도" if number==3 else f"재시도 횟수 검토 {number}",
                                  checks=[{"name":CHECK,"status":"passed","detail":"중복 청구 없음"}])
            if number<3:
                work.revise(operation=f"retry-revise-{number}",work=WORK,receipt=submitted["receipt"],
                            statement=f"{number}판의 재시도 상한이 너무 큼")
            else:
                work.accept(operation="retry-accept",work=WORK,receipt=submitted["receipt"],statement=ACCEPT)
        work.plan(operation="dashboard-plan",work="payment-dashboard",title=DASHBOARD,goal="현황 확인",
                  scope=["dashboard.md"],checks=["열기"])
        dependency=work_dependencies.preview(store,"payment-dashboard",None,WORK)
        work_dependencies.apply(store,"payment-dashboard",None,WORK,basis=dependency["basis"],
                                request="수락 완료 뒤 결과 대시보드 연결",recorder="agent",operation="retry-dependency")
        Planning(store).save_candidate(operation="refund-candidate",candidate="refund-automation",
                                       title=CANDIDATE,reason=REASON)
        if long:
            page=work_history.history(store,WORK)
            assert page["next"] is not None and not any(row["kind"]=="plan" for row in page["items"])
        return store.root().ref


class WorkRestartTests(unittest.TestCase):
    def setUp(self):
        self.sample=cases.SetupCatalogTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)

    def test_no_docs_title_checks_candidate_and_exact_accepted_sources(self):
        start=seed(self.sample)
        search=self.sample.cli("search","결제 재시도")
        self.assertEqual(0,search["registered"])
        hit=next(item for item in search["results"] if item["id"]==WORK)
        self.assertEqual((3,"completed"),(hit["work"]["revision"],hit["work_state"]))
        self.assertEqual(DASHBOARD,hit["next_work"][0]["title"])
        records={row["role"]:row for row in hit["journey"]["facts"]}
        self.assertEqual([GOAL],records["goal"]["facts"]["text"])
        self.assertEqual([CHECK],records["plan"]["facts"]["check"])
        self.assertIn("최대 세 번"," ".join(records["submit"]["facts"]["text"]))
        self.assertEqual([ACCEPT],records["accept"]["facts"]["text"])
        self.assertEqual(2,records["request-changes"]["revision"])
        self.assertEqual(["지연 보고서 대조"],records["progress"]["facts"]["remaining"])
        self.assertEqual("verified",self.sample.cli("source",records["goal"]["source"]["id"])["status"])
        self.assertEqual("verified",self.sample.cli("source",records["progress"]["source"]["id"])["status"])
        opened=self.sample.cli("source",hit["work"]["source"]["id"])
        self.assertEqual(CURRENT_BODY,opened["excerpt"])
        self.assertEqual(hit["work"]["submission"],opened["work"]["submission"])
        check=self.sample.cli("search",CHECK)
        self.assertIn(WORK,[entry["id"] for entry in check["results"]])
        candidate,=self.sample.cli("search",REASON)["results"]
        self.assertEqual(("candidate",CANDIDATE,REASON),(candidate["match"],candidate["title"],candidate["rows"][0]["text"]))
        self.assertEqual("candidate",self.sample.cli("source",candidate["rows"][0]["sources"][0]["id"])["record"])
        _,store,_=self.sample.entry.workspace(self.sample.root,readonly=True)
        with closing(store):
            self.assertEqual(start,store.root().ref)

    def test_document_numeric_decision_still_requires_definite_status(self):
        for clause in ("재시도는 최대 3회로 한다.","재시도는 최대 3회로 정한다."):
            claims=document_claims("# 재시도 정책\n## 현재 결정\n"+clause,Search("재시도"))
            self.assertEqual(["current"],[item["role"] for item in claims])
        for clause in ("재시도는 최대 3회로 한다는 제안은 아직 미승인이다.",
                       "재시도 횟수는 미정이다.","재시도 결정은 철회됐다.","재시도 관련 업무를 한다."):
            claims=document_claims("# 재시도 정책\n## 현재 결정\n"+clause,Search("재시도"))
            self.assertFalse(any(item["role"]=="current" for item in claims))



class ProtectedRecordTests(unittest.TestCase):
    def test_no_docs_protected_plan_and_exact_current_acceptance_remain_distinct(self):
        import test_knowledge_work_acceptance as cases
        import test_scoped_git_text_auto as git_fixture

        host=cases.PortalWorkAcceptanceTests()
        host.setUp()
        self.addCleanup(host.doCleanups)
        sample=host.sample
        sample.checker.write_bytes(git_fixture.CHECKER_LF)
        sample.target.write_bytes(git_fixture.ORIGINAL_CRLF)
        host.catalog.write_text(json.dumps({"version":1,"documents":[]}))
        from unittest.mock import patch

        first=sample.submitted()
        sample.cli("revise","--receipt",first["revise_receipt"],"--statement","Check the exact output")
        revised = b"export const answer = 44;\r\n"

        def edit(directory,plan):
            target=directory/"editing"/plan["target"]
            self.assertEqual(git_fixture.REVIEWED_CRLF,target.read_bytes())
            target.write_bytes(revised)
            return {"protected":True,"closed":True,"child":"closed","probe_sha256":"b"*64}

        def check(sealed,_scratch,_plan,inputs):
            self.assertEqual({"value.ts":revised,"check.ts":git_fixture.CHECKER_LF},inputs)
            self.assertEqual(revised,(sealed/"value.ts").read_bytes())
            return {"exit":0,"stdout":"second sealed check","stderr":""}

        with patch.object(sample.runner,"start",side_effect=edit),patch.object(sample.runner,"check",side_effect=check):
            sample.cli("start")
            revision=sample.cli("submit")
        accepted=sample.accept(revision)
        result=host.run_cli("search","Change synthetic answer")
        self.assertEqual(0,result["registered"])
        hit,=result["results"]
        self.assertTrue(hit["journey"]["scoped"])
        facts={item["role"]:item for item in hit["journey"]["facts"]}
        self.assertNotIn("goal",facts)
        self.assertEqual(["check.ts"],facts["plan"]["facts"]["check"])
        self.assertEqual(["Accept exact revision"],facts["accept"]["facts"]["text"])
        self.assertEqual(["Check the exact output"],facts["request-changes"]["facts"]["text"])
        self.assertEqual((1,2),(facts["request-changes"]["revision"],facts["accept"]["revision"]))
        self.assertEqual(accepted["acceptance"],hit["work"]["decision"])
        source=host.run_cli("source",hit["work"]["source"]["id"])
        self.assertEqual(revision["submission"],source["work"]["submission"])
        from hashlib import sha256
        from colvia.knowledge import visible
        self.assertEqual(sha256(revised).hexdigest(),source["sha256"])
        self.assertEqual(visible(revised.decode()),source["excerpt"])
        self.assertEqual("verified",host.run_cli("source",facts["plan"]["source"]["id"])["status"])
        decision=host.run_cli("source",facts["accept"]["source"]["id"])
        self.assertEqual(("verified","Accept exact revision"),(decision["status"],decision["excerpt"]))

    def test_pseudonym_plan_does_not_add_journey_fields(self):
        from colvia.knowledge_journey import direct_records
        self.assertEqual([],direct_records(None,{"private":True}))
