"""Concise human output; machine receipts and source paths require explicit JSON."""
import json

from .pseudonym_limits import PSEUDONYM_RESULT_LIMIT
from .guide_topics import TOPIC_NAMES
from .failure_guidance import CODEX_MODERATION_STOP, MAC_CLAUDE_LOGIN_REQUIRED, fallback, is_mac_claude_failure, specific
from .codex_copy_diagnostics import MODERATION_FAILURES
from .ui_language import ui_language, ui_text


def _diagnostic_item(item):
    label={'addition':'추가','modification':'수정','deletion':'삭제','proof-mismatch':'대조 근거 불일치'}.get(item['change'],'변경 확인 필요')
    if ui_language() == 'en':
        label = {'addition':'Added','modification':'Modified','deletion':'Deleted',
                 'proof-mismatch':'Evidence mismatch'}.get(item['change'],'Check change')
    line=item['path']+' — '+label
    if item.get('peer_title'):line+=' — '+item['peer_title']
    requirement={'match-peer-submission':'대조한 제출본과 다시 일치해야 함','unchanged-from-original':'원래 작업 기준과 일치해야 함','separate-scope-decision':'별도 범위 확인 필요'}.get(item.get('requirement'))
    if ui_language() == 'en':
        requirement = {'match-peer-submission':'Must match the other submission',
                       'unchanged-from-original':'Must match the original',
                       'separate-scope-decision':'Check scope separately'}.get(item.get('requirement'))
    return line+(' — '+requirement if requirement else '')


def _printable(value):
    return ''.join(c if c.isprintable() else '\\u%04x' % ord(c) for c in str(value))


def display_path(value):
    """Preserve native backslashes while escaping terminal control characters."""
    return '"'+_printable(value)+'"'


_CREDENTIAL_LABELS = {
    'key-or-token': '키·토큰',
    'url-credential': 'URL에 넣은 비밀번호',
    'npm-auth-literal': '.npmrc 인증값',
    'credential-assignment': '설정에 직접 적은 비밀값',
}


def credential_finding_detail(finding):
    parts = [display_path(finding['location'])]
    if finding['line'] is not None:
        parts.append(f"{finding['line']}행")
    label = _CREDENTIAL_LABELS.get(finding['category'])
    if label:
        parts.append(label)
    return ', '.join(parts)


_RELATION_STATES = {
    'revision':'수정 요청', 'effect':'반영 확인 중', 'abandoned':'실행 중단', 'released':'현재 파일 유지',
    'planned':'계획', 'approved':'범위 승인됨', 'active':'작업 중', 'review':'결과 검토 중',
    'completed':'수락 완료', 'paused':'일시정지', 'discarded':'폐기', 'open':'검토 후보', 'dismissed':'후보에서 제외됨',
    'unavailable':'현재 상태 확인 불가', 'plan-changed':'이전 계획에 대한 연결',
    'record-changed':'이후 후보 기록이 변경됨',
}


FILE_STATUS = {'unchanged':'동일','changed':'변경','created':'생성','deleted':'삭제','unavailable':'확인 불가'}


def _relation(title,identifier,state):
    return display_path(title)+' ('+identifier+') · '+_RELATION_STATES.get(state,'상태 확인 필요')


def _followup_text(value):
    choice=value['choice']
    if not value['recorded']:return '후속 선택을 기록한 적이 없습니다.'
    if choice=='none':line='후속 작업 없음으로 기록했습니다.'
    elif choice=='undecided':line='후속 결정을 미뤘습니다.'
    else:
        label={'candidate':'후속 후보', 'work':'후속 Work'}[choice]
        line=label+' '+_relation(value['target_title'],value['target'],value['target_state'])
    if value.get('source_state')=='plan-changed':line='이전 계획에 남긴 선택 · '+line
    elif value.get('source_state')=='unavailable':line='현재 원래 Work를 확인할 수 없음 · '+line
    if choice=='candidate':line+=' 이 후보를 진행하려면 Work와 승인 범위를 먼저 확인하세요.'
    if choice=='work':line+=' 실행할 때는 해당 Work의 승인 기록을 확인하세요.'
    return line


def notice_revision_line(original, current=None):
    revision = original.get('revision')
    if revision is None:
        return None
    line = ui_text(f'알림 당시 {revision}판', f'Notified revision {revision}')
    if current is None:
        return line
    shown = current.get('revision')
    if shown is None:
        return line + ui_text(' · 현재 제출판 확인 필요', ' · Current revision unconfirmed')
    return line + ui_text(f' · 현재 {shown}판', f' · Current revision {shown}')


_LIMIT_GUIDANCE = {
    'managed-regular-input-required': (
        '입력 파일을 확인할 수 없습니다. 파일이 있는지, 실행 권한이 없는 일반 파일인지, 4 MiB 이하인지 확인하세요.',
        'Check that the input exists and is a regular, non-executable file no larger than 4 MiB.'),
    'scoped-git-file-bytes': (
        '보호 Work의 파일 하나가 4 MiB를 넘습니다. 편집한 사본이 있다면 보관하고 큰 파일을 나눌 수 있는지 확인하세요.',
        'A file in this protected Work exceeds 4 MiB. Keep any edited copy and check whether you can split the file.'),
    'scoped-git-total-bytes': (
        '보호 Work에서 함께 처리할 파일이 총 32 MiB를 넘습니다. 검사에 필요한 입력은 남기고 변경할 파일을 여러 Work로 나누세요.',
        'The files in this protected Work exceed 32 MiB in total. Keep the required check inputs and split the changes across Works.'),
    'scoped-git-target-limit': (
        '보호 Work의 변경 대상 수를 확인하세요. 일반 편집은 1~8개, 확장 편집은 1~64개 경로를 지정하세요. 이름 변경은 두 경로로 셉니다.',
        'Check the number of paths in this protected Work. Select 1–8 paths for basic edits or 1–64 for expanded edits. A rename counts as two paths.'),
    'scoped-git-check-output-limit': (
        '검사 결과가 너무 길어 검사를 끝내지 못했습니다. 필수 검사는 유지하고 출력 분량을 줄인 뒤 다시 검사하세요.',
        'The check produced too much output. Keep all required checks, reduce their output and run them again.'),
    'scoped-git-mac-pptx-live-boundary-unproven': (
        '이 Mac에서 가명 사본을 안전하게 처리할 실행 환경을 확인하지 못했습니다. 원본을 채팅에 올리지 마세요. Colvia에서 가명 사본에 필요한 도구와 연결 상태를 확인하세요.',
        'Colvia could not verify the environment for the pseudonym copy on this Mac. Keep the original out of chat. Check the required tools and connection in Colvia.'),
    'body-size-limit': (
        '본문 하나의 크기를 확인하세요. 파일 하나당 256 MiB까지 처리할 수 있습니다. 큰 파일을 나눠 주세요.',
        'Check the size of each file. Split any file larger than 256 MiB.'),
    'submission-body-limit': (
        '제출할 본문 합계가 1 GiB를 넘습니다. 파일을 여러 Work로 나눠 주세요.',
        'The submission exceeds 1 GiB. Split the files across Works.'),
    'knowledge-selection-limit': (
        '검색할 자료나 공유 설정을 확인하세요. 검색 대상에서 문서 또는 폴더를 선택하거나 공유 설정을 다시 확인하세요.',
        'Check the search sources or sharing settings. Select a document or folder, or review the sharing choice.'),
    'knowledge-document-too-large': (
        '이 문서는 현재 검색 범위에서 한 번에 읽기엔 너무 큽니다. 포털에서 문서의 검색 상태를 확인하세요. 필요하면 문서를 나눠서 다시 등록하세요.',
        'This document is too large to read in one pass in this search. Check its status in the portal. If needed, split it and register the parts.'),
    'git-selection-limit': (
        '커밋할 변경 파일 수를 확인하세요. 수락한 변경이 있는지 확인하고 100,000개가 넘으면 작업을 나누세요.',
        'Check for accepted changes to commit. Split the work if it includes more than 100,000 paths.'),
    'git-index-size-limit': (
        'Git 인덱스가 너무 커서 확인할 수 없습니다. 인덱스를 삭제하지 마세요. 저장소 상태와 준비된 변경을 먼저 확인하세요.',
        'The Git index is too large to verify. Keep the index and check the repository status and staged changes.'),
    'export-object-count': (
        '내보낸 항목 수가 검사한 수와 다릅니다. 원본을 보관하고 새로 내보낸 뒤 검증을 마칠 때까지 복구에 사용하지 마세요.',
        'The export count differs from the verified count. Keep the original. Export again and verify the new copy before restoring it.'),
    'manager-project-count-limit': (
        '연결된 프로젝트 목록을 한 번에 확인할 수 없습니다. 기록 폴더는 그대로 두고 관리 도구에서 연결 상태를 확인하세요.',
        'Colvia could not check the entire project list. Keep the records and check project connections in the manager.'),
    'group-member-count-unsupported': (
        '묶어서 처리할 Work 수와 중복을 확인하세요. 서로 다른 Work를 2~8개 선택하세요.',
        'Check the number of Works and remove duplicates. Choose 2–8 distinct Works.'),
    'worktree-count-limit': (
        'Git 작업트리 목록이 너무 커서 확인하지 못했습니다. 저장소의 등록 목록과 사용 중인 작업트리를 먼저 확인하세요.',
        'The Git worktree list is too large to verify. Check the registered worktrees and which ones are in use.'),
}

