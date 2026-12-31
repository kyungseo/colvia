"""Static WinForms client for the local copy review pipe (Windows PowerShell 5.1)."""

import re

# Design notes stay outside the Windows command line.
# The wire and RichEdit both use UTF-16 offsets, with one unit per line break.
# Wrap the native controls in server order, reserving the rest for the document.
# If even the minimum document height will not fit, scroll the whole panel.
# RichEdit returns a *nearby* index even for blank space. Hit-test ink bounds.
# Set plain text only. DetectUrls is off before any document is assigned.
# RichEdit's automatic keyboard font can replace both alias delimiters with
# identical boxes. Pin only those glyphs and keep native body font fallback.
# A second click meant for the preceding window must not confirm this one.
# RichEdit counts soft wraps. Use the same LF boundaries
# as the document and batch preview, at a UTF-16 offset.
# Remember only the first visible character before a search. Scroll upwards
# from the end so the restored line appears at the top when there is room.
# On return, keep that point as an empty caret instead of the old selection.
# Dock does not size a hidden panel until it is shown.
# Prepare the complete CF_UNICODETEXT value before opening the clipboard.
# Check only the bytes just published, while still holding the same open.
# Never keep a previous original, reply, or restored document on screen.
# Installed fonts and styles vary. The normal body and bold fonts still work.
# Windows PowerShell uses .NET Framework. Avoid its default 2 MiB JSON limit.

