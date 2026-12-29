"""A batch dialog highlights only the labels that communicate a row decision."""
import unittest

from colvia.pseudonym_document import Document, indices, units
import test_pseudonym_copy_editor as editor
from test_r16_batch import SOURCE as FINANCE, choose_sidebar, exclude_line


class BatchMarks(unittest.TestCase):
    def assert_label_marks(self, page, kind, label, *numbers):
        body = page['text']
        rows = body.split('\n\n')
        offsets = [units('\n\n'.join(rows[:number - 1]) + ('\n\n' if number > 1 else ''))
                   for number in numbers]
        self.assertEqual([[offset, offset + units(label), kind] for offset in offsets], page['marks'])
        for start, end, _ in page['marks']:
            left, right = indices(body, start, end)
            self.assertEqual(label, body[left:right])
            self.assertEqual(' ', body[right])

    def test_skip_and_reinclude_highlight_just_the_changed_label(self):
        for language, label in (('en', '[Skip]'), ('ko', '[제외]')):
            for action in ('alias', 'mask'):
                with self.subTest(language=language, action=action):
                    text = f'🌱 Orchard sprig {label}\n🍃 Orchard sprig another line'
                    doc = Document(text, language)
                    doc.focus = editor.select(doc, 'Orchard sprig')
                    _, pages = editor.LocalEditorTests().exercise(doc, [
                        ('review', action), ('batch', 'skip', exclude_line(2)),
                        ('batch', 'skip', exclude_line(2)), ('batch', 'cancel'),
                        ('review', 'approve'),
                    ])
                    self.assertEqual([], pages[1]['marks'])
                    self.assertIn(label, pages[1]['text'])
                    self.assertIn('🌱', pages[2]['text'])
                    self.assert_label_marks(pages[2], 'excepted', label, 2)
                    self.assertEqual([], pages[3]['marks'])
                    self.assertEqual(text, doc.text)
                    self.assertEqual([], doc.history)

    def test_keep_marks_only_selected_originals_after_refresh(self):
        for language, label in (('en', '[Show original]'), ('ko', '[원문 표시]')):
            for disclose in (False, True):
                with self.subTest(language=language, disclose=disclose):
                    value = 'Orchard sprig'
                    doc = Document(f'🌱 {value}\n🍃 {value}\n🌿 {value}', language,
                                   allow_disclosure=disclose)
                    doc.focus = editor.select(doc, value)
                    _, pages = editor.LocalEditorTests().exercise(doc, [
                        ('review', 'alias'), ('batch', 'applyAll'),
                        ('review', 'keep'), ('batch', 'skip', exclude_line(2)),
                        ('batch', 'applyAll'), ('confirmKeep', 'back'),
                        ('batch', 'cancel'), ('review', 'approve'),
                    ])
                    self.assert_label_marks(pages[3], 'disclosed', label, 1)
                    self.assert_label_marks(pages[4], 'disclosed', label, 1, 2)
                    self.assert_label_marks(pages[6], 'disclosed', label, 1, 2)
                    self.assertEqual([], pages[5]['marks'])
                    for index, count in ((3, 1), (4, 2), (5, 1), (6, 2)):
                        self.assertEqual(count if disclose else 0, pages[index]['text'].count(value))
                    self.assertNotIn(value, doc.text)
                    self.assertEqual(1, len(doc.history))

    def test_grouped_numeric_skip_uses_the_same_prefix_and_still_skips_the_value(self):
        doc = Document(FINANCE, 'en')
        _, pages = editor.LocalEditorTests().exercise(doc, [
            ('review', 'options', lambda page: choose_sidebar(page, 'Amount')),
            ('choices', 'quickAlias'), ('batch', 'skip', exclude_line(2)),
            ('batch', 'applyAll'), ('review', 'approve'),
        ])
        self.assertEqual([], pages[2]['marks'])
        self.assert_label_marks(pages[3], 'excepted', '[Skip]', 2)
        self.assertIn('Project budget: $65,900', doc.text)
        self.assertEqual(1, len(doc.exceptions))
        self.assertEqual(1, len(doc.history))
