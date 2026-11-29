import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from colvia.adapters.git import Git
from colvia.codec import RecordError
from colvia.effects import PENDING
from colvia.managed_work import ManagedWork
from colvia.storage.authority import Authority
from colvia.storage.sqlite import runtime_capabilities
from test_foundation_git import EXECUTABLE
from test_foundation_move import MoveFixture


class ManagedPermissionTests(unittest.TestCase):
    def test_windows_verdict_and_digest_share_one_security_snapshot(self):
        import ctypes
        from unittest.mock import Mock
        from colvia.managed_inputs import digest, windows_security

        api = Mock()
        first, later = b"first descriptor", b"changed descriptor"
        buffers = [ctypes.create_string_buffer(raw) for raw in (first, later)]
        seen = []
        def get_info(handle, kind, mask, owner, group, acl, sacl, result):
            buf = buffers[len(seen)]
            seen.append(buf)
            result._obj.value = ctypes.addressof(buf)
            return 0
        api.GetSecurityInfo.side_effect = get_info
        api.adv.GetSecurityDescriptorLength.return_value = len(first)
        def check(sd, *_, **options):
            self.assertEqual(ctypes.string_at(sd, len(first)), first)
            self.assertEqual(options["permission_error"], "managed-target-permissions-unsupported")
        api.check_private_descriptor.side_effect = check
        self.assertEqual(windows_security(api, 9, retained_original=True), digest(first))
        api.GetSecurityInfo.assert_called_once()
        api.check_private_descriptor.assert_called_once()
        api.LocalFree.assert_called_once()
        api.check_private_descriptor.side_effect = RecordError("managed-target-permissions-unsupported")
        with self.assertRaisesRegex(RecordError, "managed-target-permissions-unsupported"):
            windows_security(api, 9, retained_original=True)
        self.assertEqual(api.LocalFree.call_count, 2)


