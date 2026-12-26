"""Project overview from one published root. Reading never observes workspace files."""
from collections import Counter
from unicodedata import normalize

from .codec import RecordError, require
from .maps import map_get, scan_map
from . import progress, work_lifecycle, work_dependencies
from .records import application_registry, head_summary, link, text
from .scoped_git_records import PREFIX, held_mac_codex_copy, read_work_chain, revision_predecessor, select_work_head
from .storage.sqlite import _token
from .ui_language import ui_text

WINDOW = 200
ROW_BYTES = 4 * 1024**2
WINDOW_BYTES = 16 * 1024**2
GROUPS = {
    'review': '내 검토',
    'revision': '수정 요청',
    'continue': '이어갈 일',
    'paused': '일시정지',
    'plan': '계획',
    'unavailable': '확인 필요',
}


_GROUPS_EN = {
    'review': 'My reviews',
    'revision': 'Revision requested',
    'continue': 'Continue',
    'paused': 'Paused',
    'plan': 'Plan',
    'unavailable': 'Check status',
}


def _group_label(group):
    return ui_text(GROUPS[group], _GROUPS_EN[group])


class ReadBudget:
    def __init__(self, store):
        self.store = store
        self.total = self.row = 0

    def load(self, ref):
        require(self.row + ref.byte_length <= ROW_BYTES, 'status-detail-limit')
        self.row += ref.byte_length
        self.total += ref.byte_length
        return self.store.load(ref)


def _accepted_fields(head, result, decision):
    require(result is not None and decision is not None and decision.payload['action'] == 'accept',
            'acceptance-required')
    return dict(work=head.payload['work'], title=head.payload['title'], workspace=head.payload['workspace'],
                archived=head.payload['archived'], revision=result.payload['revision'],
                submission=result.ref.sha256, decision=decision.ref.sha256)



def previous_acceptance(head, result, load, *, revision=None):
    """Find a recorded acceptance on this Work’s own published head chain."""
    identity = tuple(head.payload[key] for key in ('work', 'workspace'))
    for _ in range(10000):
        if result is None or (revision is not None and result.payload['revision'] < revision):
            return None
        ref = link(head, 'previous')
        if ref is None:
            return None
        head, _, result, decision = head_summary(ref, load)
        require(tuple(head.payload[key] for key in ('work', 'workspace')) == identity,
                'work-reference-mismatch')
        if head.payload['phase'] == 'completed':
            verified = _accepted_fields(head, result, decision)
            if revision is None or verified['revision'] == revision:
                return head, result, decision
    raise RecordError('history-page-limit')


def _previous_fields(head, accepted):
    fields = _accepted_fields(*accepted)
    return dict(work=head.payload['work'], title=head.payload['title'], workspace=head.payload['workspace'],
                archived=head.payload['archived'], current_state=head.payload['phase'],
                last_accepted={key: fields[key] for key in ('revision','submission','decision')})


def previous_acceptance_label(revision, state):
    current = {
        'active': ('진행 중', 'In progress'), 'review': ('검토 중', 'In review'),
        'paused': ('일시정지', 'Paused'), 'discarded': ('폐기됨', 'Discarded'), 'completed': ('수락됨', 'Accepted'),
    }.get(state, ('확인 필요', 'Check status'))
    return ui_text(f'이전에 수락한 {revision}판 · 현재 Work 상태 {current[0]}',
                   f'Previously accepted revision {revision} · Current Work status {current[1]}')


def read_scoped_work(key, ref, load):
    registry = application_registry()
    return read_work_chain(ref, key.removeprefix(PREFIX),
                           lambda item: registry.inspect(item, load(item), required=True))


def _scoped_fields(work, chain, load):
    registry = application_registry()
    plan = chain['plan']
    en = link(plan, 'enrollment')
    enrollment = registry.inspect(en, load(en), required=True)
    reg = link(enrollment, 'registration')
    registration = registry.inspect(reg, load(reg), required=True)
    fields = dict(work=work, title=plan.payload['title'], workspace=registration.payload['workspace'],
                  archived=False, view_command='scoped-git view ' + work)
    if 'submission' in chain:
        result = chain['submission']
        revision = chain.get('revision')
        fields.update(revision=revision.payload['number'] if revision else 1, submission=result.ref.sha256)
    return fields


