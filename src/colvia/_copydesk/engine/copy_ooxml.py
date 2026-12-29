"""Read selected parts of a bounded transitional OOXML package, entirely in memory."""
from collections import Counter
from contextlib import contextmanager
import io
import os
import posixpath
import re
import stat
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET

from .copy_names import PreviewError

BASE = "http://schemas.openxmlformats.org/"
R = "{" + BASE + "officeDocument/2006/relationships}"
REL = "{" + BASE + "package/2006/relationships}"
RT = BASE + "officeDocument/2006/relationships/"
W = "{" + BASE + "wordprocessingml/2006/main}"
S = "{" + BASE + "spreadsheetml/2006/main}"
P = "{" + BASE + "presentationml/2006/main}"
A = "{" + BASE + "drawingml/2006/main}"
LIMIT = 8 * 1024**2
_MAX_PACKAGE_ENTRIES = 2048
_MAX_PACKAGE_EXPANDED = 64 * 1024**2
FORMATS = {"xlsx": ("xl/workbook.xml", S+"workbook"), "docx": ("word/document.xml", W+"document"),
           "pptx": ("ppt/presentation.xml", P+"presentation")}


class OfficeResourceLimit(PreviewError):
    pass


def _resource_limit():
    return OfficeResourceLimit('원본 Office 파일의 안전한 처리 한도를 넘었습니다.',
                               'The Office document exceeds safe extraction limits.')


def unsupported():
    return PreviewError("선택한 Office 내용을 해석하지 못했습니다. 저장을 중단합니다.",
                        "Could not interpret the selected Office content. Saving stopped.")


def on(value):
    return value in ("true", "1", "on")


class OmissionCounts(Counter):
    def __init__(self):
        super().__init__()
        self.locations = {}
        # Extracted line number -> (original slide number, note to append after selection).
        self.slide_notes = {}
        self.section_lines = {}


