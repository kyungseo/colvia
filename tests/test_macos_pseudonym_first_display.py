"""Exercise the macOS review's first layout before resolving its scroll gate."""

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


# A resized review can put Next and the final action under the same pointer.
# Only the hidden window's own button cells see these events.
_APPKIT_REPEAT_CLICK = r"""
function click(point,count,stamp) {
    var hit=window.contentView.hitTest(point);
    if (window.isVisible || hit.isNil() || !previewButton.isEqual(hit) || !hit.enabled)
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
        var clip=previewScroll.contentView, doc=previewScroll.documentView;
        var end=doc.isFlipped ? doc.bounds.size.height-clip.bounds.size.height : 0;
        clip.scrollToPoint($.NSMakePoint(0,Math.max(0,end)));
        previewScroll.reflectScrolledClipView(clip);
        var rect=previewButton.frame, origin=window.frame.origin;
        var point=$.NSMakePoint(rect.origin.x+rect.size.width/2,rect.origin.y+rect.size.height/2);
        var stamp=$.NSProcessInfo.processInfo.systemUptime;
        click(point,1,stamp);
        if (!reply || reply.action!=='next') throw Error('First click did not advance');
        render(frames[1]);
        reply=null;
        if (origin.x!==window.frame.origin.x || origin.y!==window.frame.origin.y)
            throw Error('Repeated click moved to a different screen coordinate');
        click(point,2,stamp+0.12);
        if (reply || !previewButton.enabled) throw Error('A repeated click confirmed or locked the copy');
        if (method==='mouse') click(point,1,stamp+$.NSEvent.doubleClickInterval+0.25);
        else previewButton.accessibilityPerformPress;
        if (!reply || reply.action!=='accept') throw Error('Independent confirmation failed: '+method);
        return reply.action;
    }));
}
"""


@unittest.skipUnless(sys.platform == 'darwin', 'requires AppKit and JXA')
class NativePseudonymFirstDisplayTests(unittest.TestCase):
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
                        steps.append((frame,'close','scroll'))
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
                        action='accept' if 'accept' in dict(frame['actions']) else 'next'
                        steps.append((frame,action,'scroll' if len(steps)==1 else None))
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
                self.assertEqual(self.native(steps[:1]),[['scroll','cancel']])
                observed=self.native(steps[1:])
                self.assertEqual(observed[0],['scroll','next'])
                self.assertEqual(observed[-1],['scroll','accept'])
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
                             lambda frame:capture(frame,'accept','fit'),
                             scope='requirements.md',editable_names=True)
                self.assertIsNotNone(short.finish())
                send=Review(b'Sign the recovery report.\n','.txt',{},None,
                            lambda frame:capture(frame,'accept','fit'),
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
                                 [['fit','accept'],['fit','accept'],['ungated','discard'],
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
