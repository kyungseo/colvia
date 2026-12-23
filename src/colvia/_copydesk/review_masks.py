# Colvia modification: imports relocated to the embedded package namespace.
"""Location-specific masks in the serialized, reviewed copy (not in the source file)."""
from bisect import bisect_left
from dataclasses import dataclass
import re

from .engine.copy_names import PreviewError
from .quote_candidates import (FIELD, NON_ID_TAIL, PERSON_FIELD, Hit, candidates, collect_names, context,
                              name_matcher, numbered_fields, render)
from .text_render import CSV_FIELD


@dataclass(frozen=True)
class Match:
    start: int
    end: int
    kind: str
    location: str
    passage: str


# Scan cells independently so the reviewer cannot remove a structural comma,
# quote or Markdown table separator by choosing a phrase across two cells.
TABLE_CELL = re.compile(r'(?:\\.|[^|\\])+')
MD_ESCAPE = re.compile(r'\\([\\`*_{}\[\]()<>#!|~])')
PDF_NOTE = re.compile(r'^(?:〔(?:원본 )?\d+쪽(?:[ ·].*)?〕|\[.*\]|## (?:원본 \d+쪽|Original page \d+))$')
CSV_ESCAPE = re.compile(r'"(")')


VENDOR_HEADERS = {'vendor', 'supplier', '업체', '업체명', '공급업체', '거래처'}
# Existing table layout hints must stay independent from name recognition.
# A new role in a data cell must not switch the account or amount columns.
LAYOUT_ROLES = {'approver', 'contact', 'notify', 'notify only', '승인자', '담당자', '담당자명', '통보대상', '통보 대상'}


def field_label(header):
    title = header.strip()
    if title.casefold() in VENDOR_HEADERS:
        return 'Vendor'
    if title.casefold() in LAYOUT_ROLES or FIELD.fullmatch(title + ': '):
        return title
    return ''


def decoded(text, escape):
    return escape.sub(r'\1', text) if escape else text


def selected_phrase(text, kind):
    if kind == 'md':
        return decoded(text, MD_ESCAPE)
    if kind == 'csv':
        return decoded(text, CSV_ESCAPE)
    return text


def csv_records(source):
    pos = 0
    cells = []
    while pos < len(source):
        match = CSV_FIELD.match(source, pos)
        if match is None:
            raise PreviewError('CSV의 열 구분을 확인해 주세요.', 'Check the CSV column separators.')
        raw, sep = match.groups()
        quoted = raw.startswith('"')
        cells.append((pos + int(quoted), raw[1:-1] if quoted else raw, CSV_ESCAPE if quoted else None))
        pos = match.end()
        if sep != ',':
            yield cells
            cells = []
    if cells:
        cells.append((pos, '', None))
        yield cells


def table_fields(cells, values, headers, where, ko, addresses=None):
    vendor = next((v for v, h in zip(values, headers) if h.casefold() in VENDOR_HEADERS), '')
    for col, (base, raw, escape) in enumerate(cells):
        if not raw.strip():
            continue
        title = headers[col] if col < len(headers) else ''
        location = addresses[col] if addresses else where + (f' {col+1}열' if ko else f', column {col+1}')
        detail = ' · '.join(v[:120] for v in (vendor, title) if v)
        yield base, raw, escape, location, detail, field_label(title)


TABLE_HEADINGS = {'납기', '기한', '납품일', '수량', '단가', '비고', 'lead time', 'deadline',
                  'delivery', 'delivery date', 'quantity', 'unit price', 'notes'}


def row_labels(values, headers):
    """Return labels to show on this row and column headings to carry forward."""
    if not any(values):
        return [], headers
    labels = [field_label(v) for v in values]
    populated = [i for i, v in enumerate(values) if v]
    known = [i for i in populated if labels[i] or values[i].casefold() in TABLE_HEADINGS]
    # A role such as "Contact" in a data cell cannot redefine the other columns.
    if values == headers or (len(known) == len(populated) and (len(known) >= 2 or not headers)):
        return [], values
    if len(known) >= 2 and not headers and len(known) > len(populated) / 2:
        return [], values
    if populated and labels[populated[0]] and len(populated) == 2:
        first, second = populated
        local = [''] * len(values)
        local[second] = values[first]
        return local, headers
    return headers, headers


