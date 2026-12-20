"""Localized recovery for the first failing check. Never infer a write outcome."""
from .ui_language import ui_text

_SPECIFIC = {}


def _register(codes, ko, en):
    for code in codes.split():
        _SPECIFIC[code] = (ko, en)


_register('sparse-worktree-not-supported',
          '이 저장소는 일부 경로만 체크아웃하는 sparse checkout을 사용합니다. Colvia에서 작업하려면 전체 경로를 체크아웃한 작업 폴더를 사용하세요.',
          'This worktree uses sparse checkout. Use a full checkout for Colvia.')
_register('partial-clone-not-supported',
          '일부 Git 객체만 내려받은 부분 복제 저장소입니다. Colvia에서 작업하려면 모든 객체를 내려받은 일반 복제본을 사용하세요.',
          'This repository is a partial clone. Use a full clone with all Git objects for Colvia.')
_register('directory-observation-changed observation-inventory-changed root-observation-changed '
          'workspace-observation-changed',
          '폴더를 확인하는 동안 파일 목록이 달라졌습니다. 저장이나 동기화가 끝나면 현재 작업 상태와 파일을 다시 확인하세요.',
          'The file list changed during the check. After saving or syncing finishes, check the Work and the files again.')
_register('body-observation-changed file-observation-changed worker-result-observation-changed',
          '읽는 동안 파일이 바뀌었습니다. 현재 파일과 검토할 내용을 비교해 주세요.',
          'A file changed while it was being read. Compare the current file with the version under review.')
_register('policy-change-not-equivalent observation-policy-changed attribution-policy-changed',
          'Git 무시 규칙이 바뀌어 비교 대상이 달라질 수 있습니다. 기존 파일을 보존하고 변경한 규칙과 작업 범위를 확인하세요.',
          'Changes to Git ignore rules may affect which files are compared. Keep your files and check the rules and scope.')
_register('git-topology-changed',
          '확인 중 Git 작업 트리 등록이 바뀌었습니다. 다른 도구가 작업 폴더를 만들거나 정리하는 중이라면 끝난 뒤 위치를 확인하고 다시 시도하세요.',
          'Git worktree registrations changed during the check. Wait for any tool adding or removing worktrees to finish, check the locations and try again.')
_register('git-observation-changed gitlink-observation-changed',
          '확인 중 Git 상태가 달라졌습니다. 브랜치와 스테이징된 변경, 하위 저장소를 확인하세요.',
          'Git state changed during the check. Review the branch, staged changes and submodules.')
_register('structural-observation-changed observation-context-changed project-topology-changed '
          'structural-container-changed structural-boundary-changed structural-proof-required '
          'connection-move-observation-changed excluded-context-changed',
          '연결할 때와 폴더 구성이 다릅니다. 파일을 보존하고 프로젝트 위치와 새 Git 저장소, 작업 트리 등록 상태를 확인하세요.',
          'The folder layout changed. Keep your files and check the project location, new repositories and worktree registrations.')
_register('nested-workspace-registration-required unregistered-nested-git',
          '프로젝트 안에 등록되지 않은 Git 작업 폴더가 있습니다. 원본을 지우지 말고 기존 저장소의 작업 트리인지 확인한 뒤 해당 작업 폴더를 연결하세요.',
          'An unregistered Git folder is inside the project. Keep its files and check whether it is a worktree of this repository before connecting it.')
_register('locked-worktree-missing',
          '잠긴 Git 작업 트리의 폴더나 연결 파일이 보이지 않습니다. git worktree list --porcelain으로 위치를 확인하고 드라이브를 다시 연결하세요. 옮긴 폴더라면 등록 경로를 확인하세요. 잠금은 유지하세요.',
          'A locked Git worktree or its link is missing. Check git worktree list --porcelain and reconnect the drive. If you moved the folder, check its registration. Keep the lock in place.')
_register('stale-or-bare-worktree',
          'Git에 등록된 작업 트리의 위치나 형태를 확인할 수 없습니다. git worktree list에서 이동하거나 사라진 폴더와 bare 저장소를 확인하세요.',
          'A registered Git worktree could not be verified. Use git worktree list to check for moved or missing folders and bare repositories.')
_register('persistent-location-unavailable',
          '파일이나 폴더가 원래 위치에 있는지 확인할 수 없습니다. 파일을 옮기거나 지우지 말고 Mac에 연결된 APFS 드라이브의 위치와 접근 권한을 확인하세요.',
          'Colvia could not verify the file or folder at this location. Leave the files in place and check the local APFS drive and access permissions on your Mac.')