@unittest.skipUnless(sys.platform == "darwin" and EXECUTABLE.is_file(), "requires macOS and native Git")
class ManagedProjectionTests(MoveFixture, unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.root = base / "original"
        self.root.mkdir()
        self.target = self.root / "quote.csv"
        self.dependency = self.root / "schema.txt"
        self.target.write_bytes(b"name,amount\nalpha,1\n")
        self.dependency.write_text("name,amount")
        self.target.chmod(0o644)
        self.dependency.chmod(0o644)
        self.manager_fixture(base, Git(EXECUTABLE, environment=dict(os.environ, GIT_CONFIG_NOSYSTEM="1")))
        for args in (["init", "-q"], ["add", "quote.csv", "schema.txt"],
                     ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                      "commit", "-qm", "Fixture"]):
            subprocess.run([str(EXECUTABLE), *args], cwd=self.root, env=self.setup.git.env, check=True)
        self.connect()
        self.store = self.authority.store()
        self.addCleanup(self.store.close)
        self.managed = ManagedWork(self.store, self.work(self.store).workspace, self.authority)

    def test_already_open_legacy_store_refuses_writes_after_project_opt_in(self):
        caps = {cap for cap in runtime_capabilities() if not cap.startswith("schema:managed.")}
        legacy = Authority(self.authority.root, project=self.project, reader_capabilities=caps,
                           writer_capabilities=caps)
        with closing(legacy.store()) as opened:
            notice = self.managed.notice()
            self.assertFalse(notice["enabled"])
            self.assertIn("기존 Work도 열 수 없습니다", notice["message"])
            self.managed.enable("enable", notice["receipt"], "Convert this project")
            with self.assertRaisesRegex(RecordError, "store-reader-capability-unavailable"):
                opened.begin_import("stale", "ordinary-plan")

    def test_target_privacy_refusal_precedes_plan_and_apply_preparation(self):
        from unittest.mock import patch
        from colvia import managed_inputs

        metadata = managed_inputs.metadata
        def refuse(path, port, *, retained_original=False):
            if retained_original:
                self.assertEqual(path, self.target)
                raise RecordError("managed-target-permissions-unsupported")
            return metadata(path, port)

        service, args = self.pending_fixture()
        with patch.object(managed_inputs, "metadata", side_effect=refuse):
            with self.assertRaisesRegex(RecordError, "managed-target-permissions-unsupported"):
                service.plan("next", "second", "quote.csv", "schema.txt", "Quote", "Check total")
            with self.assertRaisesRegex(RecordError, "managed-work-not-found"):
                service.view("second")
            with patch("colvia.platforms.darwin_effects.DarwinEffects.prepare") as prepare:
                with self.assertRaisesRegex(RecordError, "managed-target-permissions-unsupported"):
                    service.apply("refused", *args)
                prepare.assert_not_called()
        self.assertEqual(service.view("quote")["state"], "submission")
        self.assertIsNone(self.store.head(PENDING))
        self.assertEqual(self.target.read_bytes(), b"name,amount\nalpha,1\n")

    def test_repeated_accept_uses_reviewed_bytes_and_only_one_effect(self):
        service = self.managed
        service.enable("enable", service.notice()["receipt"], "Convert this project")
        plan = service.plan("plan", "quote", "quote.csv", "schema.txt", "Quote", "Check total")
        approval = service.approve("approve", "quote", plan["receipt"], "One file")
        folder = Path(approval["edit_folder"])
        self.assertEqual([self.target.name], [entry.name for entry in folder.iterdir()])
        expected = b"name,amount\nalpha,31\n"
        (folder / self.target.name).write_bytes(expected)
        submitted = service.submit("submit", "quote", "Checked total")
        (folder / self.target.name).write_bytes(b"unreviewed")
        arguments = ("quote", submitted["receipt"], "Accept reviewed total")
        first = service.apply("accept-one", *arguments)
        inode = self.target.stat().st_ino
        second = service.apply("accept-again", *arguments)
        self.assertEqual(first, second)
        self.assertEqual(submitted["submission"], second["submission"])
        self.assertEqual((expected, inode), (self.target.read_bytes(), self.target.stat().st_ino))
        self.assertIsNone(self.store.head(PENDING))


    def pending_fixture(self):
        service = self.managed
        service.enable('enable', service.notice()['receipt'], 'Enable')
        plan = service.plan('new', 'quote', 'quote.csv', 'schema.txt', 'Quote', 'Check total')
        approval = service.approve('approve', 'quote', plan['receipt'], 'Edit quote')
        edit = Path(approval['edit_folder']) / self.target.name
        edit.write_bytes(b'name,amount\nalpha,17\n')
        submission = service.submit('submit', 'quote', 'Checked')
        return service, ('quote', submission['receipt'], 'Accept only this total')

    def interrupt(self, stage, *, restore_cut=None):
        from unittest.mock import patch
        from colvia.platforms.darwin_effects import DarwinEffects
        service, args = self.pending_fixture()
        initial = self.target.read_bytes(), self.target.stat().st_ino
        native = DarwinEffects.apply_one
        def cut(port, manifest, index, **options):
            if stage == 'reserved':
                raise InterruptedError()
            def checkpoint(current):
                if current == stage:
                    raise InterruptedError()
            return native(port, manifest, index, event=checkpoint, **options)
        with patch.object(DarwinEffects, 'apply_one', cut), self.assertRaises(InterruptedError):
            service.apply('forward', *args)
        self.assertEqual(service.view('quote')['reserved_statement'], args[-1])
        self.dependency.write_text('new approved CSV schema')
        if restore_cut:
            def interrupted_reverse(port, manifest, index, **options):
                def checkpoint(current):
                    if current == restore_cut:
                        raise InterruptedError()
                return native(port, manifest, index, event=checkpoint, **options)
            with patch.object(DarwinEffects, 'apply_one', interrupted_reverse), self.assertRaises(InterruptedError):
                service.apply('begin-recovery', *args)
            self.assertEqual(service.view('quote')['state'], 'restoring')
            self.dependency.write_text('name,amount')
        recovered = service.apply('finish-recovery', *args)
        self.assertEqual(recovered['state'], 'restored')
        self.assertNotIn('decision', recovered)
        self.assertEqual(recovered, service.apply('replayed', *args))
        self.assertEqual(initial, (self.target.read_bytes(), self.target.stat().st_ino))
        self.assertIsNone(self.store.head(PENDING))

    def test_reserved_work_rechecks_privacy_forward_and_can_restore(self):
        from unittest.mock import patch
        from colvia import managed_work
        from colvia.platforms.darwin_effects import DarwinEffects

        service, args = self.pending_fixture()
        with patch.object(DarwinEffects, "apply_one", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            service.apply("first", *args)
        original = managed_work.metadata
        def changed(path, port, *, retained_original=False):
            if retained_original:
                raise RecordError("managed-target-permissions-unsupported")
            return original(path, port)
        with patch.object(managed_work, "metadata", side_effect=changed):
            with self.assertRaisesRegex(RecordError, "managed-target-permissions-unsupported"):
                service.apply("forward", *args)
            self.assertEqual(service.view("quote")["state"], "reservation")
            self.assertEqual(service.restore("back", *args)["state"], "restored")
        self.assertIsNone(self.store.head(PENDING))
        self.assertEqual(self.target.read_bytes(), b"name,amount\nalpha,1\n")

    def test_dependency_drift_before_first_rename(self):
        self.interrupt('reserved')

    def test_dependency_drift_after_evacuating_original(self):
        self.interrupt('after-evacuate')

    def test_dependency_drift_after_install_and_lost_restore_reply(self):
        self.interrupt('after-install', restore_cut='after-evacuate')

    def test_unsupported_workspace_refused_before_conversion(self):
        (self.root / '.gitattributes').write_text('*.txt text\n')
        with self.assertRaisesRegex(RecordError, 'managed-policy-unsupported'):
            self.managed.enable('enable', self.managed.notice()['receipt'], 'Enable')
        self.assertFalse(self.managed.notice()['enabled'])

    def test_later_user_edit_is_preserved_on_restore(self):
        from unittest.mock import patch
        from colvia.platforms.darwin_effects import DarwinEffects
        service, args = self.pending_fixture()
        desired = b'colleague changed the reviewed target independently'
        def lost_ack(*_):
            raise InterruptedError()
        with patch.object(DarwinEffects, 'sync', lost_ack), self.assertRaises(InterruptedError):
            service.apply('forward', *args)
        self.target.write_bytes(desired)
        with self.assertRaisesRegex(RecordError, 'effect-path-unknown'):
            service.restore('recover', *args)
        self.assertEqual(desired, self.target.read_bytes())
        self.assertEqual(service.view('quote')['state'], 'reservation')
        self.assertIsNotNone(self.store.head(PENDING))
