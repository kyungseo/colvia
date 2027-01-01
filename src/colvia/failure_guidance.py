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
          '현재 설치 폴더의 식별 정보가 정리 기록과 일치하지 않습니다. 남아 있는 파일을 보존하고 원래 설치 위치와 정리 기록을 확인하세요.',
          'The current installation folder does not match the cleanup record. Keep the remaining files and check the original installation location and cleanup records.')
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
_register('managed-git-trust-unavailable',
          'Git 설치 위치 또는 서명을 확인하지 못했습니다. 설치 위치와 배포처를 확인하세요. 확인 전에는 Git을 실행하지 않습니다.',
          'Colvia could not verify the Git location or signature. Check the installation path and publisher. Git will not run until verification succeeds.')
GIT_VERIFICATION_FAILURES = frozenset((
    'managed-git-final-path-mismatch', 'managed-git-final-path-query-unavailable',
    'managed-git-final-path-response-invalid', 'managed-git-host-trust-unavailable',
    'managed-git-trust-unavailable', 'managed-git-signature-invalid', 'managed-git-provider-mismatch',
))
_register('managed-git-final-path-query-unavailable',
          'Windows에서 Git의 실제 경로를 조회할 수 없어 중단했습니다. 현재 앱에서 Git 설치 위치에 접근할 수 있는지 확인하세요.',
          'Windows could not report the final Git path. Colvia stopped. Check whether this app can access the Git installation.')
_register('managed-git-final-path-response-invalid',
          'Windows가 반환한 Git 경로를 검증할 수 없어 중단했습니다. 설치와 등록 상태를 유지하고 오류 코드를 알려 주세요.',
          'Colvia could not validate the Git path returned by Windows. Leave the installation and registration as they are and report the error code.')
_register('managed-git-final-path-mismatch',
          'Windows에서 열린 Git의 실제 경로가 지정한 경로와 달라 중단했습니다. 권한을 늘리거나 Git을 다시 등록하지 마세요. 설치 위치를 확인하세요. PowerShell에서도 경로가 다르면 중단하세요.',
          'Windows opened a different Git path. Colvia stopped. Do not grant more access or register Git again. Check the installation. If the path also differs in PowerShell, stop.')
_register('managed-git-host-trust-unavailable',
          'Mac에서 Git과 시스템 도구의 서명 확인이 모두 실패했습니다. 작업 현황 조회(--json project status, 옵션 없음 또는 --accepted나 --resume 한 개)만 같은 명령을 한 번 더 실행하도록 직접 승인할 수 있습니다. 일회성 승인이 불가능하거나 재확인에 실패하면 중단하세요. 변경 명령은 다시 실행하지 마세요.',
          'On Mac, neither the Git signature nor the system tool signature could be verified. You can explicitly approve one retry of the same command only for --json project status with no option or just --accepted or --resume. Stop if one-time approval is unavailable or verification fails again. Never retry a write.')
_register('protected-tool-host-trust-unavailable',
          '이 환경에서는 작업 도구와 Mac 시스템 도구의 서명을 모두 확인하지 못했습니다. Mac의 서명 확인 환경과 도구의 배포처를 확인한 뒤 작업 상태를 확인하세요.',
          'This environment could not verify the tool or a Mac system tool. Check Mac signature verification and the tool publisher, then check the Work state.')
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


_register('stderr-limit-exceeded',
          'Codex의 진단 출력이 64 KiB를 넘었습니다. 작업 사본을 보존하고 Work 상태에서 실행이 끝났는지 확인하세요. '
          '종료를 확인하기 전에는 같은 요청을 다시 실행하지 마세요.',
          'Codex diagnostic output exceeded 64 KiB. Keep the Work copy and check the Work status. '
          'Do not repeat the request until you confirm the run has ended.')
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


_CLAUDE_SIGN_IN = (
    '보호 Work에는 Claude 개인 구독이 필요합니다. API 키나 다른 공급자 대신 안내된 Claude Code에서 개인 계정으로 로그인하세요.',
    'Protected Work requires a personal Claude subscription. Sign in to the indicated Claude Code with your personal account. API keys and other providers are unsupported.')
