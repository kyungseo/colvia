"""Fixed application record schemas and observation serialization for v1."""
from dataclasses import asdict
from functools import cache
import base64,io

from .binding import _uuid
from .bodies import ingest_body
from .codec import Edge,decode_envelope,encode_envelope,require
from .connection import connection_schemas,native
from .graph import ClosurePolicy,Schema
from .observation import Policy,PolicySource
from .schemas import foundation_registry
from .storage.sqlite import _token
from .tree import logical_path

TREE_KINDS=frozenset({'tree.leaf','tree.branch'})
MAP_KINDS=frozenset({'map.leaf','map.branch'})


def text(value,limit=16384):
    require(type(value) is str and 0<len(value)<=limit and '\x00' not in value,'invalid-record-text')


def fields(payload,names):require(set(payload)==set(names)|{'links'},'invalid-typed-payload')

def one(payload,name,optional=False):
    values=payload['links'][name]
    require(type(values) is list and len(values) in ((0,1) if optional else (1,)),'invalid-record-link-count')


def identity(payload):_token(payload['work']);_uuid(payload['workspace'])


def _policy(payload):
    fields(payload,{'sources','config','tool'})
    require(type(payload['sources']) is list and len(payload['sources'])<=100000,'invalid-policy-record')
    require(payload['links']['sources']==list(range(len(payload['sources']))),'invalid-policy-record')
    for item in payload['sources']:
        require(type(item) is dict and set(item)=={'origin','sha256','size'},'invalid-policy-record')
        text(item['origin'],32768)
        require(type(item['size']) is int and 0<=item['size']<=4*1024*1024 and
                type(item['sha256']) is str and len(item['sha256'])==64 and all(c in '0123456789abcdef' for c in item['sha256']),
                'invalid-policy-record')
    require(type(payload['config']) is list and all(type(pair) is list and len(pair)==2 and
                all(type(x) is str for x in pair) for pair in payload['config']),'invalid-policy-record')
    text(payload['tool'],1024)


def _observation(payload):
    fields(payload,{'root','kind','common','gitdir','containers','nested','opaque'})
    native(payload['root']);require(payload['kind'] in ('git','plain'),'invalid-observation-kind')
    for name in ('common','gitdir'):
        require((payload[name] is None)==(payload['kind']=='plain'),'invalid-observation-topology')
        if payload[name] is not None:native(payload[name])
    for field in ('containers','nested'):
        require(type(payload[field]) is list and all(type(p) is str for p in payload[field]) and payload[field]==sorted(set(payload[field])),'invalid-structural-record')
        for path in payload[field]:require(logical_path(path)==path,'invalid-structural-record')
    require(type(payload['opaque']) is list and all(type(item) is list and len(item)==2 and type(item[0]) is str and type(item[1]) is list for item in payload['opaque']),'invalid-opaque-record')
    for name in ('tree','policy','workspace'):one(payload,name)


def _observation_v1(payload):
    from .binding import persistent
    _observation(payload)
    require(not any(persistent(native(payload[k])) for k in ('root','common','gitdir') if payload[k] is not None),
            'connection-identity-required')


def observation_identity(obj):
    return link(obj,'identity') if obj.ref.version in (2,4,6,8,10) else None


def _observation_v2(payload):
    _observation({**payload,'links':{k:v for k,v in payload['links'].items() if k!='identity'}})
    one(payload,'identity')


def _changing(payload, validate):
    paths=payload.get('changing')
    require(type(paths) is list and 0<len(paths)<=1000000 and
            all(type(p) is str and logical_path(p)==p for p in paths)
            and paths==sorted(set(paths)), 'invalid-observation')
    validate({k:v for k,v in payload.items() if k!='changing'})


def _changing_v1(payload):
    _changing(payload,_observation_v1)


def _changing_v2(payload):
    _changing(payload,_observation_v2)


def _identified(payload, validate):
    import re
    field = 'source_ids' if 'source_ids' in payload else 'target_ids'
    proof = payload.get(field)
    require(type(proof) is dict and 0 < len(proof) <= 1000000 and all(
            type(p) is str and logical_path(p) == p and type(token) is str and
            re.fullmatch('[0-9a-f]{64}', token) for p,token in proof.items()), 'invalid-observation')
    rest = {k:v for k,v in payload.items() if k != field}
    if 'changing' in rest:
        _changing(rest, validate)
    else:
        validate(rest)
    if field == 'source_ids':
        require(sorted(proof) == rest.get('changing'), 'invalid-observation')


