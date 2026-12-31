"""Build a local support draft from the verified Work view's public-safe facts."""

import re

from .codex_copy_diagnostics import MODERATION_FAILURES
from .failure_guidance import CODEX_COPY_OBSERVATIONS, CODEX_COPY_SUBSCRIPTION, CODEX_MODERATION_STOP

_ISSUES = "https://github.com/kyungseo/colvia/issues"
_SECURITY = "https://github.com/kyungseo/colvia/security/advisories/new"
_UNKNOWN = "unknown"

_STATES = {
    "ordinary": frozenset(("planned", "approved", "active", "paused", "review", "completed", "discarded")),
    "protected": frozenset(("plan", "approval", "start", "session", "submission", "acceptance",
                            "abandoned", "effect", "released", "revision")),
}
# These actions are safe only for their recorded operation, not for
# arbitrary Work states that happen to contain a matching display string.
_CODEX_ACTIONS = {
    "prepare-codex-search": ("protected-tool-codex-rg-verification-required", ("approval", "revision"), ("start",)),
    "check-codex-and-start": ("scoped-git-codex-runtime-changed", ("approval", "revision"), ("start",)),
    "check-records-and-submit": ("scoped-git-codex-runtime-changed", ("session",), ("seal", "submit")),
}
_FIELDS = {
    "stage": frozenset(("start", "edit", "seal", "submit", "apply", "accept")),
    "project_application": frozenset(("not-applied", "applied", "partial", "check-required")),
    "work_copy": frozenset(("edited", "not-edited")),
    "file_status": frozenset(("outside-scope-change", "changes-observed", "changed-since-review",
                              "check-required")),
    "comparison_basis": frozenset(("at-failed-submission", "current-approved-scope")),
    "new_review": frozenset(("available", "none")),
    "execution_status": frozenset(("closed", "not-launched")),
    "next_action": frozenset(("check-work-status", "start-new-work", "resolve-start", "inspect-application",
                              "open-review", "check-local-mask", "compare-and-resubmit", "attribute-changes",
                              *_CODEX_ACTIONS)),
}
_FAILURE_STEPS = frozenset((
    "turn-moderation-conflict", "turn-moderation-decision-shape", "turn-moderation-display",
    "turn-moderation-restricted", "turn-moderation-turn-binding", "notification-thread",
    "app-server-startup", "native-startup-observation", "native-startup-binding",
    "native-startup-host-live", "native-startup-host-policy", "native-startup-job-members",
    "dynamic-tool-notification", "edit-notification-prerequisite", "edit-notification-tool",
    "edit-notification-id", "edit-notification-arguments", "edit-notification-start-binding",
    "edit-notification-arguments-fields", "edit-notification-arguments-file-id",
    "edit-notification-arguments-digest", "edit-notification-arguments-replacement",
    "edit-notification-arguments-anchor", "edit-arguments-fields", "edit-arguments-file-id",
    "edit-arguments-digest", "edit-arguments-replacement", "edit-arguments-anchor",
    "edit-notification-completion-binding", "edit-notification-completion-result",
))
_PUBLIC_FIELDS = ("work_state", "stage", "project_application", "work_copy", "file_status",
                  "comparison_basis", "new_review", "earlier_review", "execution_status",
                  "first_failure", "first_failure_step", "next_action")

