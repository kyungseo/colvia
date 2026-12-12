"""Read current members of an approved, physically pinned project folder."""
from hashlib import sha256
import os
from pathlib import Path

from .codec import RecordError, require
from .platforms.observation_port import location

MAX_ENTRIES = 8192


def folder_pin(root, folder):
    root, folder = Path(root), Path(folder)
    require(folder.is_relative_to(root) and folder.resolve(strict=True)==folder and folder.is_dir(),
            "knowledge-selection-folder-outside-project")
    require(not any(part.startswith(".") for part in folder.relative_to(root).parts),"knowledge-selection-folder-hidden")
    observed = location(folder)
    return {"path":folder.relative_to(root).as_posix(),"identity":[str(observed.volume),str(observed.file_id)]}


def folder_files(root, pins, *, deadline=None, blocked=lambda _: False):
    from time import monotonic
    queue = []
    problems = []
    for pin in pins:
        try:
            require(type(pin) is dict and set(pin)=={"path","identity"} and isinstance(pin["path"],str)
                    and ".." not in Path(pin["path"]).parts,"knowledge-selection-stale")
            folder = Path(root)/pin["path"]
            if blocked(folder):
                continue
            require(folder_pin(root,folder)==pin,"knowledge-selection-stale")
            queue.append((folder,pin))
        except (RecordError,OSError):
            problems.append("folder-unavailable")
    seen = set()
    count = 0
    files = []
    while queue:
        folder,pin = queue.pop()
        try:
            if folder in seen:
                continue
            seen.add(folder)
            require(folder_pin(root,Path(root)/pin["path"])==pin,"knowledge-selection-stale")
            require(folder.resolve(strict=True)==folder,"knowledge-document-alias")
            with os.scandir(folder) as iterator:
                items = []
                for item in iterator:
                    count += 1
                    if count > MAX_ENTRIES or (deadline is not None and monotonic() >= deadline):
                        return files, [*problems,"folder-scan-limit"]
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
                    files.append((path,pin))
        except (RecordError,OSError):
            problems.append("folder-unavailable")
    return files, problems


def folder_document(path):
    key = "file-" + sha256(os.fsencode(path)).hexdigest()[:26]
    return {"id":key,"path":str(path)}
