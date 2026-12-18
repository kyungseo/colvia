"""Exercise the same ordinary lifecycle with history, competing edits and real bindings."""
import base64
from dataclasses import replace
import unittest

from colvia.cli import dispatch, parser, read_locator
from colvia.codec import RecordError, canonical_bytes
from colvia.rework import SubmissionBlocked
from colvia.work_impact import check_structure
from test_foundation_work import WorkFixture
from test_foundation_work_git import GitWorkFixture


class Coexistence:
    def begin(self, work, output, *, start=True):
        plan = self.service.plan(operation=work+'p', work=work, title=work, goal='draft',
                                 scope=(output,), checks=['check'])
        self.service.approve(operation=work+'a', work=work, receipt=plan['receipt'], statement='go')
        if start:
            self.run_work(work)

    def run_work(self, work):
        self.service.start(operation=work+'s', work=work)

    def send(self, work, suffix=''):
        return self.service.submit(operation=work+'u'+suffix, work=work, summary='draft',
                                   checks=[dict(name='check', status='passed', detail='ok')])

    def finish(self, work, review, confirm=True):
        self.service.accept(operation=work+'c'+str(int(confirm)), work=work, receipt=review['receipt'],
                            statement='accept', confirm_excluded=confirm)
        self.assertEqual(self.service.view(work)['state'], 'completed')

    def change_phase(self, work, action):
        def call(step, *args):
            command = ['--operation', work+action+step, 'ordinary', 'lifecycle-'+step,
                       work, action, '--reason', 'test', *args]
            return dispatch(parser(managed=True).parse_args(command), self.store, self.service.workspace)
        call('apply', '--receipt', call('preview')['receipt'])

    def cross(self, state, timing, shape):
        note = self.root/'notes.md'
        note.write_text('original')
        self.begin('peer', note.name, start=state != 'approved')
        if state in ('accepted', 'archived'):
            note.write_text('prior')
            self.finish('peer', self.send('peer'))
            if state == 'archived':
                self.service.archive(operation='archive', work='peer', archived=True)
        elif state in ('discarded', 'paused'):
            self.change_phase('peer', 'pause' if state == 'paused' else 'discard')
        self.begin('current', 'report.md', start=timing != 'start')
        output = self.root/'report.md'
        if timing == 'revision':
            output.write_text('draft')
            review = self.send('current','first')
            self.service.revise(operation='revise', work='current', receipt=review['receipt'],
                                statement='revise')
        if shape == 'folder':
            note.unlink()
            note.mkdir()
            note = note/'nested.txt'
        elif shape == 'case':
            note = note.rename(self.root/'NOTES.md')
        elif shape == 'link':
            (self.root/'pointer').symlink_to(note.name)
        note.write_text('excluded draft body')
        if timing == 'start':
            self.run_work('current')
        output.write_text('requested change')
        review = self.send('current')
        self.assertEqual(review['files'], ['report.md'])
        self.assertNotIn('excluded draft body', str(review))
        self.assertIn(note.relative_to(self.root).as_posix(),
                      {i['path'] for i in review['excluded_changes']['items']})
        with self.assertRaises(RecordError):
            self.finish('current', review, False)
        self.finish('current', review)
        self.assertEqual(note.read_text(), 'excluded draft body')

    def revisions(self, first, *, existing=True):
        # Existing files cannot take the separate positive proof route for
        # wholly new additions. Both orderings must still reach acceptance.
        if existing:
            (self.root/'report.md').write_text('initial')
        (self.root/'table.csv').write_text('initial')
        self.begin('b', 'table.csv')
        (self.root/'table.csv').write_text('first')
        draft = self.send('b', 'first')
        self.begin('a', 'report.md')
        (self.root/'report.md').write_text('change')
        self.service.revise(operation='more', work='b', receipt=draft['receipt'], statement='revise')
        (self.root/'table.csv').write_text('second')
        second = 'b' if first == 'a' else 'a'
        review = self.send(first)
        with self.assertRaises(SubmissionBlocked) as stop:
            self.send(second)
        self.assertIn('“'+first+'”', stop.exception.details['reason'])
        self.finish(first, review)
        self.finish(second, self.send(second, 'retry'))

    def test_first_revision_submitted_before_other(self):
        self.revisions('b')

    def test_revision_submitted_after_other(self):
        self.revisions('a')

    def test_pending_peer_addition_without_positive_proof(self):
        self.revisions('a', existing=False)

    def test_review_paused_then_resumed(self):
        self.begin('a', 'report.md')
        self.begin('b', 'table.csv')
        (self.root/'table.csv').write_text('table')
        self.send('b')
        self.change_phase('b','pause')
        (self.root/'report.md').write_text('independent')
        with self.assertRaises(SubmissionBlocked) as stop:
            self.send('a')
        self.assertIn('“b”', stop.exception.details['reason'])
        self.change_phase('b','resume')
        self.finish('b', self.service.review('b'))
        self.finish('a', self.send('a', 'retry'))

    def test_observed_moved_across_scope_even_when_body_is_newline(self):
        source = self.root/'unrelated'
        source.write_bytes(b'\n')
        self.begin('a', 'report.md')
        source.replace(self.root/'report.md')
        with self.assertRaises(RecordError):
            self.send('a')

    def test_indirect_alias_must_not_enter_result(self):
        self.begin('a', 'report.md')
        (self.root/'report.md').write_text('approved')
        (self.root/'first').symlink_to('report.md')
        (self.root/'second').symlink_to('first')
        with self.assertRaises(RecordError):
            self.send('a')


    def test_real_locator_change_after_submission(self):
        workspace = self.service.workspace
        if workspace.git is None:
            marker = self.root/'.colvia-link.json'
        else:
            marker = self.root/'.git'/'colvia'/'connection.json'
            marker.parent.mkdir(exist_ok=True)
        original = canonical_bytes(self.locator.payload())
        marker.write_bytes(original)
        workspace.locator_reader = lambda: read_locator(self.root, workspace.git)
        self.begin('a', 'report.md')
        (self.root/'report.md').write_text('draft')
        review = self.send('a')
        saved = self.store.root()
        for contents in (b'{}', canonical_bytes(replace(self.locator, nonce='b'*64).payload())):
            marker.write_bytes(contents)
            with self.assertRaises(RecordError):
                self.finish('a', review)
            self.assertEqual(self.store.root(), saved)
        marker.write_bytes(original)
        self.finish('a', review)


