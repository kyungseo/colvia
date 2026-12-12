"""Preview explicitly selected project documents before publishing the local catalog."""
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from time import monotonic
import os
from pathlib import Path

from .codec import RecordError, canonical_bytes, require
from .knowledge_folders import folder_document, folder_files, folder_pin
from .knowledge_protection import ProtectedSources
from .knowledge import (DOCUMENT_COUNT, DOCUMENT_LIMIT, DOCUMENT_SCAN_BYTES, PROFILE_LIMIT, allowed_location, decode_text, document_path,
                        document_bytes, load_json, managed_lookup, profile_path, publish_catalog, validate, visible)


from .knowledge_scope import Scope, automatic_candidate, check_automatic_text

MAX_SELECTIONS = 100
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

    def add(self, path, protected, boundary, *, automatic=False):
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
        if len(self.documents) >= DOCUMENT_COUNT:
            self.omitted(path, f"문서 한도 {DOCUMENT_COUNT}건")
            return
        if self.read_bytes >= DOCUMENT_SCAN_BYTES:
            self.omitted(path,"읽기 한도 · 작은 폴더나 필요한 문서만 지정하세요.")
            return
        try:
            pinned = document_path(str(path))
            raw, identity = document_bytes(pinned,min(DOCUMENT_LIMIT,DOCUMENT_SCAN_BYTES-self.read_bytes))
            self.read_bytes += len(raw)
            digest = sha256(raw).hexdigest()
            boundary.check_contents(pinned,raw,digest)
            text = decode_text(raw)
            if automatic:
                check_automatic_text(text,pinned)
        except (RecordError, OSError) as exc:
            message = exc.code if isinstance(exc, RecordError) else "읽을 수 없거나 경로가 달라졌습니다."
            if message == "knowledge-document-too-large":
                message += f" · 파일당 {DOCUMENT_LIMIT // 1024**2} MiB. 필요한 절을 별도 Markdown 문서로 지정하세요."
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
           mark_suggested=False):
    require((agent_work or agent_clear or folders or files) and len(folders)+len(files) <= MAX_SELECTIONS,
            "knowledge-selection-limit")
    require(not agent or (files and not folders),"knowledge-agent-explicit-files-required")
    require(not agent_clear or not (agent or agent_work or folders or files),"knowledge-agent-selection-conflict")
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
        if scope.blocked(root,path):
            selection.omitted("[제외된 자료]","knowledge-scope-excluded")
            continue
        old_id = paths.get(os.path.normcase(str(path)))
        before = selection.read_bytes
        refreshed = Selection(read_bytes=before)
        refreshed.add(path,entry.home.root,boundary,automatic=mark_suggested)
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
    new_folders = [folder_pin(root,physical(folder)) for folder in folders]
    tracked.update({pin["path"]:pin for pin in new_folders})
    require(len(tracked) <= 32,"knowledge-selection-limit")
    members, problems = folder_files(root,new_folders,deadline=monotonic()+3,
        blocked=lambda path:scope.blocked(root,path) or not automatic_candidate(path,root))
    follow = Selection(list(selection.documents),read_bytes=selection.read_bytes)
    for path,_ in members:
        if os.path.normcase(str(path)) not in paths and path not in direct:
            follow.add(path,entry.home.root,boundary,automatic=True)
    for problem in sorted(set(problems)):
        follow.omitted("[폴더]",problem)
    selection.include.extend(follow.include)
    selection.exclude.extend(follow.exclude)
    old_grants = set(old.get("agent_docs",[])) - set(changed_ids)
    grant_docs = [] if agent_clear else sorted(old_grants | (set(selected_ids) if agent else set()))
    grant_work = not agent_clear and (old.get("agent_work") is True or agent_work)
    manifest = {"binding":list(binding),"prior":sha256(previous).hexdigest() if previous is not None else None,
                "selection":asdict(selection),"followed_pins":follow.pins,"folders":list(tracked.values()),
                "agent_docs":grant_docs,"agent_work":grant_work,"scope":scope.as_dict()}
    basis = sha256(canonical_bytes(manifest)).hexdigest()
    state = "preview"
    if receipt is not None:
        require(receipt == basis and (selection.include or new_folders or agent_work or agent_clear), "knowledge-selection-stale")
        require(managed_lookup(entry, project_root)[2] == binding, "knowledge-binding-changed")
        notices = []
        missed = sum(row["reason"].startswith("미추출") for row in selection.exclude)
        if missed:
            notices.append(f"미추출 {missed}건 · 원본 제목·판·쪽 또는 슬라이드를 기록한 Markdown 발췌를 지정하세요.")
        other = len(selection.exclude) - missed
        if other:
            notices.append(f"등록 제외 {other}건 · 등록 미리보기에서 이유를 확인하세요.")
        publish_catalog(entry.home.root, project, instance, entry.home.files,
                        dict(catalog, documents=selection.documents), selection.pins,
                        expected_previous=previous, notices=notices, folders=tracked.values(),
                        agent_docs=grant_docs,agent_work=grant_work,scope=scope.as_dict())
        state = "registered"
    return {"kind": "knowledge-selection", "state": state, "receipt": basis,
            "include": selection.include, "exclude": selection.exclude,
            "registered":len(follow.documents),"followed_folders":list(tracked),
            "agent_documents":len(grant_docs),"agent_work":grant_work}
