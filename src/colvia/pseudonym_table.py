"""Column evidence for local chat copies, in original Unicode string offsets.

This pass adds typed values. Only a complete, recognized field title on a
verified heading row can disarm a mistaken title-as-value hit. The caller
still scans the whole source for independent contacts and secrets.
"""
from bisect import bisect_right
from dataclasses import dataclass
from itertools import chain, pairwise
import re

from ._copydesk.engine.copy_names import PreviewError
from ._copydesk.review_masks import csv_records
from .credentials import _REQUIREMENT, _description, copy_secret_label, copy_secret_spans
from .pseudonym_rules import (PRIVATE_FIELDS, Value, _EMPTY, field_kind as _title,
                              field_values as _value, policy_description)


@dataclass(frozen=True, slots=True)
class Tables:
    values: tuple[Value, ...]
    headers: tuple[tuple[int, int], ...]
    sheet_names: frozenset[tuple[int, int]]
    requirements: frozenset[tuple[int, int]]
    policies: frozenset[tuple[int, int]]

    def column_artifact(self, start, end):
        """Only applicable to the old whole-cell value_matches scan."""
        if (start, end) in self.sheet_names:
            return 'xlsx-coordinate'
        if (start, end) in self.policies:
            return 'policy'
        if (start, end) in self.requirements:
            return 'requirement'
        return None

    def is_header(self, start, end):
        i = bisect_right(self.headers, start, key=lambda bounds: bounds[0]) - 1
        return i >= 0 and start < end <= self.headers[i][1]


_PIPE = re.compile(r'\\.|(\|)')
_SEPARATOR = re.compile(r':?-+:?')
_SHEET = (('시트', '셀', '내용'), ('Sheet', 'Cell', 'Value'))
_POLICY_ITEM = re.compile(r'(?:(?:변경|생성|보안|설정|최소|비밀번호)[ \t]*)?(?:기준|요구사항|길이|정책)|'
                          r'(?:minimum )?(?:length|requirement|policy)', re.I)
_LENGTH = re.compile(r'(?:(?:영문자?|영문·숫자|영문 및 숫자)(?: 포함)? )?(?:최소 |최대 )?'
                     r'[0-9]{1,4}[ \t]*(?:자|자리|글자|문자)(?:[ \t]*(?:이상|이하))?|'
                     r'(?:(?:minimum|maximum|at least|at most) )?[0-9]{1,4} (?:characters|digits)', re.I)


def _cell(offset, raw):
    return offset + len(raw) - len(raw.lstrip()), raw.strip()


def _pipe_rows(text):
    offset = 0
    for line in text.splitlines(keepends=True):
        pos, offset = offset, offset + len(line)
        if '|' not in line:
            yield None
            continue
        cells = {}
        start = 0
        for match in _PIPE.finditer(line):
            if match[1]:
                field = line[start:match.start()]
                if start or field.strip():
                    cells[len(cells)] = _cell(pos + start, field)
                start = match.end()
        if start and line[start:].strip():
            cells[len(cells)] = _cell(pos + start, line[start:])
        yield cells or None


def _sheet_rows(rows):
    """Validate the full coordinate stream before granting any exceptions."""
    if tuple(c[1] for c in next(rows, [])) not in _SHEET:
        return ()
    previous = None
    result, tabs = [], set()
    cells = {}
    for row in rows:
        if len(row) != 3 or not (address := re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})', row[1][1])):
            return ()
        tab, number = row[0][1], int(address[2])
        if previous != (tab, number):
            if not previous or tab != previous[0]:
                if not tab or tab in tabs:
                    return ()
                tabs.add(tab)
                result.append(None)
            elif number <= previous[1]:
                return ()
            elif number != previous[1] + 1:
                result.append(None)
            cells = {}
            result.append(cells)
            previous = tab, number
        if address[1] in cells:
            return ()
        cells[address[1]] = _cell(*row[2][:2])
    return result


def _rows(text, kind):
    if kind not in ('csv', 'xlsx'):
        yield from _pipe_rows(text)
        return
    try:
        rows = csv_records(text)
        if kind == 'xlsx':
            yield from _sheet_rows(rows)
        else:
            for row in rows:
                yield {i: _cell(pos, raw) for i, (pos, raw, _) in enumerate(row)}
    except PreviewError:
        # The main reader still enforces the file-format contract.
        return


def _policy_columns(row):
    if len(row) != 2:
        return ()
    first, second = row
    if (row[first][1].casefold() in ('항목', '구분', 'item', 'field')
            and row[second][1].casefold() in ('비밀번호', '패스워드', 'password')):
        return first, second
    return ()


def _named_value(row, kind, *, pairs=True, descriptions=False):
    """Field/value tables can qualify a label with a use case or owner."""
    if len(row) != 2:
        return
    (_, name), (offset, raw) = row.values()
    if not raw or len(name) > 128 or raw.casefold() in _EMPTY:
        return
    if pairs and descriptions and policy_description(name, raw):
        yield Value(offset, offset + len(raw), 'mask', True, 'policy')
        return
    if kind == 'md':
        name = name.strip('*`').rstrip(':：').rstrip()
        code = re.fullmatch(r'(```|``|`)([^`\r\n]+)\1', raw)
        if code:
            offset += code.start(2)
            raw = code[2]
    label = _title(name)
    if label in ('key-prefix', 'jwt-secret', 'token'):
        if pairs:
            yield from _value(label, offset, raw)
        return
    if pairs and label not in (None, 'other', 'secret') and not _title(raw):
        yield from _value(label, offset, raw, rule='field')
    # Require an intact label at a word boundary, not part of "key points".
    words = name.split()
    if not any(copy_secret_label(' '.join(words[-n:]))
               or _title(' '.join(words[-n:])) == 'secret'
               for n in range(1, min(len(words), 4)+1)):
        return
    if _title(raw) or _description(raw) or _REQUIREMENT.fullmatch(raw):
        return
    # Spaces can be part of a secret too. Leave the value locked when
    # it is ambiguous, instead of emitting a partially visible passphrase.
    yield Value(offset, offset + len(raw), 'secret', bool(re.search(r'\s', raw)), 'credential')


