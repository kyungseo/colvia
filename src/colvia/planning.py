"""Candidates and follow-up choices share the authority without starting work."""
from .codec import decode_envelope,require
from .graph import Schema,validate_closure
from .maps import scan_map
from .records import fields,text,one,record,link,application_registry,operation_closure,head_summary
from .storage.sqlite import _token
from .scoped_git_records import WORK_HEAD_KINDS, read_work_chain, select_work_head, PSEUDONYM_PLANS


def _candidate(p):
    fields(p,{'candidate','title','reason','state','work'})
    _token(p['candidate']);text(p['title'],256);text(p['reason'])
    require(p['state'] in ('open','dismissed'),'invalid-candidate-state')
    require((p['work'] is None)==(not p['links']['work']),'candidate-work-mismatch')
    if p['work'] is not None:_token(p['work'])
    one(p,'work',True);one(p,'previous',True)


def _followup(p):
    fields(p,{'work','choice','target','statement'});_token(p['work']);text(p['statement'])
    require(p['choice'] in ('candidate','work','none','undecided'),'invalid-followup-choice')
    require((p['target'] is None)==(p['choice'] in ('none','undecided')),'invalid-followup-target')
    if p['target'] is not None:_token(p['target'])
    one(p,'source');one(p,'target',True);one(p,'previous',True)
    require(bool(p['links']['target'])==(p['target'] is not None),'followup-link-mismatch')


def _handoff(p):
    from .records import identity
    fields(p,{'work','workspace','message'})
    identity(p)
    text(p['message'],2048)
    require(p['message'].strip() and p['message'].isprintable(),'invalid-progress-text')
    one(p,'active')
    one(p,'previous',True)


def _protected_edge(obj):
    require(any(link(obj,key) and link(obj,key).kind.startswith('scoped-git.')
                for key in obj.payload['links'] if key!='previous'),'protected-link-required')


def planning_schemas():
    from dataclasses import replace
    from .candidate_priority import schema as priority_schema
    from .work_dependencies import schema as dependency_schema
    schemas = [priority_schema(), dependency_schema(), Schema('planning.candidate',1,{'work':'provenance','previous':'provenance'},_candidate,
                   {'work':frozenset({'work.plan'}),'previous':frozenset({'planning.candidate'})}),
            Schema('planning.followup',1,{'source':'provenance','target':'provenance','previous':'provenance'},_followup,
                   {'source':frozenset({'work.head'}),'target':frozenset({'work.head','planning.candidate'}),'previous':frozenset({'planning.followup'})})]


    candidate,followup=schemas[-2:]
    return schemas+[
        replace(candidate,version=2,local=_protected_edge,
                targets=dict(candidate.targets,work=frozenset({'scoped-git.plan'}))),
        replace(followup,version=2,local=_protected_edge,
                targets=dict(followup.targets,source=followup.targets['source'] | WORK_HEAD_KINDS,
                             target=followup.targets['target'] | WORK_HEAD_KINDS)),
        Schema('planning.handoff',1,{'active':'provenance','previous':'provenance'},_handoff,
               {'active':WORK_HEAD_KINDS,'previous':frozenset({'planning.handoff'})},
               content=validate_handoff)]


def _selected(head,work):
    _token(work)
    return select_work_head(head,work)[1]


def _protected_context(work,active,load):
    from .project_status import read_scoped_work,_scoped_fields
    _token(work)
    require(active is not None and active.kind in WORK_HEAD_KINDS,'protected-work-required')
    chain=read_scoped_work(work,active,load)
    require(chain['plan'].ref.version not in PSEUDONYM_PLANS,'handoff-private-work')
    return _scoped_fields(work,chain,load)['workspace'],chain['plan'].ref


def validate_handoff(ref,load):
    registry=application_registry()
    require(ref.kind=='planning.handoff','progress-work-mismatch')
    obj=registry.inspect(ref,load(ref),required=True)
    work=obj.payload['work']
    workspace,plan=_protected_context(work,link(obj,'active'),load)
    require(obj.payload['workspace']==workspace,'wrong-workspace')
    if previous:=link(obj,'previous'):
        prior=registry.inspect(previous,load(previous),required=True)
        require(prior.payload['work']==work and prior.payload['workspace']==workspace and
                _protected_context(work,link(prior,'active'),load)[1]==plan,'progress-work-mismatch')
    return obj,plan


