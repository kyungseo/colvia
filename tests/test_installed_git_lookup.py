"""Regression tests for the installed lookup paths and OS installation roots."""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path, PureWindowsPath
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from colvia import git_source, protected_tools
from colvia.codec import RecordError
from colvia.managed_entry import _project_lookup
from colvia.platforms import posix, windows_observation, windows_paths


class InstalledReadTests(TestCase):
    def test_only_explicit_project_reads(self):
        root = ['--root', str(Path.cwd())]
        for query in ('project status --resume', 'project recorded w', 'ordinary list', 'ordinary accepted w',
                      'ordinary history w', 'ordinary content w', 'ordinary review w',
                      'ordinary view w', 'managed view w', 'scoped-git view w',
                      'scoped-git open-restored w --revision 1 --submission ' + '1'*64 + ' --result-id result-v4-' + '2'*32,
                      'group --destination area view g', 'group --destination area content g',
                      'group --destination=view content g'):
            for flags in ([], ['--json']):
                self.assertTrue(_project_lookup(root + flags + query.split()), query)
        for command in ('--finish-plain-work ordinary view w', 'ordinary accept w',
                        'ordinary plan w --title project status', 'ordinary revise w',
                        'scoped-git restore-review w', 'scoped-git request-copy w',
                        'manage git-register w', 'manage scoped-git open-restored w',
                        'scoped-git submit w', 'scoped-git accept w', 'managed apply w',
                        'group --destination view accept g', 'group --destination=area accept g',
                        'manage project status',
                        'git-integration apply', 'knowledge link file', 'work attention w',
                        'project', '--json', '--root elsewhere project status'):
            for flags in ([], ['--json']):
                self.assertFalse(_project_lookup(root + flags + command.split()), command)

    @skipUnless(sys.platform == 'darwin' and hasattr(os, 'O_SEARCH'), 'Darwin search descriptors')
    def test_ancestors_only_and_reset_after_error(self):
        with TemporaryDirectory() as folder:
            parent = Path(folder).resolve()
            target = parent / 'nested'
            (target / 'child').mkdir(parents=True)
            link = parent / 'alias'
            link.symlink_to(target)
            with patch.object(os, 'open', wraps=os.open) as opened:
                with posix.lookup_directories():
                    fd = posix.open_directory(target)
                    try:
                        self.assertEqual(os.listdir(fd), ['child'])
                        self.assertTrue(os.path.samestat(os.fstat(fd), target.stat()))
                    finally:
                        os.close(fd)
                    calls = opened.call_args_list
                    self.assertEqual(len(target.parts), len(calls))
                    for i, call in enumerate(calls):
                        flags = call.args[1]
                        self.assertTrue(flags & os.O_NOFOLLOW)
                        self.assertEqual(flags & os.O_SEARCH == os.O_SEARCH, i < len(calls)-1)
                for bad in (link, link / 'child'):
                    with self.subTest(bad=bad), self.assertRaises(OSError), posix.lookup_directories():
                        os.close(posix.open_directory(bad))
                opened.reset_mock()
                os.close(posix.open_directory(target))
                self.assertTrue(all(c.args[1] & os.O_SEARCH != os.O_SEARCH for c in opened.call_args_list))


    @skipUnless(sys.platform == 'darwin' and hasattr(os, 'O_SEARCH') and os.geteuid()!=0,
                'Darwin standard account')
    def test_search_does_not_grant_project_read_or_write(self):
        with TemporaryDirectory() as folder:
            parent = Path(folder).resolve()
            project = parent / 'project'
            (project / 'entry').mkdir(parents=True)

            def read_project():
                fd = posix.open_directory(project)
                try:
                    return os.listdir(fd)
                finally:
                    os.close(fd)

            try:
                project.chmod(0o500)
                parent.chmod(0o100)
                with self.assertRaises(PermissionError):
                    read_project()
                with posix.lookup_directories():
                    self.assertEqual(read_project(), ['entry'])
                    with self.assertRaises(PermissionError):
                        (project / 'new').write_bytes(b'blocked')
                    project.chmod(0o100)
                    with self.assertRaises(PermissionError):
                        read_project()
            finally:
                parent.chmod(0o700)
                project.chmod(0o700)

    @skipUnless(sys.platform == 'darwin', 'Darwin installed entry')
    def test_managed_lookup_is_scoped_even_on_startup_error(self):
        from colvia.managed_entry import main
        from contextlib import redirect_stdout
        from io import StringIO
        observed = []

        def fail(*args, **kwargs):
            observed.append(posix._lookup.get())
            raise RecordError('access-denied')

        runtime = ['--management-root', '/home', '--runtime-slot', 'test',
                   '--runtime-manifest-sha256', '1' * 64, '--root', '/project']
        with patch('colvia.managed_entry.ManagedEntry', side_effect=fail), redirect_stdout(StringIO()):
            for argv in (['--json', 'project', 'status'], ['ordinary', 'accept', 'w'],
                         ['--finish-plain-work', 'ordinary', 'view', 'w'], ['ordinary', 'accepted', 'w'],
                         ['--json', 'scoped-git', 'open-restored', 'w'],
                         ['--json', 'scoped-git', 'restore-review', 'w'], ['manage', 'git-register']):
                self.assertEqual(main(runtime + argv), 2)
                self.assertFalse(posix._lookup.get())
        self.assertEqual(observed, [True, False, False, True, True, False, False])


