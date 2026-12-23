"""Flat, immutable attribution of submitted peer additions during ordinary rework.

Content agreement is not authorship or acceptance. Existing plans remain fixed;
only regular additions with a v1 submitted peer proof can augment comparison.
"""
from dataclasses import asdict, replace
from .codec import RecordError,require
from .maps import read_map,scan_map
from .records import check_previous_submission,link,head_summary,decode_policy,observation_identity
from .connection import Connections
from .connection_identity import contexts_match
from .tree import read_tree,canonical_entries
from .observation import changed_paths

MAX_PEERS=16
MAX_PATHS=1000
DISPLAY_LIMIT=30
CONTEXT=('root','kind','common','gitdir','containers','nested','opaque')


class PathIndex:
    """Exact and ancestor queries linear in path depth, not scope cross-products."""
    def __init__(self,paths):
        self.exact=set();self.ancestors=set()
        for path in paths:self.add(path)
    def add(self,path):
        folded=path.casefold();self.exact.add(folded);parts=folded.split('/')
        self.ancestors.update('/'.join(parts[:n]) for n in range(1,len(parts)))
    def overlaps(self,path):
        folded=path.casefold();parts=folded.split('/')
        return folded in self.ancestors or any('/'.join(parts[:n]) in self.exact for n in range(1,len(parts)+1))


def eligible_path(path):
    # Ordinary observation has no shared agent-instruction classifier. Exclude
    # hidden paths and these known entry names; never claim arbitrary semantic detection.
    names={'agents.md','agents.override.md','claude.md','claude.local.md','gemini.md'}
    return not any(p.startswith('.') or p in names for p in path.casefold().split('/'))


def attribution(result,load):
    if result is None or result.ref.version in (1,3):return {}
    require(result.ref.version==2,'unknown-required-kind')
    values=read_map(link(result,'attribution'),load,entry_limit=MAX_PATHS)
    require(0<len(values)<=MAX_PATHS and len(set(values.values()))<=MAX_PEERS,'attribution-limit')
    require(all(ref.kind=='work.submission' and ref.version==1 for ref in values.values()),'peer-attribution-nested')
    return values


class ProofMismatch(RecordError):
    def __init__(self,code,paths=()):super().__init__(code);self.paths=tuple(sorted(set(paths)))


def _result_policy(plan, baseline, policy, load, *, live=None):
    old = decode_policy(link(baseline,'policy'),load)
    if (old.tool!=policy.tool and baseline.payload['kind']=='git' and plan.payload.get('git_origin')
            and old.tool.startswith('git version ') and policy.tool.startswith('git version ')):
        if live is not None:
            live._verify_prior_git(plan, old.tool)
            require(live.workspace.git.identity==policy.tool,'managed-git-source-unverified')
        # A sealed result retains the observed tool. Acceptance independently
        # validates both recorded tools against the registered source.
        return replace(old,tool=policy.tool)
    return old


