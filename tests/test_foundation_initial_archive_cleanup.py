"""Initial and reinstalled archive retirement through the existing cleanup journal."""
from contextlib import closing
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.updates import installation
from colvia.updates.installation import _retire_install_archive
from colvia.updates.purge_inventory import inventory
from colvia.updates.release import ReleaseUpdate
from colvia.updates.release_cleanup import ReleaseCleanup
from colvia.work import work_key
import test_foundation_uninstall as fixture_tests
from test_foundation_release_update import DownloadDouble


class InitialArchiveTests(unittest.TestCase):
    def setUp(self):
        case = self.fixture = fixture_tests.UninstallTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        self.home = case.home
        self.cleanup = ReleaseCleanup(self.home)
        self.operation = self.home.slots.selection()[1]['selected']['slot']
        self.area = self.home.root / 'operations' / self.operation
        self.archive = self.area / 'release.zip'

    def protection_state(self):
        original = ['prepared.json', 'completed.json']
        receipt = tuple(self.home.files.read(self.area / name, 4 * 1024 * 1024) for name in original)
        selection = self.home.slots.selection()[0]
        trust = self.home.files.read(self.home.root / 'trust/state.json')
        with closing(self.home.store(self.fixture.authority.project, readonly=True)) as store:
            return receipt, selection, trust, store.head(work_key('report')), store.root().ref

    def test_current_complete_archive_is_retired_and_record_removal_works(self):
        before = self.protection_state()
        size = self.archive.stat().st_size
        self.assertEqual('macos', self.home.os_name)
        install = _retire_install_archive(self.home, self.operation, {'state': 'installed'})
        self.assertEqual('installed', install['state'])
        result = install['cleanup']
        self.assertEqual(result['state'], 'release-cleanup-complete')
        self.assertEqual(result['archives'], [self.operation])
        self.assertEqual(result['slots'], [])
        self.assertEqual(result['logical_bytes'], size)
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.protection_state(), before)
        self.assertEqual(self.cleanup.after_install(self.operation)['state'], 'nothing-to-clean')
        self.assertTrue(inventory(self.home))
        view = self.fixture.removal.preview('remove-after-cleanup')
        self.assertEqual(view['state'], 'uninstall-preview')

    def test_completion_record_is_required_even_if_slot_exists(self):
        done = self.area / 'completed.json'
        raw = self.home.files.read(done, 4 * 1024 * 1024)
        self.home.files.remove(done, raw)
        result = self.cleanup.after_install(self.operation)
        self.assertEqual(result['state'], 'release-cleanup-deferred')
        self.assertTrue(self.archive.exists())
        self.assertFalse(list((self.home.root / 'operations').glob('release-cleanup-*')))

    def test_changed_archive_is_preserved(self):
        self.archive.write_bytes(self.archive.read_bytes() + b'unknown')
        result = self.cleanup.after_install(self.operation)
        self.assertEqual(result['state'], 'release-cleanup-deferred')
        self.assertTrue(self.archive.read_bytes().endswith(b'unknown'))

    def test_empty_journal_recomputes_exact_scoped_receipt(self):
        review = self.cleanup.preview(completed_operation=self.operation, archive_only=True)
        journal = self.home.root / 'operations' / ('release-cleanup-' + review['receipt'])
        self.home.files.create_directory(journal)
        self.assertEqual(self.cleanup.after_install(self.operation)['state'], 'release-cleanup-resume-required')
        result = self.cleanup.apply(review['receipt'])
        self.assertEqual(result['state'], 'release-cleanup-complete')
        self.assertFalse(self.archive.exists())

    def test_interrupted_claim_replays_only_archive(self):
        review = self.cleanup.preview(completed_operation=self.operation, archive_only=True)
        before = self.protection_state()

        def interrupt(step):
            if step == 'claimed':
                raise InterruptedError(step)

        with self.assertRaises(InterruptedError):
            self.cleanup.apply(review['receipt'], archive_operation=self.operation, checkpoint=interrupt)
        with self.assertRaisesRegex(RecordError, 'release-cleanup-resume-required'):
            self.fixture.removal.preview('remove-while-interrupted')
        result = self.cleanup.apply(review['receipt'])
        self.assertEqual(result['archives'], [self.operation])
        self.assertEqual(result['slots'], [])
        self.assertEqual(self.protection_state(), before)

    def test_reinstall_retires_just_new_archive_and_keeps_retired_slot_and_work(self):
        fixture = self.fixture
        removal = fixture.removal
        view = removal.preview('remove-first-for-reinstall')
        removal.apply(view['operation'], view['receipt'])
        binding, operation, _ = removal.prepare_reinstall()
        service = ReleaseUpdate(self.home, fixture.trust, channel='preview',
                                replacement=True, reinstall=(removal, binding))
        from colvia.updates.trust import BootstrapArchive
        original_stage = fixture.trust.stage
        local = BootstrapArchive(fixture.trust.archive, fixture.trust.target['custom']['colvia']['manifest_sha256'],
                                 '0.7.0', 1, 'preview', self.home.os_name, self.home.architecture)

        def checked_stage(*args, bootstrap, **kwargs):
            self.assertIs(bootstrap, local)
            return original_stage(*args, **kwargs)

        with patch.object(fixture.trust, 'stage', side_effect=checked_stage):
            prepared = service.prepare(operation=operation, target=fixture.config['target'], bootstrap_archive=local)
        service.apply(operation=operation, receipt=prepared['receipt'])
        removal_area = self.home.root / 'operations' / view['operation'] / 'retired'
        retained = {p.name: self.home.files.directory_identity(p) for p in removal_area.iterdir() if p.is_dir()}
        result = self.cleanup.after_install(operation)
        self.assertEqual(result['state'], 'release-cleanup-complete')
        self.assertEqual(result['archives'], [operation])
        self.assertEqual(result['slots'], [])
        self.assertFalse((self.home.root / 'operations' / operation / 'release.zip').exists())
        self.assertTrue(self.archive.exists())
        self.assertTrue(retained)
        self.assertEqual(retained, {p.name: self.home.files.directory_identity(p)
                                   for p in removal_area.iterdir() if p.is_dir()})
        with closing(self.home.store(fixture.authority.project, readonly=True)) as store:
            self.assertEqual(fixture.work_before, store.head(work_key('report')))
            self.assertEqual(fixture.root_before, store.root().ref)

    def test_later_update_cleans_new_archives_without_claiming_moved_old_slot(self):
        fixture = self.fixture
        transition = fixture.removal
        view = transition.preview('remove-before-later-update')
        transition.apply(view['operation'], view['receipt'])
        binding, reinstall, _ = transition.prepare_reinstall()
        service = ReleaseUpdate(self.home, fixture.trust, channel='preview',
                                replacement=True, reinstall=(transition, binding))
        prepared = service.prepare(operation=reinstall, target=fixture.config['target'])
        service.apply(operation=reinstall, receipt=prepared['receipt'])
        self.assertEqual(self.cleanup.after_install(reinstall)['archives'], [reinstall])

        fixture.manifest['sequence'] = 2
        package, target = fixture.archive()
        target['custom']['colvia']['sequence'] = 2
        latest = ReleaseUpdate(self.home, DownloadDouble(package, target), channel='preview')
        preview = latest.prepare(operation='later', target=fixture.config['target'])
        latest.apply(operation='later', receipt=preview['receipt'])
        result = self.cleanup.after_update('later')
        self.assertEqual(result['state'], 'release-cleanup-complete')
        self.assertEqual(result['archives'], ['later'])
        self.assertEqual(result['slots'], [])
        self.assertTrue(self.archive.exists())
        selected = self.home.slots.selection()[1]
        self.assertEqual(selected['selected']['slot'], 'later')
        self.assertEqual(selected['recovery']['slot'], reinstall)

    def test_windows_bootstrap_reports_cleanup_without_reclassifying_installation(self):
        cleanup = {'state': 'release-cleanup-resume-required', 'receipt': 'a' * 64}
        with patch.object(self.home, 'os_name', 'windows'), \
                patch.object(ReleaseCleanup, 'after_install', return_value=cleanup) as retire:
            result = _retire_install_archive(self.home, self.operation, {'state': 'installed'})
        retire.assert_called_once_with(self.operation)
        self.assertEqual(result, {'state': 'installed', 'cleanup': cleanup})


