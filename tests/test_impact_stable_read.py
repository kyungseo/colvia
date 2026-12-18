"""A changing timestamp never stands in for an independently stable reading."""
import os
import sys
import subprocess
import unittest
from unittest.mock import patch
from colvia.codec import RecordError
from colvia.platforms.posix import strict_regular,open_directory
from test_foundation_work import WorkFixture
from test_foundation_work_git import GitWorkFixture


@unittest.skipUnless(sys.platform=='darwin','native POSIX identity')
class StableRead(WorkFixture,unittest.TestCase):
    def read(self,action,limit=8):
        path=self.root/'memo'
        path.write_bytes(b'good')
        fd=open_directory(self.root)
        self.addCleanup(os.close,fd)
        real=os.read
        passes=[]
        def read(handle,count):
            body=real(handle,count)
            if body:
                passes.append(body)
                action(path,len(passes))
            return body
        with patch('os.read',read):
            result=strict_regular(fd,'memo','memo',path.stat(),limit,lambda:False)
        return result,passes

    @staticmethod
    def touch(p):
        ns=p.stat().st_mtime_ns
        os.utime(p,ns=(ns,ns+1000000000))

    def test_clean_file_read_once(self):
        result,passes=self.read(lambda p,n:None)
        self.assertEqual((result[1],len(passes)),(4,1))

    def test_timestamp_requires_second_stable_read(self):
        result,passes=self.read(lambda p,n:self.touch(p) if n==1 else None)
        self.assertEqual((result[1],passes),(8,[b'good',b'good']))

    def test_race_and_budget(self):
        def replace(p):
            other=p.with_name('swap')
            other.write_bytes(b'good')
            os.replace(other,p)
        for change in (replace,lambda p:p.chmod(p.stat().st_mode ^ 0o100),lambda p:p.write_bytes(b'evil'),
                       lambda p:subprocess.run(['/usr/bin/xattr','-w','com.colvia.synthetic','x',str(p)],check=True)):
            with self.subTest(change=change), self.assertRaisesRegex(RecordError,'file-observation-changed'):
                self.read(lambda p,n:change(p) if n==1 else None)
        with self.assertRaisesRegex(RecordError,'observation-byte-limit'):
            self.read(lambda p,n:self.touch(p),limit=7)
        with self.assertRaisesRegex(RecordError,'file-observation-changed'):
            self.read(lambda p,n:self.touch(p))


class StableWorktree(GitWorkFixture,unittest.TestCase):
    def test_incomplete_list_is_not_a_proof(self):
        known=self.git.topology(self.root)
        for reason in ('foreign-worktree-common-dir','git-topology-changed'):
            with patch.object(self.git,'_topology_once',side_effect=[RecordError(reason),(known,None)]) as read:
                self.assertEqual(self.git.topology(self.root),known)
                self.assertEqual(read.call_count,2)
            with patch.object(self.git,'_topology_once',side_effect=RecordError(reason)) as read:
                with self.assertRaisesRegex(RecordError,reason):
                    self.git.topology(self.root)
                self.assertEqual(read.call_count,2)
        with patch.object(self.git,'_topology_once',side_effect=RecordError('locked-worktree-missing')) as read:
            with self.assertRaisesRegex(RecordError,'locked-worktree-missing'):
                self.git.topology(self.root)
            self.assertEqual(read.call_count,1)