def _proof_entries(service,plan,adopted,load,baseline,entries,after_entries,registration,policy,context,anchor=None):
    """One semantic proof for sealed audit/import and current live diagnosis."""
    def check(ok,code,paths=()):
        if not ok:raise ProofMismatch(code,paths)
    check(registration==link(baseline,'workspace'),'attribution-registration-mismatch')
    check(policy==_result_policy(plan,baseline,policy,load),'attribution-policy-changed')
    check(contexts_match(context,baseline.payload,CONTEXT,load=load,workspace=registration,
                         anchors=(anchor,observation_identity(baseline))),'attribution-context-changed')
    check(0<len(adopted)<=MAX_PATHS and len(set(adopted.values()))<=MAX_PEERS,'attribution-limit')
    before={e['path']:e for e in entries};after={e['path']:e for e in after_entries}
    baseline_index=PathIndex(before);scope_index=PathIndex(plan.payload['scope'])
    groups={};adopted_index=PathIndex(())
    for path,ref in adopted.items():
        check(not adopted_index.overlaps(path),'attribution-path-overlap',[path])
        adopted_index.add(path);groups.setdefault(ref,[]).append(path)
    # No two revisions of one peer may silently advance carried attribution.
    peers={};work_ids=set()
    for ref,paths in groups.items():
        check(ref.kind=='work.submission' and ref.version==1,'peer-attribution-nested',paths)
        peer=service._object(ref,load);pp=service._object(link(peer,'plan'),load)
        check(pp.payload['work']!=plan.payload['work'] and pp.payload['work'] not in work_ids,'attribution-peer-ambiguous',paths)
        work_ids.add(pp.payload['work']);peers[ref]=(pp,peer)
    added=[]
    for ref,paths in groups.items():
        pp,peer=peers[ref]
        check(pp.payload['workspace']==plan.payload['workspace'],'attribution-workspace-mismatch',paths)
        check(not any(scope_index.overlaps(p) for p in pp.payload['scope']),'attribution-scope-overlap',paths)
        service._validate_result(pp,peer,load)
        pb,pentries=service._baseline(pp,load);po=service._object(link(peer,'observation'),load)
        check(link(pb,'workspace')==link(po,'workspace')==link(baseline,'workspace'),'attribution-registration-mismatch',paths)
        check(link(pb,'policy')==link(po,'policy')==link(baseline,'policy'),'attribution-policy-changed',paths)
        check(_peer_context(po,pb,baseline,load),'attribution-context-changed',paths)
        pbefore={e['path'] for e in pentries};pafter={e['path']:e for e in read_tree(link(po,'tree'),load)}
        mismatches=[p for p in pp.payload['scope'] if after.get(p)!=pafter.get(p)]
        check(not mismatches,'attribution-peer-scope-changed',mismatches)
        peer_scope=frozenset(pp.payload['scope']);peer_changed=frozenset(peer.payload['changed'])
        for path in paths:
            check(path not in before and path not in pbefore and path in peer_scope and path in peer_changed,'attribution-not-added',[path])
            entry=pafter.get(path)
            check(entry is not None and entry['kind']=='regular' and entry==after.get(path) and eligible_path(path),'attribution-entry-mismatch',[path])
            check(not baseline_index.overlaps(path) and not scope_index.overlaps(path),'attribution-path-overlap',[path])
            added.append(entry)
    return canonical_entries([*entries,*added])


def _peer_context(observed,peer,baseline,load):
    return all(contexts_match(item.payload,baseline.payload,CONTEXT,load=load,
                             workspace=link(baseline,'workspace'),
                             anchors=(observation_identity(item),observation_identity(baseline),
                                      observation_identity(observed))) for item in (observed,peer))


def effective_entries(service,plan,result,load):
    """Immutable proof; never consult current heads or the live filesystem."""
    baseline,entries=service._baseline(plan,load)
    if result.ref.version in (1,3):return entries
    adopted=attribution(result,load);previous=link(result,'previous')
    require(previous is not None,'attribution-rework-required');older=service._object(previous,load)
    check_previous_submission(result, older, service._object(link(result, 'approval'), load))
    carried=attribution(older,load)
    require(all(adopted.get(p)==ref for p,ref in carried.items()),'attribution-protection-removed')
    observation=service._object(link(result,'observation'),load)
    return _proof_entries(service,plan,adopted,load,baseline,entries,read_tree(link(observation,'tree'),load),
                          link(observation,'workspace'),decode_policy(link(observation,'policy'),load),observation.payload,observation_identity(observation))


def changes(before,after,scope=None):
    first={e['path']:e for e in before};second={e['path']:e for e in after}
    return [dict(path=p,change='addition' if p not in first else 'deletion' if p not in second else 'modification')
            for p in changed_paths(before,after) if scope is None or p in scope]


def bounded(items):
    return dict(items=items[:DISPLAY_LIMIT],total=len(items),omitted=max(0,len(items)-DISPLAY_LIMIT))


