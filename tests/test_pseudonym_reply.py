"""Local approval integrity, reply boundaries, and follow-up privacy."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.pseudonym_chat import frame, prepare_question, restored, session
from colvia.pseudonym_document import Document, units
from colvia.pseudonym_export import save
from colvia.pseudonym_reply import candidates, confirm
from colvia.pseudonym_chat_window import response
import test_pseudonym_chat as base


class Replies(unittest.TestCase):
    def test_short_forms_are_not_lookup_keys(self):
        for short in ('기관 A', 'Name A', 'IP B', 'Database AA', '키 파일 C'):
            label = f'⟦{short}·0123456789ab⟧'
            other = label.replace('0123456789ab', '0123456789cd')
            mapping = {label:'별표'}
            text = f'{short}는 {short}. {short}3 {short}-1 {short}X {short}·001 {short}⟧ {other} ⟦{short}'
            matches = tuple(candidates(text, mapping))
            self.assertEqual(len(matches), 2)
            self.assertEqual([text[m.start:m.end] for m in matches], [short, short])
            result = restored(text, mapping, 'ko', short=matches)
            self.assertEqual(result[0], text)
            self.assertEqual(result[2:], (4,6))

    def test_broken_marker_cannot_hide_later_lines_or_authorize_a_lookup(self):
        from colvia.pseudonym_result_names import references
        name = '⟦기관 A·0123456789ab⟧'
        mapping = {name:'푸른섬상점'}
        for broken in (name[:-1],name[1:],name[1:-1],name.replace('9','0')):
            text = broken+'\n\n기관 A와 '+name+'는 협의합니다.'
            short = tuple(candidates(text,mapping))
            self.assertEqual(sum(not item.coded for item in short),1)
            self.assertEqual(sum(item.coded for item in short),int(broken == name[1:-1]))
            body,_,unknown,warnings = restored(text,mapping,'ko',short=short)
            self.assertEqual(body, broken+'\n\n기관 A와 푸른섬상점은 협의합니다.')
            self.assertEqual((unknown,warnings),(1,2))
        protected = list(references(name[:-1]+'\n'+name, mapping))
        self.assertEqual(len(protected),1)
        self.assertFalse(protected[0].resolved)
        nested = '⟦'+name+'⟧'
        self.assertEqual(restored(nested,mapping,'ko')[0],nested)

    def test_only_same_code_bare_or_square_forms_can_be_confirmed(self):
        for short in ('Organization A', '기관 A', 'Database AA', '키 파일 C'):
            token = short + '·0123456789ab'
            label = '⟦' + token + '⟧'
            mapping = {label:'푸른섬상점'}
            for variant in (token, '['+token+']'):
                text = '안내 🔎 ' + variant + '는 담당입니다.'
                item, = candidates(text,mapping)
                self.assertTrue(item.coded)
                self.assertEqual(text[item.start:item.end],variant)
                self.assertEqual(restored(text,mapping,'ko',short=[item])[0],text)
            for damaged in (token+'x',token+'·',token+'-2',token+'.net',token[:-1],token.upper(),
                            '['+token,token+']',token+'⟧','⟦'+token,'[['+token+']]',
                            '['+token+'](other)', '⟦['+token+']⟧',token.replace('9','0'),
                            'id_'+token, token.replace('·',' ·')):
                with self.subTest(damaged=damaged):
                    self.assertFalse(list(candidates(damaged,mapping)))
                    self.assertEqual(restored(damaged,mapping,'ko')[0],damaged)

    def test_group_review_paging_toggle_reset_and_explicit_apply(self):
        for language, short in (('ko','기관 A'), ('en','Organization A')):
            label = '⟦'+short+'·0123456789ab⟧'
            copy = SimpleNamespace(code='0123456789ab', mapping={label:'푸른섬상점'})
            for variant in (short,label[1:-1],'['+label[1:-1]+']'):
                text = '\n'.join(f'{i} 🟢 {variant}' for i in range(60))
                matches = tuple(candidates(text, copy.mapping))
                self.assertEqual(len(matches),60)
                actions = iter(['skip','skip','skip','reset','skip','later','skip','earlier','applyAll'])
                seen = []
                def choose(page):
                    self.assertEqual(page['mode'],'batch')
                    self.assertIn('푸른섬상점',page['title'])
                    seen.append(page['text'].splitlines()[1].split(' ',1)[0])
                    button = next(actions)
                    if button == 'applyAll':
                        self.assertIn('58',dict(page['actions'])[button])
                    # An emoji makes the first row one UTF-16 unit longer.
                    start = units(page['text'].split('\n')[0]) + 1
                    return response(page,base.answer(button,start,start+1))
                with patch('colvia.ui_language.ui_language',return_value=language):
                    actual = confirm(choose,frame,copy,text,matches)
                # The page at the 'later' action still displays the excluded second row.
                yes, no = ('[적용]', '[제외]') if language == 'ko' else ('[Include]', '[Skip]')
                self.assertEqual(seen, [yes,no,yes,no,yes,no,yes,no,no])
                expected = '\n'.join(f'{i} 🟢 {variant if i in (1,41) else label}' for i in range(60))
                self.assertEqual(actual,expected)

    def test_group_decline_and_foreign_codes_require_individual_decisions(self):
        tag = '⟦기관 A·0123456789ab⟧'
        copy = SimpleNamespace(code='0123456789ab', mapping={tag:'푸른섬상점'})
        text = '기관 A / 기관 A'
        for action in ('cancel','back'):
            def decline(page):
                self.assertEqual(page['mode'],'batch')
                return response(page, base.answer(action))
            self.assertEqual(confirm(decline,frame,copy,text,tuple(candidates(text,copy.mapping))),text)
        for unknown in (tag.replace('a','b'),tag[:-1],tag.replace('A','B'), 'Tag·aaaaaaaaaaaa'):
            mixed = text + ' / ' + unknown
            order = iter(('skipHere','restoreHere'))
            def choose(page):
                self.assertEqual(page['mode'],'restoreCandidate')
                self.assertNotIn('applyAll',dict(page['actions']))
                return response(page, base.answer(next(order)))
            matches = tuple(candidates(mixed,copy.mapping))
            self.assertEqual(confirm(choose,frame,copy,mixed,matches),'기관 A / '+tag+' / '+unknown)

    def test_distinct_labels_use_independent_confirmations(self):
        a = '⟦기관 A·0123456789ab⟧'
        b = '⟦기관 B·0123456789ab⟧'
        copy = SimpleNamespace(code='0123456789ab',mapping={a:'푸른섬상점',b:'은빛나루'})
        text = '기관 A / 기관 B / 기관 A / 기관 B / '+a[1:-1]
        matches = tuple(candidates(text,copy.mapping))
        steps = iter(['applyAll','back','skipHere'])
        def choose(page):
            return response(page,base.answer(next(steps)))
        result = confirm(choose,frame,copy,text,matches)
        self.assertEqual(result,a+' / 기관 B / '+a+' / 기관 B / '+a[1:-1])

    def test_particle_offsets_across_utf16_and_code(self):
        label = '⟦기관 A·123456789abc⟧'
        for value, before, after in (('푸른섬상점','로','으로'), ('가로','으로','로'), ('물결','으로','로')):
            reply = f'✅ {label}{before} 이동. mail@example.invalid\n' + chr(96) + label + '는' + chr(96)
            body, marks, unknown, total = restored(reply,{label:value},'ko')
            self.assertTrue(body.startswith(f'✅ {value}{after} 이동. '))
            self.assertTrue(body.endswith(value+'는'+chr(96)))
            self.assertEqual((unknown,total),(0,1))
            left,right,kind = marks[-1]
            self.assertEqual(kind,'warning')
            self.assertEqual(body.encode('utf-16-le')[left*2:right*2].decode('utf-16-le'),'mail@example.invalid')


@unittest.skipUnless(os.name == 'posix', 'Isolated project')
class ReplyFlow(unittest.TestCase):
    def setUp(self):
        self.case = base.LocalTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.path, self.store = self.case.path, self.case.store

    def flow(self, actions, **selection):
        frames = []
        queue = iter(actions)
        def send(page):
            frames.append(page)
            action, *values = next(queue)
            self.assertIn(action,dict(page['actions']))
            value = values[0] if values else ''
            if callable(value):
                value = value(page)
            return response(page,base.answer(action,value=value))
        status = session(self.store,send,**selection)
        self.assertIsNone(next(queue,None))
        self.assertNotIn('write', [page['mode'] for page in frames])
        return frames, status

    def test_recent_copy_explains_restoration_even_if_the_original_has_changed(self):
        copy = self.case.create()
        for changed in (False, True):
            if changed:
                self.path.write_text("Different source")
            for lang, instruction, warning in (
                    ("ko", "이 사본을 열면 답변에서 이름을 복원할 수 있어요.", "원본이 바뀌었거나"),
                    ("en", "Open this copy to restore names in a reply.", "Source changed or unavailable.")):
                with self.subTest(lang=lang, changed=changed), patch("colvia.ui_language.ui_language",return_value=lang):
                    frames, _ = self.flow([("openCopy",), ("cancel",)], recent=True)
                    recent, approved = frames
                    self.assertEqual(recent["mode"], "recent")
                    self.assertIn(copy.code, recent["hint"])
                    self.assertIn(instruction, recent["hint"])
                    self.assertEqual(warning in recent["hint"], changed)
                    self.assertIn("pasteResult", dict(approved["actions"]))
                    self.assertEqual("copy" in dict(approved["actions"]), not changed)

    def test_local_reply_after_moving_source_and_not_overwriting_it(self):
        copy = self.case.create()
        label, = copy.mapping
        self.path.rename(self.path.with_name('new-source.txt'))
        with self.assertRaises(RecordError):
            self.store.load(copy.commitment)
        with self.assertRaises(RecordError):
            save(self.store,copy,self.path,'reply',restored=True)
        self.assertFalse(self.path.exists())
        out = self.path.with_name('saved-reply.md')
        frames, status = self.flow([('openCopy',),('pasteResult',),('paste',label+'는 담당입니다.'),
                                    ('save',str(out)),('cancel',)],recent=True)
        for page in frames[:2]:
            self.assertIn('원본',page['hint'])
        self.assertEqual(set(dict(frames[1]['actions'])),{'pasteResult','recent','cancel'})
        self.assertEqual(status,{'copy_id':copy.commitment,'status':'restored'})
        self.assertEqual(out.read_text(), '고수현은 담당입니다.')
        self.assertNotIn('고수현',str(status))

    def test_edit_during_paste_only_confirm_one_short_form(self):
        copy = self.case.create()
        label, = copy.mapping
        short = label[1:label.index('·')]
        def paste(_):
            self.path.write_text('담당자: 다른사람')
            return f'{short}는 {short}와 회의. {label[:-1]}'
        frames,_ = self.flow([('pasteResult',),('paste',paste),('checkShort',),('restoreHere',),
                            ('skipHere',),('back',),('cancel',),('cancel',)],commitment=copy.commitment)
        self.assertEqual(frames[3]['mode'],'restoreCandidate')
        self.assertIn('원본',frames[2]['hint'])
        self.assertNotIn('고수현',frames[2]['text'])
        self.assertEqual(frames[5]['text'],f'고수현은 {short}와 회의. {label[:-1]}')
        self.assertIn('unknown',dict(frames[5]['actions']))
        self.assertEqual(frames[6]['text'],frames[2]['text'])
        self.assertNotIn('다른사람',str(frames))

    def test_source_changed_at_question_preview_keeps_input(self):
        copy = self.case.create()
        def changed(_):
            self.path.write_text('changed')
            return ''
        for point in ('paste','copyNow'):
            self.path.write_text('담당자: 고수현\n연락처: mail@example.invalid\n설명은 유지한다.')
            steps = [('question',), ('paste','질문'), ('copyNow',changed)]
            if point=='paste':
                steps = [('question',), ('paste',lambda p: changed(p)+'질문')]
            frames,_=self.flow([*steps,('cancel',),('cancel',)],commitment=copy.commitment)
            self.assertEqual((frames[-2]['mode'],frames[-2]['text']),('paste','질문'))
            self.assertIn('원본',frames[-2]['hint'])
            self.assertNotIn('question',dict(frames[-1]['actions']))

    def test_notice_if_the_original_changes_at_the_save_dialog(self):
        copy = self.case.create()
        path = self.path.with_name('latest-reply.md')
        def edit_source(_):
            self.path.write_text('Updated')
            return str(path)
        frames,_ = self.flow([('pasteResult',),('paste',next(iter(copy.mapping))),
                              ('save',edit_source),('cancel',)],commitment=copy.commitment)
        self.assertIn('원본',frames[-1]['hint'])
        self.assertEqual(path.read_text(),'고수현')

    def test_bracketed_confirmation_and_save_names_preserve_original_input(self):
        copy = self.case.create()
        label, = copy.mapping
        for variant in (label[1:-1],'['+label[1:-1]+']'):
            steps = [('pasteResult',),('paste',variant),('checkShort',),('restoreHere',),
                     ('back',),('cancel',),('cancel',)]
            frames,_ = self.flow(steps,commitment=copy.commitment)
            self.assertEqual(frames[0]['saveName'],'colvia-copy-'+copy.code[:6]+'.txt')
            self.assertEqual(frames[2]['saveName'],'colvia-reply-'+copy.code[:6]+'.md')
            self.assertNotIn('unknown',dict(frames[2]['actions']))
            self.assertEqual(frames[2]['text'],variant)
            self.assertEqual(frames[3]['mode'],'restoreCandidate')
            self.assertEqual(frames[4]['text'],'고수현')
            self.assertEqual(frames[5]['text'],variant)

    def test_extraction_drift_keeps_paste_and_never_prepares_a_question(self):
        from colvia.platforms.pptx_pseudonym_driver import PptxDriver, ReviewLimit
        copy = self.case.create()
        label, = copy.mapping
        for effect in (lambda: ('different text',), ReviewLimit()):
            with patch.object(PptxDriver,'_extract_source',side_effect=effect):
                steps = [('question',),('paste','mail@example.invalid'),('cancel',),
                         ('pasteResult',),('paste',label),('back',),('cancel',),('cancel',)]
                frames,_ = self.flow(steps,commitment=copy.commitment)
                self.assertEqual([p['mode'] for p in frames],
                                 ['approved','paste','paste','approved','paste','restored','paste','approved'])
                self.assertEqual(frames[2]['text'],'mail@example.invalid')
                self.assertIn('읽는 방식',frames[2]['hint'])
                self.assertIn('읽는 방식',frames[5]['hint'])
                self.assertEqual(frames[5]['text'],'고수현')
                self.assertEqual(frames[6]['text'],label)

    def test_repeated_review_reuses_extraction_but_rechecks_source_and_grant(self):
        from colvia.platforms.pptx_pseudonym_driver import PptxDriver
        copy = self.case.create()
        label, = copy.mapping
        short = label[1:label.index('·')]
        original = PptxDriver._extract_source
        def move(_):
            self.path.rename(self.path.with_name('moved.txt'))
            return ''
        steps = [('pasteResult',),('paste',short),('checkShort',),('skipHere',),
                 ('checkShort',),('restoreHere',move),('back',),('cancel',),('cancel',)]
        with patch.object(PptxDriver,'_extract_source',autospec=True,side_effect=original) as extract:
            frames,_ = self.flow(steps,commitment=copy.commitment)
        self.assertEqual(extract.call_count,1)
        self.assertEqual(frames[4]['text'],short)
        self.assertEqual(frames[6]['text'],'고수현')
        self.assertIn('원본',frames[6]['hint'])
        def tamper(_):
            (copy.root/'names.json').write_text('{}')
            return ''
        with self.assertRaises(RecordError):
            self.flow([('pasteResult',),('paste',short),('checkShort',),
                       ('restoreHere',tamper)],commitment=copy.commitment)

    def test_extraction_drift_cannot_relax_saved_proof(self):
        copy = self.case.create()
        (copy.root/'chat-mask-positions.json').write_text('{}')
        with self.assertRaises(RecordError):
            self.store.filters(copy,local=True)

    def test_damaged_search_record_warns_without_recommending_a_rename(self):
        copy = self.case.create()
        damaged = self.case.f.home.root/'knowledge-invalid.json'
        damaged.write_text('not-json')
        target = self.path.with_name('not-saved.txt')
        frames,_ = self.flow([('reviewSave',),('save',str(target)),('cancel',)],commitment=copy.commitment)
        self.assertEqual([item['mode'] for item in frames],['approved','confirmSave','approved'])
        self.assertEqual(frames[1]['saveName'],'colvia-copy-'+copy.code[:6]+'.txt')
        self.assertEqual(frames[1]['text'],copy.text)
        self.assertIn('검색 자료',frames[-1]['hint'])
        self.assertFalse(target.exists())

    def test_damaged_grant_is_not_treated_as_a_source_change(self):
        intact = self.case.create()
        other = self.case.create()
        self.path.unlink()
        (other.root/'grant.json').write_text('{}')
        with self.assertRaises(RecordError):
            self.store.load(other.commitment,local=True)
        self.assertEqual([row[1] for row in self.store.recent()],[intact.commitment])
        (intact.root/'names.json').write_text('{}')
        with self.assertRaises(RecordError):
            self.store.load(intact.commitment,local=True)
        frames,status = self.flow([('back',)],recent=True)
        self.assertEqual((frames[0]['mode'],status),('done',{'status':'closed'}))

    def test_keep_an_ordinary_term_does_not_allow_a_new_secret(self):
        for language, source in [('ko','담당자: 고수현'),('en','Contact person: Julia Green')]:
            self.path.write_text(source)
            doc = Document.extract(self.path.read_bytes(),'.txt',language)
            self.assertTrue(doc.mapping)
            start, end, edit = next(span for span in doc.spans if span[2].reversible)
            name = doc.original[edit.start:edit.end]
            doc.change('keep', units(doc.text[:start]),units(doc.text[:end]),False)
            copy = self.store.approve(self.path,self.path.read_bytes(),doc)
            hidden, kept = self.store.filters(copy)
            self.assertEqual(kept, (name,))
            self.assertNotIn(name,prepare_question(source,{},language))
            self.assertIn(name,prepare_question(source,{},language,hidden=hidden,kept=kept))
            self.assertNotIn('mail@example.invalid',prepare_question('mail@example.invalid',{},language,kept=('mail@example.invalid',)))
            self.assertNotIn(name,prepare_question(source,{},language,hidden=(name,),kept=kept))
