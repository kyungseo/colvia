"""Owner review guidance uses visible changes and keeps the approval gates."""

from contextlib import contextmanager
import unittest
from unittest.mock import patch

from colvia import pseudonym_owner_selection as selection
from colvia.codec import RecordError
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
                    elif 'prev' in actions:
                        action = 'prev'
                    else:
                        action = 'accept'
                self.assertIn(action,actions)
                return {'action':action,'values':values,'selected':()}

            review.ask=ask
            result=review.finish()
            self.assertIsNotNone(result)
            self.assertEqual([f['progress'] for f in previews[:count]], [
                ('전체 3개 중 {0}번째' if ko else 'Section {0} of 3').format(page+1) if count>1 else ''
                for page in range(count)])
            self.assertEqual(len(previews), 2*count)
            self.assertEqual([f['progress'] for f in previews[count:]],
                             [f['progress'] for f in reversed(previews[:count])])
            for frame in previews:
                self.assertFalse(frame['requireEnd'])
                self.assertNotIn('scrollHint',frame)
                self.assertIn('이 창이 닫히면' if ko else 'When this window closes',frame['below'])
                self.assertIn(dict(frame['actions'])['accept'],frame['readyHint'])
                self.assertIn('전체' if ko else 'entire copy',frame['readyHint'])
                self.assertNotIn('스크롤' if ko else 'Scroll',frame['readyHint'])
            self.assertTrue(any(previews[-1]['changedCards']))
            self.assertEqual(result.preview,review.driver.preview(review.positions))
            marker = '〔가림〕' if ko else '〔Masked〕'
            self.assertIn(marker,result.preview)
            self.assertIn(marker,previews[-1]['below'])
            self.assertNotIn('internal.example',result.preview)
            return previews

    def test_progress_tracks_position_and_highlights_edits_without_a_new_gate(self):
        for lang in ('ko','en'):
            for count in (1,3):
                with self.subTest(language=lang, sections=count):
                    self.verify_progress(lang,count)

    def test_first_or_middle_section_can_confirm_the_complete_35_section_copy(self):
        text = '\n\n'.join('Line '+str(i) for i in range(486))
        for editable in (True,False):
            for choices in (('accept',), ('next','accept'), ('next','prev','cancel')):
                with self.subTest(editable=editable, choices=choices):
                    frames=[]
                    def choose(frame):
                        action=choices[len(frames)]
                        frames.append(frame)
                        self.assertFalse(frame['requireEnd'])
                        self.assertNotIn('scrollHint',frame)
                        self.assertIn('accept',dict(frame['actions']))
                        self.assertIn(action,dict(frame['actions']))
                        self.assertNotIn('Line 485',frame['body'])
                        return {'action':action}

                    review=Review(text.encode(),'.txt',{},None,choose,scope='out.md',
                                  editable_names=editable,agent='codex')
                    approved=review.finish()
                    self.assertEqual(len(review.preview_sections),35)
                    self.assertEqual(len(frames),len(choices))
                    if choices[-1]=='cancel':
                        self.assertIsNone(approved)
                    else:
                        self.assertEqual(approved.preview,text)

    def test_unavailable_navigation_and_stale_decisions_do_not_approve(self):
        for mode in ('prev','next','stale-position','stale-mapping','stale-document'):
            def choose(frame):
                if mode=='stale-position':
                    review.positions.add((0,3))
                elif mode=='stale-mapping':
                    review.names['Person A']='Synthetic'
                elif mode=='stale-document':
                    review.driver.document.source='A different source'
                return {'action':'accept' if mode.startswith('stale') else mode}
            with self.subTest(mode=mode):
                review=Review(b'A short copy','.txt',{},None,choose,
                              scope='out.md',editable_names=False,agent='codex')
                with self.assertRaises(RecordError):
                    review.finish()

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
                self.assertFalse(frame['requireEnd'])
                self.assertEqual(frame['progress'],'')
                self.assertEqual(dict(frame['actions'])['accept'],
                                 '에이전트에게 사본 보내기' if lang=='ko' else 'Send the copy to the agent')
                self.assertNotIn('scrollHint',frame)
                self.assertIn(dict(frame['actions'])['accept'],frame['readyHint'])
                self.assertNotIn('작업 범위 확인' if lang=='ko' else 'Review Work scope',frame['readyHint'])
                self.assertIn('Claude Code',frame['below'])
                self.assertIn('requirements.md',frame['below'])

    def test_previous_review_notice_requires_scope_and_confirms_no_saved_changes_on_refusal(self):
        from colvia.presentation import failure, known_failure
        code='scoped-git-pseudonym-previous-review-unsafe'
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                frames=[]
                def close(frame):
                    frames.append(frame)
                    return {'action':'cancel'}
                review=Review(b'Keep the previous heading.\n','.txt',{},None,close,
                              scope='draft.md',editable_names=False,agent='codex',
                              previous=(2,'b'*64,'c'*64))
                self.assertIsNone(review.finish())
                frame,=frames
                for item in ('draft.md','Codex','b'*12,'2판' if lang=='ko' else 'revision 2'):
                    self.assertIn(item,frame['below'])
                self.assertNotIn('c'*12,frame['below'])
                self.assertTrue(known_failure(code))
                self.assertIn('저장되지 않았습니다' if lang=='ko' else 'were not saved',failure(code))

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