# Every history state crosses every submission timing. Rotate the outside
# operation to exercise all shapes without the cost of a full Cartesian product.
for i, state in enumerate(('accepted', 'archived', 'discarded', 'approved', 'active', 'paused')):
    for j, timing in enumerate(('start', 'submit', 'revision')):
        shape = ('edit', 'folder', 'case', 'link')[(i+j) % 4]
        setattr(Coexistence, f'test_{state}_{timing}_{shape}',
                lambda self, s=state, t=timing, k=shape: self.cross(s, t, k))


class GitCoexistence(Coexistence, GitWorkFixture, unittest.TestCase):
    pass


class FolderCoexistence(Coexistence, WorkFixture, unittest.TestCase):
    pass


class LinkBoundaries(unittest.TestCase):
    def test_no_follow_in_either_direction(self):
        for root, target in [('/work','/./work//REPORT.md'), ('/work','/work/.git'),
                             ('/work','../work/report.md'), ('/work','ＲＥＰＯＲＴ.md'),
                             ('C:/work','//?/C:/WORK/report.md'), ('C:/work','REPORT~1.MD'),
                             ('C:/work','x:stream'), ('C:/work','//server/other')]:
            item = {'ptr':dict(kind='symlink',target=base64.b64encode(target.encode()).decode())}
            for old, new in ((item,{}), ({},item)):
                with self.subTest(root=root, target=target), self.assertRaises(RecordError):
                    check_structure(old, new, {'report.md'}, root)
