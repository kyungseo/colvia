"""Local document review for a connected project, including a plain folder."""

from copy import deepcopy
from datetime import datetime
from pathlib import Path
import re
import subprocess
from unicodedata import normalize

from . import pseudonym_export as exports, pseudonym_reply as replies
from . import pseudonym_copy_editor as editor

from ._copydesk.engine.copy_names import EXTRA_PARTICLES, WIDTH, comparison, joined_name_spans, key, word_pattern
from .codec import RecordError, require
from .pseudonym_chat_store import ERROR, ChatStore, ProjectSource, SourceUnavailable
from .pseudonym_chat_window import window
from .pseudonym_detection import _EXTRA_ENDINGS, _MARKER, detect, private_pattern
from .pseudonym_name_clues import _person, full_name_spelling
from .pseudonym_rules import NAMES
from .pseudonym_review_checks import external_distribution_warning, has_distribution_restriction
from .pseudonym_document import Document, TOO_LARGE, indices, lines, marks_for
from .pseudonym_limits import COPY_LIMIT
from .pseudonym_owner_selection import choose_source, project_source_hint
from .pseudonym_result_names import restore_names, references
from .ui_language import ui_language, ui_text as t


_LABELS = {
    'copied': ('복사 완료', 'Copied'), 'busy': ('사용 중', 'Busy'),
    'different': ('불일치', 'Different'), 'unavailable': ('확인 불가', 'Cannot verify'),
    'back': ('돌아가기', 'Back'), 'editAgain': ('다시 고치기', 'Edit again'),
    'reviewVisible': ('남은 원문 확인·수정', 'Edit remaining originals'),
    'recent': ('최근 사본', 'Recent copies'), 'openCopy': ('이 사본 열기', 'Open this copy'),
    'showFolder': ('저장 폴더에서 보기', 'Show in folder'), 'copyPath': ('경로 복사', 'Copy path'),
    'copy': ('복사할 글 확인', 'Review before copying'), 'copyNow': ('클립보드에 복사', 'Copy to clipboard'),
    'reviewSave': ('저장할 글 확인', 'Review before saving'),
    'save': ('파일로 저장', 'Save file'), 'question': ('추가 질문에서 이름 가리기', 'Hide names in a follow-up'),
    'protected': ('보호 작업 안내', 'Protected Work'),
    'pasteResult': ('답변에서 이름 복원', 'Restore names in a reply'), 'paste': ('미리보기', 'Preview'),
    'applyAll': ('표시한 곳에 적용', 'Apply to listed matches'),
    'earlier': ('이전 사본', 'Older copy'), 'later': ('다음 사본', 'Newer copy'),
    'checkShort': ('가명 확인', 'Review aliases'),
    'skip': ('선택한 줄 빼기·다시 넣기', 'Skip or include selected rows'),
    'reset': ('모두 다시 선택', 'Select all again'),
    'restoreHere': ('여기만 복원', 'Restore here'), 'skipHere': ('그대로 두기', 'Leave unchanged'),
    'unknown': ('모르는 가명 보기', 'Unmatched aliases'),
    'file': ('파일 선택', 'Choose file'), 'cancel': ('닫기', 'Close')
}


def frame(mode, title, hint, text, *actions, marks=None, focus=None):
    buttons = [[a, t(*_LABELS[a])] for a in (*actions, 'cancel')]
    if mode in ('clipboard', 'paste', 'confirmSave'):
        buttons[-1][1] = t('돌아가기', 'Back')
    elif mode in ('restoreCandidate', 'original', 'restored'):
        buttons[-1][1] = t('취소', 'Cancel')
    return dict(mode=mode, title=title, hint=hint, text=text, actions=buttons,
                marks=marks or [], focus=focus or [0, 0])


def review(doc, send, *, revising=False):
    return editor.review(doc, send, frame, revising=revising)


