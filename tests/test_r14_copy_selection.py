"""Selection, disclosure and destination warnings in one local review."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import pseudonym_chat as chat
from colvia.pseudonym_copy_editor import _GroupIds
from colvia.pseudonym_document import Document
import test_pseudonym_copy_editor as harness
from test_pseudonym_selection_menu import menu, run
from test_r13_english_names import MEETING


class SelectionTests(unittest.TestCase):
    def test_keep_one_has_one_clear_action_and_a_reversible_result(self):
        for lang in ('ko', 'en'):
            doc = Document('SummerLeaf\nSummerLeaf', lang, allow_disclosure=True)
            doc.focus = harness.select(doc, 'SummerLeaf')
            pages = run(doc, ('review', 'alias'), ('batch', 'applyAll'), *menu('keep'),
                        ('batch', 'reset'), ('batch', 'applyAll'), ('confirmKeep', 'back'),
                        ('batch', 'skip', dict(start=0, end=1)), ('batch', 'applyAll'), ('review', 'undo'))
            for i, count in ((4, 1), (5, 2), (7, 2), (8, 1)):
                page = pages[i]
                self.assertEqual(page['mode'], 'batch')
                self.assertEqual(page['text'].count('SummerLeaf'), count)
                self.assertNotIn('applyOne', dict(page['actions']))
                self.assertNotIn('SummerLeaf', str(page['actions']) + page['title'])
            self.assertNotIn('SummerLeaf', pages[8]['text'].splitlines()[0])
            self.assertEqual(pages[9]['text'].splitlines()[1], 'SummerLeaf')
            self.assertIn('실행 취소' if lang == 'ko' else 'Undo', pages[9]['status'])
            self.assertEqual(pages[2]['text'], pages[10]['text'])
            self.assertNotIn('SummerLeaf', pages[10]['text'])

    def test_local_disabled_disclosure_never_echoes_a_hidden_spelling(self):
        doc = Document('SummerLeaf\nSummerLeaf', 'ko', allow_disclosure=False)
        doc.focus = harness.select(doc, 'SummerLeaf')
        pages = run(doc, ('review', 'alias'), ('batch', 'applyAll'), *menu('keep'),
                    ('batch', 'reset'), ('batch', 'applyAll'), ('confirmKeep', 'back'), ('batch', 'back'))
        for page in pages[2:]:
            self.assertNotIn('SummerLeaf', str(page))

    def test_same_group_even_if_the_first_occurrence_and_caption_change(self):
        for lang in ('ko', 'en'):
            doc = Document.extract(MEETING.encode(), '.md', lang, allow_disclosure=True)
            doc.focus = harness.select(doc, 'Tessa Valegrove')
            frames = run(doc, *menu('aliasOne'), ('review', 'undo'), ('review', 'redo'))
            first = frames[0]
            self.assertEqual(dict(first['actions'])['options'],
                             '이 부분 바꾸기…' if lang == 'ko' else 'Change this…')
            self.assertNotEqual(first['groups'][0][0], frames[2]['groups'][0][0])
            for frame in [first, *frames[2:]]:
                ids = frame['groupIds']
                self.assertTrue(all(type(n) is int and n > 0 for n in ids))
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual(len(ids), len(frame['groups']))
                self.assertEqual(ids[0], first['groupIds'][0])
                self.assertIn('이름·주소 찾기' if lang == 'ko' else 'Find names or text', frame['hint'])

    def test_split_merge_and_unrelated_groups_never_inherit_focus(self):
        registry = _GroupIds()
        initial = registry.match([[1, 2], [3]])
        split = registry.match([[1], [3], [2]])
        self.assertNotIn(initial[0], split)
        self.assertEqual(initial[1], split[1])
        merged = registry.match([[1, 2], [4]])
        self.assertFalse(set(merged).intersection(split))

    def test_each_export_carries_its_warning_separate_from_the_summary(self):
        for lang in ('ko', 'en'):
            doc = Document('Do not distribute\nContract value: $200,000', lang)
            copy = SimpleNamespace(commitment='local', source=Path('fixture.md'),
                                   text=doc.text, code=doc.code, mapping=doc.mapping, source_current=True)
            store = SimpleNamespace(load=lambda *args, **kwargs: copy)
            pages = []
            steps = iter(['copy', 'cancel', 'reviewSave', 'back', 'cancel'])

            def send(page):
                pages.append(page)
                return dict(action=next(steps))

            with patch('colvia.ui_language.ui_language', return_value=lang), patch.object(chat, 'ui_language', return_value=lang):
                chat.use(copy, store, send, draft=doc)
            self.assertEqual(pages[0]['saveName'], f'colvia-copy-{doc.code[:6]}.md')
            for i, mode, notice in ((1, 'clipboard', '클립보드' if lang == 'ko' else 'clipboard'),
                                    (3, 'confirmSave', '저장한 파일' if lang == 'ko' else 'exported file')):
                self.assertEqual(pages[i]['mode'], mode)
                self.assertTrue(pages[i]['hint'].startswith('외부 공유 제한' if lang == 'ko' else 'This document restricts'))
                self.assertIn(notice, pages[i]['status'])
                self.assertNotIn(notice, pages[i]['hint'])
                self.assertEqual(pages[i]['text'], copy.text)
