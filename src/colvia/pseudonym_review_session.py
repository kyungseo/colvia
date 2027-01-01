"""Prepare and approve the exact agent copy in one owner-local window."""

from bisect import bisect_left, bisect_right
from collections import OrderedDict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re
from string import ascii_uppercase
from unicodedata import normalize

from ._copydesk.review_masks import MaskedCopy, Match, selected_phrase
from .pseudonym_review_cards import card_pages, display_cards, location, source_sections, title as section_title
from .pseudonym_approved_copy import encode_word
from ._copydesk.answer_names import LABEL
from ._copydesk.engine.copy_names import PreviewError, key, validate_text
from ._copydesk.engine.copy_office import LABELS, PRESENCE_ONLY, READING_NOTES, VISIBLE_OMISSIONS
from .ui_language import ui_text as _t
from .codec import RecordError, require
from .platforms.pptx_pseudonym_driver import JoinedName, MissingOriginalNames, ReviewLimit
from .pseudonym_intake import INTAKE_ERROR, MappingLimit, _mapping, encode_review_positions, render_review, review_positions
from .pseudonym_owner_selection import display_review_location, mask_kind
from .pseudonym_review_window import local_window
from .pseudonym_limits import COPY_LIMIT, NAME_CHARACTERS, NAME_LABEL_CHARACTERS, NAMES_COUNT, NAMES_LIMIT
from .pseudonym_result_names import references
from .pseudonym_work_recommendations import (category, covered, default_private_positions, overlaps,
                                             recommendations, suggested_names)

_PREVIEW_CHARACTERS = 12000
_ROWS = 14
_UNREAD = re.compile(r'^〔원본 (슬라이드 )?([0-9]+)(?:쪽)? 확인(?: 필요)? · (.+)〕$')


@dataclass(frozen=True)
class ApprovedCopy:
    names: dict
    offsets: tuple
    document: str
    preview: str | None
    word: bytes | None = field(default=None, repr=False)


def screen(heading, hint, body='', *, actions=(), inputs=(), rows=(), require_end=False,
           status=None, selection=False, dismiss=None, cancel_label=None):
    dismissal = ('cancel',cancel_label or _t('취소', 'Cancel')) if dismiss is None else ('discard',dismiss)
    return {'heading':heading,'hint':hint,'body':body,'actions':(*actions,dismissal),
            'inputs':inputs,'rows':rows,'requireEnd':require_end,'status':status,'selection':selection}


def pages(text):
    start = 0
    while start < len(text):
        if len(text)-start <= _PREVIEW_CHARACTERS:
            yield text[start:]
            break
        cut = text.rfind('\n',start,start+_PREVIEW_CHARACTERS)
        end = cut+1 if cut >= start else start+_PREVIEW_CHARACTERS
        yield text[start:end]
        start = end


def _missing(text):
    unread = [line for line in text.splitlines() if _UNREAD.fullmatch(line)
              or re.fullmatch(r'\[Check original slide [0-9]+\. .+\]',line)]
    if not unread and ('〔원본 확인 필요' in text or '[Check the original. Some tables,' in text):
        unread = [_t(
            '원본에서 읽지 못한 그림·표 또는 다른 요소를 확인하세요.',
            'Check the original for unreadable images, tables or other elements.')]
    return unread


def _display_omission(note):
    """Translate known annotations only in the owner-local omissions list."""
    match = _UNREAD.fullmatch(note)
    if match is None:
        return note
    slide, number, detail = match.groups()
    labels = {
        '그림 내용 제외': 'Image content omitted',
        '읽지 못한 표 제외': 'Unreadable table omitted',
        '판독할 수 없는 텍스트 제외': 'Unreadable text omitted',
        '스캔 또는 이미지 전용 페이지 제외': 'Scanned or image-only page omitted',
        '도형이 겹친 곳의 문구를 생략했습니다. 필요한 조건이 있는지 원본에서 확인해 주세요.':
            'Text from overlapping shapes was omitted. Check the original for missing terms.',
    }
    items = detail.split(' · ')
    if all(item in labels for item in items):
        explanation = ' · '.join(labels[item] for item in items)
    elif background := re.fullmatch(
            r'배경 문구 ([0-9]+)개를 생략했습니다\. 앞 도형에 가려졌는지 확인할 수 없어 화면에 보이는 글도 빠졌을 수 있습니다\.',
            detail):
        explanation = f'{background[1]} background text items omitted. Some visible text may be missing.'
    else:
        return note
    location = f'Original slide {number}' if slide else f'Original page {number}'
    return _t(note, f'{location} · {explanation}')


def _unchanged_parts(driver):
    """Reconstruct the same text before substitutions and record untouched segments."""
    text = driver.document.source
    fragments, parts = [], []
    cursor = correction = 0
    for first,last,original in driver.replacement_origins:
        if cursor < first:
            parts.append((cursor,first,correction))
        fragments.extend((text[cursor:first],original))
        correction += len(original) - (last-first)
        cursor = last
    if cursor < len(text):
        parts.append((cursor,len(text),correction))
    fragments.append(text[cursor:])
    return ''.join(fragments),parts


def _translate(span, parts, starts):
    first,last = span
    index = bisect_right(starts,first)-1
    if index >= 0:
        _,end,delta = parts[index]
        if last <= end:
            return first+delta,last+delta
    return None


def _rebase(old, new, selected):
    if not selected or old.document.source == new.document.source:
        return set(selected),()
    baseline, previous = _unchanged_parts(old)
    updated, current = _unchanged_parts(new)
    if baseline != updated:
        return set(),tuple(sorted(selected))
    reverse = [(first+delta,last+delta,-delta) for first,last,delta in current]
    previous_starts = [first for first,_,_ in previous]
    reverse_starts = [first for first,_,_ in reverse]
    kept, unresolved = set(),[]
    for span in sorted(selected):
        neutral = _translate(span,previous,previous_starts)
        relocated = _translate(neutral,reverse,reverse_starts) if neutral else None
        if relocated:
            kept.add(relocated)
        else:
            unresolved.append(span)
    return kept,tuple(unresolved)


def _name_input_error(fields):
    original, label = (field.strip() for field in fields)
    for index, value in enumerate(fields):
        try:
            validate_text(value)
        except PreviewError:
            return index, _t('표시할 수 없는 문자가 있어요. 해당 칸에 이름을 다시 입력하세요.',
                             'This field contains an unsupported character. Retype the name.')
        if value and (value.splitlines() != [value] or '\t' in value):
            return index, _t('이름은 줄바꿈이나 탭 없이 한 줄로 입력하세요.',
                             'Enter the name on one line without tabs.')
    if not original:
        return 0, _t('원본에 나오는 실제 이름을 입력하세요.', 'Enter the real name from the original.')
    if not label:
        return 1, _t('바꿀 이름을 입력하거나 추천 가명을 고르세요.',
                     'Enter a replacement name or choose the suggested alias.')
    if len(original)>NAME_CHARACTERS:
        return 0, _t('실제 이름은 {0:,}자까지 입력할 수 있어요. 이름을 줄여 주세요.',
                     'A real name can contain up to {0:,} characters. Shorten this name.').format(NAME_CHARACTERS)
    if len(label)>NAME_LABEL_CHARACTERS:
        return 1, _t('바꿀 이름은 {0:,}자까지 입력할 수 있어요. 이름을 줄이거나 추천 가명을 고르세요.',
                     'A replacement can contain up to {0:,} characters. Shorten it or choose the suggestion.').format(NAME_LABEL_CHARACTERS)
    if LABEL.fullmatch(label) is None:
        if LABEL.fullmatch(' '.join(label.split())):
            return 1, _t('가명의 분류와 기호 사이를 보통 공백 한 칸으로 띄우세요. 예를 들어 ‘기관 A’라고 입력하세요.',
                         'Use one regular space between the category and code, as in Organization A.')
        if LABEL.fullmatch(normalize('NFC',label)):
            return 1, _t('분리되어 입력된 글자가 있어요. 바꿀 이름을 다시 쓰거나 추천 가명을 고르세요.',
                         'Some characters were entered in decomposed form. Retype the replacement or choose the suggestion.')
        return 1, _t('사용할 수 없는 가명 형식이에요. ‘기관 A’나 ‘부서 B’처럼 입력하거나 추천 가명을 고르세요.',
                     'Enter an alias such as Organization A or Department B, or choose the suggested alias.')
    return None, ''


