from contextlib import closing, redirect_stdout
from io import StringIO
import json
import unittest

from colvia.cli import main
from colvia.knowledge import profile_path
from colvia.knowledge_scope import ScopeManager
import test_knowledge_portal_setup_catalog as fixture


class FolderDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SetupCatalogTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.root=self.f.root
        self.scope=ScopeManager(self.f.entry,self.root,self.f.binding)

    def approve(self,*args):
        result=self.f.cli("select",*args)
        self.f.cli("select",*args,"--receipt",result["receipt"])
        return result

    def failed_source(self,key):
        with redirect_stdout(StringIO()) as out:
            result=main(["--root",str(self.root),"--json","knowledge","source",key],entry=self.f.entry)
        body=json.loads(out.getvalue())
        self.assertTrue(result or body.get("status")!="verified",body)
        self.assertNotIn("excerpt",body)

    def external(self,name):
        p=self.root.parent/name
        p.mkdir()
        return p

    def test_followed_source_open_checks_current_scope_without_listing_the_folder(self):
        from unittest.mock import patch

        folder = self.external("External research")
        document = folder / "Note.md"
        document.write_text("# Note\n\nCedarGladeMarker\n")
        self.approve("--external-folder",str(folder))
        source = self.f.cli("search","CedarGladeMarker")["results"][0]["rows"][0]["sources"][0]["id"]
        with patch("colvia.knowledge_folders.folder_files",side_effect=AssertionError("listed")):
            self.assertEqual("CedarGladeMarker",self.f.cli("source",source)["excerpt"])
        document.write_text("# Note\n\nA different version\n")
        with patch("colvia.knowledge_folders.folder_files",side_effect=AssertionError("listed")):
            opened = self.f.cli("source",source)
            self.assertEqual("knowledge-passage-changed",opened["status"])
            self.assertNotIn("excerpt",opened)
        external = next(item["id"] for item in self.scope.view()["sources"] if item.get("external"))
        self.scope.apply(self.scope.preview("remove-external",[external]))
        self.failed_source(source)

    def test_docs_suggested_without_automatic_artifacts_and_new_default_is_markdown(self):
        ignore=self.root/".gitignore"
        policy=b"artifacts/scratch/\n"
        ignore.write_bytes(policy)
        report=self.root/"artifacts"/"reports"
        report.mkdir(parents=True)
        (report/"Summary.md").write_text("# Released format review\n\nRiver archive included")
        self.assertEqual(["docs"],self.scope.suggestion_names())
        (self.f.docs/"Article.md").write_text("# A review\n\nProject receipt accepted")
        (self.f.docs/"Unselected.txt").write_text("Pale yellow bridge")
        self.approve("--folder","docs")
        self.assertFalse(self.f.cli("search","Pale yellow bridge")["results"])
        self.assertFalse(self.f.cli("search","River archive included")["results"])
        new=self.f.docs/"Late.md"
        new.write_text("# Notes\n\nA newly filed acceptance")
        self.assertTrue(self.f.cli("search","newly filed acceptance")["results"])
        self.assertTrue(self.f.cli("search","Project receipt accepted")["results"])
        self.approve("--folder","artifacts/reports")
        self.assertTrue(self.f.cli("search","River archive included")["results"])
        self.approve("--folder","docs","--folder-format","text")
        self.assertTrue(self.f.cli("search","Pale yellow bridge")["results"])
        self.assertEqual(policy,ignore.read_bytes())

    def test_old_untyped_folder_policy_survives_preview_and_reselection(self):
        self.approve("--folder","docs","--folder-format","text","--folder-format","json")
        path=profile_path(self.f.home,self.f.binding[0])
        state=json.loads(path.read_text())
        for pin in state["folders"]:
            pin.pop("formats")
        path.write_text(json.dumps(state))
        (self.f.docs/"Settings.json").write_text('{"label":"Project matrix key"}')
        (self.f.docs/"Notes.txt").write_text("Warm record marker")
        self.assertTrue(self.f.cli("search","Project matrix key")["results"])
        self.approve("--folder","docs")
        self.assertTrue(self.f.cli("search","Warm record marker")["results"])
        self.assertTrue(self.f.cli("search","Project matrix key")["results"])

    def test_multiple_external_folders_and_revoke_links_after_replacement(self):
        a=self.external("Shared proposals")
        b=self.external("Review reports")
        (a/"Minutes.md").write_text("# Local reference\n\nViolet lantern report in minutes")
        (a/"Prose.txt").write_text("Text format lawn")
        (b/"Details.json").write_text('{"label":"Numeric format meadow"}')
        (b/"Story.md").write_text("# Field notes\n\nYellow roof plan")
        self.assertFalse(self.f.cli("search","Violet lantern report")["results"])
        prev=self.scope.preview("add-external",[str(a)])
        self.assertEqual(("Minutes.md",),prev["include"])
        self.assertFalse(self.f.cli("search","Violet lantern report")["results"])
        self.scope.apply(prev)
        self.approve("--external-folder",str(b),"--folder-format","json")
        view=self.scope.view()
        descriptions={row["label"]:row for row in view["sources"] if row.get("external")}
        self.assertEqual({a.name,b.name},set(descriptions))
        self.assertFalse(self.f.cli("search","Text format lawn")["results"])
        self.assertTrue(self.f.cli("search","Numeric format meadow")["results"])
        item,=self.f.cli("search","Violet lantern report","--scope",descriptions[a.name]["id"])["results"]
        key=item["rows"][0]["sources"][0]["id"]
        self.assertIn("Violet lantern",self.f.cli("source",key)["excerpt"])
        self.assertEqual("local-only",self.f.cli("search","--agent","Violet lantern report")["status"])
        with closing(self.f.entry.workspace(self.root,readonly=True)[1]) as store:
            before=store.root().ref
        self.scope.apply(self.scope.preview("remove-external",[descriptions[a.name]["id"]]))
        self.failed_source(key)
        self.assertTrue((a/"Minutes.md").is_file())
        self.assertTrue(self.f.cli("search","Numeric format meadow")["results"])
        self.approve("--external-folder",str(a))
        old=a.with_name("Old shared proposals")
        a.rename(old)
        a.mkdir()
        (a/"Minutes.md").write_text("# Replacement\n\nViolet lantern report leaking")
        self.assertFalse(self.f.cli("search","Violet lantern report")["results"])
        self.failed_source(key)
        with closing(self.f.entry.workspace(self.root,readonly=True)[1]) as store:
            self.assertEqual(before,store.root().ref)

    def test_later_external_window_and_disconnected_portal_are_revalidated(self):
        from unittest.mock import patch
        from urllib.parse import urlencode

        ext=self.external("Reconnect references")
        (ext/"A-first.md").write_text("# First opening\nNew recording")
        (ext/"Z-last.md").write_text("# Final opening\nThe last unusual timber")
        self.approve("--external-folder",str(ext))
        scope=next(row["id"] for row in self.scope.view()["sources"] if row.get("external"))
        with patch("colvia.knowledge.DOCUMENT_COUNT",1):
            match,=self.f.cli("search","last unusual timber","--scope",scope)["results"]
            key=match["rows"][0]["sources"][0]["id"]
            self.assertIn("last unusual timber",self.f.cli("source",key)["excerpt"])
        session=self.f.sample
        origin,cookie=session.enter_portal()
        path="/api/source?"+urlencode({"id":key})
        status,_,body=session.http(origin,path,headers={"Cookie":cookie})
        self.assertEqual(200,status)
        self.assertIn(b"last unusual timber",body)
        locator=self.root/".colvia-link.json"
        moved=locator.with_suffix(".moved")
        locator.rename(moved)
        try:
            status,_,body=session.http(origin,path,headers={"Cookie":cookie})
            self.assertEqual(409,status)
            self.assertNotIn(b"last unusual timber",body)
            session.chat.worker.join(2)
            session.assert_closed(origin)
        finally:
            moved.rename(locator)

    def test_external_folder_blocks_secrets_aliases_and_bulk_chat_sharing(self):
        ext=self.external("Stable references")
        (ext/"README.md").write_text("# Human notes\n\nNormal green circle")
        # The simulated value exercises the existing credential and restore gates.
        (ext/"Settings.md").write_text("api_key = sk-"+"J"*32+"\nHidden orange circle")
        (ext/"Link.md").symlink_to(ext/"README.md")
        (ext/"secrets").mkdir()
        (ext/"secrets"/"Names.md").write_text("Hidden blue circle")
        receipt=self.approve("--external-folder",str(ext))
        self.assertTrue(any(item["reason"]=="knowledge-protected-path" for item in receipt["exclude"]))
        self.assertTrue(self.f.cli("search","Normal green circle")["results"])
        for text in ("Hidden orange circle","Hidden blue circle"):
            self.assertFalse(self.f.cli("search",text)["results"])
        self.assertEqual("local-only",self.f.cli("search","--agent","Normal green circle")["status"])
        for words in (["--external-folder",str(ext),"--agent"],["--external-folder",str(ext.parent)],
                      ["--external-folder",str(self.f.home)],["--external-folder","../Stable references"]):
            with redirect_stdout(StringIO()) as out:
                code=main(["--root",str(self.root),"--json","knowledge","select",*words],entry=self.f.entry)
            self.assertEqual(2,code,out.getvalue())

    def test_context_questions_point_to_typed_candidates_without_inventing_answers(self):
        for name,kind,body in (
            ("Plan","Plan","목표는 정산 일치입니다. 마일스톤 2에 도달했습니다."),
            ("Decision","Decision","## 변경 이유\n마감 시간대 실패 때문에 바뀌었습니다."),
            ("Failure","Resolution","일괄 재계산은 실패했다."),
            ("Handoff","Handoff","다음 작업은 원곶 확인입니다."),
            ("Unlabelled","", "이 프로젝트는 어디가 무관한지 알려줍니다."),
        ):
            (self.f.docs/(name+".md")).write_text(f"# {name}\n\n"+(f"Document type: {kind}\n\n" if kind else "")+body)
        self.approve("--folder","docs")
        examples = [
            ("이 프로젝트 어디까지 했지?","Where did we leave off on this project?","Plan"),
            ("왜 이 방향으로 바꿨지?","Why did we change direction?","Decision"),
            ("전에 실패했던 방법은?","What didn’t work before?","Failure"),
            ("다른 사람한테 넘기려면 뭘 보면 되지?","What should I read for the handoff?","Handoff"),
        ]
        for ko,en,title in examples:
            for query in (ko,en):
                row,=self.f.cli("search",query)["results"]
                self.assertEqual((title,"document-context"),(row["title"],row["match"]))
                self.assertIn(title,self.f.cli("source",row["rows"][0]["sources"][0]["id"])["excerpt"])
        row=self.f.cli("search","마감 시간대 실패")["results"][0]
        self.assertEqual(("Decision","keyword"),(row["title"],row["match"]))
        self.assertFalse(self.f.cli("search","오로라 배관 계약 변경 이유가 뭐야?")["results"])
