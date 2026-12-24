"""Offline checks for project-only setup, exact registration and later result pages."""
from contextlib import redirect_stdout
from io import StringIO
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic
import tomllib
import unittest
from unittest.mock import patch

from colvia.cli import main
from colvia.codec import RecordError, canonical_bytes
from colvia.knowledge import DOCUMENT_COUNT, Lookup, profile_path, register
from colvia.knowledge_longtext import LOCAL_TEXT_LIMIT
from colvia.knowledge_chat import setup
from colvia.knowledge_portal import page, source_page
from colvia.knowledge_select import select
import test_knowledge_portal as fixture


def setUpModule():
    from unittest import addModuleCleanup
    from unittest.mock import patch

    korean = patch("colvia.ui_language.ui_language", return_value="ko")
    korean.start()
    addModuleCleanup(korean.stop)


class SetupCatalogTests(unittest.TestCase):
    def setUp(self):
        self.sample = fixture.KnowledgeChatTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.addCleanup(self.sample.tearDown)
        self.entry, self.root, self.binding = self.sample.entry, self.sample.root, self.sample.binding
        self.home = self.sample.fixture.home.root
        self.candidate = self.home / "bin" / "colvia"
        self.docs = self.root / "docs"
        self.docs.mkdir()

    def cli(self, *args):
        with redirect_stdout(StringIO()) as output:
            code = main(["--root", str(self.root), "--json", "knowledge", *args], entry=self.entry)
        self.assertEqual(0, code, output.getvalue())
        return json.loads(output.getvalue())

    def test_partial_folder_preview_does_not_report_unchecked_documents_as_excluded(self):
        from colvia.knowledge_scope import ScopeManager
        from colvia.knowledge_scope_view import manage_page

        (self.docs/"alpha.md").write_text("# First\n\nApproved message.")
        (self.docs/"omega.md").write_text("# Last\n\nLatePreviewMarker")
        (self.docs/"notes.txt").write_text("Text was never selected.")
        manager = ScopeManager(self.entry,self.root,self.binding)
        with patch("colvia.knowledge_select.DOCUMENT_COUNT",1):
            result = self.cli("select","--folder","docs")
            self.assertTrue(result["folder_preview_partial"])
            self.assertEqual(["knowledge-folder-format-not-selected"],[row["reason"] for row in result["exclude"]])
            preview = manager.preview("add",["docs"])
            self.assertTrue(preview["folder_preview_partial"])
            with patch("colvia.ui_language.ui_language",return_value="en"):
                rendered = manage_page(manager.view(),preview)
            self.assertIn("Checked in this preview 1",rendered)
            self.assertIn("Excluded: 1",rendered)
            manager.apply(preview)
        value = self.cli("search","LatePreviewMarker")
        self.assertEqual("Last",value["results"][0]["title"])
        self.assertTrue(any(note.startswith("등록 제외 1건") for note in value["notices"]))

    def test_local_setup_preserves_settings_and_trust_and_refuses_stale_receipt(self):
        codex_file = self.root / ".codex/config.toml"
        codex_file.parent.mkdir()
        old_codex = b'# Keep this comment\nmodel = "configured"\n[mcp_servers.other]\ncommand="unchanged"\n'
        codex_file.write_bytes(old_codex)
        claude_file = self.root / ".mcp.json"
        old_claude = {"mcpServers":{"other":{"type":"stdio","command":"unchanged","args":["one"]}}}
        claude_file.write_text(json.dumps(old_claude))
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            preview = self.cli("chat-setup", "--client", "codex")
            self.assertEqual("ready", preview["state"])
            self.assertEqual(old_codex, codex_file.read_bytes())
            actual = self.cli("chat-setup", "--client", "codex", "--receipt", preview["receipt"])
            self.assertEqual("registered", actual["state"])
            self.assertTrue(codex_file.read_bytes().startswith(old_codex))
            servers = tomllib.loads(codex_file.read_text())["mcp_servers"]
            self.assertEqual({"command":"unchanged"}, servers["other"])
            self.assertEqual(["open_project_knowledge_portal"], servers["colvia_knowledge"]["enabled_tools"])
            preview = setup(self.entry, self.root, "claude")
            claude_file.write_text("{}")
            with self.assertRaisesRegex(RecordError, "knowledge-chat-setup-stale"):
                setup(self.entry, self.root, "claude", receipt=preview["receipt"])
            self.assertEqual("{}", claude_file.read_text())
            claude_file.write_text(json.dumps(old_claude))
            preview = self.cli("chat-setup", "--client", "claude")
            self.assertTrue(preview["host_approval_required"])
            self.cli("chat-setup", "--client", "claude", "--receipt", preview["receipt"])
            other = json.loads(claude_file.read_text())["mcpServers"]
            self.assertEqual(old_claude["mcpServers"]["other"], other["other"])
            self.assertEqual(dict(type="stdio", command=servers["colvia_knowledge"]["command"],
                                  args=servers["colvia_knowledge"]["args"]), other["colvia_knowledge"])
            self.assertEqual("already-registered", setup(self.entry, self.root, "claude")["state"])
            other["colvia_knowledge"]["command"] = "changed"
            claude_file.write_text(json.dumps({"mcpServers": other}))
            with self.assertRaisesRegex(RecordError, "knowledge-chat-settings-conflict"):
                setup(self.entry, self.root, "claude")

    def test_portal_folder_preview_explains_unread_documents(self):
        from colvia.knowledge_scope import ScopeManager
        from colvia.knowledge_scope_view import manage_page

        (self.docs / "Notes.md").write_text("# Notes\n")
        (self.docs / "Reference.pdf").write_bytes(b"%PDF-1.4\nSynthetic")
        manager = ScopeManager(self.entry, self.root, self.binding)
        preview = manager.preview("add", ["docs"])
        self.assertEqual(("docs/Notes.md",), preview["include"])
        html = manage_page(manager.view(), preview, ticket="synthetic", query="기억나는 문장")
        self.assertIn("본문을 읽지 못한 문서 1개", html)
        self.assertIn("필요한 문장을 Markdown으로 추가", html)
        self.assertIn("<details open>", html)
        self.assertNotIn("미추출", html)
        self.assertIn('name="q" value="기억나는 문장"', html)

    def test_preview_external_and_existing_catalog_protection(self):
        project_note = self.docs / "plan.md"
        project_note.write_text("# 개인 프로젝트\n가명 사본 계획\n")
        external = self.sample.fixture.base / "external.md"
        external.write_text("# Architecture · v0.5.0\n## 74쪽\n가명 사본 외부 발췌\n")
        pdf = self.sample.fixture.base / "input.pdf"
        pdf.write_bytes(b"%PDF-1.4\nsynthetic")
        protected = self.home / "pseudonym-work"
        protected.mkdir()
        private = protected / "restored.md"
        private.write_text("PROTECTED SYNTHETIC MARKER")
        mapping = protected / "names.json"
        mapping.write_text('{"private":"SYNTHETIC_MAP"}')
        alias = self.docs / "alias.md"
        alias.symlink_to(private)
        hard = self.docs / "hardlink.json"
        hard.hardlink_to(mapping)
        selected = [external, private, pdf, mapping]
        view = select(self.entry, self.root, [self.docs], selected, folder_choices=("json",))
        self.assertEqual({str(project_note), str(external)}, set(view["include"]))
        excluded = {row["path"]: row["reason"] for row in view["exclude"]}
        self.assertIn("미추출", excluded[str(pdf)])
        self.assertEqual("knowledge-protected-path", excluded["[보호 자료]"])
        self.assertNotIn(str(private),excluded)
        self.assertNotIn(str(mapping),excluded)
        self.assertIn("folder-entry-excluded", [r["reason"] for r in view["exclude"]])
        self.assertEqual("knowledge-document-unsafe", excluded[str(hard)])
        external.write_text("# Changed deliberately before apply\n")
        with self.assertRaisesRegex(RecordError, "knowledge-selection-stale"):
            select(self.entry, self.root, [self.docs], selected, receipt=view["receipt"], folder_choices=("json",))
        external.write_text("# Architecture · v0.5.0\n## 74쪽\n가명 사본 외부 발췌\n")
        view = select(self.entry, self.root, [self.docs], selected, folder_choices=("json",))
        result = select(self.entry, self.root, [self.docs], selected, receipt=view["receipt"], folder_choices=("json",))
        self.assertEqual(("registered", 2), (result["state"], result["registered"]))
        hits = self.cli("search", "가명 사본")
        self.assertEqual(2, len(hits["results"]))
        html = page(hits, self.root.name)
        self.assertIn("등록할 때 본문을 읽지 못한 문서 1개", html)
        self.assertIn("원본 제목·판·쪽 또는 슬라이드 번호", html)
        self.assertNotIn("미추출", html)
        self.assertIn("미추출 1건", " ".join(hits["notices"]))
        opened = self.cli("source", "--query", "가명 사본", "--result", "1")
        self.assertEqual("가명 사본 외부 발췌", opened["excerpt"])
        self.assertEqual("74쪽", opened["heading"])
        # Simulate a profile created before the deny rule existed. A pinned
        # identity alone must not bypass the policy on later reads.
        profile = profile_path(self.home, self.binding[0])
        old = json.loads(profile.read_text())
        old["catalog"]["documents"].append({"id":"historic","title":"가명 사본 과거","path":str(private)})
        old["pins"]["historic"] = {"identity":[str(private.stat().st_dev),str(private.stat().st_ino)],
                                   "sha256":sha256(private.read_bytes()).hexdigest()}
        profile.write_bytes(canonical_bytes(old))
        hits = self.cli("search", "과거")
        self.assertEqual([],hits["results"])
        from colvia.knowledge import managed_lookup
        lookup,_,_ = managed_lookup(self.entry,self.root)
        snap = lookup.snapshot()
        previous = snap.result_id("file",{"document":"historic","label":"가명 사본 과거"})
        source = self.cli("source",previous)
        self.assertEqual({"title":"문서 미확인","status":"knowledge-protected-path"},source)
        forbidden_catalog = self.root / "forbidden.json"
        forbidden_catalog.write_text(json.dumps({"version": 1, "documents":[{"id":"deny", "path":str(alias)}]}))
        with self.assertRaises(RecordError):
            register(self.home, *self.binding[:2], forbidden_catalog, self.entry.home.files)

    def test_registration_24_8_and_300_30_replacement_and_page_25(self):
        record = self.root / "fixture.json"
        documents, topics = [], []
        for number in range(300):
            path = self.docs / f"doc-{number:03}.md"
            body = f"# 규모 확인 {number}\n\n가명 사례 {number}\n"
            path.write_text(body, encoding="utf-8")
            documents.append({"id":f"d-{number:03}","title":f"가명 자료 {number:03}","path":str(path)})
        for number in range(30):
            topics.append({"id":f"topic-{number:02}","title":f"결정 {number:02}","terms":[f"결정 {number:02}"],
                           "rows":[{"role":"basis","label":"기록 원문","text":"단계 "+str(number),
                                    "sources":[{"document":f"d-{number:03}","label":"원문"}]}]})
        for docs, count in ((24, 8), (300, 30), (300, 30)):
            record.write_text(json.dumps({"version":1,"documents":documents[:docs],"topics":topics[:count]}))
            receipt = self.cli("link", str(record))
            self.assertEqual((docs, count), (receipt["documents"], receipt["topics"]))
        began = monotonic()
        first = self.cli("search", "가명 자료")
        first_seconds = monotonic() - began
        self.assertEqual((24, 2), (len(first["results"]), first["next_page"]))
        self.assertIn("다음 문서 결과", page(first, self.root.name))
        second = self.cli("search", "가명 자료", "--page", "2")
        self.assertEqual("d-024", second["results"][0]["id"])
        from_named = self.cli("source", "--query", "가명 자료", "--page", "2", "--result", "1")
        self.assertIn("가명 사례 24", from_named["excerpt"])
        self.assertIn("page=2", source_page(from_named, "가명 자료", 2))
        output = {"synthetic": True, "registered": 300, "topics": 30,
                  "first_page_seconds": round(first_seconds, 4), "first": first, "second_first_source": from_named}
        print("CATALOG_EVIDENCE", json.dumps(output, ensure_ascii=False))
        exact = Path(documents[-1]["path"])
        exact.write_bytes(b"x" * LOCAL_TEXT_LIMIT)
        self.assertEqual(300, self.cli("link", str(record))["documents"])
        exact.write_bytes(b"x" * (LOCAL_TEXT_LIMIT + 1))
        self.assertEqual(300, self.cli("link", str(record))["documents"])
        from colvia.knowledge import DOCUMENT_SCAN_BYTES
        with exact.open("wb") as stream:
            stream.truncate(DOCUMENT_SCAN_BYTES+1)
        with self.assertRaisesRegex(RecordError, "knowledge-document-too-large"):
            register(self.home, *self.binding[:2], record, self.entry.home.files)
        over = {"version":1,"documents":documents + [
            {"id":f"extra-{number}","path":str(exact)} for number in range(DOCUMENT_COUNT-len(documents)+1)
        ],"topics":topics}
        record.write_text(json.dumps(over))
        with self.assertRaisesRegex(RecordError, "knowledge-catalog-limit"):
            register(self.home, *self.binding[:2], record, self.entry.home.files)


