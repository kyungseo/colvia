"""Git topology changes during one Work, using synthetic local fixtures only."""
from pathlib import Path
import unittest,uuid
from colvia.binding import Locator,ProjectBinding,WorkspaceRegistration
from colvia.codec import RecordError
from colvia.connection import Connections
from colvia.storage.sqlite import GenerationStore
from colvia.workspace import LocalWorkspace
from colvia.work import WorkService
from test_foundation_binding import P,I,W
from test_foundation_git import GitFixture

class GitWorkFixture(GitFixture):
    def setUp(self):
        super().setUp();self.store=GenerationStore.create(self.home/'state.sqlite3',project=P,instance=I,generation='g',active_check=lambda:None)
        top=self.git.topology(self.root);self.locator=Locator(P,I,1,'a'*64)
        Connections(self.store).connect(operation='connect',binding=ProjectBinding(self.locator,'git',top.common),observed=top,
            workspace=WorkspaceRegistration(W,top.root,top.gitdir),verify_topology=lambda:self.git.topology(self.root))
        self.service=WorkService(self.store,LocalWorkspace(self.store,self.root,W,git=self.git,locator_reader=lambda:self.locator))
    def tearDown(self):self.store.close();super().tearDown()
    def start(self,scope=('report.md',)):
        plan=self.service.plan(operation='plan',work='report',title='보고서',goal='본문 보완',scope=scope,checks=['본문 확인'])
        self.service.approve(operation='approve',work='report',receipt=plan['receipt'],statement='진행')
        self.service.start(operation='start',work='report')
    def submit(self):
        return self.service.submit(operation='submit',work='report',summary='본문 보완',checks=[dict(name='본문 확인',status='passed',detail='확인')])
    def nested(self):
        parent=self.root/'.claude/worktrees';parent.mkdir(parents=True)
        child=parent/'child';self.command('worktree','add','-q','-b','child',str(child))
        top=self.git.topology(child);connections=Connections(self.store)
        connections.register(operation='register',locator=self.locator,observed=top,
            workspace=WorkspaceRegistration(str(uuid.uuid4()),top.root,top.gitdir),registrations=connections.registrations(top),verify_topology=lambda:self.git.topology(child))
        return parent