def handoff(service,work,*,operation=None,message=None,receipt=None):
    """A requested note is neither a snapshot of files nor an authority transition."""
    from .credentials import inspect_chunks
    from .effects import guard
    store=service.store
    root=store.root().ref
    active=_selected(store.head,work)
    workspace,plan=_protected_context(work,active,store.load)
    require(workspace==service.workspace.workspace,'wrong-workspace')
    key='handoff:'+work
    prior=store.head(key)
    result=dict(kind='protected-handoff',work=work,message=None,current=False)
    if prior:
        obj,pinned=validate_handoff(prior,store.load)
        require(pinned==plan and obj.payload['work']==work,'progress-work-mismatch')
        result.update(message=obj.payload['message'],current=link(obj,'active')==active)
    expected=service._receipt('handoff:'+(prior.sha256 if prior else 'first'),work,active)
    require(store.root().ref==root,'handoff-changed')
    if message is None:
        require(receipt is None,'invalid-progress-text')
        return dict(result,receipt=expected,
                    first_project_note='schema:planning.handoff:1' not in store.requirements()['read'])
    require(receipt==expected,'handoff-changed')
    ref,raw=record('planning.handoff',dict(work=work,workspace=workspace,message=message),
                   {'active':('provenance',active),'previous':('provenance',prior)})
    application_registry().inspect(ref,raw,required=True)
    inspect_chunks([message.encode()],'handoff')
    def validate(load):
        guard(load)
        require(_selected(load.head,work)==active,'handoff-changed')
        validate_handoff(ref,load)
    store.commit_heads(operation=operation,expected={key:prior},changes={key:ref},
                       objects=[(ref,raw)],validate=validate)
    return dict(kind='protected-handoff',work=work,saved=True)


def candidate_key(candidate):_token(candidate);return 'candidate:'+candidate

def followup_key(work):_token(work);return 'followup:'+work


def page_heads(store, prefix, *, limit=20, cursor=None, mode='all'):
    require(type(limit) is int and 1 <= limit <= 100, 'invalid-page-limit')
    require(mode in ('all','archived','current'), 'invalid-list-mode')
    root = store.root()
    offset = 0
    if cursor is not None:
        expected = {'root','offset'} if mode == 'all' else {'root','offset','mode'}
        require(isinstance(cursor, dict) and set(cursor) == expected
                and cursor.get('mode','all') == mode and cursor['root'] == root.ref.as_dict()
                and type(cursor['offset']) is int and 0 <= cursor['offset'] <= 1_000_000,
                'list-changed-or-invalid-cursor')
        offset = cursor['offset']
    values = []
    next_cursor = None
    registry = application_registry() if mode != 'all' else None
    entries = ((key,ref) for key,ref in scan_map(root.heads,store.load) if key.startswith(prefix))
    for index, (key,ref) in enumerate(entries):
        if index < offset:
            continue
        if registry is not None:
            require(ref.kind == 'work.head','wrong-work-head')
            head = registry.inspect(ref,store.load(ref),required=True)
            archived = head.payload['archived']
            if mode == 'archived' and not archived:
                continue
            if mode == 'current' and (archived or head.payload['phase']=='discarded'):
                continue
        if len(values) == limit:
            next_cursor = dict(root=root.ref.as_dict(),offset=index)
            if mode != 'all':
                next_cursor['mode'] = mode
            break
        values.append((key,ref))
    require(store.root().ref == root.ref,'list-changed')
    return values,next_cursor