_ACTIONS = {
    "ko": {
        "prepare-codex-search": "보호 도구 미리보기에서 Codex 검색 도구(rg) 다운로드를 검토하고 준비를 승인한 뒤 같은 Work를 시작하세요.",
        "check-codex-and-start": "보호 도구 미리보기에서 공식 Codex와 동반 파일을 확인한 뒤 같은 Work를 시작하세요.",
        "check-records-and-submit": "편집을 다시 실행하지 마세요. 같은 Work에서 종료 기록과 검사 도구를 확인한 뒤 제출하세요.",
        "check-work-status": "기존 Work 조회에서 현재 상태를 확인해 주세요.",
        "start-new-work": "오류 원인을 확인한 뒤 새 Work로 다시 시작해 주세요.",
        "resolve-start": "종료 근거를 확인한 기존 시작 예약을 정리해 주세요.",
        "inspect-application": "기존 복구 조회에서 파일별 반영 상태를 확인해 주세요.",
        "open-review": "기존 Work 조회에서 검토판을 열어 주세요.",
        "check-local-mask": "사용자 전용 로컬 가림 확인 창을 열어 주세요.",
        "compare-and-resubmit": "검토판과 현재 파일의 차이를 확인하세요. 바뀐 내용을 반영하려면 기존 검토판에 수정 요청을 기록한 뒤 다시 제출해 주세요.",
        "attribute-changes": "승인 범위 밖에서 어떤 파일이 왜 바뀌었는지 확인해 주세요.",
    },
    "en": {
        "prepare-codex-search": "Review the Codex search tool (rg) download in the protected tools preview. Approve setup before starting the same Work.",
        "check-codex-and-start": "Check the official Codex installation and its companion files in the protected tools preview before starting the same Work.",
        "check-records-and-submit": "Do not rerun the edit. Check the closed run and checker, then submit the same Work.",
        "check-work-status": "Check the current state in the existing Work view.",
        "start-new-work": "Check the cause before starting a new Work.",
        "resolve-start": "Use the existing recovery action for the start whose closure was confirmed.",
        "inspect-application": "Open the existing recovery view to check each file.",
        "open-review": "Open the review in the existing Work view.",
        "check-local-mask": "Open the private local masking window.",
        "compare-and-resubmit": "Compare the review with the current files, then record a revision request on that review before resubmitting the changes.",
        "attribute-changes": "Check which files changed outside the approved scope and why.",
    },
}
_LOCAL_LABELS = {
    "ko": {
        "project_application": ("원본 반영", {"not-applied":"미반영", "applied":"반영 완료",
                                            "partial":"일부 반영", "check-required":"확인 필요"}),
        "work_copy": ("작업 사본 편집", {"edited":"확인됨", "not-edited":"없음"}),
        "file_status": ("실제 작업 폴더", {"outside-scope-change":"제출 때 범위 밖 변경 확인",
                                           "changes-observed":"제출 때 파일 변경 확인",
                                           "changed-since-review":"검토판 이후 승인 범위의 변경 확인",
                                           "check-required":"현재 상태 확인 필요"}),
        "new_review": ("이번 실행의 새 검토판", {"available":"있음", "none":"없음"}),
        "earlier_review": ("앞서 만든 검토판", {"available":"있음", "none":"없음"}),
        "execution_status": ("실행", {"closed":"종료 확인", "not-launched":"시작되지 않음"}),
    },
    "en": {
        "project_application": ("Applied to the project", {"not-applied":"No", "applied":"Complete",
                                                         "partial":"Partial", "check-required":"Check required"}),
        "work_copy": ("Work copy edits", {"edited":"Confirmed", "not-edited":"None"}),
        "file_status": ("Project files", {"outside-scope-change":"Out-of-scope changes observed at submission",
                                         "changes-observed":"File changes observed at submission",
                                         "changed-since-review":"Approved files changed since review",
                                         "check-required":"Check the current files"}),
        "new_review": ("New review", {"available":"Available", "none":"None"}),
        "earlier_review": ("Earlier review", {"available":"Available", "none":"None"}),
        "execution_status": ("Execution", {"closed":"Closure confirmed", "not-launched":"Did not start"}),
    },
}


