"""Run complete removal only on isolated user-owned installation fixtures."""
from contextlib import closing
import os
import multiprocessing
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.project_setup import ProjectSetup
from colvia.ui_language import set_ui_preference, ui_scope
from colvia.updates.purge import CompleteRemoval
from colvia.updates.lease import RuntimeLease
import test_foundation_uninstall as uninstall_fixture


def run_until_checkpoint(root, receipt, stage, resume):
    from colvia.storage.files import platform_files
    with patch('colvia.updates.purge.standard_account'):
        purge = CompleteRemoval(root, platform_files(), 'macos', 'arm64', 'test-cleanup')
    def interrupt(phase):
        if phase == stage:
            os._exit(77)
    result = purge.apply(receipt, resume=resume, exclude=not resume, checkpoint=interrupt)
    if result['state'] != 'account-removed':
        raise AssertionError(result['state'])


@unittest.skipUnless(os.name=='posix' and __import__('sys').platform=='darwin', 'APFS installation fixtures')
class RemovalTests(unittest.TestCase):
    def setUp(self):
        self.fixture = uninstall_fixture.UninstallTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.home = self.fixture.home
        self.root = self.fixture.base/'second'
        self.root.mkdir()
        self.rules = self.root/'AGENTS.md'
        self.rules.write_bytes(b'User rules.\n')
        setup = ProjectSetup(self.home)
        choice = setup.preview(self.root)
        setup.start(operation='join', plan=choice['plan'], receipt=choice['receipt'], statement='Connect')
        for _ in choice['plan']['changes']:
            setup.resume('join')
        self.assertNotEqual(0, os.getuid())
        with patch('colvia.updates.purge.standard_account') as guard:
            self.purge = CompleteRemoval(self.home.root, self.home.files, 'macos', 'arm64','test-cleanup')
            guard.assert_called_once()

    def private_fixture(self):
        from types import SimpleNamespace
        from colvia.pseudonym_intake import ensure_pseudonym_store
        service = SimpleNamespace(authority=self.fixture.authority,
            current_binding=lambda: (SimpleNamespace(sha256='a'*64), SimpleNamespace(root=SimpleNamespace(path=self.fixture.project))))
        return service, ensure_pseudonym_store(service)

    def test_empty_private_store_and_mixed_use_removal(self):
        from hashlib import sha256
        from colvia.knowledge import publish_catalog
        from colvia.pseudonym_intake import request_copy
        from test_foundation_binding import P, I
        service, folder = self.private_fixture()
        self.assertEqual('purge-preview', self.purge.preview(True)['state'])
        source = self.fixture.base/'external.txt'
        source.write_bytes(b'Example only')
        saved = self.fixture.base/'saved.md'
        saved.write_bytes(b'owner copy')
        publish_catalog(self.home.root, P, I, self.home.files, {'version':1,'documents':[]}, {})
        self.assertEqual(1, self.purge.preview(True)['account_file_counts']['knowledge_profiles'])
        copy = request_copy(service, 'report', 'report.md', select=lambda *_: [str(source), {}])
        self.assertEqual('approved', copy['status'])
        grant, = [p for p in folder.iterdir() if p.is_dir()]
        restore = grant/('v4-' + 'd'*32 + '.md')
        self.home.files.create(restore, b'owner copy')
        self.home.files.create(restore.with_suffix('.sha'), sha256(restore.read_bytes()).hexdigest().encode('ascii'))
        view = self.purge.preview(True)
        self.assertGreaterEqual(view['account_file_counts']['pseudonym_files'], 7)
        self.assertIn('removal_warning',view)
        self.assertNotIn(grant.name,str(view))
        self.assertNotIn(source.name,str(view))
        self.assertTrue(restore.exists())
        restore.write_bytes(b'changed by owner')
        with self.assertRaises(RecordError):
            self.purge.apply(view['receipt'],exclude=True)
        self.assertEqual(b'changed by owner',restore.read_bytes())
        restore.write_bytes(b'owner copy')
        view = self.purge.preview(True)
        def interrupt(phase):
            if phase == 'after-db':
                raise InterruptedError
        with self.assertRaises(InterruptedError):
            self.purge.apply(view['receipt'], exclude=True, checkpoint=interrupt)
        self.assertEqual('account-removed',self.purge.apply(view['receipt'],resume=True)['state'])
        self.assertFalse(self.home.root.exists())
        self.assertFalse(self.purge.held.exists())
        self.assertEqual(b'Example only', source.read_bytes())
        self.assertEqual(b'owner copy', saved.read_bytes())
        self.assertEqual(b'User rules.\n', self.rules.read_bytes())

    def test_private_store_rejects_new_unowned_items_and_links(self):
        _, folder = self.private_fixture()
        initial = self.rules.read_bytes()
        before = self.purge.preview(True)
        extra = folder/'notes.md'
        extra.write_bytes(b'not mine')
        with self.assertRaises(RecordError):
            self.purge.apply(before['receipt'],exclude=True)
        self.assertEqual(b'not mine',extra.read_bytes())
        self.assertEqual(initial,self.rules.read_bytes())
        self.assertFalse(self.purge.journal.exists())
        extra.unlink()
        link = folder/('i-'+'a'*32+'.lock')
        link.symlink_to(self.rules)
        with self.assertRaises(RecordError):
            self.purge.preview(True)
        link.unlink()
        outside = self.fixture.base/'outside'
        outside.write_bytes(b'')
        os.link(outside,link)
        with self.assertRaises(RecordError):
            self.purge.preview(True)
        self.assertTrue(outside.exists())
        self.assertEqual(initial,self.rules.read_bytes())

    def test_private_store_empty_removal_and_bad_profile(self):
        from colvia.knowledge import profile_path
        from test_foundation_binding import P
        self.private_fixture()
        path = profile_path(self.home.root,P)
        self.home.files.create(path,b'{}')
        with self.assertRaises(RecordError):
            self.purge.preview(True)
        self.assertEqual(b'{}',path.read_bytes())
        path.unlink()
        receipt = self.purge.preview(True)['receipt']
        self.assertEqual('account-removed',self.purge.apply(receipt,exclude=True)['state'])

    def test_purge_after_export_restore_reconnect_preserves_external_backup(self):
        from colvia.backup_service import export_backup
        from colvia.cli import read_locator
        from colvia.graph import BACKUP_GRAPH
        from colvia.records import application_registry
        from colvia.restored_setup import RestoredSetup
        from colvia.restore_manager import RestoreManager

        project = read_locator(self.root,None).project
        authority = self.home.authority(project)
        scratch = self.fixture.base/'scratch'
        scratch.mkdir(mode=0o700)
        backup = self.fixture.base/'external.backup'
        export_backup(authority, destination=backup, scratch=scratch, operation='save',
                      graph_budget=BACKUP_GRAPH,registry=application_registry(),retire_audit=True)
        raw = backup.read_bytes()
        manager = RestoreManager(self.home)
        prepared = manager.prepare(operation='restore',archive=backup)
        with self.assertRaises(RecordError):
            self.purge.preview(True)
        manager.apply(operation='restore',receipt=prepared['receipt'])
        done = self.home.root/'operations/restore/restore-completed.json'
        done.unlink()
        with self.assertRaisesRegex(RecordError,'authority-binding-mismatch'):
            self.purge.preview(True)
        manager.resume(operation='restore',receipt=prepared['receipt'])
        self.assertTrue(done.is_file())
        setup = RestoredSetup(self.home)
        preview = setup.preview(project,self.root)
        setup.start(operation='rebind',plan=preview['plan'],receipt=preview['receipt'],statement='restore')
        with self.assertRaises(RecordError):
            self.purge.preview(True)
        for _ in preview['plan']['changes']:
            setup.resume('rebind')
        from colvia.codec import canonical_bytes, decode_canonical
        rebind = self.home.root/'operations/rebind/rebind.json'
        original = rebind.read_bytes()
        altered = decode_canonical(original)
        altered['statement'] = 'different operation'
        rebind.write_bytes(canonical_bytes(altered))
        with self.assertRaisesRegex(RecordError, 'purge-restore-unverified'):
            self.purge.preview(True)
        rebind.write_bytes(original)
        done.unlink()
        with self.assertRaisesRegex(RecordError,'purge-restore-unverified'):
            self.purge.preview(True)
        manager.resume(operation='restore',receipt=prepared['receipt'])
        receipt = self.purge.preview(True)['receipt']
        unknown = self.home.root/'operations/restore/backup-scratch/keep.txt'
        unknown.write_bytes(b'user bytes')
        with self.assertRaises(RecordError):
            self.purge.apply(receipt,exclude=True)
        self.assertEqual(b'user bytes',unknown.read_bytes())
        unknown.unlink()
        receipt = self.purge.preview(True)['receipt']
        self.assertEqual('account-removed',self.purge.apply(receipt,exclude=True)['state'])
        self.assertEqual(raw,backup.read_bytes())
        self.assertEqual(b'User rules.\n',self.rules.read_bytes())

    def test_purge_verifies_completed_moves_and_retired_detach(self):
        from colvia.backup_service import export_backup
        from colvia.cli import read_locator
        from colvia.codec import canonical_bytes, decode_canonical
        from colvia.graph import BACKUP_GRAPH
        from colvia.move_setup import MoveSetup
        from colvia.records import application_registry
        from colvia.restore_manager import RestoreManager
        from colvia.restored_setup import RestoredSetup

        project = read_locator(self.root, None).project
        authority = self.home.authority(project)
        backup = self.fixture.base/'external.backup'
        scratch = self.fixture.base/'scratch'
        scratch.mkdir(mode=0o700)
        export_backup(authority, destination=backup, scratch=scratch, operation='save',
                      graph_budget=BACKUP_GRAPH, registry=application_registry(), retire_audit=True)
        original_backup = backup.read_bytes()

        mover = MoveSetup(self.home)
        first = self.root.with_name('first-move')
        self.root.rename(first)
        preview = mover.preview(project, first)
        mover.start(operation='move-one', plan=preview['plan'], receipt=preview['receipt'], statement='Move once')
        setup = ProjectSetup(self.home)
        _, store, detach, changes = setup.detach_context(project, first)
        with closing(store):
            preview = detach.preview(changes)
        setup.detach_begin(operation='disconnect', project=project, root=first,
                           receipt=preview['receipt'], statement='Disconnect')
        for _ in changes:
            setup.detach_resume('disconnect')

        manager = RestoreManager(self.home)
        restored = manager.prepare(operation='restore', archive=backup)
        manager.apply(operation='restore', receipt=restored['receipt'])
        rebind = RestoredSetup(self.home)
        preview = rebind.preview(project, first)
        rebind.start(operation='rebind', plan=preview['plan'], receipt=preview['receipt'], statement='Restore')
        for _ in preview['plan']['changes']:
            rebind.resume('rebind')

        second = first.with_name('second-move')
        first.rename(second)
        preview = mover.preview(project, second)
        mover.start(operation='move-two', plan=preview['plan'], receipt=preview['receipt'], statement='Move again')

        receipt = self.home.root/'operations/move-one/move.json'
        original_receipt = receipt.read_bytes()
        modified = decode_canonical(original_receipt)
        modified['statement'] = 'Changed movement record'
        receipt.write_bytes(canonical_bytes(modified))
        with self.assertRaisesRegex(RecordError, 'connection-move-operation-conflict'):
            self.purge.preview(True)
        self.assertTrue(receipt.is_file())
        receipt.write_bytes(original_receipt)

        retired = authority.root/'effects/disconnect-0/000000.original'
        intact = retired.read_bytes()
        retired.write_bytes(intact+b'changed')
        with self.assertRaisesRegex(RecordError, 'purge-owned-file-changed'):
            self.purge.preview(True)
        self.assertEqual(intact+b'changed', retired.read_bytes())
        retired.write_bytes(intact)

        approved = self.purge.preview(True)['receipt']
        outcome = self.purge.apply(approved, exclude=True)
        self.assertEqual('account-removed', outcome['state'])
        self.assertEqual(original_backup, backup.read_bytes())
        self.assertEqual(b'User rules.\n', (second/'AGENTS.md').read_bytes())

    def test_first_preview_exclusion_and_resume_after_db(self):
        previous = self.home.root.parent/'Colvia-bootstrap-old'
        previous.mkdir()
        self.assertIn(str(previous), self.purge.preview()['retained_preparation_paths'])
        self.assertIsNone(self.purge.preview()['receipt'])
        view = self.purge.preview(True)
        self.assertEqual({'connected','excluded'}, {p['state'] for p in view['projects']})
        with self.assertRaisesRegex(RecordError, 'review-changed'):
            self.purge.apply('0'*64, exclude=True)
        def stop(phase):
            if phase == 'after-db':
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.purge.apply(view['receipt'], exclude=True, checkpoint=stop)
        self.assertTrue(self.purge.held.is_dir())
        self.assertEqual(b'User rules.\n', self.rules.read_bytes())
        self.assertFalse((self.root/'colvia').exists())
        self.home.root.mkdir(mode=0o700)
        fresh = self.home.root/'home.json'
        fresh.write_bytes(b'new installation')
        ident = fresh.stat().st_ino
        result = self.purge.apply(view['receipt'], resume=True)
        self.assertEqual('account-removed', result['state'])
        self.assertEqual(1, len(result['excluded']))
        self.assertEqual((ident,b'new installation'),(fresh.stat().st_ino,fresh.read_bytes()))
        self.assertFalse(self.purge.journal.exists())
        self.assertTrue(previous.is_dir())

    def test_approved_handoff_survives_removal_and_a_documents_only_connection(self):
        from colvia.cli import read_locator
        from colvia.workspace import LocalWorkspace
        from colvia.project_status import project_status
        from colvia.work import WorkService
        from test_foundation_project_setup import SetupFixture

        plan_file = self.root / 'PLAN.md'
        result_file = self.root / 'report.md'
        first_plan = '# Delivery project\n\nMilestone: verify receipt handling.\n'
        result = '# Receipt check\n\nConfirmed two valid receipts. Retry after service recovery.\n'
        handoff = (
            first_plan + '\nAdopted: retry three times to prevent duplicate charges.\n'
            'Previously proposed five retries. Review when charge deduplication is available.\n'
            'Verified: [two valid receipts](report.md). Still open: stopped-service recovery.\n'
            'Next: reproduce the service outage and confirm no duplicate charge.\n'
        )
        plan_file.write_text(first_plan, encoding='utf-8')
        locator = read_locator(self.root, None)
        with closing(self.home.authority(locator.project).store()) as store:
            workspace = LocalWorkspace(store, self.root, locator.workspace,
                                       locator_reader=lambda: read_locator(self.root, None))
            work = WorkService(store, workspace)
            new = work.plan(operation='handoff-plan', work='handoff', title='Receipt handoff',
                            goal='Preserve the decision and evidence', scope=['PLAN.md', 'report.md'],
                            checks=['Check local links'])
            work.approve(operation='handoff-approve', work='handoff', receipt=new['receipt'],
                         statement='Update the plan and the receipt report')
            work.start(operation='handoff-start', work='handoff')
            result_file.write_text(result, encoding='utf-8')
            review = work.submit(operation='handoff-review', work='handoff', summary='Record receipt checks',
                                 checks=[dict(name='Check local links', status='passed', detail='Read both files')])
            work.revise(operation='handoff-revise', work='handoff', receipt=review['receipt'],
                        statement='Include the first action after an outage')
            plan_file.write_text(handoff, encoding='utf-8')
            revision = work.submit(operation='handoff-final', work='handoff', summary='Record the next action',
                                   checks=[dict(name='Check local links', status='passed', detail='Read both files')])
            work.accept(operation='handoff-accept', work='handoff', receipt=revision['receipt'],
                        statement='The checked scope and follow-up are clear')
            accepted, = project_status(store, workspace, accepted=True)['items']
            self.assertEqual(2, accepted['revision'])

        preview = self.purge.preview(True)
        self.assertEqual('purge-preview', preview['state'])
        self.assertEqual('account-removed', self.purge.apply(preview['receipt'], exclude=True)['state'])
        self.assertFalse(self.home.root.exists())
        self.assertFalse((self.root / '.colvia-link.json').exists())
        self.assertEqual(handoff, plan_file.read_text(encoding='utf-8'))
        self.assertEqual(result, result_file.read_text(encoding='utf-8'))

        other = self.fixture.base / 'clean-account'
        other.mkdir()
        fresh = SetupFixture()
        fresh.manager_fixture(other)
        preview = fresh.setup.preview(self.root)
        fresh.setup.start(operation='reconnect-documents', plan=preview['plan'],
                          receipt=preview['receipt'], statement='Connect only the retained project')
        for _ in preview['plan']['changes']:
            fresh.setup.resume('reconnect-documents')
        fresh_project = preview['plan']['project']
        with closing(fresh.manager.authority(fresh_project).store(readonly=True)) as new_store:
            from colvia.work import work_key
            self.assertIsNone(new_store.head(work_key('handoff')))
        self.assertEqual(handoff, plan_file.read_text(encoding='utf-8'))
        self.assertEqual(result, result_file.read_text(encoding='utf-8'))

    def provisioned_and_regular_profiles(self):
        owned = {
            'protected-tools/codex-pinned/bin/codex.exe': b'Colvia private managed tool',
            'protected-tools/codex-pinned/ready.json': b'Colvia fixture only',
            'claude-home/.credentials.json': b'synthetic Claude credential',
            'claude-home/projects/sample/trace.jsonl': b'synthetic provider record',
            'codex-home/config.toml': b'',
            'codex-home/auth.json': b'synthetic Codex credential',
        }
        ordinary = {
            'normal-home/.claude/.credentials.json': b'independent Claude credential',
            'normal-home/.codex/auth.json': b'independent Codex credential',
            'normal-home/bin/codex.exe': b'independent Codex executable',
        }
        for parent, members in ((self.home.root, owned), (self.fixture.base, ordinary)):
            for name, raw in members.items():
                location = parent/name
                for directory in reversed(location.parents):
                    if directory.is_relative_to(parent) and not directory.exists():
                        self.home.files.create_directory(directory)
                self.home.files.create(location, raw)
        # The provider uses its normal umask inside the private Claude home.
        (self.home.root/'claude-home'/'projects').chmod(0o755)
        return owned, {self.fixture.base/name: raw for name, raw in ordinary.items()}

    def test_complete_removal_claims_only_owned_protected_tool_paths(self):
        owned, ordinary = self.provisioned_and_regular_profiles()
        with ui_scope(self.home):
            set_ui_preference('en')
        view = self.purge.preview(True)
        self.assertIn('ui-language.json', view['permanent_account_items'])
        self.assertEqual('purge-preview',view['state'])
        roots = {'protected-tools','claude-home','codex-home'}
        self.assertTrue(roots <= set(view['permanent_account_items']))
        self.assertEqual(2,view['account_file_counts']['protected_tool_files'])
        self.assertEqual(4,view['account_file_counts']['dedicated_login_files'])
        self.assertNotIn('.credentials.json',str(view))
        self.assertNotIn('auth.json',str(view))
        self.assertNotIn('normal-home',str(view))
        def stop_after_retirement(phase):
            if phase == 'retired':
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.purge.apply(view['receipt'],exclude=True,checkpoint=stop_after_retirement)
        self.assertEqual(owned['codex-home/auth.json'],(self.purge.held/'codex-home/auth.json').read_bytes())
        extra = self.purge.held/'claude-home'/'late-user-file'
        extra.write_bytes(b'late private fixture')
        with self.assertRaisesRegex(RecordError,'purge-unclaimed-account-item'):
            self.purge.apply(view['receipt'],resume=True)
        self.assertEqual(b'late private fixture',extra.read_bytes())
        extra.unlink()
        result = self.purge.apply(view['receipt'],resume=True)
        self.assertEqual('account-removed',result['state'])
        self.assertFalse(self.home.root.exists())
        self.assertFalse(self.purge.held.exists())
        for path, raw in ordinary.items():
            self.assertEqual(raw,path.read_bytes())
        self.assertEqual(b'User rules.\n',self.rules.read_bytes())

    def test_uninstall_with_records_preserves_owned_and_ordinary_profiles(self):
        owned, ordinary = self.provisioned_and_regular_profiles()
        with ui_scope(self.home):
            set_ui_preference('en')
        preference = self.home.root/'ui-language.json'
        owned[preference.name] = preference.read_bytes()
        command = self.fixture.removal
        for path in (self.rules,self.root/'CLAUDE.md'):
            path.write_bytes(path.read_bytes() + b'added after connecting\n')
        retained = {p:p.read_bytes() for p in (self.rules,self.root/'CLAUDE.md')}
        view = command.preview('keep-tools')
        self.assertFalse(any(name.split('/')[0] in {'protected-tools','claude-home','codex-home'}
                             for name in view['remove']))
        self.assertEqual('removed',command.apply('keep-tools',view['receipt'])['state'])
        for path, content in retained.items():
            self.assertEqual(path.read_bytes(),content)
        for name, raw in owned.items():
            self.assertEqual(raw,(self.home.root/name).read_bytes())
        for path, raw in ordinary.items():
            self.assertEqual(raw,path.read_bytes())
        with closing(self.fixture.authority.store(readonly=True)) as store:
            self.assertEqual(self.fixture.root_before,store.root().ref)

    def test_purge_rejects_protected_scope_changes_and_external_aliases(self):
        _, ordinary = self.provisioned_and_regular_profiles()
        view = self.purge.preview(True)
        provider = self.home.root/'codex-home'/'auth.json'
        provider.write_bytes(b'changed profile')
        with self.assertRaisesRegex(RecordError,'purge-review-changed'):
            self.purge.apply(view['receipt'],exclude=True)
        self.assertFalse(self.purge.journal.exists())
        self.assertFalse(self.purge.held.exists())
        self.assertTrue((self.root/'colvia').exists())
        self.assertEqual(b'changed profile',provider.read_bytes())
        outside = next(iter(ordinary))
        shortcut = self.home.root/'claude-home'/'alias'
        shortcut.symlink_to(outside)
        with self.assertRaisesRegex(RecordError,'symlink'):
            self.purge.preview(True)
        self.assertTrue(shortcut.is_symlink())
        shortcut.unlink()
        os.link(outside,shortcut)
        with self.assertRaisesRegex(RecordError,'initial-node-not-regular'):
            self.purge.preview(True)
        for path, raw in ordinary.items():
            self.assertEqual(raw,path.read_bytes())

    def test_record_preserving_uninstall_routes_to_manual_cleanup(self):
        ordinary = self.fixture.removal
        receipt = ordinary.preview('keep-records')['receipt']
        ordinary.apply('keep-records', receipt)
        before = (self.home.root/'uninstall.json').read_bytes()
        preview = self.purge.preview()
        self.assertEqual('records-retained-after-uninstall', preview['state'])
        self.assertIsNone(preview['receipt'])
        self.assertEqual(before, (self.home.root/'uninstall.json').read_bytes())

    def test_writer_and_unclaimed_file_stop_before_detach(self):
        view = self.purge.preview(True)
        with self.home.files.exclusion(self.home.slots.root/'runtime.lock', shared=True):
            with self.assertRaisesRegex(RecordError,'busy'):
                self.purge.apply(view['receipt'],exclude=True)
        path = self.home.root/'personal-notes'
        path.write_bytes(b'private bytes')
        with self.assertRaisesRegex(RecordError,'unclaimed-account-item'):
            self.purge.apply(view['receipt'],exclude=True)
        self.assertTrue((self.root/'colvia').exists())
        self.assertEqual(b'private bytes',path.read_bytes())

    def test_resume_from_partial_project_and_block_old_writer(self):
        view = self.purge.preview(True)
        def stop(phase):
            if phase == 'project-step':
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.purge.apply(view['receipt'],exclude=True,checkpoint=stop)
        with self.assertRaisesRegex(RecordError,'uninstall-transition-pending'):
            RuntimeLease(self.home.slots)
        self.assertEqual('account-removed',self.purge.apply(view['receipt'],resume=True)['state'])

    def test_review_fence_blocks_other_maintenance(self):
        from colvia.updates.uninstall import Uninstall, MARKER
        view = self.purge.preview(True)
        receipt = view['receipt']
        def interrupt(phase):
            if phase == 'fenced':
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.purge.apply(receipt, exclude=True, checkpoint=interrupt)
        fence = self.home.root / MARKER
        before = fence.read_bytes()
        other = Uninstall(self.home)
        for action in (lambda: other.restore('test-cleanup', receipt),
                       lambda: other.apply('test-cleanup', receipt, resume=True),
                       other.check_reinstall):
            with self.assertRaises(RecordError):
                action()
            self.assertEqual(before, fence.read_bytes())
        self.assertEqual('account-removed', self.purge.apply(receipt, resume=True)['state'])

    def test_resume_between_final_inventory_and_seal(self):
        view = self.purge.preview(True)
        def interrupt(phase):
            if phase == 'inventory-saved':
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.purge.apply(view['receipt'], exclude=True, checkpoint=interrupt)
        self.assertEqual(b'User rules.\n', self.rules.read_bytes())
        result = self.purge.apply(view['receipt'], resume=True)
        self.assertEqual('account-removed', result['state'])

    def test_process_exit_at_each_journal_boundary(self):
        # One approval, several separate processes. os._exit deliberately skips
        # Python cleanup and the platform releases the dead process's locks.
        receipt = self.purge.preview(True)['receipt']
        stages = ('publish-fence', 'fenced', 'journal-created', 'publish-approval',
                  'publish-inventory', 'publish-seal', 'publish-retirement', 'publish-completion')
        for index, stage in enumerate((*stages, None)):
            child = multiprocessing.get_context('spawn').Process(
                target=run_until_checkpoint, args=(self.home.root, receipt, stage, index > 0))
            child.start()
            child.join(45)
            if child.is_alive():
                child.kill()
                child.join()
            self.assertEqual(77 if stage else 0, child.exitcode, stage)
        self.assertEqual(b'User rules.\n', self.rules.read_bytes())
        self.assertFalse(self.home.root.exists())
        self.assertFalse(self.purge.journal.exists())
        self.assertFalse(self.purge.held.exists())
        self.assertEqual([], list(self.home.root.parent.glob('Colvia-removal-*')))

    def test_resume_requires_started_operation(self):
        receipt = self.purge.preview(True)['receipt']
        with self.assertRaisesRegex(RecordError, 'purge-operation-not-started'):
            self.purge.apply(receipt, resume=True)
        self.assertEqual(receipt, self.purge.preview(True)['receipt'])
        self.assertFalse(self.purge.journal.exists())

    def test_unknown_pending_bytes_are_preserved(self):
        from colvia.updates.purge_progress import pending_path
        receipt = self.purge.preview(True)['receipt']
        def interrupt(phase):
            if phase == 'publish-approval':
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.purge.apply(receipt, exclude=True, checkpoint=interrupt)
        path = pending_path(self.purge.journal, receipt, 'approval')
        original = path.read_bytes()
        for body in (original, b'unrelated content', b''):
            with self.subTest(same_bytes=(body == original), length=len(body)):
                # Keep the prior inode alive so its number cannot be recycled.
                path.rename(self.fixture.base/('preserved-' + str(len(body))))
                path.write_bytes(body)
                old = path.stat().st_ino
                with self.assertRaises(RecordError):
                    self.purge.apply(receipt, resume=True)
                self.assertEqual((old, body), (path.stat().st_ino, path.read_bytes()))
        self.assertTrue((self.root/'colvia').exists())

    def test_git_partial_staging_and_previously_unavailable_folder(self):
        from test_foundation_git import GitFixture
        git = GitFixture()
        git.setUp()
        self.addCleanup(git.tearDown)
        setup = ProjectSetup(self.home, git.git)
        agents, claude = git.root/'AGENTS.md', git.root/'CLAUDE.md'
        agents.write_bytes(b'original')
        claude.write_bytes(b'other\r\n')
        plan = setup.preview(git.root)
        setup.start(operation='join-git', plan=plan['plan'], receipt=plan['receipt'], statement='Connect')
        for _ in plan['plan']['changes']:
            setup.resume('join-git')
        agents.write_bytes(agents.read_bytes()+b'later\n')
        claude.write_bytes(b'added\r\n'+claude.read_bytes())
        report = git.root/'report.md'
        report.write_text('staged text')
        git.command('add','report.md')
        report.write_text('unstaged text')
        index = git.root/'.git/index'
        before = index.read_bytes()
        self.root.rename(self.fixture.base/'moved')
        with patch('colvia.updates.purge.configured_git',return_value=git.git):
            view = self.purge.preview(True)
            self.assertEqual(2,sum(p['state']=='excluded' for p in view['projects']))
            def stop(phase):
                if phase=='project-step':
                    raise InterruptedError()
            with self.assertRaises(InterruptedError):
                self.purge.apply(view['receipt'], exclude=True, checkpoint=stop)
            self.root.mkdir()
            sample = self.root/'colvia'
            sample.write_bytes(b'user replacement')
            self.purge.apply(view['receipt'],resume=True)
        self.assertEqual(b'user replacement',sample.read_bytes())
        self.assertEqual(b'original\nlater\n',agents.read_bytes())
        self.assertEqual(b'added\r\nother\r\n',claude.read_bytes())
        self.assertEqual(before,index.read_bytes())
        self.assertEqual('unstaged text',report.read_text())
        self.assertFalse((git.root/'.git/colvia/connection.json').exists())
