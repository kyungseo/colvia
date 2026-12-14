import unittest

from colvia.knowledge_relations import metadata
from colvia.knowledge_scope import ScopeManager
import test_knowledge_portal_setup_catalog as fixtures


class DocumentScopeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.SetupCatalogTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def scope(self,path="docs/Handoff.md"):
        return self.f.cli("scope","--file",path)

    def test_local_scope_is_read_only_and_new_approved_folder_documents_are_automatic(self):
        f=self.f
        existing=f.docs/"Plan.md"
        existing.write_text("# Calendar plan\n\nDocument type: Plan\n\nPhase two still needs review.")
        note=f.docs/"Handoff.md"
        note.write_text("# Sendoff\n\nDocument type: Handoff\n\nResume the winter audit.")
        manager=ScopeManager(f.entry,f.root,f.binding)
        self.assertEqual("not-selected",self.scope()["status"])
        self.assertIsNone(manager._profile()[0])
        self.assertFalse(f.cli("search","winter audit")["results"])
        ticket=f.cli("select","--folder","docs")
        f.cli("select","--folder","docs","--receipt",ticket["receipt"])
        old=manager._profile()[0]
        self.assertEqual({"kind":"knowledge-file-scope","status":"included","source":"folder"},self.scope())
        new=f.docs/"Brief.md"
        new.write_text("# Spring tests\n\n문서 종류: 작업 개요\n\nCheck the next deadline.")
        self.assertEqual("included",self.scope("docs/Brief.md")["status"])
        self.assertEqual("brief",f.cli("search","next deadline")["results"][0]["metadata"]["document_type"])
        self.assertEqual(old,manager._profile()[0])
        self.assertEqual("local-only",f.cli("search","--agent","winter audit")["status"])
        private=f.docs/"secrets"; private.mkdir()
        (private/"Note.md").write_text("# Secret content")
        self.assertEqual("unavailable",self.scope("docs/secrets/Note.md")["status"])
        (f.docs/"Alias.md").symlink_to(note)
        self.assertEqual("unavailable",self.scope("docs/Alias.md")["status"])
        plan=manager.preview("pause",["docs"])
        manager.apply(plan)
        self.assertEqual("excluded",self.scope()["status"])
        self.assertFalse(f.cli("search","winter audit")["results"])

    def test_direct_replacement_calls_for_review_without_switching_scope(self):
        f=self.f
        note=f.docs/"Handoff.md"
        note.write_text("# Original\n\nProcedure")
        preview=f.cli("select","--file",str(note))
        f.cli("select","--file",str(note),"--receipt",preview["receipt"])
        self.assertEqual("file",self.scope()["source"])
        replacement=f.docs/"Replacement.md"
        replacement.write_text("# New file\n\nOther content")
        replacement.replace(note)
        self.assertEqual("review",self.scope()["status"])

    def test_only_declared_document_kind_and_status_are_labels(self):
        self.assertEqual({"document_type":"plan","written_state":"current"},
            metadata("# Quarter three\n\nDocument type: Plan\nStatus: Current\n"))
        self.assertEqual({"document_type":"decision"},
            metadata("# 결정 기록 · 응답 범위\n\n기존 결정을 확정할지 검토합니다."))
        self.assertNotIn("document_type",metadata("# Understanding how a plan is reviewed\n"))
        self.assertNotIn("document_type",metadata("# Unlabelled\n\n~~~markdown\nDocument type: Plan\n~~~"))
        self.assertNotIn("written_state",metadata("# Note\nStatus: Current\nStatus: Draft"))
