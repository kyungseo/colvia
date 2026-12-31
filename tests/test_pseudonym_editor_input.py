"""Exercise correction in the common owner-local name and mask frames."""

from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unicodedata import normalize
import unittest
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes
from colvia.pseudonym_intake import MappingLimit, request_copy
from colvia.pseudonym_limits import NAME_CHARACTERS, NAME_LABEL_CHARACTERS
from colvia.pseudonym_result_names import UnresolvedReferences, restore_names
from colvia.pseudonym_review_session import Review, encode_review_positions, review_new_copy

SOURCE = (
    '공급사: 푸른섬상점\n부서: 운영팀\n참조: 기관 B\nReference: Organization B\n'
    'Private location: sample.invalid\nPublic example: sample.invalid\n'
    'Contact: fixture@example.invalid\n'
).encode()


def reply(action, *values):
    return {'action':action,'values':values,'selected':()}


class NameAndMaskEntryTests(unittest.TestCase):
    def review(self, ask, names=None):
        return Review(SOURCE,'.txt',names or {},None,ask,scope='requirements.md',editable_names=True)

    def test_name_errors_bind_to_the_field_and_preserve_both_inputs(self):
        cases=(
            (('', '기관 A'),0,'실제 이름을 입력','Enter the real name'),
            (('운영팀',''),1,'추천 가명을 고르','choose the suggested alias'),
            (('운영팀','Org B'),1,'가명 형식','Enter an alias such as'),
            (('운영팀','회사 A'),1,'가명 형식','Enter an alias such as'),
            (('운영팀','기관  B'),1,'공백 한 칸','one regular space'),
            (('운영팀',normalize('NFD','기관 B')),1,'분리되어','decomposed form'),
            (('운영팀','기관 A\n'),1,'줄바꿈','one line without tabs'),
            (('운영팀','기관 A\x1b'),1,'표시할 수 없는','unsupported character'),
            (('운영\x00팀','기관 A'),0,'표시할 수 없는','unsupported character'),
            (('X'* (NAME_CHARACTERS+1),'기관 A'),0,'실제 이름은','A real name can contain'),
            (('운영팀','기관 '+'A'*(NAME_LABEL_CHARACTERS+1)),1,'바꿀 이름은','A replacement can contain'),
            ((normalize('NFD','푸른섬상점'),'기관 A'),1,'이미 목록','already in the list'),
            (('운영팀','기관 A'),1,'다른 실제 이름','another real name'),
        )
        for lang in ('ko','en'):
            for inputs,field,ko,en in cases:
                with self.subTest(language=lang,field=field,reason=en), patch(
                        'colvia.ui_language.language_status',return_value={'language':lang}):
                    frames=[]
                    def ask(frame):
                        frames.append(frame)
                        return reply('add',*inputs) if len(frames)==1 else reply('discard')

                    current=self.review(ask,{'기관 A':'푸른섬상점'})
                    self.assertEqual(current.rename(),'back')
                    first,rejected=frames
                    self.assertNotIn('errorField',first)
                    self.assertEqual(rejected['errorField'],field)
                    self.assertIn(ko if lang=='ko' else en,rejected['hint'])
                    self.assertEqual(tuple(slot[1] for slot in rejected['inputs']),inputs)
                    self.assertNotIn('푸른섬상점',rejected['hint'])
                    self.assertEqual(current.names,{'기관 A':'푸른섬상점'})

    def test_suggestion_only_fills_replacement_until_add_and_apply(self):
        for lang, expected in (('ko','기관 C'),('en','Organization C')):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                prior={'기관 A':'푸른섬상점'} if lang=='ko' else {'Organization A':'푸른섬상점'}
                frames=[]
                def ask(frame):
                    frames.append(frame)
                    if len(frames)==1:
                        return reply('add','운영팀','Org B')
                    if len(frames)==2:
                        self.assertEqual(frame['errorField'],1)
                        row=next(row for row in frame['editor']['panels'][0][1] if row[1]=='suggest-name')
                        self.assertIn(expected,row[0])
                        return reply('suggest-name','운영팀','Org B')
                    if len(frames)==3:
                        self.assertNotIn('errorField',frame)
                        self.assertEqual(tuple(slot[1] for slot in frame['inputs']),('운영팀',expected))
                        self.assertEqual(dict(current.names),prior)
                        self.assertNotIn('운영팀 → '+expected,str(frame['editor']['panels']))
                        return reply('add','운영팀',expected)
                    self.assertEqual(dict(current.names),prior)
                    self.assertIn('운영팀 → '+expected,str(frame['editor']['panels']))
                    return reply('apply','','')

                current=self.review(ask,prior)
                marker=current._find_phrase('sample.invalid')[0]
                current.positions={marker}
                self.assertEqual(current.rename(),'back')
                self.assertEqual(current.names,prior|{expected:'운영팀'})
                approved=current.driver.preview(current.positions)
                self.assertNotIn('운영팀',approved)
                self.assertEqual(approved.count('sample.invalid'),1)
                label = '〔가림〕' if lang=='ko' else '〔Masked〕'
                self.assertIn(label,approved)
                # The source contains two unrelated literal aliases. A result
                # must refer only to assigned names to authorize restoration.
                with self.assertRaises(UnresolvedReferences):
                    restore_names(approved,current.names,input_size=len(approved.encode()),max_bytes=4096)
                result=(f'Edited team: {expected}\nMasked location: {label}\n'
                        'Public example: sample.invalid\n')
                restored,_,_=restore_names(result,current.names,input_size=len(result.encode()),max_bytes=4096)
                self.assertIn('운영팀',restored.decode())
                self.assertEqual(restored.decode().count('sample.invalid'),1)
                self.assertIn(label,restored.decode())

    def test_original_absent_can_be_corrected_in_one_draft(self):
        for lang in ('ko','en'):
            for names in ({}, {'기관 A':'푸른섬상점'}):
                with self.subTest(language=lang,names=names), patch(
                        'colvia.ui_language.language_status',return_value={'language':lang}):
                    steps=iter((reply('add','없는 공급사','업체 A'),reply('apply','',''),
                                reply('add','운영팀','업체 A'),reply('apply','','')))
                    frames=[]
                    def ask(frame):
                        frames.append(frame)
                        return next(steps)

                    current=self.review(ask,names)
                    self.assertEqual(current.rename(),'back')
                    rejected=frames[2]
                    self.assertEqual(rejected['errorField'],0)
                    self.assertIn('원본에서' if lang=='ko' else 'not found in the original',rejected['hint'])
                    self.assertEqual(tuple(item[1] for item in rejected['inputs']),('없는 공급사','업체 A'))
                    self.assertIn('Not found' if lang=='en' else '찾지 못함',str(rejected['editor']['panels']))
                    self.assertEqual(current.names,names|{'업체 A':'운영팀'})
                    self.assertNotIn('errorField',frames[-1])

    def test_repair_drops_the_obsolete_row_when_both_inputs_change(self):
        for names in ({}, {'기관 A':'푸른섬상점'}):
            with self.subTest(names=names):
                steps=iter((reply('add','없는 공급사','업체 A'),reply('apply','',''),
                            reply('add','운영팀','부서 B'),reply('apply','','')))
                frames=[]

                def ask(frame):
                    frames.append(frame)
                    if len(frames)==4:
                        self.assertNotIn('없는 공급사',str(frame['editor']['panels']))
                    return next(steps)

                current=self.review(ask,names)
                self.assertEqual(current.rename(),'back')
                self.assertEqual(current.names,names|{'부서 B':'운영팀'})

    def test_repair_replaces_only_marked_row_after_both_fields_change(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                prior={'기관 A':'푸른섬상점'}
                wrong=('없는 공급사','업체 A')
                corrected=('운영팀','부서 B')
                frames=[]
                actions=iter((
                    reply('add',*wrong),
                    reply('apply','',''),
                    reply('add','운영팀','기관 A'),
                    reply('add','푸른섬상점','부서 B'),
                    reply('add',*corrected),
                    reply('apply','',''),
                ))

                def ask(frame):
                    frames.append(frame)
                    self.assertEqual(current.names,prior)
                    rows=str(frame['editor']['panels'])
                    step=len(frames)
                    self.assertIn('푸른섬상점 → 기관 A',rows)
                    if step in (3,4,5):
                        self.assertIn('없는 공급사 → 업체 A',rows)
                    if step==4:
                        self.assertEqual(frame['errorField'],1)
                        self.assertIn('다른 실제 이름' if lang=='ko' else 'another real name',frame['hint'])
                    if step==5:
                        self.assertEqual(frame['errorField'],0)
                        self.assertIn('이미 목록' if lang=='ko' else 'already in the list',frame['hint'])
                        self.assertEqual(tuple(slot[1] for slot in frame['inputs']),('푸른섬상점','부서 B'))
                    if step==6:
                        self.assertNotIn('없는 공급사',rows)
                        self.assertIn('운영팀 → 부서 B',rows)
                    return next(actions)

                current=self.review(ask,prior)
                self.assertEqual(current.rename(),'back')
                self.assertEqual(current.names,prior|{'부서 B':'운영팀'})
                copy=current.driver.preview(current.positions)
                self.assertIn('부서 B',copy)
                self.assertIn('기관 A',copy)
                self.assertNotIn('운영팀',copy)

    def test_repeated_apply_guides_repair_and_removal_keeps_other_names(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                prior={'기관 A':'푸른섬상점'}
                wrong=('없는 공급사','업체 A')
                frames=[]

                def ask(frame):
                    frames.append(frame)
                    step=len(frames)
                    self.assertEqual(state.names,prior)
                    if step==1:
                        return reply('add',*wrong)
                    if step==2:
                        return reply('apply','','')
                    rows=frame['editor']['panels'][0][1]
                    self.assertIn('푸른섬상점 → 기관 A',str(rows))
                    if step<=6:
                        self.assertEqual(frame['errorField'],0)
                        self.assertIn('원본에서' if lang=='ko' else 'not found in the original',frame['hint'])
                        self.assertIn('추가 →' if lang=='ko' else 'Add →',frame['hint'])
                        self.assertIn('×',frame['hint'])
                        self.assertEqual(tuple(slot[1] for slot in frame['inputs']),wrong)
                        missing=next(row for row in rows if row[0].startswith('없는 공급사 → 업체 A'))
                        if step<=4:
                            return reply('apply',*wrong)
                        if step==5:
                            return reply('apply','','')
                        return reply(missing[1],*wrong)
                    self.assertEqual(step,7)
                    self.assertNotIn('errorField',frame)
                    self.assertNotIn('없는 공급사',str(rows))
                    self.assertEqual(tuple(slot[1] for slot in frame['inputs']),('',''))
                    return reply('apply','','')

                state=self.review(ask,prior)
                private=state._find_phrase('sample.invalid')[0]
                state.positions={private}
                self.assertEqual(state.rename(),'back')
                self.assertEqual(state.names,prior)
                self.assertEqual(state.positions,{private})

    def test_reopened_prior_mapping_without_original_does_not_publish(self):
        # Keep the intake and owner review gates real. Replace only the local
        # storage/binding and the prior lookup to exercise a stale stored mapping.
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                root=Path.cwd()/'synthetic-owner'
                binding=SimpleNamespace(sha256='a'*64)
                topology=object()
                files=SimpleNamespace(
                    empty_lock=lambda _:nullcontext(),
                    read=lambda *_:self.fail('A new sidecar should not be read'),
                    create_directory=lambda _:self.fail('A rejected review must not publish a grant'),
                )
                service=SimpleNamespace(authority=SimpleNamespace(files=files),
                                        current_binding=lambda:(binding,topology))
                prior={'기관 A':'없는 공급사'}
                body=canonical_bytes(prior)
                stored=(SOURCE,body,'document-fixture','.txt',None,True,None,'b'*64)
                calls=[]

                @contextmanager
                def window():
                    yield lambda _:self.fail('A mapping with no matching name must not open an approvable preview')

                def review(work,target,source,kind,names,positions):
                    calls.append((work,target,names,positions))
                    return review_new_copy(work,target,source,kind,names,positions,window=window,reused=True)

                with patch('colvia.pseudonym_intake.ensure_pseudonym_store',return_value=root), patch(
                        'colvia.pseudonym_intake._read_index',return_value=None), patch(
                        'colvia.pseudonym_intake._load_prior',return_value=stored), patch(
                        'colvia.pseudonym_intake._draft',return_value=(None,None)), patch(
                        'colvia.pseudonym_intake._save_draft') as save_draft:
                    with self.assertRaisesRegex(RecordError,'^scoped-git-pseudonym-copy-unproven$'):
                        request_copy(service,'new-work','requirements.md',reuse=('old-work','requirements.md'),
                                     select=lambda *_:self.fail('Unexpected new source selection'),review=review)
                    save_draft.assert_not_called()
                self.assertEqual(calls,[('new-work','requirements.md',prior,None)])
                self.assertEqual(stored[1],body)

    def test_list_limit_keeps_fields_and_prior_names(self):
        frames=[]
        def ask(frame):
            frames.append(frame)
            return reply('add','운영팀','업체 B') if len(frames)==1 else reply('discard')

        names={'기관 A':'푸른섬상점'}
        current=self.review(ask,names)
        with patch('colvia.ui_language.language_status',return_value={'language':'en'}), patch(
                'colvia.pseudonym_review_session._mapping',side_effect=MappingLimit):
            self.assertEqual(current.rename(),'back')
        rejected=frames[1]
        self.assertIn('Remove unused names',rejected['hint'])
        self.assertNotIn('errorField',rejected)
        self.assertEqual(tuple(field[1] for field in rejected['inputs']),('운영팀','업체 B'))
        self.assertEqual(current.names,names)

    def test_search_retry_preserves_previous_mask_and_does_not_keep_stale_hits(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                actions=iter(('choose','blank','multi','control','absent','retry','apply'))
                frames=[]
                def ask(frame):
                    frames.append(frame)
                    if len(frames)==1:
                        return reply('find','sample.invalid')
                    action=next(actions)
                    if action=='choose':
                        row=next(row for row in frame['editor']['panels'][0][1] if row[1])
                        return reply(row[1],'sample.invalid')
                    if action=='apply':
                        return reply('apply','sample.invalid')
                    return reply('find',{'blank':'','multi':'sample\ninvalid','control':'test\x1b',
                                         'absent':'absent.invalid','retry':'sample.invalid'}[action])

                current=self.review(ask)
                self.assertEqual(current.find(),'back')
                for frame,phrase in zip(frames[3:7],('','sample\ninvalid','test\x1b','absent.invalid')):
                    self.assertEqual(frame['errorField'],0)
                    self.assertEqual(frame['inputs'][0][1],phrase)
                    heading,previous=frame['editor']['panels'][0]
                    self.assertIn('이전 검색 결과' if lang=='ko' else 'Previous search results',heading)
                    self.assertEqual(sum('sample.invalid' in row[0] for row in previous),2)
                    self.assertTrue(all(not row[1] for row in previous))
                    self.assertIn('Will mask' if lang=='en' else '추가 예정',str(frame['editor']['panels'][1]))
                self.assertNotIn('errorField',frames[-1])
                self.assertEqual(len(current.positions),1)
                approved=current.driver.preview(current.positions)
                self.assertEqual(approved.count('sample.invalid'),1)
                self.assertNotIn('fixture@example.invalid',approved)

    def test_apply_only_does_not_lose_a_typed_name_or_skip_add(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                values=('운영팀','부서 B')
                frames=[]
                def ask(frame):
                    frames.append(frame)
                    step=len(frames)
                    self.assertEqual(state.names,{'기관 A':'푸른섬상점'})
                    if step==2:
                        self.assertEqual(tuple(slot[1] for slot in frame['inputs']),values)
                        self.assertEqual(frame['errorField'],1)
                        self.assertIn('추가' if lang=='ko' else 'Add',frame['hint'])
                        self.assertNotIn('운영팀 → 부서 B',str(frame['editor']['panels']))
                    if step==3:
                        self.assertIn('운영팀 → 부서 B',str(frame['editor']['panels']))
                        self.assertNotIn('errorField',frame)
                    return (reply('apply',*values),reply('add',*values),reply('apply','',''))[step-1]

                state=self.review(ask,{'기관 A':'푸른섬상점'})
                self.assertEqual(state.rename(),'back')
                self.assertEqual(state.names,{'기관 A':'푸른섬상점','부서 B':'운영팀'})

    def test_apply_does_not_discard_a_search_typed_without_find(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                frames=[]
                def ask(frame):
                    frames.append(frame)
                    return reply('apply','sample.invalid') if len(frames)==1 else reply('discard')
                state=self.review(ask)
                self.assertEqual(state.find(),'back')
                self.assertEqual(len(frames),2)
                self.assertEqual(frames[1]['errorField'],0)
                self.assertEqual(frames[1]['inputs'][0][1],'sample.invalid')
                self.assertIn('위치 찾기' if lang=='ko' else 'Find locations',frames[1]['hint'])
                self.assertEqual(state.positions,set())

    def test_apply_after_zero_matches_explains_how_to_keep_prior_choices(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                frames=[]

                def ask(frame):
                    frames.append(frame)
                    step=len(frames)
                    heading,rows=frame['editor']['panels'][0]
                    if step==1:
                        return reply('find','sample.invalid')
                    if step==2:
                        return reply(next(row[1] for row in rows if row[1]),'sample.invalid')
                    if step==3:
                        return reply('find','absent.invalid')
                    if step==4:
                        return reply('apply','absent.invalid')
                    self.assertEqual(step,5)
                    self.assertEqual(frame['errorField'],0)
                    self.assertIn('일치하는 위치가 없어요' if lang=='ko' else 'No matching locations',frame['hint'])
                    self.assertIn('선택한 위치만' if lang=='ko' else 'locations already selected',frame['hint'])
                    self.assertEqual(frame['inputs'][0][1],'absent.invalid')
                    self.assertIn('이전 검색 결과' if lang=='ko' else 'Previous search results',heading)
                    self.assertTrue(all(not row[1] for row in rows))
                    self.assertIn('Private location',str(frame['editor']['panels'][1]))
                    self.assertEqual(state.positions,set())
                    return reply('apply','')

                state=self.review(ask)
                private,public=state._find_phrase('sample.invalid')
                self.assertEqual(state.find(),'back')
                self.assertEqual(state.positions,{private})
                self.assertNotIn(public,state.positions)
                preview=state.driver.preview(state.positions)
                self.assertIn('Private location: '+('〔가림〕' if lang=='ko' else '〔Masked〕'),preview)
                self.assertIn('Public example: sample.invalid',preview)

    def test_changing_search_text_cannot_select_an_earlier_result_by_accident(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                frames=[]
                def ask(frame):
                    frames.append(frame)
                    step=len(frames)
                    if step==1:
                        return reply('find','sample.invalid')
                    heading,rows=frame['editor']['panels'][0]
                    if step==2:
                        action=next(row[1] for row in rows if row[1])
                        return reply(action,'different.invalid')
                    if step==3:
                        self.assertEqual(frame['errorField'],0)
                        self.assertIn('이전 검색 결과' if lang=='ko' else 'Previous search results',heading)
                        self.assertEqual(sum('sample.invalid' in row[0] for row in rows),2)
                        self.assertTrue(all(not row[1] for row in rows))
                        return reply('apply','different.invalid')
                    self.assertEqual(frame['inputs'][0][1],'different.invalid')
                    return reply('apply','')
                state=self.review(ask)
                self.assertEqual(state.find(),'back')
                self.assertEqual(len(frames),4)
                self.assertEqual(state.positions,set())

    def test_cancelled_drafts_preserve_applied_names_and_masks_on_reopen(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                state=self.review(None,{'기관 A':'푸른섬상점'})
                private,public=state._find_phrase('sample.invalid')
                state.positions={private}
                draft=iter((reply('add','운영팀','부서 B'),reply('discard')))
                state.ask=lambda _:next(draft)
                self.assertEqual(state.rename(),'back')
                self.assertEqual(state.names,{'기관 A':'푸른섬상점'})
                def reopened_name(frame):
                    self.assertIn('푸른섬상점 → 기관 A',str(frame['editor']['panels']))
                    self.assertNotIn('운영팀 → 부서 B',str(frame['editor']['panels']))
                    self.assertEqual(tuple(slot[1] for slot in frame['inputs']),('',''))
                    return reply('discard')
                state.ask=reopened_name
                self.assertEqual(state.rename(),'back')

                steps=iter(('find','unmask','discard'))
                def draft_mask(frame):
                    action=next(steps)
                    if action=='find':
                        return reply('find','sample.invalid')
                    if action=='unmask':
                        row=next(row for row in frame['editor']['panels'][1][1] if row[1])
                        return reply(row[1],'sample.invalid')
                    return reply('discard')
                state.ask=draft_mask
                self.assertEqual(state.find(),'back')
                def reopened_mask(frame):
                    self.assertIn('Private location',str(frame['editor']['panels'][1]))
                    self.assertNotIn('Public example',str(frame['editor']['panels'][1]))
                    return reply('discard')
                state.ask=reopened_mask
                self.assertEqual(state.find(),'back')
                self.assertEqual(state.positions,{private})
                self.assertNotIn(public,state.positions)

    def test_whole_request_close_keeps_applied_choices_without_delivering(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                names={'기관 A':'푸른섬상점'}
                seed=self.review(None,names)
                loc=seed._find_phrase('sample.invalid')[0]
                positions=encode_review_positions(seed.driver.document.source,(loc,))
                frames=[]
                actions=iter((reply('names'),reply('add','운영팀','부서 B'),
                              reply('discard'),reply('cancel')))
                @contextmanager
                def close():
                    def ask(frame):
                        frames.append(frame)
                        return next(actions)
                    yield ask

                ended=review_new_copy('demo','requirements.md',SOURCE,'.txt',names,positions,window=close,reused=True)
                self.assertIsNone(ended.preview)
                self.assertEqual(ended.names,names)
                self.assertEqual(ended.offsets,(loc,))
                self.assertIn('기관 A',str(frames[-1]['cards']))
                self.assertNotIn('부서 B',str(frames[-1]['cards']))