def _heading(row, following, kind, explicit):
    labels = {i: _title(raw) for i, (_, raw) in row.items()}
    if not any(label not in (None, 'other') for label in labels.values()):
        return {}
    if not explicit:
        if kind != 'xlsx' and row.keys() != following.keys():
            return {}
        # Two adjacent field/value rows are not a column heading followed
        # by data, even if the left field names contain credentials.
        if len(row) == 2 and row.keys() == following.keys():
            left, right = row
            if (labels[left] not in (None, 'other') and not labels[right]
                    and _title(following[left][1]) and not _title(following[right][1])):
                return {}
        # A heading is considered only at the start of a contiguous table.
        # Unknown headings need evidence in a separate, aligned value cell.
        if any(not labels[i] and raw for i, (_, raw) in row.items()):
            supported = any(
                k not in (None, 'other') and k not in PRIVATE_FIELDS and i in following
                and (not following[i][1] or following[i][1].casefold() in _EMPTY
                     or any(_value(k, *following[i]))) for i, k in labels.items())
            if not supported and not PRIVATE_FIELDS.intersection(labels.values()):
                return {}
    # A bare "Name" is contextual. A product or server inventory is not
    # a personnel chart, even when it has a free-form owner column.
    evidence = set(labels.values())
    personnel = {'employee', 'birth-date', 'certificate'}.intersection(evidence) or any(
        raw.casefold() in ('role', 'department', '직무', '역할', '소속') for _, raw in row.values())
    for i, (_, raw) in row.items():
        if raw.casefold() in ('name', '이름') and not personnel:
            if {'host', 'ip', 'domain'}.intersection(evidence):
                labels[i] = 'host'
            elif {'system', 'product'}.intersection(evidence):
                labels[i] = 'system'
    return labels


def table_candidates(text, kind='txt'):
    """Read independent columns without moving a value into an empty cell."""
    kind = kind.lstrip('.')
    values, headers = [], []
    sheet_names, requirements = set(), set()
    active = {}
    divider = False
    first = True
    for row, following in pairwise(chain(_rows(text, kind), (None,))):
        if not row:
            first, active, divider = True, {}, False
            continue
        if first:
            # An example or a list of actual values takes precedence over
            # wording that might otherwise be a policy description.
            names = tuple(name.casefold() for _, name in row.values())
            descriptions = (len(names) == 2 and (
                _title(names[0]) == 'secret'
                or names[0] in ('항목', '구분', 'field', 'item')
                and names[1] in ('설명', '정책', '방식', '처리 방식', 'description', 'policy', 'method')))
        if divider:
            divider = False
            continue
        explicit = bool(following and row.keys() == following.keys()
                        and all(_SEPARATOR.fullmatch(raw) for _, raw in following.values()))
        # A data row must not silently change the column layout. Accept an
        # explicit divider or an exact repeated non-secret heading only.
        signature = tuple((i, raw) for i, (_, raw) in row.items())
        if (first or explicit) and following:
            active = _heading(row, following, kind, explicit)
            title = signature
            policy = _policy_columns(row)
            password_sheet = kind == 'xlsx' and 'secret' in active.values()
            divider = explicit
        repeated = (active and signature == title and not PRIVATE_FIELDS.intersection(active.values()))
        if active and (first or explicit or repeated):
            if first and not explicit and len(row) == 2:
                left, right = row
                if active[left] in PRIVATE_FIELDS and active[right] is None:
                    # An unconfirmed second title may itself be a value.
                    values.extend(_named_value(row, kind))
            headers.extend((start, start+len(raw)) for i, (start, raw) in row.items() if active.get(i))
            first = False
            continue
        first = False
        if not explicit:
            values.extend(_named_value(row, kind, pairs=not active, descriptions=descriptions))
        if not active:
            continue
        for i, (start, raw) in row.items():
            if (policy and tuple(row) == policy and i == policy[1]
                    and _POLICY_ITEM.fullmatch(row[policy[0]][1]) and _LENGTH.fullmatch(raw)
                    and not any(copy_secret_spans(raw))):
                requirements.add((start, start + len(raw)))
                continue
            for value in _value(active.get(i), start, raw):
                values.append(value)
                # The flat XLSX reading uses the third CSV field for every
                # column. Only a genuine, separate name cell can correct it.
                if (password_sheet and value.kind in ('organization', 'system', 'person')
                        and raw.isalpha() and not any(copy_secret_spans(raw))):
                    sheet_names.add((value.start, value.end))
    policies = frozenset((h.start, h.end) for h in values if h.rule == 'policy')
    return Tables(tuple(values), tuple(headers), frozenset(sheet_names), frozenset(requirements), policies)