MAC_CLAUDE_LOGIN_REQUIRED = 'scoped-git-mac-claude-login-required'
_CLAUDE_USAGE_LIMITED = 'scoped-git-claude-usage-limited'
_MAC_CLAUDE_FAILURES = frozenset((MAC_CLAUDE_LOGIN_REQUIRED, 'scoped-git-claude-connection-failed',
                                 'scoped-git-claude-read-boundary-unproven'))
_SPECIFIC.update({
    'scoped-git-agent-login-required': _CLAUDE_SIGN_IN,
    'scoped-git-claude-copy-login-required': (
        'Windows 가명 Work에 사용할 Claude 개인 구독을 확인할 수 없습니다. 연결한 폴더에서 .\\colvia.cmd manage protected-tools-login claude-code --pseudonym 명령을 실행한 뒤 Pro 또는 Max로 로그인하세요.',
        'Colvia could not verify a personal Claude subscription for this Windows Work. In the connected folder, run .\\colvia.cmd manage protected-tools-login claude-code --pseudonym and sign in with Pro or Max.'),
    'scoped-git-claude-copy-login-expired': (
        '가명 Work의 Claude Code 전용 로그인이 만료됐습니다. 연결한 폴더에서 .\\colvia.cmd manage protected-tools-login claude-code --pseudonym 명령으로 다시 로그인하세요.',
        'Your Claude Code sign-in for pseudonymous Work expired. In the connected folder, sign in again with .\\colvia.cmd manage protected-tools-login claude-code --pseudonym.'),
    _CLAUDE_USAGE_LIMITED: (
        'Claude Code 사용량 한도에 도달했습니다. Claude에서 한도가 초기화되는 시간을 확인하고 기존 검토판과 Work 상태를 확인하세요.',
        'You reached the Claude Code usage limit. Check when your limit resets in Claude and review the existing Work and any submitted revision.'),
    'scoped-git-claude-mxc-tls-environment': (
        'SSL_CERT_FILE, SSL_CERT_DIR 또는 SSLKEYLOGFILE이 설정돼 있어 가명 Work의 보안 연결을 확인할 수 없습니다. 설정을 임의로 바꾸지 말고 네트워크 관리자에게 문의하세요.',
        'Colvia cannot verify the secure connection for pseudonymous Work while SSL_CERT_FILE, SSL_CERT_DIR or SSLKEYLOGFILE is set. Contact your network administrator before changing these settings.'),
    'scoped-git-claude-mxc-network-unproven': (
        'Claude Code에 허용할 서버 주소나 보안 연결을 확인할 수 없습니다. 네트워크 상태를 확인하세요. 방화벽과 인증서 설정은 그대로 두세요.',
        'Colvia could not verify the server address or secure connection for Claude Code. Check your network connection. Keep firewall and certificate settings unchanged.'),
    'scoped-git-claude-mxc-policy-unproven': (
        'Claude Code의 실행 환경이 가명 Work의 격리 조건을 충족하는지 확인할 수 없습니다. 권한을 늘리지 마세요. Work 기록과 Colvia 업데이트를 확인하세요.',
        'Colvia could not verify isolation for this Claude Code Work. Keep permissions unchanged. Check the Work record and look for a Colvia update.'),
    'scoped-git-claude-mxc-stream-unproven': (
        'Colvia와 Claude Code 사이의 응답을 확인할 수 없습니다. 새 Work를 시작하기 전에 기존 Work의 실행 상태와 검토판을 확인하세요.',
        'Colvia could not verify the exchange with Claude Code. Check the current Work and any review before starting a new Work.'),
    'scoped-git-claude-host-tool-unproven': (
        '가명 사본에 대한 Claude Code 도구 요청을 확인할 수 없습니다. 원본을 직접 보내지 마세요. Work 기록에서 사본 전달 및 편집 상태를 확인하세요.',
        'Colvia could not verify a Claude Code tool request for the pseudonymous copy. Do not send the original directly. Check copy delivery and edits in the Work record.'),
    MAC_CLAUDE_LOGIN_REQUIRED: (
        'Claude Code의 로그인을 확인하지 못했습니다. 에이전트에게 로그인을 확인해 달라고 요청하세요. 안내가 나오면 평소 Claude Code에서 직접 로그인하세요. 보호 Work에는 개인 구독이 필요하며 API 키는 지원하지 않습니다.',
        'Colvia could not verify the Claude Code sign-in. Ask your agent to check your usual Claude Code sign-in. Sign in yourself if prompted. Protected Work requires a personal subscription and does not support API keys.'),
    'scoped-git-claude-connection-failed': (
        'Claude Code에 연결하지 못했거나 연결이 끊겼습니다. 인터넷 연결과 Claude 서비스 상태를 확인하세요.',
        'The Claude Code connection failed or was interrupted. Check your internet connection and Claude service status.'),
    'scoped-git-claude-read-boundary-unproven': (
        'Claude Code가 승인된 범위 안에서만 파일을 읽는지 확인하지 못했습니다.',
        'Colvia could not verify that Claude Code could read files only within the approved scope.'),
    'scoped-git-codex-file-callback-unproven': (
        'Codex의 사본 도구 요청이나 응답을 확인하지 못했습니다.', 'Colvia could not verify a Codex copy tool request or response.'),
    'scoped-git-codex-unexpected-notice': (
        'Codex에서 예상하지 못한 알림을 받았습니다.', 'Colvia received an unexpected notification from Codex.'),
    'scoped-git-codex-descriptor-limit': (
        'Codex 작업 중 동시에 열 수 있는 파일 수를 초과했습니다.', 'The Codex session reached the open file limit.'),
    'scoped-git-codex-protocol-refused': (
        'Codex 응답이 보호 Work의 통신 규칙과 맞지 않았습니다.', 'The Codex response did not match the protected Work protocol.'),
    'scoped-git-codex-workspace-routing-failed': (
        'Codex가 ChatGPT 작업 공간에 연결하지 못했습니다. 인터넷 연결과 서비스 상태를 확인한 뒤 새 Work를 시작하세요.',
        'Codex could not connect to the ChatGPT workspace. Check the network connection and service status before starting a new Work.'),
    'scoped-git-codex-account-unverified': (
        'Codex가 보호 Work용 계정을 확인하지 못했습니다. 전용 Codex에서 ChatGPT 개인 구독을 확인한 뒤 새 Work를 시작하세요.',
        'Codex could not verify the account for protected Work. Check your personal ChatGPT subscription in the dedicated Codex environment before starting a new Work.'),
    'scoped-git-codex-login-required': (
        '보호 Work에는 ChatGPT 로그인이 필요합니다. API 키 대신 전용 Codex에서 ChatGPT 개인 계정으로 로그인하세요.',
        'Protected Work requires ChatGPT sign-in. Use your personal ChatGPT account in the dedicated Codex environment. API keys are unsupported.'),
    'group-worker-claude-managed-policy-unverified': (
        'Claude Code의 조직 관리 설정을 확인할 수 없어 중단했습니다. 관리자에게 보호 Work와 호환되는지 확인해 주세요.',
        'Colvia stopped because it could not verify managed Claude Code settings. Ask your administrator about protected Work compatibility.'),
    'scoped-git-claude-managed-server-unverified': (
        'Claude의 개인 구독이나 서버 관리 정책을 확인하지 못했습니다. API 키 대신 개인 계정으로 로그인했는지 확인하고, 조직 정책은 관리자에게 문의하세요.',
        'Colvia could not verify your Claude subscription or server policy. Check your personal sign-in and ask your administrator about managed settings.'),
    'scoped-git-codex-managed-policy-unsupported': (
        'Codex 관리 정책과 보호 Work의 실행 조건이 맞지 않습니다. 관리자에게 호환 여부를 확인한 뒤 다시 시작하세요.',
        'The managed Codex policy is incompatible with protected Work. Check with your administrator before restarting.'),
})