_WINDOWS_SOURCE = r"""
$ErrorActionPreference = 'Stop'
$script:copyAnchors=@{}
$script:copyFromApproved=$false
$ProgressPreference = 'SilentlyContinue'

$ordinal=[StringComparison]::Ordinal

function L($ko, $en) {
 if ($colviaLanguage -eq 'ko') { return $ko }
 return $en
}

function Reply($action, $start=0, $end=0, $value='') {
 return @{action=[string]$action; start=[int]$start; end=[int]$end;
   all=$false; text=[string]$value}
}

function Boundary([string]$s, $p) {
 return ($p -is [int] -and $p -ge 0 -and $p -le $s.Length -and
   ($p -eq $s.Length -or ![char]::IsLowSurrogate($s[$p])))
}

function ValidRange($s, $a, $b) {
 return ((Boundary $s $a) -and (Boundary $s $b) -and $a -le $b)
}

function CheckFrame($f) {
 $routes = @{
  review = 'inspect alias mask keep undo redo next previous nextOpen nextCheck search searchOriginal returnSearch names nextName nextMatch options approve cancel'
  choices = 'quickAlias aliasOne alias inspect mask keep cancel'
  recover = 'resume cancel'
  reveal = 'back revealOnce cancel'
  policy = 'back keepPolicy cancel'
  discard = 'back discard cancel'
  original = 'back cancel'
  batch = 'earlier later skip reset applyOne applyAll back cancel'
  confirmKeep = 'applyAll back cancel'
  confirmSave = 'save editAgain reviewVisible back cancel'
  approved = 'copy reviewSave save pasteResult question protected editAgain reviewVisible recent cancel'
  recent = 'openCopy earlier later back cancel'
  location = 'showFolder copyPath back cancel'
  clipboard = 'copyNow editAgain reviewVisible cancel'
  write = 'copied cancel busy different unavailable'
  paste = 'paste file cancel'
  names = 'lookUp clearNames back cancel'
  nameHits = 'pickName names back cancel'
  restored = 'unknown save back checkShort cancel'
  restoreCandidate = 'restoreHere skipHere cancel'
  done = 'back cancel'
 }
 if ($f.mode -isnot [string] -or $f.mode -cnotin $routes.Keys -or $f.text -isnot [string] -or
  $f.text.Contains([char]0) -or $f.title -isnot [string] -or
  $f.hint -isnot [string] -or $f.actions -isnot [array] -or
  $f.actions.Count -eq 0 -or $f.marks -isnot [array] -or
  $f.focus -isnot [array] -or $f.focus.Count -ne 2 -or
  !(ValidRange $f.text $f.focus[0] $f.focus[1])) { throw 'frame' }
 if ($null -ne $f.status -and $f.status -isnot [string]) { throw 'status' }
 if ($null -ne $f.findOriginal -and $f.findOriginal -isnot [bool]) { throw 'search' }
 if ($null -ne $f.locate -and ($f.locate -isnot [bool] -or ($f.locate -and $f.mode -cne 'review'))) {throw 'locate'}
 if ($null -ne $f.saveName -and ($f.mode -notin 'approved','restored','confirmSave' -or
  $f.saveName -isnot [string] -or $f.saveName -cnotmatch '\Acolvia-(copy-[0-9a-f]{6}\.(?:txt|md)|reply-[0-9a-f]{6}\.md)\z')) { throw 'filename' }
 $seen = @{}
 foreach ($pair in $f.actions) {
  if ($pair -isnot [array] -or $pair.Count -ne 2 -or $pair[0] -isnot [string] -or
   $pair[0] -cnotin $routes[$f.mode].Split(' ') -or $seen[$pair[0]] -or
   $pair[1] -isnot [string] -or !$pair[1].Length) { throw 'action' }
  $seen[$pair[0]] = $true
 }
 if (!$seen.cancel) { throw 'cancel' }
 if ($f.mode -eq 'choices' -and ($f.text -or $f.title -or $f.hint -or $f.marks.Count)) {throw 'choices'}
 if ($f.mode -ceq 'names' -and ($f.marks.Count -or !$seen.lookUp)) { throw 'names' }
 if ($f.ContainsKey('errorLine') -and ($f.mode -cne 'names' -or $f.errorLine -isnot [int] -or $f.errorLine -lt 1)) { throw 'line' }
 if ($f.ContainsKey('previewText') -and ($f.mode -cne 'nameHits' -or $f.previewText -isnot [string] -or
  $f.previewText.Length -gt 8*1024*1024 -or $f.previewText.Contains([char]0))) { throw 'preview' }
 if ($f.mode -ceq 'nameHits' -and $f.focus[0] -ne $f.focus[1]) { throw 'selection' }
 if ($f.mode -ceq 'recover' -and (!$seen.resume -or $f.marks.Count -or
  $f.focus[0] -ne 0 -or $f.focus[1] -ne 0)) { throw 'recover' }
 if ($f.mode -ceq 'write' -and ($seen.Count -ne 5 -or $f.marks.Count -or
  $f.focus[0] -ne 0 -or $f.focus[1] -ne 0)) { throw 'write' }
 if ($f.ContainsKey('groupIds') -or $f.groups.Count) {
  if ($f.mode -cne 'review' -or $f.groupIds -isnot [array] -or
      $f.groupIds.Count -ne $f.groups.Count) { throw 'group IDs' }
  $ids=@{}
  foreach ($id in $f.groupIds) {
   if ($id -isnot [int] -or $id -lt 1 -or $ids.ContainsKey($id)) { throw 'group ID' }
   $ids[$id]=$true
  }
 }
 foreach ($g in $f.groups) {
  if ($f.mode -cne 'review' -or $g.Count -ne 2 -or $g[0] -isnot [string]) { throw 'group' }
  foreach ($item in $g[1]) {
   if ($item.Count -ne 3 -or $item[2] -isnot [string] -or
    !(ValidRange $f.text $item[0] $item[1])) { throw 'position' }
  }
 }
 foreach ($m in $f.marks) {
  if ($m -isnot [array] -or $m.Count -ne 3 -or $m[2] -isnot [string] -or $m[2] -cnotin $palette.Keys -or
   !(ValidRange $f.text $m[0] $m[1])) { throw 'mark' }
 }
}

function NewLabel($caption, $face) {
 $label=[Windows.Forms.Label]::new()
 $label.Text=$caption
 $label.Font=$face
 $label.UseMnemonic=$false
 $label.AutoSize=$false
 return $label
}

function ReviewColorLegend($highContrast) {
 if ($highContrast) {
  return (L '밑줄은 가림, 굵은 글씨는 다른 검토 표시입니다.' 'Underlines mark masks. Bold text marks other review highlights.')
 }
 return (L '파랑 가명 · 회색 밑줄 가림 · 진한 분홍 원문 확인 · 노랑 금액·업무 정보 · 하늘색 비율 · 주황 재확인 · 민트색 남긴 원문 · 연한 분홍 원문·주의 · 보라 제외' 'Blue: alias · gray underline: mask · dark pink: check · yellow: amounts and business details · cyan: % · orange: recheck · mint: kept · light pink: visible or warning · purple: skipped')
}

function NewButton($id, $caption) {
 $b=[Windows.Forms.Button]::new()
 $b.Text=$caption
 $b.AccessibleName=$caption
 $b.Tag=$id
 $b.UseMnemonic=$false
 $b.UseVisualStyleBackColor=$true
 $b.Padding=[Windows.Forms.Padding]::new(9,4,9,4)
 return $b
}

function AccentAction($btn) {
 if ($contrast) { return }
 $btn.UseVisualStyleBackColor=$false
 $btn.BackColor=[Drawing.Color]::FromArgb(17,99,94)
 $btn.ForeColor=[Drawing.Color]::White
 $btn.FlatStyle='Flat'
 $btn.FlatAppearance.BorderSize=1
}

function PinActions($pad,$gap) {
 $edge=$right=$surface.ClientSize.Width-$pad
 $x=$pad
 $h=2*$form.Font.Height+$gap
 $y=$surface.ClientSize.Height-$pad-$h
 foreach ($btn in $fixed) {
  $w=[Math]::Min($edge-$pad,$btn.PreferredSize.Width+4)
  if ($btn -eq $main) {
   $right=$edge-$w
   $btn.SetBounds($right,$y,$w,$h)
  } else {
   if ($x+$w -gt $right) { $x=$pad; $right=$edge; $y-=$h+$gap }
   $btn.SetBounds($x,$y,$w,$h)
   $x+=$w+$gap
  }
 }
 if ($frame.mode -ceq 'clipboard' -and $status.Text) {
  $width=$edge-$pad
  $height=$status.GetPreferredSize([Drawing.Size]::new($width,0)).Height
  $y-=$height+$gap
  $status.SetBounds($pad,$y,$width,$height)
 }
 $pane.SetBounds(0,0,$surface.ClientSize.Width,[Math]::Max(0,$y-$gap))
}

function PrimaryToolbarActions {
 return 'undo','redo','previous','next','nextOpen','names','nextName'
}

function ToolbarActions {
 PrimaryToolbarActions
 return 'nextCheck','returnSearch'
}

function ArrangeToolbar($pad,$gap,$width) {
 $row=2*$form.Font.Height+$gap
 $left=$pad
 $right=$width-$pad
 $available=[Math]::Max(1,$right-$left)
 $script:overflowIds=@()
 $y=$gap
 $moreWidth=[Math]::Min($available,$more.PreferredSize.Width+4)
 $limit=$right-$moreWidth-$gap
 $x=$left
 # Keep the active name-navigation action within reach even in a narrow window.
 $reserve=if ($toolbarWidths.nextName -le $limit-$left) { $toolbarWidths.nextName+$gap } else { 0 }
 foreach ($id in PrimaryToolbarActions) {
  if ($id -ceq 'nextName') { $reserve=0 }
  $btn=$toolbarButtons[$id]
  $w=$toolbarWidths[$id]
  $fits=$x+$w+$reserve -le $limit
  $btn.Visible=$fits
  if ($fits) {
   $btn.SetBounds($x,$y,$w,$row)
   $x+=$w+$gap
  } else { $script:overflowIds += $id }
 }
 $script:overflowIds += 'nextCheck','returnSearch'
 foreach ($id in $overflowIds) { $toolbarButtons[$id].Visible=$false }
 $more.SetBounds($right-$moreWidth,$y,$moreWidth,$row)
 $y+=$row+$gap
 $findWidth=$findOriginal.PreferredSize.Width+4
 $copyWidth=$findCopy.PreferredSize.Width+4
 $minQuery=10*$form.Font.Height+2*$gap+2
 $queryWidth=[Math]::Max($minQuery,$available-$toggleWidth-$findWidth-$copyWidth-3*$gap)
 $x=$left
 foreach ($pair in @(@($toggle,$toggleWidth),@($queryBox,$queryWidth),@($findOriginal,$findWidth),@($findCopy,$copyWidth))) {
  $controlWidth=[Math]::Min($available,$pair[1])
  if ($x -gt $left -and $x+$controlWidth -gt $right) { $x=$left; $y+=$row+$gap }
  $pair[0].SetBounds($x,$y,$controlWidth,$row)
  $x+=$controlWidth+$gap
 }
 $queryHeight=$query.PreferredHeight
 $query.SetBounds($gap,[Math]::Max(0,[int](($queryBox.ClientSize.Height-$queryHeight)/2)),
  [Math]::Max(1,$queryBox.ClientSize.Width-2*$gap),$queryHeight)
 $height=$y+$row+$gap
 $toolbar.Size=[Drawing.Size]::new($width,$height)
 return $height
}

function FitToolbar($pad,$gap) {
 $width=$surface.ClientSize.Width
 $budget=[Math]::Max(0,$pane.Height-5*$form.Font.Height)
 $height=ArrangeToolbar $pad $gap $width
 if ($height -gt $budget) {
  $width=[Math]::Max(1,$width-$sys::VerticalScrollBarWidth)
  $height=ArrangeToolbar $pad $gap $width
 }
 $top=[Math]::Min($height,$budget)
 $toolbarHost.SetBounds(0,0,$surface.ClientSize.Width,$top)
 $pane.SetBounds(0,$top,$pane.Width,$pane.Height-$top)
}

function ArrangeSelection($x,$y,$width,$gap) {
 $buttonHeight=[Math]::Max($options.PreferredSize.Height,$nextMatch.PreferredSize.Height)
 $right=$x+$width
 $optionWidth=[Math]::Min($width,$options.PreferredSize.Width+4)
 $optionX=$right-$optionWidth
 $nextWidth=[Math]::Max(1,[Math]::Min($width-$optionWidth-$gap,$nextMatchWidth))
 $nextX=$optionX-$gap-$nextWidth
 $labelWidth=$nextX-$gap-$x
 $stack=$labelWidth -lt 7*$form.Font.Height
 if ($stack) { $labelWidth=$width }
 $height=3*$font.Height+4
 $rowHeight=[Math]::Max($height,$buttonHeight)
 $buttonY=$y
 $labelY=$y+[int](($buttonHeight-[Math]::Min($buttonHeight,$height))/2)
 if ($stack) {
  $buttonY=$y+$height+$gap
  $labelY=$y
  $rowHeight=$height+$gap+$buttonHeight
 }
 $status.SetBounds($x,$labelY,$labelWidth,$height)
 $options.SetBounds($optionX,$buttonY,$optionWidth,$buttonHeight)
 $nextMatch.SetBounds($nextX,$buttonY,$nextWidth,$buttonHeight)
 return $rowHeight
}

function Arrange {
 $gap=[Math]::Max(8, [int]($form.Font.Height / 2))
 $pad=2 * $gap
 PinActions $pad $gap
 if ($toolbar) { FitToolbar $pad $gap }
 $w=[Math]::Max(200, $pane.ClientSize.Width - 2 * $pad -
  $sys::VerticalScrollBarWidth)
 $pane.SuspendLayout()
 try {
  $y=$pad
  foreach ($label in @($heading,$hint,$reviewLegend)) {
   if (!$label) { continue }
   $h=$label.GetPreferredSize([Drawing.Size]::new($w,0)).Height
   $label.SetBounds($pad, $y, $w, $h)
   $y += $h + $gap
  }
  if ($tree) {
   $wide=$w -gt 37 * $form.Font.Height
   $side=if ($wide) { [int]($w * 0.34) } else { $w }
   $tree.Visible=!$script:collapsed
  }
  $x=0; $line = 0; $offset = 0
  $cells=@()
  foreach ($c in $tools) {
   $size=$c.GetPreferredSize([Drawing.Size]::new($w,0))
   $cw=[Math]::Min($w, $size.Width + 4)
   $ch=[Math]::Max($size.Height + 4, $form.Font.Height + 2 * $gap)
   if ($x -gt 0 -and $x + $cw -gt $w) {
    $offset += $line + $gap
    $x=0; $line = 0
   }
   $cells += ,@($c, $x, $offset, $cw, $ch)
   $x += $cw + $gap
   $line=[Math]::Max($line, $ch)
  }
  $messageHeight=if (!$tree -and $frame.mode -cne 'clipboard') { 2*$form.Font.Height+4 } else { 0 }
  $left=0; $selectionHeight=0; $treeY=$y
  if ($tree -and !$script:collapsed) {
   if ($wide) { $left=$side+$gap }
   else {
    $th=4*$form.Font.Height
    $tree.SetBounds($pad,$y,$side,$th)
    $y+=$th+$gap
   }
  }
  if ($tree) {
   $selectionHeight=(ArrangeSelection ($pad+$left) $y ($w-$left) $gap)+$gap
   $y+=$selectionHeight
  }
  $spacing=if ($messageHeight) { 4*$gap } else { 3*$gap }
  $available=$pane.ClientSize.Height - $y - $offset - $line - $messageHeight - $spacing
  $height=[Math]::Max(5*$form.Font.Height,$available)
  if ($left) { $tree.SetBounds($pad,$treeY,$side,$height+$selectionHeight) }
  if ($preview) {
   if ($w -gt 37*$form.Font.Height) {
    $side=[int]($w*0.42)
    $doc.SetBounds($pad,$y,$side,$height)
    $preview.SetBounds($pad+$side+$gap,$y,$w-$side-$gap,$height)
    $y+=$height+$gap
   } else {
    $half=[Math]::Max(4*$form.Font.Height,[int](($height-$gap)/2))
    $doc.SetBounds($pad,$y,$w,$half)
    $preview.SetBounds($pad,$y+$half+$gap,$w,$half)
    $y+=2*($half+$gap)
   }
  } else {
   $doc.SetBounds(($pad+$left), $y, ($w-$left), $height)
   $y += $height + $gap
  }
  if ($messageHeight) {
   $status.SetBounds($pad,$y,$w,$messageHeight)
   $y+=$messageHeight+$gap
  }
  foreach ($cell in $cells) {
   $cell[0].SetBounds($pad + $cell[1], $y + $cell[2], $cell[3], $cell[4])
  }
  $pane.AutoScrollMinSize=[Drawing.Size]::new(0, ($y + $offset + $line + $pad))
 } finally { $pane.ResumeLayout($true) }
}

function ShowStatus($message) {
 if ($frame.mode -ceq 'clipboard' -and $frame.status -and $message -cne $frame.status) {
  $message=$frame.status+[Environment]::NewLine+$message
 }
 if ($status.Text -ceq $message) { return }
 $status.Text=$status.AccessibleName=$message
 if ($tree) { $status.Select(0,0); $status.ScrollToCaret() }
 if ($frame.mode -ceq 'clipboard' -and $surface.Visible) { Arrange }
}

function ClearTarget {
 $script:guidePlace=$null
 $doc.Select($doc.SelectionStart,0)
 DescribeSelection
}

function SelectNode($node) {
 $at=$node.Tag
 if (!$at) { ClearTarget; return }
 $script:guidePlace=if ($at[0] -eq $at[1]) { $node }
 $doc.Select($at[0],($at[1]-$at[0]))
 $doc.ScrollToCaret()
 DescribeSelection
}

function SelectMarker($hit,$press=$null) {
 $a=$doc.SelectionStart
 $n=$doc.SelectionLength
 $right=$hit.Button -eq 'Right' -and $frame.mode -eq 'review'
 if ($right) { $doc.Select($a,0) }
 elseif ($hit.Button -ne 'Left') { return }
 elseif ($press -and !$press.Extend) {
  $from=$press.Index
  $to=$doc.GetCharIndexFromPosition($hit.Location)
  if ($from -ne $to) {
   # Keep a native drag only if its selection reaches both endpoints.
   if ($n -and ([Math]::Min($from,$to) -lt $a-1 -or [Math]::Max($from,$to) -gt $a+$n)) {
    $doc.Select($a,0)
   }
   return
  }
  # RichEdit can retain the old range on the first click after a menu.
  # A fresh single click must resolve its own marker.
  if ($n) { $doc.Select($a,0) }
 } elseif ($n) { return }
 if (!$doc.TextLength) { return }
 $at=$doc.GetCharIndexFromPosition($hit.Location)
 $p=$doc.GetPositionFromCharIndex($at)
 if ($at -gt 0 -and $hit.X -lt $p.X) {
  $at--
  $p=$doc.GetPositionFromCharIndex($at)
 }
 if ($hit.X -lt $p.X -or $hit.Y -lt $p.Y -or $hit.Y -ge $p.Y+$doc.Font.Height) { return }
 $q=$doc.GetPositionFromCharIndex($at+1)
 if ($q.Y -ne $p.Y -or $q.X -le $p.X -or $hit.X -ge $q.X) { return }
 if ($right -and $at -ge $a -and $at -lt $a+$n) { $doc.Select($a,$n); return }
 if ($frame.mode -in 'nameHits','batch') {
  $t=$frame.text
  $i=$t.LastIndexOf([char]10,$at)+1
  $j=$t.IndexOf([char]10,$at)
  if ($j -lt 0) { $j=$t.Length }
  if ($i -le $at -and $at -lt $j) { $doc.Select($i,$j-$i) }
  return
 }
 foreach ($m in $frame.marks) {
  if ($m[2] -in 'alias','mask','uncertain','conflict','pending','excepted','kept','disclosed','amount','ratio','business' -and
   $at -ge $m[0] -and $at -lt $m[1]) {
   $doc.Select($m[0],$m[1]-$m[0])
   return
  }
 }
}

function FindKey($key) {
 if ($key.KeyCode -eq 'Enter' -and !$key.Modifiers -and !$query.Composing) {
  $key.SuppressKeyPress = $true
  $target = if ($frame.findOriginal) { $findOriginal } else { $findCopy }
  if ($target) { Decide $target $true }
 }
}

function ReviewKey($key) {
 if ($frame.mode -cne 'review' -or $dialog -or $menu -or $overflow.Visible -or
     $query.Composing -or $key.Alt -or $key.Shift) { return }
 if ($key.Control -and $key.KeyCode -eq 'C') {
  if (!$doc.Focused -or $key.Window -ne $doc.Handle) { return }
  $key.SuppressKeyPress=$true
  if (!$busy -and !$answer) {
   ShowStatus (L '검토 중에는 복사할 수 없습니다. 사본을 만든 뒤 복사하세요.' 'You can copy text after you create the local copy.')
  }
  return
 }
 if ($key.Control -and $key.KeyCode -in 'Z','Y') {
  if ($query.Focused -or !$form.ContainsFocus -or !$doc.Focused -or $key.Window -ne $doc.Handle) { return }
  $key.SuppressKeyPress=$true
  if ($key.Repeat -or !$key.Recent -or !$key.Follows($historyReady)) { return }
  $id=if ($key.KeyCode -eq 'Z') { 'undo' } else { 'redo' }
  if ($busy -or $answer) {
   if ($historyShortcut.Id -ceq $id -and $historyShortcut.Pending.Count -lt 8) {
    $historyShortcut.Pending.Enqueue($key)
   }
   return
  }
  DispatchHistory @{Id=$id; Pending=[Collections.Generic.Queue[object]]::new()}
  return
 }
 if ($busy -or $answer) { return }
 if ($key.Control -and $key.KeyCode -eq 'F') {
  [void]$query.Focus()
  $query.SelectAll()
 } elseif (!$key.Modifiers -and $key.KeyCode -eq 'F3') {
  if ([string]::IsNullOrWhiteSpace($query.Text)) { [void]$query.Focus() }
  else {
   $target=if ($frame.findOriginal) { $findOriginal } else { $findCopy }
   Decide $target $true
  }
 } else { return }
 $key.SuppressKeyPress=$true
}

function RefreshSearch {
 $original=[bool]$frame.findOriginal
 $query.AccessibleDescription=if ($original) { L 'Enter로 원본에서 찾습니다.' 'Press Enter to find in the original.' }
       else { L 'Enter로 사본에서 찾습니다.' 'Press Enter to find in the copy.' }
 $findOriginal.NotifyDefault($original)
 $findCopy.NotifyDefault(!$original)
}

function RefreshListToggle {
 $toggle.Text=$toggle.AccessibleName=if ($collapsed) { L '목록 열기' 'Show list' }
       else { L '목록 접기' 'Hide list' }
}

function Navigation {
 $script:queryBox=[Windows.Forms.Panel]::new()
 $queryBox.BorderStyle='FixedSingle'
 $queryBox.BackColor=[Drawing.SystemColors]::Window
 $queryBox.Cursor=[Windows.Forms.Cursors]::IBeam
 $queryBox.add_Click({ if ($queryBox -eq $this) { [void]$query.Focus() } })
 $script:query=[ColviaReviewInput]::new()
 $query.BorderStyle='None'
 $query.AccessibleName=L '검색어' 'Search text'
 $query.MaxLength=256
 $query.Text=$script:queryText
 $query.add_TextChanged({ ClearTarget })
 $query.add_KeyDown({ param($sender,$key) FindKey $key })
 $queryBox.Controls.Add($query)
 $toolbar.Controls.Add($queryBox)
 $script:tree=[Windows.Forms.TreeView]::new()
 $tree.AccessibleName=L '목차와 이름, 가림 목록' 'Outline, names and masks'
 $tree.HideSelection=$false
 $tree.DrawMode='OwnerDrawText'
 $tree.add_DrawNode({ param($sender,$draw) DrawTreePlace $draw })
 $script:treePlaces=@{}
 $script:selectedPlace=$script:guidePlace=$null
 $tree.ShowNodeToolTips=$true
 $tree.ItemHeight=$form.Font.Height + 9
 $tree.BeginUpdate()
 try {
  for ($i=0; $i -lt $frame.groups.Count; $i++) {
   $group=$frame.groups[$i]
   $node=$tree.Nodes.Add([string]$frame.groupIds[$i],$group[0])
   $node.ToolTipText=$group[0]
   foreach ($item in $group[1]) {
    $child=$node.Nodes.Add($item[2])
    $child.Tag=$item
    $child.ToolTipText=$item[2]
    if ($item[0] -lt $item[1]) { $treePlaces["$($item[0])/$($item[1])"]=$child }
   }
  }
  foreach ($saved in $listOpen) {
   $matching=FindListGroup $saved
   if ($matching) { $matching.Expand() }
  }
 } finally { $tree.EndUpdate() }
 $tree.add_NodeMouseClick({
  param($sender,$hit)
  if ($busy -or $answer -or $hit.Button -ne 'Left') { return }
  SelectNode $hit.Node
  if (!$hit.Node.Tag -and $sender.HitTest($hit.Location).Location -eq 'Label') { $hit.Node.Expand() }
 })
 $tree.add_AfterSelect({
  param($sender, $change)
  if (!$busy -and !$answer -and $change.Action -eq 'ByKeyboard') { SelectNode $change.Node }
 })
 $pane.Controls.Add($tree)
 $script:toggle=NewButton 'toggle' (L '목록 열기' 'Show list')
 $openWidth=$toggle.PreferredSize.Width
 $toggle.Text=L '목록 접기' 'Hide list'
 $script:toggleWidth=[Math]::Max($openWidth,$toggle.PreferredSize.Width)+4
 RefreshListToggle
 $toggle.add_Click({
  if ($busy -or $answer -or (RejectPointer 'toggle' $inputKind.Keyboard)) { return }
  $script:collapsed = !$script:collapsed
  RefreshListToggle
  Arrange
 })
 $toolbar.Controls.Add($toggle)
}


function FindListGroup($id) {
 if ($id) { $tree.Nodes.Find($id,$false) }
}

function RestoreListTop {
 if (!$tree.Nodes.Count -or !$listTop) { return }
 $group=FindListGroup $listTop.GroupId
 if (!$group) {
  $tree.TopNode=$tree.Nodes[[Math]::Min($listTop.GroupIndex,$tree.Nodes.Count-1)]
  return
 }
 $top=$group
 $childIndex=$listTop.ChildIndex
 if ($null -ne $childIndex -and $group.IsExpanded) {
  $children=@($group.Nodes | Where-Object { $_.Tag[2] -ceq $listTop.Caption })
  if ($listTop.Caption -and $children.Count -eq 1) { $top=$children[0] }
  elseif ($childIndex -lt $group.Nodes.Count) {
   $child=$group.Nodes[$childIndex]
   if ($child.Tag[0] -eq $listTop.Start -and $child.Tag[1] -eq $listTop.End) { $top=$child }
  }
 }
 $tree.TopNode=$top
}

function DrawTreePlace($draw) {
 $chosen=$draw.Node -eq $selectedPlace
 if (!$chosen -and !$draw.State.HasFlag([Windows.Forms.TreeNodeStates]::Selected)) {
  $draw.DrawDefault=$true
  return
 }
 $brush=[Drawing.SystemBrushes]::Window
 $back=[Drawing.SystemColors]::Window
 $fore=[Drawing.SystemColors]::WindowText
 if ($chosen) {
  if ($tree.Focused) {
   $brush=[Drawing.SystemBrushes]::Highlight
   $back=[Drawing.SystemColors]::Highlight
   $fore=[Drawing.SystemColors]::HighlightText
  } else {
   $brush=[Drawing.SystemBrushes]::Control
   $back=[Drawing.SystemColors]::Control
   $fore=[Drawing.SystemColors]::ControlText
  }
 }
 $draw.Graphics.FillRectangle($brush,$draw.Bounds)
 [Windows.Forms.TextRenderer]::DrawText($draw.Graphics,$draw.Node.Text,$tree.Font,$draw.Bounds,$fore,
  [Windows.Forms.TextFormatFlags]'SingleLine, VerticalCenter, NoPrefix, NoPadding')
 if ($tree.Focused -and $draw.State.HasFlag([Windows.Forms.TreeNodeStates]::Focused)) {
  [Windows.Forms.ControlPaint]::DrawFocusRectangle($draw.Graphics,$draw.Bounds,$fore,$back)
 }
}

function MatchTree($left,$right) {
 if ($guidePlace -and ($left -ne $right -or $left -ne $guidePlace.Tag[0])) {
  $script:guidePlace=$null
 }
 $next=if ($guidePlace) { $guidePlace } else { $treePlaces["$left/$right"] }
 if ($next -ne $selectedPlace) {
  $script:selectedPlace=$next
  $tree.Invalidate()
 }
 # Keep the keyboard's navigation node while it is using the tree.
 if ($tree.Focused -or !$tree.Visible) { return }
 $native=if ($next -and $next.Parent.IsExpanded -and $next.IsVisible) { $next } else { $null }
 if ($tree.SelectedNode -eq $native) { return }
 $top=$tree.TopNode
 $tree.SelectedNode=$native
 if ($top) { $tree.TopNode=$top }
}

function SelectionKind($row) {
 if (!$row) { return }
 if ($row -match '번호나 기술 표기, 주소로 대상을 알아볼 수 있는지 확인|Check whether a number, technical term or address identifies someone') {
  return (L '번호·기술 표기·주소 일부 확인' 'Check number, technical term or address')
 }
 foreach ($part in $row -split ' · ') {
  if ($part -match '^(문맥상 확인할 금액|Amount to check in context)(?: “|$)') { return (L '금액' 'Amount') }
  if ($part -match '^(문맥상 확인할 비율|Percentage to check in context)(?: “|$)') { return (L '비율' 'Percentage') }
 }
}

function NewReviewFace($family,$size) {
 try {
  $face=[Drawing.Font]::new($family,$size)
  if ($face.Name -ceq $family) { return $face }
  $face.Dispose()
 } catch {}
}

function PaintSymbols($view,[string]$text) {
 if (!$symbolFont -and !$emojiFont) { return }
 $pattern='(?<delimiter>[\u27E6\u27E7]+)|(?:[\uD83C-\uD83E][\uDC00-\uDFFF]\uFE0F?(?:\u200D(?=[\uD83C-\uD83E][\uDC00-\uDFFF]))?)+'
 foreach ($run in [regex]::Matches($text,$pattern)) {
  $regular,$strong=if ($run.Groups['delimiter'].Success -or !$emojiFont) {
   $symbolFont,$symbolBold
  } else { $emojiFont,$emojiBold }
  if (!$regular) { continue }
  $view.Select($run.Index,$run.Length)
  $selected=$view.SelectionFont
  try { $view.SelectionFont=if ($selected -and $selected.Bold -and $strong) { $strong } else { $regular } }
  finally { if ($selected) { $selected.Dispose() } }
 }
}

function PaintDocument {
 $doc.DetectUrls = $false
 $doc.ReadOnly = $true
 $doc.ShortcutsEnabled = $false
 $doc.EnableAutoDragDrop = $false
 $doc.AllowDrop = $false
 $doc.ContextMenuStrip = $emptyMenu
 $doc.HideSelection = $false
 $doc.add_KeyDown({
  param($control, $key)
  if (($key.Control -and $key.KeyCode -in 'C','X','Insert') -or
   ($key.Shift -and $key.KeyCode -eq 'Delete')) {
   $key.SuppressKeyPress = $true
  }
 })
 $doc.Text = $frame.text
 if (![string]::Equals($doc.Text, $frame.text, $ordinal)) { throw 'text' }
 foreach ($m in $frame.marks) {
  if ($m[0] -eq $m[1]) { continue }
  $doc.Select($m[0], ($m[1] - $m[0]))
  if (!$contrast) {
   $doc.SelectionBackColor = $palette[$m[2]]
   $doc.SelectionColor = [Drawing.Color]::FromArgb(19,41,54)
  }
  if ($m[2] -ceq 'mask') { $doc.SelectionFont=$maskFont }
  elseif ($m[2] -in 'heading','warning','pending' -or $contrast) {
   $doc.SelectionFont = $bold
  }
 }
 PaintSymbols $doc $frame.text
 $at = $frame.focus
 $length = $at[1] - $at[0]
 if ($frame.mode -in 'original','restored','restoreCandidate','reveal','policy','confirmKeep') {
  $length = 0
  $doc.add_SelectionChanged({
   if ($this.SelectionLength -gt 0) { $this.DeselectAll() }
  })
 }
 $doc.Select($at[0], $length)
}

function PickResult {
 $dialog=[Windows.Forms.OpenFileDialog]::new()
 try {
  $dialog.Title=L '결과 파일 선택' 'Choose the result file'
  $dialog.Filter=L '텍스트 또는 마크다운 (*.txt, *.md)|*.txt;*.md' 'Text or Markdown (*.txt, *.md)|*.txt;*.md'
  $dialog.Multiselect=$false
  $dialog.CheckFileExists=$true
  $dialog.RestoreDirectory=$true
  $dialog.DereferenceLinks=$false
  if ($dialog.ShowDialog($form) -ne 'OK') { return }
  $path=$dialog.FileName
  if (![IO.Path]::IsPathRooted($path) -or [IO.Path]::GetExtension($path) -notin '.txt','.md') {
   ShowStatus (L '확장자가 .txt 또는 .md인 파일을 선택하세요.' 'Choose a .txt or .md file.')
   return
  }
  return $path
 } finally { $dialog.Dispose() }
}

function PickSave($owner=$form,$page=$frame) {
 $picker=[Windows.Forms.SaveFileDialog]::new()
 try {
  $picker.Title=L '새 파일로 저장' 'Save as a new file'
  $picker.FileName=if ($page.saveName) { $page.saveName } elseif ($page.mode -ne 'restored') { 'colvia-copy.txt' } else { 'colvia-reply.md' }
  if ($picker.FileName -cmatch '\Acolvia-copy-[0-9a-f]{6}\.md\z') { $picker.DefaultExt='md' }
  $picker.Filter=L '텍스트 또는 마크다운|*.txt;*.md' 'Text or Markdown|*.txt;*.md'
  $picker.RestoreDirectory=$true
  $picker.DereferenceLinks=$false
  $picker.OverwritePrompt=$false
  if ($picker.ShowDialog($owner) -ne 'OK') { return }
  if ([IO.File]::Exists($picker.FileName)) {
   $message=L '다른 파일 이름을 선택하세요.' 'Choose a new filename.'
   if ($page.mode -ceq 'confirmSave') {
    $dialogStatus.Text=$dialogStatus.AccessibleName=@($page.status,$message).Where({$_}) -join [Environment]::NewLine
    ArrangeOwned $dialog
   } else { ShowStatus $message }
   return
  }
  return $picker.FileName
 } finally { $picker.Dispose() }
}

function AllowsAction($page,$id) {
 return ($id -cin @($page.actions | ForEach-Object { $_[0] }))
}

function RejectPointer($id,$keyboard) {
 return (!$keyboard -and $lastPointer -and $lastDecision -and
  $lastDecision.ElapsedMilliseconds -lt $sys::DoubleClickTime -and
  (!$reused -or $id -cne $lastAction -or
   $id -cnotin 'search','searchOriginal','next','previous','nextOpen','nextCheck','returnSearch','nextName','nextMatch'))
}

function RecordAction($id,$keyboard) {
 $script:historyShortcut=$null
 $script:lastAction=$id
 $script:lastPointer=!$keyboard
 $script:lastDecision=[Diagnostics.Stopwatch]::StartNew()
}

function Decide($btn,$keyboard=$false) {
 if (!$btn -or $btn.Enabled -eq $false -or $null -ne $script:answer -or $script:busy) { return }
 $id=$btn.Tag
 if (!(AllowsAction $frame $id)) { return }
 if (RejectPointer $id $keyboard) {
  ShowStatus (L '화면이 바뀌었습니다. 내용을 확인한 뒤 다시 선택하세요.' 'The view changed. Check the content and choose again.')
  return
 }
 if ($id -ceq 'options') { $script:origin=[Windows.Forms.Cursor]::Position }
 $script:busy=$true
 try {
  $a=0; $b = 0; $value = ''
  if ($tree) {
   $script:queryText=$query.Text
   $script:viewStart=$doc.GetCharIndexFromPosition([Drawing.Point]::new(2,2))
   if ($id -in 'search','searchOriginal','names','nextName' -and
    !$frame.actions.Where({$_[0] -eq 'returnSearch'}).Count) { $script:reading=$viewStart }
   if ($id -in 'approve','cancel','names','nextName') {
    $a=$doc.SelectionStart; $b = $a + $doc.SelectionLength
   }
  }
  if ($id -in 'inspect','alias','mask','keep','skip','options','pickName','search','searchOriginal','next','previous','nextMatch','nextOpen','nextCheck') {
   $a=$doc.SelectionStart
   $b=$a + $doc.SelectionLength
   if ($id -in 'search','searchOriginal') {
    $value=$query.Text
    if ([string]::IsNullOrWhiteSpace($value)) {
     ClearTarget
     ShowStatus (L '찾을 표현을 입력하세요.' 'Enter text to find.')
     [void]$query.Focus()
     return
    }
    $script:searching=$true
   }
   if (($a -eq $b -and $id -in 'inspect','alias','mask','keep','skip','options') -or
    ($id -eq 'options' -and [string]::IsNullOrWhiteSpace($doc.SelectedText)) -or !(ValidRange $frame.text $a $b) -or
    ![string]::Equals($doc.SelectedText, $frame.text.Substring($a, ($b-$a)),
        $ordinal)) {
    ShowStatus (L '본문에서 적용할 부분을 다시 선택하세요.' 'Select the passage in the document.')
    [void]$doc.Focus()
    return
   }
   if ($id -eq 'pickName') {
    if ($b -gt $a -and [int]$frame.text[$b-1] -eq 10) { $b-- }
    $part=$frame.text.Substring($a,($b-$a))
    if ([string]::IsNullOrWhiteSpace($part) -or $part -match '[\r\n]') {
     ShowStatus (L '목록에서 한 줄의 일부를 선택하세요.' 'Select text in a single row.')
     [void]$doc.Focus()
     return
    }
   }
  } elseif ($id -cin 'editAgain','reviewVisible' -and $frame.mode -cin 'approved','clipboard') {
   $a=$b=ReadingOffset $doc $frame.text
  } elseif ($id -eq 'paste') {
   $value=$doc.Text
   if (![string]::IsNullOrWhiteSpace($value)) {
    $value=$value.Replace([Environment]::NewLine, [string][char]10)
   } else {
    ShowStatus (L '답변을 붙여 넣거나 파일을 선택하세요.' 'Paste the response or choose a file.')
    [void]$doc.Focus()
    return
   }
  } elseif ($id -eq 'file') {
   $value=PickResult
   if (!$value) { return }
  } elseif ($id -eq 'save') {
   $value=PickSave
   if (!$value) { return }
  } elseif ($id -eq 'copyNow') {
   if ($frame.mode -cne 'clipboard' -or !$frame.text.Length) { throw 'copy' }
   if (![string]::Equals($doc.Text, $frame.text, $ordinal)) { throw 'copy' }
  }
  RecordAction $id $keyboard
  $script:answer=Reply $id $a $b $value
  $timer.Start()
 } finally { $script:busy = $false }
}

function ReadingOffset($body,[string]$text) {
 if (!$body -or !$body.IsHandleCreated -or !$body.Visible -or
     ![string]::Equals($body.Text,$text,$ordinal)) { return 0 }
 $start=[ColviaReadingPosition]::Capture($body,$true)
 if (Boundary $text $start) { return $start }
 if ($start -gt 0 -and (Boundary $text ($start-1))) { return ($start-1) }
 return 0
}

function DescribeSelection {
 $start=$doc.SelectionStart
 $count=$doc.SelectionLength
 MatchTree $start ($start+$count)
 $options.Enabled=$count -gt 0 -and (AllowsAction $frame 'options') -and
  (ValidRange $frame.text $start ($start+$count)) -and ![string]::IsNullOrWhiteSpace($doc.SelectedText)
 if (!$options.Enabled) {
  if ($guidePlace) { ShowStatus $guidePlace.Tag[2] } else { ShowStatus $guide }
  return
 }
 $kind=if ($selectedPlace) { SelectionKind $selectedPlace.Tag[2] }
 $prefix=$frame.text.Substring(0,$start)
 $number=1+$start-$prefix.Replace([string][char]10,'').Length
 if ($kind) {
  $lineStart=$prefix.LastIndexOf([char]10)+1
  $column=[regex]::Matches($prefix.Substring($lineStart),'[\uD800-\uDBFF][\uDC00-\uDFFF]|[\s\S]').Count+1
  ShowStatus (L ("{0} · 본문 {1}행 {2}번째 문자에서 시작" -f $kind,$number,$column) ("{0} · Line {1}, character {2}" -f $kind,$number,$column))
  return
 }
 $kind=$labels["$start/$count"]
 if ($kind) { ShowStatus (L ("{0} · 본문 {1}행 선택" -f $kind,$number) ("{0} · Line {1} selected" -f $kind,$number)) }
 else { ShowStatus (L ("본문 {0}행 선택" -f $number) ("Line {0} selected" -f $number)) }
}

function PositionFrame($copyPosition=$null) {
 if (!$reused) { [void]$doc.Focus() }
 $anchor=$null
 if ($tree) {
  $a=$frame.focus[0]; $n=$frame.focus[1]-$a
  $readAnchor=$frame.locate -and !$n -and $null -ne $reading
  if ($readAnchor -or (!$frame.locate -and !$reused -and $viewStart)) {
   $doc.Select($doc.TextLength,0); $doc.ScrollToCaret()
   if ($readAnchor) {
    $a=[Math]::Min($doc.TextLength,[int]$reading); $n=0
    $script:reading=$null
   } else {
    $doc.Select([Math]::Min($doc.TextLength,$viewStart),0); $doc.ScrollToCaret()
   }
  }
  if ($searching -and !$n -and (Boundary $frame.text $viewStart)) { $a=$viewStart }
  $doc.Select($a,$n)
 }
 if ($copyPosition) { $anchor=$copyPosition.Anchor }
 elseif ($tree -and $frame.locate -and !$n -and !$readAnchor) { $anchor=$a }
 if ($null -eq $anchor -and (!$reused -or $n -or $frame.locate)) { $doc.ScrollToCaret() }
 if ($tree) {
  DescribeSelection
  if ($frame.status) { ShowStatus $frame.status }
 } elseif ($frame.status -and $frame.mode -cne 'clipboard') { ShowStatus $frame.status }
 if ($tree -and $script:searching) {
  [void]$query.Focus()
  $query.SelectAll()
 }
 $script:searching = $false
 # Restore the viewport after focus and layout and before the first refresh.
 if ($copyPosition) { $pane.AutoScrollPosition=[Drawing.Point]::new(0,$copyPosition.PaneY) }
 if ($null -ne $anchor) { [ColviaReadingPosition]::Restore($doc,$anchor) }
 if (!$reused) { $surface.Refresh() }
}

function CopyToolbar {
 $labels=@{
  undo=(L '실행 취소' 'Undo'); redo=(L '다시 실행' 'Redo')
  previous=(L '이전 표시' 'Previous highlight'); next=(L '다음 표시' 'Next highlight')
  nextOpen=(L '다음 확인할 곳' 'Next to check'); nextCheck=(L '다음 재검토 항목' 'Next item to recheck')
  names=(L '이름·주소 찾기' 'Find names or text'); nextName=(L '다음 이름' 'Next name')
  returnSearch=(L '검색 전 위치로' 'Back to reading')
  searchOriginal=(L '원본에서 찾기' 'Find in original'); search=(L '사본에서 찾기' 'Find in copy')
 }
 $alternates=@{
  names=(L '이름 검색 결과' 'Name results')
 }
 $script:toolbarButtons=@{}
 $script:toolbarWidths=@{}
 $ids=@(ToolbarActions)
 $index=0
 foreach ($id in $ids + @('searchOriginal','search')) {
  $btn=NewButton $id $labels[$id]
  $btn.Font=$font
  $width=$btn.PreferredSize.Width
  if ($alternates.ContainsKey($id)) {
   $btn.Text=$alternates[$id]
   $width=[Math]::Max($width,$btn.PreferredSize.Width)
   $btn.Text=$labels[$id]
  }
  $toolbarWidths[$id]=$width+4
  $btn.TabIndex=$index++
  $btn.add_Click({
   try { if ($toolbar -and $toolbar.Contains($this)) { Decide $this $inputKind.Keyboard } } catch { StopWindow }
  })
  $toolbarButtons[$id]=$btn
  $toolbar.Controls.Add($btn)
 }
 $script:findCopy=$toolbarButtons.search
 $script:findOriginal=$toolbarButtons.searchOriginal
 $toggle.TabIndex=$ids.Count+1
 $queryBox.TabIndex=$toggle.TabIndex+1
 $findOriginal.TabIndex=$queryBox.TabIndex+1
 $findCopy.TabIndex=$queryBox.TabIndex+2
 RefreshSearch
 $script:more=NewButton 'more' (L '더 보기' 'More')
 $more.TabIndex=$ids.Count
 $toolbar.Controls.Add($more)
 $script:overflow=[Windows.Forms.ContextMenuStrip]::new()
 $more.add_Click({
  if ($busy -or $answer -or (RejectPointer 'more' $inputKind.Keyboard)) { return }
  try {
   $overflow.Items.Clear()
   foreach ($id in $overflowIds) {
    $btn=$toolbarButtons[$id]
    $item=$overflow.Items.Add($btn.Text)
    $item.Tag=$id
    $item.Enabled=$btn.Enabled
   }
   $overflow.Show($more,0,$more.Height)
  } catch { StopWindow }
 })
 $overflow.add_ItemClicked({
  param($sender,$e)
  try { Decide $toolbarButtons[$e.ClickedItem.Tag] $inputKind.Keyboard } catch { StopWindow }
 })
}

function ReviewButtons {
 if ($toolbar) {
  foreach ($btn in $toolbarButtons.Values) { $btn.Enabled=$false }
  foreach ($pair in $frame.actions) {
   $btn=$toolbarButtons[$pair[0]]
   if (!$btn) { continue }
   $btn.Text=$btn.AccessibleName=$pair[1]
   $btn.Enabled=$true
  }
  foreach ($btn in @($options,$nextMatch)) {
   $btn.Enabled=$false
   if ($btn -eq $nextMatch) { $btn.Visible=$false }
   foreach ($pair in $frame.actions) {
    if ($pair[0] -cne $btn.Tag) { continue }
    $btn.Text=$btn.AccessibleName=$pair[1]
    if ($btn -eq $nextMatch) { $btn.Visible=$btn.Enabled=$true }
    break
   }
  }
 }
 $form.CancelButton=$null
 foreach ($old in $tools+$fixed) { $old.Dispose() }
 $script:tools=@()
 $script:fixed=@()
 $script:main=$null
  $primary=@{
   review='approve'; batch='applyAll'; approved='copy'; clipboard='copyNow'
   nameHits='pickName'; paste='paste'; restored='save'; recent='openCopy'; location='showFolder'
   recover='resume'; restoreCandidate='restoreHere'
  }
  $back=$frame.mode -in 'batch','nameHits' -and
   $frame.actions.Where({$_[0] -ceq 'back'}).Count
  $tab=1
  foreach ($pair in $frame.actions) {
   if ($back -and $pair[0] -eq 'cancel') { continue }
   if ($toolbar -and $pair[0] -cnotin 'approve','cancel') { continue }
   $btn=NewButton $pair[0] $pair[1]
   $btn.TabIndex=$tab++
   if ($btn.Tag -ceq $primary[$frame.mode]) { $script:main=$btn }
   if ($btn -eq $main) { AccentAction $btn }
   $btn.add_Click({
    try {
     if (!$surface -or !$surface.Contains($this)) { return }
     Decide $this $inputKind.Keyboard
    } catch { StopWindow }
   })
   if ($btn.Tag -eq 'cancel' -or ($back -and $btn.Tag -eq 'back')) { $form.CancelButton=$btn }
   if (($btn -eq $main -and $btn.Tag -cne 'pickName') -or $btn.Tag -in 'back','cancel') {
    $surface.Controls.Add($btn)
    if ($btn -eq $main) { $script:fixed=@($btn)+$fixed }
    else { $script:fixed += $btn }
   } else {
    $pane.Controls.Add($btn)
    $script:tools += $btn
   }
  }
}

function ShowFrame($page) {
 $script:frame=$page
 $script:answer=$null
 $script:busy=$true
 $script:reviewLegend=$null
 $script:tree=$script:query=$script:queryBox=$script:toolbarHost=$script:toolbar=$script:options=$script:nextMatch=$script:findOriginal=$script:findCopy=$script:preview=$null
 try {
  $script:surface=[Windows.Forms.Panel]::new()
  $surface.Dock='Fill'
  $surface.Visible = $false
  $surface.Font=$font
  $script:pane=[Windows.Forms.Panel]::new()
  $pane.AutoScroll=$true
  $surface.Controls.Add($pane)
  $script:heading=NewLabel $frame.title $displayFont
  $script:hint=NewLabel $frame.hint $font
  if ($frame.mode -ceq 'review') {
  $script:reviewLegend=NewLabel (ReviewColorLegend $contrast) $font
  $script:status=[Windows.Forms.TextBox]::new()
  $status.Font=$font
  $status.ReadOnly=$status.Multiline=$status.WordWrap=$true
  $status.ScrollBars='Vertical'
  $status.BorderStyle='None'
  $status.ShortcutsEnabled=$false
  $status.ContextMenuStrip=$emptyMenu
 } else { $script:status=NewLabel '' $font }
  if ($frame.mode -ceq 'clipboard') {
   $status.Text=$status.AccessibleName=[string]$frame.status
   $surface.Controls.Add($status)
  } else { $pane.Controls.Add($status) }
  $pane.Controls.Add($heading)
  $pane.Controls.Add($hint)
  if ($reviewLegend) { $pane.Controls.Add($reviewLegend) }
  if ($frame.mode -ceq 'paste') {
   $script:doc=[Windows.Forms.TextBox]::new()
   $doc.Multiline=$true
   $doc.AcceptsReturn=$true
   $doc.ScrollBars='Vertical'
   $doc.AccessibleName=L '답변 붙여넣기' 'Paste response'
  } else {
   $script:doc=[ColviaReviewText]::new()
   $doc.ScrollBars='Vertical'
   $doc.AccessibleName=$frame.title
  }
  $doc.MaxLength=8 * 1024 * 1024
  $doc.Font=$bodyFont
  $doc.WordWrap=$true
  $doc.BorderStyle='FixedSingle'
  $pane.Controls.Add($doc)
  if ($frame.mode -cne 'paste') { PaintDocument }
  else {
   $doc.Text=$frame.text.Replace([Environment]::NewLine,[string][char]10).Replace([string][char]10,[Environment]::NewLine)
   $doc.SelectionStart=$doc.TextLength
  }
  $doc.BackColor=[Drawing.SystemColors]::Window
  if ($frame.mode -ceq 'nameHits' -and $frame.ContainsKey('previewText')) {
   $script:preview=[Windows.Forms.RichTextBox]::new()
   $preview.Font=$bodyFont
   $preview.ScrollBars='Vertical'
   $preview.AccessibleName=L '가명 사본 본문' 'Pseudonym copy preview'
   ProtectText $preview $frame.previewText
   $preview.Select([Math]::Min($preview.TextLength,$viewStart),0)
   $pane.Controls.Add($preview)
  }
  if ($frame.mode -eq 'location') { $doc.SelectAll() }
  $script:tools=$script:fixed=@()
  $script:main=$null
  if ($frame.mode -eq 'review') {
   $script:toolbarHost=[Windows.Forms.Panel]::new()
   $toolbarHost.AutoScroll=$true
   $toolbarHost.TabIndex=0
   $script:toolbar=[Windows.Forms.Panel]::new()
   $toolbar.AccessibleName=L '검토 도구' 'Review tools'
   $toolbarHost.Controls.Add($toolbar)
   $surface.Controls.Add($toolbarHost)
   $pane.TabIndex=1
   . Navigation
   CopyToolbar
   $script:guide=L '바꿀 글을 드래그하거나 강조된 글을 클릭하세요.' 'Drag to select text to change, or click highlighted text.'
   $script:options=NewButton 'options' (L '이 부분 바꾸기…' 'Change this…')
   $script:nextMatch=NewButton 'nextMatch' (L '남은 위치 보기' 'Next visible occurrence')
   $remainingWidth=$nextMatch.PreferredSize.Width
   $nextMatch.Text=L '바꾼 위치 보기' 'Next updated occurrence'
   $script:nextMatchWidth=[Math]::Max($remainingWidth,$nextMatch.PreferredSize.Width)+4
   foreach ($btn in @($nextMatch,$options)) {
    $btn.add_Click({
     try { if ($pane -and $pane.Contains($this)) { Decide $this $inputKind.Keyboard } } catch { StopWindow }
    })
    $pane.Controls.Add($btn)
   }
   $script:labels=@{}
   foreach ($mark in $frame.marks) {
    $labels["$($mark[0])/$($mark[1]-$mark[0])"] = $names[$mark[2]]
   }
   $doc.add_SelectionChanged({ DescribeSelection })
   $doc.add_LostFocus({ ResetHistory })
  }
  if ($tree) {
   $doc.ReviewSelection=($frame.mode -ceq 'review')
   $script:reviewPress=$null
   $doc.add_MouseDown({
    param($s,$h)
    $script:reviewPress=$null
    if (!$busy -and !$answer -and $h.Button -eq 'Left') {
     # Save the index while the press position still belongs to this view.
     $script:reviewPress=@{Index=$s.GetCharIndexFromPosition($h.Location); Extend=($h.Clicks -gt 1 -or
       ([Windows.Forms.Control]::ModifierKeys -band [Windows.Forms.Keys]::Shift))}
    }
   })
   $doc.add_MouseUp({
    param($s,$h)
    $press=$script:reviewPress
    $script:reviewPress=$null
    if ($busy -or $answer -or $h.Button -notin 'Left','Right' -or
        ($h.Button -eq 'Left' -and !$press)) { return }
    try {
     $hadGuide=$null -ne $guidePlace
     $script:guidePlace=$null
     SelectMarker $h $press
     if ($hadGuide) { DescribeSelection }
     if ($s.SelectionLength -and $options.Enabled) { Decide $options }
    } catch { StopWindow }
   })
  } elseif ($frame.mode -eq 'nameHits' -or
  ($frame.mode -eq 'batch' -and $frame.actions.Where({$_[0] -ceq 'skip'}).Count)) {
   $doc.add_MouseClick({ param($sender,$hit) SelectMarker $hit })
  }
  ReviewButtons
  $form.Controls.Add($surface)
  $surface.BringToFront()
  $surface.Bounds = $form.ClientRectangle
  Arrange
  $surface.Visible = $true
  if ($preview) { $preview.ScrollToCaret() }
  RestoreListTop
  PositionFrame (CopyPosition $frame)
  ResetHistory
  if ($lastDecision) { $lastDecision.Restart() }
  $script:busy=$false
 } catch { StopWindow }
}

function IsOwned($mode) {
 return $mode -cin 'discard','reveal','policy','confirmKeep','confirmSave','original','names'
}

function OwnedAfter($mode,$id) {
 switch -CaseSensitive ("$mode/$id") {
  'review/cancel' { 'discard' }
  'review/inspect' { 'original' }
  'review/keep' { 'policy'; 'reveal' }
  'review/names' { 'names' }
  'approved/reviewSave' { 'confirmSave' }
  'batch/applyAll' { 'confirmKeep' }
  'restored/unknown' { 'original' }
  'nameHits/names' { 'names' }
 }
}

function RestoreParentFocus {
 if (!$restoreParentPending -or !$form.Enabled -or !$surface -or !$surface.Enabled) { return }
 $target=$returnFocus
 $script:restoreParentPending=$false
 $script:returnFocus=$null
 if (!$form.ContainsFocus) { return }
 if ($target -and !$target.IsDisposed -and $surface.Contains($target) -and $target.CanFocus) {
  [void]$target.Focus()
 } elseif ($doc.CanFocus) { [void]$doc.Focus() }
}

function CloseOwned {
 if (!$dialog) { return }
 $window=$dialog
 $script:dialog=$script:dialogPage=$script:dialogInput=$script:dialogStatus=$null
 $script:dialogReady=$false
 $active=$window.ContainsFocus -or $form.ContainsFocus
 $form.Enabled=$true
 $window.Hide()
 if ($active) { $form.Activate() }
 $window.Dispose()
 RestoreParentFocus
}

function OwnedReply($id,$keyboard=$false) {
 if (!$dialog -or !$dialog.Enabled -or !$dialogReady -or $dialogPicking -or $script:answer -or
     !(AllowsAction $dialogPage $id) -or (RejectPointer $id $keyboard)) { return }
 $value=''
 if ($id -ceq 'lookUp') {
  $value=$dialogInput.Text -replace '\r\n?', [string][char]10
  if ($value.Length -gt 32768 -or [string]::IsNullOrWhiteSpace($value)) {
   $dialogStatus.Text=if ($value.Length -gt 32768) {
    L '목록이 너무 깁니다. 나눠서 찾으세요.' 'This list is too long. Try fewer names.'
   } else { L '이름을 한 줄에 하나씩 입력하세요.' 'Enter one name per line.' }
   [void]$dialogInput.Focus()
   return
  }
 } elseif ($id -ceq 'save') {
  $script:dialogPicking=$true
  try {
   $form.Enabled=$true
   $dialog.Hide()
   $form.Activate()
   $value=PickSave $form $dialogPage
   if (!$value) {
    $dialog.Show($form)
    $form.Enabled=$false
    [void]$dialog.CancelButton.Focus()
    RecordAction $id $keyboard
    return
   }
  } finally { $script:dialogPicking=$false }
 }
 $at=0
 if ($id -cin 'editAgain','reviewVisible' -and $dialogPage.mode -ceq 'confirmSave') {
  $at=ReadingOffset $dialog.Tag.body $dialogPage.text
 }
 RecordAction $id $keyboard
 $script:answer=Reply $id $at $at $value
 $timer.Start()
}

function OwnedInput($page) {
 $script:dialogPage=$page
 $dialogStatus.Text=[string]$page.status
 $dialogStatus.AccessibleName=$dialogStatus.Text
 if ($page.mode -ceq 'confirmSave') { ArrangeOwned $dialog }
 if (!$dialogInput) { return }
 [void]$dialogInput.Focus()
 if ($page.errorLine) {
  $breaks=[regex]::Matches($dialogInput.Text,'\r\n|\r|\n|\t')
  $i=$page.errorLine-1
  if ($i -le $breaks.Count) {
   $first=if ($i) { $breaks[$i-1].Index+$breaks[$i-1].Length } else { 0 }
   $last=if ($i -lt $breaks.Count) { $breaks[$i].Index } else { $dialogInput.TextLength }
   $dialogInput.Select($first,$last-$first)
   $dialogInput.ScrollToCaret()
  }
 }
}

function ProtectText($body,[string]$text) {
 $body.DetectUrls=$false
  $body.ReadOnly=$true
  $body.ShortcutsEnabled=$body.EnableAutoDragDrop=$body.AllowDrop=$false
  $body.ContextMenuStrip=$emptyMenu
  $body.add_KeyDown({
   param($sender,$key)
   if (($key.Control -and $key.KeyCode -in 'C','X','Insert') -or
       ($key.Shift -and $key.KeyCode -eq 'Delete')) { $key.SuppressKeyPress=$true }
  })
  $body.Text=$text
  if (![string]::Equals($body.Text,$text,$ordinal)) { throw 'protected text' }
  PaintSymbols $body $text
  $body.Select(0,0)
  $body.add_SelectionChanged({ if ($this.SelectionLength) { $this.DeselectAll() } })
}

function OwnedActionRows($available,$exitWidth,$extraWidth,$primaryWidth) {
 if ($exitWidth+$extraWidth+$primaryWidth -le $available) {
  return @{rows=1; exit=0; extra=0; primary=0; split=$false}
 }
 if ($exitWidth+$primaryWidth -le $available) {
  return @{rows=2; exit=1; extra=0; primary=1; split=$false}
 }
 if ($extraWidth) { return @{rows=3; exit=0; extra=1; primary=2; split=$true} }
 return @{rows=2; exit=0; extra=0; primary=1; split=$true}
}

function ArrangeOwned($window) {
 $layout=$window.Tag
 $available=[Math]::Max(1,$window.ClientSize.Width-2*$layout.padding)
 $limit=[Drawing.Size]::new([Math]::Max(1,$available-6),0)
 foreach ($label in @($layout.heading,$layout.hint,$layout.status)) { $label.MaximumSize=$limit }
 $bar=$layout.bar
 $buttons=$bar.Tag
 $widths=@{}
 foreach ($name in $buttons.Keys) {
  $btn=$buttons[$name]
  $widths[$name]=$btn.PreferredSize.Width+$btn.Margin.Horizontal
 }
 if ($buttons.extra) {
  $widths.extra=$buttons.extra.Margin.Horizontal
  foreach ($btn in $buttons.extra.Controls) { $widths.extra+=$btn.PreferredSize.Width+$btn.Margin.Horizontal }
 }
 $plan=OwnedActionRows $available $widths.exit $widths.extra $widths.primary
 if ($buttons.extra) {
  $extraLimit=if ($plan.rows -eq 1) { $available-$widths.exit-$widths.primary } else { $available }
  $buttons.extra.MaximumSize=[Drawing.Size]::new([Math]::Max(1,$extraLimit-$buttons.extra.Margin.Horizontal),0)
 }
 $bar.SuspendLayout()
 try {
  $bar.RowCount=[Math]::Max($bar.RowCount,$plan.rows)
  $columns=@{exit=0; extra=1; primary=2}
  foreach ($name in $buttons.Keys) {
   $btn=$buttons[$name]
   $span=$plan.split -or ($name -ceq 'extra' -and $plan.rows -gt 1)
   $bar.SetColumnSpan($btn,1)
   $column=if ($span) { 0 } else { $columns[$name] }
   $bar.SetCellPosition($btn,[Windows.Forms.TableLayoutPanelCellPosition]::new($column,$plan[$name]))
   if ($span) { $bar.SetColumnSpan($btn,3) }
  }
  $bar.RowCount=$plan.rows
 } finally { $bar.ResumeLayout($true) }
 if ($layout.scroll) {
  $height=2*$layout.padding+$layout.body.MinimumSize.Height+$layout.body.Margin.Vertical
  foreach ($control in @($layout.heading,$layout.hint,$layout.status,$bar)) {
   $height+=$control.GetPreferredSize($limit).Height+$control.Margin.Vertical
  }
  $layout.scroll.AutoScrollMinSize=[Drawing.Size]::new(0,$height)
 }
}

function ShowOwned($page,$draft) {
 if ($dialog -and $dialogPage.mode -ceq 'names' -and $page.mode -ceq 'names' -and
     [string]::Equals($page.title,$dialogPage.title,$ordinal) -and
     [string]::Equals($page.hint,$dialogPage.hint,$ordinal) -and
     (SameActions $page.actions $dialogPage.actions)) {
  $script:dialogReady=$false
  $dialog.Enabled=$true
  OwnedInput $page
  $script:dialogReady=$true
  return
 }
 CloseOwned
 $script:dialog=[Windows.Forms.Form]::new()
 $dialog.Font=$font
 $dialog.Text=L '가명 사본 미리보기' 'Preview your copy'
 $dialog.BackColor=$form.BackColor
 $dialog.ForeColor=$form.ForeColor
 $dialog.Icon=$icon
 $dialog.StartPosition='Manual'
 $dialog.ShowInTaskbar=$false
 $dialog.MinimizeBox=$dialog.MaximizeBox=$false
 $area=[Windows.Forms.Screen]::FromControl($form).WorkingArea
 $scale=[Math]::Max(1,$font.Height/17.0)
 $dialog.MinimumSize=[Drawing.Size]::new([Math]::Min(300,$area.Width),[Math]::Min(220,$area.Height))
 $dialog.Size=[Drawing.Size]::new([Math]::Min([int](570*$scale),$area.Width),[Math]::Min([int](400*$scale),$area.Height))
 $x=$form.Left+[int](($form.Width-$dialog.Width)/2)
 $y=$form.Top+[int](($form.Height-$dialog.Height)/2)
 $dialog.Location=[Drawing.Point]::new([Math]::Max($area.Left,[Math]::Min($x,$area.Right-$dialog.Width)),
   [Math]::Max($area.Top,[Math]::Min($y,$area.Bottom-$dialog.Height)))
 $layout=[Windows.Forms.TableLayoutPanel]::new()
 $layout.Dock='Fill'
 $layout.Padding=[Windows.Forms.Padding]::new(16)
 $layout.ColumnCount=1
 $layout.RowCount=5
 $layout.AutoScroll=$true
 $size=[Windows.Forms.SizeType]
 $null=$layout.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new($size::Percent,100))
 foreach ($style in $size::AutoSize,$size::AutoSize,$size::Percent,$size::AutoSize,$size::AutoSize) {
  $null=$layout.RowStyles.Add([Windows.Forms.RowStyle]::new($style,100))
 }
 $message=NewLabel $page.hint $font
 $message.AutoSize=$true
 $message.Dock='Top'
 $dialogHeading=NewLabel $page.title $displayFont
 $dialogHeading.AutoSize=$true
 $dialogHeading.Dock='Top'
 $layout.Controls.Add($dialogHeading,0,0)
 $layout.Controls.Add($message,0,1)

 if ($page.mode -ceq 'names') {
  $script:dialogInput=[Windows.Forms.TextBox]::new()
  $body=$dialogInput
  $body.Multiline=$body.AcceptsReturn=$true
  $body.MaxLength=0
  $body.AccessibleName=L '이름 목록' 'Names list'
 } else {
  $body=[Windows.Forms.RichTextBox]::new()
  $body.AccessibleName=$page.title
 }
 $body.Font=$bodyFont
 if ($dialogInput) {
  $inputText=if ($null -ne $draft) { $draft } else { $page.text }
  $body.Text=$inputText.Replace([string][char]10,[Environment]::NewLine)
 } else { ProtectText $body $page.text }
 $body.Dock='Fill'
 $body.ScrollBars='Vertical'
 $body.MinimumSize=[Drawing.Size]::new(0,3*$font.Height)
 $layout.Controls.Add($body,0,2)

 $script:dialogStatus=NewLabel ([string]$page.status) $font
 $dialogStatus.AutoSize=$true
 $dialogStatus.Dock='Top'
 $layout.Controls.Add($dialogStatus,0,3)
 if ($dialogInput) {
  $dialogInput.add_TextChanged({
   if ($dialogReady -and $dialogInput -eq $this) { $dialogStatus.Text=$dialogStatus.AccessibleName='' }
  })
 }
 $bar=[Windows.Forms.TableLayoutPanel]::new()
 $bar.Dock='Top'
 $bar.AutoSize=$true
 $bar.ColumnCount=3
 $bar.RowCount=1
 $bar.Tag=@{}
 $null=$bar.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new($size::AutoSize))
 $null=$bar.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new($size::Percent,100))
 $null=$bar.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new($size::AutoSize))
 $layout.Controls.Add($bar,0,4)
 $exit=if ($page.actions.Where({$_[0] -ceq 'back'}).Count) { 'back' } else { 'cancel' }
 foreach ($pair in $page.actions) {
  if ($pair[0] -ceq 'cancel' -and $exit -ceq 'back') { continue }
  $btn=NewButton $pair[0] $pair[1]
  $btn.AutoSize=$true
  $btn.add_Click({
   try { if ($dialog -and $dialog.Contains($this)) { OwnedReply $this.Tag $inputKind.Keyboard } } catch { StopWindow }
  })
  if ($btn.Tag -ceq $exit) {
   $dialog.CancelButton=$btn
   $bar.Tag.exit=$btn
   $btn.TabIndex=0
   $btn.Anchor='Left'
   $bar.Controls.Add($btn,0,0)
  } elseif ($btn.Tag -cin 'clearNames','editAgain','reviewVisible') {
   if (!$bar.Tag.extra) {
    $extra=[Windows.Forms.FlowLayoutPanel]::new()
    $extra.AutoSize=$true
    $extra.AutoSizeMode='GrowAndShrink'
    $extra.Anchor='Left'
    $extra.TabIndex=1
    $bar.Tag.extra=$extra
    $bar.Controls.Add($extra,1,0)
   }
   $btn.Anchor='Left'
   $bar.Tag.extra.Controls.Add($btn)
  } else {
   $bar.Tag.primary=$btn
   $btn.TabIndex=2
   $btn.Anchor='Right'
   AccentAction $btn
   $bar.Controls.Add($btn,2,0)
  }
 }
 $dialog.Tag=@{heading=$dialogHeading; hint=$message; status=$dialogStatus; bar=$bar; padding=$layout.Padding.Left}
 if ($page.mode -ceq 'confirmSave') {
  $dialog.Tag.scroll=$layout
  $dialog.Tag.body=$body
 }
 $dialog.add_ClientSizeChanged({
  param($sender,$event)
  try { ArrangeOwned $sender } catch { StopWindow }
 })
 $dialog.add_FormClosing({
  param($sender,$event)
  if ($dialog -ne $sender) { return }
  $event.Cancel=$true
  try { OwnedReply $dialog.CancelButton.Tag $inputKind.Keyboard } catch { StopWindow }
 })
 $dialog.Controls.Add($layout)
 ArrangeOwned $dialog
 $script:dialogPage=$page
 if (!$surface.Visible) {
  $surface.Bounds=$form.ClientRectangle
  Arrange
  $surface.Visible=$true
 }
 $dialog.Show($form)
 $form.Enabled=$false
 OwnedInput $page
 if ($page.mode -ceq 'confirmSave') {
  $layout.AutoScrollPosition=[Drawing.Point]::Empty
  if ($frame.mode -ceq 'approved' -and [string]::Equals($doc.Text,$page.text,$ordinal)) {
   [ColviaReadingPosition]::Restore($body,(ReadingOffset $doc $frame.text))
  }
 }
 $script:lastDecision=[Diagnostics.Stopwatch]::StartNew()
 $script:dialogReady=$true
}

function WriteVerified([string]$text) {
 $owner = $null
 try {
  if (!('ColviaClipboard' -as [type])) {
      Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;

[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]

public static class ColviaClipboard {
  const uint UnicodeText = 13;
  const uint MoveableZeroInit = 0x42;
  [DllImport("user32.dll")] static extern bool OpenClipboard(IntPtr owner);
  [DllImport("user32.dll")] static extern IntPtr GetOpenClipboardWindow();
  [DllImport("user32.dll")] static extern bool EmptyClipboard();
  [DllImport("user32.dll")] static extern IntPtr SetClipboardData(uint format, IntPtr data);
  [DllImport("user32.dll")] static extern IntPtr GetClipboardData(uint format);
  [DllImport("user32.dll")] static extern bool CloseClipboard();
  [DllImport("kernel32.dll")] static extern IntPtr GlobalAlloc(uint flags, UIntPtr size);
  [DllImport("kernel32.dll")] static extern IntPtr GlobalLock(IntPtr block);
  [DllImport("kernel32.dll", SetLastError=true)] static extern bool GlobalUnlock(IntPtr block);
  [DllImport("kernel32.dll")] static extern UIntPtr GlobalSize(IntPtr block);
  [DllImport("kernel32.dll")] static extern IntPtr GlobalFree(IntPtr block);

  static void Unlock(IntPtr block) {
    if (!GlobalUnlock(block) && Marshal.GetLastWin32Error() != 0)
      throw new InvalidOperationException();
  }

  static string Verify(byte[] expected) {
    IntPtr block = GetClipboardData(UnicodeText);
    if (block == IntPtr.Zero) return "unavailable";
    ulong length = GlobalSize(block).ToUInt64();
    if (length == 0) return "unavailable";
    if (length < (ulong)expected.Length) return "different";
    IntPtr ptr = GlobalLock(block);
    if (ptr == IntPtr.Zero) return "unavailable";
    try {
      byte[] actual = new byte[expected.Length];
      Marshal.Copy(ptr, actual, 0, actual.Length);
      for (int i = 0; i < expected.Length; i++)
        if (actual[i] != expected[i]) return "different";
      return "copied";
    } finally { Unlock(block); }
  }

  public static string Write(IntPtr owner, string text) {
    if (owner == IntPtr.Zero || String.IsNullOrEmpty(text) || text.IndexOf('\0') >= 0)
      return "unavailable";
    byte[] bytes = new UnicodeEncoding(false, false, true).GetBytes(text + "\0");
    IntPtr block = GlobalAlloc(MoveableZeroInit, (UIntPtr)(uint)bytes.Length);
    if (block == IntPtr.Zero) return "unavailable";
    try {
      IntPtr ptr = GlobalLock(block);
      if (ptr == IntPtr.Zero) return "unavailable";
      try { Marshal.Copy(bytes, 0, ptr, bytes.Length); }
      finally { Unlock(block); }
      if (!OpenClipboard(owner))
        return GetOpenClipboardWindow() == IntPtr.Zero ? "unavailable" : "busy";
      try {
        if (!EmptyClipboard() || SetClipboardData(UnicodeText, block) == IntPtr.Zero)
          return "unavailable";
        block = IntPtr.Zero; // Windows now owns the allocation.
        return Verify(bytes);
      } finally {
        if (!CloseClipboard()) throw new InvalidOperationException();
      }
    } finally {
      if (block != IntPtr.Zero) GlobalFree(block);
    }
  }
}
'@
  }
  $owner = [Windows.Forms.Control]::new()
  return [ColviaClipboard]::Write($owner.Handle, $text)
 } catch { return 'unavailable' }
 finally { if ($null -ne $owner) { $owner.Dispose() } }
}

function StopWindow {
 $script:failed=$true
 $script:done=$true
 try {
  CloseOwned
  if ($navPending -or $ownedPending) { Retire }
 } finally { $form.Close() }
}

function SendReply($response) {
 $writer.WriteLine($json.Serialize($response))
 $script:read=$reader.ReadLineAsync()
 $timer.Start()
}

function CopyCode($page) {
 if ($page.mode -ceq 'approved' -and $page.title -cmatch '  ·  ([0-9a-f]{12})\z') { $Matches[1] }
}

function CopyPosition($page) {
 if ($page.mode -cnotin 'approved','clipboard') { return }
 $position=@{PaneY=0; Anchor=$null}
 if ($page.mode -ceq 'approved') {
  $code=CopyCode $page
  $script:approvedReading=if ($code) { $copyAnchors[$code] }
  if (!$approvedReading) { $position.Anchor=$page.focus[0] }
  elseif ($doc.Width -eq $approvedReading.Width -and
     ($doc.Top-$pane.AutoScrollPosition.Y) -eq $approvedReading.Top) {
   $position.PaneY=$approvedReading.PaneY
   $position.Anchor=$approvedReading.Anchor
  } else { $position.Anchor=$approvedReading.Visible }
 } elseif ($copyFromApproved -and $approvedReading) {
  $position.Anchor=$approvedReading.Visible
 }
 return $position
}

function Retire {
 $code=CopyCode $frame
 if ($code) {
  $script:approvedReading=@{Anchor=[ColviaReadingPosition]::Capture($doc);
   Visible=(ReadingOffset $doc $frame.text); PaneY=-$pane.AutoScrollPosition.Y;
   Top=($doc.Top-$pane.AutoScrollPosition.Y); Width=$doc.Width}
  $script:copyAnchors[$code]=$approvedReading
 }
 $script:reused=$script:navPending=$script:ownedPending=$false
 $script:historyShortcut=$null
 $script:expectedOwned=$null
 $script:origin=$script:options=$script:nextMatch=$script:pick=$script:returnFocus=$null
 $script:restoreParentPending=$false
 if ($overflow) { $overflow.Dispose(); $script:overflow=$null }
 $script:toolbar=$script:toolbarHost=$script:toolbarButtons=$script:toolbarWidths=$script:overflowIds=$script:toggle=$script:more=$null
 $form.CancelButton=$null
 if ($tree) {
  $script:listOpen=@(foreach ($node in $tree.Nodes) {
   if ($node.IsExpanded) { $node.Name }
  })
  $script:listTop=$null
  $top=$tree.TopNode
  if ($top) {
   $group=if ($top.Parent) { $top.Parent } else { $top }
   $script:listTop=@{GroupIndex=$group.Index; GroupId=$group.Name}
   if ($top.Parent) {
    $listTop.ChildIndex=$top.Index
    $listTop.Start=$top.Tag[0]
    $listTop.End=$top.Tag[1]
    $listTop.Caption=$top.Tag[2]
   }
  }
 }
 $surface.Visible=$false
 $surface.Dispose()
 $script:surface=$script:pane=$script:fixed=$script:main=$script:frame=$script:doc=$script:tree=$script:query=$null
 $script:tools=$script:labels=$script:heading=$script:hint=$script:status=$null
 $script:treePlaces=$script:selectedPlace=$null
 $script:queryBox=$script:findCopy=$script:findOriginal=$script:preview=$null
 $waiting.Refresh()
}

function SameSelection {
 $a=$pick.start
 $n=$pick.end-$a
 return ($doc.SelectionStart -eq $a -and $doc.SelectionLength -eq $n -and
  [string]::Equals($doc.SelectedText,$frame.text.Substring($a,$n),$ordinal))
}

function Choices($page) {
 if (!$pick) { throw 'choices' }
 if (SameSelection) {
  $script:menu=[Windows.Forms.ContextMenuStrip]::new()
  $menu.Tag='cancel'
  foreach ($pair in $page.actions) {
   $item=$menu.Items.Add([string]$pair[1])
   $item.Tag=$pair[0]
  }
  $menu.add_KeyDown({$script:origin=$null})
  $menu.add_ItemClicked({
   param($m,$e)
   if ($origin -and $lastDecision.ElapsedMilliseconds -lt $sys::DoubleClickTime) {
    $p=[Windows.Forms.Cursor]::Position
    $size=$sys::DoubleClickSize
    if ([Math]::Abs($p.X-$origin.X)*2 -lt $size.Width -and
        [Math]::Abs($p.Y-$origin.Y)*2 -lt $size.Height) {return}
   }
   $m.Tag=$e.ClickedItem.Tag
  })
  $p=$doc.GetPositionFromCharIndex($pick.start)
  $menu.Show($doc,$p.X,($p.Y+$doc.Font.Height))
 } else { $script:answer=Reply 'cancel' }
 $timer.Start()
}

function SameActions($left,$right,$ignoreReturn=$false) {
 # Compare the wire pairs directly. PowerShell's Where wraps each nested
 # array in a PSObject that a CLR JSON serializer can follow recursively.
 $i=0
 $j=0
 while ($true) {
  if ($ignoreReturn) {
   if ($i -lt $left.Length -and $left[$i][0] -ceq 'returnSearch') { $i++ }
   if ($j -lt $right.Length -and $right[$j][0] -ceq 'returnSearch') { $j++ }
  }
  if ($i -ge $left.Length -or $j -ge $right.Length) {
   return ($i -eq $left.Length -and $j -eq $right.Length)
  }
  if (![string]::Equals($left[$i][0],$right[$j][0],$ordinal) -or
      ![string]::Equals($left[$i][1],$right[$j][1],$ordinal)) { return $false }
  $i++
  $j++
 }
}

function SameReview($page) {
 if ($page.mode -cne $frame.mode -or $page.mode -cnotin 'review','approved','batch','restored','nameHits' -or
     $page.Count -ne $frame.Count) { return $false }
 foreach ($key in $frame.Keys) {
  if (!$page.ContainsKey($key)) { return $false }
  if ([string]::Equals($key,'focus',$ordinal) -or [string]::Equals($key,'status',$ordinal)) { continue }
  $old=$frame[$key]; $new=$page[$key]
  if ($page.mode -ceq 'review' -and $key -cin 'findOriginal','locate') { continue }
  if ($key -ceq 'actions') {
   if (!(SameActions $old $new ($page.mode -ceq 'review'))) { return $false }
   continue
  }
  if ($old -isnot [string] -or $new -isnot [string]) {
   $old=$json.Serialize($old); $new=$json.Serialize($new)
  }
  if (![string]::Equals($old,$new,$ordinal)) { return $false }
 }
 return $true
}

function ResetHistory {
 $script:historyShortcut=$null
 $script:historyReady=[Environment]::TickCount
}

function DispatchHistory($continuation) {
 $id=$continuation.Id
 Decide $toolbarButtons[$id] $true
 if ($answer.action -ceq $id) { $script:historyShortcut=$continuation }
}

function ResumeHistory($continuation) {
 if ($failed -or $busy -or $answer -or $frame.mode -cne 'review' -or !$doc.Focused -or
     !$form.ContainsFocus -or $query.Focused -or $query.Composing -or $dialog -or $menu -or $overflow.Visible) { return }
 while ($continuation.Pending.Count) {
  if ($continuation.Pending.Dequeue().Recent) {
   DispatchHistory $continuation
   return
  }
 }
}

function Advance {
 if ($menu) {
  if ($menu.Visible) { return }
  $id=if (SameSelection) { $menu.Tag } else { 'cancel' }
  $script:answer=Reply $id
  $menu.Dispose()
  $script:menu=$null
  $script:lastDecision=[Diagnostics.Stopwatch]::StartNew()
 }
 if ($script:answer) {
  $timer.Stop()
  $result=$script:answer
  $script:answer=$null
  if ($result.action -ceq 'lookUp') { $script:draft=$result.text }
  if ($dialog) {
   $script:expectedOwned=$null
   if ($result.action -ceq 'lookUp') {
    $script:expectedOwned='names'
    $dialog.Enabled=$false
   } else { CloseOwned }
   $script:ownedPending=$script:busy=$true
   $surface.Enabled=$false
   if ($result.action -cnotin 'cancel','back','lookUp') { $surface.Hide(); $waiting.Refresh() }
   SendReply $result
   return
  }
  if ($frame.mode -cne 'clipboard') {
   $script:copyFromApproved=$frame.mode -ceq 'approved' -and $result.action -ceq 'copy'
  }
  if (($frame.mode -ceq 'clipboard' -and $result.action -ceq 'copyNow') -or
   ($frame.mode -ceq 'location' -and $result.action -ceq 'copyPath')) {
   $script:pendingCopy=$frame.text
  }
  if ($result.action -eq 'options') {
   $script:pick=$result
   $script:busy=$true
   $surface.Enabled=$false
  } elseif ($historyShortcut.Id -ceq $result.action) {
   # Keep the originating control focused while waiting for the reply.
   $script:navPending=$script:busy=$true
  } elseif ($frame.mode -ceq 'review' -and
   $result.action -cin 'search','searchOriginal','next','previous','nextOpen','nextCheck','returnSearch','nextName','nextMatch') {
   $script:navPending=$script:busy=$true
   $surface.Enabled=$false
  } else {
   $script:expectedOwned=@(OwnedAfter $frame.mode $result.action)
   if ($expectedOwned.Count) {
    $script:ownedPending=$script:busy=$true
    $script:returnFocus=$form.ActiveControl
    $script:restoreParentPending=$true
    $script:pick=$null
    $surface.Enabled=$false
    if ($result.action -cin 'keep','applyAll','reviewSave','unknown') { $surface.Hide(); $waiting.Refresh() }
   } else { Retire }
  }
  SendReply $result
  return
 }
 if (!$script:read.IsCompleted) { return }
 $timer.Stop()
 $line=$script:read.GetAwaiter().GetResult()
 $draft=$script:draft
 $script:draft=$script:read=$null
 if ($null -eq $line) {
  CloseOwned
  if ($navPending -or $ownedPending) { Retire }
  $script:done=$true
  $form.Close()
  return
 }
 $next=$json.DeserializeObject($line)
 CheckFrame $next
 if (IsOwned $next.mode) {
  if (!$ownedPending -or $next.mode -cnotin $expectedOwned) { throw 'dialog owner' }
  $script:busy=$true
  ShowOwned $next $draft
  return
 }
 if ($ownedPending) {
  CloseOwned
  $script:ownedPending=$false
  $script:expectedOwned=$null
  $script:navPending=$true
 }
 # Carry only discrete keys received by the focused document during
 # its own history request. Revalidate each against the next frame.
 $continuation=$null
 if ($historyShortcut.Pending.Count -and $doc.Focused -and $form.ContainsFocus -and $next.mode -ceq 'review') {
  $continuation=$historyShortcut
 }
 if (!$historyShortcut) { ResetHistory }
 else { $script:historyShortcut=$null }
 if ($script:navPending) {
  if (SameReview $next) {
   $hidden=!$surface.Visible
   if ($hidden) { $surface.Bounds=$form.ClientRectangle }
   $routesChanged=!(SameActions $frame.actions $next.actions)
   $scopeChanged=$frame.findOriginal -cne $next.findOriginal
   $script:guidePlace=$null
   $script:frame=$next
   if ($tree) { RefreshSearch }
   if ($routesChanged) { ReviewButtons }
   if ($hidden -or $routesChanged -or $scopeChanged) { Arrange }
   if ($hidden) { $surface.Visible=$true }
   $script:reused=$true
   $surface.Enabled=$true
   PositionFrame
   RestoreParentFocus
   $script:lastDecision=[Diagnostics.Stopwatch]::StartNew()
   $script:navPending=$script:busy=$false
   if ($continuation) { ResumeHistory $continuation }
   return
  }
  Retire
 }
 if ($next.mode -eq 'choices') { Choices $next; return }
 if ($pick) {
  if ($next.mode -ne 'review') { throw 'review' }
  Retire
 }
 $expected=$script:pendingCopy
 $script:pendingCopy = $null
 if ($next.mode -ceq 'write') {
  if (!$expected -or ![string]::Equals($next.text, $expected, $ordinal)) {
   SendReply (Reply 'cancel')
  } else { SendReply (Reply (WriteVerified $expected)) }
  return
 }
 if ($next.mode -in 'approved','recent','paste','done') {
  $script:queryText=''
  $script:listOpen=$script:listTop=$null
  $script:reading=$null
  $script:viewStart=0
 }
 ShowFrame $next
 if ($continuation) { ResumeHistory $continuation }
}

try {
 Add-Type -AssemblyName System.Windows.Forms
 Add-Type -AssemblyName System.Drawing
 Add-Type -AssemblyName System.Web.Extensions
 $inputReferences=@([System.ComponentModel.Component].Assembly.Location,
   [Drawing.Color].Assembly.Location,[Windows.Forms.Control].Assembly.Location)
 Add-Type -ReferencedAssemblies $inputReferences -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Drawing;
using System.Windows.Forms;

public sealed class ColviaReviewText : RichTextBox {
  public bool ReviewSelection { get; set; }
  protected override void WndProc(ref Message m) {
    // RichEdit can start dragging the old range before MouseDown is raised.
    // Let the native control anchor a fresh selection on a plain left press.
    const int WM_LBUTTONDOWN = 0x0201, MK_LBUTTON = 1;
    if (ReviewSelection && m.Msg == WM_LBUTTONDOWN &&
        m.WParam.ToInt64() == MK_LBUTTON && SelectionLength > 0) {
      DeselectAll();
    }
    base.WndProc(ref m);
  }
  protected override void OnHandleCreated(EventArgs e) {
    base.OnHandleCreated(e);
    // Clear only automatic word selection after WinForms initializes each handle.
    // Assigning false to AutoWordSelection can toggle the native bit instead.
    const int EM_SETOPTIONS = 0x044D, ECOOP_AND = 3, ECO_AUTOWORDSELECTION = 1;
    Message options = Message.Create(Handle, EM_SETOPTIONS, new IntPtr(ECOOP_AND),
                                     new IntPtr(~ECO_AUTOWORDSELECTION));
    base.WndProc(ref options);
  }
}
public sealed class ColviaReviewInput : TextBox {
  public bool Composing { get; private set; }
  protected override void WndProc(ref Message m) {
    if (m.Msg == 0x010D) Composing = true; // WM_IME_STARTCOMPOSITION
    base.WndProc(ref m);
    if (m.Msg == 0x010E || m.Msg == 0x0008) Composing = false; // WM_IME_ENDCOMPOSITION, WM_KILLFOCUS
  }
}
public static class ColviaReadingPosition {
  private const int FirstVisibleLine = 0x00CE;
  private const int ScrollLines = 0x00B6;
  [DllImport("user32.dll")]
  private static extern IntPtr SendMessage(IntPtr handle, int message, IntPtr wParam, IntPtr lParam);
  public static int Capture(RichTextBox body) { return Capture(body, false); }
  public static int Capture(RichTextBox body, bool accountForParent) {
    int clipped = accountForParent ? Math.Max(0, -body.Top) : 0;
    // Read the character at the viewport, including rows hidden by its parent.
    int y = Math.Min(Math.Max(0, body.ClientSize.Height - 1), clipped + 2);
    return body.GetCharIndexFromPosition(new Point(2, y));
  }
  public static void Restore(RichTextBox body, int index) {
    int line = body.GetLineFromCharIndex(Math.Min(index, body.TextLength));
    int first = SendMessage(body.Handle, FirstVisibleLine, IntPtr.Zero, IntPtr.Zero).ToInt32();
    if (line >= 0 && first >= 0 && line != first)
      SendMessage(body.Handle, ScrollLines, IntPtr.Zero, new IntPtr(line - first));
  }
}
public sealed class ColviaShortcut : KeyEventArgs {
  public IntPtr Window { get; private set; }
  public bool Repeat { get; private set; }
  private readonly int stamp;
  public bool Recent {
    get { return unchecked((uint)(Environment.TickCount - stamp)) <= 2000; }
  }
  public bool Follows(int boundary) { return unchecked(stamp - boundary) >= 0; }
  public ColviaShortcut(Keys keys, IntPtr window, bool repeat, int timestamp) : base(keys) {
    Window = window;
    Repeat = repeat;
    stamp = timestamp;
  }
}
public sealed class ColviaInputKind : IMessageFilter {
  public bool Keyboard { get; private set; }
  public event EventHandler<KeyEventArgs> Shortcut;
  [DllImport("user32.dll")]
  private static extern int GetMessageTime();
  public bool PreFilterMessage(ref Message m) {
    switch (m.Msg) {
      case 0x0100: case 0x0104: // WM_KEYDOWN, WM_SYSKEYDOWN
        Keyboard = true;
        Keys key = (Keys)m.WParam.ToInt32();
        Keys modifiers = Control.ModifierKeys;
        if ((modifiers == Keys.Control && (key == Keys.Z || key == Keys.Y || key == Keys.F || key == Keys.C)) ||
            (modifiers == Keys.None && key == Keys.F3)) {
          var handler = Shortcut;
          if (handler != null) {
            bool repeat = (m.LParam.ToInt64() & (1L << 30)) != 0;
            var args = new ColviaShortcut(key | modifiers, m.HWnd, repeat, GetMessageTime());
            handler(this, args);
            return args.SuppressKeyPress;
          }
        }
        break;
      case 0x00A1: case 0x00A3: // WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK
      case 0x0201: case 0x0203: // WM_LBUTTONDOWN, WM_LBUTTONDBLCLK
      case 0x0204: case 0x0206: // WM_RBUTTONDOWN, WM_RBUTTONDBLCLK
        Keyboard = false;
        break;
    }
    return false;
  }
}
'@
 $inputKind=[ColviaInputKind]::new()
 [Windows.Forms.Application]::EnableVisualStyles()
 $sys=[Windows.Forms.SystemInformation]
 $font=$sys::MenuFont
 $bodySize=[single][Math]::Max(11.0,$font.SizeInPoints)
 $bodyFont=NewReviewFace 'Malgun Gothic' $bodySize
 if (!$bodyFont) { $bodyFont=[Drawing.Font]::new($font.FontFamily,$bodySize) }
 $bold=[Drawing.Font]::new($bodyFont, [Drawing.FontStyle]::Bold)
 $maskFont=[Drawing.Font]::new($bodyFont,[Drawing.FontStyle]::Underline)
 $symbolFont=NewReviewFace 'Segoe UI Symbol' $bodySize
 $emojiFont=NewReviewFace 'Segoe UI Emoji' $bodySize
 $symbolBold=$emojiBold=$null
 if ($symbolFont -and $symbolFont.FontFamily.IsStyleAvailable([Drawing.FontStyle]::Bold)) {
  $symbolBold=[Drawing.Font]::new($symbolFont,[Drawing.FontStyle]::Bold)
 }
 if ($emojiFont -and $emojiFont.FontFamily.IsStyleAvailable([Drawing.FontStyle]::Bold)) {
  $emojiBold=[Drawing.Font]::new($emojiFont,[Drawing.FontStyle]::Bold)
 }
 $displayFont=[Drawing.Font]::new($font.FontFamily, [single]($bodyFont.SizeInPoints * 1.45), [Drawing.FontStyle]::Bold)
 $contrast=$sys::HighContrast
 $canvas=[Drawing.SystemColors]::Control
 if (!$contrast) { $canvas = [Drawing.Color]::FromArgb(243,246,247) }
 $icon=$null
 if ($env:COLVIA_FORM_ICON) {
  try { $icon = [Drawing.Icon]::new($env:COLVIA_FORM_ICON) } catch {}
 }
 $palette = @{
  alias = [Drawing.Color]::FromArgb(178,215,255)
  mask = [Drawing.Color]::FromArgb(223,228,239)
  uncertain = [Drawing.Color]::FromArgb(255,211,153)
  kept = [Drawing.Color]::FromArgb(199,241,229)
  disclosed = [Drawing.Color]::FromArgb(255,210,204)
  heading = [Drawing.Color]::FromArgb(241,242,244)
  pending = [Drawing.Color]::FromArgb(255,175,168)
  amount = [Drawing.Color]::FromArgb(255,232,145)
  business = [Drawing.Color]::FromArgb(255,232,145)
  ratio = [Drawing.Color]::FromArgb(173,233,240)
  excepted = [Drawing.Color]::FromArgb(227,199,255)
  conflict = [Drawing.Color]::FromArgb(178,215,255)
  warning = [Drawing.Color]::FromArgb(255,210,204)
 }
 $names = @{
  alias=L '가명' 'Pseudonym'
  mask=L '가림' 'Redaction'
  uncertain=L '가린 값 · 확인 필요' 'Already hidden, needs review'
  kept=L '원문 유지' 'Kept'
  disclosed=L '원문 공개' 'Visible original'
  heading=L '제목' 'Heading'
  pending=L '원문으로 남은 곳' 'Still visible'
  amount=L '금액 · 원문 보임' 'Amount · Original visible'
  business=L '업무 정보 · 원문 보임' 'Business details · Original visible'
  ratio=L '비율 · 원문 보임' 'Percentage · Original visible'
  excepted=L '일괄 처리에서 뺀 원문' 'Skipped in batch, still visible'
  conflict=L '같은 이름인지 확인' 'Compare names'
  warning=L '확인할 부분' 'Warning'
 }
 $json=[Web.Script.Serialization.JavaScriptSerializer]::new()
 $json.MaxJsonLength=32 * 1024 * 1024
 $json.RecursionLimit=16
 $utf8=[Text.UTF8Encoding]::new($false,$true)
 $writer=[IO.StreamWriter]::new([Console]::OpenStandardOutput(), $utf8)
 $writer.NewLine=[string][char]10
 $writer.AutoFlush=$true
 $form=[Windows.Forms.Form]::new()
 $emptyMenu=[Windows.Forms.ContextMenuStrip]::new()
 $form.StartPosition='CenterScreen'
 $form.ShowInTaskbar = $true
 $form.Font=$font
 $form.Text=L '가명 사본 미리보기' 'Preview your copy'
 $inputKind.add_Shortcut({
  param($sender,$key)
  try { if ($form.ContainsFocus) { ReviewKey $key } } catch { StopWindow }
 })
 if ($icon) { $form.Icon = $icon }
 $form.BackColor=$canvas
 $form.ForeColor=[Drawing.SystemColors]::ControlText
 $area=[Windows.Forms.Screen]::FromPoint([Windows.Forms.Cursor]::Position).WorkingArea
 $scale=[Math]::Max(1.0, $form.Font.Height / 17.0)
 $form.MinimumSize=[Drawing.Size]::new([Math]::Min(440,$area.Width),[Math]::Min(300,$area.Height))
 $form.Size=[Drawing.Size]::new([Math]::Min($area.Width,[int](960*$scale)),
         [Math]::Min($area.Height,[int](700*$scale)))
 $waiting=NewLabel (L '화면을 준비하고 있습니다.' 'Preparing the next view.') $font
 $waiting.Dock='Fill'
 $waiting.TextAlign='MiddleCenter'
 $form.Controls.Add($waiting)
 $form.add_Deactivate({ ResetHistory })
 $form.add_Resize({
  try { if ($surface -and $surface.Visible -and $form.WindowState -ne 'Minimized') { Arrange } } catch { StopWindow }
 })
 $form.add_FormClosing({
  param($sender,$e)
  if ($script:done -or $e.CloseReason -ne 'UserClosing') { return }
  $e.Cancel=$true
  if ($menu) { $menu.Close(); return }
  if ($dialog) { OwnedReply $dialog.CancelButton.Tag $inputKind.Keyboard; return }
  if ($surface -and !$script:answer) {
   try { Decide $form.CancelButton $inputKind.Keyboard } catch { StopWindow }
  }
 })
 $timer=[Windows.Forms.Timer]::new()
 $timer.Interval=15
 $timer.add_Tick({ try { Advance } catch { StopWindow } })
 $script:read=$reader.ReadLineAsync()
 $timer.Start()
 [Windows.Forms.Application]::AddMessageFilter($inputKind)
 [Windows.Forms.Application]::Run($form)
 if ($script:failed) { exit 1 }
} catch { exit 1 }
finally {
 if ($inputKind) { [Windows.Forms.Application]::RemoveMessageFilter($inputKind) }
 foreach ($resource in @($timer,$menu,$overflow,$dialog,$form,$emptyMenu,$icon,$bodyFont,$bold,$maskFont,$symbolFont,$symbolBold,$emojiFont,$emojiBold,$displayFont,$writer)) {
  if ($null -ne $resource) { $resource.Dispose() }
 }
}
"""


