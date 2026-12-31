"""Regressions for native review shortcuts, navigation and decision placement."""

import base64
import shutil
import subprocess
import unittest

from colvia.platforms.darwin_copy_review import MAC
from colvia.platforms.windows_copy_review import WINDOWS, _WINDOWS_SOURCE


def mac_functions(first, following):
    return MAC[MAC.index(f'function {first}('):MAC.index(f'function {following}(')]


def windows_function(name):
    start = _WINDOWS_SOURCE.index(f'function {name}')
    return _WINDOWS_SOURCE[start:].split('\nfunction ', 1)[0]


class NativeCopyReviewContinuationTests(unittest.TestCase):
    def run_js(self, source, probes):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is unavailable')
        check = subprocess.run(
            [node], input="const assert=require('node:assert/strict');\n" + source + probes,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_mac_repaint_allows_only_an_identical_discrete_document_shortcut(self):
        self.run_js(mac_functions('documentHistoryShortcut', 'rememberDecision'), r"""
const frameOpenedAt=2.3, sameReview=false, navigationIds=[];
const priorWindow=5;
let lastDecision={id:'undo',mode:'review',when:2,documentShortcut:priorWindow};
const command={type:10,key:'z',keyWindow:priorWindow,mods:0x100000,when:2.2,repeat:false};
function accepted(id, key=command, mode='review', focused=true) {
    return permitsGesture(id,mode,key,priorWindow,focused && documentHistoryShortcut(id,key,priorWindow));
}
assert(accepted('undo'));
const localized={...command,ansiZ:true,key:'ㅋ'};
assert(accepted('undo',localized));
assert(!accepted('undo',{...localized,repeat:true}));
assert(!accepted('undo',{...localized,keyWindow:7}));
assert(!accepted('undo',localized,'review',false));
assert(!accepted('approve',localized));
for (const key of [
    {...command,when:2}, {...command,key:'x'}, {...command,mods:0},
    {...command,repeat:true}, {...command,keyWindow:7}, {...command,type:1},
]) assert(!accepted('undo',key));
for (const id of ['redo','approve','focusSearch','repeatSearch']) assert(!accepted(id));
assert(!accepted('undo',command,'nameHits'));
assert(!accepted('undo',command,'review',false));
lastDecision.documentShortcut=null;
assert(!accepted('undo'));
lastDecision={id:'redo',mode:'review',when:2,documentShortcut:priorWindow};
assert(accepted('redo',{...command,key:'Z',mods:0x120000}));
assert(accepted('redo',{...localized,mods:0x120000}));
assert(!accepted('redo',localized));
""")

    def test_mac_accepts_a_current_left_click_without_authorizing_an_edit(self):
        self.run_js(mac_functions('permitsGesture', 'rememberDecision') +
                    mac_functions('allowsBodySelection', 'choose'), r'''
const frameOpenedAt=2, sameReview=false, navigationIds=[];
let composing=false, pickingFile=false;
const markedInput=()=>composing;
const lastDecision={id:'previous',mode:'review',when:1.95};
const event={type:1,windowNumber:7,timestamp:2.02};
assert(allowsBodySelection(event,7));
assert(!permitsGesture('options','review',{type:1,window:7,when:2.02},7));
assert(!allowsBodySelection({...event,windowNumber:5},7));
assert(!allowsBodySelection({...event,timestamp:1.99},7));
assert(!allowsBodySelection({...event,type:3},7));
composing=true;
assert(!allowsBodySelection(event,7));
composing=false;
pickingFile=true;
assert(!allowsBodySelection(event,7));
''')

    def test_mac_first_and_last_group_pages_keep_the_reading_position(self):
        self.run_js(mac_functions('navigate', 'populate') +
                    mac_functions('refreshGroupPage', 'layoutGroupPage'), r'''
const text=(ko,en)=>en;
const frame={groups:Array.from({length:91})};
let aux=null, groupStart=30, placeStart=30, expanded=31, positions=[];
const sidebarPages=new Map();
const groupFirst={},groupLast={},groupPage={};
const sidebar={contentView:{bounds:{origin:{y:48}}}};
const scroll={
    contentView:{bounds:{origin:{y:125}},scrollToPoint(point){positions.push(point);}},
    reflectScrolledClipView(){},
};
const $={NSMakePoint:(x,y)=>[x,y]};
const clearSelection=()=>{};
const populate=y=>{assert.equal(y,null);refreshGroupPage(frame.groups.length);};
navigate(-6);
assert.equal(groupStart,90);
assert.equal(placeStart,0);
assert.equal(expanded,-1);
assert.equal(groupPage.stringValue,'4 / 4');
assert.equal(groupPage.accessibilityLabel,'Page 4 of 4');
assert.equal(groupFirst.enabled,true);
assert.equal(groupLast.enabled,false);
navigate(-5);
assert.equal(groupStart,0);
assert.equal(groupPage.stringValue,'1 / 4');
assert.equal(groupFirst.enabled,false);
assert.equal(groupLast.enabled,true);
frame.groups.length=60;
sidebarPages.clear(); // A changed list drops the saved pages.
navigate(-6);
assert.equal(groupStart,30);
assert.equal(groupPage.stringValue,'2 / 2');
assert.deepEqual(positions,[[0,125],[0,125],[0,125]]);
''')

    def test_mac_reentry_respects_a_collapsed_viewport_offset_and_utf16_boundary(self):
        self.run_js(mac_functions('answer', 'currentQuery') +
                    mac_functions('readingOffset', 'documentAnchor'), r'''
let at=7, recentMode=null, recentY=null, approvedReading=null, reply=null;
const ObjC={unwrap:value=>value}, $={NSMakePoint:(x,y)=>[x,y]};
const value='🌷\nOptional sample';
const body={string:value,textContainerOrigin:{x:3},characterIndexForInsertionAtPoint(point){
    assert.deepEqual(point,[3,96]);
    return at;
}};
const scroll={contentView:{bounds:{origin:{x:0,y:96}}}};
const documentAnchor=()=>({y:96,index:at});
const rememberDecision=()=>{};
const frame={mode:'approved',text:value};
const isCopyPreview=mode=>mode==='approved' || mode==='clipboard';
let aux=null, running=false;
for (const id of ['editAgain','reviewVisible']) {
    answer(id);
    assert.deepEqual(reply,{action:id,start:7,end:7,all:false,text:''});
    reply=null;
}
at=1;
answer('editAgain');
assert.equal(reply.start,0);
assert.equal(reply.end,0);
at=7;
body.string='different local copy';
assert.equal(readingOffset(body,scroll,value),0);
''')

    def test_mac_opening_group_leaves_body_position_and_requires_child_selection(self):
        self.run_js(mac_functions('navigate', 'populate'), r"""
let aux=null, groupStart=0, placeStart=0, expanded=-1, cleared=0, visited=[], positions=[];
const sidebar={contentView:{bounds:{origin:{y:17}}}};
const scroll={
    contentView:{bounds:{origin:{y:125}},scrollToPoint(point){positions.push(point);}},
    reflectScrolledClipView(){},
};
const $={NSMakePoint:(x,y)=>[x,y]};
const clearSelection=()=>{cleared++;};
const activatePlace=index=>visited.push(index);
const listPositions=[];
const populate=y=>listPositions.push(y);
navigate(3);
assert.equal(expanded,3);
assert.deepEqual(visited,[]);
assert.deepEqual(listPositions,[17]);
assert.deepEqual(positions,[[0,125]]);
assert.equal(cleared,1);
navigate(1000001);
assert.deepEqual(visited,[1]);
navigate(3);
assert.equal(expanded,-1);
assert.equal(cleared,2);
""")

    def test_mac_preserves_expanded_group_identity_when_rows_change_or_reorder(self):
        self.run_js(
            mac_functions('stableSidebarGroup', 'reviewTitle') +
            mac_functions('updateSidebar', 'renderReviewFocus'), r"""
const outline=['Outline',[[0,2,'Heading']]], names=['Compare spellings',[[6,9,'First']]];
const other=['Alias',[[3,4,'Entry']]], changed=['Edited heading',[[11,14,'First']]];
let reviewed={text:'before',groups:[outline,names,other],groupIds:[1,2,3]};
let expanded=1, groupStart=0, placeStart=0, listY=47;
let recentMode='review', recentFocus=[6,9];
const sidebarPages=new Map();
updateSidebar({text:'after',groups:[outline,other,changed],groupIds:[1,3,2],focus:[3,4]});
assert.equal(expanded,2);
assert.equal(listY,87);
assert.equal(stableSidebarGroup([2,4],[4],0),-1);
assert.equal(stableSidebarGroup([2],[4,2],0),1);
assert.equal(stableSidebarGroup([2],[3],0),-1);
updateSidebar({text:'after',groups:[outline,other,changed],groupIds:[1,3,2],focus:[0,2],locate:true});
assert.equal(expanded,2);
assert.equal(listY,87);
""")

    def test_name_result_action_does_not_occupy_approval_position(self):
        self.run_js(mac_functions('footerLayout', 'arrange'), r"""
for (const width of [650,960]) {
    const result=footerLayout([['pickName','pick',130],['back','back',100]],width);
    const approval=footerLayout([['approve','approve',170],['cancel','exit',100]],width);
    const choose=result.boxes.find(box=>box[0]==='pick');
    const approve=approval.boxes.find(box=>box[0]==='approve');
    assert(choose[1]===20 && choose[2]>approve[2]);
    assert.equal(approve[1]+approve[3],width-20);
}
""")
        self.assertIn("$btn.Tag -cne 'pickName') -or $btn.Tag -in 'back','cancel'", windows_function('ReviewButtons'))
        self.assertIn("review='approve'", windows_function('ReviewButtons'))
        self.assertIn('다음 재검토 항목', WINDOWS)
        self.assertIn('다음 재검토 항목', MAC)

    def test_windows_keeps_discrete_history_shortcuts_until_each_direct_reply(self):
        shell = shutil.which('pwsh') or shutil.which('powershell')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        probes = r"""
$ErrorActionPreference='Stop'
$script:frame=@{mode='review'}
$script:form=@{ContainsFocus=$true}
$script:doc=@{Focused=$true; Handle=[IntPtr]12}
$script:query=@{Focused=$false; Composing=$false}
$script:toolbarButtons=@{undo='undo';redo='redo'}
$script:dispatched=@()
function Decide($id,$keyboard) {
 if (!$keyboard -or !$script:offered -or !$id) {return}
 $script:dispatched += $id
 $script:answer=@{action=$id}
}
function Key($code,$target=12,$repeat=$false,$recent=$true,$fresh=$true) {
 $key=[pscustomobject]@{KeyCode=$code;Control=$true;Window=[IntPtr]$target;Repeat=$repeat;
  SuppressKeyPress=$false;Recent=$recent;Fresh=$fresh}
 $key | Add-Member ScriptMethod Follows {param($boundary) return $this.Fresh}
 return $key
}
function ReplyArrived {
 $result=$script:historyShortcut
 $script:historyShortcut=$null
 $script:answer=$null
 $script:busy=$false
 ResumeHistory $result
}
$script:offered=$true
ReviewKey (Key Z)
if ($dispatched.Count -ne 1 -or $historyShortcut.Id -cne 'undo') {throw 'first undo'}
$script:busy=$true
ReviewKey (Key Z 12 $true)
ReviewKey (Key Z 13)
ReviewKey (Key Z 12 $false $false)
ReviewKey (Key Z 12 $false $true $false)
ReviewKey (Key Y)
if ($historyShortcut.Pending.Count) {throw 'ineligible repetition'}
$query.Focused=$true
$key=Key Z
ReviewKey $key
if ($key.SuppressKeyPress -or $historyShortcut.Pending.Count) {throw 'field shortcut captured'}
$query.Focused=$false
$query.Composing=$true
ReviewKey (Key Z)
$query.Composing=$false
$script:dialog=$true
ReviewKey (Key Z)
$script:dialog=$null
$form.ContainsFocus=$false
ReviewKey (Key Z)
$form.ContainsFocus=$true
if ($historyShortcut.Pending.Count) {throw 'inactive view shortcut captured'}

$expired=Key Z
ReviewKey $expired
1..11 | ForEach-Object { ReviewKey (Key Z) }
if ($historyShortcut.Pending.Count -ne 8 -or $dispatched.Count -ne 1) {throw 'queue bound'}
$expired.Recent=$false
1..7 | ForEach-Object {
 ReplyArrived
 if ($dispatched.Count -ne $_+1) {throw 'exactly one key must survive each completed reply'}
}
ReplyArrived
if ($dispatched.Count -ne 8 -or $historyShortcut) {throw 'exhaustion or expired key replayed'}

ReviewKey (Key Y)
ReviewKey (Key Y)
ReviewKey (Key Y)
ReplyArrived
ReplyArrived
ReplyArrived
if (($dispatched -join ',') -cne 'undo,undo,undo,undo,undo,undo,undo,undo,redo,redo,redo') {throw 'redo sequence'}

ReviewKey (Key Z)
ReviewKey (Key Z)
$script:offered=$false
ReplyArrived
if ($dispatched.Count -ne 12 -or $historyShortcut) {throw 'unoffered command replayed'}

$script:offered=$true
ReviewKey (Key Z)
ReviewKey (Key Z)
$doc.Focused=$false
ReplyArrived
$doc.Focused=$true
if ($dispatched.Count -ne 13 -or $historyShortcut) {throw 'unfocused command replayed'}

ReviewKey (Key Z)
ReviewKey (Key Z)
ResetHistory
if ($historyShortcut) {throw 'lost focus retained queue'}
'checked'
"""
        functions = ('ReviewKey', 'ResetHistory', 'DispatchHistory', 'ResumeHistory')
        script = '\n'.join(map(windows_function, functions)) + '\n' + probes
        encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        result = subprocess.run(
            [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'checked')

    def test_windows_pending_keys_are_discarded_by_focus_loss_and_nonreview_frames(self):
        self.assertIn('$doc.add_LostFocus({ ResetHistory })', windows_function('ShowFrame'))
        self.assertIn('$form.add_Deactivate({ ResetHistory })', _WINDOWS_SOURCE)
        self.assertIn('(m.LParam.ToInt64() & (1L << 30)) != 0', WINDOWS)
        self.assertIn('repeat, GetMessageTime()', WINDOWS)
        advance = windows_function('Advance')
        guard = "$historyShortcut.Pending.Count -and $doc.Focused -and $form.ContainsFocus -and $next.mode -ceq 'review'"
        self.assertIn(guard, advance)
        self.assertLess(advance.index('CheckFrame $next'), advance.index(guard))
        self.assertLess(advance.index('$script:historyShortcut=$null'), advance.index('ResumeHistory $continuation'))


if __name__ == '__main__':
    unittest.main()
