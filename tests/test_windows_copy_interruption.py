"""Exercise the Windows review transport and hit testing without creating a window."""
import base64
from contextlib import contextmanager
import io
import json
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from colvia import pseudonym_chat_window as native
from colvia.codec import RecordError
from colvia.platforms.windows_copy_review import WINDOWS, _WINDOWS_SOURCE
from colvia.pseudonym_chat import review
from colvia.pseudonym_document import Document


def reply(action, **overrides):
    body = dict(action=action, start=0, end=0, all=False, text='')
    return (json.dumps({**body, **overrides}) + '\n').encode()


@contextmanager
def windows_client(lang, *scripts):
    """Pass the real wire data through a pair of in-memory pipes per child."""
    events = []
    scripts = iter(scripts)

    class Input(io.BytesIO):
        def write(self, data):
            if self.tell() == 0:
                program = "$colviaLanguage = '" + lang + "'\n" + WINDOWS
                if data != base64.b64encode(program.encode('utf-8')) + b'\n':
                    raise AssertionError('First write must be the pinned program alone')
            else:
                events.append(json.loads(data))
            return super().write(data)

    class BrokenOutput:
        def readline(self, size):
            raise BrokenPipeError()

    @contextmanager
    def open_child(*args, **kwargs):
        stream, code = next(scripts)

        class Child:
            stdin = Input()
            stdout = BrokenOutput() if stream is None else io.BytesIO(stream)

            def wait(self, timeout):
                if code is None and not self.stdin.closed:
                    raise subprocess.TimeoutExpired("child", timeout)
                return code

        yield Child()

    exe = 'C:\\' + 'w' * 255 + '\\WindowsPowerShell\\v1.0\\powershell.exe'
    call = [exe, '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', 'unused']
    with patch.object(native.sys, 'platform', 'win32'), patch.object(native, '_command', return_value=(call, None, {})), \
            patch.object(native.subprocess, 'Popen', open_child), patch('colvia.ui_language.ui_language', return_value=lang):
        with native.window(lang) as send:
            yield send, events


