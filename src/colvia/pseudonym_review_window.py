"""A single owner-only native review window, over private anonymous pipes."""

import base64
from contextlib import contextmanager
import json
import os
import subprocess
import sys

from .codec import RecordError, require
from .pseudonym_intake import INTAKE_ERROR
from .darwin_ui_brand import EDIT_MENU_PRELUDE, icon_prelude
from .pseudonym_owner_selection import WINDOWS_TEXT_CUE
from .ui_language import ui_language


WINDOW_ERROR = "scoped-git-pseudonym-review-window-unavailable"

_MAC = r"""
function text(ko,en) { return colviaLanguage === 'ko' ? ko : en; }
ObjC.import('AppKit');
ObjC.import('Foundation');
var app = $.NSApplication.sharedApplication;
app.setActivationPolicy(1);
colviaInstallEditMenu(app);
var input = $.NSFileHandle.fileHandleWithStandardInput;
var output = $.NSFileHandle.fileHandleWithStandardOutput;
var pending = '', reply, fields, boxes, buttons, controls, focusOrder, window, capture = null;
var previewScroll, previewButton, scrollVerified, observation, selectionCount, scrollHint, previewState, previousScroll;
function checkEnd() {
    if (!previewButton || !previewScroll || scrollVerified) return;
    var document=previewScroll.documentView, area=previewScroll.documentVisibleRect;
    scrollVerified = document.isFlipped ? area.origin.y + area.size.height >= document.bounds.size.height - 4 :
                                          area.origin.y <= 4;
    previewButton.enabled = scrollVerified;
    previewButton.bezelColor = scrollVerified ? $.NSColor.controlAccentColor : null;
    if (scrollHint) scrollHint.hidden=scrollVerified;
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
    var dismiss=buttons.some(function(button) {return button[0]==='discard';}) ? 'discard' : 'cancel';
    reply = {action:dismiss, values:[], selected:[]};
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
    name:'ColviaPreviewScroller',
    superclass:'NSScroller',
    methods:{
        'drawKnob': {types:['void',[]], implementation:function() {
            if (!this.enabled) return;
            var r=this.rectForPart(2);
            var knob=$.NSInsetRect(r,4,0);
            $.NSColor.secondaryLabelColor.setFill;
            $.NSBezierPath.bezierPathWithRoundedRectXRadiusYRadius(knob,4,4).fill;
        }}
    }
});
ObjC.registerSubclass({
    name:'ColviaReviewActions',
    methods:{
        'choose:': {types:['void',['id']], implementation:function(sender) {
            if (reply || !sender.enabled) return;
            var action = buttons[sender.tag][0];
            if (previewState) {
                previousScroll={key:previewState.key, depth:previewState.top-previewState.scroll.contentView.bounds.origin.y};
            }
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
                // In an editor Return adds a name or searches, without applying.
                var find=buttons.findIndex(function(button) {return ['find','add'].indexOf(button[0])>=0;});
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
    if (['cancel','discard'].indexOf(buttons[index][0]) >= 0) b.keyEquivalent='\u001b';
    view.addSubview(b);
    return b;
}
function placeButtons(view, width, frame) {
    var primary=['accept','save','apply','recheck','locations','next','back','find',
                 'add','names','changes','reset','close'].map(function(action) {
        return buttons.findIndex(function(button) {return button[0]===action;});
    }).find(function(index) {return index >= 0;});
    controls=buttons.map(function(action,index) {return closeButton(view,action[1],index);});
    var order=controls.filter(function(control) {
        return Number(control.tag)!==primary &&
            (!frame.editor || frame.editor.footer.indexOf(buttons[Number(control.tag)][0])>=0);
    });
    var left=frame.cards ? order.filter(function(control) {
        return ['names','find'].indexOf(buttons[Number(control.tag)][0])>=0;
    }) : [];
    var leftX=24;
    left.forEach(function(control) {
        var w=Math.max(82,Math.ceil(control.fittingSize.width)+12);
        control.frame=$.NSMakeRect(leftX,16,w,30);
        leftX+=w+8;
    });
    order=order.filter(function(control) {return left.indexOf(control)<0;});
    if (primary !== undefined) {
        controls[primary].bezelColor=$.NSColor.controlAccentColor;
        controls[primary].font=$.NSFont.systemFontOfSizeWeight(13,0.23);
        order.push(controls[primary]);
    }
    var right=width-24, y=16;
    order.slice().reverse().forEach(function(control) {
        var w=Math.min(width-48,Math.max(82,Math.ceil(control.fittingSize.width)+12));
        if (right-w<(y===16 ? leftX : 24)) {
            y+=36;
            right=width-24;
        }
        control.frame=$.NSMakeRect(right-w,y,w,30);
        right-=w+8;
    });
    // Follow the displayed rows from left to right, then down.
    order=order.concat(left);
    order.sort(function(a,b) {
        return b.frame.origin.y-a.frame.origin.y || a.frame.origin.x-b.frame.origin.x;
    });
    return {order:order,top:y+30};
}
function showCount() {
    if (!selectionCount) return;
    var selected=boxes.filter(function(box) {return box.enabled && Number(box.state)===1;}).length;
    selectionCount.stringValue=text(
        '이 화면의 '+boxes.length+'곳 중 '+selected+'곳 선택 · 반영 전',
        selected+' of '+boxes.length+' selected · Not applied yet');
}
function inputField(view,item,x,top,width) {
    label(view,item[0],x,top,width,13,0.23,$.NSColor.labelColor);
    var field=$.NSTextField.alloc.initWithFrame($.NSMakeRect(x,top-50,width,27));
    field.stringValue=item[1]; field.placeholderString=item[2] || '';
    field.accessibilityLabel=item[0];
    field.delegate=controller;
    view.addSubview(field);
    fields.push(field);
    focusOrder.push(field);
}
function panel(view, heading, rows, x, bottom, width, height) {
    var font=$.NSFont.systemFontOfSize(13);
    label(view,heading,x,bottom+height,width,14,0.28,$.NSColor.labelColor);
    var scroll=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(x,bottom,width,height-24));
    scroll.hasVerticalScroller=true; scroll.borderType=1;
    var inside=width-17;
    var sizes=rows.map(function(row) { return Math.max(47,textHeight(row[0],inside-122,font)+14); });
    var total=Math.max(height-26,sizes.reduce(function(a,b) {return a+b;},10));
    var body=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,inside,total));
    var top=total-5;
    rows.forEach(function(row,index) {
        var h=sizes[index];
        var shade=index%2===0 ? $.NSColor.controlBackgroundColor : $.NSColor.windowBackgroundColor;
        var tile=$.NSBox.alloc.initWithFrame($.NSMakeRect(0,top-h,inside,h));
        tile.boxType=4; tile.titlePosition=0; tile.borderWidth=0; tile.fillColor=shade;
        tile.contentViewMargins=$.NSMakeSize(0,0);
        if (row[0]) label(tile.contentView,row[0],10,h-7,inside-(row[1] ? 123 : 22),13,0,$.NSColor.labelColor);
        if (row[1]) {
            var which=buttons.findIndex(function(button) {return button[0]===row[1];});
            var button=controls[which];
            button.accessibilityLabel=row[3];
            var buttonWidth=row[2]==='×' ? 38 : 102;
            button.frame=$.NSMakeRect(inside-8-buttonWidth,Math.max(4,Math.floor(h/2)-15),buttonWidth,30);
            tile.contentView.addSubview(button);
            focusOrder.push(button);
        }
        body.addSubview(tile);
        top-=h;
    });
    scroll.documentView=body;
    scroll.contentView.scrollToPoint($.NSMakePoint(0,total));
    scroll.reflectScrolledClipView(scroll.contentView);
    view.addSubview(scroll);
}
function renderEditor(view,frame,width,height,footer) {
    var left=24, usable=width-48, top=height-24, bottom=footer.top+14;
    top-=label(view,frame.heading,left,top,usable,23,0.3,$.NSColor.labelColor).frame.size.height+10;
    top-=label(view,frame.hint,left,top,usable,13,0,$.NSColor.secondaryLabelColor).frame.size.height+14;
    var editor=frame.editor;
    var inline=buttons.findIndex(function(button) {return button[0]===editor.inline;});
    var button=controls[inline], pane;
    if (editor.kind==='names') {
        var fieldWidth=Math.floor(usable*0.37), gap=100;
        frame.inputs.forEach(function(item) {
            inputField(view,item,left,top,fieldWidth); top-=64;
        });
        var origin=left+fieldWidth+gap;
        button.frame=$.NSMakeRect(left+fieldWidth+7,top+43,gap-14,33);
        focusOrder.push(button);
        pane=editor.panels[0];
        panel(view,pane[0],pane[1],origin,bottom,usable-fieldWidth-gap,top+128-bottom);
    } else {
        inputField(view,frame.inputs[0],left,top,Math.max(100,usable-130));
        button.frame=$.NSMakeRect(left+usable-122,top-51,122,29);
        focusOrder.push(button);
        top-=67;
        var column=(usable-14)/2;
        editor.panels.forEach(function(item,index) {
            panel(view,item[0],item[1],left+index*(column+14),bottom,column,top-bottom);
        });
    }
}
function cardsView(frame,width,available,compact) {
    var font=$.NSFont.systemFontOfSize(14), inset=13, firstChange=null;
    var cards=frame.cards;
    var intro=[frame.heading,frame.hint,frame.progress].filter(Boolean).join('\n');
    var lead=compact ? textHeight(intro,width-28,font)+16 : 0;
    var sizes=cards.map(function(card) {return textHeight(card[1],width-4*inset,font)+55;});
    var total=Math.max(available,lead+sizes.reduce(function(a,b) {return a+b;},12));
    var content=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,width,total));
    var y=total-6;
    if (compact) {
        y-=label(content,intro,inset,y,width-2*inset,14,0,$.NSColor.labelColor).frame.size.height+8;
    }
    cards.forEach(function(card,index) {
        var h=sizes[index], w=width-2*inset;
        var tile=$.NSBox.alloc.initWithFrame($.NSMakeRect(inset,y-h+6,w,h-8));
        tile.boxType=4; tile.titlePosition=0; tile.fillColor=$.NSColor.controlBackgroundColor;
        tile.borderColor=$.NSColor.separatorColor; tile.borderWidth=1; tile.cornerRadius=7;
        tile.contentViewMargins=$.NSMakeSize(0,0);
        var changed=frame.changedCards && frame.changedCards[index];
        if (changed && firstChange===null) firstChange=y;
        var heading=card[0]+(changed ? text(' · 바뀐 내용',' · Changed') : '');
        label(tile.contentView,heading,inset,h-16,w-2*inset,14,0.29,
              changed ? $.NSColor.controlAccentColor : $.NSColor.labelColor);
        var body=$.NSTextView.alloc.initWithFrame($.NSMakeRect(inset,5,w-2*inset,h-51));
        body.drawsBackground=false; body.editable=false; body.selectable=true; body.importsGraphics=false;
        body.textContainerInset=$.NSMakeSize(0,0); body.font=font;
        body.string=card[1];
        body.accessibilityLabel=card[0];
        tile.contentView.addSubview(body); content.addSubview(tile); focusOrder.push(body);
        y-=h;
    });
    return {view:content,firstChange:firstChange};
}
function render(frame) {
    var screen=$.NSScreen.mainScreen.visibleFrame.size;
    var width=Math.min(frame.editor ? 930 : 850,screen.width-32), maxHeight=Math.min(665,screen.height-48);
    var contentWidth=width-48;
    var view=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,width,maxHeight));
    if (observation) $.NSNotificationCenter.defaultCenter.removeObserverNameObject(
        controller,$.NSViewBoundsDidChangeNotification,observation);
    fields=[]; boxes=[]; controls=[]; focusOrder=[]; buttons=frame.actions.slice();
    previewScroll=null; previewButton=null; scrollVerified=false; observation=null; selectionCount=null;
    previewState=null; scrollHint=null;
    var footer=placeButtons(view,width,frame);
    if (frame.cards && frame.below) {
        footer.top+=label(view,frame.below,24,footer.top+8+
            textHeight(frame.below,contentWidth,$.NSFont.systemFontOfSize(12)),contentWidth,12,0,
            $.NSColor.secondaryLabelColor).frame.size.height+8;
    }
    if (frame.cards && frame.requireEnd) {
        var hintWidth=Math.min(485,contentWidth), message=frame.scrollHint;
        var noteHeight=textHeight(message,hintWidth,$.NSFont.systemFontOfSize(12));
        scrollHint=label(view,message,width-24-hintWidth,footer.top+noteHeight+5,hintWidth,12,0,$.NSColor.secondaryLabelColor);
        scrollHint.alignment=2;
        footer.top+=noteHeight+5;
    }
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
    if (frame.progress) header+=textHeight(frame.progress,contentWidth,$.NSFont.systemFontOfSize(12))+6;
    var bodyHeight=heights.length ? rowsHeight : textHeight(frame.body || '',contentWidth-32,bodyFont)+22;
    if (frame.cards) {
        bodyHeight=frame.cards.reduce(function(total,card) {
            return total+textHeight(card[1],contentWidth-68,bodyFont)+55;
        },24);
    }
    var height=Math.min(maxHeight,Math.max(frame.cards ? 420 : 344,header+footer.top+(showSelection ? 39 : 12)+Math.max(148,bodyHeight)));
    if (frame.editor) height=maxHeight;
    var compact=(frame.requireEnd || frame.cards) && height < header+footer.top+112;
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
    window.title=frame.cards ? frame.heading : text('Colvia · 가명 사본','Colvia · Pseudonym copy');
    window.contentView=view;
    if (frame.editor) {
        renderEditor(view,frame,width,height,footer);
        focusOrder=focusOrder.concat(footer.order);
        bindFocus();
        return view;
    }
    var y=height-22;
    var color=$.NSColor.labelColor, secondary=$.NSColor.secondaryLabelColor;
    if (!compact) {
        if (showStatus) {
            var statusColor=frame.status[0]==='caution' ? color : $.NSColor.controlAccentColor;
            y-=label(view,frame.status[1],24,y,contentWidth,13,0.23,statusColor).frame.size.height+8;
        }
        y-=label(view,frame.heading,24,y,contentWidth,23,0.3,color).frame.size.height+8;
        if (frame.hint) y-=label(view,frame.hint,24,y,contentWidth,13,0,secondary).frame.size.height+12;
        if (frame.progress) y-=label(view,frame.progress,24,y,contentWidth,12,0.23,secondary).frame.size.height+6;
    }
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
    var bottom=footer.top+(compact && frame.cards ? 8 : 12);
    if (showSelection) {
        selectionCount=label(view,text('선택을 확인해 주세요.','Review the selection.'),24,bottom+20,contentWidth,12,0.23,secondary);
        bottom+=27;
    }
    var available=compact ? y-bottom : Math.max(86,y-bottom);
    var scroll=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(24,bottom,contentWidth,available));
    scroll.hasVerticalScroller=true; scroll.borderType=1;
    if (frame.cards) {
        // Keep the scrollbar visible by default when there is more copy below.
        scroll.scrollerStyle=0;
        scroll.verticalScroller=$.ColviaPreviewScroller.alloc.initWithFrame($.NSMakeRect(0,0,17,32));
        scroll.autohidesScrollers=true;
        var content=cardsView(frame,contentWidth-16,available,compact);
        scroll.documentView=content.view;
        if (scrollHint) {
            var extra=scrollHint.frame.size.height+5;
            var rect=scroll.frame;
            var viewport=scroll.contentView.bounds.size.height;
            if (content.view.bounds.size.height<=viewport+extra) {
                scrollHint.hidden=true;
                scroll.frame=$.NSMakeRect(24,rect.origin.y-extra,contentWidth,rect.size.height+extra);
            }
        }
        var visible=scroll.contentView.bounds.size.height;
        var topOffset=Math.max(0,content.view.bounds.size.height-visible);
        var key=JSON.stringify(frame.cards.map(function(card) {return card[0];}));
        var preserved=previousScroll && previousScroll.key===key;
        var yOffset=preserved ? Math.max(0,Math.min(topOffset,topOffset-previousScroll.depth)) : topOffset;
        if (preserved && content.firstChange!==null) yOffset=Math.max(yOffset,content.firstChange-visible);
        scroll.contentView.scrollToPoint($.NSMakePoint(0,yOffset));
        scroll.reflectScrolledClipView(scroll.contentView);
        previewState={key:key,scroll:scroll,top:topOffset};
    } else if (frame.rows.length) {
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
        var textSize=Math.max(available,Math.ceil(used.size.height)+22);
        display.frame=$.NSMakeRect(0,0,clipWidth,textSize);
        if (compact) {
            var inset=12, width=clipWidth-2*inset;
            var helpHeight=textHeight(frame.hint,width,$.NSFont.systemFontOfSize(13));
            var titleHeight=textHeight(frame.heading,width,$.NSFont.systemFontOfSizeWeight(17,0.3));
            var stateHeight=showStatus ? textHeight(frame.status[1],width,$.NSFont.systemFontOfSizeWeight(13,0.23))+6 : 0;
            var total=textSize+helpHeight+titleHeight+stateHeight+36;
            var content=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,clipWidth,total));
            var top=total-inset;
            if (showStatus)
                top-=label(content,frame.status[1],inset,top,width,13,0.23,$.NSColor.controlAccentColor).frame.size.height+6;
            top-=label(content,frame.heading,inset,top,width,17,0.3,color).frame.size.height+6;
            label(content,frame.hint,inset,top,width,13,0,secondary);
            scroll.documentView=content;
            content.addSubview(display);
            var topOffset=Math.max(0,total-scroll.contentView.bounds.size.height);
            scroll.contentView.scrollToPoint($.NSMakePoint(0,topOffset));
            scroll.reflectScrolledClipView(scroll.contentView);
        }
    }
    view.addSubview(scroll);
    footer.order.forEach(function(control) {
        focusOrder.push(control);
        var action=buttons[control.tag][0];
        if (frame.requireEnd && (action==='next' || action==='accept')) {
            previewScroll=scroll; previewButton=control;
            control.enabled=false;
            control.bezelColor=null;
        }
    });
    bindFocus();
    if (previewButton) {
        observation=scroll.contentView;
        observation.postsBoundsChangedNotifications=true;
        $.NSNotificationCenter.defaultCenter.addObserverSelectorNameObject(
            controller,'previewMoved:',$.NSViewBoundsDidChangeNotification,observation);
        checkEnd();
    }
    return view;
}
function bindFocus() {
    focusOrder.forEach(function(control,index) {
        control.nextKeyView=focusOrder[(index+1)%focusOrder.length];
    });
    window.initialFirstResponder=focusOrder.find(function(control) {return control.canBecomeKeyView;});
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
            checkEnd();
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

_WINDOWS_SETUP = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
function Review-Text($ko,$en) { if ($colviaLanguage -eq 'ko') { $ko } else { $en } }
"""
_WINDOWS_UI = r"""
[Windows.Forms.Application]::EnableVisualStyles()
$form=[Windows.Forms.Form]::new()
$form.StartPosition='CenterScreen'
$form.AutoScaleDimensions=[Drawing.SizeF]::new(96,96)
$form.AutoScaleMode='Dpi'
$form.ClientSize=[Drawing.Size]::new(910,660)
$form.Font=[Windows.Forms.SystemInformation]::MenuFont
$bold=[Drawing.Font]::new($form.Font,[Drawing.FontStyle]::Bold)
$title=[Drawing.Font]::new($form.Font.FontFamily,17,[Drawing.FontStyle]::Bold)
$ink=[Drawing.SystemColors]::WindowText
$paper=[Drawing.SystemColors]::Window
$muted=[Drawing.SystemColors]::Control
$icon=$null
if ($env:COLVIA_FORM_ICON) {
    try { $icon=[Drawing.Icon]::new($env:COLVIA_FORM_ICON); $form.Icon=$icon } catch {}
}
$form.add_FormClosing({param($sender,$event)
    $event.Cancel=$true
    if (!$script:answer) { $script:answer=$script:dismiss }
})
$form.add_Shown({param($sender,$event)
    $area=[Windows.Forms.Screen]::FromControl($sender).WorkingArea
    $w=[Math]::Min($sender.Width,$area.Width)
    $h=[Math]::Min($sender.Height,$area.Height)
    $sender.MinimumSize=[Drawing.Size]::new([Math]::Min(540,$w),[Math]::Min(400,$h))
    $sender.SetBounds($area.Left + [int](($area.Width-$w)/2),$area.Top + [int](($area.Height-$h)/2),$w,$h)
})
function Layout([int]$columns=1) {
    $g=[Windows.Forms.TableLayoutPanel]::new()
    $g.Dock='Fill'; $g.ColumnCount=$columns
    for ($i=0;$i -lt $columns;$i++) {
        $null=$g.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('Percent',100/$columns))
    }
    $g
}
function Row($g,$c,[bool]$fill=$false) {
    $i=$g.RowCount
    $g.RowCount++
    $kind=if ($fill) {'Percent'} else {'AutoSize'}
    $null=$g.RowStyles.Add([Windows.Forms.RowStyle]::new($kind,100))
    $g.Controls.Add($c,0,$i)
}
function Label($text,$font) {
    $c=[Windows.Forms.Label]::new()
    $c.Text=$text; $c.Font=$font; $c.AutoSize=$true
    $c.UseMnemonic=$false; $c.Dock='Fill'; $c.Padding=[Windows.Forms.Padding]::new(2,2,2,4)
    $c
}
function Button($id,$text,$access='') {
    $c=[Windows.Forms.Button]::new()
    $c.Text=$text; $c.Tag=$id; $c.AutoSize=$true; $c.UseMnemonic=$false
    $c.AccessibleName=if ($access) {$access} else {$text}
    $c.MinimumSize=[Drawing.Size]::new(38,31)
    $c.add_Click({param($sender,$event)
        if ($script:answer) {return}
        if ($sender.Tag -in @('add','find') -and ('ColviaTextCue' -as [type])) {
            foreach ($field in $fields) { if ([ColviaTextCue]::HasComposition($field.Handle)) {return} }
        }
        $script:answer=$sender.Tag
    })
    $c
}
function Field($g,$item) {
    $inputBox=[Windows.Forms.TextBox]::new()
    $inputBox.Text=$item[1]; $inputBox.AccessibleName=$item[0]
    $inputBox.Dock='Fill'; $inputBox.ShortcutsEnabled=$true
    $label=$item[0]
    if ($item[2] -and !(Set-ColviaPlaceholder $inputBox $item[2])) {$label+=' · '+$item[2]}
    $inputBox.add_KeyDown({param($sender,$event)
        if ($event.Control -and !$event.Shift -and !$event.Alt -and $event.KeyCode -eq 'A') {
            $sender.SelectAll(); $event.SuppressKeyPress=$true
        }
    })
    Row $g (Label $label $bold)
    Row $g $inputBox
    $inputBox
}
function Flow($direction) {
    $p=[Windows.Forms.FlowLayoutPanel]::new()
    $p.Dock='Fill'; $p.AutoSize=$true; $p.WrapContents=$true; $p.FlowDirection=$direction
    $p
}
function Items($heading,$items) {
    $surface=Layout
    if ($heading) { Row $surface (Label $heading $bold) }
    $list=Flow 'TopDown'
    $list.AutoSize=$false; $list.WrapContents=$false; $list.AutoScroll=$true
    $list.add_SizeChanged({param($sender,$e)
        $w=[Math]::Max(90,$sender.ClientSize.Width-25)
        foreach ($item in $sender.Controls) {$item.MaximumSize=[Drawing.Size]::new($w,0)}
    })
    foreach ($row in $items) {
        $item=Flow 'LeftToRight'
        $item.BackColor=$paper
        if ($row[0]) { $item.Controls.Add((Label $row[0] $form.Font)) }
        if ($row[1]) { $item.Controls.Add((Button $row[1] $row[2] $row[3])) }
        $list.Controls.Add($item)
    }
    Row $surface $list $true
    $surface
}
function Document($frame) {
    $body=[Windows.Forms.RichTextBox]::new()
    $body.ReadOnly=$true; $body.DetectUrls=$false; $body.ShortcutsEnabled=$true
    $body.Dock='Fill'; $body.BackColor=$paper; $body.ForeColor=$ink
    $body.ScrollBars='Vertical'
    $body.AccessibleName=Review-Text '미리보기 본문' 'Preview text'
    if ($frame.cards) {
        $firstChange=-1
        for ($i=0;$i -lt $frame.cards.Count;$i++) {
            $card=$frame.cards[$i]
            $heading=$card[0]
            if ($frame.changedCards[$i]) {
                if ($firstChange -lt 0) {$firstChange=$body.TextLength}
                $heading+=Review-Text ' · 바뀐 내용' ' · Changed'
            }
            $body.SelectionFont=$bold; $body.SelectionBackColor=$muted
            $body.AppendText($heading+[Environment]::NewLine)
            $body.SelectionFont=$form.Font; $body.SelectionBackColor=$paper
            $body.AppendText($card[1].TrimEnd([char[]]@(13,10)))
            if ($i+1 -lt $frame.cards.Count) {
                $body.AppendText([Environment]::NewLine+[Environment]::NewLine)
            }
        }
        $body.Tag=$firstChange
    } else { $body.Text=$frame.body }
    $body.Select(0,0); $body.ScrollToCaret()
    $body
}
function Accent($button) {
    $button.UseVisualStyleBackColor=$false
    $button.BackColor=[Drawing.SystemColors]::Highlight
    $button.ForeColor=[Drawing.SystemColors]::HighlightText
}
function Editor($g,$frame) {
    $inputPane=Layout
    $script:fields=@(foreach ($item in $frame.inputs) { Field $inputPane $item })
    $inside=Layout 2
    $act=$frame.actions | Where-Object { $_[0] -eq $frame.editor.inline } | Select-Object -First 1
    $inline=Button $act[0] $act[1]
    $form.AcceptButton=$inline
    if ($frame.editor.kind -eq 'names') {
        $inside.ColumnCount=3
        $inside.ColumnStyles.Clear()
        foreach ($pct in 37,12,51) {$null=$inside.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('Percent',$pct))}
        $inside.Controls.Add($inputPane,0,0)
        $inline.Anchor='Top'
        $inside.Controls.Add($inline,1,0)
        $pane=$frame.editor.panels[0]
        $inside.Controls.Add((Items $pane[0] $pane[1]),2,0)
    } else {
        $search=Layout 2
        $search.AutoSize=$true
        $search.ColumnStyles[0].Width=80; $search.ColumnStyles[1].Width=20
        $search.Controls.Add($inputPane,0,0); $search.Controls.Add($inline,1,0)
        Row $g $search
        for ($i=0;$i -lt 2;$i++) {
            $pane=$frame.editor.panels[$i]
            $inside.Controls.Add((Items $pane[0] $pane[1]),$i,0)
        }
    }
    Row $g $inside $true
}
try {
    $previous=$null
    while ($null -ne ($line=[Console]::ReadLine())) {
        $frame=ConvertFrom-Json -InputObject $line
        $form.SuspendLayout()
        $form.AcceptButton=$null; $form.CancelButton=$null
        while ($form.Controls.Count) {$form.Controls[0].Dispose()}
        $form.Text=if ($frame.cards) {$frame.heading} else {Review-Text 'Colvia · 가명 사본' 'Colvia · Pseudonym copy'}
        $root=Layout
        $root.Padding=[Windows.Forms.Padding]::new(18)
        $head=Layout
        if ($frame.status) { Row $head (Label $frame.status[1] $bold) }
        Row $head (Label $frame.heading $title)
        Row $head (Label $frame.hint $form.Font)
        if ($frame.progress) { Row $head (Label $frame.progress $bold) }
        Row $root $head
        $script:fields=@(); $boxes=@(); $body=$null
        if ($frame.editor) {
            Editor $root $frame
        } else {
            $script:fields=@(foreach ($item in $frame.inputs) {Field $root $item})
            if ($frame.rows.Count) {
                $list=Flow 'TopDown'
                $list.AutoSize=$false; $list.WrapContents=$false; $list.AutoScroll=$true
                foreach ($row in $frame.rows) {
                    $check=[Windows.Forms.CheckBox]::new()
                    $check.Checked=$row[1]; $boxes+=$check
                    $control=if ($row[2]) {$check} else {[Windows.Forms.Label]::new()}
                    $control.Text=$row[0]; $control.AutoSize=$true; $control.UseMnemonic=$false
                    $control.MaximumSize=[Drawing.Size]::new([Math]::Max(100,$form.Width-100),0)
                    $list.Controls.Add($control)
                }
                Row $root $list $true
            } else {
                $body=Document $frame
                Row $root $body $true
            }
        }
        $ids=@($frame.actions | ForEach-Object {$_[0]})
        $script:dismiss=if ('discard' -in $ids) {'discard'} else {'cancel'}
        $primary=@('accept','next','save','apply','find','add','close') | Where-Object {$_ -in $ids} | Select-Object -First 1
        $preview=$null; $scrollHint=$null
        $foot=Layout 2; $foot.AutoSize=$true
        $foot.ColumnStyles[0].Width=62; $foot.ColumnStyles[1].Width=38
        $left=Flow 'LeftToRight'; $right=Flow 'RightToLeft'
        foreach ($action in $frame.actions) {
            if ($frame.editor -and $action[0] -notin $frame.editor.footer) {continue}
            $button=Button $action[0] $action[1]
            if ($action[0] -in @($primary,$dismiss)) {
                $right.Controls.Add($button)
            } else { $left.Controls.Add($button) }
            if ($action[0] -eq $dismiss) {$form.CancelButton=$button; $button.DialogResult='None'}
            if (!$frame.editor -and $fields.Count -and $action[0] -eq 'find') {$form.AcceptButton=$button}
            if ($action[0] -eq $primary) {
                if ($frame.requireEnd -and $action[0] -in @('next','accept')) {
                    $preview=$button; $preview.Enabled=$false
                } else {Accent $button}
            }
        }
        if ($frame.below) {Row $root (Label $frame.below $form.Font)}
        if ($preview -and $frame.scrollHint) {
            $scrollHint=Label $frame.scrollHint $form.Font
            $scrollHint.TextAlign='MiddleRight'
            Row $root $scrollHint
        }
        $foot.Controls.Add($left,0,0); $foot.Controls.Add($right,1,0)
        Row $root $foot
        $form.Controls.Add($root)
        $script:answer=$null
        $form.ResumeLayout($true)
        if (!$form.Visible) {$form.Show()}
        if ($fields.Count) {$fields[0].Select()} elseif ($frame.cards -and $body) {
            $body.Select()
            $key=($frame.cards | ForEach-Object {$_[0]}) -join '|'
            if ($previous -and $previous[0] -ceq $key) {
                $position=[Math]::Min($body.TextLength,$previous[1])
                if ($body.Tag -ge 0) {$position=[Math]::Min($position,$body.Tag)}
                $body.Select($position,0); $body.ScrollToCaret()
            }
        }
        while (!$script:answer) {
            [Windows.Forms.Application]::DoEvents()
            if ($preview -and !$preview.Enabled) {
                $end=$body.GetPositionFromCharIndex([Math]::Max(0,$body.TextLength-1))
                if ($end.Y -ge 0 -and $end.Y+$body.Font.Height -le $body.ClientSize.Height) {
                    $preview.Enabled=$true; Accent $preview
                    if ($scrollHint) {$scrollHint.Visible=$false}
                }
            }
            Start-Sleep -Milliseconds 15
        }
        if ($frame.cards) {
            $previous=@($key,$body.GetCharIndexFromPosition([Drawing.Point]::new(1,1)))
        }
        $answer=@{action=$script:answer;values=@($fields | ForEach-Object {$_.Text});selected=@($boxes | ForEach-Object {$_.Checked})}
        [Console]::WriteLine((ConvertTo-Json -Compress -InputObject $answer))
        if ($script:answer -eq 'cancel') {break}
    }
} finally {
    $form.Dispose(); $bold.Dispose(); $title.Dispose()
    if ($icon) {$icon.Dispose()}
}
"""


