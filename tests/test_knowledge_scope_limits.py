from contextlib import closing
from http.client import HTTPConnection
import json
from time import monotonic
from unittest import TestCase
from urllib.parse import urlencode

from colvia.knowledge import publish_catalog
from colvia.knowledge_scope import ScopeManager
import test_knowledge_continue as continuation


class LongSearchAndScopeTests(TestCase):
    def setUp(self):
        self.case = continuation.ContinueTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.fixture = self.case.fixture

    def form(self, client, path, fields):
        headers = {**client.headers,"Content-Type":"application/x-www-form-urlencoded"}
        with closing(HTTPConnection(client.url.hostname,client.url.port,timeout=60)) as connection:
            connection.request("POST",path,urlencode(fields,doseq=True),headers)
            response = connection.getresponse()
            return response.status,dict(response.getheaders()),response.read().decode()

    def test_long_literal_and_question_keep_tail_and_restore_source(self):
        f=self.fixture
        phrase = "결제 기록과 운영 내역을 함께 검토한 뒤 다시 시도할 조건을 확인하는 과정에서 "*9
        exact = phrase+"승인 보류 원인은 중복 정산 기록이었다."
        self.case.doc.write_text("# 결제 점검\n\n"+exact+"\n\n"+exact+" 재검토 결과.\n")
        result=f.cli("search",exact)
        self.assertEqual("결제 점검",result["results"][0]["title"])
        self.assertEqual("exact",result["results"][0]["rows"][0]["sources"][0]["method"])
        client,_=self.case.open()
        code,headers,_=self.form(client,"/search",{"q":exact})
        self.assertEqual(303,code)
        route=headers["Location"]
        self.assertLess(len(route),100)
        self.assertNotIn(exact,route)
        self.assertIn("/?q=%40q-",route)
        code,_,html=client.request("GET",route)
        self.assertEqual(200,code)
        self.assertIn(exact,html)
        evidence=json.loads(client.request("GET",route.replace("/?","/api/search?",1))[2])
        self.assertEqual(result["results"],evidence["results"])
        source=evidence["results"][0]["rows"][0]["sources"][0]["id"]
        code,_,html=client.request("GET","/source?"+urlencode({"id":source})+"&"+route.split("?",1)[1])
        self.assertEqual(200,code)
        self.assertIn(route,html)
        self.assertIn("중복 정산 기록이었다",html)
        wire_query=route.split("%40",1)[1]
        preview=client.post("preview",{"ids":[{"id":source,"line":5,"query":"@"+wire_query}]})
        self.assertIn("중복 정산",preview["items"][0]["excerpt"])
        self.assertEqual(400,self.form(client,"/search",{"q":"x"*65537})[0])

        self.case.second.write_text("# Operations\n\nMercury invoicing reconciliation verified the process.\n")
        question= ("What did we discuss beforehand in the notes on staging retention "
                   "storage maintenance coverage ownership project scheduling and dashboard events reporting "
                   "before settling the Mercury invoicing reconciliation question?")
        result=f.cli("search",question)
        self.assertTrue(result["results"])
        self.assertEqual("Operations",result["results"][0]["title"])

    def test_folder_growth_and_exclusion_revoke_access(self):
        f=self.fixture
        groups = [f.root/f"group-{n:03}" for n in range(106)]
        for path in groups:
            path.mkdir()
        (groups[-1]/"sample.md").write_text("# Track later\n\nRegistryTailMarker is searchable here.\n")
        paths=[path.name for path in groups]
        args=["select",*(item for name in paths for item in ("--folder",name))]
        receipt=f.cli(*args)["receipt"]
        f.cli(*args,"--receipt",receipt)
        manager=ScopeManager(f.entry,f.root,f.binding)
        self.assertEqual(len(groups)+1,len(manager._profile()[1]["folders"]))
        self.assertTrue(f.cli("search","RegistryTailMarker")["results"])
        branches=[f.docs/f"branch-{n:03}" for n in range(100)]
        for path in branches:
            path.mkdir()
        very_last=branches[-1]/"user-plan.md"
        very_last.write_text("# Approved notes\n\nExplicitScopeMarker is here.\n")
        sibling=f.docs/(branches[-1].name+"-open")
        sibling.mkdir()
        (sibling/"public.md").write_text("# Public nearby\n\nSiblingScopeMarker is here.\n")
        self.case.approve("--file",str(very_last),"--agent")
        loc=self.case.source("ExplicitScopeMarker")
        previous,profile=manager._profile()
        publish_catalog(f.entry.home.root,*f.binding[:2],f.entry.home.files,
            profile["catalog"],profile["pins"],folders=profile["folders"],
            scope={"excluded":[path.relative_to(f.root).as_posix() for path in branches[:-1]]},
            agent_docs=profile["agent_docs"],expected_previous=previous)
        self.assertEqual("matches",f.cli("search","ExplicitScopeMarker","--agent")["status"])
        preview=manager.preview("exclude",[branches[-1].relative_to(f.root).as_posix()])
        manager.apply(preview)
        self.assertEqual(100,len(manager._profile()[1]["scope"]["excluded"]))
        self.assertEqual([],f.cli("search","ExplicitScopeMarker")["results"])
        self.assertEqual("local-only",f.cli("search","ExplicitScopeMarker","--agent")["status"])
        self.assertTrue(f.cli("search","SiblingScopeMarker")["results"])
        client,_=self.case.open()
        status,_,body=client.request("GET","/api/source?"+urlencode({"id":loc}))
        self.assertNotIn("ExplicitScopeMarker",body)
        client.post("preview",{"ids":[loc]},409)

    def test_folder_preview_and_search_can_reach_late_document(self):
        f=self.fixture
        folder=f.root/"reports"
        folder.mkdir()
        for i in range(8192):
            (folder/f"{i:05}.md").touch()
        late=folder/"z-late.md"
        late.write_text("# Late source\n\nLatePreviewBoundaryMarker is discoverable.\n")
        start=monotonic()
        first=f.cli("select","--folder","reports")
        self.assertEqual(24,first["folder_preview_next"])
        self.assertTrue(first["folder_preview_partial"])
        tail=f.cli("select","--folder","reports","--preview-from","8184")
        preview_time=monotonic()-start
        self.assertIn(str(late),tail["include"])
        self.assertIsNone(tail["folder_preview_next"])
        f.cli("select","--folder","reports","--preview-from","8184","--receipt",tail["receipt"])
        start=monotonic()
        value=f.cli("search","LatePreviewBoundaryMarker")
        print(f"8193 entries: first and late previews {preview_time:.3f}s, CLI search {monotonic()-start:.3f}s")
        self.assertEqual("Late source",value["results"][0]["title"])
