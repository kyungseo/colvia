"""Prepare and approve the exact agent copy in one owner-local window."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from ._copydesk.review_masks import MaskedCopy, selected_phrase
from ._copydesk.engine.copy_names import key
from ._copydesk.engine.copy_office import LABELS, PRESENCE_ONLY, READING_NOTES, VISIBLE_OMISSIONS
from .ui_language import ui_text as _t
from .codec import RecordError, require
from .platforms.pptx_pseudonym_driver import PptxDriver, ReviewLimit
from .pseudonym_intake import INTAKE_ERROR, MappingLimit, _mapping, encode_review_positions, review_positions
from .pseudonym_owner_selection import display_review_location, mask_kind
from .pseudonym_review_window import local_window
from .pseudonym_limits import COPY_LIMIT, NAME_CHARACTERS, NAMES_COUNT, NAMES_LIMIT

_PREVIEW_CHARACTERS = 12000
_ROWS = 14
_LOCAL = 'local'
_APPLIED = 'applied'
_CAUTION = 'caution'
_UNREAD = re.compile(r'^〔원본 (슬라이드 )?([0-9]+)(?:쪽)? 확인(?: 필요)? · (.+)〕$')


@dataclass(frozen=True)
class ApprovedCopy:
    names: dict
    offsets: tuple
    document: str
    preview: str | None


def screen(heading, hint, body='', *, actions=(), inputs=(), rows=(), require_end=False,
           status=_LOCAL, selection=False, dismiss=None, cancel_label=None):
    labels = {
        _LOCAL: ('내 기기에서 확인 · 아직 보내지 않았어요', 'Review on this device · Not sent yet'),
        _APPLIED: ('사본에 반영됨 · 아직 보내지 않았어요', 'Applied to the copy · Not sent yet'),
        _CAUTION: ('확인이 필요해요 · 아직 보내지 않았어요', 'Review required · Not sent yet'),
    }
    if isinstance(status, str):
        status = (status, _t(*labels[status]))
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
    unread = [line for line in text.splitlines() if _UNREAD.fullmatch(line)]
    if not unread and '〔원본 확인 필요' in text:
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


class Review:
    def __init__(self, source, source_type, names, stored, ask, *, scope, editable_names, driver=None, reused=False, agent=None):
        self.source,self.source_type,self.ask = source,source_type,ask
        self.scope,self.editable_names=scope,editable_names
        self.names=dict(names)
        self.reused = reused
        self.agent = agent
        self.driver=self._prepare(self.names) if driver is None else driver
        body = self.driver.document.source
        self.positions=set(review_positions(stored,body))
        self.saved_unproven = (stored is not None and not self.positions and
                               stored != encode_review_positions(body,()))
        self.page=0
        self.preview_sections=()
        self.reviewed_sections=set()
        self.changed_sections=set()
        self.message = (_t('이전에 고른 가림 위치를 적용했습니다. ', 'Your earlier mask choices are applied. ') if self.positions else '')
        self.mask_undo = None
        self.mask_changes = ()

    def _prepare(self,names):
        driver=PptxDriver(self.source,names,lambda:None,source_type=self.source_type,manual_review=True,
                          csv_headings=self.source_type=='.csv')
        driver._render()
        return driver

    def source_review_notes(self):
        groups={
            'unread': [_display_omission(note) for note in _missing(self.driver.document.source)],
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
        return '\n\n'.join(descriptions[group]+'\n'+'\n'.join(lines) for group,lines in groups.items() if lines)

    def detail(self):
        actions=(('find',_t('직접 찾아 가리기', 'Find text to mask')),('auto',_t('자동 가림 위치', 'Automatic mask locations')),('missing',_t(
            '원본 확인 사항',
            'Source review notes')))
        if self.editable_names:
            actions=(('names',_t('이름 바꾸기', 'Change names')),*actions)
        value=self.ask(screen(_t('사본 자세히 고치기', 'Adjust the copy'),
                              _t('이 창의 내용은 내 기기에만 표시됩니다.', 'This window is visible only on your device.'),
                              _t(
                                  '자동으로 찾지 못한 내부 주소, 서버 이름이나 내선은 직접 찾아 가릴 수 있습니다. 자동 가림은 그대로 적용됩니다.',
                                  'Find and mask internal addresses, server names or extensions the automatic scan missed. Automatic masks stay in place.'),
                              actions=actions,dismiss=_t('미리보기로', 'Back to preview')))
        action=value['action']
        if action=='names':
            return self.rename()
        if action=='find':
            return self.find()
        if action=='auto':
            return self.automatic()
        if action=='missing':
            text = self.source_review_notes()
            return self.ask(screen(_t('원본 확인 사항', 'Source review notes'),_t(
                '표시된 위치를 내 기기에서 원본과 대조하세요.',
                'Compare the listed locations with the original on this device.'),
                                   text or _t('별도로 확인할 항목이 없습니다.', 'There are no additional items to check.'),
                                   dismiss=_t('미리보기로', 'Back to preview'),
                                   status=_CAUTION if text else _LOCAL))['action']
        return action

    def rename(self):
        names=dict(self.names)
        hint=''
        fields=('', '')
        marked=set()
        missing=set()
        first=0
        while True:
            labels=tuple(names)
            first=min(first, max(0, (len(labels)-1)//_ROWS*_ROWS))
            page=labels[first:first+_ROWS]
            rows=tuple((f'{names[label]} → {label}' +
                        (_t(' · 원본에서 찾지 못함', ' · Not found in the original') if label in missing else ''),
                        label in marked, True) for label in page)
            inputs = ((_t('실제 이름', 'Real name'),fields[0],_t('예: 푸른섬상점', 'Example: Blue Island Store')),
                      (_t('사본에 쓸 이름', 'Name to use in the copy'),fields[1],_t('예: 기관 A', 'Example: Organization A')))
            actions=(('add',_t('목록에 추가', 'Add to list')),)
            if page:
                actions+=(('remove',_t('선택한 이름 빼기', 'Remove selected names')),)
            actions+=self.list_navigation(first,len(page),len(labels))
            actions+=(('apply',_t('이름 변경 반영', 'Apply name changes')),)
            guidance=_t('실제 이름은 이 기기에만 남습니다. 여러 이름을 목록에 담은 뒤 한 번에 반영하세요.',
                        'Real names stay on this device. Add several names to the list and apply them together.')
            count=_t('목록에 {0:,}개 · 새 변경은 반영 전입니다.', '{0:,} in the list · Draft changes not applied.').format(len(labels))
            value=self.ask(screen(_t('사본에 쓸 이름', 'Names to use in the copy'),
                                  '\n'.join(filter(None,(guidance,count,hint))),
                                  inputs=inputs,rows=rows,actions=actions,
                                  dismiss=_t('변경 취소', 'Discard changes')))
            action=value['action']
            if action in ('cancel','discard'):
                return self.discard_batch(action)
            marked.difference_update(page)
            marked.update(label for label, selected in zip(page,value['selected']) if selected)
            fields=tuple(value['values'])
            if action in ('prev','next'):
                first+=_ROWS if action=='next' else -_ROWS
                continue
            if action=='remove':
                names={label:original for label,original in names.items() if label not in marked}
                marked.clear()
                missing.intersection_update(names)
                hint=''
                continue
            try:
                if action=='add' or any(field.strip() for field in fields):
                    original,label=(field.strip() for field in fields)
                    require(bool(original),INTAKE_ERROR)
                    original_key=key(original)
                    require(label not in names or key(names[label])==original_key,INTAKE_ERROR)
                    earlier=next((value for value in names.values() if key(value)==original_key),original)
                    proposal={old:value for old,value in names.items() if key(value)!=original_key}
                    proposal[label]=earlier
                    _mapping(proposal)
                    names=proposal
                    fields=('', '')
                    missing.discard(label)
                    hint=''
                    if action=='add':
                        first=(len(names)-1)//_ROWS*_ROWS
                        continue
                if names==self.names:
                    self.message=_t('이름이 바뀌지 않았습니다.', 'No names changed.')
                    return 'back'
                driver=self.driver.reconfigure(names)
                missing=set(names)-set(driver.names_in_copy)
                if missing:
                    first=next(index for index,label in enumerate(names) if label in missing)//_ROWS*_ROWS
                    hint=_t('원본에서 찾지 못한 이름을 목록에서 빼거나 올바른 이름으로 바꿔 주세요.',
                            'Remove or correct the names marked as not found in the original.')
                    continue
            except (RecordError, ValueError) as error:
                if isinstance(error, MappingLimit):
                    hint=_t('이름은 {0:,}개, 실제 이름 하나는 {1:,}자, 목록은 {2:,} KiB까지 등록할 수 있습니다. 목록은 그대로입니다.',
                            'Up to {0:,} names, {1:,} characters per real name and {2:,} KiB total. The existing list is unchanged.').format(
                                NAMES_COUNT, NAME_CHARACTERS, NAMES_LIMIT//1024)
                else:
                    hint=_t('원본에 나오는 실제 이름과 ‘기관 A’ 같은 사본 이름을 확인하세요.',
                            'Enter a real name from the original and a replacement such as Organization A.')
                continue
            break

        kept, unresolved = _rebase(self.driver,driver,self.positions)
        kept_count = len(kept)
        if unresolved:
            decision,selection = self.resolve_rename(driver,kept,unresolved)
            if decision != 'apply':
                return decision
            kept = selection
        self.driver,self.names,self.positions=driver,names,kept
        self.mask_undo,self.mask_changes=None,()
        tail = _t(' 기존 가림 {0:,}곳을 유지했습니다.', ' Locations kept masked: {0:,}.').format(kept_count) if kept_count else ''
        if unresolved:
            tail += _t(' 다시 확인할 가림 {0:,}곳을 처리했습니다.', ' Mask locations reviewed again: {0:,}.').format(len(unresolved))
        self.message=_t('이름 변경을 반영했습니다.', 'Name changes applied.')+tail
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
                                         status=_CAUTION,dismiss=_t('이름 변경 취소', 'Cancel name changes')))['action']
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

    def find(self):
        phrase=hint=''
        chosen=set(self.positions)
        hits={}
        first=0
        while True:
            changes=sorted(chosen ^ self.positions)
            first=min(first,max(0,(len(changes)-1)//_ROWS*_ROWS))
            page=changes[first:first+_ROWS]
            rows=tuple((f'{display_review_location(hits[span].location)} · '
                        + (_t('가림 추가 예정', 'Will mask') if span in chosen else _t('가림 해제 예정', 'Will unmask'))
                        + f' · {hits[span].passage[:140]}',False,True) for span in page)
            actions=(('find',_t('위치 찾기', 'Find locations')),)
            if rows:
                actions+=(('remove',_t('선택한 변경 빼기', 'Remove selected changes')),)
                actions+=self.list_navigation(first,len(page),len(changes))
                actions+=(('apply',_t('가림 선택 반영', 'Apply selected masks')),)
            guidance=_t('문구를 찾아 가릴 위치를 목록에 담으세요. 다른 문구를 계속 찾을 수 있습니다.',
                        'Find text and add its locations to the list. You can then look for more text.')
            count=_t('반영할 변경 {0:,}곳 · 새 변경은 반영 전입니다.', '{0:,} draft mask changes · Not applied.').format(len(changes))
            result=self.ask(screen(_t('직접 찾아 가리기', 'Find text to mask'),
                                   '\n'.join(filter(None,(guidance,count,hint))),
                                   inputs=((_t('찾을 문구', 'Text to find'),phrase,_t('예: internal.example', 'Example: internal.example')),),
                                   rows=rows,actions=actions,dismiss=_t('변경 취소', 'Discard changes')))
            action=result['action']
            if action in ('cancel','discard'):
                return self.discard_batch(action)
            phrase,=result['values']
            if action in ('prev','next'):
                first+=_ROWS if action=='next' else -_ROWS
                continue
            if action=='remove':
                chosen.symmetric_difference_update(span for span,selected in zip(page,result['selected']) if selected)
                continue
            if action=='apply':
                if phrase.strip():
                    hint=_t('입력한 문구를 먼저 찾거나 지운 뒤 반영하세요.', 'Find or clear the typed text before applying.')
                    continue
                return self.apply_masks(chosen,(hits[span] for span in changes))
            if not phrase.strip() or len(phrase.splitlines())!=1 or '\n' in phrase or '\r' in phrase:
                hint=_t('찾을 문구를 한 줄로 입력해 주세요.', 'Enter the text to find on one line.')
                continue
            matches=self.driver.find(phrase)
            if not matches:
                hint=_t('같은 문구를 찾지 못했습니다. 입력을 고쳐 다시 찾아보세요.', 'No match found. Edit the text and try again.')
                continue
            result=self.choose_locations(matches,manual=True,initial=chosen,staged=True)
            if result=='cancel':
                return 'cancel'
            if result=='discard':
                continue
            chosen=result
            delta=chosen ^ self.positions
            hits={span:hit for span,hit in hits.items() if span in delta}
            hits.update(((hit.start,hit.end),hit) for hit in matches if (hit.start,hit.end) in delta)
            phrase=hint=''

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

    def apply_masks(self, chosen, matches):
        added,removed=chosen-self.positions,self.positions-chosen
        if not (added or removed):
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
            left=max(body.rfind('\n',0,hit.start)+1,hit.start-55)
            end=body.find('\n',hit.end)
            right=min(end if end>=0 else len(body),hit.end+55)
            start = max(0,bisect_right(starts,left)-1)
            stop = bisect_left(starts,right)
            nearby = [(max(left,a)-left,min(right,b)-left) for a,b in ranges[start:stop] if b>left]
            sentence=MaskedCopy(body[left:right],'question','ko').preview(nearby)
            changes.append((display_review_location(hit.location),title,sentence[:180]))
        self.mask_changes=tuple(changes)
        self.mask_undo=self.positions
        self.positions=chosen
        self.message=self.describe_changes(len(added),len(removed))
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
                                   rows=rows,actions=actions,status=_APPLIED,dismiss=_t('미리보기로', 'Back to preview')))['action']
            if action in ('discard','cancel'):
                return action
            first+=_ROWS if action=='next' else -_ROWS

    def update_preview_sections(self, sections):
        before=self.preview_sections
        if before==sections:
            return
        if before:
            mappings={}
            selected=self.page
            for operation,start,end,next_start,next_end in SequenceMatcher(None,before,sections,autojunk=False).get_opcodes():
                if operation=='equal':
                    mappings.update((position, next_start+position-start) for position in range(start,end))
                if start<=self.page<end:
                    offset=min(self.page-start,max(0,next_end-next_start-1))
                    selected=next_start+offset
            self.page=min(selected,len(sections)-1)
            self.reviewed_sections={mappings[index] for index in self.reviewed_sections if index in mappings}
            unchanged=set(mappings.values())
            self.changed_sections=({mappings[index] for index in self.changed_sections if index in mappings}
                                   | (set(range(len(sections)))-unchanged))
        self.preview_sections=sections

    def finish(self):
        if self.saved_unproven:
            result=self.ask(screen(_t('이전 가림을 다시 확인해야 해요', 'Review earlier masks again'),
                                   _t('저장된 위치가 지금 사본과 일치하지 않습니다.', 'Saved locations no longer match this copy.'),
                                   _t(
                                       '취소하면 기존 선택을 보존합니다. 이전 선택을 해제하면 현재 사본에서 다시 검토할 수 있습니다.',
                                       'Cancel to keep the saved choices, or clear them and review the current copy.'),
                                   actions=(('reset',_t('이전 가림 해제 후 검토', 'Clear earlier masks and review')),),status=_CAUTION))['action']
            if result!='reset':
                return None
            self.saved_unproven = False
            self.message=_t('이전 선택을 해제했습니다. 가릴 위치를 다시 확인하세요.', 'Earlier choices cleared. Review the locations to mask.')
        while True:
            try:
                preview=self.driver.preview(self.positions)
            except ReviewLimit as error:
                if error.reason!='copy':
                    raise
                choice=self.ask(screen(_t('사본이 전송 한도보다 큽니다', 'Copy exceeds the delivery limit'),
                                       _t('사본을 보내거나 결과를 저장하지 않았습니다.', 'The copy was not sent and no result was saved.'),
                                       _t(
                                           '현재 사본 {0:,}바이트 · 한도 {1:,}바이트 ({2:,} KiB). 더 가릴 위치를 선택하거나 필요한 절을 나눠 다시 요청하세요. 취소해도 적용한 이름과 가림은 보존합니다.',
                                           'Current copy: {0:,} bytes. Limit: {1:,} bytes ({2:,} KiB). Mask more locations or request smaller chapters. Cancel to keep your applied names and masks.').format(error.copy_bytes, COPY_LIMIT, COPY_LIMIT // 1024),
                                       actions=(('detail',_t('자세히 고치기', 'Make adjustments')),),status=_CAUTION))
                if choice['action']=='cancel' or self.detail()=='cancel':
                    return None
                continue
            chunks=tuple(pages(preview))
            require(bool(chunks),INTAKE_ERROR)
            self.update_preview_sections(chunks)
            notes=_missing(preview)
            notices=(_t(' · 원본에서 확인할 위치 {0:,}곳',' · Source locations to check: {0:,}').format(len(notes)) if notes else '')
            stats=(_t(
                '자동 가림 {0:,}곳 · 직접 가림 {1:,}곳 · 이름 바꾸기 {2:,}개',
                'Automatic masks: {0:,} · Manual masks: {1:,} · Changed names: {2:,}').format(len(self.driver.hits), len(self.positions), len(self.names))+notices)
            if self.driver.office_notices:
                stats += _t(' · 자세히 고치기 → 원본 확인 사항에서 제외·누락·읽는 방식을 확인하세요.',
                            ' · Under Make adjustments → Source review notes, check exclusions, unreadable content and how values were read.')
            last=self.page==len(chunks)-1
            pending=set(range(len(chunks)))-self.reviewed_sections
            recheck=len(pending & self.changed_sections)
            unread=len(pending)-recheck
            current_pending=self.page in pending
            can_accept=last and not (pending-{self.page})
            actions=(('detail',_t('자세히 고치기', 'Make adjustments')),)
            if self.mask_changes:
                actions+=(('changes',_t('바뀐 위치 보기', 'Show changed locations')),)
            if self.mask_undo is not None:
                actions+=(('undo',_t('마지막 가림 변경 취소', 'Cancel the last mask change')),)
            if self.page:
                actions+=(('prev',_t('이전 구간', 'Previous section')),)
            accept = (_t('작업 범위 확인', 'Review Work scope') if self.editable_names else
                      _t('에이전트에게 사본 보내기', 'Send the copy to the agent'))
            next_label = (_t('다음 확인할 구간', 'Next section to review') if pending else
                          _t('마지막 구간으로', 'Go to final section'))
            actions+= (('accept',accept),) if can_accept else (('next',next_label),)
            progress=_t(
                '{0}/{1}구간 · 바뀌어 다시 확인 {2} · 아직 확인 전 {3}',
                'Section {0} of {1} · Changed to review: {2} · Unread: {3}').format(
                    self.page+1,len(chunks),recheck,unread)
            if self.page in self.changed_sections and current_pending:
                progress+=_t(' · 이 구간이 바뀌었습니다.', ' · This section changed.')
            elif not current_pending:
                progress+=_t(' · 이 구간은 확인했습니다.', ' · This section was reviewed.')
            if current_pending:
                progress+=_t(' · 현재 구간을 끝까지 스크롤하면 다음 버튼을 누를 수 있어요.',
                             ' · Scroll to the end of this section to enable the next button.')
            if not can_accept:
                next_step = _t(
                    '확인할 구간을 모두 읽으면 마지막 구간에서 승인할 수 있습니다. 이 단계에서는 사본을 보내지 않습니다.',
                    'Review every pending section to enable approval on the final section. The copy stays on this device at this step.')
            elif self.editable_names:
                next_step = _t(
                    '‘작업 범위 확인’을 누르면 결과 파일과 작업 범위를 확인합니다. 이 버튼으로는 사본이 전송되지 않습니다.',
                    '“Review Work scope” opens the scope and result file for review. This button keeps the copy on your device.')
            else:
                agent = {'claude-code':'Claude Code', 'codex':'Codex'}.get(self.agent)
                if agent is None:
                    agent = _t('이 작업의 에이전트', 'the agent for this Work')
                next_step = _t(
                    '‘에이전트에게 사본 보내기’를 누르면 {0}에게 보낼 사본을 확정합니다. 작업이 시작되면 {1} 작업에 사본을 전달합니다.',
                    '“Send the copy to the agent” confirms the copy for {0}. Colvia sends it when the Work on {1} starts.').format(agent,self.scope)
            restore_note = _t(
                '결과의 가명은 실제 이름으로 되돌릴 수 있어요. 〔가림〕은 그대로 남아요.',
                'In the result, you can restore pseudonyms to the original names. 〔가림〕 marks masked text and stays in place.')
            origin = (_t(
                '이전 작업의 사본 설정을 확인하고 있습니다. 여기서 바꾼 내용은 이 작업에만 적용됩니다.',
                'You are reviewing settings from an earlier Work. Changes here apply only to this Work.')
                if self.reused else '')
            hint = '\n'.join(line for line in (restore_note, next_step, f'{self.scope} · {progress}',
                                                stats, origin, self.message.strip()) if line)
            selected=self.ask(screen(_t('에이전트에 보낼 사본을 확인해 주세요', 'Review the copy for the agent'), hint,
                                     chunks[self.page],actions=actions,require_end=current_pending,
                                     status=_APPLIED if self.mask_changes else _LOCAL,
                                     cancel_label=_t('요청 종료', 'End request')))['action']
            self.message=''
            if selected=='cancel':
                return None
            if selected=='detail':
                if self.detail()=='cancel':
                    return None
            elif selected=='changes':
                if self.change_details()=='cancel':
                    return None
            elif selected=='undo':
                require(self.mask_undo is not None,INTAKE_ERROR)
                self.positions,self.mask_undo=self.mask_undo,None
                self.mask_changes=()
                self.message=_t('마지막 가림 변경을 취소했습니다.', 'Last mask change canceled.')
            elif selected=='prev':
                self.page-=1
            elif selected=='next':
                self.reviewed_sections.add(self.page)
                remaining=sorted(pending-{self.page})
                after=bisect_right(remaining,self.page)
                self.page=remaining[after % len(remaining)] if remaining else len(chunks)-1
            else:
                require(selected=='accept' and can_accept,INTAKE_ERROR)
                return ApprovedCopy(dict(self.names),tuple(sorted(self.positions)),
                                    self.driver.document.source,preview)


def review_new_copy(work,target,source,source_type,names,positions,*,window=local_window,reused=False):
    with window() as ask:
        review=Review(source,source_type,names,positions,ask,scope=target,editable_names=True,reused=reused)
        approved=review.finish()
        if approved is None and not review.saved_unproven:
            return ApprovedCopy(dict(review.names),tuple(sorted(review.positions)),
                                review.driver.document.source,None)
        return approved


def review_existing_copy(driver, *, target, encoded_positions, window=local_window, agent=None):
    with window() as ask:
        review=Review(driver.source,driver.source_type,driver.mapping,encoded_positions,ask,
                      scope=target,editable_names=False,driver=driver,agent=agent)
        result=review.finish()
        if result is not None:
            return result.offsets,result.preview
        return None