def _scoped_paths(plan, result):
    if plan.payload.get('pseudonym_grant'):
        return []
    if result.ref.version == 1:
        return [plan.payload['target']]
    return sorted(result.payload.get('paths', result.payload.get('changes', ())))


def _scoped_body(ref, load, *, text_limit=65536, read_large=None):
    if ref is None:
        return {'exists':False}
    from .bodies import body_bytes, descriptor

    info = descriptor(ref, load(ref)).payload
    result = dict(exists=True, size=info['size'], sha256=info['sha256'], text=None, display='too-large')
    if info["size"]>text_limit and read_large is not None:
        return read_large(ref,load)
    if info['size'] <= text_limit:
        data = b''.join(body_bytes(ref, load))
        try:
            body = data.decode('utf-8')
        except UnicodeError:
            body = None
        if body is None or '\0' in body:
            result['display'] = 'binary'
        else:
            result.update(text=body, display='text')
    return result


def _scoped_acceptance(store, key, ref, *, knowledge):
    work = key.removeprefix(PREFIX)
    chain = read_scoped_work(key, ref, store.load)
    require('acceptance' in chain and next(iter(chain)) == 'acceptance', 'work-not-currently-accepted')
    value = dict(kind='accepted-work', **_scoped_fields(work, chain, store.load),
                 decision=ref.sha256, files=_scoped_paths(chain['plan'], chain['submission']))
    plan = chain['plan']
    if knowledge and plan.payload.get('pseudonym_grant'):
        value['files'] = list(chain['submission'].payload['paths'])
        value['pseudonym'] = True
    return value,chain


def _scoped_accepted(service, store, root, key, ref, *, path, revision, submission, knowledge, cursor, read_large):
    from .bodies import reviewed_text_page
    from .scoped_git import ScopedGitWork

    value,chain = _scoped_acceptance(store,key,ref,knowledge=knowledge)
    work,plan = value['work'],chain['plan']
    require((revision is None or value['revision'] == revision) and
            (submission is None or value['submission'] == submission), 'accepted-result-changed')
    if path is not None:
        require(path in value['files'], 'path-not-in-accepted-result')
        scoped = ScopedGitWork(store, service.workspace, None, runner=object())
        edited = scoped.reviewed_refs(plan, chain['submission']).get(path)
        if knowledge:
            before = _scoped_body(None,store.load)
            after = _scoped_body(edited,store.load,text_limit=1024**2,read_large=read_large)
        else:
            before = None if cursor is not None else _scoped_body(scoped.original_refs(plan).get(path),store.load)
            selection = [store.project,store.instance,'protected-accepted',work,value['revision'],
                         value['submission'],value['decision'],path]
            after = reviewed_text_page(edited,store.load,selection=selection,cursor=cursor)
        value['content'] = {name:value[name] for name in ('work','title','revision','submission')}
        value['content'].update(path=path,before=before,after=after)
    require(store.root().ref == root.ref, 'list-changed')
    return value


