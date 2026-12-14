"""Build a local support draft from the verified Work view's public-safe facts."""

import re

_ISSUES = "https://github.com/kyungseo/colvia/issues"
_SECURITY = "https://github.com/kyungseo/colvia/security/advisories/new"
_UNKNOWN = "unknown"

_STATES = {
    "ordinary": frozenset(("planned", "approved", "active", "paused", "review", "completed", "discarded")),
    "protected": frozenset(("plan", "approval", "start", "session", "submission", "acceptance",
                            "abandoned", "effect", "released", "revision")),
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
                              "open-review", "check-local-mask", "compare-and-resubmit", "attribute-changes")),
}
_FAILURES = frozenset((
    "outside-scope-change", "reviewed-files-changed", "workspace-access-unavailable",
    "work-view-changed", "effect-busy", "external-effect-pending", "policy-unproven",
    "launch-preflight-failed", "execution-work-process-observation-unavailable",
    "scoped-git-session-abandoned", "scoped-git-session-closure-unproven",
    "scoped-git-closed-session-required", "scoped-git-pseudonym-copy-unproven",
    "scoped-git-codex-work-unproven", "scoped-git-codex-login-required",
    "scoped-git-codex-work-idle-timeout",
    "scoped-git-codex-connection-closed",
    "scoped-git-codex-approved-operation-timeout",
    "scoped-git-windows-claude-process-exited",
    "scoped-git-windows-claude-child-exit-timeout",
    "scoped-git-windows-claude-cancelled",
    "scoped-git-windows-claude-login-expired",
    "scoped-git-windows-claude-observation-failed",
    "scoped-git-codex-job-coverage-unproven", "scoped-git-codex-native-startup-unproven",
    "scoped-git-codex-sealed-check-unproven", "scoped-git-release-unqualified",
    "scoped-git-codex-file-callback-unproven",
))
_FAILURE_STEPS = frozenset((
    "turn-moderation-conflict", "turn-moderation-decision-shape", "turn-moderation-display",
    "turn-moderation-restricted", "turn-moderation-turn-binding", "notification-thread",
    "native-startup-job-members", "claude-startup", "claude-goal-send", "claude-turn",
    "claude-effects", "claude-result-policy", "claude-local-review",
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
                  "first_failure", "first_failure_step")

_ACTIONS = {
    "ko": {
        "check-work-status": "기존 Work 조회에서 현재 상태를 확인해 주세요.",
        "start-new-work": "오류 원인을 확인한 뒤 새 Work로 다시 시작해 주세요.",
        "resolve-start": "종료 근거를 확인한 기존 시작 예약을 정리해 주세요.",
        "inspect-application": "기존 복구 조회에서 파일별 반영 상태를 확인해 주세요.",
        "open-review": "기존 Work 조회에서 검토판을 열어 주세요.",
        "check-local-mask": "사용자 전용 로컬 가림 확인 창을 열어 주세요.",
        "compare-and-resubmit": "검토판과 현재 파일의 차이를 확인하세요. 바뀐 내용을 반영하려면 기존 검토판에 수정 요청을 기록한 뒤 다시 제출해 주세요.",
        "attribute-changes": "범위 밖 파일이 어느 Work에서 바뀌었는지 먼저 확인해 주세요.",
    },
    "en": {
        "check-work-status": "Check the current state in the existing Work view.",
        "start-new-work": "Check the cause before starting a new Work.",
        "resolve-start": "Use the existing recovery action for the start whose closure was confirmed.",
        "inspect-application": "Open the existing recovery view to check each file.",
        "open-review": "Open the review in the existing Work view.",
        "check-local-mask": "Open the private local masking window.",
        "compare-and-resubmit": "Compare the review with the current files, then record a revision request on that review before resubmitting the changes.",
        "attribute-changes": "First check which Work changed the files outside the approved scope.",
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


def _allowed(value, choices, default=_UNKNOWN):
    return value if type(value) is str and value in choices else default


def _record(value):
    return value if type(value) is dict else {}


def _positive_number(value):
    return type(value) is int and 0 < value < 2**31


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
        for field, choices in (("first_failure", _FAILURES), ("first_failure_step", _FAILURE_STEPS)):
            known = _allowed(stop.get(field), choices, None)
            if known is not None:
                result[field] = known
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
    return {
        "kind": "work-support-draft", "language": language, "work_mode": mode, "channel": channel,
        "destination": _ISSUES if channel == "bug" else _SECURITY,
        "visibility": "public" if channel == "bug" else "private",
        "source_status": "available" if type(view) is dict else "unavailable",
        "environment": environment, "diagnosis": diagnosis, "next_step": _ACTIONS[language][diagnosis["next_action"]],
        "draft": _draft(language, channel, mode, environment, fields),
    }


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
