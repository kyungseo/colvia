# Colvia 사용 안내

한국어 · [English](../en/README.md) · [설치한 버전 확인](install.md#check-installed-version)

Colvia는 사람과 AI가 함께 일하는 로컬 워크플로 도구입니다. Codex나 Claude Code가 제안한 작업 범위를 승인하고, 결과를 검토해 받아들일지 결정합니다. Colvia는 승인 내역과 제출본을 내 기기에 보관합니다. 같은 프로젝트를 열면 새 대화나 다른 에이전트에서도 작업을 이어갈 수 있습니다.

[가명 사본으로 요구사항 작성하기](pseudonym-copy.md) · [지식 포털에서 결정과 근거 찾기](knowledge-portal.md)

1. [설치하고 폴더를 연결하세요](install.md). 빈 폴더에서 새 일을 시작하거나 기존 자료가 있는 폴더를 연결할 수 있습니다. Git을 쓰지 않아도 됩니다. 평소 쓰는 채팅에서 “이 폴더에 Colvia를 연결해 주세요.”라고 요청하세요.

   지원되는 Windows 환경에서 새 파일 작업을 맡기면 Git 연결과 보호 Work를 먼저 제안합니다. 내용을 확인하고 승인 여부를 정하세요. Git 저장소를 연결한다면 최상위 폴더에서 시작하세요. 이때 Git이 아직 등록되지 않았다면 연결 미리보기가 멈추고 먼저 등록하도록 안내합니다. [등록 내용을 확인하고 승인](git.md#git-register)한 뒤 연결 미리보기를 요청하세요.

   미리보기에서 폴더, 추가할 파일과 기록 저장 위치를 확인한 뒤 연결을 승인하세요. 빈 폴더나 기존 자료가 있는 폴더를 처음 연결할 때 Git 선택이 표시되면, 일반 폴더로 쓰거나 Git을 시작할 수 있습니다. 일반 폴더의 미완료 Work를 마치면 [기존 Work를 보존하고 Git을 연결](git.md#adopt-git)할 수 있습니다.
2. [지금 대화에서 하려던 일을 알려주세요](work.md#start). 빈 폴더라면 “회의 결과를 한 페이지로 정리하고 싶어요”처럼 한두 문장으로 시작해 보세요. 이미 작업 중인 프로젝트도 연결할 수 있습니다. 에이전트는 앞서 설명한 목적과 기존 자료를 참고해 작업안을 제안합니다. 계획에 적은 기존 파일의 본문은 계획을 기록할 때 보관합니다. 제출한 본문도 기록과 백업에 남습니다.
3. [결과를 검토하고](work.md#review) [기록한 후속 결정을 확인하세요](work.md#follow-up). 새 대화에서 같은 프로젝트를 열고, 에이전트가 연결 폴더와 기록 폴더를 읽을 수 있으면 이어갈 수 있습니다.

[다른 Work로 전환하거나 멈추고 다시 시작하기](work.md#work-lifecycle)

[표 수정과 부록 생성을 한 번에 승인하기](work.md#scope-change)

[macOS 또는 Windows x64에서 제출본 2~8건을 함께 수락·반영하기](work.md#grouped-acceptance)

## 다시 프로젝트를 열었다면

- 장기 프로젝트를 계획하는 에이전트는 먼저 `guide plan`을 읽습니다. 첫 결과가 정해지지 않았다면 계획을 가르는 질문 하나를 묻고, 답을 듣기 전까지 정하지 않은 조건은 초안에 표시합니다.
- 이어가기 요청을 받은 에이전트는 `guide work`를 읽고 프로젝트 현황에서 일반·보호 Work와 상태를 확인합니다. 수락한 결과는 선택한 판과 수락 기록을 함께 확인합니다.
- 여러 단계가 필요한 일이라면 첫 계획을 프로젝트의 기존 문서에 남겨 달라고 하세요. 목표, 끝났다고 볼 조건, 현재 단계와 첫 Work를 한곳에서 찾을 수 있게 합니다. 계획을 바꿀 때는 어떤 단계와 Work에 영향이 있는지도 함께 기록하세요.
- 새 대화에서 같은 폴더를 열고 “하던 일 이어가자”라고 하세요. 에이전트가 프로젝트 계획과 Work 기록에서 수락한 결과, 진행 중인 일과 기다리는 이유를 확인합니다.
- 다른 사람이 이어갈 때는 [프로젝트 파일에 인계를 남기세요](work.md#project-handoff). 연결을 해제한 뒤에도 결정 이유와 다음 일을 찾을 수 있게 적습니다.
- 첫 제출 전에 자리를 비울 때는 [중간 메모를 남기세요](work.md#progress-note). 돌아오면 메모와 현재 파일을 비교해 이어갈 수 있습니다.
- “오늘 내가 챙길 일이 뭐야?”라고 물으면 [검토할 일과 수정 요청](work.md#project-status)을 구분해 볼 수 있습니다. [어떤 판을 보고 결정했는지](work.md#decision-history), [다른 작업이 무엇을 기다리는지](work.md#work-dependencies)도 확인할 수 있습니다.

짧은 질문과 직접 부탁한 작은 수정은 [Work 없이 처리할 수 있는 조건](work.md#without-work)을 확인하세요. 기존 Work에 속한 수정은 해당 Work의 기록에서 이어갑니다.

설치한 뒤에는 [업데이트와 복구](maintenance.md#update), [연결 해제](maintenance.md#disconnect), [기록 보존 제거](maintenance.md#uninstall), [기록까지 완전 제거](maintenance.md#remove-all) 안내를 참고하세요.

폴더를 옮겼다면 새 작업 전에 [에이전트에게 새 위치에서 기존 기록을 이어 달라고 요청하세요](records.md#move).

사용 중인 운영체제와 에이전트의 [지원 환경과 접근 조건](reference.md#environments)을 확인하세요.

문제가 생겼다면 · [접근이 막혔을 때](install.md#access) · [설치나 업데이트가 중단됐을 때](maintenance.md#update-recovery) · [문제 상황별 안내](reference.md#problems)

더 알아보기 · [Colvia 한눈에 보기](overview.md) · [따라 하기](tutorial.md) · [Git과 함께 쓰기](git.md) · [기록과 백업](records.md) · [아키텍처](architecture.md) · [명령과 용어](reference.md)

[Colvia](../../README.md)