_FAILURE_GUIDANCE = {
    'scoped-git-claude-shutdown-incomplete': ('Claude 종료 뒤 소유한 프로세스와 통신의 정리를 확인하지 못했습니다.', '현재 Work 상태와 기존 검토판을 확인하세요.'),
    'scoped-git-claude-transport-timeout': ('Claude와의 시작 또는 도구 통신을 정해진 시간 안에 마치지 못했습니다.', '현재 Work 상태와 기존 검토판을 확인하세요.'),
    'scoped-git-claude-provider-exit': ('Claude가 정상 완료를 확인하기 전에 종료됐습니다.', '현재 Work 상태와 기존 검토판을 확인하세요.'),
    'scoped-git-claude-transport-eof': ('Claude와의 통신이 종료됐습니다.', '현재 Work 상태와 기존 검토판을 확인하세요.'),
    'scoped-git-claude-cancelled': ('Claude 보호 Work를 취소했습니다.', '현재 Work 상태와 기존 검토판을 확인하세요.'),
    'scoped-git-codex-connection-closed': ('Codex와의 통신이 종료됐습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'scoped-git-codex-approved-operation-timeout': ('승인한 개별 도구 작업이 정해진 시간에 끝나지 않았습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'scoped-git-windows-claude-process-exited': ('Claude Code가 비정상 종료됐습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'scoped-git-claude-extension-inventory-unproven': ('Claude Code의 내장 플러그인 목록을 확인하지 못해 보호 작업을 시작하지 않았습니다.', 'Claude Code 버전과 보호 도구 준비 상태를 확인하세요.'),
    'scoped-git-claude-extensions-active': ('Claude Code에서 플러그인과 스킬이 모두 꺼졌는지 확인할 수 없어 중단했습니다.', '현재 Work의 진행 상태와 보호 도구 설정을 확인하세요.'),
    'scoped-git-windows-claude-print-start-unproven': ('Claude Code의 보호 시작 조건을 확인하지 못했습니다.', '현재 Work와 기존 검토판을 확인하고 보호 도구 준비 상태를 확인하세요.'),
    'scoped-git-windows-claude-print-result-unproven': ('같은 Claude Code 세션의 정상 완료를 확인하지 못했습니다.', '현재 Work와 기존 검토판을 확인한 뒤 다시 진행할지 결정하세요.'),
    'scoped-git-windows-claude-audit-frame-limit': ('Claude Code의 보호 세션 기록에서 검증할 수 있는 크기를 넘는 항목이 발견됐습니다.', '현재 Work와 기존 검토판을 확인하고, 필요한 경우 큰 도구 출력의 양을 줄여 다시 시도하세요.'),
    'scoped-git-windows-claude-print-output-limit': ('Claude Code의 보호 세션 출력이 확인 가능한 크기를 넘었습니다.', '현재 Work와 기존 검토판을 확인하고 필요한 경우 작업을 나눠 다시 계획하세요.'),
    'scoped-git-windows-claude-child-exit-timeout': ('Claude Code 본체 종료 뒤 일부 자식 프로세스가 제시간에 끝나지 않았습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'scoped-git-windows-claude-cancelled': ('취소 요청으로 Claude Code 실행을 멈췄습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'scoped-git-windows-claude-login-expired': ('Claude Code 로그인이 만료됐습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'scoped-git-windows-claude-observation-failed': ('Claude Code 실행 상태를 더 이상 확인할 수 없었습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'windows-provider-output-closed': ('작업기와의 통신이 종료됐습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'windows-provider-shutdown-timeout': ('작업기 종료 뒤 자식 프로세스나 통신이 제시간에 정리되지 않았습니다.', '기존 검토판과 현재 Work 상태를 확인한 뒤 안내된 곳에서 이어 주세요.'),
    'knowledge-catalog-limit': (
        '검색 포털에 등록할 문서·주제 수 또는 등록 정보의 크기가 한도를 넘었습니다.',
        '기존 등록은 그대로입니다. 등록 목록에서 필요한 문서와 주제만 골라 다시 등록해 주세요.'),
    'observation-entry-limit': (
        '작업 폴더에서 한 번에 검사할 수 있는 항목 수를 넘었습니다.',
        'Work 상태에서 원본과 검토판을 먼저 확인해 주세요.'),
    'scoped-git-claude-transport-timeout': (
        '제한 시간 안에 Claude의 응답을 확인하지 못했습니다.',
        '같은 요청을 다시 보내기 전에 이 Work의 상태를 확인해 주세요.'),
    'scoped-git-check-timeout': (
        '제한 시간 안에 보호 검사를 끝내지 못했습니다.',
        '같은 요청을 다시 보내기 전에 이 Work의 상태를 확인해 주세요.'),
    'scoped-git-input-limit': (
        '이 보호 Work에 지정한 입력 파일 목록이나 개수가 허용 범위와 맞지 않습니다.',
        '이번 작업에 필요한 입력 파일을 골라 계획을 다시 확인해 주세요.'),
    'scoped-git-codex-version-unqualified': (
        '설치된 Codex로 이 보호 Work를 실행할 수 있는지 확인하지 못했습니다.',
        '재설치하기 전에 Colvia의 연결 상태에서 Codex 버전과 실행 경로를 확인해 주세요.'),
    'update-fetch-deadline': (
        '제한 시간 안에 업데이트에 필요한 데이터를 받지 못했습니다.',
        '갱신 상태를 확인한 뒤 연결이 안정될 때 다시 시도해 주세요.'),
    'scoped-git-revision-request-too-long': (
        '수정 요청이 4,096자 한도를 넘었습니다.',
        '이번 판에 반영할 요구를 줄이거나 후속 요청으로 나눠 다시 승인해 주세요.'),
    'scoped-git-codex-work-idle-timeout': (
        'Windows Codex의 작업 진행을 한동안 확인하지 못해 실행을 중단했습니다.',
        '현재 Work 상태를 확인한 뒤 안내된 작업으로 이어 주세요.'),
    'scoped-git-codex-turn-input-too-large': (
        'Windows Codex에 보낼 작업 요청이 통신 크기 한도를 넘었습니다.',
        '한글과 특수문자는 전송 시 여러 바이트를 쓸 수 있습니다. 요청을 줄인 뒤 Work 상태를 확인해 주세요.'),
    'scoped-git-pseudonym-edit-too-large': (
        '가명 편집 요청 한 건이 20 KiB를 넘었습니다.',
        '편집을 구간으로 나누고 마지막으로 확인한 검토판이나 작업 상태에서 이어 주세요.'),
    'scoped-git-pseudonym-result-too-large': (
        f'편집한 가명 결과가 문서당 {PSEUDONYM_RESULT_LIMIT // 1024} KiB를 넘었습니다.',
        '결과를 줄이거나 별도 문서로 나눠 각각 승인한 Work로 진행해 주세요.'),
    'scoped-git-pseudonym-previous-review-unsafe': (
        '직전 가명 검토판이 현재 가림 기준을 통과하지 못해 보내지 않았습니다.',
        '이번 가림 변경은 저장되지 않았습니다. 새 Work에서 가림을 다시 확인하세요. 이전 검토판과 원본은 그대로입니다.'),
    'scoped-git-pseudonym-copy-unproven': (
        '이 Work에 사용할 가명 사본을 확인하지 못했습니다.',
        'Work 기록에서 사본 전달 여부와 편집 상태를 확인하세요.'),
}


def interruption_message(stopped):
    if stopped.get('kind') == 'ordinary':
        title = stopped.get('title')
        lines = [_printable(title)] if title else []
        lines.append(ui_text('멈춘 단계 · ', 'Stopped at · ')+{'start':ui_text('시작', 'Start'),'submit':ui_text('제출', 'Submit'),'accept':ui_text('수락', 'Accept')}[stopped['stage']])
        reason = stopped.get('first_failure')
        guidance = _FAILURE_GUIDANCE.get(reason)
        from .rework import boundary_guidance
        boundary = boundary_guidance(stopped.get('boundary_issue')) if reason == 'outside-scope-change' else None
        if boundary:
            lines.append(boundary[0])
            if stopped.get('approved_path'):
                lines.append(ui_text('승인한 경로 · ', 'Approved path · ') + _printable(stopped['approved_path']))
        elif reason in ('check-report-mismatch', 'confirm-excluded-changes', 'confirm-excluded-instructions', 'ordinary-git-basis-changed', 'excluded-context-changed', 'observation-unstable'):
            lines.append(failure(reason))
        elif message := specific(reason):
            lines.append(message)
        elif reason in _LIMIT_GUIDANCE:
            lines.append(failure(reason))
        elif guidance:
            lines.append(guidance[0] if ui_language() == 'ko' else failure(stopped['first_failure']))
        state = stopped['file_status']
        lines.append({
            'outside-scope-change':ui_text('제출 때 실제 작업 폴더에서 범위 밖 변경을 확인했습니다. 변경의 출처와 이후 파일 상태는 확인이 필요합니다.', 'Colvia found changes outside the approved scope at submission. Verify their source and the current files.'),
            'changes-observed':ui_text('제출 때 실제 작업 폴더를 대조했습니다. 이후 변경 여부는 확인이 필요합니다.', 'Colvia compared the work folder at submission. Check whether it changed afterward.'),
            'changed-since-review':ui_text('승인 범위에서 검토판 이후 바뀐 파일을 확인했습니다. 범위 밖 파일은 이 대조에 포함하지 않았습니다.', 'Colvia found files that changed after review within the approved scope.'),
            'check-required':ui_text('실제 작업 폴더의 편집이 남아 있을 수 있습니다. 현재 파일 상태를 확인해 주세요.', 'Edits may still exist in the work folder. Check the current files.'),
        }[state])
        if state == 'outside-scope-change' and not boundary and 'outside_scope' not in stopped:
            lines.append(ui_text('제출 당시 변경된 파일 목록은 확인할 수 없습니다.', 'The list of files changed at submission is unavailable.'))
        for key, label in (('changes',ui_text('확인한 범위 내 변경', 'Changes found within scope')),('outside_scope',ui_text('확인한 범위 밖 변경', 'Changes found outside scope'))):
            if key in stopped:
                evidence = stopped[key]
                lines.append(ui_text(f"{label} · {evidence['total']}개", f"{label} · {evidence['total']}"))
                lines.extend(_printable(_diagnostic_item(i)) for i in evidence['items'])
        lines.append(ui_text('이번 실행의 새 검토판 · ', 'New review in this run · ')+{'none':ui_text('없음', 'None'),'unknown':ui_text('확인 필요', 'Unconfirmed')}[stopped['new_review']])
        revision = stopped.get('review_revision')
        if revision is not None:
            lines.append(ui_text(f"기존 검토판 · {revision}판", f"Existing review · revision {revision}")+(' · '+stopped['review_command'] if stopped.get('review_command') else ''))
        lines.append(boundary[1] if boundary and stopped['next_action']!='compare-and-resubmit' else {
            'compare-and-resubmit':ui_text('검토판과 현재 파일의 차이를 확인하세요. 바뀐 내용을 반영하려면 기존 검토판에 수정 요청(ordinary revise)을 기록한 뒤 새 검토판을 제출해 주세요.', 'Compare the review with the current files. To include the changes, record a revision with ordinary revise, then submit a new review.'),
            'attribute-changes':ui_text('승인 범위 밖에서 어떤 파일이 왜 바뀌었는지 확인해 주세요.', 'Check which files changed outside the approved scope and why.'),
            'check-work-status':ui_text('이 Work의 현재 상태를 먼저 확인해 주세요.', 'Check the current Work status first.'),
        }[stopped['next_action']])
        lines.append('Work ID · '+_printable(stopped['work']))
        if stopped.get('command'):
            lines.append(ui_text('조회 명령 · ', 'Status command · ')+stopped['command'])
        return '\n'.join(lines)
    return protected_interruption_message(stopped)


def pseudonym_status_lines(status, *, selected_review=False):
    lines = [
        ui_text('가림 확인 · ', 'Mask review · ')+{'waiting':ui_text('대기 중', 'Waiting'),'closed':ui_text('닫힘', 'Closed'),'confirmed':ui_text('완료', 'Complete'),'not-needed':ui_text('필요 없음', 'Not needed'),'unknown':ui_text('확인 필요', 'Unconfirmed')}[status['masking']],
        ui_text('가명 사본 전달 · ', 'Pseudonym copy delivery · ')+{'delivered':ui_text('완료', 'Complete'),'not-delivered':ui_text('없음', 'None'),'unknown':ui_text('확인 필요', 'Unconfirmed')}[status['copy']],
    ]
    if not selected_review:
        lines.append(ui_text('로컬 원복본 · ', 'Restored copy on this device · ')+{'saved':ui_text('저장됨', 'Saved'),'unknown':ui_text('저장 여부 확인 필요', 'Save unconfirmed')}[status['local_restoration']])
    lines.append(ui_text('V4 검토판 · ', 'V4 review · ')+{'available':ui_text('있음', 'Available'),'none':ui_text('생성되지 않음', 'None created')}[status['v4_review']])
    return lines


def provider_activity_line(activity):
    moment = activity['last_verified_utc']
    elapsed = activity['seconds_since_verified']
    total = activity['elapsed_seconds']
    return ui_text(f'마지막 진행 확인 · {moment} · {elapsed}초 전 · 누적 {total}초',
                   f'Last verified activity · {moment} · {elapsed}s ago · {total}s elapsed')


def _codex_interruption_lines(stopped):
    from .codex_copy_diagnostics import FAILURES, codex_diagnostics

    code = stopped.get('first_failure')
    if type(code) is not str or code not in FAILURES:
        return []
    item = codex_diagnostics(stopped).get('codex_diagnostic')
    if not item:
        return []
    line = {
        'launch-prepared': ('실행 준비','Launch preparation'),
        'root-verified': ('본체 검증','Main process verified'),
        'initialized': ('초기화','Initialization'),
        'account-verified': ('계정 확인','Account verified'),
        'config-verified': ('실행 설정 확인','Configuration verified'),
        'thread-verified': ('작업 대화 확인','Thread verified'),
        'turn-requested': ('작업 요청 전송','Turn requested'),
        'turn-started': ('작업 시작 응답','Turn started'),
        'helper-verified': ('보조 프로세스 확인','Helper verified'),
        'copy-delivered': ('사본 전달','Copy delivered'),
        'edit-verified': ('편집 결과 확인','Edit verified'),
        'result-read': ('편집 결과 다시 읽기','Result read back'),
        'turn-completed': ('작업 완료 응답','Turn completed'),
        'provider-exited': ('Codex 종료','Codex exited'),
        'closure-verified': ('전체 종료 확인','Shutdown verified'),
    }[item['last_passed_step']]
    known, live, verified = item['known'], item['live'], item['verified']
    lines = [ui_text('마지막 확인 단계 · ', 'Last verified step · ') + ui_text(*line),
             ui_text(f'해당 시점의 프로세스 · 관찰 {known}개 · 실행 중 {live}개 · 검증 {verified}개',
                     f'Processes at that point · {known} observed · {live} running · {verified} verified')]
    if 'notice_kind' in item:
        kind = item['notice_kind']
        lines.append(ui_text('거절된 알림 종류 · ', 'Rejected notification · ') +
                     (ui_text('미분류', 'Unclassified') if kind == 'other' else kind))
    if 'error_kind' in item:
        lines.append(ui_text('오류 분류 · ', 'Error category · ') + item['error_kind'])
    return lines


def _separate_work_after_sign_in(stopped):
    # A generic darwin-active failure can occur after the goal was sent.
    # Only advise a new approval when startup evidence precedes the send.
    status = stopped.get('pseudonym')
    return (stopped.get('first_failure') == MAC_CLAUDE_LOGIN_REQUIRED
            and stopped.get('registered_reaped') is True
            and stopped.get('cleanup_failure') == 'scoped-git-process-group-mismatch'
            and stopped.get('action') == stopped.get('stage') == stopped.get('work_state') == 'start'
            and stopped.get('first_failure_step') in ('darwin-active', 'claude-startup')
            and stopped.get('last_passed_step') in ('claude-startup-request-sent', 'claude-startup-queued',
                                                    'claude-startup-started', 'claude-provider-initialized')
            and 'previous_review' in stopped and stopped['previous_review'] is None
            and stopped.get('new_review') == 'none' and stopped.get('work_copy') == 'unknown'
            and stopped.get('project_application') == 'check-required'
            and stopped.get('next_action') == 'check-work-status' and not stopped.get('active_wait')
            and isinstance(status, dict) and status.get('copy') == 'unknown'
            and status.get('local_restoration') == 'unknown' and status.get('v4_review') == 'none')


def protected_interruption_message(stopped):
    status = stopped.get('pseudonym')
    if 'pseudonym' in stopped and (not isinstance(status, dict) or
            not {'copy', 'masking', 'local_restoration', 'v4_review'} <= status.keys()):
        # Retain the presence of a private Work without inferring delivery.
        stopped = dict(stopped, pseudonym={})
    title = stopped.get('title')
    if 'pseudonym' in stopped and title == '가명 사본 Work':
        title = ui_text('가명 사본 Work', 'Pseudonym copy Work')
    if (stopped.get('work_state') == 'start' and stopped.get('execution_status') == 'unknown'
            and stopped.get('first_failure') is None):
        lines = [ui_text('시작 예약 확인 중 · ', 'Checking the existing start · ')+_printable(stopped['work'])]
        if title:
            lines.append(_printable(title))
        if stopped.get('pseudonym'):
            lines.extend(pseudonym_status_lines(stopped['pseudonym']))
        lines.append(ui_text('이 Work의 종료가 확인되기 전에는 같은 요청을 다시 시작하지 마세요.', 'Wait for confirmation that this Work has ended before starting the request again.'))
        if stopped.get('active_wait'):
            lines.append(provider_activity_line(stopped['active_wait']))
        if stopped.get('command'):
            lines.append(ui_text('조회 명령 · ', 'Status command · ')+stopped['command'])
        return '\n'.join(lines)
    historical = stopped.get('work_state') == 'abandoned' and stopped.get('execution_status') == 'closed'
    lines = [ui_text('종료된 보호 Work 기록 · ', 'Closed protected Work · ')+_printable(stopped['work'])] if historical else []
    if title:
        lines.append(_printable(title))
    labels = {'start':ui_text('시작', 'Start'),'edit':ui_text('편집', 'Edit'),'seal':ui_text('봉인', 'Seal'),'submit':ui_text('제출', 'Submit'),'apply':ui_text('원본 반영', 'Apply to project')}
    lines.append(ui_text('멈춘 단계 · ', 'Stopped at · ')+labels[stopped['stage']])
    applied = stopped['project_application']
    review = stopped['new_review']
    prior = stopped.get('previous_review')
    action = stopped['next_action']
    reason = stopped.get('first_failure')
    mac_exit_unconfirmed = is_mac_claude_failure(reason, stopped) and stopped.get('execution_status') == 'unknown'
    guidance = _FAILURE_GUIDANCE.get(reason)
    if message := specific(reason, stopped=stopped):
        lines.append(message)
    elif reason in _LIMIT_GUIDANCE:
        lines.append(failure(reason))
    elif guidance:
        lines.append(guidance[0] if ui_language() == 'ko' else failure(reason))
    if mac_exit_unconfirmed:
        if _separate_work_after_sign_in(stopped):
            lines.append(ui_text('이 Work의 종료를 확인하지 못했습니다. 이 Work를 다시 실행하지 마세요. 사본은 그대로 두고 에이전트에게 이 Work의 상태를 확인해 달라고 요청하세요.',
                                 'Colvia could not confirm that this Work ended. Do not restart this Work. Keep its copy and ask your agent to check this Work’s status.'))
            lines.append(ui_text('승인한 작업 지시를 보내기 전에 멈췄습니다. 상태 확인 후 에이전트에게 “Claude 로그인을 확인하고 같은 일을 새 Work로 진행해 줘”라고 요청하세요. 사본과 작업 범위는 다시 확인하고 승인해야 합니다.',
                                 'Colvia stopped before sending the approved task. After checking the status, ask your agent to check your Claude sign-in and start a new Work for the same task. You will need to review and approve the copy and scope again.'))
        else:
            lines.append(ui_text('이 Work의 종료를 확인하지 못했습니다. 에이전트에게 작업 상태를 확인해 달라고 요청하세요. 같은 요청을 다시 실행하지 마세요.',
                                 'Colvia could not confirm that this Work ended. Ask your agent to check the Work status. Do not repeat the same request.'))
            if stopped.get('work_state') == 'start' and review == 'none':
                lines.append(ui_text('이 Work와 작업 사본은 그대로 두세요. 같은 프로젝트에서 다른 작업은 별도 Work로 시작할 수 있습니다.',
                                     'Keep this Work and its copy. You can start a separate Work for a different task in the same project.'))
    if not mac_exit_unconfirmed and applied=='not-applied' and review=='none' and action=='start-new-work':
        lines.append(ui_text('보호 Work가 검토판 생성 전에 중단됐습니다. 이번 실행의 변경은 원래 프로젝트에 반영하지 않았고, 새 검토판도 생성되지 않았습니다. 이 Work는 종료됐습니다.', 'This protected Work stopped before review and is closed. The project files were preserved and no new review was created.'))
    else:
        lines.append(ui_text('원본 반영 · ', 'Project files · ')+{'not-applied':ui_text('미반영', 'Unchanged'),'applied':ui_text('반영 완료', 'Applied'),'partial':ui_text('일부 반영', 'Partially applied'),
                                         'check-required':ui_text('확인 필요', 'Unconfirmed')}[applied])
        lines.append(ui_text('이번 실행의 새 검토판 · ', 'New review in this run · ')+{'none':ui_text('없음', 'None'),'available':ui_text('있음', 'Available'),'unknown':ui_text('확인 필요', 'Unconfirmed')}[review])
        if stopped['execution_status']=='unknown' and not mac_exit_unconfirmed:
            lines.append(ui_text('이 Work가 종료됐는지 확인하지 못했습니다.', 'Colvia could not confirm that this Work ended.'))
    lines.append(ui_text('작업 사본 편집 · ', 'Work copy edited · ')+{'edited':ui_text('확인됨', 'Confirmed'),'not-edited':ui_text('없음', 'None'),'unknown':ui_text('확인 필요', 'Unconfirmed')}[
        stopped.get('work_copy','unknown')])
    if stopped.get('pseudonym'):
        if (stopped.get('first_failure') == 'scoped-git-pseudonym-preview-changed'
                and stopped.get('action') == stopped['stage'] == 'start'
                and stopped.get('execution_status') == 'not-launched'):
            lines.append(ui_text('기존 기록의 사본 상태', 'Copy status from existing records'))
        lines.extend(pseudonym_status_lines(stopped['pseudonym']))
    if prior:
        lines.append(ui_text(f"이전 검토판 {prior['revision']}을 열 수 있습니다 · ", f"Open earlier review {prior['revision']} · ")+prior['command'])
    policy_stop = reason in MODERATION_FAILURES
    if policy_stop:
        restart = ui_text(*CODEX_MODERATION_STOP)
    elif reason == MAC_CLAUDE_LOGIN_REQUIRED:
        restart = ui_text('같은 일을 다시 맡기려면 에이전트에게 Claude 로그인을 확인하고 새 Work로 시작해 달라고 요청하세요.', 'To repeat the task, ask your agent to check your Claude sign-in and start a new Work.')
    elif reason == 'scoped-git-windows-claude-login-expired':
        restart = ui_text(
            '같은 Windows 계정에서 연결한 폴더를 일반 PowerShell로 열고 .\\colvia.cmd manage protected-tools-login claude-code 명령을 실행하세요. '
            'Claude Pro 또는 Max 개인 계정으로 다시 로그인한 뒤 새 Work를 시작하세요.',
            'Using the same Windows account, open a regular PowerShell window in the connected folder and run '
            '.\\colvia.cmd manage protected-tools-login claude-code. Sign in again with your personal Claude Pro or Max account, then start a new Work.')
    elif reason == 'scoped-git-claude-copy-login-expired':
        restart = ui_text('전용 로그인을 마친 뒤 새 Work를 시작하세요.', 'After signing in for Colvia, start a new Work.')
    else:
        restart = ui_text('오류 원인을 확인한 뒤 새 Work로 다시 시작해 주세요.', 'Check the reason for the failure before starting a new Work.')
    next_step = {
        'start-new-work':restart,
        'prepare-codex-search':ui_text('보호 도구 미리보기에서 검색 도구(rg) 확인에 필요한 다운로드를 검토하고 준비를 승인하세요. 준비가 끝나면 같은 Work에서 시작하세요.',
                                       'Review the download for the Codex search tool (rg) in the protected tools preview and approve preparation. Then start the same Work.'),
        'check-codex-and-start':ui_text('보호 도구 미리보기에서 공식 Codex와 동반 파일을 확인한 뒤 시작하세요.', 'Check the official Codex installation and its companion files in the protected tools preview before starting.'),
        'check-records-and-submit':ui_text('같은 Work에서 종료 기록과 검사 도구를 확인한 뒤 제출하세요. 작업을 다시 실행하지 마세요.', 'Check the closed run and checker for this Work before submitting. Do not rerun the edit.'),
        'check-work-status':restart if policy_stop else ui_text('이 Work의 상태를 먼저 확인해 주세요.', 'Check the Work status first.'),
        'resolve-start':ui_text('실행이 시작되지 않았거나 종료된 근거를 확인했습니다. 기존 시작 예약을 정리해 주세요.', 'Colvia verified that execution either did not start or has ended. Resolve the existing start record.'),
        'inspect-application':ui_text('복구 조회에서 파일별 반영 상태를 먼저 확인해 주세요.', 'Open the recovery status and check application for each file.'),
        'open-review':ui_text('이 Work의 검토판을 열어 현재 상태를 확인해 주세요.', 'Open this Work’s review and check its current state.'),
        'check-local-mask':ui_text('사용자 전용 로컬 가림 확인 창을 열어 계속할지 결정해 주세요.', 'Open the local masking review and decide whether to continue.'),
    }[action]
    if not mac_exit_unconfirmed:
        lines.append(next_step)
    lines.append('Work ID · '+_printable(stopped['work']))
    if stopped.get('command'):
        lines.append(ui_text('조회 명령 · ', 'Status command · ')+stopped['command'])
    if stopped.get('action_command') and not mac_exit_unconfirmed:
        lines.append(ui_text('실행 명령 · ', 'Action command · ')+stopped['action_command'])
    if stopped.get('first_failure'):
        step = stopped.get('first_failure_step')
        lines.append(ui_text('최초 실패 · ', 'First failure · ')+stopped['first_failure']+(' / '+step if step else ''))
    from .scoped_git_interruption import claude_diagnostics, claude_frame_failure

    lines.extend(_codex_interruption_lines(stopped))
    diagnostics = claude_diagnostics(stopped)
    passed = diagnostics.get('last_passed_step')
    if passed:
        lines.append(ui_text('마지막 확인 단계 · ', 'Last verified step · ')+{
            'claude-launch-prepared':ui_text('승인한 실행 파일과 실행 설정 준비', 'Approved executable and launch settings'),
            'claude-native-policy':ui_text('Claude 실행 파일과 보호 정책', 'Claude executable and protection policy'),
            'claude-startup-request-sent':ui_text('시작 확인 요청 전송', 'Startup check sent'),
            'claude-startup-queued':ui_text('시작 확인 대기열 등록', 'Startup check queued'),
            'claude-startup-started':ui_text('시작 확인 실행', 'Startup check started'),
            'claude-provider-initialized':ui_text('Claude 초기 응답과 도구 목록', 'Claude startup response and tool list'),
            'claude-startup-read-verified':ui_text('시작 시 읽기 경계 검사', 'Startup read boundary check'),
            'claude-goal-sent':ui_text('승인 요청 전송', 'Approved request sent'),
            'claude-terminal-verified':ui_text('완료 응답', 'Completion response'),
            'claude-effects-verified':ui_text('편집 결과와 보호 검사', 'Edits and protection checks'),
            'claude-clean-exit':ui_text('정상 종료', 'Clean exit'),
        }[passed])
    if diagnostics.get('stderr_categories'):
        labels = {'auth':ui_text('인증', 'Authentication'),'connection':ui_text('통신', 'Connection'),'file-access':ui_text('파일 접근', 'File access'),'protocol':ui_text('프로토콜', 'Protocol'),
                  'unknown':ui_text('미분류', 'Unclassified'),'truncated':ui_text('수집 한도', 'Collection limit')}
        lines.append(ui_text('표준 오류 분류 · ', 'Standard error categories · ')+', '.join(labels[item] for item in diagnostics['stderr_categories']))
    frame = claude_frame_failure(stopped.get('first_failure_diagnostic'))
    if frame:
        lines.append(ui_text('최초 프레임·검사 · ', 'First frame and check · ')+frame['frame_kind']+' / '+frame['check_kind'])
        if frame['check_kind'] in ('provider-plugins','provider-skills'):
            lines.append(ui_text('Claude의 플러그인과 스킬이 모두 꺼졌는지 확인할 수 없어 작업을 시작하지 않았습니다.',
                                 'The Work did not start because Colvia could not verify that all Claude plugins and skills were off.'))
    if (not mac_exit_unconfirmed
            and 'scoped-git-process-group-mismatch' in (reason, stopped.get('cleanup_failure'))):
        lines.append(ui_text('실행한 프로그램의 종료를 확인할 수 없습니다. 작업 사본을 보존하고 작업 상태를 확인하세요.',
                             'Colvia could not verify shutdown. Keep the Work copy and check the Work status.'))
    if ('scoped-git-process-group-mismatch' in (reason, stopped.get('cleanup_failure'))
            and stopped.get('registered_reaped') is True and stopped.get('execution_status') == 'unknown'):
        lines.append(ui_text('기록된 프로세스는 종료됐지만 실행 그룹이 달라 Work 전체의 종료는 확인할 수 없습니다.',
                             'The tracked processes ended, but a process group mismatch prevented Colvia from confirming that the entire Work ended.'))
    if stopped.get('cleanup_failure'):
        lines.append(ui_text('정리 실패 · ', 'Cleanup failed · ')+stopped['cleanup_failure'])
    return '\n'.join(lines)


def human_group_workers(value):
    actions = {
        'open-review': ui_text('검토판을 열어 워커의 변경을 확인하세요.', 'Open the review and check the worker’s changes.'),
        'check-claude-login': ui_text('평소 Claude Code에서 로그인 상태를 확인한 뒤 새 Work로 시작하세요.',
                                    'Check your usual Claude Code sign-in before starting a new Work.'),
        'inspect-work': ui_text('같은 기록 위치에서 묶음 Work의 상태를 확인하세요.',
                                'Check the grouped Work using the same journal before retrying.'),
    }
    categories = {
        'authentication-failed': ui_text('Claude 인증 실패', 'Claude authentication failed'),
        'provider-error': ui_text('공급자 오류', 'Provider error'),
        'response-incomplete': ui_text('응답 미완료', 'Incomplete response'),
        'no-edit-result': ui_text('편집 결과 없음', 'No edit result'),
        'unconfirmed': ui_text('원인 확인 필요', 'Cause unconfirmed'),
    }
    lines = [ui_text('병렬 Work · ', 'Parallel Work · ')+_printable(value['group'])]
    for key, outcome in value['worker_outcomes'].items():
        label = ui_text('원본 미반영', 'Original files unchanged')
        review = (ui_text('새 검토판 있음', 'New review available') if outcome['new_review']
                  else ui_text('새 검토판 없음', 'No new review'))
        lines.append(f'{_printable(key)} · {label} · {review}')
        lane = value['workers'][key]
        if lane.get('reason'):
            lines.append(failure(lane['reason']))
            lines.append(ui_text('중단 코드 · ', 'Stop code · ')+_printable(lane['reason']))
        if detail := lane.get('claude_diagnostics'):
            lines.append(categories[detail['category']])
            if detail['last_passed'] is not None:
                lines.append(ui_text('마지막 통과 · ', 'Last verified · ')+detail['last_passed'])
            lines.append(ui_text('최초 실패 · ', 'First failed · ')+detail['first_failed'])
            if detail['execution']=='unknown':
                lines.append(ui_text('종료 · 확인 필요', 'Execution closure unconfirmed'))
        if outcome.get('last_activity'):
            lines.append(provider_activity_line(outcome['last_activity']))
        lines.append(actions[outcome['next_action']])
    return '\n'.join(lines)


def pseudonym_restore_message(value):
    reason = value.get('reason')
    if reason in ('review-size','restored-size'):
        target = ui_text('검토판', 'review') if reason=='review-size' else ui_text('원래 이름을 되돌린 내용', 'restored copy')
        actual, limit = value.get('actual_bytes'), value['limit_bytes']
        size = ui_text(f'{actual:,}바이트, ', f'{actual:,} bytes, ') if actual is not None else ''
        return ui_text(
            f"원복 중 {target}이 크기 한도를 넘었습니다 ({size}한도 {limit:,}바이트). "
            "이번 요청에서 원복본을 저장하지 못했습니다. 가명 결과를 나눠 검토판을 만든 뒤 각각 원복해 주세요.",
            f"The {target} exceeds the size limit ({size}limit {limit:,} bytes). "
            "No restored copy was saved. Split the pseudonym result, create separate reviews, and restore each one.")
    if reason == 'restore-names-unresolved':
        return ui_text('원래 이름으로 되돌릴지 확인할 표현이 남아 이번 판은 저장하지 않았습니다. 로컬 창이 표시한 위치를 확인한 뒤, 가명이라면 등록한 표기로 맞추고 일반 표현이라면 풀어 써서 새 검토판으로 제출해 주세요.',
                       'This revision was not saved because some expressions need review. Check the locations in the local window. Use the registered spelling for names or spell out ordinary terms, then submit a new revision.')
    if reason == 'restore-names-review-required':
        return ui_text('원복할 이름과 위치를 이 기기에서 확인해야 합니다. 로컬 확인 창을 열 수 있는 환경에서 같은 판을 다시 선택하세요.',
                       'Confirm the names and their locations on this device. Choose the same revision where you can open the local confirmation window.')
    if reason == 'restore-file-conflict':
        return ui_text('저장 위치의 기존 파일 또는 보호 기록이 이번 원복과 일치하지 않습니다. 기존 자료를 보존했습니다. 내용을 기기에서 확인하고, 다시 원복하려면 새 검토판을 만들어 선택하세요.',
                       'An existing file or protection record does not match this restore. Colvia preserved it. Check the local file and choose a new review revision to restore again.')
    if reason == 'restore-save-unavailable':
        return ui_text('이 기기에서 원복본 저장을 완료하지 못했습니다. 저장 공간과 폴더 권한을 확인한 뒤 같은 검토판의 저장 상태부터 확인하세요.',
                       'Colvia could not complete the local save. Check disk space and folder access, then check the save status of the same review before retrying.')
    if value['status']=='saved':
        return ui_text('원복본을 사용자 전용 폴더에 저장했습니다. 결과 ID · ', 'Saved the restored copy in your private folder. Result ID · ')+value['result_id']
    if value['status']=='closed':
        return ui_text('이번 원복 요청은 저장하지 않았습니다. 이전에 저장한 파일은 그대로입니다. 같은 검토판에서 다시 요청할 수 있습니다.',
                       'This request saved no copy. Any file saved earlier is still there. You can return to the same review.')
    return ui_text('원복을 완료했는지 확인하지 못했습니다. 다시 요청하기 전에 지정한 검토판과 로컬 원복 상태를 확인해 주세요.', 'Colvia could not confirm the save. Check the selected review and any restored copy on this device before retrying.')


def pseudonym_limit_outcome_lines(action=None):
    if action is None:
        action = ui_text('문서를 구간으로 나눠 새 Work에서 다시 선택하세요.',
                         'Split the original by section and choose a section in a new Work.')
    return (ui_text('사본은 에이전트에 전달되지 않았습니다.', 'No copy was sent to the agent.'), ui_text('원본 반영 · 미반영', 'Original changes · None'),
            ui_text('이번 실행의 새 검토판 · 없음', 'New review in this run · None'),
            ui_text('새 사본이나 이름 정보를 승인하지 않았습니다. 이전 승인 기록은 그대로입니다.',
                    'No new copy or names were approved. Earlier approvals remain available.'), action)


def pseudonym_target_message():
    return ui_text(
        '가명 Work의 결과는 프로젝트 최상위 폴더에 Markdown 파일 하나로 지정하세요. '
        'summary.md처럼 짧은 영문 이름과 소문자 .md 확장자를 사용하세요. 본문은 한국어로 작성해도 됩니다.',
        'Choose one Markdown file in the project root for the pseudonymous Work. '
        'Use a short name with English letters and a lowercase .md extension, such as summary.md. '
        'The contents can be in Korean.')


def pseudonym_source_path_message(code):
    retry = ui_text(
        '같은 요청에서 프로젝트 밖에 있는 실제 파일을 다시 선택하세요. 필요한 경우 원본을 기기의 동기화되지 않은 로컬 NTFS 폴더에 별도로 저장해 선택하세요. 원문이나 경로를 채팅에 보내지 마세요.',
        'Choose the actual file outside the project in the same request. If needed, save a separate local copy in an unsynced folder on a local NTFS drive and choose it there. Keep the original and its path out of chat.')
    return '\n'.join((failure(code), *pseudonym_limit_outcome_lines(retry)))


def pseudonym_limit_message(reason, *, detail=None, chat=False):
    from .pseudonym_limits import COPY_LIMIT, MAX_PDF_PAGES, SOURCE_LIMIT

    reasons = {
        'source-location': ui_text('이 위치에서는 원본을 선택할 수 없습니다.',
                                   'Colvia cannot use an original from this location.'),
        'source-unavailable': ui_text('선택한 파일을 이 기기에서 열 수 없습니다.',
                                      'Colvia could not open the selected file on this device.'),
        'source-unsupported': ui_text('선택한 파일 형식은 이 설치에서 읽을 수 없습니다.',
                                      'This installation does not support the selected file format.'),
        'source-unreadable': ui_text('파일이 비어 있거나 읽을 수 있는 텍스트 형식이 아닙니다.',
                                     'The file is empty or is in an unreadable text encoding.'),
        'pdf-password': ui_text('이 PDF는 열 때 암호가 필요합니다.', 'This PDF requires a password to open.'),
        'source-size': ui_text(f'선택한 원본 파일이 {SOURCE_LIMIT // 1024**2} MiB 한도를 넘었습니다.', f'The original file exceeds {SOURCE_LIMIT // 1024**2} MiB.'),
        'office-unreadable': ui_text('선택한 Office 문서의 본문을 읽지 못했습니다.',
                                     'Colvia could not read the selected Office document.'),
        'spreadsheet-layout': ui_text('이 스프레드시트의 표시 범위 또는 저장 계산값을 확인할 수 없습니다.',
                                      'Colvia could not verify the visible cells or saved formula results in this spreadsheet.'),
        'word-tracked': ui_text('Word 파일에 아직 검토할 변경 내용이 남아 있습니다.',
                                'The Word document still contains tracked changes to review.'),
        'markdown-structure': ui_text('선택한 Markdown에 현재 읽을 수 없는 구문이 있습니다.',
                                       'The selected Markdown contains markup outside the supported subset.'),
        'csv-structure': ui_text('선택한 CSV의 열이나 따옴표를 안전하게 읽을 수 없습니다.',
                                  'Colvia could not read the CSV columns or quotes safely.'),
        'office-package': ui_text('Office 파일 내부 항목 수 또는 압축 해제 용량이 한도를 넘었습니다.', 'The Office document exceeds the limit for package entries or expanded size.'),
        'extracted-text': ui_text('문서에서 읽어 낸 텍스트가 1 MiB 한도를 넘었습니다.', 'Extracted text exceeds 1 MiB.'),
        'pdf-pages': ui_text(f'PDF 파일이 {MAX_PDF_PAGES}쪽 한도를 넘었습니다.', f'The PDF exceeds {MAX_PDF_PAGES} pages.'),
        'pdf-output': ui_text('PDF에서 읽어 낸 텍스트 또는 위치 정보의 처리 한도를 넘었습니다.', 'The PDF exceeds the budget for extracted text or layout information.'),
        'pdf-time': ui_text('PDF를 읽는 중 다음 쪽으로 진행되지 않아 중단했습니다.', 'PDF extraction stopped after it stalled without reaching the next page.'),
        'pdf-unreadable': ui_text('PDF의 본문 또는 원본 위치를 확인하지 못했습니다.', 'Colvia could not verify PDF text or its source locations.'),
        'pdf-no-text': ui_text('PDF에 읽을 수 있는 텍스트층이 없습니다.', 'The PDF has no readable text layer.'),
        'copy': ui_text(f'가림을 적용한 사본이 전송 한도 {COPY_LIMIT // 1024} KiB를 넘었습니다.',
                        f'The masked copy exceeds the {COPY_LIMIT // 1024} KiB delivery limit.'),
    }
    lines = [reasons.get(reason, ui_text('가명 사본을 준비하는 중 안전한 처리 한도에 도달했습니다.', 'Colvia reached a processing limit while preparing the pseudonym copy.'))]
    if detail:
        lines.append(detail)
    actions = {
        'source-location': ui_text(
            '같은 요청에서 프로젝트 밖에 있는 실제 원본을 선택하세요. Colvia 관리 폴더에 있는 파일이나 바로가기는 사용할 수 없습니다.',
            'Continue the same request by choosing the original file outside the project and Colvia’s storage. Choose the file itself instead of a shortcut.'),
        'source-unavailable': ui_text(
            '원본이 이동했는지, 이 기기에서 열 권한이 있는지 확인하세요. 동기화 위치에서 원본을 열 수 없다면 기기의 일반 로컬 폴더에 별도로 저장해 같은 요청에서 선택하세요.',
            'Check whether the file moved or you have permission to open it. If it will not open from its sync location, save a separate copy to a regular local folder and choose it in the same request.'),
        'source-unsupported': ui_text(
            '지원 형식으로 저장한 뒤 이 기기에서 선택하세요. HWP·HWPX는 Word(.docx)로 저장하세요.',
            'Save the file in a supported format and choose it on this device. Save HWP and HWPX files as Word (.docx).'),
        'source-unreadable': ui_text(
            '문서를 열어 내용을 확인한 뒤 UTF-8 또는 다른 지원 형식으로 저장해 다시 선택하세요.',
            'Check the contents in your document editor, save as UTF-8 or another supported format, and choose it again.'),
        'spreadsheet-layout': ui_text(
            '필요한 시트와 셀을 이 기기에서 확인하고 표시 값과 열 머리글을 UTF-8 CSV로 내보내 다시 선택하세요.',
            'Review the relevant sheets and cells on this device, then export the displayed values and column headers to UTF-8 CSV.'),
        'word-tracked': ui_text(
            '이 기기의 Word 앱에서 변경 내용을 검토하고 사용하려는 판을 별도 DOCX로 저장해 다시 선택하세요.',
            'Review the tracked changes in your document app and save the version you intend to use as a separate DOCX.'),
        'markdown-structure': ui_text(
            '필요한 본문과 출처를 이 기기에서 확인한 뒤 UTF-8 TXT로 저장해 다시 선택하세요.',
            'Check the text and references on this device, then save the text you intend to use as UTF-8 TXT and choose it again.'),
        'csv-structure': ui_text(
            '이 기기에서 파일을 열어 머리글과 열 구분을 확인한 뒤 쉼표로 구분된 UTF-8 CSV로 다시 내보내세요.',
            'Open the file on this device, check its headers and columns, and export it again as comma-separated UTF-8 CSV.'),
        'office-unreadable': ui_text(
            '기기에서 원본을 열고 지원되는 Office 형식으로 다시 저장하세요. 암호를 묻는 경우에만 기기에서 입력하세요.',
            'Open the original on this device and save a fresh copy in a supported Office format. Enter a password only in the local document app if prompted.'),
        'pdf-password': ui_text(
            '이 기기의 PDF 앱에서 열고, 권한이 있으면 암호 없이 텍스트를 선택할 수 있는 PDF로 저장해 다시 선택하세요. 암호나 원문을 채팅에 입력하지 마세요.',
            'Open the PDF in an app on this device. If permitted, save an unlocked PDF with selectable text and choose it again. Keep the password and original out of chat.'),
        'pdf-time': ui_text(
            '진행이 멈춘 쪽부터 이 기기에서 원본을 확인하세요. 필요한 쪽을 새 텍스트 PDF로 내보내 다시 선택할 수 있습니다.',
            'Check the stalled page in the original on this device. Export the pages you need as a new PDF with selectable text and choose it again.'),
        'pdf-pages': ui_text(
            '필요한 장을 나눠 각각 선택하세요. 첫 장만 자동으로 전달하지 않습니다.',
            'Split the chapters you need and select them separately. Colvia has not delivered a partial copy.'),
        'pdf-unreadable': ui_text(
            '파일이 손상됐거나 본문과 쪽 위치를 읽을 수 없습니다. 원래 문서에서 텍스트를 선택할 수 있는 PDF로 다시 내보내세요.',
            'The file may be damaged or its text and page locations may be unreadable. Export a new PDF with selectable text from the original document.'),
    }
    if chat:
        return '\n'.join(lines)
    if reason in actions:
        return '\n'.join((*lines, *pseudonym_limit_outcome_lines(actions[reason])))
    if reason == 'pdf-no-text':
        action = ui_text('텍스트를 선택할 수 있도록 PDF를 다시 내보내거나 Word 원본을 새 Work에서 선택하세요.', 'Export a PDF with selectable text or choose the Word original in a new Work.')
        return '\n'.join((*lines, *pseudonym_limit_outcome_lines(action)))
    return '\n'.join((*lines, *pseudonym_limit_outcome_lines()))


def _preview_changes(plan):
    lines = []
    labels = {'modify':ui_text('수정', 'Modify'),'add':ui_text('추가', 'Add'),'delete':ui_text('삭제', 'Delete')}
    renamed = set(plan['renames'])|set(plan['renames'].values())
    lines.extend(ui_text('이름 변경 · ', 'Rename · ')+display_path(source)+' → '+display_path(destination)
                 for source,destination in sorted(plan['renames'].items()))
    lines.extend(labels[change]+' · '+display_path(path) for path,change in sorted(plan['changes'].items())
                 if path not in renamed)
    return lines


def human(value):
    if value.get('retained_check_copies'):
        from .group_check_cleanup import message
        details = dict(value)
        return message(details.pop('retained_check_copies')) + '\n' + human(details)
    if value.get('kind')=='protected-handoff':
        if value.get('saved'):
            return ui_text('인계 메모를 남겼습니다. 파일과 수락 상태는 그대로입니다.',
                           'Handoff note saved. Files and acceptance are unchanged.')
        if not value['message']:
            return ui_text('아직 인계 메모가 없습니다.','No handoff note yet.')
        label=(ui_text('현재 단계의 인계 메모','Handoff for the current step') if value['current']
               else ui_text('이전 단계의 인계 메모','Handoff from an earlier step'))
        return label+' · '+_printable(value['message'])
    if value.get('kind') == 'pseudonym-local-review':
        if value['status'] == 'limit':
            return pseudonym_limit_message(value.get('reason'))
        if value['status'] == 'closed':
            return ui_text('이번 실행에서는 사본을 보내지 않았습니다. 앞서 승인한 가림과 기존 검토판은 그대로입니다. 같은 Work에서 다시 확인할 수 있습니다.',
                           'This run sent no copy. Earlier approved masks and reviews are still available. Resume the local review from the same Work.')
        if value['status'] == 'source-changed':
            return ui_text('선택한 원본이 바뀌었습니다. 새 Work에서 원본을 다시 선택하고 승인하세요.', 'The selected original changed. Choose and approve the original in a new Work.')
        return ui_text('가명 사본을 만들 수 없습니다. 자세한 내용은 Colvia 로컬 화면을 확인하세요.', 'Colvia could not create a pseudonym copy. Check the Colvia window on this device for details.')
    if value.get('kind') == 'pseudonym-request':
        if value['status'] == 'limit':
            return pseudonym_limit_message(value.get('reason', 'source-size'))
        if value['status'] == 'closed':
            return ui_text('이번 요청에서는 사본을 보내지 않았습니다. 같은 요청에서 같은 원본이나 이전 사본을 선택하면 남아 있는 이름과 가림을 확인할 수 있습니다.',
                           'This request sent no copy. Choose the same original or earlier copy in this request to review any saved names and masks.')
        if value.get('existing'):
            return ui_text('이미 승인된 사본이 있습니다. 이 작업의 전달 여부와 검토판을 먼저 확인하세요.',
                           'This request already has an approved copy. Check delivery and review status in the existing Work first.')
        return ui_text('이 기기에서 전달할 사본을 확인했습니다. 작업 범위와 결과 파일을 승인하면 에이전트에게 전달됩니다.', 'You reviewed the copy on this device. Approve the Work scope and result file to send it to the agent.')
    if 'worker_outcomes' in value and 'workers' in value:
        return human_group_workers(value)
    if value.get('interruption') and 'error' not in value and value['interruption'].get('kind')=='ordinary':
        return interruption_message(value['interruption'])
    if 'enabled' in value and 'message' in value and 'receipt' in value:
        return value['message']+'\n'+('이미 전환했습니다.' if value['enabled'] else '전환을 선택할 때만 enable을 실행하세요.')+'\n영수증 · '+value['receipt']
    if value.get('kind')=='work-start-preview':
        state = value['state']
        if state=='existing-work':
            work = _printable(value['work'])
            commands = [f'{command} {work}' for command in value['existing'].values()]
            return '\n'.join([ui_text('이미 기록한 Work입니다. 아래 명령으로 기존 Work를 확인하세요.', 'This Work already exists. Use the commands below to check it.'), *commands])
        if state == 'ordinary-unavailable':
            return ui_text('일반 Work를 준비할 수 없습니다. ', 'Colvia cannot prepare ordinary Work. ') + value['reason']['message']
        if state == 'ordinary-proposed':
            proposal = value['proposal']
            lines = [ui_text('기본 제안 · 일반 Work', 'Default proposal · Ordinary Work')]
            if proposal['title']:
                lines.append(_printable(proposal['title']))
            lines.extend(_preview_changes(proposal))
            lines.extend([value['direct_edit_notice'], value['plan_wait_notice'], ui_text(
                '편집할 파일과 검사 방법을 확인한 뒤 ordinary plan으로 계획을 기록하세요.',
                'Check the files and how to verify the result. Then use ordinary plan to record the plan.')])
            return '\n'.join(lines)
        if state=='pseudonym-owner-selection-required':
            return value['reason']['message']
        if state in ('protected-unavailable','ordinary-choice-required'):
            reason = value['reason']
            detail = (' · '+display_path(reason['path'])+' · '+_printable(reason['attribute'])
                      if 'path' in reason else '')
            if state=='protected-unavailable':
                return ui_text('보호 Work를 시작할 수 없습니다. ', 'Protected Work cannot start. ')+reason['message']+detail
            return ui_text('보호 Work를 제안할 수 없습니다. ', 'Colvia cannot propose protected Work here. ')+reason['message']+detail+(
                ui_text('\n일반 Work를 명시적으로 선택한 경우에만 ordinary plan으로 계획을 쓰세요.', '\nUse ordinary plan only if you choose ordinary Work.'))
        if state=='protected-tools-setup-required':
            from .protected_tools import tool_setup_message

            return tool_setup_message(value['setup'])
        if state=='protected-inputs-required':
            return ui_text('보호 Work를 확인할 정보가 필요합니다. ', 'Colvia needs the following information for protected Work. ')+', '.join(value['missing'])
        plan = value['proposal']
        lines = [ui_text('보호 Work 미리보기', 'Protected Work preview'), _printable(plan['title']), ui_text('승인할 파일 변경', 'File changes to approve')]
        lines.extend(_preview_changes(plan))
        if plan['new_directories']:
            lines.append(ui_text('반영할 때 만들 상위 폴더', 'Parent folders to create when applying the result'))
            lines.extend(display_path(path) for path in plan['new_directories'])
        from .pseudonym_builtin_check import is_builtin_check
        if plan.get('pseudonym_grant') and is_builtin_check(plan):
            lines.append(ui_text(
                '기본 검사 · 비어 있지 않은 UTF-8 Markdown 파일 1개(최대 512 KiB)인지 확인합니다. 내용의 정확성은 직접 검토하세요.',
                'Built-in check · One nonempty UTF-8 Markdown file up to 512 KiB. Review the content for accuracy.'))
        else:
            lines.append(ui_text('검사 명령 · ', 'Check command · ')+' '.join(display_path(arg) for arg in plan['check_command']))
            lines.append(ui_text('검사 입력 · ', 'Check inputs · ')+', '.join(display_path(path) for path in plan['check_inputs']))
        if check := value.get('sign_in_check'):
            lines.append(check['notice'])
        if value.get('login') == 'not-checked':
            if value.get('login_launcher') == './colvia':
                lines.append(ui_text(
                    '전용 로그인 상태는 확인하지 않았습니다. 아직 로그인하지 않았다면 연결한 폴더의 터미널에서 아래 명령을 실행하고 직접 로그인하세요.',
                    'Colvia has not checked your dedicated sign-in. If needed, run this command in Terminal in the connected folder and sign in yourself.'))
                lines.append('./colvia '+value['login_command'])
            else:
                lines.append(ui_text(
                    '시작 전 · 보호 Work 전용 로그인 상태는 확인하지 않았습니다. 아직 로그인하지 않았다면 연결한 폴더의 PowerShell에서 먼저 실행하고 직접 로그인하세요.',
                    'Before starting · Colvia has not checked your dedicated protected Work sign-in. If needed, run this in PowerShell in the connected folder and sign in yourself.'))
                lines.append(r'.\colvia.cmd '+value['login_command'])
        if version := plan.get('agent_version_preview'):
            lines.append(ui_text('현재 Claude · ', 'Current Claude · ')+_printable(version)+ui_text(' · 실제 버전은 시작할 때 확인해 기록합니다.', ' · Colvia verifies and records the version at start.'))
        if plan.get('readonly_node_inputs'):
            lines.append(ui_text('읽기 전용 Prettier 입력 · ', 'Read-only Prettier inputs · ')+display_path(plan['readonly_node_inputs']))
        lines.extend([ui_text('통신 · 작업 도구는 Work 내부 정책을 따릅니다. 봉인 검사에는 네트워크를 허용하지 않습니다.', 'Network · Work tools follow the Work policy. The sealed check runs without network access.'),
                      ui_text('이 프로젝트에서 첫 보호 Work를 기록하면 이전 버전은 이 프로젝트에 기록할 수 없습니다.', 'Recording this project’s first protected Work prevents earlier Colvia versions from writing its records.'),
                      ui_text('이 조건을 선택한 뒤 scoped-git plan으로 기록하세요. 파일과 검사를 승인하기 전에는 시작하지 않습니다.', 'If you choose these conditions, record them with scoped-git plan. The Work starts after approval of the files and check.')])
        if 'ordinary_unavailable' in value:
            lines.append(ui_text('다른 작업 방식은 선택할 수 없습니다. ', 'The alternative mode is unavailable. ')
                         +value['ordinary_unavailable']['message'])
        if 'ordinary_command' in value:
            lines.append(ui_text('일반 Work가 필요하면 명시적으로 선택하세요.', 'Choose ordinary Work explicitly if you need it.'))
        return '\n'.join(lines)
    if value.get('kind')=='scoped-git-recovery':
        stopped=value['state']=='effect-pending'
        lines=[ui_text('반영 예약이 남아 있고, 조회할 때 진행 중인 반영은 없었습니다.', 'An application reservation remains. No application was running when checked.') if stopped
               else ui_text('현재 파일을 유지하고 수락 없이 마쳤습니다.', 'Current files were kept and no acceptance was recorded.')]
        labels={'missing':ui_text('현재 경로가 비어 있음', 'Current path is empty'),'original':ui_text('기존 원본 유지', 'Original preserved'),'published':ui_text('검토판 반영됨', 'Review applied'),
                'restored':ui_text('원본 복원됨', 'Original restored'),'foreign':ui_text('다른 파일이 있음', 'A different file is present'),'unverifiable':ui_text('현재 상태를 확인할 수 없음', 'Current state unconfirmed'),
                'published-permission-pending':ui_text('검토판 반영됨, 권한 복원 미완료', 'Review applied, permission restoration incomplete'),
                'restored-permission-pending':ui_text('원본 복원됨, 권한 복원 미완료', 'Original restored, permission restoration incomplete')}
        for name,path in value['paths'].items():
            lines.append(display_path(name)+' · '+labels[path['state']])
            if path.get('reason'):
                lines.append(ui_text('상태 확인 결과 · ', 'Verification result · ')+path['reason'])
            if path['original_copy']:
                lines.append(ui_text('확인한 원본 사본 · ', 'Verified original copy · ')+display_path(path['original_copy']))
                lines.append(ui_text('원본 사본 SHA-256 · ', 'Original copy SHA-256 · ')+path['original_sha256'])
            if path['vacant_path_with_verified_original']:
                lines.append(ui_text('Colvia는 사본을 복원하지 않습니다. 직접 복원하려면 원래 폴더와 빈 경로를 다시 확인하고 기존 파일을 덮어쓰지 않는 방법을 사용하세요.', 'To restore it yourself, verify the original folder and vacant path, then use a method that preserves existing files.'))
        if value.get('writing_blocked_for_project'):
            subject=ui_text('이 Work', 'This Work') if value['reservation_for_this_work'] else ui_text('다른 Work', 'Another Work')
            lines.append(subject+ui_text('의 반영 예약이 남아 있어 이 프로젝트의 Work 기록 쓰기가 멈춥니다.', ' has an application reservation. Work records in this project are read-only until it is resolved.'))
        if value.get('new_directories_can_remain_empty'):
            lines.append(ui_text('반영 중 만들어진 빈 상위 폴더가 남을 수 있습니다.', 'Empty parent folders created during application may remain.'))
        if stopped:
            lines.extend([ui_text('scoped-git resolve-effect로 현재 파일을 그대로 두고 예약을 해제할 수 있습니다.', 'Use scoped-git resolve-effect to clear the reservation and keep the current files.'),
                          ui_text('예약 해제는 수락 0건으로 남습니다. 이미 반영된 파일은 현재 모습으로 유지됩니다.', 'Clearing the reservation records no acceptance and keeps files already applied.'),
                          ui_text('예약 해제 영수증 · ', 'Reservation release receipt · ')+value['receipt']])
        return '\n'.join(lines)
    if value.get('kind')=='scoped-git-work':
        info = []
        if check := value.get('sign_in_check'):
            info.append(check['notice'])
        if restored := value.get('review_restoration'):
            label = {
                'saved': ui_text('저장됨', 'Saved'),
                'not-saved': ui_text('저장된 원복본 없음', 'No saved copy'),
                'unknown': ui_text('저장 여부 확인 필요', 'Save unconfirmed'),
            }[restored['status']]
            info.append(ui_text('검토판 {0} · 이 기기의 원복본 · ', 'Review {0} · Restored copy on this device · ')
                        .format(value['revision'])+label)
        if launch := value.get('session', {}).get('claude_launch'):
            info.append(ui_text('실행한 Claude · ', 'Claude runtime · ')+_printable(launch['version'])+' · SHA-256 '+launch['sha256'])
        if audit := value.get('session', {}).get('codex_feature_audit'):
            if audit['names']:
                names = audit['names']
                label = ', '.join(names[:4])
                if len(names)>4:
                    label+=ui_text(' 외 {0}개 · 전체 목록은 Work의 JSON 기록에서 확인하세요.',
                                   ' and {0} more. See the Work JSON for the full list.').format(len(names)-4)
                info.append(ui_text('Codex에서 켜져 있던 미확인 기능 · ',
                                    'Enabled Codex features outside the verified set · ')+label)
            if audit['partial']:
                info.append(ui_text('Codex 기능 목록 일부를 확인하지 못했습니다.',
                                    'Some Codex features could not be checked.'))
        if launch := value.get('session', {}).get('codex_launch'):
            info.append(ui_text('실행한 Codex · ', 'Codex runtime · ')+_printable(launch['version'])+' · SHA-256 '+launch['sha256'])
        if value.get('file_plan_validated'):
            info.append(ui_text('승인한 삭제·이름 변경 계획을 확인했습니다. 파일 본문 편집 0건.', 'Verified the approved deletion and rename plan. No file contents were edited.'))
        if value.get('submission') and value.get('provider_policy_status') == 'unconfirmed':
            info.append(ui_text('Codex 최종 판정 미확인', 'Codex final verdict unconfirmed'))
            info.append(ui_text('최종 응답에 대한 Codex의 안전 정책 승인은 확인되지 않았습니다.',
                                'Colvia could not confirm safety approval for the final Codex response.'))
            if value.get('state') == 'submission':
                info.append(ui_text('이 검토판의 변경을 확인한 뒤 수락 여부를 결정하세요.', 'Review the changes before deciding whether to accept this revision.'))
        if value.get('interruption'):
            return '\n'.join([protected_interruption_message(value['interruption']), *info])
        if value.get('state') == 'start':
            lines = [ui_text('시작 확인 중인 보호 Work · ', 'Checking protected Work start · ')+_printable(value['work'])]
            if value.get('pseudonym_status'):
                lines.extend(pseudonym_status_lines(value['pseudonym_status']))
            return '\n'.join([*lines, *info])
        if value.get('pseudonym_status'):
            title = _printable(value.get('title') or value['work'])
            status = pseudonym_status_lines(value['pseudonym_status'],selected_review='review_restoration' in value)
            lines = [ui_text('가명 사본 Work', 'Pseudonym copy Work')+' · '+title, *status, *info]
            lines.append('Work ID · '+_printable(value['work']))
            return '\n'.join(lines)
        if info:
            return '\n'.join([*info, json.dumps(value, ensure_ascii=False, indent=2)])
    if value.get('kind')=='scoped-git-work' and value.get('state')=='released':
        return _printable(value['title'])+' · 현재 파일 유지, 수락 0건. recovery-preview에서 원본 사본을 확인할 수 있습니다.'
    if value.get('kind')=='scoped-git-work' and value.get('state')=='plan' and ('changes' in value or 'readonly_node_inputs' in value):
        lines=[_printable(value['title']),'승인할 파일 변경']
        for target in ([] if 'changes' in value else value['targets']):
            lines.append('수정 · '+display_path(target))
        if proposal := value.get('readonly_node_inputs'):
            lines.append('읽기 전용 Prettier 파일 목록 · '+display_path(proposal['manifest']))
            lines.append('승인하는 Git 파일 내용 · '+proposal['git_blob'])
        renames=value.get('renames',{})
        renamed=set(renames)|set(renames.values())
        for source, destination in sorted(renames.items()):
            lines.append('이름 변경 · '+display_path(source)+' → '+display_path(destination))
        labels={'modify':'수정','add':'추가','delete':'삭제'}
        for path, change in sorted(value.get('changes',{}).items()):
            if path not in renamed:
                lines.append(labels[change]+' · '+display_path(path))
        if value.get('new_directories'):
            lines.append('반영할 때 만들 상위 폴더')
            lines.extend(display_path(path) for path in value['new_directories'])
            lines.append('반영 도중 중단되면 만들어진 빈 폴더가 남을 수 있습니다.')
        if value.get('start_unavailable'):
            lines.append(failure(value['start_unavailable']))
        lines.append('승인 영수증 · '+value['receipt'])
        return '\n'.join(lines)
    if value.get('kind')=='managed-permission-choice':
        snap=value['snapshot']
        return '\n'.join(['권한 변경 결과 확인 · '+_printable(snap['path']),
                          '현재 권한 · '+_printable(snap['current_sddl']),
                          '원래 권한 · '+_printable(snap['planned_sddl']),
                          '현재 권한을 유지하면 파일은 그대로 두고 수락 없이 마칩니다.',
                          '유지 영수증 · '+value['receipts']['keep'],
                          '동시 권한 변경을 보존하는 자동 복원은 현재 지원하지 않습니다.'])
    if value.get('kind')=='managed-work':
        lines=[_printable(value['title'])+' · '+value['state'],
               '편집 대상 · '+display_path(value['target']), '명시적 기준 · '+display_path(value['dependency']),
               '확인할 것 · '+_printable(value['check'])]
        if 'edit_folder' in value:lines.append('편집 폴더 · '+display_path(value['edit_folder']))
        if 'submission' in value:
            lines.extend(['작업자가 보고한 검사 · '+_printable(value['reported_check']),
                          '제출본 · '+value['submission'], '본문 SHA-256 · '+value['sha256']])
            if value['content'] is not None:lines.append(_printable(value['content']))
        if 'receipt' in value:
            lines.append('영수증 · '+value['receipt'])
        if 'reserved_statement' in value:
            lines.append('예약된 수락 문구 · '+_printable(value['reserved_statement']))
            if value.get('next_action') == 'choose-whether-to-restore':
                lines.append('복구본을 보존했습니다. 수락 기록은 0건입니다.')
                lines.append(_printable(value['question']))
                lines.append('복원하려면 같은 영수증과 수락 문구로 managed restore를 실행하세요. 기다리려면 창을 닫아도 됩니다.')
            else:
                lines.append('원래 프로젝트에서 같은 영수증과 수락 문구로 재개하세요.')
                lines.append('권한 변경 결과가 불명하면 managed permission-preview로 해당 파일의 권한을 확인하세요.')
        if value['state']=='permission-kept':
            lines.append('현재 파일과 권한을 유지했습니다. 수락 기록은 0건입니다.')
        if value['state']=='restored':
            lines.append('원본이 복원됐습니다. 바뀐 조건을 확인한 뒤 새 계획으로 다시 검토하세요.')
        if 'decision' in value:lines.append('수락 기록 · '+value['decision'])
        return '\n'.join(lines)
    if value.get('kind') == 'work-group':
        lines=[_printable(value['title'])+' · '+_printable(value['next_action']),
               '수락 기록 · '+str(value['accepted'])+'건',
               '반영할 폴더 · '+display_path(value.get('destination_path',value['destination']))]
        if value.get('destination_path_retained'):lines.append('이전 등록 경로입니다. 현재 연결을 확인하세요.')
        for member in value['members']:
            lines.append(_printable(member['title'])+' ('+member['work']+') · '+('제출본 '+str(member['revision'])+'판' if 'revision' in member else '계획'))
            lines.append('제출 기준 작업 폴더 · '+display_path(member['source_path']))
            if 'submitted_file_count' in member:lines.append('변경 파일 · '+str(member['submitted_file_count'])+'개')
            lines.append('목표 · '+_printable(member['goal']))
            lines.append('범위 · '+', '.join(display_path(path) for path in member['scope']))
            lines.append('확인할 것 · '+', '.join(_printable(check) for check in member['checks']))
            if member['excludes']:lines.append('제외 · '+', '.join(_printable(item) for item in member['excludes']))
            for check in member.get('reported_checks',[]):lines.append('작업 검사 · '+_printable(check['name'])+' · '+_printable(check['status']))
            for file in member.get('files',[]):
                before=file['before']; after=file['after']
                lines.append('변경 · '+display_path(file['path'])+' · '+('삭제' if after is None else '생성' if before is None else '수정'))
        import shlex
        for definition in value['required_checks']:
            command=shlex.join(definition['argv']) if 'argv' in definition else definition['script']
            lines.append('통합 검사 계획 · '+_printable(definition['name'])+' · '+_printable(command))
            lines.append('검사 폴더 · '+display_path(definition['cwd'])+' · 제한 '+str(definition['timeout_seconds'])+'초 · 출력 '+str(definition['output_bytes'])+'바이트')
            if definition.get('env'):lines.append('검사 환경 · '+_printable(json.dumps(definition['env'],ensure_ascii=False)))
        if value.get('checks'):
            lines.append(ui_text('통합 검사 사본에는 Git이 무시하는 파일과 링크 대상이 포함되지 않습니다.',
                                 'The check copy excludes Git-ignored files and link targets.'))
        for check in value.get('checks',[]):
            lines.append(('이전 검사 · ' if check.get('current') is False else '통합 검사 · ')+_printable(check['name'])+' · '+('통과' if check['status']=='passed' else '확인 필요: '+check['outcome']))
            for channel,info in check.get('log_metadata',{}).items():
                if info['truncated']:lines.append('검사 로그 · '+channel+' · 전체 '+str(info['size'])+'바이트 중 앞 4096바이트 표시')
        if value.get('recheck_required'):
            lines.append('폴더가 바뀌어 이전 검사 결과는 사용할 수 없습니다.')
        elif value.get('stale') and not value.get('blocked'):
            lines.append('제출본이 변경되었습니다. 최신 후보와 검사를 다시 준비하세요.')
        for item in value.get('paths',[]):
            state={'pre':'반영 전','evacuated':'원본 보관 중','post':'반영됨'}.get(item['state'],'확인 필요')
            lines.append(state+' · '+display_path(item['path']))
        if value.get('blocked'):lines.append('복구에 필요한 확인 · '+_printable(value['blocked']))
        if value['state']=='review':lines.append('각 파일의 내용을 확인한 뒤, '+str(len(value['members']))+'개 제출본 수락과 원래 폴더 반영을 함께 결정합니다. Git 커밋·push는 별도입니다.')
        return '\n'.join(lines)
    if value.get('kind') == 'work-history':
        from .work_history import render
        return render(value, _printable)
    if value.get('kind') in ('dependency-show','dependency-preview','dependency-change','dependency-history'):
        from .work_dependencies import render
        return render(value,_printable)
    if value.get('kind') in ('ranked-candidates', 'priority-preview', 'priority-change', 'priority-unchanged', 'priority-history'):
        from .candidate_priority import render
        return render(value, _printable, _relation)
    if value.get('kind') in ('project-status', 'project-accepted', 'project-resume'):
        from .project_status import render
        return render(value, _printable)
    if value.get('kind') == 'accepted-title-matches':
        lines = ['같은 제목의 Work가 여러 건입니다. 아래 ID로 열어 주세요.']
        for row in value['items']:
            work = _printable(row['work'])
            state = _RELATION_STATES.get(row['state'], row['state'])
            lines.append(f"{_printable(row['title'])} ({work}) · {state}")
            command = 'scoped-git view ' + work if row.get('view_command') else 'ordinary accepted ' + work
            lines.append(f"  {command}")
        if value['match_count'] > len(value['items']):
            lines.append('일부 항목만 표시합니다. 전체 Work 목록에서 나머지를 확인하세요.')
        return '\n'.join(lines)
    if value.get('kind') == 'accepted-work':
        if 'content' in value:
            return ui_text('수락한 제출본\n', 'Accepted submission\n') + human(value['content'])
        title = _printable(value['title'])
        work = _printable(value['work'])
        revision = value['revision']
        lines = [ui_text(f'{title} ({work}) · 수락한 제출본 {revision}판',
                         f'{title} ({work}) · Accepted revision {revision}')]
        if value['files']:
            lines.extend('  '+display_path(path) for path in value['files'])
            lines.append(ui_text(f'본문 열기 · ordinary accepted {work} --revision {revision} --path 파일',
                                 f'Open file · ordinary accepted {work} --revision {revision} --path FILE'))
        elif value.get('view_command'):
            lines.append(ui_text(f'보호 검토판 열기 · scoped-git view {work} --revision {revision}',
                                 f'Open protected review · scoped-git view {work} --revision {revision}'))
        return '\n'.join(lines)
    if value.get('lifecycle_preview') or 'lifecycle_action' in value:
        names={'pause':'일시정지','resume':'재개','discard':'폐기','replace':'대체'}
        if 'lifecycle_action' in value:
            return names[value['lifecycle_action']]+' 결정을 기록했습니다. 파일은 현재 위치에 그대로 있습니다.'
        lines=[_printable(value['title'])+' ('+value['work']+') · '+names[value['action']], '사유 · '+_printable(value['reason'])]
        if value['target']:lines.append('이어갈 Work · '+_relation(value['target_title'],value['target'],value['target_state'])+' (해당 Work의 승인을 따릅니다.)')
        if value['next_action']:lines.append('다음 행동 · '+_printable(value['next_action']))
        for item in value['changes_from_plan']:
            lines.append('승인 시점 대비 · '+display_path(item['path'])+' · '+FILE_STATUS[item['status']])
        for item in value.get('since_pause',[]):
            if item['status']!='unchanged':lines.append(display_path(item['path'])+' · '+FILE_STATUS[item['status']])
        if value['unobserved_paths']:lines.append('관찰하지 못한 경로 · '+str(value['unobserved_paths'])+'개')
        lines.extend(['파일은 현재 위치에 그대로 남습니다. 적용 후 이전 실행기로 이 기록을 열 수 없습니다.','이 결정을 기록할까요?'])
        return '\n'.join(lines)
    if 'followup_detail' in value:
        detail=_followup_text(value['followup_detail'])
        if 'work_view' not in value:return detail
        work=dict(value['work_view'])
        work['title']=_printable(work['title'])
        return human(work).rstrip()+'\n'+detail
    if 'lifecycle' in value or 'replaces' in value:
        current=dict(value)
        event=current.pop('lifecycle',None)
        sources=current.pop('replaces',[])
        if current.get('state') in ('paused','discarded'):
            lines=[_printable(current['title'])+' — '+('일시정지' if current['state']=='paused' else '폐기')]
        else:lines=[human(current)]
        if event:
            lines.append('마지막 상태 변경 사유 · '+_printable(event['reason']))
            if event['next_action']:lines.append('다음 행동 · '+_printable(event['next_action']))
            if event['target']:lines.append('대체 Work · '+event['target'])
        if sources:lines.append('이 Work로 이어진 작업 · '+', '.join(sources))
        for field,label in [('done','한 일'),('checked','확인한 것'),('remaining','남은 일'),('next_action','다음 행동')]:
            if current.get('saved_progress'):lines.append(label+' · '+_printable(current['saved_progress'][field]))
        for entry in current.get('since_pause',[]):
            if entry['status']!='unchanged':lines.append('중단 이후 · '+display_path(entry['path'])+' · '+FILE_STATUS[entry['status']])
        return '\n'.join(lines)
    if 'error' in value:
        if value.get('interruption'):
            return value['message']
        lines=[value['message']];details=value.get('details')
        if details:
            lines.append(details['reason'])
            lines.extend(_diagnostic_item(i) for i in details.get('items',[]))
            if details.get('omitted'):lines.append('그 밖에 '+str(details['omitted'])+'개가 더 있습니다.')
            lines.append(details['next_action'])
        return '\n'.join(lines)
    state=value.get('state');title=value.get('title') or '작업'
    if value.get('kind')=='execution-readiness':
        if state=='prepared-dispatch-unavailable':return '문서 실행에 필요한 파일은 준비됐지만, 이 설치본에서는 아직 실행할 수 없습니다. 일반 작업과 결과 검토는 계속할 수 있습니다.'
        return '이 설치본에는 문서 실행 구성이 준비되지 않았습니다. 일반 작업과 결과 검토는 계속할 수 있습니다.'
    if 'original' in value and 'click_accepts' in value:
        from .notice_routes import detail_text

        return detail_text(value)
    if 'integration' in value:
        if state=='completed':return '선택한 변경을 Git에 기록했습니다. 작업 결과의 수락 기록과 다른 staging 내용은 보존했습니다.'
        if state=='not-applied':return 'Git에 반영되지 않은 것을 확인했습니다. 현재 변경은 그대로 남아 있습니다.'
        if state=='prepared':
            import base64
            from .credentials import asset_review_prefix
            raw = base64.b64decode(value['diff_base64'])
            assets = value.get('unchecked_assets', {})
            notes = [f'내용 검사 안 함: {display_path(path)} ({kind})' for path, kind in assets.items()]
            for path, row in value.get('line_endings', {}).items():
                label, count = display_path(path), row['crlf_count']
                notes.append(ui_text(f'{label} · Git에 저장할 때만 CRLF → LF로 변환합니다({count}곳). 수락한 원본과 작업 파일은 그대로 둡니다.',
                                     f'{label} · Git will store LF instead of CRLF in {count} places. The accepted copy and working file stay unchanged.'))
            if assets:
                raw = raw.removeprefix(asset_review_prefix(assets))
            patch=raw.decode('utf-8','backslashreplace')
            patch=''.join(c if c in '\n\t' or c.isprintable() else repr(c)[1:-1] for c in patch)
            return '\n'.join(['Git에 기록할 변경: '+', '.join(value['files']),'대상 브랜치: '+value['branch'],
                '메시지: '+value['message'],*notes,patch,value['question']])
        return 'Git 반영이 중간 상태로 남아 있습니다. 현재 Git 상태를 확인한 뒤 복구 여부를 결정해 주세요.'
    if 'delivery' in value:
        if 'notification' in value:return {'emitted':'결과 알림을 보냈습니다.','failed':'결과는 보존돼 있지만 알림을 보내지 못했습니다.','unknown':'결과는 보존돼 있습니다. 알림 전송 여부는 확인이 필요합니다.'}[value['notification']]
        if state=='prepared':
            from datetime import datetime
            lines=[title+' — '+{'submit':'준비된 결과를 검토용으로 제출합니다.','inspect':'작업 현황을 정리합니다.','execute':'승인한 문서 작업을 실행합니다.'}[value['action']]]
            if 'deadline_ns' in value:lines.append('기한: '+datetime.fromtimestamp(value['deadline_ns']/1e9).astimezone().isoformat(timespec='seconds'))
            if value.get('receiver'):lines.append('결과 알림 요청도 함께 기록합니다.')
            lines.append('이 범위로 진행할까요?');return '\n'.join(lines)
        if state=='finished':return {'submit':'검토할 결과를 제출했습니다. 내용을 확인한 뒤 마무리 여부를 결정해 주세요.','inspect':'작업 현황을 기록했습니다.','execute':'맡긴 실행의 결과를 기록했습니다. 결과 내용을 확인해 주세요.'}[value['action']]
        if state=='cancelled':return '실행하지 않은 요청을 취소했습니다. 작업 파일과 수락 기록은 그대로입니다.'
        if value.get('cancel_requested'):return '중단 요청을 기록했습니다. 이미 시작한 처리가 끝났는지 확인 중입니다.'
        return '요청한 단계를 '+('시작할 준비가 됐습니다.' if state=='queued' else '처리 중입니다.')
    if 'run' in value and ('document_write_effect' in value or 'cancel_requested' in value):
        if value.get('cancel_requested'):return '중단 요청을 기록했습니다. 실행이 종료됐는지는 별도로 확인해야 합니다.'
        return '맡긴 문서 실행 상태: '+{'completed':'실행 완료','interrupted':'중단됨','incomplete':'처리 중 또는 확인 필요','unknown':'확인 필요','revoked-before-launch':'시작 전 중단','operator-resolved-unknown':'불명 상태 확인 기록됨'}.get(value.get('status'),'확인 필요')+' — 작업 결과의 수락과는 별개입니다.'
    if value.get('delegation'):return '이 격리 작업의 적용·수락 위임을 '+('철회했습니다.' if state=='revoked' else '기록했습니다. 아직 파일을 적용하지 않았습니다.')
    if 'application' in value:
        if state=='completed':
            lines=['대상 작업 폴더에 결과를 적용하고 수락 기록까지 마무리했습니다.']
            if value.get('retained_original_modified'):lines.append('보존한 원본에 추가 편집이 있습니다: '+', '.join(value['retained_original_modified'])+' — 별도로 보존합니다.')
            if value.get('blocked'):lines.append('현재 파일 상태는 다시 확인해야 합니다: '+failure(value['blocked']['reason']))
            return '\n'.join(lines)
        if state=='cancelled':return '현재 파일이 적용 전 내용과 같음을 확인하고 요청을 취소했습니다. 원래 결과의 수락 상태는 그대로입니다.'
        if state=='pending':
            labels={'pre':'아직 적용 전','post':'적용됨','evacuated':'원본을 보존한 뒤 중단됨','unknown':'확인 필요'}
            lines=['파일 적용을 마무리하기 전입니다. 현재 파일과 중단 기록을 확인한 뒤 이어가야 합니다.']
            lines.extend(item['path']+' — '+labels[item['state']] for item in value.get('paths',[]))
            if value.get('blocked'):lines.append(failure(value['blocked']['reason']))
            if value.get('retained_original_modified'):lines.append('보존한 원본에 추가 편집이 있습니다: '+', '.join(value['retained_original_modified'])+' — 별도로 보존합니다.')
            return '\n'.join(lines)
        return '\n'.join([title+' — '+value.get('destination_label','대상 작업 폴더')+'에 적용할 결과입니다.',value.get('summary',''),
            ('적용이 끝나면 이 결과의 수락도 기록합니다.' if value.get('accepts_result') else '기존 수락 기록은 그대로 유지합니다.'),
            '바뀔 파일: '+', '.join(value.get('files',[])),value.get('question','내용을 확인한 뒤 적용 여부를 결정해 주세요.')])
    if 'children' in value:
        lines=['통합 작업에 연결할 하위 결과입니다.']
        lines.extend(child['title']+' — '+('수락됨' if child['ready'] else '결과 수락 전') for child in value['children'])
        if value.get('removed'):lines.append('이번 구성에서 뺄 작업: '+', '.join(child['title'] for child in value['removed'])+' — 기존 결과와 수락 이력은 보존합니다.')
        lines.append(value['question']);return '\n'.join(lines)
    if state=='planned':
        return '\n'.join([title,value.get('goal',''),'대상: '+', '.join(value.get('scope',[])),
            '확인할 것: '+', '.join(value.get('checks',[])),
            *(['제외: '+', '.join(value['excludes'])] if value.get('excludes') else []),
            *_repository_exclusions(value),
            value.get('question','이 범위로 진행할까요?')])
    if state=='approved':return '이 범위로 진행하겠습니다. 검사가 끝나면 검토할 결과를 보여드리겠습니다.'
    if state=='active':
        if value.get('scope_preview'):
            lines = [title, '기존 승인 파일 · '+', '.join(map(_printable,value['scope'])),
                     '기존 검사 · '+', '.join(map(_printable,value['existing_checks']))]
            if 'revision' in value:
                lines.append(f"{value['revision']}판 수정 요청 · " + _printable(value['revision_request']))
            for key,label in [('excludes','기존 제외'),('edit','추가 수정'),('create','추가 생성'),('checks','추가 검사')]:
                if value[key]:
                    lines.append(label+' · '+', '.join(map(_printable,value[key])))
            lines.append('이유 · '+_printable(value['reason']))
            lines.append('추가 수정 파일의 원문은 기록과 백업에 보관합니다. 생성 경로는 추가 승인할 때 비어 있어야 합니다.')
            if value['first_scope_addition']:
                lines.append('적용하면 이전 실행기로 이 프로젝트 기록을 열거나 새 백업을 복원할 수 없습니다.')
            lines.append('이 파일과 검사를 기존 작업에 추가할까요?')
            return '\n'.join(lines)
        if value.get('scope_added'):
            return '추가 범위를 승인했습니다. 같은 작업에서 이어가세요.'
        if value.get('progress_saved'):
            return '진척을 기록했습니다. 같은 작업에서 이어갈 수 있습니다.'
        added = [entry for delta in value.get('scope_additions',[]) for entry in delta['edit'] + delta['create']]
        scope_line = '추가 승인한 파일 · '+', '.join(map(_printable,added)) if added else ''
        if 'progress' in value:
            note=value['progress']
            lines=[title+' — 마지막 중간 메모']
            if scope_line:
                lines.append(scope_line)
            if note.get('added_after_note'):
                lines.append('메모 뒤에 승인한 파일 · '+', '.join(map(_printable,note['added_after_note']))+' (메모 당시 비교 기준 없음)')
            elif not note['same_approval']:
                lines.append('이전 승인 범위에서 남긴 메모입니다. 현재 승인 계획을 확인하세요.')
            for field,label in [('done','한 일'),('checked','확인한 것'),('remaining','남은 일'),('next_action','다음 행동')]:
                lines.append(label+' · '+_printable(note[field]))
            labels=FILE_STATUS
            lines.extend(_printable(item['path'])+' · '+labels[item['status']] for item in note['files'])
            if note['additional_paths_unavailable']:
                lines.append('추가 경로 확인 불가 · '+str(note['additional_paths_unavailable']))
            return '\n'.join(lines)
        context=value.get('rework')
        if not context and scope_line:
            return title+' — '+scope_line+'\n기존 파일과 추가 파일을 함께 검사하고 한 번에 제출하세요.'
        if not context:return '작업을 진행할 수 있습니다. 수정과 검사가 끝나면 결과를 제출해 주세요.'
        lines=[title+' — 수정 중입니다.','승인한 수정: '+context['approved_request']]
        differences=context.get('differences',{})
        if differences.get('items'):lines.append('마지막 제출 뒤 바뀐 파일: '+', '.join(i['path'] for i in differences['items']))
        diagnostic=context.get('submission_check',{})
        if diagnostic.get('status')=='blocked':
            lines.append(diagnostic['reason'])
            lines.extend(_diagnostic_item(i) for i in diagnostic.get('items',[]))
            if diagnostic.get('omitted'):lines.append('그 밖에 '+str(diagnostic['omitted'])+'개가 더 있습니다.')
        elif diagnostic.get('status')=='unavailable':lines.append('현재 변경 대조를 완료하지 못했습니다.')
        lines.append(context['next_action']);return '\n'.join(lines)
    if state=='review':
        revision = value.get('revision')
        heading = f'제출본 {revision}판을 검토할 수 있습니다.' if revision is not None else '검토할 결과가 준비됐습니다.'
        if ui_language() == 'en':
            heading = f'Revision {revision} is ready for review.' if revision is not None else 'Ready for review.'
        lines = [title + ' — ' + heading]
        lines.extend(_repository_exclusions(value))
        if excluded := value.get('excluded_changes'):
            count = excluded['count']
            lines.append(ui_text(f'제출에서 제외한 변경 {count}건 · 출처 미확인',
                                 f'Excluded changes ({count}) · Unknown origin'))
            labels = {'addition':ui_text('추가','Added'), 'deletion':ui_text('삭제','Deleted'),
                      'modification':ui_text('수정','Modified')}
            if any(item.get('attention') for item in excluded['items']):
                lines.append(ui_text('먼저 확인할 변경이 있습니다. 작업 지침이나 검사에 영향을 줬다면 다시 검사하세요.',
                                     'Review flagged changes first. Repeat checks affected by changes to instructions or inputs.'))
            headings = {'instructions':ui_text('지침·권한 변경 · 별도 확인 필요','Instructions and permissions · Confirm separately'),
                        'sensitive':ui_text('민감한 정보가 있을 수 있는 파일','Potentially sensitive files'),
                        'execution':ui_text('실행·빌드·설정 관련 파일','Scripts, builds and settings'),
                        'structure':ui_text('링크와 폴더 구조 변경','Links and folder structure'),
                        None:ui_text('그 밖의 파일','Other files')}
            previous = None
            labels['missing-unverified'] = ui_text('사라짐 · 계획 때 내용 미확정', 'No longer present · Contents not verified at planning')
            labels['changing'] = ui_text('확인 중 변경됨 · 내용 미확정', 'Changed during review · Contents not verified')
            for item in excluded['items']:
                kind = item.get('attention')
                folder = item['path'].rpartition('/')[0]
                group = (kind,folder if count>20 else '')
                if group != previous and (kind or previous or count>20):
                    lines.append(headings[kind]+(' · '+display_path(group[1]) if group[1] else ''))
                previous = group
                label = labels[item['change']]
                if item.get('unclassified'):
                    label += ui_text(' · 용도 미확인', ' · Unclassified')
                lines.append(label+' · '+display_path(item['path']))
        if value.get('summary'):lines.append(value['summary'])
        if value.get('files'):lines.append(ui_text('확인할 파일: ', 'Files to review: ')+', '.join(value['files']))
        checks = value.get('checks', [])
        planned = [check for check in checks if isinstance(check, str)]
        unresolved = [check['name'] for check in checks
                      if isinstance(check, dict) and check['status'] != 'passed']
        if planned:lines.append(ui_text('계획한 검사: ', 'Planned checks: ')+', '.join(map(_printable, planned)))
        if unresolved:lines.append(ui_text('확인이 남은 항목: ', 'Checks still open: ')+', '.join(unresolved))
        if value.get('current_matches') is False:lines.append(ui_text('검토 후 파일이 바뀌었습니다. 바뀐 내용을 먼저 확인해 주세요.', 'Files changed after review. Check the changes first.'))
        elif value.get('current_unavailable') == 'wrong-workspace' and value.get('review_guidance'):
            lines.append(value['review_guidance'])
        elif value.get('current_matches') is None:lines.append(ui_text('현재 파일을 확인하지 못했습니다. 기록된 결과와 파일 상태를 대조한 뒤 결정해 주세요.', 'Current files could not be verified. Compare them with the recorded result before deciding.'))
        elif planned:
            command = 'ordinary review ' + _printable(value['work'])
            lines.append(ui_text(f'제출한 검사와 결과를 보려면 {command}를 열어 주세요.',
                                 f'Run {command} to see the submitted checks and results.'))
        else:lines.append(value.get('question',ui_text('이대로 마무리할까요, 아니면 고칠 부분이 있을까요?', 'Accept this revision or request changes?')))
        return '\n'.join(lines)
    if state=='completed':
        lines=[title+ui_text(' 작업을 수락한 내용으로 마무리했습니다.', ' — Accepted.')]
        if value.get('current_matches') is False:lines.append(ui_text('그 뒤 파일이 바뀌었습니다. 수락한 내용은 기록에서 다시 볼 수 있습니다.', 'Files have changed since acceptance. You can still review the accepted revision.'))
        elif value.get('current_matches') is None:lines.append(ui_text('수락 기록은 보존돼 있습니다. 현재 파일은 확인하지 못했습니다.', 'The acceptance record is preserved. Current files could not be verified.'))
        return '\n'.join(lines)
    if 'operation' in value and 'recorded' in value:return value['message']
    if 'before' in value and 'after' in value:
        revision = value['revision']
        label = ui_text(f'제출본 {revision}판', f'Submission {revision}')
        lines = [f"{value['title']} — {label} · {value['path']}"]
        before_label = (ui_text('추가 승인 시점', 'When the additional scope was approved')
                        if value.get('before_basis') == 'absent-at-additional-approval'
                        else ui_text('작업 전', 'Before the Work'))
        for key,label in (('before',before_label),('after',ui_text('제출한 내용', 'Submitted content'))):
            body=value[key]
            if body is None:
                continue
            lines.append(label+':')
            if not body['exists']:
                lines.append(ui_text('파일 없음', 'File not present'))
            elif body['text'] is None:
                lines.append(ui_text('본문을 보존했습니다. 이 화면에서는 크기 또는 파일 형식 때문에 표시하지 않습니다.',
                                     'The contents were saved. This view cannot display this size or file type.'))
            else:
                lines.append(body['text'])
            if 'offset' in body:
                span = f"{body['offset']}–{body['end']} / {body['size']}"
                lines.append(ui_text('표시한 바이트 범위 '+span,'Displayed byte range '+span))
                if body['next'] is not None:
                    lines.append(ui_text('같은 명령에 다음 구간을 붙이세요 · ', 'Continue with the same command and ') +
                                 "--cursor " + body['next'])
        return '\n'.join(lines)
    if 'items' in value:
        lines=[]
        for item in value['items']:
            title=item.get('title',item.get('work',item.get('candidate','항목')))
            status=item.get('state','')
            line = _printable(title)+' — '+_RELATION_STATES.get(status,status)
            if item.get('priority', 'unset') != 'unset':
                from .candidate_priority import LABELS
                line += ' · ' + LABELS[item['priority']]
            lines.append(line)
            if 'followup_detail' in item:
                lines.append('  '+_followup_text(item['followup_detail']))
            if 'linked_title' in item:
                lines.append('  관련 Work '+_relation(item['linked_title'],item['linked_work'],item['linked_state']))
        if value.get('next') is not None:lines.append('더 있습니다. 다음 목록을 요청해 주세요.')
        return '\n'.join(lines) or ('이 목록에 표시할 작업이 없습니다.' if 'list_mode' in value else '등록된 항목이 없습니다.')
    if 'choice' in value:
        return {'none':'후속 작업은 없는 것으로 기록했습니다.','undecided':'후속 작업은 아직 정하지 않았습니다.',
                'candidate':'후속 후보를 기록했습니다. 아직 시작하지 않았습니다.','work':'이어갈 작업을 기록했습니다. 실행 승인을 대신하지 않습니다.'}[value['choice']]
    if 'candidate' in value:return value['title']+' 후보를 기록했습니다. 아직 시작하지 않았습니다.'
    if 'enabled' in value:
        names={'official-execution':'문서 작업 실행'}
        selected=', '.join(names.get(name,name) for name in value['enabled'])
        message='선택 기능: '+selected if selected else '선택 실행 기능이 꺼져 있습니다.'
        return message+'\n'+(value['question'] if 'question' in value else '기존 작업 기록과 결과는 계속 확인할 수 있습니다.')
    if value.get('published') is True and 'manifest' in value:
        return '백업 파일을 저장하고 다시 읽어 확인했습니다.\n파일: '+value['destination']+('' if value['receipt_saved'] else '\n백업은 저장됐지만 마지막 백업 정보는 기록하지 못했습니다.')
    if 'verified_export_recorded' in value:
        if not value['verified_export_recorded']:return '아직 확인된 백업 기록이 없습니다.'
        return '마지막으로 확인한 백업 기록이 있습니다.'+(' 그 뒤 기록이 바뀌었습니다.' if value.get('different_root') else '')+'\n백업 파일이 지금도 보관돼 있는지는 별도로 확인해 주세요.'
    return json.dumps(value,ensure_ascii=False,indent=2)


MESSAGES={
 'attribution-limit':'다른 작업의 추가 파일을 한 번에 대조할 수 있는 한도를 넘었습니다. 수정본과 기록은 보존돼 있습니다. 파일을 무시하거나 기록을 지우지 말고 작업 범위를 점검해 주세요.',
 'attribution-policy-changed':'파일을 포함하거나 제외하는 정책이 달라 추가 파일을 안전하게 구분하지 못했습니다. 정책 변경과 수정본을 보존한 채 변경 이유를 확인해 주세요.',
 'attribution-peer-changed':'대조 중에 다른 작업의 상태가 바뀌어 제출하지 않았습니다. 현재 작업과 해당 작업의 최신 상태부터 확인해 주세요.',
 'attribution-heads-changed':'다른 작업의 제출 근거를 읽는 중 작업 상태가 바뀌었습니다. 현재 상태부터 다시 확인해 주세요.',

 'check-report-mismatch':'계획과 검사 결과의 항목 이름 또는 개수가 맞지 않습니다. 제출 중이라면 작업 계획과 누락·추가·중복 항목을 대조하고, 실패·미실행 검사도 그대로 남겨 주세요. 제출이 아닌 조회·수락 등에서 발생했다면 기록을 수정하지 말고 진단을 요청해 주세요.',
 'document-assets-inspection-failed':'문서 실행 파일을 확인하지 못했습니다. 설치본 진단이 필요합니다. 실행이나 기록 변경은 하지 않았습니다.',
 'document-assets-invalid':'문서 실행 파일 구성이 올바르지 않습니다. 설치본 점검이 필요합니다. 실행이나 기록 변경은 하지 않았습니다.',
 'document-assets-changed':'문서 실행 파일이 없어졌거나 바뀌었습니다. 설치본 점검이 필요합니다. 실행이나 기록 변경은 하지 않았습니다.',
 'document-assets-platform':'문서 실행 파일이 이 플랫폼과 맞지 않습니다. 실행이나 기록 변경은 하지 않았습니다.',
 'result-not-awaiting-review':'이 작업은 지금 결과 검토를 기다리는 상태가 아닙니다. 작업 현황에서 진행 중인지 이미 마무리됐는지 확인해 주세요.',
 'selected-partial-staging-conflict':'같은 파일에 별도로 staging한 내용이 있습니다. 그 내용을 보존하려고 멈췄습니다. 어느 변경을 Git에 기록할지 먼저 정해 주세요.',
 'git-hooks-require-manual-integration':'이 저장소는 Git hook을 사용합니다. hook을 건너뛰지 않고 직접 커밋하는 경로로 이어가겠습니다. 현재 staging 내용을 먼저 확인해 주세요.',
 'git-child-outcome-unknown':'Git 처리의 종료를 확인하지 못했습니다. 같은 명령을 반복하지 말고 중단 기록과 현재 Git 상태를 확인해 주세요.',
 'git-integration-context-changed':'검토 후 Git 상태나 파일이 바뀌었습니다. 기존 변경을 보존하고 현재 차이부터 확인해 주세요.',
 'wsl-native-interop-unqualified':'이 경로는 아직 검증되지 않았습니다. Windows PowerShell이나 Windows 데스크톱 앱에서 같은 프로젝트를 열어 주세요.',
 'git-integration-platform-unavailable':'이 플랫폼의 Git 자동 반영은 아직 연결되지 않았습니다. 수락한 결과는 보존되며 Git 반영은 별도로 진행할 수 있습니다.',
 'git-index-lock-present':'이 프로젝트의 Git 잠금(index.lock)이 이미 있습니다. 다른 Git 작업이 실행 중인지 확인하고 그 작업이 끝난 뒤 통합 상태를 확인해 주세요. 잠금 파일을 직접 지우지 마세요.',
 'git-gate-foreign-lock':'현재 Git 잠금이 Colvia가 기록한 파일과 다릅니다. 다른 Git 작업의 종료 여부와 통합 상태를 확인해 주세요. Colvia는 이 잠금을 인수하거나 삭제하지 않았습니다.',
 'git-gate-intent-invalid':'Git 잠금의 복구 근거를 확인하지 못했습니다. 잠금과 중단 기록을 보존하고 진단을 요청해 주세요. 파일이나 기록을 직접 편집하지 마세요.',
 'git-gate-intent-changed':'Git 잠금을 준비한 뒤 복구 근거가 달라졌습니다. 같은 적용을 반복하지 말고 통합 상태와 중단 기록을 먼저 확인해 주세요.',
 'git-gate-attempt-already-recorded':'이 잠금 준비는 이미 기록됐습니다. 같은 적용을 반복하지 말고 통합 상태를 조회한 뒤 기존 복구 경로로 이어가 주세요.',
 'git-gate-intent-ambiguous':'현재 작업에 대응하는 잠금 근거가 여러 개입니다. 자동으로 선택하지 않았습니다. 잠금과 기록을 보존하고 진단을 요청해 주세요.',
 'git-lock-owner-still-live':'이 잠금을 만든 실행이 아직 종료되지 않았습니다. 해당 Git 작업의 종료를 확인한 뒤 통합 상태를 조회해 주세요. 잠금을 강제로 해제하지 마세요.',
 'git-index-lock-unrecorded':'중단 당시 Git 잠금의 소유 정보를 확정하지 못했습니다. index.lock을 지우거나 commit하지 말고, 보존한 중단 기록과 Git 상태의 점검을 요청해 주세요.',
 'git-index-lock-not-owned':'다른 실행이 사용하는지 확인할 수 없는 Git 잠금이 있습니다. index.lock을 지우거나 commit하지 말고 중단 기록을 먼저 점검해 주세요.',
 'feature-not-enabled':'이 프로젝트에서는 문서 실행 기능이 꺼져 있습니다. 필요한 경우 기능 설정을 먼저 확인해 주세요.',
 'configuration-preview-changed':'기능 설정이 그 뒤 바뀌었습니다. 현재 설정을 확인한 뒤 다시 결정해 주세요.',
 'runtime-entry-selection-changed':'실행환경이 갱신됐습니다. 같은 Colvia 실행기로 새 명령을 시작해 주세요.',
 'runtime-selection-changed':'실행환경이 갱신됐습니다. 진행 상태를 새 명령에서 확인해 주세요.',
 'dedicated-runtime-mismatch':'Colvia 전용 실행환경과 현재 실행기가 맞지 않습니다. Python 설정 대신 설치된 Colvia 실행기를 사용해 주세요.',
 'workspace-registration-required':'같은 프로젝트의 새 작업 폴더입니다. 첫 작업을 시작하면 이 폴더의 기록을 연결합니다. 아직 다른 폴더의 상태를 이곳의 상태로 판단하지 않습니다.',
 'runtime-feature-unavailable':'이 실행환경에서는 해당 선택 기능을 사용할 수 없습니다.',
 'backup-destination-exists':'같은 이름의 파일이 있습니다. 기존 백업은 보존하고 다른 저장 위치를 지정해 주세요.',
 'update-trust-verification-failed':'배포 파일의 서명이나 무결성을 확인하지 못해 중단했습니다. 기록은 지우지 않았습니다. 배포 안내를 확인해 주세요.',
 'update-download-failed':'배포 파일을 받지 못했습니다. 네트워크와 배포 주소를 확인해 주세요.',
 'release-update-approval-invalid':'갱신 확인값을 읽을 수 없습니다. 관리 도구에서 갱신 대상을 다시 확인해 주세요.',
 'release-update-approval-changed':'승인한 뒤 갱신 대상이나 현재 설치가 달라졌습니다. 최신 대상과 기존 설치를 확인해 주세요.',
 'update-trust-repair-required':'갱신을 확인할 정보가 없습니다. 기존 기록을 보존한 채 관리 도구 복구가 필요합니다.',
 'runtime-repair-required':'선택된 실행환경을 확인할 수 없습니다. Python 설정을 바꾸기보다 관리 도구 복구를 진행해 주세요.',

 'effect-busy':'다른 처리가 파일 적용 상태를 확인하고 있습니다. 잠시 뒤 현황을 확인해 주세요.',
 'external-effect-pending':'중단되거나 진행 중인 파일 적용을 먼저 확인해야 합니다. 기록과 파일은 보존돼 있으며, 상태 조회로 이어갈 수 있습니다.',
 'scoped-git-revision-receipt-changed':'지금 표시되는 제출판의 수정 영수증을 확인한 뒤 수정 요청을 다시 보내세요.',
 'scoped-git-unsupported-filename':'이 파일 경로에는 보호 Work를 사용할 수 없습니다. 대상 파일의 경로를 확인해 주세요.',
 'scoped-git-attribute-or-ignore-unsupported':'Git 속성 또는 제외 규칙을 확인할 수 없거나 지원하지 않는 설정이 있습니다. 대상 경로와 규칙을 확인해 주세요.',
 'scoped-git-eol-preimage-mismatch':'현재 파일의 줄바꿈이 지정한 Git 속성에 맞지 않습니다. 기존 파일을 보존하고 줄바꿈을 확인한 뒤 새 계획을 확인해 주세요.',
 'scoped-git-eol-text-required':'명시한 줄바꿈을 적용하려면 파일을 일반 텍스트로 확인할 수 있어야 합니다. 파일 형식과 줄바꿈 설정을 확인해 주세요.',
 'scoped-git-eol-mismatch':'제출한 파일의 줄바꿈이 지정한 Git 속성에 맞지 않습니다. 파일의 줄바꿈을 확인한 뒤 다시 제출해 주세요.',
 'scoped-git-invalid-check':'보호 Work의 검사는 승인한 입력 파일을 검사 명령으로 사용해야 합니다. 검사 입력과 명령을 확인해 주세요.',
 'scoped-git-unsupported-check-option':'이 검사 옵션은 보호 Work에서 허용되지 않습니다.',
 'scoped-git-unqualified-tool':'이 보호 실행 도구의 종류·버전·확인 파일이 현재 설치의 승인 조건과 다릅니다.',
 'scoped-git-tool-changed':'승인할 실행 도구가 바뀌었습니다. 설치와 실행 도구를 확인해 주세요.',
 'scoped-git-codex-plan-scope-unsupported':'이 Windows Codex 조합은 이미 있는 최상위 파일 한 개의 수정과 기본 봉인 검사만 지원합니다.',
 'scoped-git-start-preview-changed':'미리 보는 사이 Work 기록이 바뀌었습니다. 최신 기록을 확인한 뒤 다시 미리 보세요.',
 'scoped-git-start-preview-unavailable':'이 설치에서 새 Work를 미리 볼 수 없습니다.',
 'scoped-git-worktree-required':'보호 Work에는 연결된 Git 프로젝트가 필요합니다.',
 'scoped-git-codex-namespace-plan-unproven':'승인한 삭제·이름 변경을 확인하지 못했습니다. 해당 Work 상태를 조회해 주세요.',
 'scoped-git-unavailable-index':'이 Git 작업 폴더의 인덱스를 안전하게 확인할 수 없습니다. 연결과 진행 중인 Git 작업을 확인해 주세요.',
 'scoped-git-external-network-unavailable':'이 보호 Work 설정으로는 외부 연결을 승인할 수 없습니다.',
 'project-reconnect-or-move-review-required':'이 폴더는 이전 프로젝트와 일치합니다. 백업 기록을 복원하고 재연결을 확인하세요. 폴더를 옮겼다면 이동 기록을 확인하세요.',
 'instance-rebind-not-pending':'재연결을 기다리는 복원 기록이 없습니다. 대상 폴더와 백업을 확인하고 기록을 복원한 뒤 재연결을 미리 보세요.',
 'scoped-git-release-unqualified':'이 설치 환경에서 확인된 보호 Work 실행 방법이 없습니다. 설치판의 지원 환경을 확인해 주세요.',
 'scoped-git-mac-claude-login-required':'에이전트에게 Claude 로그인을 확인해 달라고 요청하세요. 로그인 안내가 나오면 평소 Claude Code에서 직접 로그인하세요.',
 'scoped-git-mac-claude-install-layout-unsupported':'Mac 가명 Work는 Claude Code의 공식 네이티브 설치 경로가 필요합니다. 설치 방식을 확인해 주세요.',
 'scoped-git-mac-claude-version-unsupported':'Claude Code를 2.1.340 이상으로 업데이트한 뒤 새 Work를 시작해 주세요.',
 'scoped-git-mac-native-port-unavailable':'이 Mac 설치판에 확인된 보호 Work 실행 구성요소를 찾을 수 없습니다. 지원이 확인된 설치판에서 작업 계획을 다시 시작해 주세요.',
 'scoped-git-codex-managed-home-required':'Colvia 전용 Codex 설정 폴더를 준비한 뒤 다시 실행하세요.',
 'scoped-git-node-inputs-invalid':'승인한 Prettier 입력 목록이나 설치 파일을 확인할 수 없습니다. 목록과 기존 설치 상태를 확인해 주세요.',
 'scoped-git-node-inputs-changed':'현재 Prettier 파일이 승인한 바이트와 다릅니다. 기존 제출판을 유지하고 새 계획을 확인해 주세요.',
 'scoped-git-node-inputs-overlap':'승인 파일이나 검사 입력에 node_modules 경로가 함께 있어 기존 의존성을 투영할 수 없습니다.',
 'scoped-git-claude-permission-mode-unproven':'Claude의 보호 권한 모드를 확인하지 못했습니다. Work를 조회하세요.',
 'scoped-git-codex-host-in-place-unavailable':'현재 공식 Codex 설치에서 보조 실행의 격리 조건을 확인하지 못했습니다. Work 상태와 공식 설치를 확인해 주세요.',
 'scoped-git-codex-search-path-unverified':'Codex가 실행에 사용하는 검색 폴더에서 검증되지 않은 파일을 발견했습니다. 보호 Work 상태를 확인하세요.',
 'protected-tool-codex-installed-protection-unverified':'현재 공식 Codex의 보조 파일 출처와 실행 보호 조건을 확인해야 합니다. 보호 Work 미리보기에서 확인 상태를 조회해 주세요.',
 'protected-tool-codex-standalone-unverified':'현재 Codex의 공식 설치 구조나 실행 파일을 확인하지 못했습니다. 공식 설치를 확인한 뒤 보호 Work 미리보기를 다시 실행해 주세요.',
 'protected-tool-codex-rg-source-unverified':'공식 Codex 태그에서 검색 도구의 출처를 확인하지 못했습니다. 공식 설치 상태와 네트워크를 확인한 뒤 보호 Work 준비를 다시 실행해 주세요.',
 'protected-tool-codex-rg-content-mismatch':'설치된 검색 도구가 공식 Codex 태그의 배포 파일과 다릅니다. 공식 설치를 복구한 뒤 보호 Work 준비를 다시 실행해 주세요.',
 'protected-tool-codex-rg-verification-required':'Codex 검색 도구(rg)의 출처 확인이 필요합니다. 보호 도구 미리보기에서 다운로드를 확인하고 준비를 승인하세요. 준비가 끝나면 기존 Work를 이어갈 수 있습니다.',
 'work-selection-ambiguous':'일반 Work와 보호 Work에 같은 ID가 있습니다. 해당 유형을 지정해 Work를 열어 주세요.',
 'protected-tool-codex-search-path-unverified':'기존 Codex의 실행 검색 폴더를 검증할 수 없습니다. 공식 설치를 확인한 뒤 보호 Work 미리보기를 다시 실행해 주세요.',
 'scoped-git-codex-runtime-changed':'기록한 Codex 경로에서 같은 공식 실행 묶음을 확인하지 못했습니다.',
 'scoped-git-codex-runtime-version-unqualified':'실행한 Codex의 버전 응답이 이 설치판의 검증 버전과 다릅니다.',
 'scoped-git-codex-runtime-image-unproven':'시작과 봉인에서 같은 Codex 실행 파일을 확인하지 못했습니다. Work를 조회하세요.',
 'scoped-git-agent-launch-unproven':'시작에 기록한 Claude 실행 근거를 확인하지 못했습니다. Work를 조회하세요.',
 'scoped-git-release-tools-changed':'승인된 보호 실행 도구와 현재 도구가 다릅니다. 이 Work를 시작할 수 없습니다.',
 'protected-tool-source-unavailable':'이 조합에 필요한 공식 배포본을 확인할 수 없습니다. 현재 도구와 기록을 보존합니다.',
 'protected-tool-setup-required':'첫 보호 Work를 시작하기 전에 Colvia 전용 도구를 준비해 주세요.',
 'protected-tool-cache-changed':'이전에 준비한 도구의 검증 기록이 달라졌습니다. 현재 사본을 보존한 채 설치 상태를 확인해 주세요.',
 'protected-tool-release-pins-changed':'준비한 도구가 현재 출시판에서 보호 실행에 고정한 도구와 일치하지 않습니다.',
 'protected-tool-preflight-changed':'준비할 도구 목록이나 설치판이 바뀌었습니다. 필요한 공간과 공급처를 다시 확인해 주세요.',
 'protected-tool-local-source-changed':'재사용할 도구가 바뀌었습니다. 도구 준비 미리보기에서 현재 파일과 내려받을 크기를 다시 확인해 주세요.',
 'protected-tool-os-verification-required':'macOS 시스템 도구가 이 출시판의 검증 조건과 달라졌습니다. 해당 보호 실행 조합을 다시 검증해야 합니다.',
 'protected-tool-download-interrupted':'도구 다운로드가 중단됐습니다. 분리된 준비 상태를 확인한 뒤 같은 준비 명령으로 이어가세요.',
 'protected-tool-verification-failed':'도구 바이트나 공급자 서명을 확인하지 못했습니다. 현재 조합의 준비 상태를 확인해 주세요.',
 'protected-tool-space-required':'Colvia 전용 도구를 준비할 공간이 부족합니다. 공간을 확보한 뒤 다시 준비해 주세요.',
 'protected-tool-login-terminal-required':'공식 로그인을 시작하려면 사용자 터미널에서 명령을 실행해 주세요.',
 'protected-tool-login-unconfirmed':'공식 로그인 완료를 확인하지 못했습니다. 사용자 터미널에서 전용 로그인 상태를 확인해 주세요.',
 'protected-tool-complete-selection-required':'전용 도구 자동 선택에는 도구 경로를 비워 주세요. 이미 고정한 경로를 사용하는 경우 세 경로를 함께 지정하세요.',
 'scoped-git-agent-cli-missing':'지정한 위치에서 에이전트 CLI를 찾을 수 없습니다. 공식 배포 경로에서 이 설치판이 확인한 버전을 준비한 뒤 다시 확인하세요.',
 'protected-tool-bundled-input-unavailable':'이 설치판의 Windows 보호 도구를 확인하지 못했습니다. 설치판을 점검한 뒤 미리보기를 다시 실행하세요.',
 'scoped-git-agent-cli-unverified':'선택한 CLI가 이 설치판에서 확인한 실행 파일과 일치하지 않습니다. 확인한 버전의 실행 파일을 선택한 뒤 다시 확인하세요.',
 'scoped-git-agent-login-required':'보호 Work에 Claude 구독 로그인이 필요합니다. 검증된 Claude Code를 열어 기존 계정으로 로그인한 뒤 새 보호 Work를 시작하세요.',
 'scoped-git-codex-workspace-routing-failed':'Codex가 ChatGPT 작업 공간에 연결하지 못했습니다. 인터넷 연결과 서비스 상태를 확인한 뒤 새 Work를 시작하세요.',
 'scoped-git-codex-account-unverified':'Codex가 보호 Work용 계정을 확인하지 못했습니다. 전용 Codex에서 ChatGPT 개인 구독을 확인한 뒤 새 Work를 시작하세요.',
 'scoped-git-codex-login-required':'보호 Work용 Codex 로그인이 필요합니다. 전용 환경의 Codex 로그인에서 ChatGPT로 로그인하고, 터미널에 Logged in using ChatGPT가 표시되면 새 보호 Work를 시작하세요.',
 'scoped-git-codex-managed-policy-unconfirmed':'이 실행에 적용되는 Codex 관리 정책을 확인하지 못해 목표를 보내기 전에 멈췄습니다. Colvia 전용 Codex 환경을 확인한 뒤 보호 Work를 다시 시작하세요.',
 'scoped-git-codex-managed-policy-unsupported':'이 실행에 적용되는 Codex 정책 요구는 보호 Work에서 지원하지 않습니다. 개인 구독용 Codex 환경을 선택하거나 관리자에게 문의한 뒤 다시 시작하세요.',
 'scoped-git-codex-managed-policy-changed':'Work를 시작하는 동안 Codex 정책 확인 결과가 달라져 목표를 보내기 전에 멈췄습니다. Colvia 전용 Codex 환경을 확인한 뒤 다시 시작하세요.',
 'scoped-git-codex-managed-policy-post-turn-unconfirmed':'Codex 작업 실행 뒤 관리 정책을 다시 확인할 수 없어 제출을 막았습니다. Colvia 전용 Codex 환경을 확인한 뒤 다시 시작하세요.',
 'scoped-git-codex-managed-policy-post-turn-changed':'Codex 작업 실행 뒤 관리 정책 변경을 확인해 제출을 막았습니다. Colvia 전용 Codex 환경을 확인한 뒤 다시 시작하세요.',
 'scoped-git-release-approval-changed':'보호 Work를 승인한 설치와 현재 설치가 다릅니다. 기존 제출판을 보존하고 새 계획을 확인해 주세요.',
 'scoped-git-parent-creation-unconfirmed':'상위 폴더 생성 결과를 확인할 수 없습니다. 현재 파일과 폴더를 그대로 유지하며 반영 예약을 확인해 주세요.',
 'scoped-git-new-parent-effects-unqualified':'새 상위 폴더가 필요한 파일 변경은 아직 이 설치판에서 반영할 수 없습니다.',
 'scoped-git-revision-not-found':'이 Work에서 요청한 번호의 제출판을 찾을 수 없습니다. Work 현황에서 최근 제출판을 확인하세요.',
 'scoped-git-windows-workspace-path-too-long':'Windows에서 승인 파일이나 Git 인덱스 경로가 너무 깁니다. 연결 이동 절차로 프로젝트 경로를 짧게 하거나 더 짧은 경로의 파일을 맡겨 주세요.',
 'scoped-git-windows-private-path-too-long':'Windows에서 Colvia가 검사나 반영에 사용할 임시 경로가 너무 깁니다. 더 짧은 경로의 파일을 맡기거나 연결된 기록 위치를 준비한 뒤 다시 시도하세요.',
 'effect-outcome-unknown':'파일 적용의 완료 여부를 확정하지 못했습니다. 원본과 준비한 결과를 보존하고 중단 상태를 유지합니다. 상태를 먼저 확인해 주세요.',
 'effect-path-unknown':'적용 중 확인했던 파일과 현재 내용이 다릅니다. 양쪽 파일을 보존한 채 차이를 확인해 주세요. 자동으로 덮어쓰거나 되돌리지 않습니다.',
 'worker-outside-scope-change':'적용 범위 밖 파일도 바뀌었습니다. 원래 적용 조건을 다시 확인할 때까지 중단 상태를 유지합니다.',
 'effect-destination-occupied':'적용할 위치에 다른 파일이 생겼습니다. 기존 파일과 준비한 결과를 모두 보존했습니다. 어느 내용을 남길지 먼저 확인해 주세요.',
 'effect-staging-already-exists':'이 적용 요청의 준비 파일이 이미 있습니다. 기존 자료는 보존합니다. 적용 현황을 확인하고, 시작되지 않은 요청이면 새 적용 요청을 준비해 주세요.',
 'worker-policy-edit-unsupported':'파일 관측 규칙을 바꾸는 .gitignore 수정은 이 자동 적용 경로에서 지원하지 않습니다. 규칙 변경을 별도로 검토한 뒤 나머지 결과를 준비해 주세요.',
 'worker-source-files-changed':'수락 전 원본 결과가 바뀌어 적용을 멈췄습니다. 적용 현황에서 바뀐 부분을 확인해 주세요.',
 'effect-ancestor-changed':'대상 파일의 상위 폴더가 바뀌었습니다. 현재 파일과 보존 원본을 유지한 채 적용 현황을 확인해 주세요.',
 'effect-staged-file-missing':'적용할 사본이 없어 이어갈 수 없습니다. 원본이 그대로라면 적용 요청을 취소할 수 있습니다.',
 'effect-evacuated-file-changed':'보존한 원본에 추가 편집이 확인됐습니다. 추가 내용을 잃지 않도록 적용을 멈추고 파일을 보존했습니다.',
 'effect-evacuated-file-missing':'중단 복구에 필요한 원본 파일을 찾지 못했습니다. 자동으로 재생성하거나 적용을 완료하지 않습니다.',
 'worker-destination-baseline-changed':'대상 폴더의 시작 내용이 이 결과의 기준과 다릅니다. 현재 파일을 보존하고 두 작업의 기준부터 맞춰야 합니다.',
 'worker-destination-has-active-work':'대상 폴더에서 다른 작업이 진행 중이거나 검토를 기다리고 있습니다. 그 작업을 먼저 확인해 주세요.',
 'worker-reservation-required':'반영 예약 기록이 없습니다. 원본과 준비 파일을 보존하고 적용 현황을 확인하세요.',
 'worker-application-cancelled':'이미 취소한 반영 요청입니다. 원본과 제출본을 확인하세요.',
 'worker-recovery-authorization-mismatch':'처음 승인한 사람, 권한 또는 수락 문구가 다릅니다. 원래 승인 내용을 확인하세요.',
 'worker-acceptance-selection-changed':'수락 기록이 이 반영 요청의 제출본과 일치하는지 확인할 수 없습니다. 원래 기록을 확인하세요.',
 'worker-source-selection-changed':'적용 대상으로 확인했던 결과의 상태가 바뀌었습니다. 최신 결과를 다시 확인해 주세요.',
 'worker-policy-context-mismatch':'두 작업 폴더의 파일 관측 규칙이 다릅니다. 설정을 확인하기 전에는 결과를 자동 적용할 수 없습니다.',
 'worker-cancel-requires-all-pre':'이미 적용된 부분이 있어 단순 취소할 수 없습니다. 현재 파일을 보존하고 중단된 적용의 상태부터 확인해 주세요.',
 'effect-writer-unavailable':'이 환경에는 검증된 파일 적용 경로가 없습니다. 결과 검토는 가능하지만 자동 적용은 진행하지 않습니다.',
 'effect-filesystem-unqualified':'이 파일시스템의 안전한 적용 동작은 아직 확인되지 않았습니다. 자동 적용을 시작하거나 이어가지 않습니다.',
 'effect-staging-volume-mismatch':'원본을 안전하게 보존할 공간이 대상 폴더와 같은 볼륨에 필요합니다. 현재 구성에서는 자동 적용하지 않습니다.',
 'composition-required-child-missing':'아직 수락되지 않았거나 다시 연결해야 할 하위 결과가 있습니다. 하위 작업 현황을 먼저 확인해 주세요.',
 'composition-child-changed':'연결한 하위 결과가 바뀌었습니다. 통합 결과를 수락하기 전에 변경된 하위 결과를 다시 확인해 주세요.',
 'composition-rebind-required':'통합 관계가 있는 계획입니다. 하위 결과를 명시적으로 다시 연결하고 새 계획을 확인해 주세요.',
 'composition-report-required':'통합 결과를 설명할 문서가 아직 없습니다. 합의한 문서를 작성해 함께 제출해 주세요.',
 'composition-integration-check-failed':'통합 검사 중 통과하지 못한 항목이 있습니다. 해당 결과를 확인한 뒤 제출해 주세요.',
 'stale-composition-rebind-receipt':'하위 작업 현황이 바뀌었습니다. 현재 결과를 다시 확인한 뒤 연결해 주세요.',
 'delivery-prepared-files-changed':'제출을 준비한 뒤 파일이 바뀌었습니다. 현재 변경을 확인한 뒤 새 제출 요청을 준비해 주세요.',
 'delivery-dependency-changed':'맡긴 작업의 기준이 바뀌었습니다. 현재 작업 상태를 확인해 주세요.',
 'delivery-deadline':'요청한 기한이 지났습니다. 남은 작업 상태를 확인한 뒤 다시 범위를 정해 주세요.',
 'delivery-cancelled':'중단 요청이 있어 다음 단계를 시작하지 않았습니다.',
 'notice-emission-already-attempted':'이미 알림을 시도한 결과입니다. 다시 보내지 않고 기존 결과를 확인합니다.',
 'execution-qualified-runtime-required':'이 소스 경로에는 검증된 실행환경이 아직 연결되지 않았습니다. 설치본 검증 후 사용할 수 있습니다.',
 'knowledge-default-browser-unavailable':'기본 브라우저를 열지 못했습니다. 이 운영체제의 로그인 세션에서 다시 실행해 주세요.',
 'knowledge-catalog-invalid':'연결 목록 형식을 확인해 주세요.',
 'knowledge-document-replaced':'등록된 문서가 교체됐습니다. 연결할 파일을 다시 확인해 주세요.',
 'knowledge-binding-changed':'이 프로젝트의 연결이 달라졌습니다. 문서 연결을 확인해 주세요.',
 'knowledge-source-not-found':'이 프로젝트에 연결된 출처를 찾지 못했습니다.',
 'invalid-command-input':'입력한 경로나 옵션 형식을 확인해 주세요. 작업 상태는 상태 조회로 확인할 수 있습니다.',
 'invalid-git-tree':'Git 파일 목록을 해석할 수 없습니다. Git 상태를 확인한 뒤 이어가 주세요.',
 'scope-primary-workspace-only':'격리 작업 폴더에서는 범위를 확장할 수 없습니다. 원래 계획을 확인하세요.',
 'scope-first-submission-only':'첫 제출 전이거나 수정 요청을 받은 진행 중 일반 작업에서 파일을 추가할 수 있습니다.',
 'scope-peer-overlap':'추가하려는 경로가 다른 작업의 제출 근거와 겹칩니다. 양쪽 파일과 제출본을 확인하세요.',
 'scope-peer-read-limit':'다른 작업의 제출 이력이 조회 한도를 넘었습니다. 파일을 보존하고 별도 작업으로 진행하세요.',
 'scope-peer-history-uncertain':'다른 작업의 제출 이력을 대조할 수 없습니다. 기록과 파일을 보존하고 확인하세요.',
 'scope-preview-stale':'작업 또는 경로가 바뀌었습니다. 추가할 범위를 다시 확인하세요.',
 'scope-original-changed':'기존 파일이 처음 상태와 달라 추가하지 않았습니다. 현재 변경을 보존하고 별도로 검토하세요.',
 'scope-original-unavailable':'처음에 관찰한 일반 파일인지 확인할 수 없습니다. 이미 생긴 파일은 소급 승인할 수 없습니다.',
 'scope-create-occupied':'생성 경로가 이미 사용 중이거나 기존 기록과 겹칩니다. 다른 빈 경로를 선택하세요.',
 'scope-parent-uncertain':'기존 상위 폴더와 경로 표기를 확인하세요.',
 'scope-path-overlap':'기존 범위 또는 추가하려는 다른 경로와 겹칩니다.',
 'scope-protected-path':'보호·제외 경로는 추가할 수 없습니다.',
 'scope-history-mismatch':'이전 승인과 추가 승인 기록이 일치하지 않습니다.',
 'scope-original-conflict':'생성 경로가 최초 파일 기록과 겹칩니다.',
 'progress-view-stale':'작업이나 메모가 바뀌었습니다. 현재 작업을 다시 열어 내용을 확인하세요.',
 'work-view-changed':'작업을 보는 사이 상태가 바뀌었습니다. 현재 작업을 다시 열어 내용을 확인하세요.',
 'progress-first-submission-only':'첫 제출 전인 진행 중 일반 작업에서만 중간 메모를 남길 수 있습니다.',
 'progress-work-mismatch':'이 메모가 현재 작업의 기록과 일치하지 않습니다. 작업과 기록 위치를 확인하세요.',
 'invalid-progress-files':'메모의 파일 목록이 승인 범위와 일치하지 않습니다. 기록을 확인하세요.',
 'invalid-progress-text':'메모에는 항목마다 2,048자 이내의 짧은 한 줄을 입력하세요.',
 'invalid-scope':'수정할 파일을 중복 없이 한 번씩 지정해 주세요.',
 'boundary-swallows-protected':'다른 작업 폴더나 관리 영역 안의 파일은 이 작업에서 수정할 수 없습니다. 해당 작업 폴더에서 시작해 주세요.',
 'work-not-found':'이 작업을 찾지 못했습니다. 작업 목록에서 제목을 확인해 주세요.',
 'access-denied':'파일 또는 폴더 접근이 차단돼 진행을 멈췄습니다. 차단된 경로와 필요한 접근 권한(읽기·쓰기·실행)을 확인해 주세요. 변경 요청 중이었다면 다시 실행하기 전에 현재 상태를 확인해 주세요.',
 'list-changed-or-invalid-cursor':'목록이 바뀌었거나 이어보기 정보가 맞지 않습니다. 목록을 다시 열어 주세요.',
 'list-changed':'목록을 읽는 동안 상태가 바뀌었습니다. 목록을 다시 열어 주세요.',
 'followup-view-changed':'후속 기록을 읽는 동안 상태가 바뀌었습니다. 작업을 다시 조회해 주세요.',
 'stale-plan-receipt':'계획이 바뀌었습니다. 현재 계획을 확인한 뒤 진행해 주세요.',
 'stale-result-receipt':'검토 대상이 바뀌었습니다. 현재 결과를 확인한 뒤 결정해 주세요.',
 'reviewed-files-changed':'검토 후 파일이 바뀌었습니다. 기존 검토판을 열어 차이를 확인하고 수정 요청으로 새 판을 만든 뒤 수락해 주세요.',
 'attributed-result-not-supported':'이 수정본의 다른 작업 추가 파일 근거는 현재 다른 폴더 적용에서 지원하지 않습니다. 같은 폴더의 검토·수락·본문 조회는 가능합니다.',
 'attribution-checks-required':'다른 작업의 추가 파일을 대조한 수정본은 계획한 검사를 모두 통과해야 제출할 수 있습니다. 실패하거나 확인하지 못한 검사를 통과로 적지 마세요. 수정본은 보존하고 남은 검사나 범위 결정을 확인해 주세요.',
 'plan-not-awaiting-approval':'이미 계획 승인 단계를 지난 작업입니다. 작업 현황에서 승인한 범위와 검사 항목을 확인해 주세요.',
 'attribution-discovery-limit':'다른 작업의 추가 파일을 자동 대조하는 고정 한도를 넘었습니다. 수정본과 기록은 보존됩니다. 이번 예외로는 계속 제출할 수 없으며, 일반 외부 변경 복구는 아직 지원하지 않습니다.',
 'work-title-not-found':'같은 제목의 Work를 찾지 못했습니다. project status --accepted에서 수락판 제목을 확인하세요.',
 'work-title-search-incomplete':'제목을 끝까지 대조하지 못했습니다. 수락판 목록에 표시된 Work ID로 열어 주세요.',
 'work-not-currently-accepted':'현재 수락 상태인 Work가 아닙니다. 이전에 수락한 판은 Work 이력에서 확인하세요.',
 'path-not-in-accepted-result':'이 파일은 수락한 제출본의 변경 파일에 없습니다.',
 'accepted-result-changed':'화면에서 선택한 수락판과 현재 수락판이 다릅니다. 수락판 목록을 다시 확인해 주세요.',
 'outside-scope-change':'승인 범위 밖의 변경을 확인해 주세요. 원본과 작업 결과는 모두 보존하세요. 범위 밖의 파일을 결과물 위치로 옮겼다면 결과물을 별도 파일로 작성하고 승인 경로를 다시 확인하세요.',
 'opaque-edit-not-supported':'이 작업에는 링크나 submodule 내부 편집을 포함할 수 없습니다. 일반 파일로 범위를 정해 주세요.',
 'wrong-workspace':'이 결과는 다른 작업 폴더에서 만들어졌습니다. 해당 작업 폴더에서 이어가 주세요.',
 'update-space-insufficient':'갱신에 필요한 공간이 부족합니다. 대상 볼륨의 공간을 확보해 주세요.',
 'package-space-unavailable':'배포 파일을 풀 공간이 부족합니다. 대상 볼륨의 공간을 확보해 주세요.',
 'update-space-query-unavailable':'대상 볼륨의 남은 공간을 확인하지 못했습니다. 볼륨과 접근 권한을 확인해 주세요.',
 'update-disk-full':'파일을 저장하던 중 대상 볼륨의 공간이 부족해 중단했습니다. 실행 상태를 먼저 확인해 주세요.',
 'git-prerequisite-required':'Git 저장소를 연결하려면 Colvia 관리 도구에 Git을 등록해 주세요. Git이 설치되어 있다면 사용하려는 실행 파일의 절대 경로로 git-register-preview를 먼저 실행하세요.',
 'git-registration-review-changed':'Git 등록을 미리 본 뒤 실행 파일이나 설치 상태가 달라졌거나 확인 시간이 지났습니다. 현재 상태에서 새 미리보기를 확인해 주세요.',
 'git-registration-outcome-unknown':'Git 등록을 저장한 결과를 확정하지 못했습니다. 같은 적용을 반복하기 전에 현재 등록과 새 미리보기를 확인해 주세요.',
 'git-registration-replacement-required':'이미 등록된 Git이 있습니다. 이전 등록을 교체할지 확인하고 git-register의 --replace 옵션으로 적용해 주세요.',
 'store-busy':'다른 기록 처리가 진행 중입니다. 잠시 뒤 상태를 확인해 주세요.',
 'store-outcome-unknown':'처리 결과를 확정하지 못했습니다. 같은 요청을 반복하기 전에 실행 기록을 확인해 주세요.',
 'recovery-required':'중단된 기록 저장을 복구해야 합니다. 복구 안내를 확인해 주세요.',
}


_ENGLISH_FAILURE = {
    'protected-tool-codex-rg-verification-required': 'The Codex search tool (rg) needs verification. Review the download in the protected tools preview and approve preparation. Then continue the same Work.',
    'scoped-git-codex-sealed-check-unproven': 'Required information or tools could not be verified. Check access and tool availability. Check the current status before repeating the request.',
    'scoped-git-claude-shutdown-incomplete': 'Colvia could not verify closure of the Claude process and its communication pipes. Check the Work status and any existing review.',
    'scoped-git-claude-transport-timeout': 'Claude did not finish a startup or tool communication operation within its own limit. Check the Work status and any existing review.',
    'scoped-git-claude-provider-exit': 'Claude exited before Colvia verified completion. Check the Work status and any existing review.',
    'scoped-git-claude-transport-eof': 'The connection to Claude closed. Check the Work status and any existing review.',
    'scoped-git-claude-cancelled': 'The protected Claude Work was cancelled. Check the Work status and any existing review.',
    'scoped-git-codex-connection-closed': 'The connection to Codex closed. Check the Work status and any existing review before continuing.',
    'scoped-git-codex-approved-operation-timeout': 'An approved tool operation did not finish within its own limit. Check the Work status and any existing review before continuing.',
    'scoped-git-windows-claude-process-exited': 'Claude Code exited unsuccessfully. Check the Work status and any existing review before continuing.',
    'scoped-git-claude-extension-inventory-unproven': 'Colvia could not verify the built-in Claude Code plugins. The protected Work did not start. Check your Claude Code version and protected tools.',
    'scoped-git-claude-extensions-active': 'Colvia stopped because it could not confirm that all Claude Code plugins and skills were off. Check your Work status and protected tools.',
    'scoped-git-windows-claude-print-start-unproven': 'Colvia could not verify the protected Claude Code startup. Check the current Work, any existing review, and protected tool setup.',
    'scoped-git-windows-claude-print-result-unproven': 'Colvia could not verify successful completion of this Claude Code session. Check the current Work and any existing review before deciding whether to retry.',
    'scoped-git-windows-claude-audit-frame-limit': 'A Claude Code session record entry exceeds the size Colvia can verify. Check the Work status and any existing review. If needed, reduce large tool output before retrying.',
    'scoped-git-windows-claude-print-output-limit': 'The Claude Code session produced more output than Colvia can verify. Check the current Work and any existing review. Split the work before retrying if needed.',
    'scoped-git-windows-claude-child-exit-timeout': 'Some child processes did not exit in time after Claude Code closed. Check the Work status and any existing review before continuing.',
    'scoped-git-windows-claude-cancelled': 'Claude Code was stopped on cancellation. Check the Work status and any existing review before continuing.',
    'scoped-git-windows-claude-login-expired': 'The Claude Code sign-in expired. Check the Work status and any existing review before continuing.',
    'scoped-git-windows-claude-observation-failed': 'Colvia could no longer verify the running Claude Code process. Check the Work status and any existing review before continuing.',
    'windows-provider-output-closed': 'The worker connection closed. Check the Work status and any existing review before continuing.',
    'windows-provider-shutdown-timeout': 'A child process or pipe did not close in time after the worker ended. Check the Work status and any existing review before continuing.',
    'project-reconnect-or-move-review-required': 'This folder matches a previous project. Restore its backup and review reconnecting it, or review the recorded move if the folder moved.',
    'instance-rebind-not-pending': 'There is no restored project waiting to reconnect. Verify the folder and restore the intended backup before previewing reconnection.',
    'scoped-git-release-unqualified': 'This installation does not have a verified way to run protected Work. Check the supported environments for this release.',
    'scoped-git-mac-claude-login-required': 'Ask your agent to check your usual Claude Code sign-in. Sign in yourself if prompted.',
    'scoped-git-mac-claude-install-layout-unsupported': 'Pseudonym Work on Mac requires the official native Claude Code installation. Check how Claude Code was installed.',
    'scoped-git-mac-claude-version-unsupported': 'Update Claude Code to 2.1.340 or later, then start a new Work.',
    'scoped-git-mac-native-port-unavailable': 'Colvia could not find the verified protected Work components in this Mac installation. Start a new plan with a supported Colvia release.',
    'lifecycle-busy': 'Colvia is finishing another operation. Check its status and retry after it finishes.',
    'runtime-access-unavailable': 'Colvia could not open this installation. Check the installation and recovery status before retrying.',
    'manager-access-unavailable': 'Colvia could not complete the management request. Check the installation and the existing operation before retrying.',
    'installation-unavailable': 'Colvia could not complete installation. Check the installation status before retrying.',
    'update-trust-verification-failed': 'Colvia could not verify the release metadata. Keep the current installation and check the update source.',
    'update-download-failed': 'Colvia could not download the update. Check the existing update before retrying.',
    'update-fetch-deadline': 'The update data did not arrive in time. Check the existing update and retry when the connection is stable.',
    'initial-install-recovery-required': 'An earlier installation stopped. Check its status, then resume or retry the existing operation.',
    'notice-native-icon-changed': 'Colvia could not verify its Windows notification icon. Check the installed version or use the existing recovery option.',
    'notice-standard-terminal-required': 'Open standard Windows PowerShell from Start to check notification registration.',
    'notice-disabled': 'Notifications are off. Turn them on before requesting a notification.',
    'notice-registration-required': 'Colvia notifications are not registered. On Windows, open standard PowerShell from Start and use notice-register. On Mac, use notice-enable. Allow notifications in system settings.',
    'notice-registration-update-required': 'Open standard Windows PowerShell from Start and use notice-register for the updated receiver. Then check notification settings.',
    'notice-registration-pending': 'A notification registration change is unfinished. Check its status before continuing it.',
    'ui-language-unavailable': 'The display language could not be changed here. Open the verified Colvia installation and try again.',
    'ui-language-invalid': 'Choose System default, 한국어, or English.',
    'check-report-mismatch': 'The check results differ from the plan. When submitting, compare missing, extra and duplicate checks, and keep failed or skipped results. When viewing or accepting, leave the record unchanged and request diagnostics.',
    'scoped-git-codex-work-idle-timeout': 'Windows Codex stopped after no new Work progress was confirmed. Check the Work status before retrying.',
    'scoped-git-codex-turn-input-too-large': 'The request exceeds the Windows Codex transport limit. Shorten it and check the Work status before retrying.',
    'scoped-git-codex-version-unqualified': 'Colvia could not verify the installed Codex for this protected Work. Check the version and executable path in Colvia’s connection status.',
    'scoped-git-claude-transport-timeout': 'Claude did not respond within the time limit. Check this Work before sending the same request again.',
    'scoped-git-check-timeout': 'The protected check did not finish in time. Check this Work before sending the same request again.',
    'scoped-git-input-limit': 'The input files exceed the scope or file count allowed for this protected Work. Select the files you need and review the plan again.',
    'scoped-git-revision-request-too-long': 'The revision request exceeds 4,096 characters. Shorten it or split the changes into separately approved requests.',
    'observation-entry-limit': 'The work folder contains more entries than Colvia can inspect at once. Check the project files and review first.',
    'knowledge-catalog-limit': 'The search catalog exceeds its document, topic, or metadata limit. Select the items you need and review the registration again.',
    'project-location-changed': 'Colvia could not verify that this folder matches the registered project. Keep the files and records at both locations. Continue in the original folder or review the recorded move.',
    'workspace-location-changed': 'The registered work folder changed. Keep both locations and check the connection before resuming.',
    'connect-project-overlap': 'This folder or Git repository overlaps an existing Colvia connection. Use that connection or choose another folder.',
    'workspace-ancestor-project': 'This folder is under another Colvia project. Colvia kept the existing connection. Use a folder outside the other project.',
    'workspace-nested-project': 'Another Colvia connection was found inside this folder. Check the nested project before connecting.',
    'first-git-cancelled': 'The first connection was cancelled. Preview the connection again if you want to continue.',
    'first-git-connection-pending': 'The first connection is still in progress. Run connect-resume with the existing operation ID.',
    'first-git-repository-changed': 'The Git repository no longer matches the approved connection plan. Review the current files and staged changes before connecting.',
    'connect-boundary-unavailable': 'Colvia could not verify the existing connection boundary. Check the folder and connection before retrying.',
    'store-io-unavailable': 'Colvia could not read or write the Work record. Check the current status and diagnostic code before retrying.',
}


_PSEUDONYM_FAILURE_EN = {
    'scoped-git-pseudonym-edit-too-large':
        'This edit exceeds 20 KiB. Split the edit and resume from the last verified review or Work state.',
    'scoped-git-pseudonym-result-too-large':
        f'The edited pseudonym result exceeds {PSEUDONYM_RESULT_LIMIT // 1024} KiB. Shorten it or split it into separately approved documents.',
    'scoped-git-pseudonym-previous-review-unsafe':
        'The last review failed the current masking check and was not sent. Mask changes were not saved. Check the masks again in a new Work. '
        'Your original and prior review are intact.',
    'scoped-git-pseudonym-copy-unproven':
        'Colvia could not verify the copy for this Work. Check delivery and edit status in Work.',
    'scoped-git-pseudonym-target-not-tracked':
        'Prepare the requested Markdown file through the Work approval, or choose a different result file in a new request.',
    'scoped-git-pseudonym-review-window-unavailable':
        'Colvia could not get a response from the local review window. The original and existing reviews are intact. '
        'Approval or saving in this window is unconfirmed. Check that the Colvia window opens and retry the request.',
    'scoped-git-pseudonym-owner-selection-required':
        'Request a copy in the same Work, then choose and approve the original in the local Colvia window.',
    'scoped-git-pseudonym-owner-selection-unavailable':
        'Colvia could not open the local source selection. Check that the Colvia window opens and retry the request.',
    'scoped-git-pseudonym-copy-limit':
        'Colvia reached a processing limit while preparing the copy. Check the limit shown in the local window.',
}


_MACOS_NOTICE_GUIDANCE = {
    'notice-macos-launch-denied': (
        ('Colvia 알림 앱을 시작할 권한이 없습니다.',
         'Colvia did not have permission to start its notification app.'),
        ('공식 Colvia 설치나 복구 경로를 확인해 주세요.',
         'Check the official Colvia installation or recovery instructions.')),
    'notice-macos-launch-failed': (
        ('Colvia 알림 앱이 실행을 마치지 못했습니다.',
         'The Colvia notification app did not finish launching.'),
        ('공식 Colvia 설치 상태를 확인해 주세요.',
         'Check the official Colvia installation.')),
    'notice-macos-receiver-unavailable': (
        ('현재 설치와 연결된 Colvia 알림 앱을 확인하지 못했습니다.',
         'Colvia could not verify the notification app for this installation.'),
        ('공식 Colvia 설치나 복구 경로를 확인해 주세요.',
         'Check the official Colvia installation or recovery instructions.')),
    'notice-macos-registration-failed': (
        ('macOS에 Colvia 알림 앱을 등록하지 못했습니다.',
         'macOS could not register the Colvia notification app.'),
        ('공식 Colvia 설치 상태를 확인해 주세요.',
         'Check the official Colvia installation.')),
    'notice-macos-permission-denied': (
        ('macOS에서 Colvia 알림을 허용하지 않았습니다.',
         'macOS did not grant Colvia permission to send notifications.'),
        ('알림을 원하면 시스템 설정의 알림에서 Colvia를 허용한 뒤 “Colvia 자동 알림 켜줘”라고 말씀하세요.',
         'To receive alerts, allow Colvia in System Settings › Notifications, then say “Turn on automatic Colvia notifications.”')),
    'notice-macos-authorization-timeout': (
        ('정해진 시간 안에 알림 권한 응답을 확인하지 못했습니다.',
         'Colvia did not receive a notification permission response in time.'),
        ('준비되면 “Colvia 자동 알림 켜줘”라고 말씀하세요.',
         'When ready, say “Turn on automatic Colvia notifications.”')),
    'notice-macos-authorization-pending': (
        ('macOS의 알림 권한 응답을 기다리고 있습니다.',
         'Colvia is waiting for macOS notification permission.'),
        ('권한 창에서 나중에 허용해도 다음 작업 알림 때 자동으로 확인합니다.',
         'If you allow notifications later, Colvia will check again when the next Work update is ready.')),
    'notice-macos-authorization-unconfirmed': (
        ('Colvia 알림 설정을 확인하지 못했습니다.',
         'Colvia could not confirm notification setup.'),
        ('다시 확인하려면 “Colvia 자동 알림 켜줘”라고 말씀하세요.',
         'To check setup again, say “Turn on automatic Colvia notifications.”')),
}


def macos_notice_failure(code):
    if code in ('notice-standard-location-required', 'notice-app-update-pending',
                'notice-app-description-changed', 'notice-app-inventory-changed',
                'notice-app-bytes-changed', 'notice-app-mode-changed', 'notice-app-symlink',
                'notice-package-invalid', 'notice-package-identity', 'notice-package-not-executable'):
        code = 'notice-macos-receiver-unavailable'
    message = _MACOS_NOTICE_GUIDANCE.get(code)
    if message is None:
        return None
    work = ui_text(
        '프로젝트 채팅에서 “현재 검토판 보여줘”라고 말한 뒤, 바꿀 점을 요청하거나 확인한 판을 수락하세요.',
        'In the project chat, say “Show the current review.” Then request changes or accept the revision you reviewed.')
    reason, recovery = message
    return ' '.join((ui_text(*reason), work, ui_text(*recovery)))


_ENVIRONMENT_FAILURE = {
    'windows-sync-placeholder-unavailable': (
        '이 파일이나 폴더의 일부 데이터가 기기에 없습니다. 원래 파일을 그대로 두고, 필요한 자료를 동기화되지 않은 로컬 NTFS 폴더에 별도로 준비한 뒤 그 위치를 선택하세요.',
        'Some of this file or folder’s data is unavailable on this device. Keep the original and prepare a separate copy in an unsynced folder on a local NTFS drive, then select that location.'),
    'windows-reparse-or-changing-file': (
        'Windows에서 파일이나 폴더의 상태를 확인하지 못했습니다. 동기화 자리표시자나 링크이거나 확인 중 바뀐 경로일 수 있습니다. 이 기기에서 파일이 열리는지 확인하세요. 동기화나 링크가 원인이면 원본을 보존하고 동기화되지 않은 로컬 NTFS 폴더를 사용하세요.',
        'Colvia could not verify the file or folder in Windows. It may be a sync placeholder, a link, or a path that changed during the check. Confirm that you can open it on this device. For a sync or link issue, keep the original and use an unsynced folder on a local NTFS drive.'),
    'windows-local-ntfs-required': (
        '이 위치는 Colvia가 사용하는 Windows의 로컬 고정 NTFS 드라이브가 아닙니다. 네트워크·이동식 드라이브나 다른 파일시스템이면 원래 자료를 보존하고 로컬 NTFS 위치를 선택하세요.',
        'Colvia needs a fixed, local NTFS drive for this Windows operation. If this is a network drive, removable drive, or another filesystem, keep the existing files and choose a local NTFS location.'),
    'windows-final-path-query-unavailable': (
        'Windows에서 열린 파일이나 폴더의 실제 경로를 조회할 수 없어 중단했습니다. 현재 앱에서 해당 위치에 접근할 수 있는지 확인하세요.',
        'Windows could not report the final path of the open file or folder. Colvia stopped. Check whether this app can access that location.'),
    'windows-final-path-response-invalid': (
        'Windows가 반환한 경로를 검증할 수 없어 중단했습니다. 기존 파일은 그대로 두고, 문제가 계속되면 오류 코드를 알려 주세요.',
        'Colvia stopped because it could not validate the path returned by Windows. Keep your files in place and report the error code if the problem persists.'),
    'windows-final-path-mismatch': (
        'Windows가 연 실제 경로와 선택한 경로가 같은지 확인하지 못했습니다. 바로가기나 리디렉션을 거치지 않는 실제 위치를 선택하세요. 이미 연결한 폴더라면 먼저 기존 연결 상태를 확인하세요.',
        'Colvia could not confirm that Windows opened the selected path. Choose the actual file or folder without a shortcut or redirected path. For a connected folder, check its existing connection first.'),
    'store-path-too-long': (
        '현재 Colvia 기록 경로가 이 Mac의 데이터베이스에서 사용할 수 있는 길이를 넘었습니다. 기존 기록을 보존하세요. 새로 연결하는 경우 더 짧은 로컬 관리 위치에서 시작하고, 기존 연결이라면 기록을 옮기기 전에 먼저 복구 방법을 확인하세요.',
        'The Colvia records path is too long for the database on this Mac. Keep the existing records. Use a shorter local management location for a new connection. For an existing connection, check the recovery procedure before moving any records.'),
    'audit-path-too-long': (
        '검증용 데이터베이스에 필요한 경로가 너무 깁니다. 내보내기 파일과 기존 기록을 보존하세요. 더 짧은 로컬 준비 위치에서 다시 시도하세요. 준비 위치가 기존 Colvia 관리 홈에 고정되어 있다면 먼저 복구 방법을 확인하세요.',
        'The path needed for the verification database is too long. Keep the export file and existing records. Try again with a shorter local staging location. If Colvia uses a fixed management home for staging, check the recovery procedure first.'),
    'windows-local-path-required': (
        'Windows에서 이 경로를 직접 사용할 수 없습니다. 네트워크 주소나 상대 경로가 아닌 드라이브 문자로 시작하는 짧은 로컬 경로를 선택하세요.',
        'Colvia cannot use this Windows path directly. Choose a shorter local path with a drive letter, without a network or relative path.'),
    'windows-path-alias': (
        'Windows에서 직접 열 수 없는 이름이나 경로 별칭이 있습니다. 실제 파일·폴더 이름을 확인하고 일반 로컬 위치에서 다시 미리보세요.',
        'The path contains a name or alias that Windows cannot open directly. Verify the actual file or folder name and preview it from a regular local location.'),
    'windows-path-noncanonical': (
        'Windows 경로가 실제 이름으로 표기됐는지 확인할 수 없습니다. 탐색기에서 실제 파일이나 폴더를 다시 선택하세요.',
        'Colvia could not verify the spelling of this Windows path. Select the actual file or folder again in File Explorer.'),
    'windows-parent-not-directory': (
        '경로 중 폴더여야 할 항목을 열지 못했습니다. 탐색기에서 폴더와 그 상위 위치를 확인하세요.',
        'A location in the path could not be opened as a folder. Check that folder and its parent location in File Explorer.'),
    'file-observation-changed': (
        'Colvia가 확인하는 동안 파일이 달라졌습니다. 현재 내용을 확인하고 다른 앱에서 수정이 끝난 뒤 같은 요청의 상태를 확인하세요.',
        'The file changed while Colvia was checking it. Check its current contents, wait for other apps to finish editing, and check the same request before proceeding.'),
    'backup-directory-changed': (
        '백업 도중 저장 폴더가 바뀌었습니다. 이전 백업은 보존하세요. 원래 폴더와 이동한 폴더에서 이번 백업의 완료 여부를 확인하고, 완료되지 않았다면 새 이름으로 저장하세요.',
        'The backup folder changed. Keep earlier backups. Check the original and moved folders for a completed export before saving under a new name.'),
    'backup-file-changed': (
        '백업 도중 파일이 바뀌었습니다. 기존 파일을 보존하고, 내보내기 상태를 확인한 뒤 다른 이름으로 저장하세요.',
        'The file changed during backup. Keep existing files and check export status before saving under another name.'),
    'backup-outside-project': (
        '백업에 파일 본문이 포함될 수 있습니다. 백업 파일과 임시 작업 폴더 모두 프로젝트, Git 저장소, Colvia 관리 폴더 밖의 개인 위치를 선택하세요.',
        'Backups may include file contents. Choose private locations outside projects, Git repositories and Colvia storage for both the export and its working folder.'),
    'backup-archive-limit': (
        '백업 파일이 복원 가능한 크기인 64GiB를 넘습니다. 기존 백업과 기기 기록을 보존하고 지원을 요청하세요.',
        'The backup exceeds the 64 GiB restore limit. Keep existing backups and local records. Contact support.'),
    'audit-resource-limit': (
        '기록 개수나 크기가 검증 범위를 넘었습니다. 기존 백업과 기기 기록을 보존하고 지원을 요청하세요.',
        'The records exceed the verification count or size limit. Keep backups and local records. Contact support.'),
    'audit-edge-limit': (
        '기록 간 연결이 검증 가능한 개수를 넘었습니다. 기존 백업과 기기 기록을 보존하고 지원을 요청하세요.',
        'There are too many record links to verify. Keep backups and local records. Contact support.'),
    'purge-restore-unverified': (
        '이전 복원 기록의 소유 여부를 확인할 수 없습니다. 기록을 보존하고 복원이 끝났는지 확인한 뒤 완전 제거를 다시 미리 보세요.',
        'Colvia could not verify a previous restore. Keep the records, confirm that restoration finished and preview complete removal again.'),
    'purge-review-changed': (
        '삭제 목록이 바뀌었습니다. 완전 제거를 다시 미리 보고 새 목록을 확인하세요.',
        'The deletion list changed. Preview complete removal again and review the new list.'),
    'purge-read-only-file': (
        '읽기 전용 파일이나 폴더가 있습니다. 직접 넣은 항목이면 관리 폴더 밖으로 옮긴 뒤 다시 미리 보세요.',
        'A file or folder is read-only. If you added it, move it outside the management folder and preview again.'),
    'purge-inventory-limit': (
        '삭제 목록이 너무 큽니다. 직접 넣은 자료만 밖으로 옮기고 다시 미리 보세요. 계속되면 기록을 보존하고 지원을 요청하세요.',
        'The deletion list is too large. Move only items you added outside the management folder and preview again. If this persists, keep your records and contact support.'),
    'purge-unclaimed-account-item': (
        '관리 폴더에 Colvia가 소유한 것으로 확인할 수 없는 항목이 있습니다. 폴더를 보존하고 매뉴얼의 완전 제거 절차를 확인하세요.',
        'Colvia could not verify ownership of an item. Keep the management folder and see complete removal in the manual.'),
    'backup-insufficient-space': (
        '백업을 저장할 위치에 공간이 부족합니다. 기존 백업을 보존하고 대상 볼륨의 공간을 확보하거나 충분한 저장 위치를 선택해 다시 백업하세요.',
        'The backup destination does not have enough space. Keep existing backups. Free space on that volume or choose a destination with enough room, then try the backup again.'),
    'git-object-durability-space': (
        'Git 저장소가 있는 볼륨에 통합 자료를 준비할 공간이 부족합니다. 기존 수락판을 보존하고 공간을 확보한 뒤 Git 반영 상태를 먼저 확인하세요.',
        'The Git repository volume has too little space to prepare the integration data. Keep the accepted review, free space on that volume, and check the Git integration status before retrying.'),
    'uninstall-standard-account-required': (
        '설치한 일반 사용자 계정에서 제거를 실행하세요. 관리자 PowerShell이나 sudo로 열었다면 닫고 해당 계정의 일반 터미널에서 같은 공식 설치기의 제거 안내를 확인하세요.',
        'Run removal from the standard user account that installed Colvia. Close any elevated PowerShell or sudo session and follow the removal instructions in the same official installer from that account.'),
    'uninstall-default-home-required': (
        '제거 도구가 이 계정의 기본 Colvia 설치 위치와 현재 위치의 일치를 확인하지 못했습니다. 자료를 보존하고 설치한 계정에서 공식 제거 절차를 다시 확인하세요.',
        'Colvia could not match the current location to this account’s default installation. Keep the files and check the official removal steps in the account that installed Colvia.'),
    'uninstall-other-operation-pending': (
        '설치 또는 복구 작업이 남아 있어 이번 제거를 시작할 수 없습니다. 현재 작업의 상태를 확인하고 해당 설치기의 재개 안내를 따르세요.',
        'An installation or recovery operation is pending, so this removal cannot start. Check the existing operation and follow its installer’s resume instructions.'),
    'uninstall-resume-required': (
        '이어갈 제거 작업이 있습니다. 같은 공식 설치기에서 원래 작업 번호와 확인값으로 제거를 재개하세요.',
        'A removal is already recorded. Resume it with the original operation ID and receipt through the same official installer.'),
    'uninstall-active-work': (
        '제거 전에 확인할 Work나 파일 반영 작업이 있습니다. 기존 Work의 진행·검토·복구 상태를 먼저 확인하세요.',
        'Colvia found Work or a file operation to check before removal. Check the existing Work for progress, review, or recovery first.'),
    'uninstall-review-changed': (
        '제거 미리보기나 확인값이 현재 작업과 일치하지 않습니다. 실행 중이던 제거가 있으면 그 작업 상태를 먼저 확인하고, 시작하지 않았다면 새 미리보기를 검토하세요.',
        'The removal preview or receipt does not match the current operation. If removal was in progress, check that operation first. Otherwise, review a fresh removal preview.'),
    'git-version-unavailable': (
        '선택한 실행 파일에서 Git 버전을 확인하지 못했습니다. 공식 Git 설치에서 실행 파일을 확인하고 등록 미리보기에서 다시 선택하세요.',
        'Colvia could not read the Git version from the selected executable. Verify the executable in your official Git installation, then select it again in the registration preview.'),
    'workspace-already-registered': (
        '이 작업 폴더에는 이미 Colvia 연결 기록이 있습니다. 이 폴더에서 기존 실행기와 프로젝트 현황을 먼저 확인하세요.',
        'This workspace already has a Colvia connection record. Check the existing launcher and project overview in this folder.'),
    'windows-project-launcher-unicode-path-unavailable': (
        '현재 Colvia 설치 위치로 연결하는 Windows 실행기를 만들 수 없습니다. 사용자 이름을 바꾸거나 기록 폴더를 옮기기 전에 공식 기본 설치 경로와 기존 기록의 복구 방법을 확인하세요.',
        'Colvia could not create a Windows launcher for this installation location. Check the official default installation location and record recovery instructions before moving anything.'),
    'sqlite-version-unsupported': (
        '현재 실행기의 SQLite 버전을 사용할 수 없습니다. Colvia 공식 설치판의 전용 실행기를 사용하세요. 계속되면 기존 기록을 보존하고 설치 복구를 확인하세요.',
        'The current launcher is using an unsupported SQLite version. Use the official Colvia launcher. If it persists, keep the existing records and check installation recovery.'),
    'bootstrap-bundle-unavailable': (
        '설치에 필요한 준비 파일을 읽을 수 없습니다. 기존 설치와 준비 파일을 보존하고 같은 공식 설치기의 상태 조회나 복구 안내를 확인하세요.',
        'Colvia could not read the prepared installation files. Keep the existing installation and preparation files. Use the same official installer to check status or recovery.'),
    'bootstrap-platform-unavailable': (
        '이 Colvia 설치기는 현재 운영체제 또는 아키텍처에 맞지 않습니다. 공식 설치 페이지에서 기기에 맞는 설치 명령을 확인하세요.',
        'This Colvia installer does not match the operating system or architecture. Choose the command for this device on the official installation page.'),
    'installation-channel-changed': (
        '설치에 사용한 배포 채널이 현재 준비 자료와 일치하지 않습니다. 설치 폴더를 보존하고 이 계정에서 시작한 공식 설치기의 상태를 먼저 확인하세요.',
        'The release channel does not match this installation preparation. Keep the installation folder and first check status with the official installer used in this account.'),
    'installation-origin-invalid': (
        '설치 파일의 공식 배포 주소를 확인하지 못했습니다. 주소나 신뢰 설정을 직접 바꾸지 말고 이 계정에서 사용한 공식 설치 페이지를 확인하세요.',
        'Colvia could not verify the installation source. Check the official installation page used for this account and leave the source and trust settings in place.'),
    'update-fetch-origin': (
        'Colvia가 다운로드 서버 주소를 확인하지 못했습니다. 네트워크 연결을 확인한 뒤 다시 시도하세요.',
        'Colvia could not verify the download server address. Check your network connection and try again.'),
    'update-fetch-redirect': (
        '다운로드 서버가 안내한 다음 주소를 확인할 수 없어 중단했습니다. 잠시 후 공식 설치 페이지에서 배포 상태를 확인하세요.',
        'Colvia stopped because it could not verify the redirect from the download server. Check the release status on the official installation page later.'),
    'invalid-update-delivery': (
        'Colvia가 배포 파일의 다운로드 주소를 검증하지 못했습니다. 공식 설치 페이지에서 배포 상태를 확인하세요.',
        'Colvia could not verify the download address for this release. Check the release status on the official installation page.'),
    'update-channel-inconsistent': (
        '배포 정보가 서로 일치하지 않아 중단했습니다. 기존 설치 파일을 그대로 두고 잠시 후 다시 확인하세요.',
        'Colvia stopped because the release details do not match. Keep the existing installation files and check again later.'),
    'installation-target-not-published': (
        '이 버전의 설치 파일이 아직 배포 목록에 없습니다. 배포가 끝난 뒤 다시 설치를 시도하세요.',
        'The installation file for this version is not listed yet. Try installing again once publication is complete.'),
    'update-target-unavailable': (
        '현재 배포 채널에서 이 설치에 맞는 서명된 갱신 대상을 찾지 못했습니다. 기존 설치판과 복구 자료를 보존하고 공식 배포 상태를 확인하세요.',
        'The current release channel did not provide a verified update target for this installation. Keep the installed version and recovery files, then check the official release.'),
    'update-clock-rollback': (
        '기기의 현재 시간이 마지막 갱신 확인 기록보다 앞섭니다. 시스템 날짜와 시간을 확인한 뒤 기존 갱신 작업의 상태를 먼저 확인하세요.',
        'The device clock is earlier than the last recorded update verification. Check the system date and time, then check the existing update operation.'),
    'release-update-approval-changed': (
        '확인한 뒤 갱신 대상이나 현재 설치가 바뀌었습니다. 기존 실행을 반복하기 전에 설치·갱신 상태에서 맞는 대상을 다시 검토하세요.',
        'The update target or installed version changed after review. Check the installation and update status and review the current target before retrying.'),
}


_MAC_PPTX_SETUP_FAILURES = {
    'protected-tool-mac-pptx-claude-missing': (
        '이 Mac에서 공식 Claude Code를 찾지 못했습니다. Anthropic 공식 설치와 평소 로그인을 확인한 뒤 가명 Work를 다시 미리보세요. Colvia는 도구를 내려받지 않았습니다.',
        'Colvia could not find the official Claude Code installation on this Mac. Check the official Anthropic installation and your usual sign-in, then preview the pseudonym Work again. Colvia did not download any tools.'),
    'protected-tool-mac-pptx-node-missing': (
        '가명 Work 검사용 Node.js를 찾을 수 없습니다. Colvia 설치·갱신 상태를 확인한 뒤 가명 Work를 다시 미리보세요.',
        'The Node.js checker for pseudonym Work is missing. Check the Colvia installation or update, then preview the Work again.'),
    'protected-tool-mac-pptx-node-unverified': (
        '가명 Work 검사용 Node.js를 확인할 수 없습니다. 공식 Colvia 설치·복구 경로로 복구한 뒤 가명 Work를 다시 미리보세요.',
        'Colvia could not verify the Node.js checker. Repair Colvia through the official installation or recovery path, then preview the Work again.'),
}


GUIDE_ERRORS = {
    'mac-git-launcher-not-registrable': (
        '/usr/bin/git은 이 Mac에서 개발자 도구를 찾아 실행하는 진입점입니다. Xcode 또는 명령어 라인 도구가 이미 설치돼 있으면 터미널에서 /usr/bin/xcrun --find git으로 실제 Git 경로를 확인하고, 그 절대 경로로 등록을 다시 미리 보세요. 별도로 설치한 Git이 있으면 해당 실행 파일을 선택할 수도 있습니다.',
        '/usr/bin/git is the developer-tools launcher on this Mac. If Xcode or Command Line Tools is installed, run /usr/bin/xcrun --find git in Terminal, then preview registration with the absolute path it returns. You can also select the executable from a separate Git installation.'),
    'entry-already-managed-or-ambiguous': (
        'AGENTS.md 또는 CLAUDE.md의 Colvia 안내가 바뀌었거나 중복됐습니다. 팀 규칙을 보존하고 원래 안내와 두 표시를 확인하세요.',
        'Check AGENTS.md and CLAUDE.md for edited or duplicate Colvia sections. Preserve team rules and compare both markers with the original.'),
    'project-launcher-already-present': (
        '폴더에 같은 이름의 실행 파일이 있습니다. 복사된 파일을 실행하거나 덮어쓰지 말고 이 계정에 설치된 Colvia로 기존 연결을 확인하세요.',
        'A launcher is already present. Do not run or overwrite a copied file. Use the installed Colvia manager to check the existing connection.'),
    'project-already-connected-or-repair-required': (
        '기존 연결 정보가 있습니다. 원래 폴더와 계정을 확인하세요. 폴더를 옮겼다면 연결 이전을 요청하세요.',
        'Connection data already exists. Check the original folder and account. If the project moved, request a connection move.'),
    'guide-needs-regular-file': (
        'AGENTS.md와 CLAUDE.md에 링크나 특수 파일이 있는지 확인하세요. 연결하려면 각각 독립된 일반 파일이어야 합니다.',
        'Check AGENTS.md and CLAUDE.md for links or special files. Each must be a separate regular file.'),
    'scope-entry-not-regular': (
        '작업할 파일을 하나씩 지정하세요. 폴더나 링크는 파일 대신 선택할 수 없습니다.',
        'Select individual files for this Work. Folders and links cannot be used as files.'),
    'unsafe-metadata-file': (
        '파일 형식이나 크기를 확인할 수 없습니다. 링크, 공유된 파일 또는 크기 제한을 확인하세요.',
        'Check for linked, shared, oversized or non-regular files.'),
    'guide-size-limit': (
        '안내를 포함한 AGENTS.md 또는 CLAUDE.md가 1 MiB를 넘습니다. 긴 참고 자료를 별도 문서로 옮긴 뒤 다시 미리 보세요.',
        'AGENTS.md or CLAUDE.md would exceed 1 MiB including the guide. Move long reference material to a separate document and preview again.'),
    'guide-encoding': (
        'AGENTS.md와 CLAUDE.md의 인코딩을 확인하세요. 내용을 보존한 뒤 UTF-8로 저장하고 다시 미리 보세요.',
        'Check the encoding of AGENTS.md and CLAUDE.md. Preserve the contents and save as UTF-8 before previewing again.'),
    'agent-skills-ownership-unverified': (
        '기존 연결 Skill을 확인할 수 없습니다. .agents와 .claude 폴더의 링크와 권한을 확인하세요. Skill 없이 설치한 Colvia로도 연결할 수 있습니다.',
        'Check links and permissions on .agents and .claude. You can also connect using the installed manager without a Skill.'),
}


_GROUP_WORKER_FAILURES = {
    'group-plan-host-mismatch': (
        '이 병렬 Work는 다른 Windows 아키텍처에서 계획했습니다. 원래 아키텍처의 Colvia에서 이어가세요.',
        'This parallel Work was planned for a different Windows architecture. Resume it in Colvia on the original architecture.'),
    'group-worker-process-architecture-unverified': (
        '병렬 실행 파일이 현재 Windows 아키텍처와 일치하는지 확인할 수 없습니다. 지원되는 공식 도구를 확인한 뒤 다시 미리 보세요.',
        'Colvia could not verify that the parallel executable matches this Windows architecture. Check the supported official tools and preview again.'),
    'group-windows-arm64-unavailable': (
        'Windows ARM64에서는 병렬 Work를 시작할 수 없습니다. 같은 작업은 각각 개별 보호 Work로 계획하고 진행하세요.',
        'Parallel Work is unavailable on Windows ARM64. Plan and run the tasks as individual protected Works.'),
    'group-worker-platform-unavailable': (
        '이 환경에서 Windows 병렬 Work를 시작할 수 없습니다. 지원 환경을 확인하거나 개별 Work로 진행하세요.',
        'Windows parallel Work cannot start in this environment. Check the supported environments or run individual Works.'),
    'group-inputs-moving': (
        '검사 중에도 폴더가 바뀌었습니다. 저장이 끝나면 병렬 작업의 반영 상태를 확인하고 같은 요청으로 다시 시도하세요.',
        'The folder kept changing. Once saving finishes, check which files were applied and retry the same request.'),
    'group-refresh-unsafe': (
        '프로젝트 설정이나 실행에 영향을 줄 수 있는 파일이 바뀌었습니다. 파일을 그대로 두고 변경 내용과 반영 상태를 먼저 확인하세요.',
        'A change may affect project settings or execution. Keep the files and inspect the changes and application status first.'),
    'group-destination-baseline-changed': (
        '반영할 파일이 바뀌었거나 이전 기록으로는 변경 범위를 확인할 수 없습니다. 원본과 제출본을 비교하고 반영 상태를 확인하세요.',
        'A target changed or the earlier record cannot establish the scope of the change. Compare the files and check application status.'),
    'group-common-baseline-required': (
        '작업 폴더와 결과 폴더의 시작 상태가 다릅니다. 실행기(colvia 또는 colvia.cmd)와 안내 파일(AGENTS.md, CLAUDE.md)을 먼저 확인하세요. '
        '실행기는 복사하지 마세요. 각 폴더의 파일·모드와 Git 검사 설정을 맞춘 뒤 계획을 다시 확인하세요.',
        'The working folders and destination have different starting states. Check the launcher (colvia or colvia.cmd) and guides (AGENTS.md, CLAUDE.md) first. '
        'Do not copy the launcher. Match files, modes and Git inspection settings across folders, then review the plans again.'),
    'group-required-check-not-passed': (
        '필수 검사를 통과하지 못해 수락하지 않았습니다. 검사 결과와 이미 반영된 파일을 확인한 뒤 같은 작업에서 다시 검사하세요.',
        'A required check did not pass. Nothing was accepted. Check the results and any files already applied, then retry in this group.'),
    'group-recheck-mismatch': (
        '다시 검사한 결과가 승인한 제출본과 일치하지 않습니다. 반영을 멈추고 요청과 제출한 판을 확인하세요.',
        'The new checks do not match the approved submissions. Stop and verify the request and revisions.'),
    'group-check-environment-unavailable': (
        '설치판에서 병렬 결과의 검사기를 확인하지 못했습니다. 기존 검토 결과를 보존하고 지원 환경과 설치 상태를 확인하세요.',
        'Colvia could not verify the group checker in this installation. Keep existing reviews and check the installation and supported environment.'),
    'group-worker-isolated-login-required': (
        '병렬 Codex는 Colvia 보호 Work용 로그인을 사용합니다. 보호 Work 도구의 로그인 상태를 확인하고 계획을 다시 미리 보세요.',
        'Parallel Codex uses the Colvia protected Work sign-in. Check that sign-in and preview the plans again.'),
    'group-worker-login-changed': (
        '확인한 뒤 보호 Work용 Codex 로그인이 바뀌었거나 같은 로그인인지 확인할 수 없습니다. 병렬 상태를 먼저 확인하고 새 미리보기를 승인하세요.',
        'The protected Work Codex sign-in changed or could not be matched. Check the group status before approving a fresh preview.'),
    'group-worker-managed-instruction-unverified': (
        '병렬 Work의 Colvia 안내를 확인할 수 없습니다. 팀 규칙을 보존하고 AGENTS.md의 바뀌거나 중복된 안내를 확인하세요.',
        'Colvia could not verify its guide for parallel Work. Keep your team rules and check AGENTS.md for a changed or duplicate Colvia section.'),
    'group-worker-instruction-in-write-scope': (
        '지침 또는 도구 설정 파일이 병렬 Work의 승인 범위에 포함돼 있습니다. 해당 파일을 빼고 계획을 다시 확인하세요.',
        'The parallel scope includes an instruction or tool configuration file. Remove it from the scope and review the plan again.'),
    'group-worker-codex-project-config-unverified': (
        '작업 폴더 또는 상위 폴더의 Codex 프로젝트 설정을 확인할 수 없습니다. 원래 설정을 보존하고 승인된 개별 Work로 진행할 수 있습니다.',
        'Colvia could not verify Codex project settings for the Work folder or a parent. Keep the settings and use an approved individual Work where supported.'),
    'group-worker-scope-unqualified': (
        '병렬 Work의 수정 범위를 확인할 수 없습니다. 등록된 폴더의 기존 일반 파일을 선택하고, 링크와 중복 경로, 파일 크기와 개수를 확인한 뒤 다시 미리 보세요.',
        'Colvia could not verify the parallel edit scope. Select existing regular files in the registered folder and check links, duplicate paths, size and count before previewing again.'),
    'group-invalid-windows-path': (
        '병렬 Work에 사용할 Windows 경로를 확인할 수 없습니다. 예약된 이름, 끝의 점이나 공백, 별칭 없이 실제 파일 경로를 선택하세요.',
        'Colvia could not verify a Windows path for parallel Work. Select the actual file path without reserved names, trailing dots or spaces, or aliases.'),
    'group-worker-dispatch-stale': (
        '승인 대상 또는 실행 준비가 바뀌어 병렬 Work를 시작할 수 없습니다. 최신 작업과 실행 환경을 미리 보고 다시 승인하세요.',
        'The approved scope or launch details changed. Preview the current Works and launch settings before approving again.'),
    'windows-pipe-closure-unknown': (
        '작업에 사용한 연결이 닫혔는지 확인할 수 없습니다. 실행 중인 작업과 검토판을 확인한 뒤 다시 시도하세요.',
        'Colvia could not confirm that the connection closed. Check running tasks and reviews before retrying.'),
    'group-worker-output-limit': (
        '작업자 응답 한 건이 너무 커서 처리를 멈췄습니다. 작업별 검토판을 확인한 뒤 긴 출력을 나눠 요청하세요.',
        'One worker response was too large. Check each Work for a review, then request smaller chunks of output.'),
    'group-worker-output-truncated': (
        '작업자 응답이 끝나기 전에 연결이 끊겼습니다. 검토판이 없는 작업만 다시 확인하세요.',
        'The worker response ended early. Check which Works still need a review before retrying.'),
    'group-worker-output-after-completion': (
        '완료 뒤에 추가 응답이 도착해 작업 결과를 확정할 수 없습니다. 작업별 검토판을 확인하세요.',
        'A response arrived after completion. Check each Work for a review before continuing.'),
    'group-worker-turn-incomplete': (
        '작업자가 정상적으로 마쳤는지 확인할 수 없습니다. 작업별 검토판과 중단된 단계를 확인하세요.',
        'Colvia could not confirm completion. Check each Work for a review and the last verified step.'),
    'group-worker-codex-sandbox-unavailable': (
        '병렬 Codex의 파일 보호를 확인하지 못했습니다. 작업별 상태와 검토판을 확인한 뒤 지원 환경에서 다시 미리 보세요.',
        'Colvia could not verify the parallel Codex file protections. Check each Work and any review before previewing again in a supported environment.'),
}


def _repository_exclusions(value):
    folders = value.get('excluded_repositories')
    if not folders:
        return []
    return [ui_text('이 작업에서 제외한 별도 Git 폴더 · ', 'Separate Git folders excluded from this Work · ')
            + ', '.join(display_path(p) for p in folders)]


def known_failure(code):
    """Only exact product keys are public codes. Never match by suffix or recovery area."""
    from .failure_guidance import GIT_VERIFICATION_FAILURES
    return code=='scoped-git-agent-selection-unrecorded' or specific(code) is not None or any(code in table for table in (
        MESSAGES, _ENGLISH_FAILURE, _PSEUDONYM_FAILURE_EN, _FAILURE_GUIDANCE,
        _ENVIRONMENT_FAILURE, _MAC_PPTX_SETUP_FAILURES, _GROUP_WORKER_FAILURES,
        _LIMIT_GUIDANCE, GIT_VERIFICATION_FAILURES))


def failure(code):
    if code == 'copy-document-too-large':
        return ui_text('본문이 비어 있거나 처리 한도를 넘었습니다. 본문을 확인하고, 내용이나 표시가 많으면 문서를 나누세요.',
                       'The document is empty or exceeds a processing limit. Check the text and split the document if it has too much text or too many marks.')
    if code == 'copy-permanent-mask':
        return ui_text('보호된 값은 이렇게 바꿀 수 없습니다. 가림 상태를 확인하고 다른 부분을 선택하세요.',
                       'This edit is unavailable for a protected value. Check the mask and select another part of the text.')
    if code == 'copy-selection-crosses-line':
        return ui_text('한 줄에서 바꿀 글을 선택하세요. 여러 줄은 한 줄씩 바꾸세요.',
                       'Select text on one line. Edit multiple lines one at a time.')
    if code == 'support-work-requires-project':
        return ui_text('Work를 진단하려면 --work와 함께 --project-root에 프로젝트 폴더의 절대 경로를 지정하세요.',
                       'To diagnose a Work, use --work with --project-root and the absolute path to the project folder.')
    if code in ('scoped-git-recorded-review-unproven', 'scoped-git-mac-pseudonym-recorded-seal-unproven',
                'scoped-git-codex-recorded-seal-unproven'):
        return ui_text('승인 범위와 실행 기록을 대조하지 못해 중단했습니다. 편집 사본과 검토판을 보존하세요. '
                       '같은 Work의 상태를 확인하고 반영을 시작했다면 복구 미리보기를 먼저 여세요.',
                       'Colvia could not verify the run against the approval. Keep the edited copy and any review. '
                       'Check the same Work. If application started, open the recovery preview first.')
    if code == 'git-attributes-unavailable':
        return ui_text('Git 속성 또는 제외 규칙을 모두 읽지 못했습니다. 규칙 파일의 문법과 읽기 권한을 확인한 뒤 다시 시도하세요.',
                       'Git could not read all attribute or ignore rules. Check their syntax and read permissions, then retry.')
    if code == 'plan-baseline-changed':
        return ui_text('계획을 승인한 뒤 작업 기준이 바뀌었습니다. 편집 내용을 보존하고 원래 상태로 복원한 뒤 다시 시작하거나, 바뀐 상태에서 새 이름으로 Work를 계획하세요.',
                       'The project changed after approval. Keep your edits. Restore the original state and retry, or plan a new Work with a different name from the current state.')
    if code == 'publication-metadata-limit':
        return ui_text('한 번에 기록할 수 있는 변경 정보의 크기를 초과했습니다. 파일을 보존하고 현재 Work 상태를 확인하세요. 관련 파일을 더 작은 별도 폴더에 모아 새 Work를 계획할 수 있습니다.',
                       'The change records are too large to save in one operation. Keep your files and check the Work status. You can plan a new Work in a smaller separate folder.')
    if code == 'worker-outside-scope-change':
        return ui_text(
            '함께 검사한 폴더에서 적용 대상 외의 파일도 바뀌었습니다. 파일을 보존하고 반영 상태부터 확인하세요. '
            '아직 적용 전이라면 취소 가능 여부를 확인하세요. 일부가 반영됐다면 새로 실행하지 말고 기존 적용 기록을 확인하세요.',
            'Files outside scope changed. Keep your edits and check what was applied. '
            'If none, see if you can cancel. '
            'Otherwise, do not rerun. Review the original application record.')
    if code == 'outside-scope-change' and ui_language() == 'en':
        return 'Check changes outside the approved scope. Keep the original files and your edits. If you moved an outside file to the output path, create a separate result and check the approved path.'
    if message := specific(code):
        return message
    if code == 'confirm-excluded-instructions':
        return ui_text('목록에 있는 지침이나 권한 변경이 결과에 미친 영향을 검토하고, 해당 변경을 제외해도 되는지 별도로 확인해 주세요.',
                       'Review how the instructions or permissions affected the result. Confirm separately that these changes should be excluded.')
    if code == 'confirm-excluded-changes':
        return ui_text('제출본에서 제외한 변경 목록을 검토하고 승인 범위의 결과만 수락할지 확인해 주세요.',
                       'Review the excluded changes and confirm acceptance of only the approved files.')
    if code == 'ordinary-git-basis-changed':
        return ui_text('작업 기준이 달라졌습니다. 파일을 보존하고 브랜치, 스테이징 상태와 폴더 구성을 확인해 주세요. 승인 파일을 실수로 스테이징했다면 해당 파일의 스테이징만 해제한 뒤 다시 시도하세요.',
                       'The project changed. Keep your files and check the branch, staged changes and folder structure. If you accidentally staged an approved file, unstage only that file and try again.')
    if code == 'observation-unstable':
        return ui_text('파일을 확인하는 동안 폴더가 계속 바뀌었습니다. 저장이나 동기화가 끝난 뒤 다시 시도해 주세요.',
                       'The folder kept changing during the check. Retry after saving or syncing finishes.')
    if code in GUIDE_ERRORS:
        return ui_text(*GUIDE_ERRORS[code])
    if code == 'detach-entry-edited-or-ambiguous':
        return ui_text(
            'AGENTS.md 또는 CLAUDE.md에서 Colvia 안내 구간을 확인할 수 없습니다. 팀 규칙은 그대로 두세요. '
            '파일 이력에서 Colvia 안내와 시작·끝 표시가 바뀌거나 중복됐는지 확인한 뒤 다시 미리 보세요.',
            'Colvia could not verify its section in AGENTS.md or CLAUDE.md. Keep your team rules. '
            'Check file history for changes or duplicates in the Colvia section and its markers, then preview again.')
    if code in _GROUP_WORKER_FAILURES:
        return ui_text(*_GROUP_WORKER_FAILURES[code])
    if code in _MAC_PPTX_SETUP_FAILURES:
        return ui_text(*_MAC_PPTX_SETUP_FAILURES[code])
    if code in _LIMIT_GUIDANCE:
        return ui_text(*_LIMIT_GUIDANCE[code])
    if code == 'reviewed-text-selection-changed':
        return ui_text('같은 Work·판·파일의 다음 구간 값이 필요합니다. 그 판의 첫 구간을 다시 열어 주세요.',
                       'Use a cursor from the same Work, revision and file. Reopen the first page of that revision.')
    if code=='git-line-ending-conversion-required':
        return ui_text('줄바꿈이 바뀔 수 있어 커밋하지 않았습니다. 대상 파일의 줄바꿈과 Git 규칙을 확인하세요. 파일을 바꿨다면 다시 제출·수락한 뒤 새 미리보기를 만드세요.',
                       'No commit was made. Check line endings and Git rules. Resubmit and accept any changed files before creating a fresh preview.')
    if code=='handoff-changed':
        return ui_text('작업이나 메모가 바뀌었습니다. 최신 내용을 확인하고 다시 저장하세요.',
                       'The Work or note changed. Review the latest record before saving again.')
    if code in ('protected-work-required','handoff-private-work'):
        return ui_text('이 작업에서는 보호 작업용 인계 메모를 쓸 수 없습니다. 작업 종류를 확인하세요.',
                       'This Work cannot use protected handoff notes. Check the Work type.')
    if code in _ENVIRONMENT_FAILURE:
        return ui_text(*_ENVIRONMENT_FAILURE[code])
    if code == 'scoped-git-agent-selection-unrecorded':
        return ui_text(
            '이전 계획에서 실행 도구를 직접 지정했는지 확인할 수 없습니다. 다른 실행 파일을 쓰려면 새 계획을 확인하고 승인하세요. 이미 끝난 작업은 기존 Work에서 제출하세요.',
            'The previous plan did not record how the tool was selected. Review and approve a new plan to switch executables. Submit finished edits in the original Work.')
    if code == 'scoped-git-codex-runtime-changed':
        return ui_text(
            'Codex 설치와 실행 근거를 확인하지 못했습니다. 기존 Work와 검토판을 먼저 확인하세요. 실행이 끝났다면 같은 Work에서 제출을 확인하세요. 직접 고정한 도구를 바꾸려면 새 계획을 검토하고 승인하세요.',
            'Colvia could not verify Codex and its execution record. Check the Work and review first. If editing finished, check submission on that Work. To replace an explicitly pinned tool, review and approve a new plan.')
    if code in ('scoped-git-mac-claude-version-unsupported','scoped-git-windows-claude-version-unsupported',
                'scoped-git-codex-runtime-version-unqualified'):
        return ui_text(
            '승인한 버전이나 직전 실행보다 낮거나 지원 여부를 확인하지 못했습니다. 보호 도구 미리보기에서 같은 공급자의 지원 버전과 설치 위치를 확인하세요. 기존 검토판은 같은 Work에서 확인하세요.',
            'The tool is older than the approved or last used version, or its support could not be verified. Check the version, publisher and location in the protected tools preview. Find existing reviews in the same Work.')
    if code in ('git-operation-in-progress','unmerged-index'):
        return ui_text(
            '저장소에 진행 중인 Git 작업이나 해결하지 않은 충돌이 있습니다. Git에서 상태를 확인해 작업을 마친 뒤 새 반영 미리보기를 열어 주세요.',
            'The repository has a Git operation in progress or unresolved conflicts. Check the Git state, finish that work, then open a new integration preview.')
    if code == 'git-index-split-extension':
        return ui_text(
            '이 저장소는 스테이징 정보를 두 파일에 나누어 보관하는 Git split index를 사용합니다. 현재 스테이징을 보존하고 Git에서 수락한 파일만 직접 확인해 커밋하세요.',
            'This repository uses Git split index, which stores staged changes across two files. Keep the staged changes and use Git to review and commit only the accepted files.')
    if code == 'git-index-sparse-extension':
        return ui_text(
            '이 저장소에 일부 경로만 다루는 Git sparse 설정 또는 인덱스가 있습니다. 현재 작업 폴더와 스테이징을 보존하고 Git에서 수락한 파일만 직접 확인해 커밋하세요.',
            'This repository has a Git sparse setting or index. Keep the working tree and staged changes and use Git to review and commit only the accepted files.')
    if code in ('index-checksum-missing','git-index-checksum-disabled'):
        return ui_text(
            'Git 인덱스의 체크섬을 확인할 수 없습니다. index.skipHash 또는 feature.manyFiles 설정을 확인하세요. 기존 스테이징을 보존하고 Git에서 수락한 파일만 직접 확인해 커밋하세요.',
            'Colvia cannot verify the Git index checksum. Check the index.skipHash and feature.manyFiles settings. Keep the staged changes and use Git to review and commit only the accepted files.')
    if code in ('index-checksum-mismatch','invalid-index-resolve-undo','invalid-index-path-compression',
                'truncated-index','truncated-index-extension','invalid-index-extension','invalid-index-size'):
        return ui_text(
            'Git 인덱스의 무결성을 확인하지 못했습니다. 인덱스와 현재 파일을 보존하고 Git에서 스테이징과 충돌 복구 기록을 점검한 뒤 새 반영 미리보기를 여세요.',
            'Colvia could not verify the Git index. Preserve the index and current files. Check staged changes and conflict recovery records in Git before opening a new integration preview.')
    if code in ('unsupported-index-format','unsupported-index-extension','unsupported-index-flags',
                'invalid-index-extension-flags'):
        return ui_text(
            '이 Git 인덱스 형식 또는 옵션은 자동 반영에서 지원하지 않습니다. 현재 스테이징을 보존하고 Git에서 수락한 파일만 직접 확인해 커밋하세요.',
            'Automatic integration does not support this Git index format or option. Keep the staged changes and use Git to review and commit only the accepted files.')
    if code in ('index-expanded-size-limit','index-size-limit'):
        return ui_text(
            'Git 인덱스가 자동 반영에서 처리할 수 있는 크기를 넘었습니다. 현재 스테이징을 보존하고 Git에서 수락한 파일만 직접 확인해 커밋하세요.',
            'The Git index is too large for automatic integration. Keep the staged changes and use Git to review and commit only the accepted files.')
    if code == 'selected-partial-staging-conflict':
        return ui_text(
            '선택한 파일에 현재 커밋이나 수락판과 다른 내용이 스테이징되어 있습니다. 스테이징한 내용과 수락판을 확인하고 커밋할 내용을 정한 뒤 새 미리보기를 여세요.',
            'A selected file has staged changes that differ from both the current commit and the accepted review. Check the staged changes and the review, decide what to commit, then open a new preview.')
    if code == 'group-invalid-check-timeout':
        return ui_text(
            '병렬 검사 시간 설정을 확인하지 못해 이번 검사와 통합을 시작하지 않았습니다. 원본은 그대로입니다. 검사 시간을 조정하거나 승인할 검사를 나눠 다시 확인해 주세요.',
            'The check duration is outside the supported range. This check and integration did not start, and the original files are unchanged. Adjust the duration or split the checks and review the plan again.')
    if code in ('scoped-git-input-limit', 'scoped-git-reference-metadata-limit'):
        return ui_text(
            '참고 파일 목록을 준비할 수 없어 이번 보호 Work의 실행을 시작하지 않았습니다. 원본과 기존 검토판은 그대로입니다. 필요한 파일을 골라 계획을 다시 확인하거나 여러 Work로 나눠 승인해 주세요.',
            'Colvia could not prepare the reference list, so this protected execution did not start. Original files and existing reviews are unchanged. Select the files you need and review the plan again, or split them into separately approved Work.')
    if code in ('process-idle-timeout', 'process-timeout', 'process-cancelled'):
        return {
            'process-idle-timeout': ui_text('새 응답이 없어 실행을 멈췄습니다. 다시 요청하기 전에 Work 상태를 확인해 주세요.',
                                            'Execution stopped after no new response. Check the Work status before retrying.'),
            'process-timeout': ui_text('실행 시간이 끝났습니다. 다시 요청하기 전에 Work 상태를 확인해 주세요.',
                                       'The execution window ended. Check the Work status before retrying.'),
            'process-cancelled': ui_text('취소를 받아 실행을 멈췄습니다. Work 상태에서 남은 결과를 확인해 주세요.',
                                         'Execution stopped on cancellation. Check the Work status for any retained results.'),
        }[code]
    if code == 'winget-uninstaller-replacement-required':
        return ui_text('이 설치판에는 호환되는 제거 도우미가 필요합니다. 해당 버전의 공식 Windows 설치 경로와 복구 안내를 확인하세요.',
                       'This release needs a compatible uninstall helper. See the official Windows installation and recovery instructions for this version.')
    if code == 'winget-uninstaller-changed':
        return ui_text('제거 도우미가 기록된 지문과 다릅니다. 파일을 보존하고 공식 Windows 복구 안내를 확인하세요.',
                       'The cached uninstall helper differs from its recorded hash. Keep it and follow the official Windows recovery instructions.')
    if code in _MACOS_NOTICE_GUIDANCE:
        return macos_notice_failure(code)
    if code == 'invalid-guide-topic':
        topics = ', '.join(TOPIC_NAMES)
        return ui_text(
            f'다음 안내 중 하나를 선택하세요: {topics}. JSON 출력을 원하면 guide 앞에 --json을 붙이세요.',
            f'Choose a guide topic ({topics}). For JSON output, put --json before guide.')
    if ui_language() == 'en' and code in _PSEUDONYM_FAILURE_EN:
        return _PSEUDONYM_FAILURE_EN[code]
    if ui_language() == 'en':
        return _ENGLISH_FAILURE.get(code) or fallback(code)
    if code == 'notice-native-icon-changed':
        return 'Colvia Windows 알림 아이콘을 확인하지 못했습니다. 설치판을 점검하거나 기존 복구 기능을 이용하세요.'
    if code == 'notice-standard-terminal-required':
        return '시작 메뉴에서 일반 Windows PowerShell을 열어 알림 등록을 확인하세요.'
    if code == 'notice-disabled':
        return '알림이 꺼져 있습니다. 알림을 켠 뒤 전송을 요청하세요.'
    if code == 'notice-registration-required':
        return 'Colvia 알림이 등록되지 않았습니다. Windows에서는 시작 메뉴에서 일반 PowerShell을 열어 notice-register를, Mac에서는 notice-enable을 실행한 뒤 시스템에서 알림을 허용하세요.'
    if code == 'notice-registration-update-required':
        return '시작 메뉴에서 일반 Windows PowerShell을 열어 notice-register로 새 수신기를 등록한 뒤 시스템 알림 설정을 확인하세요.'
    if code == 'ui-language-invalid':
        return '자동, 한국어 또는 English를 선택하세요.'
    if code == 'ui-language-unavailable':
        return '이 설치에서 표시 언어를 바꾸지 못했습니다. 검증된 Colvia 설치를 열어 다시 시도해 주세요.'
    if code in _FAILURE_GUIDANCE:
        return ' '.join(_FAILURE_GUIDANCE[code])
    if code == 'scoped-git-pseudonym-target-not-tracked':
        return ('가명 Work는 Git에 이미 기록된 일반 Markdown 한 파일을 편집합니다. '
                '같은 Work에서 이어가려면 요청한 Markdown을 기존 승인 절차로 먼저 준비하세요. '
                '다른 파일을 쓰려면 편집 대상을 다시 확인하고 새 요청을 시작하세요.')
    if code == 'scoped-git-pseudonym-review-window-unavailable':
        return ('이 기기에서 가명 사본 검토 창의 응답을 받지 못했습니다. '
                '원본과 기존 검토판은 그대로이며 이 창의 승인이나 저장은 확인되지 않았습니다. '
                'Colvia 창이 열리는 상태를 확인한 뒤 같은 요청을 다시 시도해 주세요.')
    if code == 'scoped-git-pseudonym-source-changed':
        return ui_text('검토한 원본이 이동했거나 내용이 바뀌어 이번에는 사본을 보내지 않았습니다. 앞서 승인한 사본과 검토판은 그대로입니다. 현재 원본을 선택해 새로 검토하세요.',
                       'The reviewed source moved or changed. This request sent no copy. Earlier approvals and reviews are still available. Choose the current original and review it again.')
    if code == 'scoped-git-pseudonym-picker-directory-unavailable':
        return ui_text('시작 폴더를 열 수 없습니다. 이 기기에 있는 폴더를 선택하거나 시작 폴더 없이 다시 시도하세요.',
                       'The starting folder could not be opened. Choose a folder on this device or retry without a starting folder.')
    if code == 'scoped-git-pseudonym-owner-selection-required':
        return '같은 Work에서 request-copy를 실행하고 Colvia 로컬 화면에서 원본을 선택해 승인하세요.'
    managed_sources = {'file': '관리 파일', 'mdm': '기기 관리(MDM)', 'server': '서버 관리'}
    if code == 'scoped-git-claude-managed-unverified':
        return '회사 관리 설정의 적용 상태를 확인하지 못해 Claude를 실행하지 않았습니다. 관리자에게 파일·기기·서버 관리 상태를 확인해 달라고 요청한 뒤 다시 시도해 주세요.'
    for source, label in managed_sources.items():
        prefix = 'scoped-git-claude-managed-' + source + '-'
        if code == prefix + 'conflict':
            return f'{label} 설정이 이 Work의 보호 조건과 충돌해 Claude를 실행하지 않았습니다. 관리자에게 보호 조건과의 호환 여부를 확인해 달라고 요청해 주세요.'
        if code == prefix + 'unverified':
            return f'{label} 설정의 적용 상태를 확인하지 못해 Claude를 실행하지 않았습니다. 관리자에게 해당 관리 상태를 확인해 달라고 요청한 뒤 다시 시도해 주세요.'
    recovery={
        'composition-dependency-duplicate':'이 하위 결과는 이미 명시한 선행 조건입니다. 중복 관계를 해제한 뒤 하위 Work로 연결하세요.',
        'dependency-operation-conflict':'이 작업 식별자로 다른 변경이 기록돼 있습니다. 관계 변경 이력을 확인하세요.',
        'invalid-dependency-cursor':'현재 관계 목록을 다시 연 뒤 다음 페이지를 확인하세요.',
        'dependency-endpoint-mismatch':'관계에 지정된 Work 기록을 확인할 수 없습니다.',
        'work-history-cursor':'기록이 바뀌었거나 다른 Work의 페이지입니다. 해당 Work의 결정 이력을 다시 열어 주세요.',
        'dependency-work-required':'같은 프로젝트에 기록된 Work를 선택하세요. 후보가 아직 Work가 아니라면 관계를 기록할 수 없습니다.',
        'dependency-discarded':'폐기한 Work에는 새 관계를 추가할 수 없습니다. 기존 선행 조건을 해제하거나 교체하세요.',
        'dependency-cycle':'서로의 결과를 기다리게 됩니다. 선행 관계의 방향을 다시 확인하세요.',
        'dependency-already-present':'이미 필요한 결과로 기록했습니다.',
        'dependency-not-present':'해제할 관계가 없습니다. 현재 관계를 다시 확인하세요.',
        'invalid-dependency-selection':'서로 다른 Work와 추가하거나 해제할 선행 조건을 지정하세요.',
        'dependency-composition-duplicate':'상위 Work의 제출 조건에 이미 포함된 하위 Work입니다.',
        'dependency-preview-stale':'Work 또는 의존 관계가 바뀌었습니다. 새 미리보기를 확인하세요.',
        'dependency-limit':'확인 한도 안에서 모든 관계를 검증할 수 없습니다.',
        'priority-preview-stale':'후보나 순위가 바뀌었습니다. 현재 후보와 변경할 값을 다시 확인하세요.',
        'priority-candidate-closed':'열린 후보의 순위만 바꿀 수 있습니다.',
        'priority-operation-conflict':'이미 다른 변경에 사용한 요청입니다. 저장된 결과를 확인하세요.',
        'priority-request-required':'순위를 바꿔 달라는 사용자 요청을 짧게 적어 주세요.',
        'first-git-cancel-too-late':'연결 파일 적용이 준비되었습니다. 기존 연결 작업 번호로 connect-resume을 실행하세요.',
        'first-git-cancelled':'취소한 첫 연결입니다. 현재 폴더에서 새 연결 미리보기를 확인하세요.',
        'first-git-repository-changed':'Git 저장소의 현재 상태가 연결 계획과 달라졌습니다. 폴더와 스테이징을 보존했습니다. 연결 파일 적용 전이라면 connect-cancel로 예약을 취소한 뒤 새 미리보기를 확인하세요.',
        'first-git-init-incomplete':'빈 Git 저장소 준비가 중단되었습니다. 같은 연결 작업 번호로 재개하세요.',
        'first-git-connection-pending':'첫 연결이 진행 중입니다. 원래 연결 작업 번호로 connect-resume을 실행하세요.',
        'first-git-unconnected-folder-required':'이미 Git을 사용하는 폴더입니다. 저장소의 최상위 폴더에서 기존 Git 연결 미리보기를 확인하세요.',
        'first-git-option-required':'Git 실행 파일을 함께 등록하려면 첫 연결 미리보기에서 --init-git을 선택하세요.',
        'first-git-use-registration':'이 계정에 등록한 Git이 있습니다. 기존 등록을 사용해 첫 연결 미리보기를 확인하세요.',
        'work-not-pausable':'작업 중이거나 검토를 기다리는 Work를 선택하세요.',
        'work-not-paused':'일시정지한 Work를 선택하세요.',
        'work-not-discardable':'종료한 Work입니다. 상세에서 기록을 확인하세요.',
        'invalid-replacement':'같은 프로젝트에서 아직 끝나지 않은 다른 일반 Work를 선택하세요.',
        'lifecycle-independent-work-only':'연결된 하위 작업이나 격리 작업을 먼저 확인하세요.',
        'lifecycle-grant-in-use':'해당 작업의 위임을 먼저 해제하세요.',
        'lifecycle-delivery-prepared':'예약한 제출이나 실행 상태를 확인하고 종료한 뒤 다시 시도하세요.',
        'lifecycle-execution-prepared':'준비한 실행의 상태를 확인하고 정리한 뒤 다시 시도하세요.',
        'lifecycle-application-prepared':'준비한 격리 작업 적용을 확인한 뒤 다시 시도하세요.',
        'lifecycle-work-inactive':'일시정지 또는 폐기한 Work입니다. 현재 상태를 확인하세요.',
        'lifecycle-preview-stale':'파일이나 기록이 바뀌었습니다. 현재 미리보기를 다시 확인하세요.',
        'managed-guide-unavailable':'설치본에서 요청한 안내를 찾을 수 없습니다. 해당 작업을 멈추고 설치 상태를 확인하세요.',
        'managed-guide-changed':'설치한 안내가 검증된 내용과 다릅니다. 해당 작업을 멈추고 설치 상태를 확인하세요.',
        'git-credential-blocked':'Git에 기록할 내용에서 자격증명 형태의 값을 찾았습니다. 설정은 환경변수 참조로 바꾸고 수정본을 제출·수락한 뒤 다시 준비하세요. 커밋 메시지에 있으면 메시지를 수정하세요.',
        'git-protected-path':'비밀 설정용 경로의 파일은 Git에 추가하거나 수정할 수 없습니다. 실제 값은 로컬에 두고 공유할 설정 예시는 별도 파일로 준비하세요.',
        'git-protected-copy':'교체하거나 삭제하는 비밀 설정 파일의 이전 내용이 다른 반영 대상에 그대로 들어 있습니다. 공유할 파일에서 실제 값을 제거한 뒤 다시 제출하세요.',
        'git-content-uninspectable':'이 파일의 형식이나 내용은 Colvia에서 검사할 수 없습니다. 이미지나 글꼴이라면 확장자가 실제 형식과 맞는지 확인하세요. 지원하지 않는 파일을 제외하려면 그 파일을 포함하지 않는 Work만 골라 반영하세요. 파일 자체도 꼭 커밋해야 한다면 민감한 내용이 없는지 직접 검토한 뒤 별도로 커밋하세요.',
        'git-credential-new-preview-required':'이전 Git 미리보기에는 그대로 표시할 수 없는 내용이 있습니다. 새 Git 반영 미리보기를 준비하세요.',
        'uninstall-transition-pending':'Colvia 제거 또는 재설치가 진행 중입니다. 기존 기록은 보존되며 설치 스크립트에서 이어갈 수 있습니다.',
        'uninstall-not-complete':'이전 제거가 완료되지 않았습니다. 같은 제거 작업을 재개해 주세요.',
        'uninstall-active-work':'진행 중이거나 검토를 기다리는 Work가 있습니다. 기존 Work에서 검토 또는 복구 상태를 먼저 확인하세요.',
        'uninstall-resume-required':'중단된 제거 작업이 있습니다. 같은 작업 번호와 확인값으로 제거를 재개해 주세요.',
        'uninstall-reinstall-resume-required':'재설치가 중단됐습니다. 설치 스크립트에서 재설치 재개를 선택해 주세요.',
        'uninstall-owned-file-changed':'제거 대상의 파일이 바뀌었습니다. 파일과 기록은 보존했습니다.',
        'uninstall-extra-installed-file':'설치한 파일로 확인할 수 없는 항목이 있습니다. 해당 폴더와 기록은 보존했습니다.',
        'workspace-parent-project':'상위 폴더에 Colvia 프로젝트가 있습니다. 이 하위 폴더를 별도 프로젝트로 연결하지 않았습니다. 원래 프로젝트를 계속하려면 표시된 상위 폴더에서 실행해 주세요. 별도로 이동한 프로젝트라면 현재 파일과 기록을 보존하고 연결 상태를 확인해 주세요.',
        'workspace-boundary-unavailable':'상위 프로젝트 경계를 확인하지 못해 진행을 멈췄습니다. 표시된 폴더와 Git 정보의 접근·상태를 확인해 주세요. 파일과 연결 정보를 임의로 지우거나 바꾸지 마세요.',
        'workspace-connection-kind-changed':'일반 폴더로 연결한 곳에 Git 저장소가 있습니다. 작업 파일과 연결 정보를 보존하세요. 미완료 Work는 --finish-plain-work ordinary list로 확인하세요. Work를 마친 뒤 git-transition-preview로 전환을 확인하세요. 전환 도중이었다면 같은 ID로 git-transition-resume을 사용하세요.',
        'git-transition-external-init':'승인 후 다른 프로그램이 Git을 초기화했습니다. 저장소와 스테이징을 유지하고, 같은 작업 ID로 git-transition-cancel 후 기존 저장소를 다시 미리보세요.',
        'git-transition-cancel-too-late':'연결 파일이 이미 적용됐거나 소유권을 확인할 수 없습니다. 파일을 보존하고 같은 작업의 재개 상태를 확인하세요.',
        'git-transition-no-intent':'이 작업 ID에 저장된 전환 승인이 없습니다. 폴더의 전환 미리보기를 다시 확인하세요.',
        'git-transition-cancelled':'이미 취소한 전환입니다. 새 미리보기와 작업 ID로 시작하세요.',
        'external-init-finish-action':'이 모드에서는 기록을 조회·백업하고 기존 Work를 마무리할 수 있습니다. 새 작업은 Git 전환 후 시작하세요.',
        'external-init-backup-outside':'백업 파일과 임시 작업 폴더는 프로젝트 밖의 경로를 선택하세요.',
        'git-transition-unfinished-work':'마치지 않은 Work가 있어 전환을 보류했습니다. 일반 폴더라면 기존 Work를 먼저 정리하세요. 직접 Git을 초기화했다면 --finish-plain-work ordinary list로 원래 폴더의 Work를 확인하세요.',
        'git-transition-review-changed':'승인 뒤 폴더·기록 또는 Git 상태가 달라졌습니다. 적용 전이면 새 전환 미리보기를, 진행 중이면 같은 작업 ID로 git-transition-resume-preview를 확인하세요.',
        'git-transition-new-work-required':'이 결과는 일반 폴더로 작업했을 때 수락했습니다. Git에 반영할 변경은 새 Work에서 검토해 주세요.',
        'git-transition-git-busy':'진행 중인 Git 작업을 마친 뒤 전환을 다시 미리보세요.',
        'git-transition-tracked-locator':'Git이 기존 Colvia 연결 표식을 추적하고 있습니다. 해당 경로의 인덱스와 HEAD를 먼저 검토하세요.',
        'git-transition-foreign-locator':'Git 관리 폴더에 기존 Colvia 연결 정보가 있습니다. 두 연결의 소유권을 확인하세요.',
        'git-transition-single-root-required':'하위 모듈과 연결된 worktree가 없는 단일 Git 루트에서 전환할 수 있습니다.',
        'unregistered-nested-git':'등록되지 않은 하위 Git 저장소를 발견해 작업을 멈췄습니다. 같은 프로젝트의 worktree인지 별도 프로젝트인지 확인해 주세요. 별도 프로젝트는 겹치지 않는 위치에 보존하고, 연결 정보나 DB를 지우지 마세요.',
        'workspace-ancestor-project':'다른 Colvia 프로젝트 아래에 있는 폴더입니다. 연결을 변경하지 않았습니다. 두 프로젝트의 파일과 기록을 보존하고, 안쪽 프로젝트를 겹치지 않는 위치로 옮긴 뒤 연결 상태를 확인해 주세요. 연결 파일이나 DB를 지우지 마세요.',
        'workspace-nested-project':'이 폴더 안에서 다른 Colvia 연결 표식을 발견해 작업을 멈췄습니다. 안쪽 프로젝트나 사본을 겹치지 않는 위치에 보존한 뒤 연결 상태를 확인해 주세요. 연결 파일이나 DB를 지우지 마세요.',
        'connection-move-review-required':'기존 프로젝트가 이동한 것으로 보입니다. 관리 명령 move-preview에서 기존 프로젝트 ID와 새 폴더를 확인하세요. 확인 전 작업 상태는 바뀌지 않습니다.',
        'connection-move-original-present':'기존 위치가 아직 사용 중입니다. 두 폴더를 보존하고 기존 위치를 확인해 주세요.',
        'connection-move-work-pending':'기존 경로를 사용하는 준비나 실행이 남아 있습니다. 원래 위치에서 그 실행 상태를 확인한 뒤 이동을 다시 확인해 주세요.',
        'connection-move-review-changed':'연결이나 기록이 달라졌습니다. 기록을 보존하고 현재 상태에서 새 미리보기를 확인해 주세요.',
        'connection-move-policy-changed':'이전 작업의 Git 관측 설정을 새 폴더에서 동일하게 확인할 수 없습니다. 기존 작업과 파일을 보존해 주세요.',
        'project-location-changed':'등록된 프로젝트와 같은 폴더인지 확인할 수 없어 연결을 열지 않았습니다. 연결 파일이나 DB를 지우지 말고 두 위치의 파일과 기록을 보존해 주세요. 원래 폴더가 남아 있으면 그곳에서 이어가세요. 폴더를 옮겼다면 에이전트에게 이동 확인을 요청해 주세요.',
        'workspace-location-changed':'등록된 작업 위치가 달라졌습니다. 파일을 보존해 주세요. 승인한 이동을 이미 적용했다면 새 폴더에서 Colvia를 다시 여세요. 위치가 불명확하면 기존 연결과 두 폴더를 확인해 주세요.',
        'connect-project-overlap':'기존 Colvia 연결과 작업 영역 또는 Git 저장소가 겹칩니다. 기존 연결을 사용하거나 다른 폴더를 선택해 주세요.',
        'rebind-project-overlap':'복원 대상의 작업 영역 또는 Git 저장소에 기존 Colvia 연결이 있습니다. 겹치지 않는 폴더에서 새 복원 연결 미리보기를 확인해 주세요.',
        'connect-resume-project-overlap':'중단된 연결이 다른 Colvia 연결과 충돌합니다. 기존 연결을 확인하고 충돌을 해소한 뒤 이 연결을 재개해 주세요.',
        'connect-ancestor-marker':'상위 폴더에 Colvia 연결 정보가 있습니다. 상위 연결 상태를 확인하거나 겹치지 않는 폴더를 선택해 주세요.',
        'connection-creation-identity-changed':'같은 위치에서 폴더의 생성 시각 정보가 달라졌습니다. 기존 폴더인지 확인할 수 없어 연결을 멈췄습니다.',
        'connection-identity-review-required':'기존 폴더의 위치 식별 정보를 다시 확인해야 합니다. 관리 명령 identity-preview에서 대상 프로젝트를 확인하세요.',
    'persistent-location-unavailable':'이 볼륨에서 폴더를 안전하게 식별할 수 없습니다. 현재 위치와 접근 권한을 확인해 주세요.',
    'identity-project-overlap':'서로 다른 프로젝트의 작업 폴더가 겹칩니다. 현재 연결을 유지하고 대상을 확인해 주세요.',
    'identity-review-changed':'미리보기 이후 연결 정보가 바뀌었습니다. 현재 상태에서 미리보기를 다시 확인해 주세요.',
    'connect-boundary-unavailable':'기존 연결의 폴더 범위를 확인하지 못했습니다. 연결 상태와 폴더 접근을 확인한 뒤 다시 진행해 주세요.',
        'connect-reservation-changed':'중단된 연결의 대상이 기존 기록과 일치하지 않습니다. 현재 연결 상태를 확인해 주세요.',
        'store-io-unavailable':'기록 저장소를 읽거나 쓰는 중 오류가 발생했습니다. 원인은 아직 확정되지 않았습니다. 같은 작업을 반복하기 전에 현재 Work 상태와 진단 코드를 확인해 주세요.',
        'initial-publication-extra-path':'이 설치가 만든 것으로 확인할 수 없는 파일이 있습니다. 파일은 보존했으니 설치 상태와 현재 폴더를 확인해 주세요.',
        'initial-quarantine-unknown':'격리 중인 파일의 위치를 확정하지 못했습니다. 파일을 보존했으니 진단 후 같은 작업을 재개해 주세요.',
        'initial-quarantine-file-changed':'격리 대상이나 보존한 파일이 바뀌었습니다. 자동으로 덮거나 삭제하지 않았습니다.',
        'initial-quarantine-started':'이 설치의 파일 격리가 진행 중입니다. 설치 상태를 확인하고 같은 격리 작업을 재개해 주세요. 다른 설치는 시작하지 않았습니다.',
        'initial-quarantine-extra-path':'설치가 만들었다고 확인할 수 없는 파일이 있습니다. 파일을 보존했으니 격리 대상과 현재 폴더를 확인해 주세요.',
        'initial-quarantine-foreign-state':'이 첫 설치에 속하지 않는 실행기 또는 알림 등록 기록이 있습니다. 자동으로 정리하지 않았습니다.',
        'initial-publication-unknown':'설치 파일의 게시 상태를 확정하지 못했습니다. 기존 파일을 보존한 채 설치 상태를 확인해 주세요.',
        'initial-quarantine-review-changed':'확인한 격리 대상과 현재 파일이 달라졌습니다. 새 미리보기를 확인해 주세요.',
        'initial-install-recovery-required':'이전 설치가 중단됐습니다. 설치 상태 조회로 최근 시도와 준비 상태를 확인한 뒤 재시도 또는 재개해 주세요. 기존 파일은 보존했습니다.',
        'installation-attempt-superseded':'이 설치 시도는 이미 다른 시도로 이어졌습니다. 설치 상태 조회에서 최근 시도를 확인해 주세요.',
        'initial-attempt-not-current':'이 설치 시도는 이미 다른 시도로 이어졌습니다. 가장 최근 시도의 상태를 확인해 주세요.',
        'initial-retry-use-resume':'설치 파일 준비가 끝난 상태입니다. 새로 받지 말고 준비된 설치를 재개해 주세요.',
        'initial-retry-live-effects':'이미 일부 설치 파일이 있습니다. 같은 설치를 재개하거나, 원래 배포본을 사용할 수 없다면 격리 미리보기를 확인해 주세요.',
        'update-preparation-expired':'배포 정보의 유효기간이 지났습니다. 같은 파일을 다시 인증한 뒤 재개하거나, 중단된 갱신 파일을 이전 상태로 복구할 수 있습니다.',
        'renewal-target-changed':'새 배포 정보가 원래 준비한 파일과 다릅니다. 기존 준비본과 실패 기록을 보존하고 중단했습니다.',
        'release-rollback-started':'이 갱신은 이전 파일로 복구 중이거나 복구됐습니다. 기존 갱신 요청은 재사용하지 않습니다.',
        'rollback-runtime-selection-changed':'실행기 선택이 바뀌어 이 복구를 진행할 수 없습니다. 현재 실행기의 상태를 먼저 확인해 주세요.',
        'lifecycle-directory-publication-unconfirmed':'설치 폴더의 게시 결과를 확정하지 못했습니다. 남아 있는 폴더를 삭제하지 말고 상태를 확인해 주세요.'}
    if code in recovery:return recovery[code]
    if code.startswith(('gitlink-','uninitialized-gitlink-','nested-gitlink-')):
        return 'submodule의 상태가 바뀌었거나 이 방식으로 확인할 수 없습니다. 현재 변경은 보존하고 submodule 상태를 먼저 확인해 주세요.'
    return MESSAGES.get(code) or fallback(code)