_register('scoped-git-edit-identity managed-edit-folder-changed',
          '기존 편집 폴더와 같은 폴더인지 확인하지 못했습니다. 편집 사본은 지우지 말고 원래 드라이브와 폴더 위치를 확인하세요. 폴더에 다른 파일이 생겼는지도 살펴보세요. 이전 버전에서 시작한 작업이라면 새 Work를 시작하기 전에 수정 내용을 확인하세요.',
          'Colvia could not verify the original editing folder. Keep your edited copy and check the drive and folder location. Check for unexpected files in that folder. If you started in an earlier version, review your edits before starting a new Work.')
_register('scoped-git-target-changed scoped-git-context-changed scoped-git-ancestor-changed',
          '보호 작업의 기준 파일이나 폴더가 달라졌습니다. 현재 원본과 검토판을 비교하고 달라진 원본으로 작업을 이어갈지 결정하세요.',
          'The original file or folder for this protected Work changed. Compare the current original with the review before continuing.')
_register('file-in-use',
          '다른 프로그램이 파일을 사용 중입니다. 현재 상태를 확인하고 편집 내용을 저장한 뒤 해당 파일을 닫아 주세요.',
          'Another app is using the file. Check the Work status, save any edits and close that file.')
_register('release-cleanup-home-changed',
          '이전 정리가 끝나기 전에 설치 폴더의 식별 정보가 바뀌었습니다. 남아 있는 파일을 보존하고 원래 설치 위치와 정리 기록을 확인하세요.',
          'The installation folder identity changed during cleanup. Keep the remaining files and check the original installation and cleanup records.')
_register('managed-git-changed',
          '등록한 Git의 위치, 버전 또는 배포처를 확인할 수 없습니다. 기존 작업을 보존하고 설치 경로와 서명을 확인하세요. 배포처나 경로를 바꿨다면 새 Git을 확인한 뒤 등록하세요.',
          'Colvia could not verify the location, version or publisher of Git. Keep your work and check the path and signature. If you changed publishers or paths, verify and register the new Git installation.')


_register('ordinary-git-history-unverified',
          '이전 Work에 사용한 Git과 현재 설치본의 출처가 같은지 확인할 수 없습니다. 다시 등록해도 이전 기록은 복원되지 않습니다. 파일과 검토판을 보존하고, 현재 Git을 확인한 뒤 새 Work에서 변경을 다시 검토하세요.',
          'Colvia could not verify that the previous and current Git installations share a source. Registering again cannot restore historical evidence. Keep the files and review revision, verify Git, then review the changes in a new Work.')
_register('managed-git-source-unverified managed-git-source-invalid',
          '등록한 Git의 출처를 검증할 수 없습니다. 설치 경로와 배포처를 확인하고 검증된 Git을 다시 등록하세요.',
          'The registered Git source could not be verified. Check its path and publisher before registering a verified Git installation.')
_register('managed-git-path-changed managed-git-missing',
          '등록한 위치에 있던 Git을 확인할 수 없습니다. 설치 위치가 바뀌었다면 새 경로를 확인하고 등록하세요.',
          'Git could not be verified at its registered location. If it moved, verify and register the new path.')
_register('managed-git-provider-mismatch managed-git-signature-invalid',
          '등록한 Git의 배포처와 현재 서명이 일치하는지 확인하세요. 신뢰할 수 있는 설치본을 확인하기 전에는 실행하지 마세요.',
          'Check the Git publisher and signature against the registration. Verify the installation before running it.')
_register('managed-git-version-unsupported',
          'Git 버전을 확인할 수 없거나 등록된 버전보다 낮습니다. 같은 배포처의 지원 버전을 확인하세요.',
          'The Git version is unknown or older than the registered version. Check supported versions from the same publisher.')
_register('observation-file-missing', '확인 중 파일이나 폴더를 찾을 수 없었습니다. 선택한 경로와 동기화 상태를 확인하세요.',
          'A file or folder was missing during the check. Verify its location and sync status.')
_register('missing-excluded-changes invalid-excluded-count excluded-changes-mismatch excluded-changes-not-allowed',
          '제외 목록과 제출 기록을 대조할 수 없습니다. 파일을 보존하고 승인한 범위와 해당 검토판을 확인하세요.',
          'Colvia could not verify the exclusions against the submission. Keep your files and check the scope and revision.')
_register('invalid-git-basis', '기록한 Git 기준을 확인할 수 없습니다. 기존 기록과 저장소 상태를 확인하세요.',
          'The recorded Git state could not be verified. Check the saved record and the repository.')
_register('execution-resolution-observation-changed',
          '실행 결과를 확인하는 동안 상태가 달라졌습니다. 같은 요청을 반복하기 전에 현재 실행 기록을 확인하세요.',
          'The state changed during verification. Check the operation record before repeating the request.')


_register('cancelled deadline',
          '작업이 중단됐습니다. 다시 시작하기 전에 마지막으로 저장한 단계와 남아 있는 결과를 확인하세요.',
          'The operation stopped. Before restarting, check the last saved step and any available results.')
