<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-hero-dark.svg">
    <img src="assets/brand/logo-hero-light.svg" width="320" alt="Colvia — Human-led AI work">
  </picture>

**대화나 에이전트를 바꿔도 하던 일을 이어가세요.**

한국어 · [English](README.md)

[빠른 설치](#install) · [첫 작업 따라 하기](manual/ko/tutorial.md) · [전체 구조](#architecture) · [사용 설명서](manual/ko/README.md)

</div>

어제 Codex에 맡긴 일을 오늘 Claude Code에서 이어가세요. 같은 기기와 계정으로 연결한 프로젝트를 열면 예전 대화가 없어도 Colvia에 남긴 계획과 수정 이유, 수락한 판을 확인할 수 있습니다.

**어디까지 맡기고 어떤 결과를 받아들일지는 내가 결정합니다.**

민감한 문서는 이름을 가린 [가명 사본](#privacy)으로 맡기고, 결과는 실제 이름으로 되돌려 저장하세요. 지난 결정과 그 근거는 [지식 포털](#portal)에서 찾아보세요.

**복잡한 명령어를 외울 필요가 없습니다.** 프로젝트를 연결한 뒤에는 평소 쓰는 채팅에서 원하는 일을 말씀하세요.

> **Codex 앱에서**　“이번 주 고객 문의를 한 페이지로 정리해 줘. 환불 문의는 담당 부서가 다르니 표로 따로 정리해 줘.”
>
> **다음 날 터미널에서 Claude Code로**　“어제 맡긴 보고서에서 내가 확인할 부분만 보여 줘.”

- **보고서만 부탁했는데 원자료도 고쳐야 한다면?** 에이전트가 변경할 파일과 이유를 설명하고 범위를 넓혀도 될지 묻습니다.
- **같은 폴더에서 다른 파일도 바뀌었다면?** 일반 Work에서 Colvia는 승인 범위 밖의 변경을 구분할 수 있으면 제출본에서 제외합니다. [제외 목록](manual/ko/work.md#review)이 표시되면 해당 변경을 빼도 된다고 확인해야 결과를 수락할 수 있습니다. 변경을 구분하기 어렵거나 승인 범위를 넘어 파일을 옮긴 정황을 발견하면 제출을 멈춥니다. Git에서 무시하는 미추적 파일은 목록에 나타나지 않을 수 있습니다.
- **“완료했습니다”라는 답을 받았는데 합계도 맞을까요?** 제출본에는 에이전트가 보고한 검사 결과가 남습니다. 합계를 대조한 기록이 없다면 수락하기 전에 “원자료와 건수가 맞는지 확인해 줘”라고 요청하세요.
- **새 대화에서 처음부터 다시 설명해야 할까요?** 같은 프로젝트에서 새 대화를 열고 “환불 문의를 왜 따로 정리했지?”라고 물어보세요. 에이전트가 Colvia에 남은 계획과 수정 요청, 수락한 판에서 기록해 둔 이유를 찾을 수 있습니다. 에이전트의 메모리를 끄거나 지워도 이 기록은 기기에 남습니다.

평소 쓰는 에이전트 하나로도 충분합니다. 같은 기기와 사용자 계정에서 같은 프로젝트를 열면 Codex와 Claude Code를 번갈아 쓰거나 데스크톱 앱과 명령줄 도구(CLI)를 오가도 프로젝트 기록을 그대로 활용할 수 있습니다.

[대화와 에이전트 바꾸기](#switch-agents) · [작업 흐름](#core) · [가명 사본과 Git 검사](#privacy) · [지식 포털](#portal) · [긴 프로젝트 이어가기](#continuity) · [제품 원칙](#principles) · [로드맵](#roadmap) · [업데이트와 백업](#manage)

[개인정보 안내](https://colvia.github.io/downloads/privacy/#ko)

<a id="install"></a>

## 빠른 설치와 첫 연결

**1. Colvia를 설치하세요.** Codex나 Claude Code를 사용하는 계정에서 [공식 설치 페이지](https://colvia.github.io/downloads/#ko)를 열고 운영체제에 맞는 명령을 복사해 실행하세요. 아래에서 설치 명령을 바로 복사해도 됩니다. Windows에서는 시작 메뉴에서 일반 Windows PowerShell을 열고 명령을 실행하세요. 관리자 권한은 필요 없습니다. 에이전트에게 설치를 부탁해도 됩니다. Claude 같은 데스크톱 앱에서 PowerShell을 열라는 안내가 나오면, 그 명령을 일반 PowerShell에서 한 번 실행하세요. 설치와 업데이트에는 여유 공간 1GB 이상을 권장합니다.

설치와 업데이트에는 몇 분이 걸립니다. Windows에서는 5분을 넘길 수 있습니다. 새 출력이 없어도 창을 열어 두고, 선택을 묻는 안내가 나오면 응답하세요.

<details>
<summary>Mac · Apple Silicon · 터미널</summary>

```sh
(
  installer=$(/usr/bin/mktemp -t colvia-install) || exit 1
  trap '/bin/rm -f "$installer"' EXIT
  status=$(/usr/bin/curl -q -fsS --proto '=https' --tlsv1.2 --max-time 120 \
    --output "$installer" --write-out '%{http_code}' 'https://colvia.github.io/downloads/preview/macos-arm64/install.sh') || exit 1
  if [ "$status" != 200 ]; then
    printf '%s\n' "Colvia installer download failed (HTTP $status)." >&2
    exit 1
  fi
  /bin/sh "$installer"
)
```

</details>

<details>
<summary>Mac · Apple Silicon · Homebrew</summary>

Homebrew를 이미 사용한다면 위 터미널 명령 대신 아래 명령을 차례로 실행하세요. `brew install`은 설치 도우미를 추가하고, `colvia-setup`은 현재 Mac 계정에 Colvia를 설치합니다.

```sh
brew tap colvia/tap
brew install colvia/tap/colvia-setup
colvia-setup
```

`brew upgrade`와 `brew uninstall`은 설치 도우미에만 적용됩니다. [Colvia 업데이트](https://github.com/colvia/homebrew-tap#업데이트) · [Colvia 제거](https://github.com/colvia/homebrew-tap#제거)

</details>

<details>
<summary>Windows 11 · x64 · PowerShell</summary>

```powershell
powershell.exe -NoProfile -Command @'
  $url = 'https://colvia.github.io/downloads/preview/windows-x64/install.ps1'
  $installer = Invoke-WebRequest -Uri $url -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 120 -ErrorAction Stop
  if ($installer.StatusCode -ne 200) { throw 'Colvia installer download failed.' }
  $source = [System.Text.UTF8Encoding]::new($false, $true).GetString($installer.RawContentStream.ToArray()).TrimStart([char]0xFEFF)
  & ([ScriptBlock]::Create($source))
'@
```

</details>

<details>
<summary>Windows 11 · ARM64 · PowerShell</summary>

```powershell
powershell.exe -NoProfile -Command @'
  $url = 'https://colvia.github.io/downloads/preview/windows-arm64/install.ps1'
  $installer = Invoke-WebRequest -Uri $url -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 120 -ErrorAction Stop
  if ($installer.StatusCode -ne 200) { throw 'Colvia installer download failed.' }
  $source = [System.Text.UTF8Encoding]::new($false, $true).GetString($installer.RawContentStream.ToArray()).TrimStart([char]0xFEFF)
  & ([ScriptBlock]::Create($source))
'@
```

</details>

<details><summary>Windows에서 알림 등록 문구가 물음표로 보일 때</summary><p>PowerShell에 <code>Colvia notification registration confirmed.</code>가 보이면 알림 등록이 끝났습니다. 뒤따르는 한글이 <code>?</code>로 보여도 이 때문에 설치 명령을 다시 실행할 필요는 없습니다.</p></details>

**2. 작업할 폴더를 연결하세요.** Codex나 Claude Code에서 빈 폴더나 기존 프로젝트를 열고 이렇게 말씀하세요.

> 이 폴더를 Colvia에 연결해 줘.

설치할 때 **채팅에서 바로 연결하기** 설정을 권장합니다. 한 번 설정해 두면 새 폴더를 열 때마다 Colvia 설치 위치를 설명할 필요 없이 위 한 문장으로 시작할 수 있습니다. 에이전트가 Colvia를 찾지 못하면 [채팅 연결 설정과 다른 연결 방법](manual/ko/install.md#chat-setup)을 확인하세요.

Windows에서 설치할 때 채팅 연결 설정을 묻지 않았다면 PowerShell에서 다음 명령을 한 번 실행하세요. 추가할 파일을 확인한 후 등록 여부를 선택할 수 있습니다.

~~~powershell
& (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Colvia\bin\colvia-manage.exe") agent-skills offer
~~~

일반 채팅용 가명 사본은 Git 없이도 만들 수 있습니다. 가명 사본으로 보호 Work를 진행하려면 첫 커밋을 마친 Git 프로젝트가 필요합니다. [처음 연결할 때 Git을 시작](manual/ko/install.md#first-git)할 수도 있습니다. 연결 미리보기의 `보호 Work 준비`에서 사용할 도구의 `가명 사본` 행을 확인하세요. `일반 보호 Work`와 지원 조건이 다릅니다. 연결할 폴더와 추가할 파일을 확인한 뒤 승인하세요.

Colvia에서는 에이전트에게 맡긴 작업 한 건을 Work라고 부릅니다. Mac과 Windows 모두 새 파일을 만들거나 고칠 때는 일반 Work를 먼저 제안합니다. 수락 전에도 프로젝트 파일이 바뀌며 결과를 거절해도 변경이 남습니다.

[첫 보고서 만들기](manual/ko/tutorial.md) · [지원 환경과 계정 조건](manual/ko/reference.md#environments) · [설치가 중단됐을 때](manual/ko/install.md#windows-install-security)

<details>
<summary>운영체제별 작업 방식과 가명 사본 사용 조건</summary>

Colvia 실행에 필요한 Python은 설치 파일에 포함되어 있습니다. Codex와 Claude Code는 평소 쓰던 설치본을 사용합니다.

[일반 채팅용 사본](manual/ko/pseudonym-copy.md#local-copy)은 연결한 일반 폴더에서도 만들 수 있습니다. 사본을 만들고 답변을 복원할 때는 AI 로그인이 필요하지 않습니다.

| 환경 | 프로젝트 작업 | 가명 사본으로 보호 Work를 하려면 |
| --- | --- | --- |
| Apple Silicon Mac · 로컬 APFS | Codex 또는 Claude Code로 일반 Work를 진행합니다. | Claude Code 2.1.340 이상이 필요합니다. 가명 사본 검사에 쓰는 Node.js는 Colvia에 포함되어 있습니다. |
| Windows 11 x64·ARM64 · 로컬 NTFS | 일반 Work는 Codex 또는 Claude Code로 진행합니다. Git 보호 Work에는 Git과 빌드 26300 이상, Codex CLI 또는 Claude Code가 필요합니다. | 빌드 26300 이상에서 사용할 도구의 [가명 사본 준비 상태](manual/ko/pseudonym-copy.md#copy-ready)를 확인하세요. 공식 독립 설치형 Codex CLI 0.172.0 이상 또는 Windows용 네이티브 Claude Code 2.1.333 이상이 필요합니다. |

OneDrive나 iCloud로 동기화하는 폴더에서는 동작을 검증하지 않았습니다. 바탕 화면과 문서 폴더도 동기화될 수 있습니다. 처음 연결할 때는 동기화하지 않는 로컬 폴더를 권장합니다.

**Windows 설치 파일에는** 보호 실행 도구(MXC)와 Colvia 내부 검사용 Node.js도 포함되어 있습니다. 두 도구를 따로 설치할 필요가 없습니다.

**Mac에서는** Node.js를 따로 설치하거나 기존 버전을 바꿀 필요가 없습니다. Colvia는 가명 사본을 검사할 때 동봉된 Node.js를 사용합니다. 격리 기능은 macOS가 제공합니다.

Colvia가 보호 기능을 시작하기 전에 필요한 도구와 로그인 상태를 확인합니다. [가명 사본 준비 확인](manual/ko/pseudonym-copy.md#copy-ready) · [도구와 계정 조건](manual/ko/reference.md#protected-git-environments)

Windows의 빌드와 시스템 종류는 설정 → 시스템 → 정보에서 확인하세요.

</details>

<a id="core"></a>

## 사용자·에이전트·Colvia 작업 흐름

보고서 작성을 요청하면 에이전트가 참고할 자료와 만들 파일을 제안합니다. 범위가 맞으면 승인하세요. 제출한 보고서를 읽다가 환불 사유를 파악하기 어렵다면 그대로 말씀하세요.

> 환불 사유별로 몇 건인지 한눈에 보이게 표를 고쳐 줘.

수정본이 나오면 이전 판과 비교하세요. 원하는 결과가 나올 때까지 수정을 요청하고, 최종안을 확인한 뒤 수락하세요.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-work-ko-dark.png">
  <img src="manual/assets/gallery/guide-work-ko.png" width="960" alt="계획 제안, 범위 승인, 작업과 제출, 검토 후 수정 요청 또는 수락">
</picture>

| 작업 방식 | 파일이 바뀌는 시점 | 검토할 때 |
| --- | --- | --- |
| 일반 Work | 에이전트가 프로젝트에서 직접 편집합니다. 수락 전에도 파일이 바뀝니다. | 제출한 판과 현재 파일을 비교하세요. 수락은 검토 결과를 기록합니다. |
| Windows Git 보호 Work | 별도 사본에서 편집합니다. 수락한 변경만 원래 프로젝트에 반영할 수 있습니다. | 검토판과 반영 대상을 확인하세요. Git 커밋은 별도로 승인합니다. |

**제출 후 파일을 다시 저장하면 어떻게 되나요?** 일반 Work에서는 결과를 수락하기 전에 Colvia가 현재 파일을 검토판과 대조합니다. 파일이 승인 범위를 넘어 이동한 사실을 확인하면 수락을 막습니다. 다만 두 검사 사이에만 존재한 파일이 어디서 왔는지는 알 수 없습니다. 편집기가 임시 파일로 기존 파일을 교체하는 경우처럼 처음 보는 파일이 그 자리에 있으면, 본문과 기록된 실행 권한이 검토판과 일치하고 작업 기준도 다시 확인된 경우에만 수락할 수 있습니다.

Windows에서 원본을 수락 전까지 그대로 두려면 “Git 보호 Work로 진행해 줘”라고 요청하세요. Git 저장소가 없다면 초기화 여부와 첫 커밋에 포함할 파일을 따로 확인하세요. [보호 Work 준비](manual/ko/work.md#protected-git-work) · [수정 요청과 재검토](manual/ko/work.md#revise)

### Git과 Colvia에는 어떤 기록이 남나요?

재시도 횟수를 5회에서 3회로 줄인 판을 수락한 뒤, 커밋하기 전에 누군가 파일을 다시 5회로 고쳤다고 해 보세요. 지금 파일만 보면 어느 판을 수락했는지 알기 어렵습니다. [지식 포털](#portal)에서 수락한 판을 열면 당시 값이 3회였음을 확인할 수 있습니다. 수정 요청에 이유도 남겼다면 왜 바꿨는지 함께 살펴볼 수 있습니다.

Git은 커밋한 변경을 보관하고 PR은 팀의 검토 과정을 남깁니다. 판마다 커밋해도 됩니다. Colvia는 커밋 전에도 승인 범위, 제출한 판과 검사 결과, 사용자의 수락 결정을 연결해 둡니다. 작업 하나만 맡겨도 이 기록이 남습니다. 결과 수락과 Git 커밋은 각각 결정합니다. 팀에서 모든 판을 커밋하고 PR로 결정 이유까지 충분히 남긴다면 별도의 수락 기록이 덜 필요할 수 있습니다. [수락한 결과를 Git에 반영하기](manual/ko/git.md#git-integration)

**AI 세션이 끝나거나 대화의 맥락이 초기화돼도 기록은 남습니다.** Colvia는 프로젝트별 작업 상태와 승인 범위, 제출본과 검사 결과, 수락한 판을 이 기기의 SQLite 데이터베이스에 저장합니다. 수락 결정과 그 결정이 가리키는 제출본의 연결을 한 번에 저장하므로, 나중에 어떤 판을 받아들였는지 확인할 수 있습니다.

Git을 쓰지 않는 폴더에서도 별도 데이터베이스 서버 없이 사용할 수 있습니다. 새 대화에서는 Colvia에 남긴 기록을 다시 읽습니다. 이전 채팅 전체를 복원하지는 않습니다. 기록은 기기의 디스크 공간을 사용합니다. 기기에 문제가 생기거나 기기를 바꿀 때를 대비해 프로젝트 파일과 함께 [Colvia 기록도 백업하세요](manual/ko/records.md#backup). [저장 방식과 이유](manual/ko/architecture.md#why-local-records)

<a id="privacy"></a>

## 민감정보 보호와 가명 사본

<a id="원본을-채팅에-올리지-않고-제안요청서로-일하기"></a>

<a id="원본을-채팅에-올리지-않고-제안요청서-정리하기"></a>

- **이름을 가리고 질문한 뒤 답변에서 실제 이름을 되찾으세요.** 에이전트에게 채팅용 가명 사본을 만들어 달라고 하세요. Colvia 창에서 사본을 검토한 뒤 쓰던 채팅에 붙여 넣고, 답변에 가명 표시를 그대로 써 달라고 하세요. 같은 사본에서 `답변에서 이름 복원`을 눌러 답변을 붙여 넣으면 일치하는 가명 표시가 실제 이름으로 바뀝니다. 가려 둔 값은 복원되지 않습니다.
- **결과 파일까지 맡길 수 있습니다.** 에이전트는 내가 승인한 사본으로 문서를 작성합니다. 수정 전후를 비교하고, 원하는 판의 이름을 복원해 따로 저장하세요.
- **이름 뒤에 붙은 조사와 호칭을 남깁니다.** ‘한나래’를 이름으로 찾았다면 ‘한나래에게도’, ‘한나래씨가’, ‘한나래팀장님은’에서 이름만 바꿉니다. 이름을 복원할 때는 ‘기관 A는’을 ‘푸른섬상점은’으로 바꾸듯 조사도 맞춥니다.
- **애매한 표현은 직접 확인하세요.** 이름이 다른 단어의 일부일 수 있으면 원래 글이 남고 확인할 곳으로 표시될 수 있습니다. 같은 이름이 나온 위치를 골라 한꺼번에 바꾸고 한 번에 취소할 수 있습니다.

### 무엇이 필요한가요?

정해진 문구는 없습니다. 가려 달라는 요청에서 원하는 결과가 분명하지 않으면, 에이전트가 채팅에서 답변을 받을지 프로젝트에 결과 파일을 남길지 묻습니다.

원본 파일과 경로는 채팅에 넣지 마세요. 프로젝트 밖에 둔 원본을 Colvia 창에서 선택하세요. 가려 달라고 명시하지 않으면 에이전트가 계정 권한으로 원본을 직접 읽을 수 있습니다.

#### 답변만 필요해요 → 채팅에 붙여 넣기

> 이 계약서 이름 가리고 채팅에 붙여 넣을 글로 만들어 줘.

Colvia에 연결한 일반 폴더에서도 사본을 만들 수 있습니다. 사본을 만들고 답변을 복원하는 데는 Git이나 AI 로그인이 필요하지 않습니다. 확인한 사본을 복사해 원하는 채팅에 직접 붙여 넣고 질문하세요. [채팅용 사본 만들기와 복원](manual/ko/pseudonym-copy.md#local-copy)

#### 결과 파일이 필요해요 → 에이전트에게 문서 맡기기

> 민감한 계약서야. 이름 가리고 요구사항을 requirements.md로 정리해 줘.

이 경로는 보호 Work를 사용합니다. 첫 커밋을 마친 Git 프로젝트를 연결하고 지원되는 도구에 개인 구독 계정으로 로그인하세요. Apple Silicon Mac은 Claude Code를 지원합니다. Windows 11 x64·ARM64는 빌드 26300 이상에서 공식 독립 설치형 Codex CLI나 Windows용 네이티브 Claude Code를 지원합니다. 연결 미리보기에서 사용할 도구의 ‘가명 사본’ 행을 확인하세요. 사본과 작업 범위를 승인하면 에이전트가 검토판을 제출합니다. `requirements.md`에는 수락한 결과가 반영됩니다. [도구별 준비 조건과 로그인](manual/ko/pseudonym-copy.md#copy-ready)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-copy-routes-ko-dark.png">
  <img src="manual/assets/gallery/guide-copy-routes-ko.png" width="960" alt="답변이 필요하면 검토한 사본을 채팅에 붙여 넣고, 결과 파일이 필요하면 승인한 사본으로 문서 작성을 맡깁니다.">
</picture>

원본과 이름 대응표는 이 기기에 남습니다. Colvia는 검토판을 만드는 에이전트에게 승인한 사본을 전달합니다. 자동으로 가려지지 않은 이름, 내부 주소나 인증 키가 남을 수 있으니 공유하기 전에 사본을 다시 읽으세요. 채팅과 추가 질문에는 실제 이름 대신 사본에 표시된 가명을 쓰세요. [가명 사본 매뉴얼](manual/ko/pseudonym-copy.md) · [자동 가림과 직접 확인할 항목](manual/ko/pseudonym-copy.md#mask-coverage) · [원본·대응표·원복본 보관과 삭제](manual/ko/records.md#pseudonym-retention)

<a id="git에-반영하기-전-자격증명-검사--v020"></a>

### Git에 키나 토큰을 남기지 않도록 커밋 전에 검사하기

[→ 매뉴얼](manual/ko/git.md#git-credential-help) · [검사하는 파일과 자격증명](manual/ko/git.md#credential-coverage)

> 커밋하자.

수락한 결과가 여러 개라면 어떤 작업을 커밋할지 알려 주세요. Colvia는 대상 파일과 커밋 메시지를 검사합니다. `.env` 파일이나 `secrets/` 폴더 안의 파일을 추가·수정하거나, 코드에 직접 적은 API 키나 토큰으로 의심되는 값을 발견하면 커밋을 중단합니다. 의심되는 값은 숨기고 발견 위치를 알려 줍니다.

검사를 끝내지 못한 경우에도 커밋하지 않습니다. 문제를 해결한 뒤 새 미리보기에서 파일과 메시지를 확인하고 승인하세요. Colvia 밖에서 직접 실행한 Git 명령에는 이 검사가 적용되지 않습니다.

<a id="portal"></a>

## 지식 포털

**몇 달 전, 재시도 횟수를 다섯 번에서 세 번으로 줄이기로 했습니다. 그때 수락한 코드에도 세 번으로 반영됐을까요?**

Colvia는 에이전트의 메모리와 별도로 이 기기에 프로젝트 기록을 저장합니다. 메모리를 지우거나 에이전트를 바꿔도 포털에서 ‘재시도’를 검색하면 그 말을 적어 둔 계획과 수정 요청, 제출본과 수락 기록을 찾을 수 있습니다. 채팅에서만 나누고 Colvia나 검색 대상 문서에 남기지 않은 내용은 검색되지 않습니다.

> 이 프로젝트 지식 포털 열어 줘.

```mermaid
flowchart TD
    A["계획과 수정 요청"] --> P["내 기기의 지식 포털"]
    B["제출본과 수락 기록"] --> P
    C["검색에 추가한 문서와 회의록"] --> P
    P --> D["결정 이유와 수락 당시의 본문 대조"]
    D --> E["공유할 문장과 출처 선택"]
    E -->|직접 복사해 채팅에서 전송| F["다음 작업 요청"]
    F -->|새 Work로 진행| A
```

계획서의 **5회는** 처음 제안한 횟수입니다. 결정문에는 고객의 대기 시간을 줄이려고 **3회로 줄인 이유가** 남아 있습니다. 검색 결과에서 제목과 앞뒤 문장을 읽고 이후에 결정이 달라졌는지 확인하세요. 연결된 Work가 있다면 수락 당시의 코드도 열어 보세요. 수락한 코드에는 3회, 지금 파일에는 5회라고 적혀 있다면 그 뒤에 남긴 수정 요청부터 찾아보세요. 결정문만으로 구현 여부를 판단할 수는 없습니다.

**브라우저에서 직접 검색하고 읽을 때는 AI 토큰을 쓰지 않습니다.** 프로젝트 문서와 외부 회의록 폴더도 검색 범위에 추가할 수 있습니다. 필요한 문장만 출처와 함께 복사하고, 채팅에서 내용을 확인한 뒤 “이 결정과 현재 코드가 어디서 달라졌는지 찾아 줘”라고 요청하세요. 에이전트에게 포털을 열거나 분석을 부탁할 때는 토큰이 들 수 있습니다.

[→ 매뉴얼](manual/ko/knowledge-portal.md) · [두 문서로 따라 하기](manual/ko/portal-tour.md) · [수락한 판과 현재 파일 대조하기](manual/ko/knowledge-portal.md#compare-revisions)

<details>
<summary>포털에서 두 문장을 골라 채팅으로 가져오는 예시</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-portal-ko-dark.png">
  <img src="manual/assets/gallery/guide-portal-ko.png" width="960" alt="재시도 5회 제안과 3회 결정을 찾아 출처와 함께 복사하고 채팅에서 검토한 뒤 보냅니다.">
</picture>

</details>

<a id="continuity"></a>

## 긴 프로젝트 이어가기

<a id="switch-agents"></a>
<a id="대화를-바꿔도-이어가기"></a>

### 대화나 에이전트를 바꿔 이어가기

> 마지막으로 수락한 보고서와 지금 파일을 비교해 줘. 환불 문의는 왜 따로 정리했지?

Claude Code에서 맡긴 일을 Codex 앱에서 검토하거나 앱에서 수정을 요청한 뒤 CLI에서 새 판을 확인해 보세요. 연결한 프로젝트를 열고, 에이전트가 Colvia 기록 폴더에 접근할 권한을 요청하면 폴더 위치를 확인한 뒤 허용하세요. [기록을 열 수 없을 때](manual/ko/install.md#access)

에이전트는 수락한 판을 현재 파일과 비교하고, 기록에 남아 있는 결정과 이유를 찾아 줍니다. 채팅에서만 나눈 내용은 다른 에이전트에 자동으로 공유되지 않습니다. [새 대화에서 이어가기](manual/ko/work.md#resume) · [결정 이유 찾기](manual/ko/work.md#decision-history)

<a id="오늘-내가-볼-건-뭐지"></a>

### 오늘 검토할 일과 다음 작업 확인하기

> 오늘 내가 챙길 일이 뭐야?

예를 들어 보고서와 답변 초안을 함께 준비하고 있다면, 에이전트가 다음과 같이 정리해 줄 수 있습니다.

- **검토할 일** — 보고서 2판에 환불 사유별 건수를 추가했습니다. 표와 합계를 확인해 주세요.
- **수정할 일** — 자주 묻는 질문에 환불 기한을 추가해 달라는 요청이 남아 있습니다.
- **기다리는 일** — 고객 답변 초안은 보고서를 수락한 뒤 시작할 수 있습니다.

[프로젝트 현황 확인](manual/ko/work.md#project-status) · [먼저 끝내야 할 일 정하기](manual/ko/work.md#work-dependencies)

### 큰 작업을 하위 Work로 나눠 검토하기

처음부터 세부 계획을 정해 둘 필요는 없습니다. “고객 문의 대응을 개선하고 싶어. 어디서부터 시작하면 좋을까?”처럼 목표부터 이야기하세요. 에이전트와 계획을 구체화한 뒤 먼저 검토할 결과를 정하세요.

> 문의 분석과 답변 초안 작성을 나눠서 진행하자. 분석 결과부터 검토할게.

각 작업의 범위와 결과를 따로 검토하세요. 분석 결과는 수락하고 답변 초안만 다시 고쳐 달라고 할 수 있습니다.

서로 다른 파일을 다루고 한쪽이 다른 쪽의 결과를 기다릴 필요가 없다면 “문의 통계 작성과 FAQ 오탈자 수정은 동시에 진행해 줘”라고 요청해 보세요. 병렬 실행과 결과를 묶어 수락하는 기능은 환경에 따라 다릅니다.

[하위 Work 검토하기](manual/ko/work.md#child-works) · [병렬 실행과 통합 검토](manual/ko/work.md#grouped-acceptance)

<a id="알림에서-결과-열기"></a>

### 알림에서 결과 열기

자동 알림을 켜 두면 새 검토판이 준비되거나 확인이 필요할 때 Colvia가 알려 줍니다. 알림을 누르면 해당 작업의 기록이 열립니다. 결과를 확인하고 프로젝트 대화에서 수정을 요청하거나 원하는 판을 수락하세요. 알림을 놓쳤다면 채팅에서 “검토할 결과가 있어?”라고 물어보세요.

[알림 설정](manual/ko/maintenance.md#notifications) · [제출본 검토](manual/ko/work.md#review)

### 다른 사람에게 넘기기

> 팀원이 이어받을 수 있게 결정한 내용과 남은 일을 프로젝트에 정리해 줘.

폴더를 공유해도 내 계정에 저장한 기록은 팀원에게 전달되지 않습니다. 팀원이 알아야 할 결정과 그 이유, 다음 작업을 프로젝트 문서에 남기세요. [인수인계 문서 만들기](manual/ko/work.md#project-handoff)

<a id="principles"></a>

## Colvia가 지향하는 방식

**Human-led AI Work.** 사람이 목적과 범위를 정하고 AI에 실행을 맡깁니다. 결과를 수락할 때는 에이전트가 무엇을 바꿨고 어떤 검사를 했는지, 무엇이 아직 확인되지 않았는지 살펴볼 수 있어야 합니다.

Colvia로 소프트웨어를 개발할 때도 평소 쓰는 Codex나 Claude Code에 기능 구현과 테스트, 문서 작성을 맡길 수 있습니다. Colvia는 에이전트가 제출한 코드와 보고한 검사 결과를 함께 기록합니다. 나중에 에이전트를 바꿔도 어느 판을 수락했고 어떤 이유로 수정을 요청했는지 다시 확인할 수 있습니다.

**일하는 방식은 사용자와 팀이 정합니다.** 기존 프로젝트의 지침과 리뷰 절차를 그대로 활용하세요. Colvia를 쓰기 위해 새 개발 방법론을 도입하거나 정해진 양식으로 문서를 다시 작성할 필요는 없습니다. Colvia는 승인한 작업 범위와 접근 권한을 지키고, 수락하는 결과가 검토한 판과 일치하는지 확인합니다.

**평소 쓰는 도구와 함께 작업하세요.** 일반 Work에서는 에이전트가 프로젝트 파일을 직접 편집합니다. 다른 도구가 바꾼 파일도 보이면 Colvia는 구분할 수 있는 변경을 따로 보여 줍니다. [제외 목록](manual/ko/work.md#outside-changes)을 확인하고 맡긴 결과만 수락하세요. 원래 프로젝트에 반영하기 전에 별도 사본을 검토하려면 지원 환경에서 Git 보호 Work를 사용하세요.

평소처럼 원하는 일을 말하면 에이전트가 계획을 제안합니다. 복잡한 절차는 Colvia가 맡고, 범위를 넓힐지, 결과를 받아들일지는 사용자가 판단합니다. 수정 요청에 남긴 이유는 다음 작업의 근거가 됩니다. [지식 포털](#portal)에서 그 결정을 찾거나 [인수인계 문서](manual/ko/work.md#project-handoff)에 담아 동료에게 전할 수 있습니다.

<a id="앞으로-보강할-방향"></a>
<a id="roadmap"></a>

## Colvia가 가려는 방향

한 사람이 여러 도구를 오가며 프로젝트를 오래 이어갈 수 있도록 하는 것이 출발점입니다. 앞으로는 여러 에이전트와 팀이 함께 일할 때도 어떤 결과를 누가 왜 받아들였는지 확인할 수 있도록 확장하려 합니다.

- **개인과 프로젝트** — 큰 Windows 프로젝트에서 작업 시작과 제출을 더 빠르게 하고, 승인 요청의 중복을 줄이며, 결정 당시의 이유와 나중에 덧붙인 설명을 한 화면에서 구분해 보여 주려 합니다.
- **에이전트 협업** — 프로젝트의 검사 명령과 리뷰 관례를 활용해 구현·리뷰·시험·문서화 담당이 같은 판을 기준으로 작업할 수 있도록 연결하려 합니다.
- **팀과 조직** — 개인 기록은 내 기기에 두고, 공유한 결과와 검사 근거를 바탕으로 팀이 인수한 판과 승인 권한, 적용한 정책을 확인하는 방식을 검토합니다.

[전체 로드맵](ROADMAP.ko.md)에서 가명 사본과 지식 관리, Linux와 추가 에이전트 지원, 외부 도구 연동 방향을 살펴보세요. 현재 제공하는 기능은 [릴리스 노트](https://github.com/colvia/downloads/releases)에서 확인하세요.

<a id="architecture"></a>

## Colvia 전체 구조

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-architecture-ko-dark.png">
  <img src="manual/assets/gallery/guide-architecture-ko.png" width="960" alt="Colvia가 채팅과 프로젝트를 연결하고 지식 포털에서 작업 기록과 선택한 문서를 함께 검색합니다.">
</picture>

평소 쓰는 채팅에서 에이전트에게 일을 맡깁니다. Colvia는 프로젝트 폴더에 연결 정보를 두고, 승인·제출·수락 기록을 이 기기의 사용자 계정에 프로젝트별로 보관합니다. 외부 AI 서비스에 보내는 채팅과 도구 입력은 해당 서비스에서 처리합니다.

[아키텍처 상세](manual/ko/architecture.md) · [저장하는 자료](manual/ko/records.md) · [문서 색인](docs/README.md)

<a id="git-백업-폴더-이동"></a>
<a id="내-프로젝트와-기록"></a>
<a id="manage"></a>

## 설치·업데이트·백업·제거

```mermaid
flowchart TD
    I["설치"] --> C["프로젝트 연결"]
    C --> W["작업과 검토"]
    W --> U["업데이트 승인"]
    U --> W
    W --> B["기록 백업"]
    B --> R["필요할 때 복원"]
    W --> D["사용 중단"]
    D --> F["폴더 연결 해제"]
    D --> A["앱만 제거"]
    D --> X["삭제 목록 확인 후 완전 제거"]
    classDef key fill:#1F5F5B,stroke:#1F5F5B,color:#fff
    class W key
```

| 하려는 일 | 먼저 확인할 내용 |
| --- | --- |
| [업데이트](manual/ko/maintenance.md#update) | 새 버전의 변경 내용을 확인하고 승인하세요. 중단됐다면 [복구 안내](manual/ko/maintenance.md#update-recovery)를 따르세요. |
| [백업과 복원](manual/ko/records.md#backup) | Work 기록과 프로젝트 파일은 따로 백업하세요. [가명 자료의 보관 범위](manual/ko/records.md#pseudonym-retention)도 확인하세요. |
| [폴더 이동](manual/ko/records.md#move) · [연결 해제](manual/ko/maintenance.md#disconnect) | 프로젝트를 옮겨서 계속 쓸지, 이 폴더에서 Colvia 사용을 끝낼지 선택하세요. |
| [앱만 제거](manual/ko/maintenance.md#uninstall) | 다음에 다시 쓰려면 프로젝트 연결과 Work 기록을 남겨 두세요. 기본 제거 방식입니다. |
| [완전 제거](manual/ko/maintenance.md#remove-all) | 먼저 지울 목록을 확인하세요. 보관할 기록과 원복본을 따로 저장한 뒤 승인하세요. |

### Windows에서 Claude 데스크톱 앱을 쓴다면

제거하려면 먼저 “Colvia 제거 목록만 보여 줘. 아직 삭제하지 마.”라고 요청하세요. 앱만 제거하면 작업 기록이 남습니다. 완전 제거는 이 계정의 모든 프로젝트 기록과 내부 백업까지 지우며 되돌릴 수 없습니다. 필요한 자료는 먼저 Colvia 관리 폴더 밖에 저장하세요.

Claude 앱 안에서는 제거 준비 중에 멈출 수 있습니다. 시작 메뉴에서 별도로 연 일반 Windows PowerShell에서 공식 제거 안내에 따라 목록을 다시 확인하고, 승인한 범위만 제거하세요.

제거에도 5분 넘게 걸릴 수 있습니다. 도중에 멈췄다면 창과 출력을 그대로 두세요. 같은 명령을 반복하거나 폴더를 직접 지우지 말고, 작업이 시작됐는지와 복구 안내를 먼저 확인하세요. 목록이 달라지면 다시 검토하고 승인하세요.

[앱만 제거](manual/ko/maintenance.md#uninstall) · [완전 제거](manual/ko/maintenance.md#remove-all)

[문제 해결](manual/ko/reference.md#problems) · [릴리스 노트](https://github.com/colvia/downloads/releases)

## Colvia를 함께 만들어 주세요

사용하다가 다음에 무엇을 해야 할지 막힌 곳이 있었나요? [어느 단계였는지 알려 주세요](https://github.com/kyungseo/colvia/issues/new/choose). 예제와 번역을 고치거나 [첫 기여](CONTRIBUTING.ko.md)를 시작해도 좋아요. 에이전트 계정 없이 [수정한 결과를 다시 검토하고 수락하는 과정](docs/development/first-contribution.md#ko)을 직접 확인할 수 있어요. [보안 문제는 비공개로 알려 주세요](SECURITY.md).

## 프로젝트 이력

- `2026-08-10`: 저장소 생성.
- `2026-11-17`: 소스 저장소 공개 및 Preview 배포.

[문제가 생겼을 때](manual/ko/reference.md#problems) · [문의·버그 신고](CONTRIBUTING.ko.md#질문하거나-버그를-신고하려면) · [비공개 보안 제보](SECURITY.md) · [기여 안내](CONTRIBUTING.ko.md) · [Apache License 2.0](LICENSE)
