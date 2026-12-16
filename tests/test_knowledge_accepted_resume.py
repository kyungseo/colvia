"""Pin accepted Work excerpts to their reviewed body in a fresh local session."""
from contextlib import closing
from hashlib import sha256
from urllib.parse import urlencode
from unittest import TestCase
from unittest.mock import patch

from colvia.knowledge_chat import ChatPortal, TOOL_NAME, call
from colvia.knowledge import accepted_locator, confirmed_work, managed_lookup
from colvia.knowledge_continue import work_excerpt
from colvia.project_status import accepted_result
from colvia.codec import RecordError
from colvia.work import WorkService
from test_knowledge_continue import Client
import test_knowledge_portal_setup_catalog as fixtures
from test_knowledge_portable import accept
from test_knowledge_work_restart import seed, WORK, ACCEPT, CHECK, DASHBOARD

TAIL = "OspreyCloseoutMarker"
FIRST = "OpeningBudgetMarker"

class AcceptedResumeTests(TestCase):
    def setUp(self):
        fixture = self.fixture = fixtures.SetupCatalogTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)

    def fresh_chat(self):
        f = self.fixture
        urls = []
        portal = ChatPortal(f.entry, f.root, f.binding, launch=urls.append)
        self.addCleanup(portal.close)
        self.assertFalse(call(portal, {"name": TOOL_NAME, "arguments": {}}).get("isError"))
        return Client(urls[0])

    def test_resume_without_registered_documents(self):
        f = self.fixture
        seed(f)
        f.docs.rmdir()
        client = self.fresh_chat()
        query = "재시도 상한이 너무 큼"
        found = f.cli("search", query)
        self.assertEqual(0, found["registered"])
        hit = next(row for row in found["results"] if row["id"] == WORK)
        self.assertEqual(3, hit["work"]["revision"])
        facts = {row["role"]:row for row in hit["journey"]["facts"]}
        self.assertEqual([CHECK], facts["plan"]["facts"]["check"])
        self.assertEqual([ACCEPT], facts["accept"]["facts"]["text"])
        self.assertEqual(DASHBOARD, hit["next_work"][0]["title"])
        status, _, html = client.request("GET", "/?" + urlencode({"q":query}))
        self.assertEqual(200, status)
        for sentence in (CHECK, ACCEPT, DASHBOARD):
            self.assertIn(sentence, html)
        before = f.cli("search", query, "--agent")
        self.assertEqual("local-only",before["status"])
        preview = f.cli("select","--agent-work")
        f.cli("select","--agent-work","--receipt",preview["receipt"])
        restored = f.cli("search", query, "--agent")
        self.assertTrue(any(row.get("acceptance",{}).get("revision")==3 for row in restored["results"]))
        _, store, workspace = f.entry.workspace(f.root,readonly=False)
        with closing(store):
            service = WorkService(store,workspace)
            target = "payment-dashboard"
            head, _ = service._head(target)
            service.approve(operation="dashboard-approve",work=target,statement="Check the approved result",
                            receipt=service._receipt("approve",target,head))
            started = service.start(operation="dashboard-start",work=target)
            self.assertEqual("active",started["state"])


    def test_long_accepted_match_opens_full_body_and_copies_exact_tail(self):
        f = self.fixture
        body = (f"# {FIRST}\n\n" + "Closed invoice and documented check.\n"*4100 +
                f"\n{TAIL} requires a second review.\n")
        self.assertGreater(len(body.encode()),65536)
        chosen = accept(f,body=body,revised=True)
        (f.root/"answer.md").write_text("WorkingDraftMarker: verify this later.\n")
        f.docs.rmdir()
        client = self.fresh_chat()
        found = f.cli("search", TAIL)
        hit, = found["results"]
        pin = next(src["id"] for row in hit["rows"] for src in row["sources"] if src["id"].startswith("work-body-"))
        source = f.cli("source",pin)
        self.assertEqual((chosen["revision"],chosen["submission"],sha256(body.encode()).hexdigest()),
                         (source["work"]["revision"],source["work"]["submission"],source["sha256"]))
        status, _, html = client.request("GET", "/source?" + urlencode({"id":pin,"q":TAIL}))
        self.assertEqual(200,status)
        self.assertIn('id="passage"',html)
        self.assertIn('class="document-body"',html)
        self.assertIn(FIRST,html)
        self.assertNotIn("WorkingDraftMarker",html)
        excerpt = client.post("preview",{"ids":[pin]})
        self.assertEqual([f"{TAIL} requires a second review."],[item["excerpt"] for item in excerpt["items"]])
        self.assertEqual(chosen["submission"],excerpt["items"][0]["submission"])
        self.assertEqual(excerpt["items"],client.post("confirm",{"ticket":excerpt["ticket"]})["items"])

    def test_project_chat_grant_does_not_open_local_only_work(self):
        from colvia import knowledge_journey
        f = self.fixture
        chosen = accept(f,body=f"{TAIL} remains local.\n")
        approval=f.cli("select","--agent-work")
        f.cli("select","--agent-work","--receipt",approval["receipt"])
        original=knowledge_journey.selection
        def local_only(store,name):
            return dict(original(store,name),private=True)
        with patch.object(knowledge_journey,"selection",side_effect=local_only), \
                patch("colvia.knowledge_work.accepted_knowledge",
                      side_effect=AssertionError("chat attempted to read a pseudonymous acceptance")):
            view=f.cli("search",TAIL,"--agent")
        self.assertTrue(view["authorized_work"])
        self.assertEqual([],view["results"])
        lookup,_,_=managed_lookup(f.entry,f.root,expected=f.binding)
        pinned=accepted_locator(confirmed_work(chosen),"answer.md")
        def acceptance(*args, **kwargs):
            self.assertNotIn("path",kwargs)
            return dict(accepted_result(*args,**kwargs),pseudonym=True)
        with patch("colvia.project_status.accepted_result",side_effect=acceptance), \
                self.assertRaisesRegex(RecordError,"knowledge-pseudonym-local-only"):
            work_excerpt(lookup,pinned,None,"",False)