_register('feature-not-enabled',
          '이 프로젝트에서는 해당 기능을 사용할 수 없습니다. 프로젝트의 기능 설정을 먼저 확인하세요.',
          'This feature is not enabled for this project. Check the project settings first.')
_register('list-changed-or-invalid-cursor',
          '목록이 바뀌었거나 이어보기 정보가 맞지 않습니다. 목록을 다시 열어 주세요.',
          'The list changed or the saved position is invalid. Reopen the list.')
_SPECIFIC['nontext or NUL document'] = (
          '문서를 텍스트로 읽을 수 없습니다. 원본을 보존하고 파일 형식과 텍스트 인코딩을 확인하세요.',
          'Colvia could not read the document as text. Keep the original and check the file type and encoding.')


def specific(code):
    pair = _SPECIFIC.get(code)
    return ui_text(*pair) if pair else None


_FAMILIES = (
    (('changed','replaced','drift','stale'), '기준으로 삼은 상태가 달라졌습니다. 현재 파일과 마지막으로 확인한 기록을 비교하세요.',
     'The reference state has changed. Compare the current files with the last verified record.'),
    (('required','missing','incomplete','not-found'), '필요한 항목을 확인하지 못했습니다. 선택한 대상과 필요한 입력, 승인 상태를 확인하세요.',
     'A prerequisite could not be verified. Check the selected item, required inputs and approval status.'),
    (('mismatch','conflict','overlap','alias'), '선택한 대상과 기준이 일치하는지 확인하세요. 기존 자료를 덮어쓰지 말고 경로와 판을 비교하세요.',
     'Check the selected item against the expected version and path before overwriting any data.'),
    (('pending','unconfirmed','unknown'), '처리 결과를 확정할 수 없습니다. 같은 요청을 반복하기 전에 현재 상태와 실행 기록을 확인하세요.',
     'The outcome is uncertain. Check current status and the operation record before repeating the request.'),
    (('unavailable','unverified','unproven','unqualified'), '확인에 필요한 정보나 도구를 사용할 수 없습니다. 접근 권한과 해당 도구의 상태를 확인하세요.',
     'Required information or tools could not be verified. Check access and tool availability.'),
    (('limit','size','budget'), '허용 범위를 확인하세요. 처리된 내용을 먼저 확인하고 대상의 크기와 개수를 점검하세요.',
     'Check what was processed, then review the size and number of items against the allowed limits.'),
    (('path','symlink'), '경로를 확인할 수 없습니다. 선택한 위치와 링크가 가리키는 실제 위치를 확인하세요.',
     'The path could not be verified. Check the selected location and the destination of any links.'),
    (('invalid','unsupported','not-supported','shape','version'), '요청한 형식이나 버전을 확인할 수 없습니다. 입력과 설치된 버전의 지원 조건을 확인하세요.',
     'The format or version could not be verified. Check your input against the installed version’s requirements.'),
)


