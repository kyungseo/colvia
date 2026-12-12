"""Manage project-scoped knowledge sources with the existing profile and selector."""
from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path
import re
from time import monotonic
from unicodedata import normalize

from .codec import RecordError, canonical_bytes, require
from .knowledge_folders import folder_pin
from .knowledge_protection import ProtectedSources

FOLDER_LIMIT = 32
EXCLUSION_LIMIT = 96
DEFAULT_FOLDERS = {"doc", "docs", "documentation", "meetings", "minutes", "notes",
                   "회의", "회의록", "문서", "기록", "기획"}
PRIVATE_SEGMENTS = {"credentials", "secrets", "private", "confidential", "raw", "originals",
                    "restored", "pseudonym-work", "auth", "기밀", "원본", "원복본", "대응표", "인증정보"}
PRIVATE_NAMES = {"credentials", "secrets", "auth", "token", "tokens", "names", "mapping", "restored",
                 "원복본", "대응표", "인증정보"}
SIMPLE_HINT = re.compile(r"[\w][\w -]{0,47}", re.UNICODE)


def source_key(kind, name):
    return kind + "-" + sha256(os.fsencode(name)).hexdigest()[:18]


def relative_name(value):
    require(isinstance(value, str) and 0 < len(value) <= 240
            and not any(char in value for char in "\\\0:\r\n")
            and all(ord(char)>=32 and ord(char)!=127 for char in value)
            and all(part not in ("", ".", "..") and not part.startswith(".")
                    and part.rstrip(" .")==part for part in value.split("/")),
            "knowledge-scope-relative-path")
    return value


def path_key(path):
    return normalize("NFC",ProtectedSources.path_key(path)).replace("\\", "/").rstrip("/")


def inside(path, parent):
    key = path_key(path)
    root = path_key(parent)
    return key == root or key.startswith(root+"/")


def automatic_candidate(path, root):
    relative = path.relative_to(root)
    return not (
        any(part.startswith(".") or part.casefold() in PRIVATE_SEGMENTS for part in relative.parts)
        or path.stem.casefold() in PRIVATE_NAMES
        or path.stem.casefold().replace("_", "-").startswith(("credentials-", "secrets-", "private-key", "access-token"))
    )


def check_automatic_text(text,path):
    from .credentials import category
    require(not any(category(line,path.name) for line in text.splitlines()),"knowledge-protected-path")


@dataclass
class Scope:
    paused: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    suggested: bool = False

    @classmethod
    def read(cls, raw):
        require(isinstance(raw, dict) and set(raw) <= {"paused", "excluded", "suggested"},
                "knowledge-scope-invalid")
        paused, excluded, suggested = raw.get("paused", []), raw.get("excluded", []), raw.get("suggested", False)
        require(type(paused) is list and len(paused) <= FOLDER_LIMIT and type(excluded) is list
                and len(excluded) <= EXCLUSION_LIMIT and type(suggested) is bool,"knowledge-scope-invalid")
        return cls([relative_name(value) for value in paused], [relative_name(value) for value in excluded], suggested)

    def blocked(self, root, path):
        return any(inside(path, root/value) for value in (*self.paused, *self.excluded))

    def as_dict(self):
        return dict(paused=self.paused, excluded=self.excluded, suggested=self.suggested)


def has_document(folder, root):
    from .knowledge import DOCUMENT_LIMIT
    queue = [(folder,0)]
    remaining = 192
    while queue and remaining:
        parent,depth = queue.pop()
        try:
            with os.scandir(parent) as entries:
                for item in entries:
                    remaining -= 1
                    if remaining < 0:
                        break
                    path = Path(item.path)
                    if item.is_symlink() or not automatic_candidate(path,root):
                        continue
                    if item.is_file(follow_symlinks=False) and path.suffix.lower() in {".md",".txt",".json"}:
                        info=item.stat(follow_symlinks=False)
                        if info.st_nlink==1 and info.st_size<=DOCUMENT_LIMIT and info.st_mode&0o444:
                            return True
                    elif depth < 2 and item.is_dir(follow_symlinks=False):
                        queue.append((path,depth+1))
        except OSError:
            continue
    return False


def public_label(path, root):
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name


def prune_catalog(catalog, keep):
    documents = [doc for doc in catalog["documents"] if doc["id"] in keep]
    topics = [topic for topic in catalog.get("topics",[]) if all(
        spec["document"] in keep for row in topic["rows"] for spec in
        [*row["sources"], *([row["claim"]] if "claim" in row else [])])
        and all(spec["document"] in keep for spec in topic.get("related",[]))]
    return dict(catalog, documents=documents, topics=topics)


