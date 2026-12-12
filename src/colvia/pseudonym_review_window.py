"""A single owner-only native review window, over private anonymous pipes."""

import base64
from contextlib import contextmanager
import json
import os
import subprocess
import sys

from .codec import RecordError, require
from .pseudonym_intake import INTAKE_ERROR
from .pseudonym_owner_selection import WINDOWS_TEXT_CUE


WINDOW_ERROR = "scoped-git-pseudonym-review-window-unavailable"

_MAC = r"""
ObjC.import('AppKit');
ObjC.import('Foundation');
var app = $.NSApplication.sharedApplication;
app.setActivationPolicy(1);
// An accessory application still needs standard Edit key equivalents.
var mainMenu = $.NSMenu.alloc.init;
mainMenu.addItem($.NSMenuItem.alloc.initWithTitleActionKeyEquivalent('Colvia',null,''));
var editItem = $.NSMenuItem.alloc.initWithTitleActionKeyEquivalent('편집',null,'');
var editMenu = $.NSMenu.alloc.initWithTitle('편집');
[['잘라내기','cut:','x'],['복사','copy:','c'],['붙여넣기','paste:','v'],
 ['모두 선택','selectAll:','a']].forEach(function(command) {
    editMenu.addItem($.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(
        command[0],command[1],command[2]));
});
editItem.submenu=editMenu;
mainMenu.addItem(editItem);
app.mainMenu=mainMenu;
var input = $.NSFileHandle.fileHandleWithStandardInput;
var output = $.NSFileHandle.fileHandleWithStandardOutput;
var pending = '', reply, fields, boxes, buttons, controls, focusOrder, window, capture = null;
var previewScroll, previewButton, scrollVerified, observation, selectionCount;
function checkEnd() {
    if (!previewButton || !previewScroll || scrollVerified) return;
    var area=previewScroll.documentVisibleRect, body=previewScroll.documentView.bounds;
    scrollVerified = area.origin.y + area.size.height >= body.size.height - 4;
    previewButton.enabled = scrollVerified;
}

function nextRequest() {
    while (pending.indexOf('\n') === -1) {
        var bytes = input.availableData;
        if (!bytes.length) return null;
        pending += ObjC.unwrap($.NSString.alloc.initWithDataEncoding(bytes,4));
    }
    var end = pending.indexOf('\n'), line = pending.slice(0,end);
    pending = pending.slice(end+1);
    return JSON.parse(line);
}
function send(value) {
    output.writeData($(JSON.stringify(value)+'\n').dataUsingEncoding(4));
}
function closeReview() {
    reply = {action:'cancel', values:[], selected:[]};
    app.stopModal;
    return false;
}
ObjC.registerSubclass({
    name:'ColviaReviewButton',
    superclass:'NSButton',
    methods:{
        // Tab reaches enabled actions even in the macOS text-fields-only mode.
        'canBecomeKeyView': {types:['bool',[]], implementation:function() {
            return this.enabled && !this.hidden;
        }}
    }
});
ObjC.registerSubclass({
    name:'ColviaReviewActions',
    methods:{
        'choose:': {types:['void',['id']], implementation:function(sender) {
            var action = buttons[sender.tag][0];
            reply = {action:action,
                     values:fields.map(function(field) {
                         var editor=field.currentEditor;
                         return ObjC.unwrap(editor.isNil() ? field.stringValue : editor.string);
                     }),
                     selected:boxes.map(function(b) {return Number(b.state) === 1;})};
            app.stopModal;
        }},
        'control:textView:doCommandBySelector:': {types:['bool',['id','id',':']],
            implementation:function(control,editor,command) {
                if (ObjC.unwrap($.NSStringFromSelector(command)) !== 'insertNewline:' ||
                    editor.hasMarkedText) return false;
                // Return in an input can search. It never applies or approves.
                var find=buttons.findIndex(function(button) {return button[0] === 'find';});
                if (find !== -1 && controls[find].enabled) controls[find].performClick(null);
                return true;
            }},
        // AppKit updates the state. Only Apply submits the selected locations.
        'checkboxChanged:': {types:['void',['id']], implementation:showCount},
        'previewMoved:': {types:['void',['id']], implementation:checkEnd},
        'windowShouldClose:': {types:['bool',['id']], implementation:closeReview}
    }
});
var controller = $.ColviaReviewActions.alloc.init;
function textHeight(value, width, font) {
    var attributes=$.NSDictionary.dictionaryWithObjectForKey(font,$.NSFontAttributeName);
    return Math.ceil($(value).boundingRectWithSizeOptionsAttributes(
        $.NSMakeSize(width,100000),3,attributes).size.height)+3;
}
function label(view, value, x,y,width,size,weight,color) {
    var field=$.NSTextField.wrappingLabelWithString(value);
    field.font=$.NSFont.systemFontOfSizeWeight(size,weight);
    field.textColor=color;
    var height=textHeight(value,width,field.font);
    field.frame=$.NSMakeRect(x,y-height,width,height);
    view.addSubview(field);
    return field;
}
function closeButton(view, name, index) {
    var b=$.ColviaReviewButton.buttonWithTitleTargetAction(name,controller,'choose:');
    b.tag=index;
    b.bezelStyle=1;
    if (buttons[index][0] === 'cancel') b.keyEquivalent='\u001b';
    view.addSubview(b);
    return b;
}
function placeButtons(view, width) {
    var primary=['accept','save','apply','find','add','recheck','locations','next','back',
                 'detail','names','changes','reset','close'].map(function(action) {
        return buttons.findIndex(function(button) {return button[0]===action;});
    }).find(function(index) {return index >= 0;});
    controls=buttons.map(function(action,index) {return closeButton(view,action[1],index);});
    var order=controls.filter(function(control) {return Number(control.tag)!==primary;});
    if (primary !== undefined) {
        controls[primary].bezelColor=$.NSColor.controlAccentColor;
        controls[primary].font=$.NSFont.systemFontOfSizeWeight(13,0.23);
        order.push(controls[primary]);
    }
    var right=width-24, y=16;
    order.slice().reverse().forEach(function(control) {
        var w=Math.min(width-48,Math.max(82,Math.ceil(control.fittingSize.width)+12));
        if (right-w<24) {
            y+=36;
            right=width-24;
        }
        control.frame=$.NSMakeRect(right-w,y,w,30);
        right-=w+8;
    });
    // Follow the displayed rows from left to right, then down.
    order.sort(function(a,b) {
        return b.frame.origin.y-a.frame.origin.y || a.frame.origin.x-b.frame.origin.x;
    });
    return {order:order,top:y+30};
}
function showCount() {
    if (!selectionCount) return;
    var selected=boxes.filter(function(box) {return box.enabled && Number(box.state)===1;}).length;
    selectionCount.stringValue='이 화면의 '+boxes.length+'곳 중 '+selected+'곳 선택 · 반영 전';
}
function render(frame) {
    var screen=$.NSScreen.mainScreen.visibleFrame.size;
    var width=Math.min(800,screen.width-32), maxHeight=Math.min(660,screen.height-48);
    var contentWidth=width-48;
    var view=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,width,maxHeight));
    if (observation) $.NSNotificationCenter.defaultCenter.removeObserverNameObject(
        controller,$.NSViewBoundsDidChangeNotification,observation);
    fields=[]; boxes=[]; controls=[]; focusOrder=[]; buttons=frame.actions.slice();
    previewScroll=null; previewButton=null; scrollVerified=false; observation=null; selectionCount=null;
    var footer=placeButtons(view,width);
    var showSelection=frame.selection===true && frame.rows.length;
    var showStatus=Array.isArray(frame.status) && ['local','applied','caution'].includes(frame.status[0]);
    var rowWidth=contentWidth-22;
    var bodyFont=$.NSFont.systemFontOfSize(14);
    var heights=frame.rows.map(function(row) {
        return Math.max(30,textHeight(row[0],rowWidth-38,bodyFont)+12);
    });
    var rowsHeight=heights.reduce(function(total,h) {return total+h;},20);
    var header=30+textHeight(frame.heading,contentWidth,$.NSFont.systemFontOfSizeWeight(23,0.3))+
        frame.inputs.length*34;
    if (showStatus) header+=textHeight(frame.status[1],contentWidth,$.NSFont.systemFontOfSizeWeight(13,0.23))+8;
    if (frame.hint) header+=textHeight(frame.hint,contentWidth,$.NSFont.systemFontOfSize(13))+12;
    var bodyHeight=heights.length ? rowsHeight : textHeight(frame.body || '',contentWidth-32,bodyFont)+22;
    var height=Math.min(maxHeight,Math.max(344,header+footer.top+(showSelection ? 39 : 12)+Math.max(148,bodyHeight)));
    var rect=$.NSMakeRect(0,0,width,height);
    view.frame=rect;
    if (!window) {
        window=$.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer(rect,3,2,false);
        window.releasedWhenClosed=false;
        window.center;
        window.delegate=controller;
        window.autorecalculatesKeyViewLoop=false;
    } else {
        window.setContentSize(rect.size);
    }
    window.title='Colvia · 가명 사본';
    window.contentView=view;
    var y=height-22;
    var color=$.NSColor.labelColor, secondary=$.NSColor.secondaryLabelColor;
    if (showStatus) {
        var statusColor=frame.status[0]==='caution' ? color : $.NSColor.controlAccentColor;
        y-=label(view,frame.status[1],24,y,contentWidth,13,0.23,statusColor).frame.size.height+8;
    }
    y-=label(view,frame.heading,24,y,contentWidth,23,0.3,color).frame.size.height+8;
    if (frame.hint) y-=label(view,frame.hint,24,y,contentWidth,13,0,secondary).frame.size.height+12;
    frame.inputs.forEach(function(item) {
        var labelWidth=Math.min(176,Math.floor(contentWidth*0.35));
        label(view,item[0],24,y-3,labelWidth,13,0.23,color);
        var field=$.NSTextField.alloc.initWithFrame($.NSMakeRect(36+labelWidth,y-25,contentWidth-labelWidth-12,25));
        field.stringValue=item[1]; field.placeholderString=item[2] || '';
        field.accessibilityLabel=item[0];
        field.delegate=controller;
        view.addSubview(field); fields.push(field); focusOrder.push(field);
        y-=34;
    });
    var bottom=footer.top+12;
    if (showSelection) {
        selectionCount=label(view,'선택을 확인해 주세요.',24,bottom+20,contentWidth,12,0.23,secondary);
        bottom+=27;
    }
    var available=Math.max(86,y-bottom);
    var scroll=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(24,bottom,contentWidth,available));
    scroll.hasVerticalScroller=true; scroll.borderType=1;
    if (frame.rows.length) {
        var fullHeight=Math.max(available-2,rowsHeight);
        var rows=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,rowWidth,fullHeight));
        var rowTop=fullHeight-10;
        frame.rows.forEach(function(row,index) {
            var b=$.ColviaReviewButton.checkboxWithTitleTargetAction(row[0],controller,'checkboxChanged:');
            b.enabled=row[2]; b.state=row[1] ? 1 : 0;
            boxes.push(b);
            if (row[2]) {
                b.font=$.NSFont.systemFontOfSize(14);
                b.cell.usesSingleLineMode=false;
                b.cell.wraps=true;
                b.cell.lineBreakMode=0;
                b.frame=$.NSMakeRect(10,rowTop-heights[index],rowWidth-20,heights[index]);
                rows.addSubview(b); focusOrder.push(b);
            } else {
                label(rows,row[0],14,rowTop-4,rowWidth-28,14,0,color);
            }
            rowTop-=heights[index];
        });
        scroll.documentView=rows;
        scroll.contentView.scrollToPoint($.NSMakePoint(0,fullHeight));
        showCount();
    } else {
        var clipWidth=contentWidth-3;
        var display=$.NSTextView.alloc.initWithFrame($.NSMakeRect(0,0,clipWidth,available));
        display.editable=false; display.verticallyResizable=true; display.importsGraphics=false;
        display.textContainer.widthTracksTextView=true;
        display.autoresizingMask=2; display.textContainerInset=$.NSMakeSize(12,10);
        display.font=$.NSFont.systemFontOfSize(14);
        display.string=frame.body || '';
        scroll.documentView=display;
        if (!fields.length) focusOrder.push(display);
        display.layoutManager.ensureLayoutForTextContainer(display.textContainer);
        var used=display.layoutManager.usedRectForTextContainer(display.textContainer);
        display.frame=$.NSMakeRect(0,0,clipWidth,Math.max(available,Math.ceil(used.size.height)+22));
    }
    view.addSubview(scroll);
    footer.order.forEach(function(control) {
        focusOrder.push(control);
        var action=buttons[control.tag][0];
        if (frame.requireEnd && (action==='next' || action==='accept')) {
            previewScroll=scroll; previewButton=control;
            control.enabled=false;
        }
    });
    focusOrder.forEach(function(control,index) {
        control.nextKeyView=focusOrder[(index+1)%focusOrder.length];
    });
    window.initialFirstResponder=focusOrder.find(function(control) {return control.canBecomeKeyView;});
    if (previewButton) {
        observation=scroll.contentView;
        observation.postsBoundsChangedNotifications=true;
        $.NSNotificationCenter.defaultCenter.addObserverSelectorNameObject(
            controller,'previewMoved:',$.NSViewBoundsDidChangeNotification,observation);
        checkEnd();
    }
    return view;
}
function run(args) {
    if (args.length) capture=args[0];
    var frame;
    while ((frame=nextRequest()) !== null) {
        var view=render(frame);
        if (capture !== null) {
            view.appearance=$.NSAppearance.appearanceNamed('NSAppearanceNameAqua');
            view.wantsLayer=true; view.layer.backgroundColor=$.NSColor.windowBackgroundColor.CGColor;
            view.layoutSubtreeIfNeeded;
            var rep=view.bitmapImageRepForCachingDisplayInRect(view.bounds);
            view.cacheDisplayInRectToBitmapImageRep(view.bounds,rep);
            if (!rep.representationUsingTypeProperties(4,$({})).writeToFileAtomically(capture,true))
                throw Error('capture failed');
            return;
        }
        reply=null;
        app.activateIgnoringOtherApps(true);
        window.makeKeyAndOrderFront(null);
        window.makeFirstResponder(window.initialFirstResponder);
        app.runModalForWindow(window);
        send(reply || {action:'cancel', values:[], selected:[]});
        if (!reply || reply.action === 'cancel') break;
    }
    if (window) window.orderOut(null);
}
"""

