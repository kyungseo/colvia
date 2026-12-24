"""Temporary check files are not the retained originals for a group application."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import group_check_cleanup as cleanup, group_checks as checks
from colvia.codec import RecordError
from colvia.platforms.exclusive import available


class DisposalTests(unittest.TestCase):
    def test_windows_requires_positive_closure_and_unchanged_copy(self):
        @cleanup.report
        def attempt(state, verified, same, removed):
            proof = {'synthetic':True}
            outcome = dict(outcome=state,exit_code=0 if state=='exited' else None)
            if verified:
                outcome['_disposal'] = proof
            runner = Mock(return_value=(outcome,b'',b''))
            remove = Mock(return_value=removed)
            @contextmanager
            def copy(*args):
                yield Path('owned/files'), Path('owned/scratch'), lambda:same, remove
            with patch('colvia.group_windows_candidate.disposable_copy',copy):
                result, _, _, _ = checks._windows_check(SimpleNamespace(windows_runner=runner),None,None,None)
            if verified and same:
                remove.assert_called_once_with(proof)
            else:
                remove.assert_not_called()
            self.assertNotIn('_disposal',result)
            self.assertEqual(result['outcome'],state if same else 'unavailable')
            return result
        for state in ('exited','timeout','output-limit','unavailable','interrupted'):
            for verified in (True,False) if state in ('exited','timeout','output-limit') else (False,):
                for same in (True,False):
                    for removed in (True,False):
                        result=attempt(state,verified,same,removed)
                        self.assertEqual('retained_check_copies' in result,not (verified and same and removed))

    def test_retention_survives_check_errors_and_is_scoped_to_the_request(self):
        @cleanup.report
        def check(fail):
            if fail:
                cleanup.retained(Path('current'), 'incomplete')
                cleanup.retained(Path('current'), 'changed')
                raise RecordError('group-required-check-not-passed')
            return dict(state='review')
        with self.assertRaises(RecordError) as caught:
            check(True)
        self.assertEqual(caught.exception.code, 'group-required-check-not-passed')
        self.assertEqual(caught.exception.retained_check_copies, [dict(copy='current', reason='changed')])
        self.assertEqual(check(False), dict(state='review'))

    def test_windows_deletes_only_by_exclusive_handle_after_identity_check(self):
        import ctypes
        from contextlib import nullcontext
        from colvia import group_windows_candidate as win
        port = Mock()
        api = port.api
        api.W.BOOL = ctypes.c_int
        path = Path('owned')/'file'
        api.ancestors.return_value = nullcontext()
        api.opened.return_value = nullcontext(123)
        stamp = SimpleNamespace(volume=1, file_id=2)
        replaced = SimpleNamespace(volume=1, file_id=3)
        with patch.object(win, '_streams') as streams:
            for directory in (False, True):
                for current, links, extra in ((replaced,1,False),(stamp,1,True),(stamp,1,False),(stamp,2,False)):
                    api.SetFileInformationByHandle.reset_mock()
                    api.state.return_value = dict(directory=directory, links=links)
                    port.observer.stamp.return_value = current
                    streams.side_effect = RecordError('group-candidate-unexpected-stream') if extra else None
                    if extra or current!=stamp or (not directory and links!=1):
                        with self.assertRaises(RecordError):
                            win.remove_checked(port, path, 'file', stamp, directory)
                        api.SetFileInformationByHandle.assert_not_called()
                    else:
                        win.remove_checked(port, path, 'file', stamp, directory)
                        self.assertEqual(api.SetFileInformationByHandle.call_args.args[:2], (123, 4))
                    self.assertEqual(api.opened.call_args.kwargs['share'], 0)

    def test_english_and_korean_cleanup_are_separate_from_the_verdict(self):
        for lang in ('ko','en'):
            with patch('colvia.ui_language.ui_language',return_value=lang):
                for reason in ('changed','incomplete','unconfirmed'):
                    text=cleanup.message([dict(copy='private-synthetic',reason=reason)])
                    self.assertIn('검사' if lang=='ko' else 'check',text)
                    self.assertNotIn('private-synthetic',text)


@unittest.skipUnless(sys.platform=='darwin' and available(),'macOS native checks required')
class MacDisposalTests(unittest.TestCase):
    def run_check(self, program, expected, *, mutate=None, limit=3, keep=False):
        with tempfile.TemporaryDirectory() as tmp:
            owner=Path(tmp).resolve()
            source=owner/'project'
            source.mkdir()
            original=source/'guide.md'
            original.write_bytes(b'original\n')
            entry=dict(kind='regular',path=original.name,size=9,mode='100644',
                       sha256=hashlib.sha256(original.read_bytes()).hexdigest())
            group=SimpleNamespace(authority=owner,destination=SimpleNamespace(root=source))
            parts=(None,None,None,None,[entry],[entry],None,{},None)
            spec=dict(argv=[sys.executable,'-B','-c',program],cwd='.',env={},timeout_seconds=limit,output_bytes=1024)
            parent=owner/'group-checks'
            parent.mkdir(mode=0o700)
            other=parent/'previous'
            other.mkdir()
            execute=checks.execute_check
            def capture(definition,root):
                result=execute(definition,root)
                if mutate:
                    mutate(root)
                return result
            @cleanup.report
            def run():
                with patch.object(checks,'execute_check',capture):
                    result,_,_,_=checks._local_check(group,parts,spec)
                return result
            outcome=run()
            self.assertNotIn('_closed',outcome)
            self.assertEqual(expected,outcome['outcome'])
            self.assertEqual('retained_check_copies' in outcome,keep)
            self.assertTrue(other.is_dir())
            self.assertEqual(len(list(parent.iterdir())),1+int(keep))
            self.assertEqual(original.read_bytes(),b'original\n')
            return outcome

    def test_denied_signal_requires_actual_exit_and_never_resignals(self):
        child=Mock(pid=41,returncode=None)
        import subprocess
        child.wait.side_effect=[subprocess.TimeoutExpired('check',0.25),7]
        with patch.object(os,'killpg',side_effect=PermissionError()) as send:
            with self.assertRaises(PermissionError):checks._kill(child)
            checks._kill(child)
            child.returncode=7
            checks._kill(child)
            self.assertEqual(send.call_count,2)
            self.assertEqual(child.wait.call_count,2)
            child.wait.assert_called_with(timeout=0.25)

    def test_group_probe_permission_denied_never_means_gone(self):
        signal_group=os.killpg
        def denied(pid,sig):
            if sig==0:raise PermissionError()
            return signal_group(pid,sig)
        with patch.object(os,'killpg',side_effect=denied):
            self.run_check('pass','exited',keep=True)

    def test_spawn_retains_copy(self):
        self.run_check("import os; os.waitpid(os.posix_spawn('/usr/bin/true',['true'],{}),0)",'exited',keep=True)

    def test_failure_is_preserved_even_when_cleaned(self):
        self.assertEqual(self.run_check("import sys; assert sys.stdin.read()==''; sys.exit(7)",'exited')['exit_code'],7)
        self.run_check("print('x'*2000)",'output-limit')
        self.run_check("import time; time.sleep(4)",'timeout',limit=1)

    def test_fork_changes_and_unconfirmed_closure_preserve(self):
        self.run_check("import subprocess; subprocess.run(['/usr/bin/true'],start_new_session=True)",'exited',keep=True)
        self.run_check("import subprocess,time; subprocess.Popen(['/usr/bin/true'],start_new_session=True);time.sleep(3)",
                       'timeout',limit=1,keep=True)
        with patch.object(cleanup.ExitWatch,'drained',return_value=False):
            self.run_check("pass",'exited',keep=True)
        with patch.object(cleanup,'mac_remove',side_effect=PermissionError()):
            self.run_check("pass",'exited',keep=True)
        self.run_check("pass",'exited',mutate=lambda p:(p/'unlisted').write_bytes(b'new'),keep=True)
        self.run_check("pass",'exited',mutate=lambda p:(p/'alias').symlink_to(p/'guide.md'),keep=True)
        self.run_check("pass",'exited',mutate=lambda p:os.link(p/'guide.md',p/'alias'),keep=True)
        def replace(p):
            file=p/'guide.md'
            same=p/'other'
            same.write_bytes(file.read_bytes())
            same.replace(file)
        self.run_check("pass",'exited',mutate=replace,keep=True)

    def test_spawn_and_watcher_registration_failure_preserve_the_copy(self):
        self.run_check("import os; p=os.posix_spawn('/usr/bin/true',['true'],{},setsid=True); os.waitpid(p,0)",
                       'exited',keep=True)
        # Other users of kqueue, including the output selector, still work.
        with patch.object(cleanup, 'select') as monitor:
            monitor.kqueue.side_effect = PermissionError()
            self.run_check('pass', 'exited', keep=True)
            monitor.kqueue.assert_called_once_with()
