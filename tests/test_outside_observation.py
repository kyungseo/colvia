"""Reproducible, event-driven interference during ordinary Work observations."""
from contextlib import contextmanager
from unittest.mock import patch
import os
import unittest

from colvia.codec import RecordError
from colvia.graph import Registry
from colvia.platforms import posix
from colvia.records import link
from colvia.presentation import human
from colvia.outside_observation import ReadBoundary
from test_foundation_work import WorkFixture
from test_foundation_work_git import GitWorkFixture
from test_foundation_windows_observation import FilesDouble, IdentityDouble


class Transitions:
    @contextmanager
    def changing(self, name):
        sample = posix._sample_file
        writes = []

        def overlap(directory, leaf, path, info, remaining, cancelled):
            if path != name:
                return sample(directory, leaf, path, info, remaining, cancelled)
            with (self.root/name).open('ab') as stream:
                stream.write(b'outside-private-content')
            writes.append(path)
            return sample(directory, leaf, path, info, remaining, cancelled)

        with patch.object(posix, '_sample_file', overlap):
            yield writes
        self.assertTrue(writes)

    def test_delete_only_with_unrelated_append_and_absent_option(self):
        removed = self.root/'obsolete.md'
        removed.write_text('old')
        log = self.root/'events.log'
        log.write_text('first')
        self.start(scope=('obsolete.md','optional.md'))
        removed.unlink()
        log.write_text('second')
        result = self.submit()
        self.assertEqual(result['files'], ['obsolete.md'])
        self.assertEqual([x['path'] for x in result['excluded_changes']['items']], ['events.log'])
        args = dict(work='report', receipt=result['receipt'], statement='delete')
        with self.assertRaisesRegex(RecordError, 'confirm-excluded-changes'):
            self.service.accept(operation='no', **args)
        self.assertEqual(self.service.accept(operation='yes',confirm_excluded=True,**args)['state'],'completed')
        self.assertEqual(log.read_text(),'second')
        self.assertFalse(removed.exists())

    def test_distinct_empty_files_but_not_same_empty_identity(self):
        old = self.root/'empty.txt'
        new = self.root/'report.md'
        old.touch()
        self.start()
        old.replace(new)
        with self.assertRaisesRegex(RecordError, 'outside-scope-change'):
            self.submit()
        new.replace(old)
        new.touch()
        old.unlink()
        self.assertEqual(self.submit()['files'], ['report.md'])

    def test_move_out_over_existing_file_after_edit_and_recreation(self):
        result = self.root/'report.md'
        outside = self.root/'sensitive-name.dat'
        result.write_text('old')
        outside.write_text('other')
        self.start()
        result.replace(outside)
        outside.write_text('other')
        result.write_text('new')
        with self.assertRaisesRegex(RecordError,'outside-scope-change') as error:
            self.submit()
        self.assertNotIn(outside.name,str(error.exception.details))
        self.assertIn(result.name,str(error.exception.details))
        self.assertEqual(self.service.view('report')['state'],'active')

    def test_late_move_out_replacing_an_existing_file(self):
        result = self.root/'report.md'
        other = self.root/'notes.log'
        result.write_text('body')
        other.write_text('independent')
        self.start()
        result.write_text('changed')
        capture = self.service.workspace.capture
        def moved(*args, **kwargs):
            data = capture(*args,**kwargs)
            result.replace(other)
            other.write_text('independent')
            result.write_text('changed')
            return data
        with patch.object(self.service.workspace,'capture',side_effect=moved):
            with self.assertRaises(RecordError):
                self.submit()
        self.assertEqual(self.service.view('report')['state'],'active')

    def test_move_out_after_submission_then_recreate_both_bodies(self):
        side = self.root/'side.md'
        side.write_text('other')
        self.start()
        result = self.root/'report.md'
        result.write_text('review')
        review = self.submit()
        result.replace(side)
        side.write_text('other')
        result.write_text('review')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.service.accept(operation='accept',work='report',receipt=review['receipt'],statement='ok')
        self.assertEqual(self.service.view('report')['state'],'review')
        self.service.revise(operation='revise',work='report',receipt=review['receipt'],statement='again')
        result.write_text('revision')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.service.submit(operation='again',work='report',summary='again',checks=review['checks'])

    def test_file_first_seen_at_submission_must_not_replace_the_reviewed_file(self):
        self.start()
        side = self.root/'new-side.txt'
        side.write_text('new')
        result = self.root/'report.md'
        result.write_text('review')
        review = self.submit()
        side.replace(result)
        result.write_text('review')
        side.write_text('new')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.service.accept(operation='accept',work='report',receipt=review['receipt'],
                                statement='ok',confirm_excluded=True)

    def test_identical_atomic_save_at_acceptance_only_rechecks_on_change(self):
        self.start()
        target = self.root/'report.md'
        target.write_text('review')
        view = self.submit()
        service = self.service
        plan = service._object(link(service._head('report')[1],'plan'))
        result = service._object(link(service._head('report')[1],'result'))
        with patch.object(service,'_observe_from_plan',wraps=service._observe_from_plan) as observe:
            self.assertTrue(service._result_agrees(plan,result))
            observe.assert_not_called()
            fresh = self.root/'save.tmp'
            fresh.write_text('review')
            fresh.replace(target)
            self.assertTrue(service._result_agrees(plan,result))
            observe.assert_called_once()
        accepted = service.accept(operation='accept',work='report',receipt=view['receipt'],statement='ok')
        self.assertEqual(accepted['state'],'completed')

    def _replace_between_checks(self):
        self.start()
        report = self.root / 'report.md'
        report.write_bytes(b'reviewed')
        review = self.submit()
        late = self.root / 'after-submit-source.md'
        late.write_bytes(b'new source')
        self.assertFalse(report.samefile(late))
        late.replace(report)
        report.write_bytes(b'reviewed')
        return report, dict(work='report', operation='accept',
                            receipt=review['receipt'], statement='ok')

    def test_unseen_replacement_requires_matching_review_and_mode(self):
        report, args = self._replace_between_checks()
        service = self.service
        head, _ = service._head('report')
        report.write_bytes(b'different')
        with self.assertRaisesRegex(RecordError, '^reviewed-files-changed$'):
            service.accept(**args)
        self.assertEqual(service._head('report')[0], head)
        report.write_bytes(b'reviewed')
        report.chmod(0o755)
        with self.assertRaisesRegex(RecordError, '^reviewed-files-changed$'):
            service.accept(**args)
        self.assertEqual(service._head('report')[0], head)
        report.chmod(0o644)
        with patch.object(service, '_observe_from_plan', wraps=service._observe_from_plan) as observe:
            self.assertEqual(service.accept(**args)['state'], 'completed')
            self.assertEqual(observe.call_count, 2)

    def test_replacement_recheck_failure_preserves_review_until_retry(self):
        report, args = self._replace_between_checks()
        service = self.service
        head, _ = service._head('report')
        original = service.result_content('report', report.name, revision=1)
        observe = service._observe_from_plan
        for fail_at in (1, 2):
            calls = []
            def bounded(*a, **kw):
                calls.append(True)
                if len(calls) == fail_at:
                    raise RecordError('observation-entry-limit')
                return observe(*a, **kw)
            with patch.object(service, '_observe_from_plan', side_effect=bounded):
                with self.assertRaisesRegex(RecordError, '^observation-entry-limit$'):
                    service.accept(**args)
            self.assertEqual(len(calls), fail_at)
            self.assertEqual(service._head('report')[0], head)
            self.assertEqual(service.review('report')['receipt'], args['receipt'])
            self.assertEqual(service.result_content('report', report.name, revision=1), original)
        self.assertEqual(service.accept(**args)['state'], 'completed')

    def test_nonempty_transfer_by_copy_and_delete_still_stops(self):
        result = self.root/'report.md'
        result.write_text('a')
        self.start()
        (self.root/'other.txt').write_text('a')
        result.unlink()
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.submit()

    def test_move_between_two_approved_paths_preserves_user_intent(self):
        source = self.root/'before.md'
        source.write_text('approved')
        self.start(scope=('before.md','report.md'))
        source.replace(self.root/'report.md')
        result = self.submit()
        self.assertEqual(result['files'], ['before.md','report.md'])
        self.assertEqual(self.service.accept(operation='done',work='report',statement='ok',
                                             receipt=result['receipt'])['state'],'completed')

    def test_rework_review_requires_exact_confirmation(self):
        path = 'notes.log'
        (self.root/path).write_text('seed')
        with self.changing(path):
            self.start()
        (self.root/'report.md').write_text('one')
        with self.changing(path):
            review = self.submit()
        self.assertEqual(review['files'],['report.md'])
        row, = review['excluded_changes']['items']
        self.assertEqual((row['path'], row['change']), (path, 'changing'))
        self.assertNotIn('outside-private-content',human(review))
        original = review['receipt']
        self.service.revise(operation='revise',work='report',receipt=original,statement='second')
        (self.root/'report.md').write_text('two')
        with self.changing(path):
            self.assertEqual(self.service.view('report')['rework']['submission_check']['status'],'scope-checked')
            result = self.service.submit(operation='resubmit',work='report',summary='second',
                checks=review['checks'])
        self.assertEqual(result['revision'],2)
        args = dict(operation='accept',work='report',receipt=result['receipt'],statement='only the report')
        with self.assertRaisesRegex(RecordError,'confirm-excluded-changes'):
            self.service.accept(**args)
        with self.assertRaisesRegex(RecordError,'stale-result-receipt'):
            self.service.accept(**dict(args,receipt=original),confirm_excluded=True)
        (self.root/path).write_text('later')
        self.assertEqual(self.service.accept(**args,confirm_excluded=True)['state'],'completed')
        self.assertEqual((self.root/path).read_text(),'later')

    def test_unverified_departure_can_be_reviewed_and_resumed(self):
        from colvia.work import WorkService
        path = self.root/'pending.part'
        path.write_text('download')
        with self.changing(path.name):
            self.start()
        path.rename(self.root/'complete.pdf')
        (self.root/'report.md').write_text('first')
        review = self.submit()
        self.assertEqual(review['files'], ['report.md'])
        changes = {i['path']: i['change'] for i in review['excluded_changes']['items']}
        self.assertEqual(changes, {'pending.part':'missing-unverified','complete.pdf':'addition'})
        self.assertIn('계획 때 내용 미확정', human(review))
        work = WorkService(self.store, self.service.workspace)
        self.assertEqual(work.view('report')['excluded_changes'], review['excluded_changes'])
        work.revise(operation='revision', work='report', receipt=review['receipt'], statement='again')
        (self.root/'report.md').write_text('second')
        review = work.submit(operation='again',work='report',summary='done',checks=review['checks'])
        args = dict(operation='accept', work='report', receipt=review['receipt'], statement='only report')
        with self.assertRaisesRegex(RecordError,'confirm-excluded-changes'):
            work.accept(**args)
        self.assertEqual(work.accept(**args,confirm_excluded=True)['state'],'completed')
        self.assertTrue((self.root/'complete.pdf').read_text().startswith('download'))

    def test_vanished_before_start(self):
        path = self.root/'pending.part'
        path.write_text('download')
        with self.changing(path.name):
            plan = self.service.plan(operation='plan', work='report', title='Report', goal='Write',
                                     scope=['report.md'], checks=['본문 확인'])
        path.unlink()
        self.service.approve(operation='approve',work='report',receipt=plan['receipt'],statement='ok')
        self.service.start(operation='start',work='report')
        (self.root/'report.md').write_text('result')
        review = self.service.submit(operation='send', work='report', summary='ok',
                                     checks=[dict(name='본문 확인', status='passed', detail='ok')])
        self.assertEqual(review['state'],'review')

    def test_move_with_replacement_name_and_new_contents_stops(self):
        outside = self.root/'pending.part'
        outside.write_text('download')
        with self.changing(outside.name):
            self.start()
        target = self.root/'report.md'
        os.replace(outside, target)
        target.write_text('rewritten')
        outside.write_text('replacement')
        with self.assertRaises(RecordError):
            self.submit()

    def test_target_link_keeps_its_specific_refusal(self):
        (self.root/'side.txt').write_text('original')
        self.start()
        target = self.root/'report.md'
        target.unlink(missing_ok=True)
        target.symlink_to('side.txt')
        with self.assertRaisesRegex(RecordError,'opaque-edit-not-supported'):
            self.submit()

    def test_stable_move_rewritten_and_recreated_is_not_an_independent_edit(self):
        other = self.root/'side.txt'
        other.write_text('original')
        self.start()
        target = self.root/'report.md'
        os.replace(other,target)
        target.write_text('revised')
        with self.assertRaisesRegex(RecordError, 'outside-scope-change'):
            self.submit()
        other.write_text('replacement')
        with self.assertRaisesRegex(RecordError, 'outside-scope-change'):
            self.submit()
        self.assertEqual(self.service.view('report')['state'],'active')

    def test_moved_file_with_identical_reviewed_bytes_before_accept(self):
        outside = self.root/'prior.txt'
        outside.write_text('outside')
        self.start()
        target = self.root/'report.md'
        target.write_text('approved bytes')
        review = self.submit()
        os.replace(outside, target)
        target.write_text('approved bytes')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.service.accept(operation='accept',work='report',receipt=review['receipt'],statement='ok')
        self.assertEqual(self.service.view('report')['state'],'review')

    def test_unrelated_delete_then_fresh_output(self):
        other = self.root/'prior.txt'
        other.write_text('original')
        self.start()
        other.unlink()
        (self.root/'report.md').write_text('fresh result')
        result = self.submit()
        self.assertEqual(result['files'],['report.md'])
        self.assertEqual(result['excluded_changes']['items'][0]['path'],'prior.txt')

    def test_move_on_revision_uses_approved_baseline(self):
        other = self.root/'prior.txt'
        other.write_text('outside')
        self.start()
        target = self.root/'report.md'
        target.write_text('v1')
        first = self.submit()
        self.service.revise(operation='rev',work='report',receipt=first['receipt'],statement='fix')
        os.replace(other,target)
        target.write_text('v2')
        other.write_text('outside')
        with self.assertRaisesRegex(RecordError, 'outside-scope-change'):
            self.service.submit(operation='again',work='report',summary='revision',checks=first['checks'])

    def test_changing_unrelated_state_is_not_execution(self):
        from colvia.outside_review import priority
        self.assertIsNone(priority('docs/.DS_Store'))
        path = self.root/'.idea'/'workspace.xml'
        path.parent.mkdir()
        path.write_text('state')
        with self.changing('.idea/workspace.xml'):
            self.start()
            (self.root/'report.md').write_text('ok')
            self.assertEqual(self.submit()['files'], ['report.md'])

    def test_hidden_writer_does_not_block_review(self):
        path = self.root/'.notes.md.swp'
        path.write_text('state')
        with self.changing(path.name):
            self.start()
            (self.root/'report.md').write_text('ok')
            self.assertEqual(self.submit()['files'], ['report.md'])

    def test_unmeasured_source_cannot_be_moved_into_scope(self):
        outside=self.root/'live.log'
        outside.write_text('seed')
        with self.changing(outside.name):
            self.start()
        os.replace(outside,self.root/'report.md')
        with self.assertRaises(RecordError):
            self.submit()
        self.assertEqual(self.service.view('report')['state'],'active')