_WINDOWS = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
""" + WINDOWS_TEXT_CUE + r"""
[Windows.Forms.Application]::EnableVisualStyles()
$form = [Windows.Forms.Form]::new()
$form.Text = 'Colvia · 가명 사본'
$form.StartPosition = 'CenterScreen'
$form.AutoScaleDimensions = [Drawing.SizeF]::new(96,96)
$form.AutoScaleMode = 'Dpi'
$form.ClientSize = [Drawing.Size]::new(930,665)
$form.MinimizeBox = $false
$ui = [Drawing.SystemFonts]::MessageBoxFont
$form.Font = [Drawing.Font]::new($ui.FontFamily,[single]10,[Drawing.FontStyle]::Regular)
$headingFont = [Drawing.Font]::new($ui.FontFamily,[single]17,[Drawing.FontStyle]::Bold)
$labelFont = [Drawing.Font]::new($ui.FontFamily,[single]10,[Drawing.FontStyle]::Bold)
$system = [Windows.Forms.SystemInformation]::HighContrast
$theme = Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize' -ErrorAction SilentlyContinue
$dark = !$system -and ($null -ne $theme.AppsUseLightTheme) -and $theme.AppsUseLightTheme -eq 0
function Color([string]$value) { [Drawing.ColorTranslator]::FromHtml($value) }
$palette=if ($dark) {
    '#101b1c','#192727','#edf6f4','#8cc6bc','#112a28','#243e39','#b4c9c6'
} else {
    '#eef2f1','#ffffff','#182e2c','#1f5f5b','#ffffff','#e8f4f0','#49605e'
}
$canvas,$paper,$ink,$accent,$accentText,$soft,$muted=$palette | ForEach-Object { Color $_ }
if ($system) {
    $canvas=$paper=$soft=[Drawing.SystemColors]::Window
    $muted=$ink=[Drawing.SystemColors]::WindowText
    $accent=[Drawing.SystemColors]::Highlight; $accentText=[Drawing.SystemColors]::HighlightText
}
$form.BackColor = $canvas
$form.ForeColor = $ink
$script:answer = $null
$form.add_FormClosing({ param($sender,$event)
    $event.Cancel = $true
    $script:answer = 'cancel'
})
$form.add_Shown({param($sender,$event)
    $area = [Windows.Forms.Screen]::FromControl($sender).WorkingArea
    $w = [Math]::Min($sender.Width,$area.Width)
    $h = [Math]::Min($sender.Height,$area.Height)
    $sender.MinimumSize = [Drawing.Size]::new([Math]::Min(580,$w),[Math]::Min(390,$h))
    $sender.SetBounds($area.Left + [int](($area.Width-$w)/2),
                      $area.Top + [int](($area.Height-$h)/2),$w,$h)
})
function New-Layout {
    $layout = [Windows.Forms.TableLayoutPanel]::new()
    $layout.Dock = 'Fill'
    $layout.ColumnCount = 1
    $layout.Margin = [Windows.Forms.Padding]::new(0)
    $null = $layout.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('Percent',100))
    return $layout
}
function Add-Row($layout,$control,[bool]$fill = $false) {
    $row = $layout.RowCount
    $layout.RowCount = $row + 1
    $kind = if ($fill) { 'Percent' } else { 'AutoSize' }
    $null = $layout.RowStyles.Add([Windows.Forms.RowStyle]::new($kind,100))
    $layout.Controls.Add($control,0,$row)
}
function New-Label([string]$text,$font,[int]$bottom) {
    $label = [Windows.Forms.Label]::new()
    $label.Text = $text
    $label.Font = $font
    $label.AutoSize = $true
    $label.Dock = 'Fill'
    $label.UseMnemonic = $false
    $label.Margin = [Windows.Forms.Padding]::new(0,0,0,$bottom)
    return $label
}
function New-Body([string]$text) {
    $body = [Windows.Forms.RichTextBox]::new()
    $body.ReadOnly = $true
    $body.DetectUrls = $false
    $body.ShortcutsEnabled = $true
    $body.ScrollBars = 'Vertical'
    $body.Dock = 'Fill'
    $body.BorderStyle = 'None'
    $body.BackColor = $paper
    $body.ForeColor = $ink
    $body.Text = $text
    return $body
}
function New-Button($action,$primary) {
    $button = [Windows.Forms.Button]::new()
    $button.Tag = $action[0]
    $button.Text = $action[1]
    $button.UseMnemonic = $false
    $button.AutoSize = $true
    $button.AutoSizeMode = 'GrowAndShrink'
    $button.MinimumSize = [Drawing.Size]::new(88,36)
    $button.Padding = [Windows.Forms.Padding]::new(10,2,10,2)
    $button.Margin = [Windows.Forms.Padding]::new(0,4,8,0)
    if ($dark -or $action[0] -eq $primary) {
        $button.UseVisualStyleBackColor=$false
        $button.FlatStyle='Flat'
        $button.BackColor=$paper
        $button.ForeColor=$ink
    }
    if ($action[0] -eq $primary) {
        $button.Font = $labelFont
        $button.BackColor = $accent
        $button.ForeColor = $accentText
    }
    $button.add_Click({param($sender,$event) $script:answer=[string]$sender.Tag})
    return $button
}
function Update-Selection {
    if ($script:selectionStatus) {
        $picked=@($script:checks | Where-Object { $_.Checked }).Count
        $script:selectionStatus.Text="이 목록 $($script:checks.Count)곳 중 ${picked}곳 선택"
    }
}
try {
    while ($null -ne ($line = [Console]::ReadLine())) {
        $frame = ConvertFrom-Json -InputObject $line
        $form.SuspendLayout()
        $form.CancelButton = $null
        while ($form.Controls.Count -gt 0) { $form.Controls[0].Dispose() }
        $root = New-Layout
        $root.Padding = [Windows.Forms.Padding]::new(22,20,22,18)
        if ($frame.status) {
            $state=New-Label $frame.status[1] $labelFont 8
            $state.Padding=[Windows.Forms.Padding]::new(8,4,8,4)
            $state.BackColor=$soft
            $state.ForeColor=$ink
            Add-Row $root $state
        }
        Add-Row $root (New-Label $frame.heading $headingFont 8)
        $hint=New-Label $frame.hint $form.Font 12
        $hint.ForeColor=$muted
        Add-Row $root $hint
        $fields = @()
        foreach ($item in $frame.inputs) {
            $label = [string]$item[0]
            $field = [Windows.Forms.TextBox]::new()
            $field.BackColor=$paper
            $field.ForeColor=$ink
            if ($item.Count -ge 3 -and $item[2]) {
                $field.AccessibleDescription=$item[2]
                if (-not (Set-ColviaPlaceholder $field $item[2])) { $label += '  ·  ' + $item[2] }
            }
            Add-Row $root (New-Label $label $labelFont 3)
            $field.Text = $item[1]
            $field.AccessibleName = $item[0]
            $field.ShortcutsEnabled = $true
            $field.Dock = 'Fill'
            $field.Margin = [Windows.Forms.Padding]::new(0,0,0,10)
            $field.add_KeyDown({param($sender,$event)
                if ($event.Control -and !$event.Shift -and !$event.Alt -and $event.KeyCode -eq 'A') {
                    $sender.SelectAll()
                    $event.SuppressKeyPress = $true
                }
            })
            Add-Row $root $field
            $fields += $field
        }
        $card = New-Layout
        $card.BackColor = $paper
        $card.Padding = [Windows.Forms.Padding]::new(12)
        $card.BorderStyle = 'FixedSingle'
        $body = $null
        $script:selectionStatus=$null
        $script:checks=@()
        $boxes = @()
        if ($frame.selection) {
            $script:selectionStatus=New-Label '' $labelFont 6
            Add-Row $card $script:selectionStatus
        }
        if ($frame.rows.Count) {
            $list = [Windows.Forms.FlowLayoutPanel]::new()
            $list.Dock = 'Fill'
            $list.AutoScroll = $true
            $list.FlowDirection = 'TopDown'
            $list.WrapContents = $false
            $list.add_SizeChanged({param($sender,$event)
                $width = [Math]::Max(100,$sender.ClientSize.Width - [Windows.Forms.SystemInformation]::VerticalScrollBarWidth - 12)
                foreach ($item in $sender.Controls) {
                    $item.MaximumSize = [Drawing.Size]::new($width,0)
                }
            })
            foreach ($row in $frame.rows) {
                $check = [Windows.Forms.CheckBox]::new()
                $check.Checked = $row[1]
                $boxes += $check
                if ($row[2]) {
                    $control = $check
                    if ($frame.selection) {
                        $script:checks += $check
                        if ($check.Checked) { $check.BackColor=$soft }
                        $check.add_CheckedChanged({param($sender,$event)
                            $sender.BackColor=if ($sender.Checked) { $soft } else { $paper }
                            Update-Selection
                        })
                    }
                } else {
                    $control = [Windows.Forms.Label]::new()
                }
                $control.Text = $row[0]
                $control.AutoSize = $true
                $control.UseMnemonic = $false
                $control.Margin = [Windows.Forms.Padding]::new(0,5,0,5)
                $list.Controls.Add($control)
            }
            Add-Row $card $list $true
        } else {
            $body = New-Body $frame.body
            $body.AccessibleName = '사본 또는 현재 검토 내용'
            Add-Row $card $body $true
        }
        Update-Selection
        Add-Row $root $card $true
        $footer = [Windows.Forms.FlowLayoutPanel]::new()
        $footer.Dock = 'Fill'
        $footer.AutoSize = $true
        $footer.AutoSizeMode = 'GrowAndShrink'
        $footer.Margin = [Windows.Forms.Padding]::new(0,10,0,0)
        $footer.WrapContents = $true
        $ids = @($frame.actions | ForEach-Object { $_[0] })
        $order = if ($frame.requireEnd) { @('accept','next','detail') } else {
            @('save','recheck','apply','find','add','locations','detail','next','back','reset','close')
        }
        $primary = $order | Where-Object { $_ -in $ids } | Select-Object -First 1
        $previewButton = $null
        $cancelButton = $null
        foreach ($action in $frame.actions) {
            if ($action[0] -eq $primary -or $action[0] -eq 'cancel') { continue }
            $footer.Controls.Add((New-Button $action $primary))
        }
        foreach ($action in $frame.actions) {
            if ($action[0] -ne $primary -and $action[0] -ne 'cancel') { continue }
            $button = New-Button $action $primary
            $footer.Controls.Add($button)
            if ($frame.requireEnd -and $button.Tag -in @('next','accept')) {
                $previewButton = $button
                $previewButton.Enabled = $false
            }
            if ($button.Tag -eq 'cancel') { $cancelButton = $button }
        }
        Add-Row $root $footer
        $form.Controls.Add($root)
        $form.CancelButton = $cancelButton
        if ($cancelButton) { $cancelButton.DialogResult = 'None' }
        $script:answer = $null
        $form.ResumeLayout($true)
        if (!$form.Visible) { $form.Show() }
        if ($fields.Count) {
            $fields[0].Select()
        } elseif ($body -and $frame.requireEnd) {
            $body.Select()
        } else {
            $null = $form.SelectNextControl($null,$true,$true,$true,$false)
        }
        while ($null -eq $script:answer) {
            [Windows.Forms.Application]::DoEvents()
            if ($null -ne $previewButton -and !$previewButton.Enabled) {
                $end = $body.GetPositionFromCharIndex([Math]::Max(0,$body.TextLength-1))
                $previewButton.Enabled = ($end.Y -ge 0 -and $end.Y + $body.Font.Height -le $body.ClientSize.Height)
            }
            Start-Sleep -Milliseconds 15
        }
        $answer = @{action=$script:answer; values=@($fields | ForEach-Object {$_.Text});
                    selected=@($boxes | ForEach-Object {$_.Checked})}
        [Console]::WriteLine((ConvertTo-Json -Compress -InputObject $answer))
        if ($script:answer -eq 'cancel') { break }
    }
} finally {
    $form.Dispose()
    $headingFont.Dispose()
    $labelFont.Dispose()
}
"""

def _launch():
    if sys.platform == 'darwin':
        return ['/usr/bin/osascript','-l','JavaScript','-e',_MAC], {'PATH':'/usr/bin:/bin'}
    from .pseudonym_owner_selection import _command

    command, _, env = _command('{}')
    command[-1] = base64.b64encode(_WINDOWS.encode('utf-16-le')).decode('ascii')
    return command, env


@contextmanager
def local_window():
    command, environment = _launch()
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=environment) as child:
            def decide(frame):
                try:
                    child.stdin.write(json.dumps(frame,ensure_ascii=True).encode('ascii')+b'\n')
                    child.stdin.flush()
                    raw=child.stdout.readline(131073)
                except OSError:
                    raise RecordError(WINDOW_ERROR) from None
                # An owner dismissal always arrives as an explicit cancel.
                require(bool(raw), WINDOW_ERROR)
                require(len(raw) <= 131072 and raw.endswith(b'\n'),INTAKE_ERROR)
                try:
                    reply=json.loads(raw)
                except (UnicodeError,ValueError):
                    raise RecordError(INTAKE_ERROR) from None
                require(type(reply) is dict and reply.keys() == {'action','values','selected'}
                        and reply['action'] in {action for action,_ in frame['actions']}
                        and type(reply['values']) is list and type(reply['selected']) is list
                        and (reply['action']=='cancel' or
                             len(reply['values']) == len(frame['inputs']) and
                             len(reply['selected']) == len(frame['rows']))
                        and all(type(v) is str for v in reply['values'])
                        and all(type(v) is bool for v in reply['selected']),INTAKE_ERROR)
                return reply
            try:
                yield decide
            finally:
                child.stdin.close()
                try:
                    child.wait(3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
    except OSError:
        raise RecordError(WINDOW_ERROR) from None
