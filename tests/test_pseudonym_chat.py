"""Synthetic ordinary-chat copy journey. No clipboard, model or account access."""

from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from colvia import cli
from colvia.adapters.git import read_file
from colvia.codec import RecordError
from colvia.knowledge_protection import ProtectedSources
from colvia.pseudonym_chat import prepare_question, restored, review, session
from colvia.pseudonym_chat_store import APPROVED, ChatStore
from colvia.pseudonym_chat_window import response
from colvia.pseudonym_document import Document, indices, units
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.platforms.windows_pseudonym_work import validate_grant_record
from colvia.ui_language import ui_scope
from colvia.updates.purge_inventory import _private_project_data
import test_foundation_managed_entry as fixture


def answer(action, start=0, end=0, *, every=False, value=''):
    return dict(action=action, start=start, end=end, all=every, text=value)


class ReviewTests(unittest.TestCase):
    def test_next_mark_skips_heading_and_includes_caret_at_first_mark(self):
        doc = Document('# 안내\n수신: sample@example.invalid\n# 요청\n대상: user@example.invalid', 'ko')
        marks = [(a, b) for a, b, kind in doc.marks if kind != 'heading']
        self.assertEqual(2, len(marks))
        self.assertGreater(len(doc.marks), len(marks))
        choices = iter([None, marks[0], marks[1], marks[0]])
        def send(frame):
            current = next(choices)
            if current is None:
                return response(frame, answer('next', marks[0][0], marks[0][0]))
            self.assertEqual(list(current), frame['focus'])
            action = 'cancel' if getattr(send, 'steps', 0) == 2 else 'next'
            send.steps = getattr(send, 'steps', 0) + 1
            return response(frame, answer(action, *current))
        self.assertFalse(review(doc, send))
        self.assertEqual(3, send.steps)

    def test_same_thirty_except_two_and_undo(self):
        text = '🌊\n' + '\n'.join(f'{i}. shared item' for i in range(30))
        d = Document(text, 'en')
        initial = units(text[:text.index('shared')])
        d.change('alias', initial, initial + 6, True)
        self.assertEqual(30,len(d.spans))
        self.assertEqual(1,len(d.mapping))
        for i in (21, 3):
            start,end,_ = d.spans[i]
            a,b = units(d.text[:start]),units(d.text[:end])
            d.change('keep',a,b,False)
            self.assertEqual(d.text[slice(*indices(d.text,*d.focus))], 'shared')
        self.assertEqual([3,21], [i for i,s in enumerate(d.text.splitlines()[1:]) if 'shared' in s])
        self.assertEqual(len(d.spans),28)
        d.undo()
        self.assertEqual(len(d.spans),29)
        self.assertEqual(d.focus,[a,b])
        d.undo()
        d.undo()
        self.assertEqual((text,{}),(d.text,d.mapping))

    def test_batch_preview_does_not_change_copy_before_confirmation(self):
        body = '\n'.join(f'Example {n}. Shared term' for n in range(50)) + '\nredact@example.invalid'
        doc = Document(body,'en')
        initial = doc.text
        a = units(initial[:initial.index('Shared')])
        actions = iter(('alias','later','earlier','back','alias','applyAll','approve'))
        def send(f):
            action = next(actions)
            if action == 'alias':
                self.assertEqual(initial, doc.text)
                return response(f, answer(action,a,a+6,every=True))
            if f['mode'] == 'batch':
                self.assertNotIn('redact@example.invalid',f['text'])
                self.assertEqual(initial,doc.text)
                self.assertEqual('Example 49.' in f['text'], action=='earlier')
            return response(f, answer(action))
        self.assertTrue(review(doc,send))
        self.assertEqual(1,len(doc.history))
        self.assertNotIn('Shared',doc.text)
        self.assertNotIn('▸',doc.text)
        doc.undo()
        self.assertEqual(initial,doc.text)

    def test_disjoint_and_utf16_safe(self):
        with self.assertRaises(RecordError):
            indices('🌊',0,1)
        d=Document('🌊 test@example.invalid outside','en')
        a,b,_ = d.spans[0]
        with self.assertRaises(RecordError):
            d.change('alias',units(d.text[:a]),units(d.text[:b]),False)
        with self.assertRaises(RecordError):
            d.change('keep',0,units(d.text),False)
        self.assertNotIn('@',d.text)
        self.assertFalse(d.mapping)

    def test_unknown_copy_and_ordinary_technical_words(self):
        first=Document('담당자: 신예린', 'ko')
        second=Document('담당자: 고수현', 'ko')
        a,=first.mapping
        b,=second.mapping
        self.assertNotEqual(a,b)
        text=f'{b} · {a} · 시스템 API · ⟦사람 Z⟧'
        body,marks,unknown,flagged=restored(text,first.mapping,'ko')
        self.assertEqual(body,f'{b} · 신예린 · 시스템 API · ⟦사람 Z⟧')
        self.assertEqual((unknown,flagged), (2,2))
        self.assertEqual([body[slice(*indices(body,i,j))] for i,j,_ in marks], [b,'⟦사람 Z⟧'])
        self.assertNotIn('고수현',body)
        self.assertNotIn('신예린',restored(a,second.mapping,'ko')[0])

    def test_reply_marker_must_not_suppress_a_larger_warning(self):
        code = '⟦이름 A·bbbbbbbbbbbb⟧'
        for phrase in (f'비밀번호: "{code} SampleOnly98"', f'비밀번호: "SampleOnly98 {code}"'):
            body, marks, unknown, count = restored(phrase, {code: '테스트'}, 'ko')
            self.assertEqual(unknown, 0)
            self.assertGreater(count, 0)
            warned = ''.join(body[slice(*indices(body,i,j))] for i,j,kind in marks if kind=='warning')
            self.assertIn('SampleOnly98', warned)
            self.assertNotIn('테스트', warned)

    def test_question_masks_new_contacts_and_keeps_approved_alias(self):
        d=Document('담당자: 신예린', 'ko')
        a,=d.mapping
        text=prepare_question('신예린은 team@example.invalid 담당인가요?', d.mapping,'ko')
        self.assertIn(a,text)
        self.assertNotIn('@',text)
        self.assertNotIn('신예린',text)
        self.assertIn('〔가림〕',text)

    def test_protected_short_name_boundary(self):
        d=PptxDriver(b'HR',{'Person A':'HR'},lambda:None,source_type='.txt')
        self.assertTrue(d.safe_for_result('Chrome and HTTP'))
        self.assertFalse(d.safe_for_result('HR'))
        self.assertFalse(d.safe_for_result('HR은 내부 부서입니다.'))
        self.assertFalse(d.safe_for_result('source.pptx'))

    def test_same_spelling_with_a_different_role(self):
        names={'⟦기관 A⟧':'HR','⟦기관 B⟧':'hr','⟦이름 A⟧':'이름','⟦스키마 A⟧':'SampleKey112'}
        question='HR hr Hr ⟦이름 A⟧'
        self.assertEqual(prepare_question(question,names,'ko'),'⟦기관 A⟧ ⟦기관 B⟧ 〔가림〕 ⟦이름 A⟧')
        self.assertEqual(prepare_question('비밀번호: SampleKey112',names,'ko'), '비밀번호: 〔가림〕')

    def test_untrusted_window_reply(self):
        f=dict(mode='review', actions=[['approve','approve']])
        for r in (answer('paste'),answer('approve',value='private'),answer('approve', True),{}):
            with self.assertRaises(RecordError):
                response(f,r)


