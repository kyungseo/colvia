"""Audit-only extraction slice prepared from the fixed source input."""
from dataclasses import dataclass
from io import BytesIO
import re

from colvia._copydesk.engine.copy_names import PreviewError

from colvia.pseudonym_detection import pdf_line_wraps
from colvia.pseudonym_limits import MAX_PDF_PAGES
from colvia.pseudonym_table import table_candidates

_MAX_TEXT_BYTES = 1024**2
_MAX_REGIONS = 32768


class PdfPageLimit(PreviewError):
    def __init__(self, ko, en, pages):
        super().__init__(ko, en)
        self.pages = pages


class PdfContentLimit(PreviewError):
    pass


@dataclass
class Region:
    page: int
    kind: str
    bounds: tuple
    text: str
    rows: tuple = ()
    confirmed: bool = False
    mismatch: bool = False
    excluded: bool = False
    read_issue: tuple[str, str] | None = None


def markdown_text(text):
    return re.sub(r'([\\`*_{}\[\]()<>#!|~])', r'\\\1', text)


def paired_field_columns(page, lines):
    """Read parallel labelled records in column order, preserving wrapped lines."""
    if len(lines) < 3:
        return None
    left_edge, right_edge = 0, page.width
    single_lines = []
    paired_lines = 0
    for line in lines:
        glyphs = sorted((c for c in line['chars'] if c['text'].strip()), key=lambda c: c['x0'])
        gutters = [(a['x1'], b['x0']) for a, b in zip(glyphs, glyphs[1:])
                   if b['x0'] - a['x1'] > max(24, 2 * (line['bottom'] - line['top']))]
        if not gutters:
            single_lines.append(line)
            continue
        if len(gutters) != 1:
            return None
        paired_lines += 1
        left_edge = max(left_edge, gutters[0][0])
        right_edge = min(right_edge, gutters[0][1])
    # Use the same whitespace strip for every row. A continuation may occupy
    # only one side; it must never be cut in two when we crop the columns.
    if paired_lines < 2 or lines[0] in single_lines:
        return None
    for line in single_lines:
        if line['x1'] <= right_edge:
            left_edge = max(left_edge, line['x1'])
        elif line['x0'] >= left_edge:
            right_edge = min(right_edge, line['x0'])
        else:
            return None
    if right_edge - left_edge < 24:
        return None
    split = (left_edge + right_edge) / 2
    sides = []
    for x0, x1 in ((0, split), (split, page.width)):
        half = page.crop((x0, 0, x1, page.height))
        side = half.extract_text_lines(return_chars=False)
        if len(side) < 3:
            return None
        sides.append([line['text'] for line in side])
    left, right = sides
    def field_label(text):
        label, colon, value = text.replace('：', ':').partition(':')
        return label.strip().casefold() if colon and value.strip() else ''
    if left[0] == right[0] or field_label(left[0]) or field_label(right[0]):
        return None
    left_labels = [label for line in left[1:] if (label := field_label(line))]
    right_labels = [label for line in right[1:] if (label := field_label(line))]
    if len(set(left_labels) & set(right_labels)) < 2:
        return None
    if (left_labels != right_labels or not field_label(left[1]) or not field_label(right[1])):
        if single_lines:
            raise PreviewError('두 단의 항목 순서를 확인하기 어렵습니다. 같은 내용의 Word 원본을 열어 주세요.',
                               'The field order differs between columns. Open the Word original to check it.')
        return None
    bounds = (min(l['x0'] for l in lines), min(l['top'] for l in lines),
              max(l['x1'] for l in lines), max(l['bottom'] for l in lines))
    return bounds, '\n\n'.join('\n'.join(side) for side in sides)


def _within(x, y, bounds):
    left, top, right, bottom = bounds
    return left <= x < right and top <= y < bottom


def _glyph_within(glyph, bounds):
    x = (glyph['x0'] + glyph['x1']) / 2
    y = (glyph['top'] + glyph['bottom']) / 2
    return _within(x, y, bounds)


def _unreadable_table(number, bounds):
    reason = (f'원본 {number}쪽 표에서 셀과 행의 경계를 확인할 수 없습니다.',
              f'The table cells and rows on original page {number} could not be matched.')
    return Region(number, 'unreadable', bounds, '', read_issue=reason)


