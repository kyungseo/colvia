"""Portable Windows observation algorithm cases, not native handle qualification."""
from pathlib import Path
from contextlib import contextmanager
import os,stat,tempfile,unittest,hashlib
from unittest.mock import patch
from types import SimpleNamespace
from colvia.codec import RecordError,require
from colvia.platforms.windows_observation import Observer
from colvia.platforms.posix import ObservationBudget
from colvia.storage.authority import Authority
from colvia.bodies import body_bytes


class IdentityDouble:
    @contextmanager
    def ancestors(self,path):
        for p in Path(path).parents:require(not p.is_symlink(),'windows-reparse-or-changing-file')
        yield
    @contextmanager
    def opened(self,path,**kwargs):
        Path(path).lstat();yield Path(path)
    def state(self,h,path,*,opaque_symlink=False,path_spelling=None):
        s=h.lstat();link=stat.S_ISLNK(s.st_mode)
        require(not link or opaque_symlink,'windows-reparse-or-changing-file')
        return dict(identity=(s.st_dev,str(s.st_ino),0),directory=stat.S_ISDIR(s.st_mode),symlink=link,
                    links=s.st_nlink,size=s.st_size,write=s.st_mtime_ns,change=s.st_ctime_ns)


class FilesDouble:
    api=IdentityDouble()
    @contextmanager
    def _stream_handle(self,handle):
        with handle.open('rb') as stream:yield stream


class WindowsObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='windows-observe-');self.base=Path(self.tmp.name)
        self.root=self.base/'project';self.root.mkdir();(self.root/'report.md').write_bytes(b'unchanged\r\n')
        self.port=Observer(files=FilesDouble());self.budget=ObservationBudget(100,100000)
    def tearDown(self):self.tmp.cleanup()
    def snapshot(self,**kw):return self.port.snapshot(self.root,self.budget,**kw)

    def test_scoped_git_prunes_whole_folder_but_never_overlaps(self):
        from types import SimpleNamespace
        from colvia.outside_observation import NestedRepositories
        child = self.root/'vendor'
        marker = child/'.git'
        (marker/'objects').mkdir(parents=True)
        (marker/'refs').mkdir()
        (marker/'HEAD').write_bytes(b'ref: refs/heads/main\n')
        (child/'hidden').write_bytes(b'no')
        def cut(paths=(),index=()):
            return NestedRepositories(('report.md',),paths,index,
                    SimpleNamespace(root=SimpleNamespace(path=str(self.root)),members=()),())
        def walk(exclusions):
            return self.snapshot(reject_nested_git=True,repositories=exclusions)
        gate = cut()
        view = walk(gate)
        gate.finish_pass()
        self.assertIn('vendor',gate.previous)
        self.assertFalse(any(s.native_path.startswith('vendor/') for s in view.inventory))
        self.assertFalse(any(e['path'].startswith('vendor/') for e in view.entries))
        for blocked in (cut(['vendor/prior']),cut(['Vendor/new']),cut(index=['vendor/existing'])):
            with self.assertRaisesRegex(RecordError,'boundary-swallows-protected'):
                walk(blocked)
        marker.rename(child/'old')
        with self.assertRaisesRegex(RecordError,'structural-boundary-changed'):
            walk(gate)

    def test_regular_bytes_git_modes_and_selected_match(self):
        modes={'report.md':'100755'};view=self.snapshot(modes=modes,git_algorithm='sha1')
        expected=dict(path='report.md',kind='regular',mode='100755',size=11,sha256=hashlib.sha256(b'unchanged\r\n').hexdigest())
        self.assertEqual((expected,),view.entries)
        self.assertEqual(view.entries,self.port.selected(self.root,{'report.md','absent'},byte_limit=100,modes=modes))
        self.assertEqual(hashlib.sha1(b'blob 11\0unchanged\r\n').hexdigest(),view.git_blobs[0][1])

    def test_spellings_expire_on_success_and_native_refusal(self):
        from colvia.storage.windows import API

        class RecordingAPI(IdentityDouble):
            def __init__(self):
                self.caches = []
                self.refuse = False
                self.leaf_events = []

            def observation_spellings(self):
                cache = API.observation_spellings()
                self.caches.append(cache)
                return cache

            @contextmanager
            def opened(self, path, **kwargs):
                self.leaf_events.append(('open', path, kwargs.get('path_spelling')))
                with super().opened(path, **kwargs) as handle:
                    yield handle

            def state(self, handle, path, *, opaque_symlink=False, path_spelling=None):
                self.leaf_events.append(('state', path, path_spelling))
                return super().state(handle, path, opaque_symlink=opaque_symlink)

            @contextmanager
            def ancestors(self, path, *, spellings=None):
                if spellings is not None:
                    spellings(r'C:\synthetic')
                    if self.refuse:
                        raise RecordError('windows-parent-not-directory')
                with super().ancestors(path):
                    yield

        api = RecordingAPI()
        self.port.api = api
        self.snapshot()
        leaf = self.root / 'report.md'
        self.assertEqual(
            [(kind, api.caches[0]) for kind in ('open', 'state', 'open', 'state', 'state', 'state')],
            [(kind, memo) for kind, path, memo in api.leaf_events if path == leaf])
        api.refuse = True
        with self.assertRaisesRegex(RecordError, 'windows-parent-not-directory'):
            self.snapshot()
        self.assertEqual(len(api.caches), 2)
        self.assertIsNot(*api.caches)
        for cache in api.caches:
            self.assertEqual(cache._known, {})
            self.assertEqual(cache._utf16_bytes, 0)

    def test_distinct_native_unicode_aliases_refuse_logical_collapse(self):
        @contextmanager
        def aliases(_):yield iter([SimpleNamespace(name='é.txt'),SimpleNamespace(name='e\u0301.txt')])
        with patch('colvia.platforms.windows_observation.os.scandir',aliases),self.assertRaisesRegex(RecordError,'path-collision'):self.snapshot()

    def test_metadata_is_bounded_and_rejects_hardlink(self):
        path=self.root/'report.md'
        self.assertEqual(b'unchanged\r\n',self.port.read_file(path,100))
        with self.assertRaisesRegex(RecordError,'unsafe-metadata-file'):self.port.read_file(path,1)
        os.link(path,self.root/'alias')
        with self.assertRaisesRegex(RecordError,'unsafe-metadata-file'):self.port.read_file(path,100)

    def test_both_git_launch_paths_hold_the_selected_executable_guard(self):
        from dataclasses import asdict
        from colvia.adapters import git
        from colvia.platforms.git_candidate import GitCandidate

        raw = bytearray(128)
        raw[:2] = b'MZ'
        raw[60:64] = (80).to_bytes(4, 'little')
        raw[80:84] = b'PE\x00\x00'
        executable = self.root / 'selected.exe'
        executable.write_bytes(raw)
        os.link(executable, self.root / 'other-name.exe')
        tool = git.Git.__new__(git.Git)
        tool.executable, tool.env = executable, {}
        native_guard = self.port.opened_git_executable
        with native_guard(executable) as observed:
            tool.stamp, tool.sha256 = observed

        active = []
        launches = []

        @contextmanager
        def tracked(path):
            with native_guard(path) as observed:
                active.append(observed)
                try:
                    yield observed
                finally:
                    active.pop()

        def launch(argv, **_):
            self.assertEqual([(tool.stamp, tool.sha256)], active)
            self.assertEqual(str(executable), argv[0])
            launches.append(argv)
            return SimpleNamespace(code=0)

        candidate = GitCandidate()
        candidate.root, candidate.scratch, candidate.git = self.root, self.base / 'scratch', tool
        candidate.env = {}
        candidate.children = SimpleNamespace(run=launch)
        (candidate.scratch / 'hooks').mkdir(parents=True)
        root_location = self.port.location(self.root)
        candidate.root_identity = asdict(root_location)

        with (patch.object(git.sys, 'platform', 'win32'),
              patch('colvia.platforms.windows_observation.Observer', return_value=self.port),
              patch.object(self.port, 'opened_git_executable', side_effect=tracked),
              patch.object(git, 'file_stamp', return_value=tool.stamp),
              patch.object(git, 'run', side_effect=launch),
              patch('colvia.platforms.git_candidate.location', return_value=root_location)):
            tool._run(self.root, ('--version',))
            candidate.command(['--version'])
            self.assertEqual(2, len(launches))
            self.assertFalse(active)

            replacement = self.root / 'replacement.exe'
            replacement.write_bytes(raw)
            os.replace(replacement, executable)
            for command in (lambda: tool._run(self.root, ('--version',)),
                            lambda: candidate.command(['--version'])):
                with self.assertRaisesRegex(RecordError, 'git-executable-changed'):
                    command()
            self.assertEqual(2, len(launches))
            self.assertFalse(active)

    def test_ignore_cannot_hide_previously_protected_path(self):
        self.assertEqual((),self.snapshot(admit=lambda _:False).entries)
        self.assertEqual(1,len(self.snapshot(admit=lambda _:False,protected={'report.md'}).entries))

    def test_exact_boundary_and_protected_conflict(self):
        nested=self.root/'nested';nested.mkdir();(nested/'.git').write_text('synthetic')
        identity=self.port.location(nested);boundary={'nested':(identity.volume,identity.file_id)}
        view=self.snapshot(boundaries=boundary,reject_nested_git=True);self.assertEqual(1,len(view.entries))
        with self.assertRaisesRegex(RecordError,'boundary-swallows-protected'):self.snapshot(boundaries=boundary,protected={'nested/keep'})
        with self.assertRaisesRegex(RecordError,'structural-boundary-changed'):self.snapshot(boundaries={'nested':('wrong','wrong')})
        with self.assertRaisesRegex(RecordError,'unregistered-nested-git'):self.snapshot(reject_nested_git=True)

    def test_strict_nested_git_marker_comparison_is_case_insensitive(self):
        for index, name in enumerate(('.git', '.GIT', '.GiT')):
            with self.subTest(name=name):
                root = self.root / str(index)
                marker = root / 'nested' / name
                marker.mkdir(parents=True)
                (marker / 'item').write_bytes(b'synthetic')
                (root / '.gitignore').write_bytes(b'ordinary')
                self.assertEqual(['.gitignore', f'nested/{name}/item'],
                                 [e['path'] for e in self.port.snapshot(root, self.budget).entries])
                with self.assertRaisesRegex(RecordError, 'unregistered-nested-git'):
                    self.port.snapshot(root, self.budget, reject_nested_git=True)
                with self.assertRaisesRegex(RecordError, 'progress-nested-project'):
                    self.port.selected(root, [f'nested/{name}/item'], byte_limit=100, verify_path=True)

    def test_strict_root_git_marker_keeps_only_proved_boundary(self):
        marker = self.root / '.GIT'
        marker.mkdir()
        (marker / 'internal').write_bytes(b'synthetic')
        native = self.port.location(marker)
        proof = (native.volume, native.file_id)
        options = dict(reject_nested_git=True, boundaries={'.git': proof})
        self.assertEqual(['report.md'], [e['path'] for e in self.snapshot(**options).entries])
        self.assertEqual(['report.md'], [e['path'] for e in self.snapshot(
            reject_nested_git=True, boundaries={'.GIT': proof, '.git': ('other', 'other')}).entries])
        with self.assertRaisesRegex(RecordError, 'boundary-swallows-protected'):
            self.snapshot(protected={'.Git/config'}, **options)
        with self.assertRaisesRegex(RecordError, 'unregistered-nested-git'):
            self.snapshot(reject_nested_git=True)
        with self.assertRaisesRegex(RecordError, 'structural-boundary-changed'):
            self.snapshot(reject_nested_git=True, boundaries={'.git': ('other', 'other')})

    def test_strict_root_git_marker_refuses_link_even_with_matching_identity(self):
        marker = self.root / '.GIT'
        marker.symlink_to(self.base / 'missing')
        info = self.port.api.state(marker, marker, opaque_symlink=True)
        proof = self.port.identity(info)
        with self.assertRaisesRegex(RecordError, 'structural-boundary-changed'):
            self.snapshot(reject_nested_git=True, boundaries={'.git': proof})

    def test_root_git_marker_collision_refuses_before_boundary_pruning(self):
        from contextlib import nullcontext

        listing = [SimpleNamespace(name='.GIT'), SimpleNamespace(name='.git')]
        with patch('colvia.platforms.windows_observation.os.scandir',
                   side_effect=lambda _: nullcontext(iter(listing))):
            with self.assertRaisesRegex(RecordError, 'path-collision'):
                self.snapshot(reject_nested_git=True, boundaries={'.git': ('other', 'other')})

    def test_symlink_leaf_is_opaque_and_ancestor_never_followed(self):
        outside=self.base/'outside';outside.mkdir();(outside/'secret').write_text('never read')
        (self.root/'link').symlink_to(outside)
        view=self.snapshot();self.assertEqual({'report.md','link'},{e['path'] for e in view.entries})
        self.assertEqual('symlink',next(e for e in view.entries if e['path']=='link')['kind'])
        with self.assertRaisesRegex(RecordError,'windows-reparse-or-changing-file'):
            self.port.selected(self.root,{'link/secret'},byte_limit=100)

    def test_alias_collision_and_limits_refuse(self):
        @contextmanager
        def aliased(_):yield iter([SimpleNamespace(name='report.md'),SimpleNamespace(name='REPORT.md')])
        with patch('colvia.platforms.windows_observation.os.scandir',aliased),self.assertRaisesRegex(RecordError,'path-collision'):self.snapshot()
        with self.assertRaisesRegex(RecordError,'observation-byte-limit'):
            self.port.snapshot(self.root,ObservationBudget(100,1))
        with self.assertRaisesRegex(RecordError,'observation-cancelled'):self.snapshot(cancelled=lambda:True)

    def test_changed_file_during_read_refuses(self):
        class Changed(FilesDouble):
            @contextmanager
            def _stream_handle(inner,handle):
                with handle.open('rb') as stream:yield stream
                handle.write_bytes(b'changed concurrently')
        with self.assertRaisesRegex(RecordError,'file-observation-changed'):
            Observer(files=Changed()).snapshot(self.root,self.budget)

    def test_capture_retains_exact_body_and_refuses_wrong_digest(self):
        observed=self.snapshot().entries[0]
        authority=Authority.create(self.base/'authority',project='synthetic',instance='local',generation='one');store=authority.store()
        try:
            store.begin_import('capture','fixture')
            ref,raw=self.port.capture(self.root,'report.md',observed,store,'capture')
            # Ingested chunks remain unpublished until the Work's atomic root commit.
            self.assertEqual('body.complete',ref.kind)
            self.assertEqual(b'unchanged\r\n',b''.join(body_bytes(ref,lambda r:raw if r==ref else store.load(r,import_id='capture'))))
            with self.assertRaises(RecordError):self.port.capture(self.root,'report.md',dict(observed,sha256='0'*64),store,'capture')
        finally:store.close()