def _identified_v1(payload):
    _identified(payload, _observation_v1)


def _identified_v2(payload):
    _identified(payload, _observation_v2)


def _tracked(payload,validate):
    require(0 < len(payload['links']['files']) <= 128 and 'target_ids' not in payload,
            'invalid-observation')
    if 'source_ids' in payload:
        _identified(payload,validate)
    else:
        validate(payload)


def _tracked_v1(payload):
    _tracked(payload,_observation_v1)


def _tracked_v2(payload):
    _tracked(payload,_observation_v2)


def _complete(payload, validate):
    # v9/v10 cover both sides, even when the inventory is empty.
    require(len(payload['links']['files']) <= 128, 'invalid-observation')
    if 'changing' in payload:
        _changing(payload, validate)
    else:
        validate(payload)


def _complete_v1(payload):
    _complete(payload, _observation_v1)


def _complete_v2(payload):
    _complete(payload, _observation_v2)


def _observation_identity_content(ref,load):
    from .connection_identity import evidence,ROLES
    obj=decode_envelope(ref,load(ref))
    {2:_observation_v2, 4:_changing_v2, 6:_identified_v2, 8:_tracked_v2, 10:_complete_v2}[ref.version](obj.payload)
    _,workspace,binding,_,_,locations=evidence(observation_identity(obj),load)
    require(workspace==link(obj,'workspace') and obj.payload['kind']==binding.kind and
            all(obj.payload[k]==(asdict(locations[k]) if locations[k] is not None else None) for k in ROLES),
            'observation-identity-mismatch')


def _plan(payload):
    fields(payload,{'work','workspace','title','goal','scope','checks','excludes'})
    identity(payload);text(payload['title'],256);text(payload['goal'])
    require(type(payload['scope']) is list and 0<len(payload['scope'])<=100000 and
            payload['scope']==sorted(set(payload['scope'])),'invalid-scope')
    for path in payload['scope']:require(logical_path(path)==path,'invalid-scope-path')
    for key in ('checks','excludes'):
        require(type(payload[key]) is list and len(payload[key])<=100,'invalid-plan-criteria')
        for item in payload[key]:text(item,2048)
    require(payload['checks'] and len(set(payload['checks']))==len(payload['checks']),'invalid-plan-criteria')
    for name in ('baseline','before'):one(payload,name)


def _plan_impact(payload):
    digest = payload.get('managed_guides')
    require(type(digest) is str and len(digest)==64 and
            all(c in '0123456789abcdef' for c in digest), 'invalid-typed-payload')
    original = {k:v for k,v in payload.items() if k != 'managed_guides'}
    (_plan_git if 'git_basis' in original else _plan)(original)


def _plan_settings(payload):
    from .configuration_evidence import validate
    validate(payload.get('settings_evidence'))
    original = {k:v for k,v in payload.items() if k != 'settings_evidence'}
    (_plan_git if 'git_basis' in original else _plan)(original)


def _plan_git(payload):
    _plan({k:v for k,v in payload.items() if k not in ('git_origin','git_basis')})
    origin = payload.get('git_origin')
    require('git_origin' in payload and (origin is None or type(origin) is str and len(origin) == 64 and
            all(c in '0123456789abcdef' for c in origin)), 'invalid-git-basis')
    digest = payload.get('git_basis')
    require(type(digest) is str and len(digest) == 64 and
            all(c in '0123456789abcdef' for c in digest), 'invalid-git-basis')


def _submission_excluded(payload):
    _submission({k:v for k,v in payload.items() if k != 'outside_count'})
    require(type(payload.get('outside_count')) is int and payload['outside_count'] >= 0,
            'invalid-excluded-count')


def _approval(payload):
    fields(payload,{'work','workspace','statement'});identity(payload);text(payload['statement']);one(payload,'plan')


def submission_input(summary,checks):
    """Validate caller input before a submission can stage body bytes."""
    text(summary)
    require(type(checks) is list and len(checks)<=100,'invalid-check-report')
    for item in checks:
        require(type(item) is dict and set(item)=={'name','status','detail'} and
                item['status'] in ('passed','failed','unavailable'),'invalid-check-report')
        text(item['name'],2048);text(item['detail'],4096)


