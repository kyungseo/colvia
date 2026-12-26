"""Installed pseudonym format check: plan, private inputs, and exact V4."""

from contextlib import closing, contextmanager
from hashlib import sha256
import unittest
from unittest.mock import patch

from colvia import pseudonym_builtin_check as builtin
from colvia.cli import parser
from colvia.codec import RecordError
from colvia.platforms.windows_pseudonym_work import open_pseudonym_work
from colvia.pseudonym_intake import commitment_for, request_copy
from colvia.pseudonym_owner_review import start_after_owner_review
from colvia.pseudonym_review_session import review_new_copy, review_existing_copy
from colvia.scoped_git import ScopedGitWork
from colvia.scoped_git_records import check_input_count, check_plan
import test_scoped_git_candidate as scoped_fixture
import test_work_start_preview as preview_fixture


PROFILE = dict(os='macos',architecture='arm64',agent='claude-code',
               profile='colvia-mac-claude-pptx',runtime_manifest_sha256='a'*64)


@contextmanager
def owner_window():
    def ask(frame):
        return {'action':'accept' if 'accept' in dict(frame['actions']) else 'next',
                'values':(),'selected':()}
    yield ask


def review_first(*args):
    # Bind the initial grant to the Korean copy even on an English host.
    with patch('colvia.ui_language.ui_language',return_value='ko'):
        return review_new_copy(*args,window=owner_window)


def review_again(driver,**kwargs):
    return review_existing_copy(driver,window=owner_window,**kwargs)


class BuiltinCheckContractTests(unittest.TestCase):
    def test_managed_parser_and_partial_input_selection(self):
        p=parser(managed=True)
        args=p.parse_args(['scoped-git','plan','rfp','--title','Synthetic RFP',
                           '--target','notes.md','--pseudonym'])
        self.assertEqual((args.input,args.arg),([],[]))
        self.assertTrue(builtin.default_requested(args.input,args.arg,pseudonym=True))
        self.assertFalse(builtin.default_requested([],[],pseudonym=False))
        self.assertFalse(builtin.default_requested(['check.cjs'],['check.cjs'],pseudonym=True))
        for inputs,argv in ((['check.cjs'],[]),([],['check.cjs'])):
            with self.assertRaisesRegex(RecordError,builtin.PARTIAL_ERROR):
                builtin.default_requested(inputs,argv,pseudonym=True)
        with self.assertRaisesRegex(RecordError,'scoped-git-input-limit'):
            check_input_count([],pseudonym=True)

    def test_exact_marker_script_and_sealed_inputs(self):
        p=dict(inputs={},argv=[builtin.CHECK_FILE],check_environment=builtin.CHECK_ENV,
               pseudonym_grant='a'*64,preimages={'notes.md':{}})
        self.assertEqual(sha256(builtin.CHECK_BYTES).hexdigest(),builtin.CHECK_SHA256)
        self.assertEqual(builtin.projected_input_names(p),[builtin.CHECK_FILE])
        expected={builtin.CHECK_FILE:builtin.CHECK_BYTES,'notes.md':b'# Result\n'}
        builtin.require_builtin_check(p,expected)
        for altered in (dict(p,argv=['check.cjs']),dict(p,inputs={'check.cjs':'a'*40}),
                        dict(p,check_environment=builtin.CHECK_ENV+'0'),dict(p,pseudonym_grant=None)):
            with self.assertRaisesRegex(RecordError,builtin.ERROR):
                builtin.require_builtin_check(altered)
        for altered in (dict(expected,**{builtin.CHECK_FILE:b'untrusted'}),
                        {**expected,'raw.txt':b'Unapproved'}, {'notes.md':b'Only document'}):
            with self.assertRaisesRegex(RecordError,builtin.ERROR):
                builtin.require_builtin_check(p,altered)
        with patch.object(builtin,'CHECK_BYTES',b'changed code'):
            with self.assertRaisesRegex(RecordError,builtin.ERROR):
                builtin.builtin_inputs(p)
        legacy=dict(p,inputs={'check.cjs':'a'*40},argv=['check.cjs'],
                    check_environment='sealed-inputs/no-network/scratch-only/v1')
        self.assertEqual(builtin.builtin_inputs(legacy),{})
        self.assertEqual(builtin.projected_input_names(legacy),['check.cjs'])
        with self.assertRaisesRegex(RecordError,builtin.ERROR):
            builtin.builtin_inputs(dict(p,check_environment=builtin.CHECK_ENV+'-unknown'))

    def test_installed_preview_defaults_only_pseudonym_with_both_omitted(self):
        f=preview_fixture.ManagedPreviewTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        selection=['--agent-kind','claude-code','--title','Synthetic RFP','--target','notes.md']
        with (f.qualified(),patch('colvia.work_start_preview.qualified_profile'),
              patch('colvia.work_start_preview.managed_plan_tools',return_value={}),
              patch('colvia.work_start_preview.managed_service') as factory):
            plan=factory.return_value.plan
            plan.return_value=dict(title='Synthetic RFP',changes={},renames={},new_directories=[],
                                   check_command=['node',builtin.CHECK_FILE],check_inputs=[])
            grant=['--pseudonym-grant','1'*64]
            proposal=f.managed('work','preview',f.work_name,*selection,*grant)
            self.assertEqual(proposal['state'],'protected-proposed')
            self.assertEqual(plan.call_args.args[4:6],([],[]))
            f.assert_no_switch(proposal)
            self.assertEqual(f.managed('work','preview',f.work_name,*selection,*grant,
                                      '--input','check.cjs')['missing'],['--arg'])
            self.assertEqual(f.managed('work','preview',f.work_name,*selection,*grant,
                                      '--arg','check.cjs')['missing'],['--input'])
            ordinary=f.managed('work','preview',f.work_name,*selection)
            self.assertEqual(ordinary['state'],'protected-inputs-required')
            self.assertEqual(ordinary['missing'],['--input','--arg'])
            self.assertEqual(plan.call_count,1)


