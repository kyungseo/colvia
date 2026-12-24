import threading,unittest
from colvia.codec import RecordError
from colvia.storage.authority import Authority
from colvia.storage.sqlite import runtime_capabilities
from colvia.updates.lease import open_managed_store
import test_foundation_slots as slot_fixture
from test_foundation_binding import P,I
import test_foundation_installation as installation_fixture
from test_foundation_release_update import DownloadDouble

class RuntimeLeaseTests(unittest.TestCase):
    setUp=slot_fixture.SlotTests.setUp
    tearDown=slot_fixture.SlotTests.tearDown
    slot=slot_fixture.SlotTests.slot
    def managed(self):
        caps=tuple(c for c in runtime_capabilities() if c!='foundation-v1')
        self.third=self.slot('complete',3,extra=caps);self.fourth=self.slot('next',4,extra=caps)
        before,_=self.manager.selection();self.manager.activate(self.third,expected_selection=before,read_requirements=[])
        self.authority=Authority.create(self.base/'authority',project=P,instance=I,generation='initial')
        return open_managed_store(self.authority,self.manager)
    def test_old_process_cannot_read_or_write_after_runtime_switch(self):
        store=self.managed()
        try:
            store.begin_import('before','synthetic')
            raw,_=self.manager.selection();self.manager.activate(self.fourth,expected_selection=raw,read_requirements=runtime_capabilities())
            for action in (store.root,lambda:store.begin_import('after','synthetic')):
                with self.assertRaisesRegex(RecordError,'runtime-selection-changed'):action()
            fresh=open_managed_store(self.authority,self.manager)
            try:fresh.begin_import('new-runtime','synthetic');self.assertEqual(0,fresh.root().sequence)
            finally:fresh.close()
        finally:store.close()
    def test_runtime_switch_waits_for_short_inflight_transaction(self):
        store=self.managed();started=threading.Event();finished=threading.Event();errors=[]
        raw,_=self.manager.selection()
        def update():
            started.set()
            try:self.manager.activate(self.fourth,expected_selection=raw,read_requirements=runtime_capabilities())
            except BaseException as exc:errors.append(exc)
            finally:finished.set()
        try:
            with store._transaction(write=True):
                thread=threading.Thread(target=update);thread.start();self.assertTrue(started.wait(1))
                self.assertFalse(finished.wait(.08));self.assertEqual(raw,self.manager.selection()[0])
            self.assertTrue(finished.wait(3));thread.join();self.assertEqual([],errors)
            with self.assertRaisesRegex(RecordError,'runtime-selection-changed'):store.root()
        finally:store.close()
    def test_managed_reads_deduplicate_only_inner_lease_checks(self):
        from unittest.mock import patch
        store=self.managed()
        try:
            with patch.object(self.manager,'selection',wraps=self.manager.selection) as select:
                store.root()
                self.assertEqual(2,select.call_count)
                select.reset_mock()
                store.begin_import('write','synthetic')
                self.assertEqual(4,select.call_count)
        finally:store.close()

    def test_readonly_managed_store_uses_shared_lease_without_writing_authority(self):
        store=self.managed();store.close();raw,_=self.manager.selection()
        readonly=open_managed_store(self.authority,self.manager,readonly=True)
        try:
            self.assertEqual(0,readonly.root().sequence)
            with self.assertRaisesRegex(RecordError,'store-readonly'):readonly.begin_import('blocked','synthetic')
        finally:readonly.close()
        self.assertEqual(raw,self.manager.selection()[0])

    def test_nested_instances_keep_outer_shared_lease_until_run_ends(self):
        from colvia.updates.lease import RuntimeLease
        store=self.managed();outer=RuntimeLease(self.manager);other=RuntimeLease(self.manager)
        started=threading.Event();finished=threading.Event();errors=[];raw,_=self.manager.selection()
        def update():
            started.set()
            try:self.manager.activate(self.fourth,expected_selection=raw,read_requirements=runtime_capabilities())
            except BaseException as e:errors.append(e)
            finally:finished.set()
        try:
            with outer.hold():
                with outer.hold(),other.hold():
                    store.root()
                thread=threading.Thread(target=update);thread.start();self.assertTrue(started.wait(1))
                self.assertFalse(finished.wait(.08));outer.check();self.assertEqual(raw,self.manager.selection()[0])
            self.assertTrue(finished.wait(3));thread.join();self.assertEqual([],errors)
        finally:store.close()


class RuntimeUpdateLeaseTests(unittest.TestCase):
    setUp = installation_fixture.InstallationTests.setUp
    tearDown = installation_fixture.InstallationTests.tearDown
    archive = installation_fixture.InstallationTests.archive
    install = installation_fixture.InstallationTests.install

    def test_prepared_update_waits_for_active_work_and_resumes_without_another_download(self):
        import hashlib
        from colvia.updates.lease import RuntimeLease
        from colvia.updates.release import ReleaseUpdate, inspect_release

        self.install()
        entry = self.home.root / 'bin/colvia'
        old_entry = entry.read_bytes()
        before, selection = self.manager.selection()
        active = self.manager.verify(selection['selected'])
        self.content['bin/colvia'] = b'new inert v1 native entry'
        self.manifest['sequence'] = 2
        self.manifest['inventory'] = [
            dict(path=path, kind='regular', mode='100755' if path.startswith('bin/') else '100644',
                 size=len(data), sha256=hashlib.sha256(data).hexdigest())
            for path, data in sorted(self.content.items()) if path != 'manifest.json'
        ]
        archive, target = self.archive()
        target['custom']['colvia']['sequence'] = 2
        trust = DownloadDouble(archive, target)
        updater = ReleaseUpdate(self.home, trust, channel='preview')
        work = RuntimeLease(self.manager)
        operation = 'concurrent-release'
        with work.hold():
            plan = updater.prepare(operation=operation, target='release.zip')
            self.assertEqual('prepared', plan['state'])
            self.assertTrue((self.manager.root / 'slots' / operation / 'manifest.json').is_file())
            with self.assertRaisesRegex(RecordError, '^lifecycle-busy$'):
                updater.apply(operation=operation, receipt=plan['receipt'])
            status = inspect_release(self.home, operation)
            self.assertEqual('prepared', status['state'])
            self.assertFalse(status['selected'])
            self.assertFalse(status['automatic_retry'])
            self.assertEqual(plan['receipt'], status['receipt'])
            self.assertEqual([{'operation': operation+'-activate', 'state': 'not-activated'}],
                             status['activations'])
            self.assertEqual(before, self.manager.selection()[0])
            self.assertEqual(old_entry, entry.read_bytes())
            self.assertEqual(active, self.manager.verify(selection['selected']))
            self.assertFalse(any((self.home.root / 'backups').iterdir()))
            work.check()

        result = updater.resume(operation=operation, receipt=status['receipt'])
        self.assertEqual('updated', result['state'])
        self.assertEqual(1, trust.calls)
        status = inspect_release(self.home, operation)
        self.assertEqual('updated', status['state'])
        self.assertEqual('completed', status['activations'][-1]['state'])
        self.assertEqual(self.content['bin/colvia'], entry.read_bytes())
        self.assertEqual(active, self.manager.verify(self.manager.selection()[1]['recovery']))
        with self.assertRaisesRegex(RecordError, 'runtime-selection-changed'):
            work.check()
