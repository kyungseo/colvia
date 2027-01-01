"""macOS APFS source fixtures; native binaries are inert bytes, never launched."""
import hashlib,unittest
from colvia.codec import RecordError
from colvia.updates.release import ReleaseUpdate
from test_foundation_installation import InstallationTests
from test_foundation_release_update import DownloadDouble

class UpdateSummaryTests(unittest.TestCase):
    def test_071_bilingual_highlights_stay_with_the_selected_platform(self):
        from colvia.codec import canonical_bytes
        from colvia.updates.completion import package_highlights
        for system, arch in (('macos', 'arm64'), ('windows', 'arm64'), ('windows', 'x64')):
            with self.subTest(system=system, architecture=arch):
                result = package_highlights('0.7.1', system, arch)
                self.assertEqual((result['release'], result['os'], result['architecture']), ('0.7.1', system, arch))
                self.assertLessEqual(len(canonical_bytes(result)), 8192)
                messages = result['highlights']
                self.assertEqual(set(messages), {'ko', 'en'})
                for language, label in [('ko', '가림 추천'), ('en', 'Suggested masks')]:
                    lines = messages[language]
                    self.assertEqual(len(lines), 3)
                    self.assertTrue(all(0 < len(line) <= 240 for line in lines))
                    self.assertIn(label, lines[1])
                    self.assertEqual(any('Mac' in line for line in lines), system == 'macos')
                    self.assertEqual(any('Windows' in line for line in lines), system == 'windows')
                    self.assertIn('Claude Code', lines[2])
                    if system == 'windows':
                        change = {
                            'ko': ('0.7.0', '일반 Work', '수락 전에', '직접 편집', '원본', '편집 전에 보호 Work'),
                            'en': ('0.7.0', 'ordinary Work', 'directly before you accept',
                                   'originals', 'protected Work before editing'),
                        }
                        for part in change[language]:
                            self.assertIn(part, lines[0])
                        self.assertIn('가명 사본' if language == 'ko' else 'pseudonymized copies', lines[2])
                        self.assertIn('Pro', lines[2])
                        self.assertIn('Max', lines[2])
        self.assertIsNone(package_highlights('0.7.3', 'windows', 'arm64'))

    def test_bridge_explains_the_second_update_check(self):
        from colvia.updates.completion import package_highlights
        for system, arch in (('macos', 'arm64'), ('windows', 'arm64'), ('windows', 'x64')):
            result = package_highlights('0.7.2', system, arch)['highlights']
            self.assertIn('한 번 더 확인', result['ko'][1])
            self.assertIn('check for updates again', result['en'][1])
            self.assertIn('signed', result['en'][0])
            self.assertIn('서명', result['ko'][0])


