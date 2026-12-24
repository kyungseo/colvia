"""Local navigation only. No real conversation, app, terminal or notification."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
import time
import unittest
from unittest.mock import patch

from colvia import cli, manager_entry, notice_origin as origin
from colvia.codec import RecordError, canonical_bytes
from colvia.delivery.notices import Notices
from colvia.delivery.service import DeliveryService
from colvia.notice_routes import NoticeRoutes, RoutedReceiver
from colvia.work import WorkService
import test_foundation_managed_entry as managed
import test_foundation_notice_routes as routes
import test_foundation_work as work
import test_foundation_delivery as delivery_cases
import test_foundation_uninstall as removal

FIRST = "12345678-abcd-7123-8123-123456789abc"
SECOND = "87654321-abcd-4123-b123-123456789abc"


class ReturnTests(unittest.TestCase):
    slot = managed.ManagedEntryTests.slot
    plan = work.WorkFixture.plan
    start = work.WorkFixture.start

    def setUp(self):
        managed.ManagedEntryTests.setUp(self)
        self.addCleanup(managed.ManagedEntryTests.tearDown, self)
        _, self.store, self.workspace = self.entry.workspace(self.root, readonly=False)
        self.addCleanup(self.store.close)
        self.service = WorkService(self.store, self.workspace)
        (self.root / "source.csv").write_text("type,count\nrefund,5\n")
        self.start()
        self.delivery = DeliveryService(self.service)
        self.routes = NoticeRoutes(self.home)
        self.origins = self.home.root / "notice-origins"

    def prepare(self, name, notify=True):
        return self.delivery.prepare(operation="prep-" + name, delivery=name, work="report",
                                     action="inspect", deadline_ns=time.time_ns() + 600 * 10**9,
                                     receiver=dict(id="synthetic-receiver", version=1) if notify else None)["receipt"]

    def begin(self, name, receipt, client="codex-app", session=FIRST, both=False, success=True, operation=None):
        env = {"CODEX_THREAD_ID": "", "CLAUDE_CODE_SESSION_ID": ""}
        if client and session:
            env["CODEX_THREAD_ID" if client.startswith("codex") else "CLAUDE_CODE_SESSION_ID"] = session
        if both:
            env.update(CODEX_THREAD_ID=FIRST, CLAUDE_CODE_SESSION_ID=SECOND)
        argv = ["--json", "--root", str(self.root), "delivery", "start", name,
                "--receipt", receipt, "--statement", "Inspect only"]
        if operation:
            argv[:0] = ["--operation", operation]
        if client:
            argv.extend(["--return-client", client])
        with patch.dict(os.environ, env), redirect_stdout(StringIO()) as out:
            code = cli.main(argv, entry=self.entry)
        self.assertNotIn(FIRST, out.getvalue())
        self.assertNotIn(SECOND, out.getvalue())
        if success:
            self.assertEqual(0, code, out.getvalue())
            self.assertEqual("queued", json.loads(out.getvalue())["state"])
        else:
            self.assertNotEqual(0, code)

    def finish(self, name):
        self.delivery.inspect(operation="inspect-" + name, delivery=name)
        target = routes.ReceiverDouble()
        with patch.dict(os.environ, {"CODEX_THREAD_ID": SECOND}):
            Notices(self.delivery).emit(operation="notify-" + name, delivery=name,
                                        port=RoutedReceiver(self.routes, target))
        self.assertEqual(1, len(target.calls))
        event = target.calls[0]
        raw = (self.routes.root / (event + ".json")).read_text()
        for text in (FIRST, SECOND, str(self.root)):
            self.assertNotIn(text, raw)
        return event

    def read(self, event, *flags):
        with redirect_stdout(StringIO()) as out:
            code = manager_entry.main(["notice-detail", "--event", event, *flags], entry=self.entry)
        self.assertEqual(0, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_two_deliveries_same_work_use_own_initiator_and_only_local_view(self):
        self.begin("first", self.prepare("first"))
        event = self.finish("first")
        self.begin("second", self.prepare("second"), "claude-desktop", SECOND)
        other = self.finish("second")
        before = self.store.root().ref
        for key, session, client in [(other, SECOND, "claude-desktop"), (event, FIRST, "codex-app")]:
            legacy = self.read(key, "--view-model")
            data = self.read(key, "--chat-view")
            self.assertEqual(legacy, data["view"])
            self.assertEqual(dict(session_id=session, client=client, directory=str(self.root)), data["chat"])
            self.assertNotIn(session, json.dumps(legacy))
            self.assertNotIn("chat", self.routes.details(key, self.entry))
            self.assertNotIn(session, json.dumps(self.delivery.status("first")))
        self.assertEqual(before, self.store.root().ref)
        self.assertEqual(2, len(list(self.origins.iterdir())))
        for file in self.origins.iterdir():
            self.assertNotIn(str(self.root), file.read_text())

    def test_missing_ambiguous_or_unidentified_origin_keeps_detail(self):
        for n, args in enumerate([(None, FIRST), ("codex-cli", None), ("claude-cli", "invalid"),
                                  ("codex-app", FIRST, True)]):
            name = "missing-" + str(n)
            self.begin(name, self.prepare(name), *args)
            self.assertIsNone(self.read(self.finish(name), "--chat-view")["chat"])
        self.assertFalse(self.origins.exists())

    def test_no_notification_and_rejected_start_leave_no_origin(self):
        receipt = self.prepare("plain", notify=False)
        self.begin("plain", "bad", success=False)
        self.begin("plain", receipt)
        self.assertFalse(self.origins.exists())

    def test_duplicate_cannot_rebind_and_disconnected_has_no_target(self):
        receipt = self.prepare("same")
        self.begin("same", receipt, "codex-cli")
        self.begin("same", receipt, "claude-cli", SECOND, success=False)
        event = self.finish("same")
        self.assertEqual(FIRST, self.read(event, "--chat-view")["chat"]["session_id"])
        (self.root / ".colvia-link.json").unlink()
        self.assertIsNone(self.read(event, "--chat-view")["chat"])

    def test_optional_storage_failure_never_retries_or_reverses_success(self):
        receipt = self.prepare("io")
        with patch.object(self.entry.home.files, "create", side_effect=OSError("full")) as create:
            self.begin("io", receipt)
        create.assert_called_once()
        self.assertEqual([], list(self.origins.iterdir()))
        self.assertIsNone(self.read(self.finish("io"), "--chat-view")["chat"])

    def test_private_record_rejects_foreign_or_changed_bytes_and_never_claims_unrelated_file(self):
        self.begin("one", self.prepare("one"), "claude-cli", SECOND)
        event = self.finish("one")
        path, = self.origins.iterdir()
        original = path.read_bytes()
        claimed = []
        origin.inventory_origins(self.home, lambda *args: claimed.append(args))
        self.assertIn((path, sha256(original).hexdigest()), claimed)
        self.assertEqual("claude-cli", self.read(event, "--chat-view")["chat"]["client"])
        for raw in [original.replace(SECOND.encode(), FIRST.encode()), b"{}",
                    canonical_bytes(dict(json.loads(original), key="0" * 64))]:
            path.write_bytes(raw)
            self.assertIsNone(self.read(event, "--chat-view")["chat"])
            with self.assertRaises(RecordError):
                origin.inventory_origins(self.home, lambda *args: None)
        path.write_bytes(original)
        unknown = self.origins / "unknown"
        unknown.write_bytes(original)
        claimed.clear()
        origin.inventory_origins(self.home, lambda *args: claimed.append(args))
        self.assertIn((path, sha256(original).hexdigest()), claimed)
        self.assertNotIn(unknown, [row[0] for row in claimed])
        self.assertEqual(original, unknown.read_bytes())

    def test_wrong_generation_or_registration_suppresses_only_target(self):
        self.begin("check", self.prepare("check"))
        event = self.finish("check")
        _, request = self.delivery.read("check")
        with patch.object(self.store, "generation", "other"):
            self.assertIsNone(origin.resolve(self.home, self.store, request, self.workspace))
        with patch.object(self.store, "head", return_value=None):
            self.assertIsNone(origin.resolve(self.home, self.store, request, self.workspace))
        # Route corruption, unlike an unavailable origin, invalidates the whole view.
        with self.assertRaises(RecordError):
            self.routes.details(event, self.entry, route_digest="0" * 64, chat_view=True)

    def test_no_ambiguous_or_unmanaged_options(self):
        with redirect_stderr(StringIO()):
            for managed_mode, extra in [(False, []), (True, ["--return-client", "codex-app"])]:
                with self.assertRaises(SystemExit):
                    cli.parser(managed=managed_mode).parse_args(
                        ["delivery", "start", "one", "--receipt", "r", "--statement", "s",
                         "--return-client", "codex-cli", *extra])
            for command, flags in [("notice-original", ["--route-sha256", "0" * 64]),
                                   ("notice-detail", ["--view-model"])]:
                with self.assertRaises(SystemExit):
                    manager_entry.parser(bound=True).parse_args(
                        [command, "--event", "1" * 32, "--chat-view", *flags])

    def test_windows_target_requires_bound_reader_and_checked_route(self):
        self.begin("win", self.prepare("win"))
        event = self.finish("win")
        digest = sha256((self.routes.root / (event + ".json")).read_bytes()).hexdigest()
        argv = ["notice-detail", "--event", event, "--chat-view"]
        args = manager_entry.parser(bound=True).parse_args(argv)
        with patch.object(self.entry.home, "os_name", "windows"), patch(
                "colvia.notice_manager.receiver") as port:
            with self.assertRaises(RecordError):
                manager_entry.run(args, self.entry)
            args.receiver_source = self.root / "synthetic-reader"
            with self.assertRaises(RecordError):
                manager_entry.run(args, self.entry)
            args.route_sha256 = digest
            result = manager_entry.run(args, self.entry)
            self.assertEqual(FIRST, result["chat"]["session_id"])
            port.return_value.identity.assert_called_once_with(args.receiver_source)
            args.json = True
            with self.assertRaises(RecordError):
                manager_entry.run(args, self.entry)

    def test_unpublished_record_is_not_used_and_original_read_is_unchanged(self):
        self.begin("old", self.prepare("old"))
        event = self.finish("old")
        digest = sha256((self.routes.root / (event + ".json")).read_bytes()).hexdigest()
        path, = self.origins.iterdir()
        path.rename(path.with_name(path.name + ".prepared-" + "1" * 32))
        self.assertIsNone(self.read(event, "--chat-view")["chat"])
        with patch.object(origin, "resolve") as lookup:
            self.routes.details(event, self.entry, original_only=True, route_digest=digest)
            self.read(event, "--view-model")
            lookup.assert_not_called()
        claimed = []
        origin.inventory_origins(self.home, lambda *args: claimed.append(args))
        self.assertEqual(2, len(claimed))

    def test_submit_then_person_accepts_original_link_stays_read_only(self):
        (self.root / "report.md").write_text("prepared report")
        prepared = self.delivery.prepare(operation="prepare-submit", delivery="done", work="report",
            action="submit", deadline_ns=time.time_ns() + 600 * 10**9,
            receiver=dict(id="synthetic-receiver", version=1), summary="Ready for review",
            checks=[dict(name=name, status="passed", detail="Synthetic check")
                    for name in ("원본 보존", "집계 대조")])
        self.begin("done", prepared["receipt"])
        effects = delivery_cases.EffectsDouble(self.root)
        self.delivery.claim(operation="claim", delivery="done", effects=effects)
        self.delivery.submit(operation="submit", delivery="done", effects=effects)
        receiver = routes.ReceiverDouble()
        Notices(self.delivery).emit(operation="send", delivery="done",
                                    port=RoutedReceiver(self.routes, receiver))
        event, = receiver.calls
        before = self.store.root().ref
        preview = self.read(event, "--chat-view")
        self.assertEqual(FIRST, preview["chat"]["session_id"])
        self.assertEqual(before, self.store.root().ref)
        self.assertEqual("review", self.service.view("report")["state"])
        self.service.accept(operation="person", work="report", receipt=self.service.review("report")["receipt"],
                            statement="Accept this submission")
        current = self.read(event, "--chat-view")
        self.assertEqual(preview["chat"], current["chat"])
        self.assertNotEqual(preview["view"], current["view"])
        self.assertEqual("completed", self.service.view("report")["state"])

    def test_origin_claims_are_bound_to_exact_bytes_in_removal_inventory(self):
        from colvia.updates import purge_inventory
        self.begin("purge", self.prepare("purge"))
        case = removal.UninstallTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        path, = self.origins.iterdir()
        dest = case.home.root / self.origins.name / path.name
        case.home.files.create_directory(dest.parent)
        case.home.files.create(dest, path.read_bytes())
        items = purge_inventory.inventory(case.home)
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),
                         items[dest.relative_to(case.home.root).as_posix()]["sha256"])

    def test_lock_contention_preserves_success_and_same_operation_cannot_rebind(self):
        receipt = self.prepare("again")
        lock = self.entry.home.files.exclusion
        def conflict(path, *args, **kwargs):
            if path == self.entry.home.root / "management.lock":
                raise RecordError("lifecycle-busy")
            return lock(path, *args, **kwargs)
        with patch.object(self.entry.home.files, "exclusion", conflict):
            self.begin("again", receipt, operation="identical")
        self.assertFalse(self.origins.exists())
        self.begin("again", receipt, "claude-cli", SECOND, success=False, operation="identical")
        self.assertIsNone(self.read(self.finish("again"), "--chat-view")["chat"])

    def test_partial_publication_is_never_a_purge_target(self):
        self.begin("short", self.prepare("short"))
        path, = self.origins.iterdir()
        sibling = path.with_name(path.name + ".prepared-" + "1" * 32)
        sibling.write_bytes(b"{")
        with self.assertRaises(RecordError):
            origin.inventory_origins(self.home, lambda *args: None)
        self.assertEqual(b"{", sibling.read_bytes())

    def test_late_origin_read_retries_current_detail_on_new_record(self):
        self.begin("earlier", self.prepare("earlier"))
        event = self.finish("earlier")
        real = origin.resolve
        seen = []
        def changed(*args):
            seen.append(True)
            if len(seen) == 1:
                self.prepare("another")
                return None
            return real(*args)
        with patch.object(origin, "resolve", changed):
            self.assertEqual(FIRST, self.read(event, "--chat-view")["chat"]["session_id"])
        self.assertEqual(2, len(seen))
