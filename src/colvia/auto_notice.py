"""One local alert per actionable Work record. No delegation, acceptance or polling."""
import hashlib
import os

from .binding import _uuid
from .codec import ObjectRef, canonical_bytes, require
from .connection import workspace_key, workspace_payload
from .records import head_summary, link
from .ui_language import ui_text
from .work import WorkService, work_key


from .notice_defaults import MODE_FILE, preference, set_mode
INVALID = 'notice-route-invalid'
TYPES = ('ordinary', 'protected', 'managed', 'group')
SIGNALS = ('review', 'decision', 'blocked')


def _windows_preference(home, port, args):
    from .notice_defaults import windows_setup_hint
    if args.command == 'notice-disable':
        return dict(state='disabled', **set_mode(home, 'off'))
    if args.command == 'notice-mode':
        value = set_mode(home, args.mode)
    else:
        previous = preference(home)
        mode = args.mode or ('requested' if previous == 'off' else previous)
        value = set_mode(home, mode)
    if value['mode'] != 'off':
        try:
            port.check(port.receiver_identity)
        except (OSError, ValueError):
            return dict(value, state='unconfirmed', notice_hint=windows_setup_hint())
    if args.command == 'notice-enable':
        value['state'] = 'enabled'
    return value


def configure(home, port, args):
    if home.os_name == 'windows' and (args.command != 'notice-mode' or args.mode is not None):
        return _windows_preference(home, port, args)
    if args.command == 'notice-disable':
        # Silence implicit alerts before the potentially interruptible OS change.
        # An invalid mode is already fail-closed. Never erase an unrecognized file.
        try:
            set_mode(home, 'off')
        except (OSError, ValueError):
            return dict(port.change(enable=False), mode_saved=False)
        return port.change(enable=False)
    if args.command == 'notice-mode':
        if args.mode is None:
            from .notice_defaults import preference_status
            return preference_status(home)
        port.check(port.receiver_identity)
        return set_mode(home, args.mode)
    # Reconnect and explicit one-off delivery must never increase the scope.
    previous = preference(home)
    mode = args.mode or ('requested' if previous == 'off' else previous)
    value = port.change(enable=True)
    return dict(value, **set_mode(home, mode))


def mode_text(mode):
    if mode == 'off':
        return ui_text('새 알림이 꺼져 있습니다.', 'Notifications are off.')
    if mode == 'auto':
        return ui_text('검토할 결과가 준비되거나 작업에 도움이 필요하면 알려 드립니다.',
                       'Notify me when a review is ready or a Work needs my attention.')
    return ui_text('요청한 결과만 알리도록 설정되어 있습니다.',
                   'Only notify me about results I request.')


def validate(route):
    require(type(route) is dict and set(route) == {
        'version', 'project', 'instance', 'generation', 'source', 'signal', 'head', 'registration'
    } and type(route['version']) is int and route['version'] == 2
        and route['source'] in TYPES and route['signal'] in SIGNALS, INVALID)
    for field in ('project', 'instance'):
        _uuid(route[field])
    from .storage.sqlite import _token
    _token(route['generation'])
    ref = ObjectRef.parse(route['head'])
    require(ObjectRef.parse(route['registration']).kind == 'workspace.registration', INVALID)
    if route['source'] == 'managed':
        require(ref.kind == 'managed.submission' and route['signal'] == 'review', INVALID)
    elif route['source'] == 'protected':
        from .scoped_git_records import WORK_HEAD_KINDS
        require(ref.kind in WORK_HEAD_KINDS, INVALID)
    else:
        require(ref.kind == ('group.review' if route['source'] == 'group' else 'work.head'), INVALID)
    return ref


def fingerprint(route):
    return hashlib.sha256(canonical_bytes(route)).hexdigest()


def _head_key(source, work):
    if source == 'managed':
        from .managed_records import PREFIX
        from .storage.sqlite import _token
        _token(work)
        return PREFIX + work
    if source == 'protected':
        from .scoped_git_records import PREFIX
        from .storage.sqlite import _token
        _token(work)
        return PREFIX + work
    if source == 'group':
        from .group_records import key
        return key(work)
    return work_key(work)