@unittest.skipIf(os.name=='nt','POSIX interleaving')
class Plain(Transitions,WorkFixture,unittest.TestCase):
    def test_new_file_at_directory_close_is_explicitly_unmeasured(self):
        name='appeared.txt'
        source=self.root/'source.csv'
        sample=posix._sample_file
        def write(*a,**kw):
            if a[2]==source.name:
                (self.root/name).write_text('late')
            return sample(*a,**kw)
        boundary=ReadBoundary(['report.md'])
        with patch.object(posix,'_sample_file',write):
            result=posix.snapshot(self.root,self.workspace.budget,boundary_policy=boundary)
        self.assertIn(name,boundary.finish(result).changing)

    def test_reappearance_is_never_recorded_as_absence(self):
        path='live.log'
        (self.root/path).write_text('old')
        original=os.stat
        seen=[]
        def gap(name,*args,**kw):
            if name==path and not seen and kw.get('dir_fd') is not None:
                seen.append(True)
                (self.root/path).unlink()
                (self.root/path).write_text('replacement')
                raise FileNotFoundError()
            return original(name,*args,**kw)
        boundary=ReadBoundary(['report.md'])
        with patch.object(posix.os,'stat',gap):
            result=posix.snapshot(self.root,self.workspace.budget,boundary_policy=boundary)
        self.assertTrue(seen)
        self.assertIn(path,boundary.finish(result).changing)

    def forbid_late(self,path,mutate):
        outside=self.root/path
        outside.write_text('baseline')
        self.start()
        target=self.root/'report.md'
        target.write_text('baseline')
        outside.write_text('other')
        capture=self.workspace.capture
        def change(*a,**kw):
            result=capture(*a,**kw)
            mutate(outside,target)
            return result
        with patch.object(self.workspace,'capture',side_effect=change):
            with self.assertRaises(RecordError):
                self.submit()
        self.assertEqual(self.service.view('report')['state'],'active')

    def test_legacy_plan_without_file_evidence_still_refuses_loss(self):
        from colvia.outside_review import partition
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            partition([], [], frozenset({'report.md'}), starting=True, impact=True,
                      earlier=['unverified.tmp'])

    def test_late_priority_change(self):
        self.forbid_late('run.py',lambda p,t:p.write_text('after capture'))

    def test_late_permission_change(self):
        self.forbid_late('notes.log',lambda p,t:(p.chmod(0o755),p.write_text('executable')))

    def test_late_alias_to_target(self):
        def alias(p,t):
            p.unlink()
            os.link(t,p)
        self.forbid_late('notes.log',alias)

    def test_late_deletion_matches_baseline_source(self):
        self.forbid_late('notes.log',lambda p,t:p.unlink())

    def test_disappearance_after_unmeasured_plan_is_not_a_safe_cut(self):
        outside=self.root/'source.log'
        outside.write_text('seed')
        with self.changing(outside.name):
            self.start()
        (self.root/'report.md').write_bytes(outside.read_bytes())
        capture=self.workspace.capture
        def remove(*a,**kw):
            result=capture(*a,**kw)
            outside.unlink()
            return result
        with patch.object(self.workspace,'capture',side_effect=remove):
            with self.assertRaises(RecordError):
                self.submit()
        self.assertEqual(self.service.view('report')['state'],'active')

    def test_disclosed_post_plan_temp_can_vanish_after_capture(self):
        self.start()
        (self.root/'report.md').write_text('result')
        tmp=self.root/'new.tmp'
        tmp.write_text('temporary')
        capture=self.workspace.capture
        def remove(*a,**kw):
            result=capture(*a,**kw)
            tmp.unlink()
            return result
        with self.changing(tmp.name), patch.object(self.workspace,'capture',side_effect=remove):
            review=self.submit()
        self.assertEqual(review['files'],['report.md'])
        row,=review['excluded_changes']['items']
        self.assertEqual((row['path'],row['change']),('new.tmp','changing'))

    def test_unmeasured_executable_stays_strict(self):
        path=self.root/'binary'
        path.write_text('tool')
        path.chmod(0o755)
        with self.changing(path.name), self.assertRaises(RecordError):
            self.start()

    def test_old_reader_cannot_drop_incomplete_evidence(self):
        self.start()
        (self.root/'report.md').write_text('result')
        (self.root/'other.log').write_text('seed')
        with self.changing('other.log'):
            self.submit()
        ref=link(self.result(),'observation')
        self.assertIn(ref.version,(9,10))
        self.assertEqual(self.service._object(ref).payload['changing'], ['other.log'])
        plan=self.service._object(link(self.result(),'plan'))
        baseline=link(plan,'baseline')
        self.assertIn(baseline.version,(9,10))
        prior=Registry(schema for (kind,version),schema in self.service.registry._schemas.items()
                       if kind!='observation.snapshot' or version<=8)
        with self.assertRaisesRegex(RecordError,'unknown-required-kind'):
            prior.inspect(baseline,self.store.load(baseline),required=True)
        old=Registry(schema for (kind,version),schema in self.service.registry._schemas.items()
                     if kind!='observation.snapshot' or version<=2)
        with self.assertRaisesRegex(RecordError,'unknown-required-kind'):
            old.inspect(ref,self.store.load(ref),required=True)

    def test_late_renames_do_not_grant_new_file_authority(self):
        self.start()
        (self.root/'report.md').write_text('ok')
        outside=self.root/'other'
        outside.write_text('one')
        capture=self.workspace.capture
        def arrived(*a,**kw):
            result=capture(*a,**kw)
            (self.root/'new.tmp').write_text('transient')
            replacement=self.root/'next'
            replacement.write_text('different')
            os.replace(replacement,outside)
            return result
        with patch.object(self.workspace,'capture',side_effect=arrived):
            view=self.submit()
        self.assertEqual(view['files'],['report.md'])
        self.assertEqual(outside.read_text(),'different')
        self.assertEqual((self.root/'new.tmp').read_text(),'transient')

    def test_incomplete_read_is_not_a_permission_or_a_budget_exception(self):
        self.start()
        (self.root/'report.md').write_text('ok')
        with patch.object(posix,'_sample_file',side_effect=PermissionError(13,'denied')):
            with self.assertRaises(PermissionError):
                self.submit()
        self.assertEqual(self.service.view('report')['state'],'active')


