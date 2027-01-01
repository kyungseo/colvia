"""Synthetic ordinary-chat copy journey. No clipboard, model or account access."""

from contextlib import nullcontext, redirect_stdout
from dataclasses import replace
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import unittest
from unicodedata import normalize
from unittest.mock import Mock, patch

from colvia import cli
from colvia.adapters.git import read_file
from colvia.codec import RecordError
from colvia.knowledge_protection import ProtectedSources
from colvia.pseudonym_chat import prepare_question, restored, review, session, use
from colvia.pseudonym_chat_store import APPROVED, Approved, ChatStore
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


class AttachedParticleTests(unittest.TestCase):
    def test_known_name_uses_the_same_label_without_consuming_the_ending(self):
        for language in ("ko", "en"):
            for name in ("솔모람", "Ann"):
                for tail in ("에게도", "님에게도", "님께서는", "님과", "한테서만", "에게서부터", "에겐"):
                    with self.subTest(language=language, name=name, tail=tail):
                        source = f"담당자: {name}\n{name}{tail} 전달했습니다."
                        doc = Document(source, language)
                        label, = doc.mapping
                        self.assertEqual(doc.mapping[label], name)
                        self.assertEqual(doc.text, source.replace(name, label))
                        question = f"{name}{tail} 알렸나요?"
                        prepared = prepare_question(question, doc.mapping, language)
                        self.assertEqual(prepared, question.replace(name, label))
                        body, _, unknown, warnings = restored(prepared, doc.mapping, language)
                        self.assertEqual((body, unknown, warnings), (question, 0, 0))

    def test_unmapped_names_do_not_create_new_labels_in_a_question(self):
        text = "담당 솔모람. 솔모람님에게도 전달"
        self.assertEqual(prepare_question(text, {}, "ko"), text.replace("솔모람", "〔가림〕"))
        self.assertEqual(prepare_question(text, {}, "ko", kept=("솔모람",)), text)
        label = "⟦사람 A·aaaaaaaaaaaa⟧"
        for name in ("José", "Jose\u0301"):
            phrase = f"{name}에게도 전달"
            self.assertEqual(prepare_question(phrase, {label: name}, "ko"), f"{label}에게도 전달")
            self.assertEqual(restored(phrase, {label: name}, "ko")[3], 1)

    def test_warn_only_for_the_returned_original(self):
        doc = Document("담당 솔모람. 솔모람에게도 결과를 보냈습니다.", "ko")
        label, = doc.mapping
        self.assertEqual(doc.text.count(label), 2)
        source = f"🌿 {label}에게도 전달. 솔모람님에게도 전달."
        body, marks, unknown, warnings = restored(source, doc.mapping, "ko")
        self.assertEqual((unknown, warnings), (0, 1))
        self.assertEqual(body, source.replace(label, "솔모람"))
        start = body.rindex("솔모람")
        self.assertEqual([[units(body[:start]), units(body[:start+3]), "warning"]], marks)

    def test_repeated_name_review_and_explicit_keeps(self):
        from colvia.pseudonym_review_checks import ReviewChecks

        source = "솔모람 솔모람님에게도 솔모람에게도"
        doc = Document(source, "ko")
        doc.change("alias", 0, 3, False)
        self.assertEqual(ReviewChecks(doc).pending, {(4, 7): "repeat", (12, 15): "repeat"})
        self.assertEqual(doc.quick_alias_ranges(*doc.focus), ((4, 7), (12, 15)))
        start = units(doc.text[:doc.text.index("솔모람")])
        doc.change("keep", start, start+3, False)
        self.assertEqual(ReviewChecks(doc).pending, {(12, 15): "repeat"})
        self.assertEqual(doc.kept, {(4, 7)})
        start = units(doc.text[:doc.text.rindex("솔모람")])
        doc.change("alias", start, start+3, True)
        self.assertEqual(doc.text.count("솔모람"), 1)
        self.assertIn("솔모람님에게도", doc.text)
        self.assertEqual(doc.kept, {(4, 7)})
        doc.undo()
        self.assertEqual(ReviewChecks(doc).pending, {(12, 15): "repeat"})

    def test_bilingual_clues_keep_the_original_spans(self):
        from colvia.pseudonym_name_clues import english_name_clues
        from colvia.pseudonym_review_checks import ReviewChecks

        text = "Pavo Fernmoon, Recording Coordinator, opened the meeting.\nPavo Fernmoon님에게도 전달"
        pending = ReviewChecks(Document(text, "en")).pending
        self.assertEqual(pending, {(0, 13): "possible-name", (58, 71): "possible-name"})
        # The shared Work discovery call has its own default projection.
        self.assertEqual(list(english_name_clues(text)), [(0, 13, "person")])

    def test_longer_words_compounds_and_plain_numbers_do_not_become_names(self):
        doc = Document("담당 솔모람. 새솔모람님에게도 솔모람별에게도 솔모람의원 솔모람에게도착", "ko")
        self.assertEqual(len(doc.edits), 1)
        plain = "새솔모람님에게도 솔모람별에게도 솔모람의원 솔모람에게도착"
        self.assertEqual(prepare_question(plain, doc.mapping, "ko"), plain)
        self.assertEqual(restored(plain, doc.mapping, "ko")[3], 0)
        for value, control in (("Ann", "Jo-Ann님에게도 Ann-Marie에게도 Annette에게도"), ("1357", "1357까지도")):
            with self.subTest(value=value):
                mapping = {"⟦이름 A·aaaaaaaaaaaa⟧": value}
                self.assertEqual(prepare_question(control, mapping, "ko"), control)
                # Both compound names stay intact, with a location to review for each.
                self.assertEqual(restored(control, mapping, "ko")[3], 2 if value == "Ann" else 0)

    def test_explicitly_masked_short_names_do_not_require_a_mapping(self):
        for language in ('ko', 'en'):
            for name in ('은다빈', '단비', 'Ann'):
                doc = Document(f'담당자: {name}', language)
                start, end, _ = doc.spans[0]
                doc.change('mask', units(doc.text[:start]), units(doc.text[:end]), False)
                hidden = doc.masked_values()
                self.assertEqual((doc.mapping, hidden, doc.kept), ({}, (name,), set()))
                for tail in ('에게도', '님께만', '한테서는'):
                    with self.subTest(language=language, name=name, tail=tail):
                        word = name + tail
                        question = prepare_question(word, {}, language, hidden=hidden)
                        self.assertEqual(question, doc.mask + tail)
                        body, marks, unknown, warnings = restored(word, {}, language, hidden=hidden)
                        self.assertEqual((body, unknown, warnings), (word, 0, 1))
                        self.assertEqual(marks, [[0, units(name), 'warning']])
                control = f'{name}매듭 새{name}님께도 {name}님께도착'
                self.assertEqual(prepare_question(control, {}, language, hidden=hidden), control)
                self.assertEqual(restored(control, {}, language, hidden=hidden)[3], 0)

    def test_private_spelling_wins_in_both_field_orders(self):
        from colvia.pseudonym_detection import contains_private, private_pattern

        for name in ('은다빈', '단비', 'Ann'):
            private, person = f'Password: {name}', f'담당자: {name}'
            for a, b in ((private, person), (person, private)):
                text = f'{a}\n{b}\n{name}님께만'
                doc = Document(text, 'ko')
                self.assertEqual(doc.text, text.replace(name, doc.mask))
                self.assertFalse(doc.mapping)
                self.assertTrue(all(d.locked for d in doc.detections.values()))
                self.assertEqual(restored(text, {}, 'ko')[3], 3)
            # The existing protected Work call does not opt into chat boundaries.
            self.assertFalse(contains_private(name + '님께만', private_pattern([name])))
        for number in ('31', '708', '1357'):
            word = number + '까지도'
            self.assertEqual(prepare_question(word, {}, 'ko', hidden=(number,)), word)
            self.assertEqual(restored(word, {}, 'ko', hidden=(number,))[3], 0)

    def test_previous_spelling_and_unrelated_work_are_not_reprojected(self):
        from colvia.pseudonym_detection import detect

        text = "담당 솔모람. 솔모람에게도 전달"
        self.assertEqual([(d.start, d.end) for d in detect(text, kind="txt")], [(3, 6)])
        marker = "⟦사람 A·aaaaaaaaaaaa⟧"
        old = {marker: "솔모람"}
        body = f"담당 {marker}. 솔모람에게도 전달"
        restored_text, marks, _, warnings = restored(body, old, "ko")
        self.assertEqual((restored_text, warnings), (text, 1))
        self.assertEqual(marks, [[8, 11, "warning"]])
        self.assertEqual(old, {marker: "솔모람"})
        self.assertEqual(body, f"담당 {marker}. 솔모람에게도 전달")


