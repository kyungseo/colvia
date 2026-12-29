"""The draft, focus and visible totals must agree after realistic changes."""
from contextlib import contextmanager
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia import pseudonym_chat_window as native
from colvia.pseudonym_chat import review
from colvia.pseudonym_copy_editor import navigation
from colvia.pseudonym_document import Document, indices
from colvia.pseudonym_review_checks import ReviewChecks
import test_pseudonym_copy_editor as editor


class Journeys(unittest.TestCase):
    def run_steps(self, doc, *steps):
        approved, frames = editor.LocalEditorTests().exercise(doc, [*steps, ('review', 'approve')])
        self.assertTrue(approved)
        return frames

    def test_caret_and_failed_search_never_target_the_first_or_the_previous_mark(self):
        for lang in ('en','ko'):
            for mode in ('first', 'missing', 'invalid'):
                d = Document('작은별공방\n회사명: 작은별공방', lang, allow_disclosure=True)
                self.assertTrue(d.text.startswith('⟦'))
                original = d.text
                steps = [] if mode == 'first' else [
                    ('review','searchOriginal',dict(text='작은별공방')),
                    ('review','search',dict(text='작은별공방' if mode == 'missing' else ''))]
                pages = self.run_steps(d, *steps, *(('review', a) for a in ('keep','inspect','alias','mask')))
                if steps:
                    self.assertNotEqual(*pages[1]['focus'])
                for page in pages[len(steps):]:
                    self.assertEqual(*page['focus'])
                    self.assertEqual(original, page['text'])
                self.assertFalse(d.dirty)
                self.assertFalse(d.history)

    def test_visible_exclusions_survive_navigation_and_edit_history(self):
        for lang in ('en','ko'):
            for action in ('mask','alias'):
                for count in (3,41):
                    d = Document('SummerLeaf\n' * count, lang)
                    d.focus = editor.select(d, 'SummerLeaf')
                    row = ('batch','skip',dict(start=0,end=1))
                    pages = self.run_steps(d, ('review',action), row, row, row,
                                           ('batch','applyAll'), ('review','nextOpen'),
                                           ('review','undo'), ('review','redo'), ('review','nextOpen'))
                    self.assertEqual('SummerLeaf', editor.selection(d))
                    yes, no = ('[적용]', '[제외]') if lang == 'ko' else ('[Include]', '[Skip]')
                    self.assertTrue(pages[2]['text'].startswith(no))
                    self.assertTrue(pages[3]['text'].startswith(yes))
                    self.assertNotIn(no, pages[3]['text'])
                    self.assertEqual(1, d.text.count('SummerLeaf'))
                    self.assertEqual(count-1, len(d.edits))
                    self.assertEqual(1, ReviewChecks(d).counts['excepted'])
                    self.assertEqual(0, ReviewChecks(d).counts['kept'])
                    for i in (5,6,8,9):
                        self.assertIn('일괄 처리에서 뺀 원문 1' if lang=='ko' else 'Skipped in batch, still visible 1', pages[i]['hint'])
                        self.assertEqual(1, sum(m[2]=='excepted' for m in pages[i]['marks']))
                        self.assertIn('nextOpen', dict(pages[i]['actions']))
                    self.assertEqual(d.original, pages[7]['text'])

    def test_only_one_then_back_to_the_remaining_locations(self):
        for lang in ('ko','en'):
            for action in ('mask','alias'):
                d = Document('SummerLeaf\n' * 3, lang)
                d.focus = editor.select(d, 'SummerLeaf')
                pages = self.run_steps(d, ('review',action), ('batch','applyOne'),
                                       ('review','next'), ('review','nextOpen'))
                self.assertEqual('SummerLeaf', editor.selection(d))
                self.assertEqual(2, ReviewChecks(d).counts['repeat'])
                for page in pages[2:]:
                    self.assertIn('확인할 곳 2' if lang=='ko' else 'Other items to check 2', page['hint'])
                    self.assertEqual(2, sum(mark[2]=='pending' for mark in page['marks']))
                    self.assertNotIn('SummerLeaf', str(page['groups']))

    def test_revealing_a_second_page_requires_its_own_explicit_choice(self):
        for lang in ('ko','en'):
            d = Document('SummerLeaf\n' * 41, lang)
            d.focus = editor.select(d, 'SummerLeaf')
            pages = self.run_steps(d, ('review','alias'), ('batch','applyAll'),
                                   ('review','keep'), ('batch','reset'), ('batch','applyAll'),
                                   ('confirmKeep','back'), ('batch','later'), ('batch','earlier'), ('batch','cancel'))
            self.assertEqual(1, pages[3]['text'].count('[원문 표시]' if lang == 'ko' else '[Show original]'))
            self.assertIn('41', pages[5]['title'])
            self.assertIn('1', pages[5]['hint'])
            self.assertIn('41–41 / 41', pages[7]['hint'])
            self.assertNotIn('SummerLeaf', d.text)
            self.run_steps(d, ('review','keep'), ('batch','reset'), ('batch','applyAll'), ('confirmKeep','applyAll'))
            self.assertEqual(41, ReviewChecks(d).counts['kept'])
            self.assertEqual(0, ReviewChecks(d).counts['excepted'])
            self.assertEqual(d.original, d.text)

    def test_review_hints_keep_values_out_of_the_sidebar_and_leave_controls_alone(self):
        for lang in ('ko','en'):
            text = ('🌱 발주 및 참여기관\n# Prior engagements\nIssuer: net-int-31\n'
                    'MAC 02:00:00:00:BA:09\n21022/tcp 443/tcp\n'
                    'Database unit-test-svc\nAWS arn:aws:iam::\nSSL TLSv1.3')
            d = Document(text, lang)
            before = d.text
            checks = ReviewChecks(d)
            marks, groups = navigation(d, checks)
            pending = [d.text[slice(*indices(d.text,i,j))] for i,j,k in marks if k=='pending']
            for value in ('02:00:00:00:BA:09','21022/tcp','unit-test-svc','arn:aws:iam::'):
                self.assertIn(value, pending)
                self.assertNotIn(value,str(groups))
            self.assertNotIn('443/tcp', pending)
            self.assertNotIn('TLSv1.3', pending)
            links, = [g[1] for g in groups if '관련 기관명' in g[0] or 'Check related' in g[0]]
            self.assertEqual(2, len(links))
            for a,b,_ in links:
                self.assertEqual(a,b)
                i,_ = indices(d.text,a,b)
                self.assertTrue(d.text[i:].startswith(('발주','Prior engagements')))
            self.assertEqual(before,d.text)
            self.assertFalse(d.dirty)

    def test_only_an_interruption_can_offer_one_private_resume(self):
        for lang in ('ko','en'):
            for mode in ('resume','discard','double','cancel'):
                d = Document('SummerLeaf',lang)
                events = []
                @contextmanager
                def client(language):
                    def send(page):
                        events.append(page['mode'])
                        if mode=='cancel':
                            action = 'cancel'
                        elif len(events)==1:
                            action = 'alias'
                        elif len(events)==2 or (len(events)==4 and mode=='double'):
                            raise native.WindowInterrupted(native.WINDOW)
                        elif len(events)==3:
                            self.assertEqual('recover',page['mode'])
                            self.assertNotIn('SummerLeaf',str(page))
                            self.assertNotIn(d.code,str(page))
                            action = 'cancel' if mode=='discard' else 'resume'
                        else:
                            self.assertEqual(4,len(events))
                            self.assertEqual('review',page['mode'])
                            self.assertEqual(d.text,page['text'])
                            self.assertEqual(*page['focus'])
                            action = 'approve'
                        return native.response(page, dict(action=action, start=0, end=10 if action=='alias' else 0,
                                                            all=False, text=''))
                    yield send
                with patch.object(native.sys,'platform','darwin'), patch.object(native,'_client',client):
                    with native.window(lang) as send:
                        if mode=='double':
                            with self.assertRaises(RecordError) as err:
                                review(d,send)
                            self.assertNotIsInstance(err.exception,native.WindowInterrupted)
                        else:
                            self.assertEqual(mode=='resume',review(d,send))
                self.assertEqual(int(mode!='cancel'),events.count('recover'))
                self.assertEqual(int(mode!='cancel'),len(d.history))
                if mode=='resume':
                    self.assertNotIn('SummerLeaf', d.text)
                    self.assertTrue(d.dirty)
