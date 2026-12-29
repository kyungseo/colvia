# 지원 환경과 참고 자료

[사용 설명서](README.md) · 한국어 · [English](../en/reference.md)

찾아볼 때 쓰는 자료입니다. 절차는 각 안내 페이지에 있습니다.

현황과 결정 이력을 채팅에서 확인하려면 [현황에서 검토할 판을 열기](work.md#project-status)나 [수정 요청의 이유 찾기](work.md#decision-history)부터 보세요. 아래 명령은 같은 기록을 직접 확인하고 싶을 때 사용합니다.

[지원 환경](#environments) · [파일과 폴더 위치](#locations) · [명령 요약](#commands) · [용어](#glossary) · [문제가 생겼을 때](#problems)

<a id="environments" name="environments"></a>

## 지원 환경

Colvia Preview는 macOS Apple Silicon과 Windows 11 x64·ARM64에서 Codex와 Claude Code의 CLI·데스크톱 앱을 대상으로 합니다.

| 항목 | Preview 지원 범위 |
| --- | --- |
| 운영체제 | macOS Apple Silicon, Windows 11 x64·ARM64 |
| 에이전트 | Codex와 Claude Code의 CLI·데스크톱 앱. Windows에서는 Windows용 앱과 CLI |
| 파일시스템 | macOS의 로컬 APFS, Windows의 로컬 NTFS |
| [병렬 Work](work.md#grouped-acceptance) | macOS의 지원 CLI에서는 조정 에이전트가 작업자를 동시에 최대 두 개 실행합니다. Windows 11(x64·ARM64)에서는 Claude 둘 또는 Claude·Codex 한 쌍을 Claude Code CLI에서 승인해 시작합니다. Codex 둘은 Colvia 콘솔에서 승인해 시작합니다. 두 환경 모두 제출본 2~8건을 묶어 수락·반영할 수 있습니다. |
| 검증하지 않은 환경 | 네트워크 공유, 동기화되는 기록 저장소, 동기화 폴더 안의 프로젝트, Windows ReFS·Dev Drive |
| 후속 후보 | Linux와 추가 에이전트. WSL은 Linux 지원을 검토할 때 함께 다룹니다. |

Colvia를 처음 설치할 때는 운영체제에 맞는 공식 설치 명령을 사용하세요. 이미 설치했다면 설치된 관리 도구에서 [업데이트를 확인하세요](maintenance.md#update). 설치나 업데이트가 멈췄다면 [업데이트와 중단 복구](maintenance.md#update-recovery)에서 현재 상태에 맞는 절차를 확인하세요. 격리 폴더의 제출본 반영을 다시 시작할 때는 준비 기록과 대상 폴더의 연결부터 확인하세요.

일반 Work에서는 사용자의 에이전트가 직접 편집하므로 수락 전에도 파일이 바뀔 수 있습니다. 앱이나 CLI가 기록 폴더의 접근을 요청하면 위치를 확인하세요.

파일 수와 변경량에 따라 기록·백업에 필요한 공간과 처리 시간이 달라집니다. 기록을 자동으로 삭제하지 않으므로 큰 파일이 있는 프로젝트에서는 저장 공간을 확인하세요. [이전 설치 파일을 안전하게 정리하는 방법](maintenance.md#update-space)

<a id="protected-git-environments" name="protected-git-environments"></a>

### 보호 Work 지원 환경

Git 보호 Work를 계획할 때는 파일당 4 MiB, 검사 입력을 포함해 총 32 MiB까지 처리할 수 있습니다. 기본 편집은 최대 8개 경로, 확장 계획은 최대 64개 경로를 변경할 수 있습니다. 이름 변경은 이전 경로와 새 경로를 각각 셉니다. 규모가 크면 필요한 검사 입력을 유지하면서 여러 Work로 나누세요. 편집 도구가 한 번에 처리할 수 있는 양은 이보다 작을 수 있습니다.

설치판의 지원표에서 사용 중인 조합을 확인하세요. 공식 CLI에 개인 구독 계정으로 로그인하세요. Claude Code로 보호 Work를 실행하려면 Claude Pro 또는 Max 개인 구독이 필요합니다. Colvia가 전용 로그인을 요청하면 해당 조합에 표시된 공식 로그인 명령을 사용하세요. 조직 관리 계정과 API 키 인증은 이 Preview의 보호 Work 지원 범위 밖입니다.

Apple Silicon Mac에서는 Codex와 Claude Code로 일반 Work를 진행할 수 있습니다. 가명 사본으로 결과 파일을 만드는 보호 Work는 Claude Code에서만 지원합니다. Mac에서 Codex를 쓴다면 [검토한 사본을 직접 붙여 넣는 방법과 주의 사항](pseudonym-copy.md#chat-file)을 확인하세요. Mac에서 두 도구 모두 일반 문서나 코드를 편집하는 Git 보호 Work는 지원하지 않습니다.

Windows에서 일반 Work를 사용할 때는 에이전트가 프로젝트 파일을 직접 편집합니다. Git 보호 Work에서는 Colvia가 별도 사본에서 에이전트를 실행하고 수락한 변경만 원래 프로젝트에 반영합니다. Git과 Windows 11 빌드 26300 이상이 필요합니다. Windows 설정 → 시스템 → 정보에서 빌드를 확인하세요. 공식 독립 설치본인 Codex 0.172.0 이상과 동반 파일 또는 Claude Code 2.1.333 이상이 필요합니다. 버전이 맞아도 [도구와 보호 검사](work.md#protected-tool-preparation)를 통과해야 합니다. 검사에서 멈추면 미리보기의 안내에 따라 해당 도구와 로그인을 확인하세요.

**Colvia와 운영체제가 제공하는 도구**

- Windows x64·ARM64 설치 파일에는 보호 실행 도구인 Microsoft Execution Containers(MXC)와 Colvia 내부 검사용 Node.js가 포함되어 있습니다. 프로젝트의 npm 검사를 실행하려면 [별도 개발 환경](work.md#protected-tool-preparation)이 필요할 수 있습니다.
- Mac에서는 macOS가 격리 기능을 제공하고 Colvia가 가명 사본 검사용 Node.js를 포함합니다.

**사용자가 준비할 도구와 로그인**

| 운영체제와 아키텍처 | 에이전트 | 미리보기에서 확인할 기능 | 사용자 준비 사항 |
| --- | --- | --- | --- |
| Windows 11 x64 | Codex CLI | Git 보호 Work | 공식 독립 설치형 Codex CLI 0.172.0 이상과 동반 파일, 전용 ChatGPT 로그인 |
| Windows 11 ARM64 | Codex CLI | Git 보호 Work | 공식 독립 설치형 Codex CLI 0.172.0 이상과 동반 파일, 전용 ChatGPT 로그인 |
| Windows 11 x64 | Codex CLI | 가명 사본. 작업을 시작하기 전에 보호 Work 미리보기에서 사용 가능 여부를 확인하세요. [지원 문서 형식](work.md#pseudonym-copy) | 공식 독립 설치형 Codex CLI 0.172.0 이상과 동반 파일, 전용 ChatGPT 로그인 |
| Windows 11 ARM64 | Codex CLI | 가명 사본. 작업을 시작하기 전에 보호 Work 미리보기에서 사용 가능 여부를 확인하세요. [지원 문서 형식](work.md#pseudonym-copy) | 공식 독립 설치형 Codex CLI 0.172.0 이상과 동반 파일, 전용 ChatGPT 로그인 |
| Windows 11 x64 | Claude Code | Git 보호 Work | Claude Code 2.1.333 이상, 전용 Claude 개인 구독 로그인 |
| Windows 11 ARM64 | Claude Code | Git 보호 Work | Claude Code 2.1.333 이상, 전용 Claude 개인 구독 로그인 |
| Windows 11 x64·ARM64 | Claude Code | [가명 사본](pseudonym-copy.md#copy-ready) · Colvia 0.7.1 | Windows용 네이티브 Claude Code 2.1.333 이상, Claude Pro 또는 Max 개인 계정으로 전용 로그인, 프록시 없이 직접 연결 |
| macOS Apple Silicon | Claude Code | 가명 사본. 작업을 시작하기 전에 보호 Work 미리보기에서 사용 가능 여부를 확인하세요. [지원 문서 형식](work.md#pseudonym-copy) | Claude Code 2.1.340 이상, Claude 개인 구독 로그인. [준비 확인](pseudonym-copy.md#copy-ready) |

준비와 복구는 [보호 Work 시작하기](work.md#protected-git-work)를 참고하세요. 계획을 승인하기 전에 필요한 파일 작업, 재제출, Prettier 재사용, Work 내부 `localhost` 연결을 쓸 수 있는지 확인하세요. Colvia가 명시적 줄바꿈을 지원한다고 표시하면 제출 파일은 계획의 `eol=lf` 또는 `eol=crlf`와 일치해야 합니다. Colvia는 검토한 바이트를 그대로 반영합니다. 다른 Git 속성으로 계획이 거절되면 안내에 표시된 속성을 확인하세요.

<a id="execution-readiness" name="execution-readiness"></a>

<a id="문서-실행-준비-상태-확인"></a>

### Colvia의 문서 작업 실행 설정 확인

여기서 확인하는 문서 실행 설정은 별도 기능의 설정입니다. 보호 Git Work와 가명 사본을 실행할 수 있는지는 보호 Work 미리보기에서 확인하세요. 설치된 실행기의 `execution readiness`로 현재 설정을 확인할 수 있습니다. 이 명령은 프로젝트 기록을 열거나 모델을 시작하지 않습니다. 필요한 파일이 바뀌었거나 없다면 표시된 상태를 확인하세요.

<a id="locations" name="locations"></a>

## 파일과 폴더 위치

<a id="기기--colvia-관리-폴더" name="기기--colvia-관리-폴더"></a>

### 이 계정의 Colvia 관리 폴더

| 운영체제 | 위치 |
| --- | --- |
| macOS | `~/Library/Application Support/Colvia` |
| Windows | `%LOCALAPPDATA%\Colvia` |

| 하위 항목 | 내용 |
| --- | --- |
| `bin/` | 실행기 `colvia`와 관리 도구 `colvia-manage`(Windows에서는 `.exe`), macOS의 알림 수신기 |
| `notification-tools/` | Windows의 알림 수신기 |
| `protected-tools/` | 자동 준비를 제공하는 경우 검증을 마친 보호 Work 전용 도구 |
| `runtime/` | 전용 Python과 Colvia 코드가 든 런타임 슬롯, 현재 선택 정보 |
| `authorities/<프로젝트 ID>/` | 프로젝트별 기록과 [사용자 전용 가명 사본 자료](records.md#pseudonym-retention) |
| `backups/` | 업데이트 전에 남기는 기록 복구본 |
| `operations/` | 설치·업데이트·연결 같은 관리 작업의 진행 기록과 제거할 때 옮겨 둔 설치 파일 |
| `trust/` | 업데이트 검증에 쓰는 신뢰 정보 |

이 폴더의 파일을 직접 고치거나 지우지 마세요. 복구가 필요하면 [업데이트와 중단 복구](maintenance.md#update-recovery)의 절차를 사용하세요. 에이전트가 기록을 읽고 쓰려면 앱이나 CLI에서 이 폴더의 접근을 허용해야 할 수 있습니다. 설치 제거를 마치고 계정 기록까지 버릴 때는 [이 계정의 연결과 기록까지 완전 제거](maintenance.md#remove-all)를 따르세요.

### 프로젝트 폴더

연결하면 프로젝트 폴더에 다음 항목이 추가됩니다. 연결 미리보기에서 같은 목록을 확인할 수 있습니다.

| 항목 | 내용 |
| --- | --- |
| `colvia` (macOS), `colvia.cmd` (Windows) | 프로젝트 실행기. 설치본의 실행기를 이 프로젝트 경로로 호출합니다. |
| `AGENTS.md`, `CLAUDE.md` | 기존 팀 규칙과 확인된 공유 안내를 보존합니다. 안내가 없으면 덧붙이고 파일이 없으면 만듭니다. |
| 연결 정보 | 일반 폴더에서는 `.colvia-link.json`, Git 저장소에서는 공통 Git 디렉터리의 `colvia/connection.json`. 같은 저장소의 worktree도 이 프로젝트 연결을 기준으로 각각 등록됩니다. |

연결 정보는 어느 프로젝트인지 알려 주는 표시일 뿐 기록 자체가 아닙니다. 이 파일을 다른 폴더에 복사해도 그 폴더가 같은 기록을 쓰게 되지는 않습니다.

<a id="commands" name="commands"></a>

## 명령 요약

평소에는 에이전트가 이 명령들을 대신 호출합니다. 직접 실행할 때는 프로젝트 폴더에서 macOS의 `./colvia`, Windows PowerShell의 `.\colvia.cmd`를 사용하세요. 각 명령의 정확한 인자는 `./colvia <명령> --help`로 확인합니다.

### 프로젝트 실행기

| 명령 | 하는 일 |
| --- | --- |
| `guide` | 짧은 시작 안내를 엽니다. 제출·수락은 `guide work`, 중단 후 복구는 `guide recovery`처럼 필요한 주제를 붙여 읽을 수 있습니다. 두 방식 모두 프로젝트 기록을 열지 않고 설치본에서 검증한 안내를 읽습니다. |
| `project status` | 현재 Work에서 내 검토와 다음 행동을 보여 줍니다. `--accepted`로 현재 수락한 제출판과 Work ID를 봅니다. 일부만 표시하면 같은 옵션으로 다음 페이지를 엽니다. |
| `ordinary list` | 현재 목록에서 보관·폐기 항목을 숨깁니다. `--list-mode current`, `archived`, `all`을 선택할 수 있습니다. `--json`으로 목록 종류를 지정하지 않으면 전체 목록을 반환합니다. |
| `ordinary lifecycle-preview` · `ordinary lifecycle-apply` | [중단·재개·폐기·대체](work.md#work-lifecycle) |
| `scoped-git view WORK_ID` | 보호 Work 또는 가명 Work를 엽니다. 선택한 보호·가명 판의 파일은 `--revision N --path PATH`로 나눠 읽을 수 있습니다. 반영 중 멈췄다면 복구 미리보기에서 파일별 상태를 확인하세요. |
| `ordinary view`, `ordinary review`, `ordinary content` | Work의 상태, 검토할 제출본, 보관된 본문을 봅니다. |
| `ordinary accepted --title "제목"` | 제목으로 현재 수락한 제출판을 엽니다. 같은 제목이 여러 건이면 표시된 Work ID로 다시 엽니다. 일반·보호 Work에서 고른 판은 `ordinary accepted WORK --revision N`으로 열고, 변경 파일은 `--path PATH`로 봅니다. 본문이 길면 같은 명령에 표시된 `--cursor`를 붙여 끝까지 읽습니다. |
| `ordinary progress` | 첫 제출 전에 진행 메모를 저장합니다. |
| `ordinary scope-preview` · `ordinary scope-apply` | [첫 제출 전 또는 수정 요청 후 파일 추가](work.md#scope-change) |
| `ordinary plan`, `plan-review`, `approve`, `start`, `submit`, `accept`, `revise`, `archive` | 계획 기록부터 범위 승인, 제출, 수락, 수정 요청, 보관까지 Work를 진행합니다. |
| <a id="decision-history-command" name="decision-history-command"></a> `ordinary history WORK` | 최근 결정부터 당시 문구와 출처를 확인합니다. 이전 기록은 `next`를 `--cursor`에 전달해 봅니다. JSON 항목을 다시 열려면 그 항목의 `open`을 커서로 쓰고 `--limit 1`을 지정하세요. [사용 예](work.md#decision-history) |
| `dependency show WORK`, `dependency history WORK` | 필요한 결과, 이 결과를 기다리는 Work, 변경 요청 이력을 조회합니다. 남은 항목은 `next`를 `--cursor`에 전달해 봅니다. [사용 예](work.md#work-dependencies) |
| `dependency preview WORK --add SOURCE`, `dependency apply` | 명시한 관계 변경을 미리 보고 기록합니다. `--remove SOURCE`로 해제하거나 두 옵션을 함께 써서 교체합니다. 적용할 때는 같은 옵션과 `--basis`, `--request`, `--recorder`, 전역 `--operation` ID를 지정합니다. |
| `candidate ranked`, `candidate priority-history`, `candidate priority-preview`, `candidate priority-set` | 열린 후보의 순위와 변경 이력을 확인합니다. [사용 예](work.md#candidate-priority) |
| `candidate list`, `candidate save`, `followup` | 다음에 할 일의 후보와 Work의 후속 선택을 보고 기록합니다. |
| `composition` | 상위 Work에 바로 아래 하위 Work를 지정합니다. |
| `worker` | 격리 폴더의 제출본을 대상 폴더에 반영합니다. |
| `delivery` | 준비된 결과의 제출을 맡기고 알림을 보냅니다. |
| `git-integration` | 수락한 결과를 별도 승인으로 Git에 반영하고, 중단된 반영을 복구합니다. |
| `backup status`, `backup export` | 기록 백업 상태를 보고 내보냅니다. |
| `execution readiness` | 문서 실행 설정을 확인합니다. 이 Preview에서 문서 실행 기능은 비활성입니다. |
| `manage` | 같은 설치본의 관리 도구를 호출합니다. |

미리보기와 승인 적용 모두 같은 파일·이유·검사를 지정합니다. 적용할 때만 확인값과 사용자 승인 문구가 필요합니다.

```text
ordinary scope-preview WORK_ID --edit table.md --create appendix.md --reason "Appendix" --check "Sources"
ordinary scope-apply WORK_ID --edit table.md --create appendix.md --reason "Appendix" --check "Sources" --receipt RECEIPT --statement "Approved"
```

첫 제출 전 메모는 `--json ordinary view WORK_ID`에서 받은 `progress_receipt`를 사용합니다. `first_project_note: true`는 이 프로젝트에 첫 메모를 저장하기 전이라는 표시입니다. 처음 저장하기 전에 [구버전 호환 조건](work.md#progress-note)을 확인하세요. 각 항목은 최대 2,048자의 한 줄입니다. 승인 경로 중 앞의 128개 파일까지 비교하며 한도 밖의 경로나 읽을 수 없는 파일은 확인 불가로 표시합니다.

```text
ordinary progress WORK_ID --receipt RECEIPT --done "…" --checked "…" --remaining "…" --next-action "…"
```

출력은 기본으로 사람이 읽는 요약이고, `--json`을 명령 그룹 앞에 붙이면 기계용 출력이 됩니다. 관련 Work나 진단에 필요한 식별자는 사람용 출력에도 나타날 수 있습니다.

### 관리 도구

`colvia-manage` 또는 프로젝트 실행기의 `manage`로 호출합니다. 미리보기 결과를 적용하는 방법은 명령에 따라 다릅니다.

**첫 연결과 복원 후 재연결**

미리보기에서는 변경할 파일 이름을 확인할 수 있습니다. 기존 안내 파일의 내용은 표시하지 않습니다. 자동화할 때는 `--json connect-preview` 또는 `--json rebind-preview`에 `--save-plan`을 붙이세요. JSON 출력을 파일로 저장해도 연결 계획으로 쓸 수 없습니다. 승인한 뒤에는 `plan_path`에 표시된 파일과 `receipt`를 사용하세요. 저장한 계획에는 기존 안내 파일의 내용이 포함될 수 있으니 채팅에 붙여 넣지 마세요.

| 명령 | 하는 일 |
| --- | --- |
| `status` | 설치한 버전과 상태를 봅니다. |
| `update-check` | 설치할 때 설정한 서명된 배포 채널의 메타데이터를 확인하고 새 버전이 있으면 현재 버전과 새 버전을 보여 줍니다. |
| `update --expected TARGET`, `update-status OPERATION_ID`, `update-resume OPERATION_ID` | 승인한 배포본을 적용하거나 지정한 중단 업데이트를 확인하고 재개합니다. 업데이트가 완료됐으면 실제 버전과 출시 변경 요약을 다시 볼 수 있습니다. |
| `update-rollback-preview`, `update-rollback` | 새 런타임을 선택하기 전에 중단된 업데이트에서 바꾼 설치 파일을 되돌립니다. 이전 버전으로 되돌리는(downgrade) 명령이 아닙니다. |
| `--finish-plain-work ordinary list`, `--finish-plain-work backup export` (프로젝트 실행기) | 직접 Git을 초기화한 원래 폴더에서 기록 조회·백업 및 기존 Work 마무리. [Git 안내](git.md#adopt-git) |
| `git-transition-preview ROOT`, `git-transition-apply`, `git-transition-cancel OPERATION`, `git-transition-resume-preview OPERATION`, `git-transition-resume OPERATION` | 쓰던 일반 폴더의 Git 전환을 미리보고 승인한 뒤 같은 ID로 재개합니다. 변경된 파일·스테이징은 재개 미리보기에서 다시 확인합니다. [Git](git.md#adopt-git) |
| `connect-preview`, `connect`, `connect-resume`, `connect-cancel` | `--json connect-preview 폴더_절대경로 --save-plan`으로 첫 연결 계획을 Colvia 전용 폴더에 저장합니다. 새 로컬 Git 저장소를 만들려면 `--init-git`을 붙이세요. 등록한 Git이 없으면 `--git-executable 절대경로`를 추가해 계정 등록도 미리 볼 수 있습니다. 승인 뒤 출력된 계획 경로(`plan_path`)와 확인값(`receipt`), 승인 문구, 실행 ID로 `connect`를 실행하세요. 시작한 연결은 `connect-resume OPERATION_ID`로 이어갑니다. 연결 파일 적용 준비 전에는 `connect-cancel OPERATION_ID`로 취소할 수 있습니다. |
| `detach-preview`, `detach` | 프로젝트 연결을 해제합니다. |
| `move-preview`, `move-apply`, `move-status`, `move-resume` | 옮긴 폴더에 기존 연결을 이어 줍니다. |
| `git-register-preview`, `git-register` | 사용할 Git 실행 파일을 등록합니다. |
| `notice-enable --mode auto`, `notice-mode`, `notice-disable`, `notice-check` | 자동 알림을 켜고, 설정을 읽고, 알림을 끄고, 수신 상태를 확인합니다. 요청할 때만 받으려면 `notice-mode requested`를 사용하세요. |
| `restore-prepare`, `restore-apply`, `rebind-preview`, `rebind` | 백업을 복원하고 복원한 기록을 폴더에 연결합니다. |
| `repair-preview`, `repair-apply` | 호환되는 이전 런타임으로 복구합니다. `--repair` 옵션으로 실행한 복구 모드에서만 사용합니다(예: `colvia-manage --repair repair-preview`). 현재 기록과 호환되는 복구 대상이 있어야 합니다. |

Colvia를 제거하려면 에이전트에게 요청하세요. 정상 설치된 0.7에서는 에이전트가 이 기기의 제거 도구를 먼저 사용합니다. 설치본을 확인할 수 없거나 다시 설치하려면 공식 설치 스크립트를 사용하세요. [기록을 보존하면서 Colvia 제거하기](maintenance.md#uninstall)

<a id="glossary" name="glossary"></a>

## 용어

| 용어 | 뜻 |
| --- | --- |
| Work(작업 단위) | 범위를 정해 맡기고 검토하는 작업 한 건. 목표, 파일 범위, 검사, 제출본, 결정이 여기에 남습니다. |
| 계획 | 에이전트가 제안한 목표·파일 범위·검사·제외 항목. 기록하면 범위에 든 기존 파일의 본문이 보관됩니다. |
| 범위 승인 | 그 계획으로 일을 맡기겠다는 사용자의 결정 |
| 제출본 | 에이전트가 검토용으로 제출한 결과. 바뀐 본문과 검사 결과를 담습니다. |
| 판 | 제출본의 순서와 구별을 나타내는 이름. 예를 들어 두 번째 제출본은 2판입니다. |
| 수락 | 읽어 본 그 제출본을 받아들이겠다는 사용자의 결정. Git 커밋이나 배포를 뜻하지 않습니다. |
| 수정 요청 | 제출본을 고쳐 달라는 결정. 같은 Work에서 이어갑니다. |
| 후보 | 나중에 할 수 있는 일로 저장해 둔 항목. 저장해도 그 일이 승인되거나 시작되지는 않습니다. |
| 후속 선택 | Work 뒤에 무엇을 할지에 대한 기록. 후보, 다른 Work, 후속 없음, 미정을 구분합니다. |
| 하위 Work | 큰 목표를 나눈 바로 아래 Work. 각 결과와 상위 결과를 따로 수락합니다. |
| 격리 폴더 | 같은 저장소에 등록한 별도 Git 작업 폴더(worktree) |
| 미리보기와 확인값 | 상태를 바꾸기 전에 보여 주는 변경 내용과, 그 내용에 묶인 값(receipt). 확인값이 맞을 때에만 적용됩니다. |
| 프로젝트 실행기 | 프로젝트 폴더의 `colvia` 또는 `colvia.cmd` |
| 관리 도구 | 설치본을 관리하는 `colvia-manage` |
| 연결 | 프로젝트 폴더를 Colvia 기록과 이어 주는 일. 해제해도 파일과 기록은 남습니다. |

<a id="problems" name="problems"></a>

## 문제가 생겼을 때

“Colvia 좀 점검해 줘”라고 요청하세요. 에이전트가 설치·연결 상태부터 확인하고, 문제에 따라 보호 Work 도구·저장 공간이나 알림 수신 상태를 살펴봅니다. “내 파일은 괜찮아?”라고 하면 해당 Work에서 원본에 반영된 내용, 다시 열 수 있는 검토판, 아직 확인이 필요한 항목과 다음 행동을 알려 줍니다.

직접 확인하려면 연결한 폴더의 실행기 뒤에 아래 명령을 붙이세요. 예를 들어 PowerShell에서는 `.\colvia.cmd --json manage status`, macOS에서는 `./colvia --json manage status`를 실행합니다.

| 확인 대상 | 명령 |
| --- | --- |
| 설치 및 계정 | `--json manage status` |
| 연결된 프로젝트 | `--json project status` |
| 보호 Work 준비 | `--json manage protected-tools-preview codex` 또는 `claude-code`. 가명일 때만 `--pseudonym`을 추가하세요. |
| 알림 수신 | `--json manage notice-check` |

점검으로 파일, 설정, 설치 상태를 바꾸거나 신고를 보내지 않습니다.

에이전트에게 제목으로 같은 Work를 다시 열어 달라고 요청하세요. Work ID가 있으면 일반 Work는 `ordinary view WORK_ID`, 보호 Work와 가명 Work는 `scoped-git view WORK_ID`를 사용하세요. 중단 직후와 다시 열었을 때 모두 Work 제목, 멈춘 단계, 이번 실행의 파일 반영 상태, 새 검토판 유무와 열 수 있는 이전 판, 다음 행동 한 가지를 확인할 수 있습니다.

일반 Work는 실제 작업 폴더에서 확인한 변경과 확인하지 못한 파일을 살펴보세요. 보호 Work는 작업 사본 편집과 원래 프로젝트 반영을 각각 확인하세요. 가명 Work는 로컬 가림을 확인하고 승인한 사본을 전달한 뒤, 결과 파일의 검토판을 확인하세요. 원복하려면 해당 파일의 판을 먼저 열고 로컬 확인 창에서 `이 문서만 저장`을 선택하세요. 이미 저장한 원복본의 상태와 새 검토판 생성 상태는 각각 확인할 수 있습니다. 확인이 필요한 상태면 같은 Work를 조회한 뒤 다시 시작할지 판단하세요. 반영 도중 멈췄다면 Work에 표시된 복구 미리보기에서 파일별 상태를 확인하세요.

문제를 제보하려면 같은 프로젝트에서 `work report-draft WORK_ID --kind ordinary --channel bug --language ko`로 초안을 미리 보세요. 보호 Work나 가명 Work는 `--kind protected`, 취약점이 의심되면 `--channel security`를 지정하세요. 입력한 Work ID는 로컬 기록 조회에 사용합니다. 초안에는 Work ID와 제목, 개인 경로, 계정 정보, 자격 증명, 프로젝트 내용이 들어가지 않습니다. 초안을 직접 읽어 본 뒤 일반 버그는 [Colvia Issues](https://github.com/kyungseo/colvia/issues), 취약점은 [비공개 보안 제보](https://github.com/kyungseo/colvia/security/advisories/new)에서 직접 제출하세요.

| 상황 | 볼 곳 |
| --- | --- |
| 실행기가 열리지 않거나 폴더·기록에 접근할 수 없음 | [접근이 막혔을 때](install.md#access) |
| 범위 밖 변경으로 제출이 거부됨 | [맡기고 검토하기](work.md#review) · [승인 범위 밖의 파일이 필요해졌을 때](work.md#scope-change) |
| 새 대화에서 이전 작업을 찾지 못함 | [새 대화나 다른 에이전트에서 이어가기](work.md#resume) |
| 설치나 업데이트가 중단됨 | [설치나 업데이트가 중단됐을 때](maintenance.md#update-recovery) |
| macOS에서 작업 폴더를 다시 확인하라는 안내 | [작업 폴더 다시 확인하기](maintenance.md#folder-confirmation) |
| 프로젝트 폴더를 옮김 | [프로젝트 폴더를 옮긴 뒤 이어가기](records.md#move) |
| 등록된 Git worktree 때문에 명령이 멈춤 | [worktree 등록 확인하기](git.md#git-worktree-registration) |
| Git 반영이 중단됨 | [중단된 Git 반영 복구하기](git.md#git-recovery) |
| 알림이 오지 않거나 결과가 열리지 않음 | [알림 설정하기](maintenance.md#notifications) |
| 여러 Work를 함께 반영하던 중 응답이 끊김 | [파일 상태별 확인과 재개](work.md#group-recovery) |
| 같은 이름의 실행 파일이 있어 연결이 멈춤 | [기존 연결과 복제한 파일 구분하기](architecture.md#connection-entry) |
| Codex가 프로젝트 안내를 읽지 못할 수 있다는 경고 | [프로젝트를 연 위치와 지침 확인하기](architecture.md#connection-entry) |
| 격리 폴더 결과의 반영이 중단됨 | [하위 Work와 격리 폴더의 결과](work.md#child-works) |

보존된 파일이나 기록을 지워서 오류를 없애려 하지 마세요. 상태를 확인할 수 없을 때는 멈추고 진단을 요청하는 것이 안전합니다.

## 이전 참조 문서에서 찾아왔다면

<a id="notifications" name="notifications"></a>

- [알림 켜기와 결과 열기](maintenance.md#notifications)

<a id="resume-details" name="resume-details"></a>

- [새 대화에서 이어가기](work.md#resume)

<a id="review-details" name="review-details"></a>

- [제출본을 검토하고 수락하기](work.md#review)

---

[사용 설명서로 돌아가기](README.md) · [아키텍처](architecture.md)
