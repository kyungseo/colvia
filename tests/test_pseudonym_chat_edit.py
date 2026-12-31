"""Synthetic chat edits, safe retries, export and catalog separation."""
from contextlib import contextmanager
from unittest.mock import patch
import os
import unittest

from colvia.codec import RecordError
from colvia.knowledge import managed_lookup
from colvia.knowledge_select import select
from colvia.pseudonym_chat import prepare_question, restored, session
from colvia.pseudonym_chat_store import APPROVED
from colvia.pseudonym_chat_window import response, window
from colvia.pseudonym_document import Document, units
from colvia import pseudonym_export as exports
import test_pseudonym_chat as chat
import test_pseudonym_chat_retention as retention


@unittest.skipUnless(os.name == 'posix', 'Isolated POSIX tree')
class LocalEdits(unittest.TestCase):
    def setUp(self):
        self.case = chat.LocalTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.f, self.store = self.case.f, self.case.store
        self.folder = self.f.base / '작업 폴더'
        self.folder.mkdir()

    def flow(self, steps, **start):
        remaining = list(steps)
        def send(frame):
            expected, action, *values = remaining.pop(0)
            self.assertEqual(frame['mode'], expected)
            item = action(frame) if callable(action) else chat.answer(action, value=values[0] if values else '')
            return response(frame, item)
        result = session(self.store, send, **start)
        self.assertFalse(remaining)
        return result

    def test_check_again_from_either_export_and_cancel_without_writing(self):
        self.case.path.write_text('서비스 항목 alpha-team-41\n기록을 남깁니다.')
        seen = []
        def inspect(page):
            self.assertIn('기술 표기·번호·주소 일부 1',page['hint'])
            self.assertIn('목록에 없는',page['hint'])
            self.assertIn('alpha-team-41',page['text'])
            self.assertTrue(any(m[2] == 'pending' for m in page['marks']))
            self.assertNotIn('groups', page)
            seen.append(page['text'])
            return chat.answer('editAgain')
        def review_again(page):
            self.assertEqual(page['focus'], [0, 0])
            return chat.answer('cancel')
        with patch.object(exports, 'save', side_effect=AssertionError('unexpected save')):
            result = self.flow([
                ('review','approve'), ('approved','copy'), ('clipboard',inspect),
                ('review',review_again), ('approved','reviewSave'), ('confirmSave',inspect),
                ('review',review_again), ('approved','reviewSave'), ('confirmSave','back'),
                ('approved','cancel')
            ], select=self.case.choose)
        self.assertEqual(seen[0],seen[1])
        self.assertEqual('approved',result['status'])
        self.assertEqual(1,len(self.store.recent()))
        def without_session(page):
            self.assertIn('당시의 표시와 개수가 보이지 않습니다', page['hint'])
            self.assertIn('원본 파일을 다시 선택', page['hint'])
            self.assertNotIn('editAgain',dict(page['actions']))
            return chat.answer('cancel')
        self.flow([('approved','copy'),('clipboard',without_session),
                   ('approved','reviewSave'),('confirmSave',without_session),('approved','cancel')],
                  commitment=result['copy_id'])

    def test_jump_to_visible_details_then_return_without_saving(self):
        self.case.path.write_text('🔎\n예산: 12,000원\n')
        def jump(page):
            self.assertIn('reviewVisible', dict(page['actions']))
            return chat.answer('reviewVisible')
        def focused(page):
            self.assertTrue(page['locate'])
            begin, end = page['focus']
            self.assertEqual('12,000원', page['text'].encode('utf-16-le')[2*begin:2*end].decode('utf-16-le'))
            return chat.answer('cancel')
        self.flow([('review','approve'), ('approved','copy'), ('clipboard',jump),
                   ('review',focused), ('approved','reviewSave'), ('confirmSave',jump),
                   ('review',focused), ('approved','cancel')], select=self.case.choose)
        self.assertEqual(1, len(self.store.recent()))

    def test_revising_does_not_select_a_candidate_or_reuse_an_old_selection(self):
        self.case.path.write_text('서비스 항목 alpha-team-41\n검토 🔎 끝')
        caret = []
        def start(page):
            self.assertTrue(any(m[2] == 'pending' for m in page['marks']))
            caret.append(units(page['text']) - 1)
            return chat.answer('approve', caret[0], caret[0] + 1)
        def reopen(page):
            self.assertEqual(page['focus'], [caret[0], caret[0]])
            return chat.answer('cancel')
        def from_copy(page):
            return chat.answer('editAgain', caret[0], caret[0])
        self.flow([('review', start), ('approved', from_copy), ('review', reopen),
                   ('approved', 'cancel')], select=self.case.choose)
        self.assertEqual(1, len(self.store.recent()))

    def test_no_second_client_while_selecting_or_cancelling(self):
        with patch('colvia.pseudonym_chat_window._client') as process:
            with window('ko') as send:
                self.assertEqual(session(self.store, send, select=lambda *a, **kw: None),
                                 {'status':'closed'})
            process.assert_not_called()
            with window('en') as send:
                process.assert_not_called()
                send('first')
                send('next')
            process.assert_called_once_with('en')
            process.return_value.__exit__.assert_called_once()

    def test_discard_while_revising_returns_to_the_approved_copy(self):
        saved = []

        def begin(page):
            saved.append(page['text'])
            return chat.answer('editAgain')

        def change(page):
            labels = dict(page['actions'])
            self.assertEqual('앞서 만든 사본으로 돌아가기', labels['cancel'])
            self.assertEqual('이 기기에 새 사본 만들기', labels['approve'])
            i = units(page['text'].split('설명', 1)[0])
            return chat.answer('alias', i, i+2)

        def discard(page):
            labels = dict(page['actions'])
            self.assertEqual('계속 수정하기', labels['back'])
            self.assertEqual('수정 버리고 사본으로 돌아가기', labels['discard'])
            return chat.answer('discard')

        def finish(page):
            self.assertEqual(saved, [page['text']])
            return chat.answer('cancel')

        result = self.flow([('review','approve'), ('approved',begin), ('review',change),
                            ('review','cancel'), ('discard',discard), ('approved',finish)],
                           select=self.case.choose)
        self.assertEqual('approved',result['status'])
        self.assertEqual(1,len(self.store.recent()))

    def test_user_correction_renews_only_this_copy_even_after_undo(self):
        def select_word(page):
            i = units(page['text'].split('설명', 1)[0])
            return chat.answer('alias', i, i+2)
        def new_copy(page):
            self.assertIn('새 사본입니다', page['hint'])
            self.assertIn('이전 답변은 이전 사본에서만', page['hint'])
            return chat.answer('copy')
        def returned(page):
            self.assertIn('채팅에 사용한 사본에서 복원', page['hint'])
            return chat.answer('cancel')
        result = self.flow([
            ('review','approve'), ('approved','editAgain'), ('review', select_word),
            ('review','undo'), ('review','redo'), ('review','approve'), ('approved',new_copy),
            ('clipboard','cancel'), ('approved',returned)
        ], select=self.case.choose)
        newest, prior = self.store.recent()
        self.assertEqual(result['copy_id'], newest[1])
        now, then = self.store.load(newest[1]), self.store.load(prior[1])
        self.assertNotEqual(now.code, then.code)
        self.assertNotIn('설명', now.text)
        self.assertIn('설명', then.text)
        self.assertIn(next(k for k, v in now.mapping.items() if v == '설명'),
                      prepare_question('설명은?', now.mapping, 'ko'))
        self.assertNotIn('고수현', restored(then.text, now.mapping, 'ko')[0])
        self.assertNotIn('고수현', restored(now.text, then.mapping, 'ko')[0])
        self.assertEqual(self.flow([('recent','earlier'), ('recent','openCopy'),
                                   ('approved','cancel')], recent=True),
                         {'status':'approved', 'copy_id':then.commitment})

    def test_reedit_cancel_preserves_previous_approval(self):
        out = self.flow([('review','approve'), ('approved','editAgain'), ('review','cancel'),
                         ('approved','cancel')], select=self.case.choose)
        self.assertEqual([out['copy_id']], [key for _,key in self.store.recent()])

    def test_one_disclosed_contact_stays_private_on_reopen(self):
        contact = 'desk@example.invalid'
        self.case.path.write_text(f'Contact: {contact}\nContact: {contact}')
        source = self.case.path.read_bytes()
        doc = Document.extract(source, '.txt', 'en', allow_disclosure=True)
        a, b, _ = doc.spans[0]
        left, right = units(doc.text[:a]), units(doc.text[:b])
        with self.assertRaises(RecordError):
            doc.change('disclose', left, right, True)
        doc.change('disclose', left, right, False)
        copy = self.store.approve(self.case.path, source, doc)
        self.assertEqual(copy.text.count(contact), 1)
        self.assertNotIn(contact, copy.mapping.values())
        self.assertEqual(self.store.masked_values(copy), (contact,))
        self.assertNotIn(contact, prepare_question(contact, copy.mapping, 'en', hidden=self.store.masked_values(copy)))
        self.assertNotIn(contact, Document.extract(source, '.txt','en').text)

    def test_file_is_editable_and_unrelated_lookup_survives(self):
        r = retention.ChatRetentionTests()
        r.case, r.f, r.store = self.case, self.f, self.store
        r.files, r.owner = self.f.home.files, self.f.authority.root/'pseudonym-work'
        unrelated = self.f.base / 'notes.txt'
        unrelated.write_text('Independent notebook')
        args = self.f.entry, self.f.root, (), [unrelated]
        preview = select(*args)
        select(*args, receipt=preview['receipt'])
        copy = self.case.create()
        body = restored(copy.text, copy.mapping, 'ko')[0]
        target = self.folder / '정리 1.md'
        proof = exports.save(self.store, copy, target, body, restored=True)
        self.assertEqual(target.read_text(), body)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        exports.verify(self.store, copy, target, body, proof)
        private, = copy.root.glob('v4-*.md')
        self.assertNotEqual(private, target)
        original_inventory = r.inventory()
        for action in ('edit','remove'):
            if action == 'edit':
                target.write_text('Editable notes')
            else:
                target.unlink()
            with self.assertRaises((OSError,RecordError)):
                exports.verify(self.store, copy, target, body, proof)
            self.assertEqual(private.read_text(), body)
            self.assertEqual(original_inventory, r.inventory())
            lookup, _, _ = managed_lookup(self.f.entry,self.f.root)
            self.assertEqual(len(lookup.snapshot(agent=False).lookup('notebook')['results']), 1)

    def test_no_overwrite_or_automatic_catalog_overlap(self):
        copy = self.case.create()
        target = self.folder / 'existing.txt'
        target.write_text('keep me')
        alias = self.f.base / 'alias'
        alias.symlink_to(self.folder, target_is_directory=True)
        other = self.f.base / 'other'
        other.mkdir()
        (other/'.colvia-link.json').write_text('{}')
        for dest in (self.f.home.root/'file.md', self.f.root/'file.md', target,
                     self.folder/'app.py', self.folder/'.hidden.txt', other/'new.txt',
                     alias/'selected.md', self.folder/'..'/'relative.txt'):
            with self.subTest(destination=dest.name), self.assertRaises((OSError,RecordError)):
                exports.save(self.store, copy, dest, copy.text)
        self.assertEqual(target.read_text(), 'keep me')
        args = self.f.entry, self.f.root, (), ()
        proposal = select(*args, external_folders=[self.folder])
        select(*args, external_folders=[self.folder], receipt=proposal['receipt'])
        for dest in (self.folder/'new.txt',self.folder/'new.md'):
            with self.assertRaises(RecordError):
                exports.save(self.store, copy, dest, copy.text)
            self.assertFalse(dest.exists())
        self.folder = self.folder.rename(self.f.base/'renamed')
        with self.assertRaises(RecordError):
            exports.save(self.store, copy, self.folder/'new.md', copy.text)

    def test_changed_location_during_create_has_no_content(self):
        copy = self.case.create()
        path = self.folder/'test.txt'
        original = exports._destination
        @contextmanager
        def switch(*args, **kwargs):
            with original(*args, **kwargs) as port:
                self.folder.rename(self.folder.with_name('former'))
                self.folder.mkdir()
                yield port
        with patch.object(exports, '_destination', switch), self.assertRaises(RecordError):
            exports.save(self.store, copy, path, copy.text)
        self.assertFalse(path.exists())
        self.assertFalse((self.f.base/'former'/'test.txt').exists())

    def test_copy_and_save_can_be_retried_without_new_approval(self):
        copy = self.case.create()
        target = self.folder/'copy.txt'
        def same_text(page):
            self.assertEqual(page['text'], copy.text)
            return chat.answer('copyNow')
        def path_only(page):
            self.assertEqual(page['text'], str(target))
            return chat.answer('copied')
        steps = [('approved','copy'),('clipboard',same_text),('write','busy'),
                 ('clipboard',same_text),('write','copied'),
                 ('approved','reviewSave'),('confirmSave','save',str(self.f.root/'refused.txt')),
                 ('approved','reviewSave'),('confirmSave','save',str(target)),('location','copyPath'),('write',path_only),
                 ('location','back'), ('approved','cancel')]
        result = self.flow(steps, commitment=copy.commitment)
        self.assertEqual(result, {'copy_id':copy.commitment,'status':'saved'})
        self.assertEqual(target.read_bytes(), (copy.root/APPROVED).read_bytes())
        self.assertFalse((self.f.root/'refused.txt').exists())
        self.assertEqual(len(self.store.recent()),1)

    def test_recent_opens_only_verified_copy_and_returns_no_local_details(self):
        from contextlib import nullcontext, redirect_stdout
        from io import StringIO
        import json
        from colvia import cli

        previous = self.case.create()
        self.case.path = self.f.base / 'other-source.txt'
        self.case.path.write_text('An independent second source')
        damaged = self.case.create()
        (damaged.root / 'approved.txt').write_text('Damaged approval')
        self.case.path.write_text('Updated since approval')
        steps = []

        def send(page):
            steps.append(page['mode'])
            self.assertNotIn(self.case.path.name, page['title'])
            self.assertEqual(page['text'], previous.text)
            return chat.answer('openCopy' if page['mode'] == 'recent' else 'cancel')

        with patch('colvia.pseudonym_chat.window', return_value=nullcontext(send)), \
                redirect_stdout(StringIO()) as output:
            status = cli.main(['--root', str(self.f.root), '--json', 'pseudonym', 'recent'],
                              entry=self.f.entry)
        self.assertEqual(steps, ['recent', 'approved'])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output.getvalue()),
                         {'copy_id': previous.commitment, 'status': 'approved'})

    def test_approval_rechecks_rendered_text_mapping_and_locked_ranges(self):
        source = self.case.path.read_bytes()
        for mutation in ('text', 'mapping', 'mask'):
            doc = Document.extract(source, '.txt', 'ko', allow_disclosure=True)
            if mutation == 'text':
                doc.text += 'extra'
            elif mutation == 'mapping':
                doc.mapping[next(iter(doc.mapping))] = 'Changed'
            else:
                doc._render(tuple(e for e in doc.edits if not e.locked))
            with self.assertRaises(RecordError, msg=mutation):
                self.store.approve(self.case.path, source, doc)
        self.assertFalse(self.store.recent())

    def test_size_error_after_expansion_keeps_the_pasted_question_editable(self):
        approved = self.case.create()
        phrase = '고수현 님이 전달하나요?'
        def retry(page):
            self.assertEqual(page['text'], phrase)
            self.assertIn('짧게', page['hint'])
            return chat.answer('paste', value='확인')
        with patch('colvia.pseudonym_chat.COPY_LIMIT', len(phrase.encode())):
            result = self.flow([('approved','question'), ('paste','paste',phrase),
                                ('paste',retry), ('clipboard','copyNow'), ('write','copied'),
                                ('approved','cancel')], commitment=approved.commitment)
        self.assertEqual(result['status'], 'copied')

    def test_expanded_reply_can_be_shortened_without_saving(self):
        long_name = 'Sunset ' * 9 + 'Group'
        self.case.path.write_text(long_name)
        data = self.case.path.read_bytes()
        doc = Document.extract(data, '.txt', 'ko')
        doc.change('alias', 0, units(doc.text), False)
        c = self.store.approve(self.case.path, data, doc)
        self.assertLess(len(c.text.encode()), len(long_name.encode()))
        def inspect(page):
            self.assertEqual(page['text'], c.text)
            self.assertIn('짧게', page['hint'])
            return chat.answer('cancel')
        with patch('colvia.pseudonym_chat.COPY_LIMIT', len(c.text.encode())):
            self.flow([('approved','pasteResult'), ('paste','paste', c.text),
                       ('paste', inspect), ('approved','cancel')], commitment=c.commitment)
        self.assertEqual(list(c.root.glob('v4-*')), [])

    def test_private_values_cannot_reappear_inside_other_spellings(self):
        for text in ('UNIT-ＦOO７８９-2', 'foo789suffix', 'prefixFOO789', 'ABCfoo789DEF'):
            with self.subTest(text=text):
                self.assertIn('〔Masked〕', prepare_question(text, {}, 'en', hidden=('foo789',)))

    def test_path_changed_before_click_cannot_copy_or_reveal(self):
        c = self.case.create()
        path = self.folder / 'alias.md'
        def replace(page):
            path.unlink()
            path.write_text(c.text)
            return chat.answer('copyPath')
        with patch.object(exports, 'reveal', side_effect=AssertionError):
            self.flow([('approved','reviewSave'),('confirmSave','save',str(path)),('location',replace),
                       ('location','showFolder'),('location','back'),('approved','cancel')],
                      commitment=c.commitment)

    def test_text_reply_allowed_only_for_input_routes(self):
        for mode, action in [('approved','copy'), ('location','copyPath'), ('review','approve'),
                             ('restored','back'), ('recent','openCopy')]:
            with self.assertRaises(RecordError):
                response(dict(mode=mode, actions=[[action,'x']]),chat.answer(action,value='unexpected'))
