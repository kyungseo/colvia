"""Shared integration contract with explicit native-effect doubles."""
import unittest
from colvia.codec import RecordError
from colvia.platforms.windows_connect import WindowsConnect,WindowsDetach,WindowsRebind
import test_foundation_windows_effects as fixture

class WindowsIntegrationTests(unittest.TestCase):
    setUp=fixture.WindowsEffectsTests.setUp
    tearDown=fixture.WindowsEffectsTests.tearDown
    def effects(self, root, authority, *, connection_entry=False):
        return fixture.WindowsEffects(root, authority, files=self.files, observer=self.port.observer,
                                      mover=self.mover, connection_entry=connection_entry)
    def test_only_explicit_rebind_can_replace_the_existing_locator(self):
        (self.root/'.colvia-link.json').write_bytes(b'old locator')
        changes=[dict(role='locator',root='project',path='.colvia-link.json',before=b'old locator',after=b'new locator',mode='100644')]
        connect=WindowsConnect(self.authority,dict(project=self.root),files=self.files,effects=self.effects)
        with self.assertRaisesRegex(RecordError,'locator-already-present'):connect.preview(changes)
        rebind=WindowsRebind(self.authority,dict(project=self.root),files=self.files,effects=self.effects)
        with rebind.exclusion():
            m=rebind.prepare('rebind',changes);rebind.apply(m,0,before_effect=lambda:None,event=lambda _:None)
            self.assertEqual('post',rebind.state(m,0))
        self.assertEqual(b'new locator',(self.root/'.colvia-link.json').read_bytes())
        self.assertEqual(b'old locator',(self.authority/'effects/rebind-0/000000.original').read_bytes())

    def test_connect_then_detach_preserves_owned_originals(self):
        (self.root/'AGENTS.md').write_bytes(b'existing rules\n')
        changes=[dict(role='entry',root='project',path='AGENTS.md',before=b'existing rules\n',after=b'existing rules\nColvia\n',mode='100644'),
                 dict(role='locator',root='project',path='.colvia-link.json',before=None,after=b'locator',mode='100644')]
        connect=WindowsConnect(self.authority,dict(project=self.root),files=self.files,effects=self.effects)
        with connect.exclusion():
            m=connect.prepare('connect',changes)
            for i in range(2):connect.apply(m,i,before_effect=lambda:None,event=lambda _:None)
            self.assertEqual(['post','post'],[connect.state(m,i) for i in range(2)])
        detach=WindowsDetach(self.authority,dict(project=self.root),files=self.files,effects=self.effects)
        removal=[dict(role=c['role'],root=c['root'],path=c['path'],before=c['after'],after=c['before']) for c in changes]
        with detach.exclusion():
            m=detach.prepare('detach',removal)
            for i in range(2):detach.apply(m,i,before_effect=lambda:None,event=lambda _:None)
            self.assertEqual(['post','post'],[detach.state(m,i) for i in range(2)])
        self.assertEqual(b'existing rules\n',(self.root/'AGENTS.md').read_bytes());self.assertFalse((self.root/'.colvia-link.json').exists())
        self.assertEqual(b'existing rules\nColvia\n',(self.authority/'effects/detach-0/000000.original').read_bytes())

class SealedInputDeletionTests(unittest.TestCase):
    def test_uses_exclusive_identity_checked_handle_and_preserves_replacement(self):
        import ctypes
        from contextlib import nullcontext
        from io import BytesIO
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        from colvia.codec import RecordError
        from colvia.storage.windows import WindowsFiles

        api = Mock()
        api.W = SimpleNamespace(BOOL=ctypes.c_int)
        path = Path('C:/synthetic/check-abcd/inputs/file.txt')
        handle = object()
        api.ancestors.return_value = nullcontext()
        api.opened.return_value = nullcontext(handle)
        api.state.return_value = dict(identity=(4,'node',9), directory=False, links=1, size=3)
        files = WindowsFiles(api=api)
        with (patch.object(files,'directory_identity',return_value=[4,'inputs',3]),
              patch.object(files,'_stream_handle',return_value=nullcontext(BytesIO(b'abc'))),
              patch.object(files,'sync_directory') as sync):
            files.remove_failed_check_input(path, b'abc', [4,'node',9], [4,'inputs',3])
            api.opened.assert_called_once_with(path, access=0x80030000, share=0)
            args = api.SetFileInformationByHandle.call_args.args
            self.assertEqual((args[0], args[1], args[3]), (handle, 4, ctypes.sizeof(ctypes.c_int)))
            sync.assert_called_once_with(path.parent)
            api.SetFileInformationByHandle.reset_mock()
            api.state.return_value['identity'] = (4,'replacement',9)
            with self.assertRaisesRegex(RecordError,'lifecycle-file-changed'):
                files.remove_failed_check_input(path, b'abc', [4,'node',9], [4,'inputs',3])
            api.SetFileInformationByHandle.assert_not_called()


if __name__=='__main__':unittest.main()