def _known(text, mapping, hidden=()):
    """Resolve exact spellings first. Ambiguous or masked values stay masked."""
    values = {}
    masked = {key(v) for v in hidden}
    for label, original in mapping.items():
        spellings = values.setdefault(key(original), {})
        spellings[original] = None if original in spellings else label
    pattern = word_pattern(set(values), extra_particles=EXTRA_PARTICLES)
    if pattern:
        view, boundaries = comparison(text)
        for m in pattern.finditer(view):
            last = m[0][-1]
            if m['particle'] in _EXTRA_ENDINGS and not (last.isalpha() or '\u0300' <= last <= '\u036f'):
                continue
            try:
                i, j = boundaries[m.start()], boundaries[m.end()]
            except (KeyError, IndexError):
                continue
            choices = values.get(m[0], {})
            label = choices.get(text[i:j])
            if label is None and len(choices) == 1:
                label = next(iter(choices.values()))
            yield i, j, None if m[0] in masked else label
    if hidden:
        private = private_pattern(masked, chat_names=True)
        if private:
            view, boundaries = comparison(text)
            for m in private.finditer(view):
                # Folded matches can end inside a decomposed character.
                i, j = m.span()
                if isinstance(boundaries, dict):
                    while i not in boundaries:
                        i -= 1
                    while j not in boundaries:
                        j += 1
                yield boundaries[i], boundaries[j], None


_COPY_MARK = re.compile(_MARKER.pattern + r'|〔(?:가림|Masked)〕')


def _registered_name(label, value):
    if not _MARKER.fullmatch(label):
        return False
    kind = label[1:].split(' ', 1)[0]
    if kind in NAMES['person'] or kind in NAMES['organization']:
        return True
    # The manual Name action also accepts arbitrary words. Only use
    # spellings that independently look like a person's full name.
    if kind not in NAMES['name']:
        return False
    value = normalize('NFC', value.translate(WIDTH))
    return full_name_spelling(value) and _person(value)


_FILENAME_EDGES = frozenset('_＿-－‐‑*＊')


def _filename_edge(text, start, end):
    left, right = text[max(0, start-1):start], text[end:end+1]
    # A sentence-ending period alone is not a file extension.
    return (left in _FILENAME_EDGES or right in _FILENAME_EDGES
            or right in ('.', '．') and text[end+1:end+2].isalnum()
            or left in ('.', '．') and start > 1 and text[start-2].isalnum())


def _visible_names(text, mapping, *, joined=False):
    """A manual Name can denote an organization, abbreviation or short given name."""
    if joined:
        names = [v for label, v in mapping.items() if _MARKER.fullmatch(label) and
                 label[1:].split(' ', 1)[0] in (*NAMES['name'], *NAMES['person'], *NAMES['organization'])]
        spans = joined_name_spans(text, names)
    else:
        # Older copies could leave a manual short name in a filename or
        # emphasis. Keep the stricter full-name check for ordinary prose.
        registered = {k: v for k, v in mapping.items() if _registered_name(k, v)}
        manual = {k: v for k, v in mapping.items() if k not in registered and _MARKER.fullmatch(k)
                  and k[1:].split(' ', 1)[0] in NAMES['name'] and any(c.isalpha() for c in v)}
        # A folded match can have several labels. A warning never has to
        # choose one of them to perform a replacement.
        registered_keys = {key(v) for v in registered.values()}
        spans = ((i, j) for i, j, _ in _known(text, registered | manual)
                 if key(text[i:j]) in registered_keys or _filename_edge(text, i, j))
    marks = _COPY_MARK.finditer(text)
    mark = next(marks, None)
    for left, right in spans:
        while mark and mark.end() <= left:
            mark = next(marks, None)
        if not mark or right <= mark.start():
            yield left, right


def _has_visible_name(copy, *, joined=False):
    return next(_visible_names(copy.text, copy.mapping, joined=joined), None) is not None


def _joined_warning():
    return t('다른 글자나 숫자, 기호가 붙거나 띄어쓰기가 바뀐 이름이 남아 있을 수 있습니다. 공유 전에 확인하세요.',
             'A name may still appear with different spacing or next to letters, numbers or punctuation. Check before sharing.')


