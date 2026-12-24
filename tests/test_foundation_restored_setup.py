from contextlib import closing, redirect_stdout
import io, json
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from colvia.codec import RecordError
from colvia.project_setup import ProjectSetup,BLOCK
from colvia.restored_setup import RestoredSetup
from colvia.restore_manager import RestoreManager
from colvia.storage.sqlite import runtime_capabilities
from colvia.backup_service import export_backup
from colvia.graph import AuditBudget
from colvia.records import application_registry
from colvia.cli import read_locator
from colvia.connection import Connections
from colvia.workspace import LocalWorkspace
from colvia.work import WorkService
import test_foundation_project_setup as setup_fixture
import test_foundation_slots as slot_fixture

class RestoredSetupTests(unittest.TestCase):
    slot=slot_fixture.SlotTests.slot
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='restored-setup-');self.base=Path(self.tmp.name);self.root=self.base/'project';self.root.mkdir()
        (self.root/'AGENTS.md').write_bytes(b'User rules\n')
        setup_fixture.SetupFixture.manager_fixture(self,self.base)
        self.home=self.manager;self.manager=self.home.slots
        caps=tuple(c for c in runtime_capabilities() if c!='foundation-v1');self.one=self.slot('one',1,extra=caps);self.manager.initialize(self.one)
        p=self.setup.preview(self.root);self.project=p['plan']['project'];self.setup.start(operation='connect',plan=p['plan'],receipt=p['receipt'],statement='적용')
        for _ in range(4):self.setup.resume('connect')
        self.authority=self.home.authority(self.project);store=self.authority.store()
        try:
            locator=read_locator(self.root,None);workspace=LocalWorkspace(store,self.root,locator.workspace,locator_reader=lambda:read_locator(self.root,None))
            service=WorkService(store,workspace);p=service.plan(operation='plan',work='report',title='보고서',goal='본문 보존',scope=['report.md'],checks=['확인'])
            service.approve(operation='approve',work='report',receipt=p['receipt'],statement='진행');service.start(operation='start',work='report')
            (self.root/'report.md').write_bytes(b'Accepted report\n');r=service.submit(operation='submit',work='report',summary='완료',checks=[dict(name='확인',status='passed',detail='본문')])
            service.accept(operation='accept',work='report',receipt=r['receipt'],statement='수락')
            self.old_root=store.root().ref
        finally:store.close()
        scratch=self.base/'scratch';scratch.mkdir();backup=self.base/'saved.export'
        export_backup(self.authority,destination=backup,scratch=scratch,operation='save',graph_budget=AuditBudget(10000,20000,32*1024**2),registry=application_registry())
        self.backup = backup
        restore=RestoreManager(self.home);p=restore.prepare(operation='restore',archive=backup);restore.apply(operation='restore',receipt=p['receipt'])
        self.rebind=RestoredSetup(self.home)
    def tearDown(self):self.tmp.cleanup()
    def finish(self,p,root):
        self.rebind.start(operation='rebind',plan=p['plan'],receipt=p['receipt'],statement='복원 연결')
        for _ in p['plan']['changes']:result=self.rebind.resume('rebind')
        self.assertEqual('connected',result['state']);locator=read_locator(root,None);store=self.authority.store()
        try:
            self.assertFalse(store.needs_rebind());self.assertEqual(locator,Connections(store).binding()[1].locator)
            service=WorkService(store,LocalWorkspace(store,root,locator.workspace,locator_reader=lambda:read_locator(root,None)))
            self.assertEqual('completed',service.view('report')['state'])
            self.assertEqual('Accepted report\n',service.result_content('report','report.md')['after']['text'])
            self.assertIsNone(service.view('report')['current_matches'])
            result=service.plan(operation='next-plan',work='next',title='다음',goal='복원 뒤 새 작업',scope=['next.md'],checks=['확인'])
            self.assertEqual('planned',result['state'])
        finally:store.close()
    def test_existing_folder_replaces_only_locator_not_report_or_user_rules(self):
        before=(self.root/'AGENTS.md').read_bytes();p=self.rebind.preview(self.project,self.root)
        self.assertEqual(['.colvia-link.json'],p['files']);self.finish(p,self.root)
        self.assertEqual(before,(self.root/'AGENTS.md').read_bytes());self.assertEqual(b'Accepted report\n',(self.root/'report.md').read_bytes())
        authority,store,service,changes=ProjectSetup(self.home).detach_context(self.project,self.root)
        try:self.assertEqual(4,len(changes))
        finally:store.close()
    def manager_command(self, *arguments):
        from colvia.manager_entry import main

        command = ['--management-root', str(self.home.root), '--runtime-slot', 'one',
                   '--runtime-manifest-sha256', self.one['manifest_sha256']]
        runtime = (str(self.home.slots.root / 'slots/one/python'), '3.14.7', '3.54.0')
        with patch('colvia.managed_entry.process_runtime', return_value=runtime), redirect_stdout(io.StringIO()) as output:
            code = main(command + list(arguments))
        return code, output.getvalue()

    def test_manager_can_resume_the_exact_accepted_work_after_disconnect_and_restore(self):
        from hashlib import sha256
        from colvia.codec import canonical_bytes, decode_canonical
        from colvia.ui_language import set_ui_preference, ui_scope

        initial = self.rebind.preview(self.project, self.root)
        self.rebind.start(operation='initial-rebind', plan=initial['plan'], receipt=initial['receipt'], statement='Reconnect')
        self.assertEqual('connected', self.rebind.resume('initial-rebind')['state'])
        code, output = self.manager_command('--json', 'detach-preview', self.project, str(self.root))
        self.assertEqual(0, code, output)
        detached, output = self.manager_command('--json', 'detach', self.project, str(self.root),
                                         '--receipt', json.loads(output)['receipt'],
                                         '--statement', 'Disconnect', '--operation', 'detach')
        self.assertEqual(0, detached, output)
        self.assertEqual('detached', json.loads(output)['state'])
        self.assertFalse((self.root / '.colvia-link.json').exists())
        self.assertEqual(b'User rules\n', (self.root / 'AGENTS.md').read_bytes())
        with self.assertRaisesRegex(RecordError, 'project-reconnect-or-move-review-required'):
            self.setup.preview(self.root)

        with ui_scope(self.home):
            set_ui_preference('en')
        code, output = self.manager_command('status')
        self.assertEqual(0, code)
        self.assertIn('Projects with records 1', output)
        code, output = self.manager_command('--json', 'status')
        self.assertEqual(0, code)
        self.assertEqual(1, json.loads(output)['projects'])

        restore = RestoreManager(self.home)
        prepared = restore.prepare(operation='restore-detached', archive=self.backup)
        self.assertEqual('restored-needs-rebind', restore.apply(operation='restore-detached',
                         receipt=prepared['receipt'])['state'])
        code, output = self.manager_command('--json', 'rebind-preview', self.project, str(self.root), '--save-plan')
        self.assertEqual(0, code, output)
        shown = json.loads(output)
        saved = Path(shown['plan_path'])
        self.assertTrue(saved.is_relative_to(self.home.root / 'operations'))
        plan = decode_canonical(saved.read_bytes())
        self.assertNotIn('plan', shown)
        self.assertEqual(shown['files'], plan['files'])
        self.assertEqual(shown['receipt'], sha256(canonical_bytes(plan['plan'])).hexdigest())
        self.assertFalse((self.root / '.colvia-link.json').exists())
        self.assertEqual(b'Accepted report\n', (self.root / 'report.md').read_bytes())
        request = ['--json', 'rebind', '--plan', str(saved), '--statement', 'Reconnect the restored project']
        code, output = self.manager_command(*request, '--receipt', '0' * 64, '--operation', 'rebind-refused')
        self.assertEqual(2, code, output)
        self.assertEqual('restore-rebind-review-changed', json.loads(output)['error'])
        self.assertFalse((self.root / '.colvia-link.json').exists())
        code, output = self.manager_command(*request, '--receipt', shown['receipt'], '--operation', 'rebind')
        self.assertEqual(0, code, output)
        self.assertEqual('connected', json.loads(output)['state'])
        self.assertFalse(saved.parent.exists())
        self.assertNotIn('preview_cleanup_pending',json.loads(output))
        code, output = self.manager_command('--json', 'rebind-resume', 'rebind')
        self.assertEqual(0, code, output)
        self.assertEqual('connected', json.loads(output)['state'])
        locator = read_locator(self.root, None)
        with closing(self.authority.store(readonly=True)) as store:
            workspace = LocalWorkspace(store, self.root, locator.workspace, locator_reader=lambda: read_locator(self.root, None))
            self.assertEqual('completed', WorkService(store, workspace).view('report')['state'])
            self.assertEqual('Accepted report\n', WorkService(store, workspace).result_content('report', 'report.md')['after']['text'])

    def test_rebind_summary_never_contains_restored_rules(self):
        from base64 import b64encode
        dst = self.base / 'new-folder'
        dst.mkdir()
        marker = b'private-restored-lines'
        for name in ('AGENTS.md','CLAUDE.md'):
            (dst / name).write_bytes(marker)
        for flags in ([], ['--save-plan']):
            code, raw = self.manager_command('--json', 'rebind-preview', self.project, str(dst), *flags)
            self.assertEqual(code, 0)
            summary = json.loads(raw)
            self.assertNotIn('plan', summary)
            self.assertNotIn(marker.decode(), raw)
            self.assertNotIn(b64encode(marker).decode()[:24], raw)
        self.assertIn(b64encode(marker)[:24], Path(summary['plan_path']).read_bytes())
        for flags in ([], ['--save-plan']):
            text_dst = self.base / ('text-saved' if flags else 'text-only')
            text_dst.mkdir()
            (text_dst / 'CLAUDE.md').write_bytes(marker)
            code, text = self.manager_command('rebind-preview', self.project, str(text_dst), *flags)
            self.assertEqual(0,code)
            self.assertIn('CLAUDE.md',text)
            self.assertNotIn(marker.decode(),text)
            self.assertNotIn(b64encode(marker).decode()[:24],text)
        invalid = self.base / 'summary.json'
        invalid.write_text(raw, encoding='utf-8')
        code, error = self.manager_command('--json', 'rebind', '--plan', str(invalid), '--receipt',
                                           summary['receipt'], '--statement', 'Test', '--operation', 'rejected')
        self.assertEqual((2,'connection-summary-not-plan'), (code,json.loads(error)['error']))
        self.assertFalse((dst / '.colvia-link.json').exists())

    def test_different_folder_never_inherits_ownership_of_a_shared_block(self):
        dst=self.base/'other';dst.mkdir()
        guide=dst/'AGENTS.md'
        before=b'Team\n\n'+BLOCK
        guide.write_bytes(before)
        p=self.rebind.preview(self.project,dst)
        for items in ('changes','entries'):
            self.assertNotIn('AGENTS.md',[row['path'] for row in p['plan'][items]])
        self.finish(p,dst)
        self.assertEqual(guide.read_bytes(),before)

    def test_new_folder_gains_owned_integration_but_not_restored_report_bytes(self):
        root=self.base/'new';root.mkdir();p=self.rebind.preview(self.project,root);self.finish(p,root)
        self.assertFalse((root/'report.md').exists());self.assertEqual(BLOCK,(root/'AGENTS.md').read_bytes())
        self.assertTrue((self.root/'report.md').exists())
    def test_extra_altered_block_is_ambiguous_even_when_recorded_block_is_intact(self):
        path = self.root / 'CLAUDE.md'
        data = path.read_bytes() + BLOCK.replace(b'Colvia',b'Other')
        path.write_bytes(data)
        with self.assertRaisesRegex(RecordError,'detach-entry-edited-or-ambiguous'):
            self.rebind.preview(self.project,self.root)
        self.assertEqual(data,path.read_bytes())

    def test_rule_change_invalidates_preview_before_binding_decision(self):
        p=self.rebind.preview(self.project,self.root);(self.root/'AGENTS.md').write_bytes((self.root/'AGENTS.md').read_bytes()+b'New rule\n')
        with self.assertRaisesRegex(RecordError,'review-changed'):
            self.rebind.start(operation='rebind',plan=p['plan'],receipt=p['receipt'],statement='복원 연결')
        store=self.authority.store()
        try:self.assertTrue(store.needs_rebind());self.assertEqual(self.old_root,store.root().ref)
        finally:store.close()

    def connect_independent(self, target):
        p = self.setup.preview(target)
        self.setup.start(operation='independent', plan=p['plan'], receipt=p['receipt'], statement='Synthetic connection')
        for _ in p['plan']['changes']:
            state = self.setup.resume('independent')
        self.assertEqual('connected', state['state'])

    def test_rebind_checks_stale_preview_and_same_root(self):
        parent = self.base / 'target'
        child = parent / 'child'
        child.mkdir(parents=True)
        p = self.rebind.preview(self.project, parent)
        self.connect_independent(child)
        for target in (child, parent):
            with self.assertRaisesRegex(RecordError, 'rebind-project-overlap'):
                self.rebind.preview(self.project, target)
        with self.assertRaisesRegex(RecordError, 'rebind-project-overlap'):
            self.rebind.start(operation='refused', plan=p['plan'], receipt=p['receipt'], statement='Synthetic rebind')
        self.assertFalse((self.home.root / 'operations/refused').exists())
        with closing(self.authority.store(readonly=True)) as store:
            self.assertTrue(store.needs_rebind())
            self.assertEqual(self.old_root, store.root().ref)

    def test_interrupted_rebind_before_binding_rechecks_and_allows_another_target(self):
        parent = self.base / 'target'
        child = parent / 'child'
        child.mkdir(parents=True)
        p = self.rebind.preview(self.project, parent)
        with patch.object(self.rebind, '_prepare', side_effect=RuntimeError('after journal')):
            with self.assertRaisesRegex(RuntimeError, 'after journal'):
                self.rebind.start(operation='interrupted', plan=p['plan'], receipt=p['receipt'], statement='Synthetic rebind')
        journal = self.home.root / 'operations/interrupted/rebind.json'
        original = journal.read_bytes()
        self.connect_independent(child)
        child_locator = (child / '.colvia-link.json').read_bytes()
        with self.assertRaisesRegex(RecordError, 'rebind-project-overlap'):
            self.rebind.resume('interrupted')
        with closing(self.authority.store(readonly=True)) as store:
            self.assertTrue(store.needs_rebind())
            self.assertEqual(self.old_root, store.root().ref)
        self.assertEqual(original, journal.read_bytes())
        self.assertEqual(child_locator, (child / '.colvia-link.json').read_bytes())
        self.assertFalse((parent / 'AGENTS.md').exists())
        alternative = self.base / 'alternative'
        alternative.mkdir()
        self.finish(self.rebind.preview(self.project, alternative), alternative)
        with self.assertRaisesRegex(RecordError, 'restore-rebind-review-changed'):
            self.rebind.resume('interrupted')
        self.assertEqual(original, journal.read_bytes())

    def test_published_rebind_without_integration_reserves_new_workspace(self):
        parent = self.base / 'target'
        child = parent / 'child'
        child.mkdir(parents=True)
        p = self.rebind.preview(self.project, parent)
        stale = self.setup.preview(child)
        from colvia.restored_setup import record
        def interrupted(kind, *args):
            if kind == 'project.integration':
                raise RuntimeError('after binding')
            return record(kind, *args)
        with patch('colvia.restored_setup.record', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'after binding'):
                self.rebind.start(operation='interrupted', plan=p['plan'], receipt=p['receipt'], statement='Synthetic rebind')
        self.assertFalse((parent / '.colvia-link.json').exists())
        with closing(self.authority.store(readonly=True)) as store:
            self.assertFalse(store.needs_rebind())
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.preview(child)
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.start(operation='refused', plan=stale['plan'], receipt=stale['receipt'],
                             statement='Synthetic connection')
        self.assertFalse((self.home.root / 'operations/refused').exists())
        for _ in p['plan']['changes']:
            result = self.rebind.resume('interrupted')
        self.assertEqual('connected', result['state'])


if __name__=='__main__':unittest.main()