def _scoped_row(key, ref, load, workspace, *, accepted):
    work = key.removeprefix(PREFIX)
    chain = read_scoped_work(key, ref, load)
    state = next(iter(chain))
    if accepted != (state == 'acceptance') or state == 'released':
        return None
    value = dict(_scoped_fields(work, chain, load), state=state)
    submission = chain.get('submission')
    if state == 'revision':
        registry = application_registry()
        submission, earlier = revision_predecessor(
            chain['revision'], chain['approval'],
            lambda item: registry.inspect(item, load(item), required=True))
        value.update(revision=earlier.payload['number'] if earlier else 1,
                     submission=submission.ref.sha256)
    if submission is not None:
        plan = chain['plan']
        paths = _scoped_paths(plan, submission)
        count = len(submission.payload['paths']) if plan.payload.get('pseudonym_grant') else len(paths)
        value.update(submitted_paths=paths[:5], submitted_file_count=count)
    if accepted:
        return dict(value, group='accepted', decision=ref.sha256)
    group, action = {
        'plan': ('plan', ui_text('보호 계획과 범위 살펴보기', 'Review the protected plan and scope')),
        'approval': ('continue', ui_text('승인한 범위에서 시작하기', 'Start within the approved scope')),
        'revision': ('revision', ui_text(
            f"수정 요청한 제출본 {value.get('revision')}판과 요청 내용 확인하기",
            f"Review returned revision {value.get('revision')} and its change request")),
        'start': ('unavailable', ui_text('같은 Work의 실행 상태 먼저 확인하기', 'Check this Work’s execution first')),
        'abandoned': ('unavailable', ui_text('원본과 검토판 상태 확인하기', 'Check the project files and review')),
        'session': ('continue', ui_text('보호 실행 결과를 봉인하고 제출하기', 'Seal and submit the protected result')),
        'submission': ('review', ui_text('제출본 검토하기', 'Review the submission')),
        'effect': ('unavailable', ui_text('같은 Work의 반영 복구 상태 확인하기', 'Check application recovery for this Work')),
    }[state]
    if (state in ('plan','approval','revision','session') and 'pseudonym_grant' in chain['plan'].payload
            and held_mac_codex_copy(chain['plan'].payload.get('admission'))):
        group, action = 'unavailable', ui_text(
            '이 설치판에서는 Mac용 Codex 가명 Work 기록만 확인할 수 있습니다.',
            'This release can only display records of pseudonymous Work with Codex on Mac.')
    return dict(value, group=group, here=workspace==value['workspace'],
                head=ref.sha256, plan=chain['plan'].ref.sha256, next_action=action)


def _ordinary_acceptance(store, work, ref, revision, include_previous):
    head, _, result, decision = head_summary(ref, store.load)
    require(head.payload['work'] == work, 'wrong-work-head')
    current = _accepted_fields(head, result, decision) if head.payload['phase'] == 'completed' else None
    if include_previous and (current is None or revision is not None and current['revision'] != revision):
        accepted = previous_acceptance(head, result, store.load, revision=revision)
        require(accepted is not None, 'accepted-result-changed' if current else 'work-not-currently-accepted')
        value = dict(kind='accepted-work-history', **_previous_fields(head, accepted))
        _, result, _ = accepted
        pins = value['last_accepted']
    else:
        require(current, 'work-not-currently-accepted')
        value = dict(kind='accepted-work', **current)
        pins = value
    value['files'] = result.payload['changed']
    return value,pins


def accepted_knowledge(service, work, root):
    """Select the acceptance and its files once inside the caller’s root-checked search."""
    store = service.store
    _token(work)
    key, ref = select_work_head(lambda name: map_get(root.heads,name,store.load),work)
    require(ref is not None,'work-not-found')
    if key.startswith(PREFIX):
        from .scoped_git import ScopedGitWork

        value,chain = _scoped_acceptance(store,key,ref,knowledge=True)
        scoped = ScopedGitWork(store,service.workspace,None,runner=object())
        edited = scoped.reviewed_refs(chain['plan'],chain['submission']) if value['files'] else {}

        def read(path, *, read_large=None):
            return _scoped_body(edited.get(path),store.load,text_limit=1024**2,read_large=read_large)
    else:
        value,pins = _ordinary_acceptance(store,work,ref,revision=None,include_previous=True)
        read = service.result_body_reader(work,pins['revision'],pins['submission'])
    allowed = frozenset(value['files'])

    def body(path, *, read_large=None):
        require(path in allowed,'path-not-in-accepted-result')
        return read(path,read_large=read_large)
    return value,body


