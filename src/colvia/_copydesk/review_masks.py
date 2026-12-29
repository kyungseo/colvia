# Colvia modification: imports relocated to the embedded package namespace.
"""Location-specific masks in the serialized, reviewed copy (not in the source file)."""
from bisect import bisect_left
from dataclasses import dataclass
from itertools import chain, pairwise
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
# Only generated page headings have no source content. Bracketed lines,
# including Markdown comments and labels, may contain private text.
PDF_NOTE = re.compile(r'## (?:원본 \d+쪽|Original page \d+)')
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
            if csv_headings and not coordinates:
                columns = person_columns(values, columns, seeds)
                if row == 1:
                    # A recognized role/value pair cannot also title column one.
                    paired = seeds is not None and not columns and len(values) == 2 and PERSON_FIELD.fullmatch(values[0])
                    headers = [] if paired else values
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
            # Only the layout pass treats exact replacements as existing masks.
            # Collect actual offsets and excerpts from the unchanged copy below.
            layout = self
            if protected:
                layout = MaskedCopy(self.preview(protected), self.kind, 'ko' if self.ko else 'en',
                                    csv_headings=self.csv_headings)
            suggestions = collect_suggestions([layout])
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


_PIPE = re.compile(r'\\.|(\|)')


def _value_cells(text, pos):
    """Preserve empty columns but skip optional border pipes and their padding."""
    start = len(text) - len(text.lstrip(' \t'))
    if text.startswith('|', start):
        start += 1
    for match in _PIPE.finditer(text, start):
        if match[1]:
            yield pos + start, text[start:match.start()], MD_ESCAPE
            start = match.end()
    if text[start:].strip():
        yield pos + start, text[start:], MD_ESCAPE


# Keep table boundaries intact while allowing quoted values, continued
# assignments and key blocks to span physical lines within one field.
def _copy_blocks(source, kind, is_label):
    if kind == 'csv':
        rows = csv_records(source)
        first, second = next(rows, []), next(rows, [])
        # A CSV begins with headings unless the first rows form a list of
        # label/value pairs. Inspect the next row's key, never the password's
        # shape: ordinary words and digits can occur in either column.
        if first:
            heading = False
            if len(first) == 2 and second:
                key = decoded(second[0][1], second[0][2])
                heading = not (is_label(key) or _known_title(key))
            yield 1, first, heading
        if second:
            yield 2, second, False
        for row, cells in enumerate(rows, 3):
            yield row, cells, False
        return
    if kind == 'compact':
        # This separate pass never replaces ordinary text scanning. Split
        # bare pipes only in a run that begins with an actual secret label.
        pos = width = 0
        for row, line in enumerate(source.splitlines(keepends=True), 1):
            text = line.rstrip('\r\n')
            if '|' in text and not (text.lstrip().startswith('|') or ' | ' in text):
                cells = list(_value_cells(text, pos))
                if len(cells) > 1 and (len(cells) == width or any(is_label(decoded(*c[1:])) for c in cells)):
                    width = len(cells)
                    if not re.fullmatch(r'[| \t:\-]+', text):
                        yield row, cells, _SEPARATOR.match(source, pos+len(line)) is not None
                    pos += len(line)
                    continue
            if width:
                yield row, (), False
                width = 0
            pos += len(line)
        return
    base = pos = 0
    first = 1
    for row, line in enumerate(source.splitlines(keepends=True), 1):
        if line.lstrip(' \t').startswith('|') or ' | ' in line:
            if base < pos:
                yield first, [(base, source[base:pos], MD_ESCAPE)], False
            text = line.rstrip('\r\n')
            if not re.fullmatch(r'[| \t:\-]+', text):
                cells = list(_value_cells(text, pos))
                heading = _SEPARATOR.match(source, pos+len(line)) is not None
                yield row, cells, heading
            base, first = pos + len(line), row + 1
        pos += len(line)
    if base < pos:
        yield first, [(base, source[base:], MD_ESCAPE)], False


