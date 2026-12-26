"""Portable checks of the Windows handle protocol. Native ACL and sharing need Windows."""
from collections import Counter
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import unittest

from colvia.codec import RecordError
from colvia.storage.windows import API

ROOT = 'C:\\'
BASE = r'C:\synthetic'
LEAF = BASE + r'\nested\a.txt'


class DirectoryAPI(API):
    def __init__(self):
        self.opens = Counter()
        self.live = set()
        self.events = []
        self.changed = None

    @contextmanager
    def opened(self, path, *, access=0x20080, share=3, path_spelling=None, extended=False):
        if self.changed == 'denied' and path == BASE:
            raise PermissionError('synthetic denial')
        handle = object()
        self.live.add(handle)
        self.opens[path] += 1
        self.events.append((path, access, share, extended))
        try:
            yield handle
        finally:
            self.live.remove(handle)

    def state(self, handle, path, **options):
        if handle not in self.live:
            raise AssertionError('closed handle')
        if path == BASE and self.changed in ('windows-final-path-mismatch','windows-reparse-or-changing-file'):
            raise RecordError(self.changed)
        replaced = path == BASE and (self.changed == 'replacement' or
            (self.changed == 'name-rebound' and self.opens[BASE] > 1))
        return dict(directory=not (path == BASE and self.changed == 'file'),
                    identity=(1,path,int(replaced)),symlink=False)


class ParentWalkTests(unittest.TestCase):
    def test_only_nested_exact_parents_reuse_and_all_handles_close(self):
        api = DirectoryAPI()
        paths = api.observation_spellings()
        with paths.pinned(api):
            with api.ancestors(BASE, spellings=paths):
                with api.ancestors(LEAF, spellings=paths):
                    with api.ancestors(LEAF, spellings=paths):
                        self.assertEqual({ROOT:1, BASE:1, BASE+r'\nested':1},api.opens)
                        self.assertEqual(len(api.live),3)
                    self.assertEqual(len(api.live),3)
                self.assertEqual(len(api.live),1)
        self.assertFalse(api.live)
        self.assertTrue(all(access==0x20080 and share==3 for _,access,share,_ in api.events))
        with paths.pinned(api):
            with api.ancestors(LEAF,spellings=paths):
                self.assertGreaterEqual(api.opens[BASE],2)
        self.assertFalse(api.live)

    def test_wrong_thread_api_prefix_case_or_extended_uses_independent_opens(self):
        api=DirectoryAPI()
        paths=api.observation_spellings()
        with paths.pinned(api),api.ancestors(LEAF,spellings=paths):
            def use(other, path, extended=False):
                before=sum(other.opens.values())
                with other.ancestors(path,spellings=paths,extended=extended):
                    self.assertEqual(sum(other.opens.values())-before,3)
            use(DirectoryAPI(),LEAF)
            use(api,LEAF.lower())
            use(api,LEAF.replace('nested','other'))
            use(api,LEAF,True)
            with ThreadPoolExecutor(1) as pool:
                pool.submit(use,api,LEAF).result()
        self.assertFalse(api.live)

    def test_identity_final_name_reparse_directory_and_permission_are_rechecked(self):
        for fault in ('replacement','name-rebound','windows-final-path-mismatch','windows-reparse-or-changing-file','file','denied'):
            api=DirectoryAPI()
            paths=api.observation_spellings()
            error=PermissionError if fault=='denied' else RecordError
            with self.subTest(fault=fault), self.assertRaises(error):
                with paths.pinned(api),api.ancestors(LEAF,spellings=paths):
                    with api.ancestors(LEAF,spellings=paths):
                        api.changed=fault
            self.assertFalse(api.live)

    def test_pins_expire_even_if_spelling_cache_survives_or_is_cleared(self):
        api=DirectoryAPI()
        paths=api.observation_spellings()
        with paths.pinned(api),api.ancestors(LEAF,spellings=paths):
            paths.clear()
            with api.ancestors(LEAF,spellings=paths):
                self.assertEqual(sum(api.opens.values()),3)
        api.opens.clear()
        with api.ancestors(LEAF,spellings=paths),api.ancestors(LEAF,spellings=paths):
            self.assertEqual(sum(api.opens.values()),6)
        self.assertFalse(api.live)

    def test_cleanup_on_partial_open_and_body_exception(self):
        api=DirectoryAPI()
        paths=api.observation_spellings()
        with paths.pinned(api):
            api.changed='denied'
            with self.assertRaises(PermissionError),api.ancestors(LEAF,spellings=paths):
                self.fail('denied')
            self.assertFalse(api.live)
            api.changed=None
            with self.assertRaisesRegex(RuntimeError,'synthetic stop'),api.ancestors(LEAF,spellings=paths):
                raise RuntimeError('synthetic stop')
            self.assertFalse(api.live)
            with api.ancestors(LEAF,spellings=paths):
                self.assertEqual(len(api.live),3)
        self.assertFalse(api.live)
