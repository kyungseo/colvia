"""Exercise the review renderer boundary without sending user data to the shell."""

from contextlib import contextmanager
import io
import json
import subprocess
import unittest
from unittest.mock import patch

from colvia import pseudonym_review_window as window
from colvia.codec import RecordError
from colvia.pseudonym_intake import INTAKE_ERROR
from colvia.pseudonym_review_session import screen


class ReviewInputTests(unittest.TestCase):
    def test_static_program_fits_createprocess_with_a_long_system_path(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language), patch.object(window, 'ui_language', return_value=language):
                path = 'C:\\' + 'w' * 230 + '\\powershell.exe'
                args = [path, '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', 'unused']
                call = window._windows_review_command(args)
                self.assertEqual(call[:-1], args[:-2] + ['-Command'])
                self.assertEqual(call[-1], "$colviaLanguage = '" + language + "'\n" + window._WINDOWS)
                size = 1 + len(subprocess.list2cmdline(call).encode('utf-16-le')) // 2
                self.assertLess(size, 0.9 * window._WIN32_COMMAND_LIMIT)
                with patch.object(window, '_WIN32_COMMAND_LIMIT', size - 1):
                    with self.assertRaisesRegex(RecordError, window.WINDOW_ERROR):
                        window._windows_review_command(args)
                with patch.object(window, '_WIN32_COMMAND_LIMIT', size):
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

    def test_native_review_after_an_edit(self):
        """Measure the actual Windows controls, including the wrapped footer."""
        import os
        import sys
        if sys.platform != 'win32':
            self.skipTest('Requires Windows Forms')
        path = os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell',
                            'v1.0', 'powershell.exe')
        actions = (('names', '이름 바꾸기'), ('find', '직접 가리기'), ('auto', '자동 가림 내역'),
                   ('changes', '바뀐 위치 보기'), ('undo', '마지막 가림 변경 취소'),
                   ('next', '다음 확인할 구간'))
        body = 'Example text to be reviewed.\n' * 400
        draft = screen('가명 사본 미리보기', '가림 추가 1곳\n바뀐 내용을 확인하세요.', body,
                       actions=actions, require_end=True)
        draft.update(cards=[['1', body]], changedCards=[True], below='Review\nthis section',
                     progress='Section 1 of 3\nCheck this section')
        with patch.object(window, 'ui_language', return_value='ko'):
            cmd = window._windows_review_command(
                [path, '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', ''])
        seam = '            Start-Sleep -Milliseconds 15'
        self.assertEqual(cmd[-1].count(seam), 1)
        check = r"""
            if ($script:reached) {
                if ($preview.Enabled) { $script:answer='cancel' }
                elseif (++$script:waits -gt 60) {throw 'end unreachable'}
                continue
            }
            if ($preview.Enabled -or $null -ne $form.AcceptButton) {throw 'early advance'}
            foreach ($size in @(@(824,514),@(608,432),@(960,660),@(824,514))) {
                $form.ClientSize=[Drawing.Size]::new($size[0],$size[1])
                [Windows.Forms.Application]::DoEvents()
                if ($body.ClientSize.Height -lt 3*$body.Font.Height) {throw 'collapsed review'}
                if ($foot.Controls.Count -ne 7) {throw 'missing action'}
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
            $form.ClientSize=[Drawing.Size]::new(540,400)
            $body.Focus() | Out-Null
            $body.Select($body.TextLength,0)
            $body.ScrollToCaret()
            $script:reached=$true
            $script:waits=0
"""
        cmd[-1] = cmd[-1].replace(seam, check).replace(
            '$form.Show()', '$form.ShowInTaskbar=$false; $form.Opacity=0; $form.Show()')
        proc = subprocess.run(cmd, input=json.dumps(window._review_frame(draft)).encode('ascii')+b'\n',
                              capture_output=True, timeout=60)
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
