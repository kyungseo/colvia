"""Bounded, offline PDF text extraction in an owner-side child."""

import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
from time import monotonic

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..pseudonym_limits import MAX_PDF_PAGES, SOURCE_LIMIT
from .windows_pseudonym_work import ERROR

_EXTRACT_LIMIT = 1024 * 1024
_PAGE_IDLE_SECONDS = 25
_PROGRESS = b'page '
_RESULT = b'result\n'
_LIMIT_EXIT = {3:'pdf-pages',4:'pdf-output',5:'pdf-unreadable',6:'pdf-no-text',7:'pdf-password'}


class PdfResourceLimit(RecordError):
    def __init__(self, code, pages=None):
        super().__init__(code)
        self.pages = pages
_SPAWN = ("import sys; sys.path[:0] = [sys.argv[2], sys.argv[1]]; "
          "from colvia.platforms.pdf_owner_text import main; sys.exit(main())")


def _lib():
    return Path(__file__).resolve().parents[2]


def available():
    lib = _lib()
    return ((lib/'colvia'/'_copydesk'/'pdf_regions.py').is_file()
            and (lib/'pdf_deps'/'pdfplumber'/'__init__.py').is_file())


def extract(source, checkpoint, *, with_sections=False, legacy=False, language="ko"):
    require(available() and type(source) is bytes and 0 < len(source) <= SOURCE_LIMIT, ERROR)
    lib = _lib()
    environment = {}
    if sys.platform == 'win32' and os.environ.get('SystemRoot'):
        environment['SystemRoot'] = os.environ['SystemRoot']
    checkpoint()
    try:
        with subprocess.Popen(
            [sys.executable,'-I','-B','-c',_SPAWN,str(lib),str(lib/'pdf_deps'),
             'legacy' if legacy else language],
            cwd=lib,env=environment,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL) as child:
            code, output, pages = _read_worker(child, source, checkpoint)
    except OSError:
        raise RecordError(ERROR) from None
    checkpoint()
    if code in _LIMIT_EXIT:
        if code == 3:
            require(0 < len(output) <= 24 and output.isdigit(), ERROR)
            total = int(output)
            require(total > MAX_PDF_PAGES, ERROR)
            pages = (0,total)
        else:
            require(not output, ERROR)
        raise PdfResourceLimit(_LIMIT_EXIT[code],pages)
    require(code == 0 and pages and pages[0] == pages[1] and 0 < len(output) <= _EXTRACT_LIMIT, ERROR)
    report = decode_canonical(output)
    require(type(report) is dict and report.keys() == {'text','notes','sections'}
            and type(report['text']) is str and type(report['notes']) is list, ERROR)
    notes = {}
    for entry in report['notes']:
        require(type(entry) is list and len(entry) == 3 and type(entry[0]) is int and entry[0] > 0
                and type(entry[1]) is int and entry[1] > 0 and type(entry[2]) is str
                and entry[0] not in notes, ERROR)
        notes[entry[0]] = (entry[1],entry[2])
    sections = report['sections']
    require(type(sections) is list and len(sections)==pages[1]
            and all(type(line) is int and line > 0 for line in sections)
            and sections==sorted(set(sections)),ERROR)
    if with_sections:
        return report['text'],notes,{line:('page',number) for number,line in enumerate(sections,1)}
    return report['text'],notes


def _read_worker(child, source, checkpoint):
    # Windows pipes are not selectable. Bound the mailbox by the number of
    # possible page notices and the final payload, and join after closing the
    # isolated worker so no thread can outlive a failed extraction.
    frames = Queue(MAX_PDF_PAGES + 3)

    def feed():
        try:
            with child.stdin:
                child.stdin.write(source)
        except OSError:
            pass  # The final exit and payload still have to match the protocol.

    def collect():
        try:
            for _ in range(MAX_PDF_PAGES + 2):
                line = child.stdout.readline(64)
                if line == _RESULT:
                    frames.put(child.stdout.read(_EXTRACT_LIMIT + 1))
                    return
                if not line.startswith(_PROGRESS) or not line.endswith(b'\n'):
                    break
                frames.put((line,monotonic()))
        except OSError:
            pass
        frames.put(None)

    writer, reader = Thread(target=feed), Thread(target=collect)
    writer.start()
    reader.start()
    pages = None
    deadline = monotonic() + _PAGE_IDLE_SECONDS
    try:
        while True:
            try:
                frame = frames.get(timeout=max(0,deadline-monotonic()))
            except Empty:
                raise PdfResourceLimit('pdf-time',pages) from None
            if type(frame) is bytes:
                if monotonic() > deadline:
                    raise PdfResourceLimit('pdf-time',pages)
                try:
                    code = child.wait(timeout=max(0,deadline-monotonic()))
                except subprocess.TimeoutExpired:
                    raise PdfResourceLimit('pdf-time',pages) from None
                return code,frame,pages
            require(frame is not None,ERROR)
            line, arrived = frame
            if arrived > deadline:
                raise PdfResourceLimit('pdf-time',pages)
            fields = line[len(_PROGRESS):].split()
            require(len(fields) == 2 and all(len(n) <= 3 and n.isdigit() for n in fields), ERROR)
            done,total = map(int,fields)
            require(0 <= done <= total <= MAX_PDF_PAGES and total > 0
                    and (done == 0 if pages is None else (done,total) == (pages[0]+1,pages[1])), ERROR)
            pages = done,total
            deadline = arrived + _PAGE_IDLE_SECONDS
            checkpoint()
    finally:
        if child.poll() is None:
            child.kill()
        writer.join()
        reader.join()


