"""Exercise free copy navigation and the independent restoration scroll gate."""

from contextlib import contextmanager
import json
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import pseudonym_owner_selection as owner
from colvia import pseudonym_review_window as window
from colvia.pseudonym_review_session import Review, encode_review_positions, review_new_copy


# Attach and draw each view while it is still at its first scroll position.
# AppKit must be able to draw the disabled button before a user's first event.
_APPKIT_PROBE = r"""
function checkButtonColors() {
    controls.forEach(function(button) {
        var color=button.bezelColor;
        if (!color.isNil() && !color.isKindOfClass($.NSColor))
            throw Error('AppKit bezelColor before first display: '+ObjC.unwrap(color.className));
    });
}
function run() {
    return JSON.stringify(PROBE_CASES.map(function(step) {
        var frame=step[0], action=step[1], expected=step[2];
        reply=null;
        var view=render(frame);
        checkButtonColors();
        window.layoutIfNeeded;
        view.layoutSubtreeIfNeeded;
        var rep=view.bitmapImageRepForCachingDisplayInRect(view.bounds);
        view.cacheDisplayInRectToBitmapImageRep(view.bounds,rep);
        var initial=previewButton ? (previewButton.enabled ? 'fit' : 'scroll') : 'ungated';
        if (frame.readyHint) {
            var expectedHint=initial==='scroll' ? frame.scrollHint : frame.readyHint;
            if (!scrollHint || scrollHint.hidden || ObjC.unwrap(scrollHint.stringValue)!==expectedHint)
                throw Error('Initial hint does not match viewport');
        }
        if (expected && initial!==expected)
            throw Error('Unexpected first layout state: '+initial+' expected '+expected);
        if (initial==='scroll') {
            previewButton.performClick(null);
            if (reply) throw Error('Disabled action advanced before scrolling');
            if (action!=='close') {
                var clip=previewScroll.contentView, document=previewScroll.documentView;
                var end=document.isFlipped ? document.bounds.size.height-clip.bounds.size.height : 0;
                clip.scrollToPoint($.NSMakePoint(0,Math.max(0,end)));
                previewScroll.reflectScrolledClipView(clip);
                if (!previewButton.enabled || !scrollVerified)
                    throw Error('The scroll event did not enable the action at the end');
                if (frame.readyHint && (scrollHint.hidden || ObjC.unwrap(scrollHint.stringValue)!==frame.readyHint))
                    throw Error('Ready hint missing after scroll');
                checkButtonColors();
            }
        }
        if (action==='close') {
            window.performClose(null);
        } else {
            var index=buttons.findIndex(function(button) {return button[0]===action;});
            if (index<0 || !controls[index].enabled) throw Error('Action unavailable: '+action);
            controls[index].performClick(null);
        }
        if (!reply) throw Error('Missing AppKit reply');
        var busy=text('처리 중…','Processing…');
        if (action==='accept' && frame.cards) {
            if (ObjC.unwrap(controls[index].title)!==busy ||
                ObjC.unwrap(controls[index].accessibilityHelp)!==busy ||
                (frame.readyHint && (!scrollHint || scrollHint.hidden ||
                                     ObjC.unwrap(scrollHint.stringValue)!==busy)) ||
                controls.some(function(button) {return button.enabled;}))
                throw Error('Copy confirmation is still actionable or missing its status');
            var first=reply, snapshot=JSON.stringify(reply);
            controls[index].performClick(null);
            window.performClose(null);
            if (reply!==first || JSON.stringify(reply)!==snapshot)
                throw Error('Repeated input changed the confirmation');
        } else if (controls.some(function(button) {return ObjC.unwrap(button.title)===busy;})) {
            throw Error('Unexpected processing state outside copy confirmation');
        }
        return [initial,reply.action];
    }));
}
"""


