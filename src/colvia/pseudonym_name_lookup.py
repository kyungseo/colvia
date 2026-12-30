"""Session-only navigation for a list of exact spellings supplied by the reader."""

from unicodedata import category

from .codec import RecordError
from .pseudonym_document import indices
from .pseudonym_detection import contains_private, private_pattern
from .pseudonym_limits import NAME_CHARACTERS


MAX_LINES = 64


def _terms(text):
    return text.replace('\r\n', '\n').replace('\r', '\n').replace('\t', '\n').removesuffix('\n').split('\n')


def _lookup(original, text, ko):
    # Return source coordinates or the first problem and its one-based line. Fields
    # rejected here must not be echoed into the next frame or a status.
    lines = _terms(text)
    if len(lines) > MAX_LINES:
        return (), ('65번 줄부터는 다음에 따로 찾으세요. 한 번에 64줄까지 입력할 수 있고 빈 줄도 한 줄로 셉니다.' if ko else
                    'Search from line 65 separately. Enter up to 64 lines at a time, including blank lines.'), MAX_LINES + 1
    result = []
    for line, value in enumerate(lines, 1):
        value = value.strip()
        if not value:
            continue
        if len(value) > NAME_CHARACTERS:
            return (), (f'{line}번 줄이 너무 깁니다. 256자 이내로 줄이세요.' if ko else
                        f'Line {line} is too long. Shorten it to 256 characters or fewer and try again.'), line
        if any(category(c) in ('Cc', 'Cf', 'Cs', 'Zl', 'Zp') for c in value):
            return (), (f'{line}번 줄에 보이지 않는 문자가 있습니다. 지우고 다시 찾으세요.' if ko else
                        f'Remove invisible characters from line {line} and try again.'), line
        i = original.find(value)
        result.append((line, i, i + len(value) if i >= 0 else -1, original.count(value)))
    if not result:
        return (), ('이름을 한 줄에 하나씩 입력하세요.' if ko else 'Enter one name per line.'), 1
    return tuple(result), '', None


def _row(body, answer):
    try:
        i, j = indices(body, answer['start'], answer['end'])
    except RecordError:
        return None
    part = body[i:j].removesuffix('\n')
    if not part.strip() or '\n' in part:
        return None
    return body.count('\n', 0, i)


def _select(doc, left, right):
    value = doc.original[left:right]
    if not value:
        return False
    # A name can occur inside a disclosed contact and later on its own.
    # Count both, but never widen a substring to the whole contact.
    contacts = iter(e for e in doc.edits if e.kind == 'disclosed')
    contact = next(contacts, None)
    for start, end in doc.visible_runs():
        while (i := doc.original.find(value, start, end)) >= 0:
            j = i + len(value)
            start = j
            while contact and contact.end <= i:
                contact = next(contacts, None)
            if contact and contact.start < j and (i, j) != (contact.start, contact.end):
                continue
            focus = doc._focus(i, j)
            try:
                if doc.selection(*focus) == (i, j):
                    doc.focus = focus
                    return True
            except RecordError:
                pass
    return False


def _notice(doc, line, count):
    return (f'목록 {line}번 · 사본에 {count}곳 남았습니다. 선택할 수 있는 첫 위치를 확인하세요.'
            if doc.language == 'ko' else
            f'Line {line} · {count} still visible. Check the first selectable match.')


def next_name(doc, locations, after):
    """Find the next line with a visible occurrence. Never apply an edit."""
    # Keep the input line numbers, but cycle through distinct spellings.
    # Equal first-match ranges denote equal exact strings. Misses have no range.
    first = {}
    for row, (_, i, j, total, _) in enumerate(locations):
        if total:
            first.setdefault((i, j), row)
    if after >= 0:
        after = first.get(locations[after][1:3], after)
    for step in range(1, len(locations) + 1):
        row = (after + step) % len(locations)
        line, i, j, total, _ = locations[row]
        if first.get((i, j)) != row:
            continue
        if _select(doc, i, j):
            notice = _notice(doc, line, doc.remaining(i, j))
            if row <= after:
                notice = ('목록 처음으로 돌아왔습니다. ' if doc.language == 'ko' else
                          'Back at the start of the list. ') + notice
            return row, notice
    return after, ('바로 선택할 수 있는 이름이 없습니다. 이름 검색 결과를 확인하세요.' if doc.language == 'ko' else
                   'No name can be selected directly. Check Name results.')


def _previous_list(private, locations):
    # Reuse only validated rows in this review. Leave private rows empty
    # without changing the line numbers of the remaining names.
    rows = [''] * locations[-1][0] if locations else []
    omitted = False
    for line, _, _, _, term in locations:
        if private(term):
            omitted = True
        else:
            rows[line - 1] = term
    return '\n'.join(rows), omitted


