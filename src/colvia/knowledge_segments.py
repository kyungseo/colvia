"""Bounded local text windows, released only after full source verification."""
from codecs import BOM_UTF8, getincrementaldecoder
from hashlib import sha256
import heapq
from time import monotonic

from .codec import RecordError, require
from .knowledge_longtext import LINE_BREAK, excerpt, nearby_lines
from .knowledge_match import MATCH_LIMIT

CHUNK_BYTES = 64 * 1024
WINDOW_CHARS = 64 * 1024
# Enough lookahead for the largest accepted search query if a line must be split.
LOOKAHEAD_CHARS = 64 * 1024


def stream_chunks(stream):
    return iter(lambda: stream.read(CHUNK_BYTES), b"")


class Verification:
    def __init__(self, boundary, path, *, strip_bom=False, deadline=None, checkpoint=None):
        self.boundary = boundary
        self.path = path
        self.sha = sha256()
        self.size = 0
        self.decoder = getincrementaldecoder("utf-8-sig" if strip_bom else "utf-8")()
        self.deadline = deadline
        self.checkpoint = checkpoint
        self.hashes = [(kind, sha256(), sha256(BOM_UTF8)) for kind in (b"\n", b"\r\n", b"\r")] if boundary.digests else []
        self.pending_cr = False
        self.preamble = bytearray()
        self.first = True

    def check_time(self):
        if self.checkpoint:
            self.checkpoint()
        if self.deadline is not None:
            require(monotonic() < self.deadline, "knowledge-segment-read-limit")

    def update(self, raw):
        self.check_time()
        self.sha.update(raw)
        self.size += len(raw)
        require(b"\0" not in raw,"knowledge-document-invalid-text")
        if self.hashes:
            self.update_variants(raw)
        return self.decoder.decode(raw, final=False)

    def update_variants(self, raw, *, end=False):
        if self.first:
            self.preamble.extend(raw)
            if len(self.preamble)<len(BOM_UTF8) and not end:
                return
            raw = bytes(self.preamble).removeprefix(BOM_UTF8)
            self.preamble.clear()
            self.first = False
        if self.pending_cr:
            raw = b"\r" + raw
        self.pending_cr = raw.endswith(b"\r") and not end
        if self.pending_cr:
            raw = raw[:-1]
        lines = raw.replace(b"\r\n",b"\n").replace(b"\r",b"\n")
        for separator,plain,bom in self.hashes:
            block = lines.replace(b"\n",separator)
            plain.update(block)
            bom.update(block)

    def finish(self):
        digest = self.sha.hexdigest()
        self.boundary.check(self.path,digest)
        if self.hashes:
            self.update_variants(b"",end=True)
            for _,plain,bom in self.hashes:
                require(plain.hexdigest() not in self.boundary.digests and
                        bom.hexdigest() not in self.boundary.digests,"knowledge-protected-path")
        return digest


def scan(chunks, path, boundary, *, search=None, target=None, automatic=False,
         strip_bom=False, deadline=None, checkpoint=None):
    """Rank passages or collect one page while checking every byte of this source."""
    from .knowledge_scope import check_automatic_text

    boundary.check(path)
    verified = Verification(boundary,path,strip_bom=strip_bom,deadline=deadline,checkpoint=checkpoint)
    buffer = ""
    first_line = 1
    page = 0
    selected = None
    initial = ""
    best = []
    count = 0

    def consume(*, final=False):
        nonlocal buffer, first_line, page, selected, initial, count
        while buffer and (len(buffer)>WINDOW_CHARS+LOOKAHEAD_CHARS or final):
            if len(buffer)<=WINDOW_CHARS:
                cut = len(buffer)
                split_line = False
            else:
                ending = max((match.end() for match in LINE_BREAK.finditer(buffer,0,WINDOW_CHARS)),default=0)
                split_line = not ending
                cut = ending or WINDOW_CHARS
                if cut<len(buffer) and buffer[cut-1:cut+1]=="\r\n":
                    cut += 1
            owned = buffer[:cut]
            text = owned
            if split_line:
                require(not automatic,"knowledge-document-line-review")
                tail = buffer[cut:cut+LOOKAHEAD_CHARS]
                ending = LINE_BREAK.search(tail)
                text += tail[:ending.start() if ending else len(tail)]
            if page == 0:
                initial = owned[:600]
            if automatic:
                check_automatic_text(owned,path)
            if page == target:
                selected = {"page":page,"document":owned,"match_document":text,"window_line":first_line}
            if search and search.score(text)[0]:
                hits, total = search.passages(text)
                if split_line:
                    hits = [hit for hit in hits if hit.start<cut]
                    total = len(hits)
                nearby = nearby_lines(text,(hit.line for hit in hits))
                for passage in hits:
                    start = passage.start
                    end = passage.end
                    snippet = excerpt(nearby,passage.line,start,end)
                    if snippet is None:
                        continue
                    score = (*passage.score[:7],1-first_line-passage.line,-start)
                    rank = (score,-page,-passage.line,-start)
                    row = dict(page=page,line=first_line+passage.line-1,relative=passage.line,
                               start=start,end=end,heading=passage.heading,score=score,method=passage.mode,
                               excerpt=snippet[0],context=dict(snippet[1],start=first_line+snippet[1]["start"]-1))
                    item = (rank,count,row)
                    count += 1
                    if len(best)<MATCH_LIMIT:
                        heapq.heappush(best,item)
                    elif item[:2]>best[0][:2]:
                        heapq.heapreplace(best,item)
                count += max(0,total-len(hits))
            first_line += sum(1 for _ in LINE_BREAK.finditer(owned))
            buffer = buffer[cut:]
            page += 1

    try:
        for raw in chunks:
            buffer += verified.update(raw)
            consume()
        buffer += verified.decoder.decode(b"",final=True)
        consume(final=True)
    except UnicodeError as exc:
        raise RecordError("knowledge-document-invalid-text") from exc
    result = dict(sha256=verified.finish(),size=verified.size,initial=initial,parts=page,
                  matches=[item[2] for item in sorted(best,reverse=True)],match_count=count)
    verified.check_time()
    if selected is not None:
        result.update(selected)
    return result
