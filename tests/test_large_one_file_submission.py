"""Focused qualification for the ordinary large-plan start and submission path."""
import base64
import random
import unittest
from unittest.mock import patch

from colvia import codec, tree
from colvia.codec import RecordError
from colvia.platforms.posix import ObservationBudget
from colvia.records import link
from colvia.storage import sqlite
from colvia.work import work_key
from test_foundation_tree import regular
from test_foundation_work_git import GitWorkFixture


class DeltaTreeTests(unittest.TestCase):
    def compare(self, before, replacements, deletions):
        expected = {entry['path']: entry for entry in before}
        for path in deletions:
            del expected[path]
        expected.update((e['path'], e) for e in replacements)
        original = tree.build_tree(before)
        stored = dict(original.objects)
        result = tree.submission_tree_delta(original.root, stored.__getitem__, replacements, deletions)
        full = tree.build_tree(expected.values())
        self.assertEqual(result.root, full.root)
        self.assertEqual(dict(result.objects), {ref: raw for ref, raw in full.objects if ref not in stored})
        return result

    def test_multi_bucket_edits_and_split_merge_boundaries(self):
        rng = random.Random(261127)
        for size in (0, 1, 127, 128, 129, 256, 1600):
            entries = [regular(f'items/{i}') for i in range(size)]
            self.compare(entries, [], [])
            self.compare(entries, [regular('new')], [])
            if size:
                self.compare(entries, [], [entries[-1]['path']])
                subset = rng.sample(entries, min(22, size))
                self.compare(entries, [regular(e['path'], b'updated') for e in subset[::2]],
                             [e['path'] for e in subset[1::2]])
        self.compare([regular(f'f{i}') for i in range(129)], [], [f'f{i}' for i in range(129)])

    def test_split_and_collapse_can_reuse_an_existing_leaf_as_a_whole(self):
        # A promoted leaf keeps its identity even when its depth changes.
        entries = []
        index = 0
        while len(entries) < tree.LEAF_ENTRIES:
            path = f'cluster/{index}'
            if tree._path_hash(path)[0] == 0:
                entries.append(regular(path))
            index += 1
        extra = regular('other')
        self.assertNotEqual(tree._path_hash(extra['path'])[0], 0)
        self.compare(entries, [extra], [])
        self.compare(entries + [extra], [], [extra['path']])

    def test_leaf_splits_and_collapses_on_bytes_at_constant_entry_count(self):
        def link(path, size):
            return dict(kind='symlink', path=path, mode='120000',
                        target=base64.b64encode(b'x' * size).decode())
        small = [link('a', 100), link('b', 10_000)]
        large = [link('a', 10_000), small[1]]
        with patch.object(codec, 'METADATA_LIMIT', 20_000):
            self.assertEqual(self.compare(small, large[:1], []).root.kind, 'tree.branch')
            self.assertEqual(self.compare(large, small[:1], []).root.kind, 'tree.leaf')

    def test_local_builder_does_not_grant_global_admission(self):
        before = [regular(f'item/{i}') for i in range(500)]
        source = tree.build_tree(before)
        stored = dict(source.objects)
        for bad, code in [('Item/0', 'path-collision'), ('item/0/child', 'path-ancestor-conflict')]:
            with self.subTest(bad=bad), self.assertRaisesRegex(RecordError, code):
                delta = tree.submission_tree_delta(source.root, stored.__getitem__, [regular(bad)], [])
                tree.read_tree(delta.root, (stored | dict(delta.objects)).__getitem__)
        with self.assertRaisesRegex(RecordError, 'noncanonical-path'):
            tree.submission_tree_delta(source.root, stored.__getitem__, [regular('한')], [])
        with self.assertRaises(RecordError):
            tree.submission_tree_delta(source.root, lambda _: b'damaged', [regular('x')], [])


