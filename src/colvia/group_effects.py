"""One native manifest, all terminal decisions, request-keyed forward recovery."""
from uuid import uuid4
from .codec import require, RecordError, PublicationRefused
from .records import record, link, text
from .graph import validate_closure
from .effects import guard, PENDING
from .work import work_key
from .storage.sqlite import ValidationView, _token
from . import group_refresh as refresh
from .bodies import body_bytes
from . import group_records as gr


def request_key(request): _token(request); return 'group-request:'+request


def _parts(service,ref,load):
    with service.store.immutable_reads():
        validate_closure([ref],load,service.work.registry,service.work.closure)
        effect=service._object(ref,load); require(ref.kind=='group.effect','group-effect-required')
        auth,review=gr.validate_authorization(link(effect,'authorization'),load)
        review=gr.effective_review(effect,review,load)
        return effect,auth,review,gr.candidate_parts(link(review,'candidate'),load)


def _manifest(service,effect,load=None):
    obj=service._object(gr.manifest_ref(effect,load or service.store.load),load)
    return {k:v for k,v in obj.payload.items() if k!='links'}


def _states(service,port,effect,parts,*,load=None,cancelling=False):
    manifest=_manifest(service,effect,load)
    if cancelling: return tuple('pre' if port.cancellable(manifest,i) else 'unknown' for i in range(len(parts[6])))
    require(refresh.inputs(service,parts,pending=True)==parts[4],'group-inputs-moving')
    return verified_states(port,manifest,parts,effect,load or service.store.load)


def verified_states(port,manifest,parts,effect,load):
    states=tuple(port.state(manifest,i) for i in range(len(parts[6])))
    require_progress(states,effect,load)
    return states


def require_progress(states,effect,load):
    require(all(state in ('pre','post','evacuated') for state in states),'effect-path-unknown')
    progress=link(effect,'progress')
    if progress:
        last=gr.get(progress,load).payload['index']
        require(all(s=='post' for s in states[:last+1]),'group-progress-state-changed')


def _live(service,view,effect,auth,parts):
    guard(view,expected_effect=effect.ref)
    group=parts[2].payload['group']; application=effect.payload['application']
    require(view.head(gr.key(group))==effect.ref and view.head(gr.application_key(application))==effect.ref and
            view.head(request_key(auth.payload['request']))==effect.ref,'group-effect-selection-changed')
    service._live_candidate(parts[0],view)


def _next(effect,state,works,progress=None,completed=None,*,manifest=None):
    links,objects=gr.member_links(effect.ref.version,'completed',works,completed)
    pair=record('group.effect',dict(application=effect.payload['application'],state=state),
        dict(links,authorization=('decision',link(effect,'authorization')),manifest=('integrity',manifest or link(effect,'manifest')),
             progress=('integrity',progress if progress is not None else link(effect,'progress')),previous=('provenance',effect.ref)),version=effect.ref.version)
    return pair,objects


def _publish(service,operation,port,effect,auth,review,parts,pair,*,objects=(),heads=None,cancelling=False,import_id=None):
    group=parts[2].payload['group']; app=effect.payload['application']; req=request_key(auth.payload['request'])
    state=service.work.registry.inspect(pair[0],pair[1],required=True).payload['state']
    terminal=state!='pending'
    expected={gr.key(group):effect.ref,gr.application_key(app):effect.ref,req:effect.ref,PENDING:effect.ref}
    changes={gr.key(group):review.ref if cancelling else pair[0],gr.application_key(app):pair[0],req:pair[0],PENDING:None if terminal else pair[0]}
    for h,plan,_ in parts[-1]:
        expected[work_key(plan.payload['work'])]=h.ref
        if heads: changes[work_key(plan.payload['work'])]=heads[plan.payload['work']]
    def validate(view):
        with view.reuse_immutable_objects(), gr.reuse_candidate_parts(view):
            _live(service,view,effect,auth,parts)
            _parts(service,pair[0],view)
            states=_states(service,port,effect,parts,load=view,cancelling=cancelling)
            require(all(s in ({'pre'} if cancelling else {'post'} if terminal else {'pre','post','evacuated'}) for s in states),'group-terminal-state-mismatch')
            if heads:
                from .composition import validate_transition
                from .records import head_summary
                for work,ref in heads.items():
                    service.work._validate_head(ref,view)
                    h,p,r,_=head_summary(ref,view); validate_transition(expected[work_key(work)],h,p,r,view)
    service.store.commit_heads(operation=operation,expected=expected,changes=changes,objects=[*objects,pair],validate=validate,import_id=import_id)


