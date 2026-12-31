"""Review copy-specific short labels in replies. They are never automatic keys."""
import re
from dataclasses import dataclass
from itertools import chain

from .codec import require
from .pseudonym_document import TOO_LARGE, indices, units
from .pseudonym_limits import COPY_LIMIT
from .pseudonym_result_names import reply_markers
from .ui_language import ui_text as t


@dataclass(frozen=True)
class Candidate:
    start: int
    end: int
    label: str
    coded: bool = False


def _coded(text, left, right, mapping):
    """Only intact label + code, without delimiters or with one pair of []."""
    if not 14 <= right-left <= 113:
        return None
    token = text[left:right]
    if not re.fullmatch(r'[^⟦⟧·\r\n]{1,100}·[0-9a-f]{12}', token):
        return None
    label = '⟦' + token + '⟧'
    if label not in mapping:
        return None
    if text[max(0, left-1):left] == '[' and text[right:right+1] == ']':
        left, right = left-1, right+1
    # Reject one-sided punctuation, nested markers, links and identifiers.
    if left and re.match(r'[\w/.:@·⟦⟧\[\]\-]', text[left-1]):
        return None
    if re.match(r'(?![가-힣])[\w(/@·⟦⟧\[\]\-]|\.\w', text[right:right+2]):
        return None
    return Candidate(left, right, label, coded=True)


def candidates(text, mapping):
    """Short labels and exact labels with changed brackets are suggestions only.

    Do not reinterpret a broken marker, a foreign code or part of a
    technical identifier. A Korean suffix can follow a short label.
    """
    names = {}
    for label in mapping:
        if label.startswith('⟦') and '·' in label and label.endswith('⟧'):
            plain = label[1:label.rindex('·')]
            names[plain] = None if plain in names else label
    if not names:
        return
    pattern = re.compile(
        r'(?<![\w·⟦./@-])(?:' + '|'.join(map(re.escape, sorted(names, key=len, reverse=True))) +
        r')(?!(?![가-힣])[\w/@-]|\.\w|[ \t]*[·⟧])')
    start = 0
    for left, right in chain(reply_markers(text), [(len(text), len(text))]):
        for match in pattern.finditer(text, start, left):
            label = names[match[0]]
            if label:
                yield Candidate(match.start(), match.end(), label)
        variant = _coded(text, left, right, mapping)
        if variant:
            yield variant
        start = right


def _one(send, frame, copy, text, item, n, total):
    i, j = item.start, item.end
    before = text[max(0, i-100):i]
    context = before + text[i:j+100]
    raw = copy.mapping[item.label]
    prompt = (t('괄호가 달라졌습니다. 이름과 구분값이 일치합니다. 이곳만 복원할까요?',
                'The brackets changed. The label and copy code match. Restore this occurrence?')
              if item.coded else
              t('다른 사본과 같은 이름일 수 있습니다. 이곳만 복원할까요?',
                'Another copy may use this label. Restore just this occurrence?'))
    title = t('가명 확인', 'Review alias') + f'  {n}/{total}  ·  ' + copy.code
    display = text[i:j] + ' → ' + raw + '\n\n'
    a = units(display + before)
    b = a + units(text[i:j])
    page = frame('restoreCandidate', title, prompt, display + context,
                 'restoreHere', 'skipHere', marks=[[a,b,'warning']], focus=[a,b])
    return send(page)['action']


def _group(send, frame, copy, text, group):
    """Only an explicit confirmation can restore any row, including other pages."""
    first, size, excluded = 0, 40, set()
    item = group[0]
    sample = text[item.start:item.end]
    title = sample + ' → ' + copy.mapping[item.label]
    if not item.coded:
        title += '  ·  ' + copy.code
    caution = (t('괄호가 바뀌었지만 이름과 구분값이 일치합니다.',
                 'The brackets changed. The labels and copy codes match.')
               if item.coded else
               t('다른 사본도 이 이름을 쓸 수 있습니다.', 'Other copies may use the same alias.'))
    while True:
        rows, lines, offset = [], [], 0
        end = min(first + size, len(group))
        for index in range(first, end):
            occurrence = group[index]
            left, right = occurrence.start, occurrence.end
            before = text[max(0,left-36):left].split('\n')[-1]
            after = text[right:right+36].split('\n')[0]
            mark = t('[제외]', '[Skip]') if index in excluded else t('[적용]', '[Include]')
            line = f'{mark} {index+1}.  {before}▸{text[left:right]}◂{after}'
            lines.append(line)
            rows.append((offset, offset + units(line), index))
            offset = rows[-1][1] + 1
        total = len(group) - len(excluded)
        hint = caution + ' ' + t('복원할 위치를 확인하세요.', 'Check the occurrences to restore.')
        hint += f'  {first+1}–{end} / {len(group)}'
        outside = total - sum(k not in excluded for k in range(first,end))
        if outside:
            hint += t(f'  ·  다른 페이지 {outside}곳 포함', f'  ·  Includes {outside} on other pages')
        actions = (['earlier'] if first else []) + (['later'] if end < len(group) else [])
        actions.append('skip')
        if excluded:
            actions.append('reset')
        if total:
            actions.append('applyAll')
        page = frame('batch', title, hint, '\n'.join(lines), *actions, 'back')
        labels = {
            'earlier': t('이전 위치', 'Previous matches'),
            'later': t('다음 위치', 'More matches'),
            'applyAll': t(f'선택한 {total}곳 복원', f'Restore {total} selected'),
        }
        for pair in page['actions']:
            if pair[0] in labels:
                pair[1] = labels[pair[0]]
        answer = send(page)
        action = answer['action']
        if action == 'skip':
            a, b = answer['start'], answer['end']
            indices(page['text'], a, b)
            if a < b:
                excluded.symmetric_difference_update(k for i,j,k in rows if a < j and b > i)
        elif action == 'reset':
            excluded.clear()
        elif action in ('earlier','later'):
            first += size if action == 'later' else -size
        elif action == 'applyAll':
            return [part for k,part in enumerate(group) if k not in excluded]
        elif action == 'back':
            return []
        else:
            return None


def coded_starts(text, matches):
    return {m.start + (text[m.start] == '[') for m in matches if m.coded}


def confirm(send, frame, copy, text, matches):
    codes = coded_starts(text, matches)
    mixed = any(i not in codes and text[i:j] not in copy.mapping for i,j in reply_markers(text))
    if not mixed:
        mixed = any(m[1] != copy.code for m in re.finditer(r'·([a-fA-F0-9]{12})', text))
    # Never combine a coded correction and a short alias, even for the same name.
    groups = {}
    for n, item in enumerate(matches):
        key = n if mixed else (item.label, item.coded)
        groups.setdefault(key, []).append(item)
    selected = []
    for n, group in enumerate(groups.values(), 1):
        if len(group) == 1:
            action = _one(send, frame, copy, text, group[0], n, len(groups))
            if action == 'cancel':
                break
            if action == 'restoreHere':
                selected.extend(group)
        else:
            choice = _group(send, frame, copy, text, group)
            if choice is None:
                break
            selected.extend(choice)
    parts, last, size = [], 0, len(text.encode())
    for item in sorted(selected, key=lambda m: m.start):
        i, j = item.start, item.end
        size += len(item.label.encode()) - len(text[i:j].encode())
        require(size <= COPY_LIMIT, TOO_LARGE)
        parts.extend((text[last:i], item.label))
        last = j
    return ''.join([*parts,text[last:]])
