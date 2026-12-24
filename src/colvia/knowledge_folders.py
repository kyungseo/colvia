"""Read current members of an approved, physically pinned project folder."""
from hashlib import sha256
import os
from pathlib import Path

from .codec import RecordError, require
from .platforms.observation_port import location

MAX_ENTRIES = 8192


FORMATS = {"markdown":".md","text":".txt","json":".json"}
ALL_FORMATS = frozenset(FORMATS.values())


def selected_formats(choices):
    require(all(value in FORMATS for value in choices),"knowledge-folder-format")
    return sorted({FORMATS[value] for value in choices}|{".md"})


def folder_formats(pin):
    return pin.get("formats",ALL_FORMATS)


def folder_pin(root, folder, *, external=False, formats=None, protected=None):
    root, folder = Path(root), Path(folder)
    if external and os.name=="nt":
        from .storage.windows import local_path

        local_path(folder)
    require(folder.is_absolute() and ".." not in folder.parts and len(str(folder))<=1024
            and all(ord(char)>=32 and ord(char)!=127 for char in str(folder))
            and folder.resolve(strict=True)==folder and folder.is_dir(),
            "knowledge-selection-folder-unavailable")
    if external:
        from .knowledge import allowed_location
        from .knowledge_scope import automatic_candidate, inside
        require(protected is not None and not inside(folder,root) and not inside(root,folder)
                and not inside(Path.home(),folder) and not inside(Path(protected),folder)
                and automatic_candidate(folder,Path(folder.anchor)), "knowledge-selection-folder-outside-project")
        allowed_location(folder,protected)
        name = str(folder)
    else:
        require(folder.is_relative_to(root),"knowledge-selection-folder-outside-project")
        require(not any(part.startswith(".") for part in folder.relative_to(root).parts),"knowledge-selection-folder-hidden")
        name = folder.relative_to(root).as_posix()
    observed = location(folder)
    pin = {"path":name,"identity":[str(observed.volume),str(observed.file_id)]}
    if external:
        pin["external"] = True
    if formats is not None:
        require(type(formats) is list and formats and all(type(value) is str and value in ALL_FORMATS for value in formats)
                and formats==sorted(set(formats)), "knowledge-folder-format")
        pin["formats"] = formats
    return pin


def approved_folder(root, pin, *, protected=None):
    require(type(pin) is dict and {"path","identity"} <= set(pin) <= {"path","identity","external","formats"}
            and isinstance(pin["path"],str), "knowledge-selection-stale")
    path = Path(pin["path"])
    external = pin.get("external") is True
    require(path.is_absolute()==external and ".." not in path.parts,"knowledge-selection-stale")
    folder = Path(root)/path
    require(folder_pin(root,folder,external=external,formats=pin.get("formats"),protected=protected)==pin,
            "knowledge-selection-stale")
    return folder


def folder_files(root, pins, *, deadline=None, blocked=lambda _: False, protected=None, preview=False):
    from time import monotonic
    queue = []
    problems = []
    for pin in pins:
        try:
            folder = approved_folder(root,pin,protected=protected)
            if blocked(folder):
                continue
            queue.append((folder,pin))
        except (RecordError,OSError):
            problems.append("folder-unavailable")
    seen = set()
    emitted = set()
    count = 0
    files = []
    while queue:
        folder,pin = queue.pop()
        try:
            identity = folder,pin["path"]
            if identity in seen:
                continue
            seen.add(identity)
            approved_folder(root,pin,protected=protected)
            require(folder.resolve(strict=True)==folder,"knowledge-document-alias")
            with os.scandir(folder) as iterator:
                items = []
                for item in iterator:
                    count += 1
                    if count > MAX_ENTRIES or (deadline is not None and monotonic() >= deadline):
                        problems.append("folder-scan-limit")
                        break
                    items.append(item)
            for item in sorted(items,key=lambda row:(row.name.casefold(),row.name)):
                path = Path(item.path)
                if blocked(path) or item.name.startswith(".") or item.is_symlink():
                    problems.append("folder-entry-excluded")
                elif item.is_dir(follow_symlinks=False):
                    if path.resolve(strict=True)==path:
                        queue.append((path,pin))
                    else:
                        problems.append("folder-entry-excluded")
                elif item.is_file(follow_symlinks=False):
                    if path not in emitted and (preview or pin.get("formats") is None or path.suffix.lower() in folder_formats(pin)):
                        emitted.add(path)
                        files.append((path,pin))
        except (RecordError,OSError):
            problems.append("folder-unavailable")
        if "folder-scan-limit" in problems:
            break
    return files, problems