CODEX_COPY_OBSERVATIONS = {
    'scoped-git-codex-moderation-envelope': (
        'Codex의 안전 정책 알림 형식을 확인하지 못했습니다.', 'Colvia could not verify the safety notification format.'),
    'scoped-git-codex-moderation-binding': (
        '안전 정책 알림과 현재 응답이 일치하지 않습니다.', 'The safety notification did not match the current response.'),
    'scoped-git-codex-moderation-order': (
        '안전 정책 알림이 예상한 순서로 도착하지 않았습니다.', 'The safety notification arrived out of order.'),
    'scoped-git-codex-moderation-restricted': (
        '안전 정책에 따라 응답을 사용할 수 없습니다.', 'The safety policy does not allow this response.'),
    'scoped-git-codex-moderation-shape': (
        'Codex의 안전 정책 결정을 확인하지 못했습니다.', 'Colvia could not verify the safety decision.'),
    'scoped-git-codex-moderation-metadata-limit': (
        '안전 정책 알림에 검사할 수 있는 수보다 많은 항목이 있습니다.',
        'The safety notice contains more entries than Colvia can check.'),
    'scoped-git-codex-moderation-unclassified-notice': (
        'Colvia가 안전 정책 알림의 종류를 확인하지 못했습니다.',
        'Colvia could not identify the type of safety notice.'),
    'scoped-git-codex-moderation-mixed-notice': (
        '안전 정책 알림에 최종 판정과 함께 예상하지 못한 항목이 있습니다.',
        'The safety notice includes unexpected fields alongside the final decision.'),
    'scoped-git-codex-moderation-decision-format': (
        '안전 정책 알림의 최종 판정 형식을 확인하지 못했습니다.',
        'Colvia could not verify the format of the final decision in the safety notice.'),
    'scoped-git-codex-moderation-misplaced': (
        '예상하지 못한 단계에서 안전 정책 판정이 도착했습니다.',
        'The safety decision arrived at an unexpected stage.'),
    'scoped-git-codex-moderation-conflict': (
        '안전 정책 알림이 서로 일치하지 않습니다.', 'The safety notifications did not agree.'),
    'scoped-git-codex-moderation-final': (
        '최종 응답에 대한 안전 정책 승인을 확인하지 못했습니다.', 'Colvia could not verify the safety decision for the final response.'),
    'scoped-git-codex-helper-missing': (
        '필요한 Codex 보조 프로세스를 찾지 못했습니다.', 'The required Codex helper was missing.'),
    'scoped-git-codex-helper-group': (
        'Codex 보조 프로세스의 그룹을 확인하지 못했습니다.', 'Colvia could not verify the Codex helper process group.'),
    'scoped-git-codex-helper-parent': (
        'Codex 보조 프로세스를 시작한 프로그램을 확인하지 못했습니다.', 'Colvia could not verify the parent of the Codex helper.'),
    'scoped-git-codex-helper-count': (
        '예상한 수보다 많은 Codex 프로세스가 감지됐습니다.', 'Colvia detected more Codex processes than expected.'),
    'scoped-git-codex-helper-image': (
        'Codex 보조 프로그램의 실행 파일을 확인하지 못했습니다.', 'Colvia could not verify the Codex helper executable.'),
    'scoped-git-codex-helper-birth': (
        'Codex 보조 프로세스의 시작 시각을 확인하지 못했습니다.', 'Colvia could not verify the Codex helper start time.'),
    'scoped-git-codex-helper-policy': (
        'Codex 보조 프로세스의 격리 상태를 확인하지 못했습니다.', 'Colvia could not verify isolation of the Codex helper.'),
    'scoped-git-codex-helper-starting': (
        '제한 시간 안에 Codex 보조 프로세스의 시작을 확인하지 못했습니다.', 'The Codex helper did not finish verification in time.'),
    'scoped-git-codex-root-exited': (
        'Codex가 작업 도중 종료됐습니다.', 'Codex exited during the task.'),
    'scoped-git-codex-channel-close-failed': (
        'Codex 통신을 마치는 중 오류가 발생했습니다.', 'An error occurred while closing the Codex communication channel.'),
    'scoped-git-codex-result-unverified': (
        'Codex의 편집 결과를 확인하지 못했습니다.', 'Colvia could not verify the edit made by Codex.'),
    'scoped-git-codex-ca-changed': (
        '작업 도중 시스템 인증서 파일이 바뀌었습니다.', 'The system certificate file changed during the task.'),
    'scoped-git-codex-turn-failed': (
        'Codex가 작업 실패를 알렸습니다.', 'Codex reported that the turn failed.'),
    'scoped-git-codex-event-order': (
        'Codex 응답이 예상한 순서로 도착하지 않았습니다.', 'Codex responses arrived out of order.'),
    'scoped-git-codex-parallel-call': (
        'Codex가 사본 도구를 동시에 호출했습니다.', 'Codex requested concurrent copy operations.'),
    'scoped-git-codex-final-read-required': (
        'Codex가 마지막 편집 결과를 다시 읽지 않았습니다.', 'Codex did not read back the final edit.'),
    'scoped-git-codex-subscription-unsupported': (
        '현재 ChatGPT 구독으로는 가명 Work를 사용할 수 없습니다.', 'This ChatGPT plan does not support pseudonymous Work.'),
}
CODEX_MODERATION_STOP = (
    '이 Work를 다시 실행하지 마세요. Codex의 안전 정책 안내를 확인하세요.',
    'Do not rerun this Work. Review the Codex safety guidance.')
