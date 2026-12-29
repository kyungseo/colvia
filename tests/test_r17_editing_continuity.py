"""Recovery keeps the draft, never a pending edit action or a private search string."""

import shutil
import subprocess
import unittest
from unittest.mock import patch

from colvia.platforms.windows_copy_review import _WINDOWS_SOURCE
from colvia.pseudonym_chat import review
from colvia.pseudonym_chat_window import WINDOW, WindowInterrupted, response
from colvia.pseudonym_document import Document, indices


class EditingContinuity(unittest.TestCase):
    def test_resume_restores_search_navigation_without_replaying_the_edit(self):
        for lang in ('en', 'ko'):
            doc = Document('First line\nMeadow Lantern\nSecond line\nBlue Lake', lang)
            original = doc.text
            seen = []
            actions = ('names', 'lookUp', 'pickName', 'options', 'aliasOne',
                       'interrupted', 'resume', 'nextName', 'undo', 'cancel')

            def send(page):
                action = actions[len(seen)]
                seen.append(page)
                if action == 'interrupted':
                    self.assertNotEqual(doc.text, original)
                    raise WindowInterrupted(WINDOW)
                if action == 'resume':
                    self.assertEqual('recover', page['mode'])
                    self.assertNotIn('Meadow', str(page))
                if action == 'nextName':
                    self.assertEqual(seen[5]['text'], page['text'])
                    self.assertTrue(page['locate'])
                    self.assertEqual(*page['focus'])
                    self.assertGreater(page['focus'][0], 0)
                    self.assertIn('undo', dict(page['actions']))
                if action == 'undo':
                    self.assertEqual('Blue Lake', doc.text[slice(*indices(doc.text, *page['focus']))])
                if action == 'cancel':
                    self.assertEqual(original, doc.text)
                start, end = page['focus'] if action == 'options' else (0, int(action == 'pickName'))
                text = 'Meadow Lantern\nBlue Lake\nUnknownQuery' if action == 'lookUp' else ''
                return response(page, dict(action=action, start=start, end=end, all=False, text=text))

            with patch('colvia.ui_language.ui_language', return_value=lang):
                self.assertFalse(review(doc, send))
            self.assertEqual(len(actions), len(seen))
            self.assertNotIn('UnknownQuery', str(vars(doc)))

    def test_word_selection_is_cleared_after_every_handle_creation(self):
        shell = shutil.which('pwsh') or shutil.which('powershell')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        self.assertIn('$script:doc=[ColviaReviewText]::new()', _WINDOWS_SOURCE)
        self.assertNotIn('$doc.AutoWordSelection =', _WINDOWS_SOURCE)
        self.assertIn("$doc.ReviewSelection=($frame.mode -ceq 'review')", _WINDOWS_SOURCE)
        start = _WINDOWS_SOURCE.index('public sealed class ColviaReviewText')
        end = _WINDOWS_SOURCE.index('public sealed class ColviaReviewInput', start)
        script = r"""
$ErrorActionPreference='Stop'
Add-Type -TypeDefinition @'
using System;
public struct Message {
    public int Msg, Operation, Mask;
    public IntPtr WParam;
    public static Message Create(IntPtr h, int msg, IntPtr op, IntPtr mask) {
        return new Message { Msg=msg, Operation=op.ToInt32(), Mask=mask.ToInt32() };
    }
}
public class RichTextBox {
    public IntPtr Handle=IntPtr.Zero;
    public int Options, Initial, SelectionLength, BeforeNative, Calls;
    public void DeselectAll() { SelectionLength=0; }
    public void Press(int msg, int keys) {
        Message m = new Message { Msg=msg, WParam=new IntPtr(keys) };
        WndProc(ref m);
    }
    public void Recreate(int flags) { Initial=flags; OnHandleCreated(EventArgs.Empty); }
    protected virtual void OnHandleCreated(EventArgs e) { Options=Initial; }
    protected virtual void WndProc(ref Message m) {
        if (m.Msg!=0x044D) { BeforeNative=SelectionLength; Calls++; return; }
        if (m.Operation!=3) throw new Exception("Unexpected edit operation");
        Options &= m.Mask;
    }
}
""" + _WINDOWS_SOURCE[start:end] + """
'@
$doc=[ColviaReviewText]::new()
foreach ($bits in 0,1,0x940,0x941) {
    $doc.Recreate($bits)
    if ($doc.Options -ne ($bits -band (-bnot 1))) { throw 'Changed unrelated options' }
}
foreach ($review in $false,$true) {
    $doc.ReviewSelection=$review
    foreach ($step in @(@(0x0201,1),@(0x0201,5),@(0x0201,9),@(0x0204,2),@(0x0203,1),@(0x0200,1),@(0x0202,0))) {
        $doc.SelectionLength=7
        $doc.Calls=0
        $doc.Press($step[0],$step[1])
        $expected=if ($review -and $step[0] -eq 0x0201 -and $step[1] -eq 1) { 0 } else { 7 }
        if ($doc.BeforeNative -ne $expected -or $doc.Calls -ne 1) { throw 'Unexpected selection before native processing' }
    }
}
'checked'
"""
        result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', script],
                                text=True, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'checked')