class WindowsGitSourceTests(TestCase):
    def test_independent_host_paths_and_both_signatures(self):
        W = PureWindowsPath
        program, local, other = map(W, ('C:/Program Files', 'C:/Users/Example/Local', 'C:/Redirected'))
        launcher_stamp = SimpleNamespace(size=40)

        @contextmanager
        def opened(path):
            yield launcher_stamp, 'launcher' if path == launcher else 'native'

        def missing():
            raise OSError('unavailable')

        for native_dir in ('ucrt64', 'clangarm64', 'mingw64'):
            for origin, root in (('system', program/'Git'), ('user', local/'Programs/Git'),
                                 ('fake', other/'Programs/Git'), ('prefix', local/'Programs/GitX')):
                for have_system in (True, False):
                    for have_local in (True, False):
                        launcher, native = root/'cmd/git.exe', root/native_dir/'bin/git.exe'
                        expected = (origin == 'system' and have_system) or (origin == 'user' and have_local)
                        with self.subTest(native=native_dir, origin=origin, system=have_system, local=have_local), ExitStack() as stack:
                            stack.enter_context(patch.dict(os.environ, {'LOCALAPPDATA': str(other), 'ProgramFiles': str(other)}))
                            stack.enter_context(patch.object(git_source, 'Path', W))
                            stack.enter_context(patch.object(windows_paths, 'local_appdata', (lambda: str(local)) if have_local else missing))
                            stack.enter_context(patch.object(windows_paths, 'program_files', (lambda: str(program)) if have_system else missing))
                            stack.enter_context(patch.object(windows_observation, 'Observer', return_value=SimpleNamespace(opened_git_executable=opened)))
                            stack.enter_context(patch.object(git_source, 'present', side_effect=lambda path: path == native))
                            sign = stack.enter_context(patch.object(protected_tools, '_windows_sign_details', return_value='2.56.1'))
                            if not expected and not (have_local and have_system):
                                with self.assertRaises(RecordError) as caught:
                                    git_source._windows_source(stack, launcher, launcher_stamp, 'launcher')
                                self.assertEqual(caught.exception.code, 'managed-git-trust-unavailable')
                            else:
                                source = git_source._windows_source(stack, launcher, launcher_stamp, 'launcher')
                                self.assertEqual(source.native if source else None, native if expected else None)
                            self.assertEqual([c.args[0] for c in sign.call_args_list], [launcher, native] if expected else [])
                            for call in sign.call_args_list:
                                self.assertEqual(call.kwargs['publisher'], git_source._WINDOWS_PUBLISHER)
