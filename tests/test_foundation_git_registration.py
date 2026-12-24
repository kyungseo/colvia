"""Exercise registration through the manager with real synthetic Git state."""
import contextlib
import hashlib
import io
import json
import shlex
from pathlib import Path
import shutil
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.git_source import GitSource
from colvia.management import ManagerHome
from colvia.managed_entry import ManagedEntry
from colvia.manager_entry import main
from colvia.storage.sqlite import runtime_capabilities
from test_foundation_git import GitFixture
import test_foundation_slots as slot_fixture


class GitRegistrationTests(GitFixture, unittest.TestCase):
    slot = slot_fixture.SlotTests.slot

    def setUp(self):
        super().setUp()
        self.management = ManagerHome.create(self.home / 'manager', os_name='macos', architecture='arm64')
        self.manager = self.management.slots
        caps = tuple(capability for capability in runtime_capabilities() if capability != 'foundation-v1')
        selected = self.slot('one', 1, extra=caps)
        self.manager.initialize(selected)
        native = self.management.root / 'bin' / 'colvia'
        native.parent.mkdir(mode=0o700)
        native.write_bytes(b'synthetic entry')
        native.chmod(0o700)
        self.management.files.create(self.management.root / 'entry.json', canonical_bytes(dict(
            version=1, os='macos', architecture='arm64', sha256=hashlib.sha256(native.read_bytes()).hexdigest())))
        runtime = (str(self.manager.root / 'slots/one/python'), '3.14.7', '3.54.0')
        with patch('colvia.managed_entry.process_runtime', return_value=runtime):
            self.entry = ManagedEntry(self.management.root, pointer=selected)
        self.registry = self.management.root / 'tools.json'

    def manager_command(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(['--json', *map(str, arguments)], entry=self.entry)
        return code, output.getvalue()

    def preview(self, path, name='registration.json'):
        with patch('colvia.adapters.git.run', side_effect=AssertionError('preview launched Git')):
            code, raw = self.manager_command('git-register-preview', path)
        self.assertEqual(0, code, raw)
        result = decode_canonical(raw.encode())
        target = self.home / name
        target.write_bytes(raw.encode())
        return target, result['receipt']

    def apply(self, path, receipt, *extra):
        code, raw = self.manager_command('git-register', '--plan', path, '--receipt', receipt, *extra)
        return code, json.loads(raw)

    def test_registration_and_real_connection_preserve_staging(self):
        for name in ('delete.md', 'rename.md', 'lines.txt'):
            (self.root / name).write_bytes(b'baseline\n')
        self.command('add', 'delete.md', 'rename.md', 'lines.txt')
        self.command('commit', '-qm', 'Additional synthetic fixture')
        linked = self.home / 'linked'
        self.command('worktree', 'add', '-qb', 'linked', str(linked))
        self.command('config', 'core.autocrlf', 'true')
        (self.root / 'report.md').write_bytes(b'staged\n')
        self.command('add', 'report.md')
        (self.root / 'report.md').write_bytes(b'unstaged after partial staging\n')
        self.command('rm', 'delete.md')
        self.command('mv', 'rename.md', 'renamed.md')
        (self.root / 'intent.md').write_bytes(b'new body\n')
        self.command('add', '-N', 'intent.md')
        (self.root / 'lines.txt').write_bytes(b'baseline\r\n')
        (self.root / 'untracked.md').write_bytes(b'untracked\n')
        (self.root / '.git' / 'info' / 'exclude').write_text('ignored.md\n', encoding='utf-8')
        (self.root / 'ignored.md').write_bytes(b'ignored\n')
        (linked / 'report.md').write_bytes(b'linked unstaged\n')

        gitdir = self.root / '.git'

        def inventory(folder):
            return {path.relative_to(folder).as_posix(): path.read_bytes()
                    for path in folder.rglob('*') if path.is_file()}

        def state():
            return tuple((self.command('--no-optional-locks', 'rev-parse', 'HEAD', root=path),
                          self.command('--no-optional-locks', 'diff', '--cached', '--binary', root=path),
                          self.command('--no-optional-locks', 'diff', '--binary', root=path))
                         for path in (self.root, linked))

        before_project = {path: path.read_bytes() for folder in (self.root, linked)
                          for path in folder.iterdir() if path.is_file()}
        before_git = inventory(gitdir)
        before_state = state()
        code, raw = self.manager_command('connect-preview', self.root)
        failure = json.loads(raw)
        self.assertEqual((2, 'git-prerequisite-required'), (code, failure['error']))
        self.assertEqual('registration-required', failure['readiness']['git']['state'])
        self.assertTrue(all(row['state']=='unavailable' for row in failure['readiness']['profiles']))
        receipt_path, receipt = self.preview(self.git.executable)
        self.assertFalse(self.registry.exists())
        code, result = self.apply(receipt_path, 'wrong')
        self.assertEqual((2, 'git-registration-review-changed'), (code, result['error']))
        code, result = self.apply(receipt_path, receipt)
        self.assertEqual((0, 'registered'), (code, result['state']))
        self.assertEqual(self.git.sha256, result['sha256'])
        stream = io.BytesIO()
        with io.TextIOWrapper(stream, encoding='utf-8', newline='\r\n') as stdout:
            with contextlib.redirect_stdout(stdout):
                code = main(['--json', 'connect-preview', str(self.root)], entry=self.entry)
            stdout.flush()
            raw = stream.getvalue()
        self.assertEqual(0, code, raw)
        preview = json.loads(raw)
        self.assertEqual(before_git, inventory(gitdir))
        self.assertEqual(before_state, state())
        connect_path = self.home / 'connection.json'
        for bad_plan, receipt, error in (
            (b' ' + raw, 'wrong', 'noncanonical-json'),
            (raw, 'wrong', 'connection-summary-not-plan'),
        ):
            connect_path.write_bytes(bad_plan)
            code, failure = self.manager_command('connect', '--plan', connect_path, '--receipt',
                                                 receipt, '--statement', 'Connect test', '--operation', 'refused')
            self.assertEqual((2, error), (code, json.loads(failure)['error']))
        self.assertEqual(before_git, inventory(gitdir))
        self.assertEqual(before_state, state())
        self.assertEqual(before_project, {path: path.read_bytes() for folder in (self.root, linked)
                                          for path in folder.iterdir() if path.is_file()})
        self.assertFalse(self.management.projects())
        self.assertNotIn('plan',preview)
        self.assertNotIn('receipt',preview)
        code, raw = self.manager_command('connect-preview', self.root, '--save-plan')
        self.assertEqual(0, code, raw)
        preview = json.loads(raw)
        # Existing private full plans remain valid. A mismatched receipt still fails.
        connect_path.write_bytes(Path(preview['plan_path']).read_bytes())
        code, error = self.manager_command('connect', '--plan', connect_path, '--receipt',
                                           'wrong', '--statement', 'Connect test', '--operation', 'refused')
        self.assertEqual((2,'connect-review-changed'), (code,json.loads(error)['error']))
        code, raw = self.manager_command('connect', '--plan', connect_path, '--receipt',
                                         preview['receipt'], '--statement', 'Connect test', '--operation', 'connect')
        self.assertEqual((0, 'connected'), (code, json.loads(raw).get('state')), raw)
        after_git = inventory(gitdir)
        self.assertEqual({'colvia/connection.json'}, after_git.keys() - before_git.keys())
        self.assertEqual(before_git, {name: after_git[name] for name in before_git})
        self.assertEqual(before_state, state())
        after_project = {path: path.read_bytes() for folder in (self.root, linked)
                         for path in folder.iterdir() if path.is_file()}
        self.assertEqual({self.root / name for name in ('AGENTS.md', 'CLAUDE.md', 'colvia')},
                         after_project.keys() - before_project.keys())
        self.assertEqual(before_project, {path: after_project[path] for path in before_project})
        self.assertEqual(self.entry.git().topology(self.root).common, self.entry.git().topology(linked).common)
        self.assertNotEqual(self.entry.git().topology(self.root).gitdir, self.entry.git().topology(linked).gitdir)

    def test_preview_stdout_is_canonical_even_with_crlf_text_stdout(self):
        stream = io.BytesIO()
        stdout = io.TextIOWrapper(stream, encoding='utf-8', newline='\r\n')
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, main(['git-register-preview', str(self.git.executable)], entry=self.entry))
        stdout.flush()
        self.assertEqual('preview', decode_canonical(stream.getvalue())['state'])
        self.assertNotIn(b'\r', stream.getvalue())

    def test_executable_changes_are_refused_before_canary_runs(self):
        candidate = self.home / 'git-copy'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        marker = self.home / 'executed'
        candidate.write_text('#!/bin/sh\n: > ' + shlex.quote(str(marker)) + '\necho git version fake\n', encoding='utf-8')
        code, result = self.apply(plan, receipt)
        self.assertEqual((2, 'git-registration-review-changed'), (code, result['error']))
        self.assertFalse(self.registry.exists())
        self.management.files.create(self.registry, canonical_bytes(dict(
            version=1, git=dict(path=str(candidate), sha256=self.git.sha256, version=self.git.version))))
        with self.assertRaisesRegex(RecordError, 'managed-git-changed'):
            self.entry.git()
        before = self.registry.read_bytes()
        code, raw = self.manager_command('connect-preview', self.root)
        self.assertEqual(2, code)
        details = json.loads(raw)
        self.assertEqual('managed-git-changed', details['error'])
        shown = details['readiness']['git']
        self.assertEqual(('replacement-required', 'source-unverified'), (shown['state'], shown['continuity']))
        self.assertEqual(self.git.version, shown['previous']['version'])
        self.assertEqual(str(candidate), shown['observed']['path'])
        self.assertEqual(hashlib.sha256(candidate.read_bytes()).hexdigest(), shown['observed']['sha256'])
        self.assertIsNone(shown['observed']['version'])
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(2, main(['connect-preview', str(self.root)], entry=self.entry))
        self.assertIn('git-register-preview', stdout.getvalue())
        self.assertEqual(before, self.registry.read_bytes())
        self.assertFalse(marker.exists())

    def test_reservation_rechecks_registration_and_never_relaxes_old_previews(self):
        candidate = self.home / 'signed-git-test'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        with patch('colvia.git_registration.observe_git_source',
                   return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            code, outcome = self.apply(plan, receipt)
            self.assertEqual(0, code, outcome)
            registrations = [self.registry, self.management.root/'git-source.json']
            before = [p.read_bytes() for p in registrations]
            with candidate.open('ab') as program:
                program.write(b'\0')
            def preview():
                code, raw = self.manager_command('connect-preview', self.root, '--save-plan')
                self.assertEqual(0, code, raw)
                return json.loads(raw)
            def connect(envelope, operation):
                return self.manager_command('connect', '--plan', envelope['plan_path'], '--receipt',
                                            envelope['receipt'], '--statement', 'Connect fixture',
                                            '--operation', operation)
            envelope = preview()
            from colvia.project_setup import ProjectSetup
            setup = ProjectSetup(self.management, self.entry.observation_git(),runtime_lease=self.entry.lease)
            old = setup.preview(self.root)['plan']
            old.pop('observed_git')
            with self.assertRaisesRegex(RecordError, 'managed-git-changed'):
                setup._check_resume_git(old)
            with self.assertRaisesRegex(RecordError, 'connect-review-changed'):
                setup.start(operation='older',plan=old,receipt=hashlib.sha256(canonical_bytes(old)).hexdigest(),
                            statement='Connect fixture')
            self.assertFalse((self.management.root/'operations/older').exists())
            with patch.object(ProjectSetup, '_reserve_connection',side_effect=RecordError('probe-stop')):
                self.assertEqual(2, connect(envelope,'hold')[0])
            with candidate.open('ab') as program:
                program.write(b'\0')
            code, raw = self.manager_command('connect-resume','hold')
            self.assertEqual('managed-git-changed', json.loads(raw)['error'])
            self.assertEqual(before, [p.read_bytes() for p in registrations])
            self.assertFalse((self.root/'AGENTS.md').exists())
            self.assertEqual(0, self.apply(*self.preview(candidate,'replacement.json'), '--replace')[0])
            from colvia.updates.connection_repair import _RepairGit
            repair = ProjectSetup(self.management, _RepairGit(self.management), runtime_lease=self.entry.lease)
            with repair.management():
                journal = decode_canonical((self.management.root/'operations/hold/connect.json').read_bytes())
                repair._check_resume_git(journal['plan'])
            code, raw = self.manager_command('connect-resume','hold')
            self.assertEqual(0, code, raw)
            self.assertEqual('connected', json.loads(raw)['state'])

    def test_verified_replacement_connects_without_reregistering(self):
        candidate = self.home / 'signed-git-test'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        with patch('colvia.git_registration.observe_git_source',
                   return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            code, outcome = self.apply(plan, receipt)
            self.assertEqual(0, code, outcome)
            registrations = [self.registry, self.management.root/'git-source.json']
            before = [p.read_bytes() for p in registrations]
            with candidate.open('ab') as program:
                program.write(b'\0')
            def preview():
                code, raw = self.manager_command('connect-preview', self.root, '--save-plan')
                self.assertEqual(0, code, raw)
                return json.loads(raw)
            def connect(envelope, operation):
                return self.manager_command('connect', '--plan', envelope['plan_path'], '--receipt',
                                            envelope['receipt'], '--statement', 'Connect fixture',
                                            '--operation', operation)
            first = preview()
            self.assertEqual('verified-provider', first['readiness']['git']['continuity'])
            with candidate.open('ab') as program:
                program.write(b'\0')
            code, raw = connect(first, 'stale')
            self.assertEqual(2, code, raw)
            self.assertEqual('connect-review-changed', json.loads(raw)['error'])
            self.assertFalse((self.root/'AGENTS.md').exists())
            code, raw = connect(preview(), 'current')
            self.assertEqual(0, code, raw)
            self.assertEqual('connected', json.loads(raw)['state'])
            self.assertEqual(before, [p.read_bytes() for p in registrations])

    def test_signed_update_across_work_and_management_boundaries(self):
        from colvia.cli import main as work_main
        from colvia.managed_inputs import git_context
        (self.root/'schema.txt').write_bytes(b'synthetic schema')
        self.command('add','schema.txt')
        self.command('commit','-qm','Synthetic dependency')
        candidate = self.home / 'signed-git-test'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        source = GitSource('apple-xcode')
        with patch('colvia.git_registration.observe_git_source',
                   side_effect=lambda *a, **k: contextlib.nullcontext(source)):
            code, raw = self.apply(plan, receipt)
            self.assertEqual(0, code, raw)
            code, raw = self.manager_command('connect-preview', self.root, '--save-plan')
            self.assertEqual(code, 0, raw)
            preview = json.loads(raw)
            code, raw = self.manager_command('connect', '--plan', preview['plan_path'], '--receipt',
                                             preview['receipt'], '--statement', 'Connect fixture', '--operation', 'connect')
            self.assertEqual(code, 0, raw)
            registered = self.registry.read_bytes()
            from colvia.scoped_git import ScopedGitWork
            from colvia.git_registration import captured_git, same_context

            def context(prior=None, *, legacy=False):
                authority, store, workspace = self.entry.workspace(self.root,readonly=True)
                with contextlib.closing(store):
                    service = ScopedGitWork(store,workspace,authority)
                    with contextlib.ExitStack() as stack:
                        if legacy:
                            stack.enter_context(patch('colvia.git_registration.registered_origin', return_value=None))
                        return service.git_context(['report.md'],[],prior=prior)[0]

            current, old = context(), context(legacy=True)
            self.assertIn('git_origin',current)
            self.assertNotIn('git_origin',old)
            previous = captured_git(self.entry.observation_git())
            def managed(prior=None):
                _, store, workspace = self.entry.workspace(self.root,readonly=True)
                with contextlib.closing(store):
                    return git_context(workspace,'report.md','schema.txt',prior=prior)
            frozen = managed()
            with candidate.open('ab') as f:
                f.write(b'\0')
            self.assertEqual(context(current),current)
            self.assertEqual(context(old),old)
            git = self.entry.observation_git()
            now = captured_git(git)
            self.assertNotEqual(managed(),frozen)
            self.assertEqual(managed(dict(policy=frozen)),frozen)
            self.assertEqual(managed(dict(policy=frozen,git_tool=previous)),frozen)
            with self.assertRaisesRegex(RecordError,'managed-input-changed'):
                managed(dict(policy=frozen,git_tool=dict(previous,git_origin='a'*64)))
            self.assertTrue(same_context(git,now,previous))
            self.assertFalse(same_context(git,dict(now,ref='other'),previous))
            self.assertFalse(same_context(git,now,dict(previous,git_origin='a'*64)))
            with self.assertRaisesRegex(RecordError,'context-changed'):
                context(dict(current,git_origin='0'*64))
            # Isolate routing and real Git workspace checks from model and effect dispatch.
            for args in (('scoped-git','approve','a','--receipt','0'*64,'--statement','approve'),
                         ('scoped-git','start','a'), ('scoped-git','submit','a'),
                         ('scoped-git','revise','a','--receipt','0'*64,'--statement','revise'),
                         ('scoped-git','resolve-start','a'), ('scoped-git','recovery-preview','a'),
                         ('group','--destination','a','check','b'), ('group','--destination','a','candidate','b'),
                         ('git-integration','show','a','--scratch',str(self.home/'scratch')),
                         ('git-integration','recover','a','--scratch',str(self.home/'scratch'),'--statement','recover')):
                with self.subTest(args=args), patch('colvia.cli.dispatch',return_value={}) as dispatch, \
                     contextlib.redirect_stdout(io.StringIO()) as out:
                    work_main(['--root',str(self.root),'--json',*args],entry=self.entry)
                    self.assertTrue(dispatch.called, out.getvalue())
            with self.subTest(action='detach-preview'), patch('colvia.manager_entry.ProjectSetup') as setup:
                setup.side_effect = RecordError('fixture-detach-entry')
                _, raw = self.manager_command('detach-preview','fixture',self.root)
                self.assertIn('fixture-detach-entry', raw)
                setup.assert_called_once()
            self.assertEqual(registered,self.registry.read_bytes())


    def test_next_work_revalidates_a_previously_verified_git_supply(self):
        from colvia.git_registration import work_git
        candidate = self.home / 'signed-git-test'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        prior_index = (self.root / '.git' / 'index').read_bytes()
        prior_project = (self.root / 'report.md').read_bytes()

        with patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            self.assertEqual(0, self.apply(plan, receipt)[0])
        from colvia.git_registration import matches_registered_policy, registered_origin
        source = self.management.root / 'git-source.json'
        prior_receipts = source.read_bytes()
        prior_registration = self.registry.read_bytes()
        before_git = self.entry.git()
        with patch('colvia.git_registration.observe_git_source',
                   return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            origin = registered_origin(self.entry.observation_git())
        self.assertIsNone(registered_origin(before_git))
        self.assertRegex(origin, r'^[0-9a-f]{64}$')
        with patch('colvia.git_registration.observe_git_source',
                   return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            code, raw = self.manager_command('connect-preview', self.root, '--save-plan')
            self.assertEqual(0, code, raw)
            preview = json.loads(raw)
            code, raw = self.manager_command('connect', '--plan', preview['plan_path'], '--receipt',
                                             preview['receipt'], '--statement', 'Connect fixture', '--operation', 'connect')
            self.assertEqual(0, code, raw)
        with candidate.open('ab') as program:
            program.write(b'\0')

        with patch('colvia.git_registration.observe_git_source',
                   return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            previewed = self.entry.observation_git()
            self.assertNotEqual(before_git.sha256, previewed.sha256)
            self.assertTrue(matches_registered_policy(previewed, before_git.identity))
            self.assertFalse(matches_registered_policy(previewed, previewed.identity))
            self.assertFalse(matches_registered_policy(previewed, before_git.version + ' sha256:' + 'f' * 64))
            self.assertFalse(matches_registered_policy(before_git, before_git.identity))
            with self.assertRaisesRegex(RecordError, 'managed-git-changed'):
                self.entry.git()
            from colvia.cli import main as work_main
            from colvia.knowledge import managed_lookup

            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = work_main(['--root', str(self.root), '--json', 'project', 'status'], entry=self.entry)
            self.assertEqual(0, code, output.getvalue())
            managed_lookup(self.entry, self.root)
            self.assertEqual(prior_registration, self.registry.read_bytes())
            self.assertEqual(prior_receipts, source.read_bytes())
            with patch('colvia.git_registration._publish_git', side_effect=OSError('publication interrupted')):
                with self.assertRaisesRegex(OSError, 'publication interrupted'):
                    work_git(self.management, self.entry.lease, publish=True)
            self.assertEqual(prior_registration, self.registry.read_bytes())
            self.assertTrue(matches_registered_policy(self.entry.observation_git(), before_git.identity))
            opened = work_git(self.management, self.entry.lease, publish=True)
            self.assertTrue(matches_registered_policy(self.entry.observation_git(), before_git.identity))
            work_git(self.management, self.entry.lease, publish=True)
            self.assertTrue(matches_registered_policy(self.entry.observation_git(), before_git.identity))
        self.assertEqual(previewed.sha256, opened.sha256)
        self.assertEqual(opened.sha256, self.entry.git().sha256)
        self.assertEqual(prior_project, (self.root / 'report.md').read_bytes())
        self.assertEqual(prior_index, (self.root / '.git' / 'index').read_bytes())
        with patch('colvia.git_registration.observe_git_source',
                   return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            for _ in range(2):
                with candidate.open('ab') as program:
                    program.write(b'\0')
                work_git(self.management, self.entry.lease, publish=True)
            current = self.entry.observation_git()
        self.assertEqual(origin, registered_origin(current))
        self.assertFalse(matches_registered_policy(current, before_git.identity))
        self.assertTrue(matches_registered_policy(current, before_git.identity, origin=origin))
        self.assertFalse(matches_registered_policy(current, before_git.identity, origin='f' * 64))
        future = 'git version 9999.1.0 sha256:' + before_git.sha256
        self.assertFalse(matches_registered_policy(current, future, origin=origin))

    def test_changed_or_unknown_git_source_keeps_old_registration(self):
        from colvia.git_registration import work_git
        candidate = self.home / 'changed-git'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        with patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            self.assertEqual(0, self.apply(plan, receipt)[0])
        source_path = self.management.root / 'git-source.json'
        before = self.registry.read_bytes(), source_path.read_bytes()
        candidate.write_bytes(b'#!/bin/sh\nexit 99\n')
        for source, code in [(None, 'managed-git-source-unverified'),
                             (GitSource('apple-command-line-tools'), 'managed-git-provider-mismatch')]:
            for publish in (False, True):
                with (self.subTest(code=code, publish=publish),
                      patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(source)),
                      patch('colvia.git_registration._RegisteredGit', side_effect=AssertionError('different source ran'))):
                    with self.assertRaisesRegex(RecordError, code):
                        work_git(self.management, self.entry.lease, publish=publish)
                    self.assertEqual(before, (self.registry.read_bytes(), source_path.read_bytes()))

        from colvia.adapters.git import inspect_executable
        observed, stamp, digest = inspect_executable(candidate)
        with patch('colvia.git_registration.inspect_executable', return_value=(observed.with_name('other'), stamp, digest)):
            with self.assertRaisesRegex(RecordError, 'managed-git-path-changed'):
                self.entry.observation_git()
        candidate.unlink()
        with self.assertRaisesRegex(RecordError, 'managed-git-missing'):
            self.entry.observation_git()
        self.assertEqual(before, (self.registry.read_bytes(), source_path.read_bytes()))

    def test_same_source_version_and_replacement_are_checked_before_use(self):
        from colvia.git_registration import _version_number
        source = GitSource('apple-xcode')
        candidate = self.home / 'versioned-git'
        candidate.write_text("#!/bin/sh\nprintf 'git version 2.56.0 (Apple Git-160.2)\\n'\n")
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        with patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(source)):
            self.assertEqual(0, self.apply(plan, receipt)[0])
        source_path = self.management.root / 'git-source.json'
        before = self.registry.read_bytes(), source_path.read_bytes()

        for version in ('2.55.0', '2.56.0 (Apple Git-160.1)', '2.57.0-dev'):
            with self.subTest(version=version):
                candidate.write_text("#!/bin/sh\necho " + shlex.quote('git version ' + version) + "\n")
                with patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(source)):
                    with self.assertRaisesRegex(RecordError, 'managed-git-version-unsupported'):
                        self.entry.observation_git()
        self.assertLess(_version_number('git version 2.56.0.windows.3'),
                        _version_number('git version 2.56.0.windows.4'))

        @contextlib.contextmanager
        def replace_during_validation():
            candidate.write_text('#!/bin/sh\nexit 99\n')
            yield source

        with patch('colvia.git_registration.observe_git_source', return_value=replace_during_validation()):
            with self.assertRaisesRegex(RecordError, 'managed-git-changed'):
                self.entry.observation_git()
        self.assertEqual(before, (self.registry.read_bytes(), source_path.read_bytes()))

    def test_recorded_provider_is_reverified_even_when_launcher_is_unchanged(self):
        from colvia.adapters.git import inspect_executable
        from colvia import git_source

        candidate = self.git.executable
        plan, receipt = self.preview(candidate)
        with patch('colvia.git_registration.observe_git_source',
                   return_value=contextlib.nullcontext(GitSource('apple-xcode'))):
            self.assertEqual(0, self.apply(plan, receipt)[0])
        source_path = self.management.root / 'git-source.json'
        before = self.registry.read_bytes(), source_path.read_bytes()
        with (patch.object(git_source, 'sys', SimpleNamespace(platform='darwin')),
              patch.object(git_source, '_APPLE_GIT', {candidate: 'apple-xcode'}),
              patch('colvia.protected_tools._mac_sign', side_effect=RecordError('protected-tool-signature-invalid')),
              patch('colvia.git_registration._RegisteredGit', side_effect=AssertionError('unverified source ran'))):
            with self.assertRaisesRegex(RecordError, 'managed-git-signature-invalid'):
                self.entry.observation_git()
        _, native_stamp, native_digest = inspect_executable(candidate)
        native = candidate.with_name('synthetic-native.exe')
        verified = GitSource('apple-xcode', native, (native_stamp, native_digest))
        with (patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(verified)),
              patch('colvia.platforms.windows_observation.Observer') as observer):
            opened = observer.return_value.opened_git_executable
            opened.side_effect = lambda path: contextlib.nullcontext((native_stamp, native_digest))
            git = self.entry.observation_git()
            opened.assert_called_with(native)
            opened.side_effect = lambda path: contextlib.nullcontext((native_stamp, 'f' * 64))
            with patch('colvia.adapters.git.run', side_effect=AssertionError('changed native Git ran')):
                with self.assertRaisesRegex(RecordError, 'git-executable-changed'):
                    git.topology(self.root)
        self.assertEqual(before, (self.registry.read_bytes(), source_path.read_bytes()))

    def test_no_git_for_plain_but_one_provider_check_for_combined_git_read(self):
        from colvia.cli import main as product
        from colvia.adapters.git import needs_git

        plan, receipt = self.preview(self.git.executable)
        def verified(*args, **kwargs):
            return contextlib.nullcontext(GitSource('apple-xcode'))
        with patch('colvia.git_registration.observe_git_source',side_effect=verified):
            self.assertEqual(0,self.apply(plan,receipt)[0])
        plain = self.home/'plain'
        plain.mkdir()
        def connect(root, operation):
            code, raw = self.manager_command('connect-preview',root,'--save-plan')
            self.assertEqual(0,code,raw)
            data = json.loads(raw)
            code, raw = self.manager_command('connect','--operation',operation,'--plan',data['plan_path'],
                                             '--receipt',data['receipt'],'--statement','Connect this folder')
            self.assertEqual(0,code,raw)
        def resume(root):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = product(['--root',str(root),'--json','project','status','--resume'],entry=self.entry)
            return code,json.loads(out.getvalue())
        with patch('colvia.git_registration.observe_git_source',side_effect=AssertionError('unneeded')):
            connect(plain,'plain')
            self.assertEqual(0,self.manager_command('connect-resume','plain')[0])
            self.assertEqual(0,resume(plain)[0])
        with patch('colvia.git_registration.observe_git_source',side_effect=verified) as observe:
            connect(self.root,'git')
            observe.reset_mock()
            self.assertEqual(0,resume(self.root)[0])
            self.assertEqual(1,observe.call_count)
        before = self.registry.read_bytes()
        with patch('colvia.protected_tools.run',return_value=SimpleNamespace(
                returncode=1, stderr=b'CSSMERR_TP_NOT_TRUSTED')), patch(
                'colvia.adapters.git.run',side_effect=AssertionError('Git must not run')):
            self.assertEqual(0,resume(plain)[0])
            sub = self.root/'sub'
            sub.mkdir()
            for target in (self.root,sub):
                self.assertTrue(needs_git(target))
                code, output = resume(target)
                self.assertEqual(2,code)
                self.assertEqual('managed-git-host-trust-unavailable',output['error'])
            code, raw = self.manager_command('connect-preview',plain)
            self.assertEqual(2,code)
            self.assertNotIn('next_command',json.loads(raw)['readiness']['git'])
        # Exercise the strict source guard through the product and manager.
        for suffix in ('mismatch', 'query-unavailable', 'response-invalid'):
            error = 'managed-git-final-path-' + suffix
            with patch('colvia.git_source.sys', SimpleNamespace(platform='win32')), patch(
                    'colvia.git_source._windows_source',side_effect=RecordError(error)), patch(
                    'colvia.adapters.git.run',side_effect=AssertionError('Git must not run')):
                code, output = resume(self.root)
                self.assertEqual(2, code)
                self.assertEqual(error, output['error'])
                code, raw = self.manager_command('connect-preview', plain)
                self.assertEqual(2, code)
                row = json.loads(raw)['readiness']['git']
                self.assertEqual(error, row['code'])
                self.assertNotIn('next_command', row)
        self.assertEqual(before,self.registry.read_bytes())

    def test_saved_revision_is_project_bound_and_never_calls_git(self):
        from colvia import cli, project_status
        from colvia.storage.sqlite import GenerationStore
        import os
        from unittest.mock import patch

        plan, token = self.preview(self.git.executable)
        self.assertEqual(0, self.apply(plan, token)[0])
        status, raw = self.manager_command('connect-preview', self.root, '--save-plan')
        self.assertEqual(0, status, raw)
        detail = json.loads(raw)
        self.assertEqual(0, self.manager_command('connect', '--operation', 'bind-lookup',
            '--plan', detail['plan_path'], '--receipt', detail['receipt'], '--statement', 'Connect fixture')[0])

        def call(*args, root=None, expect=0):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                rc = cli.main(['--root', str(root or self.root), '--json', *map(str, args)], entry=self.entry)
            self.assertEqual(expect, rc, output.getvalue())
            return json.loads(output.getvalue())

        name = 'not-exported'
        path = self.root / 'fresh.md'
        item = call('ordinary', 'plan', name, '--title', 'Secret title', '--goal', 'Internal',
                    '--path', path.name, '--check', 'Read')
        call('--operation', 'approve-record', 'ordinary', 'approve', name, '--receipt', item['receipt'],
             '--statement', 'OK', '--start')
        path.write_bytes(b'Private content')
        review = call('--operation', 'submit-record', 'ordinary', 'submit', name, '--summary', 'Private',
                      '--passed', 'Read::Passed')
        route = ('project', 'recorded', name)
        value = call(*route)
        self.assertEqual(set(value), {'kind', 'submitted_revision', 'accepted_revision',
                                      'git_checked', 'files_checked', 'notice'})
        self.assertEqual((1, None), (value['submitted_revision'], value['accepted_revision']))
        call('--operation', 'accept-record', 'ordinary', 'accept', name, '--receipt', review['receipt'],
             '--statement', 'Reviewed')
        path.write_bytes(b'Unreviewed later change')
        with (patch('colvia.adapters.git.run', side_effect=AssertionError('unexpected Git')) as run,
              patch.object(self.entry, 'workspace', side_effect=AssertionError('live path')) as live):
            record = call(*route)
            self.assertEqual({**value, 'accepted_revision': 1}, record)
            self.assertFalse(record['files_checked'] or record['git_checked'])
            self.assertNotIn(name, json.dumps(record))
            error = call('project', 'recorded', 'missing', expect=2)
            self.assertEqual(set(error), {'error', 'message'})
            self.assertEqual('recorded-work-unavailable', error['error'])

            self.assertEqual(error, call('--operation', 'unused', *route, expect=2))

            def refused(**kwargs):
                self.assertEqual(error, call(*route, expect=2, **kwargs))
            other = self.home / 'other'
            other.mkdir()
            shutil.copytree(self.root / '.git', other / '.git')
            refused(root=other)
            sub = self.root / 'subdir'
            sub.mkdir()
            refused(root=sub)
            with patch.dict(os.environ, {'GIT_DIR': str(other / '.git')}):
                refused()
            alternate = self.home / 'fake'
            alternate.mkdir()
            (alternate / '.git').write_text('gitdir: ' + str(self.root / '.git'))
            refused(root=alternate)
            if os.name != 'nt':
                alias = self.home / 'alias'
                alias.symlink_to(self.root, target_is_directory=True)
                refused(root=alias)
            for marker in ('commondir', 'gitdir'):
                marker_path = self.root / '.git' / marker
                marker_path.write_text('.')
                refused()
                marker_path.unlink()
            from colvia.managed_entry import authority_for_locator
            loc = project_status._recorded_location(self.root)
            authority = authority_for_locator(self.entry, loc[2])
            with patch.object(project_status, 'select_work_head',
                              side_effect=[('work:' + name, None)]):
                refused()
            original_exists = authority.files.exists
            with patch.object(authority.files, 'exists', side_effect=lambda p: str(p).endswith('pending.json') or original_exists(p)) as pending:
                refused()
                self.assertTrue(any(str(c.args[0]).endswith('pending.json') for c in pending.call_args_list))
            with patch('colvia.managed_entry.authority_for_locator', return_value=authority):
                pointer = authority.pointer_value()
                with patch.object(authority, 'pointer_value', return_value=dict(pointer, instance='other')):
                    refused()
            with contextlib.closing(authority.store(readonly=True)) as temp:
                selected = project_status.select_work_head(temp.head, name)
            with patch.object(project_status, 'select_work_head',
                              side_effect=[selected, (selected[0], None)]) as changing:
                refused()
                self.assertEqual(changing.call_count, 2)
            for method in ('needs_rebind', 'lifecycle_state'):
                with patch.object(GenerationStore, method, return_value={'fence': 'active'}):
                    refused()
            with patch.object(project_status, '_recorded_location',
                              side_effect=[project_status._recorded_location(self.root), None]):
                refused()
            with patch.object(GenerationStore, 'workspace_verification_stamp', side_effect=[1, 2]):
                refused()
            with patch('colvia.effects.guard', side_effect=RecordError('external-effect-pending')):
                refused()
            with patch.object(project_status, '_recorded_numbers', side_effect=RecordError('corrupt')):
                refused()
            self.assertEqual(record, call(*route))
            run.assert_not_called()
            live.assert_not_called()

        with (contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error,
              patch.object(project_status, 'recorded_work') as query):
            cli.main(['--root', str(self.root), '--json', *route, '--path', path.name], entry=self.entry)
        self.assertEqual(2, error.exception.code)
        query.assert_not_called()

        # The most recent submission can differ from the most recent acceptance.
        path.write_bytes(b'Private content')
        for number in (2, 3):
            receipt = call('ordinary', 'view', name)['reopen_receipt']
            call('--operation', f'reopen-{number}', 'ordinary', 'revise', name,
                 '--receipt', receipt, '--statement', 'Revise')
            path.write_bytes(f'Updated {number}'.encode())
            pending = call('--operation', f'submit-{number}', 'ordinary', 'submit', name,
                           '--summary', 'Updated', '--passed', 'Read::Passed')
            self.assertEqual({**value, 'submitted_revision': number, 'accepted_revision': number - 1},
                             call(*route))
            if number == 2:
                call('--operation', 'accept-2', 'ordinary', 'accept', name,
                     '--receipt', pending['receipt'], '--statement', 'Reviewed')

    def test_plain_routing_refuses_ambiguous_markers_and_unreadable_ancestors(self):
        from colvia.adapters.git import needs_git
        from colvia.adapters import git
        path = self.home/'new'
        path.mkdir()
        child = path/'sub'
        child.mkdir()
        before = sorted(self.management.root.iterdir())
        with patch.object(self.management.__class__, 'projects', side_effect=PermissionError), patch.object(
                self.entry,'observation_git',side_effect=AssertionError('Git before boundary')):
            code, raw = self.manager_command('connect-preview',child)
            self.assertEqual(before, sorted(self.management.root.iterdir()))
            self.assertEqual(2,code)
            self.assertEqual('connect-boundary-unavailable',json.loads(raw)['error'])
            self.assertNotIn('readiness',json.loads(raw))
        real = git.present
        def inaccessible(marker):
            if marker == path/'.git':
                raise PermissionError()
            return real(marker)
        with patch.object(git,'present',side_effect=inaccessible), self.assertRaises(PermissionError):
            needs_git(child)
        (path/'.git').write_text('gitdir: nowhere')
        self.assertTrue(needs_git(child))
        (path/'.git').unlink()
        (path/'objects').mkdir()
        (path/'refs').mkdir()
        (path/'HEAD').write_text('unusable')
        with self.assertRaisesRegex(RecordError,'bare-or-ambiguous-git-root'):
            needs_git(child)
        code, raw = self.manager_command('connect-preview', child)
        self.assertEqual(2,code)
        self.assertEqual('bare-or-ambiguous-git-root',json.loads(raw)['error'])
        self.assertNotIn('readiness',json.loads(raw))

    def test_legacy_registration_observes_only_the_exact_image(self):
        candidate = self.home / 'legacy-git'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate)
        self.assertEqual(0, self.apply(plan, receipt)[0])
        before = self.registry.read_bytes()
        self.assertEqual(self.entry.git().identity, self.entry.observation_git().identity)
        with candidate.open('ab') as program:
            program.write(b'\0')
        with patch('colvia.git_registration.Git', side_effect=AssertionError('unverified change ran')):
            with self.assertRaisesRegex(RecordError, 'managed-git-source-unverified'):
                self.entry.observation_git()
        self.assertEqual(before, self.registry.read_bytes())
        self.assertFalse((self.management.root / 'git-source.json').exists())

    def test_registration_refuses_replacement_after_version_check_before_publication(self):
        from colvia.adapters.git import Git

        original_plan, original_receipt = self.preview(self.git.executable)
        source = GitSource('apple-xcode')
        with patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(source)):
            self.assertEqual(0, self.apply(original_plan, original_receipt)[0])
        source_path = self.management.root / 'git-source.json'
        before = self.registry.read_bytes(), source_path.read_bytes()
        candidate = self.home / 'replacement'
        shutil.copyfile(self.git.executable, candidate)
        candidate.chmod(0o700)
        plan, receipt = self.preview(candidate, 'replacement.json')

        def substitute_after_version(*args, **kwargs):
            qualified = Git(*args, **kwargs)
            with candidate.open('ab') as image:
                image.write(b'\0')
            return qualified

        with (patch('colvia.git_registration.observe_git_source', return_value=contextlib.nullcontext(source)),
              patch('colvia.git_registration.Git', side_effect=substitute_after_version)):
            code, result = self.apply(plan, receipt, '--replace')
        self.assertEqual((2, 'git-executable-changed'), (code, result['error']))
        self.assertEqual(before, (self.registry.read_bytes(), source_path.read_bytes()))

    def test_post_write_readback_failure_reports_unknown_outcome(self):
        plan, receipt = self.preview(self.git.executable)
        files = self.entry.home.files
        read = files.read

        def fail_after_publication(path, *args, **kwargs):
            if path == self.registry and path.exists():
                raise OSError('synthetic readback failure')
            return read(path, *args, **kwargs)

        with patch.object(files, 'read', side_effect=fail_after_publication):
            code, result = self.apply(plan, receipt)
        self.assertEqual((2, 'git-registration-outcome-unknown'), (code, result['error']))
        self.assertEqual(self.git.sha256, decode_canonical(self.registry.read_bytes())['git']['sha256'])

    def test_receipt_expires_and_replacement_requires_confirmation(self):
        plan, receipt = self.preview(self.git.executable)
        with patch('colvia.git_registration.time.time', return_value=decode_canonical(plan.read_bytes())['plan']['expires_at']):
            code, result = self.apply(plan, receipt)
        self.assertEqual((2, 'git-registration-review-changed'), (code, result['error']))
        self.assertEqual(0, self.apply(plan, receipt)[0])
        before = self.registry.read_bytes()
        same, same_receipt = self.preview(self.git.executable, 'same.json')
        self.assertEqual('exact-executable', decode_canonical(same.read_bytes())['continuity'])
        self.assertEqual('already-registered', self.apply(same, same_receipt)[1]['state'])
        self.assertEqual(before, self.registry.read_bytes())
        alternate = self.home / 'alternate-git'
        alternate.write_text('#!/bin/sh\necho git version synthetic\n', encoding='utf-8')
        alternate.chmod(0o700)
        replacement, replace_receipt = self.preview(alternate, 'replacement.json')
        shown = decode_canonical(replacement.read_bytes())
        self.assertTrue(shown['replacement_required'])
        self.assertEqual('source-unverified', shown['continuity'])
        self.assertIsNone(shown['version'])
        self.assertEqual([str(alternate), '--version'], shown['version_check'])
        self.assertEqual(self.git.version, shown['previous']['version'])
        self.assertEqual(before, self.registry.read_bytes())
        code, result = self.apply(replacement, replace_receipt)
        self.assertEqual((2, 'git-registration-replacement-required'), (code, result['error']))
        self.assertEqual(before, self.registry.read_bytes())
        self.assertEqual('registered', self.apply(replacement, replace_receipt, '--replace')[1]['state'])
        self.assertEqual(str(alternate), self.entry.git().executable.as_posix())
        self.assertEqual(2, self.apply(replacement, replace_receipt, '--replace')[0])