CODEX_COPY_SUBSCRIPTION = (
    '전용 Codex에서 지원되는 ChatGPT 개인 구독을 확인하세요.',
    'Check that the dedicated Codex account has a supported personal ChatGPT subscription.')
_SPECIFIC.update(CODEX_COPY_OBSERVATIONS)
_SPECIFIC['scoped-git-codex-subscription-unsupported'] = tuple(
    a + ' ' + b for a, b in zip(CODEX_COPY_OBSERVATIONS['scoped-git-codex-subscription-unsupported'],
                               CODEX_COPY_SUBSCRIPTION))


def _report_hint():
    return ui_text('\nColvia 문제로 보이면 work report-draft로 제보 초안을 만들 수 있습니다.',
                   '\nIf you suspect a Colvia issue, use work report-draft to prepare a local report.')


_STARTUP = {'scoped-git-claude-startup-unproven':'Claude Code',
            'scoped-git-codex-startup-unproven':'Codex'}


_SPECIFIC.update({
    'scoped-git-pseudonym-preview-changed': (
        '현재 사본이 승인한 미리보기와 달라 전송하지 않았습니다. 기존 기록은 그대로입니다. 새 Work에서 원본을 다시 선택하고 가림 내용을 확인하세요.',
        'The copy differs from the approved preview. Nothing was sent. Existing records are unchanged. Select the source again in a new Work and review the masks.'),
    'scoped-git-pseudonym-default-check-unproven': (
        '설치판의 기본 검사가 승인한 조건과 일치하는지 확인할 수 없습니다. 설치 상태와 Work 기록을 확인하세요.',
        'Colvia could not verify the built-in check against the approved scope. Check the installation and Work record.'),
    'scoped-git-pseudonym-check-inputs-incomplete': (
        '직접 지정한 검사에는 명령과 입력 파일이 모두 필요합니다. 두 항목을 모두 생략하면 기본 검사를 사용합니다.',
        'A custom check needs both a command and input files. Omit both to use the built-in check.'),
    'scoped-git-pseudonym-default-check-conflict': (
        '프로젝트에 기본 검사와 같은 이름의 파일이 있습니다. 기존 파일은 그대로 두고 다른 프로젝트를 선택하거나 별도 검사를 지정하세요.',
        'A project file has the same name as the built-in check. Leave it in place and choose another project or specify a custom check.'),
    'scoped-git-pseudonym-arguments': (
        '에이전트가 보낸 요청 형식이 맞지 않습니다.',
        'The agent sent an invalid request.'),
    'scoped-git-pseudonym-identity': (
        '요청한 프로젝트나 문서가 승인한 사본과 일치하지 않습니다.',
        'The project, document or copy does not match the approval.'),
    'scoped-git-pseudonym-section': (
        '요청한 구간이 승인한 사본의 범위를 벗어났습니다.',
        'The requested section is outside the approved copy.'),
    'scoped-git-pseudonym-delivery': (
        '이 요청에 사용할 사본의 전달 상태를 확인할 수 없습니다.',
        'Colvia could not verify delivery of the copy for this request.'),
    'scoped-git-pseudonym-result-early': (
        '편집이 완료되기 전에 에이전트가 결과를 요청했습니다.',
        'The agent requested the result before an edit was confirmed.'),
    'scoped-git-pseudonym-result-version': (
        '에이전트가 요청한 결과가 마지막으로 저장된 판과 다릅니다.',
        'The agent requested a different version from the last saved result.'),
    'scoped-git-pseudonym-result-check': (
        '편집 결과를 다시 읽는 데 필요한 검사를 통과하지 못했습니다. 마지막 편집 상태를 확인하세요.',
        'Colvia could not verify the request to read the result. Check the latest edit.'),
    'scoped-git-pseudonym-target': (
        '편집 사본이 마지막 확인 상태와 같은지 확인할 수 없습니다.',
        'Colvia could not match the working copy to its last verified state.'),
    'scoped-git-pseudonym-missing-version': (
        '부분 수정 요청에 기준이 되는 파일의 지문이 없습니다.',
        'The partial edit is missing the file hash it must match.'),
    'scoped-git-pseudonym-version': (
        '편집 요청의 파일 지문이 현재 사본과 다릅니다.',
        'The edit request does not match the current file hash.'),
    'scoped-git-pseudonym-overwrite': (
        '이미 편집한 결과를 통째로 덮어쓰려는 요청을 차단했습니다.',
        'Colvia blocked a request to overwrite an edited result.'),
    'scoped-git-pseudonym-anchor': (
        '부분 수정에 실패했습니다. 바꿀 문구가 한 곳에만 있는지, 결과가 비어 있지 않은지 확인하세요.',
        'The partial edit failed. Check that the passage occurs exactly once and the result is not empty.'),
    'scoped-git-pseudonym-safety': (
        '작성한 결과가 가명 사본의 보호 검사를 통과하지 못했습니다. 원본을 채팅에 붙여넣지 마세요.',
        'The result failed the privacy check. Do not paste the original into chat.'),
    'scoped-git-pseudonym-unchanged': (
        '요청한 수정 내용이 현재 사본과 같습니다.',
        'The requested edit leaves the working copy unchanged.'),
    'scoped-git-pseudonym-write': (
        '편집 결과가 요청한 내용대로 저장됐는지 확인할 수 없습니다.',
        'Colvia could not verify that the saved edit matched the request.'),
})