def lookup(doc, display, locations, after):
    """Navigate only. Editing and bulk confirmation stay in the review window."""
    ko = doc.language == 'ko'
    # The document cannot change until this dialog returns. Check current
    # manual masks as well as locked values before echoing any search term.
    manual = private_pattern((doc.original[e.start:e.end] for e in doc.edits
                              if not e.reversible and not e.locked), chat_names=True)

    def private(term):
        return contains_private(term, doc._private) or contains_private(term, manual)

    enter = not locations
    error_line = None
    notice = ''
    while True:
        if enter:
            actions = ['lookUp', 'clearNames', 'back'] if locations else ['lookUp']
            draft, omitted = _previous_list(private, locations) if error_line is None else ('', False)
            if omitted:
                notice = ('가림 대상이 있는 줄은 비워 두었습니다.' if ko else
                          'Lines with protected values were left blank.')
            answer = display('names', '이름, 주소, 계정 등 찾을 표현을 한 줄에 하나씩 입력하세요' if ko else
                             'Enter names, addresses or IDs, one per line',
                             '탭으로도 구분할 수 있습니다. 최대 64개, 각 256자까지입니다. 입력한 표현은 결과에 보이며 목록은 저장하지 않습니다.'
                             if ko else 'You can also separate entries with tabs. Enter up to 64 items of 256 characters each. Your entries appear in the results and are not saved.',
                             draft, *actions, status=notice,
                             **({'errorLine': error_line} if error_line is not None else {}),
                             captions={'back': '이전 검색 결과로' if ko else 'Back to previous results'})
            if answer['action'] == 'clearNames':
                return (), -1, '이전 이름 검색 결과를 지웠습니다.' if ko else 'Previous name results cleared.'
            if answer['action'] == 'lookUp':
                found, notice, error_line = _lookup(doc.original, answer['text'], ko)
                if not found:
                    continue
                # The owner can see their own validated input in this results view.
                # Do not send names in status, navigation, copies or saved metadata.
                terms = _terms(answer['text'])
                locations = tuple((*item, terms[item[0]-1].strip()) for item in found)
                after = -1
            elif not locations or answer['action'] != 'back':
                return locations, after, ''
            notice = ''
            error_line = None
            enter = False

        rows, counts, first = [], [], {}
        for line, i, j, total, term in locations:
            count = doc.remaining(i, j) if total else 0
            counts.append(count)
            label = f'목록 {line}번' if ko else f'Line {line}'
            prior = first.setdefault(term, line)
            if prior != line:
                label += f' ({prior}번과 같음)' if ko else f' (same as line {prior})'
            if private(term):
                label += ' · 〔가림〕' if ko else ' · 〔Masked〕'
            else:
                label += f' · {term}'
            if not total:
                label += ' · 원본에 없음' if ko else ' · Not found in original'
            elif not count:
                label += ' · 사본에 없음' if ko else ' · No longer visible'
            rows.append(f'{label}  ·  원본에서 {total}곳  ·  사본에 그대로 보임 {count}곳' if ko else
                        f'{label}  ·  Original {total}  ·  Still visible {count}')
        body = '\n'.join(rows)
        actions = ['pickName'] if any(counts) else []
        title = '이름별 검색 결과' if ko else 'Matches by input line'
        if actions:
            hint = ('결과 한 줄을 클릭하고 ‘남은 위치로 이동’을 누르세요. 선택할 수 있는 첫 위치가 표시됩니다.' if ko else
                    'Click a row and choose Go to visible match. Check the first selectable match before editing.')
        else:
            hint = ('사본에 그대로 보이는 이름이 없습니다. 원본에서도 찾지 못했다면 입력한 표기를 확인하세요.' if ko else
                    'No exact name is visible. For zero original matches, check the spelling.')
        hint += (' 가명·가림 표시 속 글자는 세지 않습니다.' if ko else
                 ' Matches in aliases or mask labels are excluded.')
        answer = display('nameHits', title, hint, body, *actions, 'names', 'back', status=notice,
                         previewText=doc.text, names_label='이름 목록 수정' if ko else 'Edit name list',
                         captions={'back': '결과 두고 돌아가기' if ko else 'Keep results and return'})
        if answer['action'] == 'names':
            enter, notice = True, ''
            continue
        if answer['action'] != 'pickName':
            return locations, after, ''
        row = _row(body, answer)
        if row is None:
            notice = '결과 한 줄을 클릭하세요.' if ko else 'Click a single result row.'
        elif not locations[row][3]:
            line = locations[row][0]
            notice = (f'목록 {line}번은 원본에서 찾지 못했습니다. 띄어쓰기와 대소문자를 확인하세요.' if ko else
                      f'Line {line} was not found in the original. Check spacing and capitalization.')
        elif not counts[row]:
            notice = '이 줄은 사본에 남은 곳이 없습니다.' if ko else 'This row has no visible matches.'
        elif _select(doc, *locations[row][1:3]):
            return locations, row, _notice(doc, locations[row][0], counts[row])
        else:
            notice = ('다른 표시와 겹쳐 이 이름만 선택할 수 없습니다. 사본에서 해당 표시를 확인하세요.' if ko else
                      'The matches overlap marked text. Check the full marks in the copy.')