def _submission(payload):
    fields(payload,{'work','workspace','revision','summary','checks','changed'})
    identity(payload);text(payload['summary'])
    require(type(payload['revision']) is int and payload['revision']>0,'invalid-result-revision')
    require(type(payload['changed']) is list and payload['changed']==sorted(set(payload['changed'])),'invalid-changed-paths')
    for path in payload['changed']:require(logical_path(path)==path,'invalid-changed-paths')
    submission_input(payload['summary'],payload['checks'])
    for name in ('plan','approval','observation','after'):one(payload,name)
    one(payload,'previous',True)


def _submission_v2(payload):
    _submission(payload);one(payload,"attribution")


def _submission_content(ref,load):
    from .work import WorkService
    service=WorkService(None,None);result=service._object(ref,load)
    service._validate_result(service._object(link(result,"plan"),load),result,load)


def _decision(payload):
    fields(payload,{'work','workspace','action','statement'});identity(payload);text(payload['statement'])
    require(payload['action'] in ('accept','request-changes'),'invalid-work-decision');one(payload,'result');one(payload,'authorization',True)


def _head(payload):
    fields(payload,{'work','workspace','title','phase','archived'})
    identity(payload);text(payload['title'],256)
    require(payload['phase'] in ('planned','approved','active','review','completed') and type(payload['archived']) is bool,'invalid-work-state')
    one(payload,'plan')
    for name in ('approval','result','decision','previous','context'):one(payload,name,True)
    require(bool(payload['links']['approval'])==(payload['phase']!='planned'),'work-approval-state-mismatch')
    if payload['phase'] in ('review','completed'):require(payload['links']['result'],'work-result-required')
    if payload['phase']=='completed':require(payload['links']['decision'],'work-decision-required')
    if payload['phase'] in ('planned','approved'):require(not payload['links']['result'] and not payload['links']['decision'],'unexpected-work-result')
    if payload['phase']=='review':require(not payload['links']['decision'],'unexpected-work-decision')
    if payload['phase']=='active':require(bool(payload['links']['result'])==bool(payload['links']['decision']),'rework-decision-required')
    require(not payload['archived'] or payload['phase']=='completed','archive-completed-work-only')


