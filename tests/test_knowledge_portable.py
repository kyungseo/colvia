from contextlib import closing
from pathlib import Path
import unittest

from colvia.cli import human_knowledge, knowledge_sources
from colvia.knowledge_portal import page
from colvia.knowledge_relations import work_declarations
from colvia.project_status import accepted_result
from colvia.work import WorkService
import test_knowledge_continuity as fixture

OLD_BODY = "Confirm limits in the reconciliation table.\n"
UNRELATED = "Corn is the lunch special on Wednesday.\n"
QUERY = "portable checkpoint"


def accept(f, body=OLD_BODY, title="Acceptance report", *, revised=False, extra=False):
    names = ["answer.md","guide.md"] if extra else ["answer.md"]
    for name in names:
        (f.root/name).write_text("Draft\n")
    _,store,workspace=f.entry.workspace(f.root,readonly=False)
    with closing(store):
        work=WorkService(store,workspace)
        plan=work.plan(operation="p-1",work="beta",title=title,goal="Inspect the report",scope=names,checks=["Review"])
        work.approve(operation="a-1",work="beta",receipt=plan["receipt"],statement="Proceed")
        work.start(operation="s-1",work="beta")
        checks=[{"name":"Review","status":"passed","detail":"Confirmed"}]
        if revised:
            (f.root/"answer.md").write_text("An earlier submission.\n")
            draft=work.submit(operation="sub-0",work="beta",summary="First version",checks=checks)
            work.revise(operation="revise-0",work="beta",receipt=draft["receipt"],statement="Replace the example")
        (f.root/"answer.md").write_text(body)
        if extra:
            (f.root/"guide.md").write_text("This is the exact operations guide.\n")
        sub=work.submit(operation="sub-1",work="beta",summary="Review complete",checks=checks)
        work.accept(operation="acc-1",work="beta",receipt=sub["receipt"],statement="Accept the reviewed result")
        return accepted_result(work,work="beta")


def marker(accepted, path=None, revision=None):
    rev = accepted["revision"] if revision is None else revision
    suffix = " | "+path if path else ""
    return f'Colvia Work: beta · 수락 {rev}판 <!-- colvia-acceptance: {accepted["decision"]}{suffix} -->'