def prepare_question(text, mapping, language, *, hidden=(), kept=()):
    """Show a proposed question locally. Never automatically submit it."""
    mask = '〔가림〕' if language == 'ko' else '〔Masked〕'
    known = [(r.start,r.end) for r in references(text,mapping) if r.resolved]
    changes = []
    index = 0
    for i,j,label in sorted(_known(text, mapping, hidden), key=lambda r: r[0]):
        while index < len(known) and known[index][1] <= i:
            index += 1
        if index == len(known) or known[index][0] >= j:
            changes.append((i, j, label or mask))
    mapped = {(a,b) for a,b,_ in changes}
    kept = set(kept)
    for hit in detect(text, language=language, protected=known, chat_names=True):
        # Never generate a new reversible reference outside the approved mapping.
        if hit.locked:
            changes.append((hit.start, hit.end, mask))
        elif hit.reversible and text[hit.start:hit.end] in kept:
            continue
        elif (hit.start,hit.end) not in mapped:
            changes.append((hit.start, hit.end, mask))
    merged = []
    for i,j,label in sorted(changes, key=lambda x:x[0]):
        if merged and i < merged[-1][1]:
            a,b,old = merged[-1]
            if (a,b) != (i,j) or label != old:
                merged[-1] = (a,max(b,j),mask)
        else:
            merged.append((i,j,label))
    parts, last = [], 0
    for i,j,label in merged:
        parts.extend((text[last:i], label))
        last = j
    result = ''.join([*parts, text[last:]])
    require(len(result.encode()) <= COPY_LIMIT, TOO_LARGE)
    return result


def restored(text, mapping, language, *, hidden=(), short=()):
    """Do not look up unmarked words, approximations or another copy's labels."""
    changes = []
    raw, size, notes = restore_names(text,mapping,input_size=len(text.encode()),max_bytes=COPY_LIMIT,
                                    substitutions=changes,allow_unknown=True)
    require(raw and len(raw) == size, TOO_LARGE)
    body = raw.decode()
    unknown = [item for item in notes if not item.resolved]
    # Classify the local reply before restoring it. Mark a pasted original,
    # never flag a deliberate restoration as a provider disclosure.
    flags = [(i,j) for i,j,_ in _known(text,mapping,hidden)]
    flags.extend(joined_name_spans(text, mapping.values()))
    flags.extend((d.start,d.end) for d in detect(text, language=language, chat_names=True) if d.locked)
    flags.extend((m.start,m.end) for m in (*unknown, *short))
    # Exclude only the local substitutions. An input warning can straddle
    # a valid reference (for example a quoted password with a literal suffix).
    # Work on disjoint ranges to avoid rescanning a long reply per reference.
    merged = []
    for i, j in sorted(flags):
        if merged and i < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], j))
        else:
            merged.append((i, j))
    markers, change, shift = [], 0, 0
    for i, j in merged:
        while change < len(changes) and changes[change][0] < j:
            a, b, value = changes[change]
            if i < a:
                markers.append((i + shift, a + shift, 'warning'))
            i = max(i, b)
            if b > j:
                break
            shift += len(value) - (b - a)
            change += 1
        if i < j:
            markers.append((i + shift, j + shift, 'warning'))
    return body, marks_for(body, markers), len(unknown), len(markers)


def _unresolved(text, mapping, coded=()):
    """List the unmatched occurrences only in the local viewer, never in a saved copy."""
    line, cursor = 1, 0
    for ref in references(text, mapping, local_reply=True):
        if ref.resolved or ref.start in coded:
            continue
        line += text.count('\n', cursor, ref.start)
        cursor = ref.start
        yield t(f'답변 {line}행', f'Reply line {line}') + '   ' + ref.label


