"""Selected, revalidated local excerpts with one-time clipboard approval."""
from collections import deque
from hashlib import sha256
from pathlib import Path
import re
from secrets import compare_digest
from time import monotonic

from .codec import RecordError, canonical_bytes, require
from .knowledge import (
    accepted_locator, credential_evidence_refused, evidence_strings, fields,
    load_json, location_pin, managed_lookup, portal_read, read_accepted_locator, read_store, visible,
)
from .knowledge_longtext import lines as text_lines, nearby_lines
from .knowledge_match import SENTENCE_END, Search, checked_query
from .knowledge_protection import ProtectedSources
from .knowledge_preview import PreviewTickets
from .knowledge_relations import acceptance_note, metadata
from .knowledge_select import read_previous

COPY_BATCH_BYTES = 48 * 1024
SENTENCE_BYTES = 16 * 1024
READ_SLICE_SECONDS = 50
PREFIXES = ("passage-", "accepted-", "work-body-")
LOCAL_PATH = re.compile(r"(?:\bfile://|(?<![\w:/])[A-Za-z]:[\\/]|\\\\|(?<![\w:/])/(?:[\w.~-]+/)+)", re.I)


def selection_ids(ids):
    require(type(ids) is list and bool(ids),"knowledge-continue-selection-invalid")
    selections = []
    for item in ids:
        key,line,query,span = item,None,"",None
        if isinstance(item,dict):
            fields(item,("id",),("line","query","span"))
            key = item["id"]
            if "line" in item or "query" in item:
                line,query = item.get("line"),item.get("query")
                require(type(line) is int and line>0 and bool(checked_query(query)),
                        "knowledge-continue-selection-invalid")
            if "span" in item:
                limits = item["span"]
                require(type(limits) is list and len(limits)==2 and all(type(n) is int for n in limits)
                        and 0<=limits[0]<limits[1],"knowledge-continue-selection-invalid")
                span = tuple(limits)
            require(line is not None or span is not None,"knowledge-continue-selection-invalid")
        if isinstance(key,str) and key.startswith("text-segment-"):
            raise RecordError("knowledge-large-local-only")
        require(isinstance(key,str) and len(key)<=4096 and key.startswith(PREFIXES),
                "knowledge-continue-selection-invalid")
        selections.append((key,line,query,span))
    require(len(set(selections))==len(selections),"knowledge-continue-selection-invalid")
    return tuple(selections)


def sentence_spans(value):
    start = 0
    for boundary in SENTENCE_END.finditer(value):
        yield start,boundary.start()
        start = boundary.end()
    yield start,len(value)


def sentence_options(value, start, end, span):
    """Keep offsets in the original line. Never trust rendered Markdown offsets."""
    if span is not None:
        start,end = span
    require(0<=start<end<=len(value),"knowledge-continue-selection-invalid")
    # Keep the selector small even when an entire book is on a single line.
    choices = deque(maxlen=11)
    first = last = None
    whole = (start,end)==(0,len(value))
    for number,(left,right) in enumerate(sentence_spans(value),1):
        choices.append((number,left,right))
        if left<=start<right:
            first = number,left
        if left<end<=right:
            last = number,right
        if first and (last or whole) and number>=first[0]+5:
            break
    if whole and last is None:
        last = 0,len(value)
    require(first is not None and last is not None,"knowledge-continue-selection-invalid")
    if span is not None:
        require(whole or (first[0]==last[0] and span==(first[1],last[1])),
                "knowledge-continue-selection-invalid")
    return first[1],last[1],[list(choice) for choice in choices]


def without_marker(line):
    note = acceptance_note(line)
    return line[:note.start()].rstrip() if note else line


def excerpt_at(raw, pin, line, query, surroundings):
    quote = selected_quote(raw,pin,line,query,surroundings)
    return quote["excerpt"],quote["line"],quote["omitted"]


