"""Search published Work history and the exact current accepted result."""
from hashlib import sha256
import re
from time import monotonic

from .codec import RecordError, require
from .knowledge_match import passage_excerpt
from .maps import scan_map
from .project_status import accepted_result, project_status
from .records import application_registry, head_summary, link
from .scoped_git_records import PREFIX
from .work import WorkService
from . import knowledge_journey, work_dependencies, work_history

WORK_COUNT = 100
WORK_FILES = 384
WORK_BYTES = 16 * 1024**2
WORK_SECONDS = 3
WORK_FILE_POSITION = 1 << 20
QUANTITY = re.compile(r"(?<![0-9A-Za-z.])([0-9]{1,6})(?![0-9.]|[A-Za-z])")
COUNT = re.compile(r"(?<![0-9A-Za-z.])([0-9]{1,6})\s*(?:회|번|attempts?\b|times?\b|retr(?:y|ies)\b)",re.I)
COMPARISON_QUESTION = re.compile(r"왜|어째서|\bwhy\b",re.I)
QUANTITY_LABEL = "수치가 일치하는 기록"
KINDS = {"plan":"계획과 목표","approve":"승인한 계획","scope":"범위 변경",
         "request-changes":"수정 요청 이유","accept":"수락 결정","progress":"후속 기록","submit":"제출 요약"}


def record_text(event):
    if event["kind"] == "progress":
        note = event.get("note",{})
        return "\n".join(note.get(key,"") for key in ("done","checked","remaining","next_action"))
    return event.get("text","")


def queried_counts(query):
    # A comparison needs two distinct numbers and at least one stated count unit.
    if not (COMPARISON_QUESTION.search(query) and COUNT.search(query)):
        return ()
    numbers = tuple(dict.fromkeys(QUANTITY.findall(query)))
    return numbers if len(numbers)==2 else ()