_LINE_END = re.compile(r'\r\n?|\n')
_SEPARATOR = re.compile(r'[ \t|:]*-[ \t|:\-]*(?=\r|\n|$)')
_NUMBERED_ROW = re.compile(r'(?:[a-zA-Z]+[-_])?[0-9]+')
_CONTEXT_HEADER = re.compile(r'(?:stage(?:[ \t]+[0-9]+)?|대상 시스템)', re.I | re.ASCII)
_NAME_HEADERS = {'이름', '구분', 'name', 'category'}
_ITEM_HEADERS = {'항목', '항목명', '필드', '키', 'item', 'field', 'key', 'label'}
_DETAIL_HEADERS = {'요구사항', '요구 사항', '내용', '설명', '정책', '값', 'requirement',
                   'requirements', 'description', 'policy', 'value'}
_POLICY_HEADERS = _DETAIL_HEADERS - {'값', 'value'}
_VALUE_HEADERS = TABLE_HEADINGS | {
    'name', 'user', 'username', 'login', 'id', 'service', 'description', 'info', 'value',
    '이름', '사용자', '아이디', '계정명', '서비스', '구분', '설명', '값', '요금제',
}


def _known_title(text):
    return field_label(text) or text.strip().casefold() in _VALUE_HEADERS


def _delimited_tables(source):
    """Also check CSV pasted into plain text or a Markdown result."""
    # Keep the ordinary scan intact: a comma can belong to a literal or a
    # quoted assignment. Only a separate field label starts a table scan.
    first = pos = 0
    for row, line in enumerate(source.splitlines(keepends=True), 1):
        if ',' in line and not (line.lstrip().startswith('|') or ' | ' in line):
            if not first:
                first, base = row, pos
        elif first:
            yield first, base, source[base:pos]
            first = 0
        pos += len(line)
    if first:
        yield first, base, source[base:]


def _labeled_runs(table, is_label, *, nested=False):
    """Keep good CSV rows on either side of malformed prose in pasted text."""
    start = end = pos = 0
    labeled = False
    while pos < len(table):
        field = CSV_FIELD.match(table, pos)
        if field is None:
            if labeled and end > start:
                yield start, table[start:end]
            # A bad field invalidates just its record. A valid quoted field
            # above may already include embedded commas or line breaks.
            newline = _LINE_END.search(table, pos)
            if newline is None:
                return
            start = end = pos = newline.end()
            labeled = False
            continue
        if not nested and field[1].startswith('"'):
            # Quotes on opposite sides of a pasted table can form one
            # valid field. Also check its complete inner rows, once.
            lines = field[1].splitlines(keepends=True)
            if len(lines) > 2:
                inner = pos + len(lines[0])
                text = table[inner:field.end(1) - len(lines[-1])]
                for offset, section in _labeled_runs(text, is_label, nested=True):
                    yield inner + offset, section
        labeled = labeled or is_label(field[1].strip('"'))
        pos = field.end()
        if field[2] != ',':
            end = pos
    if labeled:
        yield start, table[start:]


# Format alone cannot establish identity, card ownership or a calling
# code. These shapes only offer local selection, never an automatic mask.
_NUMBER_CANDIDATE = re.compile(
    r'(?<![A-Za-z0-9_+/$₩€£-])(?<![0-9][.,])(?:'
    r'[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])[- ]?[1-8][0-9]{6}|'
    r'[0-9]{4}([- ])[0-9]{4}\1[0-9]{4}\1[0-9]{4}|'
    r'[0-9]{4}([- ])[0-9]{6}\2[0-9]{5}|[0-9]{15,16}|'
    r'\+[1-9](?:[ .-]?(?:[0-9]|\([0-9]{1,4}\))){5,14}'
    r')(?![A-Za-z0-9_/-]|[.,][0-9]|[ \t]*(?:원|달러|KRW\b|USD\b|[$₩€£]))')


def _number_suggestions(text):
    for match in _NUMBER_CANDIDATE.finditer(text):
        if match[0].startswith('+') and not 8 <= sum(c.isdigit() for c in match[0]) <= 15:
            continue
        yield *match.span(), True