def _write(send, text):
    # Native side accepts this frame only immediately after an explicit
    # clipboard action for exactly these bytes. It reads back only its write.
    status = send(frame('write', '', '', text, 'copied', 'busy', 'different', 'unavailable'))['action']
    return status == 'copied'


def _copy(send, store, copy, text, verify_input=lambda: None, *, summary='', marks=None, edits=()):
    hint = t('복사하면 시스템 클립보드에 남고 다른 기기와 동기화될 수 있습니다.',
             'The system clipboard may sync with other devices.')
    while True:
        dialog = frame('clipboard', t('복사할 글','Text to copy'), summary.rstrip(), text,
                       *edits, 'copyNow', marks=marks)
        dialog['status'] = hint
        reply = send(dialog)
        action = reply['action']
        if action in edits:
            return reply
        if action != 'copyNow':
            return False
        require(store.load(copy.commitment) == copy, ERROR)
        verify_input()
        if _write(send, text):
            return True
        hint = t('복사한 글을 확인하지 못했습니다. 클립보드를 확인한 뒤 다시 복사하세요.',
                 'Could not verify the copied text. Check the clipboard before trying again.')


def _location(send, store, copy, path, body, proof, *, reply=False):
    notice = t('이 파일은 편집해도 됩니다. 이동·수정하거나 새로 등록한 파일은 Colvia가 추적하지 않습니다.',
               'You can edit this file. Colvia does not track files you move, edit or register later.')
    if reply:
        latest = store.load(copy.commitment, local=True)
        require(latest == copy, ERROR)
        if not latest.source_current:
            notice = _source_notice()
    while True:
        value = send(frame('location', t('파일을 저장했습니다.', 'File saved'), notice,
                           str(path), 'showFolder', 'copyPath', 'back'))
        if value['action'] in ('cancel', 'back'):
            return value['action']
        try:
            exports.verify(store, copy, path, body, proof)
            if value['action'] == 'copyPath':
                notice = (t('경로를 복사했습니다.', 'Path copied.') if _write(send, str(path))
                          else t('복사 결과를 확인하지 못했습니다.', 'Could not verify the copied path.'))
            else:
                exports.reveal(path)
                return 'back'
        except (OSError, RecordError, subprocess.SubprocessError):
            notice = t('파일이나 위치를 확인할 수 없습니다. 저장한 폴더를 확인하세요.',
                       'Cannot verify the file or location. Check the folder you saved it in.')


def _failure():
    return t('저장을 확인하지 못했습니다. 파일이 생겼는지 확인하세요. 프로젝트와 검색 폴더 밖의 새 파일도 저장되지 않으면 '
             '등록한 검색 자료를 확인하세요. 이름만 바꿔서는 해결되지 않을 수 있습니다.',
             'Save unconfirmed. Check for a partial file. If saving a new file outside projects and search '
             'folders also fails, check your registered search sources. Renaming alone may not help.')


def _source_notice():
    return t('원본이 바뀌었거나 찾을 수 없습니다. 답변은 복원할 수 있지만 원본의 가림값과 대조할 수 없습니다.',
             'Source changed or unavailable. You can restore replies without checking against masked originals.')