class WorkSearch:
    def __init__(self,snapshot):
        self.snapshot = snapshot
        self.lookup = snapshot.service
        self.boundary = snapshot.boundary
        self.bytes = 0
        self.file_count = 0
        self.active = {}
        self.status_partial = False
        self.overview_cursor = None
        self.history_budget = .45

    def spent(self):
        from .knowledge import read_checkpoint
        read_checkpoint()
        return monotonic() >= self.deadline or self.bytes >= WORK_BYTES or self.file_count >= WORK_FILES

    def snapshot_guard(self,store):
        require((store.project,store.instance)==self.lookup.binding,"knowledge-binding-changed")

    def details(self,store,name):
        selected = knowledge_journey.selection(store,name)
        facts = [] if selected["private"] else selected["plan"].payload.get("goal")
        facts = [facts] if isinstance(facts,str) and facts else []
        return selected["title"],selected["state"],selected["private"],facts

    def next_work(self,store,name,current):
        following = work_dependencies.show(store,name)
        targets = {row["work"] for row in following["items"] if row["direction"]=="required_by"}
        chosen = None
        partial_followup = False
        if current:
            try:
                chosen = self.recorded_followup(store,name,current)
            except RecordError:
                partial_followup = True
            if chosen:
                targets.add(chosen["work"])
        for _ in range(3):
            if not self.overview_cursor or not (targets - self.active.keys()) or self.spent():
                break
            overview = project_status(store,self.lookup.workspace.workspace,cursor=self.overview_cursor)
            self.overview_cursor = overview.get("next")
            self.active.update({row["work"]:row for row in overview["items"] if "work" in row})
            self.status_partial = self.status_partial or bool(overview.get("partial") or self.overview_cursor)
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
        if chosen and chosen["work"] in self.active and all(row["work"] != chosen["work"] for row in result):
            result.append(dict(chosen,next_action=self.active[chosen["work"]]["next_action"]))
        partial = self.status_partial or partial_followup or bool(following.get("more") or following.get("error"))
        return result, partial

    def recorded_followup(self,store,name,current):
        from .planning import Planning, followup_key

        ref = store.head(followup_key(name))
        if ref is None:
            return None
        obj = application_registry().inspect(ref,store.load(ref),required=True)
        if obj.payload["choice"] != "work":
            return None
        source = link(obj,"source")
        if source.kind == "work.head":
            _,_,_,decision = head_summary(source,store.load)
            if decision is None or decision.payload["action"] != "accept":
                return None
            source = decision.ref
        elif source.kind != "scoped-git.acceptance":
            return None
        if source.sha256 != current["decision"]:
            return None
        selected = Planning(store).followup(name,display=True)
        target = selected["target"]
        if selected.get("source_state") or selected.get("target_state") in (
                "unavailable","record-changed","plan-changed","discarded","released","abandoned"):
            return None
        return {"title":self.boundary.scrub(selected["target_title"]),"work":target,"status":"recorded",
                "basis":"work-followup"}

    def fact_source(self,name,row):
        from .knowledge import location_id

        if event := row.get("event"):
            pin = {"work":name,"event":event["source"],"sequence":event["sequence"],"open":event["open"]}
            locator = location_id(self.lookup.binding,"work-record",pin)
        else:
            pin = {"work":name,"record":row["ref"],"role":row["role"]}
            locator = location_id(self.lookup.binding,"work-fact",pin)
        return {"id":locator,"title":knowledge_journey.LABELS[row["role"]]+" 열기"}

    def history_pages(self,store,name):
        from .knowledge import scan_deadline

        pages = [work_history.history(store,name)]
        if self.snapshot.agent or not pages[0].get("next"):
            return pages
        started = monotonic()
        deadline = min(self.deadline,scan_deadline(started+self.history_budget))
        try:
            for _ in range(knowledge_journey.HISTORY_PAGES-1):
                cursor = pages[-1].get("next")
                if cursor is None or monotonic()>=deadline:
                    break
                pages.append(work_history.history(store,name,cursor=cursor))
        except (RecordError,OSError):
            self.snapshot.search_incomplete.add("work-history-partial")
        finally:
            self.history_budget = max(0,self.history_budget-(monotonic()-started))
        return pages

    def journey(self,name,chosen,records,pages):
        if self.snapshot.agent or chosen["private"]:
            return None
        past = knowledge_journey.historical_rows(pages,chosen["plan"].ref.sha256,self.boundary)
        rows = {record["role"]:record for record in records}
        for role,entry in past.items():
            rows.setdefault(role,entry)
        order = ("original-plan","goal","plan","approve","request-changes","submit","accept","progress")
        facts = []
        for kind in order:
            if row := rows.get(kind):
                facts.append({"role":kind,"facts":row["facts"],"partial":row["partial"],
                              "revision":row.get("revision"),"source":self.fact_source(name,row)})
        return {"facts":facts,"partial":bool(pages[-1].get("partial") or any(page.get("unavailable") for page in pages)),
                "scoped":chosen["scoped"]}

    def candidate_hit(self,key,ref,store,query):
        from .knowledge import location_id,visible

        name = key.removeprefix("candidate:")
        selected = knowledge_journey.tracked_candidate(store,ref,name)
        if not selected:
            return None
        reason = selected["reason"]
        title = selected["title"]
        shown = knowledge_journey.visible_row({"facts":{"text":[title,reason]}},self.boundary)
        if not shown:
            return None
        score = max(query.score(name),query.score(title),query.score(reason))
        if score[0]<2:
            return None
        pin = {"candidate":name,"record":ref.sha256}
        source = {"id":location_id(self.lookup.binding,"candidate-record",pin),
                  "title":knowledge_journey.LABELS["candidate"]+" 열기"}
        row = {"role":"document","label":"미착수 후보","text":visible(self.boundary.scrub(reason))[:300],"sources":[source]}
        hit = {"id":key,"title":visible(self.boundary.scrub(title)),"match":"candidate","rows":[row],
               "work":{"state":"candidate"}}
        return (score[0],0,*score[1:],1,0), hit

    def search_candidates(self,store,root,query,deadline):
        from .knowledge import read_checkpoint
        matches = []
        for count,(key,ref) in enumerate(scan_map(root.heads,store.load,after="candidate:")):
            read_checkpoint()
            if not key.startswith("candidate:"):
                break
            if count>=WORK_COUNT or monotonic()>=deadline:
                self.snapshot.search_incomplete.add("candidate-scan-limit")
                break
            try:
                if match := self.candidate_hit(key,ref,store,query):
                    matches.append(match)
            except (RecordError,OSError):
                self.snapshot.search_incomplete.add("candidate-record-unavailable")
        return matches

    def search(self,query,*,question=''):
        from .knowledge import confirmed_work,location_id,visible,read_store,scan_deadline

        rows = []
        escaped = self.boundary.scrub
        counts = queried_counts(question) if not self.snapshot.agent else ()
        with read_store(self.lookup.authority) as store:
            self.snapshot_guard(store)
            root = store.root()
            service = WorkService(store,self.lookup.workspace)
            overview = project_status(store,self.lookup.workspace.workspace)
            self.active = {row["work"]:row for row in overview["items"] if "work" in row}
            self.overview_cursor = overview.get("next")
            self.status_partial = bool(self.overview_cursor or overview.get("partial"))
            # Opening and validating an installed runtime is not Work traversal.
            start = self.snapshot.scan_from if self.snapshot.selected_scope == "work" else 0
            if not start and not self.snapshot.agent:
                rows.extend(self.search_candidates(store,root,query,scan_deadline(monotonic()+.25)))
            self.deadline = scan_deadline(monotonic() + WORK_SECONDS)
            count = 0
            ordinal = -1
            first_work, first_file = divmod(start, WORK_FILE_POSITION)
            for key, ref in scan_map(root.heads,store.load):
                if not key.startswith(("work:",PREFIX)):
                    continue
                ordinal += 1
                if ordinal < first_work:
                    continue
                if count >= WORK_COUNT or self.spent():
                    self.snapshot.search_incomplete.add("work-scan-limit")
                    position = ordinal * WORK_FILE_POSITION
                    if position > start and not self.snapshot.agent and self.snapshot.work_scan_next is None:
                        self.snapshot.work_scan_next = position
                    break
                count += 1
                name = key.split(":",1)[-1] if not key.startswith(PREFIX) else key.removeprefix(PREFIX)
                try:
                    selected = knowledge_journey.selection(store,name)
                    title,state,private = selected["title"],selected["state"],selected["private"]
                    goal = selected["plan"].payload.get("goal")
                    facts = [goal] if goal and not private else []
                    direct = []
                    terms = []
                    if not self.snapshot.agent and not private:
                        for record in knowledge_journey.direct_records(store,selected):
                            if row := knowledge_journey.visible_row(record,self.boundary,root=self.lookup.workspace.root):
                                direct.append(row)
                                terms.extend(self.boundary.scrub(check) for check in record["facts"].get("check",[]))
                                terms.extend(line for values in row["facts"].values() for line in values)
                    if self.snapshot.agent and not self.snapshot.allows_evidence_text("\n".join((name,title,*facts)),work=name):
                        continue
                    current = (accepted_result(service,work=name,knowledge=True)
                               if state in ("completed","acceptance") else None)
                    work = dict(confirmed_work(current),state="verified",source=None) if current else {"id":name,"state":"record"}
                    choices = []
                    pages = self.history_pages(store,name) if not private else [{"items":[]}]
                    if pages[-1].get("next") or any(page.get("unavailable") for page in pages):
                        self.snapshot.search_incomplete.add("work-history-partial")
                    numeric = {}
                    for page in pages:
                        for event in page["items"]:
                            label = KINDS.get(event["kind"])
                            if label is None:
                                continue
                            text = record_text(event)
                            if not self.snapshot.allows_evidence_text(text,work=name):
                                break
                            raw = escaped(text)
                            hits,_ = query.passages(raw)
                            count_lines = {}
                            if counts and event["kind"] in {"plan","approve","submit","request-changes","accept"}:
                                # Use stated counts within one Work. A number in a filename,
                                # version, isolated memo or unreviewed file is insufficient.
                                for line in raw.splitlines():
                                    for number in set(COUNT.findall(line)).intersection(counts):
                                        count_lines.setdefault(number,line)
                            exact = hits and hits[0].score[0] >= 2
                            if not exact and not count_lines:
                                continue
                            pin = {"work":name,"event":event["source"],"sequence":event["sequence"]}
                            if not self.snapshot.agent:
                                pin["open"] = event["open"]
                            source = {"id":location_id(self.lookup.binding,"work-record",pin),"title":label+" 열기"}
                            for number,line in count_lines.items():
                                numeric.setdefault(number,{"role":"document","label":QUANTITY_LABEL,
                                    "text":visible(line)[:300],"sources":[source]})
                            if not exact:
                                continue
                            passage = hits[0]
                            line = raw.splitlines()[passage.line-1][passage.start:passage.end]
                            choices.append(((passage.score[0],*passage.score[2:4]),{"role":"document","label":label,
                                            "text":visible(line),"sources":[source]}))
                    if counts and len(numeric)==len(counts):
                        seen = set()
                        for number in counts:
                            row = numeric[number]
                            identity = row["sources"][0]["id"],row["text"]
                            if identity not in seen:
                                choices.append(((1,2,0),row))
                                seen.add(identity)
                    if name in self.snapshot.credential_withheld_work:
                        continue
                    if current:
                        begin = first_file if ordinal == first_work else 0
                        for index_file, path in enumerate(current["files"][begin:],begin):
                            if self.spent():
                                self.snapshot.search_incomplete.add("work-scan-limit")
                                position = ordinal * WORK_FILE_POSITION + index_file
                                if position > start and not self.snapshot.agent:
                                    self.snapshot.work_scan_next = position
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
                    title_score = max([query.score(title),query.score(name),*[query.score(line) for line in [*facts,*terms]]])
                    choices.sort(key=lambda item:item[0],reverse=True)
                    if not choices and title_score[0]<2:
                        continue
                    if not choices and not current and facts:
                        label = "계획과 목표"
                        sample = next((event for page in pages for event in page["items"] if event["kind"]=="plan"),None)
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
                    if journey := self.journey(name,selected,direct,pages):
                        matched["journey"] = journey
                    if name in self.active and not private and not self.snapshot.agent:
                        matched["work_next_action"] = visible(escaped(self.active[name]["next_action"]))
                    matched["work_state"] = state
                    score = max([title_score,*[value for value,_ in choices]])
                    rows.append(((score[0],0,*score[1:],1,1),matched))
                except (RecordError,OSError):
                    self.snapshot.search_incomplete.add("work-record-unavailable")
            require(store.root().ref == root.ref,"list-changed")
        return rows