def boundary_guidance(issue):
    """Persist only a reason code. Render it in the current display language."""
    from .ui_language import ui_text
    if issue in ('identity','content'):
        reason = (ui_text('승인 범위 안팎에서 같은 파일이 확인됐습니다. 이동하거나 연결한 파일인지 확인하세요.',
                          'The same file appeared inside and outside the approved scope. Check for a move or a hard link.')
                  if issue == 'identity' else
                  ui_text('한쪽에서 삭제한 파일과 다른 쪽에서 바뀐 파일의 내용이 같습니다. 승인 범위를 넘어 옮긴 파일인지 확인하세요.',
                          'A deleted file matches a change across the approved boundary. Check whether the file was moved.'))
        return reason, ui_text('현재 파일을 보존하세요. 이동이 필요하면 두 경로를 포함한 계획을 승인한 뒤 다시 제출하세요.',
                               'Keep your files. If the move is intended, approve a plan covering both paths before submitting again.')
    if issue == 'structure':
        return (ui_text('링크나 폴더 변경이 작업 대상 또는 프로젝트 연결에 영향을 줄 수 있습니다.',
                        'A link or folder change may affect the approved files or project connection.'),
                ui_text('표시된 경로와 링크 대상을 확인하세요. 변경을 보존하고 기존 경로를 복원한 뒤 다시 시도하거나 새 Work로 진행하세요.',
                        'Check the path and link target. Keep your edits, then restore the original layout and retry or start a new Work.'))
    if issue == 'legacy':
        return (ui_text('이전 계획에는 삭제와 파일 이동을 구분할 기록이 부족합니다.',
                        'This older plan lacks the evidence needed to distinguish deletion from a move.'),
                ui_text('변경을 보존하고 현재 파일과 작업 범위를 확인한 뒤 새 계획을 검토하세요.',
                        'Keep your changes, check the current files and scope, then review a new plan.'))
    if issue == 'missing-output':
        return (ui_text('승인한 경로에는 변경이 없고 범위 밖 파일만 바뀌었습니다.',
                        'Only files outside the approved scope changed.'),
                ui_text('결과를 저장한 위치를 확인하세요. 다른 경로가 필요하면 먼저 범위 추가를 요청하세요.',
                        'Check where the result was saved. Request a scope change before using a different path.'))
    if issue == 'guides':
        return (ui_text('프로젝트 지침에서 Colvia가 관리하는 부분이 바뀌었습니다.',
                        'The Colvia section of the project instructions changed.'),
                ui_text('직접 작성한 지침은 보존하고 Colvia 연결 상태를 확인하세요.',
                        'Keep your own instructions and check the Colvia connection.'))
    return None


def boundary_error(issue, path=None):
    items = [dict(path=path,change='modification' if issue == 'structure' else 'possible-move')] if path else []
    reason, action = boundary_guidance(issue)
    error = SubmissionBlocked('outside-scope-change', items, reason, action, localized=True)
    error.details['boundary_issue'] = issue
    raise error


class SubmissionBlocked(RecordError):
    def __init__(self,code,items,reason,next_action=None,*,localized=False):
        super().__init__(code)
        if code == 'outside-scope-change' and not localized:
            from .ui_language import ui_language
            if ui_language() == 'en':
                reason = 'Colvia could not safely separate changes outside the approved scope.'
                next_action = 'Keep the files and check their origin and scope. Review unrelated edits separately.'
        self.details={'status':'blocked',**bounded(items),'reason':reason,
            'next_action':next_action or '표시된 변경의 출처와 범위를 확인해 주세요. 승인되지 않은 변경은 보존한 채 별도 계획으로 다루며, 현재 작업의 범위를 넓혀야 한다면 그 차이만 확인합니다.'}


def _policy_items(previous,current):
    before={s.origin:s for s in previous.sources};after={s.origin:s for s in current.sources}
    def label(origin):
        if origin.startswith('workspace:'):return origin[len('workspace:'):]
        return 'Git info/exclude' if origin=='git:info/exclude' else 'Git 전역 제외 파일'
    items=[dict(path=label(p),change='addition' if p not in before else 'deletion' if p not in after else 'modification')
           for p in sorted(before.keys()|after.keys()) if before.get(p)!=after.get(p)]
    return items or [dict(path='Git 관측 설정 또는 작업 폴더 연결',change='modification')]


def _context_items(previous,current):
    items=[]
    for field in ('containers','nested'):
        before=set(previous[field]);after=set(current[field])
        items.extend(dict(path=p,change='addition' if p in after else 'deletion',reason='structural-context-changed') for p in sorted(before^after))
    labels={'root':'작업 폴더 위치','kind':'프로젝트 종류','common':'Git 공용 위치','gitdir':'Git 작업 폴더 연결','opaque':'링크·submodule 상태'}
    items.extend(dict(path=label,change='modification',reason='structural-context-changed') for field,label in labels.items() if previous[field]!=current[field])
    return items


