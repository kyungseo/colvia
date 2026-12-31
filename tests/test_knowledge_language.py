"""One connected portal, two display languages, and one immutable evidence path."""

from contextlib import closing
from http.client import HTTPConnection
import json
import re
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

from colvia.knowledge_chat import ChatPortal, TOOL_NAME, call
from colvia.ui_language import language_status, set_ui_preference, ui_scope
from colvia.work import WorkService
from test_knowledge_portal_setup_catalog import SetupCatalogTests


class KnowledgeLanguageTests(TestCase):
    def setUp(self):
        self.fixture = fixture = SetupCatalogTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.urls = []
        self.chat = ChatPortal(fixture.entry, fixture.root, fixture.binding, launch=self.urls.append)
        self.addCleanup(self.chat.close)
        self.cookies = {}

    def preference(self, choice):
        with ui_scope(self.fixture.entry.home):
            return set_ui_preference(choice)

    def request(self, path, data=None, *, origin=None, valid=True, browser_language="ar"):
        headers = {"Accept-Language": browser_language}
        if valid and self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k,v in self.cookies.items())
        if data is not None:
            headers.update(Origin=origin or self.chat.portal.origin,
                           **{"Content-Type":"application/x-www-form-urlencoded"})
        with closing(HTTPConnection(self.chat.portal.host, timeout=5)) as client:
            client.request("POST" if data is not None else "GET", path,
                           body=urlencode(data, doseq=True) if data is not None else None, headers=headers)
            response=client.getresponse()
            received=dict(response.getheaders())
            if "Set-Cookie" in received:
                key, val = received["Set-Cookie"].split(";",1)[0].split("=",1)
                self.cookies[key]=val
            return response.status, received, response.read().decode("utf-8")

    def open(self):
        info = call(self.chat,{"name":TOOL_NAME,"arguments":{}})
        self.assertEqual({"status":"browser-launch-requested"},info["structuredContent"])
        self.assertEqual(303,self.request(urlsplit(self.urls[0]).path)[0])
        return info["content"][0]["text"]

    def switch(self, path, language):
        response = self.request("/view-language",{"return":path,"language":language})
        self.assertEqual((303,path),(response[0],response[1].get("Location")))
        if language == "auto":
            self.assertIn("_language=auto;",response[1]["Set-Cookie"])
        return self.request(path.split("#",1)[0])[2]

    def seed(self):
        fixture = self.fixture
        note = fixture.docs/"Plan.md"
        note.write_text("# 고객 재시도\n\n고객 재시도는 세 번으로 정했습니다.\n",encoding="utf-8")
        preview = fixture.cli("select","--folder","docs")
        fixture.cli("select","--folder","docs","--receipt",preview["receipt"])
        _,store,workspace = fixture.entry.workspace(fixture.root,readonly=False)
        with closing(store):
            service=WorkService(store,workspace)
            plan=service.plan(operation="plan",work="demo",title="고객일정",
                              goal="고객 재시도",scope=["README.md"],checks=["원문"])
            service.approve(operation="approve",work="demo",receipt=plan["receipt"],statement="합성")
            service.start(operation="start",work="demo")
            (fixture.root/"README.md").write_text("# 고객 안내\n\n고객 재시도는 세 번으로 정했습니다.",encoding="utf-8")
            report=service.submit(operation="submit",work="demo",summary="합성 제출",
                                  checks=[dict(name="원문",status="passed",detail="확인")])
            service.accept(operation="accept",work="demo",receipt=report["receipt"],statement="합성 승인")

    def test_two_languages_preserve_search_selection_and_accepted_bytes(self):
        self.seed()
        self.preference("ko")
        self.assertIn("기본 브라우저", self.open())
        query="고객 재시도"
        arguments=urlencode({"q":query})
        local=self.request("/api/search?"+arguments)[2]
        result=json.loads(local)
        accepted=next(hit for hit in result["results"] if hit["id"]=="demo")
        source=next(item["id"] for row in accepted["rows"] for item in row["sources"] if item["id"].startswith("work-body-"))
        anchor="result-0123456789abcdef01234567"
        link="/source?"+urlencode({"q":query,"id":source,"scope":"work","back":anchor})
        rendered=self.request(link)[2]
        self.assertIn('lang="ko"',rendered)
        self.assertIn('data-select="구절 선택"',rendered)
        self.assertIn('data-count-one="구절 1개 선택됨"',rendered)
        self.assertIn('data-count="구절 {count}개 선택됨"',rendered)
        self.assertIn('data-sentence="{number}번째 문장"',rendered)
        english=self.switch(link+"#passage","en")
        self.assertIn('data-select="Select passage"',english)
        self.assertIn('data-count-one="1 passage selected"',english)
        self.assertIn('data-count="{count} passages selected"',english)
        self.assertIn('data-sentence="Sentence {number}"',english)
        self.assertIn('lang="en"',english)
        self.assertIn("Accepted revision 1",english)
        self.assertIn("고객 재시도는 세 번으로 정했습니다.",english)
        self.assertIn("#"+anchor,english)
        self.assertIn("scope=work",english)
        self.assertEqual(local,self.request("/api/search?"+arguments)[2])
        self.assertEqual("ko",self.preference("ko")["language"])
        self.assertIn('lang="ko"', self.switch(link,"auto"))

    def test_switch_preserves_pending_scope_and_never_changes_permissions(self):
        self.preference("en")
        self.open()
        fixture=self.fixture
        home = self.request("/")[2]
        self.assertLess(home.index("Choose documents for this project"),home.index('id="query"'))
        self.assertNotIn("Start with Work records",home)
        self.assertIn('href="/scope?q=retry"',self.request("/?q=retry")[2])
        korean = self.switch("/","ko")
        self.assertIn("이 프로젝트에서 문서 선택",korean)
        self.assertNotIn("Work 기록부터 찾으세요",korean)
        self.switch("/","en")
        (fixture.docs/"Memo.md").write_text("# 보고서\n\n합성 증거\n",encoding="utf-8")
        query="지켜야 할 검색어"
        preview=self.request("/scope/preview",{"operation":"add","choice":"docs","q":query})
        self.assertIn("Review scope changes",preview[2])
        ticket=re.search(r'name="ticket" value="([^"]+)"',preview[2])[1]
        profile=self.fixture.cli("search","합성 증거","--agent")
        request={"return":"/scope?" + urlencode({"q":query}),"language":"ko","ticket":ticket,"q":query}
        self.assertEqual(403,self.request("/view-language",request,origin="http://127.0.0.1:1")[0])
        self.assertEqual(403,self.request("/view-language",request,valid=False)[0])
        self.assertEqual(404,self.request("/view-language?language=ko")[0])
        self.assertEqual(400,self.request("/view-language",dict(request,**{"return":"//example.test"}))[0])
        response=self.request("/view-language",request)
        self.assertIn("변경 범위 확인",response[2])
        self.assertIn(ticket,response[2])
        self.assertIn(query,response[2])
        self.assertEqual(profile,fixture.cli("search","합성 증거","--agent"))
        self.assertEqual([],fixture.cli("search","합성 증거")["results"])
        with ui_scope(fixture.entry.home):
            self.assertEqual({"preference":"en","language":"en"},language_status())
        self.assertIn("검색 범위를 저장했습니다.",self.request("/scope/commit",{"ticket":ticket,"q":query})[2])
        self.assertTrue(fixture.cli("search","합성 증거")["results"])
        self.assertEqual(profile,fixture.cli("search","합성 증거","--agent"))

    def test_browser_and_document_language_do_not_pick_the_display_language(self):
        fixture=self.fixture
        (fixture.docs/"Notes.md").write_text("기록\n",encoding="utf-8")
        preview = fixture.cli("select","--folder","docs")
        fixture.cli("select","--folder","docs","--receipt",preview["receipt"])
        for name, expected in (("ko-KR","ko"),("fr-FR","en"),(None,"en")):
            with self.subTest(name=name), patch("colvia.ui_language._system_name",return_value=name):
                self.chat.close()
                self.cookies.clear()
                self.urls.clear()
                self.preference("auto")
                self.open()
                output=self.request("/?q=unlikely",browser_language="ko-KR" if expected=="en" else "en-US")[2]
                self.assertIn(f'lang="{expected}"',output)
                self.assertIn("No results match" if expected=="en" else "일치하는 결과가 없습니다",output)
