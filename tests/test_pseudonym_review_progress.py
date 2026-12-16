"""Owner review guidance uses visible changes and keeps the approval gates."""

from contextlib import contextmanager
import unittest
from unittest.mock import patch

from colvia import pseudonym_owner_selection as selection
from colvia.pseudonym_review_session import Review


class ReviewProgressTests(unittest.TestCase):
    def verify_progress(self, language, count):
        ko = language=='ko'
        lines = [
            '# First\nHandle internal.example before deployment. Hold a review.\n',
            '# Middle\nKeep the implementation behind the regular staging gate.\n',
            '# Last\nThe source requires a signed recovery report at handoff.\n',
        ]
        data = ''.join(lines[:count]).encode()
        with patch('colvia.ui_language.language_status', return_value={'language': language}), \
             patch('colvia.pseudonym_review_session._PREVIEW_CHARACTERS', 94):
            review = Review(data, '.md', {}, None, None, scope='requirements.md', editable_names=True)
            previews=[]
            edits=[]

            def ask(frame):
                actions = dict(frame['actions'])
                values = ()
                if frame.get('editor'):
                    edits.append(frame)
                    self.assertIsNone(frame['status'])
                    values = ('internal.example',)
                    if len(edits)==1:
                        action = 'find'
                    elif len(edits)==2:
                        action = next(row[1] for row in frame['editor']['panels'][0][1] if row[1])
                    else:
                        action = 'apply'
                else:
                    previews.append(frame)
                    if len(previews)<count:
                        action = 'next'
                    elif len(previews)==count:
                        action = 'find'
                        self.assertIn('accept',actions)
                    elif count==1 or len(previews)==count+3:
                        action = 'accept'
                    else:
                        action = 'next'
                        self.assertNotIn('accept',actions)
                self.assertIn(action,actions)
                return {'action':action,'values':values,'selected':()}

            review.ask=ask
            result=review.finish()
            self.assertIsNotNone(result)
            changes = '이 부분의 변경 내용을 다시 확인해 주세요.' if ko else 'Review the changes in this section.'
            self.assertEqual([f['progress'] for f in previews[:count]], [
                ('전체 3개 중 {0}번째' if ko else 'Section {0} of 3').format(page+1) if count>1 else ''
                for page in range(count)])
            self.assertTrue(all(f['requireEnd'] for f in previews[:count]))
            current=previews[-2] if count>1 else previews[-1]
            self.assertIn(changes,current['progress'])
            self.assertTrue(current['requireEnd'])
            self.assertTrue(any(current['changedCards']))
            if count>1:
                earlier=previews[count]
                self.assertIn('바뀐 부분 1개' if ko else 'Changed” (1 left)',earlier['progress'])
                self.assertTrue(earlier['requireEnd'])
                self.assertEqual(previews[-1]['progress'],'전체 3개 중 3번째' if ko else 'Section 3 of 3')
            self.assertEqual(result.preview,review.driver.preview(review.positions))
            self.assertIn('〔가림〕',result.preview)
            self.assertNotIn('internal.example',result.preview)
            return previews

    def test_progress_includes_only_position_and_pending_changes(self):
        for lang in ('ko','en'):
            for count in (1,3):
                with self.subTest(language=lang, sections=count):
                    self.verify_progress(lang,count)

    def test_single_section_still_has_a_separate_delivery_confirmation(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                frames=[]

                def close(frame):
                    frames.append(frame)
                    return {'action':'cancel'}

                review=Review(b'Check installation before handoff.\n','.txt',{},None,close,
                              scope='requirements.md',editable_names=False,agent='claude-code')
                self.assertIsNone(review.finish())
                frame,=frames
                self.assertTrue(frame['requireEnd'])
                self.assertEqual(frame['progress'],'')
                self.assertEqual(dict(frame['actions'])['accept'],
                                 '에이전트에게 사본 보내기' if lang=='ko' else 'Send the copy to the agent')
                self.assertIn('Claude Code',frame['below'])
                self.assertIn('requirements.md',frame['below'])

    def test_source_errors_explain_recovery_without_repeating_delivery_status(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status', return_value={'language':lang}):
                frames=[]
                @contextmanager
                def local():
                    def respond(frame):
                        frames.append(frame)
                        return {'action':'cancel'}

                    yield respond
                with patch('colvia.pseudonym_review_window.local_window',local):
                    selection.explain_mask_limit(None,None,'pdf-password')
                frame,=frames
                self.assertIsNone(frame['status'])
                self.assertIn('암호' if lang=='ko' else 'password',frame['body'])
                self.assertIn('사본은 에이전트에 전달되지 않았습니다.' if lang=='ko' else
                              'No copy was sent to the agent.',frame['body'])
                self.assertEqual(frame['actions'],(('cancel','닫기' if lang=='ko' else 'Close'),))