def selected_quote(raw, pin, line, query, surroundings, span=None):
    if line is not None:
        # Re-rank the selected reader line against the authorized text. Its
        # best hit can fall outside the top results for the whole document.
        hits,_ = Search(query).passages(raw,selected_line=line,line_iter=text_lines(raw))
        require(bool(hits),"knowledge-continue-source-unavailable")
        nearby = nearby_lines(raw,(line,))
        start,end = hits[0].start,hits[0].end
    elif pin is not None:
        line,start,end = (pin[k] for k in ("line","start","end"))
        nearby = nearby_lines(raw,(line,))
    else:
        line = next((number for number,value in enumerate(text_lines(raw),1) if value.strip()),1)
        nearby = nearby_lines(raw,(line,))
        start,end = 0,len(nearby.get(line,""))

    current = without_marker(nearby.get(line,""))
    end = min(len(current),end)
    require(0<=start<end<=len(current),"knowledge-continue-source-unavailable")
    if pin is None and not query:
        end = next(sentence_spans(current))[1]
    first,last,choices = sentence_options(current,start,end,span)
    selected = [first,last]
    if span is not None:
        # A user's explicit selection must fit in full or require a new choice.
        require(len(visible(current[first:last]).encode("utf-8")) <= SENTENCE_BYTES,
                "knowledge-continue-excerpt-too-large")
        start,end = span
    extend_line = surroundings and (first>0 or last<len(current))
    if extend_line:
        # A reason often follows the conclusion on the *same* line. Never
        # leap over it to add unrelated text from a neighbouring line.
        first = next((left for _,left,right in reversed(choices) if right<first),first)
        last = next((right for _,left,right in choices if left>last),last)
    focus = visible(current[first:last])
    cut_before = cut_after = False
    if len(focus.encode("utf-8")) > SENTENCE_BYTES:
        left = visible(current[first:start]).encode("utf-8")
        right = visible(current[end:last]).encode("utf-8")
        match = visible(current[start:end]) if pin is not None or query else ""
        room = (SENTENCE_BYTES-len(match.encode("utf-8"))-8)//2
        require(room>0,"knowledge-continue-source-unavailable")
        cut_before,cut_after = len(left)>room,len(right)>room
        if not match:
            right = focus.encode("utf-8")
            cut_after = True
        focus = (("…" if cut_before else "")+left[-room:].decode("utf-8","ignore")+match
                 +right[:room].decode("utf-8","ignore")+("…" if cut_after else ""))
    parts = [focus]
    location = [line,line]
    if surroundings and not extend_line:
        for number, position in ((line-1,0),(line+1,2)):
            context = without_marker(nearby.get(number,""))
            if not context.strip():
                continue
            spans = sentence_spans(context)
            left,right = deque(spans,maxlen=1)[0] if position==0 else next(spans)
            context = visible(context[left:right])
            if len(context.encode("utf-8")) <= SENTENCE_BYTES//2:
                parts.insert(position, context)
                location[0 if position==0 else 1] = number
            else:
                cut_after = True
    highlight = None
    if not (cut_before or cut_after) and (selected!=[first,last] or location!=[line,line]):
        offset = (len(parts[0])+1 if location[0]!=line else 0) + len(visible(current[first:selected[0]]))
        highlight = [offset,offset+len(visible(current[slice(*selected)]))]
    return dict(excerpt="\n".join(parts),line=line,omitted=cut_before or cut_after,
                span=selected,sentences=choices,width=len(current),lines=location,highlight=highlight)


def safe_record(boundary, path, raw, record):
    require(not credential_evidence_refused(str(path)+"\n"+raw,path.name)
            and not any(credential_evidence_refused(value,path.name)
                        for value in evidence_strings(record)),"knowledge-continue-source-unavailable")
    # Do not copy raw paths among the selected text or presentation fields.
    require(not any(LOCAL_PATH.search(value) for value in evidence_strings(record)),
            "knowledge-continue-source-unavailable")
    return {key:visible(boundary.scrub(value)) if isinstance(value,str) else value
            for key,value in record.items()}


def document_excerpt(lookup, identifier, line, query, surroundings, span=None):
    snap = lookup.snapshot(source=identifier)
    source = snap.open_passage(identifier)
    require("excerpt" in source and source.get("status") in {"verified","edited"},
            "knowledge-continue-source-unavailable")
    pin = location_pin(lookup.binding,"passage",identifier)
    key = pin["document"]
    file = snap.file(key)
    path = Path(source["path"])
    raw = file["content"]
    catalog = snap.documents[key]
    # The catalog title is an input to the ordinary agent disclosure check too.
    heading = raw[:152].partition("\n")[0]
    title = catalog.get("title") or (heading[2:].strip() if heading.startswith("# ") and len(heading)<152 else "")
    title = title or path.name
    quote = selected_quote(raw,pin,line,query,surroundings,span)
    record = dict(kind="document",title=title,source=path.name,**quote,digest=source["sha256"])
    if version := metadata(raw).get("version"):
        record["version"] = version
    return safe_record(snap.boundary,path,raw,record)


