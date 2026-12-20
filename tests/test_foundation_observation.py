from pathlib import Path
import base64,hashlib,os,tempfile,unittest
from unittest.mock import patch
from colvia.codec import RecordError
from colvia.platforms.posix import ObservationBudget,identity,location,snapshot


@unittest.skipUnless(os.name=='posix','POSIX adapter fixtures')
class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='observation-');self.root=Path(self.tmp.name)/'project';self.root.mkdir()
        self.budget=ObservationBudget(100,8*1024*1024)
    def tearDown(self):self.tmp.cleanup()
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
            return snapshot(self.root,self.budget,reject_nested_git=True,repositories=exclusions)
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

    def test_plain_bytes_names_and_modes_preserved(self):
        data=b'\xef\xbb\xbfHello\r\n\x00\xff';(self.root/'문서.bin').write_bytes(data)
        script=self.root/'run.sh';script.write_bytes(b'exit 0\n');script.chmod(0o755)
        result=snapshot(self.root,self.budget);values={e['path']:e for e in result.entries}
        self.assertEqual(hashlib.sha256(data).hexdigest(),values['문서.bin']['sha256'])
        self.assertEqual('100755',values['run.sh']['mode']);self.assertEqual(location(self.root),result.root)
    def test_symlink_is_opaque_and_parent_links_are_not_followed(self):
        outside=Path(self.tmp.name)/'outside';outside.mkdir();(outside/'private').write_bytes(b'not observed')
        (self.root/'link').symlink_to(outside)
        result=snapshot(self.root,self.budget)
        self.assertEqual(['link'],[e['path'] for e in result.entries]);self.assertEqual(0,result.bytes_read)
        self.assertEqual(base64.b64encode(os.fsencode(str(outside))).decode(),result.entries[0]['target'])
        with self.assertRaises(OSError):snapshot(self.root/'link',self.budget)
    def test_ignored_old_protected_file_still_observed(self):
        (self.root/'old.txt').write_bytes(b'protected')
        self.assertEqual((),snapshot(self.root,self.budget,admit=lambda _:False).entries)
        result=snapshot(self.root,self.budget,admit=lambda _:False,protected=frozenset({'old.txt'}))
        self.assertEqual('old.txt',result.entries[0]['path'])
    def test_structural_boundary_cannot_swallow_old_content(self):
        child=self.root/'nested';child.mkdir();(child/'file').write_bytes(b'child')
        boundaries={'nested':identity(child.stat())}
        self.assertEqual((),snapshot(self.root,self.budget,boundaries=boundaries).entries)
        with self.assertRaisesRegex(RecordError,'boundary-swallows-protected'):
            snapshot(self.root,self.budget,boundaries=boundaries,protected={'nested/file'})
        with self.assertRaisesRegex(RecordError,'structural-boundary-changed'):
            snapshot(self.root,self.budget,boundaries={'nested':('other','other')})
    def test_strict_nested_git_marker_comparison_is_case_insensitive(self):
        for index, name in enumerate(('.git', '.GIT', '.GiT')):
            with self.subTest(name=name):
                root = self.root / str(index)
                marker = root / 'nested' / name
                marker.mkdir(parents=True)
                (marker / 'item').write_bytes(b'synthetic')
                (root / '.gitignore').write_bytes(b'ordinary')
                self.assertEqual(['.gitignore', f'nested/{name}/item'],
                                 [e['path'] for e in snapshot(root, self.budget).entries])
                with self.assertRaisesRegex(RecordError, 'unregistered-nested-git'):
                    snapshot(root, self.budget, reject_nested_git=True)

    def test_strict_root_git_marker_keeps_only_proved_boundary(self):
        marker = self.root / '.GIT'
        marker.write_bytes(b'synthetic root git marker')
        proof = identity(marker.lstat())
        options = dict(reject_nested_git=True, boundaries={'.git': proof})
        self.assertEqual((), snapshot(self.root, ObservationBudget(1, 0), **options).entries)
        self.assertEqual((), snapshot(self.root, self.budget, reject_nested_git=True,
                                     boundaries={'.GIT': proof, '.git': ('other', 'other')}).entries)
        with self.assertRaisesRegex(RecordError, 'boundary-swallows-protected'):
            snapshot(self.root, self.budget, protected={'.Git/config'}, **options)
        with self.assertRaisesRegex(RecordError, 'unregistered-nested-git'):
            snapshot(self.root, self.budget, reject_nested_git=True)
        with self.assertRaisesRegex(RecordError, 'structural-boundary-changed'):
            snapshot(self.root, self.budget, reject_nested_git=True, boundaries={'.git': ('other', 'other')})
        marker.unlink()
        marker.symlink_to(self.root / 'missing')
        with self.assertRaisesRegex(RecordError, 'structural-boundary-changed'):
            snapshot(self.root, self.budget, reject_nested_git=True,
                     boundaries={'.git': identity(marker.lstat())})

    def test_root_git_marker_collision_refuses_before_boundary_pruning(self):
        from contextlib import nullcontext
        from types import SimpleNamespace

        marker = self.root / '.GIT'
        marker.write_bytes(b'synthetic')
        options = dict(reject_nested_git=True, boundaries={'.git': ('other', 'other')})
        with patch('colvia.platforms.posix.os.scandir',
                   side_effect=lambda _: nullcontext(iter(SimpleNamespace(name=n) for n in ('.GIT', '.git')))):
            with self.assertRaisesRegex(RecordError, 'path-collision'):
                snapshot(self.root, self.budget, **options)

    def test_file_changed_while_hashing_is_unavailable(self):
        path=self.root/'changing';path.write_bytes(b'old');original=os.read;changed=False
        def read(fd,n):
            nonlocal changed
            data=original(fd,n)
            if data and not changed:path.write_bytes(b'new long contents');changed=True
            return data
        with patch('colvia.platforms.posix.os.read',read),self.assertRaisesRegex(RecordError,'file-observation-changed'):
            snapshot(self.root,self.budget)
    def test_bounds_and_unsupported_file_type(self):
        (self.root/'a').write_bytes(b'1234')
        snapshot(self.root,ObservationBudget(1,4))
        with self.assertRaisesRegex(RecordError,'observation-byte-limit'):snapshot(self.root,ObservationBudget(1,3))
        (self.root/'b').write_bytes(b'')
        with self.assertRaisesRegex(RecordError,'observation-entry-limit'):snapshot(self.root,ObservationBudget(1,4))
        os.mkfifo(self.root/'pipe')
        with self.assertRaisesRegex(RecordError,'unsupported-entry-type'):snapshot(self.root,self.budget)


if __name__=='__main__':unittest.main()
