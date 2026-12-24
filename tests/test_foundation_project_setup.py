from contextlib import closing
import hashlib,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from colvia.codec import RecordError,canonical_bytes
from colvia.management import ManagerHome
from colvia.project_setup import ProjectSetup,BLOCK,LEGACY_BLOCK
from colvia.effects import PENDING
from colvia.connection import PROJECT_KEY
from test_foundation_git import GitFixture

class SetupFixture:
    def manager_fixture(self,base,git=None):
        self.manager=ManagerHome.create(base/'manager',os_name='macos',architecture='arm64')
        (self.manager.root/'bin').mkdir(mode=0o700);raw=b'Synthetic native entry; never execute'
        entry=self.manager.root/'bin/colvia';entry.write_bytes(raw);entry.chmod(0o700)
        (self.manager.root/'entry.json').write_bytes(canonical_bytes(dict(version=1,os='macos',architecture='arm64',sha256=hashlib.sha256(raw).hexdigest())))
        self.setup=ProjectSetup(self.manager,git)
    def begin(self):
        self.preview=self.setup.preview(self.root)
        self.setup.start(operation='connect',plan=self.preview['plan'],receipt=self.preview['receipt'],statement='이 폴더에 적용')
    def finish(self):
        value=None
        for _ in range(4):value=self.setup.resume('connect')
        self.assertEqual('connected',value['state']);return value

