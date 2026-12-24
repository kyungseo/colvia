"""Preview explicitly selected project documents before publishing the local catalog."""
from dataclasses import asdict, dataclass, field
from hashlib import sha256
import os
from pathlib import Path

from .codec import RecordError, canonical_bytes, require
from .knowledge_folders import folder_document, folder_formats, folder_pin, search_window, selected_formats
from .knowledge_protection import ProtectedSources
from .knowledge import (DOCUMENT_COUNT, DOCUMENT_LIMIT, DOCUMENT_SCAN_BYTES, PROFILE_LIMIT, allowed_location, decode_text, document_path,
                        document_read, load_json, managed_lookup, profile_path, publish_catalog, validate, visible)


from .knowledge_scope import Scope, automatic_candidate, check_automatic_text
from .knowledge_longtext import lines, text_limit

FOLDER_PREVIEW_PAGE = 24
FORMATS = {".md", ".txt", ".json"}
UNEXTRACTED = {".pdf", ".pptx"}


@dataclass
class Selection:
    documents: list = field(default_factory=list)
    pins: dict = field(default_factory=dict)
    include: list = field(default_factory=list)
    exclude: list = field(default_factory=list)
    read_bytes: int = 0

    def omitted(self, path, reason):
        self.exclude.append({"path": visible(str(path)), "reason": reason})

    def add(self, path, protected, boundary, *, automatic=False, agent=False, formats=None):
        try:
            boundary.check(path)
            allowed_location(path,protected)
        except (RecordError, OSError) as exc:
            message = exc.code if isinstance(exc, RecordError) else "읽을 수 없거나 경로가 달라졌습니다."
            self.omitted("[보호 자료]" if message == "knowledge-protected-path" else path,message)
            return
        if path.suffix.lower() in UNEXTRACTED:
            self.omitted(path, "미추출 · 원본 제목·판·페이지 또는 슬라이드를 적은 Markdown 발췌를 지정하세요.")
            return
        if path.suffix.lower() not in FORMATS:
            self.omitted(path, "지원 형식은 Markdown·텍스트·JSON입니다.")
            return
        if formats is not None and path.suffix.lower() not in formats:
            self.omitted(path,"knowledge-folder-format-not-selected")
            return
        if len(self.documents) >= DOCUMENT_COUNT:
            self.omitted(path, f"문서 한도 {DOCUMENT_COUNT}건")
            return
        if self.read_bytes >= DOCUMENT_SCAN_BYTES:
            self.omitted(path,"읽기 한도 · 작은 폴더나 필요한 문서만 지정하세요.")
            return
        limit = DOCUMENT_LIMIT if agent else text_limit(path,DOCUMENT_LIMIT)
        try:
            pinned = document_path(str(path))
            selected = document_read(pinned,limit,boundary,budget=DOCUMENT_SCAN_BYTES-self.read_bytes,
                                     agent=agent,automatic=automatic)
            self.read_bytes += selected["size"]
            digest,identity = selected["sha256"],selected["identity"]
            if not selected.get("segmented"):
                text = decode_text(selected["raw"])
                if automatic:
                    line_iter = lines(text) if selected["long"] else None
                    check_automatic_text(text,pinned,line_iter=line_iter)
        except (RecordError, OSError) as exc:
            message = exc.code if isinstance(exc, RecordError) else "읽을 수 없거나 경로가 달라졌습니다."
            if message == "knowledge-document-too-large":
                maximum = limit if agent else DOCUMENT_SCAN_BYTES
                message += f" · 이번 읽기 범위 {maximum // 1024**2} MiB. 필요한 절을 별도 Markdown 문서로 지정하세요."
            self.omitted("[보호 자료]" if message == "knowledge-protected-path" else path,message)
            return
        item = folder_document(pinned)
        self.documents.append(item)
        self.pins[item["id"]] = {"identity": identity, "sha256": digest}
        self.include.append(visible(str(pinned)))


def read_previous(entry, project):
    try:
        return entry.home.files.read(profile_path(entry.home.root, project), PROFILE_LIMIT)
    except FileNotFoundError:
        return None


