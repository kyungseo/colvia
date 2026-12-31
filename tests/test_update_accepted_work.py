"""Managed 0.7.0 project across an interrupted update.

Use real records and disk state, inert binaries and the existing download double.
The live signed installer and the target platform are separate qualifications.
"""
import hashlib
import unittest
from contextlib import closing
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes
from colvia.managed_entry import ManagedEntry
from colvia.manager_entry import parser, run
from colvia.project_setup import ProjectSetup
from colvia.storage.sqlite import runtime_capabilities
from colvia.updates.completion import HIGHLIGHTS_PATH, package_highlights
from colvia.updates.release import ReleaseUpdate
from colvia.work import WorkService, work_key
import test_foundation_installation as installation
from test_foundation_release_update import DownloadDouble


class AcceptedWorkUpdateTests(unittest.TestCase):
    archive = installation.InstallationTests.archive
    install = installation.InstallationTests.install
    tearDown = installation.InstallationTests.tearDown

    def bundle(self, release, sequence):
        capabilities = sorted(set(runtime_capabilities()) | {'foundation-v1'})
        self.content['bin/colvia'] = b'inert entry ' + release.encode()
        self.content[HIGHLIGHTS_PATH] = canonical_bytes(package_highlights(release, 'macos', 'arm64'))
        self.manifest.update(release=release, sequence=sequence, read_capabilities=capabilities,
                             write_capabilities=capabilities, inventory=[
            dict(path=name, kind='regular', mode='100755' if name.startswith('bin/') else '100644',
                 size=len(body), sha256=hashlib.sha256(body).hexdigest())
            for name, body in sorted(self.content.items()) if name != 'manifest.json'
        ])
        archive, target = self.archive()
        target['custom']['colvia'].update(release=release, sequence=sequence)
        return DownloadDouble(archive, target)

    def entry(self):
        selected = self.manager.selection()[1]['selected']
        runtime = self.manager.root / 'slots' / selected['slot'] / 'bin/python'
        with patch('colvia.managed_entry.process_runtime', return_value=(str(runtime), '3.14.7', '3.54.0')):
            return ManagedEntry(self.home.root, pointer=selected)

    def complete(self, name):
        _, store, workspace = self.entry().workspace(self.project, readonly=False)
        with closing(store):
            work = WorkService(store, workspace)
            path = name + '.md'
            plan = work.plan(operation=name+'-plan', work=name, title=name, goal='Write a note',
                             scope=[path], checks=['text'])
            work.approve(operation=name+'-approve', work=name, receipt=plan['receipt'], statement='Proceed')
            work.start(operation=name+'-start', work=name)
            (self.project / path).write_bytes((name + '\n').encode())
            review = work.submit(operation=name+'-submit', work=name, summary='Wrote the note',
                                 checks=[dict(name='text', status='passed', detail='Read back')])
            result = work.accept(operation=name+'-accept', work=name, receipt=review['receipt'], statement='Accept')
            self.assertEqual('completed', result['state'])
            return store.head(work_key(name))

    def setUp(self):
        installation.InstallationTests.setUp(self)
        self.trust = self.bundle('0.7.0', 208)
        self.install()
        settings = {key: self.config[key] for key in ('version', 'channel', 'metadata_url', 'target_url', 'target')}
        self.home.files.create(self.home.root / 'updates.json', canonical_bytes(settings))
        self.project = self.base / 'notes'
        self.project.mkdir()
        setup = ProjectSetup(self.home)
        plan = setup.preview(self.project)
        setup.start(operation='connect', plan=plan['plan'], receipt=plan['receipt'], statement='Connect')
        for _ in range(4):
            result = setup.resume('connect')
            if result['state'] == 'connected':
                break
        self.assertEqual('connected', result['state'])
        self.old = self.manager.selection()[1]['selected']
        self.head = self.complete('before')
        self.saved = {path: path.read_bytes() for path in (self.home.root/'updates.json',
                      self.project/'.colvia-link.json', self.project/'AGENTS.md', self.project/'CLAUDE.md',
                      self.project/'colvia', self.project/'before.md')}
        self.trust = self.bundle('0.7.1', 209)

    def manage(self, *args):
        with patch('colvia.manager_entry.https_fetcher'), patch('colvia.manager_entry.Trust', return_value=self.trust):
            return run(parser(bound=True).parse_args(list(args)), self.entry())

    def interrupt(self, stop_at):
        def stop(phase):
            if phase == stop_at:
                raise InterruptedError(phase)
        service = ReleaseUpdate(self.home, self.trust, channel='preview')
        preview = service.prepare(operation='upgrade', target=self.config['target'])
        with self.assertRaisesRegex(InterruptedError, stop_at):
            service.apply(operation='upgrade', receipt=preview['receipt'], checkpoint=stop)
        status = self.manage('update-status', 'upgrade')
        self.assertEqual(('prepared', False, preview['receipt']),
                         (status['state'], status['selected'], status['receipt']))
        self.assertEqual(self.old, self.manager.selection()[1]['selected'])
        return ('upgrade', '--receipt', status['receipt'])

    def verify_project(self):
        self.assertEqual(self.saved, {path: path.read_bytes() for path in self.saved})
        _, store, workspace = self.entry().workspace(self.project, readonly=True)
        with closing(store):
            self.assertEqual(self.head, store.head(work_key('before')))
            self.assertEqual('completed', WorkService(store, workspace).view('before')['state'])

    def test_resume_then_accept_next_work_without_fetching_again(self):
        args = self.interrupt('backed-up')
        with self.assertRaisesRegex(RecordError, 'review-changed'):
            self.manage('update-resume', *args[:-1], '0'*64)
        self.assertEqual(self.old, self.manager.selection()[1]['selected'])
        self.assertEqual('updated', self.manage('update-resume', *args)['state'])
        status = self.manage('update-status', 'upgrade')
        self.assertEqual('updated', status['state'])
        self.assertEqual({'release': '0.7.1', 'sequence': 209}, status['completion']['installed'])
        self.assertEqual(self.old, self.manager.selection()[1]['recovery'])
        self.assertEqual(1, self.trust.downloads)
        self.verify_project()
        self.complete('after')
        self.verify_project()
        self.assertEqual(b'after\n', (self.project / 'after.md').read_bytes())

    def test_interrupted_update_can_return_to_previous_release(self):
        args = self.interrupt('native-entry-after-install')
        preview = self.manage('update-rollback-preview', *args)
        result = self.manage('update-rollback', *args, '--rollback-receipt', preview['rollback_receipt'])
        self.assertEqual('rolled-back', result['state'])
        self.assertEqual(self.old, self.manager.selection()[1]['selected'])
        self.assertEqual('0.7.0', self.manage('status')['release'])
        self.verify_project()
        with self.assertRaisesRegex(RecordError, 'rollback-started'):
            self.manage('update-resume', *args)