# Explain what the record establishes. A first error does not identify
# the underlying cause, and cleanup output must not replace the first error.
_OBSERVATIONS = {
    **CODEX_COPY_OBSERVATIONS,
    "scoped-git-codex-file-callback-unproven": (
        "Codex의 사본 도구 요청이나 응답을 확인하지 못했습니다.", "Colvia could not verify a Codex copy tool request or response."),
    "scoped-git-codex-unexpected-notice": (
        "Codex에서 예상하지 못한 알림을 받았습니다.", "Colvia received an unexpected notification from Codex."),
    "scoped-git-codex-descriptor-limit": (
        "Codex 작업 중 동시에 열 수 있는 파일 수를 초과했습니다.", "The Codex session reached the open file limit."),
    "scoped-git-codex-protocol-refused": (
        "Codex 응답이 보호 Work의 통신 규칙과 맞지 않았습니다.", "The Codex response did not match the protected Work protocol."),
    "scoped-git-codex-workspace-routing-failed": (
        "Codex가 ChatGPT 작업 공간에 연결하지 못했습니다.", "Codex could not connect to the ChatGPT workspace."),
    "scoped-git-codex-account-unverified": (
        "Codex가 보호 Work용 계정을 확인하지 못했습니다.", "Codex could not verify the account for protected Work."),
    "outside-scope-change": ("승인 범위 밖의 변경 여부를 확인해야 합니다.", "Check for changes outside the approved scope."),
    "reviewed-files-changed": ("현재 파일과 검토판이 다릅니다.", "The current files differ from the review."),
    "protected-tool-codex-rg-verification-required": (
        "Codex의 검색 도구(rg)를 확인해야 합니다.", "Colvia needs to verify the Codex search tool (rg)."),
    "scoped-git-codex-runtime-changed": (
        "Codex 설치와 실행 기록을 대조할 수 없습니다.", "Colvia could not verify Codex against its execution record."),
    "scoped-git-claude-startup-unproven": (
        "Claude Code의 시작 상태를 확인할 수 없습니다.", "Colvia could not verify Claude Code startup."),
    "scoped-git-codex-startup-unproven": (
        "Codex의 시작 상태를 확인할 수 없습니다.", "Colvia could not verify Codex startup."),
    "scoped-git-claude-provider-exit": (
        "작업 완료를 확인하기 전에 Claude Code가 종료됐습니다.", "Claude Code exited before Colvia could verify completion."),
    "scoped-git-codex-login-required": (
        "보호 Work용 Codex 로그인 확인이 필요합니다.", "Colvia needs to verify the Codex sign-in for protected Work."),
    "scoped-git-claude-copy-login-required": (
        "가명 Work용 Claude Code 로그인 확인이 필요합니다.", "Colvia needs to verify the Claude Code sign-in for pseudonymous Work."),
    "scoped-git-mac-claude-login-required": (
        "Claude Code 로그인 확인이 필요합니다.", "Colvia needs to verify your Claude Code sign-in."),
    "scoped-git-windows-claude-login-expired": (
        "보호 Work용 Claude Code 로그인이 만료됐습니다.", "Your Claude Code sign-in for protected Work expired."),
    "scoped-git-claude-copy-login-expired": (
        "가명 Work용 Claude Code 로그인이 만료됐습니다.", "Your Claude Code sign-in for pseudonymous Work expired."),
}
_COPY_SIGN_IN = (
    "가명 Work용 Claude Code에 로그인한 뒤 새 Work를 시작하세요.",
    "Sign in to Claude Code for pseudonymous Work, then start a new Work.")
_RESTART = {
    'scoped-git-codex-subscription-unsupported': CODEX_COPY_SUBSCRIPTION,
    "scoped-git-codex-workspace-routing-failed": (
        "인터넷 연결과 서비스 상태를 확인한 뒤 새 Work를 시작하세요.", "Check the network connection and service status before starting a new Work."),
    "scoped-git-codex-account-unverified": (
        "전용 Codex에서 ChatGPT 개인 구독을 확인한 뒤 새 Work를 시작하세요.", "Check your personal ChatGPT subscription in the dedicated Codex environment before starting a new Work."),
    "scoped-git-claude-copy-login-required": _COPY_SIGN_IN,
    "scoped-git-claude-copy-login-expired": _COPY_SIGN_IN,
    "scoped-git-codex-login-required": (
        "보호 Work용 Codex에 로그인한 뒤 새 Work를 시작하세요.",
        "Sign in to Codex for protected Work, then start a new Work."),
    "scoped-git-mac-claude-login-required": (
        "에이전트에게 Claude 로그인을 확인해 달라고 요청하세요. 로그인 안내가 나오면 직접 로그인하세요.",
        "Ask your agent to check your Claude Code sign-in. Sign in yourself if prompted."),
    "scoped-git-windows-claude-login-expired": (
        "같은 Windows 계정에서 보호 Work용 Claude Code에 다시 로그인한 뒤 새 Work를 시작하세요.",
        "In the same Windows account, sign in to Claude Code for protected Work again, then start a new Work."),
}


