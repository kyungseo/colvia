"""Search published Work history and the exact current accepted result."""
from contextlib import closing
from hashlib import sha256
from time import monotonic

from .codec import RecordError, require
from .knowledge_match import passage_excerpt
from .maps import scan_map
from .project_status import accepted_result, project_status, read_scoped_work
from .records import application_registry, head_summary, link
from .scoped_git_records import PREFIX, select_work_head
from .work import WorkService
from . import work_dependencies, work_history

WORK_COUNT = 100
WORK_FILES = 384
WORK_BYTES = 16 * 1024**2
WORK_SECONDS = 3
KINDS = {"plan":"계획과 목표","approve":"승인한 계획","scope":"범위 변경",
         "request-changes":"수정 요청 이유","accept":"수락 결정","progress":"후속 기록","submit":"제출 요약"}


def record_text(event):
    if event["kind"] == "progress":
        note = event.get("note",{})
        return "\n".join(note.get(key,"") for key in ("done","checked","remaining","next_action"))
    return event.get("text","")


class WorkSearch:
    def __init__(self,snapshot):
        self.snapshot = snapshot
        self.lookup = snapshot.service
        self.boundary = snapshot.boundary
        self.deadline = monotonic()+WORK_SECONDS
        self.bytes = 0
        self.file_count = 0
        self.active = {}
        self.status_partial = False

    def spent(self):
        return monotonic() >= self.deadline or self.bytes >= WORK_BYTES or self.file_count >= WORK_FILES

    def snapshot_guard(self,store):
        require((store.project,store.instance)==self.lookup.binding,"knowledge-binding-changed")

    def details(self,store,name):
        key,ref = select_work_head(store.head,name)
        require(ref is not None,"knowledge-work-unavailable")
        if key.startswith(PREFIX):
            chain = read_scoped_work(key,ref,store.load)
            plan = chain["plan"]
            protected = bool(plan.payload.get("pseudonym_grant"))
            title = plan.payload["title"]
            state = next(iter(chain))
            facts = [] if protected else [title]
        else:
            head,plan,_,_ = head_summary(ref,store.load)
            protected = False
            title = head.payload["title"]
            state = head.payload["phase"]
            facts = [plan.payload["goal"]] if plan is not None else []
        return title,state,protected,facts

    def next_work(self,store,name,current):
        following = work_dependencies.show(store,name)
        result = []
        for relation in following["items"]:
            if relation["direction"] != "required_by" or relation.get("peer_unavailable"):
                continue
            work = relation["work"]
            item = self.active.get(work)
            if not item:
                continue
            accepted = relation["result"]
            if accepted.get("status") == "accepted":
                if not current or accepted.get("decision") != current["decision"]:
                    continue
            result.append({"title":relation["title"],"work":work,"status":accepted["status"],
                           "next_action":item["next_action"],"basis":"work-dependency"})
        partial = self.status_partial or bool(following.get("more") or following.get("error"))
        if current:
            try:
                chosen = self.recorded_followup(store,name,current)
            except RecordError:
                partial = True
            else:
                if chosen and all(row["work"]!=chosen["work"] for row in result):
                    result.append(chosen)
        return result, partial

    def recorded_followup(self,store,name,current):
        from .planning import Planning, followup_key

        ref = store.head(followup_key(name))
        if ref is None:
            return None
        obj = application_registry().inspect(ref,store.load(ref),required=True)
        if obj.payload["choice"] != "work":
            return None
        _,_,_,decision = head_summary(link(obj,"source"),store.load)
        if decision is None or decision.ref.sha256 != current["decision"]:
            return None
        selected = Planning(store).followup(name,display=True)
        target = selected["target"]
        if target not in self.active or selected.get("source_state") or selected.get("target_state") in (
                "unavailable","record-changed","plan-changed","discarded"):
            return None
        return {"title":self.boundary.scrub(selected["target_title"]),"work":target,"status":"recorded",
                "next_action":self.active[target]["next_action"],"basis":"work-followup"}

    def search(self,query):
        from .knowledge import confirmed_work,location_id,visible

        rows = []
        escaped = self.boundary.scrub
        with closing(self.lookup.authority.store(readonly=True)) as store:
            self.snapshot_guard(store)
            root = store.root()
            service = WorkService(store,self.lookup.workspace)
            overview = project_status(store,self.lookup.workspace.workspace)
            self.active = {row["work"]:row for row in overview["items"] if "work" in row}
            self.status_partial = bool(overview.get("next") or overview.get("partial"))
            count = 0
            for key, ref in scan_map(root.heads,store.load):
                if not key.startswith(("work:",PREFIX)):
                    continue
                if count >= WORK_COUNT or self.spent():
                    self.snapshot.search_incomplete.add("work-scan-limit")
                    break
                count += 1
                name = key.split(":",1)[-1] if not key.startswith(PREFIX) else key.removeprefix(PREFIX)
                try:
                    title,state,private,facts = self.details(store,name)
                    if self.snapshot.agent and not self.snapshot.allows_evidence_text("\n".join((name,title,*facts)),work=name):
                        continue
                    current = (accepted_result(service,work=name,knowledge=True)
                               if state in ("completed","acceptance") else None)
                    work = dict(confirmed_work(current),state="verified",source=None) if current else {"id":name,"state":"record"}
                    choices = []
                    index = work_history.history(store,name) if not private else {"items":[]}
                    if index.get("next") or index.get("stopped") or index.get("issue"):
                        self.snapshot.search_incomplete.add("work-history-partial")
                    for event in index["items"]:
                        label = KINDS.get(event["kind"])
                        if label is None:
                            continue
                        text = record_text(event)
                        if not self.snapshot.allows_evidence_text(text,work=name):
                            break
                        raw = escaped(text)
                        hits,_ = query.passages(raw)
                        if not hits:
                            continue
                        passage = hits[0]
                        if passage.score[0] < 2:
                            continue
                        line = raw.splitlines()[passage.line-1][passage.start:passage.end]
                        pin = {"work":name,"event":event["source"],"sequence":event["sequence"]}
                        source = {"id":location_id(self.lookup.binding,"work-record",pin),"title":label+" 열기"}
                        choices.append(((passage.score[0],*passage.score[2:4]),{"role":"document","label":label,
                                            "text":visible(line),"sources":[source]}))
                    if name in self.snapshot.credential_withheld_work:
                        continue
                    if current:
                        for path in current["files"]:
                            if self.spent():
                                self.snapshot.search_incomplete.add("work-scan-limit")
                                break
                            self.file_count += 1
                            value = accepted_result(service,work=name,path=path,revision=current["revision"],
                                                    submission=current["submission"],knowledge=True)
                            body = value["content"]["after"]
                            self.bytes += body.get("size",0)
                            content = body.get("text")
                            if content is None:
                                if body.get("display")=="too-large":
                                    self.snapshot.search_incomplete.add("accepted-text-limit")
                                continue
                            digest = sha256(content.encode("utf-8")).hexdigest()
                            require(digest==body["sha256"],"knowledge-work-content-mismatch")
                            if digest in self.boundary.digests:
                                continue
                            if self.snapshot.agent and not self.snapshot.allows_evidence_text(
                                    "\n".join((path,content)),path,work=name):
                                break
                            passages,total = query.passages(content)
                            if not passages or passages[0].score[0] < 2:
                                continue
                            sources = []
                            lines = content.splitlines()
                            for passage in passages:
                                excerpt,context = passage_excerpt(lines,passage.line,passage.start,passage.end)
                                pin = {"work":name,"revision":current["revision"],"decision":current["decision"],
                                       "submission":current["submission"],"path":path,"sha256":digest,"line":passage.line,
                                       "start":passage.start,"end":passage.end,"heading":passage.heading}
                                sources.append({"id":location_id(self.lookup.binding,"work-body",pin),
                                                "title":visible(path),"line":passage.line,
                                                "heading":visible(passage.heading),"excerpt":visible(escaped(excerpt)),
                                                "method":passage.mode,
                                                "context":{k:visible(escaped(v)) if isinstance(v,str) else v for k,v in context.items()}})
                            choices.append(((passages[0].score[0],*passages[0].score[2:4]),{"role":"document","label":f'{current["revision"]}판 수락 본문',
                                            "text":sources[0]["excerpt"],"sources":sources,"match_count":total}))
                        if name in self.snapshot.credential_withheld_work:
                            continue
                        link = current["files"][0] if current["files"] else None
                        if link and not private:
                            from .knowledge import accepted_locator
                            work["source"] = {"id":accepted_locator(work,link),"title":f'{current["revision"]}판 수락본 열기'}
                    title_score = max([query.score(title),query.score(name),*[query.score(line) for line in facts]])
                    choices.sort(key=lambda item:item[0],reverse=True)
                    if not choices and title_score[0]<2:
                        continue
                    if not choices and not current and facts:
                        label = "계획과 목표"
                        sample = next((event for event in index["items"] if event["kind"]=="plan"),None)
                        if sample:
                            pin = {"work":name,"event":sample["source"],"sequence":sample["sequence"]}
                            choices = [(title_score,{"role":"document","label":label,"text":visible(escaped(facts[0][:320])),
                                      "sources":[{"id":location_id(self.lookup.binding,"work-record",pin),"title":label+" 열기"}]})]
                    if not choices and current:
                        matched = self.snapshot.accepted_hit({"title":title,"work":name,
                            "revision":current["revision"],"decision":current["decision"],
                            "submission":current["submission"],"submitted_paths":[] if private else current["files"][:20]})
                    else:
                        matched = {"id":name,"title":visible(escaped(title)),"match":"work-evidence","rows":[row for _,row in choices[:8]],
                                   "work":work}
                    matched["next_work"],matched["next_partial"] = self.next_work(store,name,current)
                    matched["work_state"] = state
                    score = max([title_score,*[value for value,_ in choices]])
                    rows.append(((score[0],0,*score[1:],1,1),matched))
                except (RecordError,OSError):
                    self.snapshot.search_incomplete.add("work-record-unavailable")
            require(store.root().ref == root.ref,"list-changed")
        return rows
