"""Local layout, long captions, and read-only review links without opening a window."""

import shutil
import subprocess
import unittest

from colvia.platforms.darwin_copy_review import MAC
from colvia.platforms.windows_copy_review import _WINDOWS_SOURCE
from test_native_copy_review_continuation import mac_functions, windows_function


class NativeReviewLegibilityTests(unittest.TestCase):
    def test_mac_long_list_captions_are_exposed_without_resizing_rows(self):
        self.run_js(mac_functions('populate', 'layoutGroupPage'), r"""
const caption='Long bilingual work heading · '.repeat(6)+'Readable ending 끝';
const place='Line 19 · Check nearby names · '.repeat(6)+'Readable ending 끝';
const frame={groups:[[caption,[[4,4,place]]]],focus:[0,0]};
let visiblePlaces, groupStart=0, placeStart=0, expanded=0, previousList, running=false, guideTag=-1;
const rows=[], page={};
const groupPage=page, groupFirst={}, groupLast={}, controller={};
const markSelectedPlace=()=>{};
const text=(ko,en)=>en;
const sidebar={contentSize:{width:220,height:160},contentView:{scrollToPoint(){}},reflectScrolledClipView(){}};
const $={
    NSMakeRect:(...rect)=>rect, NSMakePoint:(x,y)=>({x,y}),
    NSFont:{systemFontOfSize(){},boldSystemFontOfSize(){}},
    NSButton:{buttonWithTitleTargetAction:title=>({title,cell:{}})},
    ColviaLocalCopyRows:{alloc:{initWithFrame(){return {addSubview:b=>rows.push(b)};}}}
};
populate(null);
assert.equal(rows.length,2);
assert.equal(rows[0].title,'▾ '+caption);
assert.equal(rows[0].frame[3],36);
assert.equal(rows[1].frame[3],54);
for (const [row, full] of [[rows[0],caption],[rows[1],place]]) {
    assert.equal(row.cell.wraps,true);
    assert.equal(row.cell.truncatesLastVisibleLine,true);
    assert.equal(row.toolTip,undefined);
    assert.equal(row.accessibilityLabel,full);
}
""")

    def test_mac_navigation_hint_marks_only_its_row_and_disables_edits(self):
        self.run_js(
            mac_functions('markSelectedPlace', 'financeSelection')
            + mac_functions('activatePlace', 'navigate')
            + mac_functions('updateSelection', 'insideSelection'),
            r"""
const captions=['Line 1 · Check nearby names','Line 1 · Check other nearby names','Line 2 · Alias'];
const frame={text:'    Partner company\nAlias',
    groups:[['Related organizations',[[4,4,captions[0]],[4,4,captions[1]],[7,9,captions[2]]]]]};
let expanded=0, guideTag=-1;
const visiblePlaces=frame.groups[0][1].map((row,index)=>({first:row[0],end:row[1],tag:1000000+index,button:{cell:{}}}));
const body={scrollRangeToVisible(range){this.scrolled=range;},
    showFindIndicatorForRange(range){this.indicated=range;}};
const win={makeFirstResponder(){}}, editSelection={enabled:true};
const $={NSMakeRange:(location,length)=>({location,length}),NSColor:{selectedTextBackgroundColor:1,clearColor:0}};
const text=(ko,en)=>en;
let currentNotice='';
const showSelectionNotice=message=>{currentNotice=message;};
const setSelectionStatus=(left,right)=>{markSelectedPlace(left,right); editSelection.enabled=right>left;};
const chosen=()=>visiblePlaces.map(item=>item.button.accessibilitySelected);
activatePlace(0);
assert.deepEqual(body.selectedRange,{location:4,length:0});
assert.deepEqual(body.scrolled,body.selectedRange);
assert.deepEqual(body.indicated,{location:4,length:15});
assert.deepEqual(chosen(),[true,false,false]);
assert.equal(editSelection.enabled,false);
assert.equal(currentNotice,captions[0]);
activatePlace(1);
assert.deepEqual(chosen(),[false,true,false]);
assert.equal(currentNotice,captions[1]);
updateSelection();
assert.deepEqual(chosen(),[false,false,false]);
activatePlace(2);
assert.deepEqual(chosen(),[false,false,true]);
assert.equal(editSelection.enabled,true);
""",
        )

    def test_mac_restores_only_the_visited_pages_of_the_same_review_list(self):
        self.run_js(
            mac_functions('navigate', 'populate')
            + mac_functions('stableSidebarGroup', 'reviewTitle')
            + mac_functions('updateSidebar', 'renderReviewFocus'),
            r"""
const places=Array.from({length:62},(_,i)=>[i+1,i+2,'Location '+i]);
const groupIds=Array.from({length:93},(_,i)=>i+1);
const groups=groupIds.map(id=>['Synthetic group '+id,places]);
const frame={groups,groupIds,focus:[0,0]};
let reviewed=frame, aux=null, groupStart=0, placeStart=0, expanded=-1, listY=null;
let recentFocus=null, restoredY;
const sidebarPages=new Map();
const sidebar={contentView:{bounds:{origin:{y:0}}}};
const bodyPositions=[];
const scroll={contentView:{bounds:{origin:{y:147}},scrollToPoint(point){bodyPositions.push(point);}},
              reflectScrolledClipView(){}};
const $={NSMakePoint:(x,y)=>[x,y]};
const clearSelection=()=>{};
const activatePlace=()=>{throw Error('Page navigation must not activate a document location');};
const populate=y=>{restoredY=y; sidebar.contentView.bounds.origin.y=y===null ? 0 : y;};
const expected=(page,group,place,y)=>assert.deepEqual([groupStart,expanded,placeStart,restoredY],[page,group,place,y]);
navigate(2);
navigate(-4);
sidebar.contentView.bounds.origin.y=219;
navigate(-6);
expected(90,-1,0,null);
navigate(92);
navigate(-4);
navigate(-4);
sidebar.contentView.bounds.origin.y=407;
navigate(-5);
expected(0,2,30,219);
navigate(-2);
expected(30,-1,0,null);
navigate(-1);
expected(0,2,30,219);
navigate(2);
expected(0,-1,0,219);
navigate(-6);
expected(90,92,60,407);
aux={};
navigate(-5);
expected(90,92,60,407);
aux=null;
updateSidebar({...frame});
navigate(-5);
expected(0,-1,0,219);
const changed={...frame,groups:groups.slice(0,61),groupIds:groupIds.slice(0,61)};
updateSidebar(changed);
assert.equal(sidebarPages.size,0);
frame.groups=changed.groups;
frame.groupIds=changed.groupIds;
navigate(-6);
expected(60,-1,0,null);
assert(bodyPositions.every(point=>point[0]===0 && point[1]===147));
""",
        )

    def test_windows_preserves_full_list_and_wrapped_location_text(self):
        navigation = windows_function('Navigation')
        self.assertIn('$tree.ShowNodeToolTips=$true', navigation)
        self.assertIn('$node.ToolTipText=$group[0]', navigation)
        self.assertIn('$child.ToolTipText=$item[2]', navigation)
        self.assertIn('$child=$node.Nodes.Add($item[2])', navigation)
        self.assertIn('$doc.WordWrap=$true', windows_function('ShowFrame'))
        self.assertIn('$doc.Text = $frame.text', windows_function('PaintDocument'))
        mac_text = mac_functions('makeCopyText', 'copyApproved')
        self.assertIn('body.horizontallyResizable=false', mac_text)
        self.assertIn('body.textContainer.widthTracksTextView=true', mac_text)
        self.assertIn('body.string=f.text', mac_text)

    def test_native_mask_has_a_noncolor_cue(self):
        self.assertIn("if (mark[2]==='mask') store.addAttributeValueRange(underlineKey,maskUnderline,r)", MAC)
        self.assertIn("if ($m[2] -ceq 'mask') { $doc.SelectionFont=$maskFont }", windows_function('PaintDocument'))
        self.assertIn('[Drawing.FontStyle]::Underline', _WINDOWS_SOURCE)
        self.assertIn('if ($tree.Focused)', windows_function('DrawTreePlace'))
        self.assertIn('[Drawing.SystemColors]::HighlightText', windows_function('DrawTreePlace'))

    def test_windows_navigation_hint_never_becomes_an_edit_selection(self):
        shell = shutil.which('pwsh') or shutil.which('powershell')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        script = '\n'.join(windows_function(name) for name in (
            'L', 'ClearTarget', 'SelectNode', 'MatchTree', 'SelectionKind', 'DescribeSelection',
        )) + r"""
$ErrorActionPreference='Stop'
$colviaLanguage='en'
$guide='Select visible text'
function ShowStatus($message) { $script:currentNotice=$message }
function AllowsAction($frame,$action) { $true }
function ValidRange($text,$start,$end) { $start -ge 0 -and $end -le $text.Length }
$frame=@{text='Two names in this synthetic sentence'}
$labels=@{}
$options=@{Enabled=$true}
$tree=[pscustomobject]@{Focused=$true;Visible=$true;Repaints=0}
$tree | Add-Member ScriptMethod Invalidate { $this.Repaints++ }
$doc=[pscustomobject]@{SelectionStart=0;SelectionLength=0;SelectedText='';Scrolls=0}
$doc | Add-Member ScriptMethod Select {param($at,$size)
    $this.SelectionStart=$at
    $this.SelectionLength=$size
    $this.SelectedText=$frame.text.Substring($at,$size)
}
$doc | Add-Member ScriptMethod ScrollToCaret { $this.Scrolls++ }
$near=[pscustomobject]@{Tag=@(4,4,'Line 1 · Check nearby names')}
$other=[pscustomobject]@{Tag=@(4,4,'Line 1 · Check other nearby names')}
$marked=[pscustomobject]@{Tag=@(4,9,'Line 1 · Alias')}
$group=[pscustomobject]@{Tag=$null}
$treePlaces=@{'4/9'=$marked}
SelectNode $near
if ($selectedPlace -ne $near -or $doc.SelectionStart -ne 4 -or $doc.SelectionLength -ne 0 -or
    $options.Enabled -or $currentNotice -cne $near.Tag[2] -or $doc.Scrolls -ne 1) {throw 'first hint'}
SelectNode $other
if ($selectedPlace -ne $other -or $currentNotice -cne $other.Tag[2] -or $options.Enabled) {throw 'same offset'}
SelectNode $group
if ($selectedPlace -or $guidePlace -or $currentNotice -cne $guide -or $options.Enabled) {throw 'group reset'}
SelectNode $near
[void]$doc.Select(4,5)
DescribeSelection
if ($guidePlace -or $selectedPlace -ne $marked -or !$options.Enabled) {throw 'document selection'}
'checked'
"""
        result = subprocess.run(
            [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'checked')

    def run_js(self, source, probes):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is unavailable')
        result = subprocess.run(
            [node], input="const assert=require('node:assert/strict');\n" + source + probes,
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
