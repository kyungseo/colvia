"""Record-backed document references without inferring decisions from search similarity."""
import os
import re
from urllib.parse import unquote, urlsplit

LINK = re.compile(r"(?<!!)\[([^\]\n]{1,150})\]\(([^\s)\n]{1,900})(?:\s+\"[^\n\"]*\")?\)")
REFERENCE = re.compile(r"(?<![/\w])([A-Z0-9][A-Z0-9_.-]{1,89}\.(?:md|txt|json))(?![\w/])",re.I)
REPLACES = re.compile(r"(?:^|[|·])\s*(?:supersedes|대체 대상)\s*[:：]\s*$",re.I)
SUPERSEDED = re.compile(r"\s*(?:을|를)?\s*(?:대체합니다|대체한다|대체했다)(?:[.!。\s]|$)")
WORK_LINE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?(?:적용 Work|연결 Work|Colvia Work|Work ID)[ \t]*[:：][ \t]*"
                       r"`?([a-zA-Z0-9][a-zA-Z0-9_.-]{0,95})`?"
                       r"(?:[ \t]*[·,][ \t]*(?:수락[ \t]*)?([1-9][0-9]{0,8})판)?[ \t]*$",re.I | re.M)


def work_declarations(content):
    result = []
    for match in WORK_LINE.finditer(content):
        value = {"id":match[1],"line":content.count("\n",0,match.start())+1}
        if match[2]:
            value["revision"] = int(match[2])
        result.append(value)
        if len(result) == 6:
            break
    return result


DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
VERSION = re.compile(r"(?<!\w)v\d+(?:\.\d+){0,2}(?!\w)",re.I)


def metadata(content):
    first = content.split("\n",9)[:8]
    leading = " ".join(line[:180] for line in first if line.strip())[:600]
    result = {}
    for name, expression in (("date",DATE),("version",VERSION)):
        value = expression.search(leading)
        if value:
            result[name] = value[0]
    labeled = "\n".join(first[:4])
    for phrase in ("초안","검토 중","후보","수락","확정"):
        if re.search(r"(?m)^(?:상태\s*[:：]|[^\n]{0,22}·).*?"+phrase,labeled):
            result["written_state"] = phrase
            break
    return result


def references(content, path, keys, names):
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
    if names:
        for ref in REFERENCE.finditer(content):
            target = names.get(ref[1].casefold())
            if target and target not in known and keys.get(path)!=target:
                known.add(target)
                related.append({"document":target,"label":ref[1],"kind":"mention"})
                if len(related) >= 6:
                    break
    return confirmed,related
