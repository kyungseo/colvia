"""Regression coverage for the approval boundary across search windows."""
from unittest.mock import patch
import unittest

from colvia.codec import RecordError
from colvia.knowledge import managed_lookup
from colvia.knowledge_folders import FolderIndex
from colvia.knowledge_scope import source_key
import test_knowledge_scope as cases


class SearchWindows(unittest.TestCase):
    def setUp(self):
        self.fixture = cases.ScopeTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.index = FolderIndex()

    def snapshot(self, scope="", offset=0):
        f = self.fixture
        lookup = managed_lookup(f.entry,f.root,expected=f.binding)[0]
        return lookup.snapshot(scope=scope,search_window=True,scan_from=offset,folder_index=self.index)

    def test_selected_folder_first_and_stale_source_refused(self):
        f = self.fixture
        archive = f.root / "archive"
        archive.mkdir()
        for i in range(8):
            (archive / f"{i}.md").write_text("# Archive\n\nUnrelated notes.\n")
        last = f.docs / "Late.md"
        last.write_text("# Decision\n\nExact local answer.\n")
        f.change("add","archive","docs")
        scope = source_key("folder","docs")
        with patch("colvia.knowledge.DOCUMENT_COUNT",3):
            first = self.snapshot().lookup("Exact local answer")
            self.assertEqual(([],3),(first["results"],first["scan_next"]))
            scoped = self.snapshot(scope).lookup("Exact local answer")
            source = scoped["results"][0]["rows"][0]["sources"][0]["id"]
            snap = self.snapshot(offset=6)
            self.assertEqual("Exact local answer.",snap.open(source)["excerpt"])
            last.write_text("# Decision\n\nReplaced sentence.\n")
            self.assertEqual("knowledge-passage-changed",self.snapshot().open(source)["status"])
            self.assertFalse(self.snapshot(scope).lookup("Exact local answer")["results"])
            f.change("pause","docs")
            with self.assertRaises(RecordError):
                self.snapshot().open(source)

    def test_repeated_lookup_tracks_changes_without_allowing_agent_folder_read(self):
        f = self.fixture
        f.change("add","docs")
        self.assertFalse(self.snapshot().lookup("fresh exact marker")["results"])
        note = f.docs / "Fresh.md"
        note.write_text("# Note\n\nfresh exact marker\n")
        self.assertTrue(self.snapshot().lookup("fresh exact marker")["results"])
        self.assertFalse(f.cli("search","fresh exact marker","--agent")["results"])
        note.unlink()
        self.assertFalse(self.snapshot().lookup("fresh exact marker")["results"])



    def test_work_file_budget_can_continue_to_exact_accepted_source(self):
        from contextlib import closing
        from colvia.work import WorkService

        f = self.fixture
        names = ["work-a.md","work-b.md","work-c.md"]
        for path in names:
            (f.root/path).write_text("Prior file.\n")
        _, store, workspace = f.entry.workspace(f.root,readonly=False)
        with closing(store):
            service = WorkService(store,workspace)
            plan = service.plan(operation="plan",work="accepted-source",title="Example",
                                goal="Record the result",scope=names,checks=["read"])
            service.approve(operation="approve",work="accepted-source",receipt=plan["receipt"],statement="Proceed")
            service.start(operation="start",work="accepted-source")
            for path in names:
                (f.root/path).write_text("Agreed text.\n")
            (f.root/names[-1]).write_text("Trailhead marker is ivory-lane.\n")
            review = service.submit(operation="submit",work="accepted-source",summary="Recorded",
                                    checks=[{"name":"read","status":"passed","detail":"Checked"}])
            service.accept(operation="accept",work="accepted-source",receipt=review["receipt"],statement="Accepted")
        with patch("colvia.knowledge_work.WORK_FILES",1):
            offset = 0
            for _ in range(3):
                snapshot = self.snapshot("work",offset)
                result = snapshot.lookup("ivory-lane")
                if result["results"]:
                    self.assertEqual(2,offset)
                    hit, = result["results"]
                    source = snapshot.open(hit["rows"][0]["sources"][0]["id"])
                    self.assertEqual((1,names[-1],"Trailhead marker is ivory-lane."),
                                     (source["work"]["revision"],source["path"],source["excerpt"]))
                    break
                self.assertGreater(result["work_scan_next"],offset)
                offset = result["work_scan_next"]
            else:
                self.fail("The final accepted file was not searchable")


if __name__ == "__main__":
    unittest.main()
