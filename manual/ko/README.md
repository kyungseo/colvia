# Colvia 사용 설명서

한국어 · [English](../en/README.md)

[제품 소개](../../README.ko.md) · [대화와 에이전트 바꾸기](work.md#resume) · [가명 사본의 가림 대상](pseudonym-copy.md#mask-coverage) · [Git 검사 대상](git.md#credential-coverage)

<a id="가장-짧은-경로"></a>

## 처음이라면

[설치하고 폴더 연결하기](install.md) → [고객 문의 보고서 만들기](tutorial.md) → [제출본 검토하기](work.md#review)

[채팅 연결 설정과 다른 연결 방법](install.md#chat-setup)

연결한 뒤에는 명령을 외울 필요 없이 평소 쓰는 채팅에서 원하는 일을 말씀하세요.

> 이번 주 문의를 한 페이지로 정리해 줘.

에이전트가 어떤 파일을 만들고 보고서를 어떻게 확인할지 제안합니다. 계획이 맞으면 작업 범위를 승인하세요. 완성된 보고서를 읽고 수정을 요청하거나 원하는 판을 수락하세요. Colvia에서는 이렇게 맡긴 작업 한 건을 Work라고 부릅니다.

Mac과 Windows에서 새 파일을 만들거나 고칠 때는 일반 Work를 먼저 제안합니다. 수락 전에 프로젝트 파일이 바뀌고 결과를 거절해도 변경이 남습니다.

원본을 유지하려면 편집 전에 사본 작업을 요청하세요. Windows에서는 [Git 보호 Work](work.md#protected-git-work)를 요청할 수 있습니다. Apple Silicon Mac에서 보호 Work는 Claude Code의 [가명 사본](pseudonym-copy.md#copy-ready)만 지원합니다. 요청한 방식으로 작업할 수 없으면 에이전트가 멈춥니다. 다른 방식으로 진행하려면 직접 다시 선택하세요.

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| 민감한 문서에서 요구사항 추리기 | [가명 사본을 확인하고 이름 되돌리기](pseudonym-copy.md) |
| 왜 그 결정을 내렸는지 찾기 | [지식 포털에서 검색하고 근거를 채팅에 가져가기](knowledge-portal.md) |
| 수락한 변경을 Git에 기록하기 | [검사를 거쳐 커밋하기](git.md#git-integration) |

## 다시 프로젝트를 열었다면

> 하던 일 이어가자. 마지막으로 수락한 판이랑 남은 일 보여 줘.

같은 폴더에서 새 대화를 여세요. [작업 현황](work.md#project-status)에서 검토할 일을 찾고 [결정과 이유](work.md#decision-history)를 확인하세요. 팀원과 공유할 때는 [프로젝트 파일에 인계 내용 남기기](work.md#project-handoff)를 참고하세요.

처음 사용한다면 [지식 포털을 여는 방법](knowledge-portal.md#open-portal)과 [가명 사본을 사용할 수 있는 환경](pseudonym-copy.md#copy-ready)을 확인하세요.

## 문제가 생겼다면

[접근 권한](install.md#access) · [제출 중단](work.md#review) · [가명 사본 중단](pseudonym-copy.md#copy-help) · [설치·업데이트 복구](maintenance.md#update-recovery) · [백업과 복원](records.md#backup) · [상태 확인과 오류 보고서 저장](support.md)

<details>
<summary>가명 사본 편집이 멈췄을 때 확인할 화면</summary>

![Windows에서 가명 사본 전달은 완료됐고, 원래 프로젝트에는 반영되지 않았으며 새 검토판은 없습니다.](../assets/gallery/work-recovery-windows.png)

이 예제에서는 사본이 이미 전달됐습니다. 원래 프로젝트에는 반영되지 않았고 새 검토판도 없습니다. 원복본 저장 여부는 기기에서 확인해야 합니다. 이 Work는 종료됐으므로 원인을 해결한 뒤 새 Work로 시작하세요. 화면의 예시 ID 대신 내 Work의 조회 명령을 사용하세요.

</details>

## 더 알아보기

[한눈에 보기](overview.md) · [지원 환경과 명령](reference.md) · [아키텍처](architecture.md) · [여러 결과 함께 수락하기](work.md#grouped-acceptance) · [알림](maintenance.md#notifications)

[업데이트](maintenance.md#update) · [연결 해제](maintenance.md#disconnect) · [기록을 남기고 제거](maintenance.md#uninstall) · [완전 제거](maintenance.md#remove-all)

## 사용하기

| 안내 | 다루는 내용 |
| --- | --- |
| [일을 맡기고 검토하기](work.md) | 작업 시작, 범위 승인, 제출본 검토와 수락, 수정 요청, 새 대화에서 이어가기, 후속 작업, 하위 Work와 격리 폴더 |
| [Git과 함께 쓰기](git.md) | Git 등록, 수락한 결과를 Git에 반영하기, 중단된 Git 통합 복구, [기존 폴더에서 Git 시작](git.md#adopt-git) |
| [기록과 백업, 폴더 이동](records.md) | Colvia가 보관하는 내용, 백업과 복원, 폴더를 옮긴 뒤 이어가기 |
| [업데이트, 알림, 연결 해제와 제거](maintenance.md) | 업데이트와 중단 복구, 알림 설정, 프로젝트 연결 해제, 기록을 보존하는 제거와 재설치 |

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="../assets/gallery/scope-dark.png"><img src="../assets/gallery/scope-light.png" width="420" alt="사람이 범위를 승인하고 에이전트가 준비한 결과를 읽어 수락하거나 수정을 요청합니다."></picture></p>

## 상황별로 찾기

| 상황 | 볼 곳 |
| --- | --- |
| 설치한 버전을 확인하고 싶어요 | [설치한 버전 확인하기](install.md#check-installed-version) |
| 에이전트가 폴더나 기록에 접근하지 못해요 | [접근이 막혔을 때](install.md#access) |
| 첫 제출 전에 자리를 비우고 싶어요 | [중간 메모 남기기](work.md#progress-note) |
| A를 두고 B부터 하고 싶어요 | [다른 Work로 전환하거나 멈추고 다시 시작하기](work.md#work-lifecycle) |
| 첫 제출 전 또는 수정 요청 후 파일 추가 | [표 수정과 부록 생성을 한 번에 승인하기](work.md#scope-change) |
| 어제 맡긴 일을 새 대화에서 이어가고 싶어요 | [새 대화나 다른 에이전트에서 이어가기](work.md#resume) |
| 제출이 거부됐어요 | [맡기고 검토하기](work.md#review) |
| 수락한 결과를 커밋하고 싶어요 | [Git에 결과 반영하기](git.md#git-integration) |
| 프로젝트 폴더를 옮겼어요 | [프로젝트 폴더를 옮긴 뒤 이어가기](records.md#move) |
| 업데이트가 중간에 멈췄어요 | [설치나 업데이트가 중단됐을 때](maintenance.md#update-recovery) |
| 이 프로젝트에서 그만 쓰고 싶어요 | [프로젝트 연결 해제하기](maintenance.md#disconnect) |
| Colvia를 지우되 기록은 남기고 싶어요 | [기록을 보존하면서 Colvia 제거하기](maintenance.md#uninstall) |

## 이전 시험본을 쓰고 있다면

공개 전 시험본은 프로젝트 안의 `.hrn/` 폴더에 기록을 보관했습니다. 그 구성을 계속 쓰는 프로젝트를 위한 자료는 [이전 시험본 참고 자료](earlier-profile/README.md)에 따로 모았습니다. 공식 설치 페이지에서 처음 설치했다면 현재 안내를 따라가세요.

## 도움 받기

[문의·버그 신고](../../CONTRIBUTING.ko.md#질문하거나-버그를-신고하려면) · [비공개 보안 제보](../../SECURITY.md) · [기여 안내](../../CONTRIBUTING.ko.md)
