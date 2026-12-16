"""Ordinary Work application service over immutable records and workspace ports.

A plan approval is not result acceptance. Submission includes review preparation;
no second submit request or acceptance ticket is required. Receipts bind the exact
shown record and local authority instance; they are not human authentication.
"""
from __future__ import annotations
import hashlib
import sys
from uuid import uuid4
from contextlib import contextmanager, nullcontext

from .bodies import descriptor,submission_size
from .codec import RecordError,decode_envelope,canonical_bytes,require
from .connection import PROJECT_KEY,workspace_key
from .graph import validate_closure
from .maps import read_map
from .observation import verify_scope,policy_transition,relocated_policy
from .connection_identity import contexts_match, ROLES
from .connection import Connections
from .records import (check_previous_submission, observation_identity, application_registry,operation_closure,record,link,encode_observation,
                      decode_policy,text,head_summary,submission_input)
from .storage.sqlite import SnapshotBudget, ValidationView, _token, fresh_view_reads, reuse_operation_reads
from .tree import read_tree, submission_tree_delta


_CARRY_CONTEXT=object()


def work_key(work):_token(work);return 'work:'+work


class WorkService:
    def __init__(self,store,workspace):
        self.store=store;self.workspace=workspace
        self.interruption_observation = None
        self.registry=application_registry();self.closure=operation_closure(self.registry)

    def _object(self,ref,load=None):
        load=load or self.store.load
        obj=self.registry.inspect(ref,load(ref),required=True)
        require(obj is not None,'required-record-unavailable');return obj

    def _head(self,work,*,same_workspace=True):
        ref=self.store.head(work_key(work));require(ref is not None,'work-not-found')
        obj,_,_,_=head_summary(ref,self.store.load);require(obj.payload['work']==work,'wrong-work-head')
        if same_workspace:require(obj.payload['workspace']==self.workspace.workspace,'wrong-workspace')
        return ref,obj

    def _receipt(self,action,work,ref):
        return hashlib.sha256(canonical_bytes(dict(action=action,project=self.store.project,
            instance=self.store.instance,work=work,head=ref.as_dict()))).hexdigest()

    def _head_record(self,plan_ref,plan,phase,*,approval=None,result=None,decision=None,previous=None,archived=False,context=_CARRY_CONTEXT):
        if context is _CARRY_CONTEXT:
            context=link(self._object(previous),'context') if previous is not None else None
        return record('work.head',dict(work=plan['work'],workspace=plan['workspace'],title=plan['title'],phase=phase,archived=archived),
            {'plan':('decision',plan_ref),'approval':('decision',approval),'result':('decision',result),
             'decision':('decision',decision),'previous':('provenance',previous),'context':('decision',context)})

    def _baseline(self,plan,load=None):
        load=load or self.store.load
        obj=self._object(link(plan,'baseline'),load)
        return obj,read_tree(link(obj,'tree'),load)

    def _body_map(self,scope,entries,map_ref,load):
        expected={e['path']:e for e in entries if e['path'] in scope}
        require(all(e['kind']=='regular' for e in expected.values()),'opaque-edit-not-supported')
        bodies=read_map(map_ref,load)
        require(set(bodies)==set(expected),'body-map-scope-mismatch')
        sizes=[]
        for path,ref in bodies.items():
            obj=descriptor(ref,load(ref));entry=expected[path]
            require(obj.payload['size']==entry['size'] and obj.payload['sha256']==entry['sha256'],'body-tree-mismatch')
            sizes.append(entry['size'])
        return sizes

    def _validate_head(self,ref,load,*,observed_entries=None):
        with getattr(self.store, 'immutable_reads', nullcontext)():
            return self._validate_head_records(ref, load, observed_entries)

    def _validate_head_records(self,ref,load,observed_entries):
        validate_closure([ref],load,self.registry,self.closure)
        head,plan,_,_=head_summary(ref,load);planref=plan.ref
        common=lambda obj:require(all(obj.payload[k]==plan.payload[k] for k in ('work','workspace')),'work-reference-mismatch')
        common(head);require(head.payload['title']==plan.payload['title'],'work-title-mismatch')
        baseline,entries=self._baseline(plan,load)
        registration=self._object(link(baseline,'workspace'),load)
        require(registration.payload['workspace']==plan.payload['workspace'],'work-workspace-mismatch')
        scope=frozenset(plan.payload['scope']);verify_scope(entries,entries,scope)
        sizes=self._body_map(scope,entries,link(plan,'before'),load)
        approval=link(head,'approval')
        if approval is not None:
            approved=self._object(approval,load);common(approved)
            require(link(approved,'plan')==planref,'approval-plan-mismatch')
        resultref=link(head,'result')
        if resultref is not None:
            result=self._object(resultref,load);common(result)
            result_plan = self._object(link(result,'plan'),load)
            # A published revision may still refer to a different plan.
            verified = (baseline, entries) if type(load) is ValidationView and result_plan.ref == planref else None
            sizes += self._validate_result(result_plan, result, load, observed_entries=observed_entries,
                                           verified_baseline=verified)
        from .composition import validate_context
        validate_context(head,plan,self._object(resultref,load) if resultref else None,load,validate_capture=self._validate_capture)
        submission_size(sizes)
        decision=link(head,'decision')
        if decision is not None:
            decided=self._object(decision,load);common(decided)
            require(link(decided,'result')==resultref,'decision-result-mismatch')
            if head.payload['phase']=='completed':require(decided.payload['action']=='accept','acceptance-required')
            authorization=link(decided,'authorization')
            if authorization is not None:
                if authorization.kind=='group.authorization':
                    from .group_records import validate_decision
                    validate_decision(decided.ref,load)
                    return
                from .worker_records import validate_authorization
                _,binding=validate_authorization(authorization,load)
                require(decided.payload['action']=='accept' and link(binding,'result')==resultref and
                        link(binding,'plan')==planref and binding.payload['work']==plan.payload['work'] and
                        binding.payload['source']==plan.payload['workspace'],'worker-decision-authorization-mismatch')

    def _validate_result(self,plan,result,load,*,observed_entries=None,verified_baseline=None):
        common=lambda obj:require(all(obj.payload[k]==plan.payload[k] for k in ('work','workspace')),'work-reference-mismatch')
        common(result);require(link(result,'plan')==plan.ref,'submission-plan-mismatch')
        approval=self._object(link(result,'approval'),load);common(approval)
        require(link(approval,'plan')==plan.ref,'approval-plan-mismatch')
        baseline, original = verified_baseline if verified_baseline is not None else self._baseline(plan,load)
        scope = frozenset(plan.payload['scope'])
        # A v1 submission uses the original plan entries. Attribution needs its own proof.
        if type(load) is ValidationView and result.ref.version == 1:
            entries = original
        else:
            from .rework import effective_entries
            entries = effective_entries(self,plan,result,load)
        before_sizes=self._body_map(scope,original,link(plan,'before'),load);sizes=[]
        observed=self._object(link(result,'observation'),load)
        require(link(observed,'workspace')==link(baseline,'workspace'),'submission-workspace-mismatch')
        require(contexts_match(baseline.payload,observed.payload,(*ROLES,'kind','opaque'),load=load,
                               workspace=link(baseline,'workspace'),
                               anchors=(observation_identity(baseline),observation_identity(observed))),
                'observation-context-changed')
        after=read_tree(link(observed,'tree'),load)
        if observed_entries is not None:
            # Bind the complete reconstructed result (including mode) to the live
            # observation, independently of the code that selected changed nodes.
            require(after == sorted(observed_entries, key=lambda entry: entry['path']),
                    'submission-observation-mismatch')
        changed=verify_scope(entries,after,scope)
        require(list(changed)==result.payload['changed'],'submission-change-mismatch')
        require({c['name'] for c in result.payload['checks']}==set(plan.payload['checks']) and
                len(result.payload['checks'])==len(plan.payload['checks']),'check-report-mismatch')
        old_policy=decode_policy(link(baseline,'policy'),load);new_policy=decode_policy(link(observed,'policy'),load)
        old_policy=relocated_policy(old_policy,baseline.payload['common'],observed.payload['common'])
        policy_transition(old_policy,new_policy,verified_structural=frozenset(observed.payload['containers']+observed.payload['nested']),
            protected=frozenset(e['path'] for e in entries)|scope,approved_policy_paths=scope)
        sizes+=self._body_map(scope,after,link(result,'after'),load)
        previous=link(result,'previous')
        if previous is not None:
            older=self._object(previous,load);common(older)
            require(older.ref.version!=2 or result.ref.version==2,'attribution-protection-removed')
            check_previous_submission(result, older, approval)
        else:require(result.payload['revision']==1 and approval.ref.version != 3,'submission-sequence-mismatch')
        if result.ref.version==2:require(all(c["status"]=="passed" for c in result.payload["checks"]),"attribution-checks-required")
        submission_size(before_sizes+sizes)
        return sizes

    def _validate_capture(self,capture,load):
        plan=self._object(link(capture,'plan'),load);result=self._object(link(capture,'result'),load)
        # A synthetic validation root adds no authority. The saved typed acceptance,
        # approval and exact content references carry the decision, not provenance.
        ref,raw=self._head_record(plan.ref,plan.payload,'completed',approval=link(result,'approval'),
            result=result.ref,decision=link(capture,'decision'),context=None)
        def captured_load(target):return raw if target==ref else load(target)
        self._validate_head(ref,captured_load)

    def _publish(self,operation,work,expected,head_pair,objects=(),*,import_id=None,recheck=lambda:None,
                 pinned=None,pinned_root=None,descriptor_only=False,plan_owner=None,observed_entries=None):
        ref,raw=head_pair
        workspace_ref,_,_=self.workspace.verify()
        project_ref=self.store.head(PROJECT_KEY)
        def validate(load):
            from .effects import guard
            guard(load)
            require(load.head(workspace_key(self.workspace.workspace))==workspace_ref and load.head(PROJECT_KEY)==project_ref,
                    'connection-changed')
            for key,value in (pinned or {}).items():require(load.head(key)==value,"attribution-peer-changed")
            if pinned_root is not None:require(load.root().ref==pinned_root,'attribution-heads-changed')
            from .group_guard import guard as group_guard
            group_guard(load,work,'ordinary',previous=expected,candidate=ref)
            self._validate_head(ref,load,observed_entries=observed_entries)
            from .composition import validate_transition
            candidate,plan,result,_=head_summary(ref,load)
            validate_transition(expected,candidate,plan,result,load)
            recheck()
        self.store.commit_heads(operation=operation,expected={work_key(work):expected},changes={work_key(work):ref},
            objects=[*objects,(ref,raw)],import_id=import_id,validate=validate,descriptor_only=descriptor_only,
            **({'_plan_owner':plan_owner} if plan_owner is not None else {}))
        return ref

    @reuse_operation_reads
    def plan(self,*,operation,work,title,goal,scope,checks,excludes=(),replace_receipt=None,
             allow_fast_plan_recheck=False):
        _token(operation);_token(work)
        from .tree import logical_path
        scope=list(scope)
        require(0<len(scope)<=100000 and all(type(p) is str for p in scope) and len(set(scope))==len(scope),'invalid-scope')
        require(all(logical_path(p)==p for p in scope),'invalid-scope-path')
        scope.sort()
        for path in scope:
            folded=path.casefold()
            require(not any(p in ('.git','.colvia') for p in folded.split('/')) and folded!='.colvia-link.json','managed-path-not-editable')
        from . import plan_preparation as prep
        from .tree import build_tree
        payload = prep.plan_payload(work, self.workspace.workspace, title, goal, scope, checks, excludes)
        request = prep.digest([payload, replace_receipt])
        replay = prep.replay(self, operation, payload, replace_receipt)
        if replay is not None:
            return replay
        observation_options = self._plan_observation_options()
        remember_inventory = allow_fast_plan_recheck and self._windows_plan_inventory()
        inventory_options = {'remember_inventory': True} if remember_inventory else {}
        with self.store.check_interrupted_plan(operation,request) as previous_owner:
            prior=self.store.head(work_key(work))
            if prior is not None:
                _,previous=self._head(work)
                require(previous.payload['phase']=='planned' and replace_receipt==self._receipt('approve',work,prior),'work-already-exists')
            workspace_ref,observed=self._observe_full(protected=frozenset(scope),**observation_options,**inventory_options)
            verify_scope(observed.snapshot.entries,observed.snapshot.entries,frozenset(scope))
            tree = build_tree(observed.snapshot.entries)
            baseline = prep.baseline_id(self.store, observed, workspace_ref, tree, prior)
        with self.store.plan_attempt(operation, request, baseline, previous_owner) as owner:
            before,objects,_=self.workspace.capture(scope,observed,operation)
            observation,extra=encode_observation(observed,workspace_ref,self.store,operation,tree=tree)
            objects.extend(extra)
            planref,raw=record('work.plan',payload,{'baseline':('integrity',observation),'before':('integrity',before)})
            objects.append((planref,raw));head=self._head_record(planref,payload,'planned',previous=prior)
            direct = prep.publication_objects(self.store,operation,owner,objects,head)
            recheck_options = observation_options
            if allow_fast_plan_recheck and remember_inventory and prior is None and replace_receipt is None:
                from .platforms.windows_plan_inventory import for_plan_recheck
                hint = for_plan_recheck(workspace_ref,observed,frozenset(scope))
                if hint is not None:
                    recheck_options = {**observation_options,'plan_inventory':hint}
            self._publish(operation,work,prior,head,direct,import_id=operation,plan_owner=owner,
                          pinned={workspace_key(self.workspace.workspace):workspace_ref},
                          recheck=lambda:self._recheck_observation(observed,frozenset(scope),**recheck_options))
        if remember_inventory:
            from .platforms.windows_plan_inventory import remember
            remember(self.store,planref,observation,observed)
        with self.store._read_snapshot() as view:
            if view.head(work_key(work)) == head[0]:
                return self._plan_review_result(head[0],self._object(planref,view.load))
        return prep.replay(self,operation,payload,replace_receipt)

    @fresh_view_reads
    def plan_review(self,work):
        ref,head=self._head(work);require(head.payload['phase']=='planned','plan-not-awaiting-approval')
        return self._plan_review_result(ref,self._object(link(head,'plan')))

    def _plan_review_result(self,ref,plan):
        work=plan.payload['work']
        return dict(work=work,title=plan.payload['title'],goal=plan.payload['goal'],scope=plan.payload['scope'],
                    checks=plan.payload['checks'],excludes=plan.payload['excludes'],state='planned',
                    receipt=self._receipt('approve',work,ref),
                    question=('기록에만 동의했다면 여기서 멈춥니다. '
                              '이 계획대로 진행하는 것까지 승인했다면 다시 묻지 않고 시작합니다. '
                              '계획이 달라졌다면 변경 내용을 보고 진행 여부를 정해 주세요.'))

    @reuse_operation_reads
    def approve(self,*,operation,work,receipt,statement,start=False):
        ref,head=self._head(work);require(head.payload['phase']=='planned','plan-not-awaiting-approval')
        require(receipt==self._receipt('approve',work,ref),'stale-plan-receipt');text(statement)
        planref=link(head,'plan');plan=self._object(planref)
        approved,raw=record('work.approval',dict(work=work,workspace=self.workspace.workspace,statement=statement),{'plan':('decision',planref)})
        newhead=self._head_record(planref,plan.payload,'approved',approval=approved,previous=ref)
        approved_ref = self._publish(operation,work,ref,newhead,[(approved,raw)],descriptor_only=True)
        if start:
            return self.start(operation='op-' + uuid4().hex, work=work, expected_approval_head=approved_ref,use_plan_inventory=True)
        return dict(work=work,state='approved')

    def _plan_observation_options(self):
        return {'plan_budget': True} if hasattr(self.workspace, 'plan_budget') else {}

    def _windows_plan_inventory(self):
        if sys.platform != 'win32':
            return False
        from .workspace import LocalWorkspace
        from .storage.sqlite import GenerationStore
        return type(self.workspace) is LocalWorkspace and type(self.store) is GenerationStore

    def _inventory_options(self, plan, inputs):
        baseline, entries = inputs
        from .platforms.windows_plan_inventory import load
        hint = load(self.store,plan.ref,baseline,link(baseline,'workspace'),entries,plan.payload['scope'])
        return {'plan_inventory': hint} if hint is not None else {}

    def _observe_from_plan(self,plan,extra=(),*,reuse_middle=False,descriptor_only=False,inputs=None,**observation_options):
        baseline,entries=self._baseline(plan) if inputs is None else inputs
        registration,current=self.workspace.observe(protected=frozenset(e['path'] for e in entries)|frozenset(plan.payload['scope'])|frozenset(extra),
            previous_containers=frozenset(baseline.payload['containers']),reuse_middle=reuse_middle,**observation_options)
        from dataclasses import asdict
        now={k:asdict(v) if (v:=getattr(current.topology,k)) is not None else None for k in ROLES}
        require(contexts_match(baseline.payload,now,ROLES,load=self.store.load,
                               workspace=link(baseline,'workspace'),
                               anchors=(Connections(self.store).identity(registration),)),
                'workspace-location-changed')
        previous=decode_policy(link(baseline,'policy'),self.store.load,
                               observed=current.policy if descriptor_only else None)
        previous=relocated_policy(previous,baseline.payload['common'],now['common'])
        policy_transition(previous,current.policy,verified_structural=current.structural.containers|current.structural.nested,
            protected=frozenset(e['path'] for e in entries)|frozenset(plan.payload['scope'])|frozenset(extra),
            approved_policy_paths=frozenset(plan.payload['scope']))
        require([[p,list(v)] for p,v in current.opaque]==baseline.payload['opaque'],'opaque-context-changed')
        return baseline,entries,current

    def _observe_full(self, **observation_options):
        require('plan_inventory' not in observation_options, 'full-observation-required')
        return self.workspace.observe(**observation_options)

    def _recheck_observation(self,observed,scope=frozenset(),*,require_full=False,**observation_options):
        observe=self._observe_full if require_full else self.workspace.observe
        _,now=observe(protected=frozenset(e['path'] for e in observed.snapshot.entries)|scope,
            previous_containers=observed.structural.containers,previous_policy=observed.policy,**observation_options)
        require(now.snapshot.entries==observed.snapshot.entries and now.topology==observed.topology and
                now.opaque==observed.opaque,'workspace-observation-changed')

    @reuse_operation_reads
    def start(self,*,operation,work,expected_approval_head=None,use_plan_inventory=False):
        ref,head=self._head(work);require(head.payload['phase']=='approved','plan-approval-required')
        if expected_approval_head is not None:
            require(ref == expected_approval_head, 'stale-plan-receipt')
        planref=link(head,'plan');plan=self._object(planref)
        options=self._plan_observation_options()
        inputs = self._baseline(plan)
        if (use_plan_inventory and self._windows_plan_inventory() and
                link(head,'approval').version==1 and link(head,'result') is None):
            options.update(self._inventory_options(plan,inputs))
        _,entries,current=self._observe_from_plan(plan,reuse_middle=True,descriptor_only=True,inputs=inputs,**options)
        require(tuple(entries)==current.snapshot.entries,'plan-baseline-changed')
        newhead=self._head_record(planref,plan.payload,'active',approval=link(head,'approval'),previous=ref)
        self._publish(operation,work,ref,newhead,descriptor_only=True,
                      recheck=lambda:self._recheck_observation(current,frozenset(plan.payload['scope']),**options))
        return dict(work=work,state='active')

    @contextmanager
    def _prepare_submission(self,*,operation,work,summary,checks,expected_active_head=None,expected_scope=None,ordinary=False):
        ref,head=self._head(work);require(head.payload['phase']=='active','work-not-active')
        if expected_active_head is not None:
            require(ref==expected_active_head,'worker-active-head-changed')
        planref=link(head,'plan');plan=self._object(planref);scope=frozenset(plan.payload['scope'])
        from .rework import attribution,select
        prior=self._object(link(head,'result')) if link(head,'result') else None
        carried=attribution(prior,self.store.load)
        plain_approval = ordinary and not carried and link(head, 'approval').version == 1
        options = self._plan_observation_options() if plain_approval else {}
        first_options = options
        inputs = None
        if (plain_approval and prior is None and expected_active_head is None and expected_scope is None
                and self._windows_plan_inventory()):
            inputs = self._baseline(plan)
            first_options = {**options, **self._inventory_options(plan,inputs)}
        baseline, baseline_entries, current = self._observe_from_plan(
            plan,carried,reuse_middle=True,inputs=inputs,**first_options)
        if ordinary:
            self.interruption_observation = (ref,baseline_entries,current.snapshot.entries,scope)
        if expected_scope is not None:
            observed=tuple(e for e in current.snapshot.entries if e['path'] in scope)
            require(observed==tuple(expected_scope),'worker-result-observation-changed')
        entries,adopted,pinned,pinned_root=select(self,head,plan,current)
        if options and adopted:
            # A revision can acquire its first peer attribution during selection.
            # Prove the same input under the ordinary limit before importing, and
            # use that limit again inside the publication transaction.
            options = {}
            _, _, strict = self._observe_from_plan(plan, carried, reuse_middle=True)
            require(strict == current, 'workspace-observation-changed')
            current = strict
        changed=verify_scope(entries,current.snapshot.entries,scope)
        submission_input(summary,checks)
        require({c['name'] for c in checks}==set(plan.payload['checks']) and
                len(checks)==len(plan.payload['checks']),'check-report-mismatch')
        if adopted:require(bool(checks) and all(c['status']=='passed' for c in checks),'attribution-checks-required')
        with self.store.import_attempt(operation,'ordinary-result'):
            after,objects,total=self.workspace.capture(scope,current,operation)
            workspace_ref,_,_=self.workspace.verify()
            delta_tree = None
            if plain_approval and not adopted:
                paths = set(changed)
                replacements = {e['path']: e for e in current.snapshot.entries if e['path'] in paths}
                delta_tree = submission_tree_delta(link(baseline, 'tree'), self.store.load,
                                                   replacements.values(), paths - replacements.keys())
            observed,extra=encode_observation(current,workspace_ref,self.store,operation,tree=delta_tree);objects.extend(extra)
            previous=link(head,'result');revision=1 if previous is None else self._object(previous).payload['revision']+1
            links={'plan':('decision',planref),'approval':('decision',link(head,'approval')),
                   'observation':('integrity',observed),'after':('integrity',after),'previous':('provenance',previous)}
            if adopted:
                from .maps import build_map
                proof=build_map(adopted.items());objects.extend(proof.objects);links['attribution']=('decision',proof.root)
            result,raw=record('work.submission',dict(work=work,workspace=self.workspace.workspace,revision=revision,summary=summary,
                checks=checks,changed=list(changed)),links,version=2 if adopted else 1)
            objects.append((result,raw));newhead=self._head_record(planref,plan.payload,'review',approval=link(head,'approval'),result=result,previous=ref)
            yield dict(expected=ref,head=newhead,objects=objects,current=current,scope=scope,pinned=pinned,pinned_root=pinned_root,
                       observation_options=options,delta_tree_used=delta_tree is not None)

    @reuse_operation_reads
    def submit(self,*,operation,work,summary,checks,expected_active_head=None,expected_scope=None):
        with self._prepare_submission(operation=operation,work=work,summary=summary,checks=checks,
                expected_active_head=expected_active_head,expected_scope=expected_scope,ordinary=True) as prepared:
            self._publish(operation,work,prepared['expected'],prepared['head'],prepared['objects'],import_id=operation,
                recheck=lambda:self._recheck_observation(prepared['current'],prepared['scope'],require_full=True,
                                                         **prepared['observation_options']),
                pinned=prepared['pinned'],pinned_root=prepared['pinned_root'],
                observed_entries=prepared['current'].snapshot.entries if prepared['delta_tree_used'] else None)
        return self.review(work)

    def _result_expected(self,plan,result):
        require(plan.payload['workspace']==self.workspace.workspace,'wrong-workspace')
        observed=self._object(link(result,'observation'))
        from .tree import entry_at
        scope=frozenset(plan.payload['scope']);tree=link(observed,'tree')
        entries=[entry_at(tree,path,self.store.load) for path in sorted(scope)]
        return scope,tuple(e for e in entries if e is not None)

    def _result_agrees(self,plan,result,*,head=None):
        scope,expected=self._result_expected(plan,result)
        current = self.workspace.selected(scope)
        if head is not None:
            self.interruption_observation = (head,expected,current,scope)
        return current==expected

    def _compare_review(self,value,scope,expected):
        current = self.workspace.selected(scope)
        value['current_matches'] = current==expected
        if not value['current_matches'] and value['state']=='review':
            from .rework import bounded, changes

            value['review_changes'] = bounded(changes(expected,current,scope))

    @fresh_view_reads
    def review(self,work):
        ref,head=self._head(work,same_workspace=False);require(head.payload['phase']=='review','result-not-awaiting-review')
        plan=self._object(link(head,'plan'));result=self._object(link(head,'result'))
        value=dict(work=work,title=head.payload['title'],state='review',summary=result.payload['summary'],
            files=result.payload['changed'],revision=result.payload['revision'],checks=result.payload['checks'],
            receipt=self._receipt('accept',work,ref),question='이대로 마무리할까요, 아니면 고칠 부분이 있을까요?')
        try:self._compare_review(value,*self._result_expected(plan,result))
        except (OSError,RecordError) as exc:
            value['current_matches']=None
            value['current_unavailable']=exc.code if isinstance(exc,RecordError) else 'workspace-access-unavailable'
        if result.ref.version==2:
            from .rework import attribution_summary
            value['attribution']=attribution_summary(self,result)
        return value

    @reuse_operation_reads
    def accept(self,*,operation,work,receipt,statement):
        ref,head=self._head(work);text(statement)
        if head.payload['phase']=='completed':
            decision=link(head,'decision');cursor=head;steps=0
            while cursor.payload['phase']=='completed' and link(cursor,'decision')==decision:
                previous=link(cursor,'previous');require(previous is not None,'acceptance-origin-unavailable')
                cursor,_,_,_=head_summary(previous,self.store.load);steps+=1
                require(steps<=10000 and cursor.payload['work']==work and cursor.payload['workspace']==self.workspace.workspace,'acceptance-origin-unavailable')
            require(cursor.payload['phase']=='review' and link(cursor,'result')==link(head,'result') and
                    receipt==self._receipt('accept',work,cursor.ref),'stale-result-receipt')
            return self.view(work)
        require(head.payload['phase']=='review','result-not-awaiting-review')
        require(receipt==self._receipt('accept',work,ref),'stale-result-receipt')
        planref=link(head,'plan');plan=self._object(planref);resultref=link(head,'result');result=self._object(resultref)
        require(self._result_agrees(plan,result,head=ref),'reviewed-files-changed')
        decision,raw=record('work.decision',dict(work=work,workspace=self.workspace.workspace,action='accept',statement=statement),
                            {'result':('decision',resultref),'authorization':('decision',None)})
        newhead=self._head_record(planref,plan.payload,'completed',approval=link(head,'approval'),result=resultref,decision=decision,previous=ref)
        self._publish(operation,work,ref,newhead,[(decision,raw)],recheck=lambda:require(self._result_agrees(plan,result,head=ref),'reviewed-files-changed'))
        return self.view(work)

    @reuse_operation_reads
    def revise(self,*,operation,work,receipt,statement):
        ref,head=self._head(work);require(head.payload['phase'] in ('review','completed'),'work-not-reviewable');text(statement)
        require(receipt==self._receipt('accept' if head.payload['phase']=='review' else 'reopen',work,ref),'stale-result-receipt')
        planref=link(head,'plan');plan=self._object(planref);result=link(head,'result')
        from .git_transition_record import require_current_approval
        require_current_approval(self.store, plan)
        decision,raw=record('work.decision',dict(work=work,workspace=self.workspace.workspace,action='request-changes',statement=statement),{'result':('decision',result),'authorization':('decision',None)})
        newhead=self._head_record(planref,plan.payload,'active',approval=link(head,'approval'),result=result,decision=decision,previous=ref)
        self._publish(operation,work,ref,newhead,[(decision,raw)])
        return dict(work=work,state='active')

    @fresh_view_reads
    def view(self,work):
        try:
            with self.store._read_snapshot(bounded=True) as records:
                value, deferred, watched, lifecycle = WorkService(records,self.workspace)._view_records(work,self)
        except SnapshotBudget:
            value, deferred, watched, lifecycle = self._view_records(work,self)
        for observe in deferred:
            observe()
        try:
            with self.store._read_snapshot(bounded=True) as current:
                self._confirm_view(work, current, watched, lifecycle)
        except SnapshotBudget:
            self._confirm_view(work, self.store, watched, lifecycle)
        return value

    def _confirm_view(self, work, records, watched, lifecycle):
        for key,ref,error in watched:
            require(records.head(key)==ref,error)
        root, head, shown = lifecycle
        if records.root().ref!=root:
            from .work_lifecycle import detail
            current = {}
            if 'schema:work.head:2' in records.requirements()['read']:
                current = detail(WorkService(records,self.workspace),work,head,defer=[])
            require(current==shown,'lifecycle-preview-stale')
            for key,ref,error in watched:
                require(records.head(key)==ref,error)

    def _view_records(self,work,live):
        deferred = []
        group_snapshot=self.store.root()
        from .maps import map_get
        group_membership=map_get(group_snapshot.heads,'group-member:'+work,self.store.load)
        group_selection=None
        if group_membership:
            group_name=self._object(group_membership).payload['group']
            group_selection=map_get(group_snapshot.heads,'group:'+group_name,self.store.load)
        ref,head=self._head(work,same_workspace=False);plan=self._object(link(head,'plan'))
        watched = [(work_key(work),ref,'group-view-changed' if group_membership else 'work-view-changed')]
        value=dict(work=work,title=head.payload['title'],state=head.payload['phase'],archived=head.payload['archived'],scope=plan.payload['scope'],checks=plan.payload['checks'])
        from .scope_addition import history
        amendments = history(head, self.store.load)
        if amendments:
            value['scope_additions'] = [{k:amendment.payload[k] for k in ('edit','create','checks','reason','statement')}
                                        for amendment,_ in reversed(amendments)]
        result=link(head,'result')
        if result is not None:
            obj=self._object(result);value.update(summary=obj.payload['summary'],files=obj.payload['changed'],revision=obj.payload['revision'])
            def unavailable(exc):
                value['current_matches']=None
                value['current_unavailable']=exc.code if isinstance(exc,RecordError) else 'workspace-access-unavailable'

            def compare_result(scope,expected):
                try:
                    live._compare_review(value,scope,expected)
                except (OSError,RecordError) as exc:
                    unavailable(exc)

            try:
                scope,expected=self._result_expected(self._object(link(obj,'plan')),obj)
            except (OSError,RecordError) as exc:
                unavailable(exc)
            else:
                deferred.append(lambda paths=scope, entries=expected: compare_result(paths,entries))
        if head.payload['phase']=='active' and link(head,'decision') is not None:
            from .rework import resume_context
            deferred.append(lambda h=head,p=plan: value.update(rework=resume_context(live,h,p)))
        if result is not None and obj.ref.version==2:
            from .rework import attribution_summary
            value['attribution']=attribution_summary(self,obj)
        from . import progress
        if progress.eligible(head) and head.payload['workspace'] == self.workspace.workspace:
            progress_key = 'progress:'+work
            watched.append((progress_key,self.store.head(progress_key),'progress-view-stale'))
            value.update(progress.view(self, work, head, plan.payload['scope'], amendments, defer=deferred))
        lifecycle_root = self.store.root().ref
        lifecycle_records = {}
        if 'schema:work.head:2' in self.store.requirements()['read']:
            from .work_lifecycle import detail
            lifecycle = detail(self,work,head,defer=deferred)
            lifecycle_records = dict(lifecycle)
            value.update(lifecycle)

            def include_pause_comparison():
                if 'since_pause' in lifecycle:
                    value['since_pause'] = lifecycle['since_pause']
            deferred.append(include_pause_comparison)
        if group_membership:
            member=self._object(group_membership)
            selected=group_selection
            value['work_group']=dict(group=member.payload['group'],selection=selected.as_dict() if selected else None,
                application_state=self._object(selected).payload.get('state') if selected else None,
                next_action='추가 변경은 새 Work에서 진행하세요.' if head.payload['phase']=='completed' else '큰 일 나누기의 묶음 검토에서 모든 제출본과 통합 검사 결과를 확인하세요.')
            watched.append(('group:'+group_name,group_selection,'group-view-changed'))
        watched.append(('group-member:'+work,group_membership,'group-view-changed'))
        if head.payload['phase']=='completed' and not group_membership:value['reopen_receipt']=self._receipt('reopen',work,ref)
        return value,deferred,watched,(lifecycle_root,head,lifecycle_records)

    @reuse_operation_reads
    def archive(self,*,operation,work,archived):
        ref,head=self._head(work);require(head.payload['phase']=='completed' and type(archived) is bool,'archive-completed-work-only')
        if head.payload['archived']==archived:return self.view(work)
        planref=link(head,'plan');plan=self._object(planref)
        newhead=self._head_record(planref,plan.payload,'completed',approval=link(head,'approval'),result=link(head,'result'),
                                  decision=link(head,'decision'),previous=ref,archived=archived)
        self._publish(operation,work,ref,newhead)
        return self.view(work)


    def _result_selection(self,work,revision):
        _,head=self._head(work,same_workspace=False)
        current=link(head,'result');require(current is not None,'work-result-required')
        result=self._object(current)
        if revision is not None:
            require(type(revision) is int and 1<=revision<=result.payload['revision'],'result-revision-not-found')
            steps=0
            while result.payload['revision']!=revision:
                previous=link(result,'previous');require(previous is not None,'result-revision-not-found')
                older=self._object(previous)
                check_previous_submission(result, older, self._object(link(result, 'approval')))
                steps+=1;require(steps<=10000,'history-page-limit');result=older
        plan=self._object(link(result,'plan'))
        return plan,result

    def _result_body(self, body, *, text_limit, include_before=False, stream=None):
        from .bodies import body_bytes
        if body is None:return dict(exists=False)
        payload=descriptor(body,self.store.load(body)).payload
        if not include_before and payload['size']>text_limit:
            if stream is not None:
                return stream(body,self.store.load)
            return dict(exists=True,size=payload['size'],sha256=payload['sha256'],text=None,display='too-large')
        data=bytearray();large=False
        for chunk in body_bytes(body,self.store.load):
            if len(data)+len(chunk)<=text_limit and not large:data.extend(chunk)
            else:large=True;data.clear()
        text_value=None
        if not large:
            try:
                decoded=bytes(data).decode('utf-8')
                if '\x00' not in decoded:text_value=decoded
            except UnicodeDecodeError:pass
        return dict(exists=True,size=payload['size'],sha256=payload['sha256'],text=text_value,
                    display='text' if text_value is not None else ('too-large' if large else 'binary'))

    def result_body_reader(self,work,revision,submission):
        """Read the exact ordinary submission selected by the acceptance reader."""
        from .maps import map_get
        from .scope_addition import history

        plan,result = self._result_selection(work,revision)
        require(result.ref.sha256==submission,'accepted-result-changed')
        history(result,self.store.load)
        scope = frozenset(plan.payload['scope'])
        after = link(result,'after')

        def read(path, *, read_large=None):
            require(path in scope,'path-not-in-work-scope')
            return self._result_body(map_get(after,path,self.store.load),text_limit=1024**2,stream=read_large)
        return read

    def result_content(self,work,path,*,revision=None,text_limit=65536,include_before=True,
                       paged=False,cursor=None,acceptance=None,read_large=None):
        """Explicit historical body lookup; never infer old bytes from current files."""
        from .bodies import reviewed_text_page
        from .maps import map_get
        require(cursor is None or paged,'reviewed-text-selection-changed')
        require(type(text_limit) is int and 0<=text_limit<=1024*1024,'invalid-text-limit')
        plan,result = self._result_selection(work,revision)
        require(path in plan.payload['scope'],'path-not-in-work-scope')

        def value(mapping, stream=None):
            return self._result_body(map_get(mapping,path,self.store.load),text_limit=text_limit,
                                     include_before=include_before,stream=stream)
        after_map=link(result,'after')
        if paged:
            selection=[self.store.project,self.store.instance,'ordinary',work,
                       result.payload['revision'],result.ref.sha256,acceptance,path]
            after=reviewed_text_page(map_get(after_map,path,self.store.load),self.store.load,
                                     selection=selection,cursor=cursor)
        else:
            after=value(after_map,read_large)
        from .scope_addition import history
        created_later = any(path in amendment.payload['create'] for amendment,_ in history(result, self.store.load))
        return dict(work=work,title=plan.payload['title'],path=path,revision=result.payload['revision'],
                    submission=result.ref.sha256,
                    before_basis='absent-at-additional-approval' if created_later else 'original-plan',
                    before=value(link(plan,'before')) if include_before and cursor is None else None,after=after)