def _ordinary_review_fields(home, root, plan, result, load):
    from pathlib import Path
    from .bodies import body_bytes, descriptor
    from .codec import RecordError
    from .knowledge_longtext import LOCAL_TEXT_LIMIT
    from .knowledge_protection import PROTECTION_UNAVAILABLE, ProtectedSources
    from .maps import map_get

    try:
        protected = ProtectedSources(home.root, home.files)
        changed = result.payload['changed']
        if not (protected.paths or protected.digests):
            return dict(summary=result.payload['summary'], files=changed)
        before, after = link(plan, 'before'), link(result, 'after')
        visible = []
        remaining = LOCAL_TEXT_LIMIT
        for relative in changed:
            try:
                target = Path(root) / relative
                protected.check(target)
                if protected.digests:
                    for mapping in (before, after):
                        body = map_get(mapping, relative, load)
                        if body is not None:
                            proof = descriptor(body, load(body))
                            digest = proof.payload['sha256']
                            protected.check(target, digest)
                            # Apply the same BOM and newline check as source lookup
                            # to verified submission bytes, never to live working files.
                            size = proof.payload['size']
                            require(size <= remaining, PROTECTION_UNAVAILABLE)
                            remaining -= size
                            protected.check_contents(target, b''.join(body_bytes(body, load)), digest)
            except RecordError as error:
                if str(error) != 'knowledge-protected-path':
                    raise
                continue
            visible.append(relative)
        fields = dict(files=visible)
        if len(visible) == len(changed):
            fields['summary'] = protected.scrub(result.payload['summary'])
        return fields
    except RecordError as error:
        return {"protection_unavailable":True} if error.code == PROTECTION_UNAVAILABLE else {}
    except OSError:
        return {}


def _read(records, source, ref, *, ordinary_review=None):
    """Read record metadata without review bodies, credentials or restored names."""
    if source == 'ordinary':
        head, plan, result, _ = head_summary(ref, records.load)
        p = head.payload
        current = dict(title=p['title'], state=p['phase'])
        if result:
            current['revision'] = result.payload['revision']
            if ordinary_review and p['phase'] == 'review':
                home, root = ordinary_review
                current.update(_ordinary_review_fields(home, root, plan, result, records.load))
        return p['work'], p['workspace'], current
    if source == 'managed':
        service = WorkService(records, None)
        require(ref.kind == 'managed.submission', INVALID)
        active = service._object(link(service._object(ref), 'active'))
        plan = service._object(link(active, 'plan'))
        enrolled = service._object(link(plan, 'enrollment'))
        return plan.payload['work'], enrolled.payload['workspace'], dict(
            title=plan.payload['title'], state='review', revision=1)
    if source == 'protected':
        from .scoped_git_records import read_work_chain
        service = WorkService(records, None)
        cache = {}

        def inspect(pointer):
            if pointer not in cache:
                cache[pointer] = service._object(pointer)
            return cache[pointer]

        cursor = inspect(ref)
        for _ in range(12):
            if cursor.ref.kind == 'scoped-git.plan':
                break
            cursor = inspect(link(cursor, 'approval' if cursor.ref.kind == 'scoped-git.revision' else 'previous'))
        require(cursor.ref.kind == 'scoped-git.plan', INVALID)
        plan = cursor.payload
        chain = read_work_chain(ref, plan['work'], inspect)
        registration = link(service._object(link(cursor, 'enrollment')), 'registration')
        workspace = service._object(registration).payload['workspace']
        state = {'submission': 'review', 'acceptance': 'completed', 'released': 'released',
                 'abandoned': 'paused'}.get(ref.kind.split('.')[-1], 'active')
        title = (ui_text('가명 사본 Work', 'Pseudonymous copy Work')
                 if 'pseudonym_grant' in plan else plan['title'])
        current = dict(title=title, state=state)
        if 'submission' in chain:
            current['revision'] = chain['revision'].payload['number'] if 'revision' in chain else 1
        return plan['work'], workspace, current
    from .group_records import plan_for
    plan = plan_for(ref, records.load)
    return plan.payload['group'], plan.payload['destination'], dict(
        title=ui_text('병렬 작업 통합 결과', 'Combined Work results'),
        state='review' if ref.kind == 'group.review' else 'active')



