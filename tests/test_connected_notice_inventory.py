"""Windows delivery using one pinned runtime. No OS notification or native login."""
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import cli, notice_manager
from colvia.codec import RecordError
from colvia.delivery.notices import emission_key
from colvia.notice_routes import NoticeRoutes
from colvia.platforms.windows_notices import WindowsNotices
from colvia.updates.windows_payload import verify_pinned_inventory
import test_foundation_managed_entry as managed
import test_foundation_notice_routes as routes
import test_foundation_windows_payload as payload


class ConnectedNotification(unittest.TestCase):
    def setUp(self):
        self.case = routes.NoticeRouteTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.sent = []
        self.checks = []

    @contextmanager
    def opened(self, architecture="x64", *, fallback=False):
        case = self.case
        with managed.ManagedEntryTests.windows_proof_fixture(case, architecture=architecture) as fixture:
            entry, full, confirm, closed = fixture
            if fallback:
                entry._close_inventory()
            home = entry.home
            home.authority = case.home.authority
            home.files.create = case.home.files.create
            home.files.create_directory = case.home.files.create_directory
            root = home.slots.root / "slots" / "one"
            # Exercise real pinned inventory checks with a path-based file port.
            manifest = (root / "manifest.json").read_bytes()
            def retain(handles, verify):
                self.addCleanup(handles.close)
                confirm.side_effect = verify
                closed.side_effect = handles.close
            if not fallback:
                verify_pinned_inventory(root, json.loads(manifest)["inventory"], manifest,
                                        sha256(manifest).hexdigest(), payload.FileDouble(), retain=retain)

            def runner(*args, **kwargs):
                self.sent.append((closed.call_count, entry._inventory))
                return SimpleNamespace(code=0)

            checks = self.checks
            class Receiver(WindowsNotices):
                def check(self, identity, **kw):
                    checks.append(closed.call_count)
                    return super().check(self.receiver_identity, **kw)

                def _binding(self, *, reconcile=False):
                    if reconcile:
                        raise AssertionError("Delivery must not change registration")
                    return self.current(), False

                def current(self):
                    return sha256(b"onepython").hexdigest()

                def emit(self, event, **kw):
                    return super().emit(event, runner=runner, system_directory=case.base, **kw)

            self.entry = entry
            self.full, self.confirm, self.closed = full, confirm, closed
            self.target = Receiver(home, registry=object())
            self.location = root
            with patch.object(notice_manager, "receiver", return_value=self.target), \
                    patch("colvia.updates.installation.configuration", return_value={"native_entry":"python"}):
                yield
            closed.assert_called_once_with()
            self.assertIsNone(entry._inventory)

    def notify(self):
        with redirect_stdout(StringIO()) as out:
            code = cli.main(["--json", "--root", str(self.case.root),
                             "delivery", "notify", "handoff"], entry=self.entry)
        return code, json.loads(out.getvalue())

    def test_release_before_os_and_no_replay(self):
        with self.opened():
            rc, value = self.notify()
            self.assertEqual((0, "emitted", False), (rc, value.get("notification"), value.get("accepted")), value)
            self.assertEqual([0, 0], self.checks)
            self.assertEqual([(1, None)], self.sent)
            self.assertEqual(3, self.confirm.call_count)
            self.full.assert_called_once()
            with self.assertRaises(RecordError):
                self.target.candidate_bytes()
        with self.opened():
            self.assertEqual("notice-emission-already-attempted", self.notify()[1]["error"])
            self.assertEqual(1, len(self.sent))

    def test_detail_consumes_one_pinned_inventory_on_each_architecture(self):
        event = self.case.emit()
        for architecture in ("x64", "arm64"):
            with self.subTest(architecture=architecture), self.opened(architecture):
                details = NoticeRoutes(self.entry.home).details(event, self.entry)
                self.assertEqual("review", details["original"]["state"])
                self.assertFalse(details["click_accepts"])
                self.full.assert_called_once()
                self.confirm.assert_called_once()
                self.closed.assert_called_once_with()

    def _check_automatic_receiver_inventory(self, architecture):
        from colvia import auto_notice, notice_dispatch
        from colvia.connection import workspace_key
        from colvia.work import work_key

        with self.opened(architecture):
            entry = self.entry
            entry.home.files.remove = self.case.home.files.remove
            auto_notice.set_mode(entry.home, 'auto')
            store = self.case.store
            ref = store.head(work_key('report'))
            route = dict(version=2, project=store.project, instance=store.instance, generation=store.generation,
                         source='ordinary', signal='review', head=ref.as_dict(),
                         registration=store.head(workspace_key(self.case.workspace.workspace)).as_dict())
            with patch.object(notice_dispatch, 'start', side_effect=notice_dispatch.deliver):
                self.assertEqual('emitted', auto_notice._publish(entry, route, None))
                self.assertEqual('already-attempted', auto_notice._publish(entry, route, None))
            self.full.assert_called_once()
            self.assertEqual([(1, None)], self.sent)
            self.assertEqual([0, 0], self.checks)  # preflight before event and verified delivery

    def test_missing_receiver_keeps_event_available_and_warns_without_publishing(self):
        from contextlib import redirect_stderr
        from colvia import auto_notice, notice_dispatch
        from colvia.connection import workspace_key
        from colvia.work import work_key
        # The submitting process has no delivery-side retained inventory.
        with self.opened(fallback=True), patch.object(self.target, 'current', return_value=None):
            entry = self.entry
            auto_notice.set_mode(entry.home, 'auto')
            store = self.case.store
            route = dict(version=2, project=store.project, instance=store.instance, generation=store.generation,
                         source='ordinary', signal='review', head=store.head(work_key('report')).as_dict(),
                         registration=store.head(workspace_key(self.case.workspace.workspace)).as_dict())
            with redirect_stderr(StringIO()) as err, patch.object(notice_dispatch, 'prepare') as dispatch:
                self.assertEqual('skipped', auto_notice._publish(entry, route, None))
                self.assertIn('notice-registration-status', err.getvalue())
                dispatch.assert_not_called()
            self.assertFalse(list((entry.home.root/'notice-events').glob('*.json')))

    def test_parallel_windows_preflights_check_before_lock_and_claim_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from colvia import auto_notice, notice_dispatch
        from colvia.connection import workspace_key
        from colvia.work import work_key
        for arch in ('arm64', 'x64'):
            with self.subTest(arch=arch), self.opened(arch, fallback=True):
                entry = self.entry
                auto_notice.set_mode(entry.home, 'auto')
                store = self.case.store
                route = dict(version=2, project=store.project, instance=store.instance, generation=store.generation,
                             source='ordinary', signal='review', head=store.head(work_key('report')).as_dict(),
                             registration=store.head(workspace_key(self.case.workspace.workspace)).as_dict())
                # The fixture shares a project across architectures.
                route['generation'] = 'test-' + arch
                # Both checks must be able to progress before either publishes.
                second = dict(route, signal='decision')
                gate = Barrier(2, timeout=5)
                def preflight(*args, **kwargs):
                    gate.wait()
                with patch.object(self.target, 'check', side_effect=preflight), \
                        patch.object(notice_dispatch, 'start', return_value='sent') as start, \
                        ThreadPoolExecutor(max_workers=2) as pool:
                    a, b = [pool.submit(auto_notice._publish, entry, item, None) for item in (route, second)]
                    self.assertEqual((a.result(), b.result()), ('sent', 'sent'))
                    third = dict(route, signal='blocked')
                    a, b = [pool.submit(auto_notice._publish, entry, third, None) for _ in range(2)]
                    self.assertCountEqual([a.result(), b.result()], ['sent', 'already-attempted'])
                    self.assertEqual(start.call_count, 3)

    def test_automatic_receiver_one_python_inventory_on_x64(self):
        self._check_automatic_receiver_inventory('x64')

    def test_automatic_receiver_one_python_inventory_on_arm64(self):
        self._check_automatic_receiver_inventory('arm64')

    def test_arm64_release_before_os(self):
        with self.opened("arm64"):
            self.assertEqual("emitted", self.notify()[1]["notification"])
            self.full.assert_called_once()
            self.assertEqual(3, self.confirm.call_count)
            self.assertEqual([(1, None)], self.sent)

    def test_no_retained_inventory_preserves_full_checks(self):
        with self.opened(fallback=True):
            self.assertEqual("emitted", self.notify()[1]["notification"])
            self.assertEqual(5, self.full.call_count)
            self.assertEqual([(1, None)], self.sent)

    def test_interrupted_preflight_releases_without_intent(self):
        with self.opened(), patch.object(self.target, "current", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.notify()
            self.assertIsNone(self.case.store.head(emission_key("handoff")))
            self.assertFalse(self.sent)

    def test_directory_drift_before_intent(self):
        with self.opened():
            original = self.target.current
            def drift():
                (self.location / "extra").write_bytes(b"unexpected")
                return original()
            with patch.object(self.target, "current", drift):
                code, value = self.notify()
            self.assertEqual((2, "slot-directory-changed"), (code, value.get("error")), value)
            self.assertIsNone(self.case.store.head(emission_key("handoff")))
            self.assertFalse(self.sent)

    def test_pending_registration_before_intent(self):
        with self.opened():
            (self.entry.home.root / "notice-registration.pending").write_bytes(b"pending")
            self.assertEqual("notice-registration-pending", self.notify()[1]["error"])
            self.assertIsNone(self.case.store.head(emission_key("handoff")))
            self.assertFalse(self.sent)

    def test_route_lock_contention_is_a_confirmed_pre_send_failure(self):
        with self.opened(), patch.object(NoticeRoutes, "persist", side_effect=RecordError("lifecycle-busy")):
            self.assertEqual("failed", self.notify()[1]["notification"])
            self.assertTrue(self.case.store.head(emission_key("handoff")))
            self.assertFalse(self.sent)
        with self.opened():
            self.assertEqual("notice-emission-already-attempted", self.notify()[1]["error"])
            self.assertFalse(self.sent)

    def test_change_after_intent_never_sends_or_retries(self):
        with self.opened():
            original = NoticeRoutes.persist
            def drift(receiver, route):
                event = original(receiver, route)
                (self.location / "python").write_bytes(b"twochanged")
                return event
            with patch.object(NoticeRoutes, "persist", drift):
                self.assertEqual("unknown", self.notify()[1]["notification"])
            self.assertEqual(3, self.confirm.call_count)
            self.assertTrue(self.case.store.head(emission_key("handoff")))
            self.assertFalse(self.sent)
            (self.location / "python").write_bytes(b"onepython")
        with self.opened():
            self.assertEqual("notice-emission-already-attempted", self.notify()[1]["error"])
            self.assertFalse(self.sent)

    def test_foreign_owner_and_selection_fail_closed(self):
        with self.opened():
            def changed():
                scope = self.target._notice_scope
                self.assertTrue(scope.active)
                with patch.object(self.entry, "_inventory_owner", (-1, -1)):
                    with self.assertRaises(RecordError):
                        scope.checked_slot(self.entry.home)
                self.entry.pointer = self.case.two
                return sha256(b"onepython").hexdigest()
            with patch.object(self.target, "current", changed):
                self.assertEqual("runtime-selection-changed", self.notify()[1]["error"])
            self.assertIsNone(self.case.store.head(emission_key("handoff")))
            self.assertFalse(self.sent)

    def test_registration_releases_before_project_setup(self):
        def stop(*args, **kwargs):
            self.closed.assert_called_once_with()
            self.assertIsNone(self.entry._inventory)
            raise KeyboardInterrupt

        with self.opened(), patch("colvia.managed_entry._resolve_records",
                                  return_value=SimpleNamespace(registration_required=True)), patch(
                "colvia.project_setup.ProjectSetup", side_effect=stop) as setup:
            with self.assertRaises(KeyboardInterrupt):
                self.notify()
            setup.assert_called_once()
            self.assertFalse(self.sent)
            self.assertIsNone(self.case.store.head(emission_key("handoff")))

    def test_selection_bytes_changed_during_preflight(self):
        with self.opened():
            selection = self.entry.home.slots.root / "runtime.json"
            previous = selection.read_bytes()
            def change():
                from colvia.codec import canonical_bytes
                state = json.loads(previous)
                state["high_sequence"] += 1
                selection.write_bytes(canonical_bytes(state))
                return sha256(b"onepython").hexdigest()

            try:
                with patch.object(self.target, "current", change):
                    self.assertEqual("runtime-selection-changed", self.notify()[1]["error"])
            finally:
                selection.write_bytes(previous)
            self.assertFalse(self.sent)
            self.assertIsNone(self.case.store.head(emission_key("handoff")))

    def test_uninstall_during_preflight(self):
        with self.opened():
            marker = self.entry.home.slots.root.parent / "uninstall.json"
            self.assertFalse(marker.exists())
            def uninstall():
                marker.write_bytes(b"{}")
                return sha256(b"onepython").hexdigest()

            try:
                with patch.object(self.target, "current", uninstall):
                    self.assertEqual("runtime-selection-changed", self.notify()[1]["error"])
            finally:
                marker.unlink(missing_ok=True)
            self.assertFalse(self.sent)
            self.assertIsNone(self.case.store.head(emission_key("handoff")))

    def test_foreign_thread_cannot_consume_or_recheck(self):
        from concurrent.futures import ThreadPoolExecutor
        from colvia.managed_entry import authority_for_project

        with self.opened(), ThreadPoolExecutor(max_workers=1) as worker:
            entry = self.entry
            authority = authority_for_project(entry, self.case.store.project)
            self.assertIsNone(worker.submit(entry._take_verified_lease, authority,
                                            entry.home.slots, entry.pointer).result())
            self.closed.assert_not_called()
            def recheck():
                scope = self.target._notice_scope
                with self.assertRaises(RecordError):
                    worker.submit(scope.checked_slot, entry.home).result()
                self.closed.assert_not_called()
                return sha256(b"onepython").hexdigest()

            with patch.object(self.target, "current", recheck):
                self.assertEqual("emitted", self.notify()[1]["notification"])
            self.assertEqual([(1, None)], self.sent)

    def test_handle_budget_drops_proof_and_verifies_every_file(self):
        from colvia.updates import windows_payload
        from unittest.mock import Mock
        import os

        with self.opened(fallback=True):
            raw = (self.location / "manifest.json").read_bytes()
            retained = Mock()
            real_scan = os.scandir
            @contextmanager
            def large_directory(path):
                # Exercise the actual budget exception without creating 2049 files.
                yield (SimpleNamespace(name=str(i)) for i in range(2049))

            def fallback(*args, **kwargs):
                with patch.object(os, "scandir", real_scan):
                    return verify_all(*args, **kwargs)

            verify_all = windows_payload.verify_inventory
            with patch.object(os, "scandir", large_directory), patch.object(
                    windows_payload, "verify_inventory", side_effect=fallback) as verify:
                verify_pinned_inventory(self.location, json.loads(raw)["inventory"], raw,
                                        sha256(raw).hexdigest(), payload.FileDouble(), retain=retained)
            verify.assert_called_once()
            retained.assert_not_called()
            self.assertEqual("emitted", self.notify()[1]["notification"])
            self.assertEqual(5, self.full.call_count)
