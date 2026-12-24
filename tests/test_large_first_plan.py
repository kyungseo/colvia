"""Small real Git fixtures for large-plan staging, interruption and lineage."""
from contextlib import closing, redirect_stdout
from io import StringIO
import os
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from colvia.adapters.git import Git
from colvia.backup import ExportBudget, ImportedSnapshot
from colvia.backup_service import export_backup
from colvia.binding import Locator, ProjectBinding, WorkspaceRegistration
from colvia.codec import RecordError, canonical_bytes
from colvia.connection import Connections
from colvia.graph import AuditBudget
from colvia.records import application_registry, link
from colvia.storage import sqlite
from colvia.storage.authority import Authority
from colvia.work import WorkService, work_key
from colvia.workspace import LocalWorkspace
from test_foundation_binding import I, P, W
from test_foundation_git import EXECUTABLE, GitFixture


LOCATOR = Locator(P, I, 1, 'a'*64)
LIMIT = 16 * 1024
REQUEST = dict(operation='initial',work='edit',title='Initial plan',goal='Edit the report',
               scope=['report.md'],checks=['Read report'])


def service(store, root, git):
    return WorkService(store, LocalWorkspace(store,root,W,git=git,locator_reader=lambda:LOCATOR))


def interrupted(root, authority, point):
    with closing(Authority(authority,project=P).store()) as store:
        work = service(store,root,Git(EXECUTABLE,environment=dict(os.environ)))
        stage = store.stage_plan_tree
        def interrupt_stage(operation, owner, objects):
            if point == 'first':
                stage(operation, owner, objects[:1])
                os._exit(73)
            stage(operation, owner, objects)
            if point == 'all':
                os._exit(73)
        with patch.object(sqlite,'PUBLICATION_METADATA_BYTES',LIMIT), patch.object(store,'stage_plan_tree',interrupt_stage):
            work.plan(**REQUEST)
            if point == 'published':
                os._exit(73)
        raise AssertionError('requested interruption not reached')


class PublicationBoundaryTests(unittest.TestCase):
    def test_stage_transaction_limits_and_private_claim_ownership(self):
        from colvia.codec import encode_envelope
        pairs = [encode_envelope('tree.leaf',1,{'item':n}) for n in range(65)]
        with tempfile.TemporaryDirectory() as folder, closing(sqlite.GenerationStore.create(
                Path(folder)/'state.sqlite3',project=P,instance=I,generation='one',
                active_check=lambda:None)) as store:
            with store.plan_attempt('prepared','a'*64,'b'*64,None) as owner:
                def batch_count(objects):
                    commands = []
                    store.db.set_trace_callback(commands.append)
                    try:
                        store.stage_plan_tree('prepared',owner,objects)
                    finally:
                        store.db.set_trace_callback(None)
                    return commands.count('BEGIN IMMEDIATE') - 1  # one capacity check per call
                self.assertEqual(batch_count(pairs[:64]),1)
                self.assertEqual(batch_count(pairs),2)
                with patch.object(sqlite,'BATCH_BYTES',len(pairs[0][1])):
                    self.assertEqual(batch_count(pairs[:2]),2)
                with patch.object(sqlite,'BATCH_BYTES',len(pairs[0][1])-1):
                    with self.assertRaisesRegex(RecordError,'invalid-plan-tree-batch'):
                        store.stage_plan_tree('prepared',owner,pairs[:1])
                with self.assertRaisesRegex(RecordError,'plan-request-conflict'):
                    store.commit_heads(operation='foreign',import_id='prepared',expected={},changes={},
                                       validate=lambda load:None)
                self.assertIsNone(store.operation_result('foreign'))
                self.assertTrue(store.has_active_imports())

    def test_final_head_counts_and_only_tree_metadata_can_be_staged(self):
        from colvia.codec import encode_envelope
        from colvia.plan_preparation import publication_objects
        tree = encode_envelope('tree.leaf',1,{},())
        plan = encode_envelope('work.plan',1,{},())
        head = encode_envelope('work.head',1,{},())
        inputs = [tree,plan]
        total = sum(ref.byte_length for ref, _ in [*inputs,head])
        store = Mock()
        with patch.object(sqlite,'PUBLICATION_METADATA_BYTES',total):
            self.assertEqual(publication_objects(store,'op','owner',inputs,head),inputs)
            store.stage_plan_tree.assert_not_called()
        with patch.object(sqlite,'PUBLICATION_METADATA_BYTES',total-1):
            self.assertEqual(publication_objects(store,'op','owner',inputs,head),[plan])
            store.stage_plan_tree.assert_called_once_with('op','owner',[tree])
        store.reset_mock()
        with patch.object(sqlite,'PUBLICATION_METADATA_BYTES',len(plan[1])+len(head[1])-1):
            with self.assertRaisesRegex(RecordError,'publication-metadata-limit'):
                publication_objects(store,'op','owner',inputs,head)
        store.stage_plan_tree.assert_not_called()