def _group_current(records, original, selected, group):
    from . import group_records as groups
    from .effects import PENDING
    from .maps import read_map

    load = records.load
    plan = groups.plan_for(original, load)
    if selected is None or groups.plan_for(selected, load).ref != plan.ref:
        dissolution = records.head('group-dissolved:' + group)
        if dissolution is not None:
            dissolved = groups.get(dissolution, load)
            if dissolved.payload['group'] == group and link(dissolved, 'plan') == plan.ref:
                return {'state': 'dissolved'}, dissolution
        return {}, dissolution

    record = groups.get(selected, load)
    if selected.kind == 'group.effect':
        state = record.payload['state']
        require(state != 'pending' or records.head(PENDING) == selected, INVALID)
        return {'state': state}, None
    if selected.kind == 'group.review':
        candidate = groups.get(link(record, 'candidate'), load)
        heads = groups.member_refs(candidate, 'head', plan, load)
        stale = any(records.head(work_key(work)) != head
                    for work, head in zip(plan.payload['works'], heads, strict=True))
        evidence = read_map(link(record, 'evidence'), load)
        blocked = any(not groups.passed(groups.get(record_ref, load)) for record_ref in evidence.values())
        return {'state': 'checks-required' if stale or blocked else 'review'}, None
    return {'state': 'planned' if selected.kind == 'group.plan' else 'active'}, None


def _origin(home, digest, client):
    from .notice_origin import _caller, _DIRECTORY, _digest
    session = _caller(client, os.environ)
    if not session:
        return
    item = dict(version=1, key=digest, client=client, session_id=session)
    item['digest'] = _digest(item)
    directory = home.root / _DIRECTORY
    if not directory.exists():
        home.files.create_directory(directory)
    home.files.private_directory(directory)
    home.files.create(directory / (digest + '.json'), canonical_bytes(item))


def _publish(entry, route, client):
    from . import notice_dispatch

    home = entry.home
    validate(route)
    digest = fingerprint(route)
    event = digest[:32]
    directory = home.root / 'notice-events'
    path = directory / (event + '.json')
    files = home.files
    if home.os_name == 'windows':
        if directory.exists():
            files.private_directory(directory)
            if files.exists(path):
                return 'already-attempted'
        if preference(home) != 'auto':
            return 'skipped'
        # Use the existing lease here. Delivery verifies the selection again.
        from .notice_manager import receiver
        from .notice_defaults import windows_setup_hint
        try:
            port = receiver(home)
            port.check(port.receiver_identity, selected=entry.lease.verified)
        except (OSError, ValueError):
            import sys
            print(windows_setup_hint(), file=sys.stderr)
            return 'skipped'
    with files.exclusion(home.root / 'management.lock', timeout=0.15):
        if preference(home) != 'auto':
            return 'skipped'
        if not directory.exists():
            files.create_directory(directory)
        files.private_directory(directory)
        if files.exists(path):
            return 'already-attempted'
        # This remains the durable attempt even if delivery is interrupted.
        files.create(path, canonical_bytes(route))
        if client:
            try:
                _origin(home, digest, client)
            except Exception:
                pass
        nonce = notice_dispatch.prepare(home, digest)
    return notice_dispatch.start(entry, event, nonce)


def _send(entry, store, workspace, source, work, signal, value, client):
    from .group_records import member_key
    if preference(entry.home) != 'auto':
        return 'skipped'
    with store._read_snapshot() as records:
        if source == 'ordinary' and records.head(member_key(work)) is not None:
            return 'skipped'
        ref = records.head(_head_key(source, work))
        if ref is None:
            return 'skipped'
        owner, ws, view = _read(records, source, ref)
        require(owner == work and ws == workspace.workspace, INVALID)
        registration = records.head(workspace_key(ws))
        if signal == 'decision' and view['state'] in ('completed','released','discarded','review'):
            return 'skipped'
        if signal == 'review':
            require(view['state'] == 'review', INVALID)
            if source == 'ordinary':
                require(value['receipt'] == WorkService(records, None)._receipt('accept', work, ref), INVALID)
            elif source in ('protected', 'managed'):
                require(value['submission'] == ref.sha256, INVALID)
        if source == 'group':
            require(value['head'] == ref.sha256 and ref.kind == 'group.review', INVALID)
        route = dict(version=2, project=store.project, instance=store.instance, generation=store.generation,
                     signal=signal, source=source, head=ref.as_dict(), registration=registration.as_dict())
    return _publish(entry, route, client)


