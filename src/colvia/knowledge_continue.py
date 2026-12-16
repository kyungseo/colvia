"""Selected, revalidated local excerpts with one-time clipboard approval."""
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
        if isinstance(item,dict):
            fields(item,("id","line","query"))
            key,line,query = item["id"],item["line"],item["query"]
            require(type(line) is int and line>0 and bool(checked_query(query)),
                    "knowledge-continue-selection-invalid")
        else:
            key,line,query = item,None,""
        if isinstance(key,str) and key.startswith("text-segment-"):
            raise RecordError("knowledge-large-local-only")
        require(isinstance(key,str) and len(key)<=4096 and key.startswith(PREFIXES),
                "knowledge-continue-selection-invalid")
        selections.append((key,line,query))
    require(len(set(selections))==len(selections),"knowledge-continue-selection-invalid")
    return tuple(selections)


class _MatchedLine:
    """Keep the first reader match only on the selected line."""
    def __init__(self, line):
        self.line = line
        self.excerpt = None

    def setdefault(self, line, excerpt):
        if self.line==line and self.excerpt is None:
            self.excerpt = excerpt


def excerpt_at(raw, pin, line, query, surroundings):
    if line is not None:
        # Use the same match projection as the reader on fresh, authorized text.
        mark = _MatchedLine(line)
        Search(query).passages(raw,matching_lines=mark,line_iter=text_lines(raw))
        match = mark.excerpt
        require(bool(match),"knowledge-continue-source-unavailable")
        nearby = nearby_lines(raw,(line,))
        start = nearby[line].find(match)
        end = start+len(match)
    elif pin is not None:
        line,start,end = (pin[k] for k in ("line","start","end"))
        nearby = nearby_lines(raw,(line,))
    else:
        line = next((number for number,value in enumerate(text_lines(raw),1) if value.strip()),1)
        nearby = nearby_lines(raw,(line,))
        start,end = 0,len(nearby.get(line,""))

    current = nearby.get(line,"")
    if note := acceptance_note(current):
        current = current[:note.start()].rstrip()
        end = min(len(current),end)
    require(0<=start<end<=len(current),"knowledge-continue-source-unavailable")
    # The search can limit the displayed hit inside a long sentence. Expand back
    # to the whole sentence before applying the clipboard transport guard.
    first,last = 0,len(current)
    for boundary in SENTENCE_END.finditer(current):
        if boundary.end() <= start:
            first = boundary.end()
        if boundary.start() >= end:
            last = boundary.start()
            break
    # An opening excerpt without an active search starts at the first sentence.
    if pin is None and not query and (boundary := SENTENCE_END.search(current)):
        last = end = boundary.start()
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
    if surroundings:
        for number, position in ((line-1,0),(line+1,2)):
            context = nearby.get(number,"")
            if note := acceptance_note(context):
                context = context[:note.start()]
            context = visible(context).strip()
            if context and len(context.encode("utf-8")) <= SENTENCE_BYTES//2:
                parts.insert(position, context)
            elif context:
                if position==0:
                    cut_before = True
                else:
                    cut_after = True
    return "\n".join(parts),line,cut_before or cut_after


def safe_record(boundary, path, raw, record):
    require(not credential_evidence_refused(str(path)+"\n"+raw,path.name)
            and not any(credential_evidence_refused(value,path.name)
                        for value in evidence_strings(record)),"knowledge-continue-source-unavailable")
    # Do not copy raw paths among the selected text or presentation fields.
    require(not any(LOCAL_PATH.search(value) for value in evidence_strings(record)),
            "knowledge-continue-source-unavailable")
    return {key:visible(boundary.scrub(value)) if isinstance(value,str) else value
            for key,value in record.items()}


def document_excerpt(lookup, identifier, line, query, surroundings):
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
    quote,line,omitted = excerpt_at(raw,pin,line,query,surroundings)
    record = dict(kind="document",title=title,source=path.name,line=line,
                  excerpt=quote,omitted=omitted,digest=source["sha256"])
    if version := metadata(raw).get("version"):
        record["version"] = version
    return safe_record(snap.boundary,path,raw,record)


def work_excerpt(lookup, identifier, line, query, surroundings):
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
    quote,line,omitted = excerpt_at(raw,passage,line,query,surroundings)
    record = dict(kind="accepted-work",title=value["title"],source=path.name,line=line,
                  excerpt=quote,omitted=omitted,digest=digest,work=spec["id"],revision=spec["revision"],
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
    for identifier,line,query in ids:
        if monotonic()>=deadline and records and allow_batch:
            break
        require(monotonic()<deadline,"knowledge-continue-read-limited")
        with portal_read(deadline,source=identifier):
            lookup,_,_ = managed_lookup(entry,root,expected=binding)
            if identifier.startswith("passage-"):
                record = document_excerpt(lookup,identifier,line,query,surroundings)
                shared = location_pin(lookup.binding,"passage",identifier)["document"] in grants
            else:
                record = work_excerpt(lookup,identifier,line,query,surroundings)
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
        size = sum(len(key.encode("utf-8"))+len(query.encode("utf-8"))+128 for key,_,query in selected)
        ticket = self.pending.put((selected,surroundings,state),size,replaces=replaces)
        return {"ticket":ticket,"items":items,"used":sum(len(item["excerpt"]) for item in items)}

    def confirm(self, manager, ticket):
        match = self.pending.take(ticket)
        require(match is not None,"knowledge-continue-stale")
        ids,surroundings,state = match
        items,current = selected_evidence(manager,ids,surroundings)
        require(compare_digest(state,current),"knowledge-continue-stale")
        return {"items":items}

    def cancel(self, ticket):
        self.pending.take(ticket)
        return {}