def _cell_text(cell, *, preserve=False):
    if cell is None:
        return ''
    # A table row must fit on one output line. Join the same token breaks
    # as the prose scanner, and keep ordinary wrapped words separated.
    parts = []
    start = 0
    for wrap in pdf_line_wraps(cell, preserve=preserve):
        parts.append(cell[start:wrap.start()])
        if not wrap['inside']:
            parts.append(' ')
        start = wrap.end()
    parts.append(cell[start:])
    return ' '.join(''.join(parts).splitlines())


def _recover_cells(table):
    try:
        rows = table.extract()
    except (IndexError, KeyError, TypeError, ValueError):
        return ()
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        return ()
    # A slot without its own cell must be covered by a vertically or horizontally
    # merged cell. A gap in the detected ruling has no confirmed cell position.
    if any(cell is None for row in rows for cell in row):
        left_edges = sorted({cell[0] for cell in table.cells})
        for layout_row, row in zip(table.rows, rows, strict=True):
            top = layout_row.bbox[1]
            if any(cell is None and not any(_within(left, top, box) for box in table.cells)
                   for left, cell in zip(left_edges, row, strict=True)):
                return ()
    current = tuple(tuple(_cell_text(cell) for cell in row) for row in rows)
    if not any(cell and '\n' in cell for row in rows for cell in row):
        return current
    previous = tuple(tuple(_cell_text(cell, preserve=True) for cell in row) for row in rows)
    if current == previous:
        return current
    # Check the old reading for surrounding row or column evidence that
    # individual cells cannot see, including password and account headings.
    old_text = '\n'.join(' | '.join(row) for row in previous)
    values = iter(sorted(table_candidates(old_text, 'pdf').values, key=lambda value: value.start))
    value = next(values, None)
    offset, protected_rows = 0, []
    for old_row, new_row in zip(previous, current, strict=True):
        cells = []
        for old_cell, new_cell in zip(old_row, new_row, strict=True):
            end = offset + len(old_cell)
            while value and value.end <= offset:
                value = next(values, None)
            cells.append(old_cell if value and value.start < end else new_cell)
            offset = end + 3
        offset -= 2  # Newline instead of a trailing cell separator.
        protected_rows.append(tuple(cells))
    return tuple(protected_rows)


def page_regions(page, number, *, legacy=False):
    # Literal "(cid:12)" in prose is made of separate glyphs. pdfminer emits
    # that marker as a single glyph when a font mapping is missing.
    unmapped = [c for c in page.chars
                if '\ufffd' in c['text'] or re.fullmatch(r'\(cid:\d+\)', c['text'])]
    if unmapped and legacy:
        return [Region(number, 'unreadable', page.bbox, '')]
    local = []
    tables = [(table, table.bbox) for table in page.find_tables()]

    def outside_tables(obj):
        return obj['object_type'] != 'char' or not any(
            _glyph_within(obj, bounds) for _, bounds in tables)

    if any(outside_tables(glyph) for glyph in unmapped):
        return [Region(number, 'unreadable', page.bbox, '')]
    for table, bounds in tables:
        if legacy:
            rows = table.extract()
            if not rows or any(cell is None or '\n' in cell for row in rows for cell in row):
                return [_unreadable_table(number, page.bbox)]
            cells = tuple(tuple(row) for row in rows)
        else:
            cells = () if any(_glyph_within(glyph, bounds) for glyph in unmapped) else _recover_cells(table)
            if not cells:
                local.append(_unreadable_table(number, bounds))
                continue
        title = ' · '.join(cells[0])
        local.append(Region(number, 'table', bounds, title, rows=cells))

    text_page = page.filter(outside_tables)
    # Only reorder a whole, parallel set of labelled fields. A borderless
    # multi-column table still needs its normal row-wise reading order.
    candidate = not tables and not page.images
    lines = text_page.extract_text_lines(return_chars=candidate)
    columns = paired_field_columns(text_page, lines) if candidate else None
    if columns:
        bounds, text = columns
        local.append(Region(number, 'columns', bounds, text))
    else:
        for line in lines:
            bounds = tuple(line[k] for k in ('x0','top','x1','bottom'))
            local.append(Region(number, 'text', bounds, line['text']))
    for image in page.images:
        bounds = tuple(image[k] for k in ('x0','top','x1','bottom'))
        local.append(Region(number, 'image', bounds, ''))
    if not local:
        raise PreviewError(f'{number}쪽에서 사본에 담을 글이나 이미지를 찾지 못했습니다. 필요한 쪽만 별도 PDF로 저장해 열어 주세요.',
                           f'No text or images could be extracted from page {number}. Save the pages you need as a separate PDF and open it.')
    local.sort(key=lambda region: (region.bounds[1], region.bounds[0]))
    return local