def _live_proof(service,plan,adopted,baseline,original,current):
    registration,_,_=service.workspace.verify()
    context={k:(asdict(getattr(current.topology,k)) if getattr(current.topology,k) else None) for k in ('root','common','gitdir')}
    context.update(kind=current.topology.kind,containers=sorted(current.structural.containers),nested=sorted(current.structural.nested),opaque=[[p,list(v)] for p,v in current.opaque])
    _result_policy(plan,baseline,current.policy,service.store.load,live=service)
    try:
        return _proof_entries(service,plan,adopted,service.store.load,baseline,original,current.snapshot.entries,registration,current.policy,context,Connections(service.store).identity(registration))
    except ProofMismatch as exc:
        if exc.code=='attribution-policy-changed':items=_policy_items(decode_policy(link(baseline,'policy'),service.store.load),current.policy)
        elif exc.code=='attribution-context-changed':items=_context_items(baseline.payload,context)
        elif exc.code=='attribution-registration-mismatch':items=[dict(path='작업 폴더 등록 정보',change='modification')]
        else:
            deltas={i['path']:i for i in changes(original,current.snapshot.entries)}
            items=[deltas.get(p,dict(path=p,change='proof-mismatch')) for p in exc.paths]
        if exc.code=='attribution-peer-ambiguous':
            for item in items:
                if item['path'] in adopted:
                    peer=service._object(adopted[item['path']]);pp=service._object(link(peer,'plan'))
                    item.update(peer_title=pp.payload['title'],peer_work=pp.payload['work'])
        reasons={'attribution-context-changed':'등록된 작업 폴더 경계나 프로젝트 연결 구조가 달라졌습니다.',
                 'attribution-registration-mismatch':'작업 폴더 등록 정보가 대조한 기준과 다릅니다.',
                 'attribution-peer-ambiguous':'이전에 대조한 작업의 다른 제출본이 함께 필요해 자동으로 이어갈 수 없습니다. 기존 근거를 새 판본으로 바꾸지 않았습니다.',
                 'attribution-peer-scope-changed':'다른 작업의 승인 범위 전체가 대조한 제출본과 일치하지 않습니다.',
                 'attribution-policy-changed':'파일을 포함하거나 제외하는 정책이 달라 추가 파일을 구분하지 못했습니다.',
                 'attribution-path-overlap':'추가 파일의 경로가 기존 보호 범위와 겹칩니다.'}
        raise SubmissionBlocked(exc.code,items,reasons.get(exc.code,'추가 파일의 제출 근거를 현재 상태와 일치한다고 확인하지 못했습니다.'),
            '현재 수정본과 다른 작업의 파일을 보존하세요. 기존 대조 근거를 자동으로 갱신하지 않습니다. 변경 이유와 새 작업 범위가 필요한지 확인한 뒤 이어갈 방법을 정합니다.') from exc