class ReviewInterruptionTests(unittest.TestCase):
    def test_only_explicit_resume_can_restore_the_last_edit_once(self):
        for lang in ('ko', 'en'):
            for action in ('resume', 'cancel', 'double'):
                with self.subTest(language=lang, action=action):
                    doc = Document('SummerLeaf', lang)
                    again = reply('resume') + reply('approve') if action == 'resume' else reply(
                        'cancel' if action == 'cancel' else 'resume')
                    with windows_client(lang, (reply('alias', end=10), 7), (again, 7)) as (send, events):
                        if action == 'double':
                            with self.assertRaises(RecordError) as caught:
                                review(doc, send)
                            self.assertNotIsInstance(caught.exception, native.WindowInterrupted)
                        else:
                            self.assertEqual(review(doc, send), action == 'resume')
                    modes = ['review', 'review', 'recover']
                    self.assertEqual([p['mode'] for p in events], modes + ([] if action == 'cancel' else ['review']))
                    prompt = events[2]
                    self.assertEqual([a for a, _ in prompt['actions']], ['resume', 'cancel'])
                    self.assertNotIn(doc.code, str(prompt))
                    self.assertNotIn('SummerLeaf', str(prompt))
                    self.assertEqual(len(doc.history), 1)
                    if action != 'cancel':
                        self.assertEqual(events[-1]['text'], doc.text)
                        self.assertEqual(*events[-1]['focus'])
                        self.assertNotIn('SummerLeaf', doc.text)

    def test_cancel_approval_and_errors_do_not_reopen(self):
        for raw, code in ((reply('cancel'), 0), (reply('approve'), 0), (b'', 1),
                          (b'{', 7), (b'{}\n', 7), (reply('resume'), 0), (b'', None), (None, 1)):
            with self.subTest(raw=raw, code=code), windows_client('en', (raw, code)) as (send, events):
                doc = Document('SummerLeaf', 'en')
                if raw in (reply('approve'), reply('cancel')):
                    self.assertEqual(review(doc, send), raw == reply('approve'))
                else:
                    with self.assertRaises(RecordError) as caught:
                        review(doc, send)
                    self.assertNotIsInstance(caught.exception, native.WindowInterrupted)
                self.assertEqual([p['mode'] for p in events], ['review'])

    def test_broken_pipe_still_requires_a_choice(self):
        with windows_client('ko', (None, 7), (reply('cancel'), 0)) as (send, events):
            self.assertFalse(review(Document('SummerLeaf', 'ko'), send))
        self.assertEqual([p['mode'] for p in events], ['review', 'recover'])

    def test_oversized_response_or_an_explicit_discard_cannot_resume(self):
        raw = reply('alias', end=10) + reply('cancel') + reply('discard')
        with windows_client('ko', (raw, 0)) as (send, events):
            self.assertFalse(review(Document('SummerLeaf', 'ko'), send))
        self.assertEqual([p['mode'] for p in events], ['review', 'review', 'discard'])
        with patch.object(native, 'REPLY_LIMIT', 128), windows_client(
                'en', (b' ' * 128 + reply('approve'), 0)) as (send, events):
            with self.assertRaises(RecordError) as caught:
                review(Document('SummerLeaf', 'en'), send)
            self.assertNotIsInstance(caught.exception, native.WindowInterrupted)
        self.assertEqual([p['mode'] for p in events], ['review'])

    def test_replacement_client_cannot_receive_the_document_before_prompt(self):
        with windows_client('en', (b'', 7)) as (send, events):
            with self.assertRaises(native.WindowInterrupted):
                send({'mode': 'review'})
            with self.assertRaises(RecordError):
                send({'mode': 'review'})
        self.assertEqual(events, [{'mode': 'review'}])

    def test_other_views_never_request_a_new_client_or_repeat_a_write(self):
        for mode in ('discard', 'confirmSave', 'approved', 'clipboard', 'write', 'location',
                     'paste', 'restored', 'recover', 'done', 'reveal', 'batch', 'restoreCandidate'):
            with self.subTest(mode=mode), windows_client('ko', (b'', 7)) as (send, events):
                with self.assertRaises(RecordError) as caught:
                    send({'mode': mode})
                self.assertNotIsInstance(caught.exception, native.WindowInterrupted)
                self.assertEqual(events, [{'mode': mode}])

    def test_malformed_resume_never_reopens_the_document(self):
        for wrong in (dict(all=True), dict(end=1), dict(text='stale')):
            with self.subTest(reply=wrong), windows_client('ko', (b'', 7), (reply('resume', **wrong), 0)) as (send, events):
                with self.assertRaises(RecordError):
                    review(Document('SummerLeaf', 'ko'), send)
                self.assertEqual([p['mode'] for p in events], ['review', 'recover'])