class DirectoryComparisonTests(unittest.TestCase):
    tearDown = WindowsObservationTests.tearDown
    snapshot = WindowsObservationTests.snapshot
    def setUp(self):
        WindowsObservationTests.setUp(self)
        from colvia.platforms.windows_directory import WindowsStamp

        class APIWithAttributes(IdentityDouble):
            def __init__(self):
                self.opened_paths = []

            @contextmanager
            def opened(self,path,**options):
                self.opened_paths.append(Path(path))
                with super().opened(path,**options) as handle:
                    yield handle

            def state(self,handle,path,*,opaque_symlink=False,path_spelling=None,observed_attributes=None):
                info = super().state(handle,path,opaque_symlink=opaque_symlink)
                if observed_attributes is not None:
                    observed_attributes.append(0x10 if info['directory'] else 0x20)
                return info

        self.api = APIWithAttributes()
        self.port.api = self.api

        def listing(directory,native,info,limit,spellings,*,listing_handle=None):
            stamps = {}
            for name in self.port.names(directory,limit):
                path = directory/name
                attributes = []
                native_name = native+'/'+name if native else name
                state = self.api.state(path,path,opaque_symlink=True,observed_attributes=attributes)
                stamp = self.port.stamp(native_name,state,attributes[0])
                self.assertIs(type(stamp),WindowsStamp)
                stamps[name] = stamp
            return stamps

        self.port._directory_stamps = listing

    def hint(self,scope=()):
        from colvia.platforms.windows_plan_inventory import PlanInventory
        base = self.snapshot(remember_inventory=True)
        return PlanInventory(base.root,{},None,{},"policy",
                             {s.native_path:s for s in base.inventory},
                             {e['path']:e for e in base.entries},frozenset(scope))

    def test_directory_reuse_does_not_open_unchanged_regular_leaf(self):
        other = self.root/'other.md'
        other.write_text('unchanged outside scope')
        hint = self.hint({'report.md'})
        expected = self.snapshot()
        self.api.opened_paths.clear()
        actual = self.snapshot(plan_inventory=hint)
        self.assertEqual(expected.entries,actual.entries)
        self.assertEqual(expected.bytes_read,actual.bytes_read)
        self.assertIn(self.root/'report.md',self.api.opened_paths)
        self.assertNotIn(other,self.api.opened_paths)

    def test_plan_recheck_defers_an_invisible_out_of_scope_lock_to_full_observation(self):
        from colvia.platforms.windows_plan_inventory import for_plan_recheck

        approved = self.root/'report.md'
        outside = self.root/'other.md'
        outside.write_text('unchanged outside scope')
        expected = self.snapshot(remember_inventory=True)
        observed = SimpleNamespace(snapshot=expected, topology=SimpleNamespace(kind='plain', root=expected.root, common=None, gitdir=None),
                                   structural=SimpleNamespace(boundaries={}), policy=SimpleNamespace(digest='policy'))
        hint = for_plan_recheck(None, observed, frozenset({'report.md'}))
        self.assertIsNotNone(hint)
        self.api.opened_paths.clear()
        with patch.object(self.port,'regular',wraps=self.port.regular) as reads:
            actual = self.snapshot(plan_inventory=hint)
        self.assertEqual(expected.entries,actual.entries)
        self.assertEqual(expected.bytes_read,actual.bytes_read)
        self.assertNotIn(outside,self.api.opened_paths)
        self.assertEqual([call.args[0] for call in reads.call_args_list],[approved])

        opened = self.port.opened
        def deny_outside_body_access(path,**options):
            if path==outside and options.get('read'):
                raise PermissionError('fixture read-share refusal')
            return opened(path,**options)

        with patch.object(self.port,'opened',side_effect=deny_outside_body_access):
            self.assertEqual(self.snapshot(plan_inventory=hint).entries, expected.entries)
            with self.assertRaisesRegex(PermissionError,'read-share refusal'):
                self.snapshot()
        self.assertEqual(self.snapshot().entries, expected.entries)

    def test_visible_edits_additions_and_deletions_remain_in_the_first_check(self):
        remove = self.root/'remove.md'
        remove.write_text('remove')
        hint = self.hint()
        remove.unlink()
        (self.root/'added.md').write_text('added')
        (self.root/'report.md').write_text('visibly changed')
        fast = self.snapshot(plan_inventory=hint)
        self.assertEqual(self.snapshot().entries,fast.entries)
        self.assertEqual({'added.md','report.md'},{e['path'] for e in fast.entries})

    def test_fast_listing_preserves_case_fold_and_name_change_refusals(self):
        first = self.hint()
        listing = self.port._directory_stamps

        def collision(folder, native, info, limit, spellings):
            stamps = listing(folder, native, info, limit, spellings)
            if folder == self.root:
                stamps['REPORT.MD'] = stamps['report.md']
            return stamps

        self.port._directory_stamps = collision
        with self.assertRaisesRegex(RecordError, 'path-collision'):
            self.snapshot(plan_inventory=first)

        root_calls = 0

        def names_changed(folder, native, info, limit, spellings):
            nonlocal root_calls
            stamps = listing(folder, native, info, limit, spellings)
            if folder == self.root:
                root_calls += 1
                if root_calls == 2:
                    stamps.pop('report.md')
            return stamps

        self.port._directory_stamps = names_changed
        with self.assertRaisesRegex(RecordError, 'directory-observation-changed'):
            self.snapshot(plan_inventory=first)

    def test_fast_child_keeps_authority_checks_and_closes_handles(self):
        child = self.root/'nested'
        grandchild = child/'deep'
        grandchild.mkdir(parents=True)
        structural = self.root/'colvia.cmd'
        structural.mkdir()
        (child/'other.md').write_text('unchanged nested file')
        (grandchild/'third.md').write_text('unchanged grandchild file')
        hint = self.hint({'report.md'})
        expected = self.snapshot()
        listing = self.port._directory_stamps
        del self.port._directory_stamps
        native_opened = self.api.opened
        native_state = self.api.state

        for case, refusal in (
            ('normal', None),
            ('combined-denied', None),
            ('legacy-denied', PermissionError),
            ('strict-path', 'windows-final-path-mismatch'),
            ('not-directory', 'workspace-not-directory'),
            ('late-reparse', 'windows-reparse-or-changing-file'),
            ('late-identity', 'file-observation-changed'),
            ('entry-limit', 'observation-entry-limit'),
            ('collision', 'path-collision'),
            ('cancel', 'observation-cancelled'),
        ):
            with self.subTest(case=case):
                attempts = []
                active = []
                successful = []
                released = []
                first_listing_complete = False
                final_listing_complete = False

                @contextmanager
                def opened(path, **options):
                    item = Path(path), options.get('access')
                    attempts.append(item)
                    if item[0] == grandchild:
                        self.assertNotIn((child, 0x81),active)
                    if item == (child, 0x81) and case in ('combined-denied', 'legacy-denied'):
                        raise PermissionError(13, 'combined access refused')
                    if (item == (child, 0x80) and case == 'legacy-denied' and
                            (child, 0x81) in attempts):
                        raise PermissionError(5, 'legacy attribute access refused')
                    with native_opened(path,**options) as handle:
                        active.append(item)
                        successful.append(item)
                        try:
                            yield handle
                        finally:
                            self.assertEqual(active.pop(), item)
                            released.append(item)

                def state(handle,path,**options):
                    info = native_state(handle,path,**options)
                    if path == child and not options.get('opaque_symlink'):
                        if (child, 0x81) in active:
                            if case == 'strict-path':
                                raise RecordError('windows-final-path-mismatch')
                            if case == 'not-directory':
                                return {**info,'directory':False}
                        if final_listing_complete:
                            if case == 'late-reparse':
                                raise RecordError('windows-reparse-or-changing-file')
                            if case == 'late-identity':
                                volume, file_id, created = info['identity']
                                return {**info,'identity':(volume,file_id,created+1)}
                    return info

                def read_listing(api,handle,native,volume,limit):
                    nonlocal first_listing_complete,final_listing_complete
                    if handle == child:
                        if (child, 0x81) in active:
                            if case == 'entry-limit':
                                raise RecordError('observation-entry-limit')
                            if case == 'collision':
                                raise RecordError('path-collision')
                            first_listing_complete = True
                        elif first_listing_complete:
                            final_listing_complete = True
                    return listing(handle,native,None,limit,None)

                with (
                    patch.object(self.api,'opened',opened),
                    patch.object(self.api,'state',state),
                    patch('colvia.platforms.windows_observation.directory_stamps',read_listing),
                ):
                    def snapshot():
                        return self.snapshot(plan_inventory=hint,
                                             cancelled=lambda: case == 'cancel' and first_listing_complete)

                    if refusal is None:
                        self.assertEqual(snapshot().entries,expected.entries)
                        child_attempts = [access for path,access in attempts if path == child]
                        self.assertEqual(child_attempts,[0x80,0x81,1] if case == 'normal'
                                         else [0x80,0x81,0x80,1,1])
                        self.assertEqual([access for path,access in attempts if path == grandchild],
                                         [0x80,0x81,1])
                    elif refusal is PermissionError:
                        with self.assertRaises(PermissionError) as caught:
                            snapshot()
                        self.assertEqual(caught.exception.errno,5)
                    else:
                        with self.assertRaisesRegex(RecordError,refusal):
                            snapshot()
                        self.assertEqual(attempts.count((child,0x80)),1)
                self.assertNotIn((self.root,0x81),attempts)
                self.assertNotIn((structural,0x81),attempts)
                self.assertEqual(active,[])
                self.assertCountEqual(successful,released)

    def test_disk_hint_requires_exact_ids_and_intact_bytes(self):
        from dataclasses import asdict
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        from colvia.binding import Topology
        from colvia.observation import Policy
        from colvia.platforms.structural import StructuralProof
        from colvia.platforms.windows_plan_inventory import load, remember

        snapshot = self.snapshot(remember_inventory=True)
        observation = SimpleNamespace(snapshot=snapshot,
            topology=Topology('plain', snapshot.root),
            structural=StructuralProof({}, frozenset(), frozenset()),
            policy=Policy((), (), 'plain-observation-v1'))
        store = SimpleNamespace(path=self.base/'store.sqlite3')
        plan = SimpleNamespace(sha256='a'*64)
        baseline = SimpleNamespace(ref=SimpleNamespace(sha256='b'*64),
                                   payload={'root': asdict(snapshot.root)})
        files = Mock()
        files.read.side_effect = FileNotFoundError
        with patch('colvia.platforms.windows_plan_inventory.WindowsFiles', return_value=files):
            remember(store, plan, baseline.ref, observation)
            raw = files.create.call_args.args[1]
            files.read.side_effect = None
            files.read.return_value = raw

            def load_hint(plan_ref=plan, baseline_record=baseline):
                return load(store, plan_ref, baseline_record, 'workspace', snapshot.entries, ['report.md'])

            hint = load_hint()
            self.assertEqual(hint.direct, frozenset({'report.md'}))
            self.assertEqual(hint.stamps, {item.native_path: item for item in snapshot.inventory})
            self.assertIsNone(load_hint(plan_ref=SimpleNamespace(sha256='d'*64)))
            old_baseline = SimpleNamespace(ref=SimpleNamespace(sha256='e'*64), payload=baseline.payload)
            self.assertIsNone(load_hint(baseline_record=old_baseline))
            contents = raw.split(b'\n', 1)[1]
            for broken in (contents, raw.replace(b'report.md', b'seport.md', 1), raw[:-1]):
                with self.subTest(length=len(broken)):
                    files.read.return_value = broken
                    self.assertIsNone(load_hint())

    def test_new_directory_requires_the_full_path(self):
        from colvia.platforms.windows_directory import DirectoryObservationUnavailable
        hint = self.hint()
        (self.root/'new-directory').mkdir()
        with self.assertRaises(DirectoryObservationUnavailable):
            self.snapshot(plan_inventory=hint)

    def test_reuse_still_spends_the_existing_observation_size_budget(self):
        hint = self.hint()
        self.budget = ObservationBudget(100,1)
        with self.assertRaisesRegex(RecordError,'observation-byte-limit'):
            self.snapshot(plan_inventory=hint)


if __name__=='__main__':unittest.main()
