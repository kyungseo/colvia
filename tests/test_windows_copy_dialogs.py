"""Exercise Windows owned-dialog decisions without WinForms or the clipboard."""

import base64
import shutil
import subprocess
import sys
import unittest

from colvia.platforms.windows_copy_review import WINDOWS, _WINDOWS_SOURCE


class WindowsCopyDialogTests(unittest.TestCase):
    def test_owned_scope_and_native_controls(self):
        self.assertNotIn('OpenStandardInput', WINDOWS)
        self.assertEqual(_WINDOWS_SOURCE.count('$reader.ReadLineAsync()'), 2)
        self.assertIn('$dialog.Show($form)', _WINDOWS_SOURCE)
        self.assertIn('$form.Enabled=$false', _WINDOWS_SOURCE)
        self.assertIn('ProtectText $preview $frame.previewText', _WINDOWS_SOURCE)
        self.assertIn('$body.Text=$text', _WINDOWS_SOURCE)
        self.assertIn('[string]::Equals($body.Text,$text,$ordinal)', _WINDOWS_SOURCE)
        self.assertIn("$frame.mode -eq 'nameHits'", _WINDOWS_SOURCE)

    def test_owned_routes_error_offsets_and_follow_up_guard(self):
        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell unavailable')
        probe = r"""
$ErrorActionPreference='Stop'
$ordinal=[StringComparison]::Ordinal
function Parse($encoded) {
 $code=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encoded))
 $tokens=$errors=$null
 $ast=[Management.Automation.Language.Parser]::ParseInput($code,[ref]$tokens,[ref]$errors)
 if ($errors.Count) { throw $errors[0] }
 return @{Ast=$ast;Tokens=$tokens}
}
function TokenSignature($tokens) {
 $previous=$null
 foreach ($token in $tokens) {
  if ($token.Kind -ne 'NewLine' -or $previous -ne 'NewLine') {
   '{0}|{1}|{2}' -f $token.Kind,$token.TokenFlags,$token.Text
  }
  $previous=$token.Kind
 }
}
$raw=Parse ([Console]::In.ReadLine())
$short=Parse ([Console]::In.ReadLine())
$before=@(TokenSignature $raw.Tokens)
$after=@(TokenSignature $short.Tokens)
if ($before.Count -ne $after.Count) { throw 'compacted token count changed' }
for ($i=0; $i -lt $before.Count; $i++) {
 if (![string]::Equals($before[$i],$after[$i],[StringComparison]::Ordinal)) { throw "token $i changed" }
}
foreach ($name in 'L','Reply','Boundary','ValidRange','CheckFrame','OwnedAfter','IsOwned','OwnedReply','OwnedInput','CloseOwned','RestoreParentFocus','OwnedActionRows','AllowsAction','RejectPointer','RecordAction','Retire','CopyCode','FindListGroup','RestoreListTop','SameActions','SameReview') {
 $def=$short.Ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
                         $n.Name -ceq $name},$true)
 . ([scriptblock]::Create($def.Extent.Text))
}
# Returning from a dialog keeps the tree and document. Do not serialize
# nested arrays returned by Where through a CLR serializer.
$frame=@{mode='review';actions=@(@('names','이름'),@('cancel','Close'));text='same'}
$unchanged=$frame.Clone()
$unchanged.actions=@(@('names','이름'),@('cancel','Close'))
$json=[pscustomobject]@{}
$json | Add-Member ScriptMethod Serialize { throw 'serialized the action pairs' }
if (!(SameReview $unchanged)) { throw 'cancel lost review' }
$changed=$frame.Clone()
foreach ($position in 0,1,2) {
 $changed.actions=@(@('names','이름'),@('cancel','Close'))
 $list=[Collections.ArrayList]::new($changed.actions)
 $list.Insert($position,@('returnSearch','Return'))
 $changed.actions=$list.ToArray()
 if (!(SameReview $changed) -or (SameActions $frame.actions $changed.actions)) { throw 'search route' }
 if (!(SameActions $changed.actions $frame.actions $true)) { throw 'unmatched return route' }
}
foreach ($rows in (@(@('names','이름 '),@('cancel','Close')),@(@('names','이름'),@('approve','Close')),
                    @(@('cancel','Close'),@('names','이름')),(,@('cancel','Close')))) {
 $changed.actions=$rows
 if (SameReview $changed) { throw 'stale review' }
}
if (!(IsOwned 'names') -or !(IsOwned 'confirmSave') -or (IsOwned 'nameHits') -or (IsOwned 'clipboard')) {
 throw 'invalid owned route'
}
if ('original' -cnotin (OwnedAfter review inspect) -or 'reveal' -cnotin (OwnedAfter review keep) -or
 'confirmSave' -cnotin (OwnedAfter approved reviewSave) -or @(OwnedAfter review search).Count -or
 @(OwnedAfter approved copy).Count) { throw 'wrong owned origin' }

$page=@{mode='names';text='';title='Names';hint='Names';marks=@();focus=@(0,0);
        actions=@(@('lookUp','Find'),@('cancel','Back'));status='Error';errorLine=2}
CheckFrame $page
$bad=$page.Clone();$bad.errorLine=0
$rejected=$false
try { CheckFrame $bad } catch { $rejected=$true }
if (!$rejected) { throw 'accepted invalid name row' }
$bad=$page.Clone();$bad.previewText='context'
$rejected=$false
try { CheckFrame $bad } catch { $rejected=$true }
if (!$rejected) { throw 'accepted private preview across route' }
$preview=@{mode='nameHits';text='Result';title='Matches';hint='Local';marks=@();focus=@(0,0);
           actions=@(@('pickName','Select'),@('cancel','Back'));previewText='Context'}
CheckFrame $preview

$review=@{mode='review';text='Text';title='Review';hint='Local';marks=@();focus=@(0,0);
          actions=@(@('options','Change this'),@('cancel','Close'));
          groups=@(@('Same title',(,@(0,1,'First'))),@('Same title',(,@(1,2,'Second'))));
          groupIds=@(11,12)}
CheckFrame $review
$badGroups=@(
 @{ids=@(11,11);case='duplicate'},
 @{ids=@(11);case='length'},
 @{ids=@(11,0);case='zero'},
 @{ids=@('11',12);case='string'}
)
foreach ($badIds in $badGroups) {
 $bad=$review.Clone();$bad.groupIds=$badIds.ids
 $rejected=$false
 try { CheckFrame $bad } catch { $rejected=$true }
 if (!$rejected) { throw ('accepted malformed group identities: '+$badIds.case) }
}
$bad=$review.Clone();$bad.Remove('groupIds')
$rejected=$false
try { CheckFrame $bad } catch { $rejected=$true }
if (!$rejected) { throw 'accepted group titles as identity' }

$script:dialog=[pscustomobject]@{Enabled=$true}
$script:dialogReady=$true
$script:dialogInput=[pscustomobject]@{Text="One`tSecond`r`nThird";TextLength=0;Selection=@();Focused=$false}
$dialogInput.TextLength=$dialogInput.Text.Length
$dialogInput | Add-Member ScriptMethod Select {param($start,$size) $this.Selection=@($start,$size)}
$dialogInput | Add-Member ScriptMethod Focus { $this.Focused=$true }
$dialogInput | Add-Member ScriptMethod ScrollToCaret {}
$script:dialogStatus=@{Text='';AccessibleName=''}
OwnedInput $page
if (($dialogInput.Selection -join ',') -ne '4,6' -or !$dialogInput.Focused -or
    $dialogStatus.AccessibleName -cne 'Error') { throw 'wrong invalid input selection' }
$page.errorLine=3
OwnedInput $page
if (($dialogInput.Selection -join ',') -ne '12,5') { throw 'CRLF split incorrectly' }

class DialogTestSystem { static [int] $DoubleClickTime=100000 }
$sys=[DialogTestSystem]
$script:timer=[pscustomobject]@{}
$timer | Add-Member ScriptMethod Start {}
RecordAction 'previous' $false
function PickSave { throw 'a fast second click opened the native save picker' }
foreach ($id in 'save','discard','revealOnce','keepPolicy','applyAll') {
 $script:dialogPage=@{actions=@(@($id,'Confirm'),@('back','Back'),@('cancel','Close'))}
 OwnedReply $id
 if ($script:answer) { throw "accepted premature $id" }
}
OwnedReply 'back'
if ($script:answer) { throw 'fast mouse close was accepted' }
OwnedReply 'back' $true
if ($script:answer.action -cne 'back' -or $script:answer.start -or $script:answer.end -or $script:answer.text) {
 throw 'back must remain a read-only exit'
}
$script:answer=$null
$script:dialogPage=$page
$script:dialogReady=$false
OwnedReply 'lookUp'
if ($script:answer) { throw 'unready dialog accepted input' }
$script:dialogReady=$true
OwnedReply 'lookUp'
if ($script:answer.action -cne 'lookUp' -or $script:answer.text -cne "One`tSecond`nThird") {
 throw 'valid name draft did not survive the local pipe'
}

# A canceled picker returns to the same dialog, without stacking prompts.
$script:answer=$null
$script:dialogPage=@{mode='confirmSave';actions=@(@('save','Save'),@('back','Back'),@('cancel','Close'))}
$script:form=[pscustomobject]@{Enabled=$false;ContainsFocus=$true;ActivationCount=0}
$form | Add-Member ScriptMethod Activate { $this.ActivationCount++ }
$dialog | Add-Member NoteProperty Visible $true
$dialog | Add-Member NoteProperty CancelButton $dialogInput
$dialog | Add-Member ScriptMethod Hide {
 if (!$form.Enabled) { throw 'disabled owner hidden under dialog' }
 $this.Visible=$false
}
$dialog | Add-Member ScriptMethod Dispose { if (!$form.Enabled) { throw 'disabled owner during disposal' } }
$dialog | Add-Member ScriptMethod Show { param($owner) $this.Visible=$true }
[DialogTestSystem]::DoubleClickTime=0
function PickSave($owner,$page) {
 if ($dialog.Visible -or !$dialogPicking -or $owner -ne $form -or !$owner.Enabled -or $page.mode -cne 'confirmSave') {
  throw 'stacked save dialogs'
 }
 $script:pickCount++
 return $script:pickResult
}
$script:pickCount=0
OwnedReply 'save'
if ($script:answer -or !$dialog.Visible -or $form.Enabled -or $dialogPicking -or $pickCount -ne 1) { throw 'lost save preview' }
$script:pickResult='sample.txt'
OwnedReply 'save'
if ($script:answer.text -cne 'sample.txt' -or $dialog.Visible -or $dialogPicking -or $pickCount -ne 2) {
 throw 'wrong save handoff'
}
CloseOwned
if (!$form.Enabled -or $dialog -or $form.ActivationCount -ne 3) { throw 'owner was not restored' }

# Either locale wraps Names and Save without losing an action.
foreach ($mode in 'names','confirmSave') {
 $widths=if ($colviaLanguage -ceq 'ko') {
  if ($mode -ceq 'names') { @(75,118,80) } else { @(75,100,118) }
 } else {
  if ($mode -ceq 'names') { @(64,110,98) } else { @(64,90,120) }
 }
 $plan=OwnedActionRows 530 $widths[0] $widths[1] $widths[2]
 if ($plan.rows -ne 1 -or $plan.split) { throw ('wide dialog wrapped ' + $mode) }
 $plan=OwnedActionRows 250 $widths[0] $widths[1] $widths[2]
 if ($plan.rows -ne 2 -or $plan.split -or $plan.extra -ne 0 -or $plan.exit -ne 1 -or $plan.primary -ne 1) {
  throw ('narrow dialog could not keep all three actions ' + $mode)
 }
 $plan=OwnedActionRows 135 $widths[0] $widths[1] $widths[2]
 if ($plan.rows -ne 3 -or !$plan.split -or $plan.exit -ne 0 -or $plan.extra -ne 1 -or $plan.primary -ne 2) {
  throw ('very narrow dialog did not stack actions ' + $mode)
 }
}
$plan=OwnedActionRows 135 70 0 80
if ($plan.rows -ne 2 -or !$plan.split -or $plan.exit -ne 0 -or $plan.primary -ne 1) {
 throw 'two-button dialog did not stack'
}

$script:surface=[pscustomobject]@{Enabled=$true}
$surface | Add-Member ScriptMethod Contains { param($control) return $true }
$script:doc=[pscustomobject]@{CanFocus=$true;Focused=$false}
$doc | Add-Member ScriptMethod Focus { $this.Focused=$true }
$script:returnFocus=[pscustomobject]@{CanFocus=$false;IsDisposed=$false}
$script:restoreParentPending=$true
RestoreParentFocus
if (!$doc.Focused -or $returnFocus -or $restoreParentPending) { throw 'hidden toolbar did not restore document focus' }
$doc.Focused=$false
$form.ContainsFocus=$false
$script:restoreParentPending=$true
RestoreParentFocus
if ($doc.Focused) { throw 'background form stole focus' }

function Node($index,$label,$parent,$tag) {
 [pscustomobject]@{Index=$index;Text=$label;Name='';Parent=$parent;Tag=$tag;IsExpanded=$true;Nodes=@()}
}
function TestTree {
 $group=Node 0 'Group' $null $null
 $group.Name='11'
 $group.Nodes=@((Node 0 'First' $group @(1,2,'Line 1')),(Node 1 'Second' $group @(3,4,'Line 2')))
 $nodes=[pscustomobject]@{Rows=@($group)}
 $nodes | Add-Member ScriptProperty Count { $this.Rows.Count }
 $nodes | Add-Member ScriptMethod Find { param($id,$unused) $this.Rows.Where({$_.Name -ceq $id}) }
 return [pscustomobject]@{TopNode=$group.Nodes[0];Nodes=$nodes}
}
$script:form=@{CancelButton=$null}
$script:waiting=[pscustomobject]@{}
$waiting | Add-Member ScriptMethod Refresh {}
$script:surface=[pscustomobject]@{Visible=$true}
$surface | Add-Member ScriptMethod Dispose {}
$script:tree=TestTree
$script:tree.Nodes=$tree.Nodes.Rows
Retire
if ($listTop.GroupIndex -ne 0 -or $listTop.GroupId -cne '11' -or
    $listTop.ChildIndex -ne 0 -or $listOpen[0] -cne '11') {
 throw 'first group/child disappeared from the snapshot'
}
$script:surface=[pscustomobject]@{Visible=$true}
$surface | Add-Member ScriptMethod Dispose {}
Retire
$script:tree=TestTree
$group=$tree.Nodes.Rows[0]
RestoreListTop
if ($tree.TopNode -ne $group.Nodes[0]) { throw 'first child moved after the results screen' }
$listTop.ChildIndex=1
$listTop.Start=3
$listTop.End=4
$listTop.Caption='Line 2'
RestoreListTop
if ($tree.TopNode -ne $group.Nodes[1]) { throw 'scrolled child moved' }
$group.Nodes[1].Tag=@(5,6,'Line 3')
RestoreListTop
if ($tree.TopNode -ne $group) { throw 'restored a changed child instead of its group' }
$group.Nodes=@($group.Nodes[0])
RestoreListTop
if ($tree.TopNode -ne $group) { throw 'restored a missing child' }
$listTop.ChildIndex=0
$listTop.Caption='Line 1'
$group.IsExpanded=$false
RestoreListTop
if ($tree.TopNode -ne $group) { throw 'expanded a closed group during restoration' }
$group.IsExpanded=$true
$group.Text='Renamed group'
RestoreListTop
if ($tree.TopNode -ne $group.Nodes[0]) { throw 'title was used as group identity' }
if ((CopyCode @{mode='approved';title='Copy on this device  ·  Document  ·  123456789abc'}) -cne '123456789abc' -or
    (CopyCode @{mode='review';title='Preview  ·  123456789abc'}) -or
    (CopyCode @{mode='approved';title='Copy on this device  ·  123456'})) { throw 'wrong approved copy identity' }
'checked'
"""
        for lang in ('ko', 'en'):
            prefix = "$colviaLanguage = '" + lang + "'\n"
            payload = b'\n'.join(base64.b64encode((prefix + program).encode())
                                 for program in (_WINDOWS_SOURCE, WINDOWS)) + b'\n'
            result = subprocess.run(
                [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', probe],
                input=payload, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr[:800])
            self.assertEqual(result.stdout.strip(), b'checked')
