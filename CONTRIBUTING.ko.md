# Colvia에 기여하기

한국어 · [English](CONTRIBUTING.md) · [Colvia 소개](README.ko.md)

처음이라면 [첫 PR 보내기](#첫-pr-보내기)부터 읽어 보세요. 도구는 자유롭게 선택할 수 있어요. 한 언어만 고쳐도 되고, 실행하지 못한 검사는 PR에 적어 주세요. 내부 작업 기록과 독립 검토, 남은 번역과 배포 검사는 유지보수자가 맡아요. 내 Fork에서 커밋하거나 푸시하고 PR을 제안할 때 Colvia 프로젝트 책임자(Owner)의 별도 승인은 필요 없어요. 2단계에 나오는 변경은 구현 전에 먼저 상의해 주세요.

<a id="버그를-발견했다면" name="버그를-발견했다면"></a>

## 질문하거나 버그를 신고하려면

질문과 버그 신고는 [Colvia Issues](https://github.com/kyungseo/colvia/issues)에 남겨 주세요. 어떤 환경에서 무슨 일이 있었는지 알려 주세요. 운영체제, 사용한 버전이나 배포 파일 이름, 기대한 결과와 실제 결과를 적으면 됩니다. 빈 프로젝트에서 같은 문제를 재현하는 방법이 있다면 함께 적어 주세요. 계정 정보나 개인 경로, 실제 프로젝트 파일은 제외해 주세요.

## 변경을 제안하려면

오타나 이해하기 어려운 예제를 고쳤다면 `main`을 대상으로 풀 리퀘스트(PR)를 열어 주세요. 버그 수정도 같은 방식으로 제안할 수 있습니다. 무엇을 바꿨고 어떻게 확인했는지 짧게 적어 주세요. 큰 기능을 추가하거나 에이전트의 권한이나 작업 기록 형식을 바꾸고 싶다면 구현 전에 유지보수자와 먼저 상의해 주세요.

## 보안 문제를 발견했다면

[비공개 취약점 제보 안내](SECURITY.md#ko)에 따라 제보해 주세요.

## 기여물의 라이선스

Colvia가 작성한 코드와 문서에는 [Apache License 2.0](LICENSE)이 적용됩니다. 프로젝트에 포함할 목적으로 제출한 기여물에는 별도로 명시하지 않는 한 라이선스 제5조가 적용됩니다. 제3자 구성요소는 각자의 라이선스를 따릅니다.

## 첫 변경과 검사

사용 흐름은 [Colvia Preview 안내](manual/ko/README.md)에서 확인하세요.

일반 Work를 바꿨다면 가능한 환경에서 아래 예를 따라 해 보세요. 실행하지 못한 항목과 이유는 PR에 적어 주세요. 저장소 루트에서 GIL을 사용하는 CPython 3.14와 POSIX 셸로 다음 검사를 실행하세요. 로컬에서 확인한 버전과 CI 기준은 3.14.7입니다. 결과가 다르면 패치 버전도 알려 주세요. 설치본의 Python은 Colvia가 별도로 준비합니다.

```sh
PYTHONPATH=src:tests python3.14 -B -m unittest test_foundation_work.WorkTests.test_one_approval_submission_prepares_review_and_one_acceptance
```

`OK`가 나오면 범위 승인, 검토용 제출, 특정 결과 수락 검사를 통과한 거예요. Windows에서는 [기록 검사](docs/development/first-contribution.md#windows-powershell)부터 해 보세요.

문서 변경은 링크와 안내의 적용 대상을 확인하세요. 저장소·패키징·플랫폼 변경은 [유지보수 안내](docs/MAINTAINING.md#evidence-reuse-and-selection)와 [검증 근거](docs/development/product-evidence-and-followups.md#record-foundation-verification)에서 관련 검사를 고르세요. PR에는 사용한 명령, 환경, 결과를 적어 주세요.

## 첫 PR 보내기

한글이나 영어 어느 한쪽의 문장 하나만 고쳐도 좋아요. 다른 언어는 유지보수자가 함께 맞출 수 있습니다. 아래의 첫 검사에는 유료 에이전트 계정이나 서명 키, 배포 장비가 필요하지 않습니다. [행동 강령](CODE_OF_CONDUCT.md#ko)도 읽어 주세요.

1. 작은 수정은 GitHub에서 저장소를 Fork하고 내 저장소를 복제하세요. 최신 `main`에서 `git switch -c fix/clearer-example`으로 작업 브랜치를 만드세요.
2. 큰 제안은 [Issue에서 먼저 상의하세요](https://github.com/kyungseo/colvia/issues/new/choose). 승인 조건, 파일·통신 권한, 인증정보, 원본·원복본, 포털 검색 범위, 기록 형식, 업데이트·서명에 영향을 주는 변경도 먼저 동작을 합의해 주세요. [취약점은 비공개로 알려 주세요](SECURITY.md).
3. [소스 위치와 검사 예제](docs/development/first-contribution.md#ko)를 보고 한 가지 변경에 집중하세요. 버그라면 가상의 자료로 재현한 수정 전후 결과를 보여 주세요.
4. 의도한 파일만 커밋하고 내 Fork의 작업 브랜치로 푸시하세요. GitHub에서 `kyungseo/colvia:main`을 대상으로 PR을 열어 관련 Issue, 검사 명령과 결과, 확인하지 못한 환경을 적어 주세요. 조언이 필요하면 초안 PR로 시작해도 됩니다.
5. 검토 의견은 같은 브랜치에서 반영하세요. 남은 기기·보호·출시 검사는 유지보수자가 조율합니다. 병합, 배포, 저장소 권한 부여는 각각 따로 결정합니다.

### 권리와 기여자 표기, AI 활용

회사 업무로 작성한 자료를 포함해 제출 권한이 있는 내용만 보내 주세요. 다른 자료를 사용했다면 출처, 라이선스와 필요한 고지를 밝혀 주세요. 권리가 불분명하면 먼저 권리자와 비공개로 확인하세요. 별도로 명시하지 않는 한 제출한 기여물에는 [라이선스](LICENSE) 제5조가 적용되며, 별도 계약이 있으면 그 계약을 존중합니다. PR 확인란에서 저작권 양도나 별도 계약, `Signed-off-by` 표기를 요구하지 않습니다.

AI 도구 사용은 선택 사항입니다. AI의 도움을 받은 부분을 밝히고 제출자가 내용과 제출 권한을 직접 확인한 뒤 출처와 검사 방법을 설명해 주세요. 채팅 원문·실제 문서·대응표·인증정보는 올리지 마세요.

원래 Git 작성자를 보존하세요. 실제 공동 작성자는 동의한 이름과 이메일로 `Co-authored-by`에 표기합니다. GitHub의 비공개용 이메일도 쓸 수 있습니다. 테스트·번역·검토에 대한 릴리스 노트 표기를 원하면 공개할 이름을 알려 주세요. 번역이 다르게 읽힐 때 라이선스 조건은 [원문](LICENSE), 유지보수 판단은 [개발 절차](docs/development/WORKFLOW.md)를 확인해 주세요.

---

## 유지보수자 안내

여기부터는 공식 저장소 운영과 배포를 맡은 분을 위한 내용입니다. 외부 기여자는 위의 안내만 읽어도 됩니다.

## 저장소 운영 원칙 초안

변경은 작업별 브랜치에서 준비하고 `main`으로 PR을 엽니다. 각 커밋에 별도로 검토한 결과가 담겨 있다면 병합할 때 그 이력을 보존합니다. 공유 브랜치의 삭제와 강제 푸시를 막고, 실제로 운영하는 검사를 병합 조건으로 두는 방향을 제안합니다. 배포한 태그는 유지하고 수정판에는 새 버전을 부여합니다. 변경을 병합할지와 새 버전을 배포할지는 따로 결정합니다.

공식 저장소의 유지보수나 통합을 맡았다면 [개발 절차(영문)](docs/development/WORKFLOW.md)와 [개발 문서 목록](docs/development/README.md)에서 시작하세요. 기존 결정과 개발 규칙의 적용 시점은 [영문 기여 안내의 개발 절차](CONTRIBUTING.md#source-development-workflow)에서 확인할 수 있습니다.

새 개발 문서를 쓸 때는 [문서별 언어 기준(영문)](docs/development/document-ownership.md#document-language)을 확인하세요. 사용자 안내를 고칠 때는 [한·영 사용자 문서 작성 기준(영문)](docs/development/user-documentation.md)을 따르세요.

소스 체크아웃에서 설치 흐름을 검사할 때는 [설치용 소스 준비](CONTRIBUTING.md#preparing-source-for-lifecycle-checks)를 먼저 확인하세요. 공개 README와 설치본 README는 각각 원본이 있습니다. Colvia Preview 배포본을 준비할 때는 안내의 링크와 Git 등록·폴더 이동 예를 실제 ZIP과 관리자 명령에 대조하세요.

### Colvia Preview 배포본 준비

[`foundation_bundle.assemble`](distribution/foundation_bundle.py)는 플랫폼별 실행환경, 검증 라이브러리, 네이티브 실행기, 배포 채널, 신뢰 루트와 고지를 고정한 입력으로 서명 전 압축 파일을 조립합니다. 같은 파일에 있는 `guide_sources`가 진입 페이지와 한·영 안내를 설치본 경로에 배치하며, Work 어댑터도 ZIP에 들어갑니다. 배포 전에 그 ZIP에서 링크가 열리는지, Git 등록과 폴더 이동 예가 동봉한 관리자에서 맞는지 확인하세요. 자세한 절차와 확인 범위는 [조립 절차](docs/development/record-foundation/runtime-and-extension.md#supply-candidate-and-vm-reuse)와 [검증 근거](docs/development/product-evidence-and-followups.md#record-foundation-verification)에 있습니다. 저장소를 복제한 상태에서 바로 동일한 ZIP을 재현하는 경로는 확인할 항목입니다.