def accepted_result(service, *, work=None, title=None, path=None, revision=None, submission=None,
                    knowledge=False, cursor=None, read_large=None, include_previous=False):
    """Read a verified acceptance. Previous acceptances are opt-in for read-only callers."""
    require(cursor is None or (path is not None and not knowledge),'reviewed-text-selection-changed')
    require(read_large is None or (knowledge and path is not None),'reviewed-text-selection-changed')
    store = service.store
    root = store.root()
    if title is not None:
        text(title, 256)
        query = normalize('NFC', title)
        registry = application_registry()
        budget = ReadBudget(store)
        choices = []
        for key, ref in scan_map(root.heads, store.load):
            if not key.startswith(('work:', PREFIX)):
                continue
            require(budget.total + ref.byte_length <= WINDOW_BYTES, 'work-title-search-incomplete')
            budget.row = 0
            if key.startswith(PREFIX):
                work = key.removeprefix(PREFIX)
                chain = read_scoped_work(key, ref, budget.load)
                item = dict(work=work, title=chain['plan'].payload['title'], state=next(iter(chain)),
                            archived=False, view_command='scoped-git view ' + work)
            else:
                require(ref.kind == 'work.head', 'wrong-work-head')
                head = registry.inspect(ref, budget.load(ref), required=True).payload
                require(key == 'work:' + head['work'], 'wrong-work-head')
                item = dict(work=head['work'], title=head['title'], state=head['phase'], archived=head['archived'])
            if normalize('NFC', item['title']) == query:
                choices.append(item)
        require(store.root().ref == root.ref, 'list-changed')
        require(choices, 'work-title-not-found')
        if len(choices) > 1:
            return dict(kind='accepted-title-matches', items=sorted(choices, key=lambda row: row['work'])[:20],
                        match_count=len(choices))
        work = choices[0]['work']
    _token(work)
    key, ref = select_work_head(lambda name: map_get(root.heads, name, store.load), work)
    require(ref is not None, 'work-not-found')
    if key.startswith(PREFIX):
        return _scoped_accepted(service,store,root,key,ref,path=path,revision=revision,
                                submission=submission,knowledge=knowledge,cursor=cursor,read_large=read_large)
    value,pins = _ordinary_acceptance(store,work,ref,revision,include_previous)
    require((revision is None or pins['revision'] == revision) and
            (submission is None or pins['submission'] == submission), 'accepted-result-changed')
    if path is not None:
        require(path in value['files'], 'path-not-in-accepted-result')
        content = service.result_content(work,path,revision=pins['revision'],
                                         text_limit=1024**2 if knowledge else 65536,include_before=not knowledge,
                                         paged=not knowledge,cursor=cursor,acceptance=pins['decision'],read_large=read_large)
        require(content['submission'] == pins['submission'], 'accepted-result-changed')
        value['content'] = content
    require(store.root().ref == root.ref, 'list-changed')
    return value