class PortableAcceptanceTests(unittest.TestCase):
    def project(self):
        f=fixture.ContinuityTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        return f

    def put(self,f,document):
        p=f.docs/"Decision.md"
        p.write_text("# Decision\n\nThe portable checkpoint is documented here.\n\n"+document+"\n")
        return p

    def find(self,f):
        result=f.cli("search",QUERY)
        hit=next(item for item in result["results"] if item["title"]=="Decision")
        return result,hit,hit.get("work_links",[{}])[0]

    def test_native_proof_opens_the_named_accepted_file_and_not_the_new_working_copy(self):
        f=self.project()
        accepted=accept(f,extra=True)
        decl=marker(accepted,"guide.md")
        self.put(f,decl)
        f.approve("--folder","docs")
        initial,hit,link=self.find(f)
        self.assertEqual("verified",link["state"])
        indices=knowledge_sources(hit)
        opened=f.cli("source","--query",QUERY,"--item",str(len(indices)))
        self.assertEqual(("guide.md","This is the exact operations guide.\n"),(opened["path"],opened["excerpt"]))
        self.assertEqual((accepted["submission"],accepted["decision"]),(opened["work"]["submission"],opened["work"]["decision"]))
        (f.root/"guide.md").write_text("Different current draft\n")
        selected=f.cli("source",link["source"])
        self.assertEqual(("different",opened["excerpt"]),(selected["current_file"],selected["excerpt"]))
        self.put(f,marker(accepted))
        self.assertEqual("unconfirmed",self.find(f)[2]["state"])
        self.put(f,marker(accepted,"guide.md",revision=2))
        result,_,mismatch=self.find(f)
        self.assertEqual(("conflict",2,1),(mismatch["state"],mismatch["revision"],mismatch["local_revision"]))
        self.assertNotIn("source",mismatch)
        self.assertNotIn("This is the exact operations guide",human_knowledge(result))

    def test_documents_alone_remain_readable_when_same_id_title_and_revision_collide(self):
        first=self.project()
        accepted=accept(first)
        doc=self.put(first,marker(accepted,"answer.md"))
        first.approve("--folder","docs")
        self.assertEqual("verified",self.find(first)[2]["state"])
        second=self.project()
        copied=self.put(second,"")
        copied.write_bytes(doc.read_bytes())
        second.approve("--folder","docs")
        data,hit,unconfirmed=self.find(second)
        self.assertEqual("unconfirmed",unconfirmed["state"])
        original=second.cli("source",hit["rows"][0]["sources"][0]["id"])
        self.assertIn(QUERY,original["excerpt"])
        other=accept(second,UNRELATED)
        self.assertEqual((other["work"],other["title"],other["revision"]),
                         (accepted["work"],accepted["title"],accepted["revision"]))
        self.assertNotEqual(other["decision"],accepted["decision"])
        data,hit,conflict=self.find(second)
        self.assertEqual(("conflict",1,1),(conflict["state"],conflict["revision"],conflict["local_revision"]))
        self.assertNotIn("accepted",conflict)
        self.assertNotIn("source",conflict)
        self.assertNotIn(other["decision"],str(data))
        self.assertNotIn(UNRELATED.strip(),page(data,"Synthetic"))
        self.put(second,"Colvia Work: beta · 수락 1판")
        self.assertEqual("unconfirmed",self.find(second)[2]["state"])
        self.put(second,"No work assertion was made.")
        self.assertEqual({},self.find(second)[2])

    def test_identical_bytes_and_titles_in_another_project_are_not_the_original_acceptance(self):
        first=self.project()
        second=self.project()
        original=accept(first)
        local=accept(second)
        self.assertNotEqual(original["decision"],local["decision"])
        self.put(second,marker(original,"answer.md"))
        second.approve("--folder","docs")
        _,_,conflict=self.find(second)
        self.assertEqual("conflict",conflict["state"])
        self.assertNotIn("source",conflict)

    def test_previous_revision_never_points_to_the_current_local_body(self):
        home=self.project()
        original=accept(home)
        second=self.project()
        accepted=accept(second,revised=True)
        self.put(second,marker(original,"answer.md"))
        second.approve("--folder","docs")
        _,_,row=self.find(second)
        self.assertEqual(("conflict",1,2),(row["state"],row["revision"],row["local_revision"]))
        self.assertNotIn("source",row)
        self.put(second,marker(accepted,"answer.md"))
        self.assertEqual("verified",self.find(second)[2]["state"])

    def test_another_documents_stale_reference_does_not_hide_a_verified_link(self):
        from colvia.knowledge import managed_lookup

        first=self.project()
        second=self.project()
        local=accept(first)
        stale=accept(second,UNRELATED)
        self.put(first,marker(local,"answer.md"))
        doc=first.docs/"Imported.md"
        doc.write_text("# Imported\n\nReturn to the portable checkpoint.\n\n"+marker(stale,"answer.md"))
        first.approve("--folder","docs")
        lookup,_,_=managed_lookup(first.entry,first.root)
        model=lookup.snapshot(search_window=True).lookup(QUERY,decision_view=True)
        links=model["decision_view"]["work"]
        self.assertEqual({"verified","conflict"},{link["state"] for link in links})
        self.assertEqual(1,sum("source" in link for link in links))

    def test_canceled_transactions_are_a_topic_and_revoked_decisions_stay_unconfirmed(self):
        from colvia.knowledge_decisions import document_claims
        from colvia.knowledge_match import Search

        for heading, action, withdrawn, clue in (
            ("현재 결정","취소 건 재시도를 최대 3회로 확정했다.","상태: 결정 취소","재시도"),
            ("Current decision","Allow 3 retries for canceled payments.","The decision was canceled.","retries"),
        ):
            text = f"# Policy\n## {heading}\n{action}\n"
            self.assertIn("current",{row["role"] for row in document_claims(text,Search(clue))})
            self.assertNotIn("current",{row["role"] for row in document_claims(text+withdrawn,Search(clue))})

    def test_notes_in_examples_are_inert_and_invalid_path_has_no_proof(self):
        core = "Colvia Work: beta · 수락 1판 <!-- colvia-acceptance: "+"a"*64+" | answer.md -->"
        simple=dict(id="beta",line=1,revision=1)
        self.assertEqual([dict(simple,proof=dict(decision="a"*64,path="answer.md"))],work_declarations(core))
        english=core.replace("수락 1판","accepted revision 1")
        self.assertEqual(work_declarations(core),work_declarations(english))
        self.assertFalse(work_declarations("~~~markdown\n"+core+"\n~~~\n\n> "+core))
        self.assertEqual([simple],work_declarations(core.replace("answer.md","../somewhere.md")))
        self.assertEqual([simple],work_declarations(core.replace("<!-- colvia","<!-- example <!-- colvia")))