class RestorePortalTests(unittest.TestCase):
    def test_restore_rebind_rejects_old_port_and_preserves_accepted_bytes(self):
        from colvia.cli import read_locator
        from colvia.knowledge import managed_lookup
        from colvia.knowledge_chat import ChatPortal, call, TOOL_NAME
        from colvia.managed_entry import ManagedEntry
        from colvia.restore_manager import RestoreManager
        from urllib.parse import urlsplit
        import test_foundation_restored_setup as fixture

        sample = fixture.RestoredSetupTests()
        self.addCleanup(sample.tearDown)
        apply = RestoreManager.apply
        evidence = []

        def watch_restore(manager, *args, **kwargs):
            runtime = (str(sample.manager.root / "slots/one/python"), "3.14.7", "3.54.0")
            with patch("colvia.managed_entry.process_runtime", return_value=runtime):
                entry = ManagedEntry(sample.home.root, pointer=sample.one)
            project = sample.root
            locator, _, binding = managed_lookup(entry, project)
            old = read_locator(project, None)
            plan = project / "Plan.md"
            plan.write_text("# 합성 복원 계획\n가명 사본\n")
            listing = select(entry, project, [], [plan])
            select(entry, project, [], [plan], receipt=listing["receipt"])
            urls = []
            chat = ChatPortal(entry, project, binding, launch=urls.append)
            self.addCleanup(chat.close)
            response = call(chat, {"name": TOOL_NAME, "arguments": {}})
            self.assertEqual("browser-launch-requested", response["structuredContent"]["status"])
            browser = fixture_browser()
            port_url = urlsplit(urls[0])
            origin = "http://" + port_url.netloc
            status, headers, _ = browser.http(origin, port_url.path)
            self.assertEqual(303, status)
            cookies = {"Cookie": headers["Set-Cookie"].split(";", 1)[0]}
            status, _, initial = browser.http(origin, "/api/search", headers=cookies)
            self.assertEqual(200, status)
            chosen = json.loads(initial)["results"][0]["work"]
            result = apply(manager, *args, **kwargs)
            status, _, returned = browser.http(origin, "/api/search", headers=cookies)
            self.assertEqual(409, status)
            self.assertNotIn(b"Accepted report", returned)
            chat.close()
            browser.assert_closed(origin)
            evidence.extend((entry, old, chosen, plan, binding))
            return result

        def fixture_browser():
            import test_knowledge_portal
            return test_knowledge_portal.KnowledgeChatTests()

        with patch.object(RestoreManager, "apply", watch_restore):
            sample.setUp()
        entry, old, chosen, plan, previous_binding = evidence
        p = sample.rebind.preview(sample.project, sample.root)
        sample.finish(p, sample.root)
        new = read_locator(sample.root, None)
        self.assertNotEqual(old.instance, new.instance)
        lookup, _, binding = managed_lookup(entry, sample.root)
        self.assertNotEqual(previous_binding, binding)
        with self.assertRaisesRegex(RecordError, "knowledge-binding-changed"):
            lookup.snapshot()
        listing = select(entry, sample.root, [], [plan])
        select(entry, sample.root, [], [plan], receipt=listing["receipt"])
        query = lookup.snapshot().lookup("")
        restored = query["results"][0]["work"]
        self.assertEqual((chosen["revision"], chosen["submission"], chosen["decision"]),
                         (restored["revision"], restored["submission"], restored["decision"]))
        edition = lookup.snapshot().open(restored["source"]["id"])
        self.assertEqual("Accepted report\n", edition["excerpt"])