# Navigation must never put approval under the last Next click.
# Only the hidden window's own button cells see these events.
_APPKIT_REPEAT_CLICK = r"""
function buttonFor(action) {
    return controls[buttons.findIndex(function(pair) {return pair[0]===action;})];
}
function center(button) {
    var r=button.frame;
    return $.NSMakePoint(r.origin.x+r.size.width/2,r.origin.y+r.size.height/2);
}
function click(button,point,count,stamp) {
    var hit=window.contentView.hitTest(point);
    if (window.isVisible || hit.isNil() || !button.isEqual(hit) || !hit.enabled)
        throw Error('Expected a reachable preview button in a hidden window');
    function mouse(type) {
        return $.NSEvent.mouseEventWithTypeLocationModifierFlagsTimestampWindowNumberContextEventNumberClickCountPressure(
            type,point,0,stamp+(type===2 ? 0.015 : 0),window.windowNumber,null,2*count+type,count,type===1 ? 1 : 0);
    }
    // Queue only the release in this process for AppKit's cell tracking loop.
    var down=mouse(1);
    app.postEventAtStart(mouse(2),true);
    hit.cell.trackMouseInRectOfViewUntilMouseUp(down,hit.bounds,hit,true);
}
function run() {
    var frames=PROBE_CASES;
    userSize=$.NSMakeSize(840,650);
    return JSON.stringify(['mouse','accessibility'].map(function(method) {
        render(frames[0]);
        reply=null;
        var next=buttonFor('next'), point=center(next), origin=window.frame.origin;
        if (!buttonFor('accept').enabled || previewButton) throw Error('Unexpected approval gate');
        var stamp=$.NSProcessInfo.processInfo.systemUptime;
        click(next,point,1,stamp);
        if (!reply || reply.action!=='next') throw Error('First click did not advance');
        render(frames[1]);
        reply=null;
        if (origin.x!==window.frame.origin.x || origin.y!==window.frame.origin.y)
            throw Error('Repeated click moved to a different screen coordinate');
        var confirm=buttonFor('accept');
        if (confirm.isEqual(window.contentView.hitTest(point))) throw Error('Approval replaced Next');
        point=center(confirm);
        // Even a repeated click intentionally aimed at approval must not send.
        click(confirm,point,2,stamp+0.12);
        if (reply || !confirm.enabled) throw Error('A repeated click confirmed or locked the copy');
        if (method==='mouse') click(confirm,point,1,stamp+$.NSEvent.doubleClickInterval+0.25);
        else confirm.accessibilityPerformPress;
        if (!reply || reply.action!=='accept') throw Error('Independent confirmation failed: '+method);
        return reply.action;
    }));
}
"""


