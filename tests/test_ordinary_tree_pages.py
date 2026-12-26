"""Read-only ordinary tree windows end before sorting and canonical reconstruction."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

from colvia import tree
from colvia.codec import RecordError
from colvia.records import link
from colvia.storage import sqlite
from test_foundation_work import WorkFixture


class OrdinaryTreePagesTests(WorkFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        for i in range(180):
            (self.root/f'entry-{i}.txt').write_bytes(b'synthetic')
        self.plan(scope=('source.csv',))
        _,head=self.service._head('report')
        self.planned=self.service._object(link(head,'plan'))

    def baseline(self):
        return self.service._baseline(self.planned)[1]

    def cleared(self):
        self.assertFalse(self.store.db.in_transaction)
        self.assertIsNone(self.store._current_page())

    def test_direct_read_groups_transactions_and_releases_before_canonical_rebuild(self):
        groups=[]
        original=self.store._load
        build=tree.build_tree
        def check(ref,*args):
            if ref.kind.startswith('tree.'):
                page=self.store._current_page()
                self.assertIsNotNone(page)
                if page.reads==1:groups.append(0)
                groups[-1]+=1
            return original(ref,*args)
        def rebuild(*a,**kw):
            self.cleared()
            return build(*a,**kw)
        with patch.object(sqlite,'time',SimpleNamespace(monotonic=lambda:0.0)),patch.object(
                self.store,'_load',side_effect=check),patch.object(tree,'build_tree',side_effect=rebuild):
            actual=self.baseline()
        self.assertEqual(181,len(actual))
        self.assertGreater(len(groups),1)
        self.assertEqual(64,max(groups))
        self.cleared()
        self.assertEqual(actual,self.service._baseline(self.planned, self.store.load)[1])

    def test_direct_read_checks_deadline_guard_and_rolls_back_on_changed_generation(self):
        clock=[0.0]
        checks=[]
        loaded=[]
        original=self.store._load
        def advance(ref,*args):
            if ref.kind.startswith('tree.'):
                loaded.append(ref)
                if len(loaded)==3:
                    clock[0]+=.051
            return original(ref,*args)
        def guard():
            if loaded:
                checks.append(len(loaded))
                raise RecordError('active-generation-changed')
        with patch.object(sqlite,'time',SimpleNamespace(monotonic=lambda:clock[0])),patch.object(
                self.store,'read_active_check',guard),patch.object(self.store,'_load',side_effect=advance):
            with self.assertRaisesRegex(RecordError,'active-generation-changed'):
                self.baseline()
        self.assertEqual([3],checks)
        self.cleared()
        self.assertEqual(181,len(self.baseline()))

    def test_corrupt_late_node_aborts_and_releases_for_next_writer(self):
        original=self.store._load
        seen=[]
        def changed(ref,*args):
            raw=original(ref,*args)
            if ref.kind=='tree.leaf':
                seen.append(ref)
                if len(seen)==75:
                    return b'!'+raw[1:]
            return raw
        with patch.object(self.store,'_load',side_effect=changed):
            with self.assertRaisesRegex(RecordError,'object-identity-mismatch'):
                self.baseline()
        self.cleared()
        self.store.begin_import('after-walk','synthetic')
        self.cleared()
        self.assertEqual(181,len(self.baseline()))

    def test_peer_writer_is_excluded_during_page_and_can_commit_before_sort(self):
        entered=[]
        committed=[]
        original=self.store._load
        build=tree.build_tree
        def other_store():
            return sqlite.GenerationStore(self.store.path,project=self.store.project,instance=self.store.instance,
                generation=self.store.generation,active_check=lambda:None)
        def interfere(ref,*args):
            if ref.kind.startswith('tree.') and not entered:
                entered.append(ref)
                with patch.object(sqlite,'BUSY_SECONDS',.03),self.assertRaisesRegex(RecordError,'store-busy'):
                    pool.submit(peer.begin_import,'contending','synthetic').result(timeout=3)
            return original(ref,*args)
        def rebuild(*a,**kw):
            self.cleared()
            pool.submit(peer.begin_import,'between-reads','synthetic').result(timeout=3)
            committed.append(True)
            return build(*a,**kw)
        with ThreadPoolExecutor(1) as pool:
            peer=pool.submit(other_store).result(timeout=3)
            try:
                with patch.object(self.store,'_load',side_effect=interfere),patch.object(tree,'build_tree',side_effect=rebuild):
                    self.assertEqual(181,len(self.baseline()))
            finally:
                pool.submit(peer.close).result(timeout=3)
        self.assertEqual(1,len(entered))
        self.assertEqual([True],committed)
        self.cleared()

    def test_nested_parent_and_other_handle_remain_owned_by_caller(self):
        peer=sqlite.GenerationStore(self.store.path,project=self.store.project,instance=self.store.instance,
            generation=self.store.generation,readonly=True,active_check=lambda:None)
        self.addCleanup(peer.close)
        with peer.immutable_reads():
            peer.load(self.planned.ref)
            self.assertTrue(peer.db.in_transaction)
            with self.store.immutable_reads():
                parent=self.store._current_page()
                self.assertFalse(peer.db.in_transaction)
                self.assertEqual(181,len(self.baseline()))
                self.assertIs(parent,self.store._current_page())
                self.store.begin_import('nested-write','synthetic')
                self.assertFalse(self.store.db.in_transaction)
            self.assertIsNotNone(peer._current_page())
        self.cleared()
        self.assertFalse(peer.db.in_transaction)