class ProtectedAcceptedResumeTests(TestCase):
    def test_large_protected_revision_keeps_crlf_hash_and_reads_as_plain_text(self):
        from colvia.knowledge_portal import source_page
        from test_knowledge_work_acceptance import PortalWorkAcceptanceTests
        from test_scoped_git_text_auto import CHECKER_LF, ORIGINAL_CRLF, REVIEWED_CRLF

        case = PortalWorkAcceptanceTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        sample=case.sample
        case.project_plan.unlink()
        case.external_review.unlink()
        case.catalog.write_text('{"version":1,"documents":[]}')
        sample.checker.write_bytes(CHECKER_LF)
        sample.target.write_bytes(ORIGINAL_CRLF)
        first=sample.submitted()
        sample.cli("revise","--receipt",first["revise_receipt"],"--statement","Reconcile the checked values")
        opening=b'const accepted = `sealed markers stay verbatim`;\r\n'
        body=opening + b"// verified payment transition\r\n"*38000 + f"// {TAIL}\r\n".encode()
        self.assertGreater(len(body),1024**2)
        def edit(directory,plan):
            path=directory/"editing"/plan["target"]
            self.assertEqual(REVIEWED_CRLF,path.read_bytes())
            path.write_bytes(body)
            return {"protected":True,"closed":True,"child":"closed","probe_sha256":"b"*64}
        def verify(sealed,_scratch,_plan,inputs):
            self.assertEqual(body,inputs["value.ts"])
            self.assertEqual(body,(sealed/"value.ts").read_bytes())
            return {"exit":0,"stdout":"Content verified","stderr":""}
        with patch.object(sample.runner,"start",side_effect=edit),patch.object(sample.runner,"check",side_effect=verify):
            sample.cli("start")
            second=sample.cli("submit")
        sample.accept(second)
        found=case.run_cli("search",TAIL)
        self.assertEqual(0,found["registered"])
        hit,=found["results"]
        pin=next(src["id"] for row in hit["rows"] for src in row["sources"] if src["id"].startswith("text-segment-"))
        with closing(sample.authority.store(readonly=True)) as store:
            lookup=case.lookup(store)
            source=lookup.snapshot().open(pin,document=True)
            front=lookup.snapshot().open(hit["work"]["source"]["id"],document=True)
        self.assertEqual((second["submission"],2,sha256(body).hexdigest()),
                         (source["work"]["submission"],source["work"]["revision"],source["sha256"]))
        self.assertEqual(1,front["segment"])
        self.assertIn(opening.decode().strip(),source_page(front,TAIL))
        html=source_page(source,TAIL)
        self.assertIn('id="passage"',html)
        self.assertIn(TAIL,html)
