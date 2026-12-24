# Your first Colvia change

[한국어](#ko) · [How to submit](../../CONTRIBUTING.md#from-a-fork-to-a-pull-request)

**Can I accidentally accept an older revision?** Try this small example from the source checkout. It uses invented content in a temporary project. No installed Colvia, model request, real document or signing key is needed. You can also help by [reporting a confusing step](https://github.com/kyungseo/colvia/issues/new/choose) without running code.

### Start in the root of your fork

Use Git and standard CPython 3.14 with the GIL enabled. The local reference and CI pin are 3.14.7. Other patch releases and Linux are unverified for this exercise. These tests use the standard library. Start in the directory containing `src` and `tests`. Only run code from a checkout you trust.

1. On macOS use the [first Work check](../../CONTRIBUTING.md#make-your-first-change), then run the revision test below. On Windows start with the [portable record check](#windows-powershell). It only checks how Colvia reads and writes record data.
2. Look for `OK` and a nonzero test count. If the test module is missing, check the working directory, Python version and path separator. If it still fails, include the test name and sanitized error in your PR.
3. In the [revision test](../../tests/test_foundation_work.py), find `test_rework_retains_old_body_and_old_receipt_is_stale`. The first submission is still readable after a revision. Its receipt no longer authorizes acceptance. Only the receipt for the new submission completes the Work. Follow `revise` and `accept` in [WorkService](../../src/colvia/work.py). This is a synthetic regression, not a claim about a real project or an installed agent.

#### macOS

```sh
PYTHONPATH=src:tests python3.14 -B -m unittest test_foundation_work.WorkTests.test_rework_retains_old_body_and_old_receipt_is_stale
```

#### Windows PowerShell

```powershell
py -3.14 -B -c "import sys, unittest; sys.path[:0] = ['src', 'tests']; unittest.main(module=None, argv=['tests', 'test_foundation_codec'])"
```

The PowerShell example assumes the Python launcher is available. Its Python body passed on macOS. The command has not been checked on Windows. The Work fixture above imports POSIX-specific code. Ask a maintainer to cover it if you only have Windows.

### Pick a starting point

| Change | Look here | Show in your PR |
| --- | --- | --- |
| Example or translation | [English](../../manual/en/README.md) / [Korean](../../manual/ko/README.md) | Check rendering, links and meaning. Ask for help with the other language. |
| Screen or notice | [Display language](../../src/colvia/ui_language.py) | Check both languages and that user text stays intact. |
| Pseudonymous copy | [Preview](../../src/colvia/pseudonym_review_session.py) | Use fake values. Check cancel, approval and what stays masked after restoration. |
| Knowledge portal | [Search](../../src/colvia/knowledge.py) and [portal](../../src/colvia/knowledge_portal.py) | Show an allowed result and an excluded document. |
| Work or records | [Work](../../src/colvia/work.py) and [codec](../../src/colvia/codec.py) | Include success, refusal and any interruption or recovery you tested. |

The [PR check](../../.github/workflows/contributor-check.yml) targets source, test and workflow changes. It covers records and four Work cases on macOS. Report other checks separately. Maintainers handle [additional regression and device coverage](../MAINTAINING.md#validation-frequency-and-native-timeouts), including shipped guides, installers and updates.

<a id="ko"></a>

## Colvia 첫 기여

[PR 보내는 방법](../../CONTRIBUTING.ko.md#첫-pr-보내기)

**수정 전 결과를 실수로 수락할 수 있을까요?** 소스에 들어 있는 합성 예제로 확인할 수 있어요. 임시 프로젝트와 가상 문서를 쓰므로 Colvia 설치, 모델 호출, 실제 업무 자료나 서명 키는 필요하지 않아요. 코드를 실행하지 않고 [헷갈린 단계만 알려 주셔도](https://github.com/kyungseo/colvia/issues/new/choose) 도움이 됩니다.

### 내 Fork에서 시작하기

Git과 GIL을 사용하는 표준 CPython 3.14를 준비하세요. 로컬 검사와 CI 기준은 3.14.7이며 다른 패치 버전과 Linux에서는 이 예제를 확인하지 않았어요. 예제는 표준 라이브러리만 사용합니다. 신뢰할 수 있는 소스를 복제한 뒤 `src`와 `tests`가 보이는 폴더에서 시작하세요.

1. Mac에서는 [첫 Work 검사](../../CONTRIBUTING.ko.md#첫-변경과-검사) 후 위의 [macOS 명령](#macos)을 실행하세요. Windows에서는 [PowerShell 명령](#windows-powershell)으로 기록을 읽고 쓰는 기본 검사부터 해 보세요. 이 명령에는 Python 실행기 `py`가 필요해요. Python 코드는 Mac에서 통과했고 Windows에서의 명령 실행은 아직 확인하지 않았어요. 수정판 예제는 POSIX 전용 코드에 의존하므로 Windows만 있다면 유지보수자에게 검사를 요청하세요.
2. 검사 건수가 1건 이상이고 마지막에 `OK`가 나오면 됩니다. 모듈을 찾지 못하면 현재 폴더와 Python 버전, 경로 구분자를 확인하세요. 계속 실패하면 검사 이름과 민감한 정보를 뺀 오류를 PR에 남겨 주세요.
3. [수정판 검사](../../tests/test_foundation_work.py)에서 `test_rework_retains_old_body_and_old_receipt_is_stale`을 찾아보세요. 두 번째 결과를 제출한 뒤 첫 번째 결과는 읽을 수 있지만 그때의 확인 정보로 수락하면 거절됩니다. 새 결과를 골라 수락해야 Work가 완료돼요. [WorkService](../../src/colvia/work.py)의 `revise`와 `accept`에서 동작을 따라갈 수 있습니다. 이 예제는 합성 검사이며 실제 설치판이나 프로젝트 이력을 보여주지는 않아요.

### 무엇을 확인하면 될까요?

| 변경 | 첫 번째로 볼 곳 | PR에 남길 내용 |
| --- | --- | --- |
| 예제·번역 | [한국어](../../manual/ko/README.md) / [영어](../../manual/en/README.md) | 화면 표시, 링크, 의미를 확인해 주세요. 다른 언어는 도움을 요청해도 됩니다. |
| 화면·알림 | [표시 언어](../../src/colvia/ui_language.py) | 한·영 전환과 사용자 원문 보존 |
| 가명 사본 | [미리보기](../../src/colvia/pseudonym_review_session.py) | 가상 자료로 취소, 승인, 원복 후 가림 유지 확인 |
| 지식 포털 | [검색](../../src/colvia/knowledge.py)과 [포털](../../src/colvia/knowledge_portal.py) | 찾아야 하는 문서와 검색에서 제외한 문서 |
| Work·기록 | [Work](../../src/colvia/work.py)와 [기록 변환](../../src/colvia/codec.py) | 성공·거절과 직접 확인한 중단·복구 결과 |

[PR 검사](../../.github/workflows/contributor-check.yml)는 소스·테스트와 해당 워크플로 변경에 대해 Mac에서 기록과 Work 네 사례를 확인합니다. 그 외에 확인한 내용은 따로 적어 주세요. 설치 안내, 설치판·업데이트 등 [추가 회귀와 기기 검증](../MAINTAINING.md#validation-frequency-and-native-timeouts)은 유지보수자가 맡습니다.