def work_excerpt(lookup, identifier, line, query, surroundings, span=None):
    from .project_status import accepted_result
    from .work import WorkService

    passage = None
    if identifier.startswith("work-body-"):
        passage = location_pin(lookup.binding,"work-body",identifier)
        fields(passage,("work","path","revision","decision","submission","sha256","line","start","end","heading"))
        work = {name:passage[name] for name in ("revision","decision","submission")}
        work["id"] = passage["work"]
        identifier = accepted_locator(work,passage["path"])
    spec = read_accepted_locator(identifier)
    require(not spec.get("previous"),"knowledge-work-selection-changed")
    with read_store(lookup.authority) as store:
        require((store.project,store.instance)==lookup.binding,"knowledge-binding-changed")
        service = WorkService(store,lookup.workspace)
        pin = {"work":spec["id"],"revision":spec["revision"],"submission":spec["submission"],"knowledge":True}
        value = accepted_result(service,**pin)
        require(value["decision"]==spec["decision"],"knowledge-work-selection-changed")
        require(not value.get("pseudonym"),"knowledge-pseudonym-local-only")
        value = accepted_result(service,path=spec["path"],**pin)
    require(value["decision"]==spec["decision"] and not value.get("pseudonym"),"knowledge-work-selection-changed")
    after = value["content"]["after"]
    raw = after.get("text")
    require(after.get("display")!="too-large","knowledge-large-local-only")
    require(raw is not None and after.get("exists"),"knowledge-continue-source-unavailable")
    body = raw.encode("utf-8")
    digest = sha256(body).hexdigest()
    require(digest==after["sha256"],"knowledge-work-content-mismatch")
    path = lookup.workspace.root/spec["path"]
    boundary = ProtectedSources(lookup.home,lookup.files)
    boundary.check_contents(path,body,digest)
    if passage is not None:
        require(digest==passage["sha256"] and all(type(passage[k]) is int for k in ("line","start","end")),
                "knowledge-work-selection-changed")
    quote = selected_quote(raw,passage,line,query,surroundings,span)
    record = dict(kind="accepted-work",title=value["title"],source=path.name,**quote,digest=digest,work=spec["id"],revision=spec["revision"],
                  submission=spec["submission"],decision=spec["decision"])
    return safe_record(boundary,path,raw,record)


def selected_evidence(manager, ids, surroundings, *, allow_batch=False):
    deadline = monotonic()+READ_SLICE_SECONDS
    entry,root,binding = manager.entry,manager.root,manager.binding
    profile = read_previous(entry,binding[0])
    state = load_json(profile) if profile is not None else {}
    grants = set(state.get("agent_docs",[]))
    shared_work = state.get("agent_work") is True
    records = []
    selected_auth = []
    size = 0
    for identifier,line,query,span in ids:
        if monotonic()>=deadline and records and allow_batch:
            break
        require(monotonic()<deadline,"knowledge-continue-read-limited")
        with portal_read(deadline,source=identifier):
            lookup,_,_ = managed_lookup(entry,root,expected=binding)
            if identifier.startswith("passage-"):
                record = document_excerpt(lookup,identifier,line,query,surroundings,span)
                shared = location_pin(lookup.binding,"passage",identifier)["document"] in grants
            else:
                record = work_excerpt(lookup,identifier,line,query,surroundings,span)
                shared = shared_work
        require(bool(record["excerpt"].strip()),"knowledge-continue-source-unavailable")
        weight = sum(len(record[name].encode("utf-8")) for name in ("title","source","excerpt"))
        if records and size+weight > COPY_BATCH_BYTES and allow_batch:
            break
        records.append(record)
        selected_auth.append(shared)
        size += weight
    require(profile==read_previous(entry,binding[0]),"knowledge-continue-stale")
    fingerprint = sha256(canonical_bytes([records,selected_auth])).hexdigest()
    return records,fingerprint


class Confirmation:
    """Independent local previews that re-check their own selected content."""
    def __init__(self):
        self.pending = PreviewTickets(8 * 1024 * 1024)

    def preview(self, manager, ids, surroundings=False, *, replaces=None):
        require(type(surroundings) is bool,"knowledge-continue-selection-invalid")
        ids = selection_ids(ids)
        items,state = selected_evidence(manager,ids,surroundings,allow_batch=True)
        selected = ids[:len(items)]
        size = sum(len(key.encode("utf-8"))+len(query.encode("utf-8"))+128 for key,_,query,_ in selected)
        ticket = self.pending.put((selected,surroundings,state),size,replaces=replaces)
        return {"ticket":ticket,"items":items,"used":sum(len(item["excerpt"]) for item in items)}

    def confirm(self, manager, ticket):
        match = self.pending.take(ticket)
        require(match is not None,"knowledge-continue-stale")
        ids,surroundings,state = match
        items,current = selected_evidence(manager,ids,surroundings)
        require(compare_digest(state,current),"knowledge-continue-stale")
        require(not any(item["omitted"] for item in items),"knowledge-continue-excerpt-too-large")
        return {"items":items}

    def cancel(self, ticket):
        self.pending.take(ticket)
        return {}