class BuiltinCheckWorkTests(unittest.TestCase):
    def setUp(self):
        self.f=scoped_fixture.ScopedGitTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.addCleanup(self.f.tearDown)
        self.root=self.f.root
        self.source=self.f.home/'external-synthetic.txt'
        self.source.write_text('가상기관 겨울 요구사항\n연락처: owner@example.invalid\n')
        self.names={'기관 A':'가상기관 겨울'}
        self.target=self.root/'notes.md'
        self.target.write_bytes(b'# Original\n')
        self.f.command('add',self.target.name)
        self.f.command('commit','-qm','Synthetic RFP target')
        self.exe=str(self.f.git.executable)

    def service(self,store):
        svc=ScopedGitWork(store,self.f.work(store).workspace,self.f.authority,runner=self.f.runner)
        svc.admit=lambda _tools:PROFILE
        return svc

    def grant(self,svc,work,target):
        result=request_copy(svc,work,target,select=lambda *_:(str(self.source),self.names,True),review=review_first)
        self.assertEqual(result['status'],'approved')
        return commitment_for(svc,work,target)

    def plan(self,svc,work,target,grant,inputs=(),argv=(),**kwargs):
        return svc.plan('plan-'+work,work,target,'Synthetic RFP',list(inputs),list(argv),
                        mxc=self.exe,agent=self.exe,checker=self.exe,pseudonym_grant=grant,**kwargs)

    def test_unsupported_result_names_fail_before_grant_access_or_launch(self):
        with closing(self.f.authority.store()) as store:
            before=store.root().ref
            for target,code in (('보고서.md','scoped-git-unsupported-filename'),
                                ('README.MD','scoped-git-pseudonym-copy-unproven'),
                                ('docs/a.md','scoped-git-unsupported-filename')):
                for preview in (True,False):
                    with self.subTest(target=target,preview=preview), closing(
                            self.f.authority.store(readonly=preview)) as view:
                        service=self.service(view)
                        with patch.object(service,'head_query') as query:
                            with self.assertRaisesRegex(RecordError,code):
                                self.plan(service,'bad-target',target,'1'*64,preview=preview)
                            query.assert_not_called()
            self.assertEqual(store.root().ref,before)

    def test_no_user_checker_tracked_absent_and_untracked_targets(self):
        for work,target,version in (('tracked','notes.md',6),('new','new.md',9),('untracked','untracked.md',9)):
            with self.subTest(work=work),closing(self.f.authority.store()) as store:
                svc=self.service(store)
                if work=='untracked':
                    (self.root/target).write_text('# Local untracked\n')
                grant=self.grant(svc,work,target)
                with closing(self.f.authority.store(readonly=True)) as reader:
                    preview=self.plan(self.service(reader),work,target,grant,preview=True)
                    self.assertEqual(preview['check_inputs'],[])
                    self.assertEqual(preview['check_command'][-1],builtin.CHECK_FILE)
                    self.assertEqual(preview['check_environment'],builtin.CHECK_ENV)
                self.plan(svc,work,target,grant)
                plan=svc.get(work)[1]['plan']
                self.assertEqual(plan.ref.version,version)
                self.assertEqual(plan.payload['inputs'],{})
                self.assertEqual(plan.payload['argv'],[builtin.CHECK_FILE])
                self.assertEqual(plan.payload['check_environment'],builtin.CHECK_ENV)
                self.assertEqual(svc.input_bytes(plan),{builtin.CHECK_FILE:builtin.CHECK_BYTES})
                self.assertFalse((self.root/builtin.CHECK_FILE).exists())
                self.assertFalse((self.root/'check.cjs').exists())
                # A malformed marker cannot be reinterpreted as the v6/v9 check.
                for bad in (dict(plan.payload,check_environment='sealed-inputs/no-network/scratch-only/v1'),
                            dict(plan.payload,check_environment=builtin.CHECK_ENV[:-1]+'0')):
                    with self.assertRaises(RecordError):
                        check_plan(bad)

    def test_partial_and_project_same_name_refuse_without_publication(self):
        with closing(self.f.authority.store()) as store:
            svc=self.service(store)
            grant=self.grant(svc,'failed','notes.md')
            before=store.root().ref
            for inputs,argv in ((['check.cjs'],[]),([],['check.cjs'])):
                with self.assertRaisesRegex(RecordError,builtin.PARTIAL_ERROR):
                    self.plan(svc,'failed','notes.md',grant,inputs,argv)
                self.assertEqual(store.root().ref,before)
            file=self.root/builtin.CHECK_FILE
            file.write_bytes(b'// untrusted project namesake')
            with self.assertRaisesRegex(RecordError,builtin.CONFLICT_ERROR):
                self.plan(svc,'failed','notes.md',grant)
            self.assertEqual(file.read_bytes(),b'// untrusted project namesake')
            self.assertEqual(store.root().ref,before)
            with self.assertRaisesRegex(RecordError,'scoped-git-input-limit'):
                self.plan(svc,'ordinary','value.ts',None)
            self.assertEqual(store.root().ref,before)

    def test_explicit_tracked_checker_preserves_legacy_contract(self):
        checker=self.root/'check.cjs'
        checker.write_bytes(b'// Explicit synthetic check\n')
        self.f.command('add','check.cjs')
        self.f.command('commit','-qm','Explicit synthetic checker')
        with closing(self.f.authority.store()) as store:
            svc=self.service(store)
            grant=self.grant(svc,'legacy','notes.md')
            self.plan(svc,'legacy','notes.md',grant,['check.cjs'],['check.cjs'])
            plan=svc.get('legacy')[1]['plan']
            self.assertEqual(plan.ref.version,6)
            self.assertEqual(plan.payload['argv'],['check.cjs'])
            self.assertEqual(plan.payload['check_environment'],'sealed-inputs/no-network/scratch-only/v1')
            self.assertEqual(svc.input_bytes(plan),{'check.cjs':checker.read_bytes()})

    def test_prior_preview_change_stops_before_launch_and_reuse_requires_review(self):
        from colvia.pseudonym_review_session import ApprovedCopy
        from colvia.pseudonym_intake import _load_prior

        work, target = 'prior-name-preview', 'notes.md'
        old='Project manager: Alex Example Smith.\n'
        self.source.write_text(old)
        with closing(self.f.authority.store()) as store:
            svc=self.service(store)
            def choose(*_):
                return str(self.source),{},True
            # Exact copy produced before this role and punctuation were recognized.
            request_copy(svc,work,target,select=choose,
                         review=lambda *_:ApprovedCopy({},(),old,old))
            grant=commitment_for(svc,work,target)
            proposed=self.plan(svc,work,target,grant)
            svc.approve('approve-preview',work,proposed['receipt'],'Approve earlier preview')
            binding,_=svc.current_binding()
            prior=_load_prior(svc,binding,(work,target))
            before=store.root().ref
            with patch.object(svc,'start') as launch:
                with self.assertRaisesRegex(RecordError,'scoped-git-pseudonym-preview-changed'):
                    start_after_owner_review(svc,'blocked',work,current_review=review_again)
                launch.assert_not_called()
            self.assertEqual(store.root().ref,before)
            self.assertEqual(svc.view(work)['state'],'approval')
            later='review-new-masks'
            def request(review):
                return request_copy(svc,later,target,select=choose,reuse=(work,target),review=review)
            self.assertEqual(request(lambda *_:None)['status'],'closed')
            def accept(*args):
                copy=review_first(*args)
                self.assertEqual(copy.preview,'Project manager: 〔가림〕.\n')
                return copy
            self.assertEqual(request(accept)['status'],'approved')
            self.assertNotEqual(commitment_for(svc,later,target),grant)
            self.assertEqual(_load_prior(svc,binding,(work,target)),prior)
            self.assertEqual(self.source.read_text(),old)

    def test_windows_closed_copy_submission_and_reopen(self):
        checker=self.root/'check.cjs'
        checker.write_bytes(b'// Explicit synthetic check\n')
        self.f.command('add','check.cjs')
        self.f.command('commit','-qm','Synthetic explicit checker')
        for arch in ('arm64','x64'):
            for kind in ('new','untracked','tracked'):
                with self.subTest(arch=arch,kind=kind):
                    self._windows_copy(arch,kind,explicit=kind=='untracked')

    def test_no_automatic_hits_still_require_consent_for_each_revision(self):
        self._windows_copy('x64','new',explicit=False,no_hits=True)

    def _windows_copy(self,arch,kind,explicit,*,no_hits=False):
        """Substitute Windows transport, not the reservation, closure or review."""
        from contextlib import nullcontext
        from pathlib import PureWindowsPath
        from types import SimpleNamespace
        from unittest.mock import Mock
        from colvia.platforms import windows_codex_managed_start as native
        from colvia.platforms.windows_codex_owned_check import ApprovedCheck
        from colvia.platforms.windows_codex_scoped_startup import prepare_scope
        from colvia.platforms.windows_codex_versions import build
        from colvia.scoped_git import tool_identity

        work=f'copy-{arch}-{kind}'
        self.source.write_text('가상기관 겨울 요구사항\nProject manager: Alex Example Smith.\n'
                               'Contact: person@example.invalid.\n')
        if no_hits:
            self.source.write_text('가상기관 겨울 요구사항\n')
        name='notes.md' if kind=='tracked' else work+'.md'
        original=self.root/name
        if kind=='untracked':
            original.write_bytes(b'# Untracked\n')
        before=original.read_bytes() if original.exists() else None
        manifest='b'*64
        runtime=build(arch)
        entry=SimpleNamespace(home=SimpleNamespace(os_name='windows'),pointer={'manifest_sha256':manifest},lease=Mock())
        approval=dict(agent='codex',architecture=arch,os='windows',profile=native.PROFILE,runtime_manifest_sha256=manifest)
        release=dict(platform='windows',architecture=arch,profile=native.PROFILE,runtime_manifest_sha256=manifest,
                     pseudonym_documents=True,protected_code_mode=True,colvia_file_worker=True,
                     owned_scope_check=arch=='x64',tool_sha256={'checker':'c'*64})
        edit=PureWindowsPath(r'C:\Work\editing')
        engine=r'C:\Tools\bin\codex.exe'
        launch=prepare_scope(work_sha256='1'*64,architecture=arch,executable=engine,
            edit=str(edit),scratch=r'C:\Work\scratch',home=r'C:\Owner\home',
            writes=[str(edit/name)],protected=[r'C:\Original'],
            native_inventory_sha256=runtime.inventory_sha256(),host_environment={'SYSTEMROOT':r'C:\Windows'},
            verified_runtime=runtime)

        def owned(_files,actual,*_):
            return ApprovedCheck('check',actual.work_sha256,manifest,'a'*64,'b'*64,lambda:None)

        with closing(self.f.authority.store()) as store:
            svc=self.service(store)
            svc.admit=lambda _: approval
            svc.tool_inspector=lambda path,role: dict(tool_identity(self.exe,role=role),
                **({'sha256':runtime.engine_sha256,'path':engine} if role=='agent' else {}))
            grant=self.grant(svc,work,name)
            args=['check.cjs'] if explicit else []
            proposed=self.plan(svc,work,name,grant,args,args)
            svc.approve('approve-'+work,work,proposed['receipt'],'Approve exact result')
            plan=svc.get(work)[1]['plan']
            self.assertEqual(plan.ref.version,6 if kind=='tracked' else 9)
            files=svc.authority.files
            read=files.read
            reviews=[]
            def identity(path):
                self.assertEqual(PureWindowsPath(str(path)),edit/name)
                state=target.stat()
                return state.st_dev,state.st_ino
            def read_path(path,limit=16384,*,expected_identity=None):
                if PureWindowsPath(str(path))==edit/name:
                    self.assertEqual(expected_identity,identity(path))
                    path=target
                return read(path,limit)
            def send(actual,attempt,text,*,pseudonym_work,before_turn,**options):
                before_turn()
                self.assertTrue(actual.pseudonym and actual.file_worker)
                self.assertFalse(actual.expanded_file_worker)
                self.assertNotIn('expanded_preimages',options)
                self.assertNotIn('namespace_plan',options)
                prepared=pseudonym_work.prepare()
                self.assertEqual(prepared['status'],'ready')
                if no_hits:
                    self.assertFalse(pseudonym_work.driver.hits)
                self.assertEqual(prepared['markdown'],'기관 A 요구사항\n' if no_hits else '기관 A 요구사항\nProject manager: 〔가림〕.\n'
                                 'Contact: 〔가림〕.\n')
                pseudonym_work.delivered_to('thread','turn')
                if rev == 1:
                    self.assertNotIn('previous_result_sha256', prepared)
                    edited = '# 기관 A 요구사항 결과 1\n연락처: 〔가림〕\n'
                else:
                    latest = prepared['previous_result_sha256']
                    self.assertEqual(latest,prepared['before_sha256'])
                    def read_prior():
                        return pseudonym_work.read_result('thread','turn',latest,latest,1)['markdown']
                    with patch('colvia.pseudonym_intake.read_review_positions',return_value=b'changed'):
                        with self.assertRaises(RecordError):
                            read_prior()
                    with patch.object(svc,'pseudonym_owner_review',None):
                        with self.assertRaises(RecordError):
                            read_prior()
                    prior = read_prior()
                    self.assertEqual(prior,reviews[-1][1].decode())
                    edited = prior.replace(str(rev-1),str(rev))
                self.assertEqual(edited.encode(),body)
                pseudonym_work.authorize_edit('thread','turn',target)
                pseudonym_work.check_text(body.decode())
                target.write_bytes(edited.encode())
                post=sha256(target.read_bytes()).hexdigest()
                proof=pseudonym_work.finish(post)
                attempt.requested=True
                attempt.channel=SimpleNamespace(owned_closure_proven=True,work_progress=None)
                return dict(state='completed-and-closed',manifest_sha256=manifest,work_sha256=actual.work_sha256,
                    launch_sha256=actual.digest(),file_postimages={str(actual.writes[0]):post},pseudonym=proof,
                    provider_policy_status='unconfirmed',thread_sha256='5'*64,configuration_sha256='6'*64,
                    scope_sha256='7'*64,turn_sha256='8'*64)
            def start(directory,payload):
                nonlocal target
                target=directory/'editing'/name
                scope=(launch,launch.work_sha256,svc.current_binding()[0].sha256)
                with (patch.object(native,'qualified_scope',return_value=nullcontext(release)),
                      patch.object(native,'local',side_effect=lambda p:p),
                      patch.object(native,'WindowsCodexNativeStartup'),
                      patch.object(native,'_prepared_scope',return_value=nullcontext(scope)),
                      patch.object(native,'run_approved_first_work',side_effect=send),
                      patch.object(files,'identity',side_effect=identity,create=True),
                      patch.object(files,'read',side_effect=read_path),
                      patch('colvia.protected_tools.ProtectedTools') as supply,
                      patch('colvia.platforms.windows_scoped_git.ScopedRunner') as runner,
                      patch('colvia.platforms.windows_scoped_git._host_env',return_value={'SYSTEMROOT':r'C:\Windows'}),
                      patch('colvia.platforms.windows_codex_mxc_check.probe_process_container')):
                    supply.return_value.uses_installed_codex.return_value=True
                    supply.return_value.hold_verified_codex.return_value=nullcontext((runtime,(1234,'a'*64)))
                    runner.return_value._pin.return_value=nullcontext()
                    result=native.start_reserved_codex(entry,svc,directory,payload,payload['tools'],release,
                        home=r'C:\Owner\home',host_environment={},observe=lambda:None,
                        pseudonym_provider=lambda:None,owned_check_factory=owned if arch=='x64' else None)
                self.assertTrue(result['protected'],result)
                self.assertEqual(result['sealed_input_sha256'],native.sealed_input_digest(expected))
                return result
            def check(sealed,scratch,payload,inputs):
                self.assertEqual(inputs,expected)
                self.assertEqual({k:(sealed/k).read_bytes() for k in inputs},expected)
                return dict(exit=0,stdout='ok\n',stderr='',closure_verified=True)
            target=None
            with (patch.object(self.f.runner,'start',side_effect=start),
                  patch.object(self.f.runner,'check',side_effect=check) as checks):
                for rev in range(1,4 if kind=='new' else 2):
                    body=f'# 기관 A 요구사항 결과 {rev}\n연락처: 〔가림〕\n'.encode()
                    expected={**svc.input_bytes(plan),name:body}
                    if rev>1:
                        svc.revise(f'revise-{work}-{rev}',work,reviews[-1][0]['revise_receipt'],'Refine the result')
                        def additional_mask(driver, **options):
                            pos=driver.document.source.index('요구사항')
                            spans=((pos,pos+4),)
                            return spans,driver.preview(spans),options['previous']
                        def legacy_window(driver, **options):
                            return (),driver.preview(())
                        with self.assertRaisesRegex(RecordError,'previous-review-unsafe'):
                            start_after_owner_review(svc,'masked',work,current_review=additional_mask)
                        with self.assertRaises(RecordError):
                            start_after_owner_review(svc,'legacy',work,current_review=legacy_window)
                        self.assertEqual(svc.view(work)['state'],'revision')
                    def show_review(driver, **options):
                        revision, digest, content = options['previous']
                        self.assertEqual((revision,digest,content),(rev-1,reviews[-1][0]['submission'],
                                         sha256(reviews[-1][1]).hexdigest()))
                        @contextmanager
                        def window():
                            def accept(frame):
                                self.assertIn(digest[:12],frame['below'])
                                return {'action':'accept','values':(),'selected':()}
                            yield accept
                        return review_existing_copy(driver,window=window,**options)
                    started=start_after_owner_review(svc,f'start-{work}-{rev}',work,current_review=show_review)
                    self.assertIsNone(svc.pseudonym_owner_review)
                    self.assertEqual(started['state'],'session')
                    result=svc.submit(f'submit-{work}-{rev}',work)
                    self.assertEqual(result['submission_version'],4)
                    self.assertEqual(result['revision'],rev)
                    self.assertEqual(result['reviewed'],{name:body.decode()})
                    self.assertEqual(checks.call_count,rev)
                    reviews.append((result,body))
        with closing(self.f.authority.store()) as reopened:
            fresh=self.service(reopened)
            for rev,(review,body) in enumerate(reviews,1):
                submission=review['submission']
                self.assertEqual(fresh.view(work,rev)['submission'],submission)
                content=fresh.view_content(work,name,revision=rev,submission=submission)
                self.assertEqual(content['after']['text'],body.decode())
                with self.assertRaisesRegex(RecordError,'accepted-result-changed'):
                    fresh.view_content(work,name,revision=rev,submission='f'*64)
        self.assertEqual(original.read_bytes() if original.exists() else None,before)
        self.assertFalse((self.root/builtin.CHECK_FILE).exists())


    def test_private_materialization_and_mutations_before_and_after_delivery(self):
        work='closed-builtin'
        expected='# 기관 A 결과\n연락처: 〔가림〕\n'.encode()
        with closing(self.f.authority.store()) as store:
            svc=self.service(store)
            grant=self.grant(svc,work,'notes.md')
            proposed=self.plan(svc,work,'notes.md',grant)
            svc.approve('approve',work,proposed['receipt'],'Approve exact result')
            starts=[]
            checks=[]
            def start(directory,payload):
                self.assertEqual((directory/'editing'/builtin.CHECK_FILE).read_bytes(),builtin.CHECK_BYTES)
                self.assertFalse((self.root/builtin.CHECK_FILE).exists())
                _,chain=svc.get(work)
                target=directory/'editing'/'notes.md'
                def unapproved(*_a,**_kw):
                    self.fail('Unapproved provider')
                with open_pseudonym_work(svc,chain['plan'],lambda:None,target.read_bytes,unapproved) as work_driver:
                    thread,turn='synthetic-session','synthetic-turn'
                    ready=work_driver.prepare()
                    self.assertEqual(ready['status'],'ready')
                    with self.assertRaises(RecordError):
                        work_driver.authorize_edit(thread,turn,target)
                    work_driver.delivered_to(thread,turn)
                    work_driver.authorize_edit(thread,turn,target)
                    work_driver.check_text(expected.decode())
                    # Stand-in for the observed native file editor. The
                    # product's private delivery/finish checks remain active.
                    target.write_bytes(expected)
                    proof=work_driver.finish(sha256(expected).hexdigest())
                starts.append(directory)
                return dict(closed=True,protected=True,child='closed',profile=PROFILE['profile'],
                            probe_sha256='b'*64,pseudonym=proof)
            def check(sealed,scratch,payload,inputs):
                builtin.require_builtin_check(payload,inputs)
                self.assertEqual((sealed/builtin.CHECK_FILE).read_bytes(),builtin.CHECK_BYTES)
                self.assertEqual(inputs['notes.md'],expected)
                checks.append(sealed)
                return dict(exit=0,stdout='colvia-pseudonym-format-v1-ok\n',stderr='',closure_verified=True)
            with (patch.object(self.f.runner,'start',side_effect=start),
                  patch.object(self.f.runner,'check',side_effect=check)):
                with patch.object(builtin,'CHECK_BYTES',b'changed before delivery'):
                    with self.assertRaises(RecordError):
                        start_after_owner_review(svc,'blocked',work,current_review=review_again)
                self.assertEqual(starts,[])
                self.assertEqual(svc.view(work)['state'],'approval')
                self.assertEqual(start_after_owner_review(svc,'start',work,current_review=review_again)['state'],'session')
                script=starts[0]/'editing'/builtin.CHECK_FILE
                with patch.object(builtin,'CHECK_BYTES',b'changed after delivery'):
                    with self.assertRaises(RecordError):
                        svc.submit('bad-installed',work)
                self.assertEqual(checks,[])
                script.write_bytes(b'changed after delivery')
                with self.assertRaisesRegex(RecordError,'scoped-git-check-input-changed'):
                    svc.submit('bad-seal',work)
                self.assertEqual(checks,[])
                self.assertEqual(svc.view(work)['state'],'session')
                script.write_bytes(builtin.CHECK_BYTES)
                result=svc.submit('good-seal',work)
                self.assertEqual(result['submission_version'],4)
                self.assertEqual(result['reviewed'],{'notes.md':expected.decode()})
                self.assertEqual(svc.view(work,1)['submission'],result['submission'])
                self.assertEqual(len(checks),1)
                self.assertFalse((self.root/builtin.CHECK_FILE).exists())
                self.assertEqual(self.target.read_bytes(),b'# Original\n')