@unittest.skipIf(os.name=='nt','POSIX interleaving')
class Repo(Transitions,GitWorkFixture,unittest.TestCase):
    def test_departed_metadata_does_not_poison_content_scan(self):
        path='draft.tmp'
        (self.root/path).write_text('outside')
        original=os.stat
        seen=[]
        def vanish(name,*args,**kw):
            if name==path and not seen and kw.get('dir_fd') is not None:
                seen.append(True)
                (self.root/path).unlink()
                raise FileNotFoundError()
            return original(name,*args,**kw)
        with patch.object(posix.os,'stat',vanish):
            self.start()
        self.assertTrue(seen)
        (self.root/'report.md').write_text('result')
        self.assertEqual(self.submit()['state'],'review')


@unittest.skipUnless(os.sys.platform=='darwin','native managed enrollment')
class Enrollment(unittest.TestCase):
    def test_enrollment_does_not_grant_any_future_input(self):
        from test_managed_projection import ManagedProjectionTests
        case=ManagedProjectionTests('test_dependency_drift_before_first_rename')
        self.addCleanup(case.doCleanups)
        case.setUp()
        (case.root/'notes.log').write_bytes(b'outside')
        with Transitions.changing(case,'notes.log'):
            case.managed.enable('enroll',case.managed.notice()['receipt'],'Enable')
        plan=case.managed.plan('new','quote','quote.csv','schema.txt','Quote','Check total')
        self.assertIn('receipt',plan)


