"""Windows effect protocol against explicit APFS doubles; not native tests."""
from contextlib import contextmanager
from pathlib import Path
import hashlib,os,stat,tempfile,unittest
from colvia.codec import RecordError,require
from colvia.storage.files import PosixFiles
from colvia.platforms.windows_effects import WindowsEffects
from colvia.platforms.windows_observation import Observer
from colvia.platforms.exclusive import rename
from colvia.platforms.posix import open_directory

class API:
    @contextmanager
    def ancestors(self,path):
        for p in Path(path).parents:require(not p.is_symlink(),'unsafe-ancestor')
        yield
    @contextmanager
    def opened(self,path,**kw):
        path=Path(path);path.lstat();require(not path.is_symlink(),'unsafe-file');yield path
    def state(self,h,path,**kw):
        s=Path(path).lstat();require(not stat.S_ISLNK(s.st_mode),'unsafe-file')
        return dict(identity=(s.st_dev,s.st_ino.to_bytes(16,'little').hex(),int(s.st_birthtime*1_000_000_000)),directory=stat.S_ISDIR(s.st_mode),
                    links=s.st_nlink,size=s.st_size,write=s.st_mtime_ns,change=s.st_ctime_ns)
    def ok(self,x):return x
    def CreateDirectoryW(self,path,_):Path(path).mkdir();return 1
    def FlushFileBuffers(self,h):return 1

class Files(PosixFiles):
    def __init__(self):super().__init__();self.api=API()
    @contextmanager
    def _stream_handle(self,h):
        with h.open('rb') as stream:yield stream

class Move:
    def __init__(self,api):self.api=api;self.count=0
    def move(self,source,target,*,expected,before_effect,event,inherited_creation=None,gate_intent=None):
        source,target=Path(source),Path(target);raw=source.read_bytes();s=self.api.state(source,source)
        require(expected==dict(identity=list(s['identity']),size=len(raw),sha256=hashlib.sha256(raw).hexdigest()),'windows-rename-source-changed')
        before_effect();event('before-native-move');self.count+=1
        a,b=open_directory(source.parent),open_directory(target.parent)
        try:rename(a,source.name,b,target.name)
        finally:os.close(a);os.close(b)
        event('after-native-move')
        if gate_intent is not None:
            current=self.api.state(target,target);return dict(identity=list(current['identity']),size=len(raw),sha256=hashlib.sha256(raw).hexdigest())

class WindowsEffectsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='windows-effects-');base=Path(self.temp.name)
        self.root=base/'project';self.authority=base/'authority';self.root.mkdir();self.authority.mkdir(mode=0o700)
        self.files=Files();self.mover=Move(self.files.api)
        self.port=WindowsEffects(self.root,self.authority,files=self.files,observer=Observer(files=self.files),mover=self.mover)
    def tearDown(self):self.temp.cleanup()
    def entry(self,path,raw):return None if raw is None else dict(path=path,kind='regular',mode='100644',size=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    def use_grouped_port(self):
        self.port = WindowsEffects(self.root, self.authority, files=self.files,
                                   observer=Observer(files=self.files), mover=self.mover, grouped=True)

    def prepare(self,before=b'old',after=b'new',path='report.md'):
        if before is not None:(self.root/path).write_bytes(before)
        with self.port.exclusion():
            return self.port.prepare('apply',[dict(path=path,pre=self.entry(path,before),post=self.entry(path,after))],lambda _:iter([after]))
    def test_creation_time_exception_is_scoped_to_native_alias_with_exact_id(self):
        port=WindowsEffects(self.root,self.authority,files=self.files,observer=Observer(files=self.files),
                            mover=self.mover,native_entries=True)
        before=[4,'a'*32,70];after=[4,'b'*32,80];inherited=[4,'b'*32,70]
        for name in ('colvia.exe','colvia-manage.exe'):
            item=dict(path=name,pre_native=before,post_native=after)
            self.assertTrue(port.published_identity(item,inherited))
            self.assertFalse(self.port.published_identity(item,inherited))
            self.assertFalse(port.published_identity(item,[4,'a'*32,70]))
            self.assertFalse(port.published_identity(item,[5,'b'*32,70]))
            self.assertFalse(port.published_identity(dict(item,path='nested/'+name),inherited))
            self.assertFalse(port.published_identity(dict(item,pre_native=None),inherited))
    def test_group_replacement_only_admits_exact_post_id_and_original_creation_time(self):
        port=WindowsEffects(self.root,self.authority,files=self.files,observer=Observer(files=self.files),
                            mover=self.mover,grouped=True)
        staged=[4,'b'*32,80]
        item=dict(path='report.md',pre_native=[4,'a'*32,70],post_native=staged)
        self.assertEqual(70,port.inherited_creation(item))
        self.assertTrue(port.published_identity(item,staged))
        self.assertTrue(port.published_identity(item,[4,'b'*32,70]))
        self.assertFalse(port.published_identity(item,[5,'b'*32,70]))
        self.assertFalse(port.published_identity(item,[4,'a'*32,70]))
        self.assertFalse(port.published_identity(item,[4,'b'*32,60]))
        self.assertFalse(port.published_identity(dict(item,pre_native=None),[4,'b'*32,70]))
        self.assertFalse(self.port.published_identity(item,[4,'b'*32,70]))

    def test_connection_tunneling_requires_exact_staged_id_for_both_guides(self):
        from colvia.platforms.windows_connect import WindowsConnect, WindowsDetach, WindowsRebind
        from unittest.mock import Mock

        for cls, locator in ((WindowsConnect,'project'),(WindowsConnect,'git'),
                             (WindowsRebind,'project'),(WindowsDetach,'project')):
            wrapper = object.__new__(cls)
            wrapper.locations = {'project':self.root,'locator':self.root/locator}
            for name in ('AGENTS.md','CLAUDE.md','colvia.cmd'):
                step = dict(root='project',role='entry',path=name)
                with self.subTest(port=cls.__name__, locator=locator, file=name):
                    wrapper._port = Mock(return_value=self.port)
                    wrapper._step_port(step)
                    self.assertEqual(wrapper._port.call_args.kwargs, {'connection_entry':name!='colvia.cmd'})
                    self.port.connection_entry = name!='colvia.cmd'
                    item = dict(path=name,pre_native=[4,'a'*32,70],post_native=[4,'b'*32,80])
                    self.assertEqual(self.port.published_identity(item,[4,'b'*32,70]), name!='colvia.cmd')
                    self.assertFalse(self.port.published_identity(item,[4,'a'*32,70]))
                    self.assertFalse(self.port.published_identity(item,[5,'b'*32,70]))
                    self.assertFalse(self.port.published_identity(item,[4,'b'*32,91]))
                    self.assertFalse(self.port.published_identity(dict(item,pre_native=None),[4,'b'*32,70]))
            wrapper._port = Mock(return_value=self.port)
            wrapper._step_port(dict(root='locator',role='locator',path='AGENTS.md'))
            self.assertFalse(wrapper._port.call_args.kwargs['connection_entry'])

    def test_replace_preserves_original_and_repeated_inspection_does_not_move(self):
        m=self.prepare()
        with self.port.exclusion():
            self.assertEqual('pre',self.port.state(m,0));self.port.apply_one(m,0);self.assertEqual('post',self.port.state(m,0))
            self.port.apply_one(m,0);self.assertEqual(2,self.mover.count)
        self.assertEqual(b'new',(self.root/'report.md').read_bytes())
        self.assertEqual(b'old',(self.authority/'effects/apply/000000.original').read_bytes())
    def test_guard_can_reobserve_files_before_opening_rename_handle(self):
        from unittest.mock import patch
        manifest=self.prepare()
        captured=[]
        native_move=self.mover.move
        moving=False

        def move(*args, **options):
            nonlocal moving
            moving=True
            try:
                return native_move(*args,**options)
            finally:
                moving=False

        def observe():
            self.assertFalse(moving,"observer cannot reopen a Windows DELETE handle")
            captured.append(self.port.state(manifest,0))

        with self.port.exclusion(),patch.object(self.mover,'move',side_effect=move):
            self.port.apply_one(manifest,0,before_effect=observe)
            self.assertEqual('post',self.port.state(manifest,0))
        self.assertEqual(['pre','evacuated'],captured)

    def test_cancel_is_affirmative_only_while_all_pre(self):
        manifest=self.prepare()
        with self.port.exclusion():
            self.assertIs(True,self.port.cancellable(manifest,0))
            self.port.apply_one(manifest,0)
            with self.assertRaisesRegex(RecordError,'worker-cancel-requires-all-pre'):
                self.port.cancellable(manifest,0)

    def test_retained_original_can_be_checked_after_current_entry_changes(self):
        m=self.prepare()
        with self.port.exclusion():
            self.port.apply_one(m,0);self.assertTrue(self.port.retained_original_matches(m,0))
            (self.root/'report.md').write_bytes(b'separate reverse result')
            self.assertTrue(self.port.retained_original_matches(m,0))
            (self.authority/'effects/apply/000000.original').write_bytes(b'late write')
            self.assertFalse(self.port.retained_original_matches(m,0))

    def test_crash_after_evacuate_inspects_then_explicit_continuation(self):
        m=self.prepare()
        def crash(name):
            if name=='after-native-move':raise RuntimeError('synthetic crash')
        with self.port.exclusion():
            with self.assertRaises(RuntimeError):self.port.apply_one(m,0,event=crash)
            self.assertEqual('evacuated',self.port.state(m,0));self.assertEqual(1,self.mover.count)
            self.port.apply_one(m,0);self.assertEqual('post',self.port.state(m,0))
    def test_competing_destination_and_original_remain(self):
        m=self.prepare()
        def race(name):
            if name=='after-native-move':(self.root/'report.md').write_bytes(b'other editor')
        with self.port.exclusion():
            with self.assertRaisesRegex(RecordError,'destination-occupied'):self.port.apply_one(m,0,event=race)
            with self.assertRaisesRegex(RecordError,'effect-path-unknown'):self.port.state(m,0)
        self.assertEqual(b'other editor',(self.root/'report.md').read_bytes())
        self.assertEqual(b'old',(self.authority/'effects/apply/000000.original').read_bytes())
        self.assertEqual(b'new',(self.authority/'effects/apply/000000.post').read_bytes())
    def test_changed_original_after_crash_blocks_completion(self):
        self.use_grouped_port()
        m=self.prepare()
        def crash(name):
            if name=='after-native-move':raise RuntimeError('crash')
        with self.port.exclusion():
            with self.assertRaises(RuntimeError):self.port.apply_one(m,0,event=crash)
            (self.authority/'effects/apply/000000.original').write_bytes(b'late write')
            self.assertEqual(dict(state='evacuated', retained_original_modified=True), self.port.inspect_state(m, 0))
            with self.assertRaisesRegex(RecordError, 'effect-evacuated-file-changed'):
                self.port.state(m, 0)
            with self.assertRaisesRegex(RecordError,'evacuated-file-changed'):self.port.apply_one(m,0)
        self.assertEqual(1,self.mover.count)
        self.assertFalse((self.root/'report.md').exists())
        self.assertEqual(b'late write', (self.authority/'effects/apply/000000.original').read_bytes())
        self.assertEqual(b'new', (self.authority/'effects/apply/000000.post').read_bytes())

    def test_group_unrecorded_install_recovers_and_final_state_rechecks_original(self):
        self.use_grouped_port()
        manifest = self.prepare()
        original = self.authority/'effects/apply/000000.original'
        target = self.root/'report.md'

        def stop_after_install(event):
            if event == 'after-native-move' and self.mover.count == 2:
                raise RuntimeError('synthetic interruption after installation')

        with self.port.exclusion():
            self.assertEqual('pre', self.port.state(manifest, 0))
            with self.assertRaisesRegex(RuntimeError, 'synthetic interruption'):
                self.port.apply_one(manifest, 0, event=stop_after_install)
            self.assertEqual('post', self.port.state(manifest, 0))
            self.port.apply_one(manifest, 0)
            self.assertEqual('post', self.port.state(manifest, 0))

            # A write after synchronization must still block final publication.
            original.write_bytes(b'OLD')
            self.assertEqual(dict(state='post', retained_original_modified=True), self.port.inspect_state(manifest, 0))
            with self.assertRaisesRegex(RecordError, 'effect-evacuated-file-changed'):
                self.port.state(manifest, 0)
            with self.assertRaisesRegex(RecordError, 'effect-evacuated-file-changed'):
                self.port.apply_one(manifest, 0)
            with self.assertRaisesRegex(RecordError, 'effect-post-state-required'):
                self.port.sync(manifest, 0)

        self.assertEqual(2, self.mover.count)
        self.assertEqual(b'new', target.read_bytes())
        self.assertEqual(b'OLD', original.read_bytes())

    def test_group_delete_requires_same_retained_original_identity_and_content(self):
        self.use_grouped_port()
        manifest = self.prepare(after=None)
        original = self.authority/'effects/apply/000000.original'
        held = original.with_name('original-identity')

        with self.port.exclusion():
            self.port.apply_one(manifest, 0)
            self.assertEqual('post', self.port.state(manifest, 0))
            original.write_bytes(b'late delete edit')
            with self.assertRaisesRegex(RecordError, 'effect-evacuated-file-changed'):
                self.port.state(manifest, 0)
            original.rename(held)
            original.write_bytes(b'old')
            with self.assertRaisesRegex(RecordError, 'effect-evacuated-file-changed'):
                self.port.state(manifest, 0)

        self.assertEqual(1, self.mover.count)
        self.assertFalse((self.root/'report.md').exists())
        self.assertEqual(b'old', original.read_bytes())
        self.assertEqual(b'late delete edit', held.read_bytes())

    def test_create_nested_and_delete_keep_distinct_states(self):
        m=self.prepare(before=None,path='new/report.md')
        with self.port.exclusion():self.port.apply_one(m,0);self.assertEqual('post',self.port.state(m,0))
        self.assertEqual(b'new',(self.root/'new/report.md').read_bytes())
    def test_delete_retains_original(self):
        m=self.prepare(after=None)
        with self.port.exclusion():self.port.apply_one(m,0);self.assertEqual('post',self.port.state(m,0))
        self.assertFalse((self.root/'report.md').exists());self.assertEqual(1,self.mover.count)
    def test_changed_target_refuses_before_any_move(self):
        m=self.prepare();(self.root/'report.md').write_bytes(b'changed')
        with self.port.exclusion(),self.assertRaisesRegex(RecordError,'effect-path-unknown'):self.port.apply_one(m,0)
        self.assertEqual(0,self.mover.count)
    def test_executable_mode_never_silently_collapsed(self):
        post={**self.entry('script',b'new'),'mode':'100755'}
        with self.port.exclusion(),self.assertRaisesRegex(RecordError,'mode-unavailable'):
            self.port.prepare('bad',[dict(path='script',pre=None,post=post)],lambda _:iter([b'new']))
    def test_symlink_ancestor_refuses(self):
        (self.root/'link').symlink_to(self.authority)
        with self.port.exclusion(),self.assertRaisesRegex(RecordError,'unsafe-file'):
            self.port.prepare('bad',[dict(path='link/a',pre=None,post=self.entry('link/a',b'new'))],lambda _:iter([b'new']))

if __name__=='__main__':unittest.main()
