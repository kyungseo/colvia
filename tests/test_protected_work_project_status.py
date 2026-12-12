"""Protection record tests with approved synthetic Git edits and isolated installers."""
from contextlib import closing
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.presentation import human
from colvia.project_status import _scoped_paths, accepted_result, project_status
from colvia.updates.purge import CompleteRemoval, digest
from colvia.updates.purge_projects import project_list, removal_work
import test_foundation_uninstall as uninstall_fixture
import test_grouped_acceptance as group_fixture
import test_scoped_git_text_auto as git_fixture


class ProtectedStatusTests(unittest.TestCase):
    def setUp(self):
        self.sample = git_fixture.TextAutoCases()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.addCleanup(self.sample.tearDown)
        self.sample.add_eol_fixture()

    def test_status_and_exact_accepted_lookup_use_the_same_record(self):
        sample = self.sample
        work = sample.work_name
        submission = sample.submitted()
        with closing(sample.authority.store(readonly=True)) as store:
            before = store.root().ref
            listing = project_status(store, sample.workspace)
            item, = listing['items']
            self.assertEqual(('review','submission',submission['submission']),
                             (item['group'],item['state'],item['submission']))
            self.assertIn('scoped-git view ' + work, human(listing))
            with self.assertRaisesRegex(RecordError, 'work-not-currently-accepted'):
                accepted_result(Mock(store=store), work=work)
            self.assertEqual(before,store.root().ref)
        accepted = sample.accept(submission)
        with closing(sample.authority.store(readonly=True)) as store:
            before = store.root().ref
            listing = project_status(store, sample.workspace, accepted=True)
            item, = listing['items']
            self.assertEqual(('accepted','acceptance',accepted['acceptance']),
                             (item['group'],item['state'],item['decision']))
            self.assertIn('scoped-git view ' + work + ' --revision 1', human(listing))
            service = Mock(store=store)
            selected = accepted_result(service, title=accepted['title'], path='value.ts',
                                       revision=1, submission=submission['submission'])
            self.assertEqual(git_fixture.ORIGINAL_CRLF, selected['content']['before']['text'].encode('utf-8'))
            self.assertEqual(git_fixture.REVIEWED_CRLF, selected['content']['after']['text'].encode('utf-8'))
            with self.assertRaisesRegex(RecordError, 'accepted-result-changed'):
                accepted_result(service, work=work, revision=2)
            with self.assertRaisesRegex(RecordError, 'path-not-in-accepted-result'):
                accepted_result(service, work=work, path='report.md')
            self.assertEqual(before,store.root().ref)
        sample.original_and_index()

    def test_pseudonym_paths_are_not_exported_by_generic_project_records(self):
        plan = Mock(payload={'pseudonym_grant':'a'*64})
        self.assertEqual([], _scoped_paths({'plan':plan}))

    def test_protected_session_and_review_prevent_removal_until_resolved(self):
        sample = self.sample
        work = sample.work_name
        plan = sample.call_plan()
        sample.cli('approve', '--receipt', plan['receipt'], '--statement', 'Synthetic approval')
        with patch.object(sample.runner,'start',sample.run_fake_agent), \
                patch.object(sample.runner,'check',sample.check_sealed):
            sample.cli('start')
            with closing(sample.authority.store(readonly=True)) as store:
                self.assertEqual('session', removal_work(store)[1][0]['state'])
            submission = sample.cli('submit')
        row, = project_list(sample.manager, sample.setup)
        self.assertEqual({'submission':1}, row['work_states'])
        self.assertEqual([dict(work=work,state='submission',view_command='scoped-git view '+work)],
                         row['pending_work'])

        fixture = uninstall_fixture.UninstallTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        with patch.object(fixture.home,'requirements',return_value=(None,None,[{'project':sample.project}])), \
                patch.object(fixture.home,'authority',return_value=sample.authority):
            with self.assertRaisesRegex(RecordError, 'uninstall-active-work'):
                fixture.removal.preview('record-removal-test')
        self.assertFalse(fixture.removal.marker.exists())

        with patch('colvia.updates.purge.standard_account'):
            removal = CompleteRemoval(fixture.home.root, fixture.home.files, 'macos', 'arm64', 'complete-removal-test')
        plan = {'projects':[row],'nodes':{},'exclude_unavailable':True}
        with patch.object(removal,'_plan',return_value=plan):
            preview = removal.preview(True)
            self.assertEqual(('purge-active-work',None), (preview['state'],preview['receipt']))
            self.assertIn('검토',preview['message'])
            with self.assertRaisesRegex(RecordError, 'uninstall-active-work'):
                removal.apply(digest(plan), exclude=True)
        self.assertFalse(removal.journal.exists())
        self.assertFalse(fixture.removal.marker.exists())
        self.assertEqual('submission',sample.cli('view')['state'])
        sample.original_and_index()
        sample.accept(submission)
        row, = project_list(sample.manager, sample.setup)
        self.assertEqual({'acceptance':1},row['work_states'])
        self.assertNotIn('pending_work',row)

    def test_group_review_uses_existing_group_status_and_destination(self):
        group = group_fixture.GroupTests()
        group.setUp()
        self.addCleanup(group.doCleanups)
        self.addCleanup(group.tearDown)
        result = group.results()
        self.assertEqual('review',result['state'])
        _, pending, _ = removal_work(group.store)
        self.assertEqual([dict(work='pair',state='review',
                               view_command=f'group --destination {group.destination.workspace} view pair')],pending)