_WINDOWS = _WINDOWS_SETUP + WINDOWS_TEXT_CUE + _WINDOWS_UI
_WIN32_COMMAND_LIMIT = 32767  # UTF-16 code units including the terminating NUL.


def _unindent_windows_commands(source):
    # These are static shell statements. Leave new quoting forms verbatim.
    # The independent C# here-string is never passed through this helper.
    lines = source.splitlines(keepends=True)
    if any('`' in line or "@'" in line or '@"' in line
           or (line.count('"') not in (0, 2) or (line.count('"') and "'" in line))
           or line.count("'") % 2 for line in lines):
        return source
    return ''.join(line.lstrip(' \t') for line in lines)


def _windows_review_command(command):
    language = "$colviaLanguage = '" + ui_language() + "'\n"
    source = (language + _unindent_windows_commands(_WINDOWS_SETUP) + WINDOWS_TEXT_CUE +
              _unindent_windows_commands(_WINDOWS_UI))
    encoded = base64.b64encode(source.encode('utf-16-le')).decode('ascii')
    launch = [*command[:-1], encoded]
    units = len(subprocess.list2cmdline(launch).encode('utf-16-le')) // 2 + 1
    require(units <= _WIN32_COMMAND_LIMIT, WINDOW_ERROR)
    return launch

def _mac_review_script():
    return icon_prelude() + EDIT_MENU_PRELUDE + 'var colviaLanguage = ' + json.dumps(ui_language()) + ';\n' + _MAC


def _launch():
    if sys.platform == 'darwin':
        return ['/usr/bin/osascript','-l','JavaScript','-e',_mac_review_script()], {'PATH':'/usr/bin:/bin'}
    from .pseudonym_owner_selection import _command

    command, _, env = _command('{}')
    return _windows_review_command(command), env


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
                        and reply['action'] in {'cancel', *(action for action,_ in frame['actions'])}
                        and type(reply['values']) is list and type(reply['selected']) is list
                        and (reply['action'] in ('cancel','discard') or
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