@unittest.skipUnless(sys.platform == 'darwin', 'requires AppKit and JXA')
class NativePseudonymFirstDisplayTests(unittest.TestCase):
    def test_copy_sheet_closes_and_reopens_with_a_native_completion(self):
        from colvia.platforms.darwin_copy_review import MAC

        source = MAC[MAC.index('function attachAuxSheet('):MAC.index('function closeAux()')]
        script = r"""
ObjC.import('AppKit');
var app=$.NSApplication.sharedApplication;
app.setActivationPolicy(2);
function make(c) {
    var w=c.alloc.initWithContentRectStyleMaskBackingDefer($.NSMakeRect(0,0,300,180),3,2,false);
    w.releasedWhenClosed=false;
    w.alphaValue=0;
    return w;
}
var win=make($.NSWindow);
function run() {
    if (win.isVisible) throw Error('Expected hidden parent');
    for (var i=0;i<2;i++) {
        var o={panel:make($.NSPanel)};
        try {
            attachAuxSheet(o);
            if (win.attachedSheet.isNil() || !o.attached) throw Error('Not attached');
            detachAuxSheet(o);
            if (!win.attachedSheet.isNil() || o.attached) throw Error('Not detached');
        } finally {
            win.orderOut(null);
            o.panel.orderOut(null);
        }
    }
    return 'closed twice';
}
""" + source
        result = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', script],
                                capture_output=True, text=True, timeout=6)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'closed twice')

    def test_copy_title_and_document_focus_survive_local_dialogs(self):
        from colvia.pseudonym_chat_window import launch

        for locale in ('ko', 'en'):
            command, env = launch(locale)
            source = self._hidden_source(command[-1]).replace(
                'app.setActivationPolicy(1);', 'app.setActivationPolicy(2);')
            probe = r"""
function run() {
    frame={mode:'review',title:'Private title 99',hint:'Review',text:'Sample',
           focus:[1,4],marks:[],groups:[],actions:[['cancel','Close'],['names','Names']]};
    paint(frame);
    win.makeFirstResponder(query);
    if (query.currentEditor.isNil()) throw Error('Missing native editor');
    var view=$.NSView.alloc.initWithFrame($.NSMakeRect(0,0,500,370));
    var item={mode:'names',title:'Names',text:'',hint:'One per line',actions:[['cancel','Back']]};
    var panel=$.NSPanel.alloc.initWithContentRectStyleMaskBackingDefer(view.frame,3,2,false);
    panel.releasedWhenClosed=false;
    panel.alphaValue=win.alphaValue=0;
    aux=makeAuxView(item,panel.contentView,panel.contentView,panel);
    attachAuxSheet(aux);
    closeAux();
    if (!win.firstResponder.isEqual(body)) throw Error('Focus left the document');
    frame={mode:'approved',title:'Private title 99',hint:'Done',text:'Sample',
           focus:[0,0],marks:[],actions:[['cancel','Close']]};
    paint(frame);
    if (Number(win.alphaValue)!==0 || Number(panel.alphaValue)!==0) throw Error('Opacity');
    win.orderOut(null);
    if (ObjC.unwrap(win.title)!==reviewTitle()) throw Error('Window title');
    return 'ok';
}
"""
            script = source[:source.index('function run() {')] + probe
            result = subprocess.run([*command[:-1], script], text=True, capture_output=True,
                                    timeout=10, env=env)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual('ok', result.stdout.strip())

    def test_save_cancel_reattaches_the_same_native_panel_before_retry(self):
        from colvia.pseudonym_chat_window import launch

        command, env = launch('en')
        source = self._hidden_source(command[-1]).replace(
            'app.setActivationPolicy(1);', 'app.setActivationPolicy(2);')
        # Use the real layout and controls when reattaching the sheet. Only
        # the file picker is replaced. Both windows stay transparent.
        probe = r"""
var visits=0, o;
function pickFile(frame,message,save) {
    if (frame!==o.frame || !save || !o.picking || o.attached || !win.attachedSheet.isNil())
        throw Error('The save dialog is still active');
    visits++;
    return null;
}
function run() {
    frame={mode:'review',title:'Review',hint:'Review',text:'Sample',
           focus:[1,4],marks:[],groups:[],actions:[['cancel','Close']]};
    paint(frame);
    win.alphaValue=0;
    var bounds=$.NSMakeRect(0,0,540,390);
    var panel=$.NSPanel.alloc.initWithContentRectStyleMaskBackingDefer(bounds,3,2,false);
    panel.releasedWhenClosed=false;
    panel.alphaValue=0;
    var item={mode:'confirmSave',title:'Save',hint:'Check before saving',text:'Sample',
              actions:[['back','Back'],['save','Save']]};
    o=makeAuxView(item,panel.contentView,panel.contentView,panel);
    layoutSheet(o);
    try {
        attachAuxSheet(o);
        for (var pass=0;pass<2;pass++) {
            if (pickAfterReviewSheet(o)!==null || o.picking || !o.attached ||
                win.attachedSheet.isNil() || !win.attachedSheet.isEqual(panel))
                throw Error('Missing original confirmation after cancelling the file picker');
        }
        detachAuxSheet(o);
        if (!win.attachedSheet.isNil() || o.attached) throw Error('Panel not dismissed');
        return String(visits);
    } finally {
        win.orderOut(null);
        panel.orderOut(null);
    }
}
"""
        script = source[:source.index('function run() {')] + probe
        result = subprocess.run([*command[:-1], script], capture_output=True, text=True, timeout=8, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '2')

    def test_protected_reader_stops_on_first_native_eof(self):
        source = window._MAC
        reader = source[source.index('function nextRequest()'):source.index('function send(value)')]
        script = r"""
ObjC.import('Foundation');
var stream=$.NSFileHandle.fileHandleWithStandardInput, pending='', ended=false;
var input={get availableData() {
    if (ended) throw Error('Read after end of input');
    var data=stream.availableData;
    ended=Number(data.length)===0;
    return data;
}};
function run() {
    var count=0;
    while (nextRequest()!==null) count++;
    return JSON.stringify([count,ended]);
}
""" + reader
        for payload, expected in [(b'', 0), (b'{}\n{}\n', 2), (b'{"x"', 0)]:
            with self.subTest(payload=payload):
                result = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', script],
                                        input=payload, capture_output=True, timeout=6)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), [expected, True])

    def _hidden_source(self, source):
        # Use accessory activation and fixed geometry even in a logged-in session.
        for before, after in (('app.setActivationPolicy(0);', 'app.setActivationPolicy(1);'),
                              ('$.NSScreen.mainScreen.visibleFrame.size', '{width:1366,height:940}'),
                              ('win.center;', '')):
            self.assertEqual(source.count(before), 1)
            source = source.replace(before, after)
        return source

    def test_local_chat_native_reads_multiple_frames_and_returns_only_selections(self):
        from colvia.pseudonym_chat_window import launch

        command, env = launch('ko')
        source = self._hidden_source(command[-1])
        start = source.index('    present();', source.index('function handle('))
        end = source.index('    if (!reply)', start)
        # Render the actual views and choose controls without taking focus.
        script = source[:start] + """
    $.NSThread.sleepForTimeInterval(0.45);
    running=true;
    try {
        if (f.mode!=='review') choose(controls[0]);
        else if (f.actions[0][0]==='cancel') chooseReviewFooter(reviewFooter.cancel);
        else chooseReviewTool(reviewControls.next);
    } finally { running=false; }
""" + source[end:]
        common = dict(text='😀 새봄 표식', title='문서', hint='검토',
                      focus=[3, 5], marks=[[3, 5, 'alias']])
        frames = [dict(common, mode='review', actions=[['next','다음 표시'], ['cancel','닫기']]),
                  dict(common, mode='batch', actions=[['back','돌아가기'], ['cancel','닫기']]),
                  dict(common, mode='review', actions=[['cancel','닫기']])]
        stream = ''.join(json.dumps(f, ensure_ascii=True)+'\n' for f in frames)
        result = subprocess.run([*command[:-1],script], input=stream, text=True,
                                env=env, capture_output=True, timeout=20)
        self.assertEqual(0, result.returncode, result.stderr)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(['next', 'back', 'cancel'], [r['action'] for r in replies])
        self.assertEqual([(3, 5), (0, 0), (3, 5)], [(r['start'], r['end']) for r in replies])
        self.assertTrue(all(r['text'] == '' for r in replies))


    def test_selection_hit_and_menu_anchor_in_hidden_local_review(self):
        from colvia.pseudonym_chat_window import launch

        # Check the real bridged arguments and glyph geometry without displaying
        # a popup, making the window key or dispatching an input event.
        probe = r"""
var seen=0;
function inspectMenu(menu,item,point,view) {
    if (!item || !item.isNil() || Number(menu.numberOfItems)!==1 ||
        !view.isEqual(body) || !isFinite(point.x) || !isFinite(point.y))
        throw Error('AppKit menu argument');
    seen++;
}
function run() {
    frame=readFrame();
    paint(frame);
    var i=frame.marks[0][0], origin=body.textContainerOrigin;
    var m=body.layoutManager;
    var glyph=m.glyphRangeForCharacterRangeActualCharacterRange($.NSMakeRange(i+1,1),null);
    var box=m.boundingRectForGlyphRangeInTextContainer(glyph,body.textContainer);
    var y=origin.y+box.origin.y+box.size.height/2;
    var p=$.NSMakePoint(origin.x+box.origin.x+box.size.width/2,y);
    if (selectMarker($.NSMakePoint(1,y)) || !selectMarker(p) ||
        Number(body.selectedRange.location)!==i || Number(body.selectedRange.length)!==6)
        throw Error('hit test');
    var f={actions:[['aliasOne','One'],['cancel','Cancel']]};
    if (showOptions(f,[i+1,i+6]).action!=='cancel' || seen ||
        showOptions(f,[i,i+6]).action!=='cancel' || seen!==1 ||
        win.visible || win.keyWindow) throw Error('selection or window');
    return 'OK';
}
"""
        for lang in ('ko', 'en'):
            command, env = launch(lang)
            source = self._hidden_source(command[-1])
            anchor = 'menu.popUpMenuPositioningItemAtLocationInView('
            self.assertEqual(1, source.count(anchor))
            source = source[:source.index('function run()')].replace(anchor, 'inspectMenu(menu,') + probe
            frame = dict(mode='review', title='Review', hint='', focus=[0, 0],
                         text='🌱 Blue A · Test', marks=[[3,9,'alias'], [0,16,'heading']],
                         actions=[['options','Edit selection'], ['cancel','Close']])
            result = subprocess.run([*command[:-1], source], input=json.dumps(frame)+'\n',
                                    text=True, env=env, capture_output=True, timeout=20)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual('OK', result.stdout.strip())

    def test_local_review_resize_keeps_a_visible_selection_and_return_never_restores(self):
        from colvia.pseudonym_chat_window import launch

        probe = r"""
function run() {
    frame=readFrame();
    paint(frame);
    var r=body.selectedRange, manager=body.layoutManager;
    var glyphs=manager.glyphRangeForCharacterRangeActualCharacterRange(r,null);
    function selectionBounds() {
        manager.ensureLayoutForTextContainer(body.textContainer);
        var rect=manager.boundingRectForGlyphRangeInTextContainer(glyphs,body.textContainer);
        return [rect.origin.y+body.textContainerOrigin.y,rect.size.height];
    }
    function inside() {
        var view=scroll.contentView.bounds, at=selectionBounds();
        return at[0]>=view.origin.y && at[0]+at[1]<=view.origin.y+view.size.height;
    }
    function move(top) {
        scroll.contentView.scrollToPoint($.NSMakePoint(0,top));
        scroll.reflectScrolledClipView(scroll.contentView);
    }
    function resize(w,h) {
        running=true;
        win.setContentSize($.NSMakeSize(w,h));
        running=false;
        if (win.visible || win.keyWindow || Number(win.level)!==0 || Number(win.collectionBehavior)!==0) throw Error('window');
    }
    var at=selectionBounds();
    move(at[0]+at[1]-scroll.contentView.bounds.size.height+10);
    if (!inside()) throw Error('expected selection near bottom');
    resize(650,550);
    if (!inside() || Number(body.selectedRange.location)!==frame.focus[0]) throw Error('lost selection');
    resize(1120,795);
    move(0);
    resize(650,550);
    if (inside()) throw Error('jumped to an offscreen selection');
    body.selectedRange=$.NSMakeRange(0,0);
    resize(900,650);
    if (Number(body.selectedRange.length)!==0) throw Error('caret');
    var modes=[];
    while ((frame=readFrame())) {
        reply=null;
        paint(frame);
        if (body.selectable || body.editable || !win.defaultButtonCell.isNil()) throw Error('default');
        if (controls.some(function(b) {return /[\r\n\u0003]/.test(ObjC.unwrap(b.keyEquivalent));}))
            throw Error('unexpected Return shortcut');
        // Query only this hidden window. Never post or send an event.
        var enter=$.NSEvent.keyEventWithTypeLocationModifierFlagsTimestampWindowNumberContextCharactersCharactersIgnoringModifiersIsARepeatKeyCode(
            10,$.NSMakePoint(0,0),0,0,win.windowNumber,null,'\r','\r',false,36);
        if (win.performKeyEquivalent(enter) || reply || win.visible) throw Error('implicit action');
        modes.push(frame.mode);
    }
    return JSON.stringify(modes);
}
"""
        for lang in ('ko', 'en'):
            command, env = launch(lang)
            source = self._hidden_source(command[-1])
            # Stop at the action boundary even if a shortcut fires.
            start = source.index('function choose(')
            finish = source.index('ObjC.registerSubclass(', start)
            source = source[:start] + 'function choose(sender) { reply={}; }\n' + source[finish:]
            source = source[:source.index('function run()')] + probe
            body = 'Line of text\n' * 147 + 'Bluehill\n' + 'Line of text\n' * 60
            i = body.index('Bluehill')
            common = dict(title='검토' if lang=='ko' else 'Review', hint='', marks=[], focus=[0, 0])
            frames = [
                dict(common, mode='review', text=body, focus=[i, i+8], actions=[['cancel','Close']]),
                dict(common, mode='restored', text='Bluehill', actions=[
                    ['checkShort','Review'], ['save','Save'], ['back','Back'], ['cancel','Close']]),
                dict(common, mode='restoreCandidate', text='Bluehill', actions=[
                    ['restoreHere','Restore'], ['skipHere','Skip'], ['cancel','Close']]),
            ]
            result = subprocess.run([*command[:-1], source],
                                    input=''.join(json.dumps(f)+'\n' for f in frames), text=True,
                                    env=env, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), ['restored','restoreCandidate'])

    def source(self):
        sections = (
            f'## Section {number}\n' + f'Line {number}. A check supports the signed requirements.\n' * 52
            for number in range(1,25)
        )
        return ('# Synthetic RFP\nSupplier: Test Supplier\n'
                'Private: private.test.invalid\nPublic example: private.test.invalid\n'
                + '\n'.join(sections)).encode(), '.md'

    def native(self, steps, program=_APPKIT_PROBE):
        script = window._mac_review_script()
        script = script[:script.rindex('function run(args)')]
        probe = program.replace('PROBE_CASES',json.dumps(steps,ensure_ascii=True),1)
        result = subprocess.run(
            ['/usr/bin/osascript','-l','JavaScript','-'],
            input=(script+probe).encode(),capture_output=True,timeout=20,
            env={'PATH':'/usr/bin:/bin'},
        )
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
        return json.loads(result.stdout)

    def test_protected_navigation_uses_one_window_without_reactivation(self):
        program = window._mac_review_script()
        self.assertNotIn('runModalForWindow', program)
        self.assertNotIn('stopModal', program)
        self.assertEqual(1, program.count('app.activateIgnoringOtherApps'))
        self.assertIn('if (!shown)', program)
        self.assertIn('if (running) app.stop(null)', program)
        self.assertIn('window.restorable=false', program)
        self.assertIn('window.collectionBehavior=0', program)

    def test_protected_resize_reconciles_delayed_layout_without_moving_the_window(self):
        frames = []

        def capture(frame):
            frames.append(window._review_frame(frame))
            return dict(action='next' if len(frames) == 1 else 'cancel', values=[], selected=[])

        body = '\n\n'.join('Note ' + str(i) for i in range(40)).encode()
        Review(body, '.md', {}, None, capture, scope='test.md', editable_names=True,
               agent='claude-code').finish()
        probe = r"""
function run() {
    var frames=PROBE_CASES, checks=0;
    render(frames[0]); reply=null;
    render(frames[1]); reply=null;
    function check(w,h) {
        var r=window.frame, s=contentSize();
        var i=buttons.findIndex(function(b) {return b[0]==='accept';});
        var b=controls[i].frame;
        if (window.isVisible || reply || s.width!==w || s.height!==h ||
            renderedSize.width!==w || renderedSize.height!==h ||
            b.origin.x+b.size.width!==w-24 || activeScroll.frame.size.width!==w-48)
            throw Error('Stale geometry at '+w+'x'+h);
        resizeReview();
        if (!$.NSEqualRects(r,window.frame)) throw Error('Unexpected frame change');
        checks++;
    }
    [[740,665],[1349,1009],[1107,1011],[550,488],[850,665]].forEach(function(pair) {
        var w=pair[0],h=pair[1];
        // A resize while a reply is in flight must be honored on the next page.
        reply={action:'next'};
        window.setContentSize($.NSMakeSize(w,h));
        render(frames[1]); reply=null;
        check(w,h);
        // Coalesce an in-progress drag, including a missed final notification.
        layingOut=true;
        window.setContentSize($.NSMakeSize(w-32,h));
        resizeReview();
        layingOut=false;
        var limit=$.NSDate.dateWithTimeIntervalSinceNow(1);
        while (resizePending && limit.timeIntervalSinceNow>0)
            $.NSRunLoop.currentRunLoop.runModeBeforeDate($.NSDefaultRunLoopMode,limit);
        if (resizePending) throw Error('Pending layout not delivered');
        check(w-32,h);
    });
    return JSON.stringify(checks);
}
"""
        self.assertEqual(self.native(frames, probe), 10)

    def test_next_double_click_cannot_confirm_or_send_a_short_last_section(self):
        body='\n\n'.join('Note '+str(number) for number in range(15)).encode()
        for lang in ('ko','en'):
            for editable in (True,False):
                with self.subTest(language=lang,editable=editable), patch(
                        'colvia.ui_language.language_status',return_value={'language':lang}):
                    frames=[]

                    def capture(frame):
                        frames.append(window._review_frame(frame))
                        return {'action':'next' if len(frames)==1 else 'cancel'}

                    review=Review(body,'.txt',{},None,capture,scope='summary.md',
                                  editable_names=editable,agent='claude-code')
                    self.assertIsNone(review.finish())
                    self.assertEqual([len(frame['cards']) for frame in frames],[14,1])
                    self.assertEqual(self.native(frames,_APPKIT_REPEAT_CLICK),['accept','accept'])

    def test_long_preview_first_display_next_final_and_reopen(self):
        source,kind=self.source()
        names={'Vendor A':'Test Supplier'}
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                initial=Review(source,kind,names,None,None,scope='requirements.md',editable_names=True)
                first,_=initial._find_phrase('private.test.invalid')
                positions=encode_review_positions(initial.driver.document.source,(first,))
                steps=[]

                @contextmanager
                def close_on_first_frame():
                    def answer(frame):
                        steps.append((frame,'close','ungated'))
                        return {'action':'cancel'}
                    yield answer

                cancelled=review_new_copy('first-display','requirements.md',source,kind,names,positions,
                                          window=close_on_first_frame)
                self.assertIsNone(cancelled.preview)
                self.assertEqual(cancelled.names,names)
                self.assertEqual(cancelled.offsets,(first,))

                @contextmanager
                def complete():
                    def answer(frame):
                        action='next' if 'next' in dict(frame['actions']) else 'accept'
                        steps.append((frame,action,'ungated'))
                        return {'action':action}
                    yield answer

                ready=review_new_copy('first-display','requirements.md',source,kind,cancelled.names,
                                      positions,window=complete,reused=True)
                self.assertTrue(ready.preview)
                self.assertEqual(ready.offsets,(first,))
                self.assertEqual(ready.preview.count('private.test.invalid'),1)
                self.assertNotIn('Test Supplier',ready.preview)
                self.assertGreaterEqual(len(steps),3)
                self.assertEqual(steps[0][0]['cards'],steps[1][0]['cards'])
                self.assertNotEqual(steps[1][0]['cards'],steps[2][0]['cards'])
                self.assertEqual(self.native(steps[:1]),[['ungated','cancel']])
                observed=self.native(steps[1:])
                self.assertEqual(observed[0],['ungated','next'])
                self.assertEqual(observed[-1],['ungated','accept'])
                self.assertEqual([reply for _,reply in observed],
                                 ['next']*(len(steps)-2)+['accept'])

    def test_suggested_mask_opens_positions_and_returns_to_preview(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language), patch(
                    'colvia.ui_language.language_status', return_value={'language': language}):
                steps = []

                def choose(frame):
                    action = ('suggestions', 'apply', 'accept')[len(steps)]
                    steps.append((window._review_frame(frame), action, None))
                    if action == 'apply':
                        self.assertTrue(frame['selection'])
                        return {'action': action, 'selected': [True]}
                    return {'action': action}

                body = '비밀번호는 확인 필요\n토큰: SyntheticOnly82'
                reviewed = Review(body.encode(), '.txt', {}, None, choose,
                                  scope='requirements.md', editable_names=True).finish()
                marker = '〔가림〕' if language=='ko' else '〔Masked〕'
                self.assertEqual(reviewed.preview, f'비밀번호는 {marker}\n토큰: {marker}')
                self.assertEqual([reply for _, reply in self.native(steps)],
                                 ['suggestions', 'apply', 'accept'])

    def test_short_preview_editors_and_save_confirmation(self):
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                steps=[]
                def capture(frame, action, state):
                    steps.append((frame,'close' if action in ('cancel','discard') else action,state))
                    return {'action':action,'values':[],'selected':[]}

                short=Review(b'Sign the recovery report.\n','.txt',{},None,
                             lambda frame:capture(frame,'accept','ungated'),
                             scope='requirements.md',editable_names=True)
                self.assertIsNotNone(short.finish())
                send=Review(b'Sign the recovery report.\n','.txt',{},None,
                            lambda frame:capture(frame,'accept','ungated'),
                            scope='requirements.md',editable_names=False,agent='claude-code')
                self.assertIsNotNone(send.finish())
                self.assertNotEqual(*(dict(frame['actions'])['accept'] for frame,_,_ in steps))
                short.ask=lambda frame:capture(frame,'discard','ungated')
                self.assertEqual(short.rename(),'back')
                self.assertEqual(short.find(),'back')

                @contextmanager
                def observe_save():
                    yield lambda frame:capture(frame,'cancel','ungated')

                with patch.object(window,'local_window',observe_save):
                    self.assertFalse(owner.confirm_restore('sample',3,'c'*64,'requirements.md',
                                                           'synthetic.md',True))
                self.assertEqual(self.native(steps),
                                 [['ungated','accept'],['ungated','accept'],['ungated','discard'],
                                  ['ungated','discard'],['ungated','cancel']])

    def test_restore_name_review_uses_the_same_scroll_gate(self):
        lines=['가'*154+f' {index:02}' for index in range(36)]
        matches=[]
        start=0
        for index,line in enumerate(lines):
            matches.append(SimpleNamespace(label=f'Synthetic alias {index:02} with expanded spelling',
                                           start=start,end=start+len(line)))
            start+=len(line)+1
        for lang in ('ko','en'):
            with self.subTest(language=lang), patch(
                    'colvia.ui_language.language_status',return_value={'language':lang}):
                steps=[]
                @contextmanager
                def observe_restore():
                    def answer(frame):
                        action=('details','next','cancel')[len(steps)]
                        steps.append((frame,'close' if action=='cancel' else action,'scroll'))
                        return {'action':action}
                    yield answer

                with patch.object(window,'local_window',observe_restore):
                    self.assertFalse(owner.review_restore_names('requirements.md',3,'\n'.join(lines),
                                                                matches,blocked=False))
                self.assertEqual(self.native(steps),
                                 [['scroll','details'],['scroll','next'],['scroll','cancel']])
