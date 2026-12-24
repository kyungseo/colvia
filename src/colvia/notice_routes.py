"""Private native event-ID routing; an event is a pointer, never authority.

Only a supplied receiver port can emit. This module does not register apps,
request OS grants or start a process. Detail reads revalidate the retained event
and distinguish its original result from current state, even after disconnection.
"""
from pathlib import Path
import hashlib,re,uuid
from .codec import canonical_bytes,decode_canonical,decode_envelope,ObjectRef,RecordError,require
from .binding import _uuid
from .storage.sqlite import _token
from .records import link
from .connection import workspace_payload
from .work import WorkService
from .workspace import LocalWorkspace
from .delivery.service import DeliveryService
from .delivery.notices import Notices
from .ui_language import ui_text


def route_value(value):
    if type(value) is dict and value.get('version') == 2:
        from .auto_notice import validate
        return validate(value)
    require(type(value) is dict and set(value)=={'version','project','instance','delivery','event','receiver'} and
            type(value['version']) is int and value['version']==1,'notice-route-invalid')
    _uuid(value['project']);_uuid(value['instance']);_token(value['delivery'])
    ref=ObjectRef.parse(value['event'])
    require(ref.kind=='notice.event' and ref.version==1,'notice-route-event-invalid')
    receiver=value['receiver']
    require(type(receiver) is dict and set(receiver)=={'id','version'} and type(receiver['version']) is int and receiver['version']>=1,'notice-route-receiver-invalid')
    _token(receiver['id']);return ref


class UnavailableWorkspace:
    def __init__(self,code='workspace-access-unavailable'):self.workspace='unavailable';self.code=code
    def verify(self):raise RecordError(self.code)
    def selected(self,*_):raise RecordError(self.code)


class NoticeRoutes:
    def __init__(self,home):self.home=home;self.files=home.files;self.root=home.root/'notice-events'
    def persist(self,route):
        value=dict(version=1,**route);route_value(value)
        with self.files.exclusion(self.home.root/'management.lock'):
            if not self.root.exists():self.files.create_directory(self.root)
            self.files.private_directory(self.root)
            event=uuid.uuid4().hex;self.files.create(self.root/(event+'.json'),canonical_bytes(value))
        return event
    def read(self,event):
        require(type(event) is str and re.fullmatch('[0-9a-f]{32}',event),'notice-event-id-invalid')
        self.files.private_directory(self.root)
        value=decode_canonical(self.files.read(self.root/(event+'.json')))
        route_value(value)
        if value['version'] == 2:
            from .auto_notice import fingerprint
            require(fingerprint(value)[:32] == event, 'notice-route-changed')
        return value
    def details(self,event,entry,*,original_only=False,route_digest=None,chat_view=False):
        from .managed_entry import ManagedAuthority, ManagedEntry
        from .cli import read_locator
        value=self.read(event);ref=route_value(value)
        if route_digest is not None or original_only:
            require(hashlib.sha256(canonical_bytes(value)).hexdigest()==route_digest,'notice-route-changed')
        same_entry = entry if isinstance(entry, ManagedEntry) and entry.home is self.home else None
        authority = ManagedAuthority(self.home.root / 'authorities' / value['project'],
            project=value['project'], slots=self.home.slots, pointer=entry.pointer,
            files=self.files, _entry=same_entry, management_root=self.home.root)
        store = authority.store(readonly=True)
        try:
            require(store.instance==value['instance'],'notice-instance-changed')
            if value['version'] == 2:
                from .auto_notice import details as automatic_details
                return automatic_details(self.home, entry, store, value,
                                         original_only=original_only, chat_view=chat_view)
            with store.read_snapshot() as records:
                historical = Notices(DeliveryService(WorkService(records, UnavailableWorkspace())))
                recorded, request, original = historical.original_details(
                    value['delivery'], project=value['project'], instance=value['instance'], event_ref=ref)
                require(recorded.payload['receiver'] == value['receiver'], 'notice-receiver-mismatch')
                if original_only:
                    return original
                registration_ref = link(request, 'registration')
                registration = decode_envelope(registration_ref, records.load(registration_ref))
                workspace = workspace_payload(registration.payload)
                work = request.payload['work']
            service = WorkService(store, UnavailableWorkspace())
            try:
                root=Path(workspace.root.path)
                from .managed_entry import observation_git_for
                git=observation_git_for(entry, root)
                service.workspace=LocalWorkspace(store,root,workspace.workspace,git=git,locator_reader=lambda:read_locator(root,git))
            except (OSError,RecordError) as exc:
                service.workspace=UnavailableWorkspace(exc.code if isinstance(exc,RecordError) else 'workspace-access-unavailable')
            notices = Notices(DeliveryService(service))
            from .delivery.service import notice_key
            for _ in range(2):
                before = store.root().ref
                details = notices.current_details(work, original)
                # A workspace refusal cannot conceal retirement or a route change.
                require(store.head(notice_key(value['delivery'])) == ref, 'notice-route-mismatch')
                if chat_view:
                    from .notice_origin import resolve
                    details['chat'] = (resolve(self.home, store, request, service.workspace)
                                       if details['workspace_connected'] else None)
                if store.root().ref == before:
                    return details
            raise RecordError('notice-current-state-changed')
        finally:store.close()


