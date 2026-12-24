"""Local Work journey presentation shared by the portal and CLI."""
from html import escape

from .knowledge_journey import LABELS
from .knowledge_ui import record_label, text


def field_label(key):
    return {
        "scope":text("작업 범위","Scope"),
        "check":text("확인 기준","Verification criteria"),
        "check_result":text("제출 확인 결과","Submitted check results"),
        "change":text("변경한 파일","Changed files"),
        "done":text("끝낸 내용","Completed"),
        "checked":text("확인한 내용","Checked"),
        "remaining":text("기록에 남은 일","Remaining in the recorded note"),
        "next_action":text("메모에 적힌 다음 행동","Next action in the note"),
    }.get(key,"")


def field_value(key,item):
    if key == "next_action":
        return record_label(item)
    if key == "check_result":
        parts = item.split(" · ",2)
        if len(parts)==3:
            labels = {"passed":text("통과","Passed"),"failed":text("실패","Failed"),
                      "unavailable":text("확인 결과 없음","Unavailable")}
            if parts[1] in labels:
                return " · ".join((parts[0],labels[parts[1]],parts[2]))
    return item


def render_fields(fields):
    values = []
    for key,items in fields.items():
        if label := field_label(key):
            values.append('<p class="secondary">'+escape(label)+'</p>')
        values.extend("<p>"+escape(field_value(key,item))+"</p>" for item in items)
    return "".join(values)


def render(hit,source_url,work_url):
    journey = hit.get("journey")
    if journey is None:
        return ""
    values = ['<section class="work-journey" aria-label="'+text("Work 이어가기","Pick up the Work")+'">']
    values.append('<h3>'+text("기록에서 이어가기","Pick up from the record")+'</h3>')
    state = hit["work_state"]
    label = {
        "completed":text("수락","Accepted"),"acceptance":text("수락","Accepted"),
        "planned":text("계획","Planned"),"plan":text("계획","Planned"),
        "approved":text("승인","Approved"),"approval":text("승인","Approved"),
        "active":text("진행 중","In progress"),"paused":text("일시정지","Paused"),
        "revision":text("수정 요청","Changes requested"),"review":text("검토 중","In review"),
        "submission":text("제출","Submitted"),"discarded":text("폐기","Discarded"),
    }.get(state,text("Work 상태 확인 필요","Check Work status"))
    values.append('<p class="secondary">'+text("현재 상태 · ","Current status · ")+label+'</p>')
    if journey["scoped"] and not any(item["role"]=="goal" for item in journey["facts"]):
        values.append('<p class="secondary">'+text("보호 계획에 시작 이유가 따로 기록되지 않았습니다.",
                                               "The protected plan has no separate recorded reason for starting.")+'</p>')
    values.append('<div class="work-stages">')
    for item in journey['facts']:
        label = record_label(LABELS[item["role"]])
        if item.get("revision") is not None:
            revision = item["revision"]
            label += text(f" · {revision}판",f" · revision {revision}")
        values.append('<div class="work-step"><h4>'+escape(label)+'</h4>')
        values.append(render_fields(item["facts"]))
        values.append('<a href="'+source_url(item["source"]["id"])+'">'+text("원기록 열기","Open record")+'</a>')
        if item["partial"]:
            values.append('<p class="secondary">'+text("일부 항목을 표시했습니다.","Some entries are shown.")+'</p>')
        values.append('</div>')
    values.append("</div>")
    accepted = hit["work"].get("source")
    if accepted:
        values.append('<p><a class="button" href="'+source_url(accepted["id"])+'">'
                      +escape(record_label(accepted["title"]))+'</a></p>')
    if hit.get("work_next_action"):
        values.append('<p class="state-note">'+text("현재 다음 행동 · ","Current next action · ")
                      +escape(record_label(hit["work_next_action"]))+'</p>')
    if following := hit.get("next_work"):
        values.append('<h4>'+text("기록으로 연결된 다음 Work","Next Work linked in the record")+'</h4><ul>')
        for item in following:
            status = {
                "accepted":text("선행 수락 확인","Prerequisite accepted"),
                "waiting":text("선행 수락 대기","Waiting for prerequisite acceptance"),
                "recorded":text("기록된 후속 선택","Follow-up recorded"),
            }.get(item["status"],text("관계 확인 필요","Check the relationship"))
            values.append('<li><a href="'+work_url(item["work"])+'">'+escape(item["title"])+'</a> · '+status
                          +' · '+escape(record_label(item["next_action"]))+'</li>')
        values.append('</ul>')
    elif hit.get("next_partial"):
        values.append('<p class="secondary">'+text("다음 Work의 기록 범위를 확인해 주세요.","Check the next Work and its prerequisites.")+'</p>')
    else:
        values.append('<p class="secondary">'+text("확인된 다음 Work 연결 없음","No linked next Work was verified.")+'</p>')
    if journey["partial"]:
        values.append('<p class="secondary">'+text("이력 일부를 확인했습니다. 더 이전 기록은 Work 이력에서 볼 수 있습니다.",
                                    "Part of the history was checked. Open Work history for earlier records.")+'</p>')
    values.append('</section>')
    return "".join(values)


STYLE = """
.work-journey { margin-block: .8rem; border: 1px solid var(--line); border-radius: .8rem; padding: 1rem; }
.work-journey h3 { margin: 0; }
.work-stages { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,12rem),1fr)); gap: .5rem; }
.work-step { padding: .45rem .75rem; margin-top: .75rem; border-inline-start: 2px solid var(--line); }
.work-step h4, .work-step p { margin-block: .2rem; overflow-wrap: anywhere; }
.work-step a { font-size: .88rem; }
"""