def select(service,head,plan,current,*,independent_review=None,stable=None):
    """Discover proof candidates under one pinned head map. Do not read unrelated submissions."""
    load=service.store.load;baseline,original=service._baseline(plan)
    previous=service._object(link(head,'result')) if link(head,'result') else None
    carried=attribution(previous,load)
    entries=effective_entries(service,service._object(link(previous,'plan')),previous,load) if carried else original
    snapshot = None
    if link(head, 'approval').version == 3:
        from .scope_addition import check_peer_submissions
        snapshot = service.store.root()
        check_peer_submissions(service, head, snapshot)
    scope=frozenset(plan.payload['scope']);scope_index=PathIndex(scope)
    outside=[i for i in changes(entries,current.snapshot.entries) if i['path'] not in scope]
    uncertain = set(baseline.payload.get('changing',())).union(current.snapshot.changing)
    if uncertain:
        require(independent_review is not None and not carried and plan.ref.version==4,
                'outside-scope-change')
        outside.extend(dict(path=p,change='changing') for p in sorted(uncertain-{i['path'] for i in outside}))
    adopted=dict(carried);pinned={}
    if not outside:
        if adopted:entries=_live_proof(service,plan,adopted,baseline,original,current)
        return entries,adopted,pinned,snapshot.ref if snapshot else None
    waiting = {}
    if independent_review is not None:
        from .outside_review import independent
        pinned_root = independent(service, plan, outside, first=previous is None, stable=stable, waiting=waiting)
        if pinned_root is not None:
            require(snapshot is None or snapshot.ref == pinned_root, 'attribution-heads-changed')
            independent_review.extend(outside)
            return entries, adopted, pinned, pinned_root
    require(not uncertain,'outside-scope-change')
    if previous is None or head.payload['phase']!='active' or link(head,'decision') is None:
        raise SubmissionBlocked('outside-scope-change', outside, '진행 중인 Work의 첫 제출에 승인 범위 밖 변경이 있습니다.',
            '진행한 편집과 범위 밖 변경을 모두 보존하세요. 변경의 출처를 확인하고, 별도 Work에서 수락한 변경이면 현재 파일을 기준으로 이어갈 대체 계획을 확인하세요.')
    decision=service._object(link(head,'decision'));require(decision.payload['action']=='request-changes','rework-decision-required')
    offending=[i for i in outside if i['change']!='addition' or not eligible_path(i['path'])]
    if offending:
        for item in offending:
            item['requirement']='unchanged-from-original' if item['change']!='addition' else 'separate-scope-decision'
            if item['path'] in carried:
                peer=service._object(carried[item['path']]);pp=service._object(link(peer,'plan'))
                item.update(attributed=True,peer_work=pp.payload['work'],peer_title=pp.payload['title'],peer_revision=peer.payload['revision'],requirement='match-peer-submission')
        carried_change=any(i.get('attributed') for i in offending)
        raise SubmissionBlocked('outside-scope-change',offending,'보호된 파일이 바뀌었습니다. 파일별 대조 조건을 확인해 주세요.' if carried_change else '기존 보호 파일의 변경·삭제 또는 자동 구분할 수 없는 파일이 있습니다.',
            '현재 수정본과 변경된 파일을 모두 보존하세요. 파일마다 표시한 대조 조건을 확인하세요. 자동 복원하지 않으며, 바뀐 내용을 유지하려면 새 작업 범위를 별도로 확인합니다.' if carried_change else None)
    require(len(outside)+len(carried)<=MAX_PATHS,'attribution-limit')
    if current.policy!=_result_policy(plan,baseline,current.policy,load,live=service):
        raise SubmissionBlocked('attribution-policy-changed',_policy_items(decode_policy(link(baseline,'policy'),load),current.policy),'파일을 포함하거나 제외하는 정책이 달라 추가 파일을 구분하지 못했습니다.')
    current_entries={e['path']:e for e in current.snapshot.entries};wanted={i['path'] for i in outside};matches={p:[] for p in wanted};structural_skips={}
    index=PathIndex(e['path'] for e in entries)
    overlap=[i for i in outside if index.overlaps(i['path']) or scope_index.overlaps(i['path'])]
    if overlap:raise SubmissionBlocked('outside-scope-change',overlap,'추가 파일의 경로가 기존 보호 범위와 겹칩니다.')
    snapshot = snapshot or service.store.root()
    root = snapshot.ref
    for key, ref in scan_map(snapshot.heads, load):
        if not key.startswith('work:') or key == 'work:' + plan.payload['work']:
            continue
        peer_head = service._object(ref)
        require(ref.kind == 'work.head' and key == 'work:' + peer_head.payload['work'],
                'work-reference-mismatch')
        peer_result = link(peer_head, 'result')
        if (peer_head.payload['workspace'] != plan.payload['workspace']
                or peer_head.payload['phase'] not in ('review', 'completed')
                or peer_result is None or peer_result.version != 1):
            continue
        peer_plan = service._object(link(peer_head, 'plan'))
        candidates = {path for path in peer_plan.payload['scope'] if path in wanted and len(matches[path]) < 2}
        if not candidates or any(scope_index.overlaps(p) for p in peer_plan.payload['scope']):
            continue
        _, pp, pr, _ = head_summary(ref, load)
        candidates.intersection_update(pr.payload['changed'])
        if not candidates:
            continue
        po=service._object(link(pr,'observation'));pafter={e['path']:e for e in read_tree(link(po,'tree'),load)}
        if any(current_entries.get(p)!=pafter.get(p) for p in pp.payload['scope']):continue
        pb,pentries=service._baseline(pp);pbase={e['path'] for e in pentries}
        if link(pb,'policy')!=link(po,'policy') or link(pb,'policy')!=link(baseline,'policy'):continue
        if link(pb,'workspace')!=link(baseline,'workspace') or link(po,'workspace')!=link(baseline,'workspace'):continue
        if not _peer_context(po,pb,baseline,load):
            causes=_context_items(pb.payload,po.payload)+_context_items(baseline.payload,po.payload)
            for path in candidates:structural_skips[path]=causes
            continue
        for path in candidates:
            entry=pafter.get(path)
            if path not in pbase and path in pr.payload['changed'] and entry and entry['kind']=='regular':matches[path].append((key,ref,pr.ref))
    require(service.store.root().ref==root,'attribution-heads-changed')
    unresolved=[{**i,'reason':('structural-context-changed' if i['path'] in structural_skips else 'unattributed-addition') if not matches[i['path']] else 'ambiguous-addition'} for i in outside if len(matches[i['path']])!=1]
    if unresolved:
        for item in unresolved:
            if item['reason'] == 'unattributed-addition' and item['path'] in waiting:
                from .outside_review import pending_review
                pending_review(waiting[item['path']], unresolved)
        causes={i['path']:i for u in unresolved if u['reason']=='structural-context-changed' for i in structural_skips[u['path']]}
        reason='다른 작업의 제출 근거는 있지만 등록된 작업 폴더 경계나 연결 구조가 달라 추가 파일을 대조하지 못했습니다.' if causes else '추가 파일을 현재 내용과 일치하는 다른 작업의 제출 근거로 확인하지 못했습니다.'
        raise SubmissionBlocked('outside-scope-change',unresolved+list(causes.values()),reason)
    for path,values in matches.items():
        key,headref,resultref=values[0];adopted[path]=resultref;pinned[key]=headref
    require(len(set(adopted.values()))<=MAX_PEERS,'attribution-limit')
    entries=_live_proof(service,plan,adopted,baseline,original,current)
    return entries,adopted,pinned,root