class RoutedReceiver:
    """Adapt Core route fields to the native receiver's opaque 32-hex event ID."""
    def __init__(self,routes,receiver):self.routes=routes;self.receiver=receiver
    def check(self,identity):self.receiver.check(identity)
    def emit(self,route):
        try:
            event=self.routes.persist(route)
        except (OSError, RecordError):
            # The receiver has not been called, so no OS notification can exist.
            return 'failed'
        # Exceptions and lost acknowledgements are handled by Notices.emit;
        # neither route creation nor an old event ever authorizes re-emission.
        if hasattr(self.receiver, 'emit_bound'):
            digest = hashlib.sha256(canonical_bytes(dict(version=1, **route))).hexdigest()
            return self.receiver.emit_bound(event, digest)
        return self.receiver.emit(event)


_WORK_STATES = {
    'planned': ('진행 승인 대기', 'Awaiting approval'),
    'active': ('진행 중', 'In progress'),
    'review': ('결과 검토 대기', 'Awaiting review'),
    'completed': ('결과 수락 완료', 'Accepted'),
    'paused': ('일시정지', 'Paused'),
    'discarded': ('폐기', 'Discarded'),
    'pending': ('반영 진행 또는 재개 필요', 'Applying or needs resume'),
    'cancelled': ('반영 취소', 'Application cancelled'),
    'dissolved': ('병렬 작업 해제', 'Group dissolved'),
    'checks-required': ('통합 결과 다시 확인', 'Needs checks'),
}
_UNKNOWN_STATE = ('현재 상태 확인 필요', 'Current state unconfirmed')
_EXECUTION = {
    'completed': ('neutral', ('실행 종료', 'Finished'), ('실행을 마쳤습니다.', 'Execution finished.')),
    'interrupted': ('attention', ('실행 중단', 'Interrupted'), ('실행이 중단됐습니다.', 'Execution was interrupted.')),
    'revoked-before-launch': ('attention', ('시작 전 승인 취소', 'Approval withdrawn before start'),
                              ('승인이 취소되어 실행을 시작하지 않았습니다.', 'Execution did not start because approval was withdrawn.')),
    'operator-resolved-unknown': ('attention', ('실행 결과 확인 필요', 'Execution outcome unconfirmed'),
                                  ('미확인 실행을 정리했습니다. 원래 실행의 결과는 확인할 수 없습니다.',
                                   'The unresolved execution was closed. Its original outcome is still unknown.')),
}