class Planning:
    def __init__(self,store):self.store=store

    def _obj(self,ref):
        registry=application_registry();obj=registry.inspect(ref,self.store.load(ref),required=True)
        require(obj is not None,'required-record-unavailable');return obj

    def _plan_state(self,work,ref):
        if ref.kind in WORK_HEAD_KINDS:
            chain=read_work_chain(ref,work,self._obj)
            state=next(iter(chain))
            if state=='acceptance':
                require(link(chain['acceptance'],'previous')==chain['effect'].ref and
                        link(chain['effect'],'previous')==chain['submission'].ref,'linked-acceptance-unavailable')
            phase={'plan':'planned','approval':'approved','submission':'review',
                   'start':'active','session':'active','acceptance':'completed'}.get(state,state)
            return chain['plan'],phase
        require(ref.kind=='work.head','wrong-linked-work')
        head,plan,_,_=head_summary(ref,self.store.load)
        require(head.payload['work']==work,'wrong-linked-work')
        if head.payload['phase']=='completed':
            decision=self._obj(link(head,'decision'))
            require(decision.payload['action']=='accept' and link(decision,'result')==link(head,'result'),'linked-acceptance-unavailable')
        return plan,head.payload['phase']

    def save_candidate(self,*,operation,candidate,title,reason,state='open',work=None,expected=None):
        key=candidate_key(candidate);current=self.store.head(key)
        require(current==expected,'candidate-changed')
        selected=_selected(self.store.head,work) if work is not None else None
        require(work is None or selected is not None,'linked-work-not-found')
        plan=None
        if selected is not None:
            plan=self._plan_state(work,selected)[0].ref
        ref,raw=record('planning.candidate',dict(candidate=candidate,title=title,reason=reason,state=state,work=work),
                       {'work':('provenance',plan),'previous':('provenance',current)},
                       version=2 if plan and plan.kind=='scoped-git.plan' else 1)
        def validate(load):
            from .effects import guard
            guard(load)
            registry=application_registry();registry.inspect(ref,load(ref),required=True)
            if work is not None:require(_selected(load.head,work)==selected,'linked-work-changed')
        self.store.commit_heads(operation=operation,expected={key:current},changes={key:ref},objects=[(ref,raw)],validate=validate)
        return self.candidate(candidate)

    def _work_link_state(self,work,plan):
        current=_selected(self.store.head,work)
        if current is None:return 'unavailable'
        actual,state=self._plan_state(work,current)
        return state if actual.ref==plan else 'plan-changed'

    def candidate(self,candidate,*,display=False):
        ref=self.store.head(candidate_key(candidate));require(ref is not None,'candidate-not-found')
        obj=self._obj(ref);require(obj.ref.kind=='planning.candidate' and obj.payload['candidate']==candidate,'wrong-candidate')
        work=obj.payload['work']
        result=dict(candidate=candidate,title=obj.payload['title'],reason=obj.payload['reason'],state=obj.payload['state'],linked_work=work)
        from .candidate_priority import current_event
        event = current_event(self.store, candidate, self.store.head('priority:' + candidate))
        result['priority'] = event.payload['new'] if event else 'unset'
        if work is not None:
            plan=link(obj,'work')
            result['linked_state']=self._work_link_state(work,plan)
            if display:
                selected=self._obj(plan)
                require(selected.ref.kind in ('work.plan','scoped-git.plan') and selected.payload['work']==work,'wrong-linked-work')
                result['linked_title']=selected.payload['title']
        return result

    def choose_followup(self,*,operation,work,choice,target=None,statement,expected=None):
        source=_selected(self.store.head,work);require(source is not None,'work-not-found')
        self._plan_state(work,source)
        selected=None
        if choice in ('candidate','work'):
            def target_ref(head):
                return head(candidate_key(target)) if choice=='candidate' else _selected(head,target)
            selected=target_ref(self.store.head)
            require(selected is not None,'followup-target-not-found')
            if choice=='work':
                self._plan_state(target,selected)
            else:
                require(selected.kind=='planning.candidate' and self._obj(selected).payload['candidate']==target,
                        'wrong-followup-target')
        key=followup_key(work);current=self.store.head(key);require(current==expected,'followup-changed')
        ref,raw=record('planning.followup',dict(work=work,choice=choice,target=target,statement=statement),
            {'source':('provenance',source),'target':('provenance',selected),'previous':('provenance',current)},
            version=2 if any(r and r.kind in WORK_HEAD_KINDS for r in (source,selected)) else 1)
        def validate(load):
            from .effects import guard
            guard(load)
            application_registry().inspect(ref,load(ref),required=True)
            require(_selected(load.head,work)==source,'followup-source-changed')
            if selected is not None:require(target_ref(load.head)==selected,'followup-target-changed')
        self.store.commit_heads(operation=operation,expected={key:current},changes={key:ref},objects=[(ref,raw)],validate=validate)
        return self.followup(work)

    def followup(self,work,*,display=False,source_head=None):
        ref=self.store.head(followup_key(work))
        if ref is None:return dict(work=work,choice='undecided',recorded=False,target=None)
        obj=self._obj(ref);require(obj.ref.kind=='planning.followup' and obj.payload['work']==work,'wrong-followup')
        choice,target=obj.payload['choice'],obj.payload['target']
        value=dict(work=work,choice=choice,recorded=True,target=target,statement=obj.payload['statement'])
        if not display:return value

        source,_=self._plan_state(work,link(obj,'source'))
        current=_selected(self.store.head,work)
        if current is None:
            value['source_state']='unavailable'
        elif any(self._plan_state(work,head)[0].ref!=source.ref
                 for head in {current,source_head} if head is not None and head!=link(obj,'source')):
            value['source_state']='plan-changed'

        # Resolve the selected record, never a newer relationship sharing its ID.
        if choice=='candidate':
            selected_ref=link(obj,'target')
            selected=self._obj(selected_ref)
            require(selected.ref.kind=='planning.candidate' and selected.payload['candidate']==target,'wrong-followup-target')
            current=self.store.head(candidate_key(target))
            value.update(target_title=selected.payload['title'],
                         target_state=(selected.payload['state'] if current==selected_ref else
                                       'unavailable' if current is None else 'record-changed'))
        elif choice=='work':
            plan,_=self._plan_state(target,link(obj,'target'))
            value.update(target_title=plan.payload['title'],target_state=self._work_link_state(target,plan.ref))
        return value

    def candidates(self,*,limit=20,cursor=None,display=False):
        root=self.store.root().ref
        values,next_cursor=page_heads(self.store,'candidate:',limit=limit,cursor=cursor)
        items=[self.candidate(key[len('candidate:'):],display=display) for key,ref in values]
        require(self.store.root().ref==root,'list-changed')
        value=dict(items=items,next=next_cursor)
        if not display:
            required=self.store.requirements()['read']
            value.update(first_protected_candidate='schema:planning.candidate:2' not in required,
                         first_protected_followup='schema:planning.followup:2' not in required)
        return value