# Catalog checks run before the worker. A live init can follow the request.
for _suffixes, _ko, _en in (
    ('catalog-exit catalog-timeout catalog-unavailable catalog-profile',
     '실행 전에 Claude Code의 내장 플러그인 목록을 가져오지 못했습니다.',
     'Colvia could not retrieve the built-in Claude Code plugin list before starting the worker.'),
    ('catalog-limit catalog-json catalog-shape catalog-wrapped catalog-id catalog-duplicate',
     '실행 전에 Claude Code의 내장 플러그인 목록을 검증하지 못했습니다.',
     'Colvia could not validate the built-in Claude Code plugin list before starting the worker.'),
    ('init-plugins-missing init-plugins-invalid',
     'Claude Code의 시작 응답에서 플러그인 상태를 확인하지 못해 중단했습니다.',
     'Colvia stopped because the Claude Code startup response did not confirm the plugin state.'),
    ('init-skills-missing init-skills-invalid',
     'Claude Code의 시작 응답에서 스킬 상태를 확인하지 못해 중단했습니다.',
     'Colvia stopped because the Claude Code startup response did not confirm the skill state.'),
    ('init-plugins-active', 'Claude Code가 플러그인을 켠 채 시작해 중단했습니다.',
     'Colvia stopped because Claude Code started with plugins enabled.'),
    ('init-skills-active', 'Claude Code가 스킬을 켠 채 시작해 중단했습니다.',
     'Colvia stopped because Claude Code started with skills enabled.'),
    ('init-cwd', 'Claude Code가 승인된 폴더에서 시작했는지 확인하지 못해 중단했습니다.',
     'Colvia stopped because it could not verify the Claude Code working folder.'),
    ('init-tools init-permission init-mcp',
     'Claude Code가 승인된 도구와 권한만 사용하는지 확인하지 못해 중단했습니다.',
     'Colvia stopped because it could not verify the Claude Code tools and permissions.'),
):
    _register(' '.join('scoped-git-windows-claude-'+suffix for suffix in _suffixes.split()),
              _ko+' 권한은 그대로 두고 Work 기록과 Colvia 업데이트를 확인하세요.',
              _en+' Keep permissions unchanged. Check the Work record and look for a Colvia update.')