def person_columns(values, columns, seeds):
    """Add name evidence without replacing the labels used for other masks."""
    if seeds is None:
        return ()
    if len(values) == 2 and PERSON_FIELD.fullmatch(values[0]):
        role, value = values
        # A role paired with a name labels just that value, not the next row.
        # Keep a masked value a value on the second, pre-delivery scan.
        if '〔가림〕' in value or '〔Masked〕' in value:
            return ()
        if (value and not field_label(value) and not PERSON_FIELD.fullmatch(value)
                and value.casefold() not in TABLE_HEADINGS
                and collect_names(role + ': ' + value, seeds)):
            return ()
    if len(columns) != len(values) or not any(columns):
        return tuple(v if PERSON_FIELD.fullmatch(v) else '' for v in values)
    for role, value in zip(columns, values):
        if role and value:
            collect_names(role + ': ' + value, seeds)
    return columns


def fields(source, kind, ko, *, csv_headings=False, seeds=None):
    columns = ()
    headers = []
    if kind == 'csv':
        coordinates = []
        sheet = None
        for row, cells in enumerate(csv_records(source), 1):
            values = [decoded(raw, esc).strip() for _, raw, esc in cells]
            if values[0].startswith(('〔이 사본의 원본 확인', '[Source for this copy ·')):
                continue
            where = f'사본 {row}행' if ko else f'Copy row {row}'
            addresses = None
            if row == 1 and not csv_headings and values[:2] in (['Sheet', 'Row'], ['시트', '행']):
                coordinates = values[2:]
            elif coordinates and len(values) == len(coordinates) + 2 and values[1].isascii() and values[1].isdigit():
                if sheet != values[0]:
                    headers = []
                    columns = ()
                    sheet = values[0]
                addresses = [where, where] + [f'{sheet} · {letter}{values[1]}' for letter in coordinates]
                columns = person_columns(values[2:], columns, seeds)
                titles, headers = row_labels(values[2:], headers)
                yield from table_fields(cells, values, ['', ''] + titles, where, ko, addresses)
                continue
            if csv_headings and not coordinates and row == 1:
                headers = values
            if csv_headings and not coordinates:
                columns = person_columns(values, columns, seeds)
            titles = headers if csv_headings and not coordinates and row > 1 else []
            yield from table_fields(cells, values, titles, where, ko, addresses)
        return
    pos = 0
    in_table = False
    for n, line in enumerate(source.splitlines(keepends=True), 1):
        text = line.rstrip('\r\n')
        where = f'사본 {n}줄' if ko else f'Copy line {n}'
        if kind == 'question':
            yield pos, text, None, ('질문' if ko else 'Question'), '', ''
        elif kind == 'txt':
            yield pos, text, None, where, '', ''
        elif text.startswith('|'):
            if not re.fullmatch(r'[| :\-]+', text):
                cells = [(pos+m.start(), m.group(), MD_ESCAPE) for m in TABLE_CELL.finditer(text)]
                values = [decoded(raw, esc).strip() for _, raw, esc in cells]
                columns = person_columns(values, columns if in_table else (), seeds)
                titles, headers = row_labels(values, headers if in_table else [])
                if not in_table and not titles and not headers and not any(field_label(v) for v in values):
                    headers = values
                yield from table_fields(cells, values, titles, where, ko)
                in_table = True
        else:
            if in_table:
                columns = ()
            in_table = False
            # Presentation and word processor tables omit Markdown's outer pipes.
            if seeds is not None and ' | ' in text and not PDF_NOTE.fullmatch(text):
                columns = person_columns([c.strip() for c in text.split(' | ')], columns, seeds)
            else:
                columns = ()
            if text and not PDF_NOTE.fullmatch(text):
                yield pos, text, MD_ESCAPE, where, '', ''
        pos += len(line)