class Package:
    def __init__(self, archive, kind):
        self.archive = archive
        self.bytes_read = 0
        self.counts = OmissionCounts()
        self.used = set()
        self.relationships = {}
        entries = archive.infolist()
        self.names = {e.filename for e in entries}
        if len(entries) > _MAX_PACKAGE_ENTRIES or sum(e.file_size for e in entries) > _MAX_PACKAGE_EXPANDED:
            raise _resource_limit()
        if len(entries) != len(self.names):
            raise unsupported()
        for e in entries:
            path = e.filename.lower()
            if e.file_size > (4 * LIMIT if path.startswith(("ppt/media/", "word/media/", "xl/media/"))
                              and not path.endswith((".xml",".rels")) else LIMIT):
                raise _resource_limit()
            if (e.flag_bits & 1 or path.startswith("/") or "\\" in path
                    or ".." in path.split("/") or any(t in path for t in ("vbaproject","activex/","encryptedpackage","drm/"))):
                raise unsupported()
        types = self.xml("[Content_Types].xml")
        if any(any(t in el.get("ContentType","").lower() for t in ("macroenabled","vba","activex","rightsmanagement")) for el in types):
            raise unsupported()
        self.start, tag = FORMATS[kind]
        rootref = self.rels("")
        if [path for typ,path in rootref.values() if typ == RT+"officeDocument"] != [self.start]:
            raise unsupported()
        self.main = self.xml(self.start)
        if self.main.tag != tag:
            raise unsupported()

    def omit(self, reason, location):
        self.counts[reason] += 1
        locations=self.counts.locations.setdefault(reason,[])
        if location not in locations and len(locations)<30:
            locations.append(location)

    def xml(self, path):
        self.used.add(path)
        size = self.archive.getinfo(path).file_size
        self.bytes_read += size
        if size > LIMIT or self.bytes_read > _MAX_PACKAGE_EXPANDED:
            raise _resource_limit()
        data = self.archive.read(path)
        if b"\x00" in data or re.search(br"<!\s*(?:DOCTYPE|ENTITY)",data,re.I):
            raise unsupported()
        return ET.fromstring(data.decode("utf-8-sig"))

    def rels(self, path):
        if path in self.relationships:
            return self.relationships[path]
        folder, name = posixpath.split(path)
        f = posixpath.join(folder,"_rels",name+".rels")
        rows = {}
        if f in self.names:
            for item in self.xml(f):
                if item.tag != REL+"Relationship": raise unsupported()
                if item.get("TargetMode") == "External":
                    self.counts["external"] += 1
                    continue
                dest = item.attrib["Target"]
                dest = posixpath.normpath(dest[1:] if dest.startswith("/") else posixpath.join(folder,dest))
                ident = item.attrib["Id"]
                if ident in rows: raise unsupported()
                rows[ident] = item.attrib["Type"], dest
        self.relationships[path] = rows
        return rows

    def target(self, path, ident, kind):
        typ, name = self.rels(path)[ident]
        if typ != RT+kind or name not in self.names: raise unsupported()
        return name

    def _notes_category(self, path):
        # A blank notes page often includes a slide number and footer fields.
        # Only inspect text presence. Never retain the notes or field contents.
        try:
            notes = self.xml(path)
        except OfficeResourceLimit:
            raise
        except (ET.ParseError, UnicodeError, PreviewError):
            return "unread_notes"
        if notes.tag != P+"notes":
            return "unread_notes"
        ignored = set()
        for shape in notes.iter(P+"sp"):
            ph = shape.find("./"+P+"nvSpPr/"+P+"nvPr/"+P+"ph")
            if ph is not None and ph.get("type") in {"sldImg","sldNum","hdr","ftr","dt"}:
                ignored.update(shape.iter(A+"t"))
        return "notes" if any(node not in ignored and (node.text or "").strip()
                              for node in notes.iter(A+"t")) else None

    def extras(self, *, legacy_omissions=False):
        patterns = [
            ("extra_text","word/footnotes|word/endnotes"),("thumbnail","docprops/thumbnail|docprops/thumb"),("properties","docprops/"),
            ("custom","customxml/"),("comments","comments|threadedcomment|/persons/|commentauthors|/people"),
            ("embedding","/embeddings/"),("pivot","/pivotcache/"),("external_cache","/externallinks/|/connections.xml|/querytables/"),
            ("chart","/charts/"),("notes","/notesslides/"),("master","/slidemasters/|/slidelayouts/"),
        ]
        for path in self.names:
            if path.endswith(".rels") and path not in self.used:
                for item in self.xml(path):
                    if item.get("TargetMode") == "External": self.counts["external"] += 1
        for path in self.names-self.used:
            if path.endswith("/") or path.endswith(".rels"): continue
            if re.fullmatch(r"(?:word|ppt|xl)/theme/theme[0-9]+\.xml",path) or path in {
                "xl/calcChain.xml","word/fontTable.xml","word/webSettings.xml","word/numbering.xml",
                "ppt/viewProps.xml","ppt/presProps.xml","ppt/tableStyles.xml"}:
                continue
            category = next((k for k,p in patterns if re.search(p,path.lower())), "other")
            if not legacy_omissions and self.start == "ppt/presentation.xml":
                if re.fullmatch(r"ppt/notesMasters/notesMaster[0-9]+\.xml",path):
                    category = "master"
                elif re.fullmatch(r"ppt/printerSettings/printerSettings[0-9]+\.bin",path):
                    category = "properties"
                elif category == "notes":
                    category = self._notes_category(path)
                    if not category:
                        continue
            if category=="comments":
                lower=path.lower()
                if any(token in lower for token in ("authors","/persons/","/people")):
                    self.counts["properties"]+=1
                    continue
                try:
                    comments=self.xml(path)
                except ET.ParseError:
                    self.counts["unread_comments"]+=1
                    continue
                count=sum(node.tag.rsplit("}",1)[-1] in {"comment","cm","threadedComment"} for node in comments.iter())
                self.counts["comments" if count else "unread_comments"]+=count or 1
            else:
                self.counts[category] += 1


@contextmanager
def opened(path):
    kind = path.suffix.lower()[1:]
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_size > 4*LIMIT:
                raise unsupported()
            data = stream.read(4*LIMIT+1)
        if len(data)>4*LIMIT: raise unsupported()
        with ZipFile(io.BytesIO(data)) as archive:
            yield Package(archive, kind)
    except OSError:
        raise PreviewError("로컬 파일을 열 수 없습니다.", "Could not open the local file.") from None
    except (RecursionError, TypeError, AttributeError, BadZipFile, KeyError, IndexError, UnicodeError, ET.ParseError, ArithmeticError, ValueError, NotImplementedError) as err:
        if isinstance(err, PreviewError): raise
        raise unsupported() from None