def attribution_summary(service,result):
    values=attribution(result,service.store.load)
    return {'meaning':'다른 작업의 제출 근거와 현재 파일을 대조한 추가 파일이며, 이 작업의 수정·수락 대상은 아닙니다.',
            **bounded([{'path':p,'work':service._object(ref).payload['work']} for p,ref in sorted(values.items())])}


def resume_context(service,head,plan):
    decision=service._object(link(head,'decision'));result=service._object(link(head,'result'))
    value={'approved_request':decision.payload['statement'],'approved_scope':plan.payload['scope'],
           'checks':plan.payload['checks'],'last_submitted_revision':result.payload['revision'],
           'last_submission_status':'retained-history-not-pending-review',
           'check_execution_status':'not-established-by-this-read',
           'diagnosis_basis':'current observation; not a replay of a past failure',
           'next_action':'이미 승인한 수정 범위는 다시 승인받지 않습니다. 남은 검사를 수행하고 같은 작업에 수정본을 제출하세요.'}
    try:
        carried=attribution(result,service.store.load)
        options = service._independent_read(plan, head) if not carried else {}
        _,_,current=service._observe_from_plan(plan,carried,**options)
        previous=service._object(link(result,'observation'))
        value['differences']=bounded(changes(read_tree(link(previous,'tree'),service.store.load),current.snapshot.entries,frozenset(plan.payload['scope'])))
        from . import outside_review
        from dataclasses import asdict
        outside_review.check_basis(service.workspace,plan.payload)
        baseline, entries = service._baseline(plan)
        from . import outside_observation as movement
        scope = frozenset(plan.payload['scope'])
        now = movement.check_snapshot(movement.stored_pages(baseline,service.store.load),
                                      current.snapshot,scope)
        prior_pages = service._revision_inventory(result)
        if prior_pages is not None:
            movement.compare_inventories(prior_pages,now,scope)
        candidates = [] if not carried and outside_review.can_separate(plan,head,baseline,current) else None
        _,adopted,_,_=select(service,head,plan,current,independent_review=candidates)
        if candidates:
            outside_review.live_partition(service, plan, baseline, entries, current)
        value['submission_check']={'status':'scope-checked','attributed_additions':bounded([{'path':p} for p in sorted(adopted)]),
                                   'all_checks_must_pass':bool(adopted)}
    except SubmissionBlocked as exc:
        value['submission_check']={'error':exc.code,**exc.details};value['next_action']=exc.details['next_action']
    except (RecordError,OSError) as exc:
        code=exc.code if isinstance(exc,RecordError) else 'workspace-access-unavailable'
        value['submission_check']={'status':'unavailable','error':code}
        value['next_action']='현재 변경을 안전하게 대조하지 못했습니다. 진단 원인을 확인하고 파일·기록을 보존한 채 중단하세요.'
    return value