def _row(key, ref, heads, load, workspace, *, accepted=False):
    if not accepted and map_get(heads, 'group-member:' + key.removeprefix('work:'), load) is not None:
        return None
    head, plan, result, decision = head_summary(ref, load)
    p = head.payload
    require(key == 'work:' + p['work'], 'wrong-work-head')
    if ref.version == 2:
        work_lifecycle.validate_content(ref, load)
    state = p['phase']
    if accepted:
        if state == 'completed':
            fields = _accepted_fields(head, result, decision)
            group = 'accepted'
        else:
            accepted_result = previous_acceptance(head,result,load)
            if accepted_result is None:
                return None
            fields = _previous_fields(head,accepted_result)
            _, result, _ = accepted_result
            group = 'previously-accepted'
        paths = result.payload['changed']
        return dict(**fields, group=group, state=state, submitted_paths=paths[:5],
                    submitted_file_count=len(paths))
    if p['archived'] or state in ('completed', 'discarded'):
        return None
    item = dict(work=p['work'], title=p['title'], workspace=p['workspace'],
                here=p['workspace'] == workspace, state=state, head=ref.sha256, plan=plan.ref.sha256)
    if p.get('action') == 'resume':
        item['resumed'] = True
    if result:
        item.update(revision=result.payload['revision'], submission=result.ref.sha256)
        paths = result.payload['changed']
        item['submitted_paths'] = paths[:5]
        item['submitted_file_count'] = len(paths)
    if state == 'review':
        group, action = 'review', ui_text(f"제출본 {item['revision']}판 검토하기", f"Review revision {item['revision']}")
    elif state == 'paused':
        group, action = 'paused', p['next_action'] or ui_text('재개할 때 중단 사유 확인하기', 'Review the pause reason before resuming')
        item['reason'] = p['reason']
    elif state == 'active' and decision:
        group, action = 'revision', decision.payload['statement']
        item.update(reason=action, decision=decision.ref.sha256)
    elif state == 'planned':
        group, action = 'plan', ui_text('계획과 범위 살펴보기', 'Review the plan and scope')
    elif state == 'approved':
        group, action = 'continue', ui_text('승인한 범위에서 시작하기', 'Start within the approved scope')
    else:
        require(state == 'active', 'invalid-work-state')
        group, action = 'continue', p.get('next_action') or ui_text('승인 범위에서 이어가기', 'Continue within the approved scope')
        note = map_get(heads, 'progress:' + p['work'], load) if progress.eligible(head) else None
        if note:
            require(note.kind == 'work.progress', 'wrong-progress-head')
            saved = application_registry().inspect(note, load(note), required=True)
            require(all(saved.payload[k] == p[k] for k in ('work', 'workspace')), 'progress-work-mismatch')
            progress.validate_content(note, load)
            if not p.get('next_action') or link(saved, 'active') == ref:
                action = saved.payload['next_action']
    gate = work_dependencies.parent_gate(head, heads, load)
    if gate is not None:
        item['parent_submission'] = gate
    item.update(group=group, next_action=action)
    return item


def _cursor(root, after, offset):
    key = after.encode().hex() if after else ''
    return f'{root}:{offset}:{key}'


def _position(cursor, root):
    if cursor is None:
        return None, 0
    require(isinstance(cursor, str) and len(cursor) <= 2120, 'list-changed-or-invalid-cursor')
    try:
        _, position, key = cursor.split(':')
        offset = int(position)
        after = bytes.fromhex(key).decode() or None
    except (ValueError, UnicodeError):
        raise RecordError('list-changed-or-invalid-cursor') from None
    require((after is not None or offset > 0) and 0 <= offset < WINDOW and cursor == _cursor(root, after, offset),
            'list-changed-or-invalid-cursor')
    return after, offset


