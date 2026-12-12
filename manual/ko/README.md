# Colvia 사용 설명서

한국어 · [English](../en/README.md) · [제품 소개](../../README.ko.md)

Colvia Preview 사용 안내입니다. Codex나 Claude Code에서 작업 범위를 승인하고, 결과를 검토해 수락하고, 새 대화에서 이어가는 방법을 안내합니다.

[가명 사본으로 요구사항 작성하기](pseudonym-copy.md) · [지식 포털에서 결정과 근거 찾기](knowledge-portal.md) · [화면으로 따라가기](portal-tour.md)

<details>
<summary>가명 사본 편집이 멈췄을 때 확인할 화면</summary>

![Windows에서 가명 사본 전달은 완료됐고, 원래 프로젝트에는 반영되지 않았으며 새 검토판은 없습니다.](../assets/gallery/work-recovery-windows.png)

이 예제에서는 사본이 이미 전달됐습니다. 원래 프로젝트에는 반영되지 않았고 새 검토판도 없습니다. 원복본 저장 여부는 기기에서 확인해야 합니다. 이 Work는 종료됐으므로 원인을 해결한 뒤 새 Work로 시작하세요. 화면의 예시 ID 대신 내 Work의 조회 명령을 사용하세요.

</details>

[macOS 또는 Windows x64에서 제출본 2~8건을 함께 수락·반영하기](work.md#grouped-acceptance)

## 처음이라면

- 바로 시작하려면 [설치와 프로젝트 연결](install.md)을 따라 사용할 운영체제 계정에 설치하고 프로젝트 폴더를 연결하세요.
- 누가 무엇을 결정하고 기록이 어디에 남는지 궁금하면 [Colvia 한눈에 보기](overview.md)를 보세요.
- 예제로 익히려면 [따라 하기](tutorial.md)에서 고객 문의 보고서나 팀용 할 일 웹앱을 만들며 승인·검토·수락을 해 보세요.

<p align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="../assets/gallery/overview-dark.png"><img src="../assets/gallery/overview-light.png" width="900" alt="사용할 계정에 설치한 뒤 폴더마다 연결 내용을 확인하고 승인합니다. 새 일은 작업안을 보고 범위를 승인합니다. 제출본을 검토해 수락하거나 수정을 요청합니다. 하던 일은 프로젝트 현황에서 이어갑니다."></picture><br>
<em>Colvia는 사용할 계정에 한 번 설치하고, 작업할 폴더마다 연결을 승인합니다. 연결한 뒤에는 새 일을 맡기거나 같은 폴더에서 하던 일을 이어가세요.</em>
</p>

## 다시 프로젝트를 열었다면

- 첫 제출 전에 남긴 메모가 있다면 [마지막 메모와 지금 파일을 비교](work.md#progress-note)하세요.
- “오늘 내가 챙길 일이 뭐야?”라고 물으면 [검토할 일과 수정 요청](work.md#project-status)을 구분해 볼 수 있습니다. [어떤 판을 보고 결정했는지](work.md#decision-history), [다른 작업이 무엇을 기다리는지](work.md#work-dependencies)도 확인할 수 있습니다.

## 사용하기

| 안내 | 다루는 내용 |
| --- | --- |
| [일을 맡기고 검토하기](work.md) | 작업 시작, 범위 승인, 제출본 검토와 수락, 수정 요청, 새 대화에서 이어가기, 후속 작업, 하위 Work와 격리 폴더 |
| [Git과 함께 쓰기](git.md) | Git 등록, 수락한 결과를 Git에 반영하기, 중단된 Git 통합 복구, [기존 폴더에서 Git 시작](git.md#adopt-git) |
| [기록과 백업, 폴더 이동](records.md) | Colvia가 보관하는 내용, 백업과 복원, 폴더를 옮긴 뒤 이어가기 |
| [업데이트, 알림, 연결 해제와 제거](maintenance.md) | 업데이트와 중단 복구, 알림 설정, 프로젝트 연결 해제, 기록을 보존하는 제거와 재설치 |

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="../assets/gallery/scope-dark.png"><img src="../assets/gallery/scope-light.png" width="420" alt="사람이 범위를 승인하고 에이전트가 준비한 결과를 읽어 수락하거나 수정을 요청합니다."></picture></p>

## 더 알아보기

| 안내 | 다루는 내용 |
| --- | --- |
| [아키텍처](architecture.md) | 구성요소와 계층, 호출 경로, 기록 저장 구조, Git·설치·알림의 경계 |
| [지원 환경과 참고 자료](reference.md) | 지원 환경, 파일과 폴더 위치, 명령 요약, 용어, 문제가 생겼을 때 |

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