class WindowsRead(WorkFixture,unittest.TestCase):
    def test_writer_sharing_violation_only_for_verified_outside_file(self):
        from colvia.platforms.windows_observation import Observer
        class Writer(IdentityDouble):
            @contextmanager
            def opened(api,path,**options):
                if path.name=='source.csv' and options.get('share')==1:
                    error=PermissionError('busy')
                    error.winerror=32
                    raise error
                yield path
        files=FilesDouble()
        files.api=Writer()
        observer=Observer(files=files)
        boundary=ReadBoundary(['report.md'])
        view=observer.snapshot(self.root,self.workspace.budget,boundary_policy=boundary)
        self.assertEqual(boundary.finish(view).changing,('source.csv',))
        self.assertFalse(view.entries)
        for options in ({},{'boundary_policy':ReadBoundary(['source.csv'])}):
            with self.assertRaises(PermissionError):
                observer.snapshot(self.root,self.workspace.budget,**options)

    def test_late_writer_during_handle_close_cannot_supply_content(self):
        from colvia.platforms.windows_observation import Observer
        class Writer(IdentityDouble):
            calls=0
            def state(api,h,path,**kwargs):
                if path.name=='source.csv':
                    api.calls+=1
                    if api.calls==4:
                        with path.open('ab') as f:
                            f.write(b'new line')
                return super().state(h,path,**kwargs)
        for scope in (['report.md'],['source.csv']):
            files=FilesDouble()
            files.api=Writer()
            observer=Observer(files=files)
            boundary=ReadBoundary(scope)
            def scan():
                return boundary.finish(observer.snapshot(self.root,self.workspace.budget,
                                                        boundary_policy=boundary))
            if scope==['source.csv']:
                with self.assertRaises(RecordError):
                    scan()
            else:
                result=scan()
                self.assertEqual(result.changing,('source.csv',))
                self.assertFalse(result.entries)

    def test_second_open_sharing_denial_is_not_generic_access_denial(self):
        from colvia.platforms.windows_observation import Observer
        for code in (32,5):
            class Conflict(IdentityDouble):
                @contextmanager
                def opened(api,path,**options):
                    if path.name=='source.csv' and options.get('access')==0x80000080:
                        exc=PermissionError('unavailable')
                        exc.winerror=code
                        raise exc
                    yield path
            files=FilesDouble()
            files.api=Conflict()
            observer=Observer(files=files)
            boundary=ReadBoundary(['report.md'])
            def read():
                return boundary.finish(observer.snapshot(self.root,self.workspace.budget,
                                                        boundary_policy=boundary))
            if code==5:
                with self.assertRaises(PermissionError):
                    read()
            else:
                result=read()
                self.assertEqual(result.changing,('source.csv',))
                self.assertFalse(result.entries)

    def test_linked_snapshot_is_never_cached(self):
        from types import SimpleNamespace
        from colvia.platforms.windows_plan_inventory import for_plan_recheck, remember
        snapshot=SimpleNamespace(changing=(),linked=frozenset({'linked'}))
        observation=SimpleNamespace(snapshot=snapshot)
        self.assertIsNone(for_plan_recheck(None,observation,{'file'}))
        self.assertIsNone(remember(None,None,None,observation))

    @unittest.skipIf(os.name=='nt','simulate a remounted POSIX device')
    def test_metadata_is_not_authority(self):
        from dataclasses import replace
        from colvia.outside_observation import file_ids
        view = posix.snapshot(self.root, self.workspace.budget)
        item, = view.inventory
        paths = {'source.csv'}
        expected = file_ids(view, paths)
        remounted = replace(view, native_volume='other',
                            inventory=(replace(item,volume='other'),))
        self.assertEqual(file_ids(remounted, paths), expected)
        with self.assertRaises(RecordError):
            file_ids(replace(view, native_volume='other'), paths)
        with self.assertRaises(RecordError):
            file_ids(replace(view, inventory=()), paths)

    def test_display_priority_does_not_approve_or_reject(self):
        from colvia.outside_review import requires_stability
        for path in ('.DS_Store', '.notes.md.swp', '.idea/workspace.xml',
                     '.vscode/settings.json', 'temp/state.log', 'docs/.draft'):
            self.assertFalse(requires_stability(path),path)
        for path in ('.env.dev', '.claude/settings.local.json', '.vscode/tasks.json',
                     '.idea/runConfigurations/build.xml', 'AGENTS.md','a.py', 'secrets/.DS_Store'):
            self.assertTrue(requires_stability(path),path)

    def test_controls_and_aliases_stay_strict(self):
        boundary=ReadBoundary(['docs/report.md'])
        for path in ('DOCS','docs/Report.md','docs/report.md/x','AGENTS.md','CLAUDE.md',
                     '.colvia-link.json','.git/index','source/.gitattributes','colvia.cmd'):
            self.assertFalse(boundary.independent(path),path)