def folder_document(path):
    key = "file-" + sha256(os.fsencode(path)).hexdigest()[:26]
    return {"id":key,"path":str(path)}


class FolderIndex:
    """A disposable metadata index for one approved folder scope."""

    def __init__(self):
        self.key = None
        self.directories = {}
        self.rows = ()

    @staticmethod
    def stamp(folder):
        state = folder.stat(follow_symlinks=False)
        return state.st_dev,state.st_ino,state.st_mtime_ns,state.st_ctime_ns

    def matches(self, key):
        if self.key != key:
            return False
        try:
            return all(self.stamp(path) == stamp for path,stamp in self.directories.items())
        except OSError:
            return False


def search_window(root, pins, *, offset, limit, blocked, index=None, rules=(), protected=None, preview=False):
    """Enumerate the requested window of supported names in deterministic order.

    Offsets count candidate names, including unreadable members. Validate a
    document again when reading it; no directory listing grants access to bytes.
    """
    root = Path(root)
    approved = []
    problems = set()
    for pin in sorted(pins, key=lambda pin: pin["path"]):
        folder = root / pin["path"]
        try:
            if blocked(folder):
                continue
            approved_folder(root,pin,protected=protected)
            if not any(folder.is_relative_to(parent) and set(folder_formats(pin))<=set(folder_formats(other))
                       for parent,other in approved):
                approved.append((folder,pin))
        except (RecordError, OSError):
            problems.add("folder-unavailable")

    key = (root, tuple((folder,tuple(pin["identity"]),tuple(sorted(folder_formats(pin)))) for folder,pin in approved),
           rules,preview)
    if index is not None and index.matches(key):
        rows = index.rows[offset:offset + limit + 1]
        return list(rows[:limit]), problems, len(rows) > limit

    directories = {}

    def candidates(folder, pin, covered):
        try:
            require(folder.resolve(strict=True)==folder, "knowledge-document-alias")
            if index is not None:
                directories[folder] = index.stamp(folder)
            with os.scandir(folder) as entries:
                items = sorted(entries, key=lambda item: (item.name.casefold(),item.name))
            for item in items:
                path = Path(item.path)
                if item.name.startswith(".") or blocked(path) or item.is_symlink():
                    if preview:
                        problems.add("folder-entry-excluded")
                    continue
                if item.is_dir(follow_symlinks=False):
                    yield from candidates(path,pin,covered)
                elif ((preview or path.suffix.lower() in folder_formats(pin)) and item.is_file(follow_symlinks=False)
                      and not any(path.is_relative_to(parent) and (preview or path.suffix.lower() in formats)
                                  for parent,formats in covered)):
                    yield path, pin
        except (OSError, RecordError, RecursionError):
            problems.add("folder-unavailable")

    from itertools import islice
    rows = (item for index_,(folder,pin) in enumerate(approved)
            for item in candidates(folder,pin,[(parent,folder_formats(other)) for parent,other in approved[:index_]
                                               if folder.is_relative_to(parent)]))
    if index is not None:
        # Save names only. The cap is for reuse memory, not the search scope.
        entries = tuple(islice(rows,120_001))
        if len(entries) <= 120_000 and not problems:
            index.directories = directories
            index.key = key
            index.rows = entries
        else:
            index.key = None
            index.directories = {}
            index.rows = ()
        from itertools import chain
        rows = chain(entries,rows)
    segment = list(islice(rows,offset,offset + limit + 1))
    return segment[:limit], problems, len(segment) > limit
