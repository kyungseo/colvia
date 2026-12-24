from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import canonical_bytes
from colvia.knowledge import accepted_locator, confirmed_work
from colvia.knowledge_chat import ChatPortal, PORTAL_INSTRUCTIONS, TOOL_NAME, call, serve_stdio
from colvia.knowledge_continue import Confirmation
from colvia.knowledge_select import read_previous
from test_knowledge_portable import accept
import test_knowledge_portal_setup_catalog as fixtures


class Client:
    def __init__(self,url):
        self.url=urlsplit(url)
        origin=f"http://{self.url.netloc}"
        self.headers={"Origin":origin,"Content-Type":"application/json"}
        status,headers,_=self.request("GET",self.url.path)
        assert status==303
        self.headers["Cookie"]=headers["Set-Cookie"].split(";",1)[0]

    def request(self, method, path, value=None, headers=None):
        with closing(HTTPConnection(self.url.hostname,self.url.port,timeout=15)) as conn:
            conn.request(method,path,json.dumps(value) if value is not None else None,
                         self.headers if headers is None else headers)
            response=conn.getresponse()
            return response.status,dict(response.getheaders()),response.read().decode()

    def post(self, action, value, code=200):
        status,headers,result=self.request("POST","/continue/"+action,value)
        assert status==code,(status,result)
        assert headers["Cache-Control"]=="no-store"
        return json.loads(result)


