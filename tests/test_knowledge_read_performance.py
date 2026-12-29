"""Portal query lifetime, search coverage and ordering on a registered project."""
from contextlib import contextmanager
import json
from time import monotonic
from types import SimpleNamespace
from urllib.parse import urlencode
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.knowledge import managed_lookup, portal_read, register
from colvia.managed_entry import ManagedAuthority, _portal_slots
from colvia.storage.windows import NoticeReaderFiles, WindowsFiles
from colvia.updates.slots import RuntimeSlots
import test_knowledge_portal as portal_cases


class PortalReadTests(unittest.TestCase):
    def setUp(self):
        client = self.client = portal_cases.KnowledgeChatTests()
        client.setUp()
        self.addCleanup(client.doCleanups)
        self.entry = client.entry
        self.root = client.root

    def catalog(self, count):
        docs = []
        for i in range(count):
            name = self.root / f"draft-{i}.md"
            name.write_text(f"# Entry {i}\n\nFinding a rare symbol.\n", encoding="utf-8")
            docs.append({"id": f"d{i}", "path": str(name)})
        catalog = self.root / "fixture.json"
        catalog.write_text(json.dumps({"version": 1, "documents": docs}), encoding="utf-8")
        register(self.entry.home.root, *self.client.binding[:2], catalog, self.entry.home.files)

    def snapshot(self):
        return managed_lookup(self.entry, self.root, expected=self.client.binding)[0].snapshot()

    @contextmanager
    def stores(self):
        real, stores = ManagedAuthority.store, []
        def track(owner, **kwargs):
            self.assertTrue(kwargs["readonly"])
            store = real(owner, **kwargs)
            store.close = Mock(wraps=store.close)
            stores.append(store)
            return store
        with patch.object(ManagedAuthority, "store", track):
            yield stores
        for store in stores:
            store.close.assert_called_once_with()

    def test_each_browser_request_opens_one_store_and_reads_fresh_file(self):
        self.catalog(1)
        origin, token = self.client.enter_portal()
        def get(path):
            return self.client.http(origin, path, headers={"Cookie": token})
        with self.stores() as opened:
            self.assertEqual(200, get("/?q=rare")[0])
            status, _, body = get("/api/search?q=rare")
            self.assertEqual(200, status)
            record = json.loads(body)["results"][0]
            key = record["rows"][0]["sources"][0]["id"]
            self.assertEqual(200, get("/source?" + urlencode({"id": key}))[0])
            (self.root / "draft-0.md").write_text("Changed", encoding="utf-8")
            self.assertFalse(json.loads(get("/api/search?q=rare")[2])["results"])
            self.assertEqual(4, len(opened))
            self.assertEqual(4, len(set(map(id, opened))))

    def test_portal_reuses_only_published_metadata_until_request_exit(self):
        with self.stores() as stores:
            for _ in range(2):
                with portal_read(monotonic() + 5):
                    self.snapshot()
                    store = stores[-1]
                    memo = store._operation_read_cache()
                    ref = store.root().ref
                    with patch.object(store, "_load_guarded", wraps=store._load_guarded) as load:
                        self.assertEqual(store.load(ref), store.load(ref))
                        self.assertEqual(1, load.call_count)
                    self.assertIn(ref, memo.metadata)
                    self.assertFalse(store.db.in_transaction)
                self.assertTrue(memo.closed)
                self.assertFalse(memo.metadata)
                self.assertIsNone(store._operation_read_cache())
            self.assertEqual(2, len(stores))
        with self.stores() as stores:
            managed_lookup(self.entry, self.root)
            self.assertIsNone(stores[0]._operation_read_cache())

    def test_portal_discards_cached_reads_when_authority_changes_or_lookup_fails(self):
        with self.stores() as stores:
            with self.assertRaisesRegex(RecordError, "active-generation-changed"):
                with portal_read(monotonic() + 5):
                    lookup = self.snapshot().service
                    store = stores[-1]
                    ref = store.root().ref
                    store.load(ref)
                    lookup.authority.pointer_value = lambda: {"generation": "different"}
                    store.load(ref)
            self.assertIsNone(store._operation_read_cache())
            with self.assertRaises(ValueError), portal_read(monotonic() + 5):
                self.snapshot()
                store = stores[-1]
                memo = store._operation_read_cache()
                store.load(store.root().ref)
                raise ValueError()
            self.assertTrue(memo.closed)
            self.assertFalse(memo.metadata)

    def test_connection_lookup_restarts_both_reads_after_budget_or_drift(self):
        from colvia import managed_entry
        from colvia.storage.sqlite import SnapshotBudget, _RecordSnapshot

        original = managed_entry._resolve_records
        for fault in ("budget", "drift", "disabled", "other"):
            with self.stores() as stores, portal_read(monotonic() + 5):
                self.snapshot()
                store = stores[-1]
                from colvia.cli import read_locator
                from colvia.connection_boundary import workspace_topology
                git = self.entry.git()
                topology = workspace_topology(self.root, git)
                locator = read_locator(self.root, git)
                calls = []

                def resolve(connections, *args):
                    calls.append(isinstance(connections.store, _RecordSnapshot))
                    if calls[-1] and fault in ("budget", "other"):
                        connections.binding()
                        if fault == "budget":
                            raise SnapshotBudget
                        raise RecordError("authority-binding-mismatch")
                    return original(connections, *args)

                with patch.object(managed_entry, "_resolve_records", resolve), \
                     patch.object(store, "_can_read_snapshot", return_value=fault != "disabled"), \
                     patch.object(store, "root", return_value=SimpleNamespace(ref=None)):
                    if fault == "other":
                        with self.assertRaisesRegex(RecordError, "authority-binding-mismatch"):
                            managed_entry._portal_resolution(store, locator, topology)
                        self.assertEqual([True], calls)
                    else:
                        result = managed_entry._portal_resolution(store, locator, topology)
                        self.assertEqual(self.client.binding[2], result.workspace)
                        self.assertEqual([False] if fault == "disabled" else [True, False], calls)
                self.assertFalse(store.db.in_transaction)

    def test_store_closed_on_first_page_exception_and_wrong_binding(self):
        (self.root / "docs").mkdir()
        (self.root / "docs/Plan.md").write_text("test", encoding="utf-8")
        origin, token = self.client.enter_portal()
        with self.stores() as opened:
            status, headers, body = self.client.http(origin, "/", headers={"Cookie": token})
            self.assertEqual(200, status)
            self.assertNotIn("Location", headers)
            self.assertIn(b'<textarea id="query"', body)
            self.assertIn(b'href="/scope"', body)
            with self.assertRaises(ValueError), portal_read(monotonic() + 5):
                self.snapshot()
                raise ValueError()
            with self.assertRaisesRegex(RecordError, "knowledge-binding-changed"), portal_read(monotonic() + 5):
                managed_lookup(self.entry, self.root, expected=("other",)*3)
            self.assertEqual(3, len(opened))

    def test_runtime_change_refuses_response_and_releases_reader(self):
        with self.stores(), self.assertRaisesRegex(RecordError, "uninstall-transition-pending"):
            with portal_read(monotonic() + 5):
                self.snapshot().scope_rows()
                (self.entry.home.root / "uninstall.json").write_text("{}")

    def test_pages_keep_equal_ranks_late_winner_and_lookahead(self):
        self.catalog(52)
        (self.root / "draft-51.md").write_text("rare symbol", encoding="utf-8")
        for i in range(51):
            (self.root / f"draft-{i}.md").write_text("rare and symbol", encoding="utf-8")
        seen = []
        for page in (1, 2, 3):
            with portal_read(monotonic() + 5):
                response = self.snapshot().lookup("rare symbol", page=page)
            self.assertEqual(page < 3, response["truncated"])
            self.assertEqual((24, 24, 4)[page - 1], len(response["results"]))
            self.assertEqual(page + 1 if page < 3 else None, response["next_page"])
            seen.extend(row["id"] for row in response["results"])
        # The last registration wins on relevance. Equal scores use document
        # identifiers, including across page boundaries (d10 precedes d2).
        self.assertEqual(["d51"] + sorted(f"d{i}" for i in range(51)), seen)

    def test_readonly_guard_and_isolated_windows_verifier(self):
        for kwargs in (dict(readonly=False, allow_registration=False), dict(readonly=True),
                       dict(readonly=True, allow_registration=False, revalidate_git=True)):
            with self.assertRaisesRegex(RecordError, "store-readonly"):
                self.entry.workspace(self.root, _portal_read=True, **kwargs)
        original = self.entry.home.slots
        self.assertIs(original, _portal_slots(original))
        for arch in ("arm64", "x64"):
            files = WindowsFiles(api=object())
            slots = RuntimeSlots(original.root, os_name="windows", architecture=arch, files=files)
            reader = _portal_slots(slots)
            self.assertIs(files, slots.files)
            self.assertIs(type(reader.files), NoticeReaderFiles)
            self.assertIs(reader.files.api, files.api)
            self.assertEqual((reader.root, reader.architecture), (slots.root, arch))


    def test_slow_setup_searches_body_and_distinguishes_real_deadline(self):
        from contextlib import closing
        from colvia import knowledge_work
        from colvia.work import WorkService

        path = self.root / "current.md"
        path.write_text("initial")
        _, store, workspace = self.entry.workspace(self.root, readonly=False)
        with closing(store):
            service = WorkService(store, workspace)
            plan = service.plan(operation="plan-1", work="sample", title="Draft", goal="Write",
                                scope=["current.md"], checks=["read"])
            service.approve(operation="approve-1", work="sample", receipt=plan["receipt"], statement="approved")
            service.start(operation="start-1", work="sample")
            path.write_text("The verified phrase is chartreuse harbour.\n")
            review = service.submit(operation="submit-1", work="sample", summary="submitted",
                                    checks=[dict(name="read", status="passed", detail="checked")])
            service.accept(operation="accept-1", work="sample", receipt=review["receipt"], statement="accepted")
            from colvia.project_status import accepted_result
            decision = accepted_result(service,work="sample")["decision"]
        path.write_text("current file has changed")
        first = self.snapshot()
        clock = [monotonic()]
        original = knowledge_work.project_status
        def delayed(*args, **options):
            clock[0] += 3.1
            return original(*args, **options)
        with patch.object(knowledge_work, "monotonic", side_effect=lambda:clock[0]), \
             patch.object(knowledge_work, "project_status", side_effect=delayed):
            result = first.lookup("chartreuse harbour")
            self.assertEqual(["sample"], [hit["id"] for hit in result["results"]])
            self.assertNotIn("incomplete", result)
            with portal_read(monotonic() - 1):
                limited = self.snapshot().lookup("chartreuse harbour")
                self.assertIn("work-scan-limit", limited["incomplete"])
        self.catalog(3)
        for i in range(3):
            (self.root / f"draft-{i}.md").write_text(f"Decision index\nWork ID: sample <!-- colvia-acceptance: {decision} -->\n")
        with self.stores() as handles, portal_read(monotonic() + 5):
            from colvia.knowledge import accepted_result
            with patch("colvia.knowledge.accepted_result", wraps=accepted_result) as accepted:
                hits = self.snapshot().lookup("Decision index")["results"]
                self.assertEqual(3, len([hit for hit in hits if hit.get("work_links")]))
                self.assertEqual(1, accepted.call_count)
                self.assertEqual(1, len(handles))

    def test_changed_runtime_and_registration_do_not_silently_return_data(self):
        with self.stores(), self.assertRaisesRegex(RecordError, "runtime-selection-changed"):
            with portal_read(monotonic() + 5):
                self.snapshot().scope_rows()
                self.entry.home.slots.selection = lambda: (b"changed", {})
        del self.entry.home.slots.selection
        with self.stores(), self.assertRaisesRegex(RecordError, "active-generation-changed"):
            with portal_read(monotonic() + 5):
                lookup = self.snapshot().service
                lookup.authority.pointer_value = lambda: {"generation": "changed"}

    def test_fallback_releases_pinned_handles_before_retry(self):
        from colvia.updates import windows_payload
        import test_foundation_windows_payload as payload

        fixture = payload.WindowsPayloadAlgorithmTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        active = []
        @contextmanager
        def track(path, **options):
            self.assertEqual(1, options["share"])
            active.append(path)
            try:
                yield path
            finally:
                active.pop()
        def fallback(*args, **kwargs):
            self.assertFalse(active)
        with patch.object(fixture.files.api, "opened", track), \
             patch.object(windows_payload.os, "scandir") as listing, \
             patch.object(windows_payload, "verify_inventory", side_effect=fallback) as slow:
            listing.return_value.__enter__.return_value = [SimpleNamespace(name="x")] * 2049
            windows_payload.verify_pinned_inventory(fixture.root, fixture.entries, fixture.manifest,
                                                    fixture.sha, fixture.files)
            slow.assert_called_once()


    def test_http_refuses_if_work_changed_before_response(self):
        from contextlib import closing
        from colvia.knowledge import Snapshot
        from colvia.work import WorkService

        self.catalog(1)
        origin, token = self.client.enter_portal()
        original = Snapshot.lookup
        def change(snapshot, *args, **kwargs):
            result = original(snapshot, *args, **kwargs)
            _, store, ws = self.entry.workspace(self.root, readonly=False)
            with closing(store):
                WorkService(store, ws).plan(operation="plan-change", work="change", title="Update",
                                            goal="Update", scope=["new.md"], checks=["read"])
            return result
        with patch.object(Snapshot, "lookup", change):
            status, _, body = self.client.http(origin, "/api/search?q=rare", headers={"Cookie":token})
        self.assertEqual(409, status)
        self.assertEqual({"error":"list-changed"}, json.loads(body))
        self.assertNotIn(b"Finding a rare symbol", body)
        self.assertEqual(200, self.client.http(origin, "/api/search?q=rare", headers={"Cookie":token})[0])

    def test_first_page_validates_before_headers_and_can_retry(self):
        from colvia.knowledge import Snapshot

        (self.root / "docs").mkdir()
        (self.root / "docs/Plan.md").write_text("test", encoding="utf-8")
        origin, token = self.client.enter_portal()
        marker = self.entry.home.root / "uninstall.json"
        lookup = Snapshot.lookup

        def change_after_lookup(snapshot, *args, **kwargs):
            result = lookup(snapshot, *args, **kwargs)
            with marker.open("x", encoding="utf-8") as stream:
                stream.write("{}")
            return result

        with patch.object(Snapshot, "lookup", change_after_lookup):
            status, headers, body = self.client.http(origin, "/", headers={"Cookie": token})
        self.assertEqual("{}", marker.read_text(encoding="utf-8"))
        self.assertEqual(409, status)
        self.assertNotIn("Location", headers)
        self.assertNotIn(b'<textarea id="query"', body)
        marker.unlink()
        status, headers, body = self.client.http(origin, "/", headers={"Cookie": token})
        self.assertEqual(200, status)
        self.assertNotIn("Location", headers)
        self.assertIn(b'<textarea id="query"', body)

    def test_whitespace_and_hangul_results_match_unfiltered_ranking(self):
        import re
        import unicodedata
        from colvia.knowledge_match import compact, Search

        text = "TeSt\u00a0가 명\u200b\x1c사본"
        self.assertEqual(re.sub(r"\s+", "", unicodedata.normalize("NFC", text).casefold()), compact(text))
        for query in ("가명은", "가명 사본", "가명", "사업"):
            for body in ("가 명 사본", "가명은 확인", "결정문", "가명ᆨ", "사업 계획",
                         unicodedata.normalize("NFD", "가명 사본")):
                search = Search(query)
                before = search.passages(body)
                search.initials = {"!"}
                self.assertEqual(before, search.passages(body))
