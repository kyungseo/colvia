"""A single owner-only native review window, over private anonymous pipes."""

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
var ignoredClick=null;
var readyHint, previewScroll, previewButton, scrollVerified, observation, selectionCount, scrollHint, previewState, previousScroll;
var activeFrame, activeScroll, userSize, renderedSize, layingOut=false, resizePending=false;
function checkEnd() {
    if (!previewButton || !previewScroll || scrollVerified) return;
    var document=previewScroll.documentView, area=previewScroll.documentVisibleRect;
    if (!(area.size.height>0 && area.size.width>0 && document.bounds.size.height>0)) return;
    scrollVerified = document.isFlipped ? area.origin.y + area.size.height >= document.bounds.size.height - 4 :
                                          area.origin.y <= 4;
    if (scrollVerified) unlockPreview();
}
function unlockPreview() {
    scrollVerified=true;
    previewButton.enabled=true;
    previewButton.bezelColor=$.NSColor.controlAccentColor;
    previewButton.accessibilityHelp=readyHint;
    if (scrollHint) {
        if (readyHint) scrollHint.stringValue=readyHint;
        else scrollHint.hidden=true;
    }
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
    if (reply) return false;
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
            // A second mouse-up can land on a newly rendered confirmation.
            // AppKit can keep that event current during a later accessibility action.
            if (action==='accept' && activeFrame.cards) {
                var event=app.currentEvent;
                if (!event.isNil() && Number(event.type)===2 && event.windowNumber===window.windowNumber &&
                    Number(event.clickCount)>1 && (!ignoredClick || !event.isEqual(ignoredClick))) {
                    ignoredClick=event;
                    return;
                }
            }
            if (previewState) {
                previousScroll={key:previewState.key, depth:previewState.top-previewState.scroll.contentView.bounds.origin.y};
            }
            reply = {action:action,
                     values:fields.map(function(field) {
                         var editor=field.currentEditor;
                         return ObjC.unwrap(editor.isNil() ? field.stringValue : editor.string);
                     }),
                     selected:boxes.map(function(b) {return Number(b.state) === 1;})};
            try {
                if (action==='accept' && activeFrame.cards) {
                    var busy=text('처리 중…','Processing…');
                    controls.forEach(function(button) {button.enabled=false;});
                    sender.title=busy;
                    sender.accessibilityHelp=busy;
                    if (scrollHint) scrollHint.stringValue=busy;
                    window.contentView.displayIfNeeded;
                }
            } finally {
                app.stopModal;
            }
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
        'windowShouldClose:': {types:['bool',['id']], implementation:closeReview},
        'windowDidResize:': {types:['void',['id']], implementation:resizeReview},
        'windowDidEndLiveResize:': {types:['void',['id']], implementation:resizeReview},
        'resumeResize:': {types:['void',['id']], implementation:function() {
            resizePending=false;
            resizeReview();
        }}
    }
});
var controller = $.ColviaReviewActions.alloc.init;
ObjC.registerSubclass({
    name:'ColviaReviewForm',
    superclass:'NSView',
    methods:{'isFlipped':{types:['bool',[]],implementation:function() {return true;}}}
});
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
function actionWidth(control, limit) {
    return Math.min(limit,Math.max(82,Math.ceil(control.fittingSize.width)+12));
}
function placeButtons(view, width, frame) {
    controls=buttons.map(function(action,index) {return closeButton(view,action[1],index);});
    function action(control) { return buttons[Number(control.tag)][0]; }
    var shown=controls.filter(function(control) {
        return !frame.editor || frame.editor.footer.indexOf(action(control))>=0;
    });
    var automatic=shown.some(function(b) {return action(b)==='locations';});
    var priorities=automatic ? ['next','locations'] :
        ['accept','next','open','save','apply','recheck','back','find','add','names','changes','reset','close'];
    var primary;
    for (var index=0; index<priorities.length && !primary; index++)
        primary=shown.find(function(control) {return action(control)===priorities[index];});
    var dismiss=shown.find(function(control) {return ['cancel','discard'].indexOf(action(control))>=0;});
    if (primary) {
        if (!frame.requireEnd || ['next','accept'].indexOf(action(primary))<0)
            primary.bezelColor=$.NSColor.controlAccentColor;
        primary.font=$.NSFont.systemFontOfSizeWeight(13,0.23);
    }
    var primaryLeft=primary && automatic && action(primary)==='locations';
    var right=[dismiss,primaryLeft ? undefined : primary].filter(Boolean);
    var left=shown.filter(function(control) {return right.indexOf(control)<0;});
    var edge=width-24, rightX=edge, rightY=14;
    right.slice().reverse().forEach(function(control) {
        var size=actionWidth(control,width-48);
        if (rightX-size<24) { rightY+=36; rightX=edge; }
        control.frame=$.NSMakeRect(rightX-size,rightY,size,30);
        rightX-=size+8;
    });
    var x=24, y=14;
    left.forEach(function(control) {
        var size=actionWidth(control,width-48);
        // If the lower row is crowded, spend the next row on editing, not the body.
        if (x+size>(y===rightY ? rightX : y<rightY ? 24 : edge)) {
            y=Math.max(y+36,rightY+36); x=24;
        }
        control.frame=$.NSMakeRect(x,y,size,30);
        x+=size+8;
    });
    shown.sort(function(a,b) {
        return b.frame.origin.y-a.frame.origin.y || a.frame.origin.x-b.frame.origin.x;
    });
    return {order:shown,top:Math.max(y,rightY)+30};
}
function showCount() {
    if (!selectionCount) return;
    var selected=boxes.filter(function(box) {return box.enabled && Number(box.state)===1;}).length;
    selectionCount.stringValue=text(
        '이 화면의 '+boxes.length+'곳 중 '+selected+'곳 선택 · 반영 전',
        selected+' of '+boxes.length+' selected · Not applied yet');
}
function formLabel(view,value,x,top,width,size,weight,color) {
    var field=label(view,value,x,top,width,size,weight,color);
    field.setFrameOrigin($.NSMakePoint(x,top));
    return field.frame.size.height;
}
function formButton(view,button,x,top,width,description) {
    var ideal=Math.max(80,Math.ceil(button.fittingSize.width)+14);
    button.frame=$.NSMakeRect(x,top,Math.min(width,ideal),32);
    if (description) button.accessibilityLabel=description;
    view.addSubview(button);
    focusOrder.push(button);
}
function inputField(view,item,x,top,width,errorMessage,adjacent) {
    var buttonWidth=adjacent ? actionWidth(adjacent,width) : 0;
    var fieldWidth=adjacent ? width-buttonWidth-8 : width;
    top+=formLabel(view,item[0],x,top,width,13,0.23,$.NSColor.labelColor)+6;
    var field=$.NSTextField.alloc.initWithFrame($.NSMakeRect(x,top,fieldWidth,28));
    field.stringValue=item[1]; field.placeholderString=item[2] || '';
    field.accessibilityLabel=item[0];
    field.delegate=controller;
    view.addSubview(field);
    fields.push(field);
    focusOrder.push(field);
    if (adjacent) formButton(view,adjacent,x+fieldWidth+8,top-2,buttonWidth);
    top+=28;
    if (errorMessage) {
        field.accessibilityHelp=errorMessage;
        top+=5+formLabel(view,errorMessage,x,top+5,width,13,0,$.NSColor.systemRedColor);
    }
    return top;
}
function editorBox(view,x,top,width,height) {
    var box=$.NSBox.alloc.initWithFrame($.NSMakeRect(x,top,width,height));
    box.boxType=4; box.titlePosition=0; box.fillColor=$.NSColor.textBackgroundColor;
    box.borderColor=$.NSColor.separatorColor; box.borderWidth=1; box.cornerRadius=9;
    box.contentViewMargins=$.NSMakeSize(0,0);
    view.addSubview(box);
    return box;
}
function editorPanel(view,heading,rows,x,top,width) {
    var font=$.NSFont.systemFontOfSize(13);
    top+=formLabel(view,heading,x,top,width,14,0.28,$.NSColor.labelColor)+8;
    var items=rows.map(function(row) {
        var which=buttons.findIndex(function(action) {return !!row[1] && action[0]===row[1];});
        var button=which>=0 ? controls[which] : undefined;
        var actionWidth=button ? Math.min(Math.floor(width*0.45),Math.max(40,Math.ceil(button.fittingSize.width)+14)) : 0;
        var labelWidth=width-24-(button ? actionWidth+8 : 0);
        return {row:row,button:button,actionWidth:actionWidth,labelWidth:labelWidth,
                height:Math.max(button ? 40 : 32,textHeight(row[0],labelWidth,font)+12)};
    });
    var height=items.reduce(function(total,item) {return total+item.height;},16)+Math.max(0,items.length-1)*8;
    editorBox(view,x,top,width,height);
    var y=top+8;
    items.forEach(function(item) {
        formLabel(view,item.row[0],x+12,y+6,item.labelWidth,13,0,
                  item.button ? $.NSColor.labelColor : $.NSColor.secondaryLabelColor);
        if (item.button) {
            formButton(view,item.button,x+width-12-item.actionWidth,y+(item.height-32)/2,
                       item.actionWidth,item.row[3]);
        }
        y+=item.height+8;
    });
    return top+height;
}
function renderEditor(view,frame,width,height,footer,errorField) {
    var bottom=footer.top+14, available=height-bottom-24, bodyWidth=width-40;
    var scroll=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(20,bottom,bodyWidth,available));
    scroll.drawsBackground=false;
    scroll.hasVerticalScroller=true;
    scroll.scrollerStyle=0;
    scroll.autohidesScrollers=false;
    var visibleWidth=bodyWidth-$.NSScroller.scrollerWidthForControlSizeScrollerStyle(0,0);
    var usable=visibleWidth-8;
    var body=$.ColviaReviewForm.alloc.initWithFrame($.NSMakeRect(0,0,visibleWidth,available));
    body.setBoundsOrigin($.NSMakePoint(-4,0));
    var top=formLabel(body,frame.heading,0,0,usable,23,0.3,$.NSColor.labelColor)+8;
    if (errorField===-1 && frame.hint)
        top+=formLabel(body,frame.hint,0,top,usable,13,0,$.NSColor.secondaryLabelColor)+12;
    var editor=frame.editor;
    var inline=buttons.findIndex(function(button) {return button[0]===editor.inline;});
    var button=controls[inline], columns=usable>=660, gap=12;
    if (editor.kind==='names') {
        var groupWidth=columns ? Math.floor((usable-gap)*0.46) : usable;
        var fieldWidth=groupWidth-24, inset=12;
        var panelTop=top;
        var inputGroup=editorBox(body,0,top,groupWidth,1);
        top+=inset;
        frame.inputs.forEach(function(item,index) {
            top=inputField(body,item,inset,top,fieldWidth,index===errorField ? frame.hint : '')+10;
        });
        var pane=editor.panels[0];
        var names=pane[1].filter(function(row) {return row[1]!=='suggest-name';});
        var suggestion=pane[1].find(function(row) {return row[1]==='suggest-name';});
        var suggestionIndex=buttons.findIndex(function(action) {return action[0]==='suggest-name';});
        if (suggestion && suggestionIndex>=0) {
            var use=controls[suggestionIndex];
            var useWidth=Math.min(Math.floor(fieldWidth*0.52),Math.ceil(use.fittingSize.width)+14);
            var attributes=$.NSDictionary.dictionaryWithObjectForKey($.NSFont.systemFontOfSize(13),$.NSFontAttributeName);
            var natural=Math.ceil($(suggestion[0]).sizeWithAttributes(attributes).width)+4;
            var messageWidth=Math.min(natural,fieldWidth-useWidth-8);
            var messageHeight=formLabel(body,suggestion[0],inset,top+6,messageWidth,13,0,$.NSColor.secondaryLabelColor);
            formButton(body,use,inset+messageWidth+8,top,useWidth,suggestion[3]);
            top+=Math.max(32,messageHeight+12)+10;
        }
        formButton(body,button,inset,top,fieldWidth);
        button.setFrameOrigin($.NSMakePoint(inset+fieldWidth-button.frame.size.width,top));
        top+=32+inset;
        inputGroup.frame=$.NSMakeRect(0,panelTop,groupWidth,top-panelTop);
        if (!names.length) names=[[text('등록한 이름이 없어요.','No names have been added.'),'','','']];
        var list=editorPanel(body,pane[0],names,columns ? groupWidth+gap : 0,
                             columns ? panelTop : top+12,columns ? usable-groupWidth-gap : usable);
        top=Math.max(top,list);
    } else {
        var inlineSearch=usable>=actionWidth(button,usable)+328;
        top=inputField(body,frame.inputs[0],0,top,usable,errorField===0 ? frame.hint : '',
                       inlineSearch ? button : undefined)+12;
        if (!inlineSearch) {
            formButton(body,button,0,top,usable);
            top+=44;
        }
        var column=columns ? (usable-gap)/2 : usable, firstTop=top;
        editor.panels.forEach(function(item,index) {
            var end=editorPanel(body,item[0],item[1],columns ? index*(column+gap) : 0,
                                columns ? firstTop : top,column);
            top=columns ? Math.max(top,end) : end+12;
        });
    }
    // Determine the initial height from the layout. After a manual resize the
    // viewport keeps the chosen height while the body remains scrollable.
    var fit=top+4+bottom+24;
    if (!userSize && fit<height) {
        height=Math.max(Math.min(height,345),fit);
        available=height-bottom-24;
        window.setContentSize($.NSMakeSize(width,height));
        scroll.setFrameSize($.NSMakeSize(bodyWidth,available));
    }
    body.frame=$.NSMakeRect(0,0,visibleWidth,Math.max(available,top+4));
    scroll.documentView=body;
    activeScroll=scroll;
    scroll.contentView.scrollToPoint($.NSMakePoint(0,0));
    scroll.reflectScrolledClipView(scroll.contentView);
    view.addSubview(scroll);
    if (fields[errorField])
        body.scrollRectToVisible(fields[errorField].frame);
    var divider=$.NSBox.alloc.initWithFrame($.NSMakeRect(0,footer.top+7,width,1));
    divider.boxType=2;
    view.addSubview(divider);
}
function cardIntro(frame) {
    return [frame.heading,frame.hint,frame.progress].filter(Boolean).join('\n');
}
function cardIntroHeight(frame,width) {
    return textHeight(cardIntro(frame),width-28,$.NSFont.systemFontOfSize(14))+16;
}
function cardsView(frame,width,available,compact,tail) {
    var font=$.NSFont.systemFontOfSize(14), inset=13, firstChange=null;
    var cards=frame.cards;
    var intro=cardIntro(frame);
    var lead=compact ? cardIntroHeight(frame,width) : 0;
    var sizes=cards.map(function(card) {return textHeight(card[1],width-4*inset,font)+55;});
    var note=tail ? textHeight(tail,width-2*inset,$.NSFont.systemFontOfSize(12))+16 : 0;
    var total=Math.max(available,lead+sizes.reduce(function(a,b) {return a+b;},12)+note);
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
    if (tail) label(content,tail,inset,y-6,width-2*inset,12,0,$.NSColor.secondaryLabelColor);
    return {view:content,firstChange:firstChange};
}
function resizeReview() {
    if (!window || layingOut || window.inLiveResize || !activeFrame || reply) return;
    var size=window.contentView.bounds.size;
    if (renderedSize && size.width===renderedSize.width && size.height===renderedSize.height) return;
    userSize=size;
    var editors=fields.map(function(field) {return field.currentEditor;});
    if (editors.some(function(editor) {return !editor.isNil() && editor.hasMarkedText;})) {
        // Wait for the field editor to release marked text before replacing the controls.
        if (!resizePending) {
            resizePending=true;
            controller.performSelectorWithObjectAfterDelayInModes('resumeResize:',null,0.08,
                $([$.NSDefaultRunLoopMode,$.NSModalPanelRunLoopMode]));
        }
        return;
    }
    var frame=activeFrame, first=window.firstResponder;
    var fieldIndex=editors.findIndex(function(editor) {return !editor.isNil() && editor.isEqual(first);});
    var buttonIndex=controls.findIndex(function(control) {return control.isEqual(first);});
    var selection=fieldIndex>=0 ? editors[fieldIndex].selectedRange : undefined;
    var offset=activeScroll ? activeScroll.contentView.bounds.origin : undefined;
    var verified=scrollVerified;
    if (previewState && offset)
        previousScroll={key:previewState.key,depth:previewState.top-offset.y,resizing:true};
    frame=Object.assign({},frame,{
        inputs:frame.inputs.map(function(item,index) {
            return [item[0],ObjC.unwrap(editors[index].isNil() ? fields[index].stringValue : editors[index].string),item[2]];
        }),
        rows:frame.rows.map(function(row,index) {
            return [row[0],boxes[index] ? Number(boxes[index].state)===1 : row[1],row[2]];
        })
    });
    render(frame);
    if (verified && previewButton) unlockPreview();
    if (offset && activeScroll && !previewState) {
        var clip=activeScroll.contentView;
        clip.scrollToPoint(clip.constrainScrollPoint(offset));
        activeScroll.reflectScrolledClipView(clip);
        checkEnd();
    }
    var preferred=fieldIndex>=0 ? fields[fieldIndex] : buttonIndex>=0 ? controls[buttonIndex] : window.initialFirstResponder;
    if (preferred && preferred.canBecomeKeyView) window.makeFirstResponder(preferred);
    if (selection && fields[fieldIndex] && !fields[fieldIndex].currentEditor.isNil())
        fields[fieldIndex].currentEditor.selectedRange=selection;
}
function render(frame) {
    layingOut=true;
    activeFrame=frame;
    activeScroll=undefined;
    try {
        var view=renderFrame(frame);
        renderedSize=view.bounds.size;
        return view;
    } finally {
        layingOut=false;
    }
}
function renderFrame(frame) {
    var screen=$.NSScreen.mainScreen.visibleFrame.size;
    var width=userSize ? userSize.width : Math.min(frame.editor ? 930 : 850,screen.width-32);
    var screenHeight=Math.min(665,screen.height-48);
    var maxHeight=userSize ? userSize.height : screenHeight;
    var contentWidth=width-48;
    var view=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,width,maxHeight));
    if (observation) $.NSNotificationCenter.defaultCenter.removeObserverNameObject(
        controller,$.NSViewBoundsDidChangeNotification,observation);
    fields=[]; boxes=[]; controls=[]; focusOrder=[]; buttons=frame.actions.slice();
    previewScroll=null; previewButton=null; scrollVerified=false; observation=null; selectionCount=null;
    previewState=null; scrollHint=null;
    readyHint=frame.readyHint || '';
    var footer=placeButtons(view,width,frame);
    var finalCard=frame.cards && footer.order.some(function(button) {return buttons[button.tag][0]==='accept';});
    var documentNote=frame.cards && (!finalCard || width<540 || maxHeight<490) ? frame.below : '';
    if (frame.cards && frame.below && !documentNote) {
        footer.top+=label(view,frame.below,24,footer.top+8+
            textHeight(frame.below,contentWidth,$.NSFont.systemFontOfSize(12)),contentWidth,12,0,
            $.NSColor.secondaryLabelColor).frame.size.height+8;
    }
    if ((frame.requireEnd && frame.scrollHint) || readyHint) {
        var hintWidth=readyHint ? contentWidth : Math.min(485,contentWidth);
        var message=frame.requireEnd ? frame.scrollHint : readyHint;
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
    var height=Math.min(maxHeight,Math.max(frame.cards ? 420 : 224,header+footer.top+(showSelection ? 39 : 12)+Math.max(frame.cards ? 148 : 75,bodyHeight)));
    if (frame.editor || userSize) height=maxHeight;
    // Keep a usable scrolling area after the actual button rows and scroll guidance.
    var bodyMinimum=frame.cards ? Math.max(184,cardIntroHeight(frame,contentWidth-16)+100) :
        frame.editor ? 166 : 0;
    var minimumHeight=Math.min(screenHeight,Math.max(224,footer.top+bodyMinimum));
    height=Math.max(height,minimumHeight);
    var compact=(frame.requireEnd || frame.cards || (!frame.inputs.length && !frame.rows.length)) &&
        (height < header+footer.top+(frame.cards ? 168 : 112) ||
         (frame.cards && width<540 && bodyHeight>height));
    var rect=$.NSMakeRect(0,0,width,height);
    view.frame=rect;
    if (!window) {
        window=$.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer(rect,11,2,false);
        window.releasedWhenClosed=false;
        window.center;
        window.delegate=controller;
        window.autorecalculatesKeyViewLoop=false;
    }
    window.contentMinSize=$.NSMakeSize(Math.min(420,width),minimumHeight);
    window.setContentSize(rect.size);
    window.title=frame.heading || text('Colvia · 가명 사본','Colvia · Pseudonym copy');
    window.contentView=view;
    if (frame.editor) {
        var errorField=Number.isInteger(frame.errorField) && frame.errorField>=0 &&
            frame.errorField<frame.inputs.length ? frame.errorField : -1;
        renderEditor(view,frame,width,height,footer,errorField);
        focusOrder=focusOrder.concat(footer.order);
        bindFocus(fields[errorField]);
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
    scroll.hasVerticalScroller=true;
    scroll.drawsBackground=false;
    scroll.borderType=1;
    if (frame.cards) {
        // Keep the scrollbar visible by default when there is more copy below.
        scroll.scrollerStyle=0;
        scroll.verticalScroller=$.ColviaPreviewScroller.alloc.initWithFrame($.NSMakeRect(0,0,17,32));
        scroll.autohidesScrollers=true;
        var content=cardsView(frame,contentWidth-16,available,compact,documentNote);
        scroll.documentView=content.view;
        if (scrollHint && !readyHint) {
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
        var edited=frame.changedCards && frame.changedCards.some(Boolean);
        var preserved=previousScroll && previousScroll.key===key && (!edited || previousScroll.resizing);
        if (previousScroll) previousScroll.resizing=false;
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
        display.drawsBackground=false; display.textColor=$.NSColor.labelColor;
        display.textContainer.widthTracksTextView=true;
        display.autoresizingMask=2; display.textContainerInset=$.NSMakeSize(12,10);
        display.font=$.NSFont.systemFontOfSize(14);
        if (frame.privateResult) {
            display.richText=false; display.selectable=false;
            display.automaticLinkDetectionEnabled=false;
            display.continuousSpellCheckingEnabled=false;
            display.grammarCheckingEnabled=false;
            window.restorable=false;
        }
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
    if (!frame.cards && scrollHint) {
        var extra=scrollHint.frame.size.height+5, rect=scroll.frame;
        if (scroll.documentView.bounds.size.height<=scroll.contentView.bounds.size.height+extra) {
            scroll.frame=$.NSMakeRect(24,rect.origin.y-extra,contentWidth,rect.size.height+extra);
            scroll.contentView.scrollToPoint($.NSMakePoint(0,0));
            scroll.reflectScrolledClipView(scroll.contentView);
        }
    }
    view.addSubview(scroll);
    activeScroll=scroll;
    footer.order.forEach(function(control) {
        focusOrder.push(control);
        var action=buttons[control.tag][0];
        if (frame.requireEnd && (action==='next' || action==='accept')) {
            previewScroll=scroll; previewButton=control;
            control.enabled=false;
            control.accessibilityHelp=frame.scrollHint || '';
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
function bindFocus(preferred) {
    focusOrder.forEach(function(control,index) {
        control.nextKeyView=focusOrder[(index+1)%focusOrder.length];
    });
    window.initialFirstResponder=preferred || focusOrder.find(function(control) {return control.canBecomeKeyView;});
}
function run(args) {
    if (args.length) capture=args[0];
    var frame;
    while ((frame=nextRequest()) !== null) {
        if (frame.privateResult && capture !== null) throw Error('Private display only');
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
$form.Font=[Windows.Forms.SystemInformation]::MenuFont
$script:sized=$false
$form.add_ResizeBegin({$script:startSize=$form.Size})
$form.add_ResizeEnd({if ($script:startSize -ne $form.Size) {$script:sized=$true}})
$contrast=[Windows.Forms.SystemInformation]::HighContrast
$brand=[Drawing.SystemColors]::Highlight
$alert=[Drawing.SystemColors]::WindowText
$canvas=[Drawing.SystemColors]::Control
$outlineColor=[Drawing.SystemColors]::ControlDark
if (!$contrast) {
    $brand=[Drawing.Color]::FromArgb(17,99,94)
    $alert=[Drawing.Color]::FromArgb(161,36,20)
    $canvas=[Drawing.Color]::FromArgb(243,246,247)
    $outlineColor=[Drawing.Color]::FromArgb(194,205,209)
}
$bold=[Drawing.Font]::new($form.Font,[Drawing.FontStyle]::Bold)
$entryFont=[Drawing.Font]::new($form.Font.FontFamily,[single][Math]::Max(11.0,$form.Font.SizeInPoints))
$title=[Drawing.Font]::new($form.Font.FontFamily,17,[Drawing.FontStyle]::Bold)
$ink=[Drawing.SystemColors]::WindowText
$paper=[Drawing.SystemColors]::Window
$muted=[Drawing.SystemColors]::Control
$form.BackColor=$canvas; $form.ForeColor=$ink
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
    $sender.MinimumSize=[Drawing.Size]::new([Math]::Min(540,$w),[Math]::Min(376,$h))
    $sender.SetBounds($area.Left + [int](($area.Width-$w)/2),$area.Top + [int](($area.Height-$h)/2),$w,$h)
})
# Keep the user's size once adjusted. Size a fresh frame for its content.
function FitWindow($f) {
    if ($script:sized -or $form.WindowState -ne 'Normal') {return}
    $a=[Windows.Forms.Screen]::FromControl($form).WorkingArea
    $h=if ($f.editor) {
        if ($null -ne $f.errorField) {492} else {420}
    } elseif ($f.rows.Count) {
        [Math]::Min(616,240+32*[int]$f.rows.Count)
    } elseif ($f.body.Length -gt 420 -or $f.cards.Count -gt 1) {672}
    elseif ($f.cards.Count) {472} else {392}
    $scale=[Math]::Max(1.0,$form.Font.Height/16.0)
    $size=[Drawing.Size]::Subtract($form.Size,$form.ClientSize)
    $w=[Math]::Min($a.Width,[int](882*$scale)+$size.Width)
    $h=[Math]::Min($a.Height,[int]($h*$scale)+$size.Height)
    $form.SetBounds($a.Left+[int](($a.Width-$w)/2),$a.Top+[int](($a.Height-$h)/2),$w,$h)
}
# Measure each native button once per width. Wrapping is based on the available
# line, not on a nested FlowLayoutPanel's unconstrained preferred height.
function FitActions($bar) {
    $width=$form.ClientSize.Width
    if ($width -lt 100 -or $bar.Tag -eq "$width/$($form.Font.Height)") {return}
    $bar.Tag="$width/$($form.Font.Height)"
    $gap=8; $pad=23; $limit=$width-$pad
    $x=$pad; $y=10; $h=0; $end=0
    $bar.SuspendLayout()
    try {
        foreach ($c in $bar.Controls) {
            $size=$c.GetPreferredSize([Drawing.Size]::Empty)
            $c.Size=$size
            $h=[Math]::Max($h,$c.Height)
            if ($c.Name -eq 'end') {$end+=$c.Width+$gap}
        }
        foreach ($c in $bar.Controls) {
            if ($c.Name -eq 'end') {continue}
            if ($x -gt $pad -and $x+$c.Width -gt $limit) {$x=$pad; $y+=$h+$gap}
            $c.Location=[Drawing.Point]::new($x,$y)
            $x+=$c.Width+$gap
        }
        if ($x -gt $pad -and $x+$end-$gap -gt $limit) {$y+=$h+$gap}
        $x=$limit
        foreach ($c in $bar.Controls) {
            if ($c.Name -ne 'end') {continue}
            if ($x-$c.Width -lt $pad) {$x=$limit; $y+=$h+$gap}
            $x-=$c.Width
            $c.Location=[Drawing.Point]::new($x,$y)
            $x-=$gap
        }
        $bar.Height=$y+$h+14
    } finally { $bar.ResumeLayout($true) }
}
function FitFrame {
    if ($form.Controls.Count -ne 2 -or $form.WindowState -eq 'Minimized') {return}
    $view=$form.Controls[0]
    FitActions $form.Controls[1]
    $form.PerformLayout()
    # Leave space for every fixed row if the client area is too short.
    $min=$view.Padding.Vertical
    foreach ($c in $view.Controls) {
        $min+=$c.Margin.Vertical
        if ($c.AutoSize) {$min+=$c.Height} else {$min+=$c.MinimumSize.Height}
    }
    $view.AutoScrollMinSize=[Drawing.Size]::new(0,$min)
}
$form.add_ClientSizeChanged({FitFrame})
function Layout([int]$columns=1) {
    $g=[Windows.Forms.TableLayoutPanel]::new()
    $g.Dock='Fill'; $g.ColumnCount=$columns
    $g.Margin=[Windows.Forms.Padding]::new(0)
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
    $c.TabIndex=$i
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
    $c.Text=$text; $c.Tag=$id; $c.UseVisualStyleBackColor=$true; $c.AutoSize=$true; $c.UseMnemonic=$false
    $c.AccessibleName=if ($access) {$access} else {$text}
    $c.MinimumSize=[Drawing.Size]::new(84,34)
    $c.Padding=[Windows.Forms.Padding]::new(7,2,7,2)
    $c.Margin=[Windows.Forms.Padding]::new(4,3,4,3)
    if (!$contrast) {
        $c.FlatStyle='Flat'; $c.FlatAppearance.BorderColor=$outlineColor
        $c.BackColor=$paper; $c.ForeColor=$ink
        $c.FlatAppearance.MouseOverBackColor=$canvas
    }
    $c.add_Click({param($sender,$event)
        if ($script:answer) {return}
        if ($sender.Tag -in @('add','find') -and ('ColviaTextCue' -as [type])) {
            foreach ($field in $fields) { if ([ColviaTextCue]::HasComposition($field.Handle)) {return} }
        }
        $script:answer=$sender.Tag
    })
    $c
}
function Field($g,$item,$index) {
    $inputBox=[Windows.Forms.TextBox]::new()
    $inputBox.Text=$item[1]; $inputBox.AccessibleName=$item[0]
    $inputBox.Font=$entryFont
    $inputBox.Dock='Fill'; $inputBox.ShortcutsEnabled=$true
    $label=$item[0]
    if ($item[2] -and !(Set-ColviaPlaceholder $inputBox $item[2])) {$label+=' · '+$item[2]}
    $inputBox.add_KeyDown({param($sender,$event)
        if ($event.Control -and !$event.Shift -and !$event.Alt -and $event.KeyCode -eq 'A') {
            $sender.SelectAll(); $event.SuppressKeyPress=$true
        }
    })
    $caption=Label $label $bold
    $caption.Margin=[Windows.Forms.Padding]::new(0,7,0,0)
    $inputBox.Margin=[Windows.Forms.Padding]::new(2,1,2,7)
    $caption.Name="label$index"; $inputBox.Name="input$index"
    Row $g $caption
    Row $g $inputBox
    if ($null -ne $frame.errorField -and $index -eq $frame.errorField) {
        $caption.ForeColor=$alert
        $inputBox.AccessibleDescription=$frame.hint
        $issue=Label $frame.hint $bold
        $issue.ForeColor=$alert
        $issue.Margin=[Windows.Forms.Padding]::new(0,0,0,5)
        Row $g $issue
    }
    $inputBox
}
function Flow($direction) {
    $p=[Windows.Forms.FlowLayoutPanel]::new()
    $p.Dock='Fill'; $p.AutoSize=$true; $p.WrapContents=$true; $p.FlowDirection=$direction
    $p
}
function Card {
    $panel=Layout
    $panel.BackColor=$paper
    $panel.Padding=[Windows.Forms.Padding]::new(14,10,14,12)
    $panel.Margin=[Windows.Forms.Padding]::new(4,3,4,3)
    $panel
}
function Items($heading,$items) {
    $surface=Card
    if ($heading) {
        $cap=Label $heading $bold
        if (!$contrast) {$cap.ForeColor=$brand}
        Row $surface $cap
    }
    $list=Flow 'TopDown'
    $list.AutoSize=$false; $list.WrapContents=$false; $list.AutoScroll=$true
    $list.AccessibleName=$heading
    $list.add_SizeChanged({param($sender,$e)
        $w=[Math]::Max(80,$sender.ClientSize.Width-[Windows.Forms.SystemInformation]::VerticalScrollBarWidth-6)
        foreach ($item in $sender.Controls) {
            $item.MinimumSize=[Drawing.Size]::new(0,36)
            $item.MaximumSize=[Drawing.Size]::new($w,0)
            $item.MinimumSize=[Drawing.Size]::new($w,36)
        }
    })
    foreach ($row in $items) {
        $item=Layout 2
        $item.Dock='None'; $item.AutoSize=$true; $item.AutoSizeMode='GrowAndShrink'
        $item.MinimumSize=[Drawing.Size]::new(80,36)
        $item.ColumnStyles[0].Width=100
        $item.ColumnStyles[1].SizeType='AutoSize'
        $item.Margin=[Windows.Forms.Padding]::new(0,2,0,3)
        $item.Padding=[Windows.Forms.Padding]::new(6,5,6,5)
        $item.BackColor=$canvas
        $item.TabIndex=$list.Controls.Count
        if ($row[0]) {
            $copy=Label $row[0] $form.Font
            $copy.TextAlign='MiddleLeft'
            $item.Controls.Add($copy,0,0)
        }
        if ($row[1]) {
            $action=Button $row[1] $row[2] $row[3]
            $action.Anchor='Right'
            if ($row[2] -eq '×') {
                $action.MinimumSize=[Drawing.Size]::new(34,32)
                $action.Size=[Drawing.Size]::new(34,32)
                $action.AutoSize=$false
                $action.Padding=[Windows.Forms.Padding]::new(0)
            }
            $item.Controls.Add($action,1,0)
        }
        $list.Controls.Add($item)
    }
    Row $surface $list $true
    $surface.MinimumSize=[Drawing.Size]::new(0,132)
    $surface
}
function Document($frame) {
    $body=[Windows.Forms.RichTextBox]::new()
    $body.ReadOnly=$true; $body.DetectUrls=$false; $body.ShortcutsEnabled=$true
    if ($frame.privateResult) {
        $body.ShortcutsEnabled=$false
        $body.EnableAutoDragDrop=$false
        $body.ContextMenuStrip=[Windows.Forms.ContextMenuStrip]::new()
        $body.add_SelectionChanged({if ($this.SelectionLength) {$this.DeselectAll()}})
    }
    $body.Dock='Fill'; $body.BackColor=$paper; $body.ForeColor=$ink
    $body.ScrollBars='Vertical'; $body.BorderStyle='None'
    $body.Margin=[Windows.Forms.Padding]::new(12,10,12,10)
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
            if (!$contrast) {$body.SelectionColor=$brand}
            $body.AppendText($heading+[Environment]::NewLine)
            $body.SelectionFont=$form.Font; $body.SelectionBackColor=$paper
            $body.SelectionColor=$ink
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
    if (!$contrast) {
        $button.BackColor=$brand; $button.ForeColor=[Drawing.Color]::White
        $button.FlatAppearance.BorderSize=0
        $button.FlatAppearance.MouseOverBackColor=[Drawing.Color]::FromArgb(13,79,75)
    }
}
# When the list moves below the fields, use the full width for the pair
# and for the message. Keep the original controls, caret and tab order.
function FitNames($pane,$paired) {
    $pane.SuspendLayout()
    try {
        $pane.ColumnStyles[0].Width=if ($paired) {44} else {100}
        $pane.ColumnStyles[1].Width=if ($paired) {56} else {0}
        $row=0
        foreach ($control in $pane.Controls) {
            $span=1; $column=0; $position=$row
            if (!$paired) { $row++ }
            elseif ($control.Name -match '^(label|input)([01])$') {
                $column=[int]$Matches[2]
                $position=[int]($Matches[1] -eq 'input')
            } else {
                $position=2+$row; $row++; $span=2
            }
            if ($control.Name -eq 'input0') {
                $gap=if ($paired) {10} else {2}
                $control.Margin=[Windows.Forms.Padding]::new(2,1,$gap,7)
            }
            $pane.SetCellPosition($control,[Windows.Forms.TableLayoutPanelCellPosition]::new($column,$position))
            $pane.SetColumnSpan($control,$span)
        }
        $pane.Padding=if ($paired) {[Windows.Forms.Padding]::new(12,3,12,5)} else {[Windows.Forms.Padding]::new(14,10,14,12)}
    } finally { $pane.ResumeLayout($true) }
}
function FitEditor($panel) {
    if ($panel.Controls.Count -ne 2 -or $panel.ClientSize.Width -le 0) {return}
    # Base the breakpoint on the current native font, including larger text.
    $stacked=$panel.ClientSize.Width -lt 42*$panel.Font.Height
    if ($null -ne $panel.Tag -and $panel.Tag -eq $stacked) {return}
    $panel.Tag=$stacked
    $panel.SuspendLayout()
    try {
        $second=$panel.Controls[1]
        $names=$panel.Controls[0].Name -eq 'names'
        if ($names) { FitNames $panel.Controls[0] $stacked }
        if ($stacked) {
            $panel.ColumnStyles[1].SizeType='Absolute'; $panel.ColumnStyles[1].Width=0
            $share=if ($names) {68} else {55}
            $panel.RowStyles[0].Height=$share; $panel.RowStyles[1].Height=100-$share
            $panel.SetCellPosition($second,[Windows.Forms.TableLayoutPanelCellPosition]::new(0,1))
        } else {
            $panel.ColumnStyles[1].Width=100-$panel.ColumnStyles[0].Width
            $panel.ColumnStyles[1].SizeType='Percent'
            $panel.RowStyles[0].Height=100; $panel.RowStyles[1].Height=0
            $panel.SetCellPosition($second,[Windows.Forms.TableLayoutPanelCellPosition]::new(1,0))
        }
    } finally { $panel.ResumeLayout($true) }
}
function Editor($g,$frame) {
    $inputPane=Card
    $inputPane.AutoScroll=$true
    $inputPane.TabIndex=0
    $script:fields=@(for ($i=0;$i -lt $frame.inputs.Count;$i++) { Field $inputPane $frame.inputs[$i] $i })
    $inside=Layout 2
    $inside.AutoScroll=$true
    $inside.RowCount=2
    $null=$inside.RowStyles.Add([Windows.Forms.RowStyle]::new('Percent',100))
    $null=$inside.RowStyles.Add([Windows.Forms.RowStyle]::new('Percent',0))
    $act=$frame.actions | Where-Object { $_[0] -eq $frame.editor.inline } | Select-Object -First 1
    $inline=Button $act[0] $act[1]
    $form.AcceptButton=$inline
    if ($frame.editor.kind -eq 'names') {
        $inside.ColumnStyles[0].Width=49; $inside.ColumnStyles[1].Width=51
        $inputPane.Name='names'
        $inputPane.ColumnCount=2
        $null=$inputPane.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('Percent',0))
        $pane=$frame.editor.panels[0]
        $registered=[Collections.ArrayList]::new()
        foreach ($entry in $pane[1]) {
            if ($entry[1] -eq 'suggest-name') {
                $suggestion=Flow 'LeftToRight'
                $suggestion.Margin=[Windows.Forms.Padding]::new(0,0,0,0)
                $example=Label $entry[0] $form.Font
                $example.Dock='None'; $example.Anchor='Left'
                $example.Margin=[Windows.Forms.Padding]::new(0,7,4,0)
                $suggestion.Controls.Add($example)
                $offer=Button $entry[1] $entry[2] $entry[3]
                $offer.AccessibleDescription=$entry[0]
                $offer.Margin=[Windows.Forms.Padding]::new(0,0,0,2)
                if (!$contrast) { $offer.ForeColor=$brand; $offer.BackColor=$canvas }
                $suggestion.Controls.Add($offer)
                Row $inputPane $suggestion
            } else { $null=$registered.Add($entry) }
        }
        $inline.Anchor='Top,Right'; $inline.Margin=[Windows.Forms.Padding]::new(2,3,2,3)
        $inline.Font=$bold
        $inputPane.MinimumSize=[Drawing.Size]::new(0,170)
        Row $inputPane $inline
        $inside.Controls.Add($inputPane,0,0)
        if (!$registered.Count) {
            $empty=Review-Text '이름을 추가하면 여기에 표시됩니다.' 'Names you add will appear here.'
            $null=$registered.Add(@($empty,'','',''))
        }
        $other=Items $pane[0] $registered
        $other.TabIndex=1
        $inside.Controls.Add($other,1,0)
    } else {
        $inputPane.AutoScroll=$false; $inputPane.AutoSize=$true
        $inputPane.ColumnCount=2
        $null=$inputPane.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('AutoSize'))
        $inline.TabIndex=2; $inline.Anchor='Top'
        $inline.Margin=[Windows.Forms.Padding]::new(12,0,0,0)
        $inputPane.Controls.Add($inline,1,1)
        Row $g $inputPane
        for ($i=0;$i -lt 2;$i++) {
            $pane=$frame.editor.panels[$i]
            $other=Items $pane[0] $pane[1]
            $other.TabIndex=$i
            $inside.Controls.Add($other,$i,0)
        }
    }
    FitEditor $inside
    $inside.add_SizeChanged({param($sender,$e) FitEditor $sender})
    Row $g $inside $true
}
try {
    $previous=$null
    while ($null -ne ($frameJson=[Console]::ReadLine())) {
        $frame=ConvertFrom-Json -InputObject $frameJson
        $form.SuspendLayout()
        $form.AcceptButton=$null; $form.CancelButton=$null
        while ($form.Controls.Count) {$form.Controls[0].Dispose()}
        $form.Text=Review-Text 'Colvia · 가명 사본' 'Colvia · Pseudonym copy'
        FitWindow $frame
        $root=Layout
        $root.AutoScroll=$true
        $root.Padding=[Windows.Forms.Padding]::new(19,14,19,6)
        $head=Layout
        $head.AutoSize=$true
        $head.Margin=[Windows.Forms.Padding]::new(0,0,0,7)
        if ($frame.status) {
            $badge=Label $frame.status[1] $bold
            if (!$contrast) {$badge.ForeColor=$brand}
            Row $head $badge
        }
        Row $head (Label $frame.heading $title)
        if ($null -eq $frame.errorField -and $frame.hint) { Row $head (Label $frame.hint $form.Font) }
        if ($frame.progress) { Row $head (Label $frame.progress $bold) }
        Row $root $head
        $script:fields=@(); $boxes=@(); $body=$null
        if ($frame.editor) {
            Editor $root $frame
        } else {
            $script:fields=@(for ($i=0;$i -lt $frame.inputs.Count;$i++) {Field $root $frame.inputs[$i] $i})
            if ($frame.rows.Count) {
                $surface=Card
                $list=Flow 'TopDown'
                $list.AutoSize=$false; $list.WrapContents=$false; $list.AutoScroll=$true
                foreach ($row in $frame.rows) {
                    $check=[Windows.Forms.CheckBox]::new()
                    $check.Checked=$row[1]; $boxes+=$check
                    $control=if ($row[2]) {$check} else {[Windows.Forms.Label]::new()}
                    $control.Text=$row[0]; $control.AutoSize=$true; $control.UseMnemonic=$false
                    $control.Margin=[Windows.Forms.Padding]::new(4,5,4,5)
                    $control.MaximumSize=[Drawing.Size]::new([Math]::Max(100,$form.Width-120),0)
                    $list.Controls.Add($control)
                }
                $list.add_SizeChanged({param($s,$e)
                    $w=[Math]::Max(100,$s.ClientSize.Width-[Windows.Forms.SystemInformation]::VerticalScrollBarWidth-10)
                    foreach ($c in $s.Controls) {$c.MaximumSize=[Drawing.Size]::new($w,0)}
                })
                Row $surface $list $true
                $surface.MinimumSize=[Drawing.Size]::new(0,92)
                Row $root $surface $true
                if ($frame.selection) {
                    $countLabel=Label '' $form.Font
                    Row $root $countLabel
                    $choices=@($boxes | Where-Object {$_.Parent -eq $list})
                    $format=Review-Text '이 화면의 {0}곳 중 {1}곳 선택 · 반영 전' '{1} of {0} selected · Not applied yet'
                    $updateCount={
                        $n=@($choices | Where-Object {$_.Enabled -and $_.Checked}).Count
                        $countLabel.Text=$format -f $choices.Count,$n
                    }.GetNewClosure()
                    foreach ($box in $choices) {$box.add_CheckedChanged($updateCount)}
                    & $updateCount
                }
            } else {
                $body=Document $frame
                $last=[Math]::Max(0,$body.TextLength-1)
                if ($frame.requireEnd) {
                    # Let the final text line clear the lower RichEdit edge.
                    $body.AppendText([Environment]::NewLine)
                    $body.Select(0,0); $body.ScrollToCaret()
                }
                $doc=Card
                $doc.Padding=[Windows.Forms.Padding]::new(9,6,9,6)
                $doc.MinimumSize=[Drawing.Size]::new(0,(32+6*$body.Font.Height))
                Row $doc $body $true
                Row $root $doc $true
            }
        }
        $ids=@($frame.actions | ForEach-Object {$_[0]})
        $script:dismiss=if ('discard' -in $ids) {'discard'} else {'cancel'}
        $primary=@('accept','next','open','save','apply','find','add','close') | Where-Object {$_ -in $ids} | Select-Object -First 1
        $preview=$null; $scrollHint=$null
        $foot=[Windows.Forms.Panel]::new()
        $foot.Dock='Bottom'; $foot.TabIndex=1
        $foot.BackColor=$paper

        foreach ($action in $frame.actions) {
            if ($frame.editor -and $action[0] -notin $frame.editor.footer) {continue}
            $button=Button $action[0] $action[1]
            $button.AutoSize=$false
            $button.TabIndex=$foot.Controls.Count
            if ($action[0] -in @($primary,$dismiss)) {
                $button.Name='end'
                $button.TabIndex=if ($action[0] -eq $primary) {101} else {100}
            }
            $foot.Controls.Add($button)
            if ($action[0] -eq $dismiss) {$form.CancelButton=$button; $button.DialogResult='None'}
            if (!$frame.editor -and $fields.Count -and $action[0] -eq 'find') {$form.AcceptButton=$button}
            if ($action[0] -eq $primary) {
                if ($frame.requireEnd -and $action[0] -in @('next','accept')) {
                    $preview=$button; $preview.Enabled=$false
                    $preview.AccessibleDescription=$frame.scrollHint
                } else {Accent $button}
            }
        }
        if ($frame.below) {Row $root (Label $frame.below $form.Font)}
        if (($preview -and $frame.scrollHint) -or $frame.readyHint) {
            $message=if ($preview) {$frame.scrollHint} else {$frame.readyHint}
            $scrollHint=Label $message $form.Font
            $scrollHint.TextAlign='MiddleRight'
            Row $root $scrollHint
        }
        $form.Controls.Add($root)
        $form.Controls.Add($foot)
        FitActions $foot
        $script:answer=$null
        $form.ResumeLayout($true)
        if (!$form.Visible) {$form.Show()}
        FitFrame
        if ($fields.Count) {
            $focus=if ($null -eq $frame.errorField) {0} else {[int]$frame.errorField}
            $fields[$focus].Select()
            $fields[$focus].Parent.ScrollControlIntoView($fields[$focus])
            if ($null -ne $frame.errorField) {
                $fields[$focus].SelectAll()
            }
        } elseif ($preview -and !$frame.cards -and $body) {
            $body.Select()
        } elseif ($frame.cards -and $body) {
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
            if ($preview -and !$preview.Enabled -and $form.WindowState -ne 'Minimized' -and
                $body.IsHandleCreated -and $body.Visible -and $body.ClientSize.Width -gt 0 -and
                $body.ClientSize.Height -gt 0 -and $root.ClientSize.Height -gt 0) {
                $end=$body.GetPositionFromCharIndex($last)
                $bottom=$end.Y+$body.Font.Height
                if ($end.Y -ge 0 -and $bottom -le $body.ClientSize.Height) {
                    $top=$root.RectangleToClient($body.RectangleToScreen($body.ClientRectangle)).Top
                    $overflow=$top+$bottom-$root.ClientSize.Height
                    if ($overflow -gt 0 -and $root.VerticalScroll.Visible) {
                        $root.AutoScrollPosition=[Drawing.Point]::new(0,($overflow-$root.AutoScrollPosition.Y+4))
                    }
                }
                if ($end.Y -ge 0 -and $bottom -le $body.ClientSize.Height -and
                    $top+$end.Y -ge 0 -and $overflow -le 0) {
                    $preview.AccessibleDescription=[string]$frame.readyHint
                    $preview.Enabled=$true; Accent $preview
                    if ($scrollHint -and $frame.readyHint) {
                        $scrollHint.Text=$frame.readyHint
                        FitFrame
                    } elseif ($scrollHint) {$scrollHint.Visible=$false}
                }
            }
            Start-Sleep -Milliseconds 15
        }
        if ($frame.cards) {
            $previous=@($key,$body.GetCharIndexFromPosition([Drawing.Point]::new(1,1)))
        }
        $reply=@{action=$script:answer;values=@($fields | ForEach-Object {$_.Text});selected=@($boxes | ForEach-Object {$_.Checked})}
        [Console]::WriteLine((ConvertTo-Json -Compress -InputObject $reply))
        if ($script:answer -eq 'cancel') {break}
    }
} finally {
    $form.Dispose(); $bold.Dispose(); $title.Dispose(); $entryFont.Dispose()
    if ($icon) {$icon.Dispose()}
}
"""


_WINDOWS = _WINDOWS_SETUP + WINDOWS_TEXT_CUE + _WINDOWS_UI
_WIN32_COMMAND_LIMIT = 32767  # UTF-16 code units including the terminating NUL.


def _windows_review_command(command):
    # PowerShell receives exactly one static program via CreateProcess, never
    # shell-expanded arguments. Only JSON frames travel over the private pipe.
    language = ui_language()
    require(language in ('ko', 'en') and command[-2] == '-EncodedCommand', WINDOW_ERROR)
    source = "$colviaLanguage = '" + language + "'\n" + _WINDOWS
    launch = [*command[:-2], '-Command', source]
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


def _review_frame(frame):
    """Provide accessible guidance for scrolling through restoration locations too."""
    if frame.get('privateResult'):
        require(not any(frame.get(key) for key in ('editor','inputs','rows','cards','requireEnd'))
                and set(dict(frame['actions'])) <= {'prev','next','cancel'}, INTAKE_ERROR)
    if 'errorField' in frame:
        index = frame['errorField']
        require(type(index) is int and 0 <= index < len(frame['inputs'])
                and type(frame.get('hint')) is str and frame['hint'].strip(), INTAKE_ERROR)
    if frame.get('requireEnd'):
        # A blocked restoration can expose only dismissal. No alternative
        # primary may bypass a required end-of-document check.
        ids = [key for key, _ in frame['actions'] if key not in ('cancel', 'discard')]
        require(not frame.get('editor') and not frame.get('rows') and not frame.get('inputs')
                and (not ids or (sum(k in ('accept', 'next') for k in ids) == 1
                                 and set(ids) <= {'names', 'find', 'suggestions', 'auto', 'missing', 'changes',
                                                  'undo', 'prev', 'details', 'next', 'accept'})),
                INTAKE_ERROR)
    if (frame.get('requireEnd') and not frame.get('scrollHint')
            and any(action in ('next', 'accept') for action, _ in frame['actions'])):
        hint = ('아래로 스크롤해 마지막 위치까지 확인하세요.' if ui_language() == 'ko'
                else 'Scroll down to review the last location.')
        return dict(frame, scrollHint=hint)
    return frame


@contextmanager
def local_window():
    command, environment = _launch()
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=environment) as child:
            def decide(frame):
                frame = _review_frame(frame)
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
                        and type(reply['action']) is str
                        and reply['action'] in {'cancel', *(action for action,_ in frame['actions'])}
                        and type(reply['values']) is list and type(reply['selected']) is list
                        and (not frame.get('privateResult') or not (reply['values'] or reply['selected']))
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
