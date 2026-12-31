# Colvia modification: imports relocated to the embedded package namespace.
"""Local selection rules from the Colvia text renderer."""
from bisect import bisect_left
from itertools import groupby
import re
from .engine.copy_names import RegisteredNames, PreviewError, Name, validate_text, key

def indices(selection, maximum, *, require_selection=False):
    if require_selection and selection == "*":
        return set(range(1, maximum + 1))
    result = set()
    if selection:
        for item in selection.split(","):
            item = item.strip()
            if not re.fullmatch(r"[1-9][0-9]{0,6}(?:-[1-9][0-9]{0,6})?", item):
                raise PreviewError("번호를 2,4-6처럼 입력해 주세요.", "Enter numbers such as 2,4-6.")
            a, _, b = item.partition("-")
            if not 1 <= int(a) <= int(b or a) <= maximum:
                raise PreviewError("파일 범위 안에서 선택해 주세요.", "The selection is outside the file.")
            result.update(range(int(a), int(b or a)+1))
    if require_selection and not result:
        raise PreviewError("선택 범위를 입력해 주세요.", "Select a range, or enter * for all.")
    return result


def translated_offset(position, edits):
    shift = 0
    for first,last,length in edits:
        if position <= first:
            break
        if position < last:
            return first+shift
        shift += length - (last-first)
    return position+shift


def _replacement_edits(replacements):
    shift = 0
    for first,last,_,original in replacements:
        source = first-shift
        width = last-first
        yield source,source+len(original),width
        shift += width-len(original)


def line_copy(text, selection, lang, names, resolve, slide_notes=None, replacements=None,
              *, source_sections=None, display_sections=None):
    lines = text.splitlines(keepends=True)
    omitted = selection if isinstance(selection, set) else indices(selection, len(lines))
    result = []
    offset = 0
    # Only join lines that could be parts of one registered spelling. Usual
    # single-line identity prompts retain their original location and context.
    continuation_words = tuple({word for token in names.options for word in token.split(" ")[:-1]})
    # Treat a generated note as a boundary for omissions and multiline names.
    # Insert it after user selections and replacements so it survives both.
    slide_notes = slide_notes or {}
    boundaries = sorted(slide_notes)
    def block_key(item):
        number, _ = item
        return number in omitted, bisect_left(boundaries, number)
    for (excluded, _), group in groupby(enumerate(lines, 1), key=block_key):
        block = list(group)
        first, last = block[0][0], block[-1][0]
        if excluded:
            count = len(block)
            marker = f"〔{count}줄 제외〕" if lang == "ko" else f"[{count} {'line' if count == 1 else 'lines'} omitted]"
            ending = "\r\n" if block[-1][1].endswith("\r\n") else "\n"
            result.append(marker + ending)
            offset += len(marker) + len(ending)
        else:
            pending = []
            for number, line in block:
                pending.append(line)
                if number < last and continuation_words:
                    tail = line.rsplit(None, 1)
                    if (not tail and len(pending) > 1) or (tail and key(tail[-1]).endswith(continuation_words)):
                        continue
                start = number - len(pending) + 1
                if start == number:
                    label = f"{number}행" if lang == "ko" else f"Line {number}"
                else:
                    label = f"{start}–{number}행" if lang == "ko" else f"Lines {start}–{number}"
                local = [] if replacements is not None or display_sections is not None else None
                revised = names.replace("".join(pending), label, resolve,replacements=local)
                if display_sections is not None and source_sections:
                    line_offset = 0
                    edits = tuple(_replacement_edits(local or ()))
                    for line_number,part in enumerate(pending,start):
                        if line_number in source_sections:
                            section = source_sections[line_number]
                            display_sections.append((offset+translated_offset(line_offset,edits),*section))
                        line_offset += len(part)
                if local and replacements is not None:
                    replacements.extend((offset+first,offset+last,alias,original)
                                        for first,last,alias,original in local)
                result.append(revised)
                offset += len(revised)
                pending.clear()
        if last in slide_notes:
            result.append(slide_notes[last][1] + "\n")
            offset += len(result[-1])
    return "".join(result), len(omitted)


CSV_FIELD = re.compile(r'("(?:[^"]|"")*"|[^",\r\n]*)(,|\r\n|\r|\n|\Z)')