@cache
def application_registry():
    from .scope_addition import schema as scope_schema, rework_schema, validate_active_link
    from .progress import schema as progress_schema
    from .planning import planning_schemas
    from .composition import schemas as composition_schemas
    from .group_records import schemas as group_schemas, validate_decision as group_decision, pinned_decision_version
    from .managed_records import schemas as managed_schemas
    from .scoped_git_records import schemas as scoped_git_schemas
    from .worker_records import schemas as worker_schemas
    from .execution.records import schemas as execution_schemas
    from .delivery.records import schemas as delivery_schemas
    from .configuration import schemas as configuration_schemas
    from .lifecycle import schemas as lifecycle_schemas
    from .git_integration import schemas as git_schemas
    from .work_lifecycle import schema as lifecycle_head_schema
    head_schema = Schema('work.head',1,{'plan':'decision','approval':'decision','result':'decision','decision':'decision','previous':'provenance','context':'decision'},_head,
               {'plan':frozenset({'work.plan'}),'approval':frozenset({'work.approval'}),'result':frozenset({'work.submission'}),'decision':frozenset({'work.decision'}),'previous':frozenset({'work.head'}),'context':frozenset({'composition.binding','composition.membership'})}, content=validate_active_link)
    from .outside_observation import page_schema
    return foundation_registry([page_schema(),rework_schema(),scope_schema(),progress_schema(),*git_schemas(),*lifecycle_schemas(),*configuration_schemas(),*delivery_schemas(),*connection_schemas(),*planning_schemas(),*composition_schemas(),*worker_schemas(),*managed_schemas(),*scoped_git_schemas(),*group_schemas(),*execution_schemas(),
        Schema('observation.policy',1,{'sources':'integrity'},_policy,{'sources':frozenset({'body.complete'})}),
        Schema('observation.snapshot',1,{'tree':'integrity','policy':'integrity','workspace':'decision'},_observation_v1,
               {'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),'workspace':frozenset({'workspace.registration'})}),
        Schema('observation.snapshot',2,{'tree':'integrity','policy':'integrity','workspace':'decision','identity':'decision'},
               _observation_v2,{'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),
                'workspace':frozenset({'workspace.registration'}),'identity':frozenset({'connection.identity'})},
               content=_observation_identity_content),
        Schema('observation.snapshot',3,{'tree':'integrity','policy':'integrity','workspace':'decision'},_changing_v1,
               {'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),'workspace':frozenset({'workspace.registration'})}),
        Schema('observation.snapshot',4,{'tree':'integrity','policy':'integrity','workspace':'decision','identity':'decision'},
               _changing_v2,{'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),
                'workspace':frozenset({'workspace.registration'}),'identity':frozenset({'connection.identity'})},
               content=_observation_identity_content),
        Schema('observation.snapshot',5,{'tree':'integrity','policy':'integrity','workspace':'decision'},_identified_v1,
               {'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),'workspace':frozenset({'workspace.registration'})}),
        Schema('observation.snapshot',6,{'tree':'integrity','policy':'integrity','workspace':'decision','identity':'decision'},
               _identified_v2,{'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),
                'workspace':frozenset({'workspace.registration'}),'identity':frozenset({'connection.identity'})},
               content=_observation_identity_content),
        Schema('observation.snapshot',7,{'tree':'integrity','policy':'integrity','workspace':'decision','files':'integrity'},
               _tracked_v1,{'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),
               'workspace':frozenset({'workspace.registration'}),'files':frozenset({'observation.files'})}),
        Schema('observation.snapshot',8,{'tree':'integrity','policy':'integrity','workspace':'decision','files':'integrity','identity':'decision'},
               _tracked_v2,{'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),
               'workspace':frozenset({'workspace.registration'}),'files':frozenset({'observation.files'}),
               'identity':frozenset({'connection.identity'})}, content=_observation_identity_content),
        Schema('observation.snapshot',9,{'tree':'integrity','policy':'integrity','workspace':'decision','files':'integrity'},
               _complete_v1,{'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),
               'workspace':frozenset({'workspace.registration'}),'files':frozenset({'observation.files'})}),
        Schema('observation.snapshot',10,{'tree':'integrity','policy':'integrity','workspace':'decision','files':'integrity','identity':'decision'},
               _complete_v2,{'tree':TREE_KINDS,'policy':frozenset({'observation.policy'}),
               'workspace':frozenset({'workspace.registration'}),'files':frozenset({'observation.files'}),
               'identity':frozenset({'connection.identity'})}, content=_observation_identity_content),
        Schema('work.plan',1,{'baseline':'integrity','before':'integrity'},_plan,
               {'baseline':frozenset({'observation.snapshot'}),'before':MAP_KINDS}),
        Schema('work.plan',2,{'baseline':'integrity','before':'integrity'},_plan_git,
               {'baseline':frozenset({'observation.snapshot'}),'before':MAP_KINDS}),
        Schema('work.plan',3,{'baseline':'integrity','before':'integrity'},_plan_settings,
               {'baseline':frozenset({'observation.snapshot'}),'before':MAP_KINDS}),
        Schema('work.plan',4,{'baseline':'integrity','before':'integrity'},_plan_impact,
               {'baseline':frozenset({'observation.snapshot'}),'before':MAP_KINDS}),
        Schema('work.approval',1,{'plan':'decision'},_approval,{'plan':frozenset({'work.plan'})}),
        Schema('work.submission',1,{'plan':'decision','approval':'decision','observation':'integrity','after':'integrity','previous':'provenance'},_submission,
               {'plan':frozenset({'work.plan'}),'approval':frozenset({'work.approval'}),'observation':frozenset({'observation.snapshot'}),'after':MAP_KINDS,'previous':frozenset({'work.submission'})},
               local=lambda obj:require(link(obj,'previous') is None or link(obj,'previous').version in (1,3),'attribution-protection-removed')),
        Schema('work.submission',3,{'plan':'decision','approval':'decision','observation':'integrity','after':'integrity','previous':'provenance'},_submission_excluded,
               {'plan':frozenset({'work.plan'}),'approval':frozenset({'work.approval'}),'observation':frozenset({'observation.snapshot'}),'after':MAP_KINDS,'previous':frozenset({'work.submission'})},
               content=_submission_content,local=lambda obj:require(link(obj,'previous') is None or link(obj,'previous').version in (1,3),'attribution-protection-removed')),
        Schema('work.submission',2,{'plan':'decision','approval':'decision','observation':'integrity','after':'integrity','previous':'provenance','attribution':'decision'},_submission_v2,
               {'plan':frozenset({'work.plan'}),'approval':frozenset({'work.approval'}),'observation':frozenset({'observation.snapshot'}),'after':MAP_KINDS,'previous':frozenset({'work.submission'}),'attribution':MAP_KINDS},content=_submission_content),
        Schema('work.decision',1,{'result':'decision','authorization':'decision'},_decision,{'result':frozenset({'work.submission'}),'authorization':frozenset({'worker.authorization'})}),
        Schema('work.decision',2,{'result':'decision','authorization':'decision'},_decision,{'result':frozenset({'work.submission'}),'authorization':frozenset({'group.authorization'})},local=pinned_decision_version,content=group_decision),
        Schema('work.decision',3,{'result':'decision','authorization':'decision'},_decision,{'result':frozenset({'work.submission'}),'authorization':frozenset({'group.authorization'})},local=pinned_decision_version,content=group_decision),
        Schema('work.decision',4,{'result':'decision','authorization':'decision'},_decision,{'result':frozenset({'work.submission'}),'authorization':frozenset({'group.authorization'})},local=pinned_decision_version,content=group_decision),
        Schema('work.decision',5,{'result':'decision','authorization':'decision'},_decision,{'result':frozenset({'work.submission'}),'authorization':frozenset({'group.authorization'})},local=pinned_decision_version,content=group_decision),
        head_schema, lifecycle_head_schema(head_schema),
    ])


def operation_closure(registry):
    return ClosurePolicy({key:frozenset(name for name,role in schema.fields.items() if role in ('decision','integrity'))
                          for key,schema in registry._schemas.items()})


def link(obj,name):
    indices=obj.payload['links'][name]
    return obj.edges[indices[0]].ref if indices else None


def record(kind,payload,links,*,version=1):
    edges=[];indices={}
    for name,(role,ref) in links.items():
        if kind == 'observation.snapshot' and name == 'files':
            indices[name] = list(range(len(edges),len(edges)+len(ref)))
            edges.extend(Edge(role,item) for item in ref)
            continue
        indices[name]=[] if ref is None else [len(edges)]
        if ref is not None:edges.append(Edge(role,ref))
    return encode_envelope(kind,version,{**payload,'links':indices},tuple(edges))


def encode_observation(observed,workspace_ref,store,import_id,*,tree=None,evidence=None,pages=(),complete=False):
    from .tree import build_tree
    if tree is None:
        tree=build_tree(observed.snapshot.entries)
    objects=list(tree.objects);sources=[];edges=[]
    for source in observed.policy.sources:
        ref,raw=ingest_body(io.BytesIO(source.raw),store,import_id,expected_size=len(source.raw),expected_sha256=source.digest)
        objects.append((ref,raw));edges.append(Edge('integrity',ref))
        sources.append(dict(origin=source.origin,sha256=source.digest,size=len(source.raw)))
    pref,praw=encode_envelope('observation.policy',1,dict(sources=sources,config=[list(p) for p in observed.policy.config],
        tool=observed.policy.tool,links={'sources':list(range(len(edges)))}),tuple(edges));objects.append((pref,praw))
    from .binding import persistent
    from .connection import Connections
    top=observed.topology
    links={'tree':('integrity',tree.root),'policy':('integrity',pref),'workspace':('decision',workspace_ref)}
    anchor=Connections(store).identity(workspace_ref)
    if (anchor is not None and anchor.version == 2) or any(persistent(v) for v in (top.root,top.common,top.gitdir)):
        require(anchor is not None,'connection-identity-required')
        links['identity']=('decision',anchor)
    changing = observed.snapshot.changing
    extra = {'changing':list(changing)} if changing else {}
    if evidence:
        extra.update(evidence)
    if complete or pages:
        start = len(objects)
        for page in pages:
            objects.append(record('observation.files',dict(ids=base64.b64encode(page).decode()),{}))
        links['files'] = ('integrity',[ref for ref,_ in objects[start:]])
    ref,raw=record('observation.snapshot',dict(**extra,root=asdict(top.root),kind=top.kind,
        common=asdict(top.common) if top.common else None,gitdir=asdict(top.gitdir) if top.gitdir else None,
        containers=sorted(observed.structural.containers),nested=sorted(observed.structural.nested),opaque=[[p,list(value)] for p,value in observed.opaque]),
        links,version=(2 if 'identity' in links else 1)+(8 if complete else 6 if pages else 4 if evidence else 2 if changing else 0))
    objects.append((ref,raw));return ref,objects


def decode_policy(ref,load,*,observed=None):
    from .bodies import body_bytes, descriptor
    obj=application_registry().inspect(ref,load(ref),required=True)
    current = {source.origin: source.raw for source in observed.sources} if observed is not None else {}
    sources=[]
    for meta,edge in zip(obj.payload['sources'],obj.edges):
        source = None
        if meta['origin'] in current:
            # Start already read and verified the live policy. Matching its
            # complete historical prefix needs no retained chunk bytes.
            candidate = PolicySource(meta['origin'],current[meta['origin']][:meta['size']])
            if len(candidate.raw)==meta['size'] and candidate.digest==meta['sha256']:
                described = descriptor(edge.ref,load(edge.ref))
                require(described.payload['size']==meta['size'] and
                        described.payload['sha256']==meta['sha256'],'policy-body-mismatch')
                source = candidate
        if source is None:
            raw=b''.join(body_bytes(edge.ref,load));source=PolicySource(meta['origin'],raw)
            require(len(raw)==meta['size'] and source.digest==meta['sha256'],'policy-body-mismatch')
        sources.append(source)
    return Policy(tuple(sources),tuple(tuple(p) for p in obj.payload['config']),obj.payload['tool'])


def check_previous_submission(result, older, approval):
    require(older.ref.kind == 'work.submission' and link(result, 'previous') == older.ref
            and all(older.payload[k] == result.payload[k] for k in ('work', 'workspace'))
            and older.payload['revision'] + 1 == result.payload['revision'], 'submission-sequence-mismatch')
    require(approval.ref == link(result, 'approval') and link(approval, 'plan') == link(result, 'plan'),
            'approval-plan-mismatch')
    if link(older, 'plan') != link(result, 'plan') or link(older, 'approval') != approval.ref:
        require(approval.ref.version == 3 and link(approval, 'submission') == older.ref
                and link(approval, 'submitted_plan') == link(older, 'plan'), 'rework-scope-binding')


def head_summary(ref,load):
    """Check selected record relationships without traversing body/history graphs."""
    registry=application_registry()
    def get(value,kind):
        obj=registry.inspect(value,load(value),required=True)
        require(obj is not None and value.kind==kind,'wrong-record-kind');return obj
    head=get(ref,'work.head');plan=get(link(head,'plan'),'work.plan')
    def common(obj):
        require(all(obj.payload[k]==head.payload[k] for k in ('work','workspace')),'work-reference-mismatch')
    common(plan);require(head.payload['title']==plan.payload['title'],'work-title-mismatch')
    approval=link(head,'approval')
    if approval is not None:
        obj=get(approval,'work.approval');common(obj)
        require(link(obj,'plan')==plan.ref,'approval-plan-mismatch')
    phase = head.payload['phase']
    revising = phase == 'active' or (phase in ('paused', 'discarded') and head.payload.get('origin') == 'active')
    if approval is not None and approval.version == 3:
        require(link(head, 'result') is not None and phase != 'approved', 'rework-scope-binding')
    result=None;decision=None
    if link(head,'result') is not None:
        result=get(link(head,'result'),'work.submission');common(result)
        if link(result,'plan')!=plan.ref or link(result,'approval')!=approval:
            require(approval is not None and approval.version == 3
                    and revising
                    and link(obj,'submission')==result.ref and link(obj,'decision')==link(head,'decision')
                    and link(obj,'submitted_plan')==link(result,'plan'),'submission-approval-mismatch')
            old_approval = get(link(result, 'approval'), 'work.approval')
            common(old_approval)
            require(link(old_approval, 'plan') == link(result, 'plan'), 'submission-approval-mismatch')
    if link(head,'decision') is not None:
        decision=get(link(head,'decision'),'work.decision');common(decision)
        require(result is not None and link(decision,'result')==result.ref,'decision-result-mismatch')
        if head.payload['phase']=='completed':require(decision.payload['action']=='accept','acceptance-required')
        elif revising:require(decision.payload['action']=='request-changes','rework-decision-required')
    return head,plan,result,decision