def _reply(send, store, copy, phrase, verify_input):
    title = t('이 기기에서만 복원', 'Local restoration') + '  ·  ' + copy.code
    notice = ''
    # Reuse extracted values only for this reply. Every redraw still verifies
    # project, registration, immutable approval, mapping and source bytes.
    checked = False
    while True:
        if checked:
            current = store.load(copy.commitment, local=True)
            require(current == copy, ERROR)
            if not current.source_current:
                hidden = None
                checked = False
        else:
            try:
                hidden, _ = store.filters(copy, local=True)
                checked = hidden is not None
            except RecordError as exc:
                if exc.code != 'copy-reading-changed':
                    raise
                hidden, checked = None, True
        short = tuple(replies.candidates(phrase, copy.mapping))
        body, marks, unknown, warnings = restored(phrase, copy.mapping, ui_language(),
                                                  hidden=hidden or (), short=short)
        count = len(short)
        coded = replies.coded_starts(phrase, short)
        unknown -= len(coded)
        status = t(f'확인할 가명 {count}곳 · 모르는 표식 {unknown}곳 · 강조 {warnings}곳. 저장하면 원래 이름이 포함됩니다.',
                   f'Aliases to check {count} · unmatched markers {unknown} · highlights {warnings}. Saves include original names.')
        if hidden is None:
            warning = (t('문서를 읽는 방식이 달라져 가린 값과 대조할 수 없습니다.',
                         'Text extraction changed. Cannot check against masked values.')
                       if checked else _source_notice())
            status = warning + ' ' + status
        actions = (('checkShort',) if short else ()) + (('unknown',) if unknown else ())
        hint = (notice + ' ' if notice else '') + status
        page = frame('restored', title, hint, body, *actions, 'save', 'back', marks=marks)
        page['saveName'] = f'colvia-reply-{copy.code[:6]}.md'
        answer = send(page)
        notice = ''
        if answer['action'] == 'checkShort':
            verify_input()
            require(store.load(copy.commitment, local=True) == copy, ERROR)
            phrase = replies.confirm(send, frame, copy, phrase, short)
            continue
        if answer['action'] == 'unknown':
            send(frame('original', t('모르는 가명', 'Unmatched aliases') + '  ·  ' + copy.code,
                       t('사본 구분값과 가명 전체가 일치해야 복원합니다.',
                         'Both the copy code and the entire alias must match.'),
                       '\n'.join(_unresolved(phrase, copy.mapping, coded)), 'back'))
            continue
        if answer['action'] != 'save':
            return None
        verify_input()
        path = Path(answer['text'])
        try:
            proof = exports.save(store, copy, path, body, restored=True)
        except (OSError, ValueError):
            require(store.load(copy.commitment, local=True) == copy, ERROR)
            notice = _failure()
            continue
        return _location(send, store, copy, path, body, proof, reply=True)


def _sharing_note(text, restricted=False):
    if restricted or has_distribution_restriction(text):
        return external_distribution_warning(ui_language()) + '\n'
    if restricted is None:
        return t('원본의 공유 조건을 다시 확인하세요. 가린 문구에 외부 공유 제한이 있을 수 있습니다.\n',
                 'Check the original sharing terms. Masked text could include a restriction on external sharing.\n')
    return ''


def _conversation(send, store, copy, question, restricted=False):
    prompt = (t('추가 질문에서 이름 가리기', 'Hide names in a follow-up') if question else
              t('답변에서 이름 복원', 'Restore names in a reply'))
    hint = t('이 사본에 맞는 글을 붙여 넣거나 프로젝트 밖의 TXT·MD 파일을 고르세요.',
             'Paste text for this copy or select a TXT or MD file outside the project.')
    typed = ''
    while True:
        answer = send(frame('paste', prompt + '  ·  ' + copy.code, hint, typed, 'paste', 'file'))
        if answer['action'] == 'cancel':
            return None, False
        path = None
        try:
            if answer['action'] == 'file':
                path = Path(answer['text'])
                raw = store.select(path, result=True)
                phrase = lines(raw.decode('utf-8-sig'))
            else:
                typed = phrase = lines(answer['text'])
            require(phrase.strip() and len(phrase.encode()) <= COPY_LIMIT, TOO_LARGE)
        except (OSError, ValueError):
            hint = t('비어 있지 않은 짧은 글이나 프로젝트 밖의 UTF-8 텍스트를 선택하세요.',
                     'Use nonempty text or a UTF-8 text file outside the project.')
            continue

        def verify_input():
            if path is not None:
                require(store.select(path, result=True) == raw, ERROR)

        try:
            if question:
                require(store.load(copy.commitment) == copy, ERROR)
                hidden, kept = store.filters(copy)
                body = prepare_question(phrase, copy.mapping, ui_language(), hidden=hidden, kept=kept)
                summary = _sharing_note(phrase, restricted)
                warnings = [(i, j, 'warning') for i, j in _visible_names(body, copy.mapping, joined=True)]
                if warnings:
                    summary += _joined_warning()
                if _copy(send, store, copy, body, verify_input, summary=summary,
                         marks=marks_for(body, warnings) if warnings else None):
                    return 'copied', False
            else:
                action = _reply(send, store, copy, phrase, verify_input)
                if action:
                    return 'restored', action == 'cancel'
        except SourceUnavailable:
            hint = _source_notice()
        except RecordError as error:
            # A valid input may expand beyond the limit after substitution.
            # Keep pasted text editable. Identity and permission failures stop.
            if question and error.code == 'copy-reading-changed':
                hint = t('문서를 읽는 방식이 달라져 질문을 가릴 수 없습니다. 입력한 글을 옮긴 뒤 원본을 다시 검토하세요.',
                         'Text extraction changed. Keep your draft and review the source again before masking the question.')
                continue
            if error.code != TOO_LARGE:
                raise
            hint = t('변환한 글이 너무 깁니다. 내용을 더 짧게 나눠 주세요.',
                     'The converted text is too long. Try a shorter passage.')