class ContinueTests(TestCase):
    def setUp(self):
        self.fixture=fixtures.SetupCatalogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.doc=self.fixture.docs/"Sample.md"
        self.doc.write_text("# Synthetic scope v0.7.1\n\nJadeOrbitMarker sets the checks.\n")
        self.second=self.fixture.docs/"Other.md"
        self.second.write_text("# Different draft\n\nFrostLaneMarker in the separate notes.\n")
        self.approve("--folder","docs")

    def approve(self,*args):
        preview=self.fixture.cli("select",*args)
        return self.fixture.cli("select",*args,"--receipt",preview["receipt"])

    def source(self,phrase):
        result=self.fixture.cli("search",phrase)
        return result["results"][0]["rows"][0]["sources"][0]["id"]

    def open(self):
        launches=[]
        f=self.fixture
        portal=ChatPortal(f.entry,f.root,f.binding,launch=launches.append)
        self.addCleanup(portal.close)
        self.assertFalse(call(portal,{"name":TOOL_NAME,"arguments":{}}).get("isError"))
        return Client(launches[0]),portal

    def test_default_off_select_excerpt_and_verified_revision_once(self):
        f=self.fixture
        result=accept(f)
        (f.root/"answer.md").write_text("Work draft that is not the accepted revision.\n")
        work=accepted_locator(confirmed_work(result),"answer.md")
        before=read_previous(f.entry,f.binding[0])
        self.assertEqual("local-only",f.cli("search","JadeOrbitMarker","--agent")["status"])
        client,portal=self.open()
        self.assertFalse(portal.portal.continuation.pending.entries)
        payload=client.post("preview",{"ids":[self.source("JadeOrbitMarker"),work]})
        self.assertEqual({"ticket","items","used"},set(payload))
        items=payload["items"]
        self.assertEqual(["Sample.md","answer.md"],[item["source"] for item in items])
        self.assertEqual(["document","accepted-work"],[item["kind"] for item in items])
        self.assertEqual("v0.7.1",items[0]["version"])
        self.assertEqual(1,items[1]["revision"])
        self.assertEqual(result["submission"],items[1]["submission"])
        self.assertIn("reconciliation",items[1]["excerpt"])
        self.assertNotIn("FrostLaneMarker",str(items))
        self.assertNotIn(str(f.root),str(items))
        self.assertEqual(items,client.post("confirm",{"ticket":payload["ticket"]})["items"])
        client.post("confirm",{"ticket":payload["ticket"]},409)
        self.assertEqual(before,read_previous(f.entry,f.binding[0]))
        self.assertEqual("local-only",f.cli("search","JadeOrbitMarker","--agent")["status"])

    def test_other_chat_cannot_claim_or_receive_pending_evidence(self):
        client,portal=self.open()
        other,other_portal=self.open()
        scope=client.post("preview",{"ids":[self.source("JadeOrbitMarker")]})
        other_scope=other.post("preview",{"ids":[self.source("FrostLaneMarker")]})
        other.post("confirm",{"ticket":scope["ticket"]},409)
        status,_,_=other.request("POST","/continue/confirm",{"ticket":scope["ticket"]},client.headers)
        self.assertEqual(403,status)
        valid=other.post("confirm",{"ticket":other_scope["ticket"]})
        self.assertNotIn("JadeOrbitMarker",str(valid))
        target=StringIO()
        frames=[
            {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26"}},
            {"jsonrpc":"2.0","id":2,"method":"tools/list"},
            {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":TOOL_NAME,"arguments":{"ticket":scope["ticket"]}}},
        ]
        serve_stdio(other_portal,BytesIO(("".join(json.dumps(row)+"\n" for row in frames)).encode()),target)
        replies=[json.loads(line)["result"] for line in target.getvalue().splitlines()]
        self.assertEqual([TOOL_NAME],[tool["name"] for tool in replies[1]["tools"]])
        self.assertTrue(replies[2]["isError"])
        self.assertNotIn("JadeOrbitMarker",target.getvalue())
        self.assertIn("excerpts they pasted in this chat",PORTAL_INSTRUCTIONS)
        self.assertIn("JadeOrbitMarker",str(client.post("confirm",{"ticket":scope["ticket"]})))

    def test_cancel_origin_and_changes(self):
        f=self.fixture
        self.approve("--file",str(self.doc),"--agent")
        key=self.source("JadeOrbitMarker")
        client,_=self.open()
        t=client.post("preview",{"ids":[key]})["ticket"]
        wrong={**client.headers,"Origin":"https://example.invalid"}
        self.assertEqual(403,client.request("POST","/continue/confirm",{"ticket":t},wrong)[0])
        client.post("cancel",{"ticket":t})
        client.post("confirm",{"ticket":t},409)
        revoked=client.post("preview",{"ids":[key]})["ticket"]
        self.approve("--agent-clear")
        client.post("confirm",{"ticket":revoked},409)
        changed=client.post("preview",{"ids":[key]})["ticket"]
        self.doc.write_text("# New text\n\nJadeOrbitMarker changed the checks.\n")
        client.post("confirm",{"ticket":changed},409)
        client.post("preview",{"ids":[key]},409)
        new=self.source("JadeOrbitMarker")
        existing=client.post("preview",{"ids":[new]})
        self.approve("--file",str(self.second),"--agent")
        self.assertEqual(existing["items"],client.post("confirm",{"ticket":existing["ticket"]})["items"])
        pending=client.post("preview",{"ids":[new]})["ticket"]
        self.doc.unlink()
        client.post("confirm",{"ticket":pending},409)

    def test_exact_297_character_decision_in_document_and_accepted_work(self):
        heading = "# 결제 재시도 정책 v0.7.1"
        decision = "마지막 결정은 재시도횟수를 세 번으로 한다."
        sentence = "보고서에 들어가는 세부 조건과 공급 일정, 검토 기준 및 담당 범위, "*7+decision
        self.assertEqual((297,281),(len(sentence),sentence.index("재시도횟수")))
        self.doc.write_text(heading+"\n검토에서는 중복 청구를 확인했다.\n"+sentence+"\n")
        f=self.fixture
        record=accept(f,body="수락한 운영 기준\n\n"+sentence+"\n",title="결제 재시도 검증")
        (f.root/"answer.md").write_text("현재 파일은 다음 변경의 초안이다.\n")
        result=f.cli("search","재시도횟수")
        ids=[source["id"] for hit in result["results"] for row in hit["rows"] for source in row["sources"]]
        document=next(key for key in ids if key.startswith("passage-"))
        work=next(key for key in ids if key.startswith("work-body-"))
        client,_=self.open()
        payload=client.post("preview",{"ids":[document,work]})
        items=payload["items"]
        self.assertEqual([sentence,sentence],[item["excerpt"] for item in items])
        self.assertEqual(594,payload["used"])
        self.assertTrue(all(not item["omitted"] for item in items))
        self.assertEqual(record["submission"],items[1]["submission"])
        self.assertEqual(items,client.post("confirm",{"ticket":payload["ticket"]})["items"])

    def test_reader_uses_active_match_and_can_include_context(self):
        title="# Payment retries"
        self.doc.write_text(title+"\n\nRetry policy previously allowed five attempts.\n\n"
                            "Monitoring confirmed repeat charges.\nThe retry policy now allows three attempts.\n"
                            "Review the reconciliation report next.\n")
        key=self.source("retry policy")
        client,_=self.open()
        selector={"id":key,"line":6,"query":"retry policy"}
        result=client.post("preview",{"ids":[selector],"surroundings":True})
        item=result["items"][0]
        self.assertEqual(6,item["line"])
        self.assertEqual("Monitoring confirmed repeat charges.\nThe retry policy now allows three attempts.\n"
                         "Review the reconciliation report next.",item["excerpt"])
        self.assertEqual([item],client.post("confirm",{"ticket":result["ticket"]})["items"])
        client.post("preview",{"ids":[{**selector,"line":5,"query":"retry policy"}]},409)

    def test_large_selection_has_no_count_limit_and_preview_does_not_expire(self):
        for i in range(10):
            (self.fixture.docs/f"RetryNote{i:02}.md").write_text(
                f"# Retry policy evidence {i}\n\nRetryQueueMarker records {i} decisions.\n")
        result=self.fixture.cli("search","RetryQueueMarker")
        keys=[source["id"] for hit in result["results"] for row in hit["rows"] for source in row["sources"]
              if source["id"].startswith("passage-")]
        self.assertEqual(10,len(keys))
        client,portal=self.open()
        one=client.post("preview",{"ids":keys})
        self.assertEqual(10,len(one["items"]))
        with patch("colvia.knowledge_continue.monotonic",return_value=monotonic()+7200):
            self.assertEqual(one["items"],client.post("confirm",{"ticket":one["ticket"]})["items"])
        with patch("colvia.knowledge_continue.COPY_BATCH_BYTES",100):
            limited=client.post("preview",{"ids":keys})
            self.assertGreater(len(limited["items"]),0)
            self.assertLess(len(limited["items"]),len(keys))
            self.assertEqual(limited["items"],client.post("confirm",{"ticket":limited["ticket"]})["items"])
            self.assertTrue(client.post("preview",{"ids":keys[len(limited["items"]):]})["items"])

        portal.portal.started -= 7200
        portal.portal.last -= 3601
        self.assertEqual(204,client.request("POST","/activity")[0])
        self.assertFalse(portal.portal.done.is_set())
        self.assertEqual(403,client.request("POST","/activity",headers={**client.headers,"Origin":"https://example.invalid"})[0])

    def test_exceptionally_long_sentence_keeps_the_match_and_signals_omission(self):
        self.doc.write_text("# Payment retries\n\n"+"Operational audit context, "*1100+
                            "the RetryQueueMarker decision allows three attempts.\n")
        key=self.source("RetryQueueMarker")
        client,_=self.open()
        item=client.post("preview",{"ids":[key]})["items"][0]
        self.assertTrue(item["omitted"])
        self.assertTrue(item["excerpt"].startswith("…"))
        self.assertTrue(item["excerpt"].endswith("allows three attempts."))

    def test_local_long_markdown_can_copy_a_verified_match(self):
        padding = ("Routine operations log. "*14+"\n")*14000
        tail = "The RetryQueueMarker decision allows three attempts."
        self.doc.write_text("# Payment retries\n\n"+padding+"\n"+tail+"\n")
        self.assertGreater(self.doc.stat().st_size,4*1024*1024)
        key=self.source("RetryQueueMarker")
        client,_=self.open()
        item=client.post("preview",{"ids":[key]})["items"][0]
        self.assertEqual(tail,item["excerpt"])
        self.assertEqual("local-only",self.fixture.cli("search","RetryQueueMarker","--agent")["status"])

    def test_scope_preview_keeps_owner_review_and_revalidates_at_commit(self):
        client,_=self.open()
        form_headers={**client.headers,"Content-Type":"application/x-www-form-urlencoded"}
        def post(path, values):
            with closing(HTTPConnection(client.url.hostname,client.url.port,timeout=15)) as conn:
                conn.request("POST",path,urlencode(values),form_headers)
                response=conn.getresponse()
                return response.status,response.read().decode()
        def preview():
            status,html=post("/scope/preview",{"operation":"pause","choice":"docs"})
            self.assertEqual(200,status)
            return re.search(r'name="ticket" value="([^"]+)"',html)[1]
        ticket=preview()
        with patch("colvia.knowledge_portal.monotonic",return_value=monotonic()+181):
            status,_=post("/scope/commit",{"ticket":ticket})
        self.assertEqual(200,status)
        self.assertEqual([],self.fixture.cli("search","JadeOrbitMarker")["results"])

    def test_link_based_selection_does_not_bypass_credentials_protection_or_path_rules(self):
        f=self.fixture
        secret="PUBLIC_FIXTURE_ONLY_"+"z"*24
        protected=f.docs/"Keys.md"
        protected.write_text("# local credential fixture\n\nHazelKeyMarker should remain local.\n"
                             f'api_key = "{secret}"\n')
        self.approve("--file",str(protected))
        path_line=f.docs/"Path.md"
        path_line.write_text("# local path fixture\n\nWillowPathMarker /Users/example/private/location\n")
        client,_=self.open()
        for marker in ("HazelKeyMarker","WillowPathMarker"):
            refusal=client.post("preview",{"ids":[self.source(marker)]},409)
            self.assertNotIn(secret,str(refusal))
            self.assertNotIn(str(self.fixture.root),str(refusal))
        client.post("preview",{"ids":["/Users/example/private/location"]},409)
        key=self.source("JadeOrbitMarker")
        authority=f.entry.home.authority(f.binding[0])
        root=authority.root/"pseudonym-work"
        f.entry.home.files.create_directory(root)
        locator=canonical_bytes(str(self.doc))
        grant=canonical_bytes({"source_sha256":sha256(self.doc.read_bytes()).hexdigest(),
                               "source_locator_sha256":sha256(locator).hexdigest()})
        ready=root/sha256(grant).hexdigest()
        f.entry.home.files.create_directory(ready)
        f.entry.home.files.create(ready/"grant.json",grant)
        f.entry.home.files.create(ready/"source-locator.json",locator)
        client.post("preview",{"ids":[key]},409)

    def test_old_acceptance_and_credential_in_accepted_body_are_refused(self):
        accepted=accept(self.fixture,body='RoseProofMarker.\napi_key = "'+"PUBLIC_FIXTURE_ONLY_"+"z"*24+'"\n')
        selected=accepted_locator(confirmed_work(accepted),"answer.md")
        client,_=self.open()
        client.post("preview",{"ids":[selected]},409)
        stale={**confirmed_work(accepted),"revision":accepted["revision"]+1}
        client.post("preview",{"ids":[accepted_locator(stale,"answer.md")]},409)