def group_result(entry, store, workspace, value, *, client=None):
    try:
        failed = (value.get('state') == 'checks-required' and not value.get('stale')
                  and any(c.get('status') in ('blocked', 'failed') for c in value.get('checks', ())))
        if value.get('state') == 'review' or failed:
            return _send(entry, store, workspace, 'group', value['work_group'],
                         'review' if value['state'] == 'review' else 'blocked', value, client)
    except Exception:
        return 'unknown'


def _blocking(args, value):
    note = value.get('interruption') or {}
    if not value.get('error') or note.get('work') != args.work:
        return False
    if value['error'] in ('invalid-command-input', 'invalid-check-report', 'invalid-checks',
                          'stale-result-receipt', 'result-not-awaiting-review'):
        return False
    if args.group == 'ordinary':
        return (note.get('next_action') in ('attribute-changes', 'compare-and-resubmit')
                or (note.get('new_review') == 'none' and value['error'] in (
                    'plan-baseline-changed', 'access-denied', 'workspace-access-unavailable',
                    'outside-scope-change', 'reviewed-files-changed', 'external-effect-pending')))
    return (note.get('work_state') in ('abandoned', 'start', 'session', 'effect')
            or note.get('next_action') in ('resolve-start', 'check-local-mask',
                                           'check-codex-and-start', 'check-records-and-submit',
                                           'prepare-codex-search', 'restore-codex-and-start',
                                           'restore-codex-and-submit'))


def after(entry, store, workspace, args, value):
    """Only called by the installed CLI. Delivery already has its own v1 transaction."""
    try:
        if entry is None or store is None or not isinstance(value, dict):
            return
        op = args.group, getattr(args, 'action', None)
        if op == ('group', 'check'):
            return group_result(entry, store, workspace, value,
                                client=getattr(args, 'notice_client', None))
        if op == ('work', 'attention'):
            source, signal = args.work_kind, 'decision'
        elif op == ('managed', 'submit') and value.get('state') == 'submission':
            source, signal = 'managed', 'review'
        elif args.group in ('ordinary', 'scoped-git') and args.action in ('submit', 'start', 'accept'):
            source = 'ordinary' if args.group == 'ordinary' else 'protected'
            if _blocking(args, value):
                signal = 'blocked'
            elif args.action == 'submit' and value.get('state') in ('review','submission'):
                signal = 'review'
            elif args.action == 'start' and value.get('state') == 'abandoned':
                signal = 'blocked'
            else:
                return
        else:
            return
        return _send(entry, store, workspace, source, args.work, signal, value,
                     getattr(args, 'notice_client', None))
    except Exception:
        # No failure in the optional OS path may turn a committed Work into a retry.
        return 'unknown'


def details(home, entry, store, route, *, original_only, chat_view):
    """The event points to a local immutable record, never to a file to execute."""
    from .codec import decode_envelope
    from .workspace import LocalWorkspace
    from .cli import read_locator
    ref = validate(route)
    require((store.project, store.instance, store.generation) ==
            (route['project'], route['instance'], route['generation']), 'notice-instance-changed')
    source = route['source']
    registration = ObjectRef.parse(route['registration'])
    with store._read_snapshot() as records:
        signal = route['signal']
        binding = workspace_payload(decode_envelope(registration, records.load(registration)).payload)
        ordinary_review = (home, binding.root.path) if source == 'ordinary' and signal == 'review' and not original_only else None
        work, ws, original = _read(records, source, ref, ordinary_review=ordinary_review)
        require(binding.workspace == ws, INVALID)
        require(signal != 'review' or original['state'] == 'review', INVALID)
        original.update(kind='automatic', signal=signal, source=source)
        if original_only:
            return original
        current_ref = records.head(_head_key(source, work))
        current = {}
        dissolution = None
        if source == 'group':
            current, dissolution = _group_current(records, ref, current_ref, work)
        elif current_ref and source == 'managed' and current_ref.kind != 'managed.submission':
            current = dict(state='completed' if current_ref.kind == 'managed.acceptance' else 'unknown')
        elif current_ref == ref:
            current = {k:original[k] for k in ('state','revision') if k in original}
        elif current_ref:
            name, current_ws, current = _read(records, source, current_ref)
            require(name == work and current_ws == ws, INVALID)
        same = records.head(workspace_key(ws)) == registration
    connected = False
    chat = None
    if same:
        try:
            from pathlib import Path
            root = Path(binding.root.path)
            from .managed_entry import observation_git_for
            git = observation_git_for(entry, root)
            local = LocalWorkspace(store, root, ws, git=git, locator_reader=lambda:read_locator(root,git))
            local.verify()
            connected = True
            if chat_view:
                from .notice_origin import _DIRECTORY, _read as read_origin
                directory = home.root / _DIRECTORY
                home.files.private_directory(directory)
                key = fingerprint(route)
                info, _ = read_origin(home.files, directory / (key + '.json'), key)
                chat = dict(client=info['client'], session_id=info['session_id'], directory=str(root))
        except (OSError, ValueError):
            pass
    require(store.head(_head_key(source, work)) == current_ref, 'notice-current-state-changed')
    if dissolution is not None:
        require(store.head('group-dissolved:' + work) == dissolution, 'notice-current-state-changed')
    if connected and store.head(workspace_key(ws)) != registration:
        connected, chat = False, None
    if not connected:
        original.pop('summary', None)
        original.pop('files', None)
        original.pop('protection_unavailable', None)
    answer = dict(work=work, original=original, current=current, workspace_connected=connected,
                  next_action='review_in_project' if connected else 'reconnect_project', click_accepts=False)
    if chat_view:
        answer['chat'] = chat
    return answer


