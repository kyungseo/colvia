import hashlib,unittest
from pathlib import Path
from colvia.codec import RecordError
from colvia.platforms.darwin_git import DarwinGit
from colvia.git_index import parse
from test_foundation_git import GitFixture

AUTHOR=dict(name='Synthetic Owner',email='owner@example.invalid',date='1700000000 +0000')
class CandidateFixture(GitFixture):
    def setUp(self):
        super().setUp();self.scratch=self.home/'integration';self.scratch.mkdir(mode=0o700)
        self.port=DarwinGit(self.root,self.scratch,self.git)
    def changes(self,data=b'reviewed report\n'):
        (self.root/'report.md').write_bytes(data)
        return {'report.md':dict(path='report.md',kind='regular',mode='100644',size=len(data),sha256=hashlib.sha256(data).hexdigest())},lambda _:iter([data])
    def prepare(self,operation='one',data=b'reviewed report\n'):
        changes,body=self.changes(data)
        return self.port.prepare(operation,changes,body,message='Synthetic accepted report',identity=AUTHOR)

class CandidateTests(CandidateFixture,unittest.TestCase):
    def test_accepted_bytes_match_git_for_common_line_endings(self):
        with self.port.exclusion():
            for i,(auto,eol,attr,data) in enumerate((
                    ('true','native','','one\n'),('input','crlf','text=auto','two\n'),
                    ('false','lf','text','three\n'),('true','lf','-text','four\r\n'),
                    ('false','crlf','','five\r\n'))):
                self.command('config','core.autocrlf',auto)
                self.command('config','core.eol',eol)
                (self.root/'.gitattributes').write_text('report.md '+attr+'\n' if attr else '')
                m=self.prepare(operation='lines'+str(i),data=data.encode())
                self.assertEqual(self.command('hash-object','report.md'),
                                 self.command('rev-parse',m['new']+':report.md'))
                self.assertEqual(data.encode(),self.command('show',m['new']+':report.md'))
                self.port.check(m)
                self.command('add','report.md')
                self.assertEqual(self.command('write-tree'),self.command('rev-parse',m['new']+'^{tree}'))
                self.command('restore','--staged','report.md')

    def test_conversion_matches_git(self):
        data = b'one\r\ntwo\r\nlast'
        for i,(auto,attr) in enumerate((('true',''),('true','text=auto'),('false','text eol=crlf'))):
            self.command('config','core.autocrlf',auto)
            self.command('config','core.safecrlf','true')
            if attr:
                (self.root/'.gitattributes').write_bytes(('report.md '+attr).encode())
                self.command('add','.gitattributes')
                self.command('commit','-qm','Set attributes')
            with self.port.exclusion():
                changes,_ = self.changes(data)
                m = self.port.prepare('round'+str(i),changes,lambda _: iter([data[:4],b'',data[4:]]),
                                      message='Synthetic report',identity=AUTHOR)
                self.port.check(m)
            self.assertEqual(m['line_endings']['report.md']['crlf_count'],2)
            self.assertEqual(self.command('show',m['new']+':report.md'),data.replace(b'\r\n',b'\n'))
            self.command('add','report.md')
            self.assertEqual(self.command('write-tree'),self.command('rev-parse',m['new']+'^{tree}'))
            (self.root/'report.md').unlink()
            self.command('checkout-index','--force','--','report.md')
            self.assertEqual((self.root/'report.md').read_bytes(),data)
            self.command('restore','--staged','report.md')

    def test_unrelated_current_bytes_cannot_qualify_crlf(self):
        self.command('config','core.autocrlf','true')
        changes,body = self.changes(b'accepted\r\n')
        (self.root/'report.md').write_bytes(b'changed\r\n')
        with self.port.exclusion(), self.assertRaisesRegex(RecordError,'git-accepted-files-changed'):
            self.port.prepare('drift',changes,body,message='Report',identity=AUTHOR)
        self.assertFalse((self.scratch/'drift').exists())

    def test_unsafe_conversions(self):
        self.command('config','core.autocrlf','false')
        (self.root/'report.md').write_bytes(b'old\r\n')
        self.command('add','report.md')
        self.command('commit','-qm','Existing CRLF')
        old = self.command('rev-parse','HEAD')
        index = (self.root/'.git/index').read_bytes()
        with self.port.exclusion():
            for n,(auto,attr) in enumerate((('true','text=auto'),('input',''),('true','text eol=lf'))):
                self.command('config','core.autocrlf',auto)
                (self.root/'.gitattributes').write_bytes(('report.md '+attr+'\n' if attr else '').encode())
                with self.assertRaisesRegex(RecordError,'git-line-ending-conversion-required'):
                    self.prepare(operation='reject'+str(n),data=b'after\r\n')
            from colvia.credentials import GitContentRefusal
            with self.assertRaises(GitContentRefusal):
                self.prepare(operation='binary',data=b'bad\0\r\n')
            (self.root/'.gitattributes').write_bytes(b'')
            empty = self.prepare(operation='empty',data=b'')
            self.assertNotIn('line_endings',empty)
        self.assertEqual(self.command('rev-parse','HEAD'),old)
        self.assertEqual((self.root/'.git/index').read_bytes(),index)

    def test_conversion_or_configuration_drift_never_updates_head(self):
        head=self.command('rev-parse','HEAD')
        index=(self.root/'.git/index').read_bytes()
        self.command('config','core.autocrlf','true')
        with self.port.exclusion():
            for i,data in enumerate((b'a\r\nb\n',b'a\r',b'a\rb\r\n')):
                with self.assertRaisesRegex(RecordError,'git-line-ending-conversion-required'):
                    self.prepare(operation='cr'+str(i),data=data)
            m=self.prepare()
            self.command('config','core.safecrlf','true')
            with self.assertRaises(RecordError):self.port.check(m)
            with self.assertRaisesRegex(RecordError,'git-line-ending-conversion-required'):
                self.prepare(operation='safe')
            self.command('config','commit.gpgsign','true')
            with self.assertRaisesRegex(RecordError,'git-config-requires-manual-integration'):
                self.prepare(operation='sign')
        self.assertEqual(head,self.command('rev-parse','HEAD'))
        self.assertEqual(index,(self.root/'.git/index').read_bytes())

    def test_selected_commit_keeps_unrelated_index_and_worktree(self):
        (self.root/'other').write_bytes(b'staged');self.command('add','other');(self.root/'other').write_bytes(b'unstaged')
        original=(self.root/'.git/index').read_bytes();head=self.command('rev-parse','HEAD')
        with self.port.exclusion():
            m=self.prepare();self.assertEqual(original,(self.root/'.git/index').read_bytes());self.assertEqual(head,self.command('rev-parse','HEAD'))
            self.assertEqual(b'report.md\n',self.command('diff-tree','--no-commit-id','--name-only','-r',m['new']))
            owner=self.port.acquire_index(m);self.port.update_ref(m,owner,live=lambda:None,event=lambda *_:None)
            self.port.replace_index(m,owner,live=lambda:None)
        self.assertEqual(m['new'],self.command('rev-parse','HEAD').decode().strip())
        self.assertEqual(b'unstaged',(self.root/'other').read_bytes())
        self.assertEqual(b'other\n',self.command('diff','--cached','--name-only'))
        self.assertEqual(b'staged',self.command('show',':other'))
        data=(self.root/'report.md').read_bytes();(self.root/'report.md').write_bytes(b'X'+data[1:])
        self.assertIn(b'report.md',self.command('diff-files','--name-only'))
    def test_partial_staging_refuses_and_preserves_live_index(self):
        (self.root/'report.md').write_bytes(b'partial');self.command('add','report.md');old=(self.root/'.git/index').read_bytes()
        with self.port.exclusion(),self.assertRaisesRegex(RecordError,'partial-staging'):self.prepare()
        self.assertEqual(old,(self.root/'.git/index').read_bytes());self.assertFalse((self.root/'.git/index.lock').exists())
    def test_hook_appearance_stops_before_ref_mutation(self):
        with self.port.exclusion():
            m=self.prepare();owner=self.port.acquire_index(m)
            hook=self.root/'.git/hooks/pre-commit';hook.write_text('#!/bin/sh\nexit 99\n');hook.chmod(0o700)
            with self.assertRaisesRegex(RecordError,'hooks-require'):self.port.update_ref(m,owner,live=lambda:None,event=lambda *_:None)
            self.assertEqual(m['context']['ref'],self.command('rev-parse','HEAD').decode().strip())
    def test_foreign_lock_is_preserved(self):
        with self.port.exclusion():
            m=self.prepare();lock=self.root/'.git/index.lock';lock.write_bytes(b'foreign')
            with self.assertRaises(FileExistsError):self.port.acquire_index(m)
            self.assertEqual(b'foreign',lock.read_bytes())
    def test_file_changed_after_ref_completes_index_and_keeps_user_edit(self):
        with self.port.exclusion():
            m=self.prepare();owner=self.port.acquire_index(m);self.port.update_ref(m,owner,live=lambda:None,event=lambda *_:None)
            original=(self.root/'.git/index').read_bytes();(self.root/'report.md').write_bytes(b'late edit')
            self.port.replace_index(m,owner,live=lambda:None)
            self.assertNotEqual(original,(self.root/'.git/index').read_bytes())
            self.assertEqual(b'late edit',(self.root/'report.md').read_bytes())
            self.assertEqual(b'reviewed report\n',self.command('show',':report.md'))
            self.assertEqual(b'report.md\n',self.command('diff','--name-only'))
    def test_unborn_branch_refuses_binary_and_accepts_text(self):
        fresh=self.home/'fresh';fresh.mkdir();self.command('init','-q',root=fresh)
        self.root=fresh;self.port=DarwinGit(self.root,self.scratch,self.git)
        with self.port.exclusion():
            with self.assertRaisesRegex(RecordError, 'git-content-uninspectable'):
                self.prepare(data=b'\0\xffbinary')
            m=self.prepare(data=b'reviewed text');self.assertIsNone(m['context']['ref']);self.assertIsNone(m['context']['index'])
            owner=self.port.acquire_index(m);self.port.update_ref(m,owner,live=lambda:None,event=lambda *_:None);self.port.replace_index(m,owner,live=lambda:None)
        self.assertEqual(b'reviewed text',self.command('show','HEAD:report.md'))
    def test_unused_global_filter_allows_exact_bytes_without_running_driver(self):
        cfg=self.home/'global'
        cfg.write_text('[filter "lfs"]\n\tclean = touch invoked\n\trequired = true\n')
        self.git.env['GIT_CONFIG_GLOBAL']=self.port.env['GIT_CONFIG_GLOBAL']=str(cfg)
        attrs=self.root/'.gitattributes'
        attrs.write_text('*.bin filter=lfs\n')
        with self.port.exclusion():
            m=self.prepare()
            owner=self.port.acquire_index(m)
            self.port.update_ref(m,owner,live=lambda:None,event=lambda *_:None)
            self.port.replace_index(m,owner,live=lambda:None)
        self.assertEqual(b'reviewed report\n',self.command('show','HEAD:report.md'))
        self.assertFalse((self.root/'invoked').exists())
        self.assertEqual(b'*.bin filter=lfs\n',attrs.read_bytes())

    def test_active_filter_refuses_in_each_view_without_driver_or_index_effect(self):
        attrs=self.root/'.gitattributes'
        attrs.write_text('report.md filter=custom.media\n')
        self.command('add','.gitattributes')
        self.command('config','filter.custom.media.clean','touch invoked')
        with self.port.exclusion():
            for view in ('worktree','staged','committed'):
                if view=='staged':
                    attrs.write_text('')
                if view=='committed':
                    self.command('commit','-qm','Fixture attributes')
                    self.command('add','.gitattributes')
                head=self.command('rev-parse','HEAD')
                index=(self.root/'.git/index').read_bytes()
                with self.subTest(view=view),self.assertRaisesRegex(RecordError,'transform-not-supported'):
                    self.prepare(operation=view)
                self.assertFalse((self.root/'invoked').exists())
                self.assertEqual(head,self.command('rev-parse','HEAD'))
                self.assertEqual(index,(self.root/'.git/index').read_bytes())

    def test_attributes_and_driver_changes_after_prepare_refuse(self):
        self.command('config','filter.lfs.clean','touch invoked')
        with self.port.exclusion():
            m=self.prepare()
            index=(self.root/'.git/index').read_bytes()
            attrs=self.root/'.git/info/attributes'
            attrs.write_text('report.md filter=lfs\n')
            with self.assertRaisesRegex(RecordError,'transform-not-supported'):self.port.check(m)
            attrs.unlink()
            self.command('config','filter.lfs.required','true')
            with self.assertRaisesRegex(RecordError,'context-changed'):self.port.check(m)
            self.assertFalse((self.root/'invoked').exists())
            self.assertEqual(m['context']['ref'],self.command('rev-parse','HEAD').decode().strip())
            self.assertEqual(index,(self.root/'.git/index').read_bytes())

    def test_attribute_errors_and_ambiguous_drivers_stop(self):
        from unittest.mock import patch
        from colvia.platforms.git_child import Result
        self.command('config','filter.lfs.clean','touch invoked')
        with self.port.exclusion():
            original=self.port.command
            def unsupported(args,**options):
                if any(arg.startswith('--source=') for arg in args):
                    raise RecordError('git-integration-command-failed')
                return original(args,**options)
            with patch.object(self.port,'command',side_effect=unsupported),self.assertRaisesRegex(RecordError,'attributes-unavailable'):
                self.prepare()
            data=self.port._check_attributes(['report.md'])
            for raw,err in ((b'',b''),(data[:-1],b''),(data.replace(b'report.md',b'other.md'),b''),
                            (data.replace(b'filter',b'broken'),b''),(data,b'warning')):
                with patch.object(self.port,'command',return_value=Result(0,raw,err)),self.assertRaisesRegex(RecordError,'attributes-unavailable'):
                    self.port._check_attributes(['report.md'])
            for name in ('unset','unspecified'):
                key='filter.'+name+'.required'
                self.command('config',key,'true')
                with self.assertRaisesRegex(RecordError,'transform-not-supported'):self.prepare()
                self.command('config','--unset',key)
            self.command('config','attr.tree','HEAD')
            with self.assertRaisesRegex(RecordError,'attributes-unavailable'):self.prepare()

    def test_inactive_attribute_transition_does_not_invalidate_commit(self):
        attrs=self.root/'.gitattributes'
        attrs.write_bytes(b'report.md -text\n')
        self.command('add','.gitattributes')
        self.command('commit','-qm','Fixture line policy')
        self.command('config','filter.lfs.required','true')
        attrs.write_bytes(b'')
        changes,body=self.changes()
        changes['.gitattributes']=dict(path='.gitattributes',kind='regular',mode='100644',size=0,sha256=hashlib.sha256(b'').hexdigest())
        with self.port.exclusion():
            m=self.port.prepare('attributes',changes,lambda p: iter([]) if p=='.gitattributes' else body(p),
                                message='Fixture',identity=AUTHOR)
            owner=self.port.acquire_index(m)
            self.port.update_ref(m,owner,live=lambda:None,event=lambda *_:None)
            self.port.check(m,ref='new')
            self.port.replace_index(m,owner,live=lambda:None)
            self.port.check(m,ref='new',index='new')
        self.assertEqual(b'',self.command('show','HEAD:.gitattributes'))

    def test_candidate_attribute_file_cannot_enable_a_hidden_filter(self):
        self.command('config','filter.synthetic.clean','touch invoked')
        changes,body=self.changes()
        raw=b'report.md filter=synthetic\n'
        changes['.gitattributes']=dict(path='.gitattributes',kind='regular',mode='100644',size=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        def content(path):
            return iter([raw]) if path=='.gitattributes' else body(path)
        with self.port.exclusion(),self.assertRaisesRegex(RecordError,'transform-not-supported'):
            self.port.prepare('attributes',changes,content,message='Fixture',identity=AUTHOR)
        self.assertFalse((self.root/'invoked').exists())

if __name__=='__main__':unittest.main()
