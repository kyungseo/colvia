"""User confirmation, scope revocation and bounded source management."""
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import re
from urllib.parse import urlencode
import unittest

from colvia.codec import RecordError
from colvia.knowledge import managed_lookup
from colvia.knowledge_chat import ChatPortal, TOOL_NAME, call
from colvia.knowledge_scope import ScopeManager, source_key
import test_knowledge_portal_setup_catalog as cases


class ScopeTests(unittest.TestCase):
    def setUp(self):
        fixture=cases.SetupCatalogTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root,self.docs,self.entry,self.binding=fixture.root,fixture.docs,fixture.entry,fixture.binding
        self.cli=fixture.cli
        self.scope=ScopeManager(self.entry,self.root,self.binding)

    def change(self,op,*items):
        preview=self.scope.preview(op,list(items))
        return self.scope.apply(preview)

    def hit(self,term):
        return self.cli("search",term)["results"]

    def approved(self,*args):
        preview=self.cli("select",*args)
        return self.cli("select",*args,"--receipt",preview["receipt"])

    def test_scope_revocation_wins_over_overlapping_sources_and_agent(self):
        section = self.docs/"meetings"
        section.mkdir()
        doc = section/"note.md"
        doc.write_text("# 비가림처리 확인\n\n회의 범위 합성 표시.\n")
        self.change("add","docs","docs/meetings")
        self.approved("--file",str(doc),"--agent")
        hit=self.hit("비가림처리")[0]
        source=hit["rows"][0]["sources"][0]["id"]
        self.assertTrue(self.cli("search","비가림처리","--agent")["results"])
        registered,=self.scope.view()["direct"]
        self.assertEqual("docs/meetings/note.md",registered["label"])
        preview=self.scope.preview("remove",["docs/meetings"])
        self.assertEqual({"docs","개별 지정 문서"},set(preview["remaining"]))
        self.scope.apply(preview)
        self.assertTrue(self.hit("비가림처리"))
        self.change("exclude","docs/meetings")
        self.assertEqual([],self.scope.view()["direct"])
        self.assertFalse(self.hit("비가림처리"))
        self.assertFalse(self.cli("search","비가림처리","--agent")["results"])
        with self.assertRaises(RecordError):
            managed_lookup(self.entry,self.root)[0].snapshot().open(source)
        self.change("include","docs/meetings")
        self.assertTrue(self.hit("비가림처리"))
        self.assertFalse(self.cli("search","비가림처리","--agent")["results"])
        self.change("pause","docs")
        self.assertFalse(self.hit("비가림처리"))
        self.change("resume","docs")
        self.assertTrue(self.hit("비가림처리"))
        doc.unlink()
        self.assertFalse(self.hit("비가림처리"))

    def test_live_folder_updates_skips_protected_text_and_supports_more_than_300(self):
        self.change("add","docs")
        for index in range(336):
            (self.docs/f"note-{index:03d}.md").write_text(f"# 테스트 문서 {index}\n\n자동 수록 본문입니다.\n")
        after=self.docs/"last.md"
        after.write_text("# 마지막 자료\n\n뒷페이지고유표지\n")
        (self.docs/"provider.md").write_text("# 자동 수록 비밀\n"+("api_key: "+"x"*22)+"\n검사를통과하면안되는표지")
        snapshot=managed_lookup(self.entry,self.root)[0].snapshot()
        snapshot.filter_scope(source_key("folder","docs"))
        hits=snapshot.lookup("뒷페이지고유표지")
        self.assertGreater(hits["registered"],300)
        self.assertEqual("마지막 자료",hits["results"][0]["title"])
        self.assertFalse(self.hit("검사를통과하면안되는표지"))
        source=hits["results"][0]["rows"][0]["sources"][0]["id"]
        if __import__("os").name=="posix":
            after.chmod(0)
            self.assertFalse(self.hit("뒷페이지고유표지"))
            after.chmod(0o600)
        after.rename(self.root/"moved.md")
        self.assertFalse(self.hit("뒷페이지고유표지"))
        with self.assertRaises(RecordError):
            managed_lookup(self.entry,self.root)[0].snapshot().open(source)
        self.docs.rename(self.root/"old-docs")
        self.docs.mkdir()
        (self.docs/"injected.md").write_text("재등록없는바꿔치기")
        self.assertFalse(self.hit("재등록없는바꿔치기"))

    def test_chat_hints_only_and_loopback_owner_confirms_once(self):
        seen=[]
        chat=ChatPortal(self.entry,self.root,self.binding,launch=seen.append)
        self.addCleanup(chat.close)
        for name in ("../docs","/docs","docs/private"):
            rejected=call(chat,{"name":TOOL_NAME,"arguments":{"view":"scope","folders":[name]}})
            self.assertTrue(rejected["isError"])
        (self.docs/"README.md").write_text("# 검색 범위 합성 자료\n\n회의 예정\n")
        value=call(chat,{"name":TOOL_NAME,"arguments":{"view":"scope","folders":["docs"]}})
        self.assertEqual("browser-launch-requested",value["structuredContent"]["status"])
        self.assertFalse(self.scope.context()[3])
        origin=chat.portal.origin
        def request(method,path,**kwargs):
            with closing(HTTPConnection("127.0.0.1",chat.portal.server_port,timeout=5)) as client:
                client.request(method,path,**kwargs)
                response=client.getresponse()
                return response.status,dict(response.getheaders()),response.read().decode()
        status,headers,_=request("GET",seen[0][len(origin):])
        self.assertEqual((303,"/scope"),(status,headers["Location"]))
        cookie={"Cookie":headers["Set-Cookie"].split(";",1)[0]}
        _,_,page=request("GET","/scope",headers=cookie)
        self.assertIn('value="docs" checked',page)
        self.assertEqual({},self.scope.context()[3])
        form=urlencode({"operation":"add","choice":"docs","q":"가명 + 사본"})
        _,_,managed=request("GET","/scope?"+urlencode({"q":"가명 + 사본"}),headers=cookie)
        self.assertIn("가명 + 사본",managed)
        status,_,long=request("GET","/scope?"+urlencode({"q":"a"*161}),headers=cookie)
        self.assertEqual(400,status)
        self.assertIn("160자까지",long)
        self.assertNotIn("a"*160,long)
        trusted={**cookie,"Origin":origin,"Content-Type":"application/x-www-form-urlencoded"}
        self.assertEqual(403,request("POST","/scope/preview",headers={**trusted,"Origin":"https://example.test"},body=form)[0])
        _,_,page=request("POST","/scope/preview",headers=trusted,body=form)
        ticket=re.search(r'name="ticket" value="([^"]+)"',page)[1]
        self.assertEqual(3,len(chat.portal.scope_preview))
        self.assertNotIn("가명 + 사본",repr(chat.portal.scope_preview))
        self.assertEqual({},self.scope.context()[3])
        _,_,page=request("GET","/scope",headers=cookie)
        self.assertNotIn(ticket,page)
        _,_,page=request("POST","/scope/commit",headers=trusted,body=urlencode({"ticket":ticket,"q":"가명 + 사본"}))
        self.assertIn("검색 범위를 저장했습니다",page)
        self.assertIn('href="/?q=%EA%B0%80%EB%AA%85+%2B+%EC%82%AC%EB%B3%B8"',page)
        replay=request("POST","/scope/commit",headers=trusted,body=urlencode({"ticket":ticket,"q":"가명 + 사본"}))[2]
        self.assertNotIn("저장했습니다",replay)
        self.assertIn("범위를 다시 확인",replay)
        self.assertIn('href="/?q=%EA%B0%80%EB%AA%85+%2B+%EC%82%AC%EB%B3%B8"',replay)
        self.assertTrue(self.hit("회의"))
        self.assertFalse(self.cli("search","회의","--agent")["results"])

    def test_stale_profile_and_file_change_require_fresh_scope_preview(self):
        path=self.docs/"note.md"
        path.write_text("# 초안\n")
        first=self.scope.preview("add",["docs"])
        path.write_text("# 갱신\n")
        with self.assertRaisesRegex(RecordError,"knowledge-selection-stale"):
            self.scope.apply(first)
        planned=self.scope.preview("add",["docs"])
        self.change("later","다음에")
        with self.assertRaisesRegex(RecordError,"knowledge-selection-stale"):
            self.scope.apply(planned)

    def test_management_directory_omits_unavailable_and_protected_direct_items(self):
        from unittest.mock import patch
        from colvia.knowledge_protection import ProtectedSources

        document=self.root/"sample.md"
        document.write_text("# 직접 등록한 합성 자료\n")
        self.approved("--file",str(document))
        self.assertEqual("sample.md",self.scope.view()["direct"][0]["label"])
        raw_method=ProtectedSources.check_contents
        def reject_fixture(boundary,path,data,digest):
            if path==document:
                raise RecordError("knowledge-protected-path")
            return raw_method(boundary,path,data,digest)
        with patch.object(ProtectedSources,"check_contents",reject_fixture):
            self.assertFalse(self.scope.view()["direct"])
        document.rename(self.root/"moved-sample.md")
        document.write_text("# 다른 판을 같은 위치에 놓은 합성 자료\n")
        self.assertFalse(self.scope.view()["direct"])

    def test_empty_projects_are_not_prompted_and_verified_followup_is_visible(self):
        from colvia.planning import Planning
        from colvia.work import WorkService

        self.assertFalse(self.scope.suggest())
        (self.docs/"Plan.md").write_text("# 후속 선택 연습\n")
        self.assertEqual(["docs"],self.scope.suggestion_names())

        path=self.root/"current.md"
        path.write_text("# 이전 상태\n")
        _,store,ws=self.entry.workspace(self.root,readonly=False)
        with closing(store):
            work=WorkService(store,ws)
            plan=work.plan(operation="first-plan",work="a",title="후속 선택 검증",
                           goal="기록으로 다시 찾기",scope=["current.md"],checks=["확인"])
            work.approve(operation="first-approve",work="a",receipt=plan["receipt"],statement="승인")
            work.start(operation="first-start",work="a")
            path.write_text("# 수락 본문\n\n다음 검증으로 연결하는 근거 문장\n")
            review=work.submit(operation="first-submit",work="a",summary="검증 완료",
                               checks=[dict(name="확인",status="passed",detail="확인")])
            work.accept(operation="first-accept",work="a",receipt=review["receipt"],statement="수락")
            work.plan(operation="second-plan",work="b",title="다음 검증 Work",goal="별도 확인",
                      scope=["later.md"],checks=["확인"])
            Planning(store).choose_followup(operation="select-followup",work="a",choice="work",target="b",
                                           statement="기존 수락판을 근거로 다음 검증")
        result=next(row for row in self.hit("근거 문장") if row["id"]=="a")
        next_work,=result["next_work"]
        self.assertEqual(("b","recorded","work-followup"),(next_work["work"],next_work["status"],next_work["basis"]))