def project_status(store, workspace, *, limit=20, cursor=None, accepted=False):
    require(type(limit) is int and 1 <= limit <= 20, 'invalid-page-limit')
    root = store.root()
    cursor_scope = root.ref.sha256 + ('.accepted' if accepted else '')
    after, offset = _position(cursor, cursor_scope)
    budget = ReadBudget(store)
    dependencies, relation_error = [], None
    if not accepted:
        try:
            _, dependencies = work_dependencies._snapshot(store.project,root.heads,budget.load)
        except RecordError as exc:
            relation_error = exc.code
    rows = []
    last = None
    more = False
    for index, (key, ref) in enumerate(scan_map(root.heads, store.load, after=after)):
        if index == WINDOW or WINDOW_BYTES - budget.total < ROW_BYTES:
            more = True
            break
        last = key
        if not key.startswith(('work:', PREFIX) if accepted else ('work:', PREFIX, 'group:')):
            continue
        budget.row = 0
        try:
            if key.startswith('group:'):
                from .group_view import snapshot
                row = snapshot(ref, root.heads, budget.load, workspace, details=False)
                if row['state'] == 'completed': row = None
            elif key.startswith(PREFIX):
                row = _scoped_row(key, ref, budget.load, workspace, accepted=accepted)
            else:
                row = _row(key, ref, root.heads, budget.load, workspace, accepted=accepted)
            if row and not accepted and key.startswith(('work:', PREFIX)):
                related = work_dependencies.relations(dependencies, row['work'], root.heads, budget.load,
                                                      limit=4) if dependencies else {'items': [], 'more': False}
                if related['items']:
                    if row['state'] == 'active':
                        for relation in related['items']:
                            result = relation['result']
                            if relation['direction'] == 'requires' and result.get('revision_requested'):
                                relation['continuing_during_revision'] = True
                    row['dependencies'] = related
                if row['state'] in ('approved', 'approval', 'revision'):
                    required = [item for item in related['items'] if item['direction'] == 'requires']
                    pending = {item['result']['status'] for item in required} - {'accepted'}
                    incomplete = related['more'] and sum(a == row['work'] for a, _ in dependencies) > len(required)
                    if relation_error or incomplete or pending - {'waiting'}:
                        row['next_action'] = ui_text('시작 전에 필요한 선행 결과 확인하기', 'Check the required earlier results before starting')
                    elif pending:
                        row['next_action'] = ui_text('선행 Work 결과 수락을 기다리기', 'Wait for acceptance of the earlier Work')
        except RecordError as exc:
            work = key.removeprefix(PREFIX) if key.startswith(PREFIX) else key.split(':',1)[1]
            row = dict(work=work, group='unavailable', error=exc.code,
                       next_action=ui_text('기록을 확인한 뒤 다시 조회하기', 'Check the record, then look up the Work again'))
        if row is not None:
            rows.append(row)
    groups = ('accepted', 'previously-accepted', 'unavailable') if accepted else tuple(GROUPS)
    rows.sort(key=lambda row: (groups.index(row['group']), row['work']))
    require(not offset or offset < len(rows), 'list-changed-or-invalid-cursor')
    page = rows[offset:offset + limit]
    next_cursor = None
    if offset + len(page) < len(rows):
        next_cursor = _cursor(cursor_scope, after, offset + len(page))
    elif more:
        next_cursor = _cursor(cursor_scope, last, 0)
    require(store.root().ref == root.ref, 'list-changed')
    counts = {group: sum(item['group'] == group for item in page) for group in groups}
    work_partial = bool(cursor or next_cursor or counts['unavailable'])
    dependency_partial = bool(relation_error or any(
        item.get('parent_submission', {}).get('error') or
        item.get('dependencies', {}).get('more') or
        any(peer['peer_unavailable'] or peer['result']['status'] == 'unknown'
            for peer in item.get('dependencies', {}).get('items', []))
        for item in page))
    return dict(kind='project-accepted' if accepted else 'project-status', project=store.project, root=root.ref.sha256,
                items=page, counts=counts, next=next_cursor,
                dependency_error=relation_error,
                work_partial=work_partial, dependency_partial=dependency_partial,
                partial=work_partial or dependency_partial)


def resume_status(store, workspace, *, limit=20):
    """One read-only entry. Keep each view's existing bounds and cursors independent."""
    before = store.root().ref
    current = project_status(store, workspace.workspace, limit=limit)
    accepted = project_status(store, workspace.workspace, limit=limit, accepted=True)
    workspace.verify()
    require(before.sha256 == current['root'] == accepted['root'] and store.root().ref == before,
            'list-changed')
    return dict(kind='project-resume', current=current, accepted=accepted,
                partial=current['partial'] or accepted['partial'])


