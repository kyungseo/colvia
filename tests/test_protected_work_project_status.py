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

    def test_links_cross_modes_and_new_records_require_a_compatible_reader(self):
        from colvia.cli import main
        from colvia.planning import Planning,followup_key
        from colvia.graph import Registry
        from colvia.records import application_registry
        from contextlib import redirect_stdout
        from io import StringIO
        sample=self.sample
        args=sample.scoped_args('view')[:-3]
        with redirect_stdout(StringIO()) as out:
            status=main([*args,'ordinary','plan','plain','--title','Before',
                         '--goal','Check scope','--path','value.ts','--check','Inspect'])
            self.assertEqual(status,0,out.getvalue())
        sample.call_plan()
        old=Registry([s for (k,v),s in application_registry()._schemas.items()
                      if not (k.startswith('planning.') and v==2)])
        with closing(sample.authority.store()) as store:
            planning=Planning(store)
            for source,target in [('plain',sample.work_name),(sample.work_name,'plain')]:
                planning.choose_followup(operation='next-'+source,work=source,choice='work',
                                         target=target,statement='Next step')
                selected=planning.followup(source,display=True)
                self.assertEqual(selected['target'],target)
                ref=store.head(followup_key(source))
                self.assertEqual(ref.version,2)
                with self.assertRaises(RecordError):
                    old.inspect(ref,store.load(ref),required=True)

    def test_protected_planning_handoff_and_exact_followup(self):
        from colvia.planning import Planning,candidate_key,followup_key,handoff
        from colvia.scoped_git_records import PREFIX,select_work_head
        from colvia.work import WorkService
        from colvia.work_history import history
        from colvia.cli import parser,command_readonly,dispatch
        from colvia.knowledge_work import WorkSearch
        from types import SimpleNamespace
        sample=self.sample
        work=sample.work_name
        submission=sample.submitted()
        ws=SimpleNamespace(workspace=sample.workspace)
        def command(*options):
            return parser(managed=True).parse_args(['work','handoff',work,*options])
        with closing(sample.authority.store()) as store:
            planning=Planning(store)
            active=store.head(PREFIX+work)
            self.assertTrue(planning.candidates()['first_protected_candidate'])
            self.assertTrue(planning.candidates()['first_protected_followup'])
            planning.save_candidate(operation='pick',candidate='idea',work=work,title='Next',reason='Review')
            self.assertEqual(store.head(candidate_key('idea')).version,2)
            self.assertEqual(planning.candidate('idea',display=True)['linked_state'],'review')
            with self.assertRaisesRegex(RecordError,'ambiguous'):
                select_work_head(lambda _:active,work)
            self.assertTrue(command_readonly(command()))
            self.assertFalse(planning.candidates()['first_protected_candidate'])
            self.assertTrue(dispatch(command(),store,ws)['first_project_note'])
            receipt=dispatch(command(),store,ws)['receipt']
            save=command('--message','Check result','--receipt',receipt)
            self.assertFalse(command_readonly(save))
            self.assertTrue(dispatch(save,store,ws)['saved'])
            with self.assertRaisesRegex(RecordError,'handoff-changed'):
                dispatch(save,store,ws)
            self.assertEqual(active,store.head(PREFIX+work))
            note=dispatch(command(),store,ws)
            self.assertFalse(note['first_project_note'])
            self.assertTrue(note['current'])
            self.assertIn('Check result',human(note))
            events=history(store,work)['items']
            self.assertEqual(events[0]['kind'],'progress')
            self.assertNotIn('Check result',str(events))
            self.assertEqual(store.head('handoff:'+work).kind,'planning.handoff')
            with self.assertRaisesRegex(RecordError,'wrong-workspace'):
                handoff(WorkService(store,SimpleNamespace(workspace='other')),work)
        accepted=sample.accept(submission)
        sample.work_name='next-protected'
        sample.call_plan()
        with closing(sample.authority.store()) as store:
            service=WorkService(store,ws)
            self.assertFalse(handoff(service,work)['current'])
            with self.assertRaisesRegex(RecordError,'handoff-changed'):
                handoff(service,work,message='stale',receipt=note['receipt'],operation='stale')
            planning=Planning(store)
            self.assertEqual(planning.candidate('idea',display=True)['linked_state'],'completed')
            planning.choose_followup(operation='choose',work=work,choice='work',
                                     target=sample.work_name,statement='Follow the accepted edit')
            self.assertFalse(planning.candidates()['first_protected_followup'])
            self.assertNotIn('source_state',planning.followup(work,display=True,source_head=active))
            self.assertEqual(store.head(followup_key(work)).version,2)
            self.assertEqual(planning.followup(work,display=True)['target_state'],'planned')
            search=Mock()
            search.boundary.scrub=lambda x:x
            selected=WorkSearch.recorded_followup(search,store,work,{'decision':accepted['acceptance']})
            self.assertEqual(selected['work'],sample.work_name)
            self.assertIsNone(WorkSearch.recorded_followup(search,store,work,{'decision':'other'}))

    def test_status_and_exact_accepted_lookup_use_the_same_record(self):
        sample = self.sample
        work = sample.work_name
        submission = sample.submitted()
        with closing(sample.authority.store(readonly=True)) as store:
            before = store.root().ref
            listing = project_status(store, sample.workspace)
            item, = listing['items']
            from colvia.project_status import _recorded_numbers, select_work_head
            key, ref = select_work_head(store.head, work)
            self.assertEqual((1, None), _recorded_numbers(work, sample.workspace, key, ref, store.load))
            with self.assertRaises(RecordError):
                _recorded_numbers(work, 'different', key, ref, store.load)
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

    def test_returned_protected_reviews_keep_the_exact_prior_submission(self):
        sample = self.sample
        work = sample.work_name
        first = sample.submitted()

        def return_for_changes(review):
            number = review['revision']
            sample.cli('revise', '--receipt',review['revise_receipt'],
                       '--statement','Clarify the exact reviewed result')
            with closing(sample.authority.store(readonly=True)) as store:
                root = store.root().ref
                listing = project_status(store, sample.workspace)
                row, = listing['items']
                self.assertEqual(('revision', number, review['submission']),
                                 (row['group'], row.get('revision'), row.get('submission')))
                from colvia.project_status import _recorded_numbers, select_work_head
                key, ref = select_work_head(store.head, work)
                self.assertEqual((number, None), _recorded_numbers(work, sample.workspace, key, ref, store.load))
                self.assertEqual(['value.ts'],row['submitted_paths'])
                self.assertEqual(1,row['submitted_file_count'])
                self.assertEqual(0,listing['counts']['review'])
                self.assertEqual([],project_status(store, sample.workspace, accepted=True)['items'])
                self.assertEqual(root,store.root().ref)
            selected = sample.cli('view','--revision',str(row['revision']))
            self.assertEqual((review['submission'],review['reviewed']),
                             (selected['submission'],selected['reviewed']))
            self.assertNotIn('receipt',selected)
            sample.accept(review,error='scoped-git-receipt-changed')
            self.assertEqual(git_fixture.ORIGINAL_CRLF,sample.target.read_bytes())
            sample.original_and_index()

        return_for_changes(first)
        revised = b'export const answer = 44;\r\n'

        def edit(directory, plan):
            target = directory/'editing'/plan['target']
            self.assertEqual(target.read_bytes(),git_fixture.REVIEWED_CRLF)
            target.write_bytes(revised)
            return {'protected':True,'closed':True,'child':'closed','probe_sha256':'b'*64}

        def check(sealed, scratch, plan, inputs):
            self.assertEqual(inputs['value.ts'],revised)
            self.assertEqual((sealed/'value.ts').read_bytes(),revised)
            return {'exit':0,'stdout':'second sealed check','stderr':''}

        with patch.object(sample.runner,'start',edit), patch.object(sample.runner,'check',check):
            sample.cli('start')
            second = sample.cli('submit')
        self.assertEqual(2,second['revision'])
        self.assertNotEqual(first['submission'],second['submission'])
        return_for_changes(second)

    def test_pseudonym_paths_are_not_exported_by_generic_project_records(self):
        plan = Mock(payload={'pseudonym_grant':'a'*64})
        self.assertEqual([], _scoped_paths(plan, None))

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
                from colvia.project_status import _recorded_numbers, select_work_head
                key, ref = select_work_head(store.head, work)
                with self.assertRaisesRegex(RecordError, 'recorded-work-unavailable'):
                    _recorded_numbers(work, sample.workspace, key, ref, store.load)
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
        plan = {'projects':[row],'nodes':{},'exclude_unavailable':True,'notice':None}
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