def read_regions(raw, cancelled=None, progress=None, *, legacy=False):
    import pdfplumber
    from pdfminer.pdftypes import resolve1
    from .pdf_scan_text import extraction_page

    regions, pages = [], []
    text_bytes = 0
    try:
        document = pdfplumber.open(BytesIO(raw))
    except pdfplumber.pdf.PdfminerException as exc:
        # pdfplumber wraps parser errors, including a required password.
        if exc.args and isinstance(exc.args[0], Exception):
            raise exc.args[0] from None
        raise
    with document as doc:
        page_tree = resolve1(doc.doc.catalog.get('Pages'))
        declared = resolve1(page_tree.get('Count')) if isinstance(page_tree, dict) else None
        if type(declared) is int and declared > MAX_PDF_PAGES:
            raise PdfPageLimit(f'이 PDF는 {declared}쪽입니다. 현재 한 파일에 {MAX_PDF_PAGES}쪽까지 검토할 수 있습니다.',
                               f'This PDF declares {declared} pages. The review limit is {MAX_PDF_PAGES}.', declared)
        try:
            page_count = len(doc.pages)
        except Exception:
            page_count = None
        if type(declared) is not int or declared != page_count:
            raise PreviewError('원본의 쪽 수와 순서를 확인할 수 없습니다. PDF를 다시 내보내거나 Word 원본을 열어 주세요.',
                               'The original page count and order could not be verified. Export the PDF again or open the Word original.')
        if page_count == 0:
            raise PreviewError('페이지가 없는 PDF입니다.', 'This PDF has no pages.')
        if progress is not None:
            progress(0, page_count)
        for number, source in enumerate(doc.pages, 1):
            if cancelled is not None and cancelled.is_set():
                return [], []
            if source.rotation:
                raise PreviewError(f'{number}쪽에 회전 설정이 있어 글과 원본 위치를 맞출 수 없습니다.',
                                   f'Page {number} has a rotation setting. The text cannot be matched to its position on the page.')
            if source.bbox[:2] != (0, 0) or source.cropbox != source.mediabox:
                raise PreviewError(f'{number}쪽의 표시 영역과 원본 좌표가 달라 글의 위치를 맞출 수 없습니다.',
                                   f'The visible area and original coordinates on page {number} differ. Text positions cannot be matched.')
            if not 0 < min(source.width, source.height) <= max(source.width, source.height) <= 2000:
                raise PreviewError(f'{number}쪽의 용지 크기가 현재 검토할 수 있는 범위를 벗어납니다.',
                                   f'The dimensions of page {number} are outside the supported range.')
            try:
                page = extraction_page(source, legacy=legacy)
                group = page_regions(page, number, legacy=legacy)
            except PreviewError:
                raise
            except Exception:
                raise PreviewError(f'{number}쪽에서 본문과 표를 읽지 못했습니다.',
                                   f'The text and tables could not be read on page {number}.') from None
            text_bytes += sum(len(region.text.encode('utf-8'))
                              + sum(len(cell.encode('utf-8')) for row in region.rows for cell in row)
                              for region in group)
            if text_bytes > _MAX_TEXT_BYTES or len(regions) + len(group) > _MAX_REGIONS:
                raise PdfContentLimit('PDF 텍스트 또는 구성 요소가 검토 한도를 넘었습니다.',
                                      'PDF text or layout elements exceed the extraction limit.')
            regions.extend(group)
            pages.append((source.width, source.height))
            source.close()
            if progress is not None:
                progress(number, page_count)
    return regions, pages