class WindowsMarkerTests(unittest.TestCase):
    def test_review_command_line_in_both_languages(self):
        for lang in ('ko', 'en'):
            with windows_client(lang) as _:
                argv, _ = native.launch(lang)
            self.assertEqual('-Command', argv[-2])
            self.assertNotIn(WINDOWS, argv[-1])
            source = "$colviaLanguage = '" + lang + "'\n" + WINDOWS
            self.assertEqual(base64.b64encode(source.encode('utf-8')) + b'\n', argv.preamble)
            self.assertLess(1 + len(subprocess.list2cmdline(argv).encode('utf-16-le')) // 2, 32767)

    def test_tokens_match_and_only_marker_and_frame_checks_run(self):
        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell unavailable')
        program = r"""
$ErrorActionPreference = 'Stop'
function Parse($raw) {
    $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($raw))
    $tokens = $errors = $null
    $ast = [Management.Automation.Language.Parser]::ParseInput($text, [ref]$tokens, [ref]$errors)
    if ($errors.Count) { throw $errors[0] }
    return @{ast=$ast;tokens=$tokens}
}
function TokenList($tokens) {
    $previous = $null
    foreach ($token in $tokens) {
        if ($token.Kind -ne 'NewLine' -or $previous -ne 'NewLine') {
            '{0}|{1}|{2}' -f $token.Kind,$token.TokenFlags,$token.Text
        }
        $previous=$token.Kind
    }
}
$source=Parse ([Console]::In.ReadLine())
$compact=Parse ([Console]::In.ReadLine())
$original=@(TokenList $source.tokens)
$actual=@(TokenList $compact.tokens)
if ($original.Count -ne $actual.Count) { throw 'different token count' }
for ($i=0; $i -lt $original.Count; $i++) {
    if (![string]::Equals($original[$i],$actual[$i],[StringComparison]::Ordinal)) {
        throw ('different token at ' + $i)
    }
}
$ast=$compact.ast
$ordinal=[StringComparison]::Ordinal
foreach ($name in 'Boundary','ValidRange','CheckFrame','ClearTarget','DescribeSelection','SelectionKind','MatchTree','SelectNode','SelectMarker','SameActions','SameReview','Decide','AllowsAction','RejectPointer','RecordAction','Reply','PinActions','ResetHistory','DispatchHistory','ResumeHistory','ReviewKey','FindKey','ArrangeToolbar','PrimaryToolbarActions','ToolbarActions','FitToolbar','PaintSymbols','Advance','IsOwned','L') {
    $def = $ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
            $n.Name -ceq $name}, $true)
    . ([scriptblock]::Create($def.Extent.Text))
}
$frame = @{mode='recover';text='Resume?';title='Review';hint='Local';marks=@();focus=@(0,0)
           actions=@(@('resume','Continue'),@('cancel','Discard'))}
CheckFrame $frame
foreach ($id in 'approve','copyNow','save','back','cancel') {
    $frame.actions[0][0]=$id
    $rejected=$false
    try { CheckFrame $frame } catch { $rejected=$true }
    if (!$rejected) { throw 'invalid recovery action accepted' }
}
$frame.actions=,@('cancel','Discard')
$rejected=$false
try { CheckFrame $frame } catch { $rejected=$true }
if (!$rejected) { throw 'missing resume' }
$doc=[pscustomobject]@{SelectionLength=0; TextLength=7; Font=@{Height=12}; picked=''; ScrollOffset=0}
$doc | Add-Member ScriptMethod GetCharIndexFromPosition {param($at) $at+$this.ScrollOffset}
$doc | Add-Member ScriptMethod GetPositionFromCharIndex {param($i) @{X=10*($i-$this.ScrollOffset); Y=5}}
$doc | Add-Member ScriptMethod Select {param($at,$n) $this.picked="$at/$n"}
function TestHit($x,$y,$at,$button,$expected) {
    $doc.picked=''
    SelectMarker @{X=$x;Y=$y;Location=$at;Button=$button}
    if ($doc.picked -ne $expected) { throw "bad hit $kind $x $y" }
}
foreach ($kind in 'alias','mask','uncertain','conflict','pending','excepted','kept','disclosed') {
    $frame.marks=,@(2,5,$kind)
    TestHit 20 5 2 Left '2/3'
    TestHit 49 16 5 Left '2/3'
    TestHit 50 5 4 Left ''
    TestHit 19 5 2 Left ''
    TestHit 21 17 2 Left ''
    TestHit 21 4 2 Left ''
    TestHit 21 5 2 Right ''
    $doc.SelectionLength=1
    TestHit 21 5 2 Left ''
    $doc.SelectionLength=0
}
# A menu may leave the old selection alive through a plain mouse click.
$doc | Add-Member NoteProperty SelectionStart 0
$frame.mode='review'
$frame.marks=,@(2,5,'pending')
$doc.SelectionLength=1
function PressHit($from,$to,$expected,$extend=$false) {
    $doc.picked=''
    $hit=$to-$doc.ScrollOffset
    SelectMarker @{X=10*$hit;Y=5;Location=$hit;Button='Left'} @{Index=$from;Extend=$extend}
    if ($doc.picked -ne $expected) { throw "unexpected review target $from $to $expected" }
}
PressHit 6 6 '0/0'
PressHit 3 3 '2/3'
PressHit 3 6 '0/0'
PressHit 6 6 '' $true
$doc.SelectionLength=3
$doc.SelectionStart=2
PressHit 2 5 ''
PressHit 5 2 ''
$doc.SelectionLength=0
# The same viewport coordinate now points into the marker after scrolling.
$doc.ScrollOffset=2
PressHit 1 3 ''
$doc.ScrollOffset=0
$frame.mode='recover'
foreach ($kind in 'warning','heading') {
    $frame.marks=,@(2,5,$kind)
    TestHit 21 5 2 Left ''
}
$frame.text="First`n`nLast"
$doc.TextLength=$frame.text.Length
foreach ($mode in 'nameHits','batch') {
    $frame.mode=$mode
    TestHit 10 5 1 Left '0/5'
    TestHit 30 5 3 Right ''
    TestHit 60 5 6 Left ''
    TestHit 80 5 8 Left '7/4'
}
$json=[pscustomobject]@{}
$json | Add-Member ScriptMethod Serialize {param($value) ConvertTo-Json -InputObject $value -Compress -Depth 30}
$frame=@{mode='review';text='Sample';title='Review';hint='Hint';status='before';
         focus=@(0,1);marks=,@(0,1,'alias');groups=,@('Group',@(@(0,1,'First')));
         actions=@(@('next','Next'),@('cancel','Close'));findOriginal=$false;locate=$false}
$next=$frame.Clone()
$next.focus=@(1,3)
$next.status='after'
if (!(SameReview $next)) { throw 'cannot navigate in an unchanged document' }
$search=$next.Clone()
$search.findOriginal=$true
$search.actions=$next.actions + ,@('returnSearch','Return')
if (!(SameReview $search)) { throw 'lost the document when opening search' }
$search.locate=$true
$search.focus=@(1,1)
if (!(SameReview $search)) { throw 'lost the reading position' }
$search.actions=$search.actions + ,@('approve','Approve')
if (SameReview $search) { throw 'added approval via search' }
$changes=@{mode='approved';text='sample';title='Updated';hint='Warning';
           actions=,@('cancel','Close');marks=,@(0,1,'mask');
           groups=,@('Group',@(@(0,1,'Other')));extra=$false}
foreach ($key in $changes.Keys) {
    $changed=$next.Clone()
    $changed[$key]=$changes[$key]
    if (SameReview $changed) { throw ('stale panel for ' + $key) }
}
$doc=[pscustomobject]@{SelectionStart=1;SelectionLength=2;SelectedText='am'}
$form=@{CancelButton=$null}
$timer=[pscustomobject]@{}
$timer | Add-Member ScriptMethod Start {}
class ReviewTestSystem {
    static [int]$DoubleClickTime=100000
}
$sys=[ReviewTestSystem]
function ShowStatus($message) { $script:status=$message }
$script:reused=$true
$frame.actions=@(@('next','Next'),@('previous','Previous'),@('cancel','Close'),@('approve','Approve'),
 @('undo','Undo'),@('redo','Redo'),@('search','Copy'),@('searchOriginal','Original'))
Decide @{Tag='next'}
if ($script:answer.action -cne 'next') { throw 'first navigation blocked' }
Decide @{Tag='previous'}
if ($script:answer.action -cne 'next') { throw 'queued click replaced its reply' }
$script:answer=$null
$script:busy=$true
Decide @{Tag='next'}
if ($script:answer) { throw 'click while awaiting a frame' }
$script:busy=$false
foreach ($action in 'previous','approve','cancel','undo','searchOriginal') {
    $script:status=$null
    Decide @{Tag=$action}
    if ($script:answer -or !$script:status) { throw ('unguarded follow-up: ' + $action) }
}
Decide @{Tag='next'}
if ($script:answer.action -cne 'next') { throw 'same navigation blocked' }
$script:answer=$null
$script:reused=$false
Decide @{Tag='next'}
if ($script:answer) { throw 'repeated navigation passed on rebuilt view' }
Decide @{Tag='cancel'} $true
if ($script:answer.action -cne 'cancel') { throw 'keyboard close blocked' }
$script:answer=$null
Decide @{Tag='redo';Enabled=$false} $true
Decide @{Tag='save'} $true
if ($script:answer) { throw 'disabled or unoffered action dispatched' }

$frame.text='합계 12.5% 🌷'
$frame.actions+=,@('alias','Alias')
$frame.actions+=,@('options','Change this')
$options=@{Enabled=$false}
$guide=L '바꿀 글을 드래그하거나 강조된 글을 클릭하세요.' 'Drag to select text to change, or click highlighted text.'
$labels=@{'3/5'=(L '가명' 'Pseudonym')}
$query=@{Text=''}
$tree=[pscustomobject]@{SelectedNode=$null;TopNode='reading';Visible=$true;Focused=$false;Paints=0}
$tree | Add-Member ScriptMethod Invalidate { $this.Paints++ }
$collapsedParent=@{IsExpanded=$false}
$openParent=@{IsExpanded=$true}
$seenRow=@{Tag=@(3,8,'Line 1 · Percentage to check in context “12.5…”');IsVisible=$true;Parent=$openParent}
$hiddenRow=@{Tag=@(1,2,'Line 1 · Amount to check in context');IsVisible=$false;Parent=$collapsedParent}
$seenAmount=@{Tag=@(0,2,'Line 1 · Amount to check in context');IsVisible=$true;Parent=$openParent}
$treePlaces=@{'3/8'=$seenRow;'1/2'=$hiddenRow;'0/2'=$seenAmount}
$selectedPlace=$null
$doc=[pscustomobject]@{Body=$frame.text;SelectionStart=0;SelectionLength=0;SelectedText='';Scrolled=$false}
$doc | Add-Member ScriptMethod Select {
    param($start,$len)
    $this.SelectionStart=$start; $this.SelectionLength=$len; $this.SelectedText=$this.Body.Substring($start,$len)
}
$doc | Add-Member ScriptMethod ScrollToCaret { $this.Scrolled=$true }
$doc | Add-Member ScriptMethod Focus {}
$doc | Add-Member ScriptMethod GetCharIndexFromPosition { param($point) 0 }
DescribeSelection
if ($options.Enabled -or $status -cne $guide) { throw 'empty selection offered a change' }
SelectNode $seenRow
$expected=L '비율 · 본문 1행 4번째 문자에서 시작' 'Percentage · Line 1, character 4'
if (!$options.Enabled -or $status -cne $expected -or $answer -or $tree.SelectedNode -ne $seenRow) {
    throw 'list action lost the exact row or opened another action'
}
$doc.Select(0,2)
DescribeSelection
$expected=L '금액 · 본문 1행 1번째 문자에서 시작' 'Amount · Line 1, character 1'
if ($status -cne $expected -or $tree.SelectedNode -ne $seenAmount -or $tree.TopNode -cne 'reading') {
    throw 'body selection failed to change the selected child in place'
}
$doc.Select(1,1)
DescribeSelection
if ($selectedPlace -ne $hiddenRow -or $tree.SelectedNode -or $collapsedParent.IsExpanded -or
    $tree.TopNode -cne 'reading') { throw 'body selection expanded or moved the list' }
$doc.Select(3,2)
DescribeSelection
$expected=L '본문 1행 선택' 'Line 1 selected'
if (!$options.Enabled -or $status -cne $expected) { throw 'unmarked selection lacks line feedback' }
$doc.Select(2,1)
DescribeSelection
if ($options.Enabled -or $status -cne $guide) { throw 'whitespace selection offered a change' }
SelectNode @{Tag=@(3,8,'Result')}
Decide @{Tag='alias'} $true
if (!$doc.Scrolled -or $doc.SelectedText -cne '12.5%' -or $script:answer.action -cne 'alias' -or
    $script:answer.start -ne 3 -or $script:answer.end -ne 8) { throw 'list item did not select an editable range' }
$script:answer=$null
$group=@{Tag=$null}
$tree.Focused=$true
$tree.SelectedNode=$group
SelectNode $group
Decide @{Tag='alias'} $true
if ($doc.SelectionLength -or $script:answer -or $selectedPlace -or $tree.SelectedNode -ne $group) {
    throw 'group header authorized an edit or lost keyboard focus'
}

function Box($width) {
    $box=[pscustomobject]@{PreferredSize=@{Width=$width}; PreferredHeight=20; Bounds=@(); Size=$null;
                          ClientSize=@{Width=0;Height=0}; Width=0; Height=0; Visible=$true; Enabled=$true}
    $box | Add-Member ScriptMethod SetBounds {
        param($x,$y,$w,$h)
        $this.Bounds=@($x,$y,$w,$h); $this.Width=$w; $this.Height=$h
        $this.ClientSize=@{Width=$w-2;Height=$h-2}
    }
    $box
}
$form=@{Font=@{Height=17}}
$surface=@{ClientSize=@{Width=760;Height=550}}
$pane=Box 0
$main=Box 206
$close=Box 155
$back=Box 168
$fixed=@($main,$close,$back)
PinActions 16 8
if ($close.Bounds[0] -ne 16 -or $main.Bounds[0]+$main.Bounds[2] -ne 744 -or
    $main.Bounds[1] -ne $back.Bounds[1] -or $pane.Bounds[3] -ge $main.Bounds[1]) {
    throw 'unanchored wide footer'
}
$surface.ClientSize.Width=440
PinActions 16 8
if ($main.Bounds[0]+$main.Bounds[2] -ne 424 -or $close.Bounds[0] -ne 16 -or
    $back.Bounds[1] -ge $main.Bounds[1] -or $pane.Bounds[3] -ge $back.Bounds[1]) {
    throw 'overlapping narrow footer'
}
$toolbar=Box 0
$more=Box 55
$query=Box 0
$queryBox=Box 0
$findOriginal=Box 125
$findCopy=Box 115
$toggleWidth=105
$toggle=Box $toggleWidth
$toolbarButtons=@{}
$toolbarWidths=@{undo=72;redo=72;previous=100;next=86;nextOpen=110;names=94;nextName=80;
                 nextCheck=165;returnSearch=108}
$ids=@(ToolbarActions)
$expected='undo,redo,previous,next,nextOpen,names,nextName,nextCheck,returnSearch'
if (($ids -join ',') -cne $expected) { throw 'toolbar order changed' }
foreach ($id in $ids) { $toolbarButtons[$id]=Box $toolbarWidths[$id] }
$medium=ArrangeToolbar 16 8 960
if (!$toolbarButtons.nextName.Visible -or !$more.Visible -or $toolbarButtons.nextCheck.Visible -or
    ($overflowIds -join ',') -cne 'nextCheck,returnSearch' -or
    $toolbarButtons.names.Bounds[1] -ne $toolbarButtons.redo.Bounds[1] -or
    $queryBox.Bounds[1] -ne $toggle.Bounds[1] -or $findCopy.Bounds[1] -ne $queryBox.Bounds[1] -or
    $queryBox.Bounds[0] -le $toggle.Bounds[0] -or $findOriginal.Bounds[0] -le $queryBox.Bounds[0] -or
    $queryBox.Height -ne $findCopy.Height -or $query.Width -lt 10*$form.Font.Height -or
    $query.Bounds[1]+$query.Height/2 -ne $queryBox.ClientSize.Height/2) {
    throw 'default toolbar failed to fit a centered search input in two rows'
}
$narrow=ArrangeToolbar 16 8 440
if (!$more.Visible -or $overflowIds.Count -le 2 -or $toolbarButtons[$overflowIds[0]].Visible -or
    !$toolbarButtons.nextName.Visible -or $more.Bounds[0]+$more.Bounds[2] -ne 424 -or
    $queryBox.Bounds[1] -le $more.Bounds[1] -or $query.Width -lt 10*$form.Font.Height -or
    $more.Bounds[1] -ne $toolbarButtons.undo.Bounds[1] -or $narrow -le $medium) {
    throw 'compact toolbar has an unreachable or misplaced action'
}
$undoAt=$toolbarButtons.undo.Bounds -join ','
$toolbarButtons.undo.Enabled=$false
$null=ArrangeToolbar 16 8 440
if (($toolbarButtons.undo.Bounds -join ',') -ne $undoAt) { throw 'disabled action changed a reserved position' }
$form.Font.Height=26
$query.PreferredHeight=29
$null=ArrangeToolbar 16 13 540
if ($query.Width -lt 10*$form.Font.Height -or $queryBox.Height -ne $findOriginal.Height -or
    [Math]::Abs($query.Bounds[1]+$query.Height/2-$queryBox.ClientSize.Height/2) -gt 1 -or
    !$toolbarButtons.nextName.Visible) { throw 'large text squeezed the input or hid Next name' }
$form.Font.Height=17
$query.PreferredHeight=20

class CompactReviewMetrics { static [int]$VerticalScrollBarWidth=17 }
$sys=[CompactReviewMetrics]
$toolbarHost=Box 0
$surface.ClientSize.Width=424
$surface.ClientSize.Height=260
$fixed=@($main,$close)
# Korean and English preferred widths are representative synthetic inputs.
if ($colviaLanguage -ceq 'ko') {
    $findOriginal.PreferredSize.Width=130
    $findCopy.PreferredSize.Width=120
}
PinActions 16 8
$footerTop=$main.Bounds[1]
FitToolbar 16 8
if ($toolbarHost.Height -ne 109 -or $pane.Height -ne 85 -or $pane.Bounds[1] -ne $toolbarHost.Height -or
    $pane.Bounds[1]+$pane.Height -ge $footerTop -or $toolbar.Size.Width -ne 407 -or
    $toolbar.Size.Height -le $toolbarHost.Height -or $toolbar.Size.Height -lt $toggle.Bounds[1]+$toggle.Height) {
    throw 'compact scrollable toolbar or reserved document height failed'
}
$surface.ClientSize.Width=944
$surface.ClientSize.Height=660
PinActions 16 8
FitToolbar 16 8
if ($toolbarHost.Height -ne $toolbar.Size.Height -or $toolbar.Size.Width -ne 944 -or $pane.Height -le 85) {
    throw 'roomy toolbar should remain fixed without scrolling'
}

$symbolFont=@{Label='symbols'}
$emojiFont=@{Label='emoji'}
$view=[pscustomobject]@{Runs=[Collections.Generic.List[string]]::new();Range=$null}
$view | Add-Member ScriptMethod Select { param($start,$len) $this.Range="$start/$len" }
$view | Add-Member ScriptProperty SelectionFont { $null } { $this.Runs.Add("$($this.Range)/$($args[0].Label)") }
$text='목차 ⟦사업⟧ English 👩🏽‍💻 제안'
PaintSymbols $view $text
$want=@("$($text.IndexOf('⟦',$ordinal))/1/symbols","$($text.IndexOf('⟧',$ordinal))/1/symbols",
        "$($text.IndexOf('👩',$ordinal))/7/emoji")
if (($view.Runs -join ',') -cne ($want -join ',')) {
    throw "wrong UTF-16 glyph formatting ranges: $($view.Runs -join ',') versus $($want -join ',')"
}

function Key($code,$control=$false) {
    $event=[pscustomobject]@{KeyCode=$code;Control=$control;Modifiers=$control;Alt=$false;Shift=$false;
       SuppressKeyPress=$false;Repeat=$false;Recent=$true;Window=23;After=$true}
    $event | Add-Member ScriptMethod Follows { param($cutoff) $this.After }
    return $event
}
$script:form=@{ContainsFocus=$true}
$script:doc=@{Focused=$true;Handle=23}
ResetHistory
$frame=@{mode='review';findOriginal=$true}
$script:query=[pscustomobject]@{Text=' ';Focused=$false;Composing=$false;Selected=$false}
$query | Add-Member ScriptMethod Focus { $this.Focused=$true }
$query | Add-Member ScriptMethod SelectAll { $this.Selected=$true }
$findCopy=@{Tag='search'}
$findOriginal=@{Tag='searchOriginal'}
$toolbarButtons.undo=@{Tag='undo'}
$toolbarButtons.redo=@{Tag='redo'}
function Decide($btn,$keyboard) { $script:dispatched=@($btn.Tag,[bool]$keyboard) }
$key=Key F3
ReviewKey $key
if (!$query.Focused -or $dispatched -or !$key.SuppressKeyPress) { throw 'empty F3 failed to focus only' }
$query.Text='Name'
ReviewKey (Key F3)
if (($dispatched -join ',') -cne 'searchOriginal,True') { throw 'F3 changed original search mode' }
$frame.findOriginal=$false
FindKey (Key Enter)
if (($dispatched -join ',') -cne 'search,True') { throw 'Enter changed copy search mode' }
$script:dispatched=$null
$key=Key Z $true
ReviewKey $key
if ($dispatched -or $key.SuppressKeyPress) { throw 'native undo in query was intercepted' }
$doc.Focused=$false
$copy=Key C $true
$copy.Window=42
$script:status=$null
ReviewKey $copy
if ($copy.SuppressKeyPress -or $status -or $dispatched) { throw 'native copy in query was intercepted' }
$query.Focused=$false
$doc.Focused=$true
foreach ($colviaLanguage in 'ko','en') {
    $copy=Key C $true
    ReviewKey $copy
    $notice=if ($colviaLanguage -ceq 'ko') { '검토 중에는 복사할 수 없습니다. 사본을 만든 뒤 복사하세요.' }
            else { 'You can copy text after you create the local copy.' }
    if (!$copy.SuppressKeyPress -or $status -cne $notice -or $dispatched) { throw 'preview copy policy not shown inline' }
}
$doc.Focused=$false
ReviewKey (Key Y $true)
$doc.Focused=$true
$miss=Key Z $true
$miss.Window=42
ReviewKey $miss
if ($dispatched) { throw 'shortcut left the document' }
ReviewKey (Key Y $true)
if (($dispatched -join ',') -cne 'redo,True') { throw 'focused document redo did not dispatch' }
ReviewKey (Key Z $true)
if (($dispatched -join ',') -cne 'undo,True') { throw 'focused document undo did not dispatch' }
$script:dispatched=$null
$script:answer=@{action='undo'}
$script:historyShortcut=@{Id='undo'; Pending=[Collections.Generic.Queue[object]]::new()}
$retry=Key Z $true
$retry.Repeat=$true
ReviewKey $retry
$stale=Key Z $true
$stale.After=$false
ReviewKey $stale
ReviewKey (Key Y $true)
if ($historyShortcut.Pending.Count) { throw 'unexpected repeated or mixed input' }
ReviewKey (Key Z $true)
ReviewKey (Key Z $true)
if ($historyShortcut.Pending.Count -ne 2 -or $dispatched) { throw 'waiting undo keys lost' }
$script:answer=$null
ResumeHistory $historyShortcut
if (($dispatched -join ',') -cne 'undo,True' -or $historyShortcut.Pending.Count -ne 1) { throw 'resume one per response' }
$script:dispatched=$null
$doc.Focused=$false
ResumeHistory $historyShortcut
if ($dispatched) { throw 'history after loss of focus' }
ResetHistory
if ($historyShortcut) { throw 'stale undo on return' }
$doc.Focused=$true
$script:dialog=$true
ReviewKey (Key F3)
$script:dialog=$null
$query.Composing=$true
ReviewKey (Key F3)
FindKey (Key Enter)
if ($dispatched) { throw 'modal or IME input reached review actions' }
$query.Composing=$false
ReviewKey (Key F $true)
if (!$query.Focused -or !$query.Selected -or $dispatched) { throw 'Ctrl-F did not focus query' }
# A hidden but otherwise unchanged frame must lay out before reveal.
$script:answer=$null
$script:navPending=$true
$script:ownedPending=$false
$script:reused=$false
$script:tree=$null
$script:arrangeCount=0
$script:surface=[pscustomobject]@{Bounds='old';Visible=$false;Enabled=$false}
$script:form=@{ClientRectangle='new'}
$script:frame=@{actions=@(@('cancel','Close'));findOriginal=$false}
$script:read=[pscustomobject]@{IsCompleted=$true}
$read | Add-Member ScriptMethod GetAwaiter { return $this }
$read | Add-Member ScriptMethod GetResult { return 'frame' }
$script:json=[pscustomobject]@{}
$json | Add-Member ScriptMethod DeserializeObject { param($line) return $frame.Clone() }
$timer | Add-Member ScriptMethod Stop {}
function CheckFrame($page) {}
function SameReview($page) { return $true }
function Arrange {
    if ($surface.Visible -or $surface.Bounds -cne 'new') { throw 'arranged stale bounds' }
    $script:arrangeCount++
}
function RestoreParentFocus {}
function PositionFrame {
    if (!$surface.Visible -or !$surface.Enabled -or $arrangeCount -ne 1) { throw 'incorrect reveal sequence' }
}
Advance
if (!$reused -or $navPending -or $arrangeCount -ne 1) { throw 'hidden frame was not relaid out in place' }
'checked'
"""
        for lang in ('ko', 'en'):
            prefix = "$colviaLanguage = '" + lang + "'\n"
            payload = b'\n'.join(base64.b64encode((prefix + script).encode())
                                 for script in (_WINDOWS_SOURCE, WINDOWS)) + b'\n'
            result = subprocess.run([shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', program],
                                    input=payload, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr[:500])
            self.assertEqual(result.stdout.strip(), b'checked')