class ReopenedNameNoticeTests(unittest.TestCase):
    def confirm(self, copy, language, *, match, draft=None):
        before = copy.text.encode(), dict(copy.mapping)
        store = Mock()
        store.load.return_value = copy
        steps = iter([('approved', 'copy'), ('clipboard', 'cancel'), ('approved', 'reviewSave'),
                      ('confirmSave', 'back'), ('approved', 'cancel')])
        warnings = []
        phrase = '등록한 이름과 같은 표현' if language == 'ko' else 'matches a registered name'

        def send(page):
            mode, action = next(steps)
            self.assertEqual(mode, page['mode'])
            self.assertIn(action, dict(page['actions']))
            self.assertEqual(page['text'].encode(), before[0])
            if mode == 'approved':
                self.assertNotIn(phrase, page['hint'])
            else:
                self.assertIn('copyNow' if mode == 'clipboard' else 'save', dict(page['actions']))
                self.assertEqual(page['hint'].count(phrase), int(match))
                warnings.append(page['hint'])
            return answer(action)

        with patch('colvia.ui_language.language_status', return_value={'language': language}):
            self.assertEqual('approved', use(copy, store, send, draft=draft)['status'])
        self.assertEqual(list(steps), [])
        self.assertEqual(2, len(warnings))
        self.assertEqual(warnings[0], warnings[1])
        self.assertEqual(before, (copy.text.encode(), copy.mapping))
        return warnings[0]

    def test_both_confirmations_only_for_matching_originals(self):
        for language, kind in (('ko', '사람'), ('en', 'Organization')):
            marker = f'⟦{kind} A·abc999ddd123⟧'
            for raw, tail, match in (
                    ('서한솔', '서한솔님에게도 전달합니다.', True),
                    ('서한솔', normalize('NFD', '서한솔에게도'), True),
                    ('Pale Willow', 'PALE WILLOW', True),
                    ('Pale Willow', 'A-Pale Willow and Pale Willows', False),
                    ('서한솔', '서한솔빛', False),
                    ('서한솔', '⟦메모: 서한솔⟧', True),
                    ('서한솔', '⟦미완료\n서한솔', True),
                    ('서한솔', marker, False),
                    (kind, f'⟦{kind} B·000111222aaa⟧', False),
                    (kind, f'⟦미완료 ⟦{kind} B·000111222aaa⟧', False),
                    ('Masked', '〔Masked〕 〔가림〕', False),
                    ('Masked', '〔Masked〕 Masked', True)):
                with self.subTest(language=language, raw=raw, tail=tail):
                    text = 'Do not share externally.\n' + marker + ' ' + tail
                    copy = Approved('id', Path('.'), Path('memo.md'), 'abc999ddd123', text, {marker:raw})
                    hint = self.confirm(copy, language, match=match)
                    self.assertIn('외부에 배포' if language == 'ko' else 'Do not distribute', hint)
                    self.assertNotIn(marker, hint)
                    if raw == '서한솔':
                        self.assertNotIn(raw, hint)

    def test_manual_names_next_to_markup_or_in_filenames(self):
        for language in ('ko', 'en'):
            for name, spelling, match in (('Jo', '_Jo_', True), ('Jo', 'Jo.pdf', True),
                                          ('Jo', 'minutes_Jo_v2.docx', True),
                                          ('푸른들물류', '푸른들물류-제안서.pptx', True),
                                          ('Go', 'We Go.', False), ('보고', '다음 보고.', False)):
                with self.subTest(language=language, spelling=spelling):
                    marker = '⟦Name A·000111222aaa⟧'
                    copy = Approved('id', Path('.'), Path('memo.md'), '000111222aaa',
                                    marker + '\n' + spelling, {marker:name})
                    self.confirm(copy, language, match=match)

    def test_a_warning_does_not_need_to_choose_between_labels(self):
        source = 'Company: Juniper Shop\nCompany: JUNIPER SHOP\nExtra: Juniper SHOP'
        doc = Document(source, 'en', kind='md')
        for left, right, edit in reversed(doc.spans):
            if edit.start > source.index('Extra:'):
                doc.change('keep', units(doc.text[:left]), units(doc.text[:right]), False)
        self.assertEqual({'Juniper Shop', 'JUNIPER SHOP'}, set(doc.mapping.values()))
        self.assertIn('Juniper SHOP', doc.text)
        copy = Approved('id', Path('.'), Path('memo.md'), doc.code, doc.text, doc.mapping)
        self.confirm(copy, 'en', match=True)

    def test_manual_names_and_unrelated_markers(self):
        for language in ('ko', 'en'):
            for kind, raw, match in (('Name', 'Eira Dalen', True), ('이름', '서다윤', True),
                                     ('Name', '17', False), ('이름', '나무', False),
                                     ('이름', '신시각', False), ('Name', 'Meeting Minutes', False),
                                     ('이름', normalize('NFD', '서다윤'), True),
                                     ('Name', 'Ｅｉｒａ Ｄａｌｅｎ', True),
                                     ('Name', 'Note', False), ('System', 'Eira Dalen', False),
                                     ('번호', '53122', False)):
                with self.subTest(language=language, value=raw, kind=kind):
                    marker = f'⟦{kind} A·000111222aaa⟧'
                    copy = Approved('id', Path('.'), Path('memo.txt'), '000111222aaa',
                                    marker + '\n' + raw, {marker:raw})
                    self.confirm(copy, language, match=match)
            unregistered = Approved('id', Path('.'), Path('memo.txt'), '000111222aaa', '서다윤', {})
            self.confirm(unregistered, language, match=False)

    def test_fresh_edits_and_unavailable_sources(self):
        for language in ('ko', 'en'):
            doc = Document('서다윤. 서다윤에게도 전달했습니다.', language)
            doc.change('alias', *doc._focus(0, 3), every=False)
            copy = Approved('id', Path('.'), Path('memo.txt'), doc.code, doc.text, doc.mapping)
            self.confirm(copy, language, match=False, draft=doc)
            self.confirm(copy, language, match=True)
            store = Mock()
            store.load.return_value = replace(copy, source_current=False)

            def send(page):
                self.assertEqual('approved', page['mode'])
                self.assertTrue({'copy', 'reviewSave', 'question'}.isdisjoint(dict(page['actions'])))
                return answer('cancel')

            with patch('colvia.ui_language.language_status', return_value={'language': language}):
                self.assertEqual('approved', use(copy, store, send)['status'])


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
