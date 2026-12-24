"""Recognized credentials are excluded only from agent evidence."""
from contextlib import closing
import json
import unittest

from colvia import work_dependencies
from colvia.knowledge_scope import ScopeManager
from colvia.work import WorkService
import test_knowledge_portal_setup_catalog as fixtures


class AgentCredentialTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SetupCatalogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.cli = self.fixture.cli
        self.synthetic = "PUBLIC_FIXTURE_ONLY_" + "z" * 24

    def approve(self, *args):
        preview = self.cli("select", *args)
        return self.cli("select", *args, "--receipt", preview["receipt"])

    def no_disclosure(self, result, *values):
        encoded = json.dumps(result, ensure_ascii=False)
        for value in values:
            self.assertFalse(value in encoded, "synthetic credential appeared in agent output")

    def test_explicit_document_is_checked_again_and_revocation_preserves_local(self):
        doc = self.fixture.docs / "Customer-Notes.md"
        doc.write_text("# 고객 회의 자료\n\n회의표본검토를 정리했습니다.\n"
                       f'api_key = "{self.synthetic}"\n', encoding="utf-8")
        preview = self.cli("select", "--folder", "docs")
        self.assertEqual(0, preview["registered"])
        self.approve("--folder", "docs")
        self.assertEqual([], self.cli("search", "회의표본검토")["results"])
        self.approve("--file", str(doc), "--agent")
        local = self.cli("search", "회의표본검토")["results"][0]
        source = self.cli("source",local["rows"][0]["sources"][0]["id"])
        self.assertTrue(self.synthetic in json.dumps(source), "the exact local document remained readable")
        without_match = self.cli("search", "일치하지않는질의", "--agent")
        for query in ("회의표본검토", self.synthetic, self.synthetic[:14], self.synthetic[:8] + "wrong"):
            value = self.cli("search", query, "--agent")
            self.assertEqual(without_match, value)
            self.assertEqual("partial", value["status"])
            self.assertEqual([], value["results"])
            self.no_disclosure(value, self.synthetic, doc.name)
        self.approve("--agent-clear")
        self.assertEqual("local-only",self.cli("search","회의표본검토","--agent")["status"])
        self.assertTrue(self.cli("search","회의표본검토")["results"])

    def test_selected_folders_allow_normal_business_documents_and_new_files(self):
        docs = self.fixture.docs
        samples = {"contracts":"계약이행표본","customers":"납품일정표본","meetings":"의사록검증표본"}
        for directory, term in samples.items():
            parent=docs/directory
            parent.mkdir()
            (parent/"Note.md").write_text(f"# 업무 예제\n\n{term} 고객·계약·회의의 다음 일정을 확인합니다.\n",encoding="utf-8")
        scope=ScopeManager(self.fixture.entry,self.fixture.root,self.fixture.binding)
        preview=scope.preview("add",["docs"])
        self.assertEqual(3,len(preview["include"]))
        scope.apply(preview)
        for term in samples.values():
            self.assertTrue(self.cli("search",term)["results"])
            self.assertEqual("local-only",self.cli("search",term,"--agent")["status"])
        fresh=docs/"meetings"/"Updated.md"
        fresh.write_text("# 새 회의 문서\n\n공유가능한회의결정 고객 확인 후 납품합니다.\n"
                         "설정 예시 api_key = $" "{COLVIA_EXAMPLE_KEY}\n",encoding="utf-8")
        self.assertTrue(self.cli("search","공유가능한회의결정")["results"])
        self.approve("--file",str(fresh),"--agent")
        evidence=self.cli("search","공유가능한회의결정","--agent")
        self.assertEqual("matches",evidence["status"])
        self.assertTrue(evidence["results"])

    def test_title_and_full_unclipped_source_are_screened(self):
        doc=self.fixture.root/"Meeting.md"
        token="sk-"+"T"*24
        doc.write_text("# 제목표본 "+token+"\n\n제목아래검색 문장을 적습니다.\n",encoding="utf-8")
        other=self.fixture.root/"Long.md"
        other.write_text("# 긴 합성 예제\n\n긴문장검색 "+("가"*330)+f" api_key = '{self.synthetic}'\n",encoding="utf-8")
        continued=self.fixture.root/"Multiline.json"
        continued.write_text('{\n  "caption": "여러줄구조검색",\n  "api_key":\n    "'+self.synthetic+'"\n}\n',encoding="utf-8")
        self.approve("--file",str(doc),"--file",str(other),"--file",str(continued),"--agent")
        for query in ("제목아래검색","긴문장검색","여러줄구조검색",token):
            outcome=self.cli("search",query,"--agent")
            self.assertFalse(outcome["results"])
            self.no_disclosure(outcome,self.synthetic,token)
        for query in ("제목아래검색","긴문장검색","여러줄구조검색"):
            self.assertTrue(self.cli("search",query)["results"])

    def test_work_text_title_and_accepted_body_are_protected_but_clean_work_remains(self):
        entry=self.fixture.entry
        _,store,ws=entry.workspace(self.fixture.root,readonly=False)
        with closing(store):
            work=WorkService(store,ws)
            def planned(name,title,goal):
                return work.plan(operation=name+"-plan",work=name,title=title,
                                 goal=goal,scope=[name+".md"],checks=["본문 확인"])
            planned("bad-title","일정표본 " + "sk-"+"T"*24,"제목검증을 확인합니다.")
            planned("bad-record","회의 검토","회의검증 api_key = '"+self.synthetic+"'")
            for name,title,body in (
                ("bad-accepted","납품 기록","# 납품검증\n\n확정 문장.\napi_key = '"+self.synthetic+"'\n"),
                ("clean-accepted","정상 기록","# 정상판확인\n\n합성 납품을 마쳤습니다.\n"),
            ):
                plan=planned(name,title,"업무 범위를 검증합니다.")
                work.approve(operation=name+"-approve",work=name,receipt=plan["receipt"],statement="합성 승인")
                work.start(operation=name+"-start",work=name)
                (self.fixture.root/(name+".md")).write_text(body,encoding="utf-8")
                review=work.submit(operation=name+"-submit",work=name,summary="합성 제출",
                                   checks=[dict(name="본문 확인",status="passed",detail="확인")])
                work.accept(operation=name+"-accept",work=name,receipt=review["receipt"],statement="합성 수락")
            relation=work_dependencies.preview(store,"bad-title",None,"clean-accepted")
            work_dependencies.apply(store,"bad-title",None,"clean-accepted",basis=relation["basis"],
                                    request="합성 선행 기록 확인",recorder="agent",operation="link-two-works")
        self.approve("--agent-work")
        for query,name in (("제목검증","bad-title"),("회의검증","bad-record"),("납품검증","bad-accepted")):
            self.assertIn(name,{hit["id"] for hit in self.cli("search",query)["results"]})
            outcome=self.cli("search",query,"--agent")
            self.assertEqual("partial",outcome["status"])
            self.assertFalse(outcome["results"])
            self.no_disclosure(outcome,self.synthetic,"sk-"+"T"*24)
        clean=self.cli("search","정상판확인","--agent")
        self.assertTrue(any(hit.get("acceptance",{}).get("revision")==1 for hit in clean["results"]))
        self.no_disclosure(clean,self.synthetic,"sk-"+"T"*24,"bad-title")
        self.no_disclosure(self.cli("search",self.synthetic,"--agent"),self.synthetic,"sk-"+"T"*24)
        self.assertEqual([], self.cli("search", "?!", "--agent")["results"])
        no_match = self.cli("search", "일치하지않는질의", "--agent")
        self.assertEqual(no_match, self.cli("search", self.synthetic[:14], "--agent"))
        self.assertEqual(no_match, self.cli("search", self.synthetic[:8] + "wrong", "--agent"))
        note=self.fixture.root/"Linked.md"
        note.write_text("# 깨끗한 첨부\n\n연결검증표본 업무 일정입니다.\n적용 Work: bad-accepted · 수락 1판\n",
                        encoding="utf-8")
        self.approve("--file",str(note),"--agent")
        result=self.cli("search","연결검증표본","--agent")
        self.assertTrue(result["results"],"a clean document can still provide its own evidence")
        self.no_disclosure(result,self.synthetic,"bad-accepted")