def _outcome(effect,parts):
    return dict(group=parts[2].payload['group'],application=effect.payload['application'],state=effect.payload['state'],
                works=parts[2].payload['works'],accepted=len(parts[2].payload['works']) if effect.payload['state']=='completed' else 0)


def _run(service,port,ref,event):
    # One bounded refresh across an entire interrupted application. Never
    # retry an unknown storage/OS outcome or a failed required check.
    budget = [True]
    try:
        return _continue(service,port,ref,event,budget)
    except RecordError as error:
        if error.code != 'group-inputs-moving' or not budget[0]:
            raise
        original=service._object(ref)
        saved=service.store.head(gr.application_key(original.payload['application']))
        require(saved is not None and link(service._object(saved),'authorization')==link(original,'authorization'),
                'group-effect-selection-changed')
        return _continue(service,port,saved,event,budget)


def _continue(service,port,ref,event,budget):
    effect,auth,review,parts=_parts(service,ref,service.store.load)
    def check():
        view=ValidationView(service.store.root(),service.store.load)
        _live(service,view,effect,auth,parts); _states(service,port,effect,parts)
    _live(service,ValidationView(service.store.root(),service.store.load),effect,auth,parts)
    verified_states(port,_manifest(service,effect),parts,effect,service.store.load)
    before=refresh.inputs(service,parts,pending=True)
    if before!=parts[4]:
        budget[0]=False
        effect,parts=refresh.refresh_pending(service,port,effect,auth,review,parts,before,event)
        check()
    previous=link(effect,'progress')
    last=service._object(previous).payload['index'] if previous else -1
    attempt='group-'+uuid4().hex
    for i in range(len(parts[6])):
        if i<=last:
            require(port.state(_manifest(service,effect),i)=='post','group-progress-state-changed'); continue
        try: port.apply_one(_manifest(service,effect),i,before_effect=check,event=event)
        except OSError: raise RecordError('effect-outcome-unknown') from None
        progress=record('worker.progress',dict(application=effect.payload['application'],index=i,stage='verified'),{'previous':('provenance',link(effect,'progress'))})
        pair,mapping=_next(effect,'pending',parts[2].payload['works'],progress[0])
        _publish(service,attempt+'-p'+str(i),port,effect,auth,review,parts,pair,objects=[progress,*mapping])
        effect=service._object(pair[0]); event('progress-published')
    try:
        for i in range(len(parts[6])): port.sync(_manifest(service,effect),i)
    except OSError: raise RecordError('effect-outcome-unknown') from None
    require(all(s=='post' for s in _states(service,port,effect,parts)),'group-terminal-state-mismatch')
    event('before-completion')
    objects=[]; heads={}
    for h,plan,result in parts[-1]:
        decision=record('work.decision',dict(work=plan.payload['work'],workspace=plan.payload['workspace'],action='accept',statement=auth.payload['statement']),
            dict(result=('decision',result.ref),authorization=('decision',auth.ref)),version=auth.ref.version+1)
        head=service.work._head_record(plan.ref,plan.payload,'completed',approval=link(h,'approval'),result=result.ref,decision=decision[0],previous=h.ref)
        objects.extend([decision,head]); heads[plan.payload['work']]=head[0]
    pair,mapping=_next(effect,'completed',parts[2].payload['works'],completed=tuple(heads[w] for w in parts[2].payload['works'])); objects.extend(mapping)
    _publish(service,attempt+'-complete',port,effect,auth,review,parts,pair,objects=objects,heads=heads)
    event('completed')
    return _outcome(service._object(pair[0]),parts)


