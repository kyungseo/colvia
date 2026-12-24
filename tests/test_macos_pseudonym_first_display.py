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
        return [initial,reply.action];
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

    def native(self, steps):
        script = window._mac_review_script()
        script = script[:script.rindex('function run(args)')]
        probe = _APPKIT_PROBE.replace('PROBE_CASES',json.dumps(steps,ensure_ascii=True),1)
        result = subprocess.run(
            ['/usr/bin/osascript','-l','JavaScript','-'],
            input=(script+probe).encode(),capture_output=True,timeout=20,
            env={'PATH':'/usr/bin:/bin'},
        )
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
        return json.loads(result.stdout)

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
                                 [['fit','accept'],['ungated','discard'],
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
