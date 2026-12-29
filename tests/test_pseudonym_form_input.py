"""Exercise the review renderer boundary without sending user data to the shell."""

import base64
from contextlib import contextmanager
import io
import json
import subprocess
import unittest
from unittest.mock import patch

from colvia import pseudonym_review_window as window
from colvia import windows_window_transport as transport
from colvia.codec import RecordError
from colvia.pseudonym_intake import INTAKE_ERROR
from colvia.pseudonym_review_session import Review, screen


class ReviewInputTests(unittest.TestCase):
    def test_static_program_fits_createprocess_with_a_long_system_path(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language), patch.object(window, 'ui_language', return_value=language):
                path = 'C:\\' + 'w' * 230 + '\\powershell.exe'
                args = [path, '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', 'unused']
                call = window._windows_review_command(args)
                self.assertEqual(call[:-1], args[:-2] + ['-Command'])
                source = "$colviaLanguage = '" + language + "'\n" + window._WINDOWS
                self.assertNotIn(source, call[-1])
                self.assertEqual(base64.b64decode(call.preamble[:-1], validate=True), source.encode('utf-8'))
                self.assertTrue(call.preamble.endswith(b'\n'))
                size = 1 + len(subprocess.list2cmdline(call).encode('utf-16-le')) // 2
                self.assertLess(size, 2048)
                with patch.object(transport, 'WIN32_COMMAND_LIMIT', size - 1):
                    with self.assertRaisesRegex(RecordError, window.WINDOW_ERROR):
                        window._windows_review_command(args)
                with patch.object(transport, 'WIN32_COMMAND_LIMIT', size):
                    self.assertEqual(window._windows_review_command(args), call)

    def test_language_is_not_arbitrary_script_text(self):
        with patch.object(window, 'ui_language', return_value="en' + 'x"):
            with self.assertRaisesRegex(RecordError, window.WINDOW_ERROR):
                window._windows_review_command(['pwsh', '-EncodedCommand', 'unused'])

    def test_bad_focus_never_reaches_the_form_and_valid_zero_is_preserved(self):
        raw = 'Team "A" & $example'
        draft = screen('Names', 'Check the replacement.', actions=(('add', 'Add'),),
                       inputs=(('Name', raw, ''), ('Replacement', 'Org B', '')))

        class Child:
            stdin = io.BytesIO()
            stdout = io.BytesIO(b'{"action":"add","values":["Team","Department B"],"selected":[]}\n'
                                b'{"action":"discard","values":[],"selected":[]}\n')

            def wait(self, timeout):
                return 0

        @contextmanager
        def start(command, **kwargs):
            self.assertEqual(command, ['fixed'])
            yield Child()

        with patch.object(window, '_launch', return_value=(['fixed'], None)), \
                patch.object(window.subprocess, 'Popen', start), window.local_window() as ask:
            for index in (False, True, -1, 2, '0', None):
                with self.assertRaisesRegex(RecordError, INTAKE_ERROR):
                    ask(dict(draft, errorField=index))
            self.assertEqual(Child.stdin.getvalue(), b'')
            self.assertEqual(ask(dict(draft, errorField=1))['values'][1], 'Department B')
            self.assertEqual(ask(dict(draft, errorField=0, actions=(('discard','Cancel'),)))['action'], 'discard')
            frames = [json.loads(line) for line in Child.stdin.getvalue().splitlines()]
            self.assertEqual([frame['errorField'] for frame in frames], [1, 0])
            for frame in frames:
                self.assertEqual([v[1] for v in frame['inputs']], [raw, 'Org B'])

    def test_restore_scroll_is_explained_without_creating_a_new_action(self):
        for language, key in (('ko', '스크롤'), ('en', 'Scroll')):
            with self.subTest(language=language), patch.object(window, 'ui_language', return_value=language):
                for action in ('next', 'accept'):
                    draft = screen('Review', 'Locations', '1/2', require_end=True,
                                   actions=((action, 'Next'),))
                    shown = window._review_frame(draft)
                    self.assertIn(key, shown['scrollHint'])
                    self.assertNotIn('scrollHint', draft)
                    self.assertEqual(shown['actions'], draft['actions'])
                    self.assertEqual(window._review_frame(dict(draft, scrollHint='Custom'))['scrollHint'], 'Custom')
                blocked = screen('Review', 'Locations', require_end=True)
                self.assertNotIn('scrollHint', window._review_frame(blocked))

    def test_scroll_frame_cannot_hide_or_replace_its_decision(self):
        valid = screen('Review', '', 'Text', require_end=True, actions=(('next', 'Next'),))
        for change in ({'actions': [('save', 'Save')]},
                       {'actions': [('suggestions', 'Suggested masks'), ('cancel', 'End request')]},
                       {'actions': [('accept', 'Send'), ('next', 'Next')]},
                       {'actions': [('next', 'Next'), ('send', 'Unexpected action')]},
                       {'editor': {'footer': ['cancel']}},
                       {'rows': [('Other', False, False)]}):
            with self.subTest(change=change), self.assertRaisesRegex(RecordError, INTAKE_ERROR):
                window._review_frame(dict(valid, **change))
        for actions in ((), (('next', 'Next'),), (('details', 'Locations'), ('accept', 'Restore')),
                        (('find', 'Mask'), ('missing', 'Review'), ('accept', 'Confirm'))):
            frame = screen('Review', '', 'Text', require_end=True, actions=actions)
            self.assertEqual(window._review_frame(frame)['actions'], frame['actions'])

    def _edited_frames(self, language, editable):
        # Use the real labels, suggestion count and page decisions. Put a manual
        # edit on every page so the changed-card hints consume space as well.
        source = ('reviewer@example.invalid\n〔원본 확인 필요 · 합성 화면〕\n' +
                  ('local-only\n' + '비밀번호는 정기적으로 변경하세요.\n' * 570) * 3 + 'local-only\n')
        frames = []

        def advance(frame):
            frames.append(window._review_frame(frame))
            return {'action': 'next' if 'next' in dict(frame['actions']) else 'cancel'}

        with patch('colvia.ui_language.language_status', return_value={'language': language}):
            review = Review(source.encode(), '.txt', {}, None, lambda _: {'action': 'cancel'},
                            scope='requirements.md', editable_names=editable, agent='claude-code')
            self.assertIsNone(review.finish())
            hits = review.driver.find('local-only')
            review.apply_masks({(hit.start, hit.end) for hit in hits}, hits)
            review.ask = advance
            self.assertIsNone(review.finish())
        self.assertEqual(len(frames), 3)
        return frames[1:] if editable else frames[-1:]

    def test_edited_review_always_offers_explicit_approval_and_free_navigation(self):
        for language in ('ko', 'en'):
            for editable in (True, False):
                with self.subTest(language=language, editable=editable):
                    frames = self._edited_frames(language, editable)
                    for frame in frames:
                        actions = dict(frame['actions'])
                        expected = ['names'] if editable else []
                        expected.extend(['find', 'suggestions', 'auto', 'missing', 'changes',
                                         'undo', 'prev'])
                        if frame is not frames[-1]:
                            expected.append('next')
                        expected.extend(['accept', 'cancel'])
                        self.assertEqual([key for key, _ in frame['actions']], expected)
                        self.assertFalse(frame['requireEnd'])
                        self.assertTrue(any(frame['changedCards']))
                        self.assertIn('가림 추천' if language == 'ko' else 'Suggested masks',
                                      actions['suggestions'])
                        self.assertNotIn('scrollHint',frame)
                        self.assertIn(actions['accept'], frame['readyHint'])

    def test_native_review_after_an_edit(self):
        """Measure the actual Windows controls, including the wrapped footer."""
        import os
        import sys
        if sys.platform != 'win32':
            self.skipTest('Requires Windows Forms')
        path = os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell',
                            'v1.0', 'powershell.exe')
        env = dict(os.environ)
        env.pop('COLVIA_FORM_ICON', None)
        for language in ('ko', 'en'):
            for editable in (True, False):
                for frame in self._edited_frames(language, editable):
                    with self.subTest(language=language, editable=editable, section=frame['progress']):
                        self._check_native_footer(path, env, language, frame)

    def _check_native_footer(self, path, env, language, frame):
        args = [path, '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', '']
        with patch.object(window, 'ui_language', return_value=language):
            argv = window._windows_review_command(args)
        source = base64.b64decode(argv.preamble[:-1], validate=True).decode('utf-8')
        seam = '            Start-Sleep -Milliseconds 15'
        self.assertEqual(source.count(seam), 1)
        self.assertEqual(source.count('$form.Show()'), 1)
        check = r"""
            if ($null -ne $preview -or $null -ne $form.AcceptButton -or $script:answer) {
                throw 'unexpected automatic decision'
            }
            $confirm=@($foot.Controls | Where-Object {$_.Tag -eq 'accept'})
            if ($form.CancelButton.Tag -ne 'cancel' -or $confirm.Count -ne 1 -or !$confirm[0].Enabled) {
                throw 'incorrect decision'
            }
            if ($foot.Controls.Count -ne $frame.actions.Count) {throw 'missing action'}
            for ($i=0; $i -lt $frame.actions.Count; $i++) {
                $c=$foot.Controls[$i]
                if ($c.Tag -cne $frame.actions[$i][0] -or $c.Text -cne $frame.actions[$i][1]) {
                    throw 'incorrect action'
                }
            }
            foreach ($size in @(@(824,514),@(608,432),@(960,660),@(824,514),@(540,400))) {
                $form.ClientSize=[Drawing.Size]::new($size[0],$size[1])
                [Windows.Forms.Application]::DoEvents()
                if ($body.ClientSize.Height -lt 3*$body.Font.Height) {throw 'collapsed review'}
                if ($foot.Bottom -ne $form.ClientSize.Height -or $root.Bottom -gt $foot.Top) {
                    throw 'footer outside client area'
                }
                foreach ($c in $foot.Controls) {
                    if (!$foot.ClientRectangle.Contains($c.Bounds)) {throw 'clipped action'}
                    foreach ($d in $foot.Controls) {
                        if ($c -ne $d -and $c.Bounds.IntersectsWith($d.Bounds)) {throw 'overlap'}
                    }
                }
            }
            if ($script:answer) {throw 'resize confirmed the copy'}
            $form.CancelButton.PerformClick()
            if ($script:answer -ne 'cancel') {throw 'cancel failed'}
"""
        source = source.replace(seam, check).replace(
            '$form.Show()', '$form.ShowInTaskbar=$false; $form.Opacity=0; $form.Show()')
        cmd = transport.windows_window_transport(args, source, window.WINDOW_ERROR)
        size = 1 + len(subprocess.list2cmdline(cmd).encode('utf-16-le')) // 2
        self.assertLessEqual(size, transport.WIN32_COMMAND_LIMIT)
        proc = subprocess.run(cmd, input=cmd.preamble + json.dumps(frame).encode('ascii') + b'\n',
                              capture_output=True, timeout=60, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr[:600])
        self.assertEqual(json.loads(proc.stdout)['action'], 'cancel')

    def test_corrupt_action_is_not_mistaken_for_dismissal_or_consent(self):
        class Child:
            stdin = io.BytesIO()
            stdout = io.BytesIO(b'{"action":["accept"],"values":[],"selected":[]}\n')

            def wait(self, timeout):
                return 0

        @contextmanager
        def start(*args, **kwargs):
            yield Child()

        with patch.object(window, '_launch', return_value=(['fixed'], None)), \
                patch.object(window.subprocess, 'Popen', start), window.local_window() as ask:
            with self.assertRaisesRegex(RecordError, INTAKE_ERROR):
                ask(screen('Review', '', actions=(('accept', 'Accept'),)))
