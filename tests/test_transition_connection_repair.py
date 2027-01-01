"""Offline bootstrap repair with a retained ordinary target and a newer release."""
from shutil import copytree
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.platforms.posix import ObservationBudget, snapshot
from colvia.updates.connection_repair import bootstrap_connection_repair
from colvia.updates.trust import Trust
import test_distribution_transition as transition
import test_foundation_connection_repair as repair
from test_winget_versioned_trust import META, TARGETS, Repository


class RepairTargetTests(TestCase):
    def test_signed_stage_selects_target_and_replays_preview_offline(self):
        pending = repair.RepairTests()
        pending.setUp()
        self.addCleanup(pending.tearDown)
        root = pending.home.root
        repo = Repository('arm64')
        repo.name = 'colvia-macos-arm64.zip'
        repo.expected['descriptor']['os'] = 'macos'
        transition.remote(repo)
        config = dict(version=1, channel='preview', metadata_url=META, target_url=TARGETS,
                      target=repo.name)
        saved = canonical_bytes(config)
        (root/'updates.json').write_bytes(saved)
        stage = copytree(pending.manager.root/'slots/two', pending.base/'bootstrap')
        (stage/'installation.json').write_bytes(canonical_bytes(dict(
            config, anchor='root.json', native_entry='python')))
        (stage/'root.json').write_bytes(repo.anchor)
        manifest = decode_canonical((stage/'manifest.json').read_bytes())
        manifest['inventory'] = [e for e in snapshot(stage, ObservationBudget(100, 1024**2)).entries
                                 if e['path'] != 'manifest.json']
        files = {p.name: p.read_bytes() for p in stage.iterdir()}
        files['manifest.json'] = canonical_bytes(manifest)
        bridge = transition.offer(repo, 2, files=files)
        latest = transition.offer(repo, 3, files=files)
        repo.initialize(Trust, root/'trust')
        self.enterContext(patch('colvia.managed_entry.current_platform', return_value=('macos', 'arm64')))
        self.enterContext(patch('colvia.managed_entry.process_runtime', return_value=(
            str(stage/'python'), manifest['python_version'], manifest['sqlite_version'])))
        for pin, name in ((bridge, repo.name), (latest, 'release-' + repo.name)):
            desc = pin['descriptor']
            with self.subTest(release=desc['release']):
                (stage/'manifest.json').write_bytes(canonical_bytes(dict(
                    manifest, release=desc['release'], sequence=desc['sequence'])))
                args = dict(root=root, stage=stage, digest_value=desc['manifest_sha256'],
                            connection='connect', release_operation='repair-' + desc['release'])
                count = len(repo.downloads)
                if pin is latest:
                    # Check the foreign code while the bridge's metadata is still current.
                    old = dict(args, release_operation='repair-0.7.2')
                    with self.assertRaisesRegex(RecordError, 'connect-repair-code-target-mismatch'):
                        bootstrap_connection_repair(**old)
                with patch('colvia.updates.fetch.https_fetcher', return_value=repo):
                    prepared = bootstrap_connection_repair(**args, prepare=True)
                download = prepared['review']['download']
                self.assertEqual((download['path'], download['sha256']), (name, pin['sha256']))
                self.assertEqual(prepared['review']['target']['manifest_sha256'], desc['manifest_sha256'])
                with patch('colvia.updates.fetch.https_fetcher', side_effect=AssertionError('offline')):
                    self.assertEqual(bootstrap_connection_repair(**args), prepared)
                    if pin is latest:
                        with self.assertRaisesRegex(RecordError, 'update-preparation-stale'):
                            bootstrap_connection_repair(**old)
                self.assertEqual(len(repo.downloads), count + 1)
                self.assertEqual(pending.manager.selection()[0], pending.selection)
                self.assertEqual((root/'updates.json').read_bytes(), saved)
                self.assertEqual(list(pending.root.iterdir()), [pending.root/'AGENTS.md'])
                self.assertEqual((pending.root/'AGENTS.md').read_bytes(), b'User rules\n')
