from contextlib import closing
from http.client import HTTPConnection
import re
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode

from colvia.knowledge_chat import ChatPortal, TOOL_NAME, call
from colvia.knowledge_work import scan_map

from colvia.work import WorkService
import test_knowledge_continue as continuation
import test_knowledge_scope as sources


class LongProjectTests(TestCase):
    def setUp(self):
        self.fixture=continuation.ContinueTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def form(self, client, path, data):
        headers={**client.headers,"Content-Type":"application/x-www-form-urlencoded"}
        with closing(HTTPConnection(client.url.hostname,client.url.port,timeout=15)) as conn:
            conn.request("POST",path,urlencode(data),headers)
            response=conn.getresponse()
            return response.status,response.read().decode()

    def test_clipboard_previews_are_independent_and_only_replacement_is_consumed(self):
        client,_=self.fixture.open()
        first=self.fixture.source("JadeOrbitMarker")
        second=self.fixture.source("FrostLaneMarker")
        a=client.post("preview",{"ids":[first]})
        b=client.post("preview",{"ids":[second]})
        replaced=client.post("preview",{"ids":[first],"replaces":a["ticket"],"surroundings":True})
        client.post("confirm",{"ticket":a["ticket"]},409)
        self.assertIn("JadeOrbitMarker",str(client.post("confirm",{"ticket":replaced["ticket"]})))
        body=client.post("confirm",{"ticket":b["ticket"]})
        self.assertIn("FrostLaneMarker",str(body))
        self.assertNotIn("JadeOrbitMarker",str(body))

    def test_scope_preview_survives_another_preview_but_rechecks_applied_changes(self):
        client,_=self.fixture.open()
        def start(operation):
            status,html=self.form(client,"/scope/preview",{"operation":operation,"choice":"docs"})
            self.assertEqual(200,status)
            return re.search(r'name="ticket" value="([^"]+)"',html)[1]
        first=start("pause")
        other=start("remove")
        canceled=start("remove")
        status, html = self.form(client, "/scope/cancel", {"ticket": canceled})
        self.assertEqual(200, status)
        self.assertIn('id="scope-cancelled"', html)
        self.assertIn("검색 범위는 그대로입니다", html)
        self.assertIn("범위를 다시 확인",self.form(client,"/scope/commit",{"ticket":canceled})[1])
        self.assertIn("검색 범위를 저장했습니다",self.form(client,"/scope/commit",{"ticket":first})[1])
        self.assertIn("범위를 다시 확인",self.form(client,"/scope/commit",{"ticket":other})[1])

    def test_work_only_and_default_search_can_reach_a_later_batch(self):
        f=sources.ScopeTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        _,store,w=f.entry.workspace(f.root,readonly=False)
        with closing(store):
            svc=WorkService(store,w)
            for i in range(6):
                svc.plan(operation=f"plan-{i}",work=f"phase-{i}",title=f"Phase {i} of reconciliation",
                         goal=f"SettlementMarker{i:02d} closes duplicate payouts",
                         scope=[f"stage-{i}.md"],checks=["Review the intended change"])
            late=[name for name,_ in scan_map(store.root().heads,store.load) if name.startswith("work:")][-1]
        number=int(late.split("-")[-1])
        query=f"SettlementMarker{number:02d}"
        title=f"Phase {number} of reconciliation"
        launches=[]
        chat=ChatPortal(f.entry,f.root,f.binding,launch=launches.append)
        self.addCleanup(chat.close)
        with patch("colvia.knowledge_work.WORK_COUNT",2):
            self.assertFalse(call(chat,{"name":TOOL_NAME,"arguments":{}}).get("isError"))
            client=continuation.Client(launches[0])
            status,_,html=client.request("GET","/?"+urlencode({"q":query}))
            self.assertEqual(200,status)
            self.assertRegex(html,r'<a class="button" data-continue href="[^"]+">남은 Work 계속 검색')
            default=f.cli("search",query)
            scoped=f.cli("search",query,"--scope","work")
            self.assertEqual(scoped["results"],default["results"])
            self.assertEqual(title,default["results"][0]["title"])
            origin=f.cli("source","--query",query)
            self.assertIn(query,origin["excerpt"])