class WindowsBuiltinCheckGateTests(unittest.TestCase):
    def test_native_seal_rejects_substituted_checker_before_qualification(self):
        from pathlib import PureWindowsPath
        from unittest.mock import Mock
        from colvia.platforms.windows_codex_sealed_check import check_codex

        plan=dict(inputs={},argv=[builtin.CHECK_FILE],check_environment=builtin.CHECK_ENV,
                  pseudonym_grant='a'*64,preimages={'notes.md':{}},
                  admission=dict(PROFILE,os='windows',agent='codex',profile='colvia-scoped-windows'),
                  tools={})
        sealed=PureWindowsPath(r'C:\Work\sealed')
        scratch=PureWindowsPath(r'C:\Work\scratch')
        qualify=Mock(side_effect=RecordError('fixture-qualify'))
        valid={builtin.CHECK_FILE:builtin.CHECK_BYTES,'notes.md':b'Approved result'}
        with self.assertRaisesRegex(RecordError,builtin.ERROR):
            check_codex(object(),sealed,scratch,dict(plan,check_environment=builtin.CHECK_ENV+'0'),
                        valid,qualify=qualify)
        qualify.assert_not_called()
        for bad in ({**valid,builtin.CHECK_FILE:b'Tampered script'},
                    {'notes.md':b'Approved result'},dict(valid,**{'foreign.md':b'Other'})):
            with self.assertRaisesRegex(RecordError,builtin.ERROR):
                check_codex(object(),sealed,scratch,plan,bad,qualify=qualify)
            qualify.assert_not_called()
        with self.assertRaisesRegex(RecordError,'fixture-qualify'):
            check_codex(object(),sealed,scratch,plan,valid,qualify=qualify)
        qualify.assert_called_once()

    def test_start_refuses_replaced_private_checker_before_copy_and_turn(self):
        from contextlib import nullcontext
        from pathlib import PureWindowsPath
        from types import SimpleNamespace
        from unittest.mock import Mock
        from colvia.platforms import windows_codex_managed_start as native
        from colvia.platforms.windows_codex_scoped_startup import prepare_scope
        from colvia.platforms.windows_codex_versions import build

        for arch in ('arm64','x64'):
            with self.subTest(arch=arch):
                runtime=build(arch)
                manifest='b'*64
                tools={'agent':{'path':r'C:\Tools\bin\codex.exe','sha256':runtime.engine_sha256},
                       'checker':{'sha256':'c'*64},'mxc':{'path':r'C:\Tools\wxc-exec.exe'}}
                body=dict(work='fixture',title='Format approved result',tools=tools,preimages={'notes.md':{}},
                          inputs={},argv=[builtin.CHECK_FILE],check_environment=builtin.CHECK_ENV,
                          pseudonym_grant='a'*64)
                plan=SimpleNamespace(ref=SimpleNamespace(version=6,sha256='e'*64),payload=body)
                head=SimpleNamespace(ref=SimpleNamespace(sha256='f'*64))
                approval=SimpleNamespace(ref=SimpleNamespace(sha256='1'*64))
                directory=PureWindowsPath(r'C:\Work')
                reg=SimpleNamespace(sha256='d'*64)
                files=Mock()
                files.identity.return_value=('synthetic',)
                service=SimpleNamespace(get=lambda _:(head,{'plan':plan,'approval':approval}),store=object(),
                    edit_root=lambda _:directory,current_binding=lambda:(reg,None),
                    authority=SimpleNamespace(files=files))
                entry=SimpleNamespace(home=SimpleNamespace(os_name='windows'),pointer={'manifest_sha256':manifest},lease=Mock())
                release={'platform':'windows','architecture':arch,'profile':native.PROFILE,
                         'runtime_manifest_sha256':manifest,'pseudonym_documents':True,
                         'protected_code_mode':True,'colvia_file_worker':True,'owned_scope_check':arch=='x64'}
                launch=prepare_scope(work_sha256='a'*64,architecture=arch,executable=tools['agent']['path'],
                    edit=str(directory/'editing'),scratch=str(directory/'scratch'),home=r'C:\Owner\home',
                    writes=[str(directory/'editing'/'notes.md')],protected=[r'C:\Original'],
                    native_inventory_sha256=runtime.inventory_sha256(),host_environment={'SYSTEMROOT':r'C:\Windows'},
                    verified_runtime=runtime)
                from colvia.platforms.windows_codex_owned_check import ApprovedCheck
                owned=lambda _files,actual,*_:ApprovedCheck('check',actual.work_sha256,manifest,'a'*64,'b'*64,lambda:None)
                for raw,opens in ((b'Replaced private script',False),(builtin.CHECK_BYTES,True)):
                    with self.subTest(valid=opens):
                        files.read.return_value=raw
                        with (patch.object(native,'qualified_scope',return_value=nullcontext(release)),
                              patch.object(native,'guard'),patch.object(native,'WindowsCodexNativeStartup'),
                              patch.object(native,'_approved_reservation',return_value=(head,plan,approval)),
                              patch.object(native,'_prepared_scope',return_value=nullcontext((launch,launch.work_sha256,reg.sha256))),
                              patch.object(native,'run_approved_first_work') as turn,
                              patch('colvia.platforms.windows_pseudonym_work.open_pseudonym_work',
                                    side_effect=RecordError('fixture-copy-boundary')) as copy,
                              patch('colvia.protected_tools.ProtectedTools') as supply,
                              patch('colvia.platforms.windows_scoped_git.ScopedRunner') as runner,
                              patch('colvia.platforms.windows_scoped_git._host_env',return_value={'SYSTEMROOT':r'C:\Windows'}),
                              patch('colvia.platforms.windows_codex_mxc_check.probe_process_container')):
                            supply.return_value.uses_installed_codex.return_value=True
                            supply.return_value.hold_verified_codex.return_value=nullcontext((runtime,(1234,'a'*64)))
                            runner.return_value._pin.return_value=nullcontext()
                            result=native.start_reserved_codex(entry,service,directory,body,tools,release,
                                home=r'C:\Owner\home',host_environment={},observe=lambda:None,
                                pseudonym_provider=lambda:None,owned_check_factory=owned if arch=='x64' else None)
                        self.assertEqual(result['child'],'not-launched')
                        self.assertFalse(result['protected'])
                        self.assertEqual(copy.called,opens,result)
                        turn.assert_not_called()
                        files.read.assert_called_with(directory/'editing'/builtin.CHECK_FILE,len(builtin.CHECK_BYTES))
