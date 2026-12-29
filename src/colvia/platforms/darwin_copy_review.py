"""Owner-local AppKit client. Source data is never interpolated into the script."""

MAC = r"""
function text(ko,en) { return colviaLanguage === 'ko' ? ko : en; }
var app=$.NSApplication.sharedApplication, win, frame, reply, body, scroll;
// A regular application participates in the Dock and application switcher.
app.setActivationPolicy(0);
var shown=false, running=false, layingOut=false;
var controls, controlWidths, heading, hint, status, query, searchLabel, toggle, sidebar, previousList;
var queryText='', collapsed=null, groupStart=0, placeStart=0, expanded=-1, listY=null;
var sidebarPages=new Map();
var recentFocus=null, recentMode='', recentY=0, readingY=null;
var historyReading=null;
var reviewed=null, renderedCopy=null, approvedReading=null, copyAnchors=Object.create(null);
var pendingSelection=null, menuChoice=-1, menuGesture=null, aux=null;
var reviewControls={}, reviewFooter={}, editSelection, nextSelection, overflow, copyMenuItems=[], hintScroll, hintHost, reviewLegend;
var selectionNotice, selectionNoticeHost, groupFirst, groupLast, groupPage;
var lastDecision=null, frameOpenedAt=0, sameReview=false, pickingFile=false;
var navigationIds=['previous','next','nextOpen','nextCheck','nextName','nextMatch','returnSearch'];
var input=$.NSFileHandle.fileHandleWithStandardInput;
var output=$.NSFileHandle.fileHandleWithStandardOutput;
var pending='', oldY=0;
function readFrame() {
    while (pending.indexOf('\n')<0) {
        var raw=input.availableData;
        if (!Number(raw.length)) return null;
        pending+=ObjC.unwrap($.NSString.alloc.initWithDataEncoding(raw,4));
    }
    var i=pending.indexOf('\n'), line=pending.slice(0,i);
    pending=pending.slice(i+1);
    return JSON.parse(line);
}
function answer(id, value) {
    if (reply || aux) return;
    var review=frame.mode==='review';
    var r=review || id==='skip' || id==='pickName' ? body.selectedRange : {location:0,length:0};
    if (isCopyPreview(frame.mode) && (id==='editAgain' || id==='reviewVisible'))
        r.location=readingOffset(body,scroll,frame.text);
    if (review) {
        recentFocus=[Number(r.location),Number(r.location)+Number(r.length)];
        oldY=scroll.contentView.bounds.origin.y;
        if (id==='undo' || id==='redo') historyReading={value:frame.text,anchor:documentAnchor()};
        if (['search','searchOriginal','names','nextName'].indexOf(id)>=0 &&
            !frame.actions.some(function(a) { return a[0]==='returnSearch'; })) readingY=oldY;
        if (!collapsed) listY=sidebar.contentView.bounds.origin.y;
        queryText=currentQuery();
    }
    if (frame.mode==='approved') {
        var code=/  ·  ([0-9a-f]{12})$/.exec(frame.title);
        approvedReading={value:frame.text,anchor:documentAnchor()};
        if (code) copyAnchors[code[1]]=approvedReading.anchor;
    }
    recentMode=frame.mode;
    recentY=scroll.contentView.bounds.origin.y;

    reply={action:id,start:Number(r.location),end:Number(r.location)+Number(r.length),all:false,text:value || ''};
    if (id==='options') pendingSelection=recentFocus;
    rememberDecision(id,frame.mode);
    if (running) app.stop(null);
}
function currentQuery() {
    var edit=query.currentEditor;
    return ObjC.unwrap(edit.isNil() ? query.stringValue : edit.string);
}
function repeatedClick(type, count) {
    return type>=1 && type<=4 && count>1;
}
function eventTime() {
    return Number($.NSProcessInfo.processInfo.systemUptime);
}
function currentGesture() {
    var e=app.currentEvent;
    if (e.isNil()) return {type:0,when:eventTime(),repeat:false,escape:false,window:0};
    var type=Number(e.type), pointer=type>=1 && type<=4, keyboard=type===10;
    return {type:type,when:pointer || keyboard ? Number(e.timestamp) : eventTime(),
        repeat:pointer ? repeatedClick(type,Number(e.clickCount)) : keyboard && Boolean(e.isARepeat),
        escape:keyboard && Number(e.keyCode)===53, window:pointer ? Number(e.windowNumber) : 0,
        keyWindow:keyboard ? Number(e.windowNumber) : 0,
        ansiZ:keyboard && Number(e.keyCode)===6,
        key:keyboard ? ObjC.unwrap(e.charactersIgnoringModifiers) : '',
        mods:keyboard ? Number(e.modifierFlags)&0x1e0000 : 0};
}
function documentHistoryShortcut(id, gesture, windowNumber) {
    // The menu has already routed Undo or Redo. An input source can
    // report a non-Latin character for the same physical Z key.
    return gesture.type===10 && !gesture.repeat &&
        (gesture.ansiZ || gesture.key && gesture.key.toLowerCase()==='z') &&
        (id==='undo' && gesture.mods===0x100000 || id==='redo' && gesture.mods===0x120000) &&
        gesture.keyWindow===windowNumber;
}
function permitsGesture(id, mode, gesture, windowNumber, documentShortcut) {
    if (gesture.window && windowNumber && gesture.window!==windowNumber) return false;
    var prior=lastDecision;
    // AppKit can deliver a discrete key stamped while the document was
    // repainting. Only the same shortcut from its original window can continue.
    if (mode==='review' && documentShortcut && prior && prior.mode===mode && prior.id===id &&
        prior.documentShortcut===windowNumber && gesture.when>prior.when) return true;
    var keyRepeat=gesture.type===10 && !gesture.repeat && mode==='review' && prior &&
        prior.mode===mode && gesture.when>=frameOpenedAt && gesture.when>prior.when &&
        (id===prior.id || id==='repeatSearch' && prior.id===currentSearch()) &&
        ['undo','redo','repeatSearch','search','searchOriginal'].indexOf(id)>=0;
    if (keyRepeat) return true;
    var continuing=gesture.type!==10 && prior && sameReview && mode==='review' && prior.mode===mode && prior.id===id &&
        navigationIds.indexOf(id)>=0 && gesture.when>prior.when;
    if (gesture.repeat && !continuing || prior && gesture.when<=prior.when) return false;
    if (gesture.when<frameOpenedAt && !continuing) return false;
    if (gesture.escape && (id==='cancel' || id==='back')) return true;
    return !prior || continuing || gesture.when-prior.when>=0.40;
}
function rememberDecision(id, mode) {
    var gesture=currentGesture(), windowNumber=Number(win.windowNumber);
    lastDecision={id:id,mode:mode,when:gesture.when,
        documentShortcut:mode==='review' && documentHistoryShortcut(id,gesture,windowNumber) &&
            win.isKeyWindow && body.isEqual(win.firstResponder) ? windowNumber : null};
}
function markedInput() {
    if (aux) return aux.frame.mode==='names' && aux.body.hasMarkedText;
    if (frame.mode==='paste') return body.hasMarkedText;
    var editor=frame.mode==='review' && query ? query.currentEditor : null;
    return editor && !editor.isNil() && editor.hasMarkedText;
}
function actionIndex(id) {
    return frame.actions.findIndex(function(a) {return a[0]===id;});
}
function canUseMain(id, windowNumber) {
    if (!running || reply || aux || pickingFile || markedInput()) return false;
    var gesture=currentGesture(), number=windowNumber || Number(win.windowNumber);
    var documentShortcut=frame.mode==='review' && documentHistoryShortcut(id,gesture,number) &&
        win.isKeyWindow && body.isEqual(win.firstResponder);
    return permitsGesture(id,frame.mode,gesture,number,documentShortcut);
}
function allowsBodySelection(event, windowNumber) {
    // A current mouse event can change the selection in an inactive window.
    // The result still goes through the separate gesture check for any action.
    return !markedInput() && !pickingFile && Number(event.type)===1 &&
        Number(event.windowNumber)===windowNumber && Number(event.timestamp)>=frameOpenedAt;
}
function choose(sender) {
    var i=Number(sender.tag);
    if (!controls[i] || !controls[i].isEqual(sender)) return;
    runAction(frame.actions[i][0],Number(win.windowNumber));
}
function chooseReviewFooter(sender) {
    var id=Number(sender.tag)===0 ? 'cancel' : 'approve';
    if (!reviewFooter[id] || !reviewFooter[id].isEqual(sender)) return;
    runAction(id,Number(win.windowNumber));
}
function chooseReviewTool(sender) {
    var id=reviewToolIds()[Number(sender.tag)];
    if (!id || !reviewControls[id].isEqual(sender) || !sender.enabled || sender.hidden) return;
    runAction(id,Number(win.windowNumber));
}
function canRunAction(id) {
    return actionIndex(id)>=0 && (id!=='options' || frame.mode==='review' && Number(body.selectedRange.length)>0);
}
function runAction(id, windowNumber) {
    if (!canUseMain(id,windowNumber) || !canRunAction(id)) return;
    var value='';
    if (id==='paste') value=ObjC.unwrap(body.string);
    if (id==='search' || id==='searchOriginal') {
        value=currentQuery();
        if (!value.trim() || value.length>256 || /[\r\n\u0000]/.test(value)) {
            clearSelection();
            updateSelection(text('찾을 표현을 한 줄에 256자 이내로 입력하세요.',
                                 'Enter up to 256 characters on a single line to search.'));
            win.makeFirstResponder(query);
            return;
        }
    }
    if (id==='skip' && !Number(body.selectedRange.length)) {
        status.stringValue=text('줄을 한 번 누르세요. 선택되지 않으면 그 줄의 글자를 드래그하세요.',
                                'Click a row. If it stays unselected, drag across the text in that row.');
        return;
    }
    if (id==='file' || id==='save') {
        pickingFile=true;
        try { value=pickFile(frame,status,id==='save'); }
        finally { pickingFile=false; }
        if (value===null) return;
    }
    if (id==='copyNow' && (frame.mode!=='clipboard' || ObjC.unwrap(body.string)!==frame.text)) return;
    if (id==='copyPath' && (frame.mode!=='location' || ObjC.unwrap(body.string)!==frame.text)) return;
    answer(id,value);
}
function pickFile(f, message, save) {
    var picker=save ? $.NSSavePanel.savePanel : $.NSOpenPanel.openPanel;
    if (save) {
        var name=f.saveName || (f.mode==='restored' ? 'colvia-reply.md' : 'colvia-copy.txt');
        if (f.saveName && (typeof name!=='string' || !/^colvia-(copy-[0-9a-f]{6}\.(txt|md)|reply-[0-9a-f]{6}\.md)$/.test(name)))
            throw Error('filename');
        picker.allowedFileTypes=$(/^colvia-copy-.*\.md$/.test(name) ? ['md','txt'] : ['txt','md']);
        picker.title=text('새 파일로 저장','Save as a new file');
        picker.nameFieldStringValue=name;
    } else {
        picker.allowedFileTypes=$(['txt','md']);
        picker.allowsMultipleSelection=false;
    }
    if (Number(picker.runModal)!==1) return null;
    var value=ObjC.unwrap(picker.URL.path);
    if (save && $.NSFileManager.defaultManager.fileExistsAtPath(value)) {
        message.stringValue=text('다른 파일 이름을 선택하세요.','Choose a new filename.');
        return null;
    }
    return value;
}
ObjC.registerSubclass({
    name:'ColviaLocalCopyRows',superclass:'NSView',
    methods:{'isFlipped':{types:['bool',[]],implementation:function(){return true;}}}
});
ObjC.registerSubclass({
    name:'ColviaLocalCopyActions',
    methods:{
        'action:': {types:['void',['id']],implementation:function(s) { choose(s); }},
        'auxAction:': {types:['void',['id']],implementation:function(s) { chooseAux(s); }},
        'selectionAction:': {types:['void',['id']],implementation:function(s) {
            if (frame.mode!=='review' || !s.enabled || s.hidden) return;
            if (editSelection.isEqual(s)) runAction('options',Number(win.windowNumber));
            if (nextSelection.isEqual(s)) runAction('nextMatch',Number(win.windowNumber));
        }},
        'reviewTool:': {types:['void',['id']],implementation:function(s) { chooseReviewTool(s); }},
        'reviewFooter:': {types:['void',['id']],implementation:function(s) { chooseReviewFooter(s); }},
        'reviewCommand:': {types:['void',['id']],implementation:function(s) { chooseReviewCommand(s); }},
        'showMore:': {types:['void',['id']],implementation:function(s) { showMore(s); }},
        'pickOption:': {types:['void',['id']],implementation:function(s) {
            var gesture=currentGesture();
            if (permitsGesture('choice','choices',gesture)) {
                menuChoice=Number(s.tag);
                menuGesture=gesture;
            }
        }},
        'navigate:': {types:['void',['id']],implementation:function(s) {
            if (canUseMain('sidebar',Number(win.windowNumber)) && s.superview.isEqual(sidebar.documentView))
                navigate(Number(s.tag));
        }},
        'groupPage:': {types:['void',['id']],implementation:function(s) {
            if (s.hidden || !s.enabled || !canUseMain('sidebar',Number(win.windowNumber))) return;
            if (groupFirst.isEqual(s)) navigate(-5);
            if (groupLast.isEqual(s)) navigate(-6);
        }},
        'toggleList:': {types:['void',['id']],implementation:function(s) {
            if (s.hidden || !toggle.isEqual(s) || !canUseMain('list',Number(win.windowNumber))) return;
            toggleReviewList();
        }},
        'textViewDidChangeSelection:': {types:['void',['id']],implementation:function(note) {
            if (running && !aux && frame.mode==='review') updateSelection();
        }},
        'textDidChange:': {types:['void',['id']],implementation:function(note) {
            if (running && aux && aux.frame.mode==='names' && note.object.isEqual(aux.body)) {
                aux.status.stringValue='';
                aux.body.accessibilityHelp=aux.frame.hint;
            }
        }},
        'controlTextDidChange:': {types:['void',['id']],implementation:function(note) {
            if (running && !aux && frame.mode==='review') clearSelection();
        }},
        'windowShouldClose:': {types:['bool',['id']],implementation:function(w) {
            if (aux) {
                if (w.isEqual(aux.panel || win) && canUseAux(aux,aux.exit)) answerAux(aux,aux.exit);
            } else if (w.isEqual(win)) runAction('cancel',Number(win.windowNumber));
            return false;
        }},
        'windowDidResize:': {types:['void',['id']],implementation:function() { resizeView(); }},
        'control:textView:doCommandBySelector:': {types:['bool',['id','id',':']],
            implementation:function(control,editor,command) {
                if (aux || ObjC.unwrap($.NSStringFromSelector(command)) !== 'insertNewline:' ||
                    editor.hasMarkedText) return false;
                runAction(currentSearch(),Number(win.windowNumber));
                return true;
            }},
        'controlTextDidBeginEditing:': {types:['void',['id']],implementation:function() {
            if (frame.mode==='review' && !aux) {
                var editor=query.currentEditor;
                if (!editor.isNil()) editor.allowsUndo=true;
            }
        }},
        'menuNeedsUpdate:': {types:['void',['id']],implementation:function() { updateCopyMenus(); }},
        'validateMenuItem:': {types:['bool',['id']],implementation:function(s) {
            var item=copyMenuItems[Number(s.tag)];
            return Boolean(item && item.native.isEqual(s) && canUseReviewCommand(item.id));
        }}
    }
});
ObjC.registerSubclass({
    name:'ColviaLocalCopyText',superclass:'NSTextView',
    methods:{
        'viewDidChangeEffectiveAppearance':{types:['void',[]],implementation:function(){
            ObjC.super(this).viewDidChangeEffectiveAppearance;
            if (body && this.isEqual(body) && frame && frame.mode==='review')
                styleReviewSelection(this,this.effectiveAppearance);
        }},
        // A click back in the review text can only select or offer choices.
        // It cannot apply those choices, reveal text or confirm a copy.
        'acceptsFirstMouse:':{types:['bool',['id']],implementation:function(event){
            if (running && Number(event.type)===1 &&
                (aux ? aux.frame.mode==='nameHits' && this.isEqual(aux.body) :
                       this.isEqual(body) && (frame.mode==='review' || isBatchList()))) return true;
            return ObjC.super(this).acceptsFirstMouse(event);
        }},
        // Let AppKit track the new selection before expanding a plain click.
        'mouseDown:':{types:['void',['id']],implementation:function(event){
            var point=null, plain=Number(event.clickCount)===1 && !(Number(event.modifierFlags)&0x1e0000);
            if (aux) {
                if (this.isEqual(body)) return; // Reading behind the results is allowed, editing waits.
                var results=aux.frame.mode==='nameHits' && this.isEqual(aux.body) ? aux : null;
                if (running && !reply && results) {
                    if (!allowsBodySelection(event,Number((results.panel || win).windowNumber))) return;
                    if (plain) point=startTextSelection(this,event);
                }
                ObjC.super(this).mouseDown(event);
                if (point && aux===results && !reply && !Number(this.selectedRange.length) &&
                    canUseAux(results,'pickName')) selectResultRow(results,point);
                return;
            }
            if (running && (frame.mode==='review' || isBatchList()) && this.isEqual(body)) {
                if (!allowsBodySelection(event,Number(win.windowNumber)) || reply) return;
                if (frame.mode==='review' && guideTag>=0) updateSelection();
                if (plain) point=startTextSelection(this,event);
            }
            ObjC.super(this).mouseDown(event);
            if (!running || reply || !this.isEqual(body)) return;
            if (point && !Number(this.selectedRange.length)) selectMarker(point);
            if (isBatchList() && Number(this.selectedRange.length) && !frame.status)
                status.stringValue='';
            if (point && frame.mode==='review' && Number(this.selectedRange.length) &&
                !(Number(event.modifierFlags)&0x1e0000)) runAction('options',Number(win.windowNumber));
        }},
        'rightMouseDown:':{types:['void',['id']],implementation:function(event){
            if (frame.mode!=='review' || !this.isEqual(body) ||
                !canUseMain('options',Number(win.windowNumber))) return;
            var point=this.convertPointFromView(event.locationInWindow,$());
            if (insideSelection(point) || selectMarker(point)) runAction('options',Number(win.windowNumber));
            else clearSelection();
        }},
        'copy:':{types:['void',['id']],implementation:function(){
            explainReviewCopy(this);
        }},
        'cut:':{types:['void',['id']],implementation:function(){}},
        'writeSelectionToPasteboard:types:':{types:['bool',['id','id']],implementation:function(){return false;}},
        'menuForEvent:':{types:['id',['id']],implementation:function(){return null;}}
    }
});
var controller=$.ColviaLocalCopyActions.alloc.init;
function label(view,value,size,bold) {
    var field=$.NSTextField.wrappingLabelWithString(value);
    field.font=bold ? $.NSFont.boldSystemFontOfSize(size) : $.NSFont.systemFontOfSize(size);
    field.textColor=bold ? $.NSColor.labelColor : $.NSColor.secondaryLabelColor;
    view.addSubview(field);
    return field;
}
function labelHeight(field,width) {
    field.preferredMaxLayoutWidth=width;
    return Math.ceil(field.fittingSize.height)+5;
}
function placeLabel(field,top,w,limit) {
    var h=Math.min(limit,labelHeight(field,w));
    field.frame=$.NSMakeRect(22,top-h,w,h);
    return top-h;
}
function clearSelection() {
    var r=body.selectedRange;
    body.selectedRange=$.NSMakeRange(Number(r.location),0);
    updateSelection();
}
var visiblePlaces=[], guideTag=-1;
function markSelectedPlace(left,right,guide) {
    visiblePlaces.forEach(function(item) {
        var chosen=right>left ? item.first===left && item.end===right : guide>=1000000 && item.tag===guide;
        if (item.chosen===chosen) return;
        item.chosen=chosen;
        var button=item.button;
        button.cell.backgroundColor=chosen ? $.NSColor.selectedTextBackgroundColor : $.NSColor.clearColor;
        button.needsDisplay=true;
        button.accessibilitySelected=chosen;
        button.accessibilityValueDescription=chosen ? text('선택됨','Selected') : '';
    });
}
function financeSelection(f, left, right) {
    var groups=f.groups || [];
    for (var i=0;i<groups.length;i++) {
        var place=groups[i][1].find(function(row) { return row[0]===left && row[1]===right; });
        if (!place) continue;
        if (place[2].indexOf('번호나 기술 표기, 주소로 대상을 알아볼 수 있는지 확인')>=0 ||
            place[2].indexOf('Check whether a number, technical term or address identifies someone')>=0)
            return text('번호·기술 표기·주소 일부 확인','Check number, technical term or address');
        var parts=place[2].split(' · ');
        if (parts.some(function(part) { return /^(문맥상 확인할 금액|Amount to check in context)(?: “|$)/.test(part); }))
            return text('금액','Amount');
        if (parts.some(function(part) { return /^(문맥상 확인할 비율|Percentage to check in context)(?: “|$)/.test(part); }))
            return text('비율','Percentage');
    }
}
function selectionCaption(f, left, right) {
    if (left===right)
        return text('바꿀 글을 드래그하거나 강조된 글을 클릭하세요.','Drag over text or click a highlight to change it.');
    var kind=(f.marks || []).find(function(m) {return m[0]===left && m[1]===right && m[2]!=='heading';});
    var names={
        amount:text('금액 · 원문 보임','Amount · Original visible'), ratio:text('비율 · 원문 보임','Percentage · Original visible'),
        business:text('업무 정보 · 원문 보임','Business details · Original visible'),
        alias:text('가명','Alias'), mask:text('가림','Mask'), kept:text('남긴 원문','Kept text'),
        disclosed:text('표시한 원문','Revealed text'), pending:text('원문이 보입니다. 공유해도 되는지 확인하세요','Original text visible. Check before sharing.'),
        excepted:text('일괄 처리에서 뺀 원문','Skipped in batch, still visible'), warning:text('주의','Warning'),
        uncertain:text('추가 검토','Needs another look'), conflict:text('같은 이름인지 확인','Compare names')
    };
    function line(at) {return (f.text.slice(0,at).match(/\r\n|[\r\n]/g) || []).length+1;}
    var first=line(left), last=line(right-1), span=first===last ? first : first+'–'+last;
    var finance=kind && (kind[2]==='business' || kind[2]==='excepted') ? null : financeSelection(f,left,right);
    if (finance) {
        var before=f.text.slice(0,left), start=Math.max(before.lastIndexOf('\n'),before.lastIndexOf('\r'))+1;
        var column=Array.from(before.slice(start)).length+1;
        return finance+' · '+text('본문 '+first+'행 '+column+'번째 문자에서 시작',
                                  'Line '+first+', character '+column);
    }
    var location=text('본문 '+span+'행 선택', first===last ? 'Line '+span+' selected' : 'Lines '+span+' selected');
    return kind && names[kind[2]] ? names[kind[2]]+' · '+location : location;
}
function explainReviewCopy(view) {
    if (!running || reply || aux || frame.mode!=='review' || !view.isEqual(body)) return;
    showSelectionNotice(text('검토 중에는 복사할 수 없습니다. 사본을 만든 뒤 복사하세요.',
                             'You can copy text after you create the local copy.'));
}
function setSelectionStatus(left, right, notice) {
    markSelectedPlace(left,right);
    editSelection.enabled=left<right && actionIndex('options')>=0;
    var summary=selectionCaption(frame,left,right);
    editSelection.accessibilityHelp=summary;
    var value=notice ? notice+' · '+summary : summary;
    showSelectionNotice(value);
}
function showSelectionNotice(value) {
    if (ObjC.unwrap(status.stringValue)===value) return;
    status.stringValue=value;
    if (selectionNotice) {
        fitSelectionNotice(selectionNotice.bounds.size.width);
        selectionNotice.contentView.scrollToPoint($.NSMakePoint(0,0));
        selectionNotice.reflectScrolledClipView(selectionNotice.contentView);
    }
}
function updateSelection(notice) {
    guideTag=-1;
    var r=body.selectedRange, left=Number(r.location);
    setSelectionStatus(left,left+Number(r.length),notice);
}
function insideSelection(point) {
    return selectionInsertion(point,body)!==null;
}
function selectionInsertion(point,view) {
    var r=view.selectedRange, first=Number(r.location), length=Number(r.length);
    if (!length) return null;
    var index=Number(view.characterIndexForInsertionAtPoint(point));
    return glyphHit(point,index,first,first+length,view) ? index : null;
}
function startTextSelection(view,event) {
    var point=view.convertPointFromView(event.locationInWindow,$());
    var index=selectionInsertion(point,view);
    // A hold on selected text starts an AppKit text move. Clear the old
    // range at the insertion point before AppKit tracks this gesture.
    if (index!==null) view.selectedRange=$.NSMakeRange(index,0);
    return point;
}
function glyphHit(point,i,first,end,view) {
    // Insertion points land on either side of a glyph. Check just the
    // adjacent glyphs, not the enclosing box of multiple wrapped lines.
    view=view || body;
    return (i>=first && i<end && containsGlyph(point,i,view)) ||
           (i>first && i<=end && containsGlyph(point,i-1,view));
}
function containsGlyph(point,i,view) {
    var manager=view.layoutManager, glyph=manager.glyphRangeForCharacterRangeActualCharacterRange($.NSMakeRange(i,1),null);
    var rect=manager.boundingRectForGlyphRangeInTextContainer(glyph,view.textContainer);
    var x=point.x-view.textContainerOrigin.x, y=point.y-view.textContainerOrigin.y;
    return x>=rect.origin.x && x<rect.origin.x+rect.size.width && y>=rect.origin.y && y<rect.origin.y+rect.size.height;
}
function isBatchList() {
    return frame.mode==='batch' && frame.actions.some(function(a){ return a[0]==='skip'; });
}
function batchRowRange(point) {
    var container=body.textContainer, origin=body.textContainerOrigin, manager=body.layoutManager;
    var x=point.x-origin.x, y=point.y-origin.y;
    if (x<0 || x>=container.containerSize.width || y<0) return null;
    manager.ensureLayoutForTextContainer(container);
    var glyph=Number(manager.glyphIndexForPointInTextContainer($.NSMakePoint(0,y),container));
    if (glyph>=Number(manager.numberOfGlyphs)) return null;
    var line=manager.lineFragmentRectForGlyphAtIndexEffectiveRange(glyph,null);
    if (y<line.origin.y || y>=line.origin.y+line.size.height) return null;
    var index=Number(manager.characterIndexForGlyphAtIndex(glyph));
    // The blank line between locations has its own layout fragment.
    var start=index ? frame.text.lastIndexOf('\n',index-1)+1 : 0;
    var end=frame.text.indexOf('\n',index);
    if (end<0) end=frame.text.length;
    return start<end ? $.NSMakeRange(start,end-start) : null;
}
function selectMarker(point) {
    if (isBatchList()) {
        var row=batchRowRange(point);
        if (!row) return false;
        body.selectedRange=row;
        return true;
    }
    // Only a deliberate click on a drawn mark can expand an empty caret.
    var i=Number(body.characterIndexForInsertionAtPoint(point));
    var choices=frame.marks;
    for (var k=0;k<choices.length;k++) {
        var m=choices[k];
        if (m[2]==='heading' || i<m[0] || i>m[1]) continue;
        if (!glyphHit(point, i, m[0], m[1])) continue;
        body.selectedRange=$.NSMakeRange(m[0], m[1]-m[0]);
        if (frame.mode==='review') updateSelection();
        return true;
    }
}
function activatePlace(index) {
    var row=frame.groups[expanded][1][index];
    var r=$.NSMakeRange(row[0],row[1]-row[0]);
    body.selectedRange=r;
    body.scrollRangeToVisible(r);
    win.makeFirstResponder(body);
    guideTag=row[0]===row[1] ? 1000000+index : -1;
    if (guideTag>=0) {
        markSelectedPlace(row[0],row[1],guideTag);
        editSelection.enabled=false;
        editSelection.accessibilityHelp=row[2];
        showSelectionNotice(row[2]);
        var end=frame.text.indexOf('\n',row[0]);
        if (end<0) end=frame.text.length;
        if (end>row[0]) body.showFindIndicatorForRange($.NSMakeRange(row[0],end-row[0]));
    } else updateSelection();
}
function navigate(tag) {
    if (aux) return;
    var groupPageChanged=tag===-1 || tag===-2 || tag===-5 || tag===-6, saved;
    if (groupPageChanged) {
        var last=Math.max(0,Math.floor((frame.groups.length-1)/30)*30), next;
        if (tag===-1) next=Math.max(0,groupStart-30);
        else if (tag===-2) next=Math.min(last,groupStart+30);
        else next=tag===-5 ? 0 : last;
        if (next===groupStart) return;
        sidebarPages.set(groupStart,{expanded:expanded,placeStart:placeStart,y:sidebar.contentView.bounds.origin.y});
        groupStart=next;
        saved=sidebarPages.get(groupStart);
        expanded=saved ? saved.expanded : -1;
        placeStart=saved ? saved.placeStart : 0;
    } else if (tag===-3) placeStart-=30;
    else if (tag===-4) placeStart+=30;
    else if (tag>=1000000) { activatePlace(tag-1000000); return; }
    else {
        expanded=expanded===tag ? -1 : tag;
        placeStart=0;
    }
    var y=scroll.contentView.bounds.origin.y;
    clearSelection();
    scroll.contentView.scrollToPoint($.NSMakePoint(0,y));
    scroll.reflectScrolledClipView(scroll.contentView);
    populate(saved ? saved.y : tag>=0 ? sidebar.contentView.bounds.origin.y : null);
}
function populate(startY) {
    visiblePlaces=[];
    var rows=frame.groups || [];
    var w=sidebar.contentSize.width-14, at=6, scrollTo=startY===null ? 0 : startY;
    var list=$.ColviaLocalCopyRows.alloc.initWithFrame($.NSMakeRect(0,0,w,1));
    function row(title,tag,indent,caption) {
        var b=$.NSButton.buttonWithTitleTargetAction(title,controller,'navigate:');
        b.bordered=false;
        b.alignment=0;
        b.font=indent ? $.NSFont.systemFontOfSize(12) : $.NSFont.boldSystemFontOfSize(13);
        b.tag=tag;
        b.cell.usesSingleLineMode=false;
        b.cell.wraps=true;
        b.cell.truncatesLastVisibleLine=true;
        b.accessibilityLabel=caption || title;
        var x=indent ? 20 : 8, h=indent ? 54 : 36;
        b.frame=$.NSMakeRect(x,at,w-x,h);
        list.addSubview(b);
        if (indent) {
            var place=rows[expanded][1][tag-1000000];
            visiblePlaces.push({first:place[0],end:place[1],tag:tag,button:b});
        }
        at+=h+4;
    }
    if (groupStart>=rows.length) groupStart=0;
    refreshGroupPage(rows.length);
    if (groupStart) row(text('이전 목록','Previous groups'),-1,false);
    for (var i=groupStart;i<Math.min(groupStart+30,rows.length);i++) {
        var group=rows[i], open=i===expanded;
        if (open && startY===null) scrollTo=at-5;
        row((open ? '▾ ' : '▸ ')+group[0],i,false,group[0]);
        if (!open) continue;
        if (placeStart>=group[1].length) placeStart=0;
        if (placeStart) row(text('이전 위치','Previous matches'),-3,false);
        for (var j=placeStart;j<Math.min(placeStart+30,group[1].length);j++)
            row(group[1][j][2],1000000+j,true);
        if (placeStart+30<group[1].length) row(text('다음 위치','More matches'),-4,false);
    }
    if (groupStart+30<rows.length) row(text('다음 목록','More groups'),-2,false);
    if (!rows.length) label(list,text('아직 바꾼 곳이 없습니다.','No changes yet.'),13,false).frame=$.NSMakeRect(10,8,w-12,44);
    list.frame=$.NSMakeRect(0,0,w,Math.max(at+5,sidebar.contentSize.height));
    // Keep the sender's list alive through the current button callback.
    previousList=sidebar.documentView;
    sidebar.documentView=list;
    var range=running ? body.selectedRange : null;
    var left=range ? Number(range.location) : frame.focus[0];
    markSelectedPlace(left,range ? left+Number(range.length) : frame.focus[1],guideTag);
    sidebar.contentView.scrollToPoint($.NSMakePoint(0,Math.min(scrollTo,Math.max(0,at-sidebar.contentSize.height))));
    sidebar.reflectScrolledClipView(sidebar.contentView);
}
function refreshGroupPage(count) {
    var pages=Math.ceil(count/30), page=Math.floor(groupStart/30)+1;
    groupFirst.enabled=page>1;
    groupLast.enabled=page<pages;
    groupPage.stringValue=page+' / '+pages;
    groupPage.accessibilityLabel=text(page+' / '+pages+'쪽','Page '+page+' of '+pages);
}
function layoutGroupPage(side, top, count) {
    var shown=!collapsed && count>30;
    groupFirst.hidden=groupLast.hidden=groupPage.hidden=!shown;
    if (!shown) return top;
    groupFirst.frame=$.NSMakeRect(20,top-30,62,28);
    groupLast.frame=$.NSMakeRect(20+side-62,top-30,62,28);
    groupPage.frame=$.NSMakeRect(86,top-26,side-132,20);
    return top-34;
}
function resizeView() {
    if (!running || layingOut) return;
    if (aux && !aux.panel) {
        var anchor=documentAnchor();
        arrange();
        restoreDocumentAnchor(anchor);
        return;
    }
    // Keep a visible selection in view after reflow, without jumping back
    // to it when the reader has scrolled to a different paragraph.
    var range=frame.mode==='review' ? body.selectedRange : null, keep=false;
    if (range && Number(range.length)) {
        var manager=body.layoutManager;
        var glyphs=manager.glyphRangeForCharacterRangeActualCharacterRange(range,null);
        var rect=manager.boundingRectForGlyphRangeInTextContainer(glyphs,body.textContainer);
        var top=rect.origin.y+body.textContainerOrigin.y, view=scroll.contentView.bounds;
        keep=top<view.origin.y+view.size.height && top+rect.size.height>view.origin.y;
    }
    arrange();
    if (keep) body.scrollRangeToVisible(range);
}
function reviewToolRows() {
    return [
        [['undo',84,'실행 취소','Undo'],['redo',84,'다시 실행','Redo'],
         ['previous',134,'이전 표시','Previous highlight'],['next',110,'다음 표시','Next highlight'],
         ['nextOpen',119,'다음 확인할 곳','Next to check']],
        [['names',136,'이름·주소 찾기','Find names or text'],['nextName',108,'다음 이름','Next name'],
         ['nextCheck',276,'다음 재검토 항목','Next item to recheck'],
         ['returnSearch',142,'검색 전 위치로','Back to reading']],
        [['searchOriginal',137,'원본에서 찾기','Find in original'],['search',124,'사본에서 찾기','Find in copy']]
    ];
}
function reviewToolIds() {
    return reviewToolRows().reduce(function(ids,row) {
        return ids.concat(row.map(function(tool) {return tool[0];}));
    },[]);
}
function toolbarLayout(width, top) {
    var rows=reviewToolRows(), slots={}, moved=[], edge=width-20, more=94;
    var tools=rows[0].concat(rows[1]), x=20;
    // Preserve name cycling even when the window is narrow. The remaining
    // commands stay available from More and the View menu.
    var order=['returnSearch','nextCheck','nextOpen','previous','next','names','redo'];
    function length() {
        return tools.reduce(function(value,item) { return value+item[1]+8; },0)-8;
    }
    var room=width-40;
    if (length()>room) {
        room-=more+8;
        order.forEach(function(id) {
            var at=tools.findIndex(function(item) {return item[0]===id;});
            if (at>=0 && length()>room) moved.push(tools.splice(at,1)[0][0]);
        });
    }
    tools.forEach(function(item) {
        slots[item[0]]=[x,top-32,item[1],32];
        x+=item[1]+8;
    });
    var wrapSearch=width<700;
    rows[2].slice().reverse().forEach(function(item) {
        edge-=item[1];
        slots[item[0]]=[edge,top-(wrapSearch ? 104 : 68),item[1],32];
        edge-=8;
    });
    var right=wrapSearch ? width-20 : edge;
    return {slots:slots,moved:moved,more:moved.length ? [width-20-more,top-32,more,32] : null,
        query:[134,top-65,right-134-144,26],label:[right-136,top-63,136,22],
        bottom:top-(wrapSearch ? 112 : 76)};
}
function currentSearch() {
    return frame.findOriginal ? 'searchOriginal' : 'search';
}
function toolCaption(id) {
    var index=actionIndex(id), tool;
    if (index>=0 && id!=='names') return frame.actions[index][1];
    reviewToolRows().some(function(row) {
        tool=row.find(function(item) {return item[0]===id;});
        return Boolean(tool);
    });
    return text(tool[2],tool[3]);
}
function makeReviewToolbar(view) {
    reviewControls={};
    reviewToolIds().forEach(function(id,index) {
        var b=$.NSButton.buttonWithTitleTargetAction('',controller,'reviewTool:');
        b.tag=index;
        reviewControls[id]=b;
        view.addSubview(b);
    });
    overflow=$.NSButton.buttonWithTitleTargetAction(text('더 보기','More'),controller,'showMore:');
    view.addSubview(overflow);
}
function makeReviewFooter(view) {
    ['cancel','approve'].forEach(function(id,index) {
        var b=$.NSButton.buttonWithTitleTargetAction('',controller,'reviewFooter:');
        b.tag=index;
        if (id==='cancel') b.keyEquivalent='\u001b';
        else b.bezelColor=$.NSColor.controlAccentColor;
        reviewFooter[id]=b;
        view.addSubview(b);
    });
}
function reviewColorLegend() {
    return text('파랑 가명 · 회색 밑줄 가림 · 분홍 원문 확인 · 노랑 금액·업무 정보 · 하늘색 비율 · 주황 재확인 · 청록 남긴 원문 · 빨강 원문·주의 · 보라 제외',
                'Blue: alias · gray underline: mask · pink: check · yellow: amounts and business details · cyan: % · orange: recheck · teal: kept · red: visible or warning · purple: skipped');
}
function makeHint(view, value) {
    var clip=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(0,0,200,104));
    clip.hasVerticalScroller=true;
    clip.autohidesScrollers=true;
    clip.drawsBackground=false;
    clip.accessibilityLabel=text('미리보기 안내','Preview guidance');
    var host=$.ColviaLocalCopyRows.alloc.initWithFrame($.NSMakeRect(0,0,200,104));
    var caption=label(host,value,13,false);
    clip.documentView=host;
    view.addSubview(clip);
    return {clip:clip,host:host,caption:caption};
}
function layoutHint(clip, host, caption, width, top, limit) {
    var lineWidth=width-16;
    var height=labelHeight(caption,lineWidth), visible=Math.min(height,limit);
    clip.frame=$.NSMakeRect(22,top-visible,width,visible);
    host.frame=$.NSMakeRect(0,0,lineWidth,height);
    caption.frame=$.NSMakeRect(0,0,lineWidth,height);
    return top-visible;
}
function selectionWidths(width) {
    var edit=editSelection.fittingSize.width+10;
    var next=nextSelection.hidden ? 0 : Math.min(202,nextSelection.fittingSize.width+10);
    return [width-edit-8-(next ? next+8 : 0),next,edit];
}
function fitSelectionNotice(width) {
    var available=Math.max(1,width-16), height=labelHeight(status,available);
    selectionNoticeHost.frame=$.NSMakeRect(0,0,available,height);
    status.frame=$.NSMakeRect(0,0,available,height);
}
function layoutSelection(left, width, top) {
    var widths=selectionWidths(width), height=48, y=top-height;
    selectionNotice.frame=$.NSMakeRect(left,y,widths[0],height);
    fitSelectionNotice(widths[0]);
    if (widths[1]) nextSelection.frame=$.NSMakeRect(left+widths[0]+8,y,widths[1],height);
    editSelection.frame=$.NSMakeRect(left+width-widths[2],y,widths[2],height);
    return y-4;
}
function syncReviewToolbar() {
    reviewToolIds().forEach(function(id) {
        var b=reviewControls[id];
        b.title=toolCaption(id);
        b.enabled=actionIndex(id)>=0;
    });
    ['cancel','approve'].forEach(function(id) {
        var index=actionIndex(id), b=reviewFooter[id];
        b.enabled=index>=0;
        if (index>=0) b.title=frame.actions[index][1];
    });
    var editIndex=actionIndex('options'), nextIndex=actionIndex('nextMatch');
    editSelection.title=editIndex>=0 ? frame.actions[editIndex][1] : text('이 부분 바꾸기…','Change this…');
    nextSelection.hidden=nextIndex<0;
    nextSelection.enabled=nextIndex>=0;
    if (nextIndex>=0) nextSelection.title=frame.actions[nextIndex][1];
    setSelectionStatus(frame.focus[0],frame.focus[1],frame.status);
    searchLabel.stringValue=frame.findOriginal ? text('Enter로 원본에서 찾기','Enter: in original') : text('Enter로 사본에서 찾기','Enter: in copy');
    query.accessibilityLabel=frame.findOriginal ? text('원본에서 찾기','Find in original') : text('사본에서 찾기','Find in copy');
}
function makeRect(rect) {
    return $.NSMakeRect(rect[0],rect[1],rect[2],rect[3]);
}
function layoutReviewToolbar(width, top) {
    var layout=toolbarLayout(width,top);
    reviewToolIds().forEach(function(id) {
        var b=reviewControls[id], rect=layout.slots[id];
        b.hidden=!rect;
        if (rect) b.frame=makeRect(rect);
    });
    overflow.hidden=!layout.more;
    if (layout.more) overflow.frame=makeRect(layout.more);
    toggle.frame=$.NSMakeRect(20,top-68,106,32);
    searchLabel.frame=makeRect(layout.label);
    query.frame=makeRect(layout.query);
    return layout.bottom;
}
function toggleReviewList() {
    if (!collapsed) listY=sidebar.contentView.bounds.origin.y;
    collapsed=!collapsed;
    arrange();
}
function inputUndoManager() {
    var editor=query.currentEditor;
    if (editor.isNil() || !editor.isEqual(win.firstResponder)) return null;
    return editor.undoManager;
}
function canUseReviewCommand(id) {
    if (!frame || !running || reply || aux || pickingFile || markedInput()) return false;
    if (id==='cancel') return canRunAction(id);
    if (frame.mode!=='review') return false;
    if (id==='focusSearch' || id==='repeatSearch') return canRunAction(currentSearch());
    if (['list','minimize','zoom'].indexOf(id)>=0) return true;
    if (id==='undo' || id==='redo') {
        var manager=inputUndoManager();
        if (manager) return !manager.isNil() && (id==='undo' ? manager.canUndo : manager.canRedo);
    }
    return canRunAction(id);
}
function chooseReviewCommand(sender) {
    var item=copyMenuItems[Number(sender.tag)];
    if (!item || !item.native.isEqual(sender)) return;
    var id=item.id;
    if (!canUseReviewCommand(id) || !canUseMain(id)) return;
    if (id==='focusSearch' || id==='repeatSearch') {
        if (id==='focusSearch' || !currentQuery().trim()) win.makeFirstResponder(query);
        else runAction(currentSearch());
    } else if (id==='list') toggleReviewList();
    else if (id==='minimize') win.performMiniaturize(null);
    else if (id==='zoom') win.performZoom(null);
    else if (id==='undo' || id==='redo') {
        var manager=inputUndoManager();
        if (!manager) runAction(id);
        else if (id==='undo') manager.undo;
        else manager.redo;
    } else runAction(id);
}
function addReviewCommand(menu,id,caption,key,modifiers) {
    var item=$.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(caption,'reviewCommand:',key || '');
    item.target=controller;
    item.tag=copyMenuItems.length;
    if (modifiers) item.keyEquivalentModifierMask=modifiers;
    copyMenuItems.push({native:item,id:id});
    menu.addItem(item);
    return item;
}
function updateCopyMenus() {
    copyMenuItems.forEach(function(item) {
        if (frame && frame.mode==='review') {
            if (reviewToolIds().indexOf(item.id)>=0) item.native.title=toolCaption(item.id);
            if (item.id==='options') item.native.title=editSelection.title;
            if (item.id==='nextMatch' && !nextSelection.hidden) item.native.title=nextSelection.title;
        }
        item.native.enabled=canUseReviewCommand(item.id);
    });
}
function showMore(sender) {
    if (!canUseMain('more',Number(win.windowNumber)) || frame.mode!=='review' ||
        overflow.hidden || !overflow.isEqual(sender)) return;
    var layout=toolbarLayout(win.contentView.bounds.size.width,0);
    var moreMenu=$.NSMenu.alloc.initWithTitle('');
    moreMenu.autoenablesItems=false;
    var previous=copyMenuItems.length;
    try {
        layout.moved.forEach(function(id) {addReviewCommand(moreMenu,id,toolCaption(id));});
        updateCopyMenus();
        moreMenu.popUpMenuPositioningItemAtLocationInView($(),$.NSMakePoint(0,0),sender);
    } finally {copyMenuItems.length=previous;}
}
function installCopyMenus() {
    // Preserve AppKit's native text editing selectors. The protected body
    // still implements its own copy/cut/pasteboard boundaries.
    colviaInstallEditMenu(app);
    var main=app.mainMenu, editRoot=main.itemAtIndex(1), edit=editRoot.submenu;
    function section(title,index) {
        var item=$.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(title,$(),'');
        var menu=$.NSMenu.alloc.initWithTitle(title);
        menu.autoenablesItems=false;
        menu.delegate=controller;
        item.submenu=menu;
        main.insertItemAtIndex(item,index);
        return menu;
    }
    var file=section(text('파일','File'),1);
    addReviewCommand(file,'cancel',text('닫기','Close'),'w');
    edit.delegate=controller;
    var undo=addReviewCommand(edit,'undo',text('실행 취소','Undo'),'z');
    var redo=addReviewCommand(edit,'redo',text('다시 실행','Redo'),'z',0x120000);
    edit.removeItem(undo);
    edit.removeItem(redo);
    edit.insertItemAtIndex($.NSMenuItem.separatorItem,0);
    edit.insertItemAtIndex(redo,0);
    edit.insertItemAtIndex(undo,0);
    edit.addItem($.NSMenuItem.separatorItem);
    addReviewCommand(edit,'focusSearch',text('찾기','Find'),'f');
    addReviewCommand(edit,'repeatSearch',text('다음 찾기','Find Next'),'g');
    addReviewCommand(edit,'options',text('이 부분 바꾸기…','Change this…'),'e',0x180000);
    var view=section(text('보기','View'),3);
    addReviewCommand(view,'list',text('목록 열기 또는 접기','Show or hide list'));
    reviewToolRows().slice(0,2).forEach(function(row,index) {
        view.addItem($.NSMenuItem.separatorItem);
        row.forEach(function(tool) {
            if (index>0 || (tool[0]!=='undo' && tool[0]!=='redo'))
                addReviewCommand(view,tool[0],text(tool[2],tool[3]));
        });
    });
    addReviewCommand(view,'nextMatch',text('남은 위치 보기','Next visible occurrence'));
    addReviewCommand(view,'searchOriginal',text('원본에서 찾기','Find in original'));
    addReviewCommand(view,'search',text('사본에서 찾기','Find in copy'));
    var windowMenu=section(text('윈도우','Window'),4);
    addReviewCommand(windowMenu,'minimize',text('최소화','Minimize'),'m');
    addReviewCommand(windowMenu,'zoom',text('확대/축소','Zoom'));
}
function footerLayout(items, width) {
    var inset=20, gap=8, base=12, step=36, span=width-2*inset;
    var left=['back','cancel'].map(function(id) {return items.find(function(a) {return a[0]===id;});}).filter(Boolean);
    var confirmed=['approve','copyNow','save','copyPath','applyAll','applyOne','keepPolicy','revealOnce','restoreHere','discard','lookUp'];
    var right=confirmed.map(function(id) {return items.find(function(a) {return a[0]===id;});}).filter(Boolean);
    var pinned=left.concat(right), rows=[[]], used=0, boxes=[];
    var total=pinned.reduce(function(sum,a) {return sum+a[2];},0);
    // Keep decisions on the bottom row. Only supporting actions wrap above it.
    var scale=Math.min(1,(span-Math.max(0,pinned.length-1)*gap)/Math.max(1,total));
    var x=inset, edge=width-inset;
    left.forEach(function(a) {
        var w=Math.floor(a[2]*scale);
        boxes.push([a[1],x,base,w]); x+=w+gap;
    });
    right.forEach(function(a) {
        var w=Math.floor(a[2]*scale);
        edge-=w;
        boxes.push([a[1],edge,base,w]); edge-=gap;
    });
    items.forEach(function(a) {
        if (pinned.indexOf(a)>=0) return;
        var w=Math.min(a[2],span);
        if (used && used+w>span) { rows.push([]); used=0; }
        rows[rows.length-1].push([a[1],inset+used,w]);
        used+=w+gap;
    });
    if (!rows[0].length) rows=[];
    rows.forEach(function(row,i) {
        row.forEach(function(a) {boxes.push([a[0],a[1],base+step*(rows.length-i),a[2]]);});
    });
    return {boxes:boxes, top:base+step*rows.length+40};
}
function arrange() {
    if (layingOut) return;
    layingOut=true;
    try {
        var size=win.contentView.bounds.size, w=size.width, h=size.height;
        var editing=frame.mode==='review', top;
        if (editing) {
            top=h-48;
            heading.frame=$.NSMakeRect(22,top+3,w-44,29);
        } else top=placeLabel(heading,h-16,w-44,54);
        if (aux && !aux.panel) {
            arrangeNameResults(aux,w,top-8);
            return;
        }
        var items=[], buttons=controls;
        if (editing) {
            top=layoutReviewToolbar(w,top);
            top=layoutHint(hintScroll,hintHost,hint,w-44,top,104)-6;
            var legendHeight=labelHeight(reviewLegend,w-44);
            reviewLegend.frame=$.NSMakeRect(22,top-legendHeight,w-44,legendHeight);
            top-=legendHeight+4;
            items=[['cancel','cancel',187],['approve','approve',202]];
            buttons=reviewFooter;
        } else {
            top=(frame.mode==='clipboard' ? layoutHint(hintScroll,hintHost,hint,w-44,top-2,132) :
                 placeLabel(hint,top-2,w-44,132))-8;
            frame.actions.forEach(function(a,i) {
                if (controls[i]) items.push([a[0],i,controlWidths[i]]);
            });
        }
        var footer=footerLayout(items,w), y=footer.top;
        footer.boxes.forEach(function(p) {
            buttons[p[0]].frame=$.NSMakeRect(p[1],p[2],p[3],32);
        });
        if (!editing) {
            var hasStatus=Boolean(ObjC.unwrap(status.stringValue));
            var statusHeight=hasStatus ? labelHeight(status,w-44) : 0;
            // Empty-selection help appears after layout. Keep its line available
            // without moving the list or buttons underneath a later click.
            if (frame.mode==='batch') statusHeight=Math.max(26,statusHeight);
            status.frame=$.NSMakeRect(22,y,w-44,statusHeight);
            if (statusHeight) y+=statusHeight+4;
        }
        var left=20, side=0;
        if (editing) {
            sidebar.hidden=collapsed;
            toggle.title=collapsed ? text('목록 열기','Show list') : text('목록 접기','Hide list');
            if (!collapsed) {
                side=Math.max(215,Math.min(370,Math.floor(w*0.32)));
                left+=side+12;
            }
            top=layoutSelection(22,w-44,top);
        }
        var height=Math.max(48,top-y);
        var sidebarTop=editing ? layoutGroupPage(side,top,(frame.groups || []).length) : top;
        if (side) {
            var pos=sidebar.contentView.bounds.origin.y;
            sidebar.frame=$.NSMakeRect(20,y,side,Math.max(36,sidebarTop-y));
            populate(running && !sidebar.documentView.isNil() ? pos : listY);
        }
        scroll.frame=$.NSMakeRect(left,y,w-left-20,height);
    } finally { layingOut=false; }
}
function isCopyPreview(mode) {
    return ['approved','clipboard'].indexOf(mode)>=0;
}
function canRetainBody(mode) {
    return isCopyPreview(mode) || ['review','batch','restored'].indexOf(mode)>=0;
}
function keepsCopyBody(old, next) {
    return old && old.text===next.text && canRetainBody(next.mode) &&
        (old.mode===next.mode || isCopyPreview(old.mode) && isCopyPreview(next.mode)) &&
        JSON.stringify(old.marks)===JSON.stringify(next.marks);
}
function stableSidebarGroup(beforeIds, afterIds, current) {
    var id=beforeIds[current];
    return Number.isInteger(id) && id>0 ? afterIds.indexOf(id) : -1;
}
function sidebarGroupTop(index, page) {
    return 6+40*(index-page+Number(page>0));
}
function restoreSidebarPosition(before, after, current, stable, page) {
    var oldTop=sidebarGroupTop(current,groupStart), newTop=sidebarGroupTop(stable,page);
    var oldStart=placeStart;
    placeStart=Math.min(placeStart,Math.max(0,after.length-1));
    placeStart-=placeStart%30;
    if (listY===null) return;
    var rowTop=oldTop+40+40*Number(oldStart>0);
    var fromFirst=listY-rowTop;
    var rowsOnPage=Math.min(before.length-oldStart,30);
    if (fromFirst>=0 && fromFirst<58*rowsOnPage) {
        var oldRow=oldStart+Math.floor(fromFirst/58);
        var same=function(row) { return row[2]===before[oldRow][2]; };
        var matches=after.filter(same);
        if (before.filter(same).length===1 && matches.length===1) {
            var nextRow=after.indexOf(matches[0]);
            placeStart=nextRow-nextRow%30;
            listY=newTop+40+40*Number(placeStart>0)+58*(nextRow-placeStart)+fromFirst%58;
            return;
        }
        listY=newTop;
    } else if (listY>=oldTop || page!==groupStart) {
        listY=Math.max(0,listY+newTop-oldTop);
    }
}
function sidebarTarget(groups, focus, previous, sameGroups, locate, current) {
    if (sameGroups) return null;
    if (!sameGroups && current>=0 && !locate) {
        // The old group no longer matches. Keep the page without opening another group.
        var near=Math.min(current,groups.length-1);
        return [-1,near<0 ? 0 : near-near%30,0];
    }
    for (var i=0;i<groups.length;i++) {
        var j=groups[i][1].findIndex(function(row) {return row[0]===focus[0] && row[1]===focus[1];});
        if (j>=0) return [i,i-i%30,j-j%30];
    }
    return sameGroups ? null : [-1,0,0];
}
function reviewTitle() {
    return text('가명 사본 미리보기','Preview your copy');
}
function paint(f,previousPreview) {
    var screen=$.NSScreen.mainScreen.visibleFrame.size;
    var w=Math.min(1120,screen.width-38), h=Math.min(795,screen.height-56);
    if (!win) {
        win=$.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer($.NSMakeRect(0,0,w,h),15,2,false);
        win.releasedWhenClosed=false;
        win.restorable=false;
        win.collectionBehavior=0;
        win.contentMinSize=$.NSMakeSize(Math.min(w,650),Math.min(h,550));
        win.delegate=controller;
        win.center;
        collapsed=w<800;
    }
    var editing=f.mode==='review', paste=f.mode==='paste';
    var history=editing && historyReading;
    if (editing) historyReading=null;
    guideTag=-1;
    win.title=reviewTitle();
    var reuse=keepsCopyBody(renderedCopy,f);
    sameReview=editing && reuse;
    if (sameReview) {
        heading.stringValue=f.title;
        if (ObjC.unwrap(hint.stringValue)!==f.hint) {
            hint.stringValue=f.hint;
            hintScroll.contentView.scrollToPoint($.NSMakePoint(0,0));
            hintScroll.reflectScrolledClipView(hintScroll.contentView);
        }
        syncReviewToolbar();
        updateSidebar(f);
        arrange();
        renderReviewFocus(f,history);
        renderedCopy=f;
        return;
    }
    var sameCopy=renderedCopy && renderedCopy.text===f.text && isCopyPreview(f.mode);
    // Prepare the next views before replacing the visible content. An
    // unchanged preview keeps its text view and layout, including its scroll.
    previousList=null;
    visiblePlaces=[];
    if (body) body.delegate=$();
    if (query) query.delegate=$();
    if (win.contentView) win.makeFirstResponder(win);
    var view=$.NSView.alloc.initWithFrame(win.contentView.bounds);
    heading=label(view,f.title,19,true);
    if (editing || f.mode==='clipboard') {
        var guidance=makeHint(view,f.hint);
        hint=guidance.caption;
        hintScroll=guidance.clip;
        hintHost=guidance.host;
    } else hint=label(view,f.hint,13,false);
    if (isCopyPreview(f.mode)) hint.textColor=$.NSColor.labelColor;
    selectionNotice=selectionNoticeHost=null;
    if (editing) {
        reviewLegend=label(view,reviewColorLegend(),12,false);
        var noticeArea=makeHint(view,'');
        selectionNotice=noticeArea.clip;
        selectionNotice.accessibilityLabel=text('검토 상태','Review status');
        selectionNoticeHost=noticeArea.host;
        status=noticeArea.caption;
    } else status=label(view,f.status || '',13,false);
    var backCancels=f.mode==='batch' && f.actions.some(function(a) { return a[0]==='back'; });
    controlWidths=[];
    reviewControls={};
    reviewFooter={};
    overflow=null;
    controls=editing ? [] : f.actions.map(function(a,i) {
        if (backCancels && a[0]==='cancel') return null;
        var b=$.NSButton.buttonWithTitleTargetAction(a[1],controller,'action:');
        b.tag=i; b.sizeToFit;
        controlWidths[i]=b.frame.size.width+6;
        if (a[0]===(backCancels ? 'back':'cancel')) b.keyEquivalent='\u001b';
        if (['approve','copy','copyNow','paste','save','applyAll','openCopy','lookUp','pickName'].indexOf(a[0])>=0)
            b.bezelColor=$.NSColor.controlAccentColor;
        view.addSubview(b);
        return b;
    });
    if (f.mode==='approved') { queryText=''; readingY=null; }
    if (editing) {
        makeReviewToolbar(view);
        makeReviewFooter(view);
        nextSelection=$.NSButton.buttonWithTitleTargetAction('',controller,'selectionAction:');
        editSelection=$.NSButton.buttonWithTitleTargetAction('',controller,'selectionAction:');
        view.addSubview(nextSelection);
        view.addSubview(editSelection);
        toggle=$.NSButton.buttonWithTitleTargetAction('',controller,'toggleList:');
        view.addSubview(toggle);
        searchLabel=label(view,'',13,false);
        query=$.NSTextField.alloc.initWithFrame($.NSMakeRect(0,0,150,24));
        query.stringValue=queryText;
        query.delegate=controller;
        view.addSubview(query);
        sidebar=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(0,0,240,150));
        sidebar.hasVerticalScroller=true;
        sidebar.borderType=1;
        sidebar.accessibilityLabel=text('목차와 이름, 가림 목록','Outline, names and masks');
        view.addSubview(sidebar);
        groupFirst=$.NSButton.buttonWithTitleTargetAction(text('처음','First'),controller,'groupPage:');
        groupFirst.accessibilityLabel=text('첫 묶음 페이지','First group page');
        groupLast=$.NSButton.buttonWithTitleTargetAction(text('마지막','Last'),controller,'groupPage:');
        groupLast.accessibilityLabel=text('마지막 묶음 페이지','Last group page');
        groupPage=label(view,'',12,false);
        groupPage.alignment=2;
        view.addSubview(groupFirst);
        view.addSubview(groupLast);
        syncReviewToolbar();
        updateSidebar(f);
    }
    if (!reuse) {
        scroll=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(0,0,w-40,300));
        scroll.hasVerticalScroller=true;
        scroll.borderType=1;
    }
    arrange();
    var size=scroll.contentSize;
    if (!reuse) {
        body=makeCopyText(scroll,f,paste,editing || paste || f.mode==='batch' || f.mode==='location',editing);
    } else {
        scroll.removeFromSuperview;
    }
    view.addSubview(scroll);
    win.contentView=view;
    renderedCopy=canRetainBody(f.mode) ? f : null;
    if (f.mode==='location') body.selectedRange=$.NSMakeRange(0,Number(body.textStorage.length));
    if (paste) body.selectedRange=$.NSMakeRange(Number(body.textStorage.length),0);
    if (!editing && !previousPreview && (sameCopy || recentMode===f.mode)) {
        body.layoutManager.ensureLayoutForTextContainer(body.textContainer);
        scroll.contentView.scrollToPoint($.NSMakePoint(0,Math.min(recentY,Math.max(0,body.frame.size.height-size.height))));
        scroll.reflectScrolledClipView(scroll.contentView);
    }
    if (editing) {
        // Focus the rebuilt history view before restoring its viewport.
        if (history) win.makeFirstResponder(body);
        renderReviewFocus(f,history);
        win.recalculateKeyViewLoop;
    } else if (f.mode==='approved') {
        // Keep only coordinates for older copies. Never reuse a position by name.
        var code=/  ·  ([0-9a-f]{12})$/.exec(f.title);
        var anchor=code ? copyAnchors[code[1]] :
            approvedReading && approvedReading.value===f.text && approvedReading.anchor;
        if (anchor) restoreDocumentAnchor(anchor);
        else if (previousPreview) restoreDocumentAnchor(previousPreview);
        else if (!sameCopy && f.focus && f.focus[0]) {
            var first=docLineY(f.focus[0]);
            if (first!==null) restoreDocumentAnchor({y:first,width:scroll.contentSize.width,offset:null});
        }
        if (!anchor) approvedReading=null;
    } else if (previousPreview) {
        restoreDocumentAnchor(previousPreview);
    }
}
function updateSidebar(f) {
    var groups=f.groups || [];
    var previous=reviewed && reviewed.groups || [];
    var beforeIds=reviewed && reviewed.groupIds || [], afterIds=f.groupIds || [];
    var sameGroups=reviewed && JSON.stringify(beforeIds)===JSON.stringify(afterIds) &&
        JSON.stringify(previous)===JSON.stringify(groups);
    // Cached pages contain only coordinates for the exact list. The current
    // page can still use stable group identity through an edit.
    if (!sameGroups) sidebarPages.clear();
    var stable=stableSidebarGroup(beforeIds,afterIds,expanded);
    if (stable>=0) {
        var page=stable-stable%30;
        if (!sameGroups) restoreSidebarPosition(previous[expanded][1],groups[stable][1],expanded,stable,page);
        expanded=stable;
        groupStart=page;
        reviewed=f;
        return;
    }
    var target=sidebarTarget(groups,f.focus,recentFocus,sameGroups,f.locate,expanded);
    if (target) {
        if (target[0]>=0 && (target[0]!==expanded || target[1]!==groupStart || target[2]!==placeStart) ||
            !sameGroups && target[0]<0 && target[1]!==groupStart) listY=null;
        expanded=target[0]; groupStart=target[1]; placeStart=target[2];
    }
    reviewed=f;
}
function renderReviewFocus(f,history) {
    var r=$.NSMakeRange(f.focus[0],f.focus[1]-f.focus[0]);
    var existing=body.selectedRange;
    if (Number(existing.location)!==f.focus[0] || Number(existing.length)!==f.focus[1]-f.focus[0])
        body.selectedRange=r;
    body.delegate=controller;
    var hasRange=f.focus[1]>f.focus[0];
    if (history) {
        readingY=null;
        restoreDocumentAnchor(historyAnchor(history,f.text),true);
        if (f.locate && hasRange) {
            var manager=body.layoutManager, container=body.textContainer;
            var glyphs=manager.glyphRangeForCharacterRangeActualCharacterRange(r,null);
            var bounds=manager.boundingRectForGlyphRangeInTextContainer(glyphs,container);
            var top=bounds.origin.y+body.textContainerOrigin.y;
            var viewport=scroll.contentView.bounds;
            if (top<viewport.origin.y || top+bounds.size.height>viewport.origin.y+viewport.size.height)
                body.scrollRangeToVisible(r);
        }
        return;
    }
    var size=scroll.contentSize;
    body.layoutManager.ensureLayoutForTextContainer(body.textContainer);
    var returning=f.locate && !hasRange && readingY!==null;
    var y=returning ? readingY : oldY;
    if (f.locate && !hasRange && !returning) {
        var top=docLineY(f.focus[0]);
        if (top!==null) y=top;
    }
    if (f.locate) readingY=null;
    scroll.contentView.scrollToPoint($.NSMakePoint(0,Math.min(y,Math.max(0,body.frame.size.height-size.height))));
    if (hasRange && (f.locate || !recentFocus || f.focus[0]!==recentFocus[0] || f.focus[1]!==recentFocus[1]))
        body.scrollRangeToVisible(r);
    scroll.reflectScrolledClipView(scroll.contentView);
}
function styleReviewSelection(view,appearance) {
    // Leave text color to AppKit, even when the inactive highlight turns gray.
    var match=ObjC.unwrap(appearance.bestMatchFromAppearancesWithNames(
        $(['NSAppearanceNameAqua','NSAppearanceNameDarkAqua',
           'NSAppearanceNameAccessibilityHighContrastAqua','NSAppearanceNameAccessibilityHighContrastDarkAqua'])));
    var background=match==='NSAppearanceNameAqua' ?
        $.NSColor.colorWithSRGBRedGreenBlueAlpha(96/255,165/255,250/255,1) :
        $.NSColor.selectedTextBackgroundColor;
    var attributes=$.NSMutableDictionary.alloc.init;
    attributes.setObjectForKey(background,$.NSBackgroundColorAttributeName);
    attributes.setObjectForKey($.NSNumber.numberWithInt($.NSUnderlineStyleThick),$.NSUnderlineStyleAttributeName);
    attributes.setObjectForKey($.NSColor.textColor,$.NSUnderlineColorAttributeName);
    view.selectedTextAttributes=attributes;
}
function makeCopyText(scroll, f, editable, selectable, editing) {
    var size=scroll.contentSize;
    var body=$.ColviaLocalCopyText.alloc.initWithFrame($.NSMakeRect(0,0,size.width,size.height));
    body.verticallyResizable=true;
    body.horizontallyResizable=false;
    body.autoresizingMask=2;
    body.richText=false;
    body.drawsBackground=true;
    body.importsGraphics=false;
    body.editable=editable;
    body.allowsUndo=editable;
    body.selectable=selectable;
    body.textContainer.widthTracksTextView=true;
    body.textContainerInset=$.NSMakeSize(20,18);
    body.automaticLinkDetectionEnabled=false;
    body.automaticTextReplacementEnabled=false;
    body.automaticQuoteSubstitutionEnabled=false;
    body.automaticDashSubstitutionEnabled=false;
    body.continuousSpellCheckingEnabled=false;
    body.grammarCheckingEnabled=false;
    body.automaticSpellingCorrectionEnabled=false;
    body.font=$.NSFont.systemFontOfSize(15);
    if (editing) styleReviewSelection(body,win.effectiveAppearance);
    body.string=f.text;
    if (ObjC.unwrap(body.string)!==f.text) throw Error('display');
    var colors={kept:$.NSColor.systemTealColor,disclosed:$.NSColor.systemRedColor,
        amount:$.NSColor.systemYellowColor,business:$.NSColor.systemYellowColor,ratio:$.NSColor.systemCyanColor,
        alias:$.NSColor.systemBlueColor,conflict:$.NSColor.systemBlueColor,mask:$.NSColor.systemGrayColor,
        uncertain:$.NSColor.systemOrangeColor,warning:$.NSColor.systemRedColor,
        pending:$.NSColor.systemPinkColor,excepted:$.NSColor.systemPurpleColor};
    var store=body.textStorage;
    store.beginEditing;
    var paragraph=$.NSMutableParagraphStyle.alloc.init;
    paragraph.lineSpacing=3;
    paragraph.paragraphSpacing=4;
    store.addAttributeValueRange($.NSParagraphStyleAttributeName,paragraph,$.NSMakeRange(0,Number(store.length)));
    // Resolve AppKit objects once per frame. Repeated bridge calls for
    // hundreds of marks can delay the next interactive editor frame.
    var titleFont=$.NSFont.boldSystemFontOfSize(17), codeFont=$.NSFont.systemFontOfSize(11);
    var background=$.NSBackgroundColorAttributeName, fontKey=$.NSFontAttributeName;
    var underlineKey=$.NSUnderlineStyleAttributeName;
    var maskUnderline=$.NSNumber.numberWithInt(0x0101); // Single, dotted.
    Object.keys(colors).forEach(function(k) { colors[k]=colors[k].colorWithAlphaComponent(0.26); });
    f.marks.forEach(function(mark) {
        var r=$.NSMakeRange(mark[0],mark[1]-mark[0]);
        if (mark[2]==='heading') store.addAttributeValueRange(fontKey,titleFont,r);
        else store.addAttributeValueRange(background,colors[mark[2]],r);
        if (mark[2]==='mask') store.addAttributeValueRange(underlineKey,maskUnderline,r);
    });
    // The identifier binds a reply to its copy. Keep every character in
    // the text and give the readable alias more emphasis than this suffix.
    if (editing) {
        var codes=/·[0-9a-f]{12}(?=⟧)/g, hit;
        while ((hit=codes.exec(f.text))!==null) {
            store.addAttributeValueRange(fontKey,codeFont,
                                         $.NSMakeRange(hit.index,hit[0].length));
        }
    }
    store.endEditing;
    scroll.documentView=body;
    return body;
}
var approvedText=null;
function copyApproved(f) {
    if (approvedText===null || approvedText!==f.text || !f.text.length) throw Error('approval');
    approvedText=null;
    var p=$.NSPasteboard.generalPasteboard, status='unavailable';
    try {
        p.clearContents;
        if (p.setStringForType(f.text,$.NSPasteboardTypeString)) {
            status=ObjC.unwrap(p.stringForType($.NSPasteboardTypeString))===f.text ? 'copied' : 'different';
        }
    } catch(e) { status='unavailable'; }
    return {action:status,start:0,end:0,all:false,text:''};
}
function present() {
    // Only the first, user-requested window activates the app. There is
    // no per-frame modal loop, window reordering or join-all-Spaces flag.
    if (!shown) {
        app.activateIgnoringOtherApps(true);
        win.makeKeyAndOrderFront(null);
        shown=true;
    }
    if (body.selectable && !sameReview && !body.isEqual(win.firstResponder)) win.makeFirstResponder(body);
    frameOpenedAt=eventTime();
    running=true;
    try { app.run; } finally { running=false; }
}
function showOptions(f, anchor) {
    // AppKit handles keyboard navigation, dismissal and screen edges.
    // The menu contains captions only, never source text or platform edit services.
    var cancel={action:'cancel',start:0,end:0,all:false,text:''};
    var r=body.selectedRange, i=Number(r.location), length=Number(r.length);
    if (!anchor || !length || i!==anchor[0] || i+length!==anchor[1]) return cancel;
    var menu=$.NSMenu.alloc.initWithTitle('');
    menu.autoenablesItems=false;
    menuChoice=-1;
    menuGesture=null;
    frameOpenedAt=eventTime();
    f.actions.forEach(function(a,index) {
        if (a[0]==='cancel') return;
        var item=$.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(a[1],'pickOption:','');
        item.target=controller;
        item.tag=index;
        menu.addItem(item);
    });
    body.scrollRangeToVisible(r);
    var manager=body.layoutManager;
    var range=manager.glyphRangeForCharacterRangeActualCharacterRange(r,null);
    var rect=manager.boundingRectForGlyphRangeInTextContainer(range,body.textContainer);
    var point=$.NSMakePoint(rect.origin.x+body.textContainerOrigin.x,
        rect.origin.y+rect.size.height+body.textContainerOrigin.y+4);
    // The ObjC bridge wraps JavaScript null as NSNull, which is not a
    // member of this menu. Pass native nil for an unselected popup.
    menu.popUpMenuPositioningItemAtLocationInView($(),point,body);
    var selected=body.selectedRange;
    if (!menuGesture || menuChoice<0 || menuChoice>=f.actions.length ||
        Number(selected.location)!==i || Number(selected.length)!==length) return cancel;
    var chosen=f.actions[menuChoice][0];
    lastDecision={id:chosen,mode:'choices',when:menuGesture.when};
    return {action:chosen,start:0,end:0,all:false,text:''};
}
function isSheetMode(mode) {
    return ['discard','reveal','policy','confirmKeep','confirmSave','original','names'].indexOf(mode)>=0;
}
function safeAuxExit(f) {
    var keys=f.actions.map(function(a) {return a[0];});
    var first=f.mode==='names' ? 'cancel' : 'back';
    var second=first==='cancel' ? 'back' : 'cancel';
    if (keys.indexOf(first)>=0) return first;
    if (keys.indexOf(second)>=0) return second;
    throw Error('dialog exit');
}
function namesLineRange(value, line) {
    if (!Number.isInteger(line) || line<1) return null;
    var separators=/\r\n|[\r\n\t]/g, start=0, hit;
    while ((hit=separators.exec(value))!==null) {
        if (--line===0) return [start,hit.index-start];
        start=separators.lastIndex;
    }
    return line===1 ? [start,value.length-start] : null;
}
function selectResultRow(o, point) {
    var view=o.body, value=o.frame.text;
    var i=Number(view.characterIndexForInsertionAtPoint(point));
    var start=value.slice(0,i).lastIndexOf('\n')+1, end=value.indexOf('\n',i);
    if (end<0) end=value.length;
    if (glyphHit(point,i,start,end,view)) view.selectedRange=$.NSMakeRange(start,end-start);
}
function resultSelection(o) {
    var value=o.frame.text, selection=o.body.selectedRange, start=Number(selection.location);
    var size=Number(selection.length);
    if (!size || start+size>value.length || ObjC.unwrap(o.body.string)!==value) return null;
    var part=value.slice(start,start+size).replace(/\n$/,'');
    return part.trim() && !/[\r\n]/.test(part) ? [start,start+size] : null;
}
function answerAux(o, id, value, range) {
    if (reply || o!==aux || o.picking ||
        !o.frame.actions.some(function(a) {return a[0]===id;})) return;
    range=range || [0,0];
    reply={action:id,start:range[0],end:range[1],all:false,text:value || ''};
    rememberDecision(id,o.frame.mode);
    if (running) app.stop(null);
}
function pickAfterReviewSheet(o) {
    o.picking=true;
    try {
        detachAuxSheet(o);
        if (!win.attachedSheet.isNil()) throw Error('save confirmation remains attached');
        var value=pickFile(o.frame,o.status,true);
        if (value===null) {
            layoutSheet(o);
            attachAuxSheet(o);
            focusAuxExit(o);
        }
        return value;
    } finally { o.picking=false; }
}
function canUseAux(o, id) {
    return running && o===aux && !reply && !o.picking && !markedInput() &&
        permitsGesture(id,o.frame.mode,currentGesture(),Number((o.panel || win).windowNumber));
}
function chooseAux(sender) {
    var o=aux, index=Number(sender.tag);
    if (!o || !o.controls[index] || !o.controls[index].isEqual(sender)) return;
    var id=o.frame.actions[index][0], value='', range;
    if (!canUseAux(o,id)) return;
    if (id==='lookUp') {
        if (o.body.hasMarkedText) return;
        value=ObjC.unwrap(o.body.string).replace(/\r\n?/g,'\n');
        if (!value.trim() || value.length>32768 || value.indexOf('\0')!==-1) {
            o.status.stringValue=text('한 줄에 하나씩, 짧은 이름 목록을 입력하세요.','Enter a short list, one name per line.');
            o.body.accessibilityHelp=o.status.stringValue;
            o.panel.makeFirstResponder(o.body);
            return;
        }
    } else if (id==='pickName') {
        range=resultSelection(o);
        if (!range) {
            o.status.stringValue=text('결과 한 줄을 클릭하세요.','Click one result row.');
            layoutNameResults();
            return;
        }
    } else if ((id==='editAgain' || id==='reviewVisible') && o.frame.mode==='confirmSave') {
        var at=readingOffset(o.body,o.scroll,o.frame.text);
        range=[at,at];
    } else if (id==='save') {
        if (o.frame.mode!=='confirmSave' || ObjC.unwrap(o.body.string)!==o.frame.text) return;
        value=pickAfterReviewSheet(o);
        if (value===null) return;
    }
    answerAux(o,id,value,range);
}
function makeAuxControls(o, view) {
    o.exit=safeAuxExit(o.frame);
    o.items=[];
    o.controls=o.frame.actions.map(function(a,i) {
        if (a[0]==='cancel' && o.exit==='back') return null;
        var b=$.NSButton.buttonWithTitleTargetAction(a[1],controller,'auxAction:');
        b.tag=i; b.sizeToFit;
        o.items.push([a[0],i,b.frame.size.width+6]);
        if (a[0]===o.exit) b.keyEquivalent='\u001b';
        if (['lookUp','pickName','save','applyAll','revealOnce','keepPolicy'].indexOf(a[0])>=0)
            b.bezelColor=$.NSColor.controlAccentColor;
        view.addSubview(b);
        return b;
    });
}
function auxFooter(o, width) {
    var footer=footerLayout(o.items,width);
    footer.boxes.forEach(function(p) {
        o.controls[p[0]].frame=$.NSMakeRect(p[1],p[2],p[3],32);
    });
    return footer.top;
}
function makeAuxView(f, view, buttonView, panel) {
    // A sheet can detach the search field editor. Return to the stable
    // document view, never an orphaned editor or an incidental heading.
    var target=frame.mode==='review' ? body : win.firstResponder;
    var o={frame:f, view:view, panel:panel, picking:false, responder:target};
    o.heading=label(view,f.title,19,true);
    if (f.mode==='confirmSave') {
        var guidance=makeHint(view,f.hint);
        o.hint=guidance.caption;
        o.hint.textColor=$.NSColor.labelColor;
        o.hintScroll=guidance.clip;
        o.hintHost=guidance.host;
    } else o.hint=label(view,f.hint,13,false);
    o.status=label(view,f.status || '',13,false);
    o.scroll=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(0,0,160,120));
    o.scroll.hasVerticalScroller=true;
    o.scroll.borderType=1;
    view.addSubview(o.scroll);
    makeAuxControls(o,buttonView);
    return o;
}
function layoutSheet(o) {
    var size=o.view.bounds.size, w=size.width;
    var top=placeLabel(o.heading,size.height-16,w-44,52);
    var bottom=auxFooter(o,w);
    if (o.frame.mode==='confirmSave') {
        top=layoutHint(o.hintScroll,o.hintHost,o.hint,w-44,top-3,132)-8;
        var warn=ObjC.unwrap(o.status.stringValue) ? labelHeight(o.status,w-44) : 0;
        o.status.frame=$.NSMakeRect(22,bottom,w-44,warn);
        if (warn) bottom+=warn+4;
    } else {
        top=placeLabel(o.hint,top-3,w-44,75)-8;
        o.status.frame=$.NSMakeRect(22,top-38,w-44,36);
        if (o.frame.mode==='names' || o.frame.status) top-=42;
    }
    o.scroll.hidden=!o.frame.text && o.frame.mode!=='names';
    o.scroll.frame=$.NSMakeRect(22,bottom,w-44,Math.max(38,top-bottom));
}
function focusNameError(o) {
    var line=namesLineRange(ObjC.unwrap(o.body.string),o.frame.errorLine);
    o.body.accessibilityHelp=o.frame.status || o.frame.hint;
    o.panel.makeFirstResponder(o.body);
    if (!line) return;
    var range=$.NSMakeRange(line[0],line[1]);
    o.body.selectedRange=range;
    o.body.scrollRangeToVisible(range);
}
function docLineY(index) {
    if (index>=Number(body.textStorage.length)) return null;
    var manager=body.layoutManager;
    manager.ensureLayoutForTextContainer(body.textContainer);
    var glyph=manager.glyphRangeForCharacterRangeActualCharacterRange($.NSMakeRange(index,1),null);
    return manager.boundingRectForGlyphRangeInTextContainer(glyph,body.textContainer).origin.y+
        body.textContainerOrigin.y;
}
function readingOffset(view, clip, value) {
    if (!view || !clip || ObjC.unwrap(view.string)!==value) return 0;
    var origin=clip.contentView.bounds.origin;
    var point=$.NSMakePoint(view.textContainerOrigin.x+origin.x,origin.y);
    var index=Number(view.characterIndexForInsertionAtPoint(point));
    if (!Number.isInteger(index) || index<0 || index>value.length) return 0;
    if (index<value.length && /[\uDC00-\uDFFF]/.test(value[index])) return 0;
    return index;
}
function documentAnchor() {
    var y=scroll.contentView.bounds.origin.y;
    var index=Number(body.characterIndexForInsertionAtPoint($.NSMakePoint(body.textContainerOrigin.x,y)));
    var line=docLineY(index);
    return {y:y,index:index,offset:line===null ? null : y-line,width:scroll.contentSize.width};
}
function historyAnchor(history,value) {
    var anchor=history.anchor;
    if (history.value===value) return anchor;
    // Review edits keep paragraph breaks. Rebase the viewport on the same
    // paragraph even when earlier replacements changed UTF-16 offsets.
    var before=history.value.split('\n'), after=value.split('\n');
    if (before.length!==after.length) return {y:anchor.y,offset:null};
    var line=0, first=0, previous=0;
    while (line<before.length-1 && previous+before[line].length<anchor.index) {
        previous+=before[line].length+1;
        first+=after[line].length+1;
        line++;
    }
    var column=Math.min(anchor.index-previous,after[line].length);
    if (/[\uDC00-\uDFFF]/.test(after[line][column])) column--;
    return {y:anchor.y,index:first+column,offset:anchor.offset};
}
function restoreDocumentAnchor(anchor, reflow) {
    body.layoutManager.ensureLayoutForTextContainer(body.textContainer);
    var y=anchor.y;
    if ((reflow || scroll.contentSize.width!==anchor.width) && anchor.offset!==null) {
        var line=docLineY(anchor.index);
        if (line!==null) y=line+anchor.offset;
    }
    var last=Math.max(0,body.frame.size.height-scroll.contentSize.height);
    scroll.contentView.scrollToPoint($.NSMakePoint(0,Math.max(0,Math.min(y,last))));
    scroll.reflectScrolledClipView(scroll.contentView);
}
function arrangeNameResults(o, width, top) {
    var bottom=auxFooter(o,width);
    var pane=Math.max(215,Math.min(370,Math.floor(width*(collapsed ? 0.40 : 0.32))));
    var height=Math.max(100,top-bottom), labelWidth=pane-44;
    o.view.frame=$.NSMakeRect(20,bottom,pane,height);
    var y=placeLabel(o.heading,height-6,labelWidth,54);
    y=placeLabel(o.hint,y-3,labelWidth,82)-5;
    if (ObjC.unwrap(o.status.stringValue)) y=placeLabel(o.status,y,labelWidth,52)-4;
    else o.status.frame=$.NSMakeRect(22,y,labelWidth,0);
    o.scroll.frame=$.NSMakeRect(0,0,pane,Math.max(35,y));
    scroll.frame=$.NSMakeRect(32+pane,bottom,width-pane-52,height);
}
function layoutNameResults() {
    var anchor=documentAnchor();
    arrange();
    restoreDocumentAnchor(anchor);
}
function attachAuxSheet(o) {
    // JXA can try to call a bridged nil block when AppKit ends the sheet.
    win.beginSheetCompletionHandler(o.panel,function() {});
    o.attached=true;
}
function detachAuxSheet(o) {
    if (!o.attached) return;
    win.endSheet(o.panel);
    o.panel.orderOut(null);
    o.attached=false;
}
function closeAux() {
    if (!aux) return;
    var old=aux;
    aux=null;
    if (old.panel) {
        detachAuxSheet(old);
        old.panel.delegate=$();
        old.panel.close;
    } else {
        old.controls.forEach(function(b) {if (b) b.removeFromSuperview;});
        old.view.removeFromSuperview;
        old.hidden.forEach(function(item) {item[0].hidden=item[1];});
        arrange();
        restoreDocumentAnchor(old.anchor);
    }
    if (old.responder && !old.responder.isNil()) win.makeFirstResponder(old.responder);
}
function focusAuxExit(o) {
    var index=o.frame.actions.findIndex(function(a) {return a[0]===o.exit;});
    (o.panel || win).makeFirstResponder(o.controls[index]);
}
function waitAux(o) {
    var target=o.panel || win;
    if (o.frame.mode==='names') focusNameError(o);
    else if (o.frame.mode==='nameHits') target.makeFirstResponder(o.body);
    else focusAuxExit(o);
    frameOpenedAt=eventTime();
    running=true;
    try { app.run; } finally { running=false; }
    if (!reply) throw Error('dialog dismissal');
    return reply;
}
function showSheet(f) {
    if (!win || !shown) throw Error('dialog parent');
    reply=null;
    if (aux && aux.panel && f.mode==='names' && aux.frame.mode==='names') {
        // A validation retry keeps the same sheet, draft and text editor.
        if (JSON.stringify(aux.frame.actions)!==JSON.stringify(f.actions)) {
            aux.controls.forEach(function(b) {if (b) b.removeFromSuperview;});
            aux.frame=f;
            makeAuxControls(aux,aux.view);
        } else aux.frame=f;
        aux.heading.stringValue=f.title;
        aux.hint.stringValue=f.hint;
        aux.status.stringValue=f.status || '';
        layoutSheet(aux);
        return waitAux(aux);
    }
    closeAux();
    var size=win.contentView.bounds.size;
    var width=Math.min(610,size.width-24);
    var preferred=f.mode==='confirmSave' ? 470 : f.mode==='names' ? 390 : f.text ? 290 : 218;
    var height=Math.min(preferred,size.height-30);
    var panel=$.NSPanel.alloc.initWithContentRectStyleMaskBackingDefer($.NSMakeRect(0,0,width,height),3,2,false);
    panel.releasedWhenClosed=false;
    panel.title=f.title;
    panel.delegate=controller;
    var o=makeAuxView(f,panel.contentView,panel.contentView,panel);
    panel.defaultButtonCell=$();
    layoutSheet(o);
    var names=f.mode==='names';
    o.body=makeCopyText(o.scroll,f,names,names,false);
    if (names) {
        o.body.delegate=controller;
        o.body.accessibilityLabel=toolCaption('names');
        o.body.selectedRange=$.NSMakeRange(f.text.length,0);
    }
    aux=o;
    attachAuxSheet(o);
    if (f.mode==='confirmSave' && frame.mode==='approved' && frame.text===f.text) {
        var index=readingOffset(body,scroll,f.text);
        if (index) o.body.scrollRangeToVisible($.NSMakeRange(index,0));
    }
    return waitAux(o);
}
function showNameResults(f) {
    if (!win || !shown || frame.mode!=='review' || typeof f.previewText!=='string' ||
        f.previewText!==frame.text || ObjC.unwrap(body.string)!==frame.text)
        throw Error('name results preview');
    reply=null;
    if (aux && !aux.panel && aux.frame.text===f.text &&
        JSON.stringify(aux.frame.marks)===JSON.stringify(f.marks) &&
        JSON.stringify(aux.frame.actions)===JSON.stringify(f.actions)) {
        aux.frame=f;
        aux.heading.stringValue=f.title;
        aux.hint.stringValue=f.hint;
        aux.status.stringValue=f.status || '';
        layoutNameResults();
        return waitAux(aux);
    }
    closeAux();
    var root=win.contentView;
    var view=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,220,200));
    root.addSubview(view);
    var o=makeAuxView(f,view,root,null);
    o.anchor=documentAnchor();
    o.hidden=controls.concat(Object.values(reviewControls),Object.values(reviewFooter),
        [hintScroll,reviewLegend,status,nextSelection,editSelection,toggle,query,searchLabel,sidebar,overflow]).filter(Boolean).map(function(item) {
        var state=item.hidden;
        item.hidden=true;
        return [item,state];
    });
    aux=o;
    arrange();
    restoreDocumentAnchor(o.anchor);
    o.body=makeCopyText(o.scroll,f,false,true,false);
    o.body.accessibilityLabel=f.title;
    return waitAux(o);
}
function handle(f) {
    var anchor=pendingSelection;
    pendingSelection=null;
    if (f.mode!=='write') approvedText=null;
    if (f.mode==='approved' || f.mode==='recover') sidebarPages.clear();
    if (isSheetMode(f.mode)) return showSheet(f);
    if (f.mode==='nameHits') return showNameResults(f);
    closeAux();
    if (f.mode==='choices') return showOptions(f,anchor);
    frame=f;
    if (frame.mode==='write') return copyApproved(frame);
    reply=null;
    var previousPreview=renderedCopy && renderedCopy.text===f.text &&
        isCopyPreview(renderedCopy.mode) && isCopyPreview(f.mode) &&
        (renderedCopy.mode!==f.mode || f.mode==='clipboard') ? documentAnchor() : null;
    paint(frame,previousPreview);
    present();
    if (!reply) throw Error('dismissal');
    if ((frame.mode==='clipboard' && reply.action==='copyNow') ||
        (frame.mode==='location' && reply.action==='copyPath')) approvedText=frame.text;
    return reply;
}
function run() {
    installCopyMenus();
    var next;
    while ((next=readFrame())) {
        if (next.mode!=='review' && lastDecision) lastDecision.documentShortcut=null;
        reply=handle(next);
        output.writeData($(JSON.stringify(reply)+'\n').dataUsingEncoding(4));
    }
    closeAux();
    if (win) win.orderOut(null);
}
"""