def collect_suggestions(sources):
    seeds = {}
    numbers = {}
    for source in sources:
        for _, raw, esc, _, _, title in fields(source.source, source.kind, source.ko, csv_headings=source.csv_headings, seeds=seeds):
            text = decoded(raw, esc)
            labelled = title + ': ' + text.strip() if title else text
            collect_names(labelled, seeds)
            for hit in numbered_fields(labelled)[0]:
                numbers.setdefault(labelled[hit.start:hit.end], set()).add(hit.kind)
    forms = sorted(numbers, key=len, reverse=True)
    pattern = None
    if forms:
        pattern = re.compile(r'(?<![\w/@$₩€£.-])(?:' + '|'.join(map(re.escape, forms)) + r')(?![\w/@-])')
    return (seeds, name_matcher(seeds)), numbers, pattern


def suggested_hits(text, title, suggestions):
    names, numbers, pattern = suggestions
    prefix = title + ': ' if title else ''
    labelled = prefix + text
    hits = list(candidates(labelled, names))
    field = FIELD.fullmatch(prefix)
    if pattern and not (field and field.lastgroup == 'other'):
        _, reserved = numbered_fields(labelled)
        occupied = sorted(reserved + [(h.start, h.end) for h in hits])
        index = 0
        for match in pattern.finditer(labelled):
            while index < len(occupied) and occupied[index][1] <= match.start():
                index += 1
            if index < len(occupied) and occupied[index][0] < match.end():
                continue
            kinds = numbers[match[0]]
            if len(kinds) == 1 and not NON_ID_TAIL.match(labelled, match.end()):
                hits.append(Hit(match.start(), match.end(), next(iter(kinds))))
    for hit in sorted(hits, key=lambda h: h.start):
        if hit.start >= len(prefix):
            yield Hit(hit.start-len(prefix), hit.end-len(prefix), hit.kind)


def literal_hits(text, phrase):
    offset = text.find(phrase)
    while offset >= 0:
        yield Hit(offset, offset + len(phrase), 'manual')
        offset = text.find(phrase, offset + 1)


class MaskedCopy:
    def __init__(self, source, kind, lang, *, csv_headings=False):
        self.source, self.kind, self.ko = source, kind, lang == 'ko'
        self.chosen = {}
        self.csv_headings = csv_headings

    def matches(self, phrase=None, suggestions=None, *, protected=()):
        if phrase is not None and (not phrase.strip() or len(phrase.splitlines()) != 1 or '\n' in phrase or '\r' in phrase):
            raise PreviewError('한 줄 안에서 찾을 문구를 입력하세요.', 'Enter a phrase on one line.')
        if phrase is None and suggestions is None:
            suggestions = collect_suggestions([self])
        ends = tuple(end for _,end in protected)
        for base, raw, escape, where, detail, title in fields(self.source,self.kind,self.ko,csv_headings=self.csv_headings):
            # Keep offsets into the exact approved bytes' decoded text even
            # when the visible spelling uses doubled quotes or escaped Markdown.
            skips = []
            text = raw
            if escape is not None:
                skips = [m.start() - i for i, m in enumerate(escape.finditer(raw))]
                if skips:
                    text = escape.sub(r'\1', raw)
            if phrase is None:
                hits = suggested_hits(text, title, suggestions)
            else:
                hits = literal_hits(text, phrase)
            for hit in hits:
                start = base + hit.start + bisect_left(skips, hit.start)
                end = base + hit.end + bisect_left(skips, hit.end)
                index = bisect_left(ends,end)
                if index < len(ends) and protected[index][0] <= start:
                    continue
                passage = context(text, hit)
                yield Match(start, end, hit.kind, where, (detail + ' · ' if detail else '') + passage)

    def preview(self, chosen):
        marker = '〔가림〕' if self.ko else '〔Masked〕'
        body = render(self.source, [(Hit(a, b, 'manual'), marker) for a, b in sorted(chosen)])
        if self.kind != 'question' and len(body.encode()) > 4 * 1024**2:
            raise PreviewError('가린 사본이 4 MiB를 넘습니다.', 'The masked copy exceeds 4 MiB.')
        return body