def render(value, printable):
    if value['kind'] == 'project-resume':
        return '\n'.join((ui_text('진행 중인 작업', 'Current Work'), render(value['current'], printable),
                          ui_text('수락 기록', 'Acceptances'), render(value['accepted'], printable)))
    if value['kind'] == 'project-accepted':
        lines = []
        for row in value['items']:
            if row['group'] == 'unavailable':
                lines.append(_group_label('unavailable') + ' · ' + printable(row['work']))
                continue
            work = printable(row['work'])
            label = ui_text(' · 보관됨', ' · Archived') if row['archived'] else ''
            title = printable(row['title'])
            if row['group'] == 'previously-accepted':
                revision = row['last_accepted']['revision']
                lines.append(f"{title} ({work}) · {previous_acceptance_label(revision, row['current_state'])}{label}")
            else:
                revision = row['revision']
                lines.append(ui_text(f"수락 · {title} ({work}) · 제출본 {revision}판{label}",
                                     f"Accepted · {title} ({work}) · revision {revision}{label}"))
            command = ('scoped-git view ' + work if row.get('view_command') else 'ordinary accepted ' + work)
            lines.append(f"  {command} --revision {revision}")
        if value['partial']:
            lines.append(ui_text('일부 수락 기록만 표시합니다.', 'Showing some accepted results.'))
        if value['next']:
            lines.append(ui_text('더 보기 · project status --accepted --cursor ', 'More · project status --accepted --cursor ') + value['next'])
        return '\n'.join(lines) or ui_text('현재 수락 상태인 Work가 없습니다.', 'There are no currently accepted Works.')

    def short(text):
        safe = printable(text)
        return safe if len(safe) <= 72 else safe[:71] + '…'

    lines = []
    items = value['items']
    if len(items) > 1:
        counts = value['counts']
        lines.append(' · '.join(ui_text(f'{_group_label(group)} {counts[group]}건', f'{_group_label(group)} {counts[group]}')
                                for group in GROUPS if counts[group]))
    if value.get('work_partial', value['partial']):
        lines.append(ui_text('일부 기록만 표시합니다. 다른 검토 요청이 있을 수 있습니다.', 'Showing some records. Other reviews may be waiting.'))
    if value.get('dependency_error'):
        lines.append(ui_text('의존 관계 기록을 확인할 수 없습니다.', 'Could not verify Work dependencies.'))
    titles = [short(item.get('title', item['work'])) for item in items]
    repeated = Counter(titles)
    for item, title in zip(items, titles):
        if repeated[title] > 1:
            title += f" ({printable(item['work'])})"
        if item.get('resumed'):
            title += ui_text(' (재개)', ' (Resumed)')
        place = ui_text(' (다른 작업 폴더)', ' (Different work folder)') if item.get('here') is False else ''
        reason = item.get('reason')
        reason = short(reason) + ' · ' if reason and reason != item['next_action'] else ''
        lines.append(f"{_group_label(item['group'])} · {title}{place} — {reason}{short(item['next_action'])}")
        if item.get('view_command'):
            lines.append('  ' + printable(item['view_command']))
        if item.get('parent_submission'):
            lines.append('  ' + work_dependencies.gate_line(item['parent_submission']))
        if item.get('dependencies'):
            lines.extend('  '+line for line in work_dependencies.lines(item['dependencies'],short))
    if not items and not value['partial']:
        lines.append(ui_text('현재 검토하거나 이어갈 Work가 없습니다. 저장한 후보를 보거나 새 작업을 시작할 수 있습니다.', 'There are no Works to review or continue. You can open saved candidates or start a Work.'))
    if value['next']:
        lines.append(ui_text('더 보기 · project status --cursor ', 'More · project status --cursor ') + value['next'])
    return '\n'.join(lines)


def _recorded_location(path):
    """Compare registered directories only. No Git discovery or membership claim."""
    import os
    from pathlib import Path
    from .adapters.git import needs_git, read_file
    from .binding import Locator, legacy_darwin
    from .platforms.observation_port import directory_location

    root = Path(path)
    require(root.is_absolute() and root.parent != root and '..' not in root.parts
            and not needs_git(root.parent), 'recorded-work-unavailable')
    require(not any(k.upper() in ('GIT_DIR', 'GIT_COMMON_DIR', 'GIT_WORK_TREE',
                                  'GIT_CEILING_DIRECTORIES', 'GIT_INDEX_FILE',
                                  'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES',
                                  'GIT_NAMESPACE') for k in os.environ), 'recorded-work-unavailable')
    here = directory_location(root)
    marker = root / '.git'
    gitdir = directory_location(marker)
    require(not legacy_darwin(here[0]) and not legacy_darwin(gitdir[0]), 'recorded-work-unavailable')
    for item in ('commondir', 'gitdir'):
        try:
            (marker / item).lstat()
        except FileNotFoundError:
            continue
        raise RecordError('recorded-work-unavailable')
    locator = Locator.parse(read_file(marker / 'colvia' / 'connection.json', 16384), kind='git')
    return here, gitdir, locator