def candidate_sources(home, root):
    from .knowledge import allowed_location
    boundary = ProtectedSources(home.root,home.files)
    choices = []
    with os.scandir(root) as items:
        for number,item in enumerate(items):
            if number >= 2048:
                break
            path = Path(item.path)
            try:
                relative_name(item.name)
                if not automatic_candidate(path,root) or path.resolve(strict=True) != path:
                    continue
                boundary.check(path)
                allowed_location(path,home.root)
                directory = item.is_dir(follow_symlinks=False)
                default = (item.name.casefold() in DEFAULT_FOLDERS and has_document(path,root)) if directory else item.name.casefold() in {
                    "readme.md","readme.txt","readme.ko.md"}
                if directory or default and item.is_file(follow_symlinks=False):
                    choices.append(dict(path=item.name, kind="folder" if directory else "file", suggested=default))
            except (OSError,RecordError):
                continue
    return sorted(choices,key=lambda row:(not row["suggested"],row["path"].casefold(),row["path"]))


def initial_source_suggestions(home, root):
    return [row["path"] for row in candidate_sources(home,root) if row["suggested"]]


class ScopeManager:
    """A browser can only propose and confirm changes to this connection's local profile."""

    def __init__(self, entry, project_root, binding):
        self.entry = entry
        self.root = project_root
        self.binding = binding

    def context(self):
        from .knowledge import load_json, managed_lookup
        from .knowledge_select import read_previous

        lookup, workspace, _ = managed_lookup(self.entry,self.root,expected=self.binding)
        previous = read_previous(self.entry,self.binding[0])
        profile = load_json(previous) if previous is not None else {}
        require(not profile or (profile.get("project"),profile.get("instance")) == self.binding[:2],
                "knowledge-binding-changed")
        return lookup,workspace,previous,profile

    def hints(self, names):
        require(type(names) is list and len(names) <= 12 and
                all(type(name) is str and SIMPLE_HINT.fullmatch(name) for name in names),"knowledge-scope-invalid-hints")
        _, root, _, _ = self.context()
        wanted = {normalize("NFC",name).casefold() for name in names}
        return [row["path"] for row in candidate_sources(self.entry.home,root)
                if row["kind"] == "folder" and normalize("NFC",row["path"]).casefold() in wanted]

    def suggestion_names(self):
        _, root, _, profile = self.context()
        if Scope.read(profile.get("scope",{})).suggested:
            return []
        known = {pin["path"] for pin in profile.get("folders",[])}
        known.update(public_label(Path(doc["path"]),root) for doc in profile.get("catalog",{}).get("documents",[]))
        return [row["path"] for row in candidate_sources(self.entry.home,root) if row["suggested"] and row["path"] not in known]

    def suggest(self):
        return bool(self.suggestion_names())

    def subfolders(self, root, folders, scope):
        from .knowledge import allowed_location
        result = []
        inspected = 0
        for pin in folders:
            parent = root/pin["path"]
            try:
                if folder_pin(root,parent)!=pin or scope.blocked(root,parent):
                    continue
                with os.scandir(parent) as children:
                    for child in children:
                        inspected += 1
                        if inspected>256 or len(result)>=64:
                            return sorted(result)
                        path=Path(child.path)
                        if child.is_dir(follow_symlinks=False) and automatic_candidate(path,root) and not scope.blocked(root,path):
                            allowed_location(path,self.entry.home.root)
                            result.append(path.relative_to(root).as_posix())
            except (RecordError,OSError):
                continue
        return sorted(set(result))

    def view(self, preferred=()):
        lookup,root,_,profile = self.context()
        snapshot = lookup.snapshot()
        scope = Scope.read(profile.get("scope",{}))
        tracked = {item["path"] for item in profile.get("folders",[])}
        from .knowledge import QUERY_SECONDS

        # The management view must not expose labels or identifiers for documents
        # search refuses, including a previously selected copy now protected by hash.
        direct = []
        unavailable = 0
        snapshot.query_deadline = monotonic()+QUERY_SECONDS
        for key, groups in snapshot.membership.items():
            if "files" not in groups:
                continue
            document = snapshot.file(key)
            snapshot.cache.pop(key)
            if "content" not in document:
                unavailable += 1
                continue
            path = Path(snapshot.documents[key]["path"])
            direct.append(dict(id=key,label=public_label(path,root)))
        rows = snapshot.scope_rows()
        for row in rows:
            if row["id"] == "files":
                row.update(count=len(direct),partial=bool(snapshot.search_incomplete))
        if unavailable:
            snapshot.notices.append("개별 지정 문서 일부를 확인할 수 없습니다. 접근·교체·보호·조회 한도를 확인하세요.")
        direct_names = {path_key(doc["path"]) for doc in profile.get("catalog",{}).get("documents",[])}
        choices = [row for row in candidate_sources(self.entry.home,root) if row["path"] not in tracked
                   and path_key(root/row["path"]) not in direct_names]
        return dict(sources=rows, choices=choices, exclusions=scope.excluded, notices=snapshot.notices,
                    subfolders=self.subfolders(root,profile.get("folders",[]),scope),
                    direct=direct, first=not scope.suggested, preferred=tuple(preferred),
                    agent_docs=len(profile.get("agent_docs",[])), agent_work=profile.get("agent_work") is True)

    def preview(self, operation, choices):
        from .knowledge import allowed_location, visible
        from .knowledge_select import select

        _,root,previous,profile = self.context()
        scope = Scope.read(profile.get("scope",{}))
        folders = {item["path"]:item for item in profile.get("folders",[])}
        catalog = profile.get("catalog",{"version":1,"documents":[]})
        pins = profile.get("pins",{})
        include, omitted = (), ()
        remaining = []
        require(type(choices) is list and 0 < len(choices) <= FOLDER_LIMIT,"knowledge-selection-limit")
        if operation == "add":
            candidates = {row["path"]:row for row in candidate_sources(self.entry.home,root)}
            selected_folders,selected_files = [],[]
            for item in dict.fromkeys(choices):
                path=root/relative_name(item)
                require(automatic_candidate(path,root),"knowledge-protected-path")
                allowed_location(path,self.entry.home.root)
                if candidates.get(item,{}).get("kind") == "file":
                    selected_files.append(path)
                else:
                    folder_pin(root,path)
                    selected_folders.append(path)
            result=select(self.entry,root,selected_folders,selected_files, mark_suggested=True)
            include=tuple(public_label(Path(path),root) for path in result["include"])
            omitted=tuple(row["reason"] for row in result["exclude"])
            data=dict(folders=[os.fspath(path) for path in selected_folders],
                      files=[os.fspath(path) for path in selected_files], receipt=result["receipt"])
        else:
            require(len(choices)==1,"knowledge-scope-invalid")
            value=choices[0]
            if operation in ("pause","resume","remove"):
                name=relative_name(value)
                require(name in folders,"knowledge-scope-unknown-source")
                if operation=="pause":
                    scope.paused=sorted(set(scope.paused)|{name})
                else:
                    scope.paused=[item for item in scope.paused if item!=name]
                    if operation=="remove":
                        del folders[name]
                        if any(inside(Path(doc["path"]),root/name) for doc in catalog["documents"]):
                            remaining.append("개별 지정 문서")
                        remaining.extend(other for other in folders if inside(root/other,root/name)
                                         or inside(root/name,root/other))
            elif operation in ("exclude","include"):
                name=relative_name(value)
                if operation=="exclude":
                    path=root/name
                    require(any(inside(path,root/folder) and path_key(path)!=path_key(root/folder)
                                for folder in folders),"knowledge-scope-unknown-source")
                    require(automatic_candidate(path,root),"knowledge-protected-path")
                    allowed_location(path,self.entry.home.root)
                    folder_pin(root,path)
                    scope.excluded=sorted(set(scope.excluded)|{name})
                else:
                    require(name in scope.excluded,"knowledge-scope-unknown-source")
                    scope.excluded=[item for item in scope.excluded if item!=name]
            elif operation=="remove-file":
                require(value in pins,"knowledge-scope-unknown-source")
                keep=set(pins)-{value}
                document=next(doc for doc in catalog["documents"] if doc["id"]==value)
                remaining=[name for name in folders if inside(Path(document["path"]),root/name)]
                catalog=prune_catalog(catalog,keep)
                pins={key:pin for key,pin in pins.items() if key in keep}
            else:
                require(operation=="later","knowledge-scope-invalid")
            scope.suggested=True
            allow=[doc["id"] for doc in catalog["documents"] if doc["id"] in profile.get("agent_docs",[])
                   and not scope.blocked(root,Path(doc["path"]))]
            data=dict(catalog=catalog,pins=pins,folders=list(folders.values()),scope=scope.as_dict(),
                      notices=profile.get("notices",[]),agent_docs=allow,agent_work=profile.get("agent_work") is True)
            Scope.read(data["scope"])
        return dict(operation=operation,choices=list(map(visible,choices)),before=previous,
                    data=data,include=include,omitted=omitted,remaining=remaining,
                    digest=sha256(canonical_bytes([operation,choices,data])).hexdigest())

    def apply(self, preview):
        from .knowledge import publish_catalog
        from .knowledge_select import select

        _,root,previous,_=self.context()
        require(previous==preview["before"],"knowledge-selection-stale")
        if preview["operation"]!="add":
            require(self.preview(preview["operation"],preview["choices"])["digest"]==preview["digest"],
                    "knowledge-selection-stale")
        proposal=preview["data"]
        if preview["operation"]=="add":
            return select(self.entry,root,list(map(Path,proposal["folders"])),list(map(Path,proposal["files"])),
                          receipt=proposal["receipt"],mark_suggested=True)
        return publish_catalog(self.entry.home.root,*self.binding[:2],self.entry.home.files,
                               expected_previous=previous,**proposal)