class LargeFirstPlanTests(GitFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.authority=Authority.create(self.home/'authority',project=P,instance=I,generation='one')
        self.store=self.authority.store()
        self.work=service(self.store,self.root,self.git)
        top=self.git.topology(self.root)
        Connections(self.store).connect(operation='connect',binding=ProjectBinding(LOCATOR,'git',top.common),
            observed=top,workspace=WorkspaceRegistration(W,top.root,top.gitdir),verify_topology=lambda:self.git.topology(self.root))
        for n in range(150):
            (self.root/f'file-{n}.txt').write_text(str(n))
        self.index=(self.root/'.git/index').read_bytes()

    def tearDown(self):
        self.store.close()
        super().tearDown()

    def stop_at(self,point):
        opts=['-O'] if sys.flags.optimize else []
        run=subprocess.run([sys.executable,'-B',*opts,__file__,'child',str(self.root),str(self.authority.root),point],
                           capture_output=True,env=self.env,timeout=45)
        self.assertEqual(run.returncode,73,run.stderr.decode())

    def resume(self,**overrides):
        with patch.object(sqlite,'PUBLICATION_METADATA_BYTES',LIMIT):
            return self.work.plan(**(REQUEST|overrides))

    def test_cli_advances_only_after_a_confirmed_abandonment(self):
        from colvia import cli
        locator=self.root/'.git/colvia/connection.json'
        locator.parent.mkdir()
        locator.write_bytes(canonical_bytes(LOCATOR.payload()))
        args=['--source-development','--project',P,'--workspace',W,'--authority',str(self.authority.root),
              '--root',str(self.root),'--git',str(EXECUTABLE),'--json','ordinary','plan','retry',
              '--title','Recover','--goal','Edit','--path','report.md','--check','Read']

        def invoke(*prefix):
            output=StringIO()
            with redirect_stdout(output):
                code=cli.main([*prefix,*args])
            return code,json.loads(output.getvalue())

        with patch.object(WorkService,'_recheck_observation',side_effect=RecordError('workspace-observation-changed')):
            code, first=invoke()
        self.assertEqual((code,first['preparation_state']),(2,'abandoned'))
        base=first['operation']
        self.assertEqual(invoke('--operation',base)[1]['error'],'plan-preparation-closed')
        # A failure before publication whose outcome is unknown holds the same slot.
        with patch.object(WorkService,'_recheck_observation',side_effect=RecordError('store-outcome-unknown')):
            code, unknown=invoke()
        self.assertEqual((code,unknown['operation']),(2,base+'-1'))
        code, busy=invoke()
        self.assertEqual((code,busy['error'],busy['operation']),(2,'plan-request-busy',base+'-1'))
        # The previous attempt is now confirmed to have stopped.
        with patch('colvia.plan_preparation.process_present',return_value=False):
            code, planned=invoke()
        self.assertEqual((code,planned['state']),(0,'planned'))
        root=self.store.root().ref
        self.assertEqual(invoke(),(0,planned))
        self.assertEqual(self.store.root().ref,root)
        self.assertIsNotNone(self.store.operation_result(base+'-1'))
        self.assertIsNone(self.store.operation_result(base+'-2'))

    def test_dead_preparations_release_only_their_future_reservations(self):
        for i in range(4):
            child=subprocess.run([sys.executable,'-B',__file__,'stop-before-stage',str(self.authority.root),str(i)],
                                 env=self.env,capture_output=True,timeout=30)
            self.assertEqual(child.returncode,73,child.stderr.decode())
        with patch('colvia.plan_preparation.process_present',side_effect=PermissionError()):
            with self.assertRaisesRegex(RecordError,'plan-staging-capacity'):
                self.resume(operation='unknown')
        self.assertEqual(self.resume()['state'],'planned')
        rows=self.store.db.execute("SELECT count(*) FROM imports WHERE state='active' AND id LIKE 'stopped-%'").fetchone()
        self.assertEqual(rows[0],4)
        self.assertEqual(self.resume()['receipt'],self.work.plan_review('edit')['receipt'])

    def test_automatic_id_keeps_conflicts_and_bounds_confirmed_abandonments(self):
        base = 'plan-' + 'c'*64
        request = 'a'*64
        for i in range(16):
            identity = base if i == 0 else f'{base}-{i}'
            self.assertEqual(self.store.automatic_plan_operation(base,request),identity)
            with self.assertRaisesRegex(RecordError,'known-refusal'):
                with self.store.plan_attempt(identity,request,'b'*64,None):
                    raise RecordError('known-refusal')
        self.assertEqual(self.store.automatic_plan_operation(base,'d'*64),base)
        with self.assertRaisesRegex(RecordError,'plan-auto-attempt-limit'):
            self.store.automatic_plan_operation(base,request)
        # An old client may have recorded an unrelated operation after the known refusal.
        self.store.commit_heads(operation=base,expected={},changes={},validate=lambda load:None)
        self.assertEqual(self.store.automatic_plan_operation(base,request),base)

    def test_changed_capacity_sample_cannot_authorize_a_write(self):
        with closing(sqlite.GenerationStore(self.store.path,project=P,instance=I,generation='one',
                                            active_check=lambda:None)) as peer:
            for i in range(4):
                peer.begin_import('stopped-'+str(i),'plan1.'+'a'*64+'.'+'b'*64+'.99999')
            committed=[]
            def concurrent_commit(pid):
                self.assertFalse(self.store.db.in_transaction)
                peer.begin_import('concurrent-'+str(len(committed)),'peer')
                committed.append(pid)
                return False
            with patch('colvia.plan_preparation.process_present',side_effect=concurrent_commit):
                with self.assertRaisesRegex(RecordError,'plan-staging-capacity'):
                    self.resume()
            self.assertEqual(len(committed),2)
            self.assertIsNone(self.store.head(work_key('edit')))

    def test_cli_recovers_generated_id_without_a_saved_terminal(self):
        locator=self.root/'.git'/'colvia'/'connection.json'
        locator.parent.mkdir()
        locator.write_bytes(canonical_bytes(LOCATOR.payload()))
        argv=[sys.executable,'-B',*(['-O'] if sys.flags.optimize else []),'-m','colvia',
              '--source-development','--project',P,'--workspace',W,'--authority',str(self.authority.root),
              '--root',str(self.root),'--git',str(EXECUTABLE),'--json','ordinary','plan','from-cli',
              '--title','First plan','--goal','Edit report','--path','report.md','--check','Read report']
        def request():
            run=subprocess.run(argv,capture_output=True,env=self.env,timeout=45)
            self.assertEqual(run.returncode,0,run.stdout.decode()+run.stderr.decode())
            return json.loads(run.stdout)
        first=request()
        root=self.store.root().ref
        self.assertEqual(request(),first)
        self.assertEqual(self.store.root().ref,root)
        self.assertEqual(first['state'],'planned')

    def test_first_plan_recheck_is_selected_once_and_never_for_replay_or_replacement(self):
        workspace = self.work.workspace
        observe = workspace.observe
        checks = []
        marker = object()

        def observe_as_test_platform(**options):
            checks.append((options.pop('remember_inventory',False),options.pop('plan_inventory',None)))
            return observe(**options)

        with (
            patch.object(self.work,'_windows_plan_inventory',return_value=True),
            patch.object(workspace,'observe',side_effect=observe_as_test_platform),
            patch('colvia.platforms.windows_plan_inventory.for_plan_recheck',return_value=marker) as hint,
            patch('colvia.platforms.windows_plan_inventory.remember') as remember,
        ):
            first = self.resume(allow_fast_plan_recheck=True)
            self.assertEqual(checks,[(True,None),(False,marker)])
            hint.assert_called_once()
            remember.assert_called_once()
            self.assertIs(hint.call_args.args[1],remember.call_args.args[3])
            checks.clear()

            self.assertEqual(self.resume(allow_fast_plan_recheck=True),first)
            with self.assertRaisesRegex(RecordError,'plan-request-conflict'):
                self.resume(goal='Different goal',allow_fast_plan_recheck=True)
            self.assertEqual(checks,[])

            changed = self.resume(operation='replacement',title='Replacement',
                                  replace_receipt=first['receipt'],allow_fast_plan_recheck=True)
            self.assertEqual(changed['title'],'Replacement')
            self.assertEqual(checks,[(True,None),(False,None)])
            hint.assert_called_once()

    def test_first_plan_rejects_hint_before_observing_or_publishing(self):
        workspace = self.work.workspace
        hint = object()
        with (
            patch.object(self.work, '_plan_observation_options', return_value={'plan_inventory': hint}),
            patch.object(workspace, 'observe', wraps=workspace.observe) as observe,
        ):
            with self.assertRaisesRegex(RecordError, 'full-observation-required'):
                self.resume(allow_fast_plan_recheck=True)
            observe.assert_not_called()
        self.assertIsNone(self.store.head(work_key('edit')))
        self.assertIsNone(self.store.operation_result('initial'))

    def test_workspace_retries_only_an_unavailable_fast_observation(self):
        from types import SimpleNamespace
        from colvia.observe import observe
        from colvia.platforms.windows_directory import DirectoryObservationUnavailable

        workspace = self.work.workspace
        reference, _, _ = workspace.verify()
        hint = SimpleNamespace(workspace=reference)
        expected = workspace.observe()

        def observe_with_unavailable_listing(*args, **options):
            if 'plan_inventory' in options:
                raise DirectoryObservationUnavailable()
            return observe(*args, **options)

        diagnostics = StringIO()
        with patch('sys.stderr', diagnostics), patch('colvia.workspace.observe', side_effect=observe_with_unavailable_listing) as observation:
            self.assertEqual(workspace.observe(plan_inventory=hint), expected)
            self.assertEqual(['plan_inventory' in call.kwargs for call in observation.call_args_list],
                             [True, False])
        self.assertEqual(diagnostics.getvalue(), 'colvia: full-observation fallback: directory-listing-unavailable\n')
        diagnostics.close()
        with patch('sys.stderr', diagnostics), patch('colvia.workspace.observe', side_effect=observe_with_unavailable_listing):
            self.assertEqual(workspace.observe(plan_inventory=hint), expected)

        with patch('sys.stderr', None), patch('sys.stdout', new_callable=StringIO) as stdout:
            with patch('colvia.workspace.observe', side_effect=observe_with_unavailable_listing):
                self.assertEqual(workspace.observe(plan_inventory=hint), expected)
            self.assertEqual(stdout.getvalue(), '')

        changed = SimpleNamespace(workspace=None)
        with patch('sys.stderr', new_callable=StringIO) as stderr:
            self.assertEqual(workspace.observe(plan_inventory=changed), expected)
            self.assertIn('workspace-reference', stderr.getvalue())

        with patch('colvia.workspace.observe', side_effect=RecordError('directory-observation-changed')) as observation:
            with self.assertRaisesRegex(RecordError, 'directory-observation-changed'):
                workspace.observe(plan_inventory=hint)
            observation.assert_called_once()

    def _start_for_submit(self):
        plan = self.resume()
        self.work.approve(operation='approve', work='edit', receipt=plan['receipt'],
                          statement='Approve this file')
        self.work.start(operation='start', work='edit')
        (self.root/'report.md').write_bytes(b'approved edit\n')

    def test_final_submit_rejects_a_misrouted_hint_without_publishing(self):
        from contextlib import contextmanager

        self._start_for_submit()
        prepare = self.work._prepare_submission
        workspace = self.work.workspace

        @contextmanager
        def prepare_with_bad_final_options(**arguments):
            with prepare(**arguments) as prepared:
                prepared['observation_options']['plan_inventory'] = object()
                yield prepared

        with (
            patch.object(self.work, '_prepare_submission', side_effect=prepare_with_bad_final_options),
            patch.object(workspace, 'observe', wraps=workspace.observe) as observe,
        ):
            with self.assertRaisesRegex(RecordError, 'full-observation-required'):
                self.work.submit(operation='submit', work='edit', summary='Approved edit',
                                 checks=[dict(name='Read report', status='passed', detail='Exact bytes')])
            observe.assert_called_once()
        _, head = self.work._head('edit')
        self.assertEqual(head.payload['phase'], 'active')
        self.assertIsNone(link(head, 'result'))
        self.assertIsNone(self.store.operation_result('submit'))

    def test_final_submit_checks_body_when_fast_listing_would_still_match(self):
        self._start_for_submit()
        peer = self.root/'file-7.txt'
        workspace = self.work.workspace
        observe = workspace.observe
        selected_phases = []
        hint = object()

        def compare_workspace(**options):
            supplied = options.pop('plan_inventory', None)
            selected_phases.append(supplied is hint)
            result = observe(**options)
            if supplied is hint:
                # Model a listing that still returns the old peer state in this phase.
                peer.write_bytes(b'8')
            return result

        with (
            patch.object(self.work, '_windows_plan_inventory', return_value=True),
            patch.object(self.work, '_inventory_options', return_value={'plan_inventory': hint}),
            patch.object(workspace, 'observe', side_effect=compare_workspace),
        ):
            with self.assertRaisesRegex(RecordError, 'workspace-observation-changed'):
                self.work.submit(operation='submit', work='edit', summary='Approved edit',
                                 checks=[dict(name='Read report', status='passed', detail='Exact bytes')])
        self.assertEqual(selected_phases, [True, False])
        self.assertEqual(peer.read_bytes(), b'8')
        _, head = self.work._head('edit')
        self.assertEqual(head.payload['phase'], 'active')
        self.assertIsNone(link(head, 'result'))
        self.assertIsNone(self.store.operation_result('submit'))

    def test_first_batch_then_resume(self):
        self.stop_at('first')
        self.assertIsNone(self.store.head(work_key('edit')))
        self.assertIsNone(self.store.operation_result('initial'))
        row=self.store.db.execute("SELECT count(*) FROM objects WHERE kind LIKE 'tree.%' AND published=0").fetchone()
        self.assertEqual(row[0],1)
        planned=self.resume()
        self.assertEqual(self.resume(),planned)
        self.assertEqual((self.root/'.git/index').read_bytes(),self.index)
        self.assertEqual((self.root/'report.md').read_bytes(),b'synthetic report\n')
        self.assertFalse(self.store.has_active_imports())

    def test_full_preparation_drift_and_foreign_request(self):
        self.stop_at('all')
        with self.assertRaisesRegex(RecordError,'plan-request-conflict'):
            self.resume(title='Different request')
        self.assertTrue(self.store.has_active_imports())
        (self.root/'file-7.txt').write_text('edited')
        with self.assertRaisesRegex(RecordError,'plan-baseline-changed'):
            self.resume()
        self.assertIsNone(self.store.head(work_key('edit')))
        self.assertFalse(self.store.has_active_imports())

    def test_committed_reply_lost_and_work_advanced(self):
        self.stop_at('published')
        planned=self.resume()
        self.assertEqual(planned['state'],'planned')
        self.work.approve(operation='approve',work='edit',receipt=planned['receipt'],statement='Proceed')
        advanced=self.resume()
        self.assertEqual(advanced['state'],'superseded')
        self.assertNotIn('receipt',advanced)
        with self.assertRaisesRegex(RecordError,'plan-request-conflict'):
            self.resume(goal='Different goal')

    def test_same_live_request_excluded_and_other_work_keeps_its_result(self):
        stage=self.store.stage_plan_tree
        def interleave(operation,owner,objects):
            stage(operation,owner,objects)
            with patch.object(self.store,'stage_plan_tree',stage):
                with self.assertRaisesRegex(RecordError,'plan-request-busy'):
                    self.resume()
                other=self.resume(operation='other',work='other')
                self.assertEqual(other['state'],'planned')
            raise RecordError('fixture-known-refusal')
        with patch.object(self.store,'stage_plan_tree',interleave):
            with self.assertRaisesRegex(RecordError,'fixture-known-refusal'):
                self.resume()
        self.assertIsNone(self.store.head(work_key('edit')))
        self.assertTrue(self.store.head(work_key('other')))
        self.assertFalse(self.store.has_active_imports())

    def test_direct_and_staged_publications_have_identical_bytes(self):
        destination = self.home/'direct.sqlite3'
        with closing(sqlite3.connect(destination)) as copy:
            self.store.db.backup(copy)
        with closing(sqlite.GenerationStore(destination, project=P, instance=I, generation='one',
                                           active_check=lambda:None)) as direct_store:
            direct = service(direct_store,self.root,self.git).plan(**REQUEST)
            staged = self.resume()
            self.assertEqual(direct,staged)
            self.assertEqual(direct_store.root().ref,self.store.root().ref)
            query = 'SELECT digest,data FROM objects WHERE published=1 ORDER BY digest'
            self.assertEqual([tuple(row) for row in direct_store.db.execute(query)],
                             [tuple(row) for row in self.store.db.execute(query)])

    def test_simultaneous_plans_for_one_work_publish_only_one(self):
        stage = self.store.stage_plan_tree
        def other_wins(operation, owner, objects):
            stage(operation,owner,objects)
            with patch.object(self.store,'stage_plan_tree',stage):
                self.assertEqual(self.resume(operation='winner')['state'],'planned')
        with patch.object(self.store,'stage_plan_tree',other_wins), self.assertRaisesRegex(RecordError,'head-conflict'):
            self.resume()
        self.assertIsNone(self.store.operation_result('initial'))
        self.assertIsNotNone(self.store.operation_result('winner'))
        self.assertFalse(self.store.has_active_imports())

    def test_missing_tree_claim_never_becomes_a_published_plan(self):
        stage = self.store.stage_plan_tree
        def lose_claim(operation, owner, objects):
            stage(operation,owner,objects)
            with self.store._transaction(write=True):
                self.store.db.execute('DELETE FROM claims WHERE import_id=? AND digest=?',
                                      (operation,objects[-1][0].sha256))
        with patch.object(self.store,'stage_plan_tree',lose_claim), self.assertRaises(RecordError):
            self.resume()
        self.assertIsNone(self.store.head(work_key('edit')))
        self.assertIsNone(self.store.operation_result('initial'))

    def test_staging_budget_fails_before_writing_tree(self):
        with patch.object(sqlite,'PLAN_TREE_OBJECTS',1), self.assertRaisesRegex(RecordError,'plan-tree-staging-limit'):
            self.resume()
        self.assertIsNone(self.store.operation_result('initial'))
        self.assertFalse(self.store.has_active_imports())

    def test_backup_before_and_after_publishing(self):
        self.stop_at('all')
        budget=AuditBudget(10000,100000,32*1024*1024)
        registry=application_registry()
        for label in ('before','after'):
            if label=='after':
                self.resume()
            path=self.home/(label+'.backup')
            result=export_backup(self.authority,destination=path,scratch=self.home,operation=label,
                                 graph_budget=budget,registry=registry)
            self.assertTrue(result['published'])
            with path.open('rb') as stream, closing(ImportedSnapshot(self.home/(label+'.sqlite'),stream,
                    budget=ExportBudget(10000,32*1024*1024),graph_budget=budget,registry=registry,
                    capabilities=self.store.reader_capabilities,writable_capabilities=self.store.writer_capabilities)) as snapshot:
                self.authority.import_candidate(label,snapshot,operation='restore-'+label,instance='restored')
            with closing(sqlite.GenerationStore(self.authority.root/'stores'/label/'state.sqlite3',project=P,
                            instance='restored',generation=label,readonly=True,active_check=lambda:None)) as restored:
                self.assertEqual(restored.root().ref,self.store.root().ref)
                self.assertFalse(restored.has_active_imports())
                self.assertEqual(restored.operation_result('initial') is not None,label=='after')
                self.assertEqual(restored.head(work_key('edit')) is not None,label=='after')


if __name__=='__main__' and sys.argv[1:2]==['stop-before-stage']:
    with closing(Authority(Path(sys.argv[2]),project=P).store()) as store:
        with store.plan_attempt('stopped-'+sys.argv[3],'a'*64,'b'*64,None):
            os._exit(73)

if __name__=='__main__' and sys.argv[1:2]==['child']:
    interrupted(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