class SiblingRead(GitWorkFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.start()
        (self.root/'report.md').write_text('new report\n')
        self.created=[]

    def add(self):
        path=self.home/('external-'+str(len(self.created)))
        self.command('worktree','add','-q','--detach',str(path))
        self.created.append(path)

    def test_add_between_verification_and_scan(self):
        from colvia import workspace
        scan=workspace.observe
        def change(*a,**kw):
            if not self.created:self.add()
            return scan(*a,**kw)
        with patch.object(workspace,'observe',side_effect=change), \
             patch.object(self.service,'_publish',wraps=self.service._publish) as publish:
            self.assertEqual(self.submit()['state'],'review')
            self.assertEqual(publish.call_count,1)

    def test_add_between_scan_and_git_recheck(self):
        original=self.git.index
        def change(*a,**kw):
            if not self.created:self.add()
            return original(*a,**kw)
        with patch.object(self.git,'index',side_effect=change):
            self.assertEqual(self.submit()['state'],'review')

    def test_two_consecutive_races_are_not_a_snapshot(self):
        from colvia import workspace
        scan=workspace.observe
        def change(*a,**kw):
            self.add()
            return scan(*a,**kw)
        with patch.object(workspace,'observe',side_effect=change), \
             patch.object(self.service,'_publish',wraps=self.service._publish) as publish:
            with self.assertRaises(RecordError):self.submit()
            self.assertEqual(len(self.created),2)
            publish.assert_not_called()

    def test_no_publication_retry(self):
        original=self.service._recheck_observation
        def change(*a,**kw):
            self.add()
            return original(*a,**kw)
        with patch.object(self.service,'_recheck_observation',side_effect=change):
            with self.assertRaisesRegex(RecordError,'workspace-observation-changed'):self.submit()
            self.assertEqual(len(self.created),1)


    def test_only_external_growth_can_request_fresh_read(self):
        from dataclasses import replace
        from colvia.observe import ExternalAddition,require_topology
        from colvia.platforms.observation_port import location
        old=self.git.topology(self.root)
        self.add()
        new=self.git.topology(self.root)
        with self.assertRaises(ExternalAddition):
            require_topology(old,new,'changed',True)
        inside=self.root/'child'
        inside.mkdir()
        extra,=set(new.members)-set(old.members)
        def changed(path):
            return replace(old,members=old.members+(replace(extra,root=location(path)),))
        for a,b,enabled in [(old,new,False),(new,old,True),(old,changed(inside),True),
                            (old,changed(self.home),True),(old,replace(new,common=extra.root),True)]:
            with self.assertRaises(RecordError) as error:
                require_topology(a,b,'changed',enabled)
            self.assertNotIsInstance(error.exception,ExternalAddition)

    def test_lock_reason_is_not_membership_evidence(self):
        self.add()
        path=str(self.created[0])
        self.command('worktree','lock','--reason','initializing',path)
        run=self.git._run
        with patch.object(self.git,'_run',wraps=run) as observed:
            self.assertEqual(len(self.git.topology(self.root).members),2)
        self.assertEqual(sum(call.args[1][:2]==('worktree','list') for call in observed.call_args_list),2)
        from dataclasses import replace
        def incomplete(path,args,**kw):
            result=run(path,args,**kw)
            if args[:2]==('worktree','list'):
                return replace(result,stdout=result.stdout.replace(b'HEAD ',b'HEAD bad',1))
            return result
        with patch.object(self.git,'_run',side_effect=incomplete):
            with self.assertRaisesRegex(RecordError,'git-topology-changed'):
                self.git.topology(self.root)
        self.command('worktree','unlock',path)

    def test_pending_detached_member_has_to_be_reproved(self):
        from dataclasses import replace
        self.add()
        run=self.git._run
        lists=0
        def pending(path,args,**kw):
            nonlocal lists
            result=run(path,args,**kw)
            if args[:2]!=('worktree','list'):
                return result
            lists+=1
            if lists<=incomplete:
                groups=result.stdout.split(b'\0\0')
                raw=groups[1].split(b'\0')
                self.assertIn(b'detached',raw)
                raw=[b'HEAD '+b'0'*(len(v)-5) if v.startswith(b'HEAD ') else v for v in raw]
                groups[1]=b'\0'.join(raw+[b'locked initializing'])
                return replace(result,stdout=b'\0\0'.join(groups))
            return result
        # Count this adapter's own raw listings. Global time.sleep also sees
        # unrelated subprocess wait backoff and must never be patched here.
        with patch.object(self.git,'_run',side_effect=pending):
            incomplete=2
            with self.assertRaisesRegex(RecordError,'git-topology-changed'):
                self.git.topology(self.root)
            self.assertEqual(lists,2)
            lists,incomplete=0,1
            self.assertEqual(len(self.git.topology(self.root).members),2)
            self.assertEqual(lists,3)
            lists,incomplete=0,0
            self.assertEqual(len(self.git.topology(self.root).members),2)
            self.assertEqual(lists,2)