def _recent(store, send):
    items = store.recent()
    index = 0
    while index < len(items):
        moment, key = items[index]
        try:
            copy = store.load(key, local=True)
        except (OSError, ValueError):
            # Never offer an unverifiable copy. An older, intact one may still work.
            items.pop(index)
            index = min(index, max(0, len(items) - 1))
            continue
        title = t('최근 사본', 'Recent copies') + '  ·  ' + copy.source.name
        hint = datetime.fromtimestamp(moment / 1e9).strftime('%Y-%m-%d %H:%M') + '  ·  ' + copy.code
        hint += '\n' + t('이 사본을 열면 답변에서 이름을 복원할 수 있어요.',
                         'Open this copy to restore names in a reply.')
        if not copy.source_current:
            hint += '\n' + _source_notice()
        actions = ['openCopy']
        if index + 1 < len(items):
            actions.append('earlier')
        if index:
            actions.append('later')
        action = send(frame('recent', title, hint, copy.text, *actions, 'back'))['action']
        if action == 'openCopy':
            require(store.load(key, local=True) == copy, ERROR)
            return copy
        if action in ('cancel', 'back'):
            return None
        index += 1 if action == 'earlier' else -1
    send(frame('done', t('최근 사본', 'Recent copies'), '',
               t('이 프로젝트에서 다시 열 수 있는 사본이 없습니다.',
                 'No verified copies are available in this project.'), 'back'))


def _review_details(draft, copy, *, checks=None):
    if draft is None:
        return _sharing_note(copy.text, None) + t('다시 연 사본에는 당시의 표시와 개수가 보이지 않습니다. 수정하려면 원본 파일을 다시 선택하세요.\n',
                 'Reopened copies do not show the previous review highlights or counts. Select the original file again to make changes.\n'), []
    require(draft.text == copy.text and draft.code == copy.code, ERROR)
    checks = checks or editor.ReviewChecks(draft)
    marks, _ = editor.navigation(draft, checks)
    # Long summaries may scroll or wrap. The restriction must be visible
    # before a reader chooses either export route, including after edits.
    caution = checks.caution()
    return ((caution + '\n' + checks.summary() if checks.restricted else
             checks.summary() + '\n' + caution) + '\n', marks)