@unittest.skipUnless(os.name=='posix','POSIX fixture')
class LocalTests(unittest.TestCase):
    def setUp(self):
        f=self.f=fixture.ManagedEntryTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        self.enterContext(ui_scope(f.entry.home))
        self.enterContext(patch('colvia.ui_language.ui_language',return_value='ko'))
        self.store=ChatStore(f.entry,f.root)
        self.path=f.base/'synthetic.txt'
        self.path.write_text('담당자: 고수현\n연락처: mail@example.invalid\n설명은 유지한다.')
        self.choose=lambda *a,**kw:[str(self.path),{},True]

    def create(self):
        source=self.store.select(self.path)
        return self.store.approve(self.path,source,Document.extract(source,'.txt','ko'))

    def test_project_original_reopens_the_picker_without_reading_or_approving(self):
        inside = self.f.root / 'sample.txt'
        inside.write_text('local example')
        for replacement in (None, self.choose()):
            choices = iter(([str(inside), {}, True], replacement))
            prompts = []
            def choose(work, hint, prior, *, source_only, picker_hint):
                self.assertTrue(source_only and picker_hint)
                prompts.append(hint)
                return next(choices)
            with patch('colvia.pseudonym_chat_store.read_file', wraps=read_file) as read:
                out = session(self.store, lambda f: answer('cancel'), select=choose)
                self.assertEqual([call.args[0] for call in read.call_args_list], [self.path] if replacement else [])
            self.assertEqual(out, {'status':'closed'})
            self.assertEqual(len(prompts), 2)
            self.assertIn('다시 선택', prompts[-1])
            self.assertNotIn(inside.name, prompts[-1])

    def test_approve_reopen_copy_restore_private(self):
        modes=[]
        actions=iter(('approve','copy','copyNow','copied','pasteResult','paste','save','cancel'))
        captured=[]
        def send(f):
            modes.append(f['mode'])
            a=next(actions)
            if a=='copyNow':
                self.assertNotIn('고수현',f['text'])
                self.assertNotIn('@',f['text'])
                captured.append(f['text'])
            if a=='save':
                self.assertIn('고수현',f['text'])
                self.assertNotIn('@',f['text'])
            value = captured[0] if a=='paste' else str(self.f.base/'editable.md') if a=='save' else ''
            return response(f, answer(a, value=value))
        with patch('colvia.pseudonym_chat.window',return_value=nullcontext(send)), \
                patch('colvia.pseudonym_chat.choose_source',side_effect=self.choose),redirect_stdout(StringIO()) as stdout:
            code=cli.main(['--root',str(self.f.root),'--json','pseudonym','review'], entry=self.f.entry)
        self.assertEqual(code,0,stdout.getvalue())
        out=json.loads(stdout.getvalue())
        self.assertEqual(set(out),{'copy_id','status'})
        self.assertEqual(out['status'],'restored')
        with patch.object(Document,'extract',side_effect=AssertionError):
            copy=self.store.load(out['copy_id'])
        self.assertEqual((copy.root/APPROVED).read_bytes(),captured[0].encode())
        self.assertEqual(modes,['review','approved','clipboard','write','approved','paste','restored','location'])
        self.assertEqual((self.f.base/'editable.md').read_bytes(), next(copy.root.glob('v4-*.md')).read_bytes())
        result,=copy.root.glob('v4-*.md')
        self.assertIn('고수현',result.read_text())
        self.assertNotIn('@',result.read_text())
        protected=ProtectedSources(self.f.home.root,self.f.home.files)
        for p in (self.path,copy.root/'names.json',result):
            with self.assertRaisesRegex(RecordError,'knowledge-protected-path'):
                protected.check_contents(self.f.root/'moved.txt',p.read_bytes())
        with self.assertRaises(RecordError):
            validate_grant_record((copy.root/'grant.json').read_bytes())
        def claim(path,digest=None):
            if digest:
                self.assertEqual(sha256(path.read_bytes()).hexdigest(),digest)
            return {'kind':'directory' if path.is_dir() else 'file'}
        _private_project_data(self.f.home,self.f.authority,self.f.locator.project,claim)

    def test_main_copy_followup_appears_once_after_verified_clipboard_write(self):
        self.path.write_text('Do not share externally.\nContact: mail@example.invalid')
        cases = (
            ('ko', '채팅에 붙여 넣고 질문을 적어 보내세요.', '사본을 만든 폴더의 에이전트',
             '외부 공유 제한', '다른 기기와 동기화', '복사한 글을 확인하지 못했습니다.'),
            ('en', 'add your question and send it.', 'the agent in the folder where you made the copy',
             'This document restricts external sharing', 'may sync with other devices',
             'Could not verify the copied text.'),
        )
        steps = (
            ('review', 'approve'), ('approved', 'copy'), ('clipboard', 'copyNow'),
            ('write', 'different'), ('clipboard', 'cancel'), ('approved', 'copy'),
            ('clipboard', 'copyNow'), ('write', 'copied'), ('approved', 'recent'),
            ('recent', 'back'), ('approved', 'cancel'),
        )
        for language, question, reopen, warning, sync, retry in cases:
            with self.subTest(language=language):
                pages = []

                def send(page):
                    mode, action = steps[len(pages)]
                    self.assertEqual(page['mode'], mode)
                    pages.append(page)
                    return response(page, answer(action))

                with patch('colvia.ui_language.ui_language', return_value=language), patch(
                    'colvia.pseudonym_chat.ui_language', return_value=language
                ):
                    result = session(self.store, send, select=self.choose)

                self.assertEqual(result['status'], 'copied')
                self.assertEqual(len(pages), len(steps))
                self.assertEqual([i for i, page in enumerate(pages) if reopen in page['hint']], [8])
                success = pages[8]
                self.assertIn(dict(success['actions'])['pasteResult'], success['hint'])
                self.assertIn(question, success['hint'].splitlines()[0])
                self.assertIn(warning, success['hint'])
                for i in (2, 4, 6):
                    self.assertTrue(pages[i]['hint'].startswith(warning))
                self.assertIn(sync, pages[2]['status'])
                self.assertIn(retry, pages[4]['status'])

    def test_unknown_list_is_local_and_separate_from_saved_body(self):
        c = self.create()
        s = next(iter(c.mapping))
        phrase = f'{s}\n다른 사본 ⟦이름 A·other⟧, ⟦이름 Z⟧'
        actions = iter(('pasteResult','paste','unknown','back','save','cancel'))
        def send(f):
            a = next(actions)
            if a == 'back':
                self.assertEqual(f['text'].count('답변 2행'), 2)
                self.assertIn('⟦이름 Z⟧', f['text'])
                self.assertNotIn('고수현', f['text'])
            value = phrase if a=='paste' else str(self.f.base/'editable.md') if a=='save' else ''
            return response(f, answer(a,value=value))
        out = session(self.store, send, commitment=c.commitment)
        self.assertEqual(out, {'status':'restored', 'copy_id':c.commitment})
        saved, = c.root.glob('v4-*.md')
        self.assertEqual(saved.read_text(), phrase.replace(s, '고수현'))

    def test_cancel_does_not_publish_or_copy(self):
        self.assertEqual(session(self.store,lambda f:answer('cancel'), select=self.choose),{'status':'closed'})
        self.assertFalse((self.f.authority.root/'pseudonym-work').exists())

    def test_original_changed_during_review(self):
        def change(f):
            self.path.write_text('Other text')
            return answer('approve')
        with self.assertRaisesRegex(RecordError,'source-changed'):
            session(self.store,change,select=self.choose)

    def test_wrong_project_and_changed_copy_refused(self):
        c=self.create()
        with self.assertRaises((RecordError, FileNotFoundError)):
            ChatStore(self.f.entry,self.f.base).load(c.commitment)
        (c.root/APPROVED).write_text('Other text')
        with self.assertRaises(RecordError):
            self.store.load(c.commitment)

    def test_revalidate_before_copy(self):
        c=self.create()
        steps = []
        def send(f):
            steps.append(f['mode'])
            if len(steps)==1:
                self.path.write_text('New version')
                return answer('copy')
            self.assertNotIn('copy', dict(f['actions']))
            self.assertIn('pasteResult', dict(f['actions']))
            return answer('cancel')
        session(self.store,send,commitment=c.commitment)
        self.assertEqual(steps, ['approved', 'approved'])
        with self.assertRaisesRegex(RecordError, 'source-changed'):
            self.store.load(c.commitment)

    def test_cannot_change_original_at_confirmation(self):
        c=self.create()
        steps=[]
        def send(f):
            steps.append(f['mode'])
            if f['mode']=='approved':
                return answer('copy' if len(steps)==1 else 'cancel')
            self.assertEqual('clipboard',f['mode'])
            self.path.write_text('New version')
            return answer('copyNow')
        session(self.store,send,commitment=c.commitment)
        self.assertEqual(steps, ['approved', 'clipboard', 'approved'])
        self.assertNotIn('write',steps)
        with self.assertRaisesRegex(RecordError, 'source-changed'):
            self.store.load(c.commitment)

    def test_hidden_literals_are_not_saved_or_repeated(self):
        self.path.write_text('비밀번호: ExampleA9X\nUID 999001\nreleaseName')
        src=self.path.read_bytes()
        d=Document.extract(src,'.txt','ko')
        d.change('mask',units(d.text[:-11]), units(d.text),False)
        c=self.store.approve(self.path,src,d)
        hidden=self.store.masked_values(c)
        self.assertEqual(set(hidden),{'ExampleA9X','999001','releaseName'})
        for f in c.root.iterdir():
            self.assertTrue(all(s.encode() not in f.read_bytes() for s in hidden))
        for s in hidden:
            self.assertNotIn(s,prepare_question(s+' 확인',c.mapping,'ko',hidden=hidden))
            self.assertEqual(restored(s,c.mapping,'ko',hidden=hidden)[3],1)

    def test_result_file_must_still_match_when_saving(self):
        c=self.create()
        path=self.f.base/'answer.md'
        path.write_text(c.text)
        sequence=iter(('pasteResult','file','save'))
        def send(f):
            a=next(sequence)
            if a=='save':
                path.write_text('Changed response')
            return answer(a, value=str(path) if a=='file' else str(self.f.base/'answer-copy.md') if a=='save' else '')
        with self.assertRaises(RecordError):
            session(self.store,send,commitment=c.commitment)
        self.assertFalse(list(c.root.glob('v4-*.md')))