class SetupTests(SetupFixture,unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='project-setup-');self.base=Path(self.tmp.name)
        self.root=self.base/'project';self.root.mkdir();self.manager_fixture(self.base)
    def tearDown(self):self.tmp.cleanup()
    def test_empty_project_connects_locator_last_with_retained_records(self):
        self.begin();self.assertFalse((self.root/'.colvia-link.json').exists())
        for _ in range(3):self.assertEqual('pending',self.setup.resume('connect')['state'])
        self.assertFalse((self.root/'.colvia-link.json').exists())
        self.assertEqual('connected',self.setup.resume('connect')['state'])
        self.assertTrue((self.root/'.colvia-link.json').is_file())
        authority=self.manager.authority(self.preview['plan']['project']);store=authority.store()
        try:self.assertIsNone(store.head(PENDING));self.assertIsNotNone(store.head(PROJECT_KEY))
        finally:store.close()
        self.assertEqual('connected',self.setup.resume('connect')['state'])
    def test_existing_project_rules_preserved_and_not_committed(self):
        (self.root/'AGENTS.md').write_bytes(b'User rules without newline');(self.root/'report.md').write_bytes(b'Existing report')
        self.begin();self.finish()
        self.assertEqual(b'User rules without newline\n\n'+BLOCK,(self.root/'AGENTS.md').read_bytes())
        self.assertEqual(BLOCK, (self.root/'CLAUDE.md').read_bytes())
        from colvia.platforms.project_launcher import project_block
        windows = project_block(BLOCK, 'windows')
        self.assertIn(b'In an ordinary local chat', windows)
        self.assertIn(b'call it with no arguments as the first action', windows)
        self.assertLess(windows.index(b'open_project_knowledge_portal'),
                        windows.index(b'.\\colvia.cmd guide'))
        self.assertIn(b'For other tasks or if the tool is unavailable', windows)
        self.assertIn(b'.\\colvia.cmd --json project status', windows)
        self.assertIn(b'.\\colvia.cmd --json project status --accepted', windows)
        self.assertNotIn(b'ordinary list', windows)
        self.assertEqual(b'Existing report',(self.root/'report.md').read_bytes())
        self.assertFalse((self.root/'.git').exists())
    def test_plain_connection_question_respects_saved_display_language(self):
        from colvia.ui_language import set_ui_preference, ui_scope

        report = self.root / 'report.md'
        report.write_bytes(b'Existing report')
        for chosen, system, expected in (
            ('en', 'ko-KR', 'Connect this as an ordinary folder?'),
            ('ko', 'en-US', '일반 폴더로 연결할까요?'),
        ):
            with self.subTest(choice=chosen), patch('colvia.ui_language._system_name', return_value=system):
                with ui_scope(self.manager):
                    set_ui_preference(chosen)
                    plan = self.setup.preview(self.root)
                self.assertTrue(plan['git_choice_available'])
                self.assertTrue(plan['question'].startswith(expected), plan['question'])
                self.assertEqual(hashlib.sha256(canonical_bytes(plan['plan'])).hexdigest(), plan['receipt'])
                self.assertEqual((), self.manager.projects())
                self.assertFalse((self.root / '.colvia-link.json').exists())
                self.assertEqual(b'Existing report', report.read_bytes())

    def test_changed_preview_refuses_before_authority_creation(self):
        p=self.setup.preview(self.root);(self.root/'AGENTS.md').write_bytes(b'New rule')
        with self.assertRaisesRegex(RecordError,'review-changed'):
            self.setup.start(operation='connect',plan=p['plan'],receipt=p['receipt'],statement='적용')
        self.assertEqual((),self.manager.projects());self.assertFalse((self.manager.root/'operations/connect').exists())
    def test_interrupted_first_effect_can_be_observed_and_finished(self):
        self.begin()
        def interrupt(phase):
            if phase=='after-install':raise RuntimeError('synthetic interruption')
        # The port exposes effect callback names; stop after the service observes
        # an applied step to exercise commit-before-record recovery precisely.
        def after(phase):
            if phase=='applied':raise RuntimeError('synthetic interruption')
        with self.assertRaises(RuntimeError):self.setup.resume('connect',event=after)
        self.finish()
    def test_later_user_edit_stops_without_clobbering(self):
        self.begin();self.setup.resume('connect');(self.root/'CLAUDE.md').write_bytes(b'New private rules')
        with self.assertRaisesRegex(RecordError,'effect-path-unknown|files-changed'):self.setup.resume('connect')
        self.assertEqual(b'New private rules',(self.root/'CLAUDE.md').read_bytes());self.assertFalse((self.root/'.colvia-link.json').exists())
    def test_detach_reads_owned_configuration_preserves_rules_and_history(self):
        (self.root/'AGENTS.md').write_bytes(b'User rules\n');self.begin();self.finish()
        project=self.preview['plan']['project'];(self.root/'AGENTS.md').write_bytes((self.root/'AGENTS.md').read_bytes()+b'Later user rule\n')
        authority,store,service,changes=self.setup.detach_context(project,self.root)
        try:
            old=store.root().ref;integration=store.head('project:integration');self.assertIsNotNone(integration)
            preview=service.preview(changes);service.begin(operation='detach',changes=changes,receipt=preview['receipt'],statement='연결 해제')
            for _ in changes:result=service.advance('detach')
            self.assertEqual('detached',result['state']);self.assertIsNone(store.head(PROJECT_KEY));self.assertIsNotNone(store.load(old))
            self.assertIsNotNone(store.load(integration));self.assertFalse((self.root/'colvia').exists())
            self.assertEqual(b'User rules\nLater user rule\n',(self.root/'AGENTS.md').read_bytes())
            self.assertFalse((self.root/'CLAUDE.md').exists());self.assertFalse((self.root/'.colvia-link.json').exists())
        finally:store.close()
        with self.assertRaisesRegex(RecordError,'reconnect-or-move-review-required'):self.setup.preview(self.root)

    def test_instruction_boundaries_across_platforms_and_guide_versions(self):
        from colvia.lifecycle import owned_block
        from colvia.platforms.project_launcher import project_block
        from colvia.project_setup import PORTAL_BLOCK
        for os_name in ('macos','windows'):
            for version in (LEGACY_BLOCK, PORTAL_BLOCK, BLOCK):
                block = project_block(version,os_name)
                for original in (b'',b'one',b'one\n',b'one\r\n',b'one\r',b'\xef\xbb\xbfrule'):
                    owned = (b'\n' if original and not original.endswith(b'\n') else b'') + block
                    self.assertEqual(owned_block(original+owned,owned),original)
                    for after in (b'next',b'\nnext',b'\r\nnext'):
                        sep = b'\n' if original and not original.endswith((b'\n',b'\r')) and after==b'next' else b''
                        self.assertEqual(owned_block(original+owned+after,owned),original+sep+after)
                self.assertEqual(owned_block(b'added'+block+b'later',block),b'added\nlater')
                for formatted in (block.replace(b'\n',b'\r\n'),block.rstrip(b'\n')):
                    self.assertEqual(owned_block(formatted,block),b'')
                for altered in (block+block, block.replace(b'Colvia',b'changed'),
                                block + block.replace(b'Colvia',b'changed'), b'<!-- colvia:managed:end -->\n'+block):
                    with self.assertRaisesRegex(RecordError,'detach-entry-edited-or-ambiguous'):
                        owned_block(altered, block)
                with self.assertRaisesRegex(RecordError,'detach-entry-edited-or-ambiguous'):
                    owned_block(b'one'+block,b'\n'+block)

    def test_distinct_rules_survive_edit_stale_detach_and_fresh_approval(self):
        agents, claude = self.root/'AGENTS.md', self.root/'CLAUDE.md'
        agents.write_bytes(b'\xef\xbb\xbfFirst')
        claude.write_bytes(b'Other\r\n')
        self.begin()
        self.finish()
        project = self.preview['plan']['project']
        agents.write_bytes(b'Edited\n'+agents.read_bytes()+b'Later\n')
        _,store,service,changes = self.setup.detach_context(project,self.root)
        with closing(store):
            receipt = service.preview(changes)['receipt']
        claude.write_bytes(claude.read_bytes()+b'New rule\r\n')
        before = [path.read_bytes() for path in (agents,claude)]
        with self.assertRaisesRegex(RecordError,'detach-review-changed'):
            self.setup.detach_begin(operation='stale',project=project,root=self.root,
                                    receipt=receipt,statement='Disconnect')
        self.assertEqual(before,[path.read_bytes() for path in (agents,claude)])
        _,store,service,changes = self.setup.detach_context(project,self.root)
        with closing(store):
            receipt = service.preview(changes)['receipt']
            service.begin(operation='fresh',changes=changes,receipt=receipt,statement='Disconnect')
            for _ in changes:
                result = service.advance('fresh')
        self.assertEqual(result['state'],'detached')
        self.assertEqual(agents.read_bytes(),b'Edited\n\xef\xbb\xbfFirst\nLater\n')
        self.assertEqual(claude.read_bytes(),b'Other\r\nNew rule\r\n')

    def test_strict_shared_guide_format_and_variants(self):
        from colvia.guide_blocks import recognized, suffix
        from colvia.lifecycle import owned_block
        from colvia.project_setup import PREVIOUS_BLOCK
        for block in (PREVIOUS_BLOCK, BLOCK):
            for formatted in (block,block.rstrip(),block.replace(b'\n',b'\r\n'),
                              b'  '+block.rstrip().replace(b'\n',b'\n  ')):
                self.assertTrue(recognized(formatted))
                self.assertEqual(owned_block(b'Team\n'+formatted,block),b'Team\n')
            for bad in (block*2,block.replace(b'Colvia',b'Edited'),b'bad'+block,block.rstrip()+b'extra'):
                self.assertFalse(recognized(bad))
        lead=b'\xef\xbb\xbfteam\r\n'
        for original in (b'Team',b'Team\n'):
            owned=suffix(original, BLOCK, 'windows')
            converted=(original+owned).replace(b'\n',b'\r\n')
            self.assertEqual(owned_block(converted,owned),original.replace(b'\n',b'\r\n'))
        appendix=suffix(lead,BLOCK,'windows')
        self.assertNotIn(b'\n',appendix.replace(b'\r\n',b''))
        self.assertEqual(owned_block(lead+appendix+b'after',appendix),lead+b'after')

    def test_same_size_shared_guide_change_stops_resume(self):
        guide=self.root/'AGENTS.md'
        guide.write_bytes(b'a\n'+BLOCK)
        self.begin()
        guide.write_bytes(b'b\n'+BLOCK)
        with self.assertRaisesRegex(RecordError,'connect-review-changed'):
            self.setup.resume('connect')
        self.assertFalse((self.root/'CLAUDE.md').exists())
        self.assertFalse((self.root/'colvia').exists())

    def test_instruction_aliases_are_not_followed_or_replaced(self):
        import os
        agents, claude = self.root/'AGENTS.md', self.root/'CLAUDE.md'
        agents.write_bytes(b'team')
        for link in (os.link,os.symlink):
            try:
                link(agents,claude)
            except OSError as exc:
                if link is os.symlink and getattr(exc,'winerror',None) == 1314:
                    self.skipTest('Creating a symbolic link requires a Windows privilege')
                raise
            with self.assertRaises((RecordError,OSError)):
                self.setup.preview(self.root)
            self.assertEqual(agents.read_bytes(),b'team')
            self.assertTrue(claude.samefile(agents))
            claude.unlink()

    def test_existing_connection_uses_its_recorded_guide_for_detach(self):
        original = b'User rules\n'
        (self.root/'AGENTS.md').write_bytes(original)
        with patch('colvia.project_setup.BLOCK', LEGACY_BLOCK):
            self.begin()
            self.finish()
        old_guide = original + LEGACY_BLOCK
        project = self.preview['plan']['project']
        self.assertEqual(old_guide, (self.root/'AGENTS.md').read_bytes())
        _, store, _, changes = self.setup.detach_context(project, self.root)
        try:
            by_path = {change['path']: change for change in changes}
            self.assertEqual(old_guide, by_path['AGENTS.md']['before'])
            self.assertEqual(original, by_path['AGENTS.md']['after'])
            self.assertEqual(LEGACY_BLOCK, by_path['CLAUDE.md']['before'])
            self.assertIsNone(by_path['CLAUDE.md']['after'])
            self.assertEqual(old_guide, (self.root/'AGENTS.md').read_bytes())
        finally:
            store.close()

    def test_standard_mac_launcher_pins_home_without_naming_account(self):
        import subprocess
        from colvia.platforms.project_launcher import project_launcher
        home=self.root/'Account (test)'
        manager=home/'Library/Application Support/Colvia'
        executable=manager/'bin/colvia'
        executable.parent.mkdir(parents=True)
        executable.write_bytes(b'#!/bin/sh\nprintf "%s" "$2"\n')
        executable.chmod(0o700)
        with patch.object(Path,'home',return_value=home):
            _,_,data=project_launcher(executable,manager,'macos')
        self.assertNotIn(bytes(home),data)
        script=self.root/'colvia'
        script.write_bytes(data)
        for selected in (home,str(home)+'/',self.root,''):
            result=subprocess.run(['/bin/sh',str(script),'guide'],env={'HOME':str(selected),'PATH':'/bin:/usr/bin'},
                                  capture_output=True,check=False)
            self.assertEqual(result.returncode,0 if Path(selected)==home else 1)
            self.assertEqual(result.stdout,bytes(manager) if Path(selected)==home else b'')

    def test_existing_launcher_or_binding_requires_explicit_repair(self):
        (self.root/'colvia').write_bytes(b'Existing launcher')
        with self.assertRaisesRegex(RecordError,'launcher-already-present'):self.setup.preview(self.root)
        self.assertEqual(b'Existing launcher',(self.root/'colvia').read_bytes())

    def connect(self, root, operation):
        p = self.setup.preview(root)
        self.setup.start(operation=operation, plan=p['plan'], receipt=p['receipt'], statement='Synthetic connection')
        for _ in p['plan']['changes']:
            result = self.setup.resume(operation)
        self.assertEqual('connected', result['state'])
        return p['plan']['project']

    def test_overlap_in_either_order_including_stale_apply(self):
        for index, first_parent in enumerate((True, False)):
            with self.subTest(first_parent=first_parent):
                parent = self.base / f'parent-{index}'
                child = parent / 'child'
                child.mkdir(parents=True)
                first, second = (parent, child) if first_parent else (child, parent)
                sentinel = second / 'report.md'
                sentinel.write_bytes(b'User report\n')
                stale = self.setup.preview(second)
                project = self.connect(first, f'first-{index}')
                projects = self.manager.projects()
                locator = first / '.colvia-link.json'
                initial = locator.read_bytes()
                with closing(self.manager.authority(project).store(readonly=True)) as store:
                    before = store.root().ref
                with self.assertRaisesRegex(RecordError, 'connect-project-overlap') as error:
                    self.setup.preview(second)
                self.assertEqual(str(first), error.exception.directory)
                with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
                    self.setup.start(operation='refused', plan=stale['plan'], receipt=stale['receipt'], statement='Synthetic connection')
                with closing(self.manager.authority(project).store(readonly=True)) as store:
                    self.assertEqual(before, store.root().ref)
                self.assertEqual(projects, self.manager.projects())
                self.assertFalse((self.manager.root / 'operations/refused').exists())
                self.assertEqual(initial, locator.read_bytes())
                self.assertEqual(b'User report\n', sentinel.read_bytes())

    def test_same_root_blocks_but_siblings_with_same_prefix_connect(self):
        self.connect(self.root, 'original')
        stale_root = self.base / 'project-sibling'
        stale_root.mkdir()
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.preview(self.root)
        self.connect(stale_root, 'sibling')
        self.assertEqual(2, len(self.manager.projects()))

    def test_binding_without_integration_or_locator_occupies_plain_root(self):
        child = self.root / 'child'
        child.mkdir()
        from colvia.project_setup import record
        def interrupted(kind, *args):
            if kind == 'project.integration':
                raise RuntimeError('after binding')
            return record(kind, *args)
        with patch('colvia.project_setup.record', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'after binding'):
                self.begin()
        self.assertFalse((self.root / '.colvia-link.json').exists())
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.preview(child)
        sibling = self.base / 'sibling'
        sibling.mkdir()
        self.connect(sibling, 'sibling')

    def test_pending_resume_preserves_conflict_until_other_connection_detaches(self):
        self.begin()
        child = self.root / 'child'
        child.mkdir()
        # Emulate a conflicting connection made by an earlier product build.
        with patch('colvia.project_setup.check_connection_boundary'):
            other = self.connect(child, 'older-child')
        authority = self.manager.authority(self.preview['plan']['project'])
        with closing(authority.store(readonly=True)) as store:
            before = store.root().ref
        child_locator = (child / '.colvia-link.json').read_bytes()
        with self.assertRaisesRegex(RecordError, 'connect-resume-project-overlap'):
            self.setup.resume('connect')
        with closing(authority.store(readonly=True)) as store:
            self.assertEqual(before, store.root().ref)
        self.assertFalse((self.root / 'AGENTS.md').exists())
        self.assertEqual(child_locator, (child / '.colvia-link.json').read_bytes())
        # Readback of the already completed child operation has no file effects.
        self.assertEqual('connected', self.setup.resume('older-child')['state'])
        _, store, detach, changes = self.setup.detach_context(other, child)
        try:
            p = detach.preview(changes)
        finally:
            store.close()
        self.setup.detach_begin(operation='detach-child', project=other, root=child,
                                receipt=p['receipt'], statement='Synthetic detach')
        for _ in changes:
            result = self.setup.detach_resume('detach-child')
        self.assertEqual('detached', result['state'])
        self.finish()

    def test_detached_descendant_does_not_occupy_parent(self):
        child = self.root / 'child'
        child.mkdir()
        project = self.connect(child, 'connect-child')
        _, store, detach, changes = self.setup.detach_context(project, child)
        try:
            p = detach.preview(changes)
        finally:
            store.close()
        self.setup.detach_begin(operation='detach-child', project=project, root=child,
                                receipt=p['receipt'], statement='Synthetic detach')
        for _ in changes:
            self.setup.detach_resume('detach-child')
        with self.assertRaisesRegex(RecordError, 'project-reconnect-or-move-review-required'):
            self.setup.preview(child)
        self.connect(self.root, 'connect-parent')

    def test_known_ancestor_marker_and_unverifiable_live_root_refuse(self):
        child = self.root / 'child'
        child.mkdir()
        marker = self.root / '.colvia-link.json'
        marker.write_bytes(b'unknown connection\n')
        with self.assertRaisesRegex(RecordError, 'connect-ancestor-marker') as error:
            self.setup.preview(child)
        self.assertEqual(str(self.root), error.exception.directory)
        self.assertEqual(b'unknown connection\n', marker.read_bytes())
        marker.unlink()
        self.connect(self.root, 'original')
        self.root.rename(self.base / 'moved')
        self.root.mkdir()
        (self.root / 'child').mkdir()
        with self.assertRaisesRegex(RecordError, 'connect-boundary-unavailable'):
            self.setup.preview(child)

    def test_native_identity_catches_different_unicode_spelling(self):
        root = self.base / 'caf\u00e9'
        root.mkdir()
        alternate = self.base / 'cafe\u0301'
        if not alternate.is_dir() or not root.samefile(alternate):
            self.skipTest('filesystem distinguishes Unicode spellings')
        (root / 'child').mkdir()
        self.connect(root, 'composed')
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.preview(alternate / 'child')