def _command_source(source):
    # Keep C# here-strings byte-identical to the source.
    parts = re.split(r"(?ms)(^[^\n]*-TypeDefinition @'\n.*?^'@\n)", source)

    def compact(script):
        script = re.sub(r"(?m)^ +|^\n", "", script)
        script = re.sub(r"(?m)^(\$[\w:]+(?:\.\w+)*|[a-zA-Z]\w*) *= *", r"\1=", script)
        script = re.sub(r"(?m)(^|\} )(if|elseif|foreach|while|catch|try) (?=[({])", r"\1\2", script)
        # Keep all quoted text untouched, including spaces typed into labels.
        quotes = r"""('(?:''|[^'\r\n])*'|"(?:\x60.|[^"\x60\r\n])*")"""
        parts = re.split(quotes, script)
        for pattern, replacement in (
            (r" *([,;={}+*]) *", r"\1"),
            (r"(?<=[(\[]) +| +(?=[)\]])", ""),
            (r" +(?=-[cl]?(?:eq|ne|notin|in|lt|gt|ge|le|and|or|match) )", ""),
        ):
            parts[::2] = [re.sub(pattern, replacement, code) for code in parts[::2]]
        return "".join(parts)

    parts[::2] = [compact(part) for part in parts[::2]]
    return "".join(parts)


WINDOWS = _command_source(_WINDOWS_SOURCE)