class NativeEntryTests(unittest.TestCase):
    setUp=InstallationTests.setUp
    tearDown=InstallationTests.tearDown
    archive=InstallationTests.archive
    slot=InstallationTests.slot
    install=InstallationTests.install
    def update_fixture(self):
        self.install();self.original=self.content['bin/colvia'];self.content['bin/colvia']=b'new inert v1 native entry'
        self.manifest['sequence']=2
        self.manifest['inventory']=[dict(path=p,kind='regular',mode='100755' if p.startswith('bin/') else '100644',size=len(b),
            sha256=hashlib.sha256(b).hexdigest()) for p,b in sorted(self.content.items()) if p!='manifest.json']
        archive,target=self.archive();target['path']=self.config['target'];target['custom']['colvia']['sequence']=2
        self.trust=DownloadDouble(archive,target);self.updater=ReleaseUpdate(self.home,self.trust,channel='preview')
        self.preview=self.updater.prepare(operation='update',target='release.zip');self.before=self.manager.selection()[0]
    def apply(self,**kwargs):return self.updater.apply(operation='update',receipt=self.preview['receipt'],**kwargs)
    def resume(self,**kwargs):return self.updater.resume(operation='update',receipt=self.preview['receipt'],**kwargs)
    def test_064_project_opens_the_new_session_guide_and_existing_work_after_update(self):
        self.check_updated_guides(change_before_resume=False)

    def test_064_changed_project_requires_another_backup_before_guide_update(self):
        self.check_updated_guides(change_before_resume=True)

    def check_updated_guides(self, *, change_before_resume):
        from contextlib import closing, redirect_stdout
        from io import StringIO
        import json
        from pathlib import Path
        from unittest.mock import patch
        from colvia.cli import main
        from colvia.codec import canonical_bytes
        from colvia.updates.completion import HIGHLIGHTS_PATH, package_highlights
        from colvia.updates.release import inspect_release
        from colvia.managed_entry import ManagedEntry
        from colvia.project_setup import LEGACY_BLOCK, ProjectSetup
        from colvia.storage.sqlite import runtime_capabilities
        from colvia.work import WorkService

        def bundled_release(version, sequence):
            capabilities = sorted(set(runtime_capabilities()) | {'foundation-v1'})
            self.manifest.update(release=version, sequence=sequence, read_capabilities=capabilities,
                                 write_capabilities=capabilities)
            self.manifest['inventory'] = [
                dict(path=path, kind='regular', mode='100755' if path.startswith('bin/') else '100644',
                     size=len(data), sha256=hashlib.sha256(data).hexdigest())
                for path, data in sorted(self.content.items()) if path != 'manifest.json'
            ]
            archive, target = self.archive()
            target['custom']['colvia'].update(release=version, sequence=sequence)
            return DownloadDouble(archive, target)

        def entry():
            selected = self.manager.selection()[1]['selected']
            runtime = (str(self.manager.root/'slots'/selected['slot']/'bin/python'), '3.14.7', '3.54.0')
            with patch('colvia.managed_entry.process_runtime', return_value=runtime):
                return ManagedEntry(self.home.root, pointer=selected)

        self.trust=bundled_release('0.6.4',12)
        self.install()
        project=self.base/'project'
        project.mkdir()
        rules = {project/'AGENTS.md': b'Existing A', project/'CLAUDE.md': b'Existing B\r\n'}
        for path, data in rules.items():
            path.write_bytes(data)
        setup=ProjectSetup(self.home)
        with patch('colvia.project_setup.BLOCK',LEGACY_BLOCK):
            preview=setup.preview(project)
            setup.start(operation='connect',plan=preview['plan'],receipt=preview['receipt'],statement='Connect')
            for _ in range(4):
                connected=setup.resume('connect')
        self.assertEqual('connected',connected['state'])
        from colvia.platforms.project_launcher import project_block
        expected = project_block(LEGACY_BLOCK, self.home.os_name)
        for path, data in rules.items():
            self.assertEqual(path.read_bytes(), data + (b'' if data.endswith(b'\n') else b'\n') + expected)
            path.write_bytes(path.read_bytes()+b'Local edit\n')
        def snapshot():
            return {path:(path.read_bytes(),path.stat().st_ino,path.stat().st_mtime_ns) for path in rules}
        old_instructions = snapshot()
        old_locator=(project/'.colvia-link.json').read_bytes()
        _,store,workspace=entry().workspace(project,readonly=False)
        with closing(store):
            work=WorkService(store,workspace)
            planned=work.plan(operation='p',work='fixture',title='Synthetic question',goal='Check later',
                              scope=['notes.md'],checks=['Review notes'])
            work.approve(operation='a',work='fixture',receipt=planned['receipt'],statement='Approved')
            work.start(operation='s',work='fixture')

        self.content['adapters/colvia-work/SKILL.md']=(Path(__file__).resolve().parents[1]/
                                                       'adapters/foundation-work/SKILL.md').read_bytes()
        self.content['adapters/colvia-work/git.md'] = (Path(__file__).resolve().parents[1] /
                                                      'adapters/foundation-work/git.md').read_bytes()
        notes = package_highlights('0.7.0', 'macos', 'arm64')
        self.content[HIGHLIGHTS_PATH] = canonical_bytes(notes)
        self.content['adapters/colvia-work/management.md'] = (Path(__file__).resolve().parents[1] /
                                                               'adapters/foundation-work/management.md').read_bytes()
        self.trust=bundled_release('0.7.0',13)
        service=ReleaseUpdate(self.home,self.trust,channel='preview')
        plan=service.prepare(operation='existing-update',target='release.zip')
        self.assertNotIn('completion', inspect_release(self.home, 'existing-update'))
        def interrupt(phase):
            if phase == 'backed-up':
                raise RuntimeError('synthetic interruption before activation')

        with self.assertRaisesRegex(RuntimeError,'synthetic interruption before activation'):
            service.apply(operation='existing-update',receipt=plan['receipt'],checkpoint=interrupt)
        self.assertEqual(snapshot(),old_instructions)
        if change_before_resume:
            path = project / 'CLAUDE.md'
            path.write_bytes(b'Updated while paused\r\n' + path.read_bytes())
            old_instructions = snapshot()
        backups_root = self.home.root/'backups'
        backup, = backups_root.iterdir()
        original, = backup.glob('*.colvia-export')
        original_digest = hashlib.sha256(original.read_bytes()).digest()
        if change_before_resume:
            _, store, workspace = entry().workspace(project,readonly=False)
            with closing(store):
                changed = WorkService(store,workspace).plan(operation='between',work='intervening',
                    title='New work while interrupted',goal='Keep this record',scope=['between.md'],checks=['Read'])
                self.assertTrue(changed['receipt'])
        self.assertEqual('updated',service.resume(operation='existing-update',receipt=plan['receipt'])['state'])
        _,store,workspace=entry().workspace(project,readonly=False)
        with closing(store):
            followup=WorkService(store,workspace).plan(operation='later-plan',work='next-work',
                title='New ordinary Work',goal='Continue after the update',scope=['next.md'],checks=['Review'])
            self.assertTrue(followup['receipt'])
        activations = inspect_release(self.home,'existing-update')['activations']
        self.assertEqual(hashlib.sha256(original.read_bytes()).digest(), original_digest)
        expected = ['followup-required','completed'] if change_before_resume else ['completed']
        self.assertEqual([row['state'] for row in activations],expected)
        self.assertEqual(activations[0]['operation'], backup.name)
        self.assertEqual({row['operation'] for row in activations}, {p.name for p in backups_root.iterdir()})
        if change_before_resume:
            self.assertTrue(list((backups_root/activations[1]['operation']).glob('*.colvia-export')))
        selected = self.manager.selection()[0]
        backups = sorted((self.home.root/'backups').iterdir())
        self.assertEqual('updated',service.resume(operation='existing-update',receipt=plan['receipt'])['state'])
        self.assertEqual(selected,self.manager.selection()[0])
        self.assertEqual(backups,sorted((self.home.root/'backups').iterdir()))
        self.assertEqual(snapshot(),old_instructions)
        self.assertEqual(old_locator,(project/'.colvia-link.json').read_bytes())
        self.assertEqual('first',self.manager.selection()[1]['recovery']['slot'])
        for _agent in ('Codex','Claude'):
            renewed=entry()
            self.assertIn('manage update-check',renewed.guide())
            self.assertIn('커밋하자', renewed.guide())
            self.assertIn('git-integration prepare', renewed.guide('git'))
            self.assertIn('git-integration apply', renewed.guide('git'))
            self.assertIn('guide management', renewed.guide())
            self.assertIn('manage update --expected VALUE --operation OPERATION', renewed.guide('management'))
            stdout=StringIO()
            with redirect_stdout(stdout):
                status=main(['--root',str(project),'--json','ordinary','view','fixture'],entry=renewed)
            self.assertEqual(0,status)
            self.assertEqual('active',json.loads(stdout.getvalue())['state'])
            stdout = StringIO()
            with redirect_stdout(stdout):
                status = main(['--root', str(project), '--json', 'manage', 'update-status', 'existing-update'],
                              entry=renewed)
            self.assertEqual(0, status)
            completion = json.loads(stdout.getvalue())['completion']
            self.assertEqual({'release': '0.6.4', 'sequence': 12}, completion['previous'])
            self.assertEqual({'release': '0.7.0', 'sequence': 13}, completion['installed'])
            self.assertEqual(notes['highlights'], completion['highlights'])
            self.assertIn('Search the full text', completion['highlights']['en'][-1])
            self.assertEqual('https://github.com/colvia/downloads/releases/tag/v0.7.0',
                             completion['release_notes_url'])

        for language, heading in (
            ('ko', '0.6.4 → 0.7.0 업데이트 완료'),
            ('en', '0.6.4 → 0.7.0 update complete'),
        ):
            with self.subTest(language=language):
                stdout = StringIO()
                with patch('colvia.updates.completion.ui_language', return_value=language), redirect_stdout(stdout):
                    status = main(['--root', str(project), 'manage', 'update-status', 'existing-update'], entry=entry())
                self.assertEqual(0, status)
                lines = stdout.getvalue().splitlines()
                self.assertEqual(heading, lines[0])
                self.assertEqual(['• ' + line for line in notes['highlights'][language]], lines[1:-1])
                self.assertTrue(lines[-1].endswith(completion['release_notes_url']))

        notes_file = self.manager.root / 'slots' / 'existing-update' / HIGHLIGHTS_PATH
        notes_file.write_bytes(canonical_bytes(package_highlights('0.7.0', 'windows', 'x64')))
        completed = inspect_release(self.home, 'existing-update')
        self.assertEqual('updated', completed['state'])
        self.assertEqual(completion['installed'], completed['completion']['installed'])
        self.assertEqual({}, completed['completion']['highlights'])

    def test_unpublished_preparation_area_is_preserved_and_fresh_attempt_can_complete(self):
        self.update_fixture();orphan=self.home.root/'operations/update-entry';orphan.mkdir(mode=0o700)
        (orphan/'partial').write_bytes(b'interrupted staging')
        self.apply();self.assertEqual(b'interrupted staging',(orphan/'partial').read_bytes())
        self.assertEqual('update',self.manager.selection()[1]['selected']['slot'])
        self.assertTrue(list((self.home.root/'operations').glob('update-entry-*/completed.json')))
    def test_release_status_returns_receipt_and_activation_evidence(self):
        self.update_fixture()
        from colvia.updates.release import inspect_release
        before=inspect_release(self.home,'update');self.assertEqual(self.preview['receipt'],before['receipt'])
        self.assertEqual('prepared',before['state']);self.apply()
        after=inspect_release(self.home,'update');self.assertEqual('updated',after['state']);self.assertEqual(1,len(after['activations']))
    def test_unconfirmed_activation_with_changed_records_still_requires_followup(self):
        from unittest.mock import patch
        from colvia.updates.release import inspect_release

        self.update_fixture()
        def stop(phase):
            if phase=='activated':
                raise RuntimeError('activation interrupted')
        with self.assertRaisesRegex(RuntimeError,'activation interrupted'):
            self.apply(checkpoint=stop)
        with patch.object(self.home,'requirements',return_value=(set(),set(),[{'project':'later'}])):
            with self.assertRaisesRegex(RecordError,'manager-update-followup-required'):
                inspect_release(self.home,'update')
    def test_both_aliases_updated_originals_retained_no_other_files(self):
        self.update_fixture();self.apply()
        for n in ('colvia','colvia-manage'):self.assertEqual(self.content['bin/colvia'],(self.home.root/'bin'/n).read_bytes())
        originals=list((self.home.root/'operations/update-entry').rglob('*.original'))
        self.assertEqual(2,len(originals));self.assertTrue(all(p.read_bytes()==self.original for p in originals))
        self.assertFalse((self.home.root/'native-update.json').exists());self.assertEqual('update',self.manager.selection()[1]['selected']['slot'])
    def test_partial_alias_update_requires_explicit_exact_resume(self):
        self.update_fixture()
        def stop(phase):
            if phase=='native-entry-after-evacuate':raise RuntimeError('synthetic stop')
        with self.assertRaisesRegex(RuntimeError,'synthetic stop'):self.apply(checkpoint=stop)
        self.assertEqual(self.before,self.manager.selection()[0]);self.assertTrue((self.home.root/'native-update.json').exists())
        with self.assertRaisesRegex(RecordError,'native-entry-update-pending'):self.updater.prepare(operation='other',target='release.zip')
        self.assertEqual('updated',self.resume()['state']);self.assertFalse((self.home.root/'native-update.json').exists())
        self.assertEqual(self.content['bin/colvia'],(self.home.root/'bin/colvia').read_bytes())
        self.assertTrue((self.home.root/'backups/update-activate').exists())
    def test_changed_alias_refuses_before_live_mutation(self):
        self.update_fixture();(self.home.root/'bin/colvia-manage').write_bytes(b'foreign edit')
        with self.assertRaisesRegex(RecordError,'native-entry-changed'):self.apply()
        self.assertEqual(self.before,self.manager.selection()[0]);self.assertEqual(self.original,(self.home.root/'bin/colvia').read_bytes())
    def test_post_activation_interruption_only_finishes_pending_barrier(self):
        self.update_fixture()
        def stop(phase):
            if phase=='activated':raise RuntimeError('synthetic stop')
        with self.assertRaises(RuntimeError):self.apply(checkpoint=stop)
        self.assertEqual('update',self.manager.selection()[1]['selected']['slot']);self.assertTrue((self.home.root/'native-update.json').exists())
        backups=list((self.home.root/'backups').iterdir());self.resume()
        self.assertEqual(backups,list((self.home.root/'backups').iterdir()));self.assertFalse((self.home.root/'native-update.json').exists())
    def test_expiry_during_partial_update_blocks_resume_preserves_bytes(self):
        self.update_fixture()
        def stop(phase):
            if phase=='native-entry-after-install':raise RuntimeError('synthetic stop')
        with self.assertRaises(RuntimeError):self.apply(checkpoint=stop)
        self.trust.expired=True
        with self.assertRaisesRegex(RecordError,'preparation-expired'):self.resume()
        self.assertEqual(self.before,self.manager.selection()[0]);self.assertTrue((self.home.root/'native-update.json').exists())
    def test_competing_file_at_evacuated_name_is_not_overwritten(self):
        self.update_fixture()
        def stop(phase):
            if phase=='native-entry-after-evacuate':raise RuntimeError('synthetic stop')
        with self.assertRaises(RuntimeError):self.apply(checkpoint=stop)
        (self.home.root/'bin/colvia').write_bytes(b'competing entry')
        with self.assertRaisesRegex(RecordError,'effect-path-unknown'):self.resume()
        self.assertEqual(b'competing entry',(self.home.root/'bin/colvia').read_bytes());self.assertEqual(self.before,self.manager.selection()[0])

if __name__=='__main__':unittest.main()