class GitWorkTests(GitWorkFixture,unittest.TestCase):
    def test_nested_repositories_are_disclosed_without_admitting_contents(self):
        from colvia.presentation import human
        for folder in ('vendor/lib','.venv/src/pkg'):
            self.command('init','-q',str(self.root/folder))
            (self.root/folder/'local.txt').write_bytes(b'not part of this work')
        (self.root/'.gitignore').write_bytes(b'.venv/\n')
        args = dict(operation='p',work='report',title='report',goal='edit',scope=['report.md'],checks=['본문 확인'])
        plan = self.service.plan(**args)
        for item in (plan,self.service.plan(**args),self.service.plan_review('report')):
            self.assertEqual(item['excluded_repositories'],['.venv/src/pkg','vendor/lib'])
            self.assertIn('vendor/lib',human(item))
        self.service.approve(operation='a',work='report',receipt=plan['receipt'],statement='ok')
        self.service.start(operation='s',work='report')
        (self.root/'report.md').write_bytes(b'edited')
        (self.root/'vendor/lib/local.txt').write_bytes(b'other')
        review = self.submit()
        self.assertEqual(review['files'],['report.md'])
        self.assertEqual(review['excluded_repositories'],plan['excluded_repositories'])
        self.assertIn('vendor/lib',human(review))
        self.service.accept(operation='c',work='report',receipt=review['receipt'],statement='ok')

    def test_new_worktree_and_an_independent_change_during_work(self):
        self.start()
        (self.root/'report.md').write_bytes(b'edited')
        (self.root/'notes.txt').write_bytes(b'outside')
        self.command('worktree','add','-q','-b','parallel',str(self.root/'.claude/worktrees/job'))
        review = self.submit()
        self.assertIn('.claude/worktrees/job',review['excluded_repositories'])
        self.assertEqual(review['excluded_changes']['count'],1)
        self.service.accept(operation='c',work='report',receipt=review['receipt'],statement='ok',
                            confirm_excluded=True,confirm_instructions=True)

    def check_worktree_layout(self, location, *, add='before', remove=False):
        def create():
            self.command('worktree','add','-q','-b','extra',str(location))
        if add=='before':
            create()
        self.start()
        (self.root/'report.md').write_bytes(b'edited')
        if add=='during':
            create()
        review = self.submit()
        if add=='after':
            create()
        if remove:
            self.command('worktree','remove',str(location))
        self.service.accept(operation='c',work='report',receipt=review['receipt'],statement='ok',
                            confirm_excluded=True,confirm_instructions=True)
        return review

    def test_worktree_inside_registered_workspace(self):
        self.check_worktree_layout(self.nested()/'child/job')

    def test_worktree_inside_excluded_repository(self):
        self.command('init','-q',str(self.root/'outer'))
        review = self.check_worktree_layout(self.root/'outer/job')
        self.assertEqual(review['excluded_repositories'],['outer'])

    def test_worktree_beside_registered_workspace(self):
        self.check_worktree_layout(self.nested()/'job')

    def test_worktree_added_beside_registered_workspace(self):
        self.check_worktree_layout(self.nested()/'job',add='during')

    def test_worktree_appears_after_submission(self):
        self.check_worktree_layout(self.root/'jobs/job',add='after')

    def test_worktree_removed_after_submission(self):
        self.check_worktree_layout(self.root/'jobs/job',remove=True)

    def test_folder_cannot_hide_an_existing_file_or_new_target(self):
        self.command('init','-q',str(self.root/'vendor/lib'))
        with self.assertRaisesRegex(RecordError,'boundary-swallows-protected'):
            self.start(('vendor/lib/new.txt',))
        (self.root/'old').mkdir()
        (self.root/'old/note').write_bytes(b'previously observed')
        self.start()
        (self.root/'report.md').write_bytes(b'edited')
        self.command('init','-q',str(self.root/'old'))
        with self.assertRaisesRegex(RecordError,'boundary-swallows-protected'):
            self.submit()

    def test_repository_over_selected_folder_after_submission_stops_acceptance(self):
        (self.root/'sub').mkdir()
        path = self.root/'sub/doc'
        path.write_bytes(b'before')
        self.start(('sub/doc',))
        path.write_bytes(b'edited')
        review = self.submit()
        self.command('init','-q',str(path.parent))
        with self.assertRaises(RecordError):
            self.service.accept(operation='c',work='report',receipt=review['receipt'],statement='ok')

    def test_sparse_and_partial_reasons(self):
        from colvia.presentation import failure
        for code,reason in [('sparse-worktree-not-supported','sparse checkout'),
                            ('partial-clone-not-supported','복제')]:
            self.assertIn(reason,failure(code))

    def test_skipped_rules_preserve_effective_policy_through_acceptance(self):
        rules = self.root/'.gitattributes'
        rules.write_bytes(b'*.sh text # comment\n!other.md text\n*.md te$xt\n*.md text = auto\n*.md -\n')
        self.start()
        (self.root/'report.md').write_bytes(b'edited\n')
        self.submit()
        override = self.root/'.git/info/attributes'
        override.write_bytes(b'*.sh text eol=lf # ignored\n')
        result = self.service.review('report')
        self.service.accept(operation='accept',work='report',receipt=result['receipt'],statement='ok',
                            confirm_excluded=True,confirm_instructions=True)

    def test_warning_does_not_mask_an_effective_rule_change(self):
        self.start()
        (self.root/'report.md').write_bytes(b'edited\n')
        self.submit()
        override = self.root/'.git/info/attributes'
        override.write_bytes(b'*.md text\n*.sh text # ignored\n')
        with self.assertRaises(RecordError) as caught:
            result = self.service.review('report')
            self.service.accept(operation='accept',work='report',receipt=result['receipt'],statement='ok',
                                confirm_excluded=True,confirm_instructions=True)
        self.assertEqual(caught.exception.code,'ordinary-git-basis-changed')

    def test_parent_exclude_after_app_nested_worktree_does_not_block_submission(self):
        self.start();self.nested()
        with (self.root/'.git/info/exclude').open('ab') as out:out.write(b'.claude/worktrees/\n')
        (self.root/'report.md').write_text('new report')
        self.assertEqual('review',self.submit()['state'])
    def test_individual_exclude_with_nonworkspace_parent_sibling(self):
        parent=self.nested();(parent/'ordinary.txt').write_text('keep visible')
        self.start()
        with (self.root/'.git/info/exclude').open('ab') as out:out.write(b'.claude/worktrees/child/\n')
        (self.root/'report.md').write_text('new report');self.assertEqual('review',self.submit()['state'])
    def test_policy_edit_cannot_hide_scope_escape_at_publication(self):
        (self.root/'.gitignore').write_text('');(self.root/'reference.md').write_text('original')
        self.start(('report.md','.gitignore'))
        (self.root/'.gitignore').write_text('reference.md\n');(self.root/'reference.md').write_text('changed')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):self.submit()
    def test_unchanged_symlink_allows_regular_work_but_retarget_refuses(self):
        (self.root/'link').symlink_to('report.md');self.start();(self.root/'report.md').write_text('new report')
        (self.root/'link').unlink();(self.root/'link').symlink_to('elsewhere')
        with self.assertRaisesRegex(RecordError,'outside-scope-change|opaque-context-changed'):self.submit()

if __name__=='__main__':unittest.main()