def is_mac_claude_failure(code, stopped):
    if code in _MAC_CLAUDE_FAILURES:
        return True
    if code != _CLAUDE_USAGE_LIMITED or not stopped:
        return False
    from .scoped_git_interruption import claude_failure_step

    step = stopped.get('first_failure_step')
    return type(step) is str and (step.startswith('darwin-') or claude_failure_step(step) is not None)


def specific(code, *, stopped=None):
    mac_claude = is_mac_claude_failure(code, stopped)
    if (not mac_claude and stopped and stopped.get('cleanup_failure') == 'scoped-git-session-closure-unproven'
            and stopped.get('execution_status') not in ('closed', 'not-launched')):
        return ui_text('종료 여부를 확인할 수 없습니다. 작업 사본을 보존하고 다시 실행하지 마세요.',
                       'Colvia could not verify shutdown. Keep the Work copy and do not rerun the task.')
    if code == MAC_CLAUDE_LOGIN_REQUIRED and stopped:
        if stopped.get('first_failure_step') in ('darwin-active', 'claude-startup', 'claude-goal-send',
                                                  'claude-turn', 'claude-effects', 'claude-shutdown'):
            return ui_text('Claude Code가 인증을 거절했습니다. 로그인 안내가 나오면 평소 Claude Code에서 직접 로그인하세요.',
                           'Claude Code rejected authentication. Sign in yourself in your usual Claude Code if prompted.')
        return ui_text('Claude Code의 로그인을 확인하지 못했습니다. 에이전트에게 로그인을 확인해 달라고 요청하세요. 안내가 나오면 평소 Claude Code에서 직접 로그인하세요.',
                       'Colvia could not verify the Claude Code sign-in. Ask your agent to check your usual Claude Code sign-in. Sign in yourself if prompted.')
    if code == 'scoped-git-pseudonym-copy-unproven' and stopped:
        status = stopped.get('pseudonym')
        state = status.get('copy') if isinstance(status, dict) else None
        if state == 'delivered':
            return ui_text('사본을 전달한 뒤 작업이 멈췄습니다. Work 기록에서 편집 상태를 확인하세요.',
                           'Work stopped after the copy was delivered. Check the edit status in Work.')
        if state == 'not-delivered':
            return ui_text('사본을 전달하지 못했습니다. 로컬 미리보기에서 승인 상태를 확인하세요.',
                           'The copy was not delivered. Check approval in the local preview.')
    if tool := _STARTUP.get(code):
        lines = [ui_text(f'{tool}의 시작 상태가 보호 Work의 실행 조건과 일치하지 않습니다. 최근 업데이트가 원인일 수 있습니다.',
                         f'{tool} started with settings that do not match protected Work requirements. A recent update may be the cause.')]
        # A startup error can recur during a turn. The code alone is not delivery evidence.
        if (stopped and stopped.get('action') == stopped.get('stage') == 'start'
                and stopped.get('new_review') == 'none' and stopped.get('work_copy') in ('unknown','not-edited')
                and stopped.get('project_application') in ('not-applied','check-required')
                and (stopped.get('pseudonym') or {}).get('copy') in (None,'unknown','not-delivered')):
            step = stopped.get('last_passed_step')
            before_goal = (stopped.get('execution_status') == 'not-launched' and not step
                           or tool == 'Claude Code' and stopped.get('first_failure_step') == 'darwin-active'
                           and step in (
                               'claude-startup-request-sent','claude-startup-queued',
                               'claude-startup-started','claude-provider-initialized')
                           or tool == 'Codex' and not step and stopped.get('first_failure_step') in (
                               'app-server-startup','native-startup-observation','native-startup-binding'))
            if before_goal:
                if 'pseudonym' in stopped and (stopped.get('pseudonym') or {}).get('copy') != 'not-delivered':
                    lines.append(ui_text('작업 지시를 보내기 전에 멈췄습니다.',
                                         'Colvia stopped before sending the Work instructions.'))
                else:
                    lines.append(ui_text('이번 실행에서 작업 지시나 사본을 보내지 않았습니다.',
                                         'No Work instructions or copy were sent in this run.'))
            if (stopped.get('work_state') == 'abandoned' and stopped.get('execution_status') in ('closed','not-launched')
                    and stopped.get('project_application') == 'not-applied' and 'pseudonym' not in stopped
                    and stopped.get('next_action') == 'start-new-work'):
                lines.append(ui_text('보호가 필요 없는 작업이라면 일반 Work로 새로 시작할 수 있습니다.',
                                     'If this task does not need protection, you can start a new ordinary Work.'))
        lines.append(ui_text('권한을 넓히거나 설정을 바꾸지 마세요. 보호 Work는 Colvia를 업데이트한 뒤 다시 시작하세요.',
                             'Do not grant more permissions or change settings. Update Colvia before restarting protected Work.'))
        return '\n'.join(lines) + _report_hint()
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
                   'Colvia could not confirm the result. Check the current status and operation record before retrying.') + _report_hint()