def notice_presentation(original, current=None, *, connected=None):
    """Bound text fields for an owner-local renderer. All actions stay read-only."""
    from .presentation import notice_revision_line

    if original.get('kind') == 'automatic':
        from .auto_notice import presentation
        return presentation(original, current, connected)
    result = original.get('summary')
    if original.get('kind') == 'executed':
        tone, label, message = _EXECUTION.get(original.get('status'), (
            'attention', ('실행 결과 확인 필요', 'Execution outcome unconfirmed'),
            ('실행이 끝났는지 확인할 수 없습니다.', 'Could not confirm that execution finished.')))
        state = ui_text(*_WORK_STATES.get((current or {}).get('state'), _UNKNOWN_STATE))
        status = ui_text(*label) + f' · Work {state}'
        fallback = ui_text(*message)
        title = original.get('title') or (current or {}).get('title') or ui_text('맡긴 작업 실행', 'Delegated Work execution')
        effect = original.get('document_write_effect')
        source_impact = ui_text(*{
            'none': ('이번 실행에서 문서 쓰기는 기록되지 않았습니다. 프로젝트 원본 반영 여부는 별도입니다.',
                     'No document writes were recorded in this run. Check the project files separately.'),
            'applied': ('문서 쓰기 결과를 기록했습니다. 프로젝트 원본 반영 여부는 별도 확인이 필요합니다.',
                        'Document writes were recorded. Check the project files separately to confirm what was applied.'),
        }.get(effect, ('문서 변경과 프로젝트 원본 반영 여부를 확인할 수 없습니다.',
                       'Document changes and application to the project files could not be confirmed.')))
        review = (ui_text('이번 실행에서 새 검토판을 제출하지 않았습니다.', 'This run did not submit a new review.')
                  if original.get('work_submitted') is False else
                  ui_text('이번 실행의 제출 여부를 확인할 수 없습니다.', 'Could not confirm whether this run submitted a review.'))
    else:
        title = original.get('title') or ui_text('맡긴 작업 결과', 'Delegated Work result')
        state = (current or original).get('state')
        status = ui_text(*_WORK_STATES.get(state, _UNKNOWN_STATE))
        tone = 'review' if state == 'review' else 'neutral'
        notified, latest = original.get('revision'), (current or {}).get('revision')
        if type(notified) is int and type(latest) is int and notified < latest:
            status = ui_text('이전 판 알림', 'Earlier revision') + ' · ' + status
        has_review = notified is not None
        if has_review:
            fallback = ui_text('이 알림에 연결된 검토판을 확인할 수 있습니다.', 'You can read the review linked to this notification.')
            review = ui_text('이 알림에 연결된 검토판을 표시합니다.', 'Showing the review linked to this notification.')
        else:
            fallback = ui_text('이 알림에 연결된 결과 요약이 없습니다.', 'This notification has no result summary.')
            review = ui_text('이 알림에 연결된 검토판이 확인되지 않았습니다.', 'No review was confirmed for this notification.')
        match = (current or {}).get('current_matches')
        source_impact = ui_text(*{
            True: ('현재 파일이 확인한 결과와 일치합니다.', 'The current files match the reviewed result.'),
            False: ('현재 파일이 검토한 결과와 달라졌습니다.', 'The current files differ from the reviewed result.'),
        }.get(match, ('현재 파일과 프로젝트 원본 반영 여부를 아직 확인하지 못했습니다.',
                      'The current files and application to the project have not been verified.')))
    if connected is False:
        tone = 'attention'
        status = ui_text('프로젝트 연결 확인 필요', 'Check the project connection') + ' · ' + status
        next_action = ui_text(
            '프로젝트 연결을 확인한 뒤 채팅에서 이 작업의 기록을 열어 주세요. 이 창에 해당 알림에 남은 기록을 표시합니다.',
            'Check the project connection, then open this Work in chat. This window displays the record saved with the notification.')
    elif connected is None:
        next_action = ui_text('현재 Work 상태와 연결을 확인하고 있습니다.', 'Checking the current Work and project connection.')
    elif original.get('kind') == 'executed':
        next_action = ui_text('프로젝트 채팅에서 이 작업의 실행 기록과 현재 파일 상태를 확인해 주세요.',
                              'Check this Work’s execution record and current project files in chat.')
    else:
        next_action = ui_text('프로젝트 채팅에서 “이 작업의 결과와 내가 확인할 부분을 보여줘”라고 요청하세요.',
                              'Ask in the project chat, “Show me the result of this Work and what I should review.”')
    files = original.get('files') or []
    return {
        'version':1, 'tone':tone, 'title':title, 'status':status,
        'revision':notice_revision_line(original,current) or '',
        'result':result or fallback,'source_impact':source_impact,'review':review,
        'files':files[:20], 'additional_files':max(len(files)-20,0), 'next_action':next_action,
    }


def notice_text(view):
    lines = [view['title']]
    if view['revision']:
        lines.append(view['revision'])
    lines.extend([view['status'],'',view['result'],view['source_impact'],view['review']])
    if view['files']:
        lines.extend(['', ui_text('결과 파일', 'Result files'), *['• '+name for name in view['files']]])
        if view['additional_files']:
            additional = view['additional_files']
            lines.append(ui_text(f'그 밖의 파일 {additional}개는 프로젝트에서 확인하세요.',
                                 f'See the project for {additional} additional files.'))
    lines.extend(['',view['next_action'],ui_text('이 화면은 작업 기록 열람 전용입니다.', 'This window is read-only.')])
    return '\n'.join(lines)


def detail_text(value):
    return notice_text(notice_presentation(value['original'],value['current'],
                                           connected=value['workspace_connected']))
