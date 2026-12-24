import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from colvia.codec import RecordError
from colvia.platforms import process
from colvia.platforms.darwin_git import DarwinGit
from colvia.platforms.darwin_git_progress import LocalGitProgress, observes_objects
from colvia.platforms.git_child import GitChild


class GitProgressPolicyTests(unittest.TestCase):
    def test_activity_renews_at_old_wall_deadline_and_quiet_expires(self):
        now = 0
        cpu = 0
        deadline = LocalGitProgress(30, clock=lambda:now, cpu=lambda pid:cpu)
        now, cpu = 29.5, 100
        self.assertEqual(30, deadline.remaining(10, 0))
        now, cpu = 30.01, 100
        self.assertGreater(deadline.remaining(10, 0), 29)
        now, cpu = 57, 101
        self.assertEqual(30, deadline.remaining(10, 0))
        now, cpu = 85, None
        self.assertEqual(30, deadline.remaining(10, 80))
        now = 114
        self.assertEqual(1, deadline.remaining(10, 80))
        now = 115.01
        self.assertLess(deadline.remaining(10, 80), 0)

    def test_only_local_bounded_scans_and_candidate_preparation_use_progress(self):
        for args in (('ls-files','--stage'), ('worktree','list'), ('--no-replace-objects','diff-tree')):
            self.assertTrue(observes_objects(args))
        for args in (('--version',), ('config','--list'), ('worktree','add'), ('update-ref',)):
            self.assertFalse(observes_objects(args))
        effects = object.__new__(DarwinGit)
        self.assertEqual({'git_progress':True}, effects.child_options(('write-tree',)))
        self.assertEqual({'git_progress':True}, effects.child_options(
            ('hash-object','-w','--no-filters','--stdin')))
        for args in (('update-ref',), ('commit-tree', '--no-gpg-sign'), ('hash-object', '--stdin')):
            self.assertEqual({}, effects.child_options(args))


@unittest.skipUnless(sys.platform=='darwin','requires native macOS process activity')
class NativeGitTransportProgressTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='native-git-progress-')
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name).resolve()

    @staticmethod
    def worker(body):
        return [str(Path(sys.executable).resolve()), '-I', '-B', '-c', body]

    def test_quiet_cpu_work_can_complete_in_both_real_process_transports(self):
        busy = self.worker(
            'import time; end=time.monotonic()+0.8\n'
            'while time.monotonic()<end: pass\n'
            'print("finished")')
        result = process.run(busy,cwd=self.root,env={},seconds=.28,git_progress=True)
        self.assertEqual(b'finished\n', result.stdout)
        child = GitChild(self.root)
        result = child.run(busy,cwd=self.root,env={},seconds=.28,git_progress=True)
        self.assertEqual(b'finished\n', result.stdout)
        exit_marker = next(self.root.glob('*/exited.json'))
        self.assertTrue(json.loads(exit_marker.read_text())['group_absent'])

    def test_idle_and_excess_output_are_still_bounded(self):
        silent=self.worker('import time; time.sleep(2)')
        with self.assertRaisesRegex(RecordError, 'process-timeout'):
            process.run(silent,cwd=self.root,env={},seconds=.25,git_progress=True)
        with self.assertRaisesRegex(RecordError, 'process-output-limit'):
            process.run(self.worker('print("x"*1000)'),cwd=self.root,env={},
                        seconds=.25,output_limit=128,git_progress=True)
        with self.assertRaisesRegex(RecordError, 'process-timeout'):
            process.run(self.worker('import time; end=time.monotonic()+0.8\n'
                                    'while time.monotonic()<end: pass'),
                        cwd=self.root,env={},seconds=.25)