class CsvStructureError(PreviewError):
    pass


class MarkdownStructureError(PreviewError):
    pass


def csv_rows(text):
    if not text:
        raise CsvStructureError("CSV 머리글이 없습니다.", "The CSV header is missing.")
    position = 0
    rows, cells = [], []
    while True:
        match = CSV_FIELD.match(text,position)
        if match is None:
            raise CsvStructureError("CSV 따옴표나 열 구분을 확인해 주세요.", "Check the CSV quoting and column separators.")
        cell, sep = match.groups()
        cells.append(cell)
        position = match.end()
        if sep != ",":
            if rows and len(cells) != len(rows[0][0]):
                raise CsvStructureError("CSV 열 개수가 다릅니다.", "The CSV rows have different column counts.")
            rows.append((cells,sep))
            cells = []
            if position == len(text):
                return rows


def csv_copy(rows, selection, names, resolve, lang, replacements=None):
    row_spec, col_spec = selection
    # Data rows are numbered from one; the header always follows the chosen columns.
    data = indices(row_spec,len(rows)-1,require_selection=True)
    cols = sorted(indices(col_spec,len(rows[0][0]),require_selection=True))
    out = []
    offset = 0
    for row,(cells,ending) in enumerate(rows):
        if row and row not in data:
            continue
        selected = []
        for index,col in enumerate(cols):
            raw=cells[col-1]
            quoted=raw.startswith('"')
            value=raw[1:-1].replace('""','"') if quoted else raw
            label = (f"CSV {row+1}행 {col}열" if lang=="ko" else f"CSV row {row+1}, column {col}")
            if row:
                label += " · " + rows[0][0][col-1]
            local = [] if replacements is not None else None
            revised = names.replace(value,label,resolve,replacements=local)
            if index:
                offset += 1  # comma
            if local:
                quotes = [i for i,value in enumerate(revised) if value == '"'] if quoted else []
                start = offset + int(quoted)
                replacements.extend(
                    (start+first+bisect_left(quotes,first),start+last+bisect_left(quotes,last),
                     alias,original.replace('"','""') if quoted else original)
                    for first,last,alias,original in local)
            selected.append('"'+revised.replace('"','""')+'"' if quoted else revised)
            offset += len(selected[-1])
        out.extend((",".join(selected),ending))
        offset += len(ending)
    return "".join(out),(len(rows)-1-len(data),len(rows[0][0])-len(cols))


def validate_markdown(text):
    # Treat the whole UTF-8 source as visible text. Neither render inline
    # HTML nor resolve links, image sources, comments or front matter.
    try:
        validate_text(text)
    except PreviewError as error:
        raise MarkdownStructureError(str(error), error.en) from None


def render(text, question, terms, selection, *, kind="txt", lang="ko", resolve=None, confirm_merge=None, review_residual=None, slide_notes=None, question_required=True, replacements=None,
           name_limit=64, spelling_limit=128, source_sections=None, display_sections=None,
           extra_particles=()):
    if kind == "md":
        validate_markdown(text)
    else:
        validate_text(text)
    validate_text(question)
    if question_required and not question.strip():
        raise PreviewError("질문을 입력해 주세요.", "Enter a question.")
    names = RegisteredNames((n if isinstance(n,Name) else Name(*n) for n in terms),
                            name_limit=name_limit, spelling_limit=spelling_limit,
                            extra_particles=extra_particles)
    if replacements is not None and review_residual is not None:
        raise ValueError('Replacement locations require a direct revision.')
    names.review_residual = review_residual
    names.confirm_merge = confirm_merge
    names.check_collisions(text,allow_literal_labels=replacements is not None)
    names.check_collisions(question)
    if kind == "csv":
        body, omitted = csv_copy(csv_rows(text),selection,names,resolve,lang,replacements)
    elif kind in {"txt","md"}:
        body, omitted = line_copy(text,selection,lang,names,resolve,slide_notes,replacements,
                                  source_sections=source_sections,display_sections=display_sections)
    else:
        raise PreviewError("지원하지 않는 형식입니다.", "Unsupported format.")
    q = names.replace(question,"질문" if lang=="ko" else "Question",resolve)
    return q,body,names,omitted


