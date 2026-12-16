"""Prepare and approve the exact agent copy in one owner-local window."""

from bisect import bisect_left, bisect_right
from collections import OrderedDict
from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from ._copydesk.review_masks import MaskedCopy, Match, selected_phrase
from .pseudonym_review_cards import card_pages, display_cards, location, source_sections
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
_UNREAD = re.compile(r'^〔원본 (슬라이드 )?([0-9]+)(?:쪽)? 확인(?: 필요)? · (.+)〕$')


@dataclass(frozen=True)
class ApprovedCopy:
    names: dict
    offsets: tuple
    document: str
    preview: str | None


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
        self._card_contents={}
        self._changed_card_labels=set()
        self.reviewed_sections=set()
        self.changed_sections=set()
        self.message = (_t('이전에 고른 가림 위치를 적용했습니다. ', 'Your earlier mask choices are applied. ') if self.positions else '')
        self.mask_undo = None
        self.mask_changes = ()
        self._preview_cache = None
        self._notes_cache = None
        self._location_cache = None
        self._queries = OrderedDict()
        self._frame_number = 0

    def _prepare(self,names):
        driver=PptxDriver(self.source,names,lambda:None,source_type=self.source_type,manual_review=True,
                          csv_headings=self.source_type=='.csv')
        driver._render()
        return driver

    def source_review_notes(self):
        if self._notes_cache is not None and self._notes_cache[0] is self.driver:
            return self._notes_cache[1]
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

    def editor(self, kind, heading, hint, *, inputs, inline, panels):
        action, label=inline
        footer=(('apply',_t('반영','Apply')),)
        rows=tuple(row for _,items in panels for row in items)
        row_actions=tuple((row[1],row[2]) for row in rows if row[1])
        frame=screen(heading,hint,inputs=inputs,actions=(*footer,inline,*row_actions),
                     dismiss=_t('취소','Cancel changes'))
        frame.update(editor={'kind':kind,'inline':action,'panels':panels,
                             'footer':('discard','apply')})
        return self.ask(frame)

    def rename(self):
        names=dict(self.names)
        hint=''
        fields=('', '')
        missing=set()
        while True:
            self._frame_number+=1
            rows=[]
            for index,(label,original) in enumerate(names.items()):
                text=f'{original} → {label}'
                if label in missing:
                    text+=_t(' · 원본에서 찾지 못함',' · Not found in the original')
                rows.append((text,f'remove-{self._frame_number}-{index}','×',
                             _t('{0} 빼기','Remove {0}').format(label)))
            if not rows:
                rows.append((_t('등록한 이름이 없어요.','No names in the list.'),'','',''))
            inputs=((_t('실제 이름','Real name'),fields[0],_t('예: 푸른섬상점','Example: Blue Island Store')),
                    (_t('바꿀 이름','Replacement name'),fields[1],_t('예: 기관 A','Example: Organization A')))
            value=self.editor('names',_t('이름 바꾸기','Change names'),
                hint or _t('실제 이름은 이 기기에 남아요. 목록에 있는 이름을 한 번에 바꿉니다.',
                            'Real names stay on this device. Apply the names in the list together.'),
                inputs=inputs,inline=('add',_t('추가 →','Add →')),
                panels=((_t('등록 목록 · {0:,}개','Name list · {0:,}').format(len(names)),rows),))
            action=value['action']
            if action in ('discard','cancel'):
                return self.discard_batch(action)
            fields=tuple(value['values'])
            if action.startswith(f'remove-{self._frame_number}-'):
                label=tuple(names)[int(action.rsplit('-',1)[1])]
                del names[label]
                missing.discard(label)
                hint=''
                continue
            if action=='apply' and any(field.strip() for field in fields):
                hint=_t('입력한 이름이 목록에 없어요. 추가하거나 입력란을 비운 뒤 반영하세요.',
                        'The names you typed are not in the list. Add them or clear the fields before applying.')
                continue
            try:
                if action=='add':
                    original,label=(field.strip() for field in fields)
                    if not original or not label:
                        hint=_t('실제 이름과 바꿀 이름을 모두 입력하세요.','Enter both the real name and its replacement.')
                        continue
                    original_key=key(original)
                    if label in names and key(names[label])!=original_key:
                        hint=_t('이 바꿀 이름은 다른 실제 이름에 사용 중이에요. 다른 이름을 입력하세요.',
                                'This replacement belongs to another real name. Enter a different replacement.')
                        continue
                    if label in names:
                        hint=_t('이미 목록에 있는 이름이에요.','This pair is already in the list.')
                        continue
                    earlier=next((entry for entry in names.values() if key(entry)==original_key),original)
                    proposal={old:entry for old,entry in names.items() if key(entry)!=original_key}
                    proposal[label]=earlier
                    _mapping(proposal)
                    names=proposal
                    fields=('', '')
                    missing.intersection_update(names)
                    hint=''
                    continue
                require(action=='apply',INTAKE_ERROR)
                if names==self.names:
                    self.message=_t('이름이 바뀌지 않았어요.','No names changed.')
                    return 'back'
                driver=self.driver.reconfigure(names)
                missing=set(names)-set(driver.names_in_copy)
                if missing:
                    hint=_t('원본에서 찾지 못한 이름에 표시했어요. 고치거나 목록에서 빼 주세요.',
                            'Correct or remove each name marked as not found in the original.')
                    continue
            except (RecordError, ValueError) as error:
                if isinstance(error, MappingLimit):
                    hint=_t('이름 {0:,}개, 실제 이름 {1:,}자, 목록 {2:,} KiB까지 등록할 수 있어요.',
                            'The limits are {0:,} names, {1:,} characters per real name and {2:,} KiB total.').format(
                                NAMES_COUNT,NAME_CHARACTERS,NAMES_LIMIT//1024)
                else:
                    hint=_t('원본에 나오는 실제 이름과 ‘기관 A’ 같은 바꿀 이름을 확인하세요.',
                            'Check the real name from the original and use a replacement such as Organization A.')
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
        chosen=set(self.positions)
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
            bulk=eligible-chosen
            def row(text,action,label,span=None):
                token=f'row-{self._frame_number}-{len(commands)}'
                commands[token]=(action,span)
                return text,token,label,f'{label} · {text}'
            for index,(heading,spans) in enumerate((
                    (_t('검색 결과','Search results'),matches),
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
                    if (span in chosen)!=(span in self.positions):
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
                inline=('find',_t('위치 찾기','Find locations')),panels=panels)
            action=value['action']
            if action in ('cancel','discard'):
                return self.discard_batch(action)
            phrase,=value['values']
            hint=''
            if action=='find':
                if not phrase.strip() or len(phrase.splitlines())!=1 or '\n' in phrase or '\r' in phrase:
                    hint=_t('찾을 문구를 한 줄로 입력하세요.','Enter one line of text to find.')
                    continue
                matches=self._find_phrase(phrase)
                eligible={span for span in matches if not automatically_covered(span)}
                offsets[0]=0
                if not matches:
                    hint=_t('같은 문구를 찾지 못했어요.','No matching text found.')
                continue
            if action=='apply':
                changes=sorted(chosen ^ self.positions)
                return self.apply_masks(chosen,(self._match_at(span) for span in changes))
            require(action in commands,INTAKE_ERROR)
            command,span=commands[action]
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
                                   rows=rows,actions=actions,dismiss=_t('미리보기로', 'Back to preview')))['action']
            if action in ('discard','cancel'):
                return action
            first+=_ROWS if action=='next' else -_ROWS

    def edit_actions(self):
        direct=(('find',_t('직접 가리기','Mask text')),)
        return (('names',_t('이름 바꾸기','Change names')),*direct) if self.editable_names else direct

    def perform_edit(self, action):
        return {'names':self.rename,'find':self.find,'auto':self.automatic,'missing':self.review_sources}[action]()

    def _preview(self):
        selection=frozenset(self.positions)
        cached=self._preview_cache
        if cached is None or (cached[0],cached[1])!=(self.driver,selection):
            preview=self.driver.preview(selection)
            sections,_=self._structure()
            cards=tuple(card_pages(preview,sections,self.driver.mask_ranges(selection),budget=_PREVIEW_CHARACTERS))
            chunks=tuple(''.join(body for _,body in group) for group in cards)
            require(''.join(chunks)==preview,INTAKE_ERROR)
            omissions=tuple(_display_omission(note) for note in _missing(preview))
            cached=(self.driver,selection,preview,cards,chunks,omissions)
            self._preview_cache=cached
        return cached[2:5]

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
                                   actions=(('reset',_t('이전 가림 해제 후 검토', 'Clear earlier masks and review')),)))['action']
            if result!='reset':
                return None
            self.saved_unproven = False
            self.message=_t('이전 선택을 해제했습니다. 가릴 위치를 다시 확인하세요.', 'Earlier choices cleared. Review the locations to mask.')
        while True:
            try:
                preview,cards,chunks=self._preview()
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
            notes=tuple(_display_omission(note) for note in _missing(chunks[self.page]))
            if self.driver.hits:
                intro=_t('민감한 정보를 찾아 자동으로 가렸어요. 더 가릴 내용이 있으면 아래에서 이름을 바꾸거나 직접 가려 주세요.',
                         'Colvia found and masked sensitive information. Change names or mask more text below.')
            else:
                intro=_t('자동으로 가린 내용이 없어요. 보내기 전에 가릴 내용이 있는지 확인해 주세요.',
                         'No text was masked automatically. Check for details to mask before sending.')
            if not self.editable_names and self.driver.hits:
                intro=_t('민감한 정보를 찾아 자동으로 가렸어요. 더 가릴 내용이 있으면 아래에서 직접 가려 주세요.',
                         'Colvia found and masked sensitive information. Mask more text below if needed.')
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
            last=self.page==len(chunks)-1
            pending=set(range(len(chunks)))-self.reviewed_sections
            changed_pending=pending & self.changed_sections
            current_pending=self.page in pending
            can_accept=last and not (pending-{self.page})
            actions=self.edit_actions()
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
            next_label = (_t('다음 확인할 구간', 'Next section to review') if pending else
                          _t('마지막 구간으로', 'Go to final section'))
            actions+= (('accept',accept),) if can_accept else (('next',next_label),)
            progress=[]
            if len(chunks)>1:
                progress.append(_t('전체 {0:,}개 중 {1:,}번째', 'Section {1:,} of {0:,}').format(
                    len(chunks),self.page+1))
            if self.page in changed_pending:
                progress.append(_t('이 부분의 변경 내용을 다시 확인해 주세요.',
                                   'Review the changes in this section.'))
            elif changed_pending:
                progress.append(_t('바뀐 부분 {0:,}개를 다시 확인해 주세요.',
                                   'Review the sections marked “Changed” ({0:,} left).').format(len(changed_pending)))
            if not can_accept:
                next_step = _t(
                    '확인할 부분을 모두 읽은 뒤 마지막 구간에서 계속할 수 있어요.',
                    'Read each remaining section to continue from the final section.')
            elif self.editable_names:
                next_step = _t(
                    '‘작업 범위 확인’을 누르면 결과 파일과 작업 범위를 확인합니다. 이 버튼으로는 사본이 전송되지 않습니다.',
                    '“Review Work scope” lets you check the result file and scope. This step keeps the copy on your device.')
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
            hint='\n'.join(line for line in (intro,privacy,warning,self.message.strip()) if line)
            frame=screen(_t('가명 사본 미리보기','Pseudonym copy preview'),hint,chunks[self.page],
                         actions=actions,require_end=current_pending,cancel_label=_t('요청 종료','End request'))
            group=cards[self.page]
            changed=tuple(label in self._changed_card_labels and current_pending for label,_ in group)
            sections, _ = self._structure()
            frame.update(cards=display_cards(group, sections), changedCards=changed, progress='\n'.join(progress),
                         below='\n'.join(filter(None,(next_step,restore_note,origin if can_accept else ''))),
                         scrollHint=_t('이 구간을 끝까지 읽으면 다음으로 갈 수 있어요.',
                                       'Read to the end of this section to continue.'))
            selected=self.ask(frame)['action']
            self.message=''
            if selected=='cancel':
                return None
            if selected in ('names','find','auto','missing'):
                if self.perform_edit(selected)=='cancel':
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
                self._changed_card_labels.difference_update(label for label,_ in group)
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