def select(entry, project_root, folders, files, *, receipt=None, agent=False, agent_work=False, agent_clear=False,
           mark_suggested=False, external_folders=(), folder_choices=(), preview_from=0):
    require(agent_work or agent_clear or folders or files or external_folders,"knowledge-selection-limit")
    require(type(preview_from) is int and 0<=preview_from<=2**31-1
            and (preview_from==0 or folders or external_folders),"knowledge-selection-limit")
    require(not agent or (files and not folders and not external_folders),"knowledge-agent-explicit-files-required")
    require(not agent_clear or not (agent or agent_work or folders or files or external_folders),"knowledge-agent-selection-conflict")
    _, workspace, binding = managed_lookup(entry, project_root)
    root = workspace.resolve(strict=True)
    require(project_root.resolve(strict=True) == root, "knowledge-selection-project-root-required")
    project, instance, _ = binding
    previous = read_previous(entry, project)
    old = load_json(previous) if previous is not None else {}
    if old.get("instance") != instance:
        old = {}
    catalog = validate(old.get("catalog", {"version": 1, "documents": []}))
    scope = Scope.read(old.get("scope",{}))
    require(not mark_suggested or not (agent or agent_work or agent_clear),"knowledge-scope-invalid")
    scope.suggested = scope.suggested or mark_suggested
    blocked = scope.blocker(root)
    selection = Selection(list(catalog["documents"]), dict(old.get("pins", {})))
    paths = {os.path.normcase(item["path"]): item["id"] for item in selection.documents}

    def physical(path):
        return path if path.is_absolute() else root / path

    boundary = ProtectedSources(entry.home.root,entry.home.files)
    tracked = {pin["path"]:pin for pin in old.get("folders",[])}
    direct = sorted({physical(path) for path in files},key=lambda item:(str(item).casefold(),str(item)))
    selected_ids = []
    changed_ids = []
    for path in direct:
        if blocked(path):
            selection.omitted("[제외된 자료]","knowledge-scope-excluded")
            continue
        old_id = paths.get(os.path.normcase(str(path)))
        before = selection.read_bytes
        refreshed = Selection(read_bytes=before)
        refreshed.add(path,entry.home.root,boundary,automatic=mark_suggested,agent=agent)
        selection.read_bytes = refreshed.read_bytes
        selection.exclude.extend(refreshed.exclude)
        if not refreshed.pins:
            continue
        new = refreshed.documents[0]
        key = old_id or new["id"]
        if old_id is None:
            if len(selection.documents) >= DOCUMENT_COUNT:
                selection.omitted(path,f"문서 한도 {DOCUMENT_COUNT}건 · 필요한 폴더나 문서만 지정하세요.")
                continue
            selection.documents.append(new)
        pin = refreshed.pins[new["id"]]
        if selection.pins.get(key) != pin:
            changed_ids.append(key)
        selection.pins[key] = pin
        selection.include.extend(refreshed.include)
        selected_ids.append(key)
    formats = selected_formats(folder_choices)
    new_folders = [folder_pin(root,physical(folder),formats=formats) for folder in folders]
    for folder in external_folders:
        boundary.check(folder)
        new_folders.append(folder_pin(root,folder,external=True,formats=formats,protected=entry.home.root))
    # A new default must never narrow a previously approved registration.
    if not folder_choices:
        for pin in new_folders:
            previous_pin = tracked.get(pin["path"])
            if previous_pin is not None:
                if "formats" in previous_pin:
                    pin["formats"] = previous_pin["formats"]
                else:
                    pin.pop("formats",None)
    tracked.update({pin["path"]:pin for pin in new_folders})
    members, problems, more = search_window(root,new_folders,offset=preview_from,limit=FOLDER_PREVIEW_PAGE,
        blocked=lambda path:blocked(path) or not automatic_candidate(path,root),
        protected=entry.home.root,preview=True)
    follow = Selection()
    direct_paths = set(direct)
    following = preview_from+len(members) if more else None
    for offset,(path,pin) in enumerate(members,preview_from):
        if os.path.normcase(str(path)) in paths or path in direct_paths:
            continue
        formats = set(folder_formats(pin))
        for other in new_folders:
            if other is not pin and path.is_relative_to(root/other["path"]):
                formats.update(folder_formats(other))
        if path.suffix.lower() in formats:
            try:
                size = path.stat(follow_symlinks=False).st_size
            except OSError:
                size = 0  # The actual read below reports the unavailable file.
            if (len(follow.documents)>=DOCUMENT_COUNT or follow.read_bytes>=DOCUMENT_SCAN_BYTES or
                    size<=DOCUMENT_SCAN_BYTES<follow.read_bytes+size):
                following = offset
                break
        follow.add(path,entry.home.root,boundary,automatic=True,formats=formats)
    for problem in sorted(problems):
        follow.omitted("[폴더]",problem)
    folder_preview_partial = following is not None or preview_from>0 or "folder-unavailable" in problems
    excluded = [*selection.exclude, *follow.exclude]
    # The receipt pins the folder identities, formats and the page the user reviewed.
    selection.include.extend(follow.include)
    selection.exclude.extend(follow.exclude)
    old_grants = set(old.get("agent_docs",[])) - set(changed_ids)
    grant_docs = [] if agent_clear else sorted(old_grants | (set(selected_ids) if agent else set()))
    grant_work = not agent_clear and (old.get("agent_work") is True or agent_work)
    manifest = {"binding":list(binding),"prior":sha256(previous).hexdigest() if previous is not None else None,
                "selection":asdict(selection),"followed_pins":follow.pins,"folders":list(tracked.values()),
                "agent_docs":grant_docs,"agent_work":grant_work,"scope":scope.as_dict(),"folder_preview_from":preview_from}
    basis = sha256(canonical_bytes(manifest)).hexdigest()
    state = "preview"
    if receipt is not None:
        require(receipt == basis and (selection.include or new_folders or agent_work or agent_clear), "knowledge-selection-stale")
        require(managed_lookup(entry, project_root)[2] == binding, "knowledge-binding-changed")
        notices = []
        missed = sum(row["reason"].startswith("미추출") for row in excluded)
        if missed:
            notices.append(f"미추출 {missed}건 · 원본 제목·판·쪽 또는 슬라이드를 기록한 Markdown 발췌를 지정하세요.")
        other = len(excluded) - missed
        if other:
            detail = "등록 미리보기에서 이유를 확인하세요."
            if any(row["reason"]=="knowledge-document-invalid-text" for row in excluded):
                detail += " UTF-8 확인 필요"
            notices.append(f"등록 제외 {other}건 · {detail}")
        publish_catalog(entry.home.root, project, instance, entry.home.files,
                        dict(catalog, documents=selection.documents), selection.pins,
                        expected_previous=previous, notices=notices, folders=tracked.values(),
                        agent_docs=grant_docs,agent_work=grant_work,scope=scope.as_dict())
        state = "registered"
    return {"kind": "knowledge-selection", "state": state, "receipt": basis,
            "include": selection.include, "exclude": excluded, "folder_preview_partial":folder_preview_partial,
            "folder_preview_next":following, "folder_preview_from":preview_from,
            "registered":len(selection.documents)+len(follow.documents),"followed_folders":list(tracked),
            "agent_documents":len(grant_docs),"agent_work":grant_work}
