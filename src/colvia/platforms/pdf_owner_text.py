"""Bounded, offline PDF text extraction in an owner-side child."""

import os
from pathlib import Path
import subprocess
import sys

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from .windows_pseudonym_work import ERROR, SOURCE_LIMIT

_EXTRACT_LIMIT = 1024 * 1024
_EXTRACT_TIMEOUT = 25
_LIMIT_EXIT = {3:'pdf-pages',4:'pdf-output',5:'pdf-unreadable',6:'pdf-no-text'}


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


def extract(source, checkpoint):
    require(available() and type(source) is bytes and 0 < len(source) <= SOURCE_LIMIT, ERROR)
    lib = _lib()
    environment = {}
    if sys.platform == 'win32' and os.environ.get('SystemRoot'):
        environment['SystemRoot'] = os.environ['SystemRoot']
    checkpoint()
    try:
        completed = subprocess.run(
            [sys.executable,'-I','-B','-c',_SPAWN,str(lib),str(lib/'pdf_deps')],
            cwd=lib,env=environment,input=source,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=_EXTRACT_TIMEOUT,check=False)
    except subprocess.TimeoutExpired:
        raise PdfResourceLimit('pdf-time') from None
    except OSError:
        raise RecordError(ERROR) from None
    checkpoint()
    if completed.returncode in _LIMIT_EXIT:
        pages = None
        if completed.stdout:
            require(len(completed.stdout) <= 32,ERROR)
            count = decode_canonical(completed.stdout)
            require(type(count) is list and len(count) == 2 and all(type(n) is int for n in count)
                    and 0 <= count[0] <= count[1] <= 200,ERROR)
            pages = tuple(count) if count[1] else None
        raise PdfResourceLimit(_LIMIT_EXIT[completed.returncode],pages)
    require(completed.returncode == 0 and 0 < len(completed.stdout) <= _EXTRACT_LIMIT, ERROR)
    report = decode_canonical(completed.stdout)
    require(type(report) is dict and report.keys() == {'text','notes'}
            and type(report['text']) is str and type(report['notes']) is list, ERROR)
    notes = {}
    for entry in report['notes']:
        require(type(entry) is list and len(entry) == 3 and type(entry[0]) is int and entry[0] > 0
                and type(entry[1]) is int and entry[1] > 0 and type(entry[2]) is str
                and entry[0] not in notes, ERROR)
        notes[entry[0]] = (entry[1],entry[2])
    return report['text'],notes


def _report(source, progress=None):
    from .._copydesk.pdf_regions import read_regions

    regions, pages = read_regions(source,progress=progress)
    per_page = [[] for _ in pages]
    for region in regions:
        require(1 <= region.page <= len(pages),ERROR)
        per_page[region.page-1].append(region)
    lines, notes = [], []
    has_text = False
    for number, group in enumerate(per_page,1):
        lines.append(f'## 원본 {number}쪽')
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
            notes.append([len(lines),number,
                          f'〔원본 {number}쪽 확인 · ' + ' · '.join(sorted(labels)) + '〕'])
        has_text = has_text or printable
        lines.append('')
    if not has_text:
        raise PdfResourceLimit('pdf-no-text')
    return {"text":"\n".join(lines),"notes":notes}


def main():
    from .._copydesk.engine.copy_names import PreviewError
    from .._copydesk.pdf_regions import PdfPageLimit

    pages = [0,0]

    def progress(done, total):
        pages[:] = done,total

    def stop(code):
        sys.stdout.buffer.write(canonical_bytes(pages))
        return code

    try:
        source=sys.stdin.buffer.read(SOURCE_LIMIT+1)
        require(0 < len(source) <= SOURCE_LIMIT and source.startswith(b'%PDF-'),ERROR)
        payload=canonical_bytes(_report(source,progress))
        if len(payload) > _EXTRACT_LIMIT:
            return stop(4)
        sys.stdout.buffer.write(payload)
    except PdfPageLimit:
        return 3
    except PdfResourceLimit:
        return stop(6)
    except PreviewError:
        return stop(5)
    except Exception:
        # Reader exceptions can carry content and paths. The owner child
        # reports only an exit class across the boundary.
        return 2
    return 0
