"""Windows reading-position transitions without creating WinForms controls."""

import shutil
import subprocess
import unittest

from colvia.platforms.windows_copy_review import _WINDOWS_SOURCE
from test_native_copy_review_continuation import windows_function


class WindowsReadingPositionTests(unittest.TestCase):
    def test_copy_instructions_and_reopened_copies_use_their_own_coordinates(self):
        retire = windows_function('Retire')
        self.assertIn('Anchor=[ColviaReadingPosition]::Capture($doc)', retire)
        self.assertIn('Visible=(ReadingOffset $doc $frame.text)', retire)
        position = windows_function('PositionFrame')
        self.assertLess(position.index('$pane.AutoScrollPosition=[Drawing.Point]::new(0,$copyPosition.PaneY)'),
                        position.index('::Restore($doc,$anchor)'))
        self.assertLess(position.index('::Restore($doc,$anchor)'), position.index('$surface.Refresh()'))
        self.assertIn('$null -eq $anchor -and (!$reused -or $n -or $frame.locate)', position)
        self.assertIn('} elseif ($copyFromApproved -and $approvedReading) {', windows_function('CopyPosition'))
        self.assertIn('$position.Anchor=$approvedReading.Visible', windows_function('CopyPosition'))
        self.assertIn("$script:copyFromApproved=$frame.mode -ceq 'approved' -and $result.action -ceq 'copy'",
                      windows_function('Advance'))
        self.assertIn('$a=$b=ReadingOffset $doc $frame.text', windows_function('Decide'))
        self.assertIn('::Restore($body,(ReadingOffset $doc $frame.text))', windows_function('ShowOwned'))

    def test_reflow_and_preview_focus_use_a_single_final_reading_position(self):
        shell = shutil.which('pwsh') or shutil.which('powershell')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        script = '\n'.join(map(windows_function, ('CopyCode', 'CopyPosition', 'PositionFrame'))) + r"""
$ErrorActionPreference='Stop'
Add-Type 'public class ColviaReadingPosition { public static int Anchor=-1; public static void Restore(object ignored, int anchor) { Anchor=anchor; } }'
$script:copyAnchors=@{'0123456789ab'=@{Anchor=18;Visible=62;PaneY=31;Width=500;Top=25}}
$script:copyFromApproved=$true
$script:frame=@{mode='approved';title='Copy on this device  ·  synthetic.docx  ·  0123456789ab';focus=@(93,93)}
$script:doc=[pscustomobject]@{Width=500;Top=25;SelectionLength=0;Focuses=0;CaretScrolls=0}
$doc | Add-Member ScriptMethod Focus { $this.Focuses++; [ColviaReadingPosition]::Anchor=-1 }
$doc | Add-Member ScriptMethod ScrollToCaret { $this.CaretScrolls++; [ColviaReadingPosition]::Anchor=-2 }
$doc | Add-Member ScriptMethod Select { param($a,$n) $this.SelectionLength=$n }
$script:pane=@{AutoScrollPosition=[Drawing.Point]::Empty}
$script:surface=[pscustomobject]@{AnchorAtPaint=-1}
$surface | Add-Member ScriptMethod Refresh { $this.AnchorAtPaint=[ColviaReadingPosition]::Anchor }
$position=CopyPosition $frame
PositionFrame $position
if ($doc.Focuses -ne 1 -or $doc.CaretScrolls -or $surface.AnchorAtPaint -ne 18 -or $pane.AutoScrollPosition.Y -ne 31) {throw 'saved viewport order'}
$pane.AutoScrollPosition=[Drawing.Point]::Empty
$doc.Width=420
$position=CopyPosition $frame
if ($position.Anchor -ne 62 -or $position.PaneY) {throw 'reflow must use visible text'}
$position=CopyPosition @{mode='clipboard'}
if ($position.Anchor -ne 62 -or $position.PaneY) {throw 'copy guidance must use visible text'}
$script:copyFromApproved=$false
if ($null -ne (CopyPosition @{mode='clipboard'}).Anchor) {throw 'follow-up inherited old offset'}
$position=CopyPosition @{mode='approved'; title='Preview without a copy ID'; focus=@(8,8)}
if ($approvedReading -or $position.Anchor -ne 8) {throw 'unidentified copy inherited old offset'}
$script:tree=$true
$script:frame=@{mode='review';locate=$true;focus=@(62,62)}
function DescribeSelection { }
PositionFrame
if ($doc.CaretScrolls -or $surface.AnchorAtPaint -ne 62) {throw 'review switched to the caret before paint'}
'checked'
"""
        result = subprocess.run(
            [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'checked')

    def test_reading_offset_samples_the_viewport_and_keeps_utf16_boundaries(self):
        shell = shutil.which('pwsh') or shutil.which('powershell')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        start = _WINDOWS_SOURCE.index('public static class ColviaReadingPosition {')
        end = _WINDOWS_SOURCE.index('public sealed class ColviaShortcut', start)
        script = r"""
$ErrorActionPreference='Stop'
$ordinal=[StringComparison]::Ordinal
Add-Type -TypeDefinition @'
using System;
using System.Drawing;
using System.Runtime.InteropServices;
public sealed class RichTextBox {
 public bool Visible=true, IsHandleCreated=true;
 public string Text;
 public int Top, AtIndex, LastY=-1;
 public Size ClientSize=new Size(100, 20);
 public IntPtr Handle=IntPtr.Zero;
 public int TextLength { get { return Text.Length; } }
 public int GetLineFromCharIndex(int index) { throw new Exception("Unexpected scrolling"); }
 public int GetCharIndexFromPosition(Point p) { LastY=p.Y; return AtIndex; }
}
""" + _WINDOWS_SOURCE[start:end] + "\n'@\n" + '\n'.join(map(windows_function, ('Boundary', 'ReadingOffset'))) + r"""
$body=[RichTextBox]::new()
$body.Text='Abcd'+[char]::ConvertFromUtf32(0x1F33F)+'efgh'
$body.AtIndex=5
$body.Top=-10
if (([ColviaReadingPosition]::Capture($body)) -ne 5 -or $body.LastY -ne 2) {throw 'inner viewport'}
if ((ReadingOffset $body $body.Text) -ne 4 -or $body.LastY -ne 12) {throw 'visible UTF-16 boundary'}
$body.AtIndex=6
$body.Top=24
if ((ReadingOffset $body $body.Text) -ne 6 -or $body.LastY -ne 2) {throw 'unclipped body'}
$body.Top=-200
if ((ReadingOffset $body $body.Text) -ne 6 -or $body.LastY -ne 19) {throw 'body bounds'}
$body.LastY=-1
if ((ReadingOffset $body 'different body') -ne 0 -or $body.LastY -ne -1) {throw 'text identity'}
$body.Visible=$false
if ((ReadingOffset $body $body.Text) -ne 0 -or $body.LastY -ne -1) {throw 'hidden body'}
'checked'
"""
        result = subprocess.run(
            [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'checked')