def _name_list_limit():
    return _t('등록 목록의 한도인 {0:,}개 또는 {1:,} KiB를 넘어요. 쓰지 않는 이름을 목록에서 빼고 다시 추가하세요.',
              'The list exceeds {0:,} names or {1:,} KiB. Remove unused names from the list and try again.').format(
                  NAMES_COUNT,NAMES_LIMIT//1024)


def _unconfirmed_suggested_name(label):
    return _t('‘{0}’의 이름을 추천한 위치에만 적용할 수 없어요. 목록에서 이 이름을 빼고 다시 반영하세요.',
              'Could not apply “{0}” only at the suggested locations. Remove it from the list before applying.').format(label)


def _suggested_name(used):
    kind = _t('기관','Organization')
    for index in range(len(used)+1):
        number, letter = divmod(index,len(ascii_uppercase))
        value = kind+' '+ascii_uppercase[letter]+(f'-{number}' if number else '')
        if value not in used:
            return value
    raise AssertionError('Each suggestion must have a distinct label')



class Review:
    def __init__(self, source, source_type, names, stored, ask, *, scope, editable_names, driver=None, reused=False, agent=None, previous=None):
        self.source,self.source_type,self.ask = source,source_type,ask
        self.scope,self.editable_names=scope,editable_names
        self.names=dict(names)
        self.reused = reused
        self.agent = agent
        self.previous = previous
        self.driver = driver if driver is not None else render_review(
            source,source_type,self.names,stored,manual_review=True,csv_headings=source_type=='.csv')
        body = self.driver.document.source
        self.positions=set(review_positions(stored,body))
        self.preselected_private = False
        self.saved_unproven = (stored is not None and not self.positions and
                               stored != encode_review_positions(body,()))
        self.page=0
        self.preview_sections=()
        self._card_contents={}
        self._changed_card_labels=set()
        self.message = (_t('이전에 고른 가림 위치를 적용했습니다. ', 'Your earlier mask choices are applied. ') if self.positions else '')
        self.mask_undo = None
        self.mask_changes = ()
        self.kept_recommendations = frozenset()
        self._unchecked_name_suggestions = set()
        self._recommendations_cache = None
        self._preview_cache = None
        self._notes_cache = None
        self._location_cache = None
        self._queries = OrderedDict()
        self._frame_number = 0

    def _omissions(self, text, cards=None):
        if self.source_type != '.pdf':
            return _missing(text)
        # PDF annotations already have a trusted page number. A matching line
        # authored in the document is not evidence of an omission.
        notes = self.driver.pdf_notes
        if cards is None:
            return [note for _, note in notes]
        if not notes:
            return []
        by_note = {note: page for page, note in notes}
        visible = set()
        for label, body in cards:
            page_title = label.partition(' · ')[0]
            for line in body.splitlines():
                if line in by_note and section_title('page', by_note[line]) == page_title:
                    visible.add(line)
        return [note for _, note in notes if note in visible]

    def source_review_notes(self):
        if self._notes_cache is not None and self._notes_cache[0] is self.driver:
            return self._notes_cache[1]
        groups={
            'unread': [_display_omission(note) for note in self._omissions(self.driver.document.source)],
            'omitted': [], 'reading': [],
        }
        for category,count,locations in self.driver.office_notices:
            label = _t(*LABELS[category])
            amount = _t('있음', 'present') if category in PRESENCE_ONLY else f'{count:,}'
            if category=='unsupported_formula':
                label=_t('지원하지 않는 수식의 셀', 'Cells with unsupported formulas')
            group = ('unread' if category in VISIBLE_OMISSIONS else
                     'reading' if category in READING_NOTES else 'omitted')
            location = ', '.join(locations) if locations else _t(
                '정확한 원본 위치 미확인', 'Exact source location unavailable')
            groups[group].append(f'{label} · {amount} · {location}')
        descriptions={
            'unread': _t('사본에서 빠지거나 읽지 못한 내용 · 원본에 필요한 조건이 있는지 확인하세요',
                         'Missing or unreadable content · Check the original for required terms'),
            'omitted': _t('의도적으로 제외한 내용 · 숨김 내용이나 메모가 필요한지 원본에서 확인하세요',
                          'Intentionally excluded content · Check the original for needed hidden material or comments'),
            'reading': _t('사본에 포함한 값의 읽는 방식 · 수식은 다시 계산하지 않았습니다. 원본에서 저장값과 참조 범위를 확인하세요',
                          'How included values were read · Formulas were not recalculated. Check saved values and referenced cells in the original'),
        }
        notes='\n\n'.join(descriptions[group]+'\n'+'\n'.join(lines) for group,lines in groups.items() if lines)
        self._notes_cache=(self.driver,notes)
        return notes

    def review_sources(self):
        notes=self.source_review_notes()
        return self.ask(screen(_t('원본 확인 사항', 'Source review notes'),
                               _t('표시된 위치를 내 기기에서 원본과 대조하세요.',
                                  'Compare the listed locations with the original on this device.') if notes else
                               _t('별도로 확인할 항목이 없습니다.', 'There are no additional items to check.'),
                               notes, dismiss=_t('미리보기로', 'Back to preview')))['action']

    def editor(self, kind, heading, hint, *, inputs, inline, panels, error_field=None):
        action, label=inline
        footer=(('apply',_t('반영','Apply')),)
        rows=tuple(row for _,items in panels for row in items)
        row_actions=tuple((row[1],row[2]) for row in rows if row[1])
        frame=screen(heading,hint,inputs=inputs,actions=(*footer,inline,*row_actions),
                     dismiss=_t('취소','Cancel changes'))
        frame.update(editor={'kind':kind,'inline':action,'panels':panels,
                             'footer':('discard','apply')})
        if error_field is not None:
            frame['errorField']=error_field
        return self.ask(frame)

    def rename(self):
        names=dict(self.names)
        hint=''
        error_field=None
        fields=('', '')
        missing=set()
        suggested={}
        repair=None
        repair_hint=_t('원본에서 이 실제 이름을 찾지 못했어요. 원문 표기로 고쳐 ‘추가 →’를 누르거나 목록에서 이 항목의 ×를 누르세요.',
                       'This real name was not found in the original. Correct its spelling and select “Add →”, or select × on this entry in the list.')
        _, _, _, marked = self._recommendation_data()
        literal={ref.label for ref in marked}
        while True:
            self._frame_number+=1
            suggestion=_suggested_name(literal | names.keys())
            rows=[(_t('추천 가명 · {0}','Suggested alias · {0}').format(suggestion),
                   'suggest-name',_t('입력란에 넣기','Use suggestion'),
                   _t('{0} 입력란에 넣기','Use {0} as the replacement').format(suggestion))]
            available=self._available_name_suggestions(names)
            if available:
                offer=_t('이름 추천 {0:,}개','Suggested names ({0:,})').format(len(available))
                rows.append(('', 'suggest-names', offer,
                             _t('사람과 기관의 이름 추천을 확인합니다.','Review suggested people and organizations.')))
            for index,(label,original) in enumerate(names.items()):
                text=f'{original} → {label}'
                if label in missing:
                    text+=_t(' · 원본에서 찾지 못함',' · Not found in the original')
                rows.append((text,f'remove-{self._frame_number}-{index}','×',
                             _t('{0} 빼기','Remove {0}').format(label)))
            inputs=((_t('실제 이름','Real name'),fields[0],_t('예: 푸른섬상점','Example: Blue Island Store')),
                    (_t('바꿀 이름','Replacement name'),fields[1],_t('예: 기관 A','Example: Organization A')))
            value=self.editor('names',_t('이름 바꾸기','Change names'),
                hint or _t('실제 이름은 이 기기에 남아요. 목록에 있는 이름을 한 번에 바꿉니다.',
                            'Real names stay on this device. Apply the names in the list together.'),
                inputs=inputs,inline=('add',_t('추가 →','Add →')),
                panels=((_t('등록 목록 · {0:,}개','Name list · {0:,}').format(len(names)),rows),),
                error_field=error_field)
            action=value['action']
            if action in ('discard','cancel'):
                return self.discard_batch(action)
            fields=tuple(value['values'])
            hint=''
            error_field=None
            if action=='suggest-names':
                additions=self.review_name_suggestions(available)
                if additions is None:
                    return 'cancel'
                if additions:
                    proposal=names | {item.label:item.original for item in additions}
                    try:
                        _mapping(proposal)
                    except MappingLimit:
                        hint=_name_list_limit()
                        continue
                    names=proposal
                    suggested.update((item.label,item) for item in additions)
                    hint=_t('선택한 이름을 목록에 추가했어요. ‘반영’을 누르면 사본에 적용됩니다.',
                            'Selected names were added to the list. Select “Apply” to update the copy.')
                continue
            if action=='suggest-name':
                fields=(fields[0],suggestion)
                hint=_t('추천 가명을 입력했어요. ‘추가 →’를 누르면 목록에 들어갑니다.',
                        'The suggested alias is in the field. Select “Add →” to put it in the list.')
                continue
            if action.startswith(f'remove-{self._frame_number}-'):
                label=tuple(names)[int(action.rsplit('-',1)[1])]
                if repair==label:
                    if fields==(names[label],label):
                        fields=('', '')
                    repair=None
                # Taking a name out of the draft is also an explicit opt-out.
                self._unchecked_name_suggestions.add(key(names[label]))
                del names[label]
                suggested.pop(label,None)
                missing.discard(label)
                continue
            if action=='add' or (action=='apply' and any(fields)):
                error_field,hint=_name_input_error(fields)
                if error_field is not None:
                    continue
                original,label=(field.strip() for field in fields)
                original_key=key(original)
                pending={name:value for name,value in names.items() if name!=repair}
                if label in pending:
                    error_field=1
                    hint=(_t('이 실제 이름과 가명은 이미 목록에 있어요. 목록을 확인하세요.',
                              'This real name and alias are already in the list. Check the list.')
                          if key(pending[label])==original_key else
                          _t('이 가명은 다른 실제 이름에 쓰이고 있어요. 다른 가명이나 추천 가명을 고르세요.',
                             'This alias already belongs to another real name. Enter a different alias or choose the suggestion.'))
                    continue
                if action=='apply':
                    if repair is not None:
                        error_field,hint=0,repair_hint
                    else:
                        error_field=1
                        hint=_t('목록에 추가하지 않은 이름이에요. ‘추가 →’를 누른 뒤 반영하세요. 쓰지 않을 이름이면 두 칸을 비워 주세요.',
                                'Select “Add →” before applying this name. To leave it out, clear both fields.')
                    continue
                previous_label=next((name for name,entry in pending.items() if key(entry)==original_key),None)
                previous=pending.get(previous_label)
                if repair is not None and previous is not None:
                    error_field=0
                    hint=_t('이 실제 이름은 이미 목록에 있어요. 원문 표기를 확인하거나 찾지 못한 항목을 목록에서 빼세요.',
                            'This real name is already in the list. Check its spelling in the original or remove the entry that was not found.')
                    continue
                proposal={old:entry for old,entry in pending.items() if key(entry)!=original_key}
                proposal[label]=original if previous is None else previous
                try:
                    _mapping(proposal)
                except MappingLimit:
                    hint=_name_list_limit()
                    continue
                names=proposal
                if previous_label in suggested:
                    suggested[label]=suggested.pop(previous_label)
                if repair is not None:
                    suggested.pop(repair,None)
                fields=('', '')
                missing.intersection_update(pending.keys() & names.keys())
                repair=None
                if previous is not None:
                    hint=_t('목록에 있던 이름의 가명을 바꿨어요. ‘반영’을 누르면 사본에 적용됩니다.',
                            'The replacement for this name was updated in the list. Select “Apply” to update the copy.')
                continue

            require(action=='apply',INTAKE_ERROR)
            if names==self.names:
                self.message=_t('이름이 바뀌지 않았어요.','No names changed.')
                return 'back'
            try:
                driver=self.driver.reconfigure(names)
                missing=set(names)-set(driver.names_in_copy)
            except MissingOriginalNames:
                missing=set(names)
            except ReviewLimit:
                hint=_t('이름을 바꾼 사본이 크기 한도를 넘어요. 일부 이름을 목록에서 빼거나 문서를 나눠 다시 준비하세요.',
                        'The copy with these names is too large. Remove some names from the list or prepare a smaller part of the document.')
                continue
            except RecordError:
                if not suggested:
                    raise
                hint=_unconfirmed_suggested_name(next(iter(suggested)))
                continue
            blocked=next((label for label in suggested if label in missing),None)
            if suggested and not missing:
                blocked=self._unconfirmed_suggestions(driver,suggested)
            if blocked is not None:
                hint=_unconfirmed_suggested_name(blocked)
                continue
            if missing:
                repair=next(label for label in names if label in missing)
                fields=(names[repair],repair)
                error_field,hint=0,repair_hint
                continue
            break

        kept,unresolved=_rebase(self.driver,driver,self.positions)
        if unresolved:
            decision,selection=self.resolve_rename(driver,kept,unresolved)
            if decision!='apply':
                return decision
            kept=selection
        changed=sum(self.names.get(label)!=name for label,name in names.items())
        removed=len(self.names.keys()-names.keys())
        self.kept_recommendations = frozenset(_rebase(self.driver, driver, self.kept_recommendations)[0])
        self.driver,self.names,self.positions=driver,names,kept
        self._queries.clear()
        self.mask_undo,self.mask_changes=None,()
        self.message=_t('이름 {0:,}개를 바꿨어요.','Changed {0:,} names.').format(changed) if changed else ''
        if removed:
            self.message+=_t(' 이름 {0:,}개를 목록에서 뺐어요.',' Removed {0:,} names from the list.').format(removed)
        return 'back'

    def discard_batch(self, action):
        if action=='cancel':
            return 'cancel'
        self.message=_t('이번 변경을 취소했습니다. 이전 이름과 가림은 그대로입니다.',
                        'Draft changes discarded. Your earlier names and masks are unchanged.')
        return 'back'

    @staticmethod
    def list_navigation(first,count,total):
        actions=()
        if first:
            actions+=(('prev',_t('이전 목록', 'Previous list')),)
        if first+count<total:
            actions+=(('next',_t('다음 목록', 'Next list')),)
        return actions

    def resolve_rename(self, driver, kept, unresolved):
        """Commit the name change only after each unproven mask has an owner decision."""
        old = self.driver.document
        lines = [position for position,char in enumerate(old.source) if char == '\n']
        for index,(first,last) in enumerate(unresolved,1):
            line = bisect_right(lines,first)+1
            phrase = selected_phrase(old.source[first:last],old.kind)
            matches = driver.find(phrase) if len(phrase.splitlines()) == 1 and phrase.strip() else ()
            hint = (_t(
                '{0:,}/{1:,} · 기존 사본 {2:,}줄의 가림입니다. 원래 위치를 확인할 수 없어 그대로 옮기지 않았습니다.',
                '{0:,}/{1:,} · Mask at line {2:,} of the previous copy. Verify where it belongs in the new copy.').format(index, len(unresolved), line))
            actions = (('recheck',_t('새 사본에서 위치 선택', 'Select in the new copy')),) if matches else ()
            description = (_t(
                '새 사본에서 같은 문구를 찾았습니다. 가릴 위치를 직접 골라 주세요.',
                'The new copy contains the same text. Choose where to mask it.') if matches else
                           _t(
                               '새 사본에서 같은 문구를 찾지 못했습니다. 이름을 그대로 두거나 이 위치의 가림을 해제하세요.',
                               'The text was not found in the new copy. Keep the current name or explicitly remove this mask.'))
            retry = ''
            while True:
                answer = self.ask(screen(_t('이름을 바꾸기 전에 가림을 확인해 주세요', 'Review masks before changing the name'),hint+retry,
                                         f'{description}\n\n{phrase}',actions=(
                                             *actions,('release',_t(
                                                 '이 위치 가림 해제',
                                                 'Unmask this location'))),
                                         dismiss=_t('이름 변경 취소', 'Cancel name changes')))['action']
                if answer == 'cancel':
                    return 'cancel',None
                if answer == 'discard':
                    self.message=_t(
                        '이름 변경을 취소했습니다. 이전 가림은 그대로입니다.',
                        'Name change canceled. Your earlier masks are still applied.')
                    return 'back',None
                if answer == 'release':
                    break
                if answer == 'recheck':
                    reviewed = self.choose_locations(matches,manual=True,initial=(),needs_choice=True)
                    if reviewed=='cancel':
                        return 'cancel',None
                    if reviewed=='discard':
                        continue
                    if reviewed:
                        kept.update(reviewed)
                        break
                    retry = _t(
                        ' 가릴 위치를 고르거나 가림 해제를 선택하세요.',
                        ' Choose a location to mask or explicitly remove the mask.')
        return 'apply',kept

    def automatic(self):
        groups=tuple(self.driver.groups().items())
        first=0
        if not groups:
            return self.ask(screen(_t('자동 가림 위치', 'Automatic mask locations'),_t('자동으로 찾은 항목이 없습니다.', 'No automatic masks were found.'),
                                   _t(
                                       '내부 주소, 서버 이름과 다른 민감한 내용이 있는지 미리보기를 확인하세요.',
                                       'Check the preview for internal addresses, server names and other sensitive text.'),
                                   dismiss=_t('미리보기로', 'Back to preview')))['action']
        while True:
            part=groups[first:first+_ROWS]
            rows=tuple((_t(
                '{0} · {1} · {2:,}곳',
                '{0} · {1} · {2:,} locations').format(mask_kind(kind), value[:100], len(hits)),
                        False,True) for (kind,value),hits in part)
            end=first+len(part)
            actions=(('locations',_t('선택 항목의 위치', 'Locations of selected items')),)
            if first:
                actions+= (('prev',_t('이전 목록', 'Previous list')),)
            if end < len(groups):
                actions+= (('next',_t('다음 목록', 'Next list')),)
            reply=self.ask(screen(_t('자동으로 가릴 내용', 'Automatically masked text'),_t(
                '{0:,}–{1:,} / {2:,}개 · 같은 값은 한데 표시합니다.',
                '{0:,}–{1:,} of {2:,} items · Identical text is grouped.').format(first + 1, end, len(groups)),
                                  rows=rows,actions=actions,dismiss=_t('미리보기로', 'Back to preview')))
            action=reply['action']
            if action in ('cancel','discard'):
                return action
            if action in ('prev','next'):
                first+=_ROWS if action=='next' else -_ROWS
                continue
            positions=tuple(hit for (_,hits),picked in zip(part,reply['selected']) if picked for hit in hits)
            if positions and self.positions_screen(positions,manual=False)=='cancel':
                return 'cancel'

    def _structure(self):
        if self._location_cache is None or self._location_cache[0] is not self.driver:
            sections=source_sections(self.driver)
            self._location_cache=(self.driver,sections,tuple(item[0] for item in sections))
        return self._location_cache[1:]

    def _match_at(self, span):
        first,last=span
        body=self.driver.document.source
        left=max(body.rfind('\n',0,first)+1,first-54)
        newline=body.find('\n',last)
        right=min(last+54,newline if newline!=-1 else len(body))
        sections,starts=self._structure()
        return Match(first,last,'manual',location(sections,starts,first),body[left:right])

    def _find_phrase(self, phrase):
        if phrase in self._queries:
            self._queries.move_to_end(phrase)
            return self._queries[phrase]
        matches=tuple(sorted({(hit.start,hit.end) for hit in self.driver.find(phrase)}))
        if len(matches)<=4096:
            self._queries[phrase]=matches
            if len(self._queries)>16:
                self._queries.popitem(last=False)
        return matches

    def find(self):
        phrase=hint=''
        error_field=None
        chosen=set(self.positions)
        matched_phrase=None
        unmatched_phrase=None
        matches=()
        offsets=[0,0]
        eligible=set()
        automatic=self.driver.mask_ranges(())
        ends=[last for _,last in automatic]

        def automatically_covered(span):
            index=bisect_left(ends,span[1])
            return index<len(ends) and automatic[index][0]<=span[0]

        while True:
            self._frame_number+=1
            commands={}
            panels=[]
            previous_results=matched_phrase is not None and phrase!=matched_phrase
            bulk=set() if previous_results else eligible-chosen

            def row(text,action,label,span=None):
                token=f'row-{self._frame_number}-{len(commands)}'
                commands[token]=(index,action,span)
                return text,token,label,f'{label} · {text}'

            heading_results=(_t('이전 검색 결과','Previous search results') if previous_results else
                             _t('검색 결과','Search results'))
            for index,(heading,spans) in enumerate((
                    (heading_results,matches),
                    (_t('직접 가림 목록','Manual masks'),sorted(chosen | self.positions)))):
                first=min(offsets[index],max(0,(len(spans)-1)//_ROWS*_ROWS))
                offsets[index]=first
                rows=[]
                end=min(first+_ROWS,len(spans))
                for span in spans[first:end]:
                    hit=self._match_at(span)
                    covered=automatically_covered(span)
                    text=f'{hit.location} · {hit.passage}'
                    if span in chosen and span not in self.positions:
                        text+=_t(' · 추가 예정',' · Will mask')
                    elif span not in chosen and span in self.positions:
                        text+=_t(' · 해제 예정',' · Will unmask')
                    elif span in self.positions:
                        text+=_t(' · 가림 적용됨',' · Mask applied')
                    if covered:
                        text+=_t(' · 자동 가림 유지',' · Automatically masked')
                    if index==0 and previous_results:
                        rows.append((text,'','',''))
                    elif (span in chosen)!=(span in self.positions):
                        rows.append(row(text,'undo',_t('되돌리기','Undo'),span))
                    elif span in chosen:
                        rows.append(row(text,'remove',_t('해제','Unmask'),span))
                    elif not covered:
                        rows.append(row(text,'add',_t('가리기','Mask'),span))
                    else:
                        rows.append((text,'','',''))
                if index==0 and len(matches)>1 and not first and bulk:
                    rows.append(row('', 'all',_t('모두 가리기','Mask all results')))
                if first:
                    rows.append(row('', 'page',( _t('이전 결과','Previous results')),(index,-_ROWS)))
                if end<len(spans):
                    rows.append(row('', 'page',_t('다음 결과','Next results'),(index,_ROWS)))
                if not rows:
                    rows.append((_t('문구를 검색하면 여기에 위치가 나와요.','Search to show locations here.') if index==0 else
                                 _t('직접 가린 위치가 없어요.','No manual masks.'),'','',''))
                else:
                    heading+=f' · {first+1}–{end} / {len(spans)}'
                panels.append((heading,rows))
            value=self.editor('mask',_t('직접 가리기','Mask text'),
                hint or _t('자동 가림은 유지됩니다. 위치별로 가리거나 해제한 뒤 한 번에 반영하세요.',
                            'Automatic masks stay in place. Mask or unmask individual locations, then apply together.'),
                inputs=((_t('찾을 문구','Text to find'),phrase,_t('예: internal.example','Example: internal.example')),),
                inline=('find',_t('위치 찾기','Find locations')),panels=panels,error_field=error_field)
            action=value['action']
            if action in ('cancel','discard'):
                return self.discard_batch(action)
            phrase,=value['values']
            hint=''
            error_field=None
            if action=='find':
                unmatched_phrase=None
                if not phrase.strip():
                    hint=_t('가릴 문구를 입력하고 ‘위치 찾기’를 누르세요.',
                            'Enter the text to mask and select “Find locations.”')
                elif phrase.splitlines()!=[phrase]:
                    hint=_t('한 줄에 있는 문구만 찾을 수 있어요. 줄바꿈 없이 다시 입력하세요.',
                            'Search one line at a time. Remove the line break and try again.')
                else:
                    try:
                        validate_text(phrase)
                    except PreviewError:
                        hint=_t('표시할 수 없는 문자가 있어요. 찾을 문구를 다시 입력하세요.',
                                'The search contains an unsupported character. Retype the text to find.')
                    else:
                        found=self._find_phrase(phrase)
                        if found:
                            matches=found
                            matched_phrase=phrase
                            eligible={span for span in matches if not automatically_covered(span)}
                            offsets[0]=0
                        else:
                            unmatched_phrase=phrase
                            hint=_t('같은 문구를 찾지 못했어요. 사본의 철자나 공백을 확인하고 다시 찾으세요.',
                                    'No matches. Check the spelling and spaces in the copy, then search again.')
                if hint:
                    error_field=0
                continue
            if action=='apply':
                if phrase and phrase!=matched_phrase:
                    error_field=0
                    if phrase==unmatched_phrase:
                        hint=_t('일치하는 위치가 없어요. 검색 칸을 비우면 선택한 위치만 반영됩니다.',
                                'No matching locations. Clear the search field to apply only the locations already selected.')
                    else:
                        hint=_t('이 문구의 위치를 확인하지 않았어요. ‘위치 찾기’를 누르거나 검색 칸을 비우고 선택한 위치만 반영하세요.',
                                'Find locations for this text, or clear the search field to apply only the locations already selected.')
                    continue
                changes=sorted(chosen ^ self.positions)
                return self.apply_masks(chosen,(self._match_at(span) for span in changes))
            require(action in commands,INTAKE_ERROR)
            panel,command,span=commands[action]
            if panel==0 and command!='page' and phrase!=matched_phrase:
                error_field=0
                hint=_t('검색 문구가 바뀌었어요. ‘위치 찾기’를 누른 뒤 가릴 위치를 선택하세요.',
                        'The search text has changed. Select “Find locations” before choosing what to mask.')
                continue
            if command=='all':
                chosen.update(bulk)
            elif command=='page':
                offsets[span[0]]+=span[1]
            elif command=='add' or (command=='undo' and span in self.positions):
                chosen.add(span)
            else:
                chosen.discard(span)

    def choose_locations(self, matches, *, manual, initial, needs_choice=False, staged=False):
        first=0
        temporary=set(initial)
        while True:
            positions=matches[first:first+_ROWS]
            end=first+len(positions)
            rows=tuple((f'{display_review_location(hit.location)} · {hit.passage[:180]}',
                        (hit.start,hit.end) in temporary if manual else True,manual)
                       for hit in positions)
            label = (_t('이 위치로 가리기', 'Mask this location') if needs_choice else
                     _t('선택 목록에 담기', 'Add selected locations to the list'))
            actions=(('apply',label if manual else _t('후보 목록으로', 'Back to candidates')),)
            dismiss = (_t('이 위치 선택 취소', 'Discard this location selection') if staged or needs_choice else
                       _t('후보 목록으로 돌아가기', 'Back to the candidate list'))
            if first:
                actions+=(('prev',_t('이전 위치', 'Previous locations')),)
            if end<len(matches):
                actions+=(('next',_t('다음 위치', 'Next locations')),)
            text=(_t(
                '가릴 위치에 표시하세요. 표시를 풀면 이 위치의 직접 가림만 해제합니다.',
                'Check the locations to mask. Unchecking a location removes only its manual mask.') if manual else
                  _t('아래 위치는 자동으로 가립니다.', 'These locations are masked automatically.'))
            value=self.ask(screen(_t('가림 위치 확인', 'Review locations'),_t(
                '{0} {1:,}–{2:,} / {3:,}곳',
                '{0} {1:,}–{2:,} of {3:,} locations.').format(text, first + 1, end, len(matches)),
                                  rows=rows,actions=actions,selection=manual,dismiss=dismiss))
            action=value['action']
            if action in ('cancel','discard','back'):
                return action
            if manual:
                for hit,selected in zip(positions,value['selected']):
                    span=(hit.start,hit.end)
                    if selected:
                        temporary.add(span)
                    else:
                        temporary.discard(span)
            if action=='apply':
                return temporary
            first+=_ROWS if action=='next' else -_ROWS

    def positions_screen(self, matches, *, manual):
        chosen=self.choose_locations(matches,manual=manual,initial=self.positions)
        if isinstance(chosen,str):
            return self.discard_batch(chosen)
        if not manual:
            return 'back'
        return self.apply_masks(chosen,matches)

    def apply_masks(self, chosen, matches, *, kept=None):
        added,removed=chosen-self.positions,self.positions-chosen
        if kept is None:
            kept = self.kept_recommendations
        newly_kept = kept - self.kept_recommendations
        if not (added or removed or newly_kept):
            self.message=(_t('가릴 위치를 선택하지 않았습니다.', 'No locations selected.') if not self.positions else
                          _t('가림 위치가 바뀌지 않았습니다. 이전 선택과 같습니다.', 'No changes. The selection matches the previous one.'))
            return 'back'
        changes=[]
        ranges=self.driver.mask_ranges(chosen)
        starts=[first for first,_ in ranges]
        body=self.driver.document.source
        for hit in matches:
            span=hit.start,hit.end
            if span not in added and span not in removed:
                continue
            index = bisect_right(starts,hit.start)-1
            still_masked = index >= 0 and ranges[index][1] >= hit.end
            if span in removed:
                title=_t('선택 해제 · 다른 가림 유지', 'Selection cleared · Still masked by another rule') if still_masked else _t(
                    '선택 해제 · 문구 표시',
                    'Selection cleared · Text is visible')
            else:
                title=_t('가림 추가', 'Masks added')
            left=max(0,hit.start-55)
            left=max(left,body.rfind('\n',left,hit.start)+1)
            right=min(len(body),hit.end+55)
            end=body.find('\n',hit.end,right)
            if end>=0:
                right=end
            start = max(0,bisect_right(starts,left)-1)
            stop = bisect_left(starts,right)
            nearby = [(max(left,a)-left,min(right,b)-left) for a,b in ranges[start:stop] if b>left]
            sentence=MaskedCopy(body[left:right],'question',self.driver.language).preview(nearby)
            changes.append((display_review_location(hit.location),title,sentence[:180]))
        self.mask_changes=tuple(changes)
        self.mask_undo=self.positions,self.kept_recommendations
        self.positions=chosen
        self.kept_recommendations=kept
        self.message=self.describe_changes(len(added),len(removed))
        if newly_kept:
            count=_t('원문 유지 {0:,}곳', 'Kept as original: {0:,}').format(len(newly_kept))
            self.message=' · '.join(filter(None,(self.message,count)))
        return 'back'

    def describe_changes(self, added, removed):
        counts = ' · '.join(_t('{0} {1:,}곳', '{0}: {1:,}').format(label, count) for label,count in
                            ((_t('가림 추가', 'Masks added'),added),(_t('해제', 'Masks removed'),removed)) if count)
        locations=', '.join(dict.fromkeys(location for location,_,_ in self.mask_changes[:3]))
        return counts + (f' · {locations}' if locations else '')

    def change_details(self):
        first=0
        while True:
            end=min(first+_ROWS,len(self.mask_changes))
            rows=tuple((f'{status} · {location} · {passage}',False,False)
                       for location,status,passage in self.mask_changes[first:end])
            actions=()
            if first:
                actions+=(('prev',_t('이전 위치', 'Previous locations')),)
            if end < len(self.mask_changes):
                actions+=(('next',_t('다음 위치', 'Next locations')),)
            action=self.ask(screen(_t('바뀐 가림 위치', 'Changed mask locations'),_t(
                '{0:,}–{1:,} / {2:,}곳',
                '{0:,}–{1:,} of {2:,} locations').format(first + 1, end, len(self.mask_changes)),
                                   rows=rows,actions=actions,dismiss=_t('미리보기로', 'Back to preview')))['action']
            if action in ('discard','cancel'):
                return action
            first+=_ROWS if action=='next' else -_ROWS

    def _recommendation_data(self):
        if self._recommendations_cache is None or self._recommendations_cache[0] is not self.driver:
            original, parts = _unchanged_parts(self.driver)
            parts = [(start + shift, end + shift, -shift) for start, end, shift in parts]
            starts = [part[0] for part in parts]
            catalogue = recommendations(self.driver, original, lambda span: _translate(span, parts, starts),
                                        include_names=self.editable_names)
            lines = (0, *(match.end() for match in re.finditer('\r\n|\r|\n', self.driver.document.source)))
            self._recommendations_cache = self.driver, catalogue, lines
        return self._recommendations_cache[1]

    def _recommendation_catalogue(self):
        return self._recommendation_data()[:2]

    def _visible_recommendations(self):
        recommendations, _ = self._recommendation_catalogue()
        ranges = self.driver.mask_ranges(self.positions)
        return tuple(item for item in recommendations if not covered(ranges, item.span))

    def _recommendation_location(self, item, locations):
        body = self.driver.document.source
        lines = self._recommendations_cache[2]
        line = bisect_right(lines,item.start)
        last_line = bisect_right(lines,item.end-1)
        next_line = lines[last_line] if last_line<len(lines) else len(body)
        left = max(lines[line-1],item.start-32)
        right = min(next_line,item.end+32)
        # The location uses source offsets. Show the same masks as the
        # preview, including those crossing either edge of this excerpt.
        masks = self.driver.mask_ranges(self.positions)
        marker = _t('〔가림〕', '〔Masked〕')

        def excerpt(start, end):
            parts = []
            pos = bisect_right(masks, start, key=lambda span: span[1])
            while pos < len(masks) and masks[pos][0] < end:
                first, last = masks[pos]
                parts.append(body[start:max(first, start)])
                parts.append(marker)
                start = last
                pos += 1
            parts.append(body[start:end])
            return ''.join(parts)

        stop = min(item.end, item.start+105)
        value = excerpt(item.start, stop) + ('…' if stop < item.end else '')
        passage = (excerpt(left, item.start) + f'⟦{value}⟧' + excerpt(item.end, right)).rstrip('\r\n')
        where = locations.get(item)
        if where is None:
            sections, starts = self._structure()
            point = _t('사본 {0:,}줄 {1:,}열', 'Copy line {0:,}, column {1:,}').format(
                line,item.start-lines[line-1]+1)
            where = f'{location(sections,starts,item.start)} · {point}'
        return Match(item.start,item.end,item.kind,where,passage)

    def _available_name_suggestions(self, names):
        _, _, groups, marked = self._recommendation_data()
        reserved = {ref.label.removeprefix('⟦').removesuffix('⟧') for ref in marked}
        protected = self.driver.mask_ranges(self.positions | self.kept_recommendations)
        return tuple(suggested_names(names, groups, protected, reserved))

    def review_name_suggestions(self, items):
        _, locations = self._recommendation_catalogue()
        first = 0
        # Draft edits can reassign aliases to different originals. Remember
        # deselections by source spelling within this review only.
        choices = tuple((key(item.original), item) for item in items)
        unchecked = self._unchecked_name_suggestions
        hint = _t('처음에는 모든 페이지의 이름이 선택됩니다. 이름이 아니거나 바꾸지 않을 항목은 빼세요.',
                  'All names on all pages start selected. Uncheck false matches and any names you want to keep.')
        while True:
            visible = choices[first:first+_ROWS]
            rows = []
            for spelling, item in visible:
                hit = self._recommendation_location(item.occurrences[0],locations)
                amount = len(item.occurrences)
                count = (_t('1곳','1 location') if amount==1 else
                         _t('{0:,}곳', '{0:,} locations').format(amount))
                where = (_t('첫 위치 {0}','First location {0}').format(hit.location)
                         if amount>1 else hit.location)
                rows.append((f'{item.original} → {item.label} · {count} · {where}',
                             spelling not in unchecked,True))
            total = sum(spelling not in unchecked for spelling, _ in choices)
            add_label = _t('선택한 이름 {0:,}개 추가',
                           'Add 1 selected name' if total == 1 else 'Add {0:,} selected names')
            actions = (('apply',add_label.format(total)),
                       ('none',_t('모두 해제','Clear all')),
                       *self.list_navigation(first,len(visible),len(choices)))
            frame = screen(_t('이름 추천 확인','Review suggested names'),hint,
                           rows=tuple(rows),actions=actions,selection=True,
                           dismiss=_t('이름 바꾸기로','Back to Change names'))
            reply = self.ask(dict(frame, selectedCount=total))
            action = reply['action']
            picked = reply['selected']
            if len(picked) == len(visible):
                unchecked.difference_update(spelling for spelling, _ in visible)
                unchecked.update(spelling for (spelling, _), selected in zip(visible,picked) if not selected)
            if action=='cancel':
                return None
            if action=='discard':
                return ()
            if action=='apply':
                return tuple(item for spelling, item in choices if spelling not in unchecked)
            if action=='none':
                unchecked.update(spelling for spelling, _ in choices)
            else:
                first += _ROWS if action=='next' else -_ROWS

    def _unconfirmed_suggestions(self, driver, suggested):
        # Whole-spelling registration must not widen an approved suggestion.
        original, parts = _unchanged_parts(self.driver)
        if _unchanged_parts(driver)[0] != original:
            return next(iter(suggested))
        previous = [(first+delta,last+delta,-delta) for first,last,delta in parts]
        starts = [first for first,_,_ in previous]
        masks = driver.mask_ranges(())
        actual = {label: set() for label in suggested}
        adjustment = 0
        for (first,last,label),(_,_,spelling) in zip(driver.replacements,driver.replacement_origins,strict=True):
            if label in suggested:
                span = _translate((first+adjustment,first+adjustment+len(spelling)),previous,starts)
                if span is None or overlaps(masks,(first,last)):
                    return label
                actual[label].add(span)
            adjustment += len(spelling)-(last-first)
        return next((label for label,item in suggested.items()
                     if actual[label]!={hit.span for hit in item.occurrences}),None)

    def review_suggestions(self):
        _, locations = self._recommendation_catalogue()
        candidates = self._visible_recommendations()
        groups = {}
        for item in candidates:
            groups.setdefault(item.kind, []).append(item)
        names = tuple(groups)
        if not names:
            return 'back'
        if len(names) == 1:
            return self._suggestion_locations(groups[names[0]], locations)
        first = 0
        selected = set()
        hint = _t('가릴 유형을 고르고 문서에서 실제 위치를 확인하세요.',
                  'Choose the types to mask, then confirm their locations in the document.')
        while True:
            visible = names[first:first+_ROWS]
            rows = tuple((_t('{0} · {1:,}곳', '{0} · {1:,} locations').format(
                category(kind),len(groups[kind])),kind in selected,True) for kind in visible)
            actions = (('apply',_t('선택한 유형의 위치 확인','Review selected types')),
                       ('all-types',_t('모든 유형의 위치 확인','Review every type')),
                       *self.list_navigation(first,len(visible),len(names)))
            reply = self.ask(screen(_t('가림 추천 유형','Suggested mask types'),hint,
                                    rows=rows,actions=actions,selection=True,
                                    dismiss=_t('미리보기로','Back to preview')))
            action = reply['action']
            if action in ('cancel','discard'):
                return action
            selected.difference_update(visible)
            selected.update(kind for kind, picked in zip(visible, reply['selected']) if picked)
            if action in ('prev','next'):
                first += _ROWS if action == 'next' else -_ROWS
                continue
            if action == 'all-types':
                selected = set(names)
            if selected:
                items = tuple(item for item in candidates if item.kind in selected)
                return self._suggestion_locations(items, locations)
            hint = _t('하나 이상의 유형을 고르세요.', 'Select at least one type.')

    def _suggestion_locations(self, items, locations):
        first = 0
        selected = set()
        reviewed = set()
        eligible = {item.span for item in items}
        while True:
            visible = items[first:first+_ROWS]
            matches = tuple(self._recommendation_location(item,locations) for item in visible)
            rows = tuple((f'{category(item.kind)} · {hit.location} · {hit.passage}',
                          item.span in selected,True) for item,hit in zip(visible,matches))
            actions = (('apply',_t('선택 반영','Apply choices')),
                       ('all',_t('이 목록 전체 선택','Select all listed locations')),
                       ('none',_t('이 목록 전체 제외','Exclude all listed locations')),
                       *self.list_navigation(first,len(visible),len(items)))
            hint = _t('{0:,}–{1:,} / {2:,}곳 · 선택한 곳을 가립니다. 목록에서 확인하고 선택하지 않은 곳의 원문은 사본에 남습니다.',
                      '{0:,}–{1:,} of {2:,} locations · Checked locations are masked. Locations reviewed here and left unchecked remain as original text.').format(
                          first+1,first+len(visible),len(items))
            reply = self.ask(screen(_t('추천 가림 위치 확인','Review suggested mask locations'),hint,
                                    rows=rows,actions=actions,selection=True,
                                    dismiss=_t('이 선택 취소','Cancel these choices')))
            action = reply['action']
            if action in ('discard','cancel'):
                return self.discard_batch(action)
            page = {item.span for item in visible}
            reviewed.update(page)
            selected.difference_update(page)
            selected.update(item.span for item, picked in zip(visible, reply['selected']) if picked)
            if action in ('all','none'):
                selected = set(eligible) if action == 'all' else set()
                reviewed.update(eligible)
            elif action=='apply':
                matches = tuple(self._recommendation_location(item,locations)
                                for item in items if item.span in selected)
                kept = (self.kept_recommendations | (reviewed - selected)) - selected
                return self.apply_masks(self.positions | selected,matches,kept=frozenset(kept))
            else:
                first += _ROWS if action == 'next' else -_ROWS

    def edit_actions(self, visible=None):
        direct=(('find',_t('직접 가리기','Mask text')),)
        if visible is None:
            visible = self._visible_recommendations()
        if visible:
            direct+=(('suggestions', _t('가림 추천 {0:,}곳','Suggested masks ({0:,})').format(
                len(visible))),)
        if not self.editable_names:
            return direct
        count = len(self._available_name_suggestions(self.names))
        name_action = (_t('이름 바꾸기 · 추천 {0:,}개','Change names · {0:,} suggested').format(count)
                       if count else _t('이름 바꾸기','Change names'))
        return (('names',name_action),*direct)

    def perform_edit(self, action):
        if action=='suggestions':
            return self.review_suggestions()
        return {'names':self.rename,'find':self.find,'auto':self.automatic,'missing':self.review_sources}[action]()

    def _preview(self):
        selection=frozenset(self.positions)
        cached=self._preview_cache
        if cached is None or (cached[0],cached[1])!=(self.driver,selection):
            preview=self.driver.preview(selection)
            sections,_=self._structure()
            cards=tuple(card_pages(preview,sections,self.driver.mask_ranges(selection),
                                   marker=self.driver.marker,budget=_PREVIEW_CHARACTERS))
            chunks=tuple(''.join(body for _,body in group) for group in cards)
            require(''.join(chunks)==preview,INTAKE_ERROR)
            omissions=tuple(_display_omission(note) for note in self._omissions(preview))
            cached=(self.driver,selection,preview,cards,chunks,omissions)
            self._preview_cache=cached
        return cached[2:5]

    def update_preview_sections(self, sections):
        before=self.preview_sections
        if before==sections:
            return
        if before:
            selected=self.page
            for _,start,end,next_start,next_end in SequenceMatcher(None,before,sections,autojunk=False).get_opcodes():
                if start<=self.page<end:
                    offset=min(self.page-start,max(0,next_end-next_start-1))
                    selected=next_start+offset
                    break
            self.page=min(selected,len(sections)-1)
        self.preview_sections=sections

    def finish(self):
        if self.saved_unproven:
            result=self.ask(screen(_t('이전 가림을 다시 확인해야 해요', 'Review earlier masks again'),
                                   _t('저장된 위치가 지금 사본과 일치하지 않습니다.', 'Saved locations no longer match this copy.'),
                                   _t(
                                       '취소하면 기존 선택을 보존합니다. 이전 선택을 해제하면 현재 사본에서 다시 검토할 수 있습니다.',
                                       'Cancel to keep the saved choices, or clear them and review the current copy.'),
                                   actions=(('reset',_t('이전 가림 해제 후 검토', 'Clear earlier masks and review')),)))['action']
            if result!='reset':
                return None
            self.saved_unproven = False
            self.message=_t('이전 선택을 해제했습니다. 가릴 위치를 다시 확인하세요.', 'Earlier choices cleared. Review the locations to mask.')
        while True:
            try:
                preview,cards,chunks=self._preview()
            except JoinedName:
                actions = self.edit_actions()
                hint = (_t('이름에 다른 글자나 숫자, 기호가 붙었거나 띄어쓰기가 바뀐 곳을 확인하세요. ‘가림 추천’이나 ‘직접 가리기’에서 가린 뒤 계속하세요.',
                           'Check names with different spacing or next to letters, numbers or punctuation. Use “Suggested masks” or “Mask text” to hide them before continuing.')
                        if 'suggestions' in dict(actions) else
                        _t('이름에 다른 글자나 숫자, 기호가 붙었거나 띄어쓰기가 바뀐 곳을 확인하세요. ‘직접 가리기’로 가린 뒤 계속하세요.',
                           'Check names with different spacing or next to letters, numbers or punctuation. Use “Mask text” to hide them before continuing.'))
                choice = self.ask(screen(
                    (_t('이름이 남아 있을 수 있습니다', 'A name may still be visible')
                     if self.driver.masked_names else
                     _t('등록한 이름이 남아 있을 수 있습니다', 'A registered name may still be visible')),
                    hint, actions=actions))
                if choice['action'] == 'cancel' or self.perform_edit(choice['action']) == 'cancel':
                    return None
                continue
            except ReviewLimit as error:
                if error.reason!='copy':
                    raise
                choice=self.ask(screen(_t('사본이 전송 한도보다 큽니다', 'Copy exceeds the delivery limit'),
                                       _t('사본을 보내거나 결과를 저장하지 않았습니다.', 'The copy was not sent and no result was saved.'),
                                       _t(
                                           '현재 사본 {0:,}바이트 · 한도 {1:,}바이트 ({2:,} KiB). 더 가릴 위치를 선택하거나 필요한 절을 나눠 다시 요청하세요. 취소해도 적용한 이름과 가림은 보존합니다.',
                                           'Current copy: {0:,} bytes. Limit: {1:,} bytes ({2:,} KiB). Mask more locations or request smaller chapters. Cancel to keep your applied names and masks.').format(error.copy_bytes, COPY_LIMIT, COPY_LIMIT // 1024),
                                       actions=self.edit_actions()))
                action=choice['action']
                if action=='cancel' or self.perform_edit(action)=='cancel':
                    return None
                continue
            require(bool(chunks),INTAKE_ERROR)
            all_cards={label:body for group in cards for label,body in group}
            if all_cards!=self._card_contents:
                if self._card_contents:
                    self._changed_card_labels.update(
                        label for label,body in all_cards.items() if self._card_contents.get(label)!=body)
                self._card_contents=all_cards
            self.update_preview_sections(chunks)
            notes=tuple(_display_omission(note) for note in self._omissions(chunks[self.page], cards[self.page]))
            intro = (_t('화면에 보이는 이름은 그대로 전달돼요. ‘이름 바꾸기’나 ‘직접 가리기’로 수정하세요.',
                        'Names still visible here will be sent as shown. Use “Change names” or “Mask text”.')
                     if self.editable_names else
                     _t('화면에 보이는 이름은 그대로 전달돼요. 필요하면 ‘직접 가리기’를 사용하세요.',
                        'Names still visible here will be sent as shown. Use “Mask text” if needed.'))
            visible = self._visible_recommendations()
            if visible:
                intro=_t('‘가림 추천’에서 유형과 위치를 확인해 골라 가릴 수 있어요. ',
                         'Use “Suggested masks” to choose the types and locations to mask. ') + intro
            if not self.driver.hits and not self.preselected_private:
                intro = _t('자동으로 가린 내용이 없어요. ', 'No automatic masks. ') + intro
            privacy=_t('Colvia는 원본을 AI에 전달하지 않으며, 사용자가 승인한 최종 사본만 전달합니다.',
                       'Colvia keeps the original on this device and sends the AI only the final copy you approve.')
            listed=notes or self._preview_cache[-1]
            warning='\n'.join(listed[:2])
            if len(listed)>2:
                warning+='\n'+_t('그 외 {0:,}곳은 원본 확인 사항에서 확인하세요.',
                                  'See Source review notes for {0:,} more locations.').format(len(listed)-2)
            if not warning and self.source_review_notes():
                warning=_t('원본 확인 사항에서 빠진 내용과 추출 방식을 확인하세요.',
                           'See Source review notes for excluded content and extraction details.')
            actions=self.edit_actions(visible)
            if self.driver.hits:
                actions+=(('auto',_t('자동 가림 내역','Automatic masks')),)
            if warning or self.driver.office_notices:
                actions+=(('missing',_t('원본 확인 사항','Source review notes')),)
            if self.mask_changes:
                actions+=(('changes',_t('바뀐 위치 보기', 'Show changed locations')),)
            if self.mask_undo is not None:
                actions+=(('undo',_t('마지막 가림 변경 취소', 'Cancel the last mask change')),)
            if self.page:
                actions+=(('prev',_t('이전 구간', 'Previous section')),)
            accept = (_t('작업 범위 확인', 'Review Work scope') if self.editable_names else
                      _t('에이전트에게 사본 보내기', 'Send the copy to the agent'))
            if self.page+1<len(chunks):
                actions+=(('next',_t('다음 구간', 'Next section')),)
            actions+=(('accept',accept),)
            progress=(_t('전체 {0:,}개 중 {1:,}번째', 'Section {1:,} of {0:,}').format(
                len(chunks),self.page+1) if len(chunks)>1 else '')
            ready=_t('‘{0}’ 버튼으로 사본 전체를 확정합니다.',
                     'Select “{0}” to confirm the entire copy.').format(accept)
            kept = sum(item.span in self.kept_recommendations for item in visible)
            remaining = len(visible) - kept
            review_status = _t('아직 확인하지 않은 가림 추천 {0:,}곳 · 원문 유지로 고른 곳 {1:,}곳',
                               'Unreviewed mask suggestions: {0:,} · Locations kept as original: {1:,}').format(
                                   remaining,kept)
            if self.editable_names:
                next_step = _t(
                    '이 창이 닫히면 채팅이나 터미널에서 결과 파일과 작업 범위를 확인하세요. 아직 사본을 보내지 않습니다.',
                    'When this window closes, review the output file and Work scope in chat or the terminal. This step does not send the copy.')
            else:
                agent = {'claude-code':'Claude Code', 'codex':'Codex'}.get(self.agent)
                if agent is None:
                    agent = _t('이 작업의 에이전트', 'the agent for this Work')
                next_step = _t(
                    '‘에이전트에게 사본 보내기’를 누르면 {0}에게 보낼 사본을 확정합니다. 작업이 시작되면 {1} 작업에 사본을 전달합니다.',
                    '“Send the copy to the agent” confirms the copy for {0}. Colvia sends it when the Work on {1} starts.').format(agent,self.scope)
            if self.previous and not self.editable_names:
                number, submission, _ = self.previous
                next_step = _t(
                    '보내면 {0}에서 이 사본과 {3}의 직전 가명 검토 {1}판({2})을 읽을 수 있습니다. '
                    '새 가림 기준에 맞지 않으면 전달하지 않습니다.',
                    'Sending lets {0} read this copy and the last pseudonym review of {3} '
                    '(revision {1}, {2}). Colvia blocks delivery if this review fails the current masking check.'
                ).format(agent, number, submission[:12], self.scope)
            restore_note = _t(
                '결과의 가명은 실제 이름으로 되돌릴 수 있어요. {0} 표시는 그대로 남아요.',
                'You can restore original names in the result. Masked text stays marked {0}.').format(self.driver.marker)
            origin = (_t(
                '이전 작업의 사본 설정을 확인하고 있습니다. 여기서 바꾼 내용은 이 작업에만 적용됩니다.',
                'You are reviewing settings from an earlier Work. Changes here apply only to this Work.')
                if self.reused else '')
            hint='\n'.join(line for line in (intro,privacy,warning,self.message.strip()) if line)
            frame=screen(_t('가명 사본 미리보기','Pseudonym copy preview'),hint,chunks[self.page],
                         actions=actions,cancel_label=_t('요청 종료','End request'))
            group=cards[self.page]
            changed=tuple(label in self._changed_card_labels for label,_ in group)
            sections, _ = self._structure()
            frame.update(cards=display_cards(group, sections), changedCards=changed, progress=progress,
                         below='\n'.join(filter(None,(review_status,next_step,restore_note,origin))),
                         readyHint=ready)
            # Navigating changes the viewport only. Acceptance always binds
            # the complete projection and the choices that produced it.
            driver, selection = self._preview_cache[:2]
            names, document = dict(self.names), driver.document.source
            selected=self.ask(frame)['action']
            require(type(selected) is str and (selected=='cancel' or selected in dict(actions)), INTAKE_ERROR)
            self.message=''
            if selected=='cancel':
                return None
            if selected in ('names','find','auto','missing','suggestions'):
                if self.perform_edit(selected)=='cancel':
                    return None
            elif selected=='changes':
                if self.change_details()=='cancel':
                    return None
            elif selected=='undo':
                require(self.mask_undo is not None,INTAKE_ERROR)
                self.positions,self.kept_recommendations=self.mask_undo
                self.mask_undo=None
                self.mask_changes=()
                self.message=_t('마지막 가림 변경을 취소했습니다.', 'Last mask change canceled.')
            elif selected=='prev':
                self.page-=1
            elif selected=='next':
                self.page+=1
            else:
                require(selected=='accept' and self.driver is driver and self.positions == selection
                        and self.names == names and driver.document.source == document, INTAKE_ERROR)
                return ApprovedCopy(names, tuple(sorted(selection)), document, preview,
                                    encode_word(driver) if self.editable_names else None)


def review_new_copy(work,target,source,source_type,names,positions,word=None,*,window=local_window,reused=False):
    with window() as ask:
        driver = (render_review(source, source_type, names, positions, manual_review=True, word=word)
                  if word is not None else None)
        review=Review(source,source_type,names,positions,ask,scope=target,editable_names=True,
                      reused=reused,driver=driver)
        if positions is None and not reused:
            original, _ = _unchanged_parts(review.driver)
            review.positions.update(default_private_positions(review.driver, original))
            if review.positions:
                review.preselected_private = True
                review.message = _t('확인된 계좌번호·신분증 번호·인증값을 미리 가렸어요.',
                                    'Detected account numbers, IDs and credentials were masked in advance.')
        approved=review.finish()
        if approved is None and not review.saved_unproven:
            return ApprovedCopy(dict(review.names),tuple(sorted(review.positions)),
                                review.driver.document.source,None)
        return approved


def review_existing_copy(driver, *, target, encoded_positions, window=local_window, agent=None, previous=None):
    with window() as ask:
        review=Review(driver.source,driver.source_type,driver.mapping,encoded_positions,ask,
                      scope=target,editable_names=False,driver=driver,agent=agent,previous=previous)
        result=review.finish()
        if result is not None:
            return (result.offsets,result.preview,previous) if previous else (result.offsets,result.preview)
        return None