def use(copy, store, send, *, draft=None, source=None):
    default = t('저장한 사본도 공유 전에는 남은 원문을 확인하세요. 채팅에 쓰려면 ‘복사할 글 확인’을 누르세요.',
                'Check any visible originals before sharing this saved copy. Choose Review before copying to use it in chat.')
    restore_hint = t('답변은 채팅에 사용한 사본에서 복원하세요.',
                     'Restore each reply with the copy you used in that chat.')
    status, notice = 'approved', default
    copy_notice = ''
    new_copy = False
    while True:
        current = store.load(copy.commitment, local=True)
        require(current == copy, ERROR)
        title = t('이 기기에 저장한 사본', 'Copy on this device') + '  ·  ' + copy.source.name + '  ·  ' + copy.code
        actions = ['copy', 'reviewSave', 'question', 'pasteResult', 'protected', 'recent']
        checks = editor.ReviewChecks(draft) if draft is not None else None
        summary, marks = _review_details(draft, copy, checks=checks)
        sharing = checks.sharing_summary() if checks else summary.rstrip()
        edits = ['editAgain'] if draft is not None else []
        if checks and checks.has_visible_originals:
            edits.append('reviewVisible')
        if not current.source_current:
            actions = ['pasteResult', 'recent']
            notice = _source_notice()
        elif draft is not None:
            actions[2:2] = edits
        guidance = summary + notice if current.source_current else notice
        if copy_notice:
            guidance = copy_notice + (summary if current.source_current else notice)
            copy_notice = ''
        elif current.source_current and not new_copy:
            guidance += ' ' + restore_hint
        new_copy = False
        page = frame('approved', title, guidance, copy.text, *actions,
                     marks=marks if current.source_current else [])
        # New copies start near the edited passage, never with a live selection.
        if draft is not None:
            page['focus'] = [draft.focus[0]] * 2
        extension = '.md' if copy.source.suffix.lower() == '.md' else '.txt'
        page['saveName'] = f'colvia-copy-{copy.code[:6]}{extension}'
        answer = send(page)
        action, notice = answer['action'], default
        if action == 'cancel':
            break
        current = store.load(copy.commitment, local=True)
        require(current == copy, ERROR)
        if not current.source_current and action not in ('pasteResult', 'recent'):
            notice = _source_notice()
            continue
        if draft is None and action in ('copy', 'reviewSave') and _has_visible_name(copy):
            sharing += '\n' + t('등록한 이름과 같은 표현이 남아 있습니다. 그대로 공유해도 되는지 확인하세요.',
                               'Some text matches a registered name. Check that you meant to leave it visible.')
        elif action in ('copy', 'reviewSave') and _has_visible_name(copy, joined=True):
            sharing += '\n' + _joined_warning()
        if action == 'reviewSave':
            prompt = frame('confirmSave', t('저장할 글', 'Text to save'),
                           sharing,
                           copy.text, *edits, 'back', 'save', marks=marks)
            prompt['status'] = t('저장한 파일은 직접 관리하세요.', 'Keep the exported file private.')
            prompt['saveName'] = page['saveName']
            answer = send(prompt)
            action = answer['action']
            if action not in ('editAgain', 'reviewVisible', 'save'):
                continue
        elif action == 'copy':
            try:
                copied = _copy(send, store, copy, copy.text, summary=sharing, edits=edits, marks=marks)
            except SourceUnavailable:
                notice = _source_notice()
                continue
            if copied is True:
                status = 'copied'
                restore_label = t(*_LABELS['pasteResult'])
                copy_notice = t(
                    '사본을 복사했습니다. 채팅에 붙여 넣고 질문을 적어 보내세요.\n'
                    f'답변을 복사한 뒤 이 창의 ‘{restore_label}’을 누르세요. '
                    '창을 닫았다면 사본을 만든 폴더의 에이전트에게 다시 열어 달라고 하세요.\n',
                    'Copied. Paste the copy into your chat, add your question and send it.\n'
                    f'Copy the reply, then choose “{restore_label}” in this window. '
                    'If you closed it, ask the agent in the folder where you made the copy to reopen it.\n',
                )
            if not isinstance(copied, dict):
                continue
            answer, action = copied, copied['action']
        if action in ('editAgain', 'reviewVisible'):
            require(draft is not None and store.load(copy.commitment, local=True) == copy, ERROR)
            editing = deepcopy(draft)
            # Reopening a draft is not an instruction to select its first
            # unresolved mark. Keep the last caret, never an active edit range.
            caret = answer.get('start', draft.focus[0])
            indices(draft.text, caret, caret)
            editing.focus = [caret] * 2
            editing.renew_code()
            if editor.review(editing, send, frame, revising=True, review_visible=action == 'reviewVisible'):
                copy = store.approve(copy.source, source, editing)
                require((copy.text,copy.mapping) == (editing.text,editing.mapping), ERROR)
                draft, status = editing, 'approved'
                new_copy = True
                notice = t('새 사본입니다. 이전 답변은 이전 사본에서만 복원됩니다.',
                           'This is a new copy. Earlier replies need the previous copy.')
        elif action == 'recent':
            other = _recent(store, send)
            if other and other != copy:
                copy, draft, source, status = other, None, None, 'approved'
        elif action == 'protected':
            info = _sharing_note(copy.text, has_distribution_restriction(draft.original) if draft is not None else None) + t('프로젝트 채팅에서 “가명 사본으로 보호 작업을 시작해 줘”라고 요청하세요. '
                     'Git에 연결된 프로젝트와 지원되는 도구가 필요합니다. 보호 작업에서 가림과 전송을 다시 확인합니다.',
                     'Ask your project chat to start protected Work with a pseudonymous copy. '
                     'This needs a connected Git project and a supported tool. Review the redactions and delivery there.')
            send(frame('done', t('보호 작업', 'Protected Work'), '', info, 'back'))
        elif action == 'save':
            path = Path(answer['text'])
            try:
                proof = exports.save(store, copy, path, copy.text)
            except (OSError, ValueError):
                notice = _failure()
                continue
            status = 'saved'
            if _location(send, store, copy, path, copy.text, proof) == 'cancel':
                break
        elif action in ('question', 'pasteResult'):
            restricted = has_distribution_restriction(draft.original) if draft is not None else (has_distribution_restriction(copy.text) or None)
            outcome, close = _conversation(send, store, copy, action == 'question', restricted)
            if outcome:
                status = outcome
            if close:
                break
    return {'status':status, 'copy_id':copy.commitment}