def _report(source, progress=None, *, legacy=False, english=False):
    from .._copydesk.pdf_regions import read_regions

    regions, pages = read_regions(source,progress=progress,legacy=legacy)
    per_page = [[] for _ in pages]
    for region in regions:
        require(1 <= region.page <= len(pages),ERROR)
        per_page[region.page-1].append(region)
    lines, notes, sections = [], [], []
    has_text = False
    for number, group in enumerate(per_page,1):
        sections.append(len(lines)+1)
        lines.append(f'## Original page {number}' if english else f'## 원본 {number}쪽')
        labels = set()
        printable = False
        for region in group:
            if region.kind in ('text','columns'):
                value = region.text
                require(bool(value.strip()),ERROR)
                lines.extend(value.splitlines())
                printable = True
            elif region.kind == 'table':
                lines.extend(' | '.join(row) for row in region.rows)
                printable = True
            elif region.kind == 'image':
                labels.add('그림 내용 제외')
            elif region.kind == 'unreadable':
                labels.add('읽지 못한 표 제외' if region.read_issue else '판독할 수 없는 텍스트 제외')
            else:
                require(False,ERROR)
        if not printable and labels == {'그림 내용 제외'}:
            labels = {'스캔 또는 이미지 전용 페이지 제외'}
        if labels:
            note = f'〔원본 {number}쪽 확인 · ' + ' · '.join(sorted(labels)) + '〕'
            if english:
                reasons = {'그림 내용 제외': 'image omitted', '읽지 못한 표 제외': 'unreadable table omitted',
                           '판독할 수 없는 텍스트 제외': 'unreadable text omitted',
                           '스캔 또는 이미지 전용 페이지 제외': 'scan or image-only page omitted'}
                note = f'[Check original page {number}: ' + ', '.join(reasons[k] for k in sorted(labels)) + ']'
            notes.append([len(lines), number, note])
        has_text = has_text or printable
        lines.append('')
    if not has_text:
        raise PdfResourceLimit('pdf-no-text')
    return {"text":"\n".join(lines),"notes":notes,"sections":sections}


def main():
    try:
        from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect
        from pdfminer.pdfparser import PDFSyntaxError
    except ImportError:
        return 2

    from .._copydesk.engine.copy_names import PreviewError
    from .._copydesk.pdf_regions import PdfContentLimit, PdfPageLimit

    def progress(done, total):
        sys.stdout.buffer.write(f'page {done} {total}\n'.encode('ascii'))
        sys.stdout.buffer.flush()

    def finish(code, payload=b''):
        sys.stdout.buffer.write(_RESULT)
        sys.stdout.buffer.write(payload)
        return code

    try:
        source=sys.stdin.buffer.read(SOURCE_LIMIT+1)
        require(0 < len(source) <= SOURCE_LIMIT and source.startswith(b'%PDF-'),ERROR)
        mode = sys.argv[3] if len(sys.argv) == 4 else 'ko'
        payload=canonical_bytes(_report(source,progress,legacy=mode=='legacy',english=mode=='en'))
        if len(payload) > _EXTRACT_LIMIT:
            return finish(4)
        return finish(0,payload)
    except PdfPageLimit as limit:
        return finish(3,str(limit.pages).encode('ascii'))
    except PdfContentLimit:
        return finish(4)
    except PdfResourceLimit:
        return finish(6)
    except PDFPasswordIncorrect:
        return finish(7)
    except (PreviewError, PDFEncryptionError, PDFSyntaxError):
        return finish(5)
    except Exception:
        # Reader exceptions can carry content and paths. The owner child
        # reports only an exit class across the boundary.
        return 2