class CombinedBootstrapRouteTests(unittest.TestCase):
    def test_direct_archive_explicitly_disabled_for_winget_seed(self):
        stage = Path('/synthetic/Windows/stage/payload')
        root = Path('/synthetic/Windows/Colvia')
        manifest = {'python_version': '3.14.7', 'sqlite_version': '3.50.4'}
        files = MagicMock()
        files.read.side_effect = lambda path, *_: canonical_bytes(manifest) if path.name == 'manifest.json' else b'anchor'
        seed = SimpleNamespace(python='/synthetic/python.exe', release='0.7.0', sequence=101)
        config = {'anchor': 'trust/root.json', 'channel': 'preview', 'metadata_url': 'https://example.invalid/metadata/',
                  'target_url': 'https://example.invalid/targets/', 'target': 'colvia-windows-x64.zip'}
        home, trust = object(), object()
        verifier = object()
        for reuse in (True, False):
            with (
                self.subTest(reuse=reuse),
                patch.object(installation, 'current_platform', return_value=('windows', 'x64')),
                patch.object(installation, 'platform_files', return_value=files),
                patch.object(installation, 'present', return_value=False),
                patch.object(installation, 'verify_payload', return_value=seed),
                patch.object(installation, 'process_runtime', return_value=(seed.python, '3.14.7', '3.50.4')),
                patch.object(installation, 'configuration', return_value=config),
                patch.object(installation, 'https_fetcher'),
                patch.object(installation, 'initialize_home', return_value=(home, trust, 'first')) as initialize,
                patch.object(installation, 'FirstInstall') as first,
                patch.object(installation, '_retire_install_archive', return_value={'state': 'installed'}),
            ):
                result = installation.bootstrap(root, stage, 'a' * 64, trust_type=verifier,
                                                reuse_bootstrap_archive=reuse)
            self.assertEqual(result, {'state': 'installed'})
            self.assertIs(initialize.call_args.kwargs['trust_type'], verifier)
            candidate = first.call_args.kwargs['bootstrap_archive']
            if reuse:
                self.assertEqual(candidate.path, stage.parent / 'bundle.zip')
                self.assertEqual(candidate.manifest_sha256, 'a' * 64)
            else:
                self.assertIsNone(candidate)

    def test_reinstall_passes_only_a_direct_bootstrap_archive(self):
        root = Path('/synthetic/Colvia')
        stage = root.parent/'stage'/'runtime'
        manifest = {'python_version': '3.14.7', 'sqlite_version': '3.50.4'}
        files = MagicMock()
        files.read.side_effect = lambda path, *_: canonical_bytes(manifest) if path.name == 'manifest.json' else b'anchor'
        config = {'anchor': 'trust/root.json', 'channel': 'preview', 'metadata_url': 'https://example.invalid/metadata/',
                  'target_url': 'https://example.invalid/targets/', 'target': 'colvia.zip'}
        seed = SimpleNamespace(python='/synthetic/python.exe', release='0.7.0', sequence=101)
        complete = {'state': 'updated'}
        for reuse in (False, True):
            for resume in (False, True):
                with (
                    self.subTest(reuse=reuse, resume=resume),
                    patch.object(installation, 'current_platform', return_value=('windows', 'x64')),
                    patch.object(installation, 'platform_files', return_value=files),
                    # The uninstall marker exists. This direct bootstrap has no local-removal handoff.
                    patch.object(installation, 'present', side_effect=lambda path: path == root / 'uninstall.json'),
                    patch.object(installation, 'verify_payload', return_value=seed),
                    patch.object(installation, 'process_runtime', return_value=(seed.python, '3.14.7', '3.50.4')),
                    patch.object(installation, 'configuration', return_value=config),
                    patch('colvia.manager_entry.update_configuration', return_value=config),
                    patch.object(installation, 'ManagerHome'),
                    patch.object(installation, 'https_fetcher'),
                    patch.object(installation, 'Trust'),
                    patch('colvia.updates.uninstall.Uninstall') as uninstall,
                    patch('colvia.updates.release.ReleaseUpdate') as release,
                    patch.object(installation, '_retire_install_archive', return_value=complete) as retire,
                ):
                    uninstall.return_value.prepare_reinstall.return_value = ('binding', 'reinstall-id', resume)
                    updater = release.return_value
                    updater.prepare.return_value = {'receipt': 'receipt'}
                    updater._read.return_value = ({}, 'receipt')
                    updater.resume.return_value = updater.apply.return_value = complete
                    result = installation.bootstrap(root, stage, 'a'*64,
                        maintenance=('reinstall-resume', None, None) if resume else None,
                        reuse_bootstrap_archive=reuse, trust_type=MagicMock())
                    self.assertIs(result, complete)
                    retire.assert_called_once()
                    if resume:
                        updater.prepare.assert_not_called()
                        updater.resume.assert_called_once_with(operation='reinstall-id', receipt='receipt')
                    else:
                        self.assertEqual('reinstall-id', updater.prepare.call_args.kwargs['operation'])
                        archive = updater.prepare.call_args.kwargs.get('bootstrap_archive')
                        if not reuse:
                            self.assertIsNone(archive)
                            continue
                        self.assertIsNotNone(archive)
                        self.assertEqual(stage.parent/'bundle.zip', archive.path)
                        self.assertEqual('a'*64, archive.manifest_sha256)

    def test_completed_runtime_repair_and_resume_use_archive_cleanup(self):
        root = Path('/synthetic/Colvia')
        stage = root.parent/'stage'/'runtime'
        files = MagicMock()
        manifest = {'python_version': '3.14.7', 'sqlite_version': '3.50.4'}
        files.read.side_effect = lambda path, *_: canonical_bytes(manifest) if path.name == 'manifest.json' else b'anchor'
        config = {'anchor': 'trust/root.json', 'channel': 'preview', 'metadata_url': 'https://example.invalid/metadata/',
                  'target_url': 'https://example.invalid/targets/', 'target': 'colvia.zip'}
        seed = SimpleNamespace(python='/synthetic/python.exe', release='0.7.0', sequence=101)
        complete = {'state': 'updated'}
        for resume in (False, True):
            with (
                self.subTest(resume=resume),
                patch.object(installation, 'current_platform', return_value=('windows', 'x64')),
                patch.object(installation, 'platform_files', return_value=files),
                patch.object(installation, 'present', return_value=False),
                patch.object(installation, 'verify_payload', return_value=seed),
                patch.object(installation, 'process_runtime', return_value=(seed.python, '3.14.7', '3.50.4')),
                patch.object(installation, 'configuration', return_value=config),
                patch('colvia.manager_entry.update_configuration', return_value=config),
                patch.object(installation, 'ManagerHome') as manager,
                patch.object(installation, 'https_fetcher') as fetcher,
                patch.object(installation, 'Trust'),
                patch('colvia.updates.release.ReleaseUpdate') as release,
                patch.object(installation, '_retire_install_archive', return_value=complete) as retire,
            ):
                updater = release.return_value
                updater.prepare.return_value = {'receipt': 'review'}
                updater._read.return_value = ({'replacement': True}, 'review')
                finish = updater.resume if resume else updater.apply
                finish.side_effect = InterruptedError('repair interrupted')
                with self.assertRaisesRegex(InterruptedError, 'repair interrupted'):
                    installation.bootstrap(root, stage, 'a'*64,repair_operation='repair',repair_resume=resume)
                retire.assert_not_called()
                finish.side_effect = None
                finish.return_value = complete
                result = installation.bootstrap(root, stage, 'a'*64,repair_operation='repair',repair_resume=resume)
                self.assertIs(result, complete)
                retire.assert_called_once_with(manager.return_value, 'repair', complete)
                self.assertEqual(2, fetcher.return_value.close.call_count)
                if resume:
                    updater.prepare.assert_not_called()
                else:
                    archive = updater.prepare.call_args.kwargs.get('bootstrap_archive')
                    self.assertIsNotNone(archive)
                    self.assertEqual(stage.parent/'bundle.zip', archive.path)
                    self.assertEqual('a'*64, archive.manifest_sha256)