def value_matches(source, kind, is_label, scan):
    """Map decoded value ranges to exact raw copy coordinates."""
    yield from _cell_matches(source, kind, is_label, scan, suggest_numbers=True)
    if kind != 'csv' and '|' in source:
        yield from _cell_matches(source, 'compact', is_label, scan)
    if kind != 'csv' and ',' in source:
        for row, base, table in _delimited_tables(source):
            breaks = [m.start() for m in _LINE_END.finditer(table)]
            for offset, section in _labeled_runs(table, is_label):
                for hit in _cell_matches(section, 'csv', is_label, scan):
                    number = row + bisect_left(breaks, offset + hit.start)
                    yield Match(base + offset + hit.start, base + offset + hit.end,
                                hit.kind, f'사본 {number}줄', hit.passage)


def _cell_matches(source, kind, is_label, scan, *, suggest_numbers=False):
    provisional = False
    columns = ()
    numbered = False
    labels = ()
    token_columns = ()
    usage_heading = False
    policy_columns = ()
    blocks = chain(_copy_blocks(source, kind, is_label), [(0, (), False)])
    for (row, cells, heading), (_, following, _) in pairwise(blocks):
        values = [decoded(raw, escape) for _, raw, escape in cells]
        keys = tuple(is_label(value) for value in values)
        marked = columns if len(columns) == len(values) else ()
        if not marked or heading:
            # A model's token count is not an account's access token.
            token_columns = tuple(i for i, key in enumerate(keys)
                                  if key and values[i].strip().casefold() in ('토큰', 'token'))
            if token_columns:
                titles = {v.strip().casefold() for v in values}
                usage_heading = not titles.isdisjoint({'사용량', '단가', 'usage', 'price'})
                if not titles.isdisjoint({'계정', '아이디', '사용자', 'account', 'user', 'username', 'login', 'id'}):
                    token_columns = ()
        provisional = provisional and bool(marked)
        previous_numbered, numbered = numbered and bool(marked), False
        if len(labels) != len(keys) or heading:
            labels = ()
        if heading or not marked:
            # Only explanatory columns may contain free-form prose. Keep
            # explicit values and account columns on the strict path.
            policy_columns = tuple(i for i, value in enumerate(values)
                                   if value.strip().casefold() in _POLICY_HEADERS)
        same = len(following) == len(cells)
        # A Markdown heading can be explicit even when none of its
        # columns contains secrets. Also recognise a named field/value
        # pair in plain text and CSV without changing unlabeled columns.
        if len(values) > 2 and not marked and not any(keys):
            titles = [value.strip().casefold() for value in values]
            heading = heading or any(a in _ITEM_HEADERS and b in _DETAIL_HEADERS
                                     for a, b in zip(titles, titles[1:]))
            labels = tuple(a in _NAME_HEADERS and b in _DETAIL_HEADERS
                           for a, b in pairwise([*titles, '']))
        # A repeated field below a Markdown separator confirms two pairs.
        # Otherwise a stage heading is a suggestion while its column of
        # actual passwords stays protected, even for short or numeric cells.
        pair = keys == (True, False) and not _known_title(values[1])
        context = pair and same and not marked and _CONTEXT_HEADER.fullmatch(values[1].strip())
        if pair and same and is_label(decoded(*following[0][1:])):
            heading = context = False
        pairs = [i for i, k in enumerate(keys) if k]
        if context or (pair and kind == 'csv' and heading):
            # An unfamiliar CSV heading could itself be the first value.
            vertical = True if context else 'uncertain'
            columns, marked = (vertical, False), (False, 'uncertain')
            provisional = True
        elif (pairs and (not marked or provisional) and not keys[-1]
              and (len(pairs) >= 2 or labels and labels[pairs[0]])
              and all(not keys[i+1] and not _known_title(values[i+1]) for i in pairs)):
            # Repeated pairs and explicit name/value positions can start at
            # any column. Also retain downward checks for a nested heading.
            repeated = same and all(is_label(decoded(*following[i][1:])) for i in pairs)
            policy = len(pairs) == 1 and any(review for _, _, review in scan(values[pairs[0]+1], cell='description'))
            provisional = same and not repeated and not policy
            columns = keys if provisional else ()
            strength = 'uncertain' if provisional else True
            marked = (False, *(strength if k else False for k in keys[:-1]))
        elif heading:
            provisional = False
            columns, marked = keys, ()
        elif marked and not any(marked):
            # The label belongs to this row, so inspect its right-hand
            # value. It cannot turn the next row's label into a secret.
            marked = (False, *keys[:-1])
        elif ((provisional or (not marked and len(values) > 2))
              and keys[0] and not any(keys[1:]) and not _known_title(values[1])):
            # A lone label in an unheaded row might still head a sensitive
            # column. Check down as before and also inspect the adjacent cell.
            columns = marked or keys
            repeated = len(following) == len(cells) and is_label(decoded(*following[0][1:]))
            marked = (False, True if repeated or provisional else 'uncertain', *keys[2:])
            provisional = True
        elif ((not marked or previous_numbered) and len(values) >= 3 and keys[1]
              and _NUMBERED_ROW.fullmatch(values[0].strip()) and not _known_title(values[2])):
            # Until a second numbered label confirms a list, the first
            # row can also head a password column. Check both directions.
            marked = (False, *keys[:-1])
            numbered = not previous_numbered
            columns = keys if numbered else (False,) * len(values)
        elif previous_numbered and _NUMBERED_ROW.fullmatch(values[0].strip()):
            # A non-secret row between numbered fields does not end the
            # list. Still guard possible secrets below the first label.
            numbered = True
            if _known_title(values[1]) and same and is_label(decoded(*following[1][1:])):
                marked = (False, 'uncertain', *keys[2:])
        elif not marked:
            if len(values) == 2 and keys[0] and not keys[1] and not _known_title(values[1]):
                # A two-cell label/value row has no effect on following rows.
                marked = (False, True)
                columns = ()
            else:
                columns = keys if any(keys) else ()
        for col, ((base, raw, escape), text) in enumerate(zip(cells, values)):
            if kind == 'compact' and not (marked and marked[col]):
                continue
            skips = breaks = None
            strength = marked[col] if marked else False
            if strength is True:
                # A labeled policy row is distinct from an account column.
                # Only a token usage table can use input/output or scaled counts.
                if col and keys[col-1] and not (columns and columns[col]):
                    token = values[col-1].strip().casefold() in ('토큰', 'token')
                    if col in policy_columns:
                        strength = 'token-policy' if token else 'policy'
                    else:
                        strength = 'usage' if token else 'description'
                elif col in token_columns and (usage_heading or values[0].strip().endswith('사용량')):
                    strength = 'usage'
            spans = scan(text, cell=strength)
            # Fallback table scans revisit these offsets. Offer each number
            # only once, outside cells already checked as a whole value.
            if suggest_numbers and not strength:
                spans = chain(spans, _number_suggestions(text))
            for start, end, uncertain in spans:
                if skips is None:
                    skips = [m.start()-i for i,m in enumerate(escape.finditer(raw))] if escape else []
                left = base + start + bisect_left(skips, start)
                right = base + end + bisect_left(skips, end)
                if kind == 'csv':
                    where = f'사본 {row}행 {col+1}열'
                else:
                    if breaks is None:
                        breaks = [m.start() for m in re.finditer(r'\r\n?|\n', text)]
                    where = f'사본 {row + bisect_left(breaks, start)}줄'
                # Excerpts are for the local reviewer only and must remain
                # bounded even when the matched block fills the whole copy.
                visible = text[start:end] if end-start <= 96 else text[start:start+95]+'…'
                excerpt = text[max(0,start-32):start]+'⟦'+visible+'⟧'+text[end:end+32]
                yield Match(left, right, 'possible-secret' if uncertain else 'secret', where, excerpt)
