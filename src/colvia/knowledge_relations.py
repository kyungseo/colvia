"""Record-backed document references without inferring decisions from search similarity."""
import os
import re
from urllib.parse import unquote, urlsplit

from .codec import RecordError
from .tree import logical_path

LINK = re.compile(r"(?<!!)\[([^\]\n]{1,150})\]\(([^\s)\n]{1,900})(?:\s+\"[^\n\"]*\")?\)")
EXTENSION = re.compile(r"\.(?:md|txt|json)", re.I)
REFERENCE = re.compile(r"(?<![/\w])([A-Z0-9][A-Z0-9_.-]{1,89}\.(?:md|txt|json))(?![\w/])",re.I)
REPLACES = re.compile(r"(?:^|[|·])\s*(?:supersedes|대체 대상)\s*[:：]\s*$",re.I)
SUPERSEDED = re.compile(r"\s*(?:을|를)?\s*(?:대체합니다|대체한다|대체했다)(?:[.!。\s]|$)")
WORK_LINE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?(?:적용 Work|연결 Work|Colvia Work|Work ID)[ \t]*[:：][ \t]*"
                       r"`?([a-zA-Z0-9][a-zA-Z0-9_.-]{0,95})`?"
                       r"(?:[ \t]*[·,][ \t]*(?:(?:수락[ \t]*)?([1-9][0-9]{0,8})판|accepted revision[ \t]+([1-9][0-9]{0,8})))?[ \t]*$",re.I | re.M)


ACCEPTANCE_NOTE = re.compile(
    r"<!--\s*colvia-acceptance:\s*([a-f0-9]{64})(?:\s*\|\s*([^\r\n]{1,240}?))?\s*-->[ \t]*$",
)


CODE_FENCE = re.compile(r"^\s*(\x60{3,}|~{3,})")
COMMENT = re.compile(r"<!--(?:[\s\S]*?-->|[\s\S]*$)")


def declared_markdown(content):
    """Mask examples while retaining offsets for real declaration citations."""
    if "<!--" in content:
        content = COMMENT.sub(lambda block: re.sub(r"[^\r\n]"," ",block[0]),content)
    if chr(96)*3 not in content and "~~~" not in content and ">" not in content:
        return content
    marker = None
    active = []
    for line in content.splitlines(keepends=True):
        match = CODE_FENCE.match(line)
        masked = marker is not None or match is not None or line.lstrip().startswith(">")
        if match:
            fence = match[1]
            if marker is None:
                marker = fence
            elif fence[0] == marker[0] and len(fence) >= len(marker) and not line[match.end():].strip():
                marker = None
        active.append(re.sub(r"[^\r\n]"," ",line) if masked else line)
    return "".join(active)


def acceptance_note(line):
    note = ACCEPTANCE_NOTE.search(line) if "<!--" in line else None
    return note if note and WORK_LINE.fullmatch(line[:note.start()]) else None


def display_work_references(value):
    """Omit recognized acceptance metadata from human-readable excerpts."""
    if "<!--" not in value:
        return value
    displayed = []
    fence = None
    for raw in value.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        if marker := CODE_FENCE.match(line):
            boundary = marker[1]
            if fence is None:
                fence = boundary
            elif boundary[0] == fence[0] and len(boundary) >= len(fence) and not line[marker.end():].strip():
                fence = None
        if fence is None and (note := acceptance_note(line)):
            raw = line[:note.start()].rstrip() + raw[len(line):]
        displayed.append(raw)
    return "".join(displayed)


def work_declarations(content):
    if not any(prefix in content for prefix in ("적용 Work","연결 Work","Colvia Work","Work ID")):
        return []
    declarations = declared_markdown(content)
    result = []
    for match in WORK_LINE.finditer(declarations):
        value = {"id":match[1],"line":declarations.count("\n",0,match.start())+1}
        if revision := match[2] or match[3]:
            value["revision"] = int(revision)
        original = content[match.start():match.end()]
        if note := acceptance_note(original):
            path = note[2].strip() if note[2] is not None else None
            try:
                if path is None or logical_path(path) == path:
                    value["proof"] = {"decision":note[1],"path":path}
            except RecordError:
                pass
        result.append(value)
        if len(result) == 6:
            break
    return result


DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
VERSION = re.compile(r"(?<!\w)v\d+(?:\.\d+){0,2}(?!\w)",re.I)


DOCUMENT_TYPES = {
    "plan":"plan", "계획":"plan", "brief":"brief", "작업 개요":"brief",
    "decision":"decision", "결정 기록":"decision", "review":"review", "검토 의견":"review",
    "proposal":"proposal", "검토안":"proposal", "progress":"progress", "진행 기록":"progress",
    "resolution":"resolution", "문제 해결 기록":"resolution",
    "retrospective":"retrospective", "회고":"retrospective", "handoff":"handoff", "인계":"handoff",
}
TYPE_LINE = re.compile(r"^(?:Document type|문서 종류)\s*[:：]\s*(.+?)\s*$",re.I)
STATUS_LINE = re.compile(r"^(?:Status|문서 상태|상태)\s*[:：]\s*(draft|current|final|superseded|in review|초안|현행|확정|대체됨|검토 중)\s*$",re.I)


def metadata(content):
    first = content.split("\n",9)[:8]
    leading = " ".join(line[:180] for line in first if line.strip())[:600]
    result = {}
    for name, expression in (("date",DATE),("version",VERSION)):
        value = expression.search(leading)
        if value:
            result[name] = value[0]
    title = first[0].removeprefix("# ").strip() if first and first[0].startswith("# ") else ""
    declared = declared_markdown("\n".join(line[:320] for line in first)).splitlines()
    kinds = {DOCUMENT_TYPES[match[1].strip().casefold()] for line in declared
             if (match := TYPE_LINE.fullmatch(line)) and match[1].strip().casefold() in DOCUMENT_TYPES}
    if not kinds and title:
        name = re.split(r"\s+[·—]\s+|:\s+",title,maxsplit=1)[0].casefold()
        if name in DOCUMENT_TYPES:
            kinds = {DOCUMENT_TYPES[name]}
    if len(kinds)==1:
        result["document_type"] = kinds.pop()
    statuses = {match[1].casefold() for line in declared if (match := STATUS_LINE.fullmatch(line))}
    if len(statuses)==1:
        result["written_state"] = statuses.pop()
        return result
    if statuses:
        return result
    labeled = "\n".join(declared[:4])
    for phrase in ("초안","검토 중","후보","수락","확정"):
        if re.search(r"(?m)^(?:상태\s*[:：]|[^\n]{0,22}·).*?"+phrase,labeled):
            result["written_state"] = phrase
            break
    return result


def references(content, path, keys, names):
    content = declared_markdown(content)
    confirmed, related = [], []
    known = set()
    line_no = 1
    last = 0
    for link in LINK.finditer(content):
        line_no += content.count("\n",last,link.start())
        last = link.start()
        try:
            url = urlsplit(link[2])
        except ValueError:
            continue
        if url.scheme not in ("","file") or url.netloc or not url.path:
            continue
        try:
            destination = type(path)(os.path.normpath(path.parent / unquote(url.path)))
        except (OSError,ValueError):
            continue
        target = keys.get(destination)
        if not target or destination == path or target in known:
            continue
        known.add(target)
        start = content.rfind("\n",0,link.start())+1
        end = content.find("\n",link.end())
        end = len(content) if end < 0 else end
        prefix = content[start:link.start()]
        suffix = content[link.end():end]
        relation = "supersedes" if REPLACES.search(prefix) or SUPERSEDED.match(suffix) else "reference"
        confirmed.append({"document":target,"label":link[1],"line":line_no,"kind":relation,
                          "anchor":unquote(url.fragment)[:150]})
        if len(confirmed) >= 12:
            break
    if names and EXTENSION.search(content):
        for ref in REFERENCE.finditer(content):
            target = names.get(ref[1].casefold())
            if target and target not in known and keys.get(path)!=target:
                known.add(target)
                related.append({"document":target,"label":ref[1],"kind":"mention"})
                if len(related) >= 6:
                    break
    return confirmed,related