class MacFirstConnectionOfferTests(unittest.TestCase):
    def bootstrap(self, *, state='installed', offer=True, error=None, cleanup_error=None):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from colvia import manager_entry
        from colvia.updates import bootstrap, purge_stage

        root = Path('/synthetic/Colvia')
        stage = root.parent / ('Colvia-bootstrap-' + 'a' * 16 + '-test')
        args = ['bootstrap-install-or-update', '--management-root', str(root),
                '--bootstrap-stage', str(stage / 'runtime'), '--bootstrap-manifest-sha256', 'b' * 64,
                '--cleanup-preparation', 'a' * 64, '1:2']
        if offer:
            args.append('--offer-agent-skills')
        events = []

        def show(path):
            events.append(('offer', path))
            if error:
                raise error

        def clean(path, digest, identity):
            events.append(('clean', path, digest, identity))
            if cleanup_error:
                raise cleanup_error

        with (
            patch.object(manager_entry.sys, 'platform', 'darwin'),
            patch.object(installation, 'bootstrap', return_value={'state': state},
                         side_effect=OSError() if state == 'failed' else None),
            patch.object(bootstrap, 'offer_macos_agent_skills', side_effect=show),
            patch.object(purge_stage, 'clean_macos', side_effect=clean),
            redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()) as out,
        ):
            result = manager_entry.main(args)
        self.assertEqual(result, 2 if state == 'failed' else 0)
        wanted = [('offer', root)] if offer and state == 'installed' else []
        self.assertEqual(events, wanted + [('clean', stage, 'a' * 64, '1:2')])
        if wanted:
            self.assertRegex(out.getvalue(), '알림 권한|notifications')
        self.assertEqual(bool(err.getvalue()), bool(error or cleanup_error))

    def test_published_install_offers_before_cleanup(self):
        self.bootstrap()
        self.bootstrap(offer=False)
        self.bootstrap(state='reinstalled')
        self.bootstrap(state='failed')

    def test_guide_failure_does_not_change_installation_or_skip_cleanup(self):
        for error in (ImportError(), RecordError('native-entry-changed'), KeyboardInterrupt()):
            with self.subTest(error=type(error)):
                self.bootstrap(error=error)
        self.bootstrap(cleanup_error=OSError())
