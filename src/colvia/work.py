"""Ordinary Work application service over immutable records and workspace ports.

A plan approval is not result acceptance. Submission includes review preparation;
no second submit request or acceptance ticket is required. Receipts bind the exact
shown record and local authority instance; they are not human authentication.
"""
from __future__ import annotations
import hashlib
from dataclasses import replace
import sys
from uuid import uuid4
from contextlib import contextmanager, nullcontext

from . import outside_review as outside, outside_observation as movement, work_impact
from .ui_language import ui_text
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


def _review_location(value):
    if value.get('state') == 'review' and value.get('current_unavailable') == 'wrong-workspace':
        value.pop('question', None)
        value['review_guidance'] = ui_text(
            '다른 작업 폴더에서 만든 검토판입니다. 여기서는 기록과 본문을 볼 수 있습니다. '
            '수락하거나 수정을 요청하려면 원래 폴더에서 검토판을 여세요. 그 폴더가 없으면 여기서 새 Work를 시작하세요.',
            'This revision came from a different workspace. You can read its history and contents here. '
            'Open it in the original workspace to accept it or request changes. If that workspace is gone, start a new Work here.')


_CARRY_CONTEXT=object()


WORKSPACE_UNAVAILABLE = 'workspace-access-unavailable'


def ordinary_scope(scope):
    from .tree import logical_path
    scope=list(scope)
    require(0<len(scope)<=100000 and all(type(p) is str for p in scope) and len(set(scope))==len(scope),'invalid-scope')
    require(all(logical_path(p)==p for p in scope),'invalid-scope-path')
    scope.sort()
    for path in scope:
        folded=path.casefold()
        require(not any(p in ('.git','.colvia') for p in folded.split('/')) and folded!='.colvia-link.json','managed-path-not-editable')
    return scope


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

    def _plan_environment(self,payload,observed):
        # A new baseline needs its own proofs. Only carry the requested plan.
        payload={k:payload[k] for k in ('work','workspace','title','goal','scope','checks','excludes')}
        scope=payload['scope']
        if observed.topology.kind == 'git':
            from .git_registration import registered_origin
            from .scoped_git_attributes import attribute_sources
            # A direct plan must not rely on Git silently ignoring a rule directory.
            attribute_sources(observed.topology,scope)
            payload = dict(payload, git_basis=work_impact.git_basis(self.workspace,scope,new_plan=True,ordinary=True),
                           git_origin=registered_origin(self.workspace.git))
        payload['managed_guides'] = work_impact.managed_guides(self.workspace.root)
        return payload

    @staticmethod
    def _plan_record(payload,baseline,before):
        version=4 if 'managed_guides' in payload else 3 if 'settings_evidence' in payload else 2 if 'git_basis' in payload else 1
        return record('work.plan',payload,{'baseline':('integrity',baseline),
                      'before':('integrity',before)},version=version)

    def _baseline(self,plan,load=None):
        from .storage.sqlite import GenerationStore
        # Publication views and caller-owned loaders keep their own read scope.
        direct = load is None and type(self.store) is GenerationStore
        load=load or self.store.load
        obj=self._object(link(plan,'baseline'),load)
        if direct:
            entries = read_tree(link(obj,'tree'), load, read_scope=self.store.immutable_reads(tree=True))
        else:
            entries = read_tree(link(obj,'tree'),load)
        require('target_ids' not in obj.payload, 'invalid-observation')
        if obj.payload.get('changing'):
            from .outside_observation import ReadBoundary
            rule = ReadBoundary(plan.payload['scope'])
            require(plan.ref.version == 4 and all(rule.independent(p) for p in obj.payload['changing']),
                    'outside-scope-change')
        if plan.ref.version == 4:
            require((obj.payload['kind']=='git') == ('git_basis' in plan.payload), 'invalid-typed-payload')
        if plan.ref.version == 3:
            evidence = plan.payload['settings_evidence']
            actual = {e['path']:e.get('sha256') for e in entries if e['path'] in evidence
                      and e['kind']=='regular' and e['mode']=='100644'}
            require(actual == {k:v[0] for k,v in evidence.items()} and
                    (obj.payload['kind']=='git') == ('git_basis' in plan.payload), 'invalid-typed-payload')
        return obj,entries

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
            if result.ref.version == 3:
                require(link(head,'context') is None, 'excluded-changes-not-allowed')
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
        complete = movement.complete(baseline)
        require(complete == movement.complete(observed) and 'source_ids' not in observed.payload
                and (complete or 'files' not in observed.payload['links']), 'invalid-observation')
        if complete:
            submitted = movement.stored_pages(observed,load)
            movement.compare_inventories(movement.stored_pages(baseline,load),
                submitted,scope,before=original,after=after,
                earlier=baseline.payload.get('changing',()),later=observed.payload.get('changing',()))
        elif 'files' in baseline.payload['links']:
            targets = observed.payload.get('target_ids', {})
            require(targets.keys() == scope.intersection(e['path'] for e in after), 'invalid-observation')
            movement.reject_moves(movement.stored_pages(baseline,load),targets)
        else:
            require(('source_ids' in baseline.payload) == ('target_ids' in observed.payload),
                    'invalid-observation')
        if baseline.payload.get('changing') or observed.payload.get('changing'):
            require(result.ref.version==3 and result.payload['outside_count'] and plan.ref.version==4,
                    'excluded-changes-not-allowed')
        if observed_entries is not None:
            # Bind the complete reconstructed result (including mode) to the live
            # observation, independently of the code that selected changed nodes.
            require(after == sorted(observed_entries, key=lambda entry: entry['path']),
                    'submission-observation-mismatch')
        if result.ref.version == 3:
            require(outside.supports_separation(plan, approval.ref) and (not result.payload['outside_count'] or
                    baseline.payload['kind'] == 'plain' or 'git_basis' in plan.payload),
                    'excluded-changes-not-allowed')
            if result.payload['outside_count']:
                changed, items = outside.partition(entries, after, scope, impact=plan.ref.version==4,
                                earlier=baseline.payload.get('source_ids', baseline.payload.get('changing',())),later=observed.payload.get('changing',()),
                                targets=observed.payload.get('target_ids'),complete=complete,
                                root=baseline.payload['root']['path'])
                require(len(items) == result.payload['outside_count'], 'excluded-changes-mismatch')
                require(all(baseline.payload[k] == observed.payload[k]
                            for k in ('root','common','gitdir','containers')), 'excluded-context-changed')
                if baseline.payload['nested'] != observed.payload['nested']:
                    # A new independent repository can coexist with another
                    # local edit, but it cannot absorb an existing or approved file.
                    require(plan.ref.version==4 and complete and 'git_basis' in plan.payload,
                            'excluded-context-changed')
                    from .rework import PathIndex
                    paths = PathIndex(work_impact.key(p) for p in scope)
                    for group in (entries,after):
                        for entry in group:
                            paths.add(work_impact.key(entry['path']))
                    require(not any(paths.overlaps(work_impact.key(folder))
                                    for folder in baseline.payload['nested']+observed.payload['nested']),
                            'excluded-context-changed')
            else:
                changed = verify_scope(entries,after,scope)
        else:
            changed=verify_scope(entries,after,scope)
        require(list(changed)==result.payload['changed'],'submission-change-mismatch')
        require({c['name'] for c in result.payload['checks']}==set(plan.payload['checks']) and
                len(result.payload['checks'])==len(plan.payload['checks']),'check-report-mismatch')
        old_policy=decode_policy(link(baseline,'policy'),load);new_policy=decode_policy(link(observed,'policy'),load)
        old_policy=relocated_policy(old_policy,baseline.payload['common'],observed.payload['common'])
        if result.ref.version == 2 and old_policy.tool!=new_policy.tool:
            from .rework import _result_policy
            require(old_policy==decode_policy(link(baseline,'policy'),load),'attribution-policy-changed')
            old_policy = _result_policy(plan,baseline,new_policy,load)
        if result.ref.version == 3:
            require(result.payload['outside_count'] or
                    (baseline.payload['kind'] == 'git' and new_policy.tool != old_policy.tool),
                    'missing-excluded-changes')
            if new_policy.tool != old_policy.tool:
                require(baseline.payload['kind'] == 'git' and old_policy.tool.startswith('git version ') and
                        new_policy.tool.startswith('git version '), 'observation-context-changed')
                # The immutable snapshots retain both executable identities.
                # Live provider requalification is required before publication.
                old_policy = replace(old_policy, tool=new_policy.tool)
            if plan.ref.version != 4:
                require(old_policy == new_policy,'excluded-context-changed')
        policy_transition(old_policy,new_policy,verified_structural=frozenset(observed.payload['containers']+observed.payload['nested']),
            protected=frozenset(e['path'] for e in entries)|scope,approved_policy_paths=work_impact.policy_paths(plan,old_policy,new_policy))
        sizes+=self._body_map(scope,after,link(result,'after'),load)
        previous=link(result,'previous')
        if previous is not None:
            older=self._object(previous,load);common(older)
            require(older.ref.version!=2 or result.ref.version==2,'attribution-protection-removed')
            check_previous_submission(result, older, approval)
            if complete:
                previous_observation = self._object(link(older,'observation'),load)
                require(movement.complete(previous_observation),'invalid-observation')
                movement.compare_inventories(movement.stored_pages(previous_observation,load),submitted,scope)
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
        scope = ordinary_scope(scope)
        from . import plan_preparation as prep
        from .tree import build_tree
        payload = prep.plan_payload(work, self.workspace.workspace, title, goal, scope, checks, excludes)
        request = prep.digest([payload, replace_receipt])
        replay = prep.replay(self, operation, payload, replace_receipt)
        if replay is not None:
            return replay
        observation_options = self._plan_observation_options()
        if hasattr(self.workspace,'plan_budget'):
            observation_options['independent_scope']=frozenset(scope)
        remember_inventory = allow_fast_plan_recheck and self._windows_plan_inventory()
        inventory_options = {'remember_inventory': True} if remember_inventory else {}
        with self.store.check_interrupted_plan(operation,request) as previous_owner:
            prior=self.store.head(work_key(work))
            if prior is not None:
                _,previous=self._head(work)
                require(previous.payload['phase']=='planned' and replace_receipt==self._receipt('approve',work,prior),'work-already-exists')
            workspace_ref,observed=self._initial_read(self._observe_full,protected=frozenset(scope),**observation_options,**inventory_options)
            verify_scope(observed.snapshot.entries,observed.snapshot.entries,frozenset(scope))
            payload=self._plan_environment(payload,observed)
            tree = build_tree(observed.snapshot.entries)
            baseline = prep.baseline_id(self.store, observed, workspace_ref, tree, prior)
            pages = movement.inventory(observed.snapshot)
            movement.compare_inventories(pages,pages,frozenset(scope))
            baseline = prep.digest([baseline, 'complete', [hashlib.sha256(p).hexdigest() for p in pages]])
            if 'managed_guides' in payload:
                baseline = prep.digest([baseline,payload['managed_guides']])
            if 'git_basis' in payload:
                baseline = prep.digest([baseline,payload['git_basis'],payload['git_origin']])
        with self.store.plan_attempt(operation, request, baseline, previous_owner) as owner:
            before,objects,_=self.workspace.capture(scope,observed,operation)
            observation,extra=encode_observation(observed,workspace_ref,self.store,operation,tree=tree,complete=True,pages=pages)
            objects.extend(extra)
            planref,raw=self._plan_record(payload,observation,before)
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
                          recheck=lambda:(self._recheck_observation(observed,frozenset(scope),pages=pages,**recheck_options),
                                          outside.check_basis(self.workspace, payload)))
        if remember_inventory:
            from .platforms.windows_plan_inventory import remember
            remember(self.store,planref,observation,observed)
        with self.store._read_snapshot() as view:
            if view.head(work_key(work)) == head[0]:
                return self._plan_review_result(head[0],self._object(planref,view.load),sorted(observed.structural.nested))
        return prep.replay(self,operation,payload,replace_receipt)

    @fresh_view_reads
    def plan_review(self,work):
        ref,head=self._head(work);require(head.payload['phase']=='planned','plan-not-awaiting-approval')
        return self._plan_review_result(ref,self._object(link(head,'plan')))

    def _plan_review_result(self,ref,plan,folders=None):
        work=plan.payload['work']
        if folders is None:
            folders = self._object(link(plan,'baseline')).payload['nested']
        return dict(work=work,title=plan.payload['title'],goal=plan.payload['goal'],scope=plan.payload['scope'],
                    **({'excluded_repositories':folders} if folders else {}),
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

    def _independent_read(self,plan,head):
        if (plan.ref.version == 4 and outside.supports_separation(plan, link(head,'approval'))
                and link(head,'context') is None and hasattr(self.workspace,'plan_budget')):
            return {'independent_scope':frozenset(plan.payload['scope'])}
        return {}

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
        if previous.tool != current.policy.tool and current.topology.kind == 'git':
            self._verify_prior_git(plan, previous.tool)
            previous = replace(previous,tool=current.policy.tool)
        policy_transition(previous,current.policy,verified_structural=current.structural.containers|current.structural.nested,
            protected=frozenset(e['path'] for e in entries)|frozenset(plan.payload['scope'])|frozenset(extra),
            approved_policy_paths=work_impact.policy_paths(plan,previous,current.policy))
        require([[p,list(v)] for p,v in current.opaque]==baseline.payload['opaque'],'opaque-context-changed')
        return baseline,entries,current

    @staticmethod
    def _initial_read(read, *args, **kwargs):
        """Retry a transient read once, never staging, publication or its recheck."""
        from .observe import ExternalAddition
        expected = None
        for attempt in range(2):
            try:
                result = read(*args, **kwargs)
                if expected is not None:
                    require(result[2].topology == expected, 'workspace-observation-changed')
                return result
            except ExternalAddition as exc:
                # Only the independent ordinary submit read may restart.
                # Never consume a previous snapshot or re-run publication.
                if attempt or not kwargs.get('verify_touches'):
                    raise
                expected = exc.topology
                kwargs.pop('plan_inventory', None)
            except (RecordError, OSError) as exc:
                # Retry only a definite transient sharing/range lock on this
                # read-only path. Access denied alone never proves a lock.
                if isinstance(exc, OSError) and not isinstance(exc, FileNotFoundError):
                    if getattr(exc, 'winerror', None) not in (32, 33) or attempt:
                        raise
                if isinstance(exc, RecordError) and exc.code not in (
                        'directory-observation-changed','file-observation-changed',
                        'observation-inventory-changed'):
                    raise
                if attempt:
                    if isinstance(exc, FileNotFoundError):
                        raise RecordError('observation-file-missing') from exc
                    raise RecordError('observation-unstable') from exc
                from time import sleep
                sleep(0.05)

    def _observe_full(self, **observation_options):
        require('plan_inventory' not in observation_options, 'full-observation-required')
        return self.workspace.observe(**observation_options)

    def _recheck_observation(self,observed,scope=frozenset(),*,require_full=False,original=None,earlier=(),provisional=False,pages=(),previous_pages=None,stable=(),**observation_options):
        observe=self._observe_full if require_full else self.workspace.observe
        _,now=observe(protected=frozenset(e['path'] for e in observed.snapshot.entries)|scope,
            previous_containers=observed.structural.containers,previous_policy=observed.policy,**observation_options)
        require(now.topology==observed.topology and now.opaque==observed.opaque,'workspace-observation-changed')
        latest = movement.check_snapshot(pages, now.snapshot, scope)
        if previous_pages is not None:
            movement.compare_inventories(previous_pages,latest,scope)
        if 'independent_scope' in observation_options:
            from .outside_observation import recheck
            require(now.structural == observed.structural, 'structural-observation-changed')
            recheck(observed.snapshot,now.snapshot,scope,original,earlier,stable=stable,
                    provisional=provisional or observation_options.get('plan_inventory') is not None,
                    complete=isinstance(pages,movement.Inventory))
        else:
            require(now.snapshot.entries==observed.snapshot.entries and not observed.snapshot.changing,
                    'workspace-observation-changed')

    @reuse_operation_reads
    def start(self,*,operation,work,expected_approval_head=None,use_plan_inventory=False):
        ref,head=self._head(work);require(head.payload['phase']=='approved','plan-approval-required')
        if expected_approval_head is not None:
            require(ref == expected_approval_head, 'stale-plan-receipt')
        planref=link(head,'plan');plan=self._object(planref)
        options=self._plan_observation_options()
        options.update(self._independent_read(plan,head))
        inputs = self._baseline(plan)
        if (use_plan_inventory and self._windows_plan_inventory() and
                link(head,'approval').version==1 and link(head,'result') is None):
            options.update(self._inventory_options(plan,inputs))
        _,entries,current=self._observe_from_plan(plan,reuse_middle=True,descriptor_only=True,inputs=inputs,**options)
        outside.check_basis(self.workspace,plan.payload)
        pages = movement.stored_pages(inputs[0],self.store.load)
        movement.check_snapshot(pages, current.snapshot, frozenset(plan.payload['scope']))
        pinned_root = None
        if tuple(entries) != current.snapshot.entries or inputs[0].payload.get('changing') or current.snapshot.changing:
            from dataclasses import asdict
            baseline = inputs[0]
            require(link(head,'approval').version == 1 and link(head,'context') is None
                    and link(head,'result') is None and baseline.payload['root'] == asdict(current.topology.root)
                    and (baseline.payload['kind']=='plain' or 'git_basis' in plan.payload),
                    'plan-baseline-changed')
            try:
                _, items = outside.live_partition(self, plan, baseline, entries, current, starting=True)
            except RecordError as exc:
                if exc.code != 'outside-scope-change' or getattr(exc, 'details', {}).get('boundary_issue') == 'structure':
                    raise
                raise RecordError('plan-baseline-changed') from exc
            pinned_root = outside.independent(self, plan, items, starting=True)
            require(pinned_root is not None, 'plan-baseline-changed')
        newhead=self._head_record(planref,plan.payload,'active',approval=link(head,'approval'),previous=ref)
        self._publish(operation,work,ref,newhead,descriptor_only=True,pinned_root=pinned_root,
                      recheck=lambda:(self._recheck_observation(current,frozenset(plan.payload['scope']),
                                                                 original=entries,pages=pages,earlier=inputs[0].payload.get('source_ids', inputs[0].payload.get('changing',())),**options),
                                      outside.check_basis(self.workspace, plan.payload)))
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
        plain_approval = ordinary and not carried and outside.supports_separation(plan, link(head, 'approval'))
        # Additional grants retain their original observation budget.
        initial_grant = plain_approval and link(head,'approval').version == 1
        options = self._plan_observation_options() if initial_grant else {}
        if (plain_approval and ('git_basis' in plan.payload or plan.ref.version == 4)
                and link(head,'context') is None
                and expected_active_head is None and expected_scope is None):
            options['verify_touches'] = True
            options.update(self._independent_read(plan,head))
        first_options = options
        inputs = None
        if (initial_grant and prior is None and expected_active_head is None and expected_scope is None
                and self._windows_plan_inventory()):
            inputs = self._baseline(plan)
            first_options = {**options, **self._inventory_options(plan,inputs)}
        initial = self._initial_read if plain_approval else lambda read,*args,**kw:read(*args,**kw)
        baseline, baseline_entries, current = initial(self._observe_from_plan,
            plan,carried,reuse_middle=True,inputs=inputs,**first_options)
        if ordinary:
            self.interruption_observation = (ref,baseline_entries,current.snapshot.entries,scope)
        pages = movement.stored_pages(baseline,self.store.load)
        targets = movement.check_snapshot(pages,current.snapshot,scope)
        previous_pages = self._revision_inventory(prior)
        if previous_pages is not None:
            movement.compare_inventories(previous_pages,targets,scope)
        if expected_scope is not None:
            observed=tuple(e for e in current.snapshot.entries if e['path'] in scope)
            require(observed==tuple(expected_scope),'worker-result-observation-changed')
        independent = (plain_approval and expected_active_head is None and expected_scope is None
                       and outside.can_separate(plan,head,baseline,current))
        separated = [] if independent else None
        outside.check_basis(self.workspace, plan.payload)
        stable = set()
        entries,adopted,pinned,pinned_root=select(self,head,plan,current,independent_review=separated,stable=stable)
        if adopted:
            options.pop('independent_scope',None)
        if options and adopted:
            # A revision can acquire its first peer attribution during selection.
            # Prove the same input under the ordinary limit before importing, and
            # use that limit again inside the publication transaction.
            strict_options = {'remember_inventory': True} if options.get('verify_touches') else {}
            options = {}
            _, _, strict = self._observe_from_plan(plan, carried, reuse_middle=True, **strict_options)
            # The first scan may have charged extra reads for touched files.
            # The second must fit its own budget and match every item of evidence.
            require(strict == replace(current, snapshot=replace(current.snapshot,
                    bytes_read=strict.snapshot.bytes_read)), 'workspace-observation-changed')
            current = strict
        extra_fields = {}
        if plain_approval and not adopted and baseline.payload['kind'] == 'git':
            old = decode_policy(link(baseline, 'policy'), self.store.load)
            if old.tool != current.policy.tool:
                extra_fields['outside_count'] = 0
        if separated:
            from .rework import SubmissionBlocked
            try:
                changed, items = outside.live_partition(self, plan, baseline, entries, current)
            except RecordError as exc:
                if exc.code != 'outside-scope-change' or isinstance(exc, SubmissionBlocked):
                    raise
                raise SubmissionBlocked(exc.code, separated, ui_text(
                    '승인한 경로나 보호 대상의 변경을 안전하게 구분할 수 없습니다.',
                    'Colvia cannot safely separate changes to approved or protected paths.')) from exc
            extra_fields['outside_count'] = len(items)
        else:
            changed=verify_scope(entries,current.snapshot.entries,scope)
        submission_input(summary,checks)
        require({c['name'] for c in checks}==set(plan.payload['checks']) and
                len(checks)==len(plan.payload['checks']),'check-report-mismatch')
        if adopted:require(bool(checks) and all(c['status']=='passed' for c in checks),'attribution-checks-required')
        with self.store.import_attempt(operation,'ordinary-result'):
            capture_options = {'verify_touches': True} if independent and not adopted else {}
            after,objects,total=self.workspace.capture(scope,current,operation,**capture_options)
            workspace_ref,_,_=self.workspace.verify()
            delta_tree = None
            if plain_approval and not adopted:
                # Encode the entire observed difference. Only scope is captured
                # as result bodies. _validate_head reconstructs and compares the
                # full snapshot, including exclusions and mode, before commit.
                paths = set(changed)
                if separated:
                    from .observation import changed_paths
                    paths.update(changed_paths(baseline_entries, current.snapshot.entries))
                replacements = {e['path']: e for e in current.snapshot.entries if e['path'] in paths}
                delta_tree = submission_tree_delta(link(baseline, 'tree'), self.store.load,
                                                   replacements.values(), paths - replacements.keys())
            evidence = {}
            complete = movement.complete(baseline)
            if not complete and targets:
                evidence['target_ids'] = targets
            elif 'source_ids' in baseline.payload:
                from .outside_observation import file_ids
                evidence['target_ids'] = file_ids(current.snapshot, scope)
            observed,extra=encode_observation(current,workspace_ref,self.store,operation,tree=delta_tree,evidence=evidence,
                complete=complete,pages=targets if complete else ())
            objects.extend(extra)
            previous=link(head,'result');revision=1 if previous is None else self._object(previous).payload['revision']+1
            links={'plan':('decision',planref),'approval':('decision',link(head,'approval')),
                   'observation':('integrity',observed),'after':('integrity',after),'previous':('provenance',previous)}
            if adopted:
                from .maps import build_map
                proof=build_map(adopted.items());objects.extend(proof.objects);links['attribution']=('decision',proof.root)
            result,raw=record('work.submission',dict(work=work,workspace=self.workspace.workspace,revision=revision,summary=summary,
                checks=checks,changed=list(changed),**extra_fields),links,version=2 if adopted else 3 if extra_fields else 1)
            objects.append((result,raw));newhead=self._head_record(planref,plan.payload,'review',approval=link(head,'approval'),result=result,previous=ref)
            yield dict(expected=ref,head=newhead,objects=objects,current=current,scope=scope,pinned=pinned,pinned_root=pinned_root,
                       plan=plan,stable=stable,observation_options=options,delta_tree_used=delta_tree is not None,
                       provisional='plan_inventory' in first_options,
                       original=baseline_entries,pages=pages,previous_pages=previous_pages,earlier=baseline.payload.get('source_ids', baseline.payload.get('changing',())))

    @reuse_operation_reads
    def submit(self,*,operation,work,summary,checks,expected_active_head=None,expected_scope=None):
        with self._prepare_submission(operation=operation,work=work,summary=summary,checks=checks,
                expected_active_head=expected_active_head,expected_scope=expected_scope,ordinary=True) as prepared:
            self._publish(operation,work,prepared['expected'],prepared['head'],prepared['objects'],import_id=operation,
                recheck=lambda:(self._recheck_observation(prepared['current'],prepared['scope'],require_full=True,
                                                         original=prepared['original'],earlier=prepared['earlier'],pages=prepared['pages'],
                                                         previous_pages=prepared['previous_pages'],stable=prepared['stable'],
                                                         provisional=prepared['provisional'],
                                                         **prepared['observation_options']),
                                self._check_review_basis(prepared['plan'])),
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

    def _revision_inventory(self, result):
        if result is None:
            return None
        observed = self._object(link(result,'observation'))
        if movement.complete(observed):
            return movement.stored_pages(observed,self.store.load)
        return None

    def _result_agrees(self,plan,result,*,head=None):
        scope,expected=self._result_expected(plan,result)
        baseline = self._object(link(plan,'baseline'))
        pages = movement.stored_pages(baseline,self.store.load)
        reviewed = self._revision_inventory(result)
        selected = {} if reviewed is not None else None
        if pages or reviewed is not None:
            with self.workspace.selected_reader(verify_path=True,move_pages=pages,selected_ids=selected) as read:
                current = read(scope,self.workspace.budget.read_bytes)
        else:
            current = self.workspace.selected(scope)
        if head is not None:
            self.interruption_observation = (head,expected,current,scope)
        if current != expected:
            return False
        if reviewed is not None:
            movement.reject_moves(reviewed,selected,scope=scope)
            # A same-byte save may be an atomic editor save, or a move
            # followed by replacement. Re-observe only for changed identities.
            if movement.scoped_tokens(reviewed,scope) != selected:
                options = self._plan_observation_options()
                if plan.ref.version == 4:
                    options.update(independent_scope=scope,verify_touches=True)
                _, _, fresh = self._observe_from_plan(plan,**options)
                latest = movement.check_snapshot(reviewed,fresh.snapshot,scope)
                movement.compare_inventories(pages,latest,scope)
                return (movement.scoped_tokens(latest,scope)==selected and
                        tuple(e for e in fresh.snapshot.entries if e['path'] in scope)==expected)
        return True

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
            receipt=self._receipt('accept',work,ref),question=ui_text('이대로 마무리할까요, 아니면 고칠 부분이 있을까요?', 'Accept this revision or request changes?'))
        folders = self._object(link(result,'observation')).payload['nested']
        if folders:
            value['excluded_repositories'] = folders
        try:self._compare_review(value,*self._result_expected(plan,result))
        except (OSError,RecordError) as exc:
            value['current_matches']=None
            value['current_unavailable']=exc.code if isinstance(exc,RecordError) else WORKSPACE_UNAVAILABLE
        if result.ref.version==2:
            from .rework import attribution_summary
            value['attribution']=attribution_summary(self,result)
        if result.payload.get('outside_count'):
            value['excluded_changes'] = outside.summary(self, plan, result)
            value['question'] = ui_text('출처가 확인되지 않은 변경을 제외하고 승인 범위의 결과만 수락할까요?',
                                        'Accept only the approved files and leave out the changes of unknown origin?')
        _review_location(value)
        return value

    def _verify_prior_git(self, plan, tool):
        from .git_registration import matches_registered_policy
        origin = plan.payload.get('git_origin')
        require(matches_registered_policy(self.workspace.git, tool, origin=origin),
                'ordinary-git-history-unverified' if origin is None else 'managed-git-source-unverified')

    def _check_review_basis(self, plan, result=None):
        outside.check_basis(self.workspace, plan.payload)
        baseline = self._object(link(plan, 'baseline'))
        if baseline.payload['kind'] != 'git':
            return
        # Read policy descriptors only. Recheck even if the plan predates
        # stable provider identities. Never reconstruct an absent receipt.
        records = [baseline]
        if result is not None:
            records.append(self._object(link(result, 'observation')))
        tools = {self._object(link(obj, 'policy')).payload['tool'] for obj in records}
        for tool in tools:
            if tool != self.workspace.git.identity:
                self._verify_prior_git(plan, tool)

    @reuse_operation_reads
    def accept(self,*,operation,work,receipt,statement,confirm_excluded=False,confirm_instructions=False):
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
        require(not result.payload.get('outside_count') or confirm_excluded is True, 'confirm-excluded-changes')
        if plan.ref.version == 4 and result.payload.get('outside_count'):
            items = outside.summary(self,plan,result)['items']
            if any(item.get('attention') == 'instructions' for item in items):
                require(confirm_instructions is True,'confirm-excluded-instructions')
        self._check_review_basis(plan, result)
        outside.review_settings(self, plan, result)
        require(self._result_agrees(plan,result,head=ref),'reviewed-files-changed')
        decision,raw=record('work.decision',dict(work=work,workspace=self.workspace.workspace,action='accept',statement=statement),
                            {'result':('decision',resultref),'authorization':('decision',None)})
        newhead=self._head_record(planref,plan.payload,'completed',approval=link(head,'approval'),result=resultref,decision=decision,previous=ref)
        self._publish(operation,work,ref,newhead,[(decision,raw)],recheck=lambda:(
            require(self._result_agrees(plan,result,head=ref),'reviewed-files-changed'),
            outside.review_settings(self, plan, result),
            self._check_review_basis(plan, result)))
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
        _review_location(value)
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
                value['current_unavailable']=exc.code if isinstance(exc,RecordError) else WORKSPACE_UNAVAILABLE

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
        if result is not None and obj.payload.get('outside_count'):
            value['excluded_changes'] = outside.summary(self, self._object(link(obj,'plan')), obj)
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