def presentation(original, current, connected):
    from .presentation import notice_revision_line
    from .notice_routes import _WORK_STATES, _UNKNOWN_STATE
    signal = original['signal']
    status, result = {
        'review': (('검토할 결과가 있어요', 'Ready for review'),
                   ('제출한 결과를 확인해 주세요. 이 알림으로 수락되지는 않습니다.',
                    'Review the submitted result. This notification does not accept it.')),
        'decision': (('결정이 필요해요', 'Your decision is needed'),
                     ('작업을 계속하려면 확인이 필요합니다.', 'Check the question before continuing.')),
        'blocked': (('작업 확인이 필요해요', 'Work needs attention'),
                    ('작업 중 문제가 발생했습니다. 다시 실행하기 전에 진행 상태를 확인해 주세요.',
                     'Something went wrong. Check progress before trying again.')),
    }[signal]
    label = ui_text(*status)
    if current is not None:
        earlier = (original.get('revision') or 0) < (current.get('revision') or 0)
        if earlier:
            label = ui_text('이전 판 알림', 'Earlier revision')
        if signal == 'review' and current.get('state') == 'active' and not current.get('revision'):
            label = ui_text('수정 중 · 새 검토판 없음', 'Revising · No new review yet')
        elif earlier or current.get('state') != 'review' or signal != 'review':
            if signal == 'review' and original.get('source') == 'group':
                label = ui_text('알림 당시 검토판', 'Review at notification time')
            label += ' · ' + ui_text(*_WORK_STATES.get(current.get('state'), _UNKNOWN_STATE))
    action = ui_text('프로젝트 대화에서 이 작업의 검토판과 다음 단계를 확인하세요.',
                     'Open the review and next steps in the project conversation.')
    if signal != 'review':
        action = ui_text('프로젝트 대화에서 중단 이유와 다음에 할 일을 확인하세요.',
                         'Check the reason and next steps in the project conversation.')
    if connected is False:
        action = ui_text('프로젝트 연결을 확인한 뒤 이 작업을 열어 주세요.',
                         'Check the project connection and open this Work.')
    files = original.get('files', [])
    review = ui_text('알림 당시의 기록입니다.', 'This is the record at notification time.')
    if original.get('protection_unavailable'):
        from .knowledge_protection import protection_message

        review = protection_message(ui_text)
    return dict(version=1, tone='review' if signal == 'review' else 'attention',
                title=original['title'], status=label,
                revision=notice_revision_line(original, current) or '',
                result=original.get('summary') or ui_text(*result),
                source_impact=ui_text('프로젝트에 반영됐는지는 이 Work에서 확인하세요.',
                                      'Check this Work to see whether its changes were applied to the project.'),
                review=review,
                files=files[:20], additional_files=max(len(files) - 20, 0), next_action=action)