# Route unresolved checks to the state the person should inspect. Prefixes
# select a recovery action, never a diagnosis or permission to retry a write.
_RECOVERY = (
    ('git gitlink index managed-git bare foreign-git foreign-worktree foreign-gitlink first-git uninitialized-gitlink unordered-index',
     'Git 작업을 확인할 수 없습니다. 커밋을 반복하기 전에 브랜치, 최근 커밋과 스테이징된 파일을 확인하세요.',
     'Colvia could not verify the Git operation. Check the branch, recent commits and staged files before repeating a commit.'),
    ('update bootstrap activation initial release lifecycle installation package runtime slot renewal rollback winget helper',
     '설치 상태를 확인할 수 없습니다. 현재 실행 중인 버전과 직전 설치 기록을 확인하고 복구 파일은 그대로 두세요.',
     'Colvia could not verify the installation state. Check the active version and last installation record. Keep the recovery files.'),
    ('purge uninstall detach local-removal',
     '정리가 어디까지 진행됐는지 확인해 주세요. 남은 파일은 직접 삭제하지 말고 최근 제거 또는 연결 해제 기록과 비교하세요.',
     'Check how far cleanup progressed. Compare remaining files with the latest removal or disconnection record before deleting anything.'),
    ('connect connection project workspace',
     '프로젝트 상태를 확인할 수 없습니다. 선택한 폴더와 연결 정보를 확인하고 기존 안내 파일을 보존하세요.',
     'Colvia could not verify the project state. Check the selected folder and connection details. Keep existing instruction files.'),
    ('backup restore export import imported recovery external-init',
     '백업이나 복원 기록을 확인해 주세요. 원본과 기존 백업을 보존하고 대상 위치에 어떤 파일이 생겼는지 확인하세요.',
     'Check the backup or restore record and the destination files. Keep the original and the existing backup.'),
    ('knowledge reference',
     '자료를 확인할 수 없습니다. 검색 대상 폴더와 원문 접근 권한을 확인하고, 인용한 내용이 현재 원문과 같은지 비교하세요.',
     'Check the selected search folders and access to the source. Compare any quoted passage with the current document.'),
    ('notice',
     '알림 상태를 확인할 수 없습니다. 프로젝트에서 해당 작업의 최신 결과를 열고 알림 설정을 확인하세요.',
     'Colvia could not verify the notification. Open the latest Work result in the project and check your notification settings.'),
    ('effect delivery swap write mixed-effect',
     '변경이 어디까지 반영됐는지 확인할 수 없습니다. 현재 파일과 검토한 판을 비교한 뒤 반영 기록을 확인하세요. 원본을 덮어쓰지 마세요.',
     'Colvia could not verify how far the changes were applied. Compare current files with the reviewed revision and check the application record. Keep the originals.'),
    ('group composition peer worker attribution',
     '관련 작업의 상태를 확인하세요. 각 작업의 승인 범위와 제출한 판을 대조하고 완료된 결과는 그대로 두세요.',
     'Check each related Work, its approved scope and its submitted revision. Keep completed results.'),
    ('execution scoped protected protocol session process agent managed native argument caller closure effective input order parameter',
     '실행 상태를 확인할 수 없습니다. 새로 시작하기 전에 기존 작업이 실행 중인지, 검토할 결과가 남았는지 확인하세요.',
     'Colvia could not verify execution. Before starting again, check whether the original Work is running or has a result to review.'),
    ('work plan scope rework result dependency unapproved unplanned archive retired priority target view progress',
     '현재 작업의 승인 범위와 마지막 검토판을 확인하세요. 이전 승인으로 범위를 넓히거나 다른 판을 수락하지 마세요.',
     'Check the approved scope and the last revision in the Work. An earlier approval does not cover a different scope or revision.'),
    ('document output read assembled claims absence detached',
     '문서 작업을 확인할 수 없습니다. 선택한 입력과 출력 위치를 검토하고 저장된 결과가 있는지 먼저 확인하세요.',
     'Colvia could not verify the document operation. Check the selected input, output location and any saved result before continuing.'),
    ('windows path directory file structural link observation body binary chunk chunks gfm readonly hidden tree content',
     '파일을 확인할 수 없습니다. 저장이나 동기화가 끝나면 파일 위치와 접근 권한을 확인하고 마지막 검토판과 비교하세요.',
     'Colvia could not verify the files. After saving or syncing finishes, check their location and permissions and compare them with the last revision.'),
    ('credential unsafe policy rules configuration boundary identity verifier',
     '보호 조건을 확인할 수 없습니다. 권한을 넓히지 말고 요청한 범위와 도구의 출처, 접근 설정을 확인하세요.',
     'Colvia could not verify the safeguards. Check scope, tool origin and access settings without broadening permissions.'),
    ('invalid unknown duplicate stale wrong unsupported missing noncanonical conflicting mismatched ambiguous unexpected empty',
     '요청과 기록을 대조할 수 없습니다. 현재 상태를 조회한 뒤 대상과 최신 확인 정보를 다시 대조하세요.',
     'Colvia could not verify the request against the record. Check the current status, selected target and latest confirmation details.'),
    ('record store map object audit schema generation sqlite metadata historical operation descriptor non unbound unfenced unordered',
     '저장된 기록을 확인할 수 없습니다. 마지막으로 확인한 작업과 백업을 대조하고 기존 기록은 보존하세요.',
     'Colvia could not verify the saved record. Compare the last known Work with your backup and keep the existing records.'),
)
_RECOVERY_BY_AREA = {key: (ko, en) for keys, ko, en in _RECOVERY for key in keys.split()}


def recovery_area(code):
    normalized = code.replace('_', '-').replace(' ', '-')
    first, _, rest = normalized.partition('-')
    return _RECOVERY_BY_AREA.get(first+'-'+rest.partition('-')[0]) or _RECOVERY_BY_AREA.get(first)


def fallback(code):
    for suffixes, ko, en in _FAMILIES:
        if any(code.endswith('-' + suffix) for suffix in suffixes):
            return ui_text(ko, en) + ui_text(' 다시 요청하기 전에 처리 상태를 확인하세요.',
                                                 ' Check the current status before repeating the request.')
    if action := recovery_area(code):
        return ui_text(*action)
    return ui_text('요청이 어디까지 처리됐는지 확인하지 못했습니다. 다시 실행하기 전에 현재 상태와 실행 기록을 확인해 주세요.',
                   'Colvia could not confirm the result. Check the current status and operation record before retrying.')