def session(store, send, *, select=None, commitment=None, recent=False):
    if recent:
        copy = _recent(store, send)
        return use(copy, store, send) if copy else {'status':'closed'}
    if commitment:
        return use(store.load(commitment, local=True), store, send)
    instruction = t('프로젝트 밖의 원본을 선택하세요.', 'Choose an original outside this project.')
    while True:
        chosen = (select or choose_source)(t('가명 사본','Pseudonymous copy'), instruction, None,
                                           source_only=True, picker_hint=True)
        if chosen is None:
            return {'status':'closed'}
        path = Path(chosen[0])
        try:
            source = store.select(path)
            break
        except ProjectSource:
            instruction = project_source_hint()
    from ._copydesk.engine.copy_names import PreviewError
    from .platforms.pptx_pseudonym_driver import ReviewLimit
    from .presentation import pseudonym_limit_message
    suffix = path.suffix.lower()
    try:
        doc = Document.extract(source, suffix, ui_language(), allow_disclosure=True)
    except ReviewLimit as error:
        reason = error.reason
    except (PreviewError, UnicodeError):
        reason = 'pdf-unreadable' if suffix == '.pdf' else 'source-unreadable'
    except RecordError as error:
        if suffix != '.pdf' or error.code != 'scoped-git-pseudonym-copy-unproven':
            raise
        reason = 'pdf-unreadable'
    else:
        reason = None
    if reason:
        return {'status':'unavailable', 'message':pseudonym_limit_message(reason, chat=True)}
    if not review(doc, send):
        return {'status':'closed'}
    copy = store.approve(path, source, doc)
    require(copy.text == doc.text and copy.mapping == doc.mapping, ERROR)
    return use(copy, store, send, draft=doc, source=source)


def run(entry, project, commitment, *, recent=False):
    store = ChatStore(entry, project)
    with store.access():
        pass
    with window(ui_language()) as send:
        return session(store, send, commitment=commitment, recent=recent)
