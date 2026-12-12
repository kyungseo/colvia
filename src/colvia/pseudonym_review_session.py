"""Prepare and approve the exact agent copy in one owner-local window."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import re

from ._copydesk.review_masks import MaskedCopy, selected_phrase
from .codec import RecordError, require
from .platforms.pptx_pseudonym_driver import PptxDriver, ReviewLimit
from .pseudonym_intake import INTAKE_ERROR, _mapping, encode_review_positions, review_positions
from .pseudonym_owner_selection import _MASK_KINDS
from .pseudonym_review_window import local_window

_PREVIEW_CHARACTERS = 12000
_ROWS = 14
_CANCEL = ('cancel','취소')
_LOCAL = ('local','내 기기에서 확인 · 아직 보내지 않았어요')
_APPLIED = ('applied','사본에 반영됨 · 아직 보내지 않았어요')
_CAUTION = ('caution','확인이 필요해요 · 아직 보내지 않았어요')
_UNREAD = re.compile(r'^〔원본 (?:슬라이드 )?\d+(?:쪽)? 확인(?: 필요)? · .+〕$')


@dataclass(frozen=True)
class ApprovedCopy:
    names: dict
    offsets: tuple
    document: str
    preview: str | None


def screen(heading, hint, body='', *, actions=(), inputs=(), rows=(), require_end=False,
           status=_LOCAL, selection=False):
    return {'heading':heading,'hint':hint,'body':body,'actions':(*actions,_CANCEL),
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
        unread = ['원본에서 읽지 못한 그림·표 또는 다른 요소를 확인하세요.']
    return unread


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
    def __init__(self, source, source_type, names, stored, ask, *, scope, editable_names, driver=None):
        self.source,self.source_type,self.ask = source,source_type,ask
        self.scope,self.editable_names=scope,editable_names
        self.names=dict(names)
        self.driver=self._prepare(self.names) if driver is None else driver
        body = self.driver.document.source
        self.positions=set(review_positions(stored,body))
        self.saved_unproven = (stored is not None and not self.positions and
                               stored != encode_review_positions(body,()))
        self.page=0
        self.message = ('이전에 고른 가림 위치를 적용했습니다. ' if self.positions else '')
        self.changed = False
        self.mask_undo = None
        self.mask_changes = ()

    def _prepare(self,names):
        driver=PptxDriver(self.source,names,lambda:None,source_type=self.source_type,manual_review=True)
        driver._render()
        return driver

    def detail(self):
        actions=(('find','직접 찾아 가리기'),('auto','자동 가림 위치'),('missing','읽지 못한 부분'))
        if self.editable_names:
            actions=(('names','이름 바꾸기'),*actions)
        value=self.ask(screen('사본 자세히 고치기',
                              '이 창의 내용은 내 기기에만 표시됩니다.',
                              '자동으로 찾지 못한 내부 주소, 서버 이름이나 내선은 직접 찾아 가릴 수 있습니다. '
                              '자동 가림은 그대로 적용됩니다.',
                              actions=(*actions,('back','미리보기로'))))
        action=value['action']
        if action=='names':
            return self.rename()
        if action=='find':
            return self.find()
        if action=='auto':
            return self.automatic()
        if action=='missing':
            text='\n'.join(_missing(self.driver.document.source))
            return self.ask(screen('읽지 못한 부분','표시된 위치를 내 기기에서 원본과 대조하세요.',
                                   text or '표시된 추출 누락이 없습니다.',
                                   actions=(('back','미리보기로'),),
                                   status=_CAUTION if text else _LOCAL))['action']
        return action

    def rename(self):
        labels=tuple(self.names)
        hint='실제 이름은 내 기기에 남고, 설정한 이름만 사본에 표시됩니다.'
        inputs = (('실제 이름','','예: 푸른섬상점'),('사본에 쓸 이름','','예: 기관 A'))
        rows = tuple((f'{self.names[label]} → {label}',False,True) for label in labels)
        actions = (('add','이름 바꾸기'),('remove','선택한 이름 삭제'),('back','미리보기로'))
        while True:
            value=self.ask(screen('사본에 쓸 이름',hint,
                                  '등록한 이름이 없습니다. 위에서 이름을 바꿀 수 있습니다.' if not rows else '',
                                  inputs=inputs,rows=rows,actions=actions))
            action=value['action']
            if action not in ('add','remove'):
                return action
            names=self.names.copy()
            try:
                if action=='add':
                    original,label=(item.strip() for item in value['values'])
                    require(bool(original) and (original in self.driver.document.source or original in names.values()),
                            INTAKE_ERROR)
                    require(label not in names or names[label]==original,INTAKE_ERROR)
                    names={old:value for old,value in names.items() if value!=original}
                    names[label]=original
                else:
                    names={label:original for label,original in names.items()
                           if not value['selected'][labels.index(label)]}
                _mapping(names)
                driver=self._prepare(names)
                require(set(driver.names_in_copy)==set(names),INTAKE_ERROR)
            except (RecordError, ReviewLimit, ValueError):
                hint='원본에 나오는 이름과 ‘기관 A’ 같은 사본 이름을 확인하세요.'
                inputs=tuple((name,typed,example) for (name,_,example),typed in zip(inputs,value['values']))
                continue
            break
        if names == self.names:
            self.message='이름이 바뀌지 않았습니다. 기존 이름과 같거나 선택한 이름이 없습니다.'
            return 'back'
        kept, unresolved = _rebase(self.driver,driver,self.positions)
        kept_count = len(kept)
        if unresolved:
            decision,selection = self.resolve_rename(driver,kept,unresolved)
            if decision != 'apply':
                return decision
            kept = selection
        self.driver,self.names,self.positions=driver,names,kept
        self.mask_undo,self.mask_changes=None,()
        tail = f' 기존 가림 {kept_count:,}곳을 유지했습니다.' if kept_count else ''
        if unresolved:
            tail += f' 다시 확인할 가림 {len(unresolved):,}곳을 처리했습니다.'
        self.message='이름 변경을 반영했습니다.'+tail
        self.changed=True
        return 'back'

    def resolve_rename(self, driver, kept, unresolved):
        """Commit the name change only after each unproven mask has an owner decision."""
        old = self.driver.document
        lines = [position for position,char in enumerate(old.source) if char == '\n']
        for index,(first,last) in enumerate(unresolved,1):
            line = bisect_right(lines,first)+1
            phrase = selected_phrase(old.source[first:last],old.kind)
            matches = driver.find(phrase) if len(phrase.splitlines()) == 1 and phrase.strip() else ()
            hint = (f'{index:,}/{len(unresolved):,} · 기존 사본 {line:,}줄의 가림입니다. '
                    '원래 위치를 확인할 수 없어 그대로 옮기지 않았습니다.')
            actions = (('recheck','새 사본에서 위치 선택'),) if matches else ()
            description = ('새 사본에서 같은 문구를 찾았습니다. 가릴 위치를 직접 골라 주세요.' if matches else
                           '새 사본에서 같은 문구를 찾지 못했습니다. 이름을 그대로 두거나 이 위치의 가림을 해제하세요.')
            retry = ''
            while True:
                answer = self.ask(screen('이름을 바꾸기 전에 가림을 확인해 주세요',hint+retry,
                                         f'{description}\n\n{phrase}',actions=(
                                             *actions,('keep','이름 변경 취소'),('release','이 위치 가림 해제')),
                                         status=_CAUTION))['action']
                if answer == 'cancel':
                    return 'cancel',None
                if answer == 'keep':
                    self.message='이름 변경을 취소했습니다. 이전 가림은 그대로입니다.'
                    return 'back',None
                if answer == 'release':
                    break
                if answer == 'recheck':
                    reviewed = self.choose_locations(matches,manual=True,initial=(),needs_choice=True)
                    if reviewed is None:
                        return 'cancel',None
                    if reviewed:
                        kept.update(reviewed)
                        break
                    retry = ' 가릴 위치를 고르거나 가림 해제를 선택하세요.'
        return 'apply',kept

    def automatic(self):
        groups=tuple(self.driver.groups().items())
        first=0
        if not groups:
            return self.ask(screen('자동 가림 위치','자동으로 찾은 항목이 없습니다.',
                                   '내부 주소, 서버 이름과 다른 민감한 내용이 있는지 미리보기를 확인하세요.',
                                   actions=(('back','미리보기로'),)))['action']
        while True:
            part=groups[first:first+_ROWS]
            rows=tuple((f'{_MASK_KINDS.get(kind,kind)} · {value[:100]} · {len(hits):,}곳',
                        False,True) for (kind,value),hits in part)
            end=first+len(part)
            actions=(('locations','선택 항목의 위치'),('back','미리보기로'))
            if first:
                actions+= (('prev','이전 목록'),)
            if end < len(groups):
                actions+= (('next','다음 목록'),)
            reply=self.ask(screen('자동으로 가릴 내용',f'{first+1:,}–{end:,} / {len(groups):,}개 · 같은 값은 한데 표시합니다.',
                                  rows=rows,actions=actions))
            action=reply['action']
            if action in ('cancel','back'):
                return action
            if action in ('prev','next'):
                first+=_ROWS if action=='next' else -_ROWS
                continue
            positions=tuple(hit for (_,hits),picked in zip(part,reply['selected']) if picked for hit in hits)
            if positions and self.positions_screen(positions,manual=False)=='cancel':
                return 'cancel'

    def find(self):
        hint='사본에 남은 문구를 한 줄로 입력하세요.'
        phrase=''
        while True:
            result=self.ask(screen('직접 찾아 가리기',hint,
                                   inputs=(('찾을 문구',phrase,'예: internal.example'),),
                                   actions=(('find','위치 찾기'),('back','미리보기로'))))
            if result['action']!='find':
                return result['action']
            phrase,=result['values']
            if not phrase.strip() or len(phrase.splitlines())!=1 or '\n' in phrase or '\r' in phrase:
                hint='찾을 문구를 한 줄로 입력해 주세요.'
                continue
            matches=self.driver.find(phrase)
            if matches:
                return self.positions_screen(matches,manual=True)
            hint='같은 문구를 찾지 못했습니다. 입력을 고쳐 다시 찾아보세요.'

    def choose_locations(self, matches, *, manual, initial, needs_choice=False):
        first=0
        temporary=set(initial)
        while True:
            positions=matches[first:first+_ROWS]
            end=first+len(positions)
            rows=tuple((f'{hit.location} · {hit.passage[:180]}',
                        (hit.start,hit.end) in temporary if manual else True,manual)
                       for hit in positions)
            label = '이 위치로 가리기' if needs_choice else '가림 선택 반영'
            actions=(('apply',label if manual else '후보 목록으로'),)
            if first:
                actions+=(('prev','이전 위치'),)
            if end<len(matches):
                actions+=(('next','다음 위치'),)
            text=('가릴 위치에 표시하세요. 표시를 풀면 이 위치의 직접 가림만 해제합니다.' if manual else
                  '아래 위치는 자동으로 가립니다.')
            value=self.ask(screen('가림 위치 확인',f'{text} {first+1:,}–{end:,} / {len(matches):,}곳',
                                  rows=rows,actions=actions,selection=manual))
            action=value['action']
            if action=='cancel':
                return None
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
        if chosen is None:
            return 'cancel'
        if not manual:
            return 'back'
        added,removed=chosen-self.positions,self.positions-chosen
        if not (added or removed):
            self.message=('가릴 위치를 선택하지 않았습니다.' if not self.positions else
                          '가림 위치가 바뀌지 않았습니다. 이전 선택과 같습니다.')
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
                title='선택 해제 · 다른 가림 유지' if still_masked else '선택 해제 · 문구 표시'
            else:
                title='가림 추가'
            left=max(body.rfind('\n',0,hit.start)+1,hit.start-55)
            end=body.find('\n',hit.end)
            right=min(end if end>=0 else len(body),hit.end+55)
            start = max(0,bisect_right(starts,left)-1)
            stop = bisect_left(starts,right)
            nearby = [(max(left,a)-left,min(right,b)-left) for a,b in ranges[start:stop] if b>left]
            sentence=MaskedCopy(body[left:right],'question','ko').preview(nearby)
            changes.append((hit.location,title,sentence[:180]))
        self.mask_changes=tuple(changes)
        self.mask_undo=self.positions
        self.positions=chosen
        self.message=self.describe_changes(len(added),len(removed))
        self.changed=True
        return 'back'

    def describe_changes(self, added, removed):
        counts = ' · '.join(f'{label} {count:,}곳' for label,count in
                            (('가림 추가',added),('해제',removed)) if count)
        locations=', '.join(dict.fromkeys(location for location,_,_ in self.mask_changes[:3]))
        return counts + (f' · {locations}' if locations else '')

    def change_details(self):
        first=0
        while True:
            end=min(first+_ROWS,len(self.mask_changes))
            rows=tuple((f'{status} · {location} · {passage}',False,False)
                       for location,status,passage in self.mask_changes[first:end])
            actions=(('back','미리보기로'),)
            if first:
                actions+=(('prev','이전 위치'),)
            if end < len(self.mask_changes):
                actions+=(('next','다음 위치'),)
            action=self.ask(screen('바뀐 가림 위치',f'{first+1:,}–{end:,} / {len(self.mask_changes):,}곳',
                                   rows=rows,actions=actions,status=_APPLIED))['action']
            if action in ('back','cancel'):
                return action
            first+=_ROWS if action=='next' else -_ROWS

    def finish(self):
        if self.saved_unproven:
            result=self.ask(screen('이전 가림을 다시 확인해야 해요',
                                   '저장된 위치가 지금 사본과 일치하지 않습니다.',
                                   '취소하면 기존 선택을 보존합니다. 이전 선택을 해제하면 현재 사본에서 다시 검토할 수 있습니다.',
                                   actions=(('reset','이전 가림 해제 후 검토'),),status=_CAUTION))['action']
            if result!='reset':
                return None
            self.message='이전 선택을 해제했습니다. 가릴 위치를 다시 확인하세요.'
        while True:
            try:
                preview=self.driver.preview(self.positions)
            except ReviewLimit as error:
                if error.reason!='copy':
                    raise
                choice=self.ask(screen('사본이 전송 한도보다 큽니다',
                                       '사본을 보내거나 결과를 저장하지 않았습니다.',
                                       f'현재 사본은 {error.copy_bytes:,}바이트입니다. '
                                       '더 가릴 내용을 직접 선택하거나, 원본을 나눠 다시 시작하세요.',
                                       actions=(('detail','자세히 고치기'),),status=_CAUTION))
                if choice['action']=='cancel' or self.detail()=='cancel':
                    return None
                continue
            chunks=tuple(pages(preview))
            require(bool(chunks),INTAKE_ERROR)
            notes=_missing(preview)
            notices=(f' · 읽지 못한 부분 {len(notes):,}곳' if notes else '')
            stats=(f'자동 가림 {len(self.driver.hits):,}곳 · 직접 가림 {len(self.positions):,}곳'
                   f' · 이름 바꾸기 {len(self.names):,}개'+notices)
            self.page=min(self.page,len(chunks)-1)
            last=self.page==len(chunks)-1
            actions=(('detail','자세히 고치기'),)
            if self.mask_changes:
                actions+=(('changes','바뀐 위치 보기'),)
            if self.mask_undo is not None:
                actions+=(('undo','가림 되돌리기'),)
            if self.page:
                actions+=(('prev','이전 구간'),)
            accept = '이 사본으로 계속' if self.editable_names else '이 사본 보내기'
            actions += ((('accept',accept),) if last else (('next','다음 구간 확인'),))
            progress=f'확인 {self.page+1}/{len(chunks)} · 남은 구간 {len(chunks)-self.page-1}'
            scope_note = ('승인 다음에 작업 범위를 확인합니다. ' if self.editable_names else
                          '승인하면 이 사본이 에이전트에게 전달됩니다. ')
            note=self.message or scope_note+'바꾼 이름은 되돌릴 수 있고 〔가림〕은 그대로 남습니다.'
            selected=self.ask(screen('에이전트에 보낼 사본을 확인해 주세요',
                                     f'{self.scope} · {progress}\n{stats}\n{note}',
                                     chunks[self.page],actions=actions,require_end=True,
                                     status=_APPLIED if self.mask_changes else _LOCAL))['action']
            self.message=''
            if selected=='cancel':
                return None
            if selected=='detail':
                self.changed=False
                if self.detail()=='cancel':
                    return None
                if self.changed:
                    self.page=0
            elif selected=='changes':
                if self.change_details()=='cancel':
                    return None
            elif selected=='undo':
                require(self.mask_undo is not None,INTAKE_ERROR)
                self.positions,self.mask_undo=self.mask_undo,None
                self.mask_changes=()
                self.message='마지막 가림 변경을 되돌렸습니다.'
                self.page=0
            elif selected=='prev':
                self.page-=1
            elif selected=='next':
                self.page+=1
            else:
                require(selected=='accept' and last,INTAKE_ERROR)
                return ApprovedCopy(dict(self.names),tuple(sorted(self.positions)),
                                    self.driver.document.source,preview)


def review_new_copy(work,target,source,source_type,names,positions,*,window=local_window):
    with window() as ask:
        review=Review(source,source_type,names,positions,ask,scope=target,editable_names=True)
        approved=review.finish()
        if approved is None and not review.saved_unproven:
            return ApprovedCopy(dict(review.names),tuple(sorted(review.positions)),
                                review.driver.document.source,None)
        return approved


def review_existing_copy(driver, *, target, encoded_positions, window=local_window):
    with window() as ask:
        review=Review(driver.source,driver.source_type,driver.mapping,encoded_positions,ask,
                      scope=target,editable_names=False,driver=driver)
        result=review.finish()
        if result is not None:
            return result.offsets,result.preview
        return None