class LargeSubmissionTests(GitWorkFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.folder = self.root / 'peers'
        self.folder.mkdir()
        for i in range(136):
            (self.folder / f'f{i:03}').write_bytes(b'original\n')
        self.command('add', 'peers')
        self.command('commit', '-qm', 'Synthetic boundary input')
        with (self.root / '.git/info/exclude').open('a') as rules:
            rules.write('\n/generated/\n')
        self.ws = self.service.workspace
        self.high = ObservationBudget(160, self.ws.budget.read_bytes)
        self.low = ObservationBudget(100, self.high.read_bytes)
        self.ws.plan_budget, self.ws.budget = self.high, self.low
        self.index = (self.root / '.git/index').read_bytes()
        plan = self.service.plan(operation='plan', work='report', title='Report', goal='Edit', scope=['report.md'],
                                 checks=['본문 확인'])
        self.service.approve(operation='approve', work='report', receipt=plan['receipt'], statement='Proceed')

    def head(self):
        return self.store.head(work_key('report'))

    def begin(self):
        self.service.start(operation='start', work='report')

    def edit(self):
        (self.root / 'report.md').write_bytes(b'approved edit\n')

    def test_submission_fits_bounded_input_and_preserves_every_other_file(self):
        self.begin()
        self.edit()
        inputs = []
        commit = self.store.commit_heads

        def counted(**kwargs):
            pairs = kwargs['objects']
            inputs.append((sum(len(raw) for _, raw in pairs), [r for r, _ in pairs if r.kind.startswith('tree.')]))
            return commit(**kwargs)

        with patch.object(sqlite, 'PUBLICATION_METADATA_BYTES', 48 * 1024), patch.object(self.store, 'commit_heads', counted):
            result = self.submit()
        self.assertEqual(result['files'], ['report.md'])
        self.assertTrue(result['current_matches'])
        body = self.service.result_content('report', 'report.md')
        self.assertEqual((body['revision'], body['after']['text']), (1, 'approved edit\n'))
        self.assertEqual(len(inputs), 1)
        self.assertLess(inputs[0][0], 48 * 1024)
        self.assertEqual(len(inputs[0][1]), 2)
        self.assertEqual((self.root / '.git/index').read_bytes(), self.index)
        self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()},
                         {f'f{i:03}': b'original\n' for i in range(136)})
        saved = self.head()
        with self.assertRaisesRegex(RecordError, 'work-not-active'):
            self.submit()
        self.assertEqual(self.head(), saved)

    def test_plain_second_submission_uses_delta_above_ordinary_limit(self):
        self.begin()
        self.edit()
        first = self.submit()
        self.service.revise(operation='revise', work='report', receipt=first['receipt'], statement='Edit again')
        (self.root / 'report.md').write_bytes(b'second edit')
        _, observed = self.ws.observe(plan_budget=True)
        expected = tree.build_tree(observed.snapshot.entries).root
        with patch('colvia.work.submission_tree_delta', wraps=tree.submission_tree_delta) as build:
            self.service.submit(operation='second', work='report', summary='Second edit',
                                checks=[dict(name='본문 확인', status='passed', detail='ok')])
        build.assert_called_once()
        _, head = self.service._head('report')
        result = self.service._object(link(head, 'result'))
        published = self.service._object(link(result, 'observation'))
        self.assertEqual((result.payload['revision'], result.payload['changed'], link(published, 'tree')),
                         (2, ['report.md'], expected))
        self.assertEqual(self.service.result_content('report', 'report.md', revision=1)['after']['text'],
                         'approved edit\n')
        self.assertEqual((self.root / '.git/index').read_bytes(), self.index)

    def test_initial_and_final_visit_limit_preserve_head(self):
        for action in (self.begin, self.submit):
            saved = self.head()
            for at in (1, 2):
                visits = []
                observe = self.ws.observe

                def grow(**kwargs):
                    visits.append(kwargs.get('plan_budget'))
                    if len(visits) == at:
                        # An ignored directory still consumes the finite visit budget.
                        ignored = self.root / 'generated'
                        ignored.mkdir()
                        for i in range(32):
                            (ignored / str(i)).touch()
                    return observe(**kwargs)

                with patch.object(self.ws, 'observe', grow), self.assertRaisesRegex(RecordError, 'observation-entry-limit'):
                    action()
                self.assertEqual(visits, [True] * at)
                self.assertEqual(self.head(), saved)
                ignored = self.root / 'generated'
                for child in ignored.iterdir():
                    child.unlink()
                ignored.rmdir()
            if action == self.begin:
                self.begin()
                self.edit()

    def test_preserve_unrelated_user_guidance_outside_large_submission(self):
        self.begin()
        self.edit()
        peer = self.folder / 'AGENTS.md'
        peer.write_bytes(b'keep this edit')
        review = self.submit()
        self.assertEqual(review['files'], ['report.md'])
        item, = review['excluded_changes']['items']
        self.assertEqual(item['path'], 'peers/AGENTS.md')
        self.assertNotIn('keep this edit', str(review))
        self.assertEqual(peer.read_bytes(), b'keep this edit')
        self.assertEqual(self.index, (self.root / '.git/index').read_bytes())

    def test_excluded_edit_uses_bounded_delta_and_cannot_enter_result(self):
        self.begin()
        self.edit()
        peer = self.folder / 'f135'
        peer.write_bytes(b'separate private text')
        saved = self.head()
        with patch.object(sqlite, 'PUBLICATION_METADATA_BYTES', 1024):
            with self.assertRaisesRegex(RecordError, 'publication-metadata-limit'):
                self.submit()
        self.assertEqual(saved, self.head())
        self.assertFalse(self.store.has_active_imports())
        with patch.object(sqlite, 'PUBLICATION_METADATA_BYTES', 64 * 1024):
            review = self.service.submit(operation='retry', work='report', summary='retry',
                checks=[dict(name='본문 확인', status='passed', detail='ok')])
        self.assertEqual(review['files'], ['report.md'])
        self.assertEqual([e['path'] for e in review['excluded_changes']['items']], ['peers/f135'])
        self.assertNotIn('separate private text', str(review))
        self.assertEqual(peer.read_bytes(), b'separate private text')
        self.assertEqual((self.root / '.git/index').read_bytes(), self.index)

    def test_refuse_outside_edit_and_oversize_delta(self):
        self.begin()
        self.edit()
        saved = self.head()
        peer = self.folder / '.colvia'
        peer.write_bytes(b'keep this edit')
        with self.assertRaisesRegex(RecordError, 'outside-scope-change'):
            self.submit()
        self.assertEqual(peer.read_bytes(), b'keep this edit')
        self.assertEqual(self.head(), saved)
        peer.unlink()
        with patch.object(sqlite, 'PUBLICATION_METADATA_BYTES', 1024), self.assertRaisesRegex(RecordError, 'publication-metadata-limit'):
            self.submit()
        self.assertEqual(self.head(), saved)
        self.assertFalse(self.store.has_active_imports())
        with self.assertRaisesRegex(RecordError, 'import-already-exists'):
            self.submit()
        self.assertEqual(self.head(), saved)

    def test_reject_incomplete_delta_and_observation_with_wrong_mode(self):
        self.begin()
        self.edit()
        saved = self.head()
        original = tree.submission_tree_delta
        checks = [dict(name='본문 확인', status='passed', detail='ok')]
        for fault in ('missing', 'unpublished', 'mode'):
            def defective(root, load, replacements, deleted):
                entries = list(replacements)
                if fault == 'mode':
                    entries = [dict(e, mode='100755' if e['mode'] == '100644' else '100644') for e in entries]
                result = original(root, load, entries, deleted)
                if fault == 'unpublished':
                    with self.store._transaction(write=True):
                        self.store._put(result.root, dict(result.objects)[result.root], published=False)
                if fault in ('missing', 'unpublished'):
                    return tree.TreeObjects(result.root, tuple(pair for pair in result.objects if pair[0] != result.root))
                return result
            with self.subTest(fault=fault), patch('colvia.work.submission_tree_delta', defective):
                with self.assertRaises(RecordError) as failure:
                    self.service.submit(operation=fault, work='report', summary='edit', checks=checks)
                self.assertEqual(failure.exception.code, {
                    'mode': 'submission-observation-mismatch',
                    'missing': 'object-unavailable',
                    'unpublished': 'object-unpublished',
                }[fault])
                self.assertEqual(self.head(), saved)
                self.assertFalse(self.store.has_active_imports())