class MovementEvidence(unittest.TestCase):
    def _snapshot(self, file_id='abc:10', volume='disk'):
        import stat
        s = posix.NativeStamp('side.txt',volume,file_id,stat.S_IFREG|0o644,10,1,1)
        return posix.Snapshot(posix.NativeLocation('/project','disk','root'),
                              ({'path':'side.txt','kind':'regular'},),(s,),10,inventory=(s,))

    def test_changed_windows_creation_does_not_turn_a_move_into_a_fresh_file(self):
        from colvia.outside_observation import source_pages, check_snapshot
        pages = source_pages(self._snapshot(),set())
        self.assertEqual(sum(map(len,pages)),32)
        # Same name, after separate authorization to edit this path.
        check_snapshot(pages,self._snapshot(),{'side.txt'})
        # A distinct file at a reused pathname is not a match.
        check_snapshot(pages,self._snapshot('def:10'),{'side.txt'})
        for ident in ['abc:10','abc:99']:
            with self.assertRaisesRegex(RecordError,'outside-scope-change'):
                from dataclasses import replace
                snap = self._snapshot(ident)
                moved = replace(snap,entries=({'path':'output.txt','kind':'regular'},),
                                inventory=(replace(snap.inventory[0],native_path='output.txt'),))
                check_snapshot(pages,moved,{'output.txt'})

    def test_missing_inventory_and_device_mismatch_stop(self):
        from dataclasses import replace
        from colvia.outside_observation import source_pages
        for snap in [replace(self._snapshot(),inventory=()),self._snapshot(''),
                     self._snapshot(volume='other')]:
            with self.assertRaises(RecordError):
                source_pages(snap,set())

    def test_page_substitution_and_malformed_page_stop(self):
        from colvia.outside_observation import stored_pages, page_schema
        from colvia.codec import Edge, decode_envelope, encode_envelope
        from colvia.records import record
        obj,raw=record('observation.files',{'ids':'QUFBQUFBQUFBQUFBQUFBQQ=='},{})
        ref,body=encode_envelope('observation.snapshot',7,{'links':{'files':[0]}},(Edge('integrity',obj),))
        with self.assertRaisesRegex(RecordError,'object-identity-mismatch'):
            stored_pages(decode_envelope(ref,body), lambda _:raw+b'x')
        for ids in ('','AA==','QUFBQUFBQUFBQUFBQUFBQQ==','not-a-page'):
            with self.assertRaises(RecordError):
                page_schema().payload({'ids':ids,'links':{}})

    def test_large_scope_still_rejects_matching_identity(self):
        from colvia.outside_observation import source_pages, reject_moves
        pages = source_pages(self._snapshot(),set())
        from hashlib import sha256
        targets={str(i):sha256(str(i).encode()).hexdigest() for i in range(20)}
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            reject_moves(pages,dict(targets,alias=targets['0']))
        reject_moves(pages,targets)
        targets['match']=pages[0][:16].hex()*2
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            reject_moves(pages,targets)
