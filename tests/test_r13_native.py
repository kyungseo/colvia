"""Count changes in the sidebar preserve only identifiable local groups."""

import base64
import shutil
import subprocess
import unittest

from test_native_copy_review_continuation import mac_functions, windows_function


class R13NativeTests(unittest.TestCase):
    def test_mac_restores_group_and_visible_child_after_count_change(self):
        executable = shutil.which('node')
        if not executable:
            self.skipTest('Node is unavailable')
        script = (
            "const assert=require('node:assert/strict');\n"
            + mac_functions('stableSidebarGroup', 'reviewTitle')
            + mac_functions('updateSidebar', 'renderReviewFocus')
            + r"""
const rows=[[10,15,'First'],[30,35,'Read this'],[40,45,'Later']];
const changed=[[4,9,'New'],[12,17,'First'],[32,37,'Read this'],[42,47,'Later']];
const names=['First name · 3 · Alias',rows], revised=['First name · 4 · Alias',changed];
const other=['Other · 1 · Masked',[[1,4,'Other value']]];
let reviewed={text:'before',groups:[names,other],groupIds:[1,2]};
let expanded=0, groupStart=0, placeStart=0, listY=109, recentFocus=[30,35];
const sidebarPages=new Map();
updateSidebar({text:'after',groups:[other,revised],groupIds:[2,1],focus:[1,4]});
assert.equal(expanded,1);
assert.equal(listY,207); // Header shifts by 40 and the new child adds 58.
assert.equal(placeStart,0);
assert.equal(stableSidebarGroup([1],[3],0),-1);
assert.equal(stableSidebarGroup([1],[3,1],0),1);
assert.equal(stableSidebarGroup([1,2],[2],0),-1);
updateSidebar({text:'another edit',groups:[other],groupIds:[2],focus:[1,4]});
assert.equal(expanded,-1); // Do not open the unrelated group.
"""
        )
        result = subprocess.run([executable], input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_windows_restores_group_and_child_by_numeric_identity(self):
        executable = shutil.which('pwsh') or shutil.which('powershell')
        if not executable:
            self.skipTest('PowerShell is unavailable')
        script = '\n'.join(map(windows_function, ('FindListGroup', 'RestoreListTop')))
        script += r"""
$ErrorActionPreference='Stop'
function Child($title) { return [pscustomobject]@{Tag=@(0,1,$title)} }
function FakeGroup($id,$title,$children) {
 return [pscustomobject]@{Text=$title; Name=$id; Nodes=$children; IsExpanded=$true}
}
$new=FakeGroup '11' 'Completely changed · 3 · Alias' @((Child 'Line 1'),(Child 'Line 2'),(Child 'Line 6'))
$other=FakeGroup '12' 'Other · 1 · Masked' @((Child 'Line 4'))
$nodes=[pscustomobject]@{Rows=@($other,$new)}
$nodes | Add-Member ScriptProperty Count { $this.Rows.Count }
$nodes | Add-Member ScriptMethod Find { param($id,$unused) $this.Rows.Where({$_.Name -ceq $id}) }
$script:tree=@{Nodes=$nodes; TopNode=$null}
$script:listTop=@{GroupIndex=0; GroupId='11'; ChildIndex=1; Caption='Line 6'}
RestoreListTop
if ($tree.TopNode -ne $new.Nodes[2]) {throw 'surviving child moved'}
$replacement=FakeGroup '13' 'Completely changed · 3 · Alias' @((Child 'Line 6'))
$nodes.Rows=@($other,$replacement)
if (FindListGroup $listTop.GroupId) {throw 'title collision reopened an unrelated group'}
'checked'
"""
        encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        result = subprocess.run(
            [executable, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'checked')


if __name__ == '__main__':
    unittest.main()
