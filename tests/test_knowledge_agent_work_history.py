
"""Knowledge keeps historical acceptance separate from the live Work outcome."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from colvia import work_dependencies, work_lifecycle
from colvia.cli import main
from colvia.codec import RecordError
from colvia.knowledge import managed_lookup
from colvia.knowledge_portal import page, source_page
from colvia.project_status import accepted_result
from colvia.work import WorkService
import test_knowledge_portal_setup_catalog as fixtures


class AcceptanceHistoryTests(TestCase):
    def setUp(self):
        sample = fixtures.SetupCatalogTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.sample, self.entry, self.root = sample, sample.entry, sample.root

    def command(self,*args,json_output=True):
        flags = ['--json'] if json_output else []
        with redirect_stdout(StringIO()) as output:
            code = main(['--root',str(self.root),*flags,*args],entry=self.entry)
        self.assertEqual(0,code,output.getvalue())
        return json.loads(output.getvalue()) if json_output else output.getvalue()

    def work(self, callback):
        _,store,workspace = self.entry.workspace(self.root,readonly=False)
        with closing(store):
            return callback(WorkService(store,workspace))

    def accepted(self, name, files):
        def record(service):
            for path in files:
                (self.root/path).write_text('Unreviewed draft\n')
            initial = service.plan(operation=f'p-{name}',work=name,title='Retry decision ' + name,
                                   goal='Avoid duplicate requests',scope=list(files),checks=['Review'])
            service.approve(operation=f'a-{name}',work=name,receipt=initial['receipt'],statement='Scope confirmed')
            service.start(operation=f's-{name}',work=name)
            for path,content in files.items():
                (self.root/path).write_text(content,encoding="utf-8",newline="")
            self.submit(service,name,1)
        self.work(record)

    def submit(self, service, name, revision):
        args = dict(operation=f'sub-{name}-{revision}',work=name,summary='Recorded retry policy',
                    checks=[{'name':'Review','status':'passed','detail':'Verified retry policy'}])
        result = service.submit(**args)
        service.accept(operation=f'acc-{name}-{revision}',work=name,receipt=result['receipt'],
                       statement='Verified bounded retries')

    def reopen(self, name):
        self.work(lambda service:service.revise(operation=f'reopen-{name}',work=name,
                  receipt=service.view(name)['reopen_receipt'],statement='Recheck behavior under load'))

    def grant_work(self):
        offer = self.sample.cli('select','--agent-work')
        self.sample.cli('select','--agent-work','--receipt',offer['receipt'])

    def assert_earlier(self,name,state,now_scope='waiting'):
        listed = self.command('project','status','--accepted')
        row = next(row for row in listed['items'] if row['work']==name)
        self.assertEqual(('previously-accepted',state),(row['group'],row['state']))
        self.assertNotIn('decision',row)
        response = self.command('ordinary','accepted',name,'--path','retry.md')
        self.assertEqual(('accepted-work-history',state,1),
                         (response['kind'],response['current_state'],response['last_accepted']['revision']))
        self.assertEqual(row['last_accepted'],response['last_accepted'])
        self.assertNotIn('revision',response)
        self.assertEqual('OrbitMarker accepted revision one.\n',response['content']['after']['text'])
        def current(service):
            with self.assertRaisesRegex(RecordError,'work-not-currently-accepted'):
                accepted_result(service,work=name)
            root = service.store.root()
            self.assertEqual(now_scope,work_dependencies._outcome(name,root.heads,service.store.load)['status'])
            from colvia.git_integration import GitIntegration

            with self.assertRaisesRegex(RecordError,'git-accepted-result-required'):
                GitIntegration(service.store,service.workspace,None)._selected([name])
        self.work(current)
        return response['last_accepted']

    def test_reopen_discard_and_reaccept_preserve_exact_versions(self):
        self.accepted('retry',{'retry.md':'OrbitMarker accepted revision one.\n'})
        self.grant_work()
        snap = managed_lookup(self.entry,self.root)[0].snapshot
        initial, = snap().lookup('OrbitMarker')['results']
        self.reopen('retry')
        (self.root/'retry.md').write_text('Current draft diverges.\n')
        pins = self.assert_earlier('retry','active')
        self.assertNotIn('excerpt',snap().open(initial['work']['source']['id']))
        result = snap().lookup('OrbitMarker')
        item, = result['results']
        self.assertEqual('previously-accepted',item['work']['state'])
        hit = next(source for row in item['rows'] for source in row['sources'] if 'excerpt' in source)
        opened = snap().open(hit['id'],document=True)
        self.assertEqual(sha256(b'OrbitMarker accepted revision one.\n').hexdigest(),opened['sha256'])
        self.assertEqual('different',opened['current_file'])
        self.assertIn('OrbitMarker accepted revision one.',opened['document'])
        from colvia.knowledge_continue import work_excerpt
        with self.assertRaisesRegex(RecordError,'knowledge-work-selection-changed'):
            work_excerpt(managed_lookup(self.entry,self.root)[0],item['work']['source']['id'],None,'OrbitMarker',False)
        agent, = self.sample.cli('search','--agent','OrbitMarker')['results']
        self.assertEqual(1,agent['last_accepted']['revision'])
        self.assertNotIn('acceptance',agent)
        for lang, label in [('ko','이전에 수락한'),('en','Previously accepted')]:
            with patch('colvia.ui_language.ui_language',return_value=lang):
                self.assertIn(label,self.command('ordinary','accepted','retry',json_output=False))
                self.assertIn(label,self.command('project','status','--accepted',json_output=False))
                self.assertIn(label,page(result,'OrbitMarker'))
                self.assertIn(label,source_page(opened,'OrbitMarker'))

        self.work(lambda service:self.submit(service,'retry',2))
        current = self.command('ordinary','accepted','retry','--path','retry.md')
        earlier = self.command('ordinary','accepted','retry','--revision','1','--path','retry.md')
        self.assertEqual(('accepted-work',2),(current['kind'],current['revision']))
        self.assertEqual('Current draft diverges.\n',current['content']['after']['text'])
        self.assertEqual(pins,earlier['last_accepted'])
        self.assertEqual('completed',earlier['current_state'])
        self.assertIn('OrbitMarker',snap().open(hit['id'],document=True)['excerpt'])

        def discard(service):
            args = service,'retry','discard','Superseded by operations review','',''
            preview = work_lifecycle.proposal(*args)[0]
            work_lifecycle.apply(*args,preview['receipt'],'discard-retry')
        self.reopen_second()
        self.work(discard)
        result = self.command('ordinary','accepted','retry','--path','retry.md')
        self.assertEqual(('discarded',2),(result['current_state'],result['last_accepted']['revision']))
        self.assertEqual('Current draft diverges.\n',result['content']['after']['text'])

    def reopen_second(self):
        self.work(lambda service:service.revise(operation='reopen-retry-again',work='retry',
                  receipt=service.view('retry')['reopen_receipt'],statement='Post-accept follow-up'))

    def test_file_batch_and_late_credential_are_both_checked(self):
        self.grant_work()
        files = {f'sample-{i:04d}.md': 'Stable operations guide.\n' for i in range(384)}
        files['sample-0384.md'] = 'FarOrbitMarker bounds retries.\n'
        self.accepted('a-clean',files)
        # A later credential in the same accepted result must withhold an earlier match.
        self.accepted('z-withheld',{
            f'other-{i:04d}.md':'Stable operations guide.\n' for i in range(1,384)
        } | {'other-0000.md':'EarlyWorkMarker is a synthetic query.\n',
             'other-0384.md':'api_key: ' + 'q'*30 + '\n'})
        started = monotonic()
        result = self.sample.cli('search','--agent','FarOrbitMarker')
        self.assertEqual(['Retry decision a-clean'],[item['title'] for item in result['results']])
        self.assertNotIn('work-scan-limit',result['incomplete'])
        hidden = self.sample.cli('search','--agent','EarlyWorkMarker')
        self.assertEqual([],hidden['results'])
        self.assertIn('agent-credential-evidence-withheld',hidden['incomplete'])
        print(f"Accepted file 385 and late credential across two Works: {monotonic()-started:.3f}s for both searches")

    def test_byte_batch_and_time_slice(self):
        self.grant_work()
        filler = 'Retry service integration notes.\n'
        content = filler*(900_000//len(filler))
        self.assertGreater(19*len(content),16*1024**2)
        files = {f'batch-{i:02d}.md':content for i in range(19)}
        files['batch-19.md'] = 'AfterBytesMarker confirms the checklist.\n'
        self.accepted('bytes',files)
        started = monotonic()
        result = self.sample.cli('search','--agent','AfterBytesMarker')
        self.assertEqual(['Retry decision bytes'],[item['title'] for item in result['results']])
        self.assertNotIn('work-scan-limit',result['incomplete'])
        print(f"Read {19*len(content)} accepted bytes before matching: {monotonic()-started:.3f}s")

        from colvia import knowledge_work
        tick = iter(range(1000))
        with patch.object(knowledge_work,'monotonic',side_effect=lambda:next(tick)), \
                patch.object(knowledge_work,'AGENT_WORK_SECONDS',1000):
            resumed = self.sample.cli('search','--agent','AfterBytesMarker')
        self.assertEqual(result['results'],resumed['results'])
        tick = iter(range(1000))
        with patch.object(knowledge_work,'monotonic',side_effect=lambda:next(tick)), \
                patch.object(knowledge_work,'AGENT_WORK_SECONDS',3):
            limited = self.sample.cli('search','--agent','AfterBytesMarker')
        self.assertEqual(('partial',[]),(limited['status'],limited['results']))
        self.assertIn('work-scan-limit',limited['incomplete'])
        from colvia.knowledge_ui import agent_notice
        with patch('colvia.ui_language.ui_language',return_value='en'):
            self.assertIn('still unchecked',agent_notice(limited))
        self.assertIn('아직 확인하지 못한 Work',limited['notice'])



    def test_grant_changed_before_agent_response_is_withheld(self):
        from colvia.knowledge import Snapshot

        self.accepted('revoked',{'revoked.md':'DuringRequestMarker is an accepted detail.\n'})
        self.grant_work()
        offer = self.sample.cli('select','--agent-clear')
        lookup = Snapshot.lookup

        def revoke_after_read(snapshot,*args,**kwargs):
            value = lookup(snapshot,*args,**kwargs)
            self.assertTrue(value['results'])
            self.sample.cli('select','--agent-clear','--receipt',offer['receipt'])
            return value

        with patch.object(Snapshot,'lookup',revoke_after_read):
            result = self.sample.cli('search','--agent','DuringRequestMarker')
        self.assertEqual(('partial',[]),(result['status'],result['results']))
        self.assertIn('agent-scope-changed',result['incomplete'])
        self.assertTrue(self.sample.cli('search','DuringRequestMarker')['results'])

    def test_protected_acceptance_does_not_have_ordinary_reopen_transition(self):
        from test_scoped_git_text_auto import TextAutoCases

        fixture = TextAutoCases()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        fixture.add_eol_fixture()
        submitted = fixture.submitted()
        fixture.accept(submitted)
        old = fixture.scope_head()
        fixture.cli('revise','--receipt',submitted['receipt'],'--statement','Reopen request',
                    error='scoped-git-revision-receipt-changed')
        self.assertEqual(old,fixture.scope_head())


    def test_worktree_edit_between_files_keeps_stored_acceptance(self):
        self.accepted('values',{'a.md':'Alpha content.\n','b.md':'StoredOrbitMarker is the accepted value.\n'})
        self.grant_work()
        read = WorkService._result_body
        visits = []

        def read_then_edit(service,*args,**kwargs):
            body = read(service,*args,**kwargs)
            visits.append(body.get('sha256'))
            if len(visits)==1:
                (self.root/'b.md').write_text('WorkingDraftMarker is an unreviewed value.\n')
            return body

        with patch.object(WorkService,'_result_body',read_then_edit):
            result = self.sample.cli('search','--agent','StoredOrbitMarker')
        self.assertEqual(2,len(visits))
        item, = result['results']
        self.assertEqual(1,item['acceptance']['revision'])
        self.assertIn('StoredOrbitMarker',item['evidence'][0]['excerpt'])
        self.assertNotIn('WorkingDraftMarker',json.dumps(result))

    def test_replacement_acceptance_during_scan_withholds_old_result(self):
        self.accepted('replace',{'a.md':'OldOrbitMarker initial acceptance.\n','b.md':'Original checklist.\n'})
        self.grant_work()
        read = WorkService._result_body
        changed = False

        def replace_after_first_file(service,*args,**kwargs):
            nonlocal changed
            body = read(service,*args,**kwargs)
            if not changed:
                changed = True
                self.reopen('replace')
                (self.root/'a.md').write_text('NewOrbitMarker revised acceptance.\n')
                self.work(lambda svc:self.submit(svc,'replace',2))
            return body

        with patch.object(WorkService,'_result_body',replace_after_first_file), redirect_stdout(StringIO()) as output:
            code = main(['--root',str(self.root),'--json','knowledge','search','--agent','OldOrbitMarker'],
                        entry=self.entry)
        self.assertTrue(changed)
        self.assertEqual(2,code)
        response = json.loads(output.getvalue())
        self.assertEqual('list-changed',response['error'])
        self.assertNotIn('results',response)
        actual, = self.sample.cli('search','--agent','NewOrbitMarker')['results']
        self.assertEqual(2,actual['acceptance']['revision'])

    def test_revoke_during_body_scan_and_stop_mid_work(self):
        from colvia import knowledge_work

        self.accepted('checked',{'a.md':'EarlyMatchOrbit is a synthetic query.\n','b.md':'Other content.\n'})
        self.grant_work()
        read = WorkService._result_body
        time_now = 0
        visits = 0

        def force_deadline(service,*args,**kwargs):
            nonlocal time_now,visits
            value = read(service,*args,**kwargs)
            visits += 1
            time_now = knowledge_work.AGENT_WORK_SECONDS + 1
            return value

        with patch.object(WorkService,'_result_body',force_deadline), \
                patch.object(knowledge_work,'monotonic',side_effect=lambda:time_now):
            partial = self.sample.cli('search','--agent','EarlyMatchOrbit')
        self.assertEqual(1,visits)
        self.assertEqual(('partial',[]),(partial['status'],partial['results']))
        self.assertIn('work-scan-limit',partial['incomplete'])

        offer = self.sample.cli('select','--agent-clear')
        revoked = False

        def revoke_after_first_file(service,*args,**kwargs):
            nonlocal revoked
            value = read(service,*args,**kwargs)
            if not revoked:
                revoked = True
                self.sample.cli('select','--agent-clear','--receipt',offer['receipt'])
            return value

        with patch.object(WorkService,'_result_body',revoke_after_first_file):
            result = self.sample.cli('search','--agent','EarlyMatchOrbit')
        self.assertTrue(revoked)
        self.assertEqual(('partial',[]),(result['status'],result['results']))
        self.assertIn('agent-scope-changed',result['incomplete'])
        self.assertTrue(self.sample.cli('search','EarlyMatchOrbit')['results'])