def _recorded_workspace(store, location):
    from .connection import Connections, location_key, workspace_payload, connection_schemas
    from .codec import decode_envelope

    here, gitdir, locator = location
    connections = Connections(store)
    project, binding = connections.binding()
    require(binding.kind == 'git' and binding.locator == locator and binding.location == gitdir[0],
            'recorded-work-unavailable')
    ref = store.head(location_key(here[0]))
    require(ref is not None, 'recorded-work-unavailable')
    obj = decode_envelope(ref, store.load(ref))
    connection_schemas()[1].check(obj)
    wid = workspace_payload(obj.payload).workspace
    current, registered, bound = connections.workspace(wid)
    require((current, bound) == (ref, binding) and registered.root == here[0]
            and registered.gitdir == gitdir[0], 'recorded-work-unavailable')
    return project, ref, wid


def _recorded_numbers(work, wid, key, ref, load):
    if key.startswith(PREFIX):
        chain = read_scoped_work(key, ref, load)
        state = next(iter(chain))
        fields = _scoped_fields(work, chain, load)
        require(fields['workspace'] == wid
                and state in ('submission', 'revision', 'acceptance'), 'recorded-work-unavailable')
        number = fields.get('revision')
        if state == 'revision':
            registry = application_registry()
            _, prior = revision_predecessor(chain['revision'], chain['approval'],
                                            lambda r: registry.inspect(r, load(r), required=True))
            number = prior.payload['number'] if prior else 1
        require(number is not None, 'recorded-work-unavailable')
        return number, number if state == 'acceptance' else None
    head, _, result, decision = head_summary(ref, load)
    require(head.payload['work'] == work and head.payload['workspace'] == wid and result is not None,
            'recorded-work-unavailable')
    if ref.version == 2:
        work_lifecycle.validate_content(ref, load)
    if head.payload['phase'] == 'completed':
        accepted = _accepted_fields(head, result, decision)['revision']
    else:
        earlier = previous_acceptance(head, result, load)
        accepted = earlier[1].payload['revision'] if earlier else None
    return result.payload['revision'], accepted


def recorded_work(entry, root, work):
    """Narrow read of one identified Work. Never fall back here from a Git error."""
    from .managed_entry import authority_for_locator
    from .effects import guard

    _token(work)
    entry.lease.check()
    location = _recorded_location(root)
    authority = authority_for_locator(entry, location[2])
    pointer = authority.pointer_value()
    require(pointer['instance'] == location[2].instance, 'recorded-work-unavailable')

    def steady():
        require(not authority.files.exists(authority.root / 'pending.json')
                and authority.pointer_value() == pointer and not store.needs_rebind()
                and not any(store.lifecycle_state().values()), 'recorded-work-unavailable')
        guard(store)
        return store.workspace_verification_stamp()

    store = authority.store(readonly=True)
    try:
        before = steady()
        registration = _recorded_workspace(store, location)
        key, ref = select_work_head(store.head, work)
        require(ref is not None, 'recorded-work-unavailable')
        number, accepted = _recorded_numbers(work, registration[2], key, ref, ReadBudget(store).load)
        require(_recorded_location(root) == location and _recorded_workspace(store, location) == registration
                and select_work_head(store.head, work) == (key, ref) and steady() == before,
                'recorded-work-unavailable')
        entry.lease.check()
    finally:
        store.close()
    return dict(kind='recorded-work', submitted_revision=number, accepted_revision=accepted,
                git_checked=False, files_checked=False,
                notice=ui_text('저장된 기록입니다. 현재 Git과 파일 상태는 확인하지 않았습니다.',
                               'Saved record only. Current Git and file state were not checked.'))


def show_recorded(value):
    number, accepted = value['submitted_revision'], value['accepted_revision']
    decision = ui_text('수락 기록 없음', 'No acceptance recorded') if accepted is None else ui_text(
        f'수락 {accepted}판', f'Accepted revision {accepted}')
    return value['notice'] + '\n' + ui_text(f'제출 {number}판', f'Submitted revision {number}') + ' · ' + decision