def _allowed(value, choices, default=_UNKNOWN):
    return value if type(value) is str and value in choices else default


def _record(value):
    return value if type(value) is dict else {}


def _positive_number(value):
    return type(value) is int and 0 < value < 2**31


def _product_failure(value):
    if (type(value) is not str or len(value)>128
            or not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)+',value)):
        return False
    # The original record may contain private text even when it looks like a code.
    # Reuse the actual diagnostics and record schema, never arbitrary display output.
    from .presentation import known_failure
    from .scoped_git_interruption import _NATIVE_FAILURE_CODES
    from .platforms.windows_codex_startup_channel import _SAFE_REFUSAL_CODES
    from .scoped_git_records import ABANDONMENT_REASONS, SESSION_ABANDONED, CLOSED_SESSION_REQUIRED
    from .work import WORKSPACE_UNAVAILABLE
    return (known_failure(value) or value in _NATIVE_FAILURE_CODES or value in _SAFE_REFUSAL_CODES
            or value in ABANDONMENT_REASONS or value in (SESSION_ABANDONED, CLOSED_SESSION_REQUIRED, WORKSPACE_UNAVAILABLE))


def _diagnosis(view, mode):
    view = _record(view)
    stop = _record(view.get("interruption"))
    state = _allowed(view.get("state"), _STATES[mode])
    result = {"work_state": state}
    if stop:
        result.update((field, _allowed(stop.get(field), choices))
                      for field, choices in _FIELDS.items() if field in stop)
        prior_key = "previous_review" if mode == "protected" else "review_revision"
        prior = stop.get(prior_key)
        revision = _record(prior).get("revision") if mode == "protected" else prior
        result["earlier_review"] = ("available" if _positive_number(revision) else
                                    "none" if prior_key in stop and prior is None else _UNKNOWN)
        if _product_failure(stop.get("first_failure")):
            result["first_failure"] = stop["first_failure"]
        from .scoped_git_interruption import _NATIVE_FAILURE_STEPS, claude_failure_step
        raw_step = stop.get("first_failure_step")
        step = claude_failure_step(raw_step) or _allowed(raw_step, _FAILURE_STEPS | _NATIVE_FAILURE_STEPS, None)
        if step is not None:
            result["first_failure_step"] = step
    elif mode == "protected" and state in ("submission", "acceptance") and _positive_number(view.get("revision")):
        result.update(new_review="available", project_application="applied" if state == "acceptance"
                      else "not-applied", next_action="open-review")
    elif mode == "ordinary" and state in ("review", "completed") and _positive_number(view.get("revision")):
        result.update(new_review="available", next_action="open-review")
    else:
        result["new_review"] = _UNKNOWN
    result.setdefault("next_action", "check-work-status")
    result.setdefault("new_review", _UNKNOWN)
    if result["next_action"] == _UNKNOWN:
        result["next_action"] = "check-work-status"
    if (mode == 'protected' and result["next_action"] == 'start-new-work'
            and result.get('first_failure') in MODERATION_FAILURES):
        result["next_action"] = 'check-work-status'
    if expected := _CODEX_ACTIONS.get(result["next_action"]):
        code, states, stages = expected
        if (mode != "protected" or result.get("first_failure") != code
                or state not in states or result.get("stage") not in stages
                or result["new_review"] == "available" or result.get("project_application") in ("partial", "applied")):
            result["next_action"] = "check-work-status"

    # The local view can confirm a milestone without exposing the restored document.
    pseudonym = _record(view.get("pseudonym_status")) or _record(stop.get("pseudonym"))
    if mode == "protected" and pseudonym:
        if not stop:
            result["new_review"] = _allowed(pseudonym.get("v4_review"), _FIELDS["new_review"])
        if pseudonym.get("local_restoration") == "saved":
            result["local_restoration"] = "saved"
    return result


