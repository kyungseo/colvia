"""Opt-in managed Work. Reviewed content and application share the project store."""
import io
import sys
import uuid
from pathlib import Path

from .bodies import body_bytes, ingest_body
from .codec import RecordError, canonical_bytes, require
from .platforms.owned_install_files import checked_directory, directory_pin
from .connection import PROJECT_KEY, workspace_key
from .effects import PENDING, guard
from .managed_inputs import eligible_workspace, git_context, metadata, read_input, digest
from .managed_records import ENROLLMENT, NOTICE, PREFIX, filename
from .maps import read_map
from .platforms.effects_port import effects
from .records import encode_observation, head_summary, link, record, text
from .storage.sqlite import _token
from .work import WorkService

LIMIT=4*1024*1024


class ManagedWork:
    def __init__(self,store,workspace,authority):
        self.store=store
        self.ws=workspace
        self.authority=authority
        self.work=WorkService(store,workspace)

    def obj(self,ref,loader=None):
        return self.work._object(ref,loader)

    def receipt(self,action,work,ref):
        return self.work._receipt('managed-'+action,work,ref)

    def notice(self):
        project=self.store.head(PROJECT_KEY)
        return dict(message=NOTICE,enabled=self.store.head(ENROLLMENT) is not None,
                    receipt=self.receipt('enable',self.ws.workspace,project))

    def enable(self,operation,receipt,statement):
        text(statement)
        require(receipt==self.notice()['receipt'],'managed-notice-receipt-changed')
        old=self.store.head(ENROLLMENT)
        if old:
            return self.notice()
        project=self.store.head(PROJECT_KEY)
        eligible_workspace(self.ws)
        # Enrollment binds the workspace, not the bytes of future inputs.
        # Each target and dependency is selected and verified at planning time.
        registration,observed=self.ws.observe(plan_budget=True,independent_scope=frozenset())
        require(observed.topology.kind=='git','managed-primary-git-required')
        self.store.begin_import(operation,'managed-enable')
        baseline,objects=encode_observation(observed,registration,self.store,operation)
        pair=record('managed.enrollment',dict(workspace=self.ws.workspace,notice=1,statement=statement),
                    {'baseline':('integrity',baseline),'registration':('decision',registration)})
        def validate(view):
            guard(view)
            require(view.head(PROJECT_KEY)==project and view.head(workspace_key(self.ws.workspace))==registration,
                    'managed-project-changed')
            eligible_workspace(self.ws)
        self.store.commit_heads(operation=operation,expected={ENROLLMENT:None},changes={ENROLLMENT:pair[0]},
                                objects=[*objects,pair],import_id=operation,validate=validate)
        return self.notice()

    def enrollment(self,view):
        ref=view.head(ENROLLMENT)
        require(ref is not None,'managed-enable-required')
        obj=self.obj(ref)
        require(obj.payload['workspace']==self.ws.workspace and link(obj,'registration')==view.head(workspace_key(self.ws.workspace)),
                'managed-original-workspace-required')
        return ref

    def chain(self,work):
        _token(work)
        ref=self.store.head(PREFIX+work)
        require(ref is not None,'managed-work-not-found')
        chain={}
        if ref.kind == 'managed.permission-kept':
            kept = self.obj(ref)
            chain['permission-kept'] = kept
            ref = link(kept,'previous')
        for kind,edge in (('restored','restoring'),('restoring','reservation'),('acceptance','reservation'),('reservation','submission'),('submission','active'),('active','plan'),('plan',None)):
            if ref.kind=='managed.'+kind:
                obj=self.obj(ref)
                chain[kind]=obj
                if edge:
                    ref=link(obj,edge)
        require('plan' in chain and chain['plan'].payload['work']==work and
                link(chain['plan'],'enrollment')==self.enrollment(self.store),'managed-work-binding')
        return chain

    def publish(self,operation,work,previous,pair,*,objects=(),extra=None,barrier=None,validate=None,imported=False):
        key=PREFIX+work
        changes={key:pair[0]}
        if extra:
            changes.update(extra)
        def check(view):
            guard(view,expected_effect=barrier)
            self.enrollment(view)
            self.work.registry.inspect(pair[0],view(pair[0]),required=True)
            if validate:
                validate(view)
        self.store.commit_heads(operation=operation,expected={key:previous,PENDING:barrier},changes=changes,
                                objects=[*objects,pair],import_id=operation if imported else None,validate=check)

    def port(self):
        if sys.platform == 'win32':
            from .platforms.windows_managed import ManagedWindowsEffects
            return ManagedWindowsEffects(self.ws.root,self.authority.root)
        return effects(self.ws.root,self.authority.root)

    def context(self,port,target,dependency,*,prior=None):
        from .git_registration import captured_git
        policy=git_context(self.ws,target,dependency,prior=prior)
        tool = captured_git(self.ws.git) if prior is None else prior.get('git_tool')
        dep,dep_bytes=read_input(port,dependency)
        item,raw=read_input(port,target,retained_original=sys.platform != 'win32')
        context = dict(policy=policy,root=port.root_identity,dependency=dep,target=item)
        if tool and 'git_origin' in tool:
            context['git_tool'] = tool
        return context,raw,dep_bytes

    def plan(self,operation,work,target,dependency,title,check):
        _token(work)
        filename(target)
        filename(dependency)
        text(title)
        text(check)
        require(target.casefold()!=dependency.casefold(),'managed-overlapping-inputs')
        enrollment=self.enrollment(self.store)
        port=self.port()
        context,raw,dep_bytes=self.context(port,target,dependency)
        self.store.begin_import(operation,'managed-plan')
        before=ingest_body(io.BytesIO(raw),self.store,operation)
        dep=ingest_body(io.BytesIO(dep_bytes),self.store,operation)
        pair=record('managed.plan',dict(work=work,target=target,dependency=dependency,title=title,check=check,context=context),
                    {'enrollment':('decision',enrollment),'before':('integrity',before[0]),'input':('integrity',dep[0])})
        def validate(view):
            require(self.context(port,target,dependency)[0]==context,'managed-input-changed')
        self.publish(operation,work,None,pair,objects=[before,dep],validate=validate,imported=True)
        return self.view(work)

    def folder(self,active):
        return self.ws.root.parent/('.colvia-'+active.payload['folder'])

    def approve(self,operation,work,receipt,statement):
        chain=self.chain(work)
        plan=chain['plan']
        text(statement)
        require(len(chain)==1 and receipt==self.receipt('approve',work,plan.ref),'managed-plan-receipt-changed')
        p=plan.payload
        context,raw,_=self.context(self.port(),p['target'],p['dependency'],prior=p['context'])
        require(context==p['context'],'managed-input-changed')
        name='edit-'+uuid.uuid4().hex
        directory=self.ws.root.parent/('.colvia-'+name)
        files=self.authority.files
        files.create_directory(directory)
        live=list(files.directory_identity(directory))
        identity=directory_pin(files, directory, live, 'managed-edit-folder-changed')
        files.create(directory/p['target'],raw)
        pair=record('managed.active',dict(folder=name,identity=identity,statement=statement),{'plan':('decision',plan.ref)})
        def validate(view):
            require(list(files.directory_identity(directory))==live and files.read(directory/p['target'],LIMIT)==raw,
                    'managed-edit-folder-changed')
            require(self.context(self.port(),p['target'],p['dependency'],prior=p['context'])[0]==context,'managed-input-changed')
        self.publish(operation,work,plan.ref,pair,validate=validate)
        return self.view(work)

    def edited(self,plan,active):
        directory=self.folder(active)
        files=self.authority.files
        live=checked_directory(files, directory, active.payload['identity'], 'managed-edit-folder-changed')
        def verify():
            require(list(files.directory_identity(directory))==live and
                    [item.name for item in directory.iterdir()]==[plan.payload['target']],'managed-edit-folder-changed')
        verify()
        raw=files.read(directory/plan.payload['target'],LIMIT)
        verify()
        return raw

    def submit(self,operation,work,reported):
        text(reported)
        chain=self.chain(work)
        require(set(chain)=={'plan','active'},'managed-active-required')
        plan,active=chain['plan'],chain['active']
        raw=self.edited(plan,active)
        require(digest(raw)!=plan.payload['context']['target']['entry']['sha256'],'managed-no-change')
        self.store.begin_import(operation,'managed-submit')
        body=ingest_body(io.BytesIO(raw),self.store,operation)
        pair=record('managed.submission',dict(reported_check=reported),
                    {'active':('decision',active.ref),'body':('integrity',body[0])})
        def validate(view):
            require(self.edited(plan,active)==raw,'managed-edit-changed')
            p=plan.payload
            require(self.context(self.port(),p['target'],p['dependency'],prior=p['context'])[0]==p['context'],'managed-input-changed')
        self.publish(operation,work,active.ref,pair,objects=[body],validate=validate,imported=True)
        return self.view(work)

    def view(self,work):
        chain=self.chain(work)
        plan=chain['plan']
        state=next(iter(chain))
        p=plan.payload
        shown=dict(kind='managed-work',work=work,state=state,title=p['title'],target=p['target'],
                   dependency=p['dependency'],check=p['check'])
        if state=='plan':
            shown['receipt']=self.receipt('approve',work,plan.ref)
        if state=='active':
            shown['edit_folder']=str(self.folder(chain['active']))
        if 'submission' in chain:
            submission=chain['submission']
            raw=b''.join(body_bytes(link(submission,'body'),self.store.load))
            shown.update(submission=submission.ref.sha256,sha256=digest(raw),size=len(raw),
                         reported_check=submission.payload['reported_check'],
                         receipt=self.receipt('accept',work,submission.ref))
            try:
                shown['content']=raw.decode('utf-8')
            except UnicodeDecodeError:
                shown['content']=None
        if state in ('reservation', 'restoring'):
            shown['reserved_statement'] = chain['reservation'].payload['statement']
            shown['next_action'] = 'resume-restore' if state == 'restoring' else 'retry-apply-or-restore'
        if state == 'permission-kept':
            shown.update(settlement=chain[state].ref.sha256, next_action='new-plan-and-review')
        if state == 'restored':
            shown['next_action'] = 'new-plan-and-review'
        if 'acceptance' in chain:
            shown['decision']=chain['acceptance'].ref.sha256
        return shown

    def permission_choice(self, operation, work, choice=None, receipt=None):
        require(sys.platform == 'win32','managed-windows-required')
        port = self.port()
        with port.exclusion():
            chain = self.chain(work)
            if 'permission-kept' in chain:
                done = chain['permission-kept']
                require(choice is None or (choice == 'keep' and done.payload['choice'] == receipt),
                        'managed-stale-permission-choice')
                return self.view(work)
            require(next(iter(chain)) in ('reservation','restoring'),'managed-permission-choice-unavailable')
            res = chain['reservation']
            pending = chain.get('restoring',res)
            require(self.store.head(PENDING) == pending.ref,'managed-reservation-changed')
            manifest = self.obj(link(res,'manifest')).payload
            expected = chain['plan'].payload['context']['target']['metadata']
            def snapshot():
                seen = port.permission_snapshot(manifest,res.payload['recovery'],expected,'restoring' in chain)
                return dict(binding=self.receipt('permission',work,pending.ref),
                            submission=chain['submission'].ref.sha256, **seen)
            try:
                seen = snapshot()
            except (RecordError, OSError):
                if choice is None:
                    raise
                raise RecordError('managed-stale-permission-choice') from None
            tokens = {name:digest(canonical_bytes(dict(choice=name,snapshot=seen))) for name in ('keep','restore')}
            if choice is None:
                return dict(kind='managed-permission-choice',work=work,snapshot=seen,receipts=tokens)
            require(choice in tokens and tokens[choice] == receipt,'managed-stale-permission-choice')
            require(choice == 'keep','managed-permission-restore-unsupported')
            pair = record('managed.permission-kept',dict(choice=receipt,snapshot=seen),
                          {'previous':('decision',pending.ref)},version=2 if 'restoring' in chain else 1)
            def validate(view):
                require(snapshot() == seen,'managed-stale-permission-choice')
            self.publish(operation,work,pending.ref,pair,barrier=pending.ref,extra={PENDING:None},validate=validate)
            return self.view(work)

    def competitors(self,view):
        from .group_guard import guard_workspaces
        guard_workspaces(view,{self.ws.workspace})
        for key,ref in read_map(view.root().heads,view).items():
            if key.startswith('work:'):
                head,*_=head_summary(ref,view)
                require(head.payload['workspace']!=self.ws.workspace or head.payload['phase'] not in
                        ('approved','active','review','paused'),'worker-destination-has-active-work')

    def restore(self, operation, work, receipt, statement):
        return self.apply(operation, work, receipt, statement, restore=True)

    def apply(self,operation,work,receipt,statement,*,restore=False):
        text(statement)
        def selected():
            chain=self.chain(work)
            require('submission' in chain,'managed-submission-required')
            require(receipt==self.receipt('accept',work,chain['submission'].ref),'managed-review-receipt-changed')
            if 'reservation' in chain:
                require(chain['reservation'].payload['statement']==statement,'managed-acceptance-changed')
            return chain
        chain=selected()
        if restore:
            require('reservation' in chain and 'acceptance' not in chain, 'managed-pending-restore-required')
        if 'acceptance' in chain or 'restored' in chain or 'permission-kept' in chain:
            return self.view(work)
        port=self.port()
        with port.exclusion():
            chain=selected()
            if 'acceptance' in chain or 'restored' in chain or 'permission-kept' in chain:
                return self.view(work)
            plan=chain['plan'].payload
            target=plan['target']
            dep=plan['dependency']
            ctx=plan['context']
            submission=chain['submission']
            body=link(submission,'body')
            descriptor=self.obj(body).payload
            pre=ctx['target']['entry']
            post=dict(pre,sha256=descriptor['sha256'],size=descriptor['size'])
            def dependencies():
                require(port.root_identity==ctx['root'] and git_context(self.ws,target,dep,prior=ctx)==ctx['policy']
                        and read_input(port,dep)[0]==ctx['dependency'],'managed-input-changed')

            if 'reservation' not in chain:
                guard(self.store)
                dependencies()
                require(read_input(port,target,retained_original=sys.platform != 'win32')[0]==ctx['target'],'managed-target-changed')
                application='managed-'+uuid.uuid4().hex
                manifest=port.prepare(application,[dict(path=target,pre=pre,post=post)],lambda _:body_bytes(body,self.store.load))
                stage=self.authority.root/'effects'/application
                require(manifest['items'][0]['pre_native']==ctx['target']['native'],'managed-target-changed')
                extra_record = {}
                if sys.platform == 'win32':
                    before = link(chain['plan'],'before')
                    extra_record['recovery'] = port.recovery_inputs(manifest,body_bytes(before,self.store.load),
                                                                    ctx['target']['metadata'])
                else:
                    require(metadata(stage/manifest['items'][0]['post_name'],port)==ctx['target']['metadata'],
                            'managed-target-metadata-changed')
                manifest_pair=record('worker.manifest',manifest,{})
                reservation=record('managed.reservation',dict(statement=statement,**extra_record),
                                   {'submission':('decision',submission.ref),'manifest':('integrity',manifest_pair[0])},
                                   version=2 if extra_record else 1)
                def initial(view):
                    self.competitors(view)
                    dependencies()
                    require(read_input(port,target,retained_original=sys.platform != 'win32')[0]==ctx['target'] and
                            (port.classify(manifest,extra_record['recovery'],ctx['target']['metadata'])=='original'
                             if extra_record else port.state(manifest,0)=='pre'),'managed-target-changed')
                self.publish(operation+'-reserve',work,submission.ref,reservation,extra={PENDING:reservation[0]},
                             objects=[manifest_pair],validate=initial)
                chain=selected()
            res=chain['reservation']
            manifest=dict(self.obj(link(res,'manifest')).payload)
            manifest.pop('links')
            item=manifest['items'][0]
            require(len(manifest['items'])==1 and item['path']==target and item['pre']==pre and
                    item['pre_native']==ctx['target']['native'] and item['post']==post,'managed-manifest-mismatch')
            if 'recovery' in res.payload:
                return self.apply_windows(operation,work,chain,port,manifest,dependencies,restore)
            stage=self.authority.root/'effects'/manifest['application']
            def file_state(expected_pending, *, forward=False):
                require(self.store.head(PENDING)==expected_pending,'managed-reservation-changed')
                observed=port.inspect_state(manifest,0)
                state=observed['state']
                require(not observed['retained_original_modified'],'managed-retained-original-changed')
                original=self.ws.root/target if state=='pre' else stage/item['evacuated_name']
                candidate=self.ws.root/target if state=='post' else stage/item['post_name']
                require(metadata(original,port,retained_original=forward)==ctx['target']['metadata'] and
                        metadata(candidate,port)==ctx['target']['metadata'],'managed-target-metadata-changed')
                return state
            def check_state():
                dependencies()
                return file_state(res.ref,forward=True)

            reason = 'requested-from-original' if restore else None
            if 'restoring' not in chain and reason is None:
                try:
                    check_state()
                    port.apply_one(manifest,0,before_effect=check_state)
                    port.sync(manifest,0)
                    decision=record('managed.acceptance',{}, {'reservation':('decision',res.ref)})
                    def final(view):
                        self.competitors(view)
                        require(check_state()=='post','managed-post-required')
                    self.publish(operation+'-complete',work,res.ref,decision,barrier=res.ref,
                                 extra={PENDING:None},validate=final)
                    return self.view(work)
                except RecordError as error:
                    if error.code not in ('managed-input-changed', 'managed-policy-unsupported',
                            'managed-tracked-regular-required', 'worker-destination-has-active-work',
                            'group-workspace-in-use'):
                        raise
                    reason = error.code

            # Publish the direction before the first reverse rename. A retry
            # cannot accidentally finish the forward application if inputs revert.
            if 'restoring' not in chain:
                restoring = record('managed.restoring', {'reason':reason},
                                   {'reservation':('decision',res.ref)})
                self.publish(operation+'-restore-intent',work,res.ref,restoring,barrier=res.ref,
                             extra={PENDING:restoring[0]},validate=lambda view:file_state(res.ref))
                chain = selected()
            intent = chain['restoring']
            restore_state = lambda: file_state(intent.ref)
            restore_state()
            # Restoring this one replacement uses the same verified no-replace
            # native moves. Swap the stage roles, preserving the actual original
            # inode/file ID, its metadata, and the displaced reviewed postimage.
            inverse_item = dict(item, pre=item['post'], post=item['pre'],
                                pre_native=item['post_native'], post_native=item['pre_native'],
                                post_name=item['evacuated_name'], evacuated_name=item['post_name'])
            inverse = dict(manifest, items=[inverse_item])
            port.apply_one(inverse,0,before_effect=restore_state)
            port.sync(inverse,0)
            restored = record('managed.restored',{}, {'restoring':('decision',intent.ref)})
            def verify_restoration(view):
                require(restore_state()=='pre','managed-original-restore-unconfirmed')
            self.publish(operation+'-restored',work,intent.ref,restored,barrier=intent.ref,
                         extra={PENDING:None},validate=verify_restoration)
        return self.view(work)


    def apply_windows(self, operation, work, chain, port, manifest, dependencies, restore):
        res = chain['reservation']
        recovery = res.payload['recovery']
        item = manifest['items'][0]
        expected = chain['plan'].payload['context']['target']['metadata']
        def state():
            return port.classify(manifest, recovery, expected)
        def missing():
            result = self.view(work)
            result.update(next_action='choose-whether-to-restore',
                          question='원래 파일이 없습니다. 보존한 원본을 같은 경로에 복원할까요?')
            return result
        restoring = chain.get('restoring')
        pending = restoring.ref if restoring else res.ref
        require(self.store.head(PENDING) == pending, 'managed-reservation-changed')
        current = state()
        if current in ('published-permission-pending', 'restored-permission-pending'):
            original = current == 'restored-permission-pending'
            require(not original or restoring is not None, 'managed-reservation-changed')
            port.resume_permissions(manifest, recovery, expected, original)
            current = state()
        require(current != 'foreign', 'managed-target-changed')
        if current == 'missing':
            require(port.recoverable_gap(manifest, recovery, bool(restoring)), 'managed-external-deletion-preserved')
            if not restore:
                return missing()
        reason = 'requested-from-original' if restore else None
        drift = ('managed-input-changed','managed-policy-unsupported','managed-tracked-regular-required',
                 'worker-destination-has-active-work','group-workspace-in-use')
        if not restoring and not reason:
            try:
                dependencies()
                if current == 'original':
                    port.verify_copy(manifest,recovery,True)
                    port.verify_copy(manifest,recovery,False)
                    with port.destination(item['path'],{}) as target:
                        port.remove_exact(target,item['pre'],item['pre_native'],expected,
                                          lambda: port.mark_removal(manifest, reverse=False))
                        port.install_private(manifest,recovery,expected,False)
                with port.pin_final(manifest,recovery,expected,restoring=False):
                    def final(view):
                        self.competitors(view)
                        dependencies()
                        require(state() == 'published','managed-target-changed')
                    decision = record('managed.acceptance',{}, {'reservation':('decision',res.ref)})
                    self.publish(operation+'-complete',work,res.ref,decision,barrier=res.ref,
                                 extra={PENDING:None},validate=final)
                return self.view(work)
            except RecordError as error:
                if error.code not in drift:
                    raise
                reason = error.code
        if not restoring:
            intent = record('managed.restoring',{'reason':reason},{'reservation':('decision',res.ref)})
            self.publish(operation+'-restore-intent',work,res.ref,intent,barrier=res.ref,
                         extra={PENDING:intent[0]})
            restoring = self.chain(work)['restoring']
        current = state()
        if current == 'missing':
            require(port.recoverable_gap(manifest, recovery, bool(restoring)), 'managed-external-deletion-preserved')
            if not restore:
                return missing()
        if current == 'published':
            port.verify_copy(manifest,recovery,True)
            with port.destination(item['path'],{}) as target:
                _, native = port.inspect(target,item['path'])
                require(native[:2] == item['post_native'][:2], 'managed-target-changed')
                port.remove_exact(target,item['post'],native,expected,
                                  lambda: port.mark_removal(manifest, reverse=True))
                port.install_private(manifest,recovery,expected,True)
        elif current == 'missing' and restore:
            port.install_private(manifest,recovery,expected,True)
        with port.pin_final(manifest,recovery,expected,restoring=True):
            restored = record('managed.restored',{}, {'restoring':('decision',restoring.ref)})
            self.publish(operation+'-restored',work,restoring.ref,restored,barrier=restoring.ref,
                         extra={PENDING:None},validate=lambda view:require(state() in ('original','restored'),
                                                                          'managed-target-changed'))
        return self.view(work)
