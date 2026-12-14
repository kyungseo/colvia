"""Read the Work records already attached to the selected head, without file bodies."""
from .codec import require
from .project_status import read_scoped_work
from .records import application_registry, head_summary, link
from .scoped_git_records import PREFIX, select_work_head

LABELS = {
    "goal":"시작한 이유", "plan":"계획과 확인 기준", "approve":"계획 승인 기록",
    "submit":"제출에서 바뀐 내용", "accept":"수락 기록", "request-changes":"수정 요청 기록",
    "progress":"마지막 진행 기록", "candidate":"미착수 후보", "original-plan":"이전 계획의 목표",
}
MAX_ITEMS = 8
MAX_LINE = 300
HISTORY_PAGES = 4


def selection(store,name):
    key,ref = select_work_head(store.head,name)
    require(ref is not None,"knowledge-work-unavailable")
    if not key.startswith(PREFIX):
        head,plan,result,decision = head_summary(ref,store.load)
        return {"head":head,"plan":plan,"result":result,"decision":decision,"private":False,
                "title":plan.payload["title"],"state":head.payload["phase"],"scoped":False}
    chain = read_scoped_work(key,ref,store.load)
    state,head = next(iter(chain.items()))
    plan = chain["plan"]
    decision = chain.get("effect") if state=="acceptance" else chain.get("revision") if state=="revision" else None
    return {"head":head,"plan":plan,"result":chain.get("submission"),"decision":decision,
            "private":bool(plan.payload.get("pseudonym_grant")), "chain":chain,
            "title":plan.payload["title"],"state":state,"scoped":True}


def normalized_items(values):
    # Search the validated check names, with a bound on the projected text.
    return [value for value in values if isinstance(value,str) and value.strip()]


def direct_records(store,chosen):
    if chosen["private"]:
        return []
    rows = []
    plan = chosen["plan"]
    payload = plan.payload
    scoped = chosen["scoped"]

    def add(kind,obj,values,*,revision=None):
        facts = {key:normalized_items(items) for key,items in values.items()}
        facts = {key:items for key,items in facts.items() if items}
        if facts:
            rows.append({"role":kind,"ref":obj.ref.sha256,"facts":facts,"revision":revision})

    if payload.get("goal"):
        add("goal",plan,{"text":[payload["goal"]]})
    if scoped:
        scope = list(payload.get("changes",{})) or [payload.get("target")]
        # A protected plan records the checker input, not a human-written rationale.
        add("plan",plan,{"scope":scope[:MAX_ITEMS],"check":payload.get("argv",[])[-1:]})
        approval = chosen["chain"].get("approval")
    else:
        add("plan",plan,{"scope":payload["scope"][:MAX_ITEMS],"check":payload["checks"]})
        ref = link(chosen["head"],"approval")
        approval = application_registry().inspect(ref,store.load(ref),required=True) if ref else None
    if approval:
        add("approve",approval,{"text":[approval.payload.get("statement")]})
    if result := chosen["result"]:
        if scoped:
            checks = []
            files = result.payload.get("paths",list(result.payload.get("changes",{})))[:MAX_ITEMS]
            if not files and payload.get("target"):
                files = [payload["target"]]
            revision_obj = chosen["chain"].get("revision")
            revision = revision_obj.payload["number"] if revision_obj else 1
            if chosen["state"]=="revision":
                revision -= 1
        else:
            checks = [item["name"]+" · "+item["status"]+" · "+item["detail"] for item in result.payload["checks"]]
            files = result.payload["changed"][:MAX_ITEMS]
            revision = result.payload["revision"]
        add("submit",result,{"text":[result.payload.get("summary")],"change":files,"check_result":checks},revision=revision)
    if decision := chosen["decision"]:
        role = ("accept" if chosen["state"]=="acceptance" else "request-changes") if scoped else decision.payload["action"]
        if role in ("accept","request-changes"):
            add(role,decision,{"text":[decision.payload.get("statement") or decision.payload.get("reason")]},
                revision=revision if chosen["result"] else None)
    return rows


def tracked_candidate(store,ref,name):
    require(ref is not None and ref.kind=="planning.candidate","knowledge-source-not-found")
    value = application_registry().inspect(ref,store.load(ref),required=True).payload
    require(value["candidate"]==name,"knowledge-source-not-found")
    if value["state"]!="open" or value["work"] is not None:
        return None
    return value


def visible_row(record,boundary,*,root=None):
    from .knowledge import credential_evidence_refused, visible

    facts = record["facts"]
    if root is not None:
        from .codec import RecordError

        def public(value):
            try:
                boundary.check(root/value)
            except RecordError:
                return False
            return True
        facts = {key:[item for item in items if public(item)] if key in ("scope","change") else items
                 for key,items in facts.items()}
    facts = {key:items for key,items in facts.items() if items}
    if not facts or any(credential_evidence_refused(item) for items in facts.values() for item in items):
        return None
    return {**record,"facts":{key:[visible(boundary.scrub(item))[:MAX_LINE] for item in items[:MAX_ITEMS]]
                              for key,items in facts.items()},
            "partial":any(len(items)>MAX_ITEMS or any(len(item)>MAX_LINE for item in items)
                          for items in facts.values())}


def historical_rows(pages,current_plan,boundary):
    from .knowledge_work import record_text

    result = {}
    for page in pages:
        for event in page["items"]:
            kind = event["kind"]
            if kind=="plan" and event["source"]!=current_plan:
                role = "original-plan"
            elif kind in ("request-changes","progress"):
                role = kind
            else:
                continue
            if role in result and role!="original-plan":
                continue
            if role=="progress":
                facts = {field:[value] for field,value in event.get("note",{}).items() if value}
            else:
                text = record_text(event)
                facts = {"text":[text]} if text else {}
            if facts:
                candidate={"role":role,"ref":event["source"],"event":event,"facts":facts,
                           "revision":event.get("revision")}
                if value := visible_row(candidate,boundary):
                    result[role]=value
    return result