def execute(service,*,operation,group,application,request,receipt,statement,actor='owner',event=lambda stage:None):
    _token(operation); _token(application); _token(request); text(statement); text(actor,256)
    require(application.startswith('group-'),'group-application-prefix-required')
    saved=service.store.head(request_key(request))
    selection=saved or service._selected(group).ref
    plan=gr.plan_for(selection,service.store.load)
    gr.require_plan_host(plan)
    def require_new_application():
        require(plan.ref.version != gr.WINDOWS_ARM64_GROUP_VERSION or service.windows_runner is not None,
                'group-windows-arm64-unavailable')
    if saved is None:
        require_new_application()
    port=service._port(version=plan.ref.version)
    with port.exclusion():
        saved=service.store.head(request_key(request))
        if saved:
            effect,auth,review,parts=_parts(service,saved,service.store.load)
            require(parts[2].ref==plan.ref,'group-record-version-mismatch')
            require(parts[2].payload['group']==group and auth.payload['request_digest']==gr.request_digest(link(auth,"review"),receipt,request,actor,statement,application), 'group-request-mismatch')
            if effect.payload['state']=='completed': return _outcome(effect,parts)
            require(effect.payload['state']=='pending','group-request-cancelled')
            return _run(service,port,effect.ref,event)
        require_new_application()
        selected=service._selected(group)
        require(gr.plan_for(selected.ref,service.store.load).ref==plan.ref,'group-record-version-mismatch')
        require(selected.ref.kind=='group.review','group-tested-review-required')
        gr.require_checks(selected,service.store.load)
        require(receipt==service._receipt('accept',group,selected.ref),'group-stale-receipt')
        require(service.store.head(gr.application_key(application)) is None and service.store.head('application:'+application) is None,'group-application-already-exists')
        candidate=service._object(link(selected,'candidate'))
        view=ValidationView(service.store.root(),service.store.load); guard(view)
        parts=service._live_candidate(candidate,view,source_files=True)
        service._prepared(parts[2],view)
        if refresh.inputs(service,parts)!=parts[4]:
            # The old answer may authorize a fresh check, never a new decision.
            value=service._checked(operation,group,selected,port)
            return dict(value,rechecked=True)
        auth=record('group.authorization',dict(application=application,request=request,request_digest=gr.request_digest(selected.ref,receipt,request,actor,statement,application),receipt=receipt,actor=actor,statement=statement),{'review':('decision',selected.ref)},version=selected.ref.version)
        bodies=parts[7]
        def body(path):
            require(path in bodies,'group-post-body-required'); return body_bytes(bodies[path],service.store.load)
        try: prepared=port.prepare(application,parts[6],body)
        except RecordError as error:
            if error.code=='effect-staging-already-exists':
                raise RecordError('group-unreserved-staging-exists') from None
            raise
        event('staging-prepared')
        manifest=record('worker.manifest',prepared,{})
        member_links,mapping=gr.member_links(selected.ref.version,'completed',parts[2].payload['works'])
        pair=record('group.effect',dict(application=application,state='pending'),dict(member_links,authorization=('decision',auth[0]),manifest=('integrity',manifest[0]),progress=('integrity',None),previous=('provenance',None)),version=selected.ref.version)
        expected={gr.key(group):selected.ref,gr.application_key(application):None,request_key(request):None,PENDING:None}
        changes={k:pair[0] for k in expected}
        def validate(view):
            guard(view); service._live_candidate(candidate,view,source_files=True); service._prepared(parts[2],view)
            require(view.head('application:'+application) is None,'group-application-already-exists')
            effect,_,_,_= _parts(service,pair[0],view)
            require(all(s=='pre' for s in _states(service,port,effect,parts,load=view)),'group-initial-state-changed')
        try:
            service.store.commit_heads(operation='group-'+uuid4().hex+'-reserve',expected=expected,changes=changes,objects=[auth,manifest,*mapping,pair],validate=validate)
        except PublicationRefused as error:
            if error.code!='group-inputs-moving':
                raise
            # Never adopt unreserved staging. The next explicit decision
            # must use new request/application identifiers and new evidence.
            return dict(service._checked(operation,group,selected,port),
                        rechecked=True, fresh_application_required=True)
        event('reserved')
        return _run(service,port,pair[0],event)


def cancel(service,*,operation,group):
    selected=service._selected(group); require(selected.ref.kind=='group.effect','group-pending-effect-required')
    plan=gr.plan_for(selected.ref,service.store.load)
    gr.require_plan_host(plan)
    port=service._port(version=plan.ref.version)
    with port.exclusion():
        effect,auth,review,parts=_parts(service,selected.ref,service.store.load)
        require(effect.payload['state']=='pending','group-pending-effect-required')
        require(all(s=='pre' for s in _states(service,port,effect,parts,cancelling=True)),'worker-cancel-requires-all-pre')
        pair,mapping=_next(effect,'cancelled',parts[2].payload['works'])
        _publish(service,operation,port,effect,auth,review,parts,pair,objects=mapping,cancelling=True)
        return _outcome(service._object(pair[0]),parts)