class GitSetupTests(SetupFixture,GitFixture,unittest.TestCase):
    def setUp(self):
        GitFixture.setUp(self);self.manager_fixture(self.home,self.git)
    def test_git_restore_uses_backed_up_registration_not_new_instance(self):
        from types import SimpleNamespace
        from colvia.backup_service import export_backup
        from colvia.graph import AuditBudget
        from colvia.records import application_registry
        from colvia.restore_manager import RestoreManager
        from colvia.restored_setup import RestoredSetup
        from colvia.storage.sqlite import runtime_capabilities
        from test_foundation_slots import SlotTests

        manager=self.manager.slots
        caps=tuple(c for c in runtime_capabilities() if c!='foundation-v1')
        manager.initialize(SlotTests.slot(SimpleNamespace(manager=manager),'one',1,extra=caps))
        self.begin()
        self.finish()
        project=self.preview['plan']['project']
        linked=self.home/'linked'
        self.command('worktree','add','-q','-b','other',str(linked))
        guides=('AGENTS.md','CLAUDE.md')
        for name in guides:
            (linked/name).write_bytes((self.root/name).read_bytes())
        scratch=self.home/'scratch'
        scratch.mkdir()
        archive=self.home/'backup.export'
        export_backup(self.manager.authority(project),destination=archive,scratch=scratch,operation='save',
                      graph_budget=AuditBudget(10000,20000,32*1024**2),registry=application_registry())
        restore=RestoreManager(self.manager)
        p=restore.prepare(operation='restore',archive=archive)
        self.assertEqual(restore.apply(operation='restore',receipt=p['receipt'])['state'],'restored-needs-rebind')
        service=RestoredSetup(self.manager,self.git)
        for target in (self.root,linked):
            plan=service.preview(project,target)['plan']
            owned={item['path'] for item in plan['entries']}
            self.assertEqual(owned.intersection(guides),set(guides) if target==self.root else set())
        selected=service.preview(project,linked)
        service.start(operation='reconnect',plan=selected['plan'],receipt=selected['receipt'],
                      statement='Synthetic reconnect')
        for _ in selected['plan']['changes']:
            result=service.resume('reconnect')
        self.assertEqual(result['state'],'connected')
        for name in guides:
            self.assertEqual((linked/name).read_bytes(),(self.root/name).read_bytes())

    def test_clone_keeps_team_instructions_after_local_disconnect(self):
        from colvia.platforms.project_launcher import project_block
        from colvia.project_setup import PREVIOUS_BLOCK
        from colvia.guide_blocks import recognized
        before = b'Team\n\n'+project_block(PREVIOUS_BLOCK,'windows').replace(b'\n',b'\r\n')
        for name in ('AGENTS.md','CLAUDE.md'):
            (self.root/name).write_bytes(before)
        self.assertTrue(recognized(before))
        self.command('add','AGENTS.md','CLAUDE.md')
        self.command('commit','-m','Shared guides')
        dst=self.home/'clone'
        self.command('clone','--quiet','--no-local',str(self.root),str(dst),root=self.home)
        guide=dst/'AGENTS.md'
        raw=guide.read_bytes()
        p=self.setup.preview(dst)
        self.assertEqual(['colvia','colvia/connection.json'],p['files'])
        guide.write_bytes(b'Edit\n'+raw)
        with self.assertRaisesRegex(RecordError,'connect-review-changed'):
            self.setup.start(operation='stale',plan=p['plan'],receipt=p['receipt'],statement='approve')
        guide.write_bytes(raw)
        self.setup.start(operation='fresh',plan=p['plan'],receipt=p['receipt'],statement='approve')
        for _ in p['files']:
            result=self.setup.resume('fresh')
        self.assertEqual(result['state'],'connected')
        _,store,svc,changes=self.setup.detach_context(p['plan']['project'],dst)
        with closing(store):
            self.assertEqual([row['path'] for row in changes],p['files'])
            svc.begin(operation='disconnect',changes=changes,receipt=svc.preview(changes)['receipt'],statement='disconnect')
            for _ in changes:
                result=svc.advance('disconnect')
        self.assertEqual(result['state'],'detached')
        self.assertEqual(guide.read_bytes(),raw)
        self.assertFalse((dst/'colvia').exists())

    def test_git_connection_only_at_root_and_no_git_commit(self):
        old=self.command('rev-parse','HEAD');(self.root/'sub').mkdir()
        with self.assertRaisesRegex(RecordError,'root-required'):self.setup.preview(self.root/'sub')
        self.begin();self.finish();self.assertEqual(old,self.command('rev-parse','HEAD'))
        self.assertTrue((self.root/'.git/colvia/connection.json').is_file());self.assertFalse((self.root/'.colvia-link.json').exists())
    def test_second_worktree_cannot_create_second_authority(self):
        self.begin();self.finish();sibling=self.home/'sibling';self.command('worktree','add','-q','-b','sibling',str(sibling))
        with self.assertRaisesRegex(RecordError,'connect-project-overlap'):self.setup.preview(sibling)
        self.assertEqual(1,len(self.manager.projects()))

    def test_unregistered_linked_workspace_cannot_share_pending_git_locator(self):
        sibling = self.home / 'linked'
        self.command('worktree', 'add', '-q', '-b', 'linked', str(sibling))
        stale = self.setup.preview(sibling)
        self.begin()
        self.assertFalse((self.root / '.git/colvia/connection.json').exists())
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.preview(sibling)
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.start(operation='refused', plan=stale['plan'], receipt=stale['receipt'],
                             statement='Synthetic connection')
        self.assertEqual(1, len(self.manager.projects()))
        self.assertFalse((self.manager.root / 'operations/refused').exists())
        self.finish()

    def test_unavailable_git_registration_reports_the_affected_root(self):
        self.begin()
        self.finish()
        self.root.rename(self.home / 'moved')
        sibling = self.home / 'unrelated'
        sibling.mkdir()
        with self.assertRaisesRegex(RecordError, 'connect-boundary-unavailable') as error:
            self.setup.preview(sibling)
        self.assertEqual(str(self.root), error.exception.directory)

    def test_registered_linked_workspace_is_an_occupied_root(self):
        from colvia.adapters.git import discover
        from colvia.binding import WorkspaceRegistration
        from colvia.connection import Connections
        import uuid

        self.begin()
        self.finish()
        container = self.home / 'container'
        container.mkdir()
        linked = container / 'linked'
        self.command('worktree', 'add', '-q', '-b', 'linked', str(linked))
        topology = discover(linked, self.git)
        authority = self.manager.authority(self.preview['plan']['project'])
        with closing(authority.store()) as store:
            connections = Connections(store)
            _, binding = connections.binding()
            connections.register(operation='linked-registration', locator=binding.locator, observed=topology,
                                 workspace=WorkspaceRegistration(str(uuid.uuid4()), topology.root, topology.gitdir),
                                 registrations=connections.registrations(topology),
                                 verify_topology=lambda: discover(linked, self.git))
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap') as error:
            self.setup.preview(container)
        self.assertEqual(str(linked), error.exception.directory)

    def test_published_git_binding_before_integration_is_visible(self):
        from colvia.project_setup import record
        def interrupted(kind, *args):
            if kind == 'project.integration':
                raise RuntimeError('after binding')
            return record(kind, *args)
        with patch('colvia.project_setup.record', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'after binding'):
                self.begin()
        self.assertFalse((self.root / '.git/colvia/connection.json').exists())
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap') as error:
            self.setup.preview(self.home)
        self.assertEqual(str(self.root), error.exception.directory)


if __name__=='__main__':unittest.main()