def report(view, *, mode, channel, language, os_name=None, architecture=None, release=None, sequence=None):
    if mode not in _STATES or channel not in ("bug", "security") or language not in _ACTIONS:
        raise ValueError("invalid-support-draft-options")
    diagnosis = _diagnosis(view, mode)
    environment = {"os": _allowed(os_name, ("macos", "windows")), "architecture": _allowed(architecture, ("arm64", "x64"))}
    if type(release) is str and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}", release):
        environment["release"] = release
    if _positive_number(sequence):
        environment["release_sequence"] = sequence
    fields = {key: diagnosis[key] for key in _PUBLIC_FIELDS if key in diagnosis}
    action = diagnosis["next_action"]
    code = diagnosis.get("first_failure")
    next_step = _ACTIONS[language][action]
    index = 0 if language == "ko" else 1
    if mode == "protected" and action == "check-work-status" and code in MODERATION_FAILURES:
        next_step = CODEX_MODERATION_STOP[index]
    elif action == "start-new-work" and code in _RESTART:
        next_step = _RESTART[code][index]
    result = {
        "schema_version": 1,
        "kind": "work-support-draft", "language": language, "work_mode": mode, "channel": channel,
        "destination": _ISSUES if channel == "bug" else _SECURITY,
        "visibility": "public" if channel == "bug" else "private",
        "source_status": "available" if type(view) is dict else "unavailable",
        "environment": environment, "diagnosis": diagnosis, "next_step": next_step,
        "draft": _draft(language, channel, mode, environment, fields),
    }
    if type(view) is dict and _record(view.get("interruption")):
        unknown = ("이 기록만으로는 중단 원인을 확인할 수 없습니다.", "The cause of the interruption is unknown.")
        result["failure_summary"] = _OBSERVATIONS.get(code, unknown)[index]
    return result


def _draft(language, channel, mode, environment, fields):
    if language == "ko":
        title = "Colvia Work 동작 확인" if channel == "bug" else "Colvia 보안 동작 검토 요청"
        heading, reproduction = "확인된 환경과 상태", "합성 자료에서 재현한 순서"
        detail = "기대 결과와 실제 결과" if channel == "bug" else "예상 영향과 확인한 범위"
    else:
        title = "Colvia Work behavior" if channel == "bug" else "Colvia security behavior"
        heading, reproduction = "Confirmed environment and state", "Steps reproduced with synthetic data"
        detail = "Expected and observed behavior" if channel == "bug" else "Potential impact and scope checked"
    values = {"work_mode": mode, **environment, **fields}
    # Every entry is an explicit enum or a bounded integer, never a source string selected by shape.
    facts = [f"- {name.replace('_', ' ')} · `{value}`" for name, value in values.items()]
    return {"title": title, "body": "\n".join([f"## {heading}", "", *facts, "",
                                               f"## {reproduction}", "", f"## {detail}"])}


def render(value):
    language, diagnosis = value["language"], value["diagnosis"]
    labels = _LOCAL_LABELS[language]
    uncertainty = "확인 필요" if language == "ko" else "Unknown"
    lines = [f"{label} · {words.get(diagnosis.get(key), uncertainty)}"
             for key, (label, words) in labels.items()
             if key in diagnosis or key in ("new_review", "project_application")]
    if value.get("failure_summary"):
        lines.insert(0, value["failure_summary"])
    if value["source_status"] == "unavailable":
        lines.insert(0, "기존 Work 상태를 확인하지 못했습니다." if language == "ko"
                     else "The existing Work state could not be checked.")
    if diagnosis["work_state"] == "paused":
        lines.insert(0, "Work 상태 · 일시정지" if language == "ko" else "Work state · Paused")
    if diagnosis.get("local_restoration") == "saved":
        lines.append("로컬 원복본 · 저장됨" if language == "ko" else "Local restoration · Saved")
    lines.append(value["next_step"])
    if language == "ko":
        route = "공개 GitHub Issues" if value["channel"] == "bug" else "비공개 GitHub 보안 제보"
        review = "초안을 검토하고 합성 재현 정보를 보완한 뒤 직접 제출해 주세요."
    else:
        route = "Public GitHub Issues" if value["channel"] == "bug" else "Private GitHub security advisory"
        review = "Review the draft, add synthetic reproduction details, and submit it yourself."
    lines.extend(("", f"{route} · {value['destination']}", review, "",
                  f"# {value['draft']['title']}", "", value["draft"]["body"]))
    return "\n".join(lines)
